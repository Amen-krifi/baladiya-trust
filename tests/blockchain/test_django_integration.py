"""Phase 6: Django integration with Person A's models, against a real Anvil chain."""
from __future__ import annotations

import json
import uuid
from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    EligibilityStatus,
    FundingRound,
    FundingRoundStatus,
    Proposal,
)
from apps.chain import services
from apps.chain.services import IntegrationError
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    AuditEvent,
    CredentialStatus,
    Municipality,
)
from apps.integrations.models import ChainConfirmationStatus, OnChainReceipt, SettlementStatus
from apps.works.models import (
    Inspection,
    InspectionReviewStatus,
    Milestone,
    Tranche,
    TrancheApprovalStatus,
    TranchePaymentStatus,
    WorkProject,
)
from blockchain import ChainUnavailableError
from blockchain.ids import to_hex32, uuid_to_bytes32

pytestmark = pytest.mark.django_db


TEST_PEPPER = "test-only-voter-pepper-not-a-real-secret"


@pytest.fixture(autouse=True)
def _inject_ledger(ledger, monkeypatch):
    monkeypatch.setenv("BALADIYA_VOTER_PEPPER", TEST_PEPPER)  # same variable as Person B's skill
    services.set_ledger(ledger)
    yield
    services.set_ledger(None)


def _user(name, role, muni, **extra):
    return User.objects.create_user(username=name, password="test-password-123", role=role, municipality=muni,
                                    email=f"{name}@example.test", **extra)


@pytest.fixture
def world():
    """Person A's objects for one approved tranche, created like A's own tests do."""
    now = timezone.now()
    muni = Municipality.objects.create(code="TN-TUN-01", name="Tunis", governorate="Tunis")
    w = {
        "muni": muni,
        "admin": _user("admin_tunis", UserRole.NATIONAL_ADMIN, muni),
        "auditor": _user("auditor_tunis", UserRole.REGIONAL_AUDITOR, muni),
        "agent": _user("agent_service", UserRole.AGENT_SERVICE, muni),
        "citizen": _user("citizen_tunis", UserRole.COOP_MEMBER, muni),
        "contractor": _user("contractor_tunis", UserRole.COOP_MEMBER, muni, is_contractor=True),
    }
    w["envelope"] = envelope = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026, total_amount_tnd=Decimal("500000.000"),
                                             allocated_amount_tnd=Decimal("100000.000"))
    w["round"] = FundingRound.objects.create(
        municipality=muni, budget_envelope=envelope, title="QF 2026 Tunis", matching_pool_tnd=Decimal("10000.000"),
        budget_cap_tnd=Decimal("100000.000"), status=FundingRoundStatus.OPEN, starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(days=30))
    w["proposal"] = Proposal.objects.create(municipality=muni, funding_round=w["round"], submitter=w["citizen"],
                                            title="Route près de l'école", description="Nids de poule")
    w["project"] = WorkProject.objects.create(
        municipality=muni, proposal=w["proposal"], budget_envelope=envelope, title="Réfection route école",
        scope_summary="400 m2 de goudronnage", contractor_name="Ste Voirie SARL", contractor_user=w["contractor"],
        contract_value_tnd=Decimal("25000.000"), worksite_latitude=Decimal("36.806500"),
        worksite_longitude=Decimal("10.181500"))
    w["milestone"] = Milestone.objects.create(project=w["project"], sequence_number=1, title="Préparation")
    w["tranche"] = Tranche.objects.create(project=w["project"], milestone=w["milestone"], amount_tnd=Decimal("10000.000"),
                                          approved_amount_tnd=Decimal("10000.000"),
                                          approval_status=TrancheApprovalStatus.APPROVED, approved_by=w["auditor"],
                                          approved_at=now)
    w["inspection"] = Inspection.objects.create(
        event_id=uuid.uuid4(), municipality=muni, project=w["project"], milestone=w["milestone"], inspector=w["auditor"],
        captured_at=now, latitude=Decimal("36.806600"), longitude=Decimal("10.181600"), progress_percentage=35,
        within_worksite_radius=True, evidence_ref="s3://evidence/insp-1.jpg", evidence_hash="deadbeef",
        review_status=InspectionReviewStatus.ACCEPTED)
    w["approval"] = _approval(w, w["auditor"])
    return w


