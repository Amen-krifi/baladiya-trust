# Person D: notes for the team and the pull request

Ready-to-send messages. Copy them into the team chat; nothing here is secret.

## 1. Message to Person A (backend)

> Hi! My branch `Person-D` touches four of your files. Small changes, each with a reason:
>
> 1. **`config/settings.py`**: Redis channel layer now uses
>    `{"address": CHANNEL_REDIS_URL, "socket_timeout": 15}`. With redis-py 8 the default read timeout (5 s) equals
>    channels_redis' 5 s wait, so idle WebSockets crashed with "Timeout reading from redis" (close 1011).
> 2. **`config/asgi.py`**: added `JwtAuthMiddleware` inside `AuthMiddlewareStack`, so the dashboard can connect with
>    a JWT in the `Authorization` header (never in the URL). Session login still works.
> 3. **New app code in `apps/realtime/`** (`bridge.py`, `auth.py`, `n8n.py`, `apps.py`): domain events go to the
>    WebSocket group and to n8n **after commit**.
> 4. **Inspections created through REST don't call `publish_domain_event`.** I added a `post_save` hook on
>    `Inspection` (created only, after commit) so live updates work for REST, gRPC and the service layer. If you'd
>    rather publish from `ingest_inspection_packet`, tell me and I'll remove the hook so it doesn't send twice.
>
> Two requests, when you have time:
> * **Service accounts and projects:** the `grpc-telemetry` account (AGENT_SERVICE) only sees projects of its
>   own municipality, so I had to assign it to the demo one. Could AGENT_SERVICE be exempt from that scoping?
> * **A `geo_status` field on inspections** (verified / outside / uncertain) would let the dashboard show the
>   stored decision instead of working it out for display.

## 2. Message to everyone

> Person D is done and pushed on `Person-D` (gRPC telemetry, simulator, live dashboard, n8n). Before you pull:
>
> * **`requirements.txt`** gets `streamlit`, `plotly`, `requests`, `websockets`. The backend image rebuild takes
>   ~15 min the first time: `docker compose up -d --build`.
> * **New `.dockerignore`**: your `.env`, `.venv` and `.git` no longer get copied into Docker images
>   (they were before, so the image contained real secrets).
> * **Add these lines to your own `.env`** (see `.env.example`):
>   `N8N_WEBHOOK_SECRET` (any long random string), `N8N_BACKEND_USERNAME` / `N8N_BACKEND_PASSWORD`
>   (e.g. a regional auditor), `GRPC_BACKEND_USERNAME` / `GRPC_BACKEND_PASSWORD` (the `grpc-telemetry` account).
>   Without them `grpc-telemetry` restarts and n8n answers 401; nothing else breaks.
> * How to run and demo it: `docs/person-d-guide.md`.

## 3. Pull request: `Person-D` → `main`

**Title:** Person D: gRPC field telemetry, live command center and n8n alerts

**Description:**

```
## What this adds
- gRPC telemetry server (proto3, unary + client streaming): validates field inspections, checks the
  location against the worksite radius (Haversine + GPS accuracy) and stores them through the REST API
  with a service account. Outside the radius = stored and flagged for a human, never rejected or called fraud.
- Field simulator with 17 scenarios (bad data, repeats, backend down) and a realistic mode.
- Live updates: domain events -> Redis -> Django Channels WebSocket per municipality, sent after commit,
  JWT in the header, no coordinates in events, anomalies hidden from citizens.
- Streamlit command center: 8 role-aware pages, live box and toasts. It only reads: no QF recalculation,
  never shows "paid" before the chain confirms, exact positions only for auditors and admins.
- n8n: field alerts (FR/EN, shared-secret webhook) and a read-only morning digest. Email steps are off
  until SMTP is configured.
- Docker: telemetry image, simulator (profile `demo`), dashboard (profile `ui`), n8n; new .dockerignore.
- Docs: docs/person-d-guide.md, docs/person-d-defense.md.

## Shared files touched
- config/settings.py: Redis channel-layer socket_timeout 15 (fixes idle WebSocket crash with redis-py 8)
- config/asgi.py: JwtAuthMiddleware for WebSockets
- requirements.txt: streamlit, plotly, requests, websockets
- .env.example: N8N_* and GRPC_BACKEND_* lines
- docker-compose.yml: grpc-telemetry, simulator, dashboard, n8n services

## Tests
- Local: 127 passed (gRPC, simulator, dashboard, live listener, workflow files)
- Docker (database): 19 passed (WebSocket bridge, n8n forwarding)
- Merges cleanly into main (checked against 351bfe3).

## After merging
Everyone adds the new .env lines (see .env.example) and rebuilds: docker compose up -d --build

🤖 Generated with [Claude Code](https://claude.com/claude-code)
```
