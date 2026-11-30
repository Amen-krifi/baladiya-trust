"""Phase 2 domain model and database constraint tests."""

from datetime import timedelta
from decimal import Decimal
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
import pytest

from apps.accounts.models import UserRole
from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    ContributionType,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalCategory,
    ProposalLanguage,
)
from apps.governance.models import ApprovalDecision, ApprovalRecord, ApprovalTargetType, Municipality
from apps.integrations.models import (
    AgentExecution,
    AgentExecutionStep,
    AgentLoopExecution,
    ChainConfirmationStatus,
    OnChainReceipt,
    OnChainZKReceipt,
    SettlementRecord,
    SettlementStatus,
)
from apps.works.models import (
    AnomalyEvent,
    AnomalySeverity,
    Inspection,
    Milestone,
    Tranche,
    WorkProject,
)

User = get_user_model()


@pytest.mark.django_db
def test_budget_envelope_constraints_enforce_non_negative_and_bounds():
    muni = Municipality.objects.create(code="TN-TUN-01", name="Tunis", governorate="Tunis")
    envelope = BudgetEnvelope.objects.create(
        municipality=muni,
        fiscal_year=2026,
        total_amount_tnd=Decimal("1000.000"),
        reserved_amount_tnd=Decimal("200.000"),
        allocated_amount_tnd=Decimal("500.000"),
        disbursed_amount_tnd=Decimal("100.000"),
    )
    assert envelope.remaining_amount_tnd == Decimal("300.000")
    assert envelope.unpaid_committed_tnd == Decimal("400.000")

    with pytest.raises(IntegrityError), transaction.atomic():
        BudgetEnvelope.objects.create(
            municipality=muni,
            fiscal_year=2027,
            total_amount_tnd=Decimal("100.000"),
            reserved_amount_tnd=Decimal("60.000"),
            allocated_amount_tnd=Decimal("50.000"),
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        BudgetEnvelope.objects.create(
            municipality=muni,
            fiscal_year=2028,
            total_amount_tnd=Decimal("100.000"),
            allocated_amount_tnd=Decimal("50.000"),
            disbursed_amount_tnd=Decimal("60.000"),
        )


@pytest.mark.django_db
def test_contribution_uniqueness_and_idempotency_constraints():
    muni = Municipality.objects.create(code="TN-SFX-01", name="Sfax", governorate="Sfax")
    citizen = User.objects.create_user(
        username="citizen_sfax",
        password="test-password-123",
        role=UserRole.COOP_MEMBER,
        municipality=muni,
    )
    envelope = BudgetEnvelope.objects.create(
        municipality=muni,
        fiscal_year=2026,
        total_amount_tnd=Decimal("50000.000"),
    )
    now = timezone.now()
    round_obj = FundingRound.objects.create(
        municipality=muni,
        budget_envelope=envelope,
        title="2026 Roads Round",
        matching_pool_tnd=Decimal("10000.000"),
        budget_cap_tnd=Decimal("20000.000"),
        status=FundingRoundStatus.OPEN,
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=10),
    )
    proposal = Proposal.objects.create(
        municipality=muni,
        funding_round=round_obj,
        submitter=citizen,
        title="Taslih tariq el madina",
        description="Repair street lighting and asphalt",
        language=ProposalLanguage.DARJA,
        category=ProposalCategory.ROADS,
        estimated_cost_tnd=Decimal("8500.500"),
    )
    Contribution.objects.create(
        funding_round=round_obj,
        proposal=proposal,
        participant=citizen,
        nullifier_hash="nullifier-abc",
        idempotency_key="idem-1",
        contribution_type=ContributionType.MONETARY_TND,
        amount_tnd=Decimal("15.000"),
    )

    with pytest.raises(IntegrityError):
        Contribution.objects.create(
            funding_round=round_obj,
            proposal=proposal,
            participant=citizen,
            nullifier_hash="nullifier-xyz",
            idempotency_key="idem-2",
            contribution_type=ContributionType.MONETARY_TND,
            amount_tnd=Decimal("10.000"),
        )


