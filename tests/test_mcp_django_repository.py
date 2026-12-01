"""Step H2 - the MCP server reading Person A's real database (BALADIYA_MCP_DATA=django).

Run offline with SQLite:   $env:USE_SQLITE_FOR_TESTS="1"; python -m pytest tests/test_mcp_django_repository.py -q
"""
import os
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.conf import settings

if settings.DATABASES["default"]["ENGINE"].endswith("postgresql") and not os.getenv("POSTGRES_PASSWORD"):
    pytest.skip("No database configured: set USE_SQLITE_FOR_TESTS=1", allow_module_level=True)

from django.utils import timezone

import mcp_server.baladiya_treasury_mcp as server
from agent.persistence import persist_qf_allocations
from apps.accounts.models import User, UserRole
from apps.budgeting.models import BudgetEnvelope, Contribution, FundingRound, Proposal
from apps.governance.models import Municipality
from apps.works.models import Inspection, Milestone, Tranche, WorkProject
from mcp_server.django_repository import DjangoTreasuryRepository


def build_world():
    """Sbeitla with one closed round and two work projects (one healthy, one paid too early)."""
    muni = Municipality.objects.create(code="SBEITLA", name="Sbeitla", governorate="Kasserine",
                                       center_latitude=Decimal("35.2333"), center_longitude=Decimal("9.1333"))
    env = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026,
                                        total_amount_tnd=Decimal("2000000.000"),
                                        allocated_amount_tnd=Decimal("900000.000"))
    now = timezone.now()
    rnd = FundingRound.objects.create(municipality=muni, budget_envelope=env, title="Budget participatif 2026",
                                      matching_pool_tnd=Decimal("40000.000"), budget_cap_tnd=Decimal("300000.000"),
                                      rules_config={"max_project_share": 0.5}, status="CLOSED",
                                      starts_at=now - timedelta(days=60), ends_at=now - timedelta(days=30))
    citizens = [User.objects.create(username=f"citizen{i}", role=UserRole.COOP_MEMBER, municipality=muni)
                for i in range(40)]
    light = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[0],
                                    title="الضو في الحومة", description="نحبّو يضوّيو الحومة، الشارع ظلام",
                                    category="LIGHTING")
    road = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[1],
                                   title="Route principale",
                                   description="Il y a des nids de poule partout sur la chaussée", category="ROADS")
    waste = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[2],
                                    title="الزبلة", description="الزبلة مكدسة قدام الديار، لازمنا حاويات",
                                    category="WASTE_COLLECTION")
    k = 0

    def contribute(proposal, who, amount, status="ELIGIBLE"):
        nonlocal k
        Contribution.objects.create(funding_round=rnd, proposal=proposal, participant=citizens[who],
                                    idempotency_key=f"k{k}", amount_tnd=Decimal(amount), eligibility_status=status)
        k += 1

    for i in range(30):
        contribute(light, i, 10)            # many small supporters
    for i in range(3):
        contribute(road, 30 + i, 200)       # a few big ones
    for i in range(10):
        contribute(waste, i, 20)
    contribute(light, 35, 50, status="PENDING")  # not verified: ignored by QF

    def project(title, contract, progress, settled_count, proposal):
        p = WorkProject.objects.create(municipality=muni, proposal=proposal, budget_envelope=env, title=title,
                                       scope_summary="works", contractor_name="Société Test",
                                       contract_value_tnd=Decimal(contract), worksite_latitude=Decimal("35.2333"),
                                       worksite_longitude=Decimal("9.1333"), worksite_radius_meters=300,
                                       status="ACTIVE")
        start = now - timedelta(days=7 * len(progress))
        milestones = []
        for i in range(4):
            m = Milestone.objects.create(project=p, sequence_number=i + 1, title=f"Milestone {i + 1}")
            milestones.append(m)
            settled = i < settled_count
            Tranche.objects.create(project=p, milestone=m, amount_tnd=Decimal(contract) / 4,
                                   settled_amount_tnd=Decimal(contract) / 4 if settled else Decimal("0"),
                                   approval_status="APPROVED" if settled else "NOT_REQUESTED",
                                   payment_status="SETTLED" if settled else "UNPAID",
                                   approved_at=start if settled else None)
        for w, pr in enumerate(progress):
            Inspection.objects.create(event_id=uuid.uuid4(), municipality=muni, project=p,
                                      milestone=milestones[min(pr // 25, 3)],
                                      captured_at=start + timedelta(days=7 * w, hours=1),
                                      latitude=Decimal("35.2334"), longitude=Decimal("9.1334"),
                                      gps_accuracy_m=6.0, distance_to_worksite_m=40.0, within_worksite_radius=True,
                                      progress_percentage=pr, evidence_ref=f"s3://evidence/{p.id}/{w}.jpg",
                                      evidence_hash="ab" * 32)
        return p

    healthy = project("Éclairage LED", "49500", [0, 8, 17, 26, 33, 41, 50, 56], 2, light)
    late = project("Réfection route", "120000", [0, 10, 20, 30, 40, 46, 48, 48], 3, road)
    return {"muni": muni, "round": rnd, "light": light, "road": road, "waste": waste,
            "healthy": healthy, "late": late}


@pytest.fixture
def world(db):
    return build_world()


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
    world = await sync_to_async(build_world)()
    monkeypatch.setattr(server, "repo", DjangoTreasuryRepository())
    async with McpGateway.open("memory") as gw:
        result = await gw.call_tool("check_tranche_against_progress", {"project_id": str(world["late"].id)})
    assert result["recommendation"] == "HOLD_NEXT_TRANCHE"
