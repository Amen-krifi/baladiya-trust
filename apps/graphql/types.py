"""Strawberry GraphQL types and batched DataLoader resolvers matching REST RBAC."""

from datetime import datetime
from decimal import Decimal
from typing import Optional
import uuid

import strawberry
from strawberry.scalars import JSON
from strawberry.types import Info

from apps.accounts.models import UserRole
from apps.accounts.permissions import user_can_access_municipality


def _can_view_internal_audit(user, municipality_id) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.role in (UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE):
        return True
    if user.role == UserRole.REGIONAL_AUDITOR:
        return user_can_access_municipality(user, municipality_id)
    return False


@strawberry.type
class OnChainReceiptType:
    id: uuid.UUID
    network: str
    chain_id: int
    contract_address: str
    transaction_hash: str
    block_number: Optional[int]
    transaction_status: Optional[int]
    event_name: str
    event_payload_summary: JSON
    confirmation_status: str
    verified_at: Optional[datetime]

    @classmethod
    def from_model(cls, obj) -> "OnChainReceiptType":
        return cls(
            id=obj.id,
            network=obj.network,
            chain_id=obj.chain_id,
            contract_address=obj.contract_address,
            transaction_hash=obj.transaction_hash,
            block_number=obj.block_number,
            transaction_status=obj.transaction_status,
            event_name=obj.event_name,
            event_payload_summary=obj.event_payload_summary,
            confirmation_status=obj.confirmation_status,
            verified_at=obj.verified_at,
        )


@strawberry.type
class SettlementRecordType:
    id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID
    tranche_id: uuid.UUID
    approved_amount_tnd: Decimal
    idempotency_key: str
    network: str
    chain_id: int
    contract_address: str
    status: str
    created_at: datetime
    receipt: Optional[OnChainReceiptType]

    @classmethod
    def from_model(cls, obj) -> "SettlementRecordType":
        try:
            receipt_obj = obj.receipt
        except Exception:
            receipt_obj = None
        return cls(
            id=obj.id,
            project_id=obj.project_id,
            milestone_id=obj.milestone_id,
            tranche_id=obj.tranche_id,
            approved_amount_tnd=obj.approved_amount_tnd,
            idempotency_key=obj.idempotency_key,
            network=obj.network,
            chain_id=obj.chain_id,
            contract_address=obj.contract_address,
            status=obj.status,
            created_at=obj.created_at,
            receipt=OnChainReceiptType.from_model(receipt_obj) if receipt_obj else None,
        )


@strawberry.type
class AgentExecutionStepType:
    id: uuid.UUID
    step_index: int
    node_name: str
    tool_or_skill_name: str
    status: str
    created_at: datetime

    @classmethod
    def from_model(cls, obj) -> "AgentExecutionStepType":
        return cls(
            id=obj.id,
            step_index=obj.step_index,
            node_name=obj.node_name,
            tool_or_skill_name=obj.tool_or_skill_name,
            status=obj.status,
            created_at=obj.created_at,
        )


@strawberry.type
class AgentExecutionType:
    id: uuid.UUID
    thread_id: str
    correlation_id: uuid.UUID
    trigger_type: str
    target_type: str
    target_id: uuid.UUID
    status: str
    recommendation: JSON
    requires_human_approval: bool
    approval_state: str
    started_at: datetime
    completed_at: Optional[datetime]
    steps: list[AgentExecutionStepType]

    @classmethod
    def from_model(cls, obj) -> "AgentExecutionType":
        return cls(
            id=obj.id,
            thread_id=obj.thread_id,
            correlation_id=obj.correlation_id,
            trigger_type=obj.trigger_type,
            target_type=obj.target_type,
            target_id=obj.target_id,
            status=obj.status,
            recommendation=obj.recommendation,
            requires_human_approval=obj.requires_human_approval,
            approval_state=obj.approval_state,
            started_at=obj.started_at,
            completed_at=obj.completed_at,
            steps=[AgentExecutionStepType.from_model(s) for s in obj.steps.all()],
        )


@strawberry.type
class AnomalyEventType:
    id: uuid.UUID
    event_id: uuid.UUID
    project_id: Optional[uuid.UUID]
    milestone_id: Optional[uuid.UUID]
    funding_round_id: Optional[uuid.UUID]
    detector_name: str
    detector_version: str
    anomaly_type: str
    score: Decimal
    severity: str
    explanation: str
    review_status: str
    detected_at: datetime

    @classmethod
    def from_model(cls, obj) -> "AnomalyEventType":
        return cls(
            id=obj.id,
            event_id=obj.event_id,
            project_id=obj.project_id,
            milestone_id=obj.milestone_id,
            funding_round_id=obj.funding_round_id,
            detector_name=obj.detector_name,
            detector_version=obj.detector_version,
            anomaly_type=obj.anomaly_type,
            score=obj.score,
            severity=obj.severity,
            explanation=obj.explanation,
            review_status=obj.review_status,
            detected_at=obj.detected_at,
        )


