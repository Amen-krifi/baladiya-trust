"""Phase 8 evidence upload, milestone verification, and Web3 receipt consistency tests."""

from datetime import timedelta
from decimal import Decimal
import uuid

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
import pytest
from rest_framework import exceptions
from rest_framework.test import APIClient

from apps.accounts.models import UserRole
from apps.api.services import ConflictAPIException
from apps.budgeting.models import BudgetEnvelope, Proposal, ProposalStatus
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    Municipality,
)
from apps.integrations.contracts import ChainReceiptInput, SettlementRequestInput
from apps.integrations.models import ChainConfirmationStatus, SettlementStatus
from apps.integrations.services import record_verified_chain_receipt, request_settlement
from apps.realtime.consumers import filter_event_for_user
from apps.works.models import (
    ContractorAssignment,
    Inspection,
    InspectionReviewStatus,
    Milestone,
    MilestoneStatus,
    Tranche,
    TrancheApprovalStatus,
    TranchePaymentStatus,
    WorkProject,
)

User = get_user_model()


@pytest.fixture
def chain_fixture(db):
    muni = Municipality.objects.create(code="TN-CH-01", name="Monastir", governorate="Monastir")
    other_muni = Municipality.objects.create(code="TN-CH-02", name="Mahdia", governorate="Mahdia")
    citizen = User.objects.create_user(
        username="ch_cit", password="pw", role=UserRole.COOP_MEMBER, municipality=muni
    )
    contractor = User.objects.create_user(
        username="ch_cont",
        password="pw",
        role=UserRole.COOP_MEMBER,
        municipality=muni,
        is_contractor=True,
    )
    auditor = User.objects.create_user(
        username="ch_aud", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=muni
    )
    agent = User.objects.create_user(
        username="ch_agent", password="pw", role=UserRole.AGENT_SERVICE
    )
    envelope = BudgetEnvelope.objects.create(
        municipality=muni,
        fiscal_year=2026,
        total_amount_tnd=Decimal("50000.000"),
        allocated_amount_tnd=Decimal("10000.000"),
    )
    proposal = Proposal.objects.create(
        municipality=muni,
        submitter=citizen,
        title="Harbor lighting",
        description="Solar lamps",
        status=ProposalStatus.APPROVED,
    )
    project = WorkProject.objects.create(
        municipality=muni,
        proposal=proposal,
        budget_envelope=envelope,
        title="Harbor Solar",
        scope_summary="Scope",
        contractor_name="SolarTech",
        contractor_user=contractor,
        contract_value_tnd=Decimal("10000.000"),
        worksite_latitude=Decimal("35.764300"),
        worksite_longitude=Decimal("10.811300"),
    )
    ContractorAssignment.objects.create(
        project=project, user=contractor, assigned_by=auditor
    )
    milestone = Milestone.objects.create(project=project, sequence_number=1, title="Phase 1")
    tranche = Tranche.objects.create(
        project=project,
        milestone=milestone,
        amount_tnd=Decimal("4000.000"),
        approved_amount_tnd=Decimal("4000.000"),
        approval_status=TrancheApprovalStatus.APPROVED,
        approved_by=auditor,
        approved_at=timezone.now(),
    )
    approval = ApprovalRecord.objects.create(
        municipality=muni,
        target_type=ApprovalTargetType.TRANCHE,
        target_id=tranche.id,
        decision=ApprovalDecision.APPROVED,
        approver=auditor,
        reason="Approved for tranche settlement.",
    )
    return {
        "muni": muni,
        "other_muni": other_muni,
        "citizen": citizen,
        "contractor": contractor,
        "auditor": auditor,
        "agent": agent,
        "envelope": envelope,
        "project": project,
        "milestone": milestone,
        "tranche": tranche,
        "approval": approval,
    }


