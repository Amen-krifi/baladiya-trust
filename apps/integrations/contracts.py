"""Typed Pydantic v2 DTO contracts for cross-module integration (Persons A, B, C, D)."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

_PII_REDACT_KEYS = frozenset(
    {
        "national_id",
        "cin",
        "passport",
        "home_address",
        "street_address",
        "phone",
        "phone_number",
        "email",
        "password",
        "private_key",
        "secret",
        "token",
        "raw_residency_doc",
    }
)


def sanitize_non_pii_dict(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Strip or redact sensitive personal/secret keys before persisting or publishing events."""
    if not payload:
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in payload.items():
        if key.lower() in _PII_REDACT_KEYS:
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = sanitize_non_pii_dict(value)
        else:
            cleaned[key] = value
    return cleaned


class CreateProposalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    municipality_id: uuid.UUID
    funding_round_id: Optional[uuid.UUID] = None
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(min_length=5)
    language: str = "MIXED"
    category: str = "OTHER"
    worksite_latitude: Optional[Decimal] = None
    worksite_longitude: Optional[Decimal] = None
    worksite_label: str = Field(default="", max_length=255)
    evidence_refs: list[str] = Field(default_factory=list)


class ProposalDTO(BaseModel):
    id: uuid.UUID
    municipality_id: uuid.UUID
    funding_round_id: Optional[uuid.UUID]
    submitter_id: uuid.UUID
    title: str
    language: str
    category: str
    estimated_cost_tnd: Optional[Decimal]
    status: str
    created_at: datetime


class BudgetEnvelopeSummaryDTO(BaseModel):
    id: uuid.UUID
    fiscal_year: int
    total_amount_tnd: Decimal
    reserved_amount_tnd: Decimal
    allocated_amount_tnd: Decimal
    disbursed_amount_tnd: Decimal
    remaining_amount_tnd: Decimal


