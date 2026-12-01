"""Phase 4 REST Domain APIs tests."""

from datetime import timedelta
from decimal import Decimal
import uuid

from django.contrib.auth import get_user_model
from django.utils import timezone
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import UserRole
from apps.budgeting.models import (
    BudgetEnvelope,
    ContributionType,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalStatus,
)
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    CredentialStatus,
    Municipality,
    ResidencyCredentialRef,
)
from apps.integrations.models import SettlementRecord, SettlementStatus
from apps.works.models import (
    AnomalyEvent,
    AnomalyReviewStatus,
    AnomalySeverity,
    ContractorAssignment,
    InspectionReviewStatus,
    Milestone,
    Tranche,
    TrancheApprovalStatus,
    TranchePaymentStatus,
    WorkProject,
)

User = get_user_model()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def seed_domain(db):
    tunis = Municipality.objects.create(
        code="TN-TUN-01", name="Tunis", governorate="Tunis", worksite_radius_meters=500
    )
    sfax = Municipality.objects.create(
        code="TN-SFX-01", name="Sfax", governorate="Sfax", worksite_radius_meters=500
    )
    cit_tunis = User.objects.create_user(
        username="cit_tunis", password="pw", role=UserRole.COOP_MEMBER, municipality=tunis
    )
    cit_tunis_2 = User.objects.create_user(
        username="cit_tunis_2", password="pw", role=UserRole.COOP_MEMBER, municipality=tunis
    )
    cit_sfax = User.objects.create_user(
        username="cit_sfax", password="pw", role=UserRole.COOP_MEMBER, municipality=sfax
    )
    contractor = User.objects.create_user(
        username="contractor_tunis",
        password="pw",
        role=UserRole.COOP_MEMBER,
        municipality=tunis,
        is_contractor=True,
    )
    auditor_tunis = User.objects.create_user(
        username="aud_tunis", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=tunis
    )
    admin = User.objects.create_user(
        username="nat_admin", password="pw", role=UserRole.NATIONAL_ADMIN
    )
    agent = User.objects.create_user(
        username="agent_svc", password="pw", role=UserRole.AGENT_SERVICE
    )

    envelope = BudgetEnvelope.objects.create(
        municipality=tunis,
        fiscal_year=2026,
        total_amount_tnd=Decimal("100000.000"),
        reserved_amount_tnd=Decimal("20000.000"),
    )
    now = timezone.now()
    open_round = FundingRound.objects.create(
        municipality=tunis,
        budget_envelope=envelope,
        title="Tunis 2026 Round",
        matching_pool_tnd=Decimal("10000.000"),
        budget_cap_tnd=Decimal("20000.000"),
        status=FundingRoundStatus.OPEN,
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=5),
    )
    closed_round = FundingRound.objects.create(
        municipality=tunis,
        budget_envelope=envelope,
        title="Tunis Expired Round",
        matching_pool_tnd=Decimal("5000.000"),
        budget_cap_tnd=Decimal("5000.000"),
        status=FundingRoundStatus.OPEN,
        starts_at=now - timedelta(days=10),
        ends_at=now - timedelta(days=1),
    )
    cred = ResidencyCredentialRef.objects.create(
        user=cit_tunis,
        municipality=tunis,
        credential_commitment_hash="0xcommit123",
        nullifier_hash="0xnull123",
        status=CredentialStatus.ACTIVE,
        issued_at=now - timedelta(days=2),
        expires_at=now + timedelta(days=30),
    )
    return {
        "tunis": tunis,
        "sfax": sfax,
        "cit_tunis": cit_tunis,
        "cit_tunis_2": cit_tunis_2,
        "cit_sfax": cit_sfax,
        "contractor": contractor,
        "auditor_tunis": auditor_tunis,
        "admin": admin,
        "agent": agent,
        "envelope": envelope,
        "open_round": open_round,
        "closed_round": closed_round,
        "cred": cred,
    }


