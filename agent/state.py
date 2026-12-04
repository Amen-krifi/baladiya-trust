"""Typed state of the Baladiya-Trust LangGraph agent (Person B).

The state is the agent's memory. LangGraph saves it in PostgreSQL after EVERY node
(checkpointing), so a run paused at the human gate survives a server restart.
Everything stored here must be JSON-serialisable (dicts, lists, strings, numbers).
"""
import operator
from typing import Annotated, TypedDict

# Triggers the agent understands (AgentExecution.trigger_type)
FUNDING_ROUND_CLOSED = "FUNDING_ROUND_CLOSED"      # cluster proposals + quadratic funding for a round
TRANCHE_RELEASE_REQUEST = "TRANCHE_RELEASE_REQUEST"  # may the next tranche of a project be paid?
CITIZEN_PROPOSAL = "CITIZEN_PROPOSAL"              # a citizen sent a Darja / French proposal
TRIGGERS = (FUNDING_ROUND_CLOSED, TRANCHE_RELEASE_REQUEST, CITIZEN_PROPOSAL)

# Person A's AgentExecutionStatus / AgentApprovalState values
RUNNING, WAITING_HUMAN, COMPLETED, FAILED = "RUNNING", "WAITING_HUMAN", "COMPLETED", "FAILED"
NOT_REQUIRED, PENDING_HUMAN, APPROVED, REJECTED = "NOT_REQUIRED", "PENDING_HUMAN", "APPROVED", "REJECTED"

# Only these roles may answer the human gate. AGENT_SERVICE (the AI itself) never can.
APPROVER_ROLES = ("REGIONAL_AUDITOR", "NATIONAL_ADMIN")


class AgentState(TypedDict, total=False):
    # ---- request
    thread_id: str
    trigger_type: str
    target_id: str              # round id, project id or proposal id
    municipality_code: str
    citizen_text: str
    # ---- plan-and-solve
    plan: list[dict]            # [{"tool": ..., "args": {...}, "why": ...}]
    plan_source: str            # "llm" (validated) or "template"
    step_index: int
    replans: int
    replan_reason: str
    # ---- ReAct observations (one per MCP tool)
    observations: dict
    parsed_proposal: dict
    # ---- decision
    policy: dict
    recommendation: dict
    human_decision: dict
    human_gate_error: str
    settlement_request: dict
    outcome: str
    final_message: str
    # ---- status (Person A's AgentExecution fields)
    status: str
    approval_state: str
    error_message: str
    # ---- trace: every node APPENDS its steps (reducer = list concatenation) -> AgentExecutionStep rows
    trace: Annotated[list[dict], operator.add]
