# Baladiya-Trust — Backend (Person A)

Track 4 (DS2 2026–2027): Participatory Municipal Budgeting, Quadratic Funding & Geo-Verified Public Works Engine.

## Phase 1 Foundation Setup

### Prerequisites
- Python 3.14+ (verified with Python 3.14.7 and Django 6.1.2)
- PostgreSQL 16 & Redis 7 (or Docker Desktop / Docker Compose)

### Environment Configuration
Copy `.env.example` to `.env` and fill in local development values (never commit `.env` or real credentials):

```powershell
Copy-Item .env.example .env
```

### Windows PowerShell (Local Virtualenv)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Run Django checks & tests (using isolated SQLite test flag when local Postgres is not running)
$env:DJANGO_ENV = "test"
$env:USE_SQLITE_FOR_TESTS = "True"
python manage.py check
python manage.py makemigrations --check --dry-run
pytest
```

### Docker Compose (PostgreSQL + Redis + Backend + Anvil + n8n)

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

*(Note: PostgreSQL service is named `db` to match the DS2 starter template; use `docker compose exec db psql -U baladiya_user -d baladiya_trust` to inspect PostgreSQL.)*

Health & readiness endpoints:
- `GET /api/health/` — liveness check
- `GET /api/ready/` — PostgreSQL readiness check
