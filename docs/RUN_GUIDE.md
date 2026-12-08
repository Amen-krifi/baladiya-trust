# Baladiya-Trust: run it and walk through it

This guide starts the whole platform on a Windows laptop and then walks through it role by role. Two ways to
run it:

* **A. Local (recommended for the demo):** Python + a local Anvil chain, SQLite, no Docker. About 10 minutes.
* **B. Docker Compose:** PostgreSQL, Redis, backend, Anvil, dashboard, gRPC telemetry, n8n in containers.

All commands are PowerShell, run from the repository root. Never commit `.env`.

---

## 0. What you need

| Tool | Why | Check |
|---|---|---|
| Python 3.12+ (tested with 3.14) | backend, dashboard, agent, gRPC | `python --version` |
| Git | clone + submodules | `git --version` |
| Foundry (`anvil`, `forge`) | local blockchain and contract deployment | `anvil --version` (install: <https://book.getfoundry.sh/getting-started/installation>) |
| Docker Desktop *(option B only)* | the container stack | `docker compose version` |
| A Groq API key *(optional)* | nicer AI wording; without it the agent runs offline with templates | — |

If `anvil`/`forge` are not found, add Foundry to the path in each new terminal:
`$env:Path = "$env:USERPROFILE\.foundry\bin;$env:Path"`

---

## A. Local run (no Docker)

### A1. One-time setup

```powershell
git submodule update --init --recursive        # forge-std + OpenZeppelin for the contract
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt     # Django, Streamlit, LangGraph, scikit-learn, web3, grpcio...
Copy-Item .env.example .env
```

Open `.env` and change these lines (everything else can stay as in the example):

```
DJANGO_DEBUG=True
USE_SQLITE_FOR_TESTS=True        # local SQLite file instead of PostgreSQL
REDIS_URL=                       # empty: in-memory cache and channels (no Redis needed)
CHANNEL_REDIS_URL=
DEMO_USER_PASSWORD=<choose 12+ characters>   # password of the demo accounts
LEDGER_USE_UNLOCKED_ACCOUNTS=True
```

Optional: `GROQ_API_KEY=<your key>` for LLM wording. Leave the placeholder and the assistant says
"offline" and uses deterministic templates (every money rule is deterministic anyway).

### A2. Database and demo data (once)

```powershell
python manage.py migrate
python manage.py load_municipalities --apply
python manage.py shell -c "exec(open('grpc_service/seed_demo_data.py', encoding='utf-8').read(), {'__name__': '__main__'})"
python manage.py shell -c "exec(open('dashboard/demo_seed.py', encoding='utf-8').read(), {'__name__': '__main__'})"
```

1. Creates the tables.
2. Loads the 350 municipalities of the 24 governorates (safe to re-run).
3. Creates the Sbeitla demo worksite the gRPC simulator reports on. The warning "account grpc-telemetry not found"
   is normal here (see A5 if you want live telemetry).
4. Creates the demo projects, proposals, anomalies, settlements and the accounts `demo-admin`, `demo-auditor`,
   `demo-citizen`, `demo-contractor` (password = `DEMO_USER_PASSWORD`). Runs once; a second run changes nothing.

### A3. Start the services (one terminal each, keep them open)

**Terminal 1: blockchain**

```powershell
anvil
```

**Terminal 2: deploy the contract** (each time Anvil is restarted, because Anvil starts empty)

```powershell
$env:LEDGER_ADMIN    = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
$env:LEDGER_TREASURY = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
$env:LEDGER_AGENT    = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"
forge script contracts/script/Deploy.s.sol --rpc-url http://127.0.0.1:8545 --broadcast --unlocked --sender $env:LEDGER_ADMIN
python manage.py chain_status
```

On a fresh Anvil the address is always `0x5FbDB2315678afecb367f032d93F642f64180aa3`, the one in
`contracts/deployments/31337.json`. These are Anvil's public test accounts, never real keys.

**Terminal 2 (then): backend**

```powershell
python manage.py runserver 127.0.0.1:8000
```

Check: <http://127.0.0.1:8000/api/health/> answers `{"status": "ok"}`. REST API under `/api/v1/` (see
`docs/api-contracts.md`), GraphQL at `/graphql/`, Django admin at `/admin/`.

**Terminal 3: dashboard**

```powershell
.\.venv\Scripts\Activate.ps1
$env:BACKEND_API_URL = "http://127.0.0.1:8000"
$env:DASHBOARD_DEMO_MODE = "1"      # shows the demo account names on the sign-in page (local demo only)
streamlit run dashboard/app.py
```

Open <http://localhost:8501>.

### A4. If something goes wrong