def _approval(w, approver, decision=ApprovalDecision.APPROVED):
    return ApprovalRecord.objects.create(municipality=w["muni"], target_type=ApprovalTargetType.TRANCHE,
                                         target_id=w["tranche"].id, decision=decision, approver=approver,
                                         reason="Milestone verified on site")


def _actions():
    return list(AuditEvent.objects.order_by("created_at").values_list("action", flat=True))


# ====================================================================== settlement
def test_end_to_end_settlement_updates_person_a_models(world, ledger):
    settlement = services.create_settlement_request(world["tranche"], world["approval"], world["auditor"])
    assert settlement.status == SettlementStatus.SETTLEMENT_PENDING and settlement.commitment_hash.startswith("0x")
    world["tranche"].refresh_from_db()
    assert world["tranche"].payment_status == TranchePaymentStatus.SETTLEMENT_PENDING

    settlement = services.execute_settlement(settlement)
    assert settlement.status == SettlementStatus.SETTLEMENT_CONFIRMED
    receipt = OnChainReceipt.objects.get(settlement=settlement)
    assert receipt.confirmation_status == ChainConfirmationStatus.CONFIRMED
    assert receipt.event_name == "TrancheReleased" and receipt.transaction_status == 1 and receipt.verified_at
    assert receipt.event_payload_summary["trancheId"] == to_hex32(uuid_to_bytes32(world["tranche"].id))
    world["tranche"].refresh_from_db()
    assert world["tranche"].payment_status == TranchePaymentStatus.SETTLED
    assert world["tranche"].settled_amount_tnd == Decimal("10000.000")
    assert ledger.get_project(world["project"].id)["status"] == "ACTIVE"
    # Person A's record_verified_chain_receipt booked the disbursement on the budget envelope.
    world["envelope"].refresh_from_db()
    assert world["envelope"].disbursed_amount_tnd == Decimal("10000.000")
    assert {"SETTLEMENT_REQUESTED", "SETTLEMENT_EVIDENCE_COMMITTED", "CHAIN_ROUND_ANCHORED", "CHAIN_PROJECT_ANCHORED",
            "CHAIN_TRANCHE_ANCHORED", "CHAIN_TRANCHE_APPROVED", "RECEIPT_CONFIRMED",
            "CHAIN_SETTLEMENT_CONFIRMED"} <= set(_actions())
    report = services.verify_settlement_record(settlement)
    assert report["consistent"] and report["commitment_matches_evidence"] and report["transaction"] == "CONFIRMED"


def test_executing_twice_never_pays_twice(world, ledger):
    settlement = services.create_settlement_request(world["tranche"], world["approval"])
    assert services.create_settlement_request(world["tranche"], world["approval"]).id == settlement.id  # same request
    services.execute_settlement(settlement)
    services.execute_settlement(settlement)
    assert OnChainReceipt.objects.filter(settlement=settlement).count() == 1
    assert len(ledger.get_project_settlement_history(world["project"].id)) == 1
    world["envelope"].refresh_from_db()
    assert world["envelope"].disbursed_amount_tnd == Decimal("10000.000")  # booked once, not twice


def test_paid_on_chain_but_not_bookable_stays_recoverable(world, ledger):
    """The envelope's allocation is too small, so Person A's service refuses to book the payment.
    The transaction hash must be kept (PENDING), the inconsistency alerted, and reconcile must book it later."""
    world["envelope"].allocated_amount_tnd = Decimal("5000.000")  # < 10,000 tranche
    world["envelope"].save()
    settlement = services.execute_settlement(services.create_settlement_request(world["tranche"], world["approval"]))
    receipt = OnChainReceipt.objects.get(settlement=settlement)
    assert receipt.confirmation_status == ChainConfirmationStatus.PENDING and receipt.transaction_hash.startswith("0x")
    assert settlement.status == SettlementStatus.SETTLEMENT_PENDING
    assert AuditEvent.objects.filter(action="CHAIN_INCONSISTENCY", target_id=str(settlement.id)).exists()

    world["envelope"].allocated_amount_tnd = Decimal("100000.000")  # an administrator fixes the allocation
    world["envelope"].save()
    services.reconcile_all()
    settlement.refresh_from_db()
    receipt.refresh_from_db()
    world["envelope"].refresh_from_db()
    assert settlement.status == SettlementStatus.SETTLEMENT_CONFIRMED
    assert receipt.confirmation_status == ChainConfirmationStatus.CONFIRMED
    assert world["envelope"].disbursed_amount_tnd == Decimal("10000.000")
    assert len(ledger.get_project_settlement_history(world["project"].id)) == 1  # paid once on-chain


