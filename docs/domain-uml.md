# Baladiya-Trust Domain Model & Canonical Contracts (Phase 2)

## Entity-Relationship Diagram (Aligned with Django Models)

```mermaid
erDiagram
    Municipality ||--o{ User : scopes
    Municipality ||--o{ ResidencyCredentialRef : issues_scope
    Municipality ||--o{ BudgetEnvelope : owns
    Municipality ||--o{ FundingRound : hosts
    Municipality ||--o{ ProposalCluster : groups
    Municipality ||--o{ Proposal : receives
    Municipality ||--o{ WorkProject : oversees
    Municipality ||--o{ Inspection : receives
    Municipality ||--o{ AnomalyEvent : monitors
    Municipality ||--o{ AgentExecution : logs
    Municipality ||--o{ SettlementRecord : settles
    Municipality ||--o{ ApprovalRecord : records
    Municipality ||--o{ AuditEvent : audits

    User ||--o{ ResidencyCredentialRef : holds
    User ||--o{ Proposal : submits
    User ||--o{ Contribution : makes
    User ||--o{ ContractorAssignment : assigned_to
    User ||--o{ ApprovalRecord : decides

    BudgetEnvelope ||--o{ FundingRound : funds
    BudgetEnvelope ||--o{ WorkProject : backs

    FundingRound ||--o{ ProposalCluster : organizes
    FundingRound ||--o{ Proposal : includes
    FundingRound ||--o{ Contribution : collects
    FundingRound ||--o{ QFAllocationResult : computes
    FundingRound ||--o{ AnomalyEvent : sybil_flagged_in

    ProposalCluster ||--o{ Proposal : groups
    Proposal ||--o{ Contribution : receives
    Proposal ||--o{ QFAllocationResult : scored_in
    Proposal ||--o| WorkProject : becomes

    ResidencyCredentialRef ||--o{ Contribution : authorizes

    WorkProject ||--o{ ContractorAssignment : has
    WorkProject ||--o{ Milestone : defines
    WorkProject ||--o{ Tranche : schedules
    WorkProject ||--o{ Inspection : inspected_by
    WorkProject ||--o{ AnomalyEvent : flagged_in
    WorkProject ||--o{ SettlementRecord : settles

    Milestone ||--|| Tranche : unlocks
    Milestone ||--o{ Inspection : evidenced_by
    Milestone ||--o{ AnomalyEvent : flagged_in
    Milestone ||--o{ SettlementRecord : paid_via

    Inspection ||--o{ AnomalyEvent : triggers
    AgentExecution ||--o{ AgentExecutionStep : contains
    ApprovalRecord ||--o{ SettlementRecord : authorizes
    Tranche ||--o{ SettlementRecord : settled_by
    SettlementRecord ||--o| OnChainReceipt : verified_by
```

## Canonical Status Enums & Allowed Transitions

| Entity | Enum Class | Values |
|---|---|---|
| `User` | `UserRole` | `COOP_MEMBER`, `REGIONAL_AUDITOR`, `NATIONAL_ADMIN`, `AGENT_SERVICE` |
| `ResidencyCredentialRef` | `CredentialStatus` | `ACTIVE` → `REVOKED` \| `EXPIRED` |
| `ApprovalRecord` | `ApprovalDecision` | `APPROVED`, `REJECTED`, `ESCALATED`, `REVOKED` |
| `FundingRound` | `FundingRoundStatus` | `DRAFT` → `OPEN` → `CLOSED` → `CALCULATED` → `FINALIZED` (or `CANCELLED`) |
| `ProposalCluster` | `ClusterReviewStatus` | `PENDING_REVIEW` → `CONFIRMED` \| `MERGED` \| `REJECTED` |
| `Proposal` | `ProposalStatus` | `DRAFT` → `SUBMITTED` → `CLUSTERED` → `SHORTLISTED` → `APPROVED` \| `REJECTED` \| `ARCHIVED` |
| `Contribution` | `EligibilityStatus` | `PENDING` → `ELIGIBLE` \| `INELIGIBLE` \| `REVOKED` |
| `WorkProject` | `WorkProjectStatus` | `PLANNED` → `ACTIVE` → `SUSPENDED` \| `COMPLETED` \| `CANCELLED` |
| `Milestone` | `MilestoneStatus` | `PENDING` → `IN_PROGRESS` → `EVIDENCE_SUBMITTED` → `UNDER_REVIEW` → `VERIFIED` \| `REJECTED` |
| `Tranche` | `TrancheApprovalStatus` | `NOT_REQUESTED` → `PENDING_APPROVAL` → `APPROVED` \| `REJECTED` |
| `Tranche` | `TranchePaymentStatus` | `UNPAID` → `SETTLEMENT_PENDING` → `SETTLED` \| `FAILED` \| `REVERTED` |
| `Inspection` | `InspectionReviewStatus` | `PENDING_REVIEW` → `ACCEPTED` \| `FLAGGED` \| `REJECTED` |
| `AnomalyEvent` | `AnomalyReviewStatus` | `OPEN` → `UNDER_REVIEW` → `CONFIRMED_ANOMALY` \| `FALSE_POSITIVE` \| `RESOLVED` |
| `AgentExecution` | `AgentExecutionStatus` | `STARTED` → `RUNNING` → `WAITING_HUMAN` → `COMPLETED` \| `FAILED` \| `CANCELLED` |
| `AgentExecution` | `AgentApprovalState` | `NOT_REQUIRED` \| `PENDING_HUMAN` → `APPROVED` \| `REJECTED` |
| `SettlementRecord` | `SettlementStatus` | `SETTLEMENT_PENDING` → `SETTLEMENT_CONFIRMED` \| `SETTLEMENT_FAILED` \| `SETTLEMENT_REVERTED` \| `CHAIN_UNAVAILABLE` |
| `OnChainReceipt` | `ChainConfirmationStatus` | `PENDING` → `CONFIRMED` \| `FAILED` \| `REVERTED` \| `CHAIN_UNAVAILABLE` |

