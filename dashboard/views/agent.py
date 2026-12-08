"""AI agent: Person B's LangGraph runs, step by step. Recommendations are advisory only."""

import json

import streamlit as st

from dashboard import data, state
from dashboard.ui import components as ui
from dashboard.ui import theme

STEP_STYLE = {"SUCCEEDED": (theme.GOOD, "✓"), "FAILED": (theme.CRITICAL, "✕"), "SKIPPED": (theme.NEUTRAL, "–")}
TRIGGERS = {"PROPOSAL_BATCH": "📥 New proposals", "INSPECTION_RECEIVED": "📡 Field report",
            "VOTE_BURST": "🚨 Vote burst"}


def render():
    runs = state.load("agent")
    munis = state.names(state.load("municipalities"), value="name")
    ui.hero("AI agent", "Explainable,", "and never in charge.",
            "Every run of Person B's LangGraph agent is traced step by step. It recommends; a human approves.")
    if runs.empty:
        ui.empty("🤖", "No agent runs", "Agent executions will appear here.")
        return

    st_counts = runs["status"].value_counts()
    ui.kpi_row([
        ui.kpi("Runs", len(runs), "traced executions", "🤖", theme.BLUE),
        ui.kpi("Waiting for a human", int((runs["approval_state"] == "PENDING_HUMAN").sum()),
               "recommendations to decide", "🧑‍⚖️", theme.WARNING),
        ui.kpi("Completed", int(st_counts.get("COMPLETED", 0)), "finished normally", "✓", theme.GOOD),
        ui.kpi("Failed", int(st_counts.get("FAILED", 0)), "stopped with an error", "✕", theme.CRITICAL),
    ])

    runs = runs.sort_values("started_at", ascending=False)
    left, right = st.columns([1, 1.7], gap="large")
    with left:
        ui.section("Runs", "newest first")
        labels = {r.id: f"{TRIGGERS.get(r.trigger_type, r.trigger_type)} · {munis.get(r.municipality, '')} · "
                        f"{r.status.replace('_', ' ').lower()}" for r in runs.itertuples()}
        rid = st.radio("Run", list(labels), format_func=labels.get, label_visibility="collapsed")
    run = runs[runs["id"] == rid].iloc[0]
    with right:
        ui.section(TRIGGERS.get(run["trigger_type"], run["trigger_type"]),
                   f"thread {run['thread_id']} · started {data.time_ago(run['started_at'])}")
        ui.html(f'<div style="margin-bottom:10px">{ui.status_pill(run["status"])} {ui.status_pill(run["approval_state"])} '
                f'{ui.tag(run["target_type"])}</div>')
        rec = run["recommendation"] or {}
        if run["requires_human_approval"]:
            ui.note("🧑‍⚖️ <b>Advisory only.</b> This recommendation changes nothing until an authorized human "
                    "records a decision in the approvals log.")
        if rec:
            raw = rec.get("confidence")
            try:
                conf = float(raw or 0)
            except (TypeError, ValueError):
                conf = None  # the live agent records a word (LOW/MEDIUM/HIGH), not a number
            ui.html(f'<div class="bt-card" style="margin-top:10px;border-color:rgba(0,168,136,0.35)">'
                    f'<div class="t">💡 Recommendation</div><div class="d">{ui.e(rec.get("summary", ""))}</div>'
                    f'<div class="bt-row m" style="margin-top:10px"><span style="flex:none">Confidence '
                    f'{data.confidence_label(raw)}</span>'
                    f'<div style="flex:1;margin-left:10px">{ui.progress(conf) if conf is not None else ""}</div>'
                    f'</div></div>')
        if run["error_message"]:
            ui.html(ui.card("Run stopped", "error reported by the agent", run["error_message"], ui.pill("failed", "critical", "✕")))
        ui.section("Trace", "graph nodes in the order they ran")
        steps = sorted(run["steps"] or [], key=lambda s: s["step_index"])
        if steps:
            ui.timeline([(s["node_name"].replace("_", " ").capitalize(),
                          f"tool: {s['tool_or_skill_name']} · {s['status'].lower()}"
                          + (f" · {s['error_message']}" if s.get("error_message") else ""),
                          *STEP_STYLE.get(s["status"], (theme.NEUTRAL, "•"))) for s in steps])
        else:
            ui.empty("🧵", "No steps recorded", "This run has no trace yet.")
        if rec:
            with st.expander("Raw recommendation (JSON)"):
                st.code(json.dumps(rec, indent=2, ensure_ascii=False), language="json")