@pytest.mark.parametrize("approver_key", ["agent", "citizen"])
def test_ai_or_citizen_approval_is_refused(world, ledger, approver_key):
    approval = _approval(world, world[approver_key])
    with pytest.raises(IntegrationError, match="cannot authorize payments"):
        services.create_settlement_request(world["tranche"], approval)
    assert ledger.get_project(world["project"].id)["status"] == "NONE"  # nothing went on-chain


def test_contractor_cannot_approve_its_own_tranche(world):
    world["project"].contractor_user = world["auditor"]
    world["project"].save()
    with pytest.raises(IntegrationError, match="Conflict of interest"):
        services.create_settlement_request(world["tranche"], world["approval"])


def test_rejected_or_unapproved_tranche_is_refused(world):
    with pytest.raises(IntegrationError, match="not APPROVED"):
        services.create_settlement_request(world["tranche"], _approval(world, world["admin"], ApprovalDecision.REJECTED))
    world["tranche"].approval_status = TrancheApprovalStatus.PENDING_APPROVAL
    world["tranche"].save()
    with pytest.raises(IntegrationError, match="approval status"):
        services.create_settlement_request(world["tranche"], world["approval"])


def test_payment_refused_without_accepted_in_radius_evidence(world):
    Inspection.objects.update(review_status=InspectionReviewStatus.FLAGGED)
    with pytest.raises(IntegrationError, match="evidence"):
        services.create_settlement_request(world["tranche"], world["approval"])
    Inspection.objects.update(review_status=InspectionReviewStatus.ACCEPTED, within_worksite_radius=False)
    with pytest.raises(IntegrationError, match="evidence"):
        services.create_settlement_request(world["tranche"], world["approval"])


def test_contract_refusal_is_recorded_as_reverted(world, ledger):
    world["round"].budget_cap_tnd = Decimal("20000.000")  # project value 25,000 exceeds the round cap
    world["round"].save()
    settlement = services.execute_settlement(services.create_settlement_request(world["tranche"], world["approval"]))
    assert settlement.status == SettlementStatus.SETTLEMENT_REVERTED
    world["tranche"].refresh_from_db()
    assert world["tranche"].payment_status == TranchePaymentStatus.REVERTED
    event = AuditEvent.objects.get(action="CHAIN_SETTLEMENT_REFUSED")
    assert event.after_state["error"] == "BudgetCapExceeded"
    assert not OnChainReceipt.objects.filter(settlement=settlement).exists()  # nothing was sent


def test_chain_unavailable_then_reconciled(world, ledger, monkeypatch):
    settlement = services.create_settlement_request(world["tranche"], world["approval"])

    def down(*args, **kwargs):
        raise ChainUnavailableError("node restarting")

    monkeypatch.setattr(ledger, "release_tranche", down)
    settlement = services.execute_settlement(settlement)
    assert settlement.status == SettlementStatus.CHAIN_UNAVAILABLE
    world["tranche"].refresh_from_db()
    assert world["tranche"].payment_status == TranchePaymentStatus.SETTLEMENT_PENDING  # unchanged
    monkeypatch.undo()

    assert services.reconcile_all() == {SettlementStatus.SETTLEMENT_CONFIRMED: 1}
    settlement.refresh_from_db()
    assert settlement.status == SettlementStatus.SETTLEMENT_CONFIRMED