## Canonical Quadratic Funding Semantics

- `Contribution.contribution_type` explicitly distinguishes `MONETARY_TND` from `VERIFIED_SUPPORT_WEIGHT`.
- **Agreed cross-team QF rule (Person A + Person B):** Only `MONETARY_TND` contributions enter the monetary QF matching calculation (`qf_score`, `raw_matching_amount_tnd`, `allocated_matching_tnd`). `VERIFIED_SUPPORT_WEIGHT` signals are persisted and reported separately via `verified_support_count` and `total_support_weight`.
- Canonical formula (`qf_standard_v1`, owned by Person B and traced by Person A):
  - QF Score = $(\sum \sqrt{c_i})^2$
  - Raw matching amount before pool normalization = $(\sum \sqrt{c_i})^2 - \sum c_i$
- `QFAllocationResult` records `formula_version`, `calculation_inputs`, `eligible_contributor_count`, `verified_support_count`, `total_support_weight`, `direct_contributions_tnd`, `qf_score`, `raw_matching_amount_tnd`, and `allocated_matching_tnd`.

## Starter Template Model Name Aliases
- `StakeholderUser = User` (`apps/accounts/models.py`)
- `AgentLoopExecution = AgentExecution` (`apps/integrations/models.py`)
- `OnChainZKReceipt = OnChainReceipt` (`apps/integrations/models.py`)

## End-to-End Cross-Module Sequence Diagram

```mermaid
sequenceDiagram
    actor Citizen
    participant API as Person A (Django REST / GraphQL)
    participant Agent as Person B (LangGraph / FastMCP / ML)
    participant Inspector as Person D (gRPC / Simulator)
    actor Auditor as Regional Auditor
    participant Web3 as Person C (Web3.py / Solidity Anvil)
    participant UI as Person D (Dashboard / Channels)

    Citizen->>API: POST /api/v1/proposals/ (Darja/French)
    Citizen->>API: POST /api/v1/funding-rounds/{id}/contributions/ (idempotent)
    Agent->>API: get_municipal_context + record_qf_allocations + record_anomaly
    Auditor->>API: POST /api/v1/approvals/ (PROPOSAL -> APPROVED)
    Inspector->>API: gRPC / record_inspection (Haversine distance + SHA-256)
    Agent->>API: start_agent_execution + record_agent_step (WAITING_HUMAN)
    Auditor->>API: POST /api/v1/inspections/{id}/review/ (ACCEPTED)
    Auditor->>API: POST /api/v1/milestones/{id}/verify/ (VERIFIED)
    Auditor->>API: POST /api/v1/approvals/ (TRANCHE -> APPROVED)
    API->>Web3: request_settlement (SETTLEMENT_PENDING + idempotency_key)
    Web3->>API: record_verified_chain_receipt (tx_status=1 + event -> SETTLEMENT_CONFIRMED)
    API-->>UI: DomainEventDTO + GraphQL DataLoader query
```