class FundingRoundSummaryDTO(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    matching_pool_tnd: Decimal
    budget_cap_tnd: Decimal
    formula_version: str
    starts_at: datetime
    ends_at: datetime


class MunicipalContextDTO(BaseModel):
    municipality_id: uuid.UUID
    code: str
    name: str
    governorate: str
    worksite_radius_meters: int
    budget_envelopes: list[BudgetEnvelopeSummaryDTO]
    active_funding_rounds: list[FundingRoundSummaryDTO]


class InspectionPacketInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: uuid.UUID
    municipality_id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID
    inspector_service_id: str = Field(default="", max_length=128)
    source: str = "GRPC_STREAM"
    captured_at: datetime
    latitude: Decimal = Field(ge=Decimal("-90"), le=Decimal("90"))
    longitude: Decimal = Field(ge=Decimal("-180"), le=Decimal("180"))
    gps_accuracy_m: Optional[float] = Field(default=None, ge=0.0)
    progress_percentage: int = Field(ge=0, le=100)
    evidence_ref: str = Field(min_length=1, max_length=512)
    evidence_hash: str = Field(min_length=8, max_length=128)


class InspectionResultDTO(BaseModel):
    inspection_id: uuid.UUID
    event_id: uuid.UUID
    municipality_id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID
    distance_to_worksite_m: Optional[float]
    within_worksite_radius: bool
    progress_percentage: int
    review_status: str
    created: bool


class AnomalyResultInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    milestone_id: Optional[uuid.UUID] = None
    inspection_id: Optional[uuid.UUID] = None
    funding_round_id: Optional[uuid.UUID] = None
    detector_name: str = Field(min_length=1, max_length=100)
    detector_version: str = Field(min_length=1, max_length=64)
    anomaly_type: str = Field(min_length=1, max_length=100)
    score: Decimal
    severity: str
    features_summary: dict[str, Any] = Field(default_factory=dict)
    explanation: str = Field(min_length=1)
    detected_at: datetime
    review_status: str = "OPEN"


class AnomalyEventDTO(BaseModel):
    anomaly_id: uuid.UUID
    event_id: uuid.UUID
    municipality_id: uuid.UUID
    project_id: Optional[uuid.UUID]
    milestone_id: Optional[uuid.UUID]
    funding_round_id: Optional[uuid.UUID]
    detector_name: str
    detector_version: str
    anomaly_type: str
    score: Decimal
    severity: str
    review_status: str
    detected_at: datetime
    created: bool


class StartAgentExecutionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thread_id: str = Field(min_length=1, max_length=128)
    correlation_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    municipality_id: Optional[uuid.UUID] = None
    trigger_type: str = Field(min_length=1, max_length=64)
    target_type: str = Field(min_length=1, max_length=64)
    target_id: uuid.UUID
    requires_human_approval: bool = True


class AgentStepInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_execution_id: uuid.UUID
    step_index: int = Field(ge=0)
    node_name: str = Field(min_length=1, max_length=128)
    tool_or_skill_name: str = Field(default="", max_length=128)
    input_summary: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    status: str = "SUCCEEDED"
    error_message: str = ""


class CompleteAgentExecutionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_execution_id: uuid.UUID
    status: str
    recommendation: dict[str, Any] = Field(default_factory=dict)
    error_message: str = ""


class AgentStepDTO(BaseModel):
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    step_index: int
    node_name: str
    tool_or_skill_name: str
    status: str


class AgentExecutionDTO(BaseModel):
    agent_execution_id: uuid.UUID
    thread_id: str
    correlation_id: uuid.UUID
    municipality_id: Optional[uuid.UUID]
    trigger_type: str
    target_type: str
    target_id: uuid.UUID
    status: str
    approval_state: str
    requires_human_approval: bool
    recommendation: dict[str, Any]


class SettlementRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tranche_id: uuid.UUID
    approval_record_id: uuid.UUID
    idempotency_key: str = Field(min_length=3, max_length=128)
    commitment_hash: str = Field(default="", max_length=128)
    network: str = Field(default="anvil", max_length=64)
    chain_id: int = Field(default=31337, gt=0)
    contract_address: str = Field(default="", max_length=64)


class SettlementRecordDTO(BaseModel):
    settlement_id: uuid.UUID
    municipality_id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID
    tranche_id: uuid.UUID
    approval_record_id: uuid.UUID
    approved_amount_tnd: Decimal
    commitment_hash: str
    idempotency_key: str
    network: str
    chain_id: int
    contract_address: str
    status: str


class ChainReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settlement_id: uuid.UUID
    network: str = Field(min_length=1, max_length=64)
    chain_id: int = Field(gt=0)
    contract_address: str = Field(min_length=1, max_length=64)
    transaction_hash: str = Field(min_length=4, max_length=128)
    block_number: Optional[int] = Field(default=None, ge=0)
    transaction_status: Optional[int] = Field(default=None, ge=0, le=1)
    event_name: str = Field(default="", max_length=128)
    event_payload_summary: dict[str, Any] = Field(default_factory=dict)
    verified_at: Optional[datetime] = None
    confirmation_status: str

    @field_validator("confirmation_status")
    @classmethod
    def validate_confirmation_status(cls, value: str) -> str:
        allowed = {"PENDING", "CONFIRMED", "FAILED", "REVERTED", "CHAIN_UNAVAILABLE"}
        if value not in allowed:
            raise ValueError(f"Invalid confirmation_status: {value}")
        return value


class OnChainReceiptDTO(BaseModel):
    receipt_id: uuid.UUID
    settlement_id: uuid.UUID
    network: str
    chain_id: int
    contract_address: str
    transaction_hash: str
    block_number: Optional[int]
    transaction_status: Optional[int]
    event_name: str
    confirmation_status: str
    settlement_status: str
    verified_at: Optional[datetime]


class DomainEventDTO(BaseModel):
    event_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    correlation_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    event_type: str
    municipality_id: Optional[uuid.UUID] = None
    entity_type: str
    entity_id: uuid.UUID
    payload: dict[str, Any] = Field(default_factory=dict)
    emitted_at: datetime
