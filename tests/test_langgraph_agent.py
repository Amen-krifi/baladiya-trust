"""Tests for the Baladiya-Trust LangGraph agent: cycles, MCP calls, policy gate, human gate, checkpointing.

They use the in-memory MCP transport and an in-memory checkpointer, with no LLM or a fake LLM.
The PostgreSQL test runs only when AGENT_TEST_POSTGRES_URL is set.
"""
import asyncio
import json
import os
import sys
import uuid
from decimal import Decimal

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.checkpoint.memory import InMemorySaver

from agent.langgraph_agent import build_graph, execution_record, resume_run, start_run
from agent.mcp_gateway import McpGateway, McpToolError
from agent.state import CITIZEN_PROPOSAL, FUNDING_ROUND_CLOSED, TRANCHE_RELEASE_REQUEST

pytestmark = pytest.mark.anyio
ROUND = {"trigger_type": FUNDING_ROUND_CLOSED, "target_id": "ROUND-SBEITLA-2026-1", "municipality_code": "SBEITLA"}
ROAD = {"trigger_type": TRANCHE_RELEASE_REQUEST, "target_id": "PRJ-ROAD-01", "municipality_code": "SBEITLA"}
LIGHT = {"trigger_type": TRANCHE_RELEASE_REQUEST, "target_id": "PRJ-LIGHT-01", "municipality_code": "SBEITLA"}
AUDITOR = {"decision": "APPROVED", "approver_role": "REGIONAL_AUDITOR", "reason": "Checked on site"}


@pytest.fixture
def anyio_backend():
    # psycopg (PostgreSQL checkpointer) refuses Windows' default ProactorEventLoop
    if sys.platform == "win32":
        return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}
    return "asyncio"


@pytest.fixture
async def gateway():
    async with McpGateway.open("memory") as gw:
        yield gw


def tools_called(state):
    return [s["tool_or_skill_name"] for s in state["trace"] if s["node_name"] == "act"]


class FlakyGateway:
    """Makes a tool fail the first `failures` times, to exercise the re-plan cycle."""

    def __init__(self, inner, tool, failures):
        self.inner, self.tool, self.failures = inner, tool, failures

    async def call_tool(self, name, args):
        if name == self.tool and self.failures > 0:
            self.failures -= 1
            raise McpToolError("temporary failure")
        return await self.inner.call_tool(name, args)

    async def get_prompt(self, name, args):
        return await self.inner.get_prompt(name, args)


# ---------------------------------------------------------------- structure
async def test_graph_is_a_real_cyclic_state_machine(gateway):
    graph = build_graph(gateway).get_graph()
    nodes = set(graph.nodes) - {"__start__", "__end__"}
    assert nodes == {"intake", "planner", "act", "policy_gate", "recommend", "human_gate",
                     "settlement_handoff", "finalize"}
    edges = {(e.source, e.target) for e in graph.edges}
    assert ("act", "act") in edges                    # ReAct loop
    assert ("policy_gate", "planner") in edges        # re-plan loop
    assert ("human_gate", "human_gate") in edges      # invalid human answer -> ask again


# ---------------------------------------------------------------- funding round
async def test_funding_round_pauses_for_a_human_then_completes(gateway):
    saver = InMemorySaver()
    state = await start_run(ROUND, saver, gateway=gateway)
    assert state["status"] == "WAITING_HUMAN" and state["waiting_for"] == ["human_gate"]
    assert tools_called(state) == ["cluster_round_proposals", "calculate_quadratic_funding", "check_budget_envelope"]
    rec = state["recommendation"]
    assert rec["verdict"] == "READY_FOR_APPROVAL" and Decimal(rec["amount_tnd"]) == Decimal("32451.361")
    assert rec["allocations"][0]["proposal_id"] == "P-LIGHT-1" and rec["rejected_contributions"] == 4

    done = await resume_run(state["thread_id"], AUDITOR, saver, gateway=gateway)
    assert done["status"] == "COMPLETED" and done["approval_state"] == "APPROVED"
    assert done["outcome"] == "ALLOCATIONS_APPROVED"