@strawberry.type
class InspectionType:
    id: uuid.UUID
    event_id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID
    source: str
    captured_at: datetime
    latitude: Decimal
    longitude: Decimal
    gps_accuracy_m: Optional[float]
    distance_to_worksite_m: Optional[float]
    within_worksite_radius: bool
    progress_percentage: int
    evidence_ref: str
    evidence_hash: str
    review_status: str

    @classmethod
    def from_model(cls, obj) -> "InspectionType":
        return cls(
            id=obj.id,
            event_id=obj.event_id,
            project_id=obj.project_id,
            milestone_id=obj.milestone_id,
            source=obj.source,
            captured_at=obj.captured_at,
            latitude=obj.latitude,
            longitude=obj.longitude,
            gps_accuracy_m=obj.gps_accuracy_m,
            distance_to_worksite_m=obj.distance_to_worksite_m,
            within_worksite_radius=obj.within_worksite_radius,
            progress_percentage=obj.progress_percentage,
            evidence_ref=obj.evidence_ref,
            evidence_hash=obj.evidence_hash,
            review_status=obj.review_status,
        )


@strawberry.type
class TrancheType:
    id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID
    amount_tnd: Decimal
    approved_amount_tnd: Optional[Decimal]
    settled_amount_tnd: Decimal
    approval_status: str
    payment_status: str
    approved_at: Optional[datetime]

    @strawberry.field
    def settlements(self, info: Info) -> list[SettlementRecordType]:
        rows = info.context["loaders"].settlements_by_tranche.load(self.id)
        return [SettlementRecordType.from_model(r) for r in rows]

    @classmethod
    def from_model(cls, obj) -> "TrancheType":
        return cls(
            id=obj.id,
            project_id=obj.project_id,
            milestone_id=obj.milestone_id,
            amount_tnd=obj.amount_tnd,
            approved_amount_tnd=obj.approved_amount_tnd,
            settled_amount_tnd=obj.settled_amount_tnd,
            approval_status=obj.approval_status,
            payment_status=obj.payment_status,
            approved_at=obj.approved_at,
        )


@strawberry.type
class MilestoneType:
    id: uuid.UUID
    project_id: uuid.UUID
    sequence_number: int
    title: str
    completion_percentage: int
    status: str
    municipality_id: strawberry.Private[uuid.UUID]

    @strawberry.field
    def tranche(self, info: Info) -> Optional[TrancheType]:
        loaders = info.context["loaders"]
        obj = loaders.tranche_by_milestone.load(self.id)
        loaders.prime_tranches(
            [t.id for t in loaders.tranche_by_milestone.cached_values() if t is not None]
        )
        return TrancheType.from_model(obj) if obj else None

    @strawberry.field
    def inspections(self, info: Info) -> list[InspectionType]:
        user = info.context["user"]
        if not _can_view_internal_audit(user, self.municipality_id):
            return []
        rows = info.context["loaders"].inspections_by_milestone.load(self.id)
        return [InspectionType.from_model(r) for r in rows]

    @strawberry.field
    def anomalies(self, info: Info) -> list[AnomalyEventType]:
        user = info.context["user"]
        if not _can_view_internal_audit(user, self.municipality_id):
            return []
        rows = info.context["loaders"].anomalies_by_milestone.load(self.id)
        return [AnomalyEventType.from_model(r) for r in rows]

    @classmethod
    def from_model(cls, obj, municipality_id: uuid.UUID) -> "MilestoneType":
        return cls(
            id=obj.id,
            project_id=obj.project_id,
            sequence_number=obj.sequence_number,
            title=obj.title,
            completion_percentage=obj.completion_percentage,
            status=obj.status,
            municipality_id=municipality_id,
        )


