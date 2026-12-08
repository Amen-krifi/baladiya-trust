# Dashboard work report (8 December 2026)

Branch `dashboard-platform`. Commits: `659d1b5` (role choice, municipalities, accents, assistant), `009d6fb`
(account request backend), `8999c63` (sign-in page and request screens), `f09894f` (contractor page, KPIs, maps),
plus the documentation commit. Architecture unchanged: Streamlit only calls the Django API; every rule is
enforced by Django.

## 1. Problems found

See `docs/dashboard-audit.md`. In short: an unused cooperative field and an unrecorded terms checkbox on
sign-up; the service account offered on the public sign-in page; missing KPIs shown as 0; over-broad blockchain
wording; no contractor interface; no way to request staff or service accounts; maps silently dropping 347
municipalities; forms still usable when the backend was down. Found while testing: a contractor could reset a
milestone that an auditor had already verified.

## 2. Corrections

All items above are fixed (table at the end of the audit). Earlier the same day: all 350 municipalities on the
sign-in filters, double-encoded accents repaired in the database (`repair_text_encoding`), the role picker at the
start of sign-in, the AI assistant page working (missing packages installed, confidence words handled).

## 3. Visual improvements

Two-column sign-in page (brand and features on the left, forms on the right, fits a laptop screen); a backend
status that first says "Vérification de la connexion…" and then online/offline; role labels with one-line
descriptions; status pills for account requests; KPI tiles that say "Données indisponibles".

## 4. New functions

- Account requests for regional auditors, national admins and service accounts; citizens still sign up at once.
- "Suivre ma demande": status, answer an information request, cancel.
- "Demandes de création de comptes" for national admins: filters, details, supporting document, approve /
  reject / ask for information, service accounts with rotation and revocation.
- "Mes chantiers" for contractors.
- One-time first national admin bootstrap.

## 5. Backend changes

New models `AccountRequest` and `ServiceIdentity`; `User.terms_accepted_at` and `terms_version`; notification
kind `ACCOUNT_REQUEST`. JWT authentication refuses revoked or expired service accounts on REST, GraphQL and
WebSocket. Login explains a pending, refused or revoked account only after a correct password (`code` field).
Registration throttle. The admin users endpoint can no longer activate an account whose request is still open.
`submit-progress` refuses verified milestones.

## 6. Unavailable features (shown as such, not simulated)

No physical sensors (telemetry means inspection packets); no voice transcription; no Merkle root (receipts are
checked one by one); no deficit forecast; the agent runs in offline/template mode without an LLM key; 347
municipalities have no coordinates; real e-mail needs an SMTP `EMAIL_BACKEND` (console by default).

## 7. Files, migrations, endpoints, tests

Files (since `659d1b5^`): `.env.example`; `apps/accounts/{admin_api,authentication,models,registration,serializers,urls,views}.py`;
`apps/accounts/management/commands/bootstrap_national_admin.py`; `apps/api/{urls,views}.py`; `apps/graphql/views.py`;
`apps/notifications/models.py`; `apps/realtime/auth.py`; `config/settings.py`; `dashboard/{api,app,data,demo_seed,i18n,state}.py`;
`dashboard/ui/{components,theme}.py`; `dashboard/views/{account_requests,command,contractor,registration}.py` (3 new);
`docs/{dashboard-audit,dashboard-platform,dashboard-report}.md`; tests listed below.

Migrations: `apps/accounts/migrations/0004_user_terms_accepted_at_user_terms_version_and_more.py`,
`apps/notifications/migrations/0002_alter_notification_kind.py`.

Endpoints: `POST /api/auth/registration-requests/` and its `status/`, `respond/`, `cancel/`;
`POST /api/auth/bootstrap-admin/`; `/api/v1/admin/registration-requests/` (list, detail, `document/`,
`approve/`, `reject/`, `request-info/`); `/api/v1/admin/service-accounts/` (list, detail, `rotate/`, `revoke/`);
`GET /api/v1/projects/assigned/`.

