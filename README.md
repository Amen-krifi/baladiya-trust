# Baladiya-Trust

**DS2 Capstone 2026–2027 — Track 4:** *Participatory Municipal Budgeting, Quadratic Funding & Geo-Verified Public Works Engine*.

Baladiya-Trust is a multi-protocol Tunisian civic-tech platform that lets citizens propose local infrastructure projects in **Tunisian Darja and/or French**, groups duplicate requests with AI, allocates municipal matching funds via **Quadratic Funding (QF)**, monitors contractor execution through **geo-tagged gRPC inspections and ML anomaly detection**, enforces **human auditor approval gates**, and settles verified tranches on a **Solidity smart contract** with live dashboard visibility.

---

## How the System Works (End-to-End Flow)

1. **Citizen Proposals & Support:** Citizens (`COOP_MEMBER`) register under an active municipality, submit Darja/French public-works proposals (`ROADS`, `LIGHTING`, `WATER_SANITATION`, `WASTE_COLLECTION`, `GREEN_SPACES`, `PUBLIC_BUILDINGS`), and contribute or express verified support inside open `FundingRound` windows.
2. **AI Clustering, Costing, QF & Sybil Detection:** The AI layer (`LangGraph` + `BaladiyaTreasuryMCP` + skills + `IsolationForest`) clusters similar proposals without deleting originals, estimates costs, flags Sybil vote bursts, and computes Quadratic Funding allocations on `MONETARY_TND` contributions.
3. **Project & Milestone Execution:** Approved proposals become `WorkProject` records backed by a municipal `BudgetEnvelope` (`total`, `reserved`, `allocated`, `disbursed` in exact TND millimes) with scheduled `Milestone` and `Tranche` records.
4. **Geo-Verified Inspections & ML Anomaly Review:** Field inspection packets arrive via REST or `gRPC` telemetry streams, are checked against worksite radius (Haversine distance) and SHA-256 evidence hashes, and are scanned for progress/geo anomalies.
5. **Human Policy Gate & On-Chain Settlement:** An independent `REGIONAL_AUDITOR` or `NATIONAL_ADMIN` reviews inspections/anomalies and explicitly approves the `Tranche`. The Web3 service calls `BaladiyaTrustLedger.sol` on Foundry Anvil using salted privacy commitments and an `idempotency_key`; the backend marks the tranche `SETTLED` only after the transaction receipt and emitted event are verified.
6. **Live Command Center & Alerts:** Authorized REST, Strawberry GraphQL (`DataLoader`), Django Channels WebSockets, and `n8n` workflows power the real-time municipal dashboard.

---

## Team Architecture & Ownership

| Member | Ownership | Key Folders / Modules |
|---|---|---|
| **Person A** | Central Django 6 backend, PostgreSQL schema & constraints, SimpleJWT + RBAC + municipal scoping, REST v1 APIs, Strawberry GraphQL + `DataLoader`, typed Pydantic service contracts, financial/chain invariants | [`config/`](config/), [`apps/`](apps/), [`docs/`](docs/), [`tests/`](tests/) |
| **Person B** | `LangGraph` orchestration, `FastMCP` (`BaladiyaTreasuryMCP`), Track 4 skills (`DarjaProposalClustererSkill`, `QuadraticFundingMathSkill`, `ZKSoulboundResidencyVoterSkill`), cost estimator, `IsolationForest` / Z-Score ML detectors, progress forecaster | [`agent/`](agent/), [`mcp_server/`](mcp_server/), [`ml/`](ml/) |
| **Person C** | Solidity smart contracts, Foundry Anvil deployment, `Web3.py` transaction & receipt verification, salted residency commitment / nullifier primitives | [`contracts/`](contracts/) |
| **Person D** | `proto3` / gRPC streaming server, telemetry simulator, Channels/SSE consumers, Streamlit + Plotly/Folium command center, `n8n` boundary workflows | [`protos/`](protos/), [`grpc_service/`](grpc_service/), [`simulator/`](simulator/), [`dashboard/`](dashboard/), [`workflows/`](workflows/) |

---

## Core Tech Stack
- **Backend & Data:** Python 3.14, Django 6.1, PostgreSQL 16, Redis 7, Django Channels / Daphne (ASGI)
- **APIs & Auth:** Django REST Framework, SimpleJWT (with token blacklisting), Strawberry GraphQL + `BatchDataLoader`, Pydantic v2 DTOs
- **AI / ML:** LangGraph, FastMCP, scikit-learn (`IsolationForest`)
- **Web3 & Privacy:** Solidity (`^0.8.20`), Foundry Anvil (`ChainID 31337`), Web3.py, salted commitments & nullifiers
- **Streaming & UI:** gRPC (`proto3`), Streamlit, Plotly, n8n, Docker Compose