@pytest.mark.django_db
def test_proposal_crud_municipality_enforcement_and_owner_status_guards(api_client, seed_domain):
    tunis = seed_domain["tunis"]
    sfax = seed_domain["sfax"]
    cit_tunis = seed_domain["cit_tunis"]
    cit_tunis_2 = seed_domain["cit_tunis_2"]
    cit_sfax = seed_domain["cit_sfax"]

    api_client.force_authenticate(user=cit_tunis)
    # Even if client spoofs sfax municipality_id and APPROVED status, server enforces Tunis + SUBMITTED.
    resp = api_client.post(
        "/api/v1/proposals/",
        {
            "municipality": str(sfax.id),
            "funding_round": str(seed_domain["open_round"].id),
            "title": "Isla7 el triq fi Bab Bhar",
            "description": "Pavement repair and drainage",
            "language": "DARJA",
            "category": "ROADS",
            "status": ProposalStatus.APPROVED,
        },
        format="json",
    )
    assert resp.status_code == 201
    proposal_id = resp.data["id"]
    assert str(resp.data["municipality"]) == str(tunis.id)
    assert resp.data["status"] == ProposalStatus.SUBMITTED

    # Sfax citizen cannot view Tunis proposal.
    api_client.force_authenticate(user=cit_sfax)
    list_sfax = api_client.get("/api/v1/proposals/")
    assert list_sfax.status_code == 200
    assert list_sfax.data["count"] == 0
    assert api_client.get(f"/api/v1/proposals/{proposal_id}/").status_code == 404

    # Another citizen in Tunis cannot edit someone else's proposal.
    api_client.force_authenticate(user=cit_tunis_2)
    patch_other = api_client.patch(
        f"/api/v1/proposals/{proposal_id}/", {"title": "Hijacked"}, format="json"
    )
    assert patch_other.status_code == 403

    # Owner can edit while SUBMITTED, but once APPROVED cannot edit/delete.
    api_client.force_authenticate(user=cit_tunis)
    assert (
        api_client.patch(
            f"/api/v1/proposals/{proposal_id}/", {"title": "Updated title"}, format="json"
        ).status_code
        == 200
    )
    Proposal.objects.filter(id=proposal_id).update(status=ProposalStatus.APPROVED)
    assert (
        api_client.patch(
            f"/api/v1/proposals/{proposal_id}/", {"title": "Late edit"}, format="json"
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_idempotent_contributions_and_funding_window_rules(api_client, seed_domain):
    cit_tunis = seed_domain["cit_tunis"]
    cit_sfax = seed_domain["cit_sfax"]
    open_round = seed_domain["open_round"]
    closed_round = seed_domain["closed_round"]

    proposal = Proposal.objects.create(
        municipality=seed_domain["tunis"],
        funding_round=open_round,
        submitter=cit_tunis,
        title="LED lights",
        description="Street lighting",
    )

    api_client.force_authenticate(user=cit_tunis)
    payload = {
        "proposal_id": str(proposal.id),
        "idempotency_key": "contrib-idem-001",
        "contribution_type": ContributionType.MONETARY_TND,
        "amount_tnd": "25.000",
        "credential_ref_id": str(seed_domain["cred"].id),
    }
    first = api_client.post(
        f"/api/v1/funding-rounds/{open_round.id}/contributions/", payload, format="json"
    )
    assert first.status_code == 201
    assert first.data["eligibility_status"] == "ELIGIBLE"

    # Exact retry returns 200 without creating a second row.
    replay = api_client.post(
        f"/api/v1/funding-rounds/{open_round.id}/contributions/", payload, format="json"
    )
    assert replay.status_code == 200
    assert replay.data["id"] == first.data["id"]

    # Reusing same idempotency_key with different proposal_id returns 409 Conflict.
    other_proposal = Proposal.objects.create(
        municipality=seed_domain["tunis"],
        funding_round=open_round,
        submitter=cit_tunis,
        title="Park bench",
        description="Benches",
    )
    conflict = api_client.post(
        f"/api/v1/funding-rounds/{open_round.id}/contributions/",
        {**payload, "proposal_id": str(other_proposal.id)},
        format="json",
    )
    assert conflict.status_code == 409

    # Expired window rejected with 400.
    expired = api_client.post(
        f"/api/v1/funding-rounds/{closed_round.id}/contributions/",
        {
            "proposal_id": str(proposal.id),
            "idempotency_key": "contrib-expired",
            "contribution_type": ContributionType.MONETARY_TND,
            "amount_tnd": "10.000",
        },
        format="json",
    )
    assert expired.status_code == 400

    # Cross-municipality citizen cannot access Tunis round (404 from scoped queryset).
    api_client.force_authenticate(user=cit_sfax)
    cross = api_client.post(
        f"/api/v1/funding-rounds/{open_round.id}/contributions/",
        {
            "proposal_id": str(proposal.id),
            "idempotency_key": "contrib-cross",
            "contribution_type": ContributionType.MONETARY_TND,
            "amount_tnd": "10.000",
        },
        format="json",
    )
    assert cross.status_code == 404


@pytest.mark.django_db
def test_inspections_anomalies_approvals_and_settlement_read_endpoints(api_client, seed_domain):
    tunis = seed_domain["tunis"]
    cit_tunis = seed_domain["cit_tunis"]
    contractor = seed_domain["contractor"]
    auditor = seed_domain["auditor_tunis"]
    agent = seed_domain["agent"]

    proposal = Proposal.objects.create(
        municipality=tunis, submitter=cit_tunis, title="Road A", description="Asphalt"
    )
    project = WorkProject.objects.create(
        municipality=tunis,
        proposal=proposal,
        budget_envelope=seed_domain["envelope"],
        title="Road A Works",
        scope_summary="2km asphalt",
        contractor_name="BTP Tunis",
        contractor_user=contractor,
        contract_value_tnd=Decimal("15000.000"),
        worksite_latitude=Decimal("36.806500"),
        worksite_longitude=Decimal("10.181500"),
        worksite_radius_meters=500,
    )
    ContractorAssignment.objects.create(
        project=project, user=contractor, assigned_by=auditor, can_submit_inspections=False
    )
    milestone = Milestone.objects.create(project=project, sequence_number=1, title="Base coat")
    tranche = Tranche.objects.create(
        project=project, milestone=milestone, amount_tnd=Decimal("5000.000")
    )

    # Ordinary citizen cannot submit inspections.
    api_client.force_authenticate(user=cit_tunis)
    event_id = str(uuid.uuid4())
    insp_payload = {
        "event_id": event_id,
        "project_id": str(project.id),
        "milestone_id": str(milestone.id),
        "captured_at": timezone.now().isoformat(),
        "latitude": "36.806600",
        "longitude": "10.181600",
        "gps_accuracy_m": 8.5,
        "progress_percentage": 60,
        "evidence_ref": "s3://evidence/photo1.jpg",
        "evidence_hash": "abc123def",
        "source": "GRPC_STREAM",
    }
    assert api_client.post("/api/v1/inspections/", insp_payload, format="json").status_code == 403

    # AGENT_SERVICE relaying gRPC inspection succeeds and replays idempotently.
    api_client.force_authenticate(user=agent)
    insp_resp = api_client.post("/api/v1/inspections/", insp_payload, format="json")
    assert insp_resp.status_code == 201
    assert insp_resp.data["within_worksite_radius"] is True
    assert insp_resp.data["review_status"] == InspectionReviewStatus.PENDING_REVIEW

    insp_replay = api_client.post("/api/v1/inspections/", insp_payload, format="json")
    assert insp_replay.status_code == 200

    # Far-away GPS packet is automatically FLAGGED.
    far_resp = api_client.post(
        "/api/v1/inspections/",
        {
            **insp_payload,
            "event_id": str(uuid.uuid4()),
            "latitude": "34.740600",
            "longitude": "10.760300",
        },
        format="json",
    )
    assert far_resp.status_code == 201
    assert far_resp.data["within_worksite_radius"] is False
    assert far_resp.data["review_status"] == InspectionReviewStatus.FLAGGED

    # Agent creates AnomalyEvent, cannot review it; Regional Auditor reviews it.
    anom_resp = api_client.post(
        "/api/v1/anomalies/",
        {
            "event_id": str(uuid.uuid4()),
            "project": str(project.id),
            "milestone": str(milestone.id),
            "detector_name": "IsolationForest",
            "detector_version": "v1",
            "anomaly_type": "GEO_DRIFT",
            "score": "0.950000",
            "severity": AnomalySeverity.CRITICAL,
            "explanation": "Coordinates are in Sfax for a Tunis project.",
            "detected_at": timezone.now().isoformat(),
        },
        format="json",
    )
    assert anom_resp.status_code == 201
    anom_id = anom_resp.data["id"]
    assert (
        api_client.post(
            f"/api/v1/anomalies/{anom_id}/review/",
            {"review_status": AnomalyReviewStatus.CONFIRMED_ANOMALY},
            format="json",
        ).status_code
        == 403
    )

    # AGENT_SERVICE and contractor CANNOT approve tranche; Auditor CAN.
    approval_payload = {
        "target_type": ApprovalTargetType.TRANCHE,
        "target_id": str(tranche.id),
        "decision": ApprovalDecision.APPROVED,
        "reason": "Verified on-site works.",
    }
    assert api_client.post("/api/v1/approvals/", approval_payload, format="json").status_code == 403

    api_client.force_authenticate(user=contractor)
    assert api_client.post("/api/v1/approvals/", approval_payload, format="json").status_code == 403

    api_client.force_authenticate(user=auditor)
    rev_resp = api_client.post(
        f"/api/v1/anomalies/{anom_id}/review/",
        {"review_status": AnomalyReviewStatus.CONFIRMED_ANOMALY},
        format="json",
    )
    assert rev_resp.status_code == 200

    # Agent can also persist a Sybil vote anomaly tied only to funding_round (no WorkProject yet).
    api_client.force_authenticate(user=agent)
    sybil_resp = api_client.post(
        "/api/v1/anomalies/",
        {
            "event_id": str(uuid.uuid4()),
            "funding_round": str(seed_domain["open_round"].id),
            "detector_name": "SybilVoteDetector",
            "detector_version": "v1",
            "anomaly_type": "SYBIL_VOTE_BURST",
            "score": "0.930000",
            "severity": AnomalySeverity.HIGH,
            "explanation": "Coordinated burst in funding round.",
            "detected_at": timezone.now().isoformat(),
        },
        format="json",
    )
    assert sybil_resp.status_code == 201
    assert sybil_resp.data["project"] is None
    assert str(sybil_resp.data["municipality"]) == str(tunis.id)

    api_client.force_authenticate(user=auditor)

    appr_resp = api_client.post("/api/v1/approvals/", approval_payload, format="json")
    assert appr_resp.status_code == 201
    tranche.refresh_from_db()
    assert tranche.approval_status == TrancheApprovalStatus.APPROVED
    assert tranche.approved_amount_tnd == Decimal("5000.000")
    # Approval alone does NOT mark tranche SETTLED.
    assert tranche.payment_status == TranchePaymentStatus.UNPAID

    approval_obj = ApprovalRecord.objects.get(id=appr_resp.data["id"])
    settlement = SettlementRecord.objects.create(
        municipality=tunis,
        project=project,
        milestone=milestone,
        tranche=tranche,
        approval_record=approval_obj,
        approved_amount_tnd=Decimal("5000.000"),
        idempotency_key="settle-api-test-1",
        status=SettlementStatus.SETTLEMENT_PENDING,
    )
    settle_resp = api_client.get(f"/api/v1/settlements/{settlement.id}/")
    assert settle_resp.status_code == 200
    assert settle_resp.data["status"] == SettlementStatus.SETTLEMENT_PENDING
