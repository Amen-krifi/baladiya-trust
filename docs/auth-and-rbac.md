# Authentication, Roles & RBAC Scoping (`Phase 3`)

## Official Roles (`UserRole`)
Baladiya-Trust preserves the four official DS2 2026–2027 role enum values in `apps/accounts/models.py`:

| Role | Scope | Capabilities & Restrictions |
|---|---|---|
| `COOP_MEMBER` | Assigned `municipality` | Submit proposals, contribute/support in open municipal funding rounds, read municipal public works & verified receipts. Cannot approve proposals/tranches or edit treasury budgets. |
| `REGIONAL_AUDITOR` | Assigned `municipality` | Read municipal proposals, inspections, anomalies, agent executions; review inspections/anomalies; record human approval decisions within own municipality. Cannot bypass municipal isolation or self-approve. |
| `NATIONAL_ADMIN` | National (all municipalities) | Manage municipalities, budgets, funding rounds, user/auditor provisioning, and national oversight. |
| `AGENT_SERVICE` | Explicit target scope | Machine-to-machine service identity for Person B's LangGraph/FastMCP/ML persistence. Cannot self-approve payments, issue `ApprovalRecord` financial approvals, or mark settlements `SETTLEMENT_CONFIRMED`. |

## Contractor Participation Coexistence
- Contractor participation does **not** invent a fifth official role.
- A `COOP_MEMBER` user with `is_contractor=True` and an active `ContractorAssignment` on a specific `WorkProject` can submit milestone progress and evidence for that project (`IsAssignedContractorOrAuditor`).
- `IsHumanApprover` explicitly blocks the proposal submitter, the project's `contractor_user`, any user with an active `ContractorAssignment` on the project, and `AGENT_SERVICE` from approving the milestone or payment tranche.

## SimpleJWT Endpoints & Claims
- `POST /api/auth/register/` — Registers `COOP_MEMBER` bound to an active `municipality_id`; rejects elevated roles.
- `POST /api/auth/login/` — Issues access & refresh JWT tokens with claims: `role`, `municipality_id`, `governorate`, `wallet_address`, `preferred_dialect`, `is_contractor`.
- `POST /api/auth/refresh/` — Refreshes access token.
- `POST /api/auth/logout/` — Blacklists refresh token (`token_blacklist`).
- `GET/PATCH /api/auth/me/` — Reads profile and updates only safe preferences (`preferred_dialect`, `wallet_address`, `first_name`, `last_name`).