# ---------------------------------------------------------------- tranches
async def test_suspicious_tranche_stays_frozen_even_if_approved(gateway):
    saver = InMemorySaver()
    state = await start_run(ROAD, saver, gateway=gateway)
    assert state["recommendation"]["verdict"] == "HOLD" and state["recommendation"]["lag_pp"] == 27.0
    done = await resume_run(state["thread_id"], AUDITOR, saver, gateway=gateway)
    assert done["outcome"] == "TRANCHE_HELD" and "settlement_request" not in done


async def test_healthy_tranche_approved_by_human_is_handed_to_settlement(gateway):
    saver = InMemorySaver()
    state = await start_run(LIGHT, saver, gateway=gateway)
    done = await resume_run(state["thread_id"], AUDITOR, saver, gateway=gateway)
    req = done["settlement_request"]
    assert done["outcome"] == "SETTLEMENT_REQUESTED"
    assert req["approved_amount_tnd"] == "12375.000" and req["idempotency_key"].startswith("settle-TR-PRJ-LIGHT-01-3")


async def test_rejected_tranche_is_not_paid(gateway):
    saver = InMemorySaver()
    state = await start_run(LIGHT, saver, gateway=gateway)
    done = await resume_run(state["thread_id"], {**AUDITOR, "decision": "REJECTED"}, saver, gateway=gateway)
    assert done["outcome"] == "REJECTED_BY_HUMAN" and "settlement_request" not in done


# ---------------------------------------------------------------- human gate rules
@pytest.mark.parametrize("answer,error", [
    ({**AUDITOR, "approver_role": "AGENT_SERVICE"}, "AI never approves"),
    ({**AUDITOR, "approver_role": "COOP_MEMBER"}, "cannot decide"),
    ({**AUDITOR, "decision": "MAYBE"}, "APPROVED or REJECTED"),
    ({**AUDITOR, "reason": "  "}, "reason is required"),
])
async def test_invalid_human_answers_are_refused_and_the_agent_waits_again(gateway, answer, error):
    saver = InMemorySaver()
    state = await start_run(LIGHT, saver, gateway=gateway)
    again = await resume_run(state["thread_id"], answer, saver, gateway=gateway)
    assert again["status"] == "WAITING_HUMAN" and again["waiting_for"] == ["human_gate"]
    assert error in again["interrupt"]["previous_error"]
    done = await resume_run(state["thread_id"], AUDITOR, saver, gateway=gateway)   # a valid answer still works
    assert done["status"] == "COMPLETED"


async def test_large_amounts_need_a_national_admin(gateway):
    saver = InMemorySaver()
    graph = build_graph(gateway, checkpointer=saver, national_threshold=Decimal("10000"))
    config = {"configurable": {"thread_id": "big"}}
    await graph.ainvoke({**LIGHT, "thread_id": "big", "trace": []}, config)
    from langgraph.types import Command
    await graph.ainvoke(Command(resume=AUDITOR), config)                       # regional auditor: refused
    assert (await graph.aget_state(config)).values["human_gate_error"].startswith("amount above")
    await graph.ainvoke(Command(resume={**AUDITOR, "approver_role": "NATIONAL_ADMIN"}), config)
    assert (await graph.aget_state(config)).values["outcome"] == "SETTLEMENT_REQUESTED"


# ---------------------------------------------------------------- re-plan cycle
async def test_tool_failure_triggers_a_replan_and_recovers(gateway):
    flaky = FlakyGateway(gateway, "check_budget_envelope", failures=1)
    state = await start_run(ROAD, InMemorySaver(), gateway=flaky)
    assert state["replans"] == 1 and state["status"] == "WAITING_HUMAN"
    assert [s["node_name"] for s in state["trace"]].count("planner") == 2


async def test_tool_failing_forever_ends_in_failed_after_max_replans(gateway):
    flaky = FlakyGateway(gateway, "check_budget_envelope", failures=99)
    state = await start_run(ROAD, InMemorySaver(), gateway=flaky)
    assert state["status"] == "FAILED" and state["outcome"] == "FAILED"
    assert "after 2 re-plans" in state["error_message"]


async def test_unknown_project_fails_cleanly(gateway):
    state = await start_run({**ROAD, "target_id": "NOPE"}, InMemorySaver(), gateway=gateway)
    assert state["status"] == "FAILED" and "baladiya://catalog" in state["error_message"]


