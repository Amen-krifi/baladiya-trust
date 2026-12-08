# Person B: AI, MCP and Machine Learning

Owner: Person B. Code: [`agent/`](../agent/), [`mcp_server/`](../mcp_server/), [`ml/`](../ml/).
Tests: 150 in [`tests/`](../tests/) (see the end of this page).

The one rule behind everything here: **the AI recommends, a human decides.** The agent runs as the
`AGENT_SERVICE` account. It can compute, explain and save its results, but it can never approve a
proposal, an allocation or a payment. Approvals are Person A's `ApprovalRecord`, created only by a
`REGIONAL_AUDITOR` or a `NATIONAL_ADMIN`. Money only moves after that, through Person A's
`request_settlement` and Person C's ledger.

## 1. Architecture

```mermaid
flowchart LR
    subgraph A["Person A - Django backend"]
        DB[(PostgreSQL<br/>Person A's models)]
        SVC["Typed services<br/>record_qf_allocations, record_anomaly,<br/>start/complete_agent_execution,<br/>record_human_approval, request_settlement"]
    end
    subgraph B["Person B - this page"]
        AG["LangGraph agent<br/>agent/langgraph_agent.py"]
        SV["Entry points<br/>agent/service.py<br/>run_agent / decide"]
        MCP["BaladiyaTreasuryMCP<br/>mcp_server/"]
        SK["Skills<br/>QF, Darja clusterer,<br/>cost estimator, residency voter"]
        ML["ML detectors<br/>works + sybil votes"]
        LLM["LLM (Groq gpt-oss-120b,<br/>Ollama fallback, or none)"]
    end
    C["Person C - LedgerService<br/>BaladiyaTrustLedger.sol"]
    H["Human approver<br/>REGIONAL_AUDITOR / NATIONAL_ADMIN"]

    SV --> AG
    AG -- "MCP tools / resources / prompt" --> MCP
    MCP --> SK
    MCP --> ML
    MCP -- "read-only (Django repository)" --> DB
    AG -. "plan + summary only" .-> LLM
    SV -- "writes only through services" --> SVC
    SVC --> DB
    H -- "decide()" --> SV
    SVC -- "SETTLEMENT_PENDING" --> C
    SK -- "commitments, nullifiers" --> C
```

* **MCP server = the agent's only window on data.** The agent never reads the database itself; it
  calls MCP tools. The tools are read-only.
* **Writes go through Person A's services only** (`agent/persistence.py`), never the ORM directly
  (see [`shared-services.md`](shared-services.md)).
* **The LLM is optional.** It writes the plan and the human-readable summary. Every number comes from
  deterministic code (skills + ML). If the LLM is missing or returns something invalid, templates are
  used and the result is the same.

## 2. The LangGraph agent (cyclic, with a human in the loop)

Simplified view below; the exact graph exported by LangGraph is in [`langgraph_agent.mmd`](langgraph_agent.mmd).

```mermaid
flowchart TD
    S([start]) --> intake
    intake -->|valid| planner
    intake -->|invalid| finalize
    planner --> act
    act -->|more tools in the plan| act
    act --> policy_gate
    policy_gate -->|violation, re-plan max 2| planner
    policy_gate -->|ok| recommend
    policy_gate -->|tool failed| finalize
    recommend -->|money involved| human_gate
    recommend -->|citizen proposal| finalize
    human_gate -->|refused: AI role, missing reason,<br/>needs NATIONAL_ADMIN| human_gate
    human_gate -->|approved tranche| settlement_handoff
    human_gate -->|rejected / hold / round| finalize
    settlement_handoff --> finalize
    finalize --> E([end])
```

| Node | What it does |
|---|---|
| `intake` | Checks the request (trigger type, target, municipality). |
| `planner` | **Plan-and-solve**: the LLM proposes a list of MCP tools; it is accepted only if it matches an allowed plan template, otherwise the template is used. |
| `act` | **ReAct loop**: calls one MCP tool per step and records the observation in the trace. |
| `policy_gate` | Checks the results against hard rules (matching total ≤ pool, envelope can afford the matching or the next tranche, an unpaid tranche exists). A violation sends the agent back to `planner` (at most 2 re-plans). |
| `recommend` | Builds the recommendation from the tool results; the MCP prompt `auditor_briefing` + LLM write the summary in French, Tunisian Darja (Arabic script) or English. |
| `human_gate` | `interrupt()`: the run is **paused and checkpointed** until a human answers. Refuses `AGENT_SERVICE`, other roles and empty reasons; above 100,000 TND only a `NATIONAL_ADMIN`. |
| `settlement_handoff` | After a human approval of a tranche: drafts the settlement request (idempotency key `settle-{tranche}-{thread}`). |
| `finalize` | Sets the outcome: `ALLOCATIONS_APPROVED`, `TRANCHE_HELD`, `SETTLEMENT_REQUESTED`, `REJECTED_BY_HUMAN`, `PROPOSAL_REGISTERED` or `FAILED`. |

Three triggers: `FUNDING_ROUND_CLOSED`, `TRANCHE_RELEASE_REQUEST`, `CITIZEN_PROPOSAL`.
Checkpoints: PostgreSQL (`AsyncPostgresSaver`, env `AGENT_CHECKPOINT_DB`) so a paused run survives a
restart and can be approved hours later from another process; in-memory otherwise.

## 3. MCP server: `BaladiyaTreasuryMCP`

[`mcp_server/baladiya_treasury_mcp.py`](../mcp_server/baladiya_treasury_mcp.py) (MCP Python SDK 2.x).

| Kind | Name | Purpose |
|---|---|---|
| Resource | `baladiya://catalog` | Municipalities, rounds, projects available |
| Resource | `baladiya://municipality/{code}/budget-envelope` | Budget envelope of the year |
| Resource | `baladiya://funding-round/{round_id}` | Round, pool, rules |
| Resource | `baladiya://project/{project_id}/tranche-schedule` | Tranches and their status |
| Tool | `calculate_quadratic_funding(round_id)` | QF allocations for a round |
| Tool | `cluster_round_proposals(round_id)` | Darja/Arabizi/French proposals -> topics, categories, clusters, duplicates, cost |
| Tool | `estimate_public_work_cost(category, quantity, municipality_code)` | Cost range with confidence |
| Tool | `check_tranche_against_progress(project_id)` | ML check: `HOLD_NEXT_TRANCHE`, `NEEDS_HUMAN_REVIEW` or `NO_OBJECTION` |
| Tool | `check_budget_envelope(municipality_code, amount_tnd)` | Can the envelope afford it? |
| Tool | `forecast_project_completion(project_id)` | ML forecast: predicted completion date, `ON_TRACK` / `AT_RISK` / `LATE` / `STALLED` vs the target end date (also included in `check_tranche_against_progress`) |
| Prompt | `auditor_briefing(tool_result_json, language)` | Template for the auditor summary |

