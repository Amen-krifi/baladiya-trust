"""Phase 6 shared service contracts & cross-module integration tests."""

from datetime import timedelta
from decimal import Decimal
import uuid

from django.contrib.auth import get_user_model
from django.utils import timezone
import pytest
from rest_framework import exceptions

from apps.accounts.models import UserRole
from apps.budgeting.models import BudgetEnvelope, FundingRound, FundingRoundStatus, Proposal
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    Municipality,
)
from apps.integrations.contracts import (
    AgentStepInput,
    AnomalyResultInput,
    ChainReceiptInput,
    CompleteAgentExecutionInput,
    CreateProposalInput,
    InspectionPacketInput,
    SettlementRequestInput,
    StartAgentExecutionInput,
)
from apps.integrations.models import (
    AgentApprovalState,
    AgentExecutionStatus,
    ChainConfirmationStatus,
    SettlementStatus,
)
from apps.integrations.services import (
    complete_agent_execution,
    create_proposal,
    get_municipal_context,
    record_agent_step,
    record_anomaly,
    record_inspection,
    record_verified_chain_receipt,
    register_domain_event_subscriber,
    request_settlement,
    start_agent_execution,
    unregister_domain_event_subscriber,
)
from apps.works.models import (
    AnomalySeverity,
    Milestone,
    Tranche,
    TrancheApprovalStatus,
    TranchePaymentStatus,
    WorkProject,
)

User = get_user_model()


