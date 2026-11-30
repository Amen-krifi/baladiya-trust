"""Persistence models for LangGraph agent executions and Web3 settlement receipts."""

from decimal import Decimal
import uuid

from django.db import models
from django.db.models import Q

from apps.governance.models import ApprovalRecord, Municipality
from apps.works.models import Milestone, Tranche, WorkProject


class AgentExecutionStatus(models.TextChoices):
    STARTED = "STARTED", "Started"
    RUNNING = "RUNNING", "Running"
    WAITING_HUMAN = "WAITING_HUMAN", "Waiting for Human Gate"
    COMPLETED = "COMPLETED", "Completed"
    FAILED = "FAILED", "Failed"
    CANCELLED = "CANCELLED", "Cancelled"


class AgentApprovalState(models.TextChoices):
    NOT_REQUIRED = "NOT_REQUIRED", "Not Required"
    PENDING_HUMAN = "PENDING_HUMAN", "Pending Human Decision"
    APPROVED = "APPROVED", "Human Approved"
    REJECTED = "REJECTED", "Human Rejected"


class AgentStepStatus(models.TextChoices):
    SUCCEEDED = "SUCCEEDED", "Succeeded"
    FAILED = "FAILED", "Failed"
    SKIPPED = "SKIPPED", "Skipped"


class SettlementStatus(models.TextChoices):
    SETTLEMENT_PENDING = "SETTLEMENT_PENDING", "Settlement Pending"
    SETTLEMENT_CONFIRMED = "SETTLEMENT_CONFIRMED", "Settlement Confirmed"
    SETTLEMENT_FAILED = "SETTLEMENT_FAILED", "Settlement Failed"
    SETTLEMENT_REVERTED = "SETTLEMENT_REVERTED", "Settlement Reverted"
    CHAIN_UNAVAILABLE = "CHAIN_UNAVAILABLE", "Chain Unavailable"


class ChainConfirmationStatus(models.TextChoices):
    PENDING = "PENDING", "Pending Verification"
    CONFIRMED = "CONFIRMED", "Confirmed (Receipt + Event Verified)"
    FAILED = "FAILED", "Failed"
    REVERTED = "REVERTED", "Reverted"
    CHAIN_UNAVAILABLE = "CHAIN_UNAVAILABLE", "Chain Unavailable"


class AgentExecution(models.Model):
    """
    Execution trace for Person B's LangGraph workflow.

    Recommendations stored here are advisory only; consequential approvals must
    be recorded in ApprovalRecord by an authorized human role.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    thread_id = models.CharField(max_length=128, db_index=True)
    correlation_id = models.UUIDField(default=uuid.uuid4, db_index=True)
    municipality = models.ForeignKey(
        Municipality,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="agent_executions",
    )
    trigger_type = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=64, db_index=True)
    target_id = models.UUIDField(db_index=True)
    status = models.CharField(
        max_length=24,
        choices=AgentExecutionStatus.choices,
        default=AgentExecutionStatus.STARTED,
        db_index=True,
    )
    recommendation = models.JSONField(default=dict, blank=True)
    requires_human_approval = models.BooleanField(default=True)
    approval_state = models.CharField(
        max_length=24,
        choices=AgentApprovalState.choices,
        default=AgentApprovalState.PENDING_HUMAN,
        db_index=True,
    )
    error_message = models.TextField(blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "integrations_agent_execution"
        ordering = ["-started_at"]
        indexes = [
            models.Index(
                fields=["target_type", "target_id", "status"],
                name="idx_agent_exec_target_status",
            ),
        ]

    def __str__(self) -> str:
        return f"AgentExec({self.thread_id}, {self.status})"


class AgentExecutionStep(models.Model):
    """Per-node / MCP tool / skill step record within an AgentExecution."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    execution = models.ForeignKey(
        AgentExecution,
        on_delete=models.CASCADE,
        related_name="steps",
    )
    step_index = models.PositiveIntegerField()
    node_name = models.CharField(max_length=128)
    tool_or_skill_name = models.CharField(max_length=128, blank=True)
    input_summary = models.JSONField(default=dict, blank=True)
    output_summary = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=16,
        choices=AgentStepStatus.choices,
        default=AgentStepStatus.SUCCEEDED,
    )
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "integrations_agent_execution_step"
        ordering = ["execution_id", "step_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["execution", "step_index"],
                name="uq_agent_step_exec_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"Step {self.step_index}: {self.node_name} ({self.status})"


class SettlementRecord(models.Model):
    """
    Authorized tranche settlement request handed off to Person C's Web3 service.

    Remains SETTLEMENT_PENDING until OnChainReceipt verifies both transaction status
    and emitted contract event. Uses idempotency_key to prevent replay/duplicates.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="settlement_records",
    )
    project = models.ForeignKey(
        WorkProject,
        on_delete=models.PROTECT,
        related_name="settlement_records",
    )
    milestone = models.ForeignKey(
        Milestone,
        on_delete=models.PROTECT,
        related_name="settlement_records",
    )
    tranche = models.ForeignKey(
        Tranche,
        on_delete=models.PROTECT,
        related_name="settlement_records",
    )
    approval_record = models.ForeignKey(
        ApprovalRecord,
        on_delete=models.PROTECT,
        related_name="settlement_records",
    )
    approved_amount_tnd = models.DecimalField(max_digits=14, decimal_places=3)
    commitment_hash = models.CharField(max_length=128, blank=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    network = models.CharField(max_length=64, default="anvil")
    chain_id = models.PositiveIntegerField(default=31337)
    contract_address = models.CharField(max_length=64, blank=True)
    status = models.CharField(
        max_length=24,
        choices=SettlementStatus.choices,
        default=SettlementStatus.SETTLEMENT_PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "integrations_settlement_record"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["tranche", "status"],
                name="idx_settlement_tranche_status",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(approved_amount_tnd__gt=Decimal("0.000")),
                name="chk_settlement_amount_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"Settlement({self.id}, {self.approved_amount_tnd} TND, {self.status})"


class OnChainReceipt(models.Model):
    """Verified (or pending/failed/reverted) blockchain transaction receipt from Person C."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    settlement = models.OneToOneField(
        SettlementRecord,
        on_delete=models.CASCADE,
        related_name="receipt",
    )
    network = models.CharField(max_length=64)
    chain_id = models.PositiveIntegerField()
    contract_address = models.CharField(max_length=64)
    transaction_hash = models.CharField(max_length=128, unique=True)
    block_number = models.PositiveBigIntegerField(null=True, blank=True)
    transaction_status = models.PositiveSmallIntegerField(null=True, blank=True)
    event_name = models.CharField(max_length=128, blank=True)
    event_payload_summary = models.JSONField(default=dict, blank=True)
    confirmation_status = models.CharField(
        max_length=24,
        choices=ChainConfirmationStatus.choices,
        default=ChainConfirmationStatus.PENDING,
        db_index=True,
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "integrations_on_chain_receipt"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["confirmation_status", "network"],
                name="idx_receipt_conf_net",
            ),
        ]

    def __str__(self) -> str:
        return f"Receipt({self.transaction_hash[:14]}..., {self.confirmation_status})"


# Compatibility aliases matching the professor's starter template naming.
AgentLoopExecution = AgentExecution
OnChainZKReceipt = OnChainReceipt
