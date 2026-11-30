"""
Shared typed application-service layer for Persons B, C, and D.

All cross-module writes validate permissions, municipal scope, idempotency,
and financial/state invariants instead of mutating database tables directly.
"""

from datetime import timedelta
from decimal import Decimal
import logging
import re
from typing import Callable
import uuid

from django.db import transaction
from django.utils import timezone
from rest_framework import exceptions

from apps.accounts.models import UserRole
from apps.accounts.permissions import user_can_access_municipality
from apps.api.services import ConflictAPIException, ingest_inspection_packet
from apps.budgeting.models import (
    BudgetEnvelope,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalStatus,
)
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    AuditEvent,
    Municipality,
)
from apps.integrations.contracts import (
    AgentExecutionDTO,
    AgentStepDTO,
    AgentStepInput,
    AnomalyEventDTO,
    AnomalyResultInput,
    BudgetEnvelopeSummaryDTO,
    ChainReceiptInput,
    CompleteAgentExecutionInput,
    CreateProposalInput,
    DomainEventDTO,
    FundingRoundSummaryDTO,
    InspectionPacketInput,
    InspectionResultDTO,
    MunicipalContextDTO,
    OnChainReceiptDTO,
    ProposalDTO,
    SettlementRecordDTO,
    SettlementRequestInput,
    StartAgentExecutionInput,
    sanitize_non_pii_dict,
)
from apps.integrations.models import (
    AgentApprovalState,
    AgentExecution,
    AgentExecutionStatus,
    AgentExecutionStep,
    ChainConfirmationStatus,
    OnChainReceipt,
    SettlementRecord,
    SettlementStatus,
)
from apps.works.models import (
    AnomalyEvent,
    AnomalyReviewStatus,
    ContractorAssignment,
    Tranche,
    TrancheApprovalStatus,
    TranchePaymentStatus,
    WorkProject,
)

logger = logging.getLogger("baladiya.integrations")

_EVENT_SUBSCRIBERS: list[Callable[[DomainEventDTO], None]] = []


def register_domain_event_subscriber(callback: Callable[[DomainEventDTO], None]) -> None:
    """Register an in-process listener (e.g. Person D SSE/Channels bridge)."""
    if callback not in _EVENT_SUBSCRIBERS:
        _EVENT_SUBSCRIBERS.append(callback)


def unregister_domain_event_subscriber(callback: Callable[[DomainEventDTO], None]) -> None:
    if callback in _EVENT_SUBSCRIBERS:
        _EVENT_SUBSCRIBERS.remove(callback)


def publish_domain_event(event: DomainEventDTO) -> DomainEventDTO:
    """Sanitize and publish a safe domain event for Person D's live dashboard/streams."""
    safe_event = event.model_copy(update={"payload": sanitize_non_pii_dict(event.payload)})
    logger.info(
        "domain_event=%s entity=%s:%s municipality=%s correlation_id=%s",
        safe_event.event_type,
        safe_event.entity_type,
        safe_event.entity_id,
        safe_event.municipality_id,
        safe_event.correlation_id,
    )
    for subscriber in list(_EVENT_SUBSCRIBERS):
        subscriber(safe_event)
    return safe_event


def _require_actor(actor, allowed_roles: tuple[str, ...]) -> None:
    if not actor or not actor.is_authenticated or actor.role not in allowed_roles:
        raise exceptions.PermissionDenied(
            f"Actor role not permitted for this service operation (allowed: {allowed_roles})."
        )


def create_proposal(data: CreateProposalInput, actor) -> ProposalDTO:
    """Create a validated Proposal on behalf of an authenticated actor."""
    if not actor or not actor.is_authenticated:
        raise exceptions.PermissionDenied("Authentication required.")
    if not user_can_access_municipality(actor, data.municipality_id):
        raise exceptions.PermissionDenied("Cross-municipality proposal creation is forbidden.")

    with transaction.atomic():
        municipality = Municipality.objects.get(id=data.municipality_id, is_active=True)
        funding_round = None
        if data.funding_round_id is not None:
            funding_round = FundingRound.objects.get(id=data.funding_round_id)
            if funding_round.municipality_id != municipality.id:
                raise exceptions.ValidationError(
                    {"funding_round_id": "Funding round belongs to a different municipality."}
                )

        proposal = Proposal.objects.create(
            municipality=municipality,
            funding_round=funding_round,
            submitter=actor,
            title=data.title,
            description=data.description,
            language=data.language,
            category=data.category,
            worksite_latitude=data.worksite_latitude,
            worksite_longitude=data.worksite_longitude,
            worksite_label=data.worksite_label,
            evidence_refs=data.evidence_refs,
            status=ProposalStatus.SUBMITTED,
        )
        AuditEvent.objects.create(
            municipality=municipality,
            actor=actor,
            actor_role=actor.role,
            action="SERVICE_PROPOSAL_CREATED",
            target_type="PROPOSAL",
            target_id=str(proposal.id),
            after_state={"title": proposal.title, "category": proposal.category},
        )

    publish_domain_event(
        DomainEventDTO(
            event_type="PROPOSAL_CREATED",
            municipality_id=municipality.id,
            entity_type="PROPOSAL",
            entity_id=proposal.id,
            payload={"category": proposal.category, "status": proposal.status},
            emitted_at=timezone.now(),
        )
    )
    return ProposalDTO(
        id=proposal.id,
        municipality_id=proposal.municipality_id,
        funding_round_id=proposal.funding_round_id,
        submitter_id=proposal.submitter_id,
        title=proposal.title,
        language=proposal.language,
        category=proposal.category,
        estimated_cost_tnd=proposal.estimated_cost_tnd,
        status=proposal.status,
        created_at=proposal.created_at,
    )


def get_municipal_context(municipality_id: uuid.UUID, actor) -> MunicipalContextDTO:
    """Return authorized municipal budget and funding-round context for B/C/D."""
    if not actor or not actor.is_authenticated:
        raise exceptions.PermissionDenied("Authentication required.")
    if actor.role != UserRole.AGENT_SERVICE and not user_can_access_municipality(
        actor, municipality_id
    ):
        raise exceptions.PermissionDenied("Cross-municipality context access is forbidden.")

    muni = Municipality.objects.get(id=municipality_id, is_active=True)
    envelopes = BudgetEnvelope.objects.filter(municipality=muni).order_by("-fiscal_year")
    rounds = FundingRound.objects.filter(
        municipality=muni,
        status__in=[FundingRoundStatus.OPEN, FundingRoundStatus.CALCULATED],
    ).order_by("-starts_at")

    return MunicipalContextDTO(
        municipality_id=muni.id,
        code=muni.code,
        name=muni.name,
        governorate=muni.governorate,
        worksite_radius_meters=muni.worksite_radius_meters,
        budget_envelopes=[
            BudgetEnvelopeSummaryDTO(
                id=e.id,
                fiscal_year=e.fiscal_year,
                total_amount_tnd=e.total_amount_tnd,
                reserved_amount_tnd=e.reserved_amount_tnd,
                allocated_amount_tnd=e.allocated_amount_tnd,
                disbursed_amount_tnd=e.disbursed_amount_tnd,
                remaining_amount_tnd=e.remaining_amount_tnd,
            )
            for e in envelopes
        ],
        active_funding_rounds=[
            FundingRoundSummaryDTO(
                id=r.id,
                title=r.title,
                status=r.status,
                matching_pool_tnd=r.matching_pool_tnd,
                budget_cap_tnd=r.budget_cap_tnd,
                formula_version=r.formula_version,
                starts_at=r.starts_at,
                ends_at=r.ends_at,
            )
            for r in rounds
        ],
    )


