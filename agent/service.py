"""Step H3 - the agent working on Person A's real database: the entry points for the API and the demo.

    run_agent(trigger_type, ...)            start a run, save it, return what the dashboard needs
    decide(thread_id, actor, decision, ...)  a HUMAN approves / rejects; the agent resumes

Rules kept from the design:
  * the agent acts as AGENT_SERVICE and never approves: `decide` refuses any actor that is not a
    REGIONAL_AUDITOR / NATIONAL_ADMIN, and for a tranche the approval itself is Person A's
    `record_human_approval` (ApprovalRecord in the database), not something the agent writes;
  * money only moves through Person A's `request_settlement`, which checks that ApprovalRecord;
  * everything the agent does is saved with Person A's services (agent/persistence.py).

These are plain synchronous functions, so a normal Django (DRF) view can call them.
A paused run is resumed from its LangGraph checkpoint: set AGENT_CHECKPOINT_DB (PostgreSQL) to
resume in another process; without it the checkpoint lives in this process only.

Command line (uses the database configured by config.settings, e.g. USE_SQLITE_FOR_TESTS=1):
    python -m agent.service demo                 seed Sbeitla + full story in one process
    python -m agent.service seed
    python -m agent.service tranche <project_uuid>
    python -m agent.service round <round_uuid>
    python -m agent.service citizen SBEITLA "nheb dhaw fil chera3"
    python -m agent.service approve <thread_id> --user auditor.sbeitla --reason "..."
"""
from __future__ import annotations

import argparse
import json
import os
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402
from django.apps import apps as _apps  # noqa: E402

if not _apps.ready:
    django.setup()

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

import mcp_server.baladiya_treasury_mcp as mcp_server_module  # noqa: E402
from agent.langgraph_agent import open_checkpointer, resume_run, run_async, start_run  # noqa: E402
from agent.llm import get_llm  # noqa: E402
from agent.persistence import (as_uuid, get_agent_actor, persist_agent_run, persist_anomalies,  # noqa: E402
                               persist_qf_allocations)
from agent.state import (APPROVER_ROLES, CITIZEN_PROPOSAL, FUNDING_ROUND_CLOSED,  # noqa: E402
                         TRANCHE_RELEASE_REQUEST)
from apps.accounts.models import User  # noqa: E402
from apps.api.services import record_human_approval  # noqa: E402
from apps.integrations.contracts import SettlementRequestInput  # noqa: E402
from apps.integrations.models import AgentExecution  # noqa: E402
from apps.integrations.services import request_settlement  # noqa: E402
from mcp_server.django_repository import DjangoTreasuryRepository  # noqa: E402
from ml.works_detector import WorksAnomalyDetector  # noqa: E402

_MEMORY_SAVER = InMemorySaver()  # used when AGENT_CHECKPOINT_DB is not set (same process only)
_AUTO = object()


def _use_django_data() -> DjangoTreasuryRepository:
    """This module always works on the real database: point the MCP tools at Person A's data."""
    if not isinstance(mcp_server_module.repo, DjangoTreasuryRepository):
        mcp_server_module.repo = DjangoTreasuryRepository()
    return mcp_server_module.repo


@asynccontextmanager
async def _checkpointer():
    if os.getenv("AGENT_CHECKPOINT_DB"):
        async with open_checkpointer() as saver:
            yield saver
    else:
        yield _MEMORY_SAVER


def _llm(llm):
    return get_llm() if llm is _AUTO else llm


def _public(state: dict, execution: dict, **extra) -> dict:
    """What the API / dashboard needs, without the internal LangGraph details."""
    return {
        "thread_id": state.get("thread_id"),
        "agent_execution_id": execution.get("agent_execution_id"),
        "status": state.get("status"),
        "approval_state": state.get("approval_state"),
        "outcome": state.get("outcome"),
        "waiting_for_human": state.get("interrupt"),
        "recommendation": state.get("recommendation"),
        "final_message": state.get("final_message"),
        "plan_source": state.get("plan_source"),
        **extra,
    }


# ------------------------------------------------------------------ side results saved with Person A's services
def _save_qf(state: dict, execution_id) -> list[dict]:
    """The QF numbers behind the recommendation (round CLOSED -> CALCULATED). Computing, not approving."""
    out = mcp_server_module.calculate_quadratic_funding(state["target_id"])
    return persist_qf_allocations(state["target_id"], out, agent_execution_id=execution_id)