@pytest.mark.django_db
def test_work_project_milestone_tranche_inspection_anomaly_and_settlement_relations():
    muni = Municipality.objects.create(code="TN-SOU-01", name="Sousse", governorate="Sousse")
    citizen = User.objects.create_user(
        username="citizen_sousse",
        password="test-password-123",
        role=UserRole.COOP_MEMBER,
        municipality=muni,
    )
    auditor = User.objects.create_user(
        username="auditor_sousse",
        password="test-password-123",
        role=UserRole.REGIONAL_AUDITOR,
        municipality=muni,
    )
    envelope = BudgetEnvelope.objects.create(
        municipality=muni,
        fiscal_year=2026,
        total_amount_tnd=Decimal("100000.000"),
        allocated_amount_tnd=Decimal("25000.000"),
    )
    proposal = Proposal.objects.create(
        municipality=muni,
        submitter=citizen,
        title="Eclairage public Sousse",
        description="Solar street lamps",
        language=ProposalLanguage.FRENCH,
        category=ProposalCategory.LIGHTING,
    )
    project = WorkProject.objects.create(
        municipality=muni,
        proposal=proposal,
        budget_envelope=envelope,
        title="Sousse Solar Lighting",
        scope_summary="Install 40 solar poles",
        contractor_name="Ste Lumiere SARL",
        contract_value_tnd=Decimal("25000.000"),
        worksite_latitude=Decimal("35.825600"),
        worksite_longitude=Decimal("10.608400"),
    )
    milestone = Milestone.objects.create(
        project=project,
        sequence_number=1,
        title="Pole foundations",
        completion_percentage=50,
    )
    tranche = Tranche.objects.create(
        project=project,
        milestone=milestone,
        amount_tnd=Decimal("10000.000"),
    )
    inspection = Inspection.objects.create(
        event_id=uuid.uuid4(),
        municipality=muni,
        project=project,
        milestone=milestone,
        inspector=auditor,
        captured_at=timezone.now(),
        latitude=Decimal("35.825700"),
        longitude=Decimal("10.608500"),
        progress_percentage=50,
        evidence_ref="s3://evidence/insp-1.jpg",
        evidence_hash="deadbeef",
    )
    anomaly = AnomalyEvent.objects.create(
        event_id=uuid.uuid4(),
        municipality=muni,
        project=project,
        milestone=milestone,
        inspection=inspection,
        detector_name="IsolationForest",
        detector_version="v1",
        anomaly_type="GEO_DRIFT",
        score=Decimal("0.912345"),
        severity=AnomalySeverity.HIGH,
        explanation="Reported coordinates exceed worksite tolerance.",
        detected_at=timezone.now(),
    )
    exec_obj = AgentExecution.objects.create(
        thread_id="thread-001",
        municipality=muni,
        trigger_type="INSPECTION_INGESTED",
        target_type="WORK_PROJECT",
        target_id=project.id,
    )
    AgentExecutionStep.objects.create(
        execution=exec_obj,
        step_index=1,
        node_name="anomaly_triage",
        tool_or_skill_name="BaladiyaTreasuryMCP",
    )
    approval = ApprovalRecord.objects.create(
        municipality=muni,
        target_type=ApprovalTargetType.TRANCHE,
        target_id=tranche.id,
        decision=ApprovalDecision.APPROVED,
        approver=auditor,
        reason="Milestone 1 verified.",
    )
    settlement = SettlementRecord.objects.create(
        municipality=muni,
        project=project,
        milestone=milestone,
        tranche=tranche,
        approval_record=approval,
        approved_amount_tnd=Decimal("10000.000"),
        idempotency_key="settle-1",
        status=SettlementStatus.SETTLEMENT_PENDING,
    )
    receipt = OnChainReceipt.objects.create(
        settlement=settlement,
        network="anvil",
        chain_id=31337,
        contract_address="0x1111111111111111111111111111111111111111",
        transaction_hash="0xabc123",
        confirmation_status=ChainConfirmationStatus.PENDING,
    )

    assert anomaly.inspection == inspection
    assert exec_obj.steps.count() == 1
    assert receipt.settlement == settlement


@pytest.mark.django_db
def test_sybil_round_anomaly_waste_category_model_aliases_and_approval_guard():
    assert AgentLoopExecution is AgentExecution
    assert OnChainZKReceipt is OnChainReceipt
    assert "WASTE_COLLECTION" in ProposalCategory.values

    muni = Municipality.objects.create(code="TN-BIZ-01", name="Bizerte", governorate="Bizerte")
    citizen = User.objects.create_user(
        username="cit_biz", password="pw", role=UserRole.COOP_MEMBER, municipality=muni
    )
    agent = User.objects.create_user(
        username="agent_biz", password="pw", role=UserRole.AGENT_SERVICE
    )
    envelope = BudgetEnvelope.objects.create(
        municipality=muni, fiscal_year=2026, total_amount_tnd=Decimal("50000.000")
    )
    now = timezone.now()
    round_obj = FundingRound.objects.create(
        municipality=muni,
        budget_envelope=envelope,
        title="Bizerte 2026",
        matching_pool_tnd=Decimal("10000.000"),
        budget_cap_tnd=Decimal("15000.000"),
        status=FundingRoundStatus.OPEN,
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=5),
    )
    waste_prop = Proposal.objects.create(
        municipality=muni,
        funding_round=round_obj,
        submitter=citizen,
        title="Collecte zibla fi hay el matir",
        description="Waste collection bins",
        category=ProposalCategory.WASTE_COLLECTION,
    )
    assert waste_prop.category == ProposalCategory.WASTE_COLLECTION

    # Sybil vote anomaly during funding round (no WorkProject yet).
    sybil = AnomalyEvent.objects.create(
        event_id=uuid.uuid4(),
        municipality=muni,
        project=None,
        funding_round=round_obj,
        detector_name="SybilVoteGuard",
        detector_version="v1",
        anomaly_type="SYBIL_CLUSTER_VOTE",
        score=Decimal("0.940000"),
        severity=AnomalySeverity.HIGH,
        explanation="Burst contributions from correlated accounts.",
        detected_at=now,
    )
    assert sybil.project is None
    assert sybil.funding_round == round_obj

    # DB constraint forbids AnomalyEvent with both project=None and funding_round=None.
    with pytest.raises(IntegrityError), transaction.atomic():
        AnomalyEvent.objects.create(
            event_id=uuid.uuid4(),
            municipality=muni,
            project=None,
            funding_round=None,
            detector_name="SybilVoteGuard",
            detector_version="v1",
            anomaly_type="ORPHAN",
            score=Decimal("0.500000"),
            severity=AnomalySeverity.LOW,
            explanation="Invalid orphan anomaly.",
            detected_at=now,
        )

    # ApprovalRecord model clean() blocks AGENT_SERVICE and COOP_MEMBER.
    for non_approver in (agent, citizen):
        rec = ApprovalRecord(
            municipality=muni,
            target_type=ApprovalTargetType.PROPOSAL,
            target_id=waste_prop.id,
            decision=ApprovalDecision.APPROVED,
            approver=non_approver,
            reason="Attempted non-human or citizen approval.",
        )
        with pytest.raises(ValidationError):
            rec.full_clean()