def record_inspection(packet: InspectionPacketInput, actor=None) -> InspectionResultDTO:
    """
    Validate and persist a gRPC or REST inspection packet via the shared service boundary.

    Verifies municipality match, timestamp sanity, and authorization before storage.
    """
    if actor is None:
        raise exceptions.PermissionDenied("Authenticated actor or AGENT_SERVICE required.")

    project = WorkProject.objects.get(id=packet.project_id)
    if project.municipality_id != packet.municipality_id:
        raise exceptions.ValidationError(
            {"municipality_id": "Inspection municipality_id does not match project municipality."}
        )

    now = timezone.now()
    if packet.captured_at > now + timedelta(minutes=5):
        raise exceptions.ValidationError(
            {"captured_at": "Inspection captured_at timestamp cannot be in the future."}
        )

    allowed = actor.role in (
        UserRole.REGIONAL_AUDITOR,
        UserRole.NATIONAL_ADMIN,
        UserRole.AGENT_SERVICE,
    )
    if not allowed and actor.is_contractor:
        allowed = ContractorAssignment.objects.filter(
            project_id=project.id,
            user=actor,
            can_submit_inspections=True,
            is_active=True,
        ).exists()
    if not allowed:
        raise exceptions.PermissionDenied("Actor is not authorized to record inspections.")

    inspection, created = ingest_inspection_packet(
        event_id=packet.event_id,
        project_id=packet.project_id,
        milestone_id=packet.milestone_id,
        captured_at=packet.captured_at,
        latitude=packet.latitude,
        longitude=packet.longitude,
        gps_accuracy_m=packet.gps_accuracy_m,
        progress_percentage=packet.progress_percentage,
        evidence_ref=packet.evidence_ref,
        evidence_hash=packet.evidence_hash,
        source=packet.source,
        actor=actor,
        inspector_service_id=packet.inspector_service_id,
    )

    if created:
        publish_domain_event(
            DomainEventDTO(
                event_type="INSPECTION_RECORDED",
                municipality_id=inspection.municipality_id,
                entity_type="INSPECTION",
                entity_id=inspection.id,
                payload={
                    "project_id": str(inspection.project_id),
                    "within_worksite_radius": inspection.within_worksite_radius,
                    "progress_percentage": inspection.progress_percentage,
                    "review_status": inspection.review_status,
                },
                emitted_at=timezone.now(),
            )
        )

    return InspectionResultDTO(
        inspection_id=inspection.id,
        event_id=inspection.event_id,
        municipality_id=inspection.municipality_id,
        project_id=inspection.project_id,
        milestone_id=inspection.milestone_id,
        distance_to_worksite_m=inspection.distance_to_worksite_m,
        within_worksite_radius=inspection.within_worksite_radius,
        progress_percentage=inspection.progress_percentage,
        review_status=inspection.review_status,
        created=created,
    )


