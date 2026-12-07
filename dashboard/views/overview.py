"""Overview: the command center landing page."""

from datetime import datetime, timedelta, timezone

import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme


def render():
    now = datetime.now(timezone.utc)
    munis = state.load("municipalities")
    budgets = state.load("budgets")
    projects = state.load("projects")
    inspections = data.enrich_inspections(state.load("inspections"), projects) if not projects.empty else state.load("inspections")
    anomalies = state.load("anomalies") if state.is_privileged() else state.empty_frame()
    settlements = state.load("settlements")
    agent_runs = state.load("agent") if state.is_privileged() else state.empty_frame()

    online = state.backend_ready()
    scope = state.scope_label()
    ui.hero(
        f"Command center · {scope}", "Public money,", "in plain sight.",
        "Follow every dinar from a citizen's proposal to a verified worksite and an on-chain payment.",
        chips=[("Backend online" if online else "Backend offline", online),
               (f"{len(munis)} municipalit{'y' if len(munis) == 1 else 'ies'}", None),
               (f"FY {now.year}", None),
               (f"Updated {now.strftime('%H:%M')} UTC", None)],
    )

    # ---- KPI tiles --------------------------------------------------------
    total = budgets["total_amount_tnd"].sum() if not budgets.empty else 0
    allocated = budgets["allocated_amount_tnd"].sum() if not budgets.empty else 0
    active = int((projects["status"] == "ACTIVE").sum()) if not projects.empty else 0
    tiles = [
        ui.kpi("Budget committed", data.compact(allocated), f"of {data.tnd(total)}", "💰", theme.BLUE,
               unit="TND", meter=(allocated / total) if total else 0),
        ui.kpi("Active worksites", active, f"{len(projects)} projects in total", "🏗️", theme.AQUA),
    ]
    if not inspections.empty:
        last7 = inspections[inspections["captured_at"] >= now - timedelta(days=7)]
        daily = data.daily_counts(inspections, "captured_at", 21, now=now)["count"].tolist()
        verified = (inspections["geo_status"] == "GEO_VERIFIED").mean() if "geo_status" in inspections else 0
        tiles += [
            ui.kpi("Field reports · 7 days", len(last7), f"{len(inspections)} since start", "📡", theme.VIOLET, spark=daily),
            ui.kpi("Location verified", f"{verified * 100:.0f}", "of field reports inside the worksite", "📍",
                   theme.AQUA, unit="%", meter=verified),
        ]
    if state.is_privileged():
        open_an = anomalies[anomalies["review_status"].isin(["OPEN", "UNDER_REVIEW"])] if not anomalies.empty else anomalies
        urgent = int(open_an["severity"].isin(["HIGH", "CRITICAL"]).sum()) if not open_an.empty else 0
        tiles.append(ui.kpi("Open anomalies", len(open_an), f"{urgent} high or critical", "🚨", theme.CRITICAL))
    if not settlements.empty:
        ok = int((settlements["status"] == "SETTLEMENT_CONFIRMED").sum())
        tiles.append(ui.kpi("On-chain settlements", ok, f"of {len(settlements)} confirmed", "⛓️", theme.GREEN,
                            meter=ok / len(settlements)))
    ui.kpi_row(tiles)

    # ---- field activity + budget --------------------------------------------
    left, right = st.columns([1.55, 1], gap="large")
    with left:
        ui.section("Field activity", "inspections per day, by location check · last 21 days")
        if inspections.empty:
            ui.empty("📡", "No field reports yet", "Start the gRPC simulator to send some.")
        else:
            table = data.daily_counts(inspections, "captured_at", 21, by="geo_status", now=now)
            fig = go.Figure()
            for status in ("GEO_VERIFIED", "GEO_UNCERTAIN", "GEO_OUTSIDE_RADIUS"):
                label, color, icon = ui.GEO[status]
                y = table[status] if status in table else [0] * len(table)
                fig.add_bar(x=table.index, y=y, name=f"{icon} {label}",
                            marker=dict(color=color, line=dict(color=theme.SURFACE, width=2)),
                            hovertemplate="%{x|%a %d %b}<br>" + label + ": %{y}<extra></extra>")
            fig.update_layout(barmode="stack", bargap=0.25, xaxis=dict(tickformat="%d %b"), yaxis=dict(dtick=2))
            charts.show(fig, 300)
    with right:
        ui.section("Budget envelopes", "FY 2026 · where the money stands")
        if budgets.empty:
            ui.empty("💰", "No budget envelope", "Person A's backend has none for this scope.")
        else:
            names = state.names(munis, value="name")
            rows = [(names.get(b["municipality"], "?"), data.budget_breakdown(b)) for _, b in budgets.iterrows()]
            charts.show(charts.budget_bars(rows), 300)

    # ---- attention list + live feed ------------------------------------------
    left, right = st.columns([1, 1], gap="large")
    with left:
        ui.section("Needs a human", "nothing here is decided automatically")
        items = _attention(inspections, anomalies, projects, agent_runs)
        if items:
            ui.html("".join(items))
        else:
            ui.empty("✅", "All clear", "No flags waiting for review in this scope.")
    with right:
        ui.section("Latest field reports", "most recent first")
        if inspections.empty:
            ui.empty("📡", "Quiet for now", "Field reports appear here as they arrive.")
        else:
            latest = inspections.sort_values("captured_at", ascending=False).head(7)
            rows = []
            for r in latest.itertuples():
                label, color, icon = ui.GEO.get(r.geo_status, ("?", theme.INK_3, "•"))
                rows.append(ui.feed_item(
                    icon, color, r.project_title,
                    f"{r.progress_percentage:.0f}% progress · {r.distance_to_worksite_m:,.0f} m from site · {data.time_ago(r.captured_at)}",
                    ui.geo_pill(r.geo_status)))
            ui.html(f'<div class="bt-card">{"".join(rows)}</div>')


def _attention(inspections, anomalies, projects, agent_runs):
    out = []
    if not anomalies.empty:
        hot = anomalies[anomalies["review_status"].isin(["OPEN", "UNDER_REVIEW"])]
        hot = hot.assign(rank=hot["severity"].map({"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3})).sort_values("rank")
        for a in hot.head(3).itertuples():
            out.append(ui.card(a.anomaly_type.replace("_", " ").title(), f"{a.detector_name} · {data.time_ago(a.detected_at)}",
                               a.explanation, ui.severity_pill(a.severity)))
    if not inspections.empty and "geo_status" in inspections:
        outside = inspections[inspections["geo_status"] == "GEO_OUTSIDE_RADIUS"]
        for title, n in outside.groupby("project_title").size().sort_values(ascending=False).head(2).items():
            out.append(ui.card(title, "field reports outside the worksite radius",
                               f"{n} report(s) to look at. Outside the radius means 'check it', never 'fraud'.",
                               ui.pill(f"{n} to review", "serious", "▲")))
    if not agent_runs.empty:
        waiting = agent_runs[agent_runs["approval_state"] == "PENDING_HUMAN"]
        if len(waiting):
            out.append(ui.card("AI recommendations waiting", "Person B's agent is advisory only",
                               f"{len(waiting)} recommendation(s) need a human decision.",
                               ui.pill(f"{len(waiting)} waiting", "warning", "!")))
    return out
