# Shared Application-Service Contracts (`Phase 6`)

Module: [`apps/integrations/services.py`](file:///c:/Users/Amen3/.gemini/antigravity/scratch/baladiya-trust/apps/integrations/services.py)  
Typed DTOs: [`apps/integrations/contracts.py`](file:///c:/Users/Amen3/.gemini/antigravity/scratch/baladiya-trust/apps/integrations/contracts.py)

Persons B, C, and D must call these typed Python service functions (or their REST v1 wrappers) rather than mutating Django ORM tables directly.

## Python Service Signatures

| Function | Caller | Behavior & Guarantees |
|---|---|---|
| `create_proposal(data: CreateProposalInput, actor) -> ProposalDTO` | Citizen / B | Enforces municipality scope, active round, and emits `PROPOSAL_CREATED` |
| `get_municipal_context(municipality_id: UUID, actor) -> MunicipalContextDTO` | B / C / D | Returns municipal metadata, budget envelope balances, and open funding rounds |
| `record_inspection(packet: InspectionPacketInput, actor) -> InspectionResultDTO` | D (gRPC) / A | Validates municipality match, future timestamp, Haversine distance, and `event_id` idempotency; emits `INSPECTION_RECORDED` |
| `record_anomaly(event: AnomalyResultInput, actor) -> AnomalyEventDTO` | B (ML/Sybil) | Supports project-level OR round-level Sybil anomalies, strips PII from `features_summary`, idempotent on `event_id`; emits `ANOMALY_RECORDED` |
| `start_agent_execution(data: StartAgentExecutionInput, actor) -> AgentExecutionDTO` | B (LangGraph) | Persists thread/correlation IDs; locks `approval_state=PENDING_HUMAN` for gated flows |
| `record_agent_step(data: AgentStepInput, actor) -> AgentStepDTO` | B (LangGraph/MCP) | Idempotent per `(execution, step_index)`; redacts sensitive keys |
| `complete_agent_execution(data: CompleteAgentExecutionInput, actor) -> AgentExecutionDTO` | B (LangGraph) | Stores sanitized recommendation and completion status |
| `request_settlement(data: SettlementRequestInput, actor) -> SettlementRecordDTO` | C / B / A | Verifies approved tranche + human `ApprovalRecord` (`REGIONAL_AUDITOR`/`NATIONAL_ADMIN`), enforces `idempotency_key`, sets `SETTLEMENT_PENDING` |
| `record_verified_chain_receipt(data: ChainReceiptInput, actor) -> OnChainReceiptDTO` | C (Web3.py) | Rejects `CONFIRMED` unless `transaction_status == 1`, `block_number > 0`, and `event_name` present; handles `PENDING`/`FAILED`/`REVERTED`/`CHAIN_UNAVAILABLE`; atomically updates `BudgetEnvelope.disbursed_amount_tnd` |
| `publish_domain_event(event: DomainEventDTO) -> DomainEventDTO` | A -> D | Strips PII and notifies registered SSE/Channels subscribers |

## Financial & QF Invariant Services (`apps/budgeting/services.py`)

| Function | Caller | Behavior & Guarantees |
|---|---|---|
| `reserve_budget_for_round(...) -> BudgetEnvelope` | `NATIONAL_ADMIN` | `select_for_update()` row lock; prevents negative `remaining_amount_tnd` |
| `release_reserved_budget(...) -> BudgetEnvelope` | `NATIONAL_ADMIN` | `select_for_update()` row lock; releases unused reservation |
| `allocate_budget_to_project(...) -> WorkProject` | `NATIONAL_ADMIN` | Requires `Proposal.status == APPROVED`; moves funds atomically into `allocated_amount_tnd` |
| `record_qf_allocations(...) -> list[QFAllocationResult]` | `AGENT_SERVICE` / Auditor / Admin | Enforces `sum(allocated_matching_tnd) <= matching_pool_tnd`, `direct + matching <= budget_cap_tnd`, verifies `qf_standard_v1` on `MONETARY_TND` inputs only, stores `VERIFIED_SUPPORT_WEIGHT` separately |

## HTTP Wrappers (for remote containers)
- `GET /api/v1/municipalities/{id}/context/`
- `POST /api/v1/agent-executions/`, `POST /api/v1/agent-executions/{id}/steps/`, `POST /api/v1/agent-executions/{id}/complete/`
- `POST /api/v1/settlements/request/`, `POST /api/v1/settlements/{id}/receipt/`