Tests: new `tests/test_account_requests.py` (20 tests, including the contractor rules); `accept_terms` added
to the sign-up payloads in `test_auth_and_permissions.py`, `test_public_signup.py`, `test_e2e_workflow.py`,
`test_dashboard_signup.py`, `test_platform_backend.py`. No test was removed or weakened.

## 8. Test results

- Full suite after merging `main` (SQLite + local Anvil, gRPC tests included): **446 passed, 1 skipped**,
  0 failed (19 min). Earlier the same day, before the merge and without `grpcio`: 398 passed, 1 skipped.
- `forge test`: 55 passed. gRPC server + simulator against the live backend: 16/17 scenarios as expected (the
  17th, `unconfigured_project`, exists only with the in-memory stand-ins), realistic reports stored.
- Streamlit `AppTest` against the live backend: every page for national admin, regional auditor and citizen,
  the service monitor, the contractor page, and the sign-in flows (citizen, auditor request, pending login
  message, request tracking, service request, admin approval, one-time credentials not kept in session state):
  no exception.
- Browser check of the sign-in page and the auditor request form.

## 9. Remaining limitations

- A browser refresh ends the Streamlit session (no token is stored in the browser, on purpose).
- Applicants have no session: tracking asks for the password (or request number + e-mail) each time.
- The service-account option is hidden on production sign-in; services request access with the form in demo
  mode or through the API.
- Account e-mails go to the console unless SMTP is configured.
- The contractor page reports milestone progress only; evidence photos still go through the inspection flow.

## 10. Run it

```
python manage.py migrate
python manage.py load_municipalities --apply
python manage.py runserver 127.0.0.1:8000
streamlit run dashboard/app.py
```

Set `BACKEND_API_URL` for Streamlit, and `DASHBOARD_DEMO_MODE=1` only for a local demo. For an empty database,
create the first national admin with `bootstrap_national_admin` (see `docs/dashboard-platform.md`).

## 11. Project-wide review (8 December, evening)

After merging the latest `main` (Person B's forecast, agent endpoints and MCP updates), every part was checked:
Django `check` and `makemigrations --check`, `ruff`, `forge test` (55 passed), `docker compose config`, the n8n
JSON files, the gRPC server + simulator against the real backend, the MCP demo client, every dashboard page for
every role, and the full test suite (result in section 8).

Mistakes found and fixed:

| Where | Problem | Fix |
|---|---|---|
| `.env.example`, `agent/llm.py`, `apps/api/agent_views.py` | a fresh `.env` (placeholder `GROQ_API_KEY`, `LLM_PROVIDER=groq`) made the agent call Groq with a fake key and the status say "groq" | the placeholder counts as no key: offline mode, templates; `LLM_PROVIDER` empty in the example; test added |
| `dashboard/views/sites.py` | Person B's completion forecast was only in an unused page (`works.py`) | shown on **Chantiers → Avancement vs paiements**: dashed projection + French status and explanation |
| `dashboard/ui/theme.py` | pills with colour `warn` (pending requests, declared progress) were grey | `warn` accepted as an alias of `warning` |
| `dashboard/i18n.py` | key `search` defined twice (the second, without Darja, won) | duplicate removed |
| `docs/dashboard-platform.md` | `python grpc_service/seed_demo_data.py` crashes (`No module named 'apps'`) | run through `manage.py shell`, like the other seed |
| `docs/api-contracts.md` | two sets of agent endpoints looked like duplicates | documented: both call the same `agent/service.py` functions with the same rules |
| several files | unused imports / variable (`ruff` F401, F541, F841) | removed |

Checked and correct: municipality scoping in every viewset; `AllowAny` only on sign-in, sign-up, account requests,
password reset and public aggregates; the agent's human gate (only auditors and national admins decide, above
100,000 TND only a national admin; the AI never approves); the MCP tools are all read-only; placeholder
blockchain keys are ignored. Known and left as is: `tests/blockchain/test_dashboard_endpoints.py` re-declares an
imported pytest fixture (lint warning only); the `unconfigured_project` simulator scenario exists only with the
in-memory stand-ins.

How to run and demo everything: `docs/RUN_GUIDE.md`.