@strawberry.type
class WorkProjectType:
    id: uuid.UUID
    municipality_id: uuid.UUID
    proposal_id: uuid.UUID
    title: str
    contractor_name: str
    contract_value_tnd: Decimal
    worksite_latitude: Decimal
    worksite_longitude: Decimal
    worksite_radius_meters: int
    status: str

    @strawberry.field
    def milestones(self, info: Info) -> list[MilestoneType]:
        loaders = info.context["loaders"]
        rows = loaders.milestones_by_project.load(self.id)
        all_ms_ids = [
            m.id for ms_list in loaders.milestones_by_project.cached_values() for m in ms_list
        ]
        loaders.prime_milestones(all_ms_ids)
        return [MilestoneType.from_model(m, self.municipality_id) for m in rows]

    @strawberry.field
    def anomalies(self, info: Info) -> list[AnomalyEventType]:
        user = info.context["user"]
        if not _can_view_internal_audit(user, self.municipality_id):
            return []
        rows = info.context["loaders"].anomalies_by_project.load(self.id)
        return [AnomalyEventType.from_model(r) for r in rows]

    @strawberry.field
    def agent_executions(self, info: Info) -> list[AgentExecutionType]:
        user = info.context["user"]
        if not _can_view_internal_audit(user, self.municipality_id):
            return []
        rows = info.context["loaders"].agent_executions_by_target.load(self.id)
        return [AgentExecutionType.from_model(r) for r in rows]

    @classmethod
    def from_model(cls, obj) -> "WorkProjectType":
        return cls(
            id=obj.id,
            municipality_id=obj.municipality_id,
            proposal_id=obj.proposal_id,
            title=obj.title,
            contractor_name=obj.contractor_name,
            contract_value_tnd=obj.contract_value_tnd,
            worksite_latitude=obj.worksite_latitude,
            worksite_longitude=obj.worksite_longitude,
            worksite_radius_meters=obj.worksite_radius_meters,
            status=obj.status,
        )


@strawberry.type
class QFAllocationResultType:
    id: uuid.UUID
    funding_round_id: uuid.UUID
    proposal_id: uuid.UUID
    formula_version: str
    eligible_contributor_count: int
    verified_support_count: int
    total_support_weight: Decimal
    direct_contributions_tnd: Decimal
    qf_score: Decimal
    raw_matching_amount_tnd: Decimal
    allocated_matching_tnd: Decimal
    calculated_at: datetime

    @classmethod
    def from_model(cls, obj) -> "QFAllocationResultType":
        return cls(
            id=obj.id,
            funding_round_id=obj.funding_round_id,
            proposal_id=obj.proposal_id,
            formula_version=obj.formula_version,
            eligible_contributor_count=obj.eligible_contributor_count,
            verified_support_count=obj.verified_support_count,
            total_support_weight=obj.total_support_weight,
            direct_contributions_tnd=obj.direct_contributions_tnd,
            qf_score=obj.qf_score,
            raw_matching_amount_tnd=obj.raw_matching_amount_tnd,
            allocated_matching_tnd=obj.allocated_matching_tnd,
            calculated_at=obj.calculated_at,
        )


@strawberry.type
class ContributionType:
    id: uuid.UUID
    funding_round_id: uuid.UUID
    proposal_id: uuid.UUID
    contribution_type: str
    amount_tnd: Decimal
    support_weight: Decimal
    eligibility_status: str
    created_at: datetime

    @classmethod
    def from_model(cls, obj) -> "ContributionType":
        return cls(
            id=obj.id,
            funding_round_id=obj.funding_round_id,
            proposal_id=obj.proposal_id,
            contribution_type=obj.contribution_type,
            amount_tnd=obj.amount_tnd,
            support_weight=obj.support_weight,
            eligibility_status=obj.eligibility_status,
            created_at=obj.created_at,
        )


@strawberry.type
class ProposalType:
    id: uuid.UUID
    municipality_id: uuid.UUID
    funding_round_id: Optional[uuid.UUID]
    title: str
    description: str
    language: str
    category: str
    estimated_cost_tnd: Optional[Decimal]
    worksite_label: str
    status: str
    created_at: datetime

    @strawberry.field
    def contributions(self, info: Info) -> list[ContributionType]:
        user = info.context["user"]
        rows = info.context["loaders"].contributions_by_proposal.load(self.id)
        if user.role == UserRole.COOP_MEMBER:
            rows = [r for r in rows if r.participant_id == user.id]
        return [ContributionType.from_model(r) for r in rows]

    @strawberry.field
    def qf_allocations(self, info: Info) -> list[QFAllocationResultType]:
        rows = info.context["loaders"].qf_by_proposal.load(self.id)
        return [QFAllocationResultType.from_model(r) for r in rows]

    @strawberry.field
    def project(self, info: Info) -> Optional[WorkProjectType]:
        loaders = info.context["loaders"]
        obj = loaders.project_by_proposal.load(self.id)
        loaders.prime_projects(
            [p.id for p in loaders.project_by_proposal.cached_values() if p is not None]
        )
        return WorkProjectType.from_model(obj) if obj else None

    @strawberry.field
    def agent_executions(self, info: Info) -> list[AgentExecutionType]:
        user = info.context["user"]
        if not _can_view_internal_audit(user, self.municipality_id):
            return []
        rows = info.context["loaders"].agent_executions_by_target.load(self.id)
        return [AgentExecutionType.from_model(r) for r in rows]

    @classmethod
    def from_model(cls, obj) -> "ProposalType":
        return cls(
            id=obj.id,
            municipality_id=obj.municipality_id,
            funding_round_id=obj.funding_round_id,
            title=obj.title,
            description=obj.description,
            language=obj.language,
            category=obj.category,
            estimated_cost_tnd=obj.estimated_cost_tnd,
            worksite_label=obj.worksite_label,
            status=obj.status,
            created_at=obj.created_at,
        )


