# Individual defense preparation: Person B (AI, MCP and machine learning)

Technical reference: [`person-b-ai-mcp-ml.md`](person-b-ai-mcp-ml.md).

## 1. Two-minute pitch

Baladiya-Trust lets citizens of a municipality such as Sbeitla propose and fund public works, and lets
everyone check that the money follows the works. My part is the intelligence: an AI agent that helps the
municipality and the auditors, **without ever deciding for them**.

When a funding round closes, the agent calls my MCP server. It groups the citizens' proposals, written
in Darja, Arabizi or French, and computes the quadratic-funding allocation: many small supporters weigh
more than a few big donors. When a contractor asks for the next payment, the agent compares the % paid
with the % built from the geo-tagged inspections. A machine-learning detector flags anomalies, for
example 75 % paid but only 48 % built. The agent then writes a recommendation and **stops**. A regional
auditor or the national admin approves or rejects it, with a reason. Only then does Person A's backend
create the approval record and the settlement, and Person C's smart contract releases the money.

The agent itself can never approve: it runs as `AGENT_SERVICE`, and I tested that it is refused.

## 2. What I built (with evidence)

| Component | Evidence |
|---|---|
| Cyclic LangGraph agent: plan-and-solve, ReAct loop, policy gate with re-planning, human gate with `interrupt`, PostgreSQL checkpoints | `agent/langgraph_agent.py`, 21 tests |
| MCP server `BaladiyaTreasuryMCP`: 4 resources, 6 read-only tools, 1 prompt | `mcp_server/`, 11 + 9 tests, `python -m mcp_server.demo_client` |
| Quadratic funding skill matching Person A's cross-check | 12 tests + `test_qf_tool_on_real_round_is_accepted_by_person_a` |
| Darja / Arabizi / French clusterer and cost estimator | 31 tests |
| Residency voter using Person C's commitments and nullifiers | 15 tests |
| Progress forecaster (completion date, delay vs target) | `ml/forecast.py`, 8 tests, backtest MAE 4.24 points vs 29.4 for the naive baseline |
| Works and sybil anomaly detectors | 13 tests, `docs/ml_eval_report.md` (F1 0.879 and 0.919) |
| Integration through Person A's services, real approval and settlement | 30 tests, `python -m agent.service demo` |

Total: 150 tests. Live demo: `python -m agent.service demo` (HOLD, wait, AI refused, approval -> settlement pending).

## 3. Design decisions and why

* **AI advises, humans decide.** Public money: a wrong automatic payment cannot be undone. The agent
  pauses at `human_gate`; Person A's `ApprovalRecord` is the only approval.
* **The LLM writes words, not numbers.** QF, costs and anomalies come from deterministic, tested code.
  The LLM plans (checked against allowed templates) and writes the summary. Without an LLM, everything
  still works with templates. This avoids hallucinated amounts.
* **MCP as the only data access for the agent.** One clear boundary: read-only tools with typed inputs,
  the same tools usable by any MCP client. The agent never touches the database directly.
* **Writes only through Person A's services.** One owner per table; his services check roles,
  municipality, idempotency and recompute QF.
* **Explainable ML first.** Rules explain themselves ("gap 27 points > 20"); IsolationForest catches
  combinations the rules miss. Combined gives the best F1 and every anomaly stays open for a human.
* **Fail closed.** If the chain cannot be reached, a vote is `PENDING`, not accepted.

## 4. Likely questions and answers

**What is quadratic funding, and why use it?**
The match for a project is based on `(Σ√c)²`. 30 people giving 10 TND get far more matching than 3
people giving 200 TND, even though 300 < 600. It rewards broad community support over a few big donors.

**What if someone creates fake accounts to game QF?**
Three layers: only contributions with a verified residency credential are `ELIGIBLE` (Person C's
commitments, one nullifier per round and proposal); the sybil detector flags bursts of new accounts
voting the same amount; the auditor reviews before any allocation is approved.

**Why LangGraph and not a simple script?**
The process is cyclic and long: plan, act, check, re-plan, then wait hours or days for a human.
LangGraph gives the loop, `interrupt`/resume and checkpoints in PostgreSQL, so a paused run survives a
restart.

**What does MCP bring?**
A standard protocol between the agent and its tools. The same server can be used by our agent, by the
MCP Inspector or by any other MCP client, and it exposes only read-only, typed operations.

**Can the LLM approve a payment or invent an amount?**
No. The approval is refused for the `AGENT_SERVICE` role in my `decide()` and in Person A's services,
and amounts come from code, not from the LLM. Tested: `test_ai_cannot_approve`.

**How does the agent understand Darja?**
It normalises the text (Arabic letters, Arabizi digits such as `3` = ع, `7` = ح, `9` = ق, accents),
detects the language, then uses a lexicon of words per topic. Duplicates are found with TF-IDF on
character n-grams, which works well with spelling variations.

**How good is the anomaly detection?**
On labelled synthetic data: works F1 0.879 (precision 0.962), votes F1 0.919, and no false alarm on a
legitimate community meeting. Trained on one dataset and tested on another it never saw, F1 is still 0.847
(works) and 0.832 (votes); the report has the full confusion matrix. It is synthetic data, so real data would
change the numbers.

**Can an auditor use the agent without the command line?**
Yes: `POST /api/v1/agent-executions/run/` starts it and `POST /api/v1/agent-executions/{id}/decide/` records the
human decision. Both check the role and the municipality; the AI service account gets 403 (`tests/test_agent_api.py`).

**What happens if Groq is down?**
`get_llm()` falls back to Ollama, then to no LLM. The planner and summary use templates; results are identical.

**Is the residency check really zero-knowledge?**
No, and I say it clearly: it uses commitments and nullifiers (Person C), so the chain never stores who
voted, but it is not a ZK proof.

**How do you avoid paying twice?**
Idempotency at every step: one settlement idempotency key per tranche and run, Person A's
`request_settlement` refuses a second one, and `decide()` refuses a run that is no longer waiting.

## 5. Honest limitations (say them before you are asked)

* ML evaluated on synthetic data; unit costs are illustrative.
* Lexicon classifier: new Darja words must be added by hand.
* GPS inside the radius is a signal, not a proof (spoofing is possible).
* Residency privacy uses commitments, not a zero-knowledge proof.
* A funding-round approval is not yet an `ApprovalRecord` in Person A's service.

## 6. If I had more time

* Train and calibrate on real municipal data, with an auditor feedback loop on `OPEN` anomalies.
* A small multilingual model fine-tuned on Tunisian Darja instead of the lexicon.
* Photo checks on inspection evidence (same place, not reused).
* Streaming the agent's progress to the dashboard (Person D) through Person A's realtime channel.

## 7. Before the defense: checklist

- [ ] `.env` has a valid `GROQ_API_KEY` and `GROQ_MODEL=openai/gpt-oss-120b` (and the demo also works with `LLM_PROVIDER=none`).
- [ ] `$env:USE_SQLITE_FOR_TESTS="1"; python -m pytest tests -q` passes.
- [ ] `python manage.py migrate` then `python -m agent.service demo` runs end to end.
- [ ] `python -m mcp_server.demo_client` and `python -m ml.evaluate` run.
- [ ] I can explain the QF formula on the board with the 30 × 10 TND vs 3 × 200 TND example.
- [ ] I can show `agent/langgraph_agent.py` `human_gate` and the test `test_ai_cannot_approve`.
