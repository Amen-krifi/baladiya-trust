# Baladiya-Trust — Central Backend & Integration Contracts (Person A)

**Track 4 (DS2 2026–2027):** *Participatory Municipal Budgeting, Quadratic Funding & Geo-Verified Public Works Engine*.

Person A owns the canonical Django 6 backend, PostgreSQL schema/constraints, SimpleJWT + RBAC authorization, DRF REST APIs, Strawberry GraphQL + DataLoader layer, and typed shared service contracts for **Person B** (LangGraph / FastMCP / 3 skills / ML), **Person C** (Solidity / Foundry Anvil / Web3.py / residency commitment), and **Person D** (gRPC telemetry / simulator / Channels / Streamlit dashboard / n8n).

---

## Architecture & Documentation Map
- **Domain ERD, Sequence Diagram & Canonical Enums:** [`docs/domain-uml.md`](docs/domain-uml.md)
- **Starter Template Alignment (Track 01 → Track 04):** [`docs/starter-template-alignment.md`](docs/starter-template-alignment.md)
- **Authentication, 4 Official Roles & Contractor Scoping:** [`docs/auth-and-rbac.md`](docs/auth-and-rbac.md)
- **REST API v1 Reference:** [`docs/api-contracts.md`](docs/api-contracts.md)
- **Strawberry GraphQL & DataLoader Contract:** [`docs/graphql-contracts.md`](docs/graphql-contracts.md)
- **Shared Typed Service Layer (B / C / D):** [`docs/shared-services.md`](docs/shared-services.md)
- **Requirements Traceability Matrix:** [`docs/traceability-matrix.md`](docs/traceability-matrix.md)

---

## Quickstart — Windows PowerShell (Local Virtualenv)

### 1. Create Environment Config (Never Commit `.env`)
```powershell
Copy-Item .env.example .env
```

### 2. Setup Virtualenv & Pinned Dependencies
Verified with **Python 3.14.7** and **Django 6.1.3**:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 3. Run Checks, Migrations & Full Test Suite
Isolated SQLite test mode (does not touch your PostgreSQL dev database):
```powershell
$env:DJANGO_ENV = "test"
$env:USE_SQLITE_FOR_TESTS = "True"
python -m compileall -q config apps tests manage.py
python manage.py check
python manage.py makemigrations --check --dry-run
pytest -v
```

---

## Quickstart — Docker Compose (PostgreSQL + Redis + Backend + Anvil + n8n)

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

### Accessing PostgreSQL (`db` service)
```powershell
docker compose exec db psql -U baladiya_user -d baladiya_trust
```

### Running Local `manage.py` Against Docker PostgreSQL
Ensure `.env` has `POSTGRES_HOST=localhost` and `USE_SQLITE_FOR_TESTS=False`, then:
```powershell
docker compose up -d db redis
python manage.py migrate
python manage.py createsuperuser
```

---

## Key Backend Endpoints
- **Health & Readiness:** `GET /api/health/`, `GET /api/ready/`
- **Auth (SimpleJWT):** `POST /api/auth/register/`, `/login/`, `/refresh/`, `/logout/`, `GET/PATCH /api/auth/me/`
- **REST v1:** `/api/v1/{municipalities,budgets,funding-rounds,contributions,proposals,projects,milestones,inspections,anomalies,agent-executions,approvals,settlements}/`
- **GraphQL (DataLoader):** `POST /graphql/`
- **Channels WebSocket (Person D):** `ws/municipalities/<municipality_id>/events/`