---

## Quickstart — Windows PowerShell (Backend Local Setup)

For the complete run (blockchain, dashboard, telemetry, demo accounts) and a guided tour, see [`docs/RUN_GUIDE.md`](docs/RUN_GUIDE.md).

```powershell
# 1. Create environment file (never commit .env)
Copy-Item .env.example .env

# 2. Create & activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# 3. Run checks and automated test suite (isolated SQLite test mode)
$env:DJANGO_ENV = "test"
$env:USE_SQLITE_FOR_TESTS = "True"
python -m compileall -q config apps tests manage.py
python manage.py check
python manage.py makemigrations --check --dry-run
pytest -v
```

---

## Quickstart — Docker Compose Stack

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose ps
```

Person D's part (gRPC telemetry, command center, live updates, n8n); see [`docs/person-d-guide.md`](docs/person-d-guide.md):
```powershell
docker compose --profile ui up -d --build                    # + dashboard on http://localhost:8501
docker compose run --rm simulator --realistic 6 --delay 4    # fake field reports over gRPC
```
n8n (alerts and the morning digest) runs on http://localhost:5678.

Useful service commands:
- **PostgreSQL (`psql`):** `docker compose exec db psql -U baladiya_user -d baladiya_trust`
- **Backend Logs:** `docker compose logs -f backend`
- **Local `manage.py` against Docker Postgres** *(set `POSTGRES_HOST=localhost` and `USE_SQLITE_FOR_TESTS=False` in `.env`)*:
  ```powershell
  docker compose up -d db redis
  python manage.py migrate
  python manage.py createsuperuser
  ```

---

## Key Backend Endpoints & Documentation
- **Health & Readiness:** `GET /api/health/`, `GET /api/ready/`
- **Auth (SimpleJWT):** `POST /api/auth/register/`, `/login/`, `/refresh/`, `/logout/`, `GET/PATCH /api/auth/me/`
- **REST v1:** `/api/v1/{municipalities,budgets,funding-rounds,contributions,proposals,projects,milestones,inspections,anomalies,agent-executions,approvals,settlements}/`
- **Dashboard support:** `/api/v1/stats/overview/`, `/api/v1/notifications/`, `/api/v1/admin/users/`, `/api/auth/password/{change,reset,reset/confirm}/`, `/api/v1/funding-rounds/{id}/summary/`, `/api/v1/proposals/{id}/attachment/`, `/api/v1/agent/{run,ask,decide,status}/` (see [`docs/dashboard-platform.md`](docs/dashboard-platform.md))
- **GraphQL:** `POST /graphql/`
- **Channels WebSocket:** `ws/municipalities/<municipality_id>/events/`

### Documentation Index
- [`docs/RUN_GUIDE.md`](docs/RUN_GUIDE.md) — **Start here:** run the whole platform (local or Docker) and walk through it role by role
- [`docs/domain-uml.md`](docs/domain-uml.md) — ERD, end-to-end sequence diagram, canonical status enums, and QF semantics
- [`docs/auth-and-rbac.md`](docs/auth-and-rbac.md) — Official 4 roles, JWT claims, municipal scoping, and contractor rules
- [`docs/api-contracts.md`](docs/api-contracts.md) — REST v1 endpoints, filters, and permissions
- [`docs/graphql-contracts.md`](docs/graphql-contracts.md) — Nested GraphQL schema, DataLoader rules, and sample query
- [`docs/shared-services.md`](docs/shared-services.md) — Typed Python & HTTP service contracts for Persons B, C, and D
- [`docs/traceability-matrix.md`](docs/traceability-matrix.md) — Professor/Track 4 requirements-to-code-to-test matrix
- [`docs/starter-template-alignment.md`](docs/starter-template-alignment.md) — Track 01 starter template → Track 04 mapping
- [`docs/person-b-ai-mcp-ml.md`](docs/person-b-ai-mcp-ml.md) — Person B: LangGraph agent, BaladiyaTreasuryMCP, Track 4 skills, ML detectors, how to run and test
- [`docs/person-b-defense.md`](docs/person-b-defense.md) — Person B: pitch, design decisions, likely questions, limitations
- [`docs/dashboard-platform.md`](docs/dashboard-platform.md) — Role-based Streamlit platform: how to run it, demo accounts, pages per role, new endpoints, stated limits
- [`docs/person-d-guide.md`](docs/person-d-guide.md) — Person D: run the telemetry, dashboard, live updates and n8n; demo script
- [`docs/person-d-defense.md`](docs/person-d-defense.md) — Person D: pitch, design decisions, likely questions, limitations
