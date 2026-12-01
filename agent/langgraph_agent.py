"""Baladiya-Trust stateful LangGraph agent (Person B) — replaces the starter template's static script.

A real CYCLIC state machine (StateGraph) with typed state, PostgreSQL checkpointing and a human gate:

    START -> intake -> planner -> act --(more steps)--> act                    (ReAct loop)
                         ^         |
                         |         v
                         +---- policy_gate --(tool failed: re-plan, max 2)--> planner   (re-plan loop)
                                   |
                                   v
                              recommend --(money involved)--> human_gate --(invalid answer)--> human_gate
                                   |                              |
                                   |                    approved tranche, no objection
                                   |                              v
                                   |                      settlement_handoff
                                   v                              v
                                finalize <-------------------------+-> END

  * PLAN-AND-SOLVE: `planner` asks the LLM to order the allowed MCP tools for the goal; the plan is
    VALIDATED (allowed tools only, required tools present) and falls back to a fixed template.
  * REACT: `act` executes one tool per step through the MCP protocol, stores the observation, and
    loops until the plan is done.
  * POLICY GATE: deterministic checks (amounts within pool and budget, tranche checks). A failed tool
    sends the agent back to the planner (cycle), at most MAX_REPLANS times.
  * HUMAN GATE: `interrupt()` pauses the run (state saved in PostgreSQL). Only a REGIONAL_AUDITOR or
    NATIONAL_ADMIN can resume it; AGENT_SERVICE answers are refused. The AI never approves money.
  * The LLM only writes language (plan order, briefings, citizen replies); every number is computed
    by Person B's skills behind BaladiyaTreasuryMCP.

Command line (run from the project root):
    python -m agent.langgraph_agent round ROUND-SBEITLA-2026-1 SBEITLA
    python -m agent.langgraph_agent tranche PRJ-ROAD-01 SBEITLA
    python -m agent.langgraph_agent citizen SBEITLA "نحبّو يضوّيو الحومة"
    python -m agent.langgraph_agent approve <thread_id> --role REGIONAL_AUDITOR --reason "checked on site"
    python -m agent.langgraph_agent reject  <thread_id> --role REGIONAL_AUDITOR --reason "..."
Set AGENT_CHECKPOINT_DB=postgresql://... so that `approve` can resume a run from another process.
"""
import argparse
import asyncio
import json
import os
import re
import sys
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal

from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agent.llm import ask, get_llm
from agent.mcp_gateway import McpGateway, McpToolError
from agent.skills.darja_proposal_clusterer import DarjaProposalClustererSkill
from agent.state import (APPROVED, APPROVER_ROLES, CITIZEN_PROPOSAL, COMPLETED, FAILED, FUNDING_ROUND_CLOSED,
                         NOT_REQUIRED, PENDING_HUMAN, REJECTED, RUNNING, TRANCHE_RELEASE_REQUEST, TRIGGERS,
                         WAITING_HUMAN, AgentState)

load_dotenv()

MAX_REPLANS = 2
NATIONAL_ADMIN_THRESHOLD_TND = Decimal("100000")  # above this amount, only a NATIONAL_ADMIN may approve

# ---------------------------------------------------------------- plan templates (args may reference results)
# "$tool.path" = take the value from a previous tool's observation, e.g. "$calculate_quadratic_funding.total_allocated_tnd"
PLAN_TEMPLATES = {
    FUNDING_ROUND_CLOSED: [
        {"tool": "cluster_round_proposals", "args": {"round_id": "$target_id"},
         "why": "group the Darja/French proposals and estimate their cost"},
        {"tool": "calculate_quadratic_funding", "args": {"round_id": "$target_id"},
         "why": "compute the matching of every proposal from eligible contributions"},
        {"tool": "check_budget_envelope",
         "args": {"municipality_code": "$municipality_code",
                  "amount_tnd": "$calculate_quadratic_funding.total_allocated_tnd"},
         "why": "verify the municipal budget can afford the total matching"},
    ],
    TRANCHE_RELEASE_REQUEST: [
        {"tool": "check_tranche_against_progress", "args": {"project_id": "$target_id"},
         "why": "compare money already paid with the inspected works progress"},
        {"tool": "check_budget_envelope",
         "args": {"municipality_code": "$municipality_code",
                  "amount_tnd": "$check_tranche_against_progress.next_tranche.amount_tnd"},
         "why": "verify the budget envelope can pay the next tranche"},
    ],
    CITIZEN_PROPOSAL: [
        {"tool": "estimate_public_work_cost",
         "args": {"category": "$parsed_proposal.category", "quantity": "$parsed_proposal.quantity",
                  "municipality_code": "$municipality_code"},
         "why": "give the citizen an order of magnitude of the cost"},
    ],
}


