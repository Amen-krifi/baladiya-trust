"""Tests for BaladiyaTreasuryMCP, called THROUGH THE MCP PROTOCOL (in-process client), like the agent will."""
import json
from decimal import Decimal

import pytest

try:
    from mcp import Client  # MCP SDK v2
except ImportError:  # pragma: no cover
    Client = None

from mcp_server.baladiya_treasury_mcp import mcp

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(Client is None, reason="needs MCP SDK v2: pip install -U \"mcp[cli]\""),
]
ROUND = "ROUND-SBEITLA-2026-1"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def data(result):
    """A tool result as a dict (structured content in some SDK versions, JSON text in others)."""
    assert not result.is_error, result.content[0].text
    return result.structured_content if result.structured_content is not None else json.loads(result.content[0].text)


async def read(client, uri):
    return json.loads((await client.read_resource(uri)).contents[0].text)


# ---------------------------------------------------------------- discovery
async def test_server_exposes_resources_tools_and_prompt():
    async with Client(mcp) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        templates = {t.uri_template for t in (await client.list_resource_templates()).resource_templates}
        resources = {str(r.uri) for r in (await client.list_resources()).resources}
        prompts = {p.name for p in (await client.list_prompts()).prompts}
    assert set(tools) == {"calculate_quadratic_funding", "cluster_round_proposals", "estimate_public_work_cost",
                          "check_tranche_against_progress", "check_budget_envelope",
                          "forecast_project_completion"}
    assert all(t.annotations.read_only_hint for t in tools.values())        # nothing writes or pays
    assert templates == {"baladiya://municipality/{municipality_code}/budget-envelope",
                         "baladiya://funding-round/{round_id}",
                         "baladiya://project/{project_id}/tranche-schedule"}
    assert resources == {"baladiya://catalog"}
    assert prompts == {"auditor_briefing"}


# ---------------------------------------------------------------- resources
async def test_budget_envelope_resource():
    async with Client(mcp) as client:
        env = await read(client, "baladiya://municipality/SBEITLA/budget-envelope")
    # 2 000 000 - 150 000 reserved - 900 000 allocated
    assert Decimal(env["remaining_amount_tnd"]) == Decimal("950000")
    assert env["municipality"]["governorate"] == "Kasserine"


async def test_funding_round_resource():
    async with Client(mcp) as client:
        rnd = await read(client, f"baladiya://funding-round/{ROUND}")
    assert rnd["matching_pool_tnd"] == "40000.000"
    assert rnd["contributions_by_eligibility"] == {"ELIGIBLE": 91, "PENDING": 3}


async def test_tranche_schedule_resource():
    async with Client(mcp) as client:
        sched = await read(client, "baladiya://project/PRJ-ROAD-01/tranche-schedule")
    assert (sched["paid_pct"], sched["latest_progress_pct"], sched["lag_pp"]) == (75.0, 48.0, 27.0)


# ---------------------------------------------------------------- tools
async def test_quadratic_funding_tool_uses_the_round_rules():
    async with Client(mcp) as client:
        qf = data(await client.call_tool("calculate_quadratic_funding", {"round_id": ROUND}))
    first = qf["allocations"][0]
    assert first["proposal_id"] == "P-LIGHT-1"                      # 60 small supporters win
    assert Decimal(first["raw_matching_amount_tnd"]) == 35400       # (60*sqrt10)^2 - 600
    assert first["capped"] and Decimal(first["allocated_matching_tnd"]) == 20000  # 50 % of the 40 000 pool
    assert Decimal(qf["total_allocated_tnd"]) <= 40000
    assert len(qf["rejected"]) == 4                                 # 3 PENDING + 1 non-monetary


async def test_cluster_tool_groups_the_three_lighting_proposals():
    async with Client(mcp) as client:
        out = data(await client.call_tool("cluster_round_proposals", {"round_id": ROUND}))
    lighting = next(c for c in out["clusters"] if c["category"] == "LIGHTING")
    assert sorted(lighting["proposal_ids"]) == ["P-LIGHT-1", "P-LIGHT-2", "P-LIGHT-3"]
    assert lighting["review_status"] == "PENDING_REVIEW"
    assert lighting["cost_estimate"]["estimated_cost_tnd"] == "49500.000"   # 30 lamps, Kasserine +10 %


async def test_cost_tool_uses_the_municipality_governorate():
    async with Client(mcp) as client:
        out = data(await client.call_tool("estimate_public_work_cost",
                                          {"category": "ROADS", "quantity": 300, "municipality_code": "SBEITLA"}))
    assert out["estimated_cost_tnd"] == "39600.000"                 # 300 m x 120 x 1.10


async def test_tranche_check_holds_the_suspicious_project():
    async with Client(mcp) as client:
        road = data(await client.call_tool("check_tranche_against_progress", {"project_id": "PRJ-ROAD-01"}))
        light = data(await client.call_tool("check_tranche_against_progress", {"project_id": "PRJ-LIGHT-01"}))
    assert road["recommendation"] == "HOLD_NEXT_TRANCHE" and road["lag_pp"] == 27.0
    assert road["advisory_only"] is True
    assert any(e["anomaly_type"] == "PROGRESS_LAG_CRITICAL" for e in road["anomaly_events"])
    assert light["recommendation"] == "NO_OBJECTION"


async def test_budget_envelope_tool():
    async with Client(mcp) as client:
        ok = data(await client.call_tool("check_budget_envelope", {"municipality_code": "SBEITLA", "amount_tnd": "49500"}))
        too_much = data(await client.call_tool("check_budget_envelope",
                                               {"municipality_code": "SBEITLA", "amount_tnd": "1000000"}))
    assert ok["can_afford"] is True and Decimal(ok["remaining_after_tnd"]) == Decimal("900500")
    assert too_much["can_afford"] is False


async def test_errors_are_explained_to_the_agent():
    async with Client(mcp) as client:
        unknown = await client.call_tool("check_tranche_against_progress", {"project_id": "NOPE"})
        bad_amount = await client.call_tool("check_budget_envelope", {"municipality_code": "SBEITLA", "amount_tnd": "abc"})
    assert unknown.is_error and "baladiya://catalog" in unknown.content[0].text
    assert bad_amount.is_error and "must be a number" in bad_amount.content[0].text


# ---------------------------------------------------------------- prompt
async def test_auditor_briefing_prompt():
    async with Client(mcp) as client:
        prompt = await client.get_prompt("auditor_briefing", {"tool_result_json": '{"x": 1}', "language": "ar"})
    text = prompt.messages[0].content.text
    assert "Tunisian Darja" in text and "the decision belongs to the auditor" in text and '{"x": 1}' in text
