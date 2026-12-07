"""Public works: projects, milestones and payment tranches.

Approval and payment are shown separately, exactly as the backend reports them:
the dashboard never marks a tranche as paid by itself.
"""

from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme
from ml.forecast import ProgressForecaster

MS_STYLE = {  # milestone status -> (color, icon)
    "VERIFIED": (theme.GOOD, "✓"), "UNDER_REVIEW": (theme.WARNING, "!"),
    "EVIDENCE_SUBMITTED": (theme.VIOLET, "◆"), "IN_PROGRESS": (theme.BLUE, "•"),
    "PENDING": (theme.NEUTRAL, "·"), "REJECTED": (theme.CRITICAL, "✕"),
}


def render():
    projects = state.load("projects")
    inspections = state.load("inspections")
    munis = state.names(state.load("municipalities"), value="name")
    ui.hero("Public works", "From approved idea", "to finished worksite.",
            "Every project, milestone and payment tranche, with the human approvals behind them.")
    if projects.empty:
        ui.empty("🏗️", "No projects yet", "Approved proposals become projects here.")
        return

    ms = pd.DataFrame([m for ms_list in projects["milestones"] for m in ms_list])
    tranches = pd.DataFrame([m["tranche"] for m in ms.to_dict("records") if m.get("tranche")]) if not ms.empty else pd.DataFrame()
    for col in ("amount_tnd", "approved_amount_tnd", "settled_amount_tnd"):
        if col in tranches:
            tranches[col] = pd.to_numeric(tranches[col])
    progress = ms.groupby("project")["completion_percentage"].mean() if not ms.empty else pd.Series(dtype=float)

    settled = tranches["settled_amount_tnd"].sum() if not tranches.empty else 0
    contract = projects["contract_value_tnd"].sum()
    ui.kpi_row([
        ui.kpi("Projects", len(projects), f"{(projects['status'] == 'ACTIVE').sum()} active", "🏗️", theme.BLUE),
        ui.kpi("Contract value", data.compact(contract), "signed with contractors", "📝", theme.VIOLET, unit="TND"),
        ui.kpi("Average progress", f"{progress.mean():.0f}" if len(progress) else "0",
               "across all milestones", "📈", theme.AQUA, unit="%", meter=(progress.mean() / 100) if len(progress) else 0),
        ui.kpi("Paid on-chain", data.compact(settled), f"{settled / contract * 100:.0f}% of contract value" if contract else "",
               "⛓️", theme.GREEN, unit="TND", meter=settled / contract if contract else 0),
    ])

    # ---- project cards -----------------------------------------------------
    ui.section("Projects", "select one below for milestones and payments")
    cols = st.columns(2, gap="medium")
    for i, p in enumerate(projects.sort_values("title").itertuples()):
        pct = progress.get(p.id, 0) / 100
        n_insp = int((inspections["project"] == p.id).sum()) if not inspections.empty else 0
        with cols[i % 2]:
            ui.html(f"""<div class="bt-card"><div class="bt-row"><div style="min-width:0"><div class="t">{ui.e(p.title)}</div>
<div class="m">{ui.e(munis.get(p.municipality, ''))} · {ui.e(p.contractor_name)} · radius {p.worksite_radius_meters:.0f} m</div></div>
{ui.status_pill(p.status)}</div><div style="margin-top:12px">{ui.progress(pct)}</div>
<div class="bt-row m" style="margin-top:6px"><span>{pct * 100:.0f}% complete</span><span>{data.tnd(p.contract_value_tnd)} · {n_insp} field reports</span></div></div>""")

    # ---- schedule --------------------------------------------------------------
    ui.section("Schedule", "start → target end · the dashed line is today")
    sched = projects.dropna(subset=["start_date", "target_end_date"]).sort_values("start_date")
    if not sched.empty:
        fig = go.Figure()
        for k, p in enumerate(sched.itertuples()):
            pct = progress.get(p.id, 0) / 100
            span = p.target_end_date - p.start_date
            fig.add_trace(go.Bar(y=[p.title], x=[span.total_seconds() * 1000], base=[p.start_date], orientation="h",
                                 marker=dict(color="rgba(51,140,237,0.22)"), showlegend=False,
                                 hovertemplate=f"{ui.e(p.title)}<br>{p.start_date:%d %b} → {p.target_end_date:%d %b %Y}<extra></extra>"))
            fig.add_trace(go.Bar(y=[p.title], x=[span.total_seconds() * 1000 * pct], base=[p.start_date], orientation="h",
                                 marker=dict(color=theme.AQUA), showlegend=False, width=0.28,
                                 hovertemplate=f"{pct * 100:.0f}% complete<extra></extra>"))
        today = datetime.now(timezone.utc)
        fig.add_vline(x=today, line=dict(color=theme.INK_2, dash="dash", width=1))
        fig.update_layout(barmode="overlay", xaxis=dict(type="date", tickformat="%b %Y"), bargap=0.5,
                          yaxis=dict(autorange="reversed"))
        charts.show(fig, 70 + 52 * len(sched))

    # ---- detail ------------------------------------------------------------------
    ui.section("Project detail", "milestones, tranches and field progress")
    titles = state.names(projects)
    pid = st.selectbox("Project", list(titles), format_func=titles.get, label_visibility="collapsed")
    p_ms = ms[ms["project"] == pid].sort_values("sequence_number") if not ms.empty else ms
    if not p_ms.empty:
        ui.stepper([(f"{m['title']}", f"{m['completion_percentage']}% · {m['status'].replace('_', ' ').title()}",
                     *MS_STYLE.get(m["status"], (theme.NEUTRAL, "·"))) for _, m in p_ms.iterrows()])

    left, right = st.columns([1, 1.1], gap="large")
    with left:
        ui.section("Payment tranches", "approval and payment are separate steps")
        p_tr = tranches[tranches["project"] == pid] if not tranches.empty else tranches
        if p_tr.empty:
            ui.empty("💳", "No tranches", "No payment tranche is defined yet.")
        else:
            seq = dict(zip(p_ms["id"], p_ms["title"]))
            rows = []
            for t in p_tr.itertuples():
                rows.append(ui.card(seq.get(t.milestone, "Milestone"), data.tnd(t.amount_tnd),
                                    right=f"{ui.status_pill(t.approval_status)} {ui.status_pill(t.payment_status)}"))
            ui.html("".join(rows))
    with right:
        ui.section("Reported progress", "from field inspections (gRPC)")
        p_in = inspections[inspections["project"] == pid].sort_values("captured_at") if not inspections.empty else inspections
        if p_in.empty:
            ui.empty("📡", "No field reports", "Inspections for this project will draw a line here.")
        else:
            fig = go.Figure(go.Scatter(
                x=p_in["captured_at"], y=p_in["progress_percentage"], mode="lines+markers",
                line=dict(color=theme.AQUA, width=2, shape="hv"),
                marker=dict(size=8, color=theme.AQUA, line=dict(color=theme.SURFACE, width=2)),
                fill="tozeroy", fillcolor="rgba(0,168,136,0.10)",
                hovertemplate="%{x|%d %b %H:%M}<br>%{y}% reported<extra></extra>"))
            target = projects.loc[projects["id"] == pid, "target_end_date"]
            fc = ProgressForecaster().forecast(
                pd.DataFrame({"captured_at": p_in["captured_at"], "progress_pct": p_in["progress_percentage"]}),
                target.iloc[0] if len(target) else None, pid)
            if fc["predicted_completion_date"] and fc["status"] != "COMPLETED":
                fig.add_trace(go.Scatter(  # dashed projection of the current pace up to 100 %
                    x=[p_in["captured_at"].iloc[-1], pd.Timestamp(fc["predicted_completion_date"])],
                    y=[fc["latest_progress_pct"], 100], mode="lines", line=dict(color=theme.WARNING, width=2, dash="dash"),
                    hovertemplate="forecast: 100% around %{x|%d %b %Y}<extra></extra>"))
            fig.update_layout(yaxis=dict(range=[0, 105], ticksuffix="%"), xaxis=dict(tickformat="%d %b"),
                              showlegend=False)
            charts.show(fig, 260)
            ui.html(ui.card("Completion forecast", "ML · linear pace on the last inspections · advisory only",
                            fc["explanation"], right=ui.status_pill(fc["status"])))