def _trace(node, tool="", inputs=None, outputs=None, ok=True, error=""):
    """One AgentExecutionStep-shaped entry."""
    return {"node_name": node, "tool_or_skill_name": tool, "input_summary": inputs or {},
            "output_summary": outputs or {}, "status": "SUCCEEDED" if ok else "FAILED", "error_message": error}


def _lookup(path: str, state: dict):
    """Resolve '$target_id' or '$tool.a.b' against the state and the observations."""
    keys = path[1:].split(".")
    root = state.get(keys[0]) if keys[0] in state else (state.get("observations") or {}).get(keys[0])
    for k in keys[1:]:
        root = root.get(k) if isinstance(root, dict) else None
    return root


def _resolve(args: dict, state: dict) -> dict:
    out = {}
    for k, v in args.items():
        value = _lookup(v, state) if isinstance(v, str) and v.startswith("$") else v
        if value is not None:
            out[k] = value
    return out


# ================================================================== graph
def build_graph(gateway: McpGateway, llm=None, checkpointer=None,
                national_threshold: Decimal = NATIONAL_ADMIN_THRESHOLD_TND):
    clusterer = DarjaProposalClustererSkill()

    # ---------------------------------------------------------- intake
    async def intake(state: AgentState) -> dict:
        trigger = state.get("trigger_type")
        problems = []
        if trigger not in TRIGGERS:
            problems.append(f"unknown trigger_type {trigger!r}")
        if not state.get("municipality_code"):
            problems.append("municipality_code is required")
        if trigger in (FUNDING_ROUND_CLOSED, TRANCHE_RELEASE_REQUEST) and not state.get("target_id"):
            problems.append("target_id is required")
        if trigger == CITIZEN_PROPOSAL and not (state.get("citizen_text") or "").strip():
            problems.append("citizen_text is required")
        if problems:
            return {"status": FAILED, "error_message": "; ".join(problems),
                    "trace": [_trace("intake", ok=False, error="; ".join(problems))]}

        update = {"status": RUNNING, "observations": {}, "replans": 0, "step_index": 0,
                  "approval_state": NOT_REQUIRED if trigger == CITIZEN_PROPOSAL else PENDING_HUMAN}
        trace = [_trace("intake", inputs={"trigger_type": trigger, "target_id": state.get("target_id")})]
        if trigger == CITIZEN_PROPOSAL:
            parsed = clusterer.parse_one(state["citizen_text"], state.get("target_id") or "p0",
                                         state["municipality_code"])
            unit_qty = [q["quantity"] for q in parsed["quantities"]]
            update["parsed_proposal"] = {"category": parsed["topic"], "db_category": parsed["category"],
                                         "language": parsed["language"], "script": parsed["script"],
                                         "confidence": parsed["category_confidence"],
                                         "quantity": max(unit_qty) if unit_qty else None}
            trace.append(_trace("intake", "DarjaProposalClustererSkill", {"text": state["citizen_text"][:80]},
                                update["parsed_proposal"]))
        return {**update, "trace": trace}

    # ---------------------------------------------------------- planner (Plan-and-Solve)
    async def planner(state: AgentState) -> dict:
        trigger = state["trigger_type"]
        template = PLAN_TEMPLATES[trigger]
        allowed = [s["tool"] for s in template]
        prompt = (
            "You are the planning module of Baladiya-Trust, a Tunisian municipal budgeting agent.\n"
            f"Goal: handle a {trigger} for {state.get('target_id') or 'a citizen proposal'} "
            f"in municipality {state['municipality_code']}.\n"
            f"Available tools (use ALL of them, each once): {', '.join(allowed)}.\n"
            + (f"The previous attempt failed: {state['replan_reason']}\n" if state.get("replan_reason") else "")
            + 'Return ONLY JSON: {"steps": [{"tool": "<tool name>", "why": "<one short sentence>"}]} '
              "ordered so that every tool has the results it needs."
        )
        plan, source = [dict(s) for s in template], "template"
        text = await ask(llm, prompt)
        if text:
            match = re.search(r"\{.*\}", text, re.S)
            try:
                steps = json.loads(match.group(0))["steps"] if match else []
                tools = [s["tool"] for s in steps]
                by_tool = {s["tool"]: s for s in template}
                # validation: same tools, no extra, no missing, dependencies respected
                if sorted(tools) == sorted(allowed) and _dependencies_ok(tools, template):
                    plan = [{**by_tool[s["tool"]], "why": str(s.get("why") or by_tool[s["tool"]]["why"])[:200]}
                            for s in steps]
                    source = "llm"
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        return {"plan": plan, "plan_source": source, "step_index": 0,
                "trace": [_trace("planner", "LLM plan-and-solve" if source == "llm" else "plan template",
                                 {"replan": state.get("replans", 0), "reason": state.get("replan_reason", "")},
                                 {"plan": [s["tool"] for s in plan], "source": source})]}

    # ---------------------------------------------------------- act (ReAct: act -> observe -> next)
    async def act(state: AgentState) -> dict:
        step = state["plan"][state["step_index"]]
        args = _resolve(step["args"], state)
        observations = dict(state.get("observations") or {})
        try:
            result = await gateway.call_tool(step["tool"], args)
            observations[step["tool"]] = result
            entry = _trace("act", step["tool"], args, _summary(step["tool"], result))
        except (McpToolError, Exception) as exc:  # any tool failure is observed, not fatal
            observations[step["tool"]] = {"error": str(exc)[:300]}
            entry = _trace("act", step["tool"], args, ok=False, error=str(exc)[:300])
        return {"observations": observations, "step_index": state["step_index"] + 1, "trace": [entry]}

    def after_act(state: AgentState) -> str:
        return "act" if state["step_index"] < len(state["plan"]) else "policy_gate"

    # ---------------------------------------------------------- policy gate (deterministic)
    async def policy_gate(state: AgentState) -> dict:
        obs, trigger = state.get("observations") or {}, state["trigger_type"]
        failed = [t for t, o in obs.items() if isinstance(o, dict) and "error" in o]
        missing = [s["tool"] for s in PLAN_TEMPLATES[trigger] if s["tool"] not in obs]
        violations = []
        if not failed and not missing:
            if trigger == FUNDING_ROUND_CLOSED:
                qf = obs["calculate_quadratic_funding"]
                pool = Decimal(qf["calculation_inputs"]["matching_pool_tnd"])
                if Decimal(qf["total_allocated_tnd"]) > pool:
                    violations.append("total matching exceeds the matching pool")
                if not obs["check_budget_envelope"]["can_afford"]:
                    violations.append("the budget envelope cannot afford the matching")
            elif trigger == TRANCHE_RELEASE_REQUEST:
                if obs["check_tranche_against_progress"].get("next_tranche") is None:
                    violations.append("no unpaid tranche left on this project")
                elif not obs["check_budget_envelope"]["can_afford"]:
                    violations.append("the budget envelope cannot pay the next tranche")
        policy = {"passed": not (failed or missing or violations), "failed_tools": failed,
                  "missing_tools": missing, "violations": violations}
        update = {"policy": policy, "trace": [_trace("policy_gate", inputs={"observed": list(obs)},
                                                     outputs=policy, ok=policy["passed"])]}
        if failed or missing:
            reason = "; ".join(f"{t}: {obs[t]['error']}" for t in failed) or f"missing results: {missing}"
            if state.get("replans", 0) < MAX_REPLANS:
                update.update({"replans": state.get("replans", 0) + 1, "replan_reason": reason,
                               "observations": {t: o for t, o in obs.items() if t not in failed}})
            else:
                update.update({"status": FAILED, "error_message": f"tools kept failing after {MAX_REPLANS} "
                                                                  f"re-plans: {reason}"})
        return update

    def after_policy(state: AgentState) -> str:
        if state.get("status") == FAILED:
            return "finalize"
        if state["policy"]["failed_tools"] or state["policy"]["missing_tools"]:
            return "planner"  # cycle: re-plan
        return "recommend"

    # ---------------------------------------------------------- recommend
    async def recommend(state: AgentState) -> dict:
        trigger, obs, policy = state["trigger_type"], state["observations"], state["policy"]
        rec = {"trigger_type": trigger, "target_id": state.get("target_id"),
               "municipality_code": state["municipality_code"], "policy_violations": policy["violations"],
               "plan_source": state.get("plan_source"), "advisory_only": True}
        if trigger == FUNDING_ROUND_CLOSED:
            qf, clusters = obs["calculate_quadratic_funding"], obs["cluster_round_proposals"]
            rec.update({
                "decision_requested": "Approve the quadratic-funding allocations of this round",
                "amount_tnd": qf["total_allocated_tnd"],
                "allocations": [{k: a[k] for k in ("proposal_id", "eligible_contributor_count",
                                                   "raw_matching_amount_tnd", "allocated_matching_tnd", "capped")}
                                for a in qf["allocations"]],
                "rejected_contributions": len(qf["rejected"]),
                "clusters": [{k: c[k] for k in ("canonical_title", "category", "size", "review_status")}
                             | {"estimated_cost_tnd": c["cost_estimate"]["estimated_cost_tnd"]}
                             for c in clusters["clusters"]],
                "verdict": "REVIEW_VIOLATIONS" if policy["violations"] else "READY_FOR_APPROVAL",
            })
        elif trigger == TRANCHE_RELEASE_REQUEST:
            check = obs["check_tranche_against_progress"]
            tranche = check.get("next_tranche") or {}
            rec.update({
                "decision_requested": ("Confirm that the next tranche stays FROZEN" if check["recommendation"] ==
                                       "HOLD_NEXT_TRANCHE" else "Approve the release of the next tranche"),
                "amount_tnd": tranche.get("amount_tnd"), "tranche_id": tranche.get("id"),
                "paid_pct": check["paid_pct"], "latest_progress_pct": check["latest_progress_pct"],
                "lag_pp": check["lag_pp"], "ml_recommendation": check["recommendation"],
                "reason": check["reason"], "anomalies": len(check["anomaly_events"]),
                "verdict": "HOLD" if check["recommendation"] == "HOLD_NEXT_TRANCHE" or policy["violations"]
                else check["recommendation"],
            })
        else:
            cost = obs["estimate_public_work_cost"]
            rec.update({"parsed_proposal": state["parsed_proposal"],
                        "cost_range_tnd": [cost["low_tnd"], cost["estimate_tnd"], cost["high_tnd"]],
                        "confidence": cost["confidence"], "verdict": "REGISTERED"})

        needs_human = trigger != CITIZEN_PROPOSAL
        if needs_human and rec.get("amount_tnd") and Decimal(str(rec["amount_tnd"])) > national_threshold:
            rec["required_role"] = "NATIONAL_ADMIN"
        elif needs_human:
            rec["required_role"] = "REGIONAL_AUDITOR or NATIONAL_ADMIN"

        # language only: the auditor briefing uses the MCP prompt + the LLM, with a template fallback
        summary = None
        if needs_human:
            prompt = await gateway.get_prompt("auditor_briefing", {"tool_result_json": json.dumps(rec, default=str),
                                                                   "language": "fr"})
            summary = await ask(llm, prompt)
        rec["summary"] = summary or _template_summary(rec)
        rec["summary_source"] = "llm" if summary else "template"
        return {"recommendation": rec, "status": WAITING_HUMAN if needs_human else RUNNING,
                "trace": [_trace("recommend", "auditor_briefing (MCP prompt)" if needs_human else "",
                                 outputs={"verdict": rec["verdict"], "summary_source": rec["summary_source"]})]}

    def after_recommend(state: AgentState) -> str:
        return "finalize" if state["trigger_type"] == CITIZEN_PROPOSAL else "human_gate"

    # ---------------------------------------------------------- human gate (interrupt)
    async def human_gate(state: AgentState) -> dict:
        rec = state["recommendation"]
        answer = interrupt({"question": rec["decision_requested"], "required_role": rec["required_role"],
                            "summary": rec["summary"], "verdict": rec["verdict"],
                            "previous_error": state.get("human_gate_error", "")})
        answer = answer if isinstance(answer, dict) else {}
        decision = str(answer.get("decision", "")).upper()
        role = str(answer.get("approver_role", "")).upper()
        problem = ""
        if decision not in (APPROVED, REJECTED):
            problem = "decision must be APPROVED or REJECTED"
        elif role == "AGENT_SERVICE":
            problem = "AGENT_SERVICE cannot approve: the AI never approves its own recommendation"
        elif role not in APPROVER_ROLES:
            problem = f"role {role or 'missing'} cannot decide (allowed: {', '.join(APPROVER_ROLES)})"
        elif rec["required_role"] == "NATIONAL_ADMIN" and role != "NATIONAL_ADMIN":
            problem = f"amount above {national_threshold} TND: only a NATIONAL_ADMIN can decide"
        elif not str(answer.get("reason", "")).strip():
            problem = "a reason is required"
        if problem:  # cycle: ask again
            return {"human_gate_error": problem, "status": WAITING_HUMAN,
                    "trace": [_trace("human_gate", inputs={"role": role, "decision": decision}, ok=False,
                                     error=problem)]}
        record = {"decision": decision, "approver_role": role, "approver_id": answer.get("approver_id"),
                  "reason": str(answer["reason"]).strip(),
                  "approval_record_id": answer.get("approval_record_id")}  # Person A's ApprovalRecord (Step H3)
        return {"human_decision": record, "human_gate_error": "", "approval_state": decision, "status": RUNNING,
                "trace": [_trace("human_gate", "ApprovalRecord", outputs=record)]}

    def after_human(state: AgentState) -> str:
        if state.get("human_gate_error"):
            return "human_gate"
        rec = state["recommendation"]
        if (state["trigger_type"] == TRANCHE_RELEASE_REQUEST and state["human_decision"]["decision"] == APPROVED
                and rec["verdict"] == "NO_OBJECTION"):
            return "settlement_handoff"
        return "finalize"

    # ---------------------------------------------------------- settlement hand-off (to Person A / Person C)
    async def settlement_handoff(state: AgentState) -> dict:
        rec, decision = state["recommendation"], state["human_decision"]
        request = {
            "tranche_id": rec["tranche_id"], "project_id": rec["target_id"],
            "municipality_code": rec["municipality_code"], "approved_amount_tnd": rec["amount_tnd"],
            "idempotency_key": f"settle-{rec['tranche_id']}-{state['thread_id']}",
            "approved_by_role": decision["approver_role"], "approval_reason": decision["reason"],
            "approval_record_id": decision.get("approval_record_id"),
            "next_step": ("Person A's request_settlement() creates the SETTLEMENT_PENDING record from the human "
                          "ApprovalRecord, then Person C's LedgerService.release_tranche settles it on-chain"),
        }
        return {"settlement_request": request,
                "trace": [_trace("settlement_handoff", "SettlementRecord (draft)", outputs=request)]}

    # ---------------------------------------------------------- finalize
    async def finalize(state: AgentState) -> dict:
        if state.get("status") == FAILED:
            return {"outcome": "FAILED", "final_message": state.get("error_message", "failed"),
                    "trace": [_trace("finalize", ok=False, error=state.get("error_message", ""))]}
        rec, trigger = state.get("recommendation") or {}, state["trigger_type"]
        decision = (state.get("human_decision") or {}).get("decision")
        if trigger == CITIZEN_PROPOSAL:
            outcome = "PROPOSAL_REGISTERED"
            reply = await ask(llm, _citizen_prompt(state))
            message = reply or _citizen_template(state)
        elif decision == REJECTED:
            outcome, message = "REJECTED_BY_HUMAN", f"The {rec['decision_requested'].lower()} was rejected."
        elif trigger == TRANCHE_RELEASE_REQUEST and rec["verdict"] != "NO_OBJECTION":
            outcome, message = "TRANCHE_HELD", "The tranche stays frozen: " + rec["reason"]
        elif trigger == TRANCHE_RELEASE_REQUEST:
            outcome, message = "SETTLEMENT_REQUESTED", "Tranche approved by a human; settlement handed to the ledger."
        else:
            outcome, message = "ALLOCATIONS_APPROVED", f"Matching of {rec['amount_tnd']} TND approved by a human."
        return {"status": COMPLETED, "outcome": outcome, "final_message": message,
                "trace": [_trace("finalize", outputs={"outcome": outcome})]}

    # ---------------------------------------------------------- wiring
    g = StateGraph(AgentState)
    for name, fn in [("intake", intake), ("planner", planner), ("act", act), ("policy_gate", policy_gate),
                     ("recommend", recommend), ("human_gate", human_gate),
                     ("settlement_handoff", settlement_handoff), ("finalize", finalize)]:
        g.add_node(name, fn)
    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", lambda s: "finalize" if s.get("status") == FAILED else "planner",
                            ["planner", "finalize"])
    g.add_edge("planner", "act")
    g.add_conditional_edges("act", after_act, ["act", "policy_gate"])
    g.add_conditional_edges("policy_gate", after_policy, ["planner", "recommend", "finalize"])
    g.add_conditional_edges("recommend", after_recommend, ["human_gate", "finalize"])
    g.add_conditional_edges("human_gate", after_human, ["human_gate", "settlement_handoff", "finalize"])
    g.add_edge("settlement_handoff", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


# ================================================================== helpers
def _dependencies_ok(tools: list[str], template: list[dict]) -> bool:
    """A tool that uses '$other_tool...' must come after other_tool."""
    position = {t: i for i, t in enumerate(tools)}
    for step in template:
        for v in step["args"].values():
            if isinstance(v, str) and v.startswith("$"):
                needed = v[1:].split(".")[0]
                if needed in position and position[needed] > position[step["tool"]]:
                    return False
    return True


def _summary(tool: str, result: dict) -> dict:
    if tool == "calculate_quadratic_funding":
        return {"total_allocated_tnd": result["total_allocated_tnd"], "n_allocations": len(result["allocations"]),
                "n_rejected": len(result["rejected"])}
    if tool == "cluster_round_proposals":
        return {"n_clusters": result["n_clusters"], "n_proposals": result["n_proposals"]}
    if tool == "check_tranche_against_progress":
        return {k: result.get(k) for k in ("recommendation", "paid_pct", "latest_progress_pct", "lag_pp")}
    if tool == "check_budget_envelope":
        return {k: result.get(k) for k in ("can_afford", "remaining_amount_tnd")}
    if tool == "estimate_public_work_cost":
        return {k: result.get(k) for k in ("estimate_tnd", "confidence")}
    return {}


def _template_summary(rec: dict) -> str:
    lines = [f"- Request: {rec['decision_requested'] if 'decision_requested' in rec else rec['trigger_type']}",
             f"- Verdict: {rec['verdict']}"]
    if rec.get("amount_tnd"):
        lines.append(f"- Amount: {rec['amount_tnd']} TND")
    if rec.get("reason"):
        lines.append(f"- Reason: {rec['reason']}")
    if rec.get("policy_violations"):
        lines.append(f"- Policy violations: {', '.join(rec['policy_violations'])}")
    lines.append("This is a recommendation; the decision belongs to the auditor.")
    return "\n".join(lines)


def _citizen_prompt(state: AgentState) -> str:
    p, rec = state["parsed_proposal"], state["recommendation"]
    lang = "Tunisian Darja (Arabic script)" if p["language"] == "DARJA" else "French"
    return (f"Reply in {lang}, in 3 short sentences, to a citizen who sent this proposal to the municipality: "
            f"\"{state['citizen_text']}\". Thank them, say it was registered under the category "
            f"{p['db_category']}, and that a rough estimate is between {rec['cost_range_tnd'][0]:.0f} and "
            f"{rec['cost_range_tnd'][2]:.0f} TND, to be confirmed by the municipality. No other numbers, no promises.")


def _citizen_template(state: AgentState) -> str:
    p, rec = state["parsed_proposal"], state["recommendation"]
    low, high = rec["cost_range_tnd"][0], rec["cost_range_tnd"][2]
    if p["language"] == "DARJA":
        return (f"يعيشك على المقترح متاعك. تسجّل في صنف {p['db_category']}. "
                f"التكلفة التقريبية بين {low:.0f} و {high:.0f} دينار، والبلدية باش تأكدها.")
    return (f"Merci pour votre proposition. Elle a été enregistrée dans la catégorie {p['db_category']}. "
            f"Coût indicatif entre {low:.0f} et {high:.0f} TND, à confirmer par la municipalité.")


# ================================================================== runner (used by Django in Step H and by the CLI)
@asynccontextmanager
async def open_checkpointer():
    """PostgreSQL checkpointer when AGENT_CHECKPOINT_DB is set, otherwise in-memory (same process only)."""
    url = os.getenv("AGENT_CHECKPOINT_DB")
    if url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(url) as saver:
            await saver.setup()  # creates the checkpoint tables the first time
            yield saver
    else:
        yield InMemorySaver()


async def start_run(request: dict, checkpointer, llm=None, gateway: McpGateway | None = None) -> dict:
    thread_id = request.get("thread_id") or str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    if gateway is not None:
        graph = build_graph(gateway, llm, checkpointer)
        await graph.ainvoke({**request, "thread_id": thread_id, "trace": []}, config)
        return await snapshot(graph, config)
    async with McpGateway.open() as gw:
        graph = build_graph(gw, llm, checkpointer)
        await graph.ainvoke({**request, "thread_id": thread_id, "trace": []}, config)
        return await snapshot(graph, config)


async def resume_run(thread_id: str, decision: dict, checkpointer, llm=None,
                     gateway: McpGateway | None = None) -> dict:
    config = {"configurable": {"thread_id": thread_id}}
    if gateway is not None:
        graph = build_graph(gateway, llm, checkpointer)
        await graph.ainvoke(Command(resume=decision), config)
        return await snapshot(graph, config)
    async with McpGateway.open() as gw:
        graph = build_graph(gw, llm, checkpointer)
        await graph.ainvoke(Command(resume=decision), config)
        return await snapshot(graph, config)


async def snapshot(graph, config) -> dict:
    snap = await graph.aget_state(config)
    values = dict(snap.values)
    values["waiting_for"] = list(snap.next)
    values["interrupt"] = next((i.value for t in snap.tasks for i in t.interrupts), None)
    return values


def execution_record(state: dict) -> dict:
    """Fields for Person A's AgentExecution + one dict per AgentExecutionStep (saved in Step H)."""
    target_type = {FUNDING_ROUND_CLOSED: "FUNDING_ROUND", TRANCHE_RELEASE_REQUEST: "WORK_PROJECT",
                   CITIZEN_PROPOSAL: "PROPOSAL"}.get(state.get("trigger_type"), "UNKNOWN")
    return {
        "execution": {
            "thread_id": state.get("thread_id"), "trigger_type": state.get("trigger_type"),
            "target_type": target_type, "target_id": state.get("target_id"),
            "status": state.get("status"), "recommendation": state.get("recommendation") or {},
            "requires_human_approval": state.get("trigger_type") != CITIZEN_PROPOSAL,
            "approval_state": state.get("approval_state"), "error_message": state.get("error_message", ""),
        },
        "steps": [{"step_index": i, **{k: v for k, v in step.items()}} for i, step in enumerate(state.get("trace", []))],
    }


def run_async(coro):
    """psycopg (PostgreSQL checkpointer) cannot use Windows' default event loop."""
    if sys.platform == "win32":
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)
    return asyncio.run(coro)


