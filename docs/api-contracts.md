# REST API v1 Endpoints & Authorization (`Phase 4`)

All `/api/v1/` endpoints require SimpleJWT Bearer authentication (`Authorization: Bearer <access>`), use `PageNumberPagination` (`PAGE_SIZE=25`), and enforce server-side RBAC + municipal tenant isolation.

| Endpoint | Methods | Allowed Roles & Rules |
|---|---|---|
| `/api/v1/municipalities/` | `GET`, `POST`, `PATCH` | Authenticated read (own municipality unless `NATIONAL_ADMIN`); writes `NATIONAL_ADMIN` only |
| `/api/v1/municipalities/{id}/context/` | `GET` | Returns typed `MunicipalContextDTO` (budget envelopes + open rounds) |
| `/api/v1/budgets/` (`+ POST /{id}/reserve/`) | `GET`, `POST`, `PATCH` | Scoped read (`remaining_amount_tnd`, `unpaid_committed_tnd`); writes & reservations `NATIONAL_ADMIN` only |
| `/api/v1/proposals/` | `GET`, `POST`, `PATCH`, `DELETE` | Scoped by caller municipality (client-supplied `municipality` ignored for non-admins); edit/delete only by `submitter` while `DRAFT`/`SUBMITTED` |
| `/api/v1/funding-rounds/` (`+ POST /{id}/qf-allocations/`) | `GET`, `POST`, `PATCH` | Scoped read with QF summaries; round writes `NATIONAL_ADMIN` only; `qf-allocations` restricted to `REGIONAL_AUDITOR`/`NATIONAL_ADMIN`/`AGENT_SERVICE` |
| `/api/v1/funding-rounds/{id}/contributions/` | `POST` | Idempotent (`idempotency_key`: `201` created, `200` exact replay, `409` conflict); requires `OPEN` round within `[starts_at, ends_at]`, active credential if configured, and same municipality |
| `/api/v1/contributions/` | `GET` | Citizens see own contributions; auditors/admins see municipal scope |
| `/api/v1/projects/` | `GET`, `POST`, `PATCH` | Scoped read with nested milestones & tranches; writes `NATIONAL_ADMIN` only |
| `/api/v1/milestones/{id}/submit-progress/` | `POST` | Assigned contractor (`ContractorAssignment`), municipal `REGIONAL_AUDITOR`, or `NATIONAL_ADMIN`; sets `EVIDENCE_SUBMITTED` only (never `VERIFIED`/`SETTLED`) |
| `/api/v1/milestones/{id}/verify/` | `POST` | Human auditor/admin only (`IsHumanApprover`); requires at least one `ACCEPTED` inspection before marking `VERIFIED` |
| `/api/v1/inspections/` | `GET`, `POST` | Scoped read; `POST` allowed for `REGIONAL_AUDITOR`, `NATIONAL_ADMIN`, `AGENT_SERVICE`, or assigned contractor with `can_submit_inspections=True`; idempotent on `event_id`; computes Haversine worksite distance |
| `/api/v1/inspections/upload-evidence/` | `POST` | Validates extension (`.jpg/.jpeg/.png/.webp/.pdf`), MIME type, size (`<= MAX_UPLOAD_SIZE_BYTES`), stores under UUID path, returns SHA-256 hash |
| `/api/v1/inspections/{id}/review/` | `POST` | `REGIONAL_AUDITOR` (scoped) or `NATIONAL_ADMIN` only (`ACCEPTED`/`FLAGGED`/`REJECTED`) |
| `/api/v1/anomalies/` | `GET`, `POST` | `REGIONAL_AUDITOR` (scoped), `NATIONAL_ADMIN`, `AGENT_SERVICE` |
| `/api/v1/anomalies/{id}/review/` | `POST` | Human `REGIONAL_AUDITOR` (scoped) or `NATIONAL_ADMIN` only |
| `/api/v1/agent-executions/` (`+ POST /{id}/steps/`, `/{id}/complete/`) | `GET`, `POST` | `REGIONAL_AUDITOR` (scoped), `NATIONAL_ADMIN`, `AGENT_SERVICE` |
| `/api/v1/agent-executions/run/` | `POST` | Person B: starts the LangGraph agent (`trigger_type` = `FUNDING_ROUND_CLOSED` / `TRANCHE_RELEASE_REQUEST` with `target_id`, or `CITIZEN_PROPOSAL` with `municipality_code` + `citizen_text`). `REGIONAL_AUDITOR` (own municipality) or `NATIONAL_ADMIN`; `AGENT_SERVICE` and citizens refused. Returns `201` with `WAITING_HUMAN` + recommendation |
| `/api/v1/agent-executions/{id}/decide/` | `POST` | Person B: a HUMAN answers a paused run (`decision` `APPROVED`/`REJECTED`, `reason` required, optional `approved_amount_tnd`). `REGIONAL_AUDITOR` (scoped, `404` outside) or `NATIONAL_ADMIN`; above 100,000 TND only `NATIONAL_ADMIN`; `AGENT_SERVICE` gets `403`; deciding twice gets `409`. Tranche approval creates the `ApprovalRecord` and a `SETTLEMENT_PENDING` settlement |
| `/api/v1/agent/run/`, `/agent/ask/`, `/agent/decide/`, `GET /agent/status/` | `POST` / `GET` | The dashboard's entry points to the **same** `agent/service.py` functions (`run_agent`, `decide`), with the same rules: run and decide for `REGIONAL_AUDITOR` (own municipality) or `NATIONAL_ADMIN`, `AGENT_SERVICE` refused; `ask` lets any signed-in human send a Darja / Arabizi / French message; `status` says whether the agent stack is installed and which LLM mode is active (`offline` when no real `GROQ_API_KEY` is set), never a key. Answers `503` when LangGraph is not installed (`apps/api/agent_views.py`) |
| `/api/v1/approvals/` | `GET`, `POST` | `IsHumanApprover` (`REGIONAL_AUDITOR` scoped or `NATIONAL_ADMIN`); blocks `AGENT_SERVICE`, submitters, contractors, and cross-municipality actors |
| `/api/v1/settlements/` (`+ POST /request/`, `/{id}/receipt/`) | `GET`, `POST` | Scoped read returning settlement status and nested `OnChainReceipt`; `request`/`receipt` restricted to `REGIONAL_AUDITOR`, `NATIONAL_ADMIN`, or `AGENT_SERVICE` |
