# Person D: run it and demo it

Person D owns the field side and the screens: gRPC inspection telemetry, the field simulator,
live updates over WebSockets, the Streamlit command center and the n8n alerts.

```
 field app / simulator ──gRPC──▶ grpc-telemetry ──REST──▶ backend (Person A) ──▶ PostgreSQL
                                (validate + geo check)        │  after commit
                                                              ├──▶ Redis ──WebSocket──▶ dashboard (Live box, toasts)
                                                              └──▶ n8n webhook ──▶ French/English alert (+ email, off)
                         n8n morning digest ──read-only REST──▶ backend
```

## 1. One-time setup

In `.env` (copied from `.env.example`, never committed), fill in the Person D lines:

| Setting | What it is |
|---|---|
| `GRPC_BACKEND_PASSWORD` | password of the `grpc-telemetry` service account (Step 8c) |
| `N8N_WEBHOOK_SECRET` | any long random string; shared by backend and n8n |
| `N8N_BACKEND_USERNAME` / `N8N_BACKEND_PASSWORD` | read-only account for the morning digest (e.g. `demo-auditor`) |
| `DEMO_USER_PASSWORD` | password the demo seed gives `demo-admin`, `demo-auditor`, `demo-citizen` (12+ characters) |

Then load the demo data once (3 municipalities, proposals, QF round, works, inspections, anomalies,
agent runs, settlements, and the demo logins):

```powershell
docker compose up -d --build
docker compose cp grpc_service/seed_demo_data.py backend:/tmp/seed_grpc.py
docker compose exec backend python manage.py shell -c "exec(open('/tmp/seed_grpc.py', encoding='utf-8').read(), {'__name__': '__main__'})"
docker compose cp dashboard/demo_seed.py backend:/tmp/seed_dash.py
docker compose exec backend python manage.py shell -c "exec(open('/tmp/seed_dash.py', encoding='utf-8').read(), {'__name__': '__main__'})"
```

(`docker compose cp` avoids the PowerShell 5.1 BOM problem with piped scripts. Both seeds run only once.)

## 2. Start everything

```powershell
docker compose --profile ui up -d --build
docker compose ps
```

| What | Where |
|---|---|
| Command center (Streamlit) | http://localhost:8501 |
| Backend API | http://localhost:8000 |
| gRPC telemetry | `localhost:50051` |
| n8n editor | http://localhost:5678 (first visit: create the local owner account) |

Demo logins (password: `DEMO_USER_PASSWORD` in your `.env`, local demo only):
`demo-admin` (national admin, all municipalities), `demo-auditor` (regional auditor, Sbeitla),
`demo-citizen` (citizen, Sbeitla).

## 3. Demo script (about 6 minutes)

1. **Login and scope.** Sign in as `demo-admin`. Show the scope picker (all municipalities or one).
   Overview: KPI tiles, field activity by location check, budget envelopes, "Needs a human".
2. **Citizens and money.** *Proposals*: Darja and French proposals, AI clusters with the originals kept.
   *Budget & QF*: direct contributions vs QF matching; "many voices beat big wallets".
3. **Field, live.** Open *Geo monitoring*, then in a terminal send fake inspections through gRPC:
   ```powershell
   docker compose run --rm simulator --realistic 6 --delay 4
   ```
   Watch the sidebar **Live** box and the toasts; the KPI numbers update by themselves.
   Point at an orange "Field report to check": outside the radius means *a human checks*, never *fraud*.
4. **Edge cases.** Show that bad data is refused with a clear reason, and a repeat is stored only once:
   ```powershell
   docker compose run --rm simulator --exclude unconfigured_project
   ```
   (`unconfigured_project` cannot exist in the real database, which requires worksite coordinates.)
5. **Alerts.** Open n8n → *Baladiya-Trust · Field alerts* → *Executions*: the French/English alert written
   for the out-of-radius report. Show that a call without the secret gets 401.
6. **Digest.** Open *Morning digest* → *Execute workflow*: counts and the short summary.
7. **Roles and privacy.** Sign out, sign in as `demo-citizen`: only Sbeitla, no Anomalies or AI agent pages,
   and *Geo monitoring* shows worksites but no field positions (🔒 note).
8. **Trust.** *Blockchain ledger*: confirmed vs pending settlements with transaction hashes; nothing is
   shown as paid until the chain confirms.

## 4. Tests

```powershell
# Local (no Docker needed): gRPC, simulator, dashboard, live listener, workflow files
.\.venv\Scripts\python.exe -m pytest tests/test_grpc_server.py tests/test_processor.py tests/test_http_backend.py tests/test_simulator.py tests/test_geo_verification.py tests/test_dashboard.py tests/test_dashboard_live.py tests/test_n8n_workflows.py -q

# Backend side (needs the database): WebSocket bridge and n8n forwarding
docker compose run --rm -e DJANGO_ENV=test backend pytest tests/test_realtime_bridge.py tests/test_n8n_forwarding.py -q
```

## 5. When something does not work

| Symptom | Likely cause |
|---|---|
| `grpc-telemetry` keeps restarting | `GRPC_BACKEND_PASSWORD` missing or wrong in `.env` (`docker compose logs grpc-telemetry`) |
| Live box says "Reconnecting…" | backend down, or Redis not healthy (`docker compose ps`) |
| n8n alerts all answer 401 | `N8N_WEBHOOK_SECRET` empty, or n8n started before it was set: `docker compose up -d n8n-boundary backend` |
| Dashboard logs you out | a full browser reload starts a new Streamlit session; use the top menu instead |
| Changes in the n8n editor disappear | the files in `workflows/` are re-imported at start; export your edit back there |