| Symptom | Fix |
|---|---|
| Sign-in page says the backend is offline | Terminal 2 is not running, or `BACKEND_API_URL` is wrong |
| Login gives a server error / "Connection refused 6379" | `REDIS_URL` and `CHANNEL_REDIS_URL` must be empty without Redis |
| Blockchain page says "chain unavailable" or "no contract" | Anvil was restarted: deploy again (A3, terminal 2) |
| `Address already in use` on 8545 | another Anvil (often the Docker one) is running: stop it |
| A change in `dashboard/api.py` is ignored | stop and restart Streamlit (it caches the API client) |
| Accents look broken (`RÃ©seau`) | `python manage.py repair_text_encoding` |

### A5. Optional: live field telemetry (gRPC)

The gRPC server stores inspections through the REST API as a service account. Create it once
(`AGENT_SERVICE_PASSWORD` and `GRPC_BACKEND_PASSWORD` in `.env`, same value, 12+ characters). It must belong to
the demo municipality, otherwise the project lookup finds nothing:

```powershell
python manage.py create_service_account grpc-telemetry --municipality TN-DEMO-SBT
```

**Terminal 4: gRPC server**

```powershell
$env:TELEMETRY_BACKEND = "http"
$env:BACKEND_API_URL = "http://127.0.0.1:8000"
$env:GRPC_BACKEND_PASSWORD = "<same password as above>"
python -m grpc_service.server
```

(Without `TELEMETRY_BACKEND=http` it runs with in-memory stand-ins and stores nothing.) Expected result of the
scenario run: every scenario PASS. `unconfigured_project` exists only in the in-memory stand-ins, hence the
`--exclude` against the real backend.

**Terminal 5: field simulator**

```powershell
python -m simulator.inspection_simulator --list                 # the test scenarios
python -m simulator.inspection_simulator --exclude unconfigured_project   # test scenarios (valid, outside radius, replay...)
python -m simulator.inspection_simulator --realistic 10 --delay 3 # 10 realistic reports, one every 3 s
```

The reports appear on **Télémétrie & anomalies**, **Géo-surveillance** and the project page in **Chantiers**.

### A6. Optional: the AI agent and MCP server

The agent runs inside the backend (pages **Centre IA** and **Assistant IA**). To try the MCP server on its own:

```powershell
python -m mcp_server.demo_client
```

---

## B. Docker Compose

```powershell
Copy-Item .env.example .env            # then set the values below
docker compose up --build -d           # db, redis, backend, anvil-blockchain, grpc-telemetry, n8n
docker compose --profile ui up -d      # + dashboard on http://localhost:8501
docker compose ps
```

In `.env` set at least: `POSTGRES_PASSWORD`, `DJANGO_SECRET_KEY`, `DEMO_USER_PASSWORD`, `GRPC_BACKEND_PASSWORD`
and `AGENT_SERVICE_PASSWORD` (same value), `N8N_WEBHOOK_SECRET`, and `DASHBOARD_DEMO_MODE=1` for a local demo.
Keep `USE_SQLITE_FOR_TESTS=False`. Compose overrides the host names (`db`, `redis`, `backend`, `anvil-blockchain`).

Then, once:

```powershell
docker compose exec backend python manage.py load_municipalities --apply
docker compose cp grpc_service/seed_demo_data.py backend:/tmp/seed_demo_data.py
docker compose exec -T backend python manage.py shell -c "exec(open('/tmp/seed_demo_data.py', encoding='utf-8').read(), {'__name__': '__main__'})"
docker compose cp dashboard/demo_seed.py backend:/tmp/demo_seed.py
docker compose exec -T backend python manage.py shell -c "exec(open('/tmp/demo_seed.py', encoding='utf-8').read(), {'__name__': '__main__'})"
docker compose exec backend python manage.py create_service_account grpc-telemetry --municipality TN-DEMO-SBT
docker compose restart grpc-telemetry
```

Deploy the contract to the Anvil container from the host (Foundry installed, port 8545 is published), with the
same three `$env:LEDGER_*` lines and `forge script` command as in A3. Redeploy whenever the
`anvil-blockchain` container restarts.

Field simulator: `docker compose run --rm simulator --realistic 10 --delay 3` (or
`docker compose run --rm simulator --exclude unconfigured_project` for the test scenarios).
n8n editor: <http://localhost:5678> (see `workflows/README.md`). Logs: `docker compose logs -f backend`.

Note: the images are large (about 3-4 GB with the AI and ML packages); keep at least 10 GB free.

---

## C. Accounts

| Account | Role | What it sees |
|---|---|---|
| `demo-admin` | National admin | every municipality, user management, account requests |
| `demo-auditor` | Regional auditor | Sbeitla only |
| `demo-citizen` | Citizen | Sbeitla, no exact field coordinates |
| `demo-contractor` | Citizen + contractor flag | Sbeitla, plus **Mes chantiers** for the lighting project only |

Password: the `DEMO_USER_PASSWORD` you chose. These accounts exist only after the demo seed.

**Empty database, no demo seed?** Create the first national admin once:

```powershell
$env:BOOTSTRAP_ADMIN_SECRET = "<long random value>"
$env:BOOTSTRAP_ADMIN_PASSWORD = "<the admin's password>"
python manage.py bootstrap_national_admin <username> <email>
Remove-Item Env:BOOTSTRAP_ADMIN_SECRET, Env:BOOTSTRAP_ADMIN_PASSWORD
```

It only works while no active national admin exists.

---

## D. Walkthrough (about 15 minutes)

The sign-in page first asks **"Vous êtes :"** (citizen, regional auditor, national admin; service account only in
demo mode). Signing in with an account of another role is refused. Tabs: **Se connecter**, **Créer un compte**,
**Suivre ma demande**, **Mot de passe oublié**.

### 1. Citizen (`demo-citizen`)

1. **Mon portail**: your municipality's projects, budget and recent activity.
2. **Projets municipaux**: search, open a project, see its progress (no exact GPS for citizens).
3. **Mes propositions**: submit a proposal (title, category, description, optional photo or PDF, 5 MB max).
4. **Participer au financement**: contribute to an open quadratic-funding round.
5. **Assistant IA**: write in Darja, Arabizi or French (e.g. "el 7ay mte3na ma fihech dhaw"); the agent
   classifies it and answers. It never approves money.
6. **Transparence blockchain**: on-chain receipts of settled payments; anyone can check them.

### 2. Creating an account (signed out)

1. **Créer un compte → Citoyen**: active at once (consent and terms version are stored).
2. **Créer un compte → Auditeur régional**: fill the request (municipality, reason, optional PDF). It stays
   *En attente d'approbation*; signing in says so.
3. **Suivre ma demande**: username + password shows the status, lets you answer a question or cancel.

### 3. National admin (`demo-admin`)

1. **Tableau national**: KPIs, comparison of municipalities, map, finances, alerts.
2. **Administration → Demandes de création de comptes**: open the auditor request from step 2, check the
   document, then approve (you may change the municipality), reject with a reason, or ask for information.
   Service-account requests: on approval the credentials are shown **once**; rotate or revoke them in the second tab.
3. **Utilisateurs**: roles, municipalities, the contractor flag.
4. **Chantiers**: open a project. Tabs: tranches, **Avancement vs paiements** (with the ML completion forecast:
   "Dans les délais", "Risque de retard", "En retard"...; advisory only), inspections, anomalies, location.
5. **Télémétrie & anomalies** and **Géo-surveillance**: field reports, inside/outside the worksite radius,
   ML anomaly flags (to check, never an accusation).
6. **Approbations**: approve a tranche. The server checks the role, an accepted inspection inside the radius,
   and the amount; above 100,000 TND only a national admin can approve. Then the payment is settled on-chain.
7. **Financement quadratique** and **Budget & QF**: round results and envelopes.
8. **Centre IA**: run the agent on a project or a closed round; it stops at **WAITING_HUMAN** and a human decides.
9. **Rapports**: download the tables as CSV, Excel or PDF.

### 4. Regional auditor (`demo-auditor`)

Same pages as the admin but limited to Sbeitla (another municipality's data is refused by the backend, not only
hidden). Home page: **Centre régional**.

### 5. Contractor (`demo-contractor`)

**Mes chantiers**: only the assigned lighting project. Declare the progress of a milestone; it waits for an
auditor's on-site check. Verified milestones cannot be changed, and other projects are refused (403).

### 6. Service account (demo mode only)

Choose **Compte de service** on the sign-in page: a read-only supervision page. Service accounts can never
approve money.

---

## E. Tests and checks

```powershell
$env:DJANGO_ENV = "test"; $env:USE_SQLITE_FOR_TESTS = "True"
python manage.py check
python manage.py makemigrations --check --dry-run
python -m pytest -q                      # full suite (about 15-20 min; blockchain tests start their own Anvil)
python -m pytest -q tests/test_account_requests.py    # one file
forge test                               # Solidity tests (55)
```

---

## F. Where things are

| Part | Owner | Folder | Doc |
|---|---|---|---|
| Backend API, roles, accounts | Person A | `config/`, `apps/` | `docs/api-contracts.md` |
| AI agent, MCP, ML | Person B | `agent/`, `mcp_server/`, `ml/` | `docs/person-b-ai-mcp-ml.md` |
| Smart contract, Web3 | Person C | `contracts/`, `blockchain/`, `apps/chain/` | `blockchain/README.md`, `docs/blockchain-demo.md` |
| gRPC, simulator, dashboard, n8n | Person D | `protos/`, `grpc_service/`, `simulator/`, `dashboard/`, `workflows/` | `docs/dashboard-platform.md`, `workflows/README.md` |

Not used by the current dashboard (kept for reference): `dashboard/views/{agent,anomalies,overview,public,workspace,works}.py`.
