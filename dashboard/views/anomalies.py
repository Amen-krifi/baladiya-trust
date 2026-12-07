"""Anomalies: what Person B's detectors flagged, and where human review stands."""

import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme

GROUPS = {
    "Needs review": ["OPEN", "UNDER_REVIEW"],
    "Confirmed": ["CONFIRMED_ANOMALY"],
    "Closed": ["FALSE_POSITIVE", "RESOLVED"],
}
SEV_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "LOW"]


def render():
    an = state.load("anomalies")
    projects = state.names(state.load("projects"))
    rounds = state.names(state.load("rounds"))
    ui.hero("Anomaly watch", "The AI flags.", "Humans decide.",
            "Suspicious patterns from Person B's detectors: vote bursts, progress jumps, location outliers, duplicate evidence.")
    if an.empty:
        ui.empty("🛡️", "No anomalies", "Nothing has been flagged in this scope.")
        return

    open_an = an[an["review_status"].isin(GROUPS["Needs review"])]
    tiles = []
    for sev in SEV_ORDER:
        label, kind, icon = ui.SEVERITY[sev]
        n_open = int((open_an["severity"] == sev).sum())
        tiles.append(ui.kpi(f"{label}", n_open, f"open · {int((an['severity'] == sev).sum())} in total", icon,
                            theme.kind_color(kind)))
    ui.kpi_row(tiles)

    left, right = st.columns([1, 1.6], gap="large")
    with left:
        ui.section("By type", "all review states")
        counts = an["anomaly_type"].str.replace("_", " ").str.title().value_counts().sort_values()
        fig = go.Figure(go.Bar(x=counts.values, y=counts.index, orientation="h", marker_color=theme.MAGENTA,
                               text=counts.values, textposition="outside", textfont=dict(color=theme.INK_2),
                               hovertemplate="%{y}: %{x}<extra></extra>"))
        fig.update_layout(xaxis=dict(visible=False), bargap=0.45)
        charts.show(fig, 230)
        ui.section("Review progress", "how many flags a human has handled")
        handled = an["review_status"].isin(GROUPS["Closed"] + GROUPS["Confirmed"]).mean()
        ui.html(f'<div class="bt-card"><div class="bt-row"><div class="t">{handled * 100:.0f}% reviewed</div>'
                f'{ui.pill(f"{len(open_an)} waiting", "warning", "!")}</div><div style="margin-top:10px">'
                f'{ui.progress(handled)}</div><div class="m" style="margin-top:8px">A flag is a question, not a verdict.</div></div>')
    with right:
        ui.section("Flags", "newest first")
        group = st.segmented_control("Show", list(GROUPS), default="Needs review", label_visibility="collapsed")
        view = an[an["review_status"].isin(GROUPS.get(group, sum(GROUPS.values(), [])))]
        view = view.sort_values("detected_at", ascending=False)
        if view.empty:
            ui.empty("✅", "Nothing here", "No flag in this group.")
        for a in view.itertuples():
            target = projects.get(a.project) or rounds.get(a.funding_round) or "-"
            meter = ui.progress(float(a.score))
            ui.html(f"""<div class="bt-card"><div class="bt-row"><div style="min-width:0">
<div class="t">{ui.e(a.anomaly_type.replace('_', ' ').title())} · {ui.e(target)}</div>
<div class="m">{ui.e(a.detector_name)} {ui.e(a.detector_version)} · {data.time_ago(a.detected_at)}</div></div>
<div>{ui.severity_pill(a.severity)} {ui.status_pill(a.review_status)}</div></div>
<div class="d">{ui.e(a.explanation)}</div>
<div class="bt-row m" style="margin-top:10px"><span style="flex:none">Detector score {float(a.score):.2f}</span>
<div style="flex:1;margin-left:10px">{meter}</div></div></div>""")
