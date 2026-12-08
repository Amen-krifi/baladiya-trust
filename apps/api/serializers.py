"""DRF serializers for Baladiya-Trust REST API v1."""

from decimal import Decimal

from rest_framework import serializers

from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    FundingRound,
    Proposal,
    ProposalCluster,
    QFAllocationResult,
)
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    Municipality,
)
from apps.integrations.models import (
    AgentExecution,
    AgentExecutionStep,
    OnChainReceipt,
    SettlementRecord,
)
from apps.works.models import (
    AnomalyEvent,
    AnomalyReviewStatus,
    Inspection,
    Milestone,
    Tranche,
    WorkProject,
)


class MunicipalitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Municipality
        fields = (
            "id",
            "code",
            "name",
            "governorate",
            "center_latitude",
            "center_longitude",
            "worksite_radius_meters",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class BudgetEnvelopeSerializer(serializers.ModelSerializer):
    remaining_amount_tnd = serializers.DecimalField(
        max_digits=14, decimal_places=3, read_only=True
    )
    unpaid_committed_tnd = serializers.DecimalField(
        max_digits=14, decimal_places=3, read_only=True
    )

    class Meta:
        model = BudgetEnvelope
        fields = (
            "id",
            "municipality",
            "fiscal_year",
            "total_amount_tnd",
            "reserved_amount_tnd",
            "allocated_amount_tnd",
            "disbursed_amount_tnd",
            "remaining_amount_tnd",
            "unpaid_committed_tnd",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class QFAllocationResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = QFAllocationResult
        fields = (
            "id",
            "funding_round",
            "proposal",
            "formula_version",
            "eligible_contributor_count",
            "verified_support_count",
            "total_support_weight",
            "direct_contributions_tnd",
            "qf_score",
            "raw_matching_amount_tnd",
            "allocated_matching_tnd",
            "calculated_at",
        )
        read_only_fields = fields


class QFAllocationItemInputSerializer(serializers.Serializer):
    proposal_id = serializers.UUIDField()
    qf_score = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    raw_matching_amount_tnd = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal("0")
    )
    allocated_matching_tnd = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal("0")
    )


class QFAllocationBatchInputSerializer(serializers.Serializer):
    formula_version = serializers.CharField(max_length=64, default="qf_standard_v1")
    agent_execution_id = serializers.UUIDField(required=False, allow_null=True)
    allocations = QFAllocationItemInputSerializer(many=True, allow_empty=False)


class BudgetReserveSerializer(serializers.Serializer):
    amount_tnd = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal("0.001")
    )
    reason = serializers.CharField(max_length=255, required=False, default="Round reservation")


class FundingRoundSerializer(serializers.ModelSerializer):
    qf_allocations = QFAllocationResultSerializer(many=True, read_only=True)

    class Meta:
        model = FundingRound
        fields = (
            "id",
            "municipality",
            "budget_envelope",
            "title",
            "matching_pool_tnd",
            "budget_cap_tnd",
            "formula_version",
            "rules_config",
            "status",
            "starts_at",
            "ends_at",
            "qf_allocations",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class ProposalClusterSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProposalCluster
        fields = (
            "id",
            "municipality",
            "funding_round",
            "canonical_title",
            "canonical_summary",
            "similarity_score",
            "model_version",
            "review_status",
            "reviewed_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "reviewed_by", "created_at", "updated_at")


class ProposalSerializer(serializers.ModelSerializer):
    submitter_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Proposal
        fields = (
            "id",
            "municipality",
            "funding_round",
            "cluster",
            "submitter_id",
            "title",
            "description",
            "language",
            "category",
            "estimated_cost_tnd",
            "cost_model_version",
            "worksite_latitude",
            "worksite_longitude",
            "worksite_label",
            "evidence_refs",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "municipality",
            "cluster",
            "submitter_id",
            "estimated_cost_tnd",
            "cost_model_version",
            "status",
            "created_at",
            "updated_at",
        )


class ContributionCreateSerializer(serializers.Serializer):
    proposal_id = serializers.UUIDField()
    idempotency_key = serializers.CharField(max_length=128)
    contribution_type = serializers.ChoiceField(
        choices=Contribution._meta.get_field("contribution_type").choices
    )
    amount_tnd = serializers.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000"), min_value=Decimal("0.000")
    )
    support_weight = serializers.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("1.0000"), min_value=Decimal("0.0001")
    )
    credential_ref_id = serializers.UUIDField(required=False, allow_null=True)
    nullifier_hash = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")


class ContributionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contribution
        fields = (
            "id",
            "funding_round",
            "proposal",
            "participant",
            "credential_ref",
            "idempotency_key",
            "contribution_type",
            "amount_tnd",
            "support_weight",
            "eligibility_status",
            "created_at",
        )
        read_only_fields = fields


class TrancheSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tranche
        fields = (
            "id",
            "project",
            "milestone",
            "amount_tnd",
            "approved_amount_tnd",
            "settled_amount_tnd",
            "approval_status",
            "payment_status",
            "approved_by",
            "approved_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class MilestoneSerializer(serializers.ModelSerializer):
    tranche = TrancheSerializer(read_only=True)

    class Meta:
        model = Milestone
        fields = (
            "id",
            "project",
            "sequence_number",
            "title",
            "description",
            "due_date",
            "completion_percentage",
            "status",
            "tranche",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class MilestoneProgressSerializer(serializers.Serializer):
    completion_percentage = serializers.IntegerField(min_value=0, max_value=100)


class MilestoneVerifySerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["VERIFIED", "REJECTED"])
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class InspectionReviewSerializer(serializers.Serializer):
    review_status = serializers.ChoiceField(choices=["ACCEPTED", "FLAGGED", "REJECTED"])
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class WorkProjectSerializer(serializers.ModelSerializer):
    milestones = MilestoneSerializer(many=True, read_only=True)
    category = serializers.CharField(source="proposal.category", read_only=True)

    class Meta:
        model = WorkProject
        fields = (
            "id",
            "municipality",
            "proposal",
            "budget_envelope",
            "title",
            "scope_summary",
            "contractor_name",
            "contractor_user",
            "contract_value_tnd",
            "worksite_latitude",
            "worksite_longitude",
            "worksite_radius_meters",
            "status",
            "start_date",
            "target_end_date",
            "category",
            "milestones",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class InspectionCreateSerializer(serializers.Serializer):
    event_id = serializers.UUIDField()
    project_id = serializers.UUIDField()
    milestone_id = serializers.UUIDField()
    captured_at = serializers.DateTimeField()
    latitude = serializers.DecimalField(
        max_digits=9, decimal_places=6, min_value=Decimal("-90"), max_value=Decimal("90")
    )
    longitude = serializers.DecimalField(
        max_digits=9, decimal_places=6, min_value=Decimal("-180"), max_value=Decimal("180")
    )
    gps_accuracy_m = serializers.FloatField(required=False, allow_null=True, min_value=0.0)
    progress_percentage = serializers.IntegerField(min_value=0, max_value=100)
    evidence_ref = serializers.CharField(max_length=512)
    evidence_hash = serializers.CharField(max_length=128)
    source = serializers.ChoiceField(
        choices=Inspection._meta.get_field("source").choices,
        default="REST",
    )


class InspectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Inspection
        fields = (
            "id",
            "event_id",
            "municipality",
            "project",
            "milestone",
            "inspector",
            "inspector_service_id",
            "source",
            "captured_at",
            "latitude",
            "longitude",
            "gps_accuracy_m",
            "distance_to_worksite_m",
            "within_worksite_radius",
            "progress_percentage",
            "evidence_ref",
            "evidence_hash",
            "review_status",
            "reviewed_by",
            "created_at",
        )
        read_only_fields = fields


class AnomalyEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnomalyEvent
        fields = (
            "id",
            "event_id",
            "municipality",
            "project",
            "milestone",
            "inspection",
            "funding_round",
            "detector_name",
            "detector_version",
            "anomaly_type",
            "score",
            "severity",
            "features_summary",
            "explanation",
            "detected_at",
            "review_status",
            "reviewed_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "municipality", "reviewed_by", "created_at", "updated_at")

    def validate(self, attrs):
        project = attrs.get("project")
        funding_round = attrs.get("funding_round")
        if project is None and funding_round is None:
            raise serializers.ValidationError(
                "At least one of 'project' or 'funding_round' must be provided."
            )
        if project is not None and funding_round is not None:
            if project.municipality_id != funding_round.municipality_id:
                raise serializers.ValidationError(
                    "project and funding_round must belong to the same municipality."
                )
        return attrs


class AnomalyReviewSerializer(serializers.Serializer):
    review_status = serializers.ChoiceField(
        choices=[
            AnomalyReviewStatus.UNDER_REVIEW,
            AnomalyReviewStatus.CONFIRMED_ANOMALY,
            AnomalyReviewStatus.FALSE_POSITIVE,
            AnomalyReviewStatus.RESOLVED,
        ]
    )


class AgentExecutionStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentExecutionStep
        fields = (
            "id",
            "step_index",
            "node_name",
            "tool_or_skill_name",
            "input_summary",
            "output_summary",
            "status",
            "error_message",
            "created_at",
        )
        read_only_fields = fields


class AgentExecutionSerializer(serializers.ModelSerializer):
    steps = AgentExecutionStepSerializer(many=True, read_only=True)

    class Meta:
        model = AgentExecution
        fields = (
            "id",
            "thread_id",
            "correlation_id",
            "municipality",
            "trigger_type",
            "target_type",
            "target_id",
            "status",
            "recommendation",
            "requires_human_approval",
            "approval_state",
            "error_message",
            "steps",
            "started_at",
            "completed_at",
        )
        read_only_fields = fields


class AgentRunSerializer(serializers.Serializer):
    """POST /api/v1/agent-executions/run/ — start Person B's LangGraph agent (advisory only)."""

    TRIGGERS = ("FUNDING_ROUND_CLOSED", "TRANCHE_RELEASE_REQUEST", "CITIZEN_PROPOSAL")

    trigger_type = serializers.ChoiceField(choices=TRIGGERS)
    target_id = serializers.CharField(required=False, allow_blank=False, max_length=64)
    municipality_code = serializers.CharField(required=False, allow_blank=False, max_length=32)
    citizen_text = serializers.CharField(required=False, allow_blank=False, max_length=2000)

    def validate(self, attrs):
        trigger = attrs["trigger_type"]
        if trigger == "CITIZEN_PROPOSAL":
            if not attrs.get("municipality_code") or not attrs.get("citizen_text"):
                raise serializers.ValidationError(
                    "CITIZEN_PROPOSAL needs municipality_code and citizen_text.")
        elif not attrs.get("target_id"):
            raise serializers.ValidationError(f"{trigger} needs target_id (round or project id).")
        return attrs


class AgentDecisionSerializer(serializers.Serializer):
    """POST /api/v1/agent-executions/{id}/decide/ — a HUMAN answers a paused agent run."""

    decision = serializers.ChoiceField(choices=("APPROVED", "REJECTED"))
    reason = serializers.CharField(max_length=1000)
    approved_amount_tnd = serializers.DecimalField(max_digits=14, decimal_places=3, required=False,
                                                   min_value=Decimal("0.001"))

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("A reason is required.")
        return value.strip()


class ApprovalCreateSerializer(serializers.Serializer):
    target_type = serializers.ChoiceField(
        choices=[ApprovalTargetType.PROPOSAL, ApprovalTargetType.TRANCHE]
    )
    target_id = serializers.UUIDField()
    decision = serializers.ChoiceField(
        choices=[ApprovalDecision.APPROVED, ApprovalDecision.REJECTED]
    )
    reason = serializers.CharField(min_length=3)
    approved_amount_tnd = serializers.DecimalField(
        max_digits=14,
        decimal_places=3,
        required=False,
        allow_null=True,
        min_value=Decimal("0.001"),
    )
    agent_execution_id = serializers.UUIDField(required=False, allow_null=True)


class ApprovalRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = ApprovalRecord
        fields = (
            "id",
            "municipality",
            "target_type",
            "target_id",
            "decision",
            "approver",
            "reason",
            "agent_execution_id",
            "created_at",
        )
        read_only_fields = fields


class OnChainReceiptSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnChainReceipt
        fields = (
            "id",
            "network",
            "chain_id",
            "contract_address",
            "transaction_hash",
            "block_number",
            "transaction_status",
            "event_name",
            "event_payload_summary",
            "confirmation_status",
            "verified_at",
            "created_at",
        )
        read_only_fields = fields


class SettlementRecordSerializer(serializers.ModelSerializer):
    receipt = OnChainReceiptSerializer(read_only=True)

    class Meta:
        model = SettlementRecord
        fields = (
            "id",
            "municipality",
            "project",
            "milestone",
            "tranche",
            "approval_record",
            "approved_amount_tnd",
            "commitment_hash",
            "idempotency_key",
            "network",
            "chain_id",
            "contract_address",
            "status",
            "receipt",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields
