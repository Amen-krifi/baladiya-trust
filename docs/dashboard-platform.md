# Role-based dashboard (Streamlit)

One Streamlit app (`dashboard/app.py`) for the four roles. Every figure comes from the Django API; the
dashboard decides nothing on its own. The backend re-checks every permission, so hiding a page is only
convenience, never the security boundary.

## Run it locally

```powershell
pip install -r requirements.txt            # includes langgraph, mcp, scikit-learn: the AI assistant needs them
python manage.py migrate
python manage.py load_municipalities --apply   # all 350 municipalities of the 24 governorates (idempotent)
python manage.py shell -c "exec(open('grpc_service/seed_demo_data.py', encoding='utf-8').read(), {'__name__': '__main__'})"
                                            # Sbeitla worksite (must run through manage.py shell: it uses the Django models)
python manage.py shell -c "exec(open('dashboard/demo_seed.py', encoding='utf-8').read(), {'__name__': '__main__'})"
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
| `demo-contractor` | COOP_MEMBER + `is_contractor` | Sbeitla; assigned to the lighting project only |
| created by approving a service request (or `python manage.py create_service_account <name>`) | AGENT_SERVICE | read-only monitor |

The sign-in page starts with **"Vous êtes :"** (citizen, regional auditor, national admin and, only in demo
mode or with `DASHBOARD_SHOW_SERVICE_ACCOUNTS=1`, service account). Signing in with an account of another role
is refused and the session is closed at once; the backend permissions stay the real boundary.

Tabs: **Se connecter**, **Créer un compte**, **Suivre ma demande**, **Mot de passe oublié**. When the backend
cannot be reached, the page says so and every form is disabled.

### Creating accounts

| Account type | How | Active |
|---|---|---|
| Citizen | sign-up form (governorate → municipality among 350, dialect, terms with version) | at once; consent date and terms version are stored |
| Regional auditor | request form (identity, organisation, position, requested municipality, reason, optional PDF/JPG/PNG, password) | after a national admin approves; the admin may change the municipality |
| National admin | same request form | after another national admin approves and re-enters their own password |
| Service account | request form (service name, description, technical owner, responsible admin, permissions, environment, expiry) | on approval the server generates the credentials and shows them **once** to the approving admin |

Statuses: `PENDING_APPROVAL`, `ADDITIONAL_INFORMATION_REQUIRED`, `APPROVED`, `REJECTED`, `EXPIRED` (after
`ACCOUNT_REQUEST_TTL_DAYS`, default 30), `CANCELLED`. A pending account cannot sign in: with the right password
the sign-in page says the request is waiting (with a wrong password it gives the usual generic answer).
Applicants follow their request on **Suivre ma demande** (username/email + password, or request number + contact
email for a service request), answer questions and cancel.

National admins review requests on **Demandes de création de comptes**: filters, details, supporting document,
approve / reject (reason) / ask for information; nobody can approve their own request. The second tab lists
service accounts with rotation (new password shown once, old tokens revoked) and revocation. Every step is audited.

First national admin (empty database): set `BOOTSTRAP_ADMIN_SECRET`, then
`BOOTSTRAP_ADMIN_PASSWORD=... python manage.py bootstrap_national_admin <username> <email>` (or
`POST /api/auth/bootstrap-admin/` with the secret). It works once, only while no active national admin exists;
remove both values afterwards.

You can sign in with your username **or** your email (when that email belongs to exactly one account).

## Pages by role

| Group | Citizen | Regional auditor | National admin |
|---|---|---|---|
| Home | Citizen portal | Regional dashboard | National dashboard (KPIs, governorate comparison, Folium map, finances, alerts) |
| Participation / Monitoring | Projects near me, My proposals (with photo/PDF attachments), Quadratic funding, History, Assistant; contractors also get **Mes chantiers** | Sites, Telemetry & anomalies (auto-refresh every 15 s), Geo-monitoring, Citizen proposals, Budget & QF | same as auditor, all municipalities |
| Decisions | — | Approvals, Quadratic funding, AI center | same |
| Trust | Blockchain transparency | Blockchain transparency, Reports (CSV / Excel / PDF) | same |
| Account | Notifications, Profile | Notifications, Profile | Notifications, Profile |
| Administration | — | — | Users (create, edit, deactivate; every change is audited), Demandes de création de comptes |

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
| `POST /api/auth/registration-requests/` (+ `status/`, `respond/`, `cancel/`) | public, throttled (`REGISTRATION_THROTTLE_RATE`) | account requests for auditor, national admin and service accounts; applicant self-service |
| `POST /api/auth/bootstrap-admin/` | public, needs `BOOTSTRAP_ADMIN_SECRET` | first national admin, once |
| `/api/v1/admin/registration-requests/` (list, detail, `document/`, `approve/`, `reject/`, `request-info/`) | NATIONAL_ADMIN | review; locked, no self-approval, step-up password for NATIONAL_ADMIN |
| `/api/v1/admin/service-accounts/` (list, detail, `rotate/`, `revoke/`) | NATIONAL_ADMIN | expiry, rotation and revocation; revoked or expired accounts are refused on every request |
| `GET /api/v1/projects/assigned/` | contractors | projects they are explicitly assigned to; `milestones/{id}/submit-progress/` refuses verified milestones |
| `POST /api/v1/agent/run/`, `/ask/`, `/decide/`, `GET /agent/status/` | humans (run/decide: approvers in scope) | the LangGraph agent; answers **503** when langgraph is not installed. Same functions and rules as Person B's `/api/v1/agent-executions/run/` and `/{id}/decide/` (both call `agent/service.py`) |

Login is throttled (`LOGIN_THROTTLE_RATE`, default 30/min). The new settings are listed in `.env.example`.

Data commands:

- `python manage.py load_municipalities [--apply]`: adds the 350 municipalities from
  `apps/governance/data/tunisia_municipalities.json` (source: French Wikipedia list; ISO 3166-2:TN codes).
  Existing codes and names already present in the same governorate are skipped. No coordinates are set.
- `python manage.py repair_text_encoding [--apply]`: repairs text stored double-encoded ("RÃ©seau" instead
  of "Réseau"). This happened when a seed file was run with `open(...).read()` without `encoding='utf-8'`
  on Windows; the seed instructions now pass the encoding.

## Limits (stated, not hidden)

- **No sensor telemetry.** The project has no soil-moisture, flow, temperature, stock or light sensors.
  "Telemetry" here means field inspection packets: progress, distance to the worksite, GPS accuracy.
- **No voice transcription.** The voice upload on the assistant is shown disabled; there is no Whisper model.
- **No Merkle root.** Receipts are verified one by one against the contract (`Verify on-chain`).
- **Forecasted deficit** is shown as "—": there is no forecasting model.
- **The agent needs langgraph, mcp and scikit-learn** (in `requirements.txt`). Without them the AI pages say
  so and the endpoints answer 503. Without an LLM key it runs in offline mode (template answers).
- Agent confidence is shown as recorded: a percentage for older runs, faible / moyenne / élevée for the live agent.
- The 347 added municipalities have no map coordinates yet: they appear in lists, and the national map lists
  them under the map instead of placing them.
- KPI tiles show "Données indisponibles" when the backend has no figure, never a made-up 0.
- Account e-mails use the configured `EMAIL_BACKEND` (console by default): nothing leaves the machine locally.
- Refreshing the browser signs you out (Streamlit session state); the token refreshes itself while you work.
- Map tiles come from OpenStreetMap, so the map needs internet access.

## Tests

- Full suite: 398 passed, 1 skipped (SQLite + Anvil); 3 files not collected locally because grpc is not installed.
- `tests/test_account_requests.py`: 20 tests for the request-and-approval workflow, bootstrap, service
  accounts (rotation, revocation, expiry) and contractor assignments.
- `tests/test_platform_backend.py`: 23 tests for notifications, user management, passwords, stats, agent
  endpoints, email login, unique sign-up email, round summary, attachments, the municipality loader and the
  text-encoding repair.
- The dashboard pages were rendered for every role with Streamlit's `AppTest` against a live backend, and
  checked in a browser (national dashboard, map, sidebar, Darja/RTL).
