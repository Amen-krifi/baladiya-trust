"""BaladiyaTreasuryMCP — Person B's custom MCP server (Baladiya-Trust, Track 4).

MCP (Model Context Protocol) is a standard way for an AI agent to read data and use tools.
This server is the agent's "service counter" at the municipal treasury:

  RESOURCES (read-only data, addressed by a URI)
    baladiya://catalog                                     what exists (municipalities, rounds, projects)
    baladiya://municipality/{municipality_code}/budget-envelope
    baladiya://funding-round/{round_id}
    baladiya://project/{project_id}/tranche-schedule

  TOOLS (actions the agent can call)
    calculate_quadratic_funding      -> QuadraticFundingMathSkill on the round's real contributions
    cluster_round_proposals          -> DarjaProposalClustererSkill on the round's proposals
    estimate_public_work_cost        -> PublicWorksCostEstimator
    check_tranche_against_progress   -> ML works detector: may the next tranche be released?
    check_budget_envelope            -> can the envelope afford an amount?

  PROMPT
    auditor_briefing                 -> template asking the LLM to brief a human auditor

Every tool is READ-ONLY and ADVISORY: none writes to the database or moves money.
Payments need a human ApprovalRecord and Person C's smart contract.

Run it:
    python -m mcp_server.baladiya_treasury_mcp                       (stdio, used by the agent)
    npx @modelcontextprotocol/inspector python -m mcp_server.baladiya_treasury_mcp   (visual test)
"""
import json
from decimal import Decimal

import pandas as pd

try:  # official MCP SDK v2: FastMCP was renamed MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP
    from mcp.server.mcpserver.exceptions import ResourceError, ToolError
except ImportError:  # MCP SDK v1 (the professor's template)
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ResourceError, ToolError
from mcp.types import ToolAnnotations

from agent.skills.cost_estimator import PublicWorksCostEstimator
from agent.skills.darja_proposal_clusterer import DarjaProposalClustererSkill
from agent.skills.quadratic_funding_math import QuadraticFundingMathSkill
from ml import config as ml_config
from ml.forecast import ProgressForecaster
from ml.works_detector import WorksAnomalyDetector
from mcp_server.treasury_data import get_repository

