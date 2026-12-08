# Role-based dashboard (Streamlit)

One Streamlit app (`dashboard/app.py`) for the four roles. Every figure comes from the Django API; the
dashboard decides nothing on its own. The backend re-checks every permission, so hiding a page is only
convenience, never the security boundary.

## Run it locally

```powershell
pip install -r requirements.txt            # streamlit, plotly, folium, streamlit-folium, xlsxwriter, matplotlib
python manage.py migrate
python grpc_service/seed_demo_data.py       # Sbeitla worksite (see the header of dashboard/demo_seed.py)
python manage.py shell -c "exec(open('dashboard/demo_seed.py').read(), {'__name__': '__main__'})"
                                            # demo data + demo-admin / demo-auditor / demo-citizen (needs DEMO_USER_PASSWORD)
python manage.py runserver 127.0.0.1:8000
```

In a second terminal:

```powershell
$env:BACKEND_API_URL = "http://127.0.0.1:8000"; $env:DASHBOARD_DEMO_MODE = "1"; streamlit run dashboard/app.py
```

`DASHBOARD_DEMO_MODE=1` adds a "demo accounts" panel to the sign-in page. It lists the usernames only; the
password stays in your `.env`. Leave it at `0` anywhere other than a local demo.

## Accounts

| Account | Role | Scope |
|---|---|---|
| `demo-admin` | NATIONAL_ADMIN | every municipality |
| `demo-auditor` | REGIONAL_AUDITOR | Sbeitla (auditors are scoped to **one municipality**, as in the backend RBAC) |
| `demo-citizen` | COOP_MEMBER | Sbeitla |
| any name, via `python manage.py create_service_account <name>` | AGENT_SERVICE | read-only monitor; password from `AGENT_SERVICE_PASSWORD` |

Citizens create their own account on the **Create account** tab (governorate → municipality, dialect, terms).
Staff accounts are created by a national admin on **Users**; nobody can register as staff.
You can sign in with your username **or** your email (when that email belongs to exactly one account).

## Pages by role

| Group | Citizen | Regional auditor | National admin |
|---|---|---|---|
| Home | Citizen portal | Regional dashboard | National dashboard (KPIs, governorate comparison, Folium map, finances, alerts) |
| Participation / Monitoring | Projects near me, My proposals (with photo/PDF attachments), Quadratic funding, History, Assistant | Sites, Telemetry & anomalies (auto-refresh every 15 s), Geo-monitoring, Citizen proposals, Budget & QF | same as auditor, all municipalities |
| Decisions | — | Approvals, Quadratic funding, AI center | same |
| Trust | Blockchain transparency | Blockchain transparency, Reports (CSV / Excel / PDF) | same |
| Account | Notifications, Profile | Notifications, Profile | Notifications, Profile |
| Administration | — | — | Users (create, edit, deactivate; every change is audited) |

AGENT_SERVICE accounts only see a read-only service monitor.

Languages: French (staff default), English, Arabic, Tunisian Darja; Arabic and Darja switch the layout to
right-to-left. Text without a translation falls back to French, then English.

## Backend added for the dashboard

| Endpoint | Who | What |
|---|---|---|
| `GET /api/v1/stats/overview/?fiscal_year=` | staff | KPIs, per-municipality rows, budget by category, monthly settlements; scoped server-side |
| `GET /api/v1/notifications/` (`?unread=1`), `POST {id}/read/`, `POST read-all/`, `GET unread-count/` | any signed-in user | own notifications only; created by signals (new proposal, status change, round open/closed, high/critical anomaly, suspended project, inspection, tranche awaiting approval, agent waiting for a human, settlement, failed receipt) |
| `/api/v1/admin/users/` (list, create, update, `activity/`) | NATIONAL_ADMIN | no deletion; no AGENT_SERVICE creation; making someone NATIONAL_ADMIN needs your own password again; you cannot change your own role or deactivate yourself |
| `POST /api/auth/password/change/` | signed-in user | needs the current password |
| `POST /api/auth/password/reset/`, `POST /api/auth/password/reset/confirm/` | public | same answer whether the account exists or not; one-time token; throttled (5/min) |
| `GET /api/v1/funding-rounds/{id}/summary/` | round's municipality | per-proposal contributors, totals, stored allocation and a live QF estimate; never participant identities; risk flags for staff only |
| `POST /api/v1/proposals/{id}/attachment/` | the proposal's author, while editable | multipart `file`, same checks as inspection evidence, at most 3 |
| `POST /api/v1/agent/run/`, `/ask/`, `/decide/`, `GET /agent/status/` | humans (run/decide: approvers in scope) | the LangGraph agent; answers **503** when langgraph is not installed |

Login is throttled (`LOGIN_THROTTLE_RATE`, default 30/min). The new settings are listed in `.env.example`.

## Limits (stated, not hidden)

- **No sensor telemetry.** The project has no soil-moisture, flow, temperature, stock or light sensors.
  "Telemetry" here means field inspection packets: progress, distance to the worksite, GPS accuracy.
- **No voice transcription.** The voice upload on the assistant is shown disabled; there is no Whisper model.
- **No Merkle root.** Receipts are verified one by one against the contract (`Verify on-chain`).
- **Forecasted deficit** is shown as "—": there is no forecasting model.
- **The agent needs langgraph.** Without it the AI pages say so and the endpoints answer 503.
- Refreshing the browser signs you out (Streamlit session state); the token refreshes itself while you work.
- Map tiles come from OpenStreetMap, so the map needs internet access.

## Tests

- Full suite: 282 passed (SQLite + Anvil); 9 files not collected locally because grpc, langgraph, scikit-learn or mcp is not installed.
- `tests/test_platform_backend.py`: 21 tests for notifications, user management, passwords, stats, agent
  endpoints, email login, unique sign-up email, round summary and attachments.
- The dashboard pages were rendered for every role with Streamlit's `AppTest` against a live backend, and
  checked in a browser (national dashboard, map, sidebar, Darja/RTL).
