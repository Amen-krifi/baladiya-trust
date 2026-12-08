"""Service monitor for AGENT_SERVICE accounts: read-only status, no administrative action at all."""

import pandas as pd
import streamlit as st

from dashboard import state
from dashboard.i18n import t
from dashboard.ui import components as ui
from dashboard.ui import theme


def render():
    ui.page_header(t("p_service"), "Compte machine : supervision en lecture seule des exécutions et des intégrations.",
                   "AGENT_SERVICE")
    ok_ready = state.backend_ready()
    ok, agent = state.get("/api/v1/agent/status/")
    runs = state.load("agent")
    ui.kpi_row([
        ui.kpi("API", "en ligne" if ok_ready else "hors ligne", "/api/ready/", "●", theme.GOOD if ok_ready else theme.CRITICAL),
        ui.kpi("Agent LangGraph", "installé" if ok and agent.get("agent_available") else "absent", "", "◎",
               theme.GOOD if ok and agent.get("agent_available") else theme.WARNING),
        ui.kpi("LLM", (agent.get("llm_provider") if ok else "?"), "hors ligne = règles déterministes", "◈", theme.NAVY),
        ui.kpi("Exécutions", len(runs), f"{int((runs['status'] == 'FAILED').sum()) if not runs.empty else 0} échecs", "Σ",
               theme.TEAL),
    ])
    if runs.empty:
        ui.empty("◎", "Aucune exécution", "")
        return
    tab_exec, tab_steps = st.tabs(["Exécutions", "Journal MCP / compétences"])
    with tab_exec:
        st.dataframe(runs[["thread_id", "trigger_type", "status", "approval_state", "started_at", "completed_at",
                           "error_message"]].sort_values("started_at", ascending=False), hide_index=True,
                     width="stretch")
    with tab_steps:
        steps = [{"thread_id": r.thread_id, **{k: s.get(k) for k in ("step_index", "node_name", "tool_or_skill_name",
                                                                     "status", "error_message", "created_at")}}
                 for r in runs.itertuples() for s in (r.steps or [])]
        df = pd.DataFrame(steps)
        if df.empty:
            st.caption("Aucune étape.")
        else:
            st.dataframe(df.sort_values("created_at", ascending=False), hide_index=True, width="stretch")
            used = df[df["tool_or_skill_name"].fillna("") != ""].groupby(["tool_or_skill_name", "status"]).size()
            st.dataframe(used.rename("n").reset_index(), hide_index=True)
    st.caption("Ce compte ne dispose d'aucune action d'administration dans le tableau de bord.")
