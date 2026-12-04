"""Step H1 - Person B's results saved through Person A's services (needs the Django test DB).

Run offline with SQLite:   $env:USE_SQLITE_FOR_TESTS="1"; python -m pytest tests/test_persistence.py -q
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
from rest_framework import exceptions

from agent.persistence import (as_uuid, get_agent_actor, persist_agent_run, persist_anomalies,
                               persist_qf_allocations)
from agent.skills.quadratic_funding_math import QuadraticFundingMathSkill
from apps.accounts.models import User, UserRole
from apps.budgeting.models import BudgetEnvelope, Contribution, FundingRound, Proposal
from apps.governance.models import Municipality
from apps.integrations.models import AgentExecution
from apps.works.models import AnomalyEvent

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    muni = Municipality.objects.create(code="SBEITLA", name="Sbeitla", governorate="Kasserine",
                                       center_latitude=Decimal("35.2333"), center_longitude=Decimal("9.1333"))
    env = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026, total_amount_tnd=Decimal("500000.000"))
    now = timezone.now()
    rnd = FundingRound.objects.create(municipality=muni, budget_envelope=env, title="Sbeitla 2026",
                                      matching_pool_tnd=Decimal("40000.000"), budget_cap_tnd=Decimal("100000.000"),
                                      status="CLOSED", starts_at=now - timedelta(days=30), ends_at=now - timedelta(days=1))
    citizens = [User.objects.create(username=f"c{i}", role=UserRole.COOP_MEMBER, municipality=muni) for i in range(6)]
    light = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[0],
                                    title="Dhaw fil chera3", description="nheb dhaw fil chera3 9odem el ecole",
                                    category="LIGHTING")
    road = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=citizens[1],
                                   title="Route kassra", description="el kayess mkasser barcha", category="ROADS")
    amounts = {light: [10, 10, 10, 10, 10], road: [200]}  # many small vs one big
    for proposal, values in amounts.items():
        for i, amount in enumerate(values):
            Contribution.objects.create(funding_round=rnd, proposal=proposal, participant=citizens[i],
                                        idempotency_key=f"{proposal.id}-{i}", amount_tnd=Decimal(amount),
                                        eligibility_status="ELIGIBLE")
    return {"muni": muni, "round": rnd, "light": light, "road": road}


def _skill_input(rnd):
    return [{"participant_id": str(c.participant_id), "proposal_id": str(c.proposal_id),
             "amount_tnd": float(c.amount_tnd), "eligibility_status": c.eligibility_status,
             "contribution_type": c.contribution_type, "support_weight": float(c.support_weight)}
            for c in Contribution.objects.filter(funding_round=rnd)]


def _state(world, status="WAITING_HUMAN"):
    return {"thread_id": "round-test-1", "trigger_type": "FUNDING_ROUND_CLOSED",
            "target_id": str(world["round"].id), "municipality_code": "SBEITLA", "status": status,
            "recommendation": {"summary": "fund lighting first", "total": Decimal("40000.000")},
            "trace": [
                {"node_name": "planner", "tool_or_skill_name": "", "input_summary": {},
                 "output_summary": {"plan": ["calculate_quadratic_funding"]}, "status": "SUCCEEDED"},
                {"node_name": "act", "tool_or_skill_name": "calculate_quadratic_funding",
                 "input_summary": {"round_id": "x", "token": "should-be-hidden"},
                 "output_summary": {"ok": True}, "status": "SUCCEEDED"},
            ]}


# ------------------------------------------------------------------ actor
def test_agent_actor_is_agent_service_without_password():
    actor = get_agent_actor()
    assert actor.role == UserRole.AGENT_SERVICE and not actor.has_usable_password()
    assert get_agent_actor().id == actor.id  # created only once


def test_as_uuid_keeps_real_ids_and_maps_demo_ids_stably():
    real = uuid.uuid4()
    assert as_uuid(str(real)) == real
    assert as_uuid("ROUND-SBEITLA-2026-1") == as_uuid("ROUND-SBEITLA-2026-1")


# ------------------------------------------------------------------ agent runs
def test_agent_run_saved_with_steps(world):
    out = persist_agent_run(_state(world))
    ex = AgentExecution.objects.get(id=out["agent_execution_id"])
    assert ex.status == "WAITING_HUMAN" and ex.approval_state == "PENDING_HUMAN"
    assert ex.municipality_id == world["muni"].id and ex.target_type == "FUNDING_ROUND"
    assert ex.recommendation["total"] == "40000.000"


def test_agent_run_resume_updates_same_execution(world):
    first = persist_agent_run(_state(world))
    state = _state(world, status="COMPLETED")
    state["outcome"] = "ALLOCATIONS_APPROVED"
    state["trace"].append({"node_name": "finalize", "tool_or_skill_name": "", "input_summary": {},
                           "output_summary": {}, "status": "SUCCEEDED"})
    second = persist_agent_run(state)
    assert first["agent_execution_id"] == second["agent_execution_id"]
    assert AgentExecution.objects.filter(thread_id="round-test-1").count() == 1
    ex = AgentExecution.objects.get(id=second["agent_execution_id"])
    assert ex.status == "COMPLETED" and ex.recommendation["outcome"] == "ALLOCATIONS_APPROVED"
    from apps.integrations.models import AgentExecutionStep
    assert AgentExecutionStep.objects.filter(execution=ex).count() == 3


def test_secret_keys_are_redacted_in_steps(world):
    out = persist_agent_run(_state(world))
    from apps.integrations.models import AgentExecutionStep
    step = AgentExecutionStep.objects.get(execution_id=out["agent_execution_id"], step_index=1)
    assert step.input_summary["token"] == "[REDACTED]"


# ------------------------------------------------------------------ anomalies
def _sybil(world, **extra):
    ev = {"event_id": str(uuid.uuid4()), "project_id": None, "funding_round_id": world["round"].id,
          "inspection_id": None, "milestone_id": None, "detector_name": "sybil_vote_detector",
          "detector_version": "v1", "anomaly_type": "SYBIL_BURST", "severity": "HIGH", "score": 0.731,
          "features_summary": {"burst_size": 12}, "explanation": "12 new accounts voted in 3 minutes",
          "detected_at": timezone.now().isoformat(), "review_status": "OPEN"}
    ev.update(extra)
    return ev


def test_round_level_sybil_anomaly_saved(world):
    saved = persist_anomalies([_sybil(world)])
    a = AnomalyEvent.objects.get(id=saved[0]["anomaly_id"])
    assert a.project_id is None and a.funding_round_id == world["round"].id
    assert a.municipality_id == world["muni"].id and a.review_status == "OPEN"


def test_anomaly_is_idempotent(world):
    ev = _sybil(world)
    persist_anomalies([ev])
    again = persist_anomalies([ev])
    assert again[0]["created"] is False and AnomalyEvent.objects.count() == 1


def test_agent_cannot_close_its_own_anomaly(world):
    saved = persist_anomalies([_sybil(world, review_status="FALSE_POSITIVE")])
    assert saved[0]["review_status"] == "OPEN"  # Person A forces OPEN for AGENT_SERVICE


# ------------------------------------------------------------------ quadratic funding
def test_qf_skill_output_accepted_by_person_a_cross_check(world):
    out = QuadraticFundingMathSkill().execute(_skill_input(world["round"]), 40000)
    rows = persist_qf_allocations(world["round"].id, out)
    by_id = {r["proposal_id"]: r for r in rows}
    light, road = by_id[str(world["light"].id)], by_id[str(world["road"].id)]
    assert Decimal(light["allocated_matching_tnd"]) > Decimal(road["allocated_matching_tnd"])
    world["round"].refresh_from_db()
    assert world["round"].status == "CALCULATED"


def test_qf_wrong_score_is_refused_by_person_a(world):
    out = QuadraticFundingMathSkill().execute(_skill_input(world["round"]), 40000)
    out["allocations"][0]["qf_score"] = "999999.000000"
    with pytest.raises(exceptions.ValidationError):
        persist_qf_allocations(world["round"].id, out)


def test_qf_linked_to_agent_execution(world):
    run = persist_agent_run(_state(world))
    out = QuadraticFundingMathSkill().execute(_skill_input(world["round"]), 40000)
    persist_qf_allocations(world["round"].id, out, agent_execution_id=run["agent_execution_id"])
    from apps.budgeting.models import QFAllocationResult
    assert QFAllocationResult.objects.filter(agent_execution_id=run["agent_execution_id"]).count() == 2