def record_anomaly(event: AnomalyResultInput, actor) -> AnomalyEventDTO:
    """Persist an ML or Sybil anomaly produced by Person B (idempotent by event_id)."""
    _require_actor(
        actor,
        (UserRole.AGENT_SERVICE, UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN),
    )
    if event.project_id is None and event.funding_round_id is None:
        raise exceptions.ValidationError(
            "AnomalyEvent requires at least one of project_id or funding_round_id."
        )

    with transaction.atomic():
        existing = AnomalyEvent.objects.filter(event_id=event.event_id).first()
        if existing is not None:
            if (
                existing.project_id == event.project_id
                and existing.funding_round_id == event.funding_round_id
            ):
                return AnomalyEventDTO(
                    anomaly_id=existing.id,
                    event_id=existing.event_id,
                    municipality_id=existing.municipality_id,
                    project_id=existing.project_id,
                    milestone_id=existing.milestone_id,
                    funding_round_id=existing.funding_round_id,
                    detector_name=existing.detector_name,
                    detector_version=existing.detector_version,
                    anomaly_type=existing.anomaly_type,
                    score=existing.score,
                    severity=existing.severity,
                    review_status=existing.review_status,
                    detected_at=existing.detected_at,
                    created=False,
                )
            raise ConflictAPIException("event_id already exists for a different anomaly target.")

        project = WorkProject.objects.get(id=event.project_id) if event.project_id else None
        funding_round = (
            FundingRound.objects.get(id=event.funding_round_id) if event.funding_round_id else None
        )
        if project and funding_round and project.municipality_id != funding_round.municipality_id:
            raise exceptions.ValidationError(
                "project_id and funding_round_id belong to different municipalities."
            )

        municipality = project.municipality if project else funding_round.municipality
        if actor.role != UserRole.AGENT_SERVICE and not user_can_access_municipality(
            actor, municipality.id
        ):
            raise exceptions.PermissionDenied("Cross-municipality anomaly write forbidden.")

        # Agents cannot self-resolve anomalies as FALSE_POSITIVE/RESOLVED on creation.
        review_status = (
            AnomalyReviewStatus.OPEN
            if actor.role == UserRole.AGENT_SERVICE
            else event.review_status
        )
        anomaly = AnomalyEvent.objects.create(
            event_id=event.event_id,
            municipality=municipality,
            project=project,
            milestone_id=event.milestone_id,
            inspection_id=event.inspection_id,
            funding_round=funding_round,
            detector_name=event.detector_name,
            detector_version=event.detector_version,
            anomaly_type=event.anomaly_type,
            score=event.score,
            severity=event.severity,
            features_summary=sanitize_non_pii_dict(event.features_summary),
            explanation=event.explanation,
            detected_at=event.detected_at,
            review_status=review_status,
        )

    publish_domain_event(
        DomainEventDTO(
            event_type="ANOMALY_RECORDED",
            municipality_id=anomaly.municipality_id,
            entity_type="ANOMALY",
            entity_id=anomaly.id,
            payload={
                "anomaly_type": anomaly.anomaly_type,
                "severity": anomaly.severity,
                "review_status": anomaly.review_status,
            },
            emitted_at=timezone.now(),
        )
    )
    return AnomalyEventDTO(
        anomaly_id=anomaly.id,
        event_id=anomaly.event_id,
        municipality_id=anomaly.municipality_id,
        project_id=anomaly.project_id,
        milestone_id=anomaly.milestone_id,
        funding_round_id=anomaly.funding_round_id,
        detector_name=anomaly.detector_name,
        detector_version=anomaly.detector_version,
        anomaly_type=anomaly.anomaly_type,
        score=anomaly.score,
        severity=anomaly.severity,
        review_status=anomaly.review_status,
        detected_at=anomaly.detected_at,
        created=True,
    )


def start_agent_execution(data: StartAgentExecutionInput, actor) -> AgentExecutionDTO:
    """Create a persistent AgentExecution trace for Person B's LangGraph workflow."""
    _require_actor(
        actor,
        (UserRole.AGENT_SERVICE, UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN),
    )
    approval_state = (
        AgentApprovalState.PENDING_HUMAN
        if data.requires_human_approval
        else AgentApprovalState.NOT_REQUIRED
    )
    exec_obj = AgentExecution.objects.create(
        thread_id=data.thread_id,
        correlation_id=data.correlation_id,
        municipality_id=data.municipality_id,
        trigger_type=data.trigger_type,
        target_type=data.target_type,
        target_id=data.target_id,
        status=AgentExecutionStatus.RUNNING,
        requires_human_approval=data.requires_human_approval,
        approval_state=approval_state,
    )
    return _to_agent_execution_dto(exec_obj)


def record_agent_step(data: AgentStepInput, actor) -> AgentStepDTO:
    """Append a node/MCP/skill execution step onto an existing AgentExecution."""
    _require_actor(
        actor,
        (UserRole.AGENT_SERVICE, UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN),
    )
    execution = AgentExecution.objects.get(id=data.agent_execution_id)
    step, _ = AgentExecutionStep.objects.update_or_create(
        execution=execution,
        step_index=data.step_index,
        defaults={
            "node_name": data.node_name,
            "tool_or_skill_name": data.tool_or_skill_name,
            "input_summary": sanitize_non_pii_dict(data.input_summary),
            "output_summary": sanitize_non_pii_dict(data.output_summary),
            "status": data.status,
            "error_message": data.error_message,
        },
    )
    return AgentStepDTO(
        id=step.id,
        agent_execution_id=step.execution_id,
        step_index=step.step_index,
        node_name=step.node_name,
        tool_or_skill_name=step.tool_or_skill_name,
        status=step.status,
    )