mcp = FastMCP(
    "BaladiyaTreasuryMCP",
    instructions=("Municipal treasury of Baladiya-Trust (Tunisia). Read budget envelopes, funding rounds and "
                  "tranche schedules; compute quadratic funding, cluster Darja/French proposals, estimate costs "
                  "and check tranches against works progress. All tools are advisory: they never approve or pay."),
)
repo = get_repository()
READ_ONLY = ToolAnnotations.model_validate({"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True})


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def _require(value, what: str, key: str, error=ToolError):
    """ToolError / ResourceError: an EXPECTED problem whose message is sent back to the agent."""
    if value is None:
        raise error(f"Unknown {what}: {key!r}. Read baladiya://catalog to see the valid ids.")
    return value


def _paid_pct(project: dict) -> float:
    paid = sum(Decimal(t["settled_amount_tnd"]) for t in project["tranches"])
    contract = Decimal(project["contract_value_tnd"])
    return float(paid / contract * 100) if contract else 0.0


# =========================================================================== RESOURCES
@mcp.resource("baladiya://catalog", mime_type="application/json",
              description="Municipalities, funding rounds and projects available to the agent.")
def catalog() -> str:
    return _json(repo.list_catalog())


@mcp.resource("baladiya://municipality/{municipality_code}/budget-envelope", mime_type="application/json",
              description="Budget envelope of a municipality (BudgetEnvelope model) with remaining amounts.")
def budget_envelope(municipality_code: str) -> str:
    env = _require(repo.get_budget_envelope(municipality_code), "municipality", municipality_code, ResourceError)
    total, reserved = Decimal(env["total_amount_tnd"]), Decimal(env["reserved_amount_tnd"])
    allocated, disbursed = Decimal(env["allocated_amount_tnd"]), Decimal(env["disbursed_amount_tnd"])
    return _json({**env,
                  "municipality": repo.get_municipality(municipality_code),
                  "remaining_amount_tnd": str(total - reserved - allocated),
                  "unpaid_committed_tnd": str(allocated - disbursed)})


@mcp.resource("baladiya://funding-round/{round_id}", mime_type="application/json",
              description="Participatory funding round (FundingRound model) with a summary of its contributions.")
def funding_round(round_id: str) -> str:
    rnd = _require(repo.get_funding_round(round_id), "funding round", round_id, ResourceError)
    contribs = repo.list_contributions(round_id)
    by_status = {}
    for c in contribs:
        by_status[c["eligibility_status"]] = by_status.get(c["eligibility_status"], 0) + 1
    return _json({**rnd, "n_contributions": len(contribs), "contributions_by_eligibility": by_status,
                  "n_proposals": len(repo.list_proposals(round_id))})


@mcp.resource("baladiya://project/{project_id}/tranche-schedule", mime_type="application/json",
              description="Work project, its payment tranches and paid % vs latest inspected progress.")
def tranche_schedule(project_id: str) -> str:
    project = _require(repo.get_project(project_id), "project", project_id, ResourceError)
    inspections = repo.list_inspections(project_id)
    latest = inspections[-1]["progress_pct"] if inspections else None
    paid = _paid_pct(project)
    return _json({**project, "paid_pct": round(paid, 2), "latest_progress_pct": latest,
                  "lag_pp": round(paid - latest, 2) if latest is not None else None,
                  "n_inspections": len(inspections)})


# =========================================================================== TOOLS
@mcp.tool(annotations=READ_ONLY)
def calculate_quadratic_funding(round_id: str) -> dict:
    """Compute the quadratic-funding matching of every proposal of a funding round.

    Uses the round's real contributions, matching pool and rules_config. Only ELIGIBLE,
    MONETARY_TND contributions count; every rejected contribution comes with a reason.
    Returns one QFAllocationResult-shaped row per proposal. Advisory: nothing is paid.
    """
    rnd = _require(repo.get_funding_round(round_id), "funding round", round_id)
    result = QuadraticFundingMathSkill().execute(repo.list_contributions(round_id), rnd["matching_pool_tnd"],
                                                 rules_config=rnd.get("rules_config") or {})
    return {"funding_round_id": round_id, "round_title": rnd["title"], **result}


@mcp.tool(annotations=READ_ONLY)
def cluster_round_proposals(round_id: str) -> dict:
    """Group the Darja / French / Arabizi proposals of a funding round into clusters and estimate their cost.

    Never deletes a proposal: every cluster is PENDING_REVIEW until a human confirms it.
    """
    rnd = _require(repo.get_funding_round(round_id), "funding round", round_id)
    municipality = repo.get_municipality(rnd["municipality_code"]) or {}
    proposals = [{"proposal_id": p["id"], "text": f"{p['title']}. {p['description']}",
                  "municipality": p["municipality"]} for p in repo.list_proposals(round_id)]
    result = DarjaProposalClustererSkill().execute(proposals, governorate=municipality.get("governorate"))
    return {"funding_round_id": round_id, **result}


@mcp.tool(annotations=READ_ONLY)
def estimate_public_work_cost(category: str, quantity: float | None = None,
                              municipality_code: str | None = None) -> dict:
    """Estimate the cost range (low / estimate / high, in TND) of a public work.

    category: LIGHTING, ROADS, WATER_SANITATION, GREEN_SPACES, PUBLIC_BUILDINGS, OTHER
              (or a detailed topic: ROAD, WATER, WASTE, SCHOOL, GREEN, HEALTH).
    quantity: optional (lamps, meters, containers, classrooms, m2...).
    municipality_code: optional, adds the interior-governorate surcharge when relevant.
    Unit prices are illustrative, not official.
    """
    governorate = None
    if municipality_code:
        governorate = _require(repo.get_municipality(municipality_code), "municipality",
                               municipality_code)["governorate"]
    return PublicWorksCostEstimator().execute(category, quantity, governorate)


@mcp.tool(annotations=READ_ONLY)
def check_tranche_against_progress(project_id: str) -> dict:
    """Compare money already paid with the works really done, before the next tranche is released.

    Runs the ML works detector (rules + rolling z-score) on the project's inspections.
    Recommendation: HOLD_NEXT_TRANCHE (paid % - progress % > 20), NEEDS_HUMAN_REVIEW (other anomaly)
    or NO_OBJECTION. Advisory only: a human auditor decides.
    """
    project = _require(repo.get_project(project_id), "project", project_id)
    inspections = repo.list_inspections(project_id)
    if not inspections:
        return {"project_id": project_id, "recommendation": "NEEDS_HUMAN_REVIEW",
                "reason": "No inspection received yet: progress cannot be verified.", "advisory_only": True}

    detector = WorksAnomalyDetector()
    scored = detector.score(pd.DataFrame(inspections))
    events = detector.detect(pd.DataFrame(inspections))
    latest = scored.iloc[-1]
    paid, progress = _paid_pct(project), float(latest["progress_pct"])
    lag = paid - progress
    latest_events = [e for e in events if e["inspection_id"] == latest["inspection_id"]]
    next_tranche = next((t for t in project["tranches"] if t["payment_status"] != "SETTLED"), None)

    if lag > ml_config.LAG_CRITICAL_PP:
        recommendation = "HOLD_NEXT_TRANCHE"
        reason = (f"{paid:.0f}% of the contract is paid but only {progress:.0f}% of the works is done "
                  f"(gap {lag:.0f} points > {ml_config.LAG_CRITICAL_PP:.0f}).")
    elif latest_events:
        recommendation = "NEEDS_HUMAN_REVIEW"
        reason = latest_events[0]["explanation"]
    else:
        recommendation = "NO_OBJECTION"
        reason = f"Paid {paid:.0f}% vs works {progress:.0f}%: consistent; no anomaly on the latest inspection."

    return {
        "project_id": project_id, "title": project["title"], "contractor_name": project["contractor_name"],
        "paid_pct": round(paid, 2), "latest_progress_pct": progress, "lag_pp": round(lag, 2),
        "recommendation": recommendation, "reason": reason,
        "next_tranche": next_tranche,
        "anomaly_events": events,             # AnomalyEvent-shaped, review_status OPEN
        "forecast": ProgressForecaster().forecast(inspections, project.get("target_end_date"), project_id),
        "advisory_only": True,
    }


@mcp.tool(annotations=READ_ONLY)
def forecast_project_completion(project_id: str) -> dict:
    """Forecast when a public work will be finished at its current pace, and whether it is late.

    Linear pace fitted on the last inspections (ml/forecast.py), compared with the project's
    target end date: ON_TRACK, AT_RISK, LATE, STALLED, COMPLETED or INSUFFICIENT_DATA. Advisory only.
    """
    project = _require(repo.get_project(project_id), "project", project_id)
    result = ProgressForecaster().forecast(repo.list_inspections(project_id), project.get("target_end_date"),
                                           project_id)
    return {"title": project["title"], **result}


@mcp.tool(annotations=READ_ONLY)
def check_budget_envelope(municipality_code: str, amount_tnd: str) -> dict:
    """Check whether a municipality's budget envelope can still afford an amount (in TND).

    remaining = total - reserved - allocated (same invariant as Person A's BudgetEnvelope).
    """
    env = _require(repo.get_budget_envelope(municipality_code), "municipality", municipality_code)
    try:
        amount = Decimal(str(amount_tnd))
    except Exception:
        raise ToolError(f"amount_tnd must be a number, got {amount_tnd!r}")
    if not amount.is_finite() or amount <= 0:
        raise ToolError("amount_tnd must be a number > 0")
    remaining = (Decimal(env["total_amount_tnd"]) - Decimal(env["reserved_amount_tnd"])
                 - Decimal(env["allocated_amount_tnd"]))
    return {"municipality_code": municipality_code.upper(), "fiscal_year": env["fiscal_year"],
            "requested_tnd": str(amount.quantize(Decimal("0.001"))), "remaining_amount_tnd": str(remaining),
            "can_afford": amount <= remaining,
            "remaining_after_tnd": str(remaining - amount) if amount <= remaining else "0.000"}


# =========================================================================== PROMPT
@mcp.prompt()
def auditor_briefing(tool_result_json: str, language: str = "fr") -> str:
    """Ask the LLM to brief a human auditor about a tool result (cluster, QF result or tranche check)."""
    lang = {"fr": "French", "ar": "Tunisian Darja (Arabic script)", "en": "English"}.get(language, "French")
    return (
        f"You are assisting a REGIONAL_AUDITOR of a Tunisian municipality. Write in {lang}.\n"
        "Summarize the following Baladiya-Trust result in at most 6 bullet points: what was computed, "
        "the key numbers (amounts in TND), any anomaly or rejected item and why, and what the auditor "
        "should check. Do not invent numbers that are not in the data. Do not include any personal data. "
        "End with: 'This is a recommendation; the decision belongs to the auditor.'\n\n"
        f"DATA:\n{tool_result_json}"
    )


if __name__ == "__main__":
    mcp.run()  # stdio transport: the LangGraph agent starts this process and talks to it
