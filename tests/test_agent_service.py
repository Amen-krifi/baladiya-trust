"""Step H3 - the whole agent on Person A's database: run -> save -> human decision -> settlement.

The MCP tools run in a worker thread, so these tests use transaction=True (data really committed).
Run offline with SQLite:   $env:USE_SQLITE_FOR_TESTS="1"; python -m pytest tests/test_agent_service.py -q
"""
import os

import pytest
from django.conf import settings

if settings.DATABASES["default"]["ENGINE"].endswith("postgresql") and not os.getenv("POSTGRES_PASSWORD"):
    pytest.skip("No database configured: set USE_SQLITE_FOR_TESTS=1", allow_module_level=True)

from agent.demo_seed import seed_demo
from agent.persistence import get_agent_actor
from agent.service import decide, run_agent
from apps.budgeting.models import FundingRound, QFAllocationResult
from apps.governance.models import ApprovalRecord
from apps.integrations.models import AgentExecution, AgentExecutionStep, SettlementRecord
from apps.works.models import AnomalyEvent, Tranche

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    import mcp_server.baladiya_treasury_mcp as server
    monkeypatch.delenv("AGENT_CHECKPOINT_DB", raising=False)  # in-process checkpoints, fast and offline
    monkeypatch.setattr(server, "repo", server.repo)          # put the demo data back after each test


@pytest.fixture
def world():
    return seed_demo()


def test_seed_is_idempotent(world):
    again = seed_demo()
    assert again["round"].id == world["round"].id and again["healthy"].id == world["healthy"].id


def test_healthy_tranche_run_waits_for_a_human_and_is_saved(world):
    out = run_agent("TRANCHE_RELEASE_REQUEST", str(world["healthy"].id), llm=None)
    assert out["status"] == "WAITING_HUMAN" and out["recommendation"]["verdict"] == "NO_OBJECTION"
    ex = AgentExecution.objects.get(id=out["agent_execution_id"])
    assert ex.status == "WAITING_HUMAN" and ex.municipality_id == world["muni"].id
    assert AgentExecutionStep.objects.filter(execution=ex).count() >= 3


def test_late_project_is_held_and_anomaly_saved_once(world):
    out = run_agent("TRANCHE_RELEASE_REQUEST", str(world["late"].id), llm=None)
    assert out["recommendation"]["verdict"] == "HOLD"
    assert out["anomalies_saved"] and AnomalyEvent.objects.filter(project=world["late"]).exists()
    count = AnomalyEvent.objects.count()
    run_agent("TRANCHE_RELEASE_REQUEST", str(world["late"].id), llm=None)  # same inspection again
    assert AnomalyEvent.objects.count() == count                            # no duplicate


def test_ai_cannot_approve(world):
    out = run_agent("TRANCHE_RELEASE_REQUEST", str(world["healthy"].id), llm=None)
    with pytest.raises(PermissionError):
        decide(out["thread_id"], get_agent_actor(), "APPROVED", "self approval", llm=None)
    assert not ApprovalRecord.objects.exists()


def test_reason_is_required(world):
    out = run_agent("TRANCHE_RELEASE_REQUEST", str(world["healthy"].id), llm=None)
    with pytest.raises(ValueError):
        decide(out["thread_id"], world["auditor"], "APPROVED", "  ", llm=None)


def test_auditor_approval_creates_approval_record_and_settlement(world):
    run = run_agent("TRANCHE_RELEASE_REQUEST", str(world["healthy"].id), llm=None)
    done = decide(run["thread_id"], world["auditor"], "APPROVED", "Photos and GPS checked.", llm=None)
    assert done["outcome"] == "SETTLEMENT_REQUESTED" and done["status"] == "COMPLETED"
    approval = ApprovalRecord.objects.get(id=done["approval_record_id"])
    assert approval.approver == world["auditor"] and approval.target_type == "TRANCHE"
    assert approval.agent_execution_id == AgentExecution.objects.get(thread_id=run["thread_id"]).id
    settlement = SettlementRecord.objects.get(id=done["settlement"]["settlement_id"])
    assert settlement.status == "SETTLEMENT_PENDING" and settlement.approval_record_id == approval.id
    tranche = Tranche.objects.get(id=settlement.tranche_id)
    assert tranche.approval_status == "APPROVED" and tranche.payment_status == "SETTLEMENT_PENDING"
    assert AgentExecution.objects.get(thread_id=run["thread_id"]).status == "COMPLETED"


def test_rejection_moves_no_money(world):
    run = run_agent("TRANCHE_RELEASE_REQUEST", str(world["healthy"].id), llm=None)
    done = decide(run["thread_id"], world["auditor"], "REJECTED", "Evidence photo is blurry.", llm=None)
    assert done["outcome"] == "REJECTED_BY_HUMAN" and not SettlementRecord.objects.exists()


def test_cannot_decide_twice(world):
    run = run_agent("TRANCHE_RELEASE_REQUEST", str(world["healthy"].id), llm=None)
    decide(run["thread_id"], world["auditor"], "APPROVED", "ok", llm=None)
    with pytest.raises(ValueError):
        decide(run["thread_id"], world["auditor"], "APPROVED", "again", llm=None)


def test_round_run_saves_qf_and_waits(world):
    out = run_agent("FUNDING_ROUND_CLOSED", str(world["round"].id), llm=None)
    assert out["status"] == "WAITING_HUMAN" and len(out["qf_allocations_saved"]) == 3
    assert FundingRound.objects.get(id=world["round"].id).status == "CALCULATED"
    assert QFAllocationResult.objects.filter(agent_execution_id=out["agent_execution_id"]).count() == 3


def test_citizen_proposal_completes_without_human(world):
    out = run_agent("CITIZEN_PROPOSAL", None, "SBEITLA", "نحبو ضو في الشارع قدام المدرسة", llm=None)
    assert out["status"] == "COMPLETED" and out["outcome"] == "PROPOSAL_REGISTERED"
    assert AgentExecution.objects.get(thread_id=out["thread_id"]).approval_state == "NOT_REQUIRED"
