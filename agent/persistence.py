"""Step H1 - save Person B's results in Person A's database, through Person A's services only.

Person B never writes Person A's tables directly (docs/shared-services.md). This module turns
what the agent / ML / QF code produces into Person A's typed inputs and calls his services:

    agent run (LangGraph state) -> start_agent_execution / record_agent_step / complete_agent_execution
    ML anomaly dicts            -> record_anomaly                       (one per event, idempotent)
    QF skill output             -> budgeting.services.record_qf_allocations

Every write is done as the AGENT_SERVICE account. That role can record results but can never
approve anything: approvals stay with REGIONAL_AUDITOR / NATIONAL_ADMIN (Person A enforces it).

Django must be set up before importing this module (DJANGO_SETTINGS_MODULE=config.settings).
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from apps.accounts.models import User, UserRole
from apps.budgeting.services import QFProposalAllocationInput, record_qf_allocations
from apps.governance.models import Municipality
from apps.integrations.contracts import (
    AgentStepInput,
    AnomalyResultInput,
    CompleteAgentExecutionInput,
    StartAgentExecutionInput,
)
from apps.integrations.models import AgentExecution
from apps.integrations import services as A

AGENT_USERNAME = os.getenv("AGENT_SERVICE_USERNAME", "baladiya-agent")
ID_NAMESPACE = uuid.UUID("6f1d3c2a-9b7e-4c55-8a41-2b0c7d9e5f10")  # fixed, so demo ids map the same way every time

TARGET_TYPES = {
    "FUNDING_ROUND_CLOSED": "FUNDING_ROUND",
    "TRANCHE_RELEASE_REQUEST": "WORK_PROJECT",
    "CITIZEN_PROPOSAL": "PROPOSAL",
}


# ------------------------------------------------------------------ helpers
def get_agent_actor() -> User:
    """The service account the agent acts as. Created once, without a usable password."""
    user, created = User.objects.get_or_create(
        username=AGENT_USERNAME, defaults={"role": UserRole.AGENT_SERVICE}
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    if user.role != UserRole.AGENT_SERVICE:
        raise PermissionError(f"User {AGENT_USERNAME!r} exists but is not AGENT_SERVICE.")
    return user


def as_uuid(value) -> uuid.UUID:
    """Real UUIDs stay as they are; demo ids such as 'ROUND-SBEITLA-2026-1' get a stable UUID."""
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return uuid.uuid5(ID_NAMESPACE, str(value))


def _json_safe(data) -> dict:
    """Decimals, datetimes and UUIDs become strings so the JSONField accepts them."""
    return json.loads(json.dumps(data or {}, default=str))


def _municipality_id(code: str | None):
    if not code:
        return None
    return Municipality.objects.filter(code=code).values_list("id", flat=True).first()


def _as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ agent runs
def persist_agent_run(state: dict, actor: User | None = None) -> dict:
    """Save (or update) one LangGraph run. Safe to call again after every pause / resume:
    the execution is found by thread_id and steps are idempotent per step_index."""
    actor = actor or get_agent_actor()
    thread_id = state["thread_id"]
    trigger = state.get("trigger_type", "UNKNOWN")

    existing = AgentExecution.objects.filter(thread_id=thread_id).order_by("started_at").first()
    if existing is None:
        execution = A.start_agent_execution(
            StartAgentExecutionInput(
                thread_id=thread_id,
                municipality_id=_municipality_id(state.get("municipality_code")),
                trigger_type=trigger,
                target_type=TARGET_TYPES.get(trigger, "UNKNOWN"),
                target_id=as_uuid(state.get("target_id")),
                requires_human_approval=trigger != "CITIZEN_PROPOSAL",
            ),
            actor,
        )
        execution_id = execution.agent_execution_id
    else:
        execution_id = existing.id

    for index, step in enumerate(state.get("trace", [])):
        A.record_agent_step(
            AgentStepInput(
                agent_execution_id=execution_id,
                step_index=index,
                node_name=step.get("node_name", "unknown")[:128],
                tool_or_skill_name=(step.get("tool_or_skill_name") or "")[:128],
                input_summary=_json_safe(step.get("input_summary")),
                output_summary=_json_safe(step.get("output_summary")),
                status=step.get("status", "SUCCEEDED"),
                error_message=step.get("error_message", "") or "",
            ),
            actor,
        )

    recommendation = _json_safe(state.get("recommendation"))
    if state.get("outcome"):
        recommendation["outcome"] = state["outcome"]
    done = A.complete_agent_execution(
        CompleteAgentExecutionInput(
            agent_execution_id=execution_id,
            status=state.get("status", "RUNNING"),
            recommendation=recommendation,
            error_message=state.get("error_message", "") or "",
        ),
        actor,
    )
    return done.model_dump(mode="json")


# ------------------------------------------------------------------ ML anomalies
def persist_anomalies(events: list[dict], actor: User | None = None) -> list[dict]:
    """Save ML / sybil anomaly dicts (from ml.works_detector / ml.vote_detector).
    Ids must be real database UUIDs here (Django data mode), not demo strings."""
    actor = actor or get_agent_actor()
    saved = []
    for ev in events:
        dto = A.record_anomaly(
            AnomalyResultInput(
                event_id=as_uuid(ev["event_id"]),
                project_id=ev.get("project_id"),
                milestone_id=ev.get("milestone_id"),
                inspection_id=ev.get("inspection_id"),
                funding_round_id=ev.get("funding_round_id"),
                detector_name=ev["detector_name"],
                detector_version=ev["detector_version"],
                anomaly_type=ev["anomaly_type"],
                score=Decimal(str(ev["score"])),
                severity=ev["severity"],
                features_summary=_json_safe(ev.get("features_summary")),
                explanation=ev["explanation"],
                detected_at=_as_datetime(ev.get("detected_at")),
            ),
            actor,
        )
        saved.append(dto.model_dump(mode="json"))
    return saved


# ------------------------------------------------------------------ quadratic funding
def persist_qf_allocations(funding_round_id, qf_output: dict, agent_execution_id=None,
                           actor: User | None = None) -> list[dict]:
    """Save the QF skill's allocations. Person A recomputes qf_score / raw match from the
    ELIGIBLE MONETARY_TND contributions in the database and refuses a mismatch, so the skill
    must have been fed exactly those contributions (see the Django repository)."""
    actor = actor or get_agent_actor()
    items = [
        QFProposalAllocationInput(
            proposal_id=as_uuid(a["proposal_id"]),
            qf_score=Decimal(str(a["qf_score"])),
            raw_matching_amount_tnd=Decimal(str(a["raw_matching_amount_tnd"])),
            allocated_matching_tnd=Decimal(str(a["allocated_matching_tnd"])),
        )
        for a in qf_output["allocations"]
    ]
    rows = record_qf_allocations(
        funding_round_id=as_uuid(funding_round_id),
        formula_version=qf_output["allocations"][0]["formula_version"] if qf_output["allocations"] else "qf_standard_v1",
        allocations=items,
        actor=actor,
        agent_execution_id=agent_execution_id,
    )
    return [
        {"proposal_id": str(r.proposal_id), "qf_score": str(r.qf_score),
         "allocated_matching_tnd": str(r.allocated_matching_tnd)}
        for r in rows
    ]