def complete_agent_execution(data: CompleteAgentExecutionInput, actor) -> AgentExecutionDTO:
    """Finalize an AgentExecution recommendation (human approval state stays PENDING_HUMAN)."""
    _require_actor(
        actor,
        (UserRole.AGENT_SERVICE, UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN),
    )
    with transaction.atomic():
        execution = AgentExecution.objects.select_for_update().get(id=data.agent_execution_id)
        execution.status = data.status
        execution.recommendation = sanitize_non_pii_dict(data.recommendation)
        execution.error_message = data.error_message
        if data.status in (
            AgentExecutionStatus.COMPLETED,
            AgentExecutionStatus.FAILED,
            AgentExecutionStatus.CANCELLED,
        ):
            execution.completed_at = timezone.now()
        execution.save()
    return _to_agent_execution_dto(execution)


def _to_agent_execution_dto(exec_obj: AgentExecution) -> AgentExecutionDTO:
    return AgentExecutionDTO(
        agent_execution_id=exec_obj.id,
        thread_id=exec_obj.thread_id,
        correlation_id=exec_obj.correlation_id,
        municipality_id=exec_obj.municipality_id,
        trigger_type=exec_obj.trigger_type,
        target_type=exec_obj.target_type,
        target_id=exec_obj.target_id,
        status=exec_obj.status,
        approval_state=exec_obj.approval_state,
        requires_human_approval=exec_obj.requires_human_approval,
        recommendation=exec_obj.recommendation,
    )


def request_settlement(data: SettlementRequestInput, actor) -> SettlementRecordDTO:
    """
    Create an idempotent SETTLEMENT_PENDING record for an already-approved tranche.

    Strictly verifies that an explicit human ApprovalRecord (APPROVED) exists and
    blocks AI self-authorization or duplicate active settlements.
    """
    _require_actor(
        actor,
        (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE),
    )

    with transaction.atomic():
        existing = SettlementRecord.objects.filter(idempotency_key=data.idempotency_key).first()
        if existing is not None:
            if (
                existing.tranche_id == data.tranche_id
                and existing.approval_record_id == data.approval_record_id
            ):
                return _to_settlement_dto(existing)
            raise ConflictAPIException(
                "idempotency_key was already used for a different tranche or approval."
            )

        tranche = (
            Tranche.objects.select_for_update()
            .select_related("project", "milestone")
            .get(id=data.tranche_id)
        )
        if actor.role != UserRole.AGENT_SERVICE and not user_can_access_municipality(
            actor, tranche.project.municipality_id
        ):
            raise exceptions.PermissionDenied("Cross-municipality settlement request forbidden.")

        if tranche.approval_status != TrancheApprovalStatus.APPROVED or not tranche.approved_amount_tnd:
            raise exceptions.ValidationError(
                {"tranche_id": "Tranche does not have an approved amount."}
            )
        if tranche.payment_status in (
            TranchePaymentStatus.SETTLEMENT_PENDING,
            TranchePaymentStatus.SETTLED,
        ):
            raise ConflictAPIException(
                f"Tranche is already in payment_status={tranche.payment_status}."
            )

        approval = ApprovalRecord.objects.select_related("approver").get(id=data.approval_record_id)
        if (
            approval.target_type != ApprovalTargetType.TRANCHE
            or approval.target_id != tranche.id
            or approval.decision != ApprovalDecision.APPROVED
        ):
            raise exceptions.ValidationError(
                {"approval_record_id": "ApprovalRecord does not match an APPROVED tranche decision."}
            )
        if approval.approver.role not in (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN):
            raise exceptions.PermissionDenied("Approver must be an authorized human auditor/admin.")

        settlement = SettlementRecord.objects.create(
            municipality=tranche.project.municipality,
            project=tranche.project,
            milestone=tranche.milestone,
            tranche=tranche,
            approval_record=approval,
            approved_amount_tnd=tranche.approved_amount_tnd,
            commitment_hash=data.commitment_hash,
            idempotency_key=data.idempotency_key,
            network=data.network,
            chain_id=data.chain_id,
            contract_address=data.contract_address,
            status=SettlementStatus.SETTLEMENT_PENDING,
        )
        tranche.payment_status = TranchePaymentStatus.SETTLEMENT_PENDING
        tranche.save(update_fields=["payment_status", "updated_at"])

        AuditEvent.objects.create(
            municipality=tranche.project.municipality,
            actor=actor,
            actor_role=actor.role,
            action="SETTLEMENT_REQUESTED",
            target_type="SETTLEMENT",
            target_id=str(settlement.id),
            after_state={
                "tranche_id": str(tranche.id),
                "approved_amount_tnd": str(settlement.approved_amount_tnd),
                "status": settlement.status,
            },
        )
    return _to_settlement_dto(settlement)