@pytest.mark.django_db
def test_evidence_upload_validation_and_human_milestone_verification(settings, tmp_path, chain_fixture):
    settings.MEDIA_ROOT = tmp_path
    client = APIClient()
    contractor = chain_fixture["contractor"]
    auditor = chain_fixture["auditor"]
    citizen = chain_fixture["citizen"]
    milestone = chain_fixture["milestone"]
    project = chain_fixture["project"]

    # Regular citizen cannot upload construction evidence.
    client.force_authenticate(user=citizen)
    png_file = SimpleUploadedFile("photo.png", b"\x89PNG\r\n\x1a\nfake", content_type="image/png")
    assert client.post("/api/v1/inspections/upload-evidence/", {"file": png_file}).status_code == 403

    # Disallowed extension (.exe) is rejected for contractor.
    client.force_authenticate(user=contractor)
    bad_file = SimpleUploadedFile("malware.exe", b"MZ...", content_type="application/octet-stream")
    assert client.post("/api/v1/inspections/upload-evidence/", {"file": bad_file}).status_code == 400

    # Oversized file (> MAX_UPLOAD_SIZE_BYTES) is rejected.
    settings.MAX_UPLOAD_SIZE_BYTES = 10
    big_file = SimpleUploadedFile("big.png", b"0123456789012345", content_type="image/png")
    assert client.post("/api/v1/inspections/upload-evidence/", {"file": big_file}).status_code == 400
    settings.MAX_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024

    # Valid image upload succeeds with UUID path + SHA-256 hash (no raw bytes echoed).
    good_file = SimpleUploadedFile("../traversal.png", b"valid-bytes", content_type="image/png")
    up_resp = client.post("/api/v1/inspections/upload-evidence/", {"file": good_file})
    assert up_resp.status_code == 201
    assert up_resp.data["evidence_ref"].startswith("evidence/")
    assert "traversal" not in up_resp.data["evidence_ref"]
    assert len(up_resp.data["evidence_hash"]) == 64

    # Contractor submitting progress leaves milestone in EVIDENCE_SUBMITTED (not VERIFIED).
    prog_resp = client.post(
        f"/api/v1/milestones/{milestone.id}/submit-progress/",
        {"completion_percentage": 100},
        format="json",
    )
    assert prog_resp.status_code == 200
    assert prog_resp.data["status"] == MilestoneStatus.EVIDENCE_SUBMITTED
    # Contractor cannot verify their own milestone.
    assert (
        client.post(
            f"/api/v1/milestones/{milestone.id}/verify/",
            {"status": MilestoneStatus.VERIFIED},
            format="json",
        ).status_code
        == 403
    )

    # Auditor cannot verify milestone until an inspection is ACCEPTED.
    insp = Inspection.objects.create(
        event_id=uuid.uuid4(),
        municipality=chain_fixture["muni"],
        project=project,
        milestone=milestone,
        inspector=auditor,
        captured_at=timezone.now(),
        latitude=Decimal("35.764300"),
        longitude=Decimal("10.811300"),
        within_worksite_radius=True,
        progress_percentage=100,
        evidence_ref=up_resp.data["evidence_ref"],
        evidence_hash=up_resp.data["evidence_hash"],
        review_status=InspectionReviewStatus.PENDING_REVIEW,
    )
    client.force_authenticate(user=auditor)
    assert (
        client.post(
            f"/api/v1/milestones/{milestone.id}/verify/",
            {"status": MilestoneStatus.VERIFIED},
            format="json",
        ).status_code
        == 400
    )

    # Auditor accepts inspection, then verifies milestone.
    rev_resp = client.post(
        f"/api/v1/inspections/{insp.id}/review/",
        {"review_status": InspectionReviewStatus.ACCEPTED, "reason": "Photo matches site."},
        format="json",
    )
    assert rev_resp.status_code == 200
    ver_resp = client.post(
        f"/api/v1/milestones/{milestone.id}/verify/",
        {"status": MilestoneStatus.VERIFIED, "reason": "Inspection accepted."},
        format="json",
    )
    assert ver_resp.status_code == 200
    assert ver_resp.data["status"] == MilestoneStatus.VERIFIED