async def test_invalid_request_is_rejected_at_intake(gateway):
    state = await start_run({"trigger_type": "PAY_ME", "municipality_code": "SBEITLA"}, InMemorySaver(), gateway=gateway)
    assert state["status"] == "FAILED" and "unknown trigger_type" in state["error_message"]


# ---------------------------------------------------------------- LLM: plan-and-solve with validation
async def test_valid_llm_plan_is_used(gateway):
    llm = FakeListChatModel(responses=[json.dumps({"steps": [
        {"tool": "check_tranche_against_progress", "why": "first check the works"},
        {"tool": "check_budget_envelope", "why": "then the budget"}]}), "Résumé pour l'auditeur."])
    state = await start_run(LIGHT, InMemorySaver(), llm=llm, gateway=gateway)
    assert state["plan_source"] == "llm" and state["plan"][0]["why"] == "first check the works"
    assert state["recommendation"]["summary_source"] == "llm"


@pytest.mark.parametrize("bad_plan", [
    "I think you should pay the contractor.",                                                    # not JSON
    json.dumps({"steps": [{"tool": "release_money_now"}]}),                                       # unknown tool
    json.dumps({"steps": [{"tool": "check_budget_envelope"}, {"tool": "check_tranche_against_progress"}]}),  # wrong order
])
async def test_invalid_llm_plan_falls_back_to_the_template(gateway, bad_plan):
    llm = FakeListChatModel(responses=[bad_plan, "summary"])
    state = await start_run(LIGHT, InMemorySaver(), llm=llm, gateway=gateway)
    assert state["plan_source"] == "template"
    assert tools_called(state) == ["check_tranche_against_progress", "check_budget_envelope"]


# ---------------------------------------------------------------- citizen proposal (no money -> no human gate)
async def test_citizen_proposal_in_darja(gateway):
    request = {"trigger_type": CITIZEN_PROPOSAL, "municipality_code": "SBEITLA", "citizen_text": "نحبّو يضوّيو الحومة"}
    state = await start_run(request, InMemorySaver(), gateway=gateway)
    assert state["status"] == "COMPLETED" and state["approval_state"] == "NOT_REQUIRED"
    assert state["parsed_proposal"]["db_category"] == "LIGHTING" and state["parsed_proposal"]["language"] == "DARJA"
    assert "يعيشك" in state["final_message"]          # template reply in Darja when no LLM
    assert tools_called(state) == ["estimate_public_work_cost"]


# ---------------------------------------------------------------- AgentExecution mapping
async def test_execution_record_matches_person_a_models(gateway):
    state = await start_run(ROUND, InMemorySaver(), gateway=gateway)
    record = execution_record(state)
    assert record["execution"]["status"] == "WAITING_HUMAN" and record["execution"]["approval_state"] == "PENDING_HUMAN"
    assert record["execution"]["target_type"] == "FUNDING_ROUND"
    step = record["steps"][0]
    assert {"step_index", "node_name", "tool_or_skill_name", "input_summary", "output_summary", "status"} <= set(step)
    json.dumps(record, default=str)


# ---------------------------------------------------------------- PostgreSQL checkpointing (restart-safe)
@pytest.mark.skipif(not os.getenv("AGENT_TEST_POSTGRES_URL"), reason="set AGENT_TEST_POSTGRES_URL to run")
async def test_postgres_checkpoint_survives_a_restart():
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    url, thread = os.getenv("AGENT_TEST_POSTGRES_URL"), f"test-{uuid.uuid4()}"
    async with McpGateway.open("memory") as gw:
        async with AsyncPostgresSaver.from_conn_string(url) as saver:            # "process 1"
            await saver.setup()
            paused = await start_run({**LIGHT, "thread_id": thread}, saver, gateway=gw)
            assert paused["status"] == "WAITING_HUMAN"
        async with AsyncPostgresSaver.from_conn_string(url) as saver:            # "process 2", fresh connection
            done = await resume_run(thread, AUDITOR, saver, gateway=gw)
    assert done["outcome"] == "SETTLEMENT_REQUESTED"
