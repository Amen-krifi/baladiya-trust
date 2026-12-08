"""Backend side of the dashboard journeys that need no blockchain: public projects, proposal submission
and review, and who may do what."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User, UserRole
from apps.budgeting.models import BudgetEnvelope, FundingRound, FundingRoundStatus, Proposal
from apps.governance.models import Municipality
from apps.works.models import Milestone, Tranche, WorkProject

pytestmark = pytest.mark.django_db


def _user(name, role, muni):
    return User.objects.create_user(username=name, password="test-password-123", role=role, municipality=muni,
                                    email=f"{name}@example.test")


def client(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


@pytest.fixture
def town():
    now = timezone.now()
    muni = Municipality.objects.create(code="TN-TUN-01", name="Tunis", governorate="Tunis")
    other = Municipality.objects.create(code="TN-SFX-01", name="Sfax", governorate="Sfax")
    env = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026, total_amount_tnd=Decimal("500000.000"))
    rnd = FundingRound.objects.create(municipality=muni, budget_envelope=env, title="Round", status=FundingRoundStatus.OPEN,
                                      matching_pool_tnd=Decimal("1000.000"), budget_cap_tnd=Decimal("50000.000"),
                                      starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=10))
    citizen = _user("citizen", UserRole.COOP_MEMBER, muni)
    proposal = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizen, title="Old",
                                       description="Existing proposal")
    project = WorkProject.objects.create(
        municipality=muni, proposal=proposal, budget_envelope=env, title="Road", scope_summary="400 m2",
        contractor_name="Voirie SARL", contract_value_tnd=Decimal("20000.000"),
        worksite_latitude=Decimal("36.8"), worksite_longitude=Decimal("10.18"))
    ms = Milestone.objects.create(project=project, sequence_number=1, title="Prep", completion_percentage=50)
    Tranche.objects.create(project=project, milestone=ms, amount_tnd=Decimal("5000.000"),
                           settled_amount_tnd=Decimal("5000.000"))
    return {"muni": muni, "other": other, "round": rnd, "citizen": citizen, "project": project,
            "auditor": _user("auditor", UserRole.REGIONAL_AUDITOR, muni),
            "foreign_auditor": _user("auditor_sfax", UserRole.REGIONAL_AUDITOR, other)}


def test_visitor_browses_public_projects_without_personal_data(town):
    resp = client().get("/api/v1/public/projects/")
    assert resp.status_code == 200 and len(resp.data) == 1
    row = resp.data[0]
    assert row["title"] == "Road" and row["municipality_name"] == "Tunis"
    assert row["settled_tnd"] == "5000.000" and row["progress_percentage"] == 50.0
    assert not {"worksite_latitude", "worksite_longitude", "contractor_user", "proposal"} & set(row)
    assert client().get("/api/v1/projects/").status_code == 401  # the full API still needs a login


def test_citizen_submits_and_reviewer_decides(town):
    created = client(town["citizen"]).post("/api/v1/proposals/", {
        "title": "Lights on the main street", "description": "The street is dark at night.",
        "category": "LIGHTING", "language": "FRENCH", "funding_round": str(town["round"].id)}, format="json")
    assert created.status_code == 201 and created.data["status"] == "SUBMITTED"
    mine = client(town["citizen"]).get("/api/v1/proposals/").data
    rows = mine["results"] if isinstance(mine, dict) else mine
    assert any(r["id"] == created.data["id"] and r["submitter_id"] == str(town["citizen"].id) for r in rows)

    decision = {"target_type": "PROPOSAL", "target_id": created.data["id"], "decision": "APPROVED",
                "reason": "Clear need, cheap"}
    assert client(town["citizen"]).post("/api/v1/approvals/", decision, format="json").status_code == 403
    assert client(town["foreign_auditor"]).post("/api/v1/approvals/", decision, format="json").status_code == 403
    assert client(town["auditor"]).post("/api/v1/approvals/", decision, format="json").status_code == 201
    assert Proposal.objects.get(id=created.data["id"]).status == "APPROVED"


def test_citizen_cannot_reach_restricted_actions(town):
    c = client(town["citizen"])
    assert c.get("/api/v1/anomalies/").status_code == 403
    assert c.get("/api/v1/approvals/").status_code == 403
    assert c.post(f"/api/v1/funding-rounds/{town['round'].id}/calculate-qf/").status_code == 403
    assert c.post("/api/v1/chain/settlements/", {"tranche_id": str(town["project"].tranches.first().id)},
                  format="json").status_code == 403
    assert c.post("/api/v1/chain/credentials/", {"username": "citizen", "verifier_reference": "me-myself"},
                  format="json").status_code == 403


def test_calculate_qf_without_eligible_contributions_is_explained(town):
    resp = client(town["auditor"]).post(f"/api/v1/funding-rounds/{town['round'].id}/calculate-qf/")
    assert resp.status_code == 400 and "nothing to calculate" in str(resp.data)