@pytest.mark.django_db
def test_settlement_non_confirmed_states_retry_and_anti_fake_hash_guards(chain_fixture):
    agent = chain_fixture["agent"]
    tranche = chain_fixture["tranche"]
    approval = chain_fixture["approval"]
    envelope = chain_fixture["envelope"]

    s1 = request_settlement(
        SettlementRequestInput(
            tranche_id=tranche.id,
            approval_record_id=approval.id,
            idempotency_key="chain-retry-1",
            contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
        ),
        actor=agent,
    )
    assert s1.status == SettlementStatus.SETTLEMENT_PENDING

    # Duplicate settlement request while SETTLEMENT_PENDING with new key is blocked.
    with pytest.raises(ConflictAPIException):
        request_settlement(
            SettlementRequestInput(
                tranche_id=tranche.id,
                approval_record_id=approval.id,
                idempotency_key="chain-retry-duplicate",
            ),
            actor=agent,
        )

    # CHAIN_UNAVAILABLE and REVERTED leave disbursed_amount_tnd untouched at 0.000.
    unavail = record_verified_chain_receipt(
        ChainReceiptInput(
            settlement_id=s1.settlement_id,
            network="anvil",
            chain_id=31337,
            contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
            transaction_hash="0xpending001",
            confirmation_status=ChainConfirmationStatus.CHAIN_UNAVAILABLE,
        ),
        actor=agent,
    )
    assert unavail.settlement_status == SettlementStatus.CHAIN_UNAVAILABLE

    reverted = record_verified_chain_receipt(
        ChainReceiptInput(
            settlement_id=s1.settlement_id,
            network="anvil",
            chain_id=31337,
            contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
            transaction_hash="0xreverted001",
            block_number=12,
            transaction_status=0,
            event_name="",
            confirmation_status=ChainConfirmationStatus.REVERTED,
        ),
        actor=agent,
    )
    assert reverted.settlement_status == SettlementStatus.SETTLEMENT_REVERTED
    envelope.refresh_from_db()
    tranche.refresh_from_db()
    assert envelope.disbursed_amount_tnd == Decimal("0.000")
    assert tranche.payment_status == TranchePaymentStatus.REVERTED

    # After REVERTED, a fresh idempotency_key allows retrying settlement.
    s2 = request_settlement(
        SettlementRequestInput(
            tranche_id=tranche.id,
            approval_record_id=approval.id,
            idempotency_key="chain-retry-2",
            contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
        ),
        actor=agent,
    )
    assert s2.status == SettlementStatus.SETTLEMENT_PENDING

    # Zero-hash fake tx rejected from CONFIRMED.
    with pytest.raises(exceptions.ValidationError):
        record_verified_chain_receipt(
            ChainReceiptInput(
                settlement_id=s2.settlement_id,
                network="anvil",
                chain_id=31337,
                contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
                transaction_hash="0x0000000000000000",
                block_number=25,
                transaction_status=1,
                event_name="TrancheSettled",
                confirmation_status=ChainConfirmationStatus.CONFIRMED,
            ),
            actor=agent,
        )

    # Real verified tx confirms once; idempotent replay does not double-disburse.
    for _ in range(2):
        confirmed = record_verified_chain_receipt(
            ChainReceiptInput(
                settlement_id=s2.settlement_id,
                network="anvil",
                chain_id=31337,
                contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
                transaction_hash="0xrealverifiedhash999",
                block_number=25,
                transaction_status=1,
                event_name="TrancheSettled",
                confirmation_status=ChainConfirmationStatus.CONFIRMED,
            ),
            actor=agent,
        )
        assert confirmed.settlement_status == SettlementStatus.SETTLEMENT_CONFIRMED

    envelope.refresh_from_db()
    assert envelope.disbursed_amount_tnd == Decimal("4000.000")

    # Downgrading an already-CONFIRMED settlement is blocked.
    with pytest.raises(ConflictAPIException):
        record_verified_chain_receipt(
            ChainReceiptInput(
                settlement_id=s2.settlement_id,
                network="anvil",
                chain_id=31337,
                contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
                transaction_hash="0xrealverifiedhash999",
                confirmation_status=ChainConfirmationStatus.FAILED,
            ),
            actor=agent,
        )


@pytest.mark.django_db
def test_realtime_event_filter_enforces_municipality_and_role(chain_fixture):
    muni = chain_fixture["muni"]
    other_muni = chain_fixture["other_muni"]
    citizen = chain_fixture["citizen"]
    auditor = chain_fixture["auditor"]

    anomaly_evt = {"event_type": "ANOMALY_RECORDED", "municipality_id": str(muni.id)}
    other_muni_evt = {"event_type": "PROPOSAL_CREATED", "municipality_id": str(other_muni.id)}
    public_evt = {"event_type": "SETTLEMENT_RECEIPT_UPDATED", "municipality_id": str(muni.id)}

    assert filter_event_for_user(citizen, anomaly_evt) is None
    assert filter_event_for_user(auditor, anomaly_evt) == anomaly_evt
    assert filter_event_for_user(auditor, other_muni_evt) is None
    assert filter_event_for_user(citizen, public_evt) == public_evt