def test_pending_transaction_then_reconciled(world, ledger, w3):
    settlement = services.create_settlement_request(world["tranche"], world["approval"])
    services.anchor_tranche(world["tranche"])
    ledger.approve_tranche(world["tranche"].id, Decimal("10000"))
    w3.provider.make_request("evm_setAutomine", [False])
    try:
        ledger.conn.config.__dict__["tx_timeout_seconds"] = 0.5  # test-only override of the frozen config
        settlement = services.execute_settlement(settlement)
        assert settlement.status == SettlementStatus.SETTLEMENT_PENDING
        receipt = OnChainReceipt.objects.get(settlement=settlement)
        assert receipt.confirmation_status == ChainConfirmationStatus.PENDING
        # Executing again must NOT send a second transaction while one is pending.
        services.execute_settlement(settlement)
        assert OnChainReceipt.objects.filter(settlement=settlement).count() == 1
        w3.provider.make_request("evm_mine", [])
    finally:
        w3.provider.make_request("evm_setAutomine", [True])
    services.reconcile_all()
    settlement.refresh_from_db()
    receipt.refresh_from_db()
    assert settlement.status == SettlementStatus.SETTLEMENT_CONFIRMED
    assert receipt.confirmation_status == ChainConfirmationStatus.CONFIRMED


# ====================================================================== credentials & participation
def test_credential_issue_verify_revoke(world, ledger):
    cred = services.issue_residency_credential(world["citizen"], world["muni"], world["admin"], "registry-check-001")
    assert cred.status == CredentialStatus.ACTIVE and cred.credential_commitment_hash.startswith("0x")
    assert ledger.credential_status(cred.credential_commitment_hash) == "ACTIVE"
    assert services.verify_residency(world["citizen"], world["muni"])["eligible"]

    other = Municipality.objects.create(code="TN-SFX-01", name="Sfax", governorate="Sfax")
    assert services.verify_residency(world["citizen"], other) == {"eligible": False, "reason": "NO_ACTIVE_CREDENTIAL",
                                                                   "credential_id": None}
    services.revoke_residency_credential(cred, world["admin"], "moved to another municipality")
    cred.refresh_from_db()
    assert cred.status == CredentialStatus.REVOKED and ledger.credential_status(cred.credential_commitment_hash) == "REVOKED"
    assert not services.verify_residency(world["citizen"], world["muni"])["eligible"]


def test_credential_issuance_rules(world):
    with pytest.raises(IntegrationError, match="cannot issue"):
        services.issue_residency_credential(world["citizen"], world["muni"], world["agent"], "ref")
    with pytest.raises(IntegrationError, match="COOP_MEMBER"):
        services.issue_residency_credential(world["auditor"], world["muni"], world["admin"], "ref")
    services.issue_residency_credential(world["citizen"], world["muni"], world["admin"], "ref-1")
    with pytest.raises(IntegrationError, match="already holds"):
        services.issue_residency_credential(world["citizen"], world["muni"], world["admin"], "ref-2")


def _contribution(world, credential):
    return Contribution.objects.create(funding_round=world["round"], proposal=world["proposal"],
                                       participant=world["citizen"], credential_ref=credential,
                                       idempotency_key=f"contrib-{uuid.uuid4()}", amount_tnd=Decimal("20.000"))


def test_contribution_participation_and_replay(world, ledger):
    cred = services.issue_residency_credential(world["citizen"], world["muni"], world["admin"], "ref")
    contribution = services.record_contribution_participation(_contribution(world, cred))
    assert contribution.eligibility_status == EligibilityStatus.ELIGIBLE
    assert ledger.nullifier_used(world["round"].id, contribution.nullifier_hash)
    again = services.record_contribution_participation(contribution)  # replayed request: no-op
    assert again.eligibility_status == EligibilityStatus.ELIGIBLE
    assert AuditEvent.objects.filter(action="PARTICIPATION_RECORDED").count() == 1


def test_participation_with_revoked_credential_is_ineligible(world):
    cred = services.issue_residency_credential(world["citizen"], world["muni"], world["admin"], "ref")
    services.revoke_residency_credential(cred, world["admin"], "fraud")
    contribution = services.record_contribution_participation(_contribution(world, cred))
    assert contribution.eligibility_status == EligibilityStatus.INELIGIBLE
    assert "CredentialNotValid" in AuditEvent.objects.get(action="PARTICIPATION_REJECTED").reason


