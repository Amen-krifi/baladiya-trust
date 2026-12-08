"""REST entry points for Person B's agent: POST /agent-executions/run/ and /{id}/decide/.

The MCP tools run in a worker thread, so these tests use transaction=True (data really committed).
Run offline with SQLite:   $env:USE_SQLITE_FOR_TESTS="1"; python -m pytest tests/test_agent_api.py -q
"""
import os

import pytest
from django.conf import settings
from rest_framework.test import APIClient

if settings.DATABASES["default"]["ENGINE"].endswith("postgresql") and not os.getenv("POSTGRES_PASSWORD"):
    pytest.skip("No database configured: set USE_SQLITE_FOR_TESTS=1", allow_module_level=True)

from agent.demo_seed import seed_demo
from agent.persistence import get_agent_actor
from apps.accounts.models import User, UserRole
from apps.governance.models import ApprovalRecord, Municipality
from apps.integrations.models import AgentExecution, SettlementRecord

pytestmark = pytest.mark.django_db(transaction=True)
RUN = "/api/v1/agent-executions/run/"


def decide_url(execution_id):
    return f"/api/v1/agent-executions/{execution_id}/decide/"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    import mcp_server.baladiya_treasury_mcp as server
    monkeypatch.delenv("AGENT_CHECKPOINT_DB", raising=False)  # in-process checkpoints, fast and offline
    monkeypatch.setenv("LLM_PROVIDER", "none")                 # templates only: no network in tests
    monkeypatch.setattr(server, "repo", server.repo)          # put the demo data back after each test


@pytest.fixture
def world():
    return seed_demo()


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def other_auditor():
    muni, _ = Municipality.objects.get_or_create(
        code="MONASTIR", defaults={"name": "Monastir", "governorate": "Monastir"})
    user, _ = User.objects.get_or_create(username="auditor.monastir",
                                         defaults={"role": UserRole.REGIONAL_AUDITOR, "municipality": muni})
    return user


def test_auditor_runs_the_agent_and_it_waits_for_a_human(world):
    r = client_for(world["auditor"]).post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST",
                                                "target_id": str(world["healthy"].id)}, format="json")
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["status"] == "WAITING_HUMAN" and body["recommendation"]["verdict"] == "NO_OBJECTION"
    assert AgentExecution.objects.filter(id=body["agent_execution_id"], status="WAITING_HUMAN").exists()


def test_full_story_over_rest_approval_record_and_pending_settlement(world):
    auditor = client_for(world["auditor"])
    run = auditor.post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(world["healthy"].id)},
                       format="json").json()
    r = auditor.post(decide_url(run["agent_execution_id"]),
                     {"decision": "APPROVED", "reason": "Photos and GPS checked."}, format="json")
    assert r.status_code == 200, r.content
    done = r.json()
    assert done["outcome"] == "SETTLEMENT_REQUESTED"
    approval = ApprovalRecord.objects.get(id=done["approval_record_id"])
    assert approval.approver == world["auditor"]
    assert SettlementRecord.objects.get(approval_record=approval).status == "SETTLEMENT_PENDING"
    again = auditor.post(decide_url(run["agent_execution_id"]), {"decision": "APPROVED", "reason": "twice"},
                         format="json")
    assert again.status_code == 409                       # a run is decided once


def test_late_project_is_held_and_rejection_moves_no_money(world):
    auditor = client_for(world["auditor"])
    run = auditor.post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(world["late"].id)},
                       format="json").json()
    assert run["recommendation"]["verdict"] == "HOLD"
    r = auditor.post(decide_url(run["agent_execution_id"]),
                     {"decision": "REJECTED", "reason": "Works are behind the payments."}, format="json")
    assert r.status_code == 200 and r.json()["outcome"] in ("REJECTED_BY_HUMAN", "TRANCHE_HELD")
    assert not SettlementRecord.objects.exists()


def test_round_and_citizen_triggers(world):
    admin = client_for(world["admin"])
    rnd = admin.post(RUN, {"trigger_type": "FUNDING_ROUND_CLOSED", "target_id": str(world["round"].id)},
                     format="json")
    assert rnd.status_code == 201 and len(rnd.json()["qf_allocations_saved"]) == 3
    cit = admin.post(RUN, {"trigger_type": "CITIZEN_PROPOSAL", "municipality_code": "SBEITLA",
                           "citizen_text": "nheb dhaw fil chera3 9odem el ecole"}, format="json")
    assert cit.status_code == 201 and cit.json()["outcome"] == "PROPOSAL_REGISTERED"


def test_ai_service_and_citizens_cannot_run_or_decide(world):
    run = client_for(world["auditor"]).post(
        RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(world["healthy"].id)},
        format="json").json()
    agent = client_for(get_agent_actor())
    assert agent.post(decide_url(run["agent_execution_id"]), {"decision": "APPROVED", "reason": "self"},
                      format="json").status_code == 403
    assert agent.post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(world["healthy"].id)},
                      format="json").status_code == 403
    citizen, _ = User.objects.get_or_create(username="citizen.api", defaults={
        "role": UserRole.COOP_MEMBER, "municipality": world["muni"]})
    assert client_for(citizen).post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST",
                                          "target_id": str(world["healthy"].id)}, format="json").status_code == 403
    assert not ApprovalRecord.objects.exists()


def test_municipal_scoping(world):
    stranger = client_for(other_auditor())
    r = stranger.post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(world["healthy"].id)},
                      format="json")
    assert r.status_code == 403
    run = client_for(world["auditor"]).post(
        RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(world["healthy"].id)},
        format="json").json()
    assert stranger.post(decide_url(run["agent_execution_id"]), {"decision": "APPROVED", "reason": "x"},
                         format="json").status_code == 404


def test_input_validation(world):
    auditor = client_for(world["auditor"])
    assert auditor.post(RUN, {"trigger_type": "NOPE"}, format="json").status_code == 400
    assert auditor.post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST"}, format="json").status_code == 400
    assert auditor.post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": "unknown"},
                        format="json").status_code == 404
    run = auditor.post(RUN, {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(world["healthy"].id)},
                       format="json").json()
    assert auditor.post(decide_url(run["agent_execution_id"]), {"decision": "APPROVED", "reason": "   "},
                        format="json").status_code == 400