def _save_works_anomalies(project_id: str) -> list[dict]:
    """Anomalies on the latest inspection. event_id is derived from the inspection, so a re-run
    of the agent does not create duplicates (Person A's record_anomaly is idempotent)."""
    inspections = _use_django_data().list_inspections(project_id)
    if not inspections:
        return []
    import pandas as pd
    latest = inspections[-1]["inspection_id"]
    events = [e for e in WorksAnomalyDetector().detect(pd.DataFrame(inspections)) if e["inspection_id"] == latest]
    for e in events:
        e["event_id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, f"baladiya/works/{e['inspection_id']}/{e['anomaly_type']}"))
    return persist_anomalies(events)


# ------------------------------------------------------------------ public API
def target_municipality_code(trigger_type: str, target_id: str | None) -> str:
    """Municipality of the round / project the agent would work on (used for API scoping)."""
    repo = _use_django_data()
    found = None
    if target_id:
        found = (repo.get_funding_round(str(target_id)) if trigger_type == FUNDING_ROUND_CLOSED
                 else repo.get_project(str(target_id)))
    if found is None:
        raise ValueError(f"{trigger_type}: unknown target {target_id!r}")
    return found["municipality_code"]


def run_agent(trigger_type: str, target_id: str | None = None, municipality_code: str | None = None,
              citizen_text: str | None = None, thread_id: str | None = None, llm=_AUTO) -> dict:
    """Start the agent on real data. Returns WAITING_HUMAN (round / tranche) or COMPLETED (citizen)."""
    _use_django_data()
    if trigger_type not in (FUNDING_ROUND_CLOSED, TRANCHE_RELEASE_REQUEST, CITIZEN_PROPOSAL):
        raise ValueError(f"unknown trigger_type {trigger_type!r}")
    if trigger_type != CITIZEN_PROPOSAL and not municipality_code:
        municipality_code = target_municipality_code(trigger_type, target_id)
    request = {"trigger_type": trigger_type, "target_id": str(target_id) if target_id else None,
               "municipality_code": municipality_code, "thread_id": thread_id or f"agent-{uuid.uuid4()}"}
    if trigger_type == CITIZEN_PROPOSAL:
        request["citizen_text"] = citizen_text or ""

    async def go():
        async with _checkpointer() as saver:
            return await start_run(request, saver, _llm(llm))

    state = run_async(go())
    execution = persist_agent_run(state)
    extra = {}
    if trigger_type == FUNDING_ROUND_CLOSED and state.get("recommendation"):
        extra["qf_allocations_saved"] = _save_qf(state, execution["agent_execution_id"])
    if trigger_type == TRANCHE_RELEASE_REQUEST:
        extra["anomalies_saved"] = _save_works_anomalies(state["target_id"])
    return _public(state, execution, **extra)


def decide(thread_id: str, actor: User, decision: str, reason: str,
           approved_amount_tnd: Decimal | str | None = None, llm=_AUTO) -> dict:
    """A human approver answers the agent's question, then the agent resumes.

    Tranche run + APPROVED + verdict NO_OBJECTION: Person A's record_human_approval creates the
    ApprovalRecord (and marks the tranche APPROVED); the agent then asks Person A's
    request_settlement for a SETTLEMENT_PENDING record using that ApprovalRecord.
    """
    decision = str(decision).upper()
    if actor is None or actor.role not in APPROVER_ROLES:
        raise PermissionError("Only a REGIONAL_AUDITOR or NATIONAL_ADMIN can decide; the AI never approves.")
    if decision not in ("APPROVED", "REJECTED"):
        raise ValueError("decision must be APPROVED or REJECTED")
    execution = AgentExecution.objects.filter(thread_id=thread_id).order_by("started_at").first()
    if execution is None:
        raise ValueError(f"unknown agent thread {thread_id!r}")
    if execution.status != "WAITING_HUMAN":
        raise ValueError(f"agent thread {thread_id!r} is not waiting for a human (status {execution.status})")
    rec = execution.recommendation or {}
    if not str(reason or "").strip():
        raise ValueError("a reason is required")
    if rec.get("required_role") == "NATIONAL_ADMIN" and actor.role != "NATIONAL_ADMIN":
        raise PermissionError("Amount above the national threshold: only a NATIONAL_ADMIN can decide.")
    _use_django_data()

    approval = None
    if (execution.trigger_type == TRANCHE_RELEASE_REQUEST and rec.get("verdict") == "NO_OBJECTION"
            and rec.get("tranche_id")):
        approval = record_human_approval(  # Person A's human gate: ApprovalRecord + tranche APPROVED/REJECTED
            actor=actor, target_type="TRANCHE", target_id=as_uuid(rec["tranche_id"]), decision=decision,
            reason=reason, agent_execution_id=execution.id,
            approved_amount_tnd=Decimal(str(approved_amount_tnd or rec.get("amount_tnd") or 0)) if
            decision == "APPROVED" else None)

    answer = {"decision": decision, "approver_role": actor.role, "approver_id": str(actor.id), "reason": reason,
              "approval_record_id": str(approval.id) if approval else None}

    async def go():
        async with _checkpointer() as saver:
            return await resume_run(thread_id, answer, saver, _llm(llm))

    state = run_async(go())
    extra = {"approval_record_id": answer["approval_record_id"]}
    draft = state.get("settlement_request")
    if draft and approval is not None and state.get("outcome") == "SETTLEMENT_REQUESTED":
        settlement = request_settlement(SettlementRequestInput(
            tranche_id=as_uuid(draft["tranche_id"]), approval_record_id=approval.id,
            idempotency_key=draft["idempotency_key"][:128]), get_agent_actor())
        extra["settlement"] = settlement.model_dump(mode="json")
    saved = persist_agent_run(state)
    return _public(state, saved, **extra)


# ------------------------------------------------------------------ command line (defense demo)
BRIEF_KEYS = ("thread_id", "status", "outcome", "approval_record_id", "final_message", "refused")


def _show(title: str, data: dict) -> None:
    """Short, readable output for the demo (the full result is saved in the database)."""
    rec = data.get("recommendation") or {}
    brief = {k: data[k] for k in BRIEF_KEYS if data.get(k)}
    for k in ("verdict", "amount_tnd", "reason", "required_role"):
        if rec.get(k):
            brief[k] = rec[k]
    if data.get("waiting_for_human"):
        brief["question_for_human"] = data["waiting_for_human"]["question"]
    if data.get("anomalies_saved"):
        brief["anomalies_saved"] = [f"{a['anomaly_type']} ({a['severity']})" for a in data["anomalies_saved"]]
    if data.get("qf_allocations_saved"):
        brief["qf_allocations_saved"] = data["qf_allocations_saved"]
    if data.get("settlement"):
        brief["settlement"] = {k: data["settlement"][k] for k in ("settlement_id", "approved_amount_tnd", "status")}
    for k, v in data.items():  # seed output and anything else small
        if k not in brief and k not in ("recommendation", "waiting_for_human", "agent_execution_id", "plan_source",
                                        "approval_state", "anomalies_saved", "qf_allocations_saved", "settlement"):
            if v is not None:
                brief[k] = v
    print(f"\n=== {title}")
    print(json.dumps(brief, ensure_ascii=False, indent=2, default=str))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Baladiya-Trust agent on Person A's database")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed")
    sub.add_parser("demo")
    sub.add_parser("round").add_argument("round_id")
    sub.add_parser("tranche").add_argument("project_id")
    p = sub.add_parser("citizen"); p.add_argument("municipality_code"); p.add_argument("text")
    for name in ("approve", "reject"):
        p = sub.add_parser(name); p.add_argument("thread_id")
        p.add_argument("--user", default="auditor.sbeitla"); p.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    from agent.demo_seed import seed_demo
    if args.command == "seed":
        w = seed_demo()
        _show("seeded", {"round_id": w["round"].id, "healthy_project_id": w["healthy"].id,
                         "late_project_id": w["late"].id, "approvers": ["auditor.sbeitla", "admin.national"]})
    elif args.command == "demo":
        w = seed_demo()
        late = run_agent(TRANCHE_RELEASE_REQUEST, str(w["late"].id))
        _show("1. tranche request on the LATE project (75% paid / 48% built)", late)
        run = run_agent(TRANCHE_RELEASE_REQUEST, str(w["healthy"].id))
        _show("2. tranche request on the HEALTHY project: the agent stops and waits", run)
        try:
            decide(run["thread_id"], get_agent_actor(), "APPROVED", "self-approval attempt")
        except PermissionError as exc:
            _show("3. the AI tries to approve its own recommendation", {"refused": str(exc)})
        done = decide(run["thread_id"], w["auditor"], "APPROVED", "Inspection photos and GPS checked on site.")
        _show("4. the regional auditor approves -> ApprovalRecord -> SETTLEMENT_PENDING", done)
    elif args.command in ("round", "tranche"):
        trigger = FUNDING_ROUND_CLOSED if args.command == "round" else TRANCHE_RELEASE_REQUEST
        _show(args.command, run_agent(trigger, getattr(args, "round_id", None) or args.project_id))
    elif args.command == "citizen":
        _show("citizen", run_agent(CITIZEN_PROPOSAL, None, args.municipality_code, args.text))
    else:
        actor = User.objects.get(username=args.user)
        _show(args.command, decide(args.thread_id, actor, "APPROVED" if args.command == "approve" else "REJECTED",
                                   args.reason))
    if not os.getenv("AGENT_CHECKPOINT_DB") and args.command in ("round", "tranche"):
        print("\n(AGENT_CHECKPOINT_DB not set: to approve from another command, set it; or use `demo`.)")


if __name__ == "__main__":
    main()