@strawberry.type
class FundingRoundType:
    id: uuid.UUID
    municipality_id: uuid.UUID
    title: str
    matching_pool_tnd: Decimal
    budget_cap_tnd: Decimal
    formula_version: str
    status: str
    starts_at: datetime
    ends_at: datetime

    @strawberry.field
    def proposals(self, info: Info) -> list[ProposalType]:
        loaders = info.context["loaders"]
        rows = loaders.proposals_by_round.load(self.id)
        all_prop_ids = [
            p.id for prop_list in loaders.proposals_by_round.cached_values() for p in prop_list
        ]
        loaders.prime_proposals(all_prop_ids)
        return [ProposalType.from_model(r) for r in rows]

    @strawberry.field
    def anomalies(self, info: Info) -> list[AnomalyEventType]:
        user = info.context["user"]
        if not _can_view_internal_audit(user, self.municipality_id):
            return []
        rows = info.context["loaders"].anomalies_by_round.load(self.id)
        return [AnomalyEventType.from_model(r) for r in rows]

    @classmethod
    def from_model(cls, obj) -> "FundingRoundType":
        return cls(
            id=obj.id,
            municipality_id=obj.municipality_id,
            title=obj.title,
            matching_pool_tnd=obj.matching_pool_tnd,
            budget_cap_tnd=obj.budget_cap_tnd,
            formula_version=obj.formula_version,
            status=obj.status,
            starts_at=obj.starts_at,
            ends_at=obj.ends_at,
        )


@strawberry.type
class BudgetEnvelopeType:
    id: uuid.UUID
    municipality_id: uuid.UUID
    fiscal_year: int
    total_amount_tnd: Decimal
    reserved_amount_tnd: Decimal
    allocated_amount_tnd: Decimal
    disbursed_amount_tnd: Decimal
    remaining_amount_tnd: Decimal

    @classmethod
    def from_model(cls, obj) -> "BudgetEnvelopeType":
        return cls(
            id=obj.id,
            municipality_id=obj.municipality_id,
            fiscal_year=obj.fiscal_year,
            total_amount_tnd=obj.total_amount_tnd,
            reserved_amount_tnd=obj.reserved_amount_tnd,
            allocated_amount_tnd=obj.allocated_amount_tnd,
            disbursed_amount_tnd=obj.disbursed_amount_tnd,
            remaining_amount_tnd=obj.remaining_amount_tnd,
        )


@strawberry.type
class MunicipalityType:
    id: uuid.UUID
    code: str
    name: str
    governorate: str
    worksite_radius_meters: int
    is_active: bool

    @strawberry.field
    def budget_envelopes(self, info: Info) -> list[BudgetEnvelopeType]:
        rows = info.context["loaders"].budgets_by_municipality.load(self.id)
        return [BudgetEnvelopeType.from_model(r) for r in rows]

    @strawberry.field
    def funding_rounds(self, info: Info) -> list[FundingRoundType]:
        loaders = info.context["loaders"]
        rows = loaders.rounds_by_municipality.load(self.id)
        all_round_ids = [
            r.id for r_list in loaders.rounds_by_municipality.cached_values() for r in r_list
        ]
        loaders.prime_rounds(all_round_ids)
        return [FundingRoundType.from_model(r) for r in rows]

    @strawberry.field
    def proposals(self, info: Info) -> list[ProposalType]:
        loaders = info.context["loaders"]
        rows = loaders.proposals_by_municipality.load(self.id)
        loaders.prime_proposals([p.id for p in rows])
        return [ProposalType.from_model(r) for r in rows]

    @classmethod
    def from_model(cls, obj) -> "MunicipalityType":
        return cls(
            id=obj.id,
            code=obj.code,
            name=obj.name,
            governorate=obj.governorate,
            worksite_radius_meters=obj.worksite_radius_meters,
            is_active=obj.is_active,
        )
