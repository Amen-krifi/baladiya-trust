"""Step H2 - the MCP server reading Person A's real database (BALADIYA_MCP_DATA=django).

Run offline with SQLite:   $env:USE_SQLITE_FOR_TESTS="1"; python -m pytest tests/test_mcp_django_repository.py -q
"""
import os
import uuid
from decimal import Decimal

import pytest
from django.conf import settings

if settings.DATABASES["default"]["ENGINE"].endswith("postgresql") and not os.getenv("POSTGRES_PASSWORD"):
    pytest.skip("No database configured: set USE_SQLITE_FOR_TESTS=1", allow_module_level=True)

import mcp_server.baladiya_treasury_mcp as server
from agent.persistence import persist_qf_allocations
from mcp_server.django_repository import DjangoTreasuryRepository
from agent.demo_seed import seed_demo


@pytest.fixture
def world(db):
    return seed_demo()


@pytest.fixture
def django_server(world, monkeypatch):
    monkeypatch.setattr(server, "repo", DjangoTreasuryRepository())
    return world


# ------------------------------------------------------------------ repository
def test_get_repository_switches_to_django(monkeypatch):
    from mcp_server.treasury_data import get_repository
    monkeypatch.setenv("BALADIYA_MCP_DATA", "django")
    assert isinstance(get_repository(), DjangoTreasuryRepository)


def test_catalog_lists_real_rows(world):
    cat = DjangoTreasuryRepository().list_catalog()
    assert cat["data_source"] == "django"
    assert [m["code"] for m in cat["municipalities"]] == ["SBEITLA"]
    assert cat["funding_rounds"][0]["id"] == str(world["round"].id)
    assert len(cat["projects"]) == 2


def test_round_envelope_and_money_as_strings(world):
    repo = DjangoTreasuryRepository()
    rnd = repo.get_funding_round(str(world["round"].id))
    assert rnd["matching_pool_tnd"] == "40000.000" and rnd["municipality_code"] == "SBEITLA"
    assert repo.get_budget_envelope("sbeitla")["total_amount_tnd"] == "2000000.000"
    assert repo.get_funding_round("not-a-uuid") is None and repo.get_project(str(uuid.uuid4())) is None


def test_inspections_carry_paid_pct_at_that_time(world):
    rows = DjangoTreasuryRepository().list_inspections(str(world["late"].id))
    assert len(rows) == 8 and rows[0]["progress_pct"] == 0.0
    assert rows[-1]["paid_pct"] == pytest.approx(75.0)


# ------------------------------------------------------------------ MCP tools on real data
def test_qf_tool_on_real_round_is_accepted_by_person_a(django_server):
    out = server.calculate_quadratic_funding(str(django_server["round"].id))
    by_id = {a["proposal_id"]: a for a in out["allocations"]}
    assert Decimal(by_id[str(django_server["light"].id)]["allocated_matching_tnd"]) > \
        Decimal(by_id[str(django_server["road"].id)]["allocated_matching_tnd"])
    assert any(r["reason"] for r in out["rejected"])           # the PENDING contribution
    rows = persist_qf_allocations(django_server["round"].id, out)  # Person A's cross-check passes
    assert len(rows) == 3


def test_tranche_check_holds_the_late_project(django_server):
    late = server.check_tranche_against_progress(str(django_server["late"].id))
    ok = server.check_tranche_against_progress(str(django_server["healthy"].id))
    assert late["recommendation"] == "HOLD_NEXT_TRANCHE"
    assert ok["recommendation"] == "NO_OBJECTION"


def test_cluster_tool_reads_darja_proposals(django_server):
    out = server.cluster_round_proposals(str(django_server["round"].id))
    by_id = {p["proposal_id"]: p for p in out["proposals"]}
    assert out["n_proposals"] == 3
    assert by_id[str(django_server["light"].id)]["language"] == "DARJA"
    assert by_id[str(django_server["light"].id)]["category"] == "LIGHTING"
    assert by_id[str(django_server["road"].id)]["category"] == "ROADS"
    assert by_id[str(django_server["waste"].id)]["category"] == "WASTE_COLLECTION"


def test_budget_envelope_check_on_real_envelope(django_server):
    out = server.check_budget_envelope("SBEITLA", "50000")
    assert out["remaining_amount_tnd"] == "1100000.000"  # 2,000,000 - 900,000 allocated
    assert out["can_afford"] is True and out["remaining_after_tnd"] == "1050000.000"


# ------------------------------------------------------------------ through a real MCP client
@pytest.mark.django_db(transaction=True)  # MCP runs tools in a worker thread: data must be committed
@pytest.mark.anyio
async def test_agent_gateway_reads_django_data(monkeypatch):
    from asgiref.sync import sync_to_async
    from agent.mcp_gateway import McpGateway
    world = await sync_to_async(seed_demo)()
    monkeypatch.setattr(server, "repo", DjangoTreasuryRepository())
    async with McpGateway.open("memory") as gw:
        result = await gw.call_tool("check_tranche_against_progress", {"project_id": str(world["late"].id)})
    assert result["recommendation"] == "HOLD_NEXT_TRANCHE"