# ================================================================== command line demo
def _print(state: dict) -> None:
    print(f"\nthread_id : {state.get('thread_id')}")
    print(f"status    : {state.get('status')}   approval: {state.get('approval_state')}   "
          f"outcome: {state.get('outcome', '-')}")
    print(f"plan      : {[s['tool'] for s in state.get('plan', [])]} (source: {state.get('plan_source')}, "
          f"re-plans: {state.get('replans', 0)})")
    print("trace     :")
    for i, step in enumerate(state.get("trace", [])):
        mark = "ok " if step["status"] == "SUCCEEDED" else "ERR"
        print(f"  {i:2d} [{mark}] {step['node_name']:18} {step['tool_or_skill_name']:32} "
              f"{json.dumps(step['output_summary'], ensure_ascii=False, default=str)[:90]}")
    if state.get("interrupt"):
        print("\nWAITING FOR A HUMAN DECISION:")
        print(json.dumps(state["interrupt"], ensure_ascii=False, indent=2, default=str))
        print(f"\n-> python -m agent.langgraph_agent approve {state['thread_id']} --role REGIONAL_AUDITOR "
              f"--reason \"...\"")
    if state.get("settlement_request"):
        print("\nSETTLEMENT REQUEST (for Person A / Person C):")
        print(json.dumps(state["settlement_request"], ensure_ascii=False, indent=2))
    if state.get("final_message"):
        print(f"\nFINAL: {state['final_message']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Baladiya-Trust LangGraph agent")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("round"); p.add_argument("round_id"); p.add_argument("municipality_code")
    p = sub.add_parser("tranche"); p.add_argument("project_id"); p.add_argument("municipality_code")
    p = sub.add_parser("citizen"); p.add_argument("municipality_code"); p.add_argument("text")
    for name in ("approve", "reject"):
        p = sub.add_parser(name); p.add_argument("thread_id")
        p.add_argument("--role", default="REGIONAL_AUDITOR"); p.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    async def go():
        llm = get_llm()
        async with open_checkpointer() as saver:
            if args.command in ("approve", "reject"):
                decision = {"decision": APPROVED if args.command == "approve" else REJECTED,
                            "approver_role": args.role, "reason": args.reason}
                return await resume_run(args.thread_id, decision, saver, llm)
            request = {
                "round": {"trigger_type": FUNDING_ROUND_CLOSED, "target_id": getattr(args, "round_id", None)},
                "tranche": {"trigger_type": TRANCHE_RELEASE_REQUEST, "target_id": getattr(args, "project_id", None)},
                "citizen": {"trigger_type": CITIZEN_PROPOSAL, "citizen_text": getattr(args, "text", "")},
            }[args.command]
            return await start_run({**request, "municipality_code": args.municipality_code}, saver, llm)

    if not os.getenv("AGENT_CHECKPOINT_DB"):
        print("(AGENT_CHECKPOINT_DB not set: in-memory checkpoints, a paused run cannot be resumed later)")
    _print(run_async(go()))


if __name__ == "__main__":
    main()