@pytest.mark.django_db
def test_shared_services_end_to_end_contracts_and_pii_redaction():
    events = []
    register_domain_event_subscriber(events.append)
    try:
        tunis = Municipality.objects.create(
            code="TN-SVC-01", name="Tunis", governorate="Tunis", worksite_radius_meters=500
        )
        sfax = Municipality.objects.create(
            code="TN-SVC-02", name="Sfax", governorate="Sfax", worksite_radius_meters=500
        )
        citizen = User.objects.create_user(
            username="svc_cit", password="pw", role=UserRole.COOP_MEMBER, municipality=tunis
        )
        auditor = User.objects.create_user(
            username="svc_aud", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=tunis
        )
        agent = User.objects.create_user(
            username="svc_agent", password="pw", role=UserRole.AGENT_SERVICE
        )
        envelope = BudgetEnvelope.objects.create(
            municipality=tunis,
            fiscal_year=2026,
            total_amount_tnd=Decimal("100000.000"),
            allocated_amount_tnd=Decimal("20000.000"),
        )
        now = timezone.now()
        round_obj = FundingRound.objects.create(
            municipality=tunis,
            budget_envelope=envelope,
            title="Round 1",
            matching_pool_tnd=Decimal("10000.000"),
            budget_cap_tnd=Decimal("15000.000"),
            status=FundingRoundStatus.OPEN,
            starts_at=now - timedelta(days=1),
            ends_at=now + timedelta(days=5),
        )

        # 1. create_proposal + get_municipal_context
        prop_dto = create_proposal(
            CreateProposalInput(
                municipality_id=tunis.id,
                funding_round_id=round_obj.id,
                title="Zibla bins in Ariana",
                description="Install 30 recycling bins",
                language="DARJA",
                category="WASTE_COLLECTION",
            ),
            actor=citizen,
        )
        ctx = get_municipal_context(tunis.id, citizen)
        assert ctx.code == "TN-SVC-01"
        assert len(ctx.active_funding_rounds) == 1

        with pytest.raises(exceptions.PermissionDenied):
            get_municipal_context(sfax.id, citizen)

        # 2. Project, Milestone, Tranche + record_inspection (D -> A)
        prop_obj = Proposal.objects.get(id=prop_dto.id)
        project = WorkProject.objects.create(
            municipality=tunis,
            proposal=prop_obj,
            budget_envelope=envelope,
            title="Waste Bins Project",
            scope_summary="30 bins",
            contractor_name="EcoTN",
            contract_value_tnd=Decimal("20000.000"),
            worksite_latitude=Decimal("36.800000"),
            worksite_longitude=Decimal("10.180000"),
        )
        milestone = Milestone.objects.create(project=project, sequence_number=1, title="Delivery")
        tranche = Tranche.objects.create(
            project=project,
            milestone=milestone,
            amount_tnd=Decimal("8000.000"),
            approved_amount_tnd=Decimal("8000.000"),
            approval_status=TrancheApprovalStatus.APPROVED,
            approved_by=auditor,
            approved_at=now,
        )

        insp_dto = record_inspection(
            InspectionPacketInput(
                event_id=uuid.uuid4(),
                municipality_id=tunis.id,
                project_id=project.id,
                milestone_id=milestone.id,
                inspector_service_id="grpc-sim-01",
                captured_at=now,
                latitude=Decimal("36.800100"),
                longitude=Decimal("10.180100"),
                gps_accuracy_m=5.0,
                progress_percentage=100,
                evidence_ref="s3://evidence/bin-1.jpg",
                evidence_hash="0xabcdef1234",
            ),
            actor=agent,
        )
        assert insp_dto.within_worksite_radius is True

        # 3. record_anomaly (B -> A) strips PII keys
        anom_dto = record_anomaly(
            AnomalyResultInput(
                event_id=uuid.uuid4(),
                funding_round_id=round_obj.id,
                detector_name="SybilGuard",
                detector_version="v1",
                anomaly_type="SYBIL_BURST",
                score=Decimal("0.880000"),
                severity=AnomalySeverity.HIGH,
                features_summary={"burst_rate": 12, "national_id": "09876543"},
                explanation="Unusual burst",
                detected_at=now,
            ),
            actor=agent,
        )
        assert anom_dto.project_id is None
        from apps.works.models import AnomalyEvent

        assert AnomalyEvent.objects.get(id=anom_dto.anomaly_id).features_summary["national_id"] == "[REDACTED]"

        # 4. AgentExecution + step + complete
        exec_dto = start_agent_execution(
            StartAgentExecutionInput(
                thread_id="lg-thread-1",
                municipality_id=tunis.id,
                trigger_type="SYBIL_CHECK",
                target_type="FUNDING_ROUND",
                target_id=round_obj.id,
            ),
            actor=agent,
        )
        assert exec_dto.approval_state == AgentApprovalState.PENDING_HUMAN
        step_dto = record_agent_step(
            AgentStepInput(
                agent_execution_id=exec_dto.agent_execution_id,
                step_index=1,
                node_name="cluster_and_qf",
                tool_or_skill_name="QuadraticFundingMathSkill",
            ),
            actor=agent,
        )
        assert step_dto.step_index == 1
        done_dto = complete_agent_execution(
            CompleteAgentExecutionInput(
                agent_execution_id=exec_dto.agent_execution_id,
                status=AgentExecutionStatus.WAITING_HUMAN,
                recommendation={"action": "ESCALATE"},
            ),
            actor=agent,
        )
        assert done_dto.status == AgentExecutionStatus.WAITING_HUMAN

        # 5. request_settlement + record_verified_chain_receipt (C -> A)
        approval = ApprovalRecord.objects.create(
            municipality=tunis,
            target_type=ApprovalTargetType.TRANCHE,
            target_id=tranche.id,
            decision=ApprovalDecision.APPROVED,
            approver=auditor,
            reason="Verified bins delivered.",
        )
        settle_dto = request_settlement(
            SettlementRequestInput(
                tranche_id=tranche.id,
                approval_record_id=approval.id,
                idempotency_key="svc-settle-1",
                contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
            ),
            actor=agent,
        )
        assert settle_dto.status == SettlementStatus.SETTLEMENT_PENDING

        # Cannot mark CONFIRMED if transaction_status == 0 or event_name missing.
        with pytest.raises(exceptions.ValidationError):
            record_verified_chain_receipt(
                ChainReceiptInput(
                    settlement_id=settle_dto.settlement_id,
                    network="anvil",
                    chain_id=31337,
                    contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
                    transaction_hash="0xbadconfirmed",
                    block_number=10,
                    transaction_status=0,
                    event_name="TrancheSettled",
                    confirmation_status=ChainConfirmationStatus.CONFIRMED,
                ),
                actor=agent,
            )

        # Verified confirmation updates settlement, tranche, and budget disbursed_amount_tnd.
        receipt_dto = record_verified_chain_receipt(
            ChainReceiptInput(
                settlement_id=settle_dto.settlement_id,
                network="anvil",
                chain_id=31337,
                contract_address="0x5FbDB2315678afecb367f032d93F642f64180aa3",
                transaction_hash="0xverifiedtx123",
                block_number=42,
                transaction_status=1,
                event_name="TrancheSettled",
                confirmation_status=ChainConfirmationStatus.CONFIRMED,
            ),
            actor=agent,
        )
        assert receipt_dto.settlement_status == SettlementStatus.SETTLEMENT_CONFIRMED

        envelope.refresh_from_db()
        tranche.refresh_from_db()
        assert envelope.disbursed_amount_tnd == Decimal("8000.000")
        assert tranche.payment_status == TranchePaymentStatus.SETTLED
        assert tranche.settled_amount_tnd == Decimal("8000.000")
        assert len(events) >= 4
    finally:
        unregister_domain_event_subscriber(events.append)