def test_no_personal_data_reaches_the_chain(world, ledger, w3):
    cred = services.issue_residency_credential(world["citizen"], world["muni"], world["admin"], "registry-check-001")
    services.record_contribution_participation(_contribution(world, cred))
    services.execute_settlement(services.create_settlement_request(world["tranche"], world["approval"]))
    raw = json.dumps([{"data": log["data"].hex(), "topics": [t.hex() for t in log["topics"]]}
                      for log in w3.eth.get_logs({"address": ledger.contract.address, "fromBlock": 0})]).lower()
    citizen = world["citizen"]
    # Positive control: public identifiers ARE on-chain, so the search method itself works.
    assert world["muni"].id.hex in raw and world["tranche"].id.hex in raw
    for secret in (citizen.id.hex, citizen.username.encode().hex(), citizen.email.encode().hex(),
                   "registry-check-001".encode().hex(), world["project"].contractor_name.encode().hex()):
        assert secret not in raw


# ====================================================================== operations
def test_management_commands(world, ledger):
    out = StringIO()
    call_command("chain_anchor_round", str(world["round"].id), stdout=out)
    assert "FundingRoundCreated" in out.getvalue() and "TrancheRegistered" in out.getvalue()
    services.create_settlement_request(world["tranche"], world["approval"])
    out = StringIO()
    call_command("chain_settle", "--pending", stdout=out)
    assert "SETTLEMENT_CONFIRMED" in out.getvalue()
    out = StringIO()
    call_command("chain_reconcile", "--verify-confirmed", stdout=out)
    assert "consistent=True" in out.getvalue()
    out = StringIO()
    call_command("chain_status", stdout=out)
    assert "31337" in out.getvalue() and "SETTLEMENT_CONFIRMED" in out.getvalue()


def test_settlement_history_joins_backend_records(world):
    settlement = services.execute_settlement(services.create_settlement_request(world["tranche"], world["approval"]))
    history = services.project_settlement_history(world["project"])
    assert len(history) == 1
    assert history[0]["settlement_id"] == str(settlement.id)
    assert history[0]["settlement_status"] == SettlementStatus.SETTLEMENT_CONFIRMED


# ====================================================================== shared pepper with Person B
def test_nullifier_uses_the_pepper_shared_with_person_b(world):
    """Person B's ZKSoulboundResidencyVoterSkill derives the nullifier from BALADIYA_VOTER_PEPPER with the same
    formula; the backend must store and anchor exactly that value."""
    from blockchain.commitments import participation_nullifier, voter_secret

    cred = services.issue_residency_credential(world["citizen"], world["muni"], world["admin"], "ref")
    contribution = services.record_contribution_participation(_contribution(world, cred))
    expected = to_hex32(participation_nullifier(voter_secret(TEST_PEPPER, world["citizen"].id),
                                                world["round"].id, world["proposal"].id))
    assert contribution.nullifier_hash == expected


def test_missing_pepper_is_refused_outside_debug(settings, monkeypatch):
    from django.core.exceptions import ImproperlyConfigured

    monkeypatch.delenv("BALADIYA_VOTER_PEPPER", raising=False)
    monkeypatch.delenv("LEDGER_COMMITMENT_PEPPER", raising=False)
    settings.DEBUG = False
    with pytest.raises(ImproperlyConfigured, match="BALADIYA_VOTER_PEPPER"):
        services._pepper()
    monkeypatch.setenv("BALADIYA_VOTER_PEPPER", "replace-with-long-random-secret")  # .env.example placeholder
    with pytest.raises(ImproperlyConfigured):
        services._pepper()
    monkeypatch.setenv("BALADIYA_VOTER_PEPPER", "short")
    with pytest.raises(ImproperlyConfigured, match="16"):
        services._pepper()
    settings.DEBUG = True  # local demo only: derived fallback, no crash
    monkeypatch.delenv("BALADIYA_VOTER_PEPPER")
    assert len(services._pepper()) == 32


def test_demo_command_runs_every_step(ledger, settings):
    settings.DEBUG = True
    out = StringIO()
    call_command("chain_demo", stdout=out)
    text = out.getvalue()
    assert "UNEXPECTED" not in text and "Demo complete" in text
    for expected in ("NullifierAlreadyUsed", "cannot authorize payments", "SETTLEMENT_CONFIRMED",
                     "consistent=True", "on-chain status REVOKED", "disbursed still 10000.000 TND"):
        assert expected in text, expected


def test_demo_command_refuses_outside_debug(ledger, settings):
    from django.core.management.base import CommandError

    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG"):
        call_command("chain_demo")
