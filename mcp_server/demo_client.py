"""Terminal demo of BaladiyaTreasuryMCP — a Python alternative to the MCP Inspector.

It starts the server as a separate process (stdio transport, exactly like the LangGraph agent
will), then lists what the server offers and calls every resource, tool and the prompt.

Run from the project root:
    python -m mcp_server.demo_client
"""
import asyncio
import json
import sys

from mcp import Client, StdioServerParameters

ROUND, ROAD, LIGHT = "ROUND-SBEITLA-2026-1", "PRJ-ROAD-01", "PRJ-LIGHT-01"


def title(text):
    print("\n" + "=" * 78 + f"\n{text}\n" + "=" * 78)


def as_dict(result):
    if result.is_error:
        return {"ERROR": result.content[0].text}
    return result.structured_content if result.structured_content is not None else json.loads(result.content[0].text)


def show(data, keys=None):
    if keys:
        data = {k: data[k] for k in keys if k in data}
    print(json.dumps(data, ensure_ascii=False, indent=2))


async def main():
    server = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.baladiya_treasury_mcp"])
    async with Client(server) as client:
        title(f"Connected to {client.server_info.name} over stdio")
        print(client.instructions)

        title("1. What the server offers")
        for t in (await client.list_tools()).tools:
            print(f"  TOOL      {t.name:32} read-only={t.annotations.read_only_hint}")
        for r in (await client.list_resources()).resources:
            print(f"  RESOURCE  {r.uri}")
        for r in (await client.list_resource_templates()).resource_templates:
            print(f"  TEMPLATE  {r.uri_template}")
        for p in (await client.list_prompts()).prompts:
            print(f"  PROMPT    {p.name}")

        title("2. Resource: baladiya://catalog")
        show(json.loads((await client.read_resource("baladiya://catalog")).contents[0].text))

        title("3. Resource: budget envelope of Sbeitla")
        env = json.loads((await client.read_resource("baladiya://municipality/SBEITLA/budget-envelope")).contents[0].text)
        show(env, ["total_amount_tnd", "reserved_amount_tnd", "allocated_amount_tnd", "disbursed_amount_tnd",
                   "remaining_amount_tnd", "unpaid_committed_tnd"])

        title("4. Tool: cluster_round_proposals")
        out = as_dict(await client.call_tool("cluster_round_proposals", {"round_id": ROUND}))
        for c in out["clusters"]:
            print(f"  {c['canonical_title']:32} size={c['size']}  category={c['category']:16} "
                  f"cost={c['cost_estimate']['estimated_cost_tnd']} TND  status={c['review_status']}")

        title("5. Tool: calculate_quadratic_funding")
        qf = as_dict(await client.call_tool("calculate_quadratic_funding", {"round_id": ROUND}))
        print(f"  pool={qf['calculation_inputs']['matching_pool_tnd']}  scale_factor={qf['calculation_inputs']['scale_factor']}"
              f"  cap={qf['calculation_inputs']['project_cap_tnd']}")
        for a in qf["allocations"]:
            print(f"  {a['proposal_id']:10} contributors={a['eligible_contributor_count']:3}  "
                  f"raw={a['raw_matching_amount_tnd']:>10}  allocated={a['allocated_matching_tnd']:>10}  capped={a['capped']}")
        print(f"  total allocated={qf['total_allocated_tnd']}  unallocated={qf['unallocated_tnd']}")
        for r in qf["rejected"]:
            print(f"  rejected {r['participant_id']}: {r['reason']}")

        title("6. Tool: estimate_public_work_cost (300 m of road in Sbeitla)")
        show(as_dict(await client.call_tool("estimate_public_work_cost",
                                             {"category": "ROADS", "quantity": 300, "municipality_code": "SBEITLA"})),
             ["low_tnd", "estimate_tnd", "high_tnd", "confidence", "assumptions"])

        title("7. Tool: check_tranche_against_progress")
        for project in (LIGHT, ROAD):
            r = as_dict(await client.call_tool("check_tranche_against_progress", {"project_id": project}))
            print(f"  {project}: paid {r['paid_pct']}% / built {r['latest_progress_pct']}% -> {r['recommendation']}")
            print(f"     {r['reason']}")

        title("8. Tool: check_budget_envelope (49 500 TND)")
        show(as_dict(await client.call_tool("check_budget_envelope",
                                             {"municipality_code": "SBEITLA", "amount_tnd": "49500"})))

        title("9. Error handling: unknown project")
        show(as_dict(await client.call_tool("check_tranche_against_progress", {"project_id": "NOPE"})))

        title("10. Prompt: auditor_briefing (Darja)")
        prompt = await client.get_prompt("auditor_briefing", {"tool_result_json": '{"example": true}', "language": "ar"})
        print(prompt.messages[0].content.text)


if __name__ == "__main__":
    asyncio.run(main())
