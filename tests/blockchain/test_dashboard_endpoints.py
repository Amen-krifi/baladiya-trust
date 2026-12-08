"""REST endpoints the dashboard uses for the chain journeys, against a real Anvil chain.

Credentials, participation (rules + on-chain nullifier), settlement of a human-approved tranche,
on-chain verification, the QF calculation on real contributions, and honest 503s.
"""
from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.budgeting.models import Contribution, EligibilityStatus
from apps.chain import services
from apps.integrations.models import OnChainReceipt
from blockchain import ChainUnavailableError
from tests.blockchain.test_django_integration import _inject_ledger, _user, world  # noqa: F401 (fixtures)
from apps.accounts.models import UserRole

pytestmark = pytest.mark.django_db


def client(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


def issue(world):
    return client(world["admin"]).post("/api/v1/chain/credentials/", {
        "username": world["citizen"].username, "verifier_reference": "registry-check-1"}, format="json")


def support(world, amount="25.000", user=None):
    return client(user or world["citizen"]).post("/api/v1/chain/participate/", {
        "funding_round_id": str(world["round"].id), "proposal_id": str(world["proposal"].id),
        "amount_tnd": amount}, format="json")


def test_only_national_admin_issues_credentials(world):
    assert client(world["auditor"]).post("/api/v1/chain/credentials/", {
        "username": world["citizen"].username, "verifier_reference": "x-123"}, format="json").status_code == 403
    assert client(world["citizen"]).get("/api/v1/chain/credentials/mine/").data["eligible"] is False
    resp = issue(world)
    assert resp.status_code == 201 and resp.data["status"] == "ACTIVE"
    assert client(world["citizen"]).get("/api/v1/chain/credentials/mine/").data["eligible"] is True
    assert issue(world).status_code == 400  # already holds an active credential


def test_participation_follows_round_rules_and_chain(world, ledger):
    refused = support(world)
    assert refused.status_code == 400 and "credential" in str(refused.data).lower()
    issue(world)
    ok = support(world)
    assert ok.status_code == 201 and ok.data["eligibility_status"] == EligibilityStatus.ELIGIBLE
    contribution = Contribution.objects.get(id=ok.data["id"])
    assert ledger.nullifier_used(world["round"].id, contribution.nullifier_hash)  # anchored on-chain
    again = support(world, "5.000")
    assert again.status_code == 409  # one contribution per citizen per proposal per round
    assert Contribution.objects.filter(participant=world["citizen"]).count() == 1
    assert support(world, user=world["auditor"]).status_code == 400  # staff cannot vote


def test_chain_down_means_nothing_is_recorded(world, monkeypatch):
    issue(world)

    def down(*args, **kwargs):
        raise ChainUnavailableError("node unreachable (test)")

    monkeypatch.setattr(services.get_ledger(), "record_participation", down)
    resp = support(world)
    assert resp.status_code == 503 and "unavailable" in str(resp.data).lower()
    assert not Contribution.objects.filter(participant=world["citizen"]).exists()


def test_calculate_qf_uses_real_contributions(world):
    issue(world)
    other = _user("citizen_two", UserRole.COOP_MEMBER, world["muni"])
    client(world["admin"]).post("/api/v1/chain/credentials/", {"username": "citizen_two",
                                                               "verifier_reference": "registry-2"}, format="json")
    support(world, "16.000")
    support(world, "9.000", user=other)
    path = f"/api/v1/funding-rounds/{world['round'].id}/calculate-qf/"
    assert client(world["citizen"]).post(path).status_code == 403
    resp = client(world["auditor"]).post(path)
    assert resp.status_code == 200, resp.data
    row = resp.data["allocations"][0]
    assert row["eligible_contributor_count"] == 2
    # (sqrt(16) + sqrt(9))^2 = 49 ; raw match = 49 - 25 = 24
    assert float(row["qf_score"]) == pytest.approx(49.0)
    assert float(row["raw_matching_amount_tnd"]) == pytest.approx(24.0)


def test_settle_and_verify_a_genuine_receipt(world):
    path = "/api/v1/chain/settlements/"
    assert client(world["citizen"]).post(path, {"tranche_id": str(world["tranche"].id)}, format="json").status_code == 403
    resp = client(world["auditor"]).post(path, {"tranche_id": str(world["tranche"].id)}, format="json")
    assert resp.status_code == 200, resp.data
    assert resp.data["status"] == "SETTLEMENT_CONFIRMED"
    assert resp.data["receipt"]["confirmation_status"] == "CONFIRMED"
    verify = client(world["citizen"]).get(f"/api/v1/chain/settlements/{resp.data['id']}/verify/")
    assert verify.status_code == 200 and verify.data["consistent"] is True
    assert verify.data["found_on_chain"] is True and verify.data["transaction"] == "CONFIRMED"

    # A receipt whose hash the chain never saw is reported as not genuine, not as an error.
    OnChainReceipt.objects.filter(settlement_id=resp.data["id"]).update(transaction_hash="0x" + "ab" * 32)
    fake = client(world["citizen"]).get(f"/api/v1/chain/settlements/{resp.data['id']}/verify/")
    assert fake.status_code == 200 and fake.data["consistent"] is False and fake.data["transaction"] == "NOT_FOUND"


def test_settlement_without_approval_is_refused(world):
    world["approval"].delete()
    resp = client(world["auditor"]).post("/api/v1/chain/settlements/", {"tranche_id": str(world["tranche"].id)},
                                         format="json")
    assert resp.status_code == 400 and "approval" in str(resp.data).lower()