def record_verified_chain_receipt(data: ChainReceiptInput, actor) -> OnChainReceiptDTO:
    """
    Persist Person C's Web3 transaction receipt and update settlement/tranche/budget state.

    A settlement becomes SETTLEMENT_CONFIRMED only when confirmation_status == CONFIRMED,
    transaction_status == 1, block_number > 0, and event_name is non-empty.
    """
    _require_actor(
        actor,
        (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE),
    )

    with transaction.atomic():
        settlement = (
            SettlementRecord.objects.select_for_update()
            .select_related("project", "project__budget_envelope", "tranche")
            .get(id=data.settlement_id)
        )
        if actor.role != UserRole.AGENT_SERVICE and not user_can_access_municipality(
            actor, settlement.municipality_id
        ):
            raise exceptions.PermissionDenied("Cross-municipality chain receipt write forbidden.")

        existing_by_tx = OnChainReceipt.objects.filter(
            transaction_hash=data.transaction_hash
        ).first()
        if existing_by_tx is not None and existing_by_tx.settlement_id != settlement.id:
            raise ConflictAPIException(
                "transaction_hash is already bound to a different settlement."
            )

        if data.confirmation_status == ChainConfirmationStatus.CONFIRMED:
            is_zero_tx = bool(re.fullmatch(r"0x0+", data.transaction_hash.strip(), re.I))
            is_zero_addr = bool(re.fullmatch(r"0x0+", data.contract_address.strip(), re.I))
            if (
                is_zero_tx
                or is_zero_addr
                or data.transaction_status != 1
                or not data.block_number
                or data.block_number <= 0
                or not data.event_name.strip()
            ):
                raise exceptions.ValidationError(
                    "CONFIRMED receipt requires non-zero transaction_hash/contract_address, "
                    "transaction_status=1, block_number > 0, and event_name."
                )

        was_confirmed = settlement.status == SettlementStatus.SETTLEMENT_CONFIRMED
        if was_confirmed and data.confirmation_status != ChainConfirmationStatus.CONFIRMED:
            raise ConflictAPIException(
                "Cannot downgrade an already SETTLEMENT_CONFIRMED settlement."
            )
        if (
            was_confirmed
            and hasattr(settlement, "receipt")
            and settlement.receipt.transaction_hash != data.transaction_hash
        ):
            raise ConflictAPIException(
                "Confirmed settlement is already bound to a different transaction_hash."
            )

        status_map = {
            ChainConfirmationStatus.PENDING: (
                SettlementStatus.SETTLEMENT_PENDING,
                TranchePaymentStatus.SETTLEMENT_PENDING,
            ),
            ChainConfirmationStatus.CONFIRMED: (
                SettlementStatus.SETTLEMENT_CONFIRMED,
                TranchePaymentStatus.SETTLED,
            ),
            ChainConfirmationStatus.FAILED: (
                SettlementStatus.SETTLEMENT_FAILED,
                TranchePaymentStatus.FAILED,
            ),
            ChainConfirmationStatus.REVERTED: (
                SettlementStatus.SETTLEMENT_REVERTED,
                TranchePaymentStatus.REVERTED,
            ),
            ChainConfirmationStatus.CHAIN_UNAVAILABLE: (
                SettlementStatus.CHAIN_UNAVAILABLE,
                TranchePaymentStatus.FAILED,
            ),
        }
        new_settlement_status, new_payment_status = status_map[data.confirmation_status]

        receipt, _ = OnChainReceipt.objects.update_or_create(
            settlement=settlement,
            defaults={
                "network": data.network,
                "chain_id": data.chain_id,
                "contract_address": data.contract_address,
                "transaction_hash": data.transaction_hash,
                "block_number": data.block_number,
                "transaction_status": data.transaction_status,
                "event_name": data.event_name,
                "event_payload_summary": sanitize_non_pii_dict(data.event_payload_summary),
                "confirmation_status": data.confirmation_status,
                "verified_at": data.verified_at
                or (timezone.now() if data.confirmation_status == ChainConfirmationStatus.CONFIRMED else None),
            },
        )

        settlement.status = new_settlement_status
        settlement.contract_address = data.contract_address
        settlement.save(update_fields=["status", "contract_address", "updated_at"])

        tranche = Tranche.objects.select_for_update().get(id=settlement.tranche_id)
        tranche.payment_status = new_payment_status
        if data.confirmation_status == ChainConfirmationStatus.CONFIRMED and not was_confirmed:
            envelope = BudgetEnvelope.objects.select_for_update().get(
                id=settlement.project.budget_envelope_id
            )
            new_disbursed = envelope.disbursed_amount_tnd + settlement.approved_amount_tnd
            if new_disbursed > envelope.allocated_amount_tnd:
                raise exceptions.ValidationError(
                    "Disbursement would exceed allocated budget envelope."
                )
            envelope.disbursed_amount_tnd = new_disbursed
            envelope.save(update_fields=["disbursed_amount_tnd", "updated_at"])
            tranche.settled_amount_tnd = settlement.approved_amount_tnd

        tranche.save(update_fields=["payment_status", "settled_amount_tnd", "updated_at"])

        AuditEvent.objects.create(
            municipality=settlement.municipality,
            actor=actor,
            actor_role=actor.role,
            action=f"RECEIPT_{data.confirmation_status}",
            target_type="SETTLEMENT",
            target_id=str(settlement.id),
            after_state={
                "transaction_hash": receipt.transaction_hash,
                "confirmation_status": receipt.confirmation_status,
                "settlement_status": settlement.status,
            },
        )

    publish_domain_event(
        DomainEventDTO(
            event_type="SETTLEMENT_RECEIPT_UPDATED",
            municipality_id=settlement.municipality_id,
            entity_type="SETTLEMENT",
            entity_id=settlement.id,
            payload={
                "status": settlement.status,
                "confirmation_status": receipt.confirmation_status,
                "transaction_hash": receipt.transaction_hash,
                "block_number": receipt.block_number,
            },
            emitted_at=timezone.now(),
        )
    )
    return OnChainReceiptDTO(
        receipt_id=receipt.id,
        settlement_id=settlement.id,
        network=receipt.network,
        chain_id=receipt.chain_id,
        contract_address=receipt.contract_address,
        transaction_hash=receipt.transaction_hash,
        block_number=receipt.block_number,
        transaction_status=receipt.transaction_status,
        event_name=receipt.event_name,
        confirmation_status=receipt.confirmation_status,
        settlement_status=settlement.status,
        verified_at=receipt.verified_at,
    )


def _to_settlement_dto(settlement: SettlementRecord) -> SettlementRecordDTO:
    return SettlementRecordDTO(
        settlement_id=settlement.id,
        municipality_id=settlement.municipality_id,
        project_id=settlement.project_id,
        milestone_id=settlement.milestone_id,
        tranche_id=settlement.tranche_id,
        approval_record_id=settlement.approval_record_id,
        approved_amount_tnd=settlement.approved_amount_tnd,
        commitment_hash=settlement.commitment_hash,
        idempotency_key=settlement.idempotency_key,
        network=settlement.network,
        chain_id=settlement.chain_id,
        contract_address=settlement.contract_address,
        status=settlement.status,
    )
