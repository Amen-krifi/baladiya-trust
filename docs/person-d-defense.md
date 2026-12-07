# Individual defense preparation: Person D (field telemetry, live dashboard, automation)

## 1. Two-minute pitch

> Baladiya-Trust lets citizens decide how municipal money is spent and then follow it to the worksite. My part is
> the **field side and the screens**: how inspection reports arrive, how they are checked, and how people see what
> happens, as it happens.
>
> Field reports come in over **gRPC** with a `proto3` contract, one at a time or as a stream. My server validates
> every report (coordinates, progress, project, milestone, timestamps), checks the location against the worksite
> radius with the **Haversine** distance and the GPS accuracy, and stores it through Person A's REST API as a
> service account. A report outside the radius is **stored and flagged for a human**, never called fraud.
> A simulator replays 17 scenarios, including invalid data, repeats and a server that is down.
>
> Every stored event then reaches the **Streamlit command center live**, through Django Channels and Redis. Eight
> pages cover proposals, quadratic funding, public works, geo monitoring, anomalies, the AI agent and the
> blockchain ledger, and they respect roles: a citizen sees totals but never exact field positions.
> Finally, **n8n** turns what needs a human into a French/English alert, and sends a morning digest.
> It is covered by 146 automated tests, and everything starts with Docker Compose.

## 2. What I built (with evidence)

| Deliverable | Where |
|---|---|
| gRPC contract (unary + client streaming) | `protos/telemetry.proto`, generated code in `grpc_service/generated/` |
| gRPC server: validation, geo check, idempotency | `grpc_service/server.py`, `processor.py`, `geo.py` |
| Real backend connection (JWT service account, retry, refresh) | `grpc_service/http_backend.py` |
| Field simulator with 17 edge-case scenarios | `simulator/inspection_simulator.py` |
| Live updates: events to WebSockets, JWT on the handshake | `apps/realtime/bridge.py`, `auth.py`, `config/asgi.py` |
| Command center, 8 role-aware pages | `dashboard/app.py`, `dashboard/views/`, `dashboard/ui/` |
| Dashboard live listener (reconnect, token renewal) | `dashboard/live.py` |
| n8n alerts and morning digest | `workflows/*.json`, `apps/realtime/n8n.py` |
| Docker: telemetry image, simulator, dashboard, n8n | `grpc_service/Dockerfile`, `docker-compose.yml`, `.dockerignore` |
| Demo data and logins | `dashboard/demo_seed.py`, `grpc_service/seed_demo_data.py` |
| Tests: 127 local + 19 against the database | `tests/test_grpc_server.py`, `test_processor.py`, `test_http_backend.py`, `test_simulator.py`, `test_geo_verification.py`, `test_dashboard.py`, `test_dashboard_live.py`, `test_n8n_workflows.py`, `test_realtime_bridge.py`, `test_n8n_forwarding.py` |
| How to run and the demo script | `docs/person-d-guide.md` |

## 3. Design decisions and why

| Decision | Why |
|---|---|
| gRPC for field reports, REST for storage | gRPC gives a typed contract and streaming for devices; storing through Person A's REST API keeps **one** place that owns validation rules and permissions. |
| Outside the radius = stored + flagged, not rejected | GPS drift, a storage yard across the street or a wrong pin all happen. Rejecting would lose evidence; flagging lets a human decide. |
| GPS accuracy in the check ("uncertain") | A 250 m accuracy on a 500 m radius cannot prove anything either way, so it is neither verified nor outside. |
| Idempotent `event_id` | Phones retry on bad networks. The same report sent twice is stored once (the API answers 200 instead of 201). |
| Events sent **after commit** | A rolled-back write must never appear on a screen or in an alert. |
| One hook on `Inspection` saves | Inspections arrive by REST, gRPC or the service layer; one hook covers all paths and avoids sending twice. |
| JWT in the WebSocket **header**, never the URL | URLs end up in logs. The dashboard's server-side client can send headers. |
| No coordinates in live events or alerts | Positions stay behind the REST API's role checks; events carry distances and statuses only. |
| Dashboard reads only, never recalculates | QF, statuses and "paid" come from the backend; the screen never invents a state. |
| Colors with icon + label | Status is never color-only (color-blind safe); palette validated for contrast. |
| n8n decides what needs a human | The rules are visible and editable by non-developers; the backend just hands over safe events. |
| Shared secret on the n8n webhook | Anyone on the network could otherwise post fake alerts. |

## 4. Likely questions and answers

**Why not let the gRPC server write to the database directly?**
Then validation and permissions would exist twice and drift apart. It uses a service account and the same REST
endpoint as everyone else, so Person A's rules apply.

**What happens if the backend is down when a report arrives?**
The server answers `BACKEND_UNAVAILABLE` and the device keeps the report and retries; thanks to the `event_id`,
the retry cannot create a duplicate.

**How do you compute the distance?**
Haversine on the mean Earth radius (6 371 km). Over a few hundred metres the error versus an ellipsoid model is far
below GPS accuracy, which is why the accuracy is part of the decision.

**How do live updates reach the right people?**
Each municipality has its own Channels group. On connect, the user (from the JWT) must belong to that municipality
(national admins can join any); anomaly events are filtered out for citizens.

**Isn't the dashboard a security risk?**
It only reads, with the signed-in user's own token, so it cannot see more than the API allows. Exact field
coordinates are shown only to auditors and admins; the live feed never contains them.

**What did you find while integrating?**
Idle WebSockets crashed after about 15 seconds: redis-py 8 reads with a 5-second timeout, the same as
channels_redis' 5-second wait. I fixed the channel-layer setting and documented why. I also found the Docker image
included the real `.env` file, so I added a `.dockerignore`.

**Why Streamlit?**
It is Python like the rest of the stack and fast to iterate. I added a theme, custom components and Plotly charts
so it reads as a product, and kept the logic in plain modules (`api.py`, `data.py`, `live.py`) that are unit-tested.

## 5. Honest limitations (say them before you are asked)

* A full browser reload starts a new Streamlit session, so you sign in again.
* The email steps in n8n are switched off until someone configures an SMTP account.
* The service account workaround: `grpc-telemetry` is assigned to the demo municipality because the projects API
  scopes it; Person A should exempt service accounts.
* Live events reach one process per municipality group; very large numbers of dashboards would need the
  dashboard to share one listener.
* The digest only sees the municipality of the account it signs in with.

## 6. If I had more time

* A real mobile client for inspectors (the gRPC contract is ready for it).
* Map tiles that work offline for areas with weak connectivity.
* A `geo_status` field stored by the backend, so the dashboard does not recompute it for display.
* Per-user alert preferences (which municipalities, which severities, which channel).

## 7. Before the defense: checklist

- [ ] `docker compose --profile ui up -d --build`, then `docker compose ps`: everything healthy
- [ ] `.env` has `GRPC_BACKEND_PASSWORD`, `N8N_WEBHOOK_SECRET`, `N8N_BACKEND_USERNAME`/`PASSWORD`
- [ ] Demo data loaded (see `docs/person-d-guide.md`)
- [ ] n8n owner account created at http://localhost:5678
- [ ] Rehearse the demo script once, including `docker compose run --rm simulator --realistic 6 --delay 4`
- [ ] Run both test commands from the guide