Data source: `BALADIYA_MCP_DATA=demo` (built-in Sbeitla/Monastir data, default) or `django`
([`django_repository.py`](../mcp_server/django_repository.py), read-only on Person A's database).
Errors are returned as MCP `ToolError` / `ResourceError` with a clear message for the agent.
Try it without the Inspector: `python -m mcp_server.demo_client`.

## 4. Skills (Track 4)

| Skill | File | Key points |
|---|---|---|
| `QuadraticFundingMathSkill` | [`quadratic_funding_math.py`](../agent/skills/quadratic_funding_math.py) | `qf_score = (Σ√c)²`, raw match `= qf_score − Σc`, scaled to the pool, capped per project (50 %), rounded **down** to the millime, Decimal strings, formula `qf_standard_v1`. Only `ELIGIBLE` + `MONETARY_TND` contributions count, exactly like Person A's cross-check in `record_qf_allocations`. |
| `DarjaProposalClustererSkill` | [`darja_proposal_clusterer.py`](../agent/skills/darja_proposal_clusterer.py) | Normalises Arabic, Arabizi (`3`, `7`, `9`...) and French; detects the language (`DARJA` / `FRENCH` / `MIXED`); lexicon classifier -> Person A's categories (incl. `WASTE_COLLECTION`); TF-IDF char n-grams for near-duplicates (threshold 0.85); clusters by municipality + topic, status `PENDING_REVIEW`. |
| `PublicWorksCostEstimator` | [`cost_estimator.py`](../agent/skills/cost_estimator.py) | Illustrative unit costs (`illustrative_v1`), +10 % for interior governorates, range ±20/35/60 % by confidence. |
| `ZKSoulboundResidencyVoterSkill` | [`zk_soulbound_residency_voter.py`](../agent/skills/zk_soulbound_residency_voter.py) | 8 checks using Person C's commitments: credential valid for the round's municipality, not revoked, per-round/proposal nullifier not used. Fails closed (`PENDING` if the chain is down). Honest: commitments + nullifiers, **not** a zero-knowledge proof. |

## 5. Machine learning: anomaly detection and forecasting

[`ml/`](../ml/), thresholds in [`ml/config.py`](../ml/config.py), report in [`ml_eval_report.md`](ml_eval_report.md)
(`python -m ml.evaluate`, synthetic labelled data).

* **Works detector** (paid % vs built %): rules (lag > 20 points CRITICAL, > 10 MEDIUM), one-sided
  rolling z-score (> 4), IsolationForest (contamination 0.03). Combined: **P 0.962, R 0.81, F1 0.879**.
* **Sybil vote detector**: burst rule + IsolationForest on 4 features (account age, burst size, share of new accounts, share of identical amounts); no participant id is stored in the anomaly. Combined:
  **P 0.961, R 0.881, F1 0.919**, and **0 false alarms** on a legitimate community-meeting burst.
* **Held-out check**: IsolationForest is also trained on one synthetic dataset and scored on a new one it
  never saw (different seeds). Combined F1 stays at **0.847** (works) and **0.832** (votes). The report shows
  TP / FP / FN / TN and a confusion matrix for each detector.
* Every anomaly is saved `OPEN` for human review (Person A forces it for `AGENT_SERVICE`). The
  detector never blocks money by itself; it only informs the recommendation.
* **Progress forecaster** ([`ml/forecast.py`](../ml/forecast.py)): straight-line pace fitted on the last 6
  inspections, extended to 100 %, compared with `WorkProject.target_end_date` ->
  `ON_TRACK` / `AT_RISK` (late by up to 14 days) / `LATE` / `STALLED` / `COMPLETED`. Time-split backtest on a
  separate seed: predicting progress 4 weeks ahead, **MAE 4.24 points vs 29.4** for the "nothing changes"
  baseline. Exposed as the MCP tool `forecast_project_completion`, inside `check_tranche_against_progress`,
  and as a dashed projection on the dashboard's *Public works* page. Advisory only.

## 6. Integration with Person A and Person C

| Step | Person B | Calls |
|---|---|---|
| Save agent runs | `persist_agent_run(state)` | `start_agent_execution`, `record_agent_step` (secrets redacted), `complete_agent_execution` |
| Save anomalies | `persist_anomalies(events)` | `record_anomaly` (idempotent on `event_id`; round-level sybil events have no project) |
| Save QF | `persist_qf_allocations(round_id, output)` | `budgeting.services.record_qf_allocations` (Person A recomputes and refuses a mismatch) |
| Human decision | `decide(thread_id, user, decision, reason)` | `record_human_approval` (ApprovalRecord), then `request_settlement` |
| Residency / nullifiers | residency voter skill | Person C's `blockchain.commitments` + `LedgerService` |

API entry points for Person A / D ([`agent/service.py`](../agent/service.py)), plain synchronous
functions a DRF view can call:

```python
from agent.service import run_agent, decide
run = run_agent("TRANCHE_RELEASE_REQUEST", project_id)          # -> WAITING_HUMAN + recommendation
done = decide(run["thread_id"], request.user, "APPROVED", "Photos and GPS checked.")
# -> outcome SETTLEMENT_REQUESTED, approval_record_id, settlement SETTLEMENT_PENDING
```

The same two steps over REST (JWT of a `REGIONAL_AUDITOR` of the municipality, or a `NATIONAL_ADMIN`):

```http
POST /api/v1/agent-executions/run/
{"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": "<project uuid>"}
-> 201 {"agent_execution_id": "...", "status": "WAITING_HUMAN", "recommendation": {...}}

POST /api/v1/agent-executions/<agent_execution_id>/decide/
{"decision": "APPROVED", "reason": "Photos and GPS checked."}
-> 200 {"outcome": "SETTLEMENT_REQUESTED", "approval_record_id": "...", "settlement": {...}}
```

`AGENT_SERVICE` and citizens get `403`, another municipality's auditor gets `404`, a second decision gets `409`.

## 7. How to run

```powershell
# offline database for a local demo (Person A's setting)
$env:USE_SQLITE_FOR_TESTS = "1"
python manage.py migrate
python -m agent.service demo        # seed Sbeitla + the whole story in one command
python -m agent.service seed        # only the data; prints the round and project ids
python -m agent.service round <round_uuid>
python -m agent.service citizen SBEITLA "nheb dhaw fil chera3 9odem el ecole"

# MCP server alone
python -m mcp_server.demo_client
# ML evaluation
python -m ml.evaluate
```

Environment (`.env`, never committed): `GROQ_API_KEY`, `GROQ_MODEL` (default `openai/gpt-oss-120b`;
`llama-3.3-70b-versatile` was retired by Groq), `LLM_PROVIDER` (`groq` / `ollama` / `none`),
`AGENT_CHECKPOINT_DB` (PostgreSQL URL for checkpoints), `BALADIYA_MCP_DATA` (`demo` / `django`),
`BALADIYA_VOTER_PEPPER` (secret, shared with Person C), `AGENT_SERVICE_USERNAME` (default `baladiya-agent`).

## 8. Tests

`$env:USE_SQLITE_FOR_TESTS="1"; python -m pytest tests -q`

| File | Tests | Covers |
|---|---|---|
| `test_quadratic_funding_math.py` | 12 | formula, cap, rounding, rejections |
| `test_darja_proposal_clusterer.py` | 31 | normalisation, language, topics, duplicates, clusters |
| `test_ml_anomaly.py` | 15 | rules, z-score, IsolationForest, sybil bursts, held-out evaluation, confusion matrix |
| `test_mcp_server.py` | 11 | resources, tools, prompt, errors through a real MCP client |
| `test_zk_soulbound_residency_voter.py` | 15 | 8 checks, revocation, nullifier reuse, fail closed |
| `test_langgraph_agent.py` | 21 | plan validation, re-plan, interrupt/resume, roles, Postgres checkpoint |
| `test_persistence.py` | 11 | saving through Person A's services, redaction, QF cross-check |
| `test_mcp_django_repository.py` | 9 | MCP tools on Person A's database |
| `test_agent_service.py` | 10 | full story: hold, approval record, settlement, AI refused |
| `test_agent_api.py` | 7 | REST run / decide: roles, municipal scoping, validation, full story, decide once |
| `test_forecast.py` | 8 | pace, completion date, late/at-risk thresholds, stalled, backtest vs baseline, MCP tool |
| **Total** | **150** | (the Postgres checkpoint test needs `AGENT_TEST_POSTGRES_URL`) |

## 9. Limitations

* ML results come from **synthetic** data; real municipal data would change the numbers.
* Unit costs are illustrative, not official prices.
* The residency check uses commitments and nullifiers, not a real zero-knowledge proof.
* GPS can be spoofed: a location inside the radius is a signal, not a proof.
* The Darja classifier is a lexicon: new words or spellings need to be added to it.
* Person A's `record_human_approval` does not yet accept a `FUNDING_ROUND` target, so a round
  approval is recorded in the agent run, not as an `ApprovalRecord`.
