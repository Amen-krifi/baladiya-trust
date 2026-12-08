# Dashboard audit (8 December 2026)

Scope: `dashboard/` (Streamlit) and the Django pieces it relies on (`apps/accounts`, `apps/api`,
`apps/governance`, `apps/budgeting`, `apps/works`, `apps/chain`, `agent/`).

## How the pieces talk

Streamlit only calls the Django API over HTTP (`dashboard/api.py`), with the SimpleJWT access token of the
signed-in user. It never opens the database. Data is cached per access token (`st.cache_data` keyed on the
token), so one user's data is never served to another. Live updates come from Django Channels through a
background WebSocket listener (`dashboard/live.py`). Every permission is enforced by Django: SimpleJWT
rejects inactive users on every request (REST, GraphQL and WebSocket all use `JWTAuthentication.get_user`).

## What already works

- Four role-specific interfaces built from one page registry (`pages_for` in `dashboard/app.py`).
- Sign-in by username or email, role-choice check (mismatch closes the session), JWT refresh, server logout.
- Citizen sign-up with all 350 municipalities; password reset and change; notifications; profile.
- National/regional dashboards, sites, telemetry (inspection packets, not sensors), geo-monitoring, approvals
  (proposals, inspections, anomalies, payments with on-chain settlement), QF admin, AI centre, blockchain
  verification, reports (CSV/Excel/PDF), user management, read-only service monitor.

## Incorrect or misleading

1. The sign-up form shows a "cooperative member" field that the backend discards.
2. The terms checkbox looks like recorded consent, but nothing is stored.
3. The service-account option is shown on the public sign-in page in every environment.
4. KPI cards show `0` when a figure is missing, which reads as a real zero.
5. The welcome text says payments are "inscrit sur la blockchain" without saying that only confirmed
   settlements are; the hero is tall enough to push the sign-in form below the fold on laptops.
6. Role labels and descriptions do not match the agreed wording.

## Incomplete

1. No contractor interface, although the backend supports it (`is_contractor` + `ContractorAssignment`,
   `milestones/{id}/submit-progress/`, `inspections/upload-evidence/`, human-only verification).
2. Staff and service accounts can only be created by an admin; there is no request/approval workflow,
   no first-admin bootstrap, no service-account expiry, rotation or revocation.
3. Maps silently drop municipalities without coordinates (347 of 350) instead of listing them.
4. The sign-up and password tabs are not all disabled when the backend is down.

## To improve (after the above)

Visual consistency (palette, spacing, fewer emojis), translation keys instead of hard-coded French,
chart labels/units, empty states, and the per-role pages described in the brief.

## Facts that stay as they are

No physical sensors; no voice transcription; no Merkle root (receipts checked one by one); no deficit
forecast; agent needs langgraph/mcp/scikit-learn and runs in offline/template mode without an LLM key;
347 municipalities have no coordinates; map tiles need internet; a browser refresh ends the session.

## Status after the fixes (same day)

| Item | Status |
|---|---|
| Incorrect 1: unused cooperative field | removed from the sign-up form |
| Incorrect 2: terms not recorded | `terms_accepted_at` + `terms_version` stored at sign-up; the version is shown on the form |
| Incorrect 3: service option always shown | hidden unless demo mode or `DASHBOARD_SHOW_SERVICE_ACCOUNTS=1` |
| Incorrect 4: missing KPI shown as 0 | tiles read "Données indisponibles" |
| Incorrect 5: blockchain wording, tall hero | wording says only confirmed settlements are on-chain; two-column sign-in page |
| Incorrect 6: role wording | labels and descriptions follow the agreed text |
| Incomplete 1: no contractor interface | "Mes chantiers" page, assigned projects only; verified milestones locked server-side |
| Incomplete 2: no staff/service workflow | requests + approval, bootstrap, service expiry/rotation/revocation (see `dashboard-platform.md`) |
| Incomplete 3: maps drop municipalities | the national map lists the communes it cannot place |
| Incomplete 4: forms usable while backend down | every form disabled, with a retry button |
