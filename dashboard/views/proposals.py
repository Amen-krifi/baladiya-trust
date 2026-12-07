"""Proposals: what citizens asked for, in Darja and French, and how the AI grouped them."""

import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme

CATEGORY_LABELS = {
    "ROADS": "Roads", "LIGHTING": "Lighting", "WATER_SANITATION": "Water & sanitation",
    "WASTE_COLLECTION": "Waste", "GREEN_SPACES": "Green spaces", "PUBLIC_BUILDINGS": "Public buildings",
    "OTHER": "Other",
}
LANG = {"DARJA": "Darja", "FRENCH": "Français", "MIXED": "Mixed"}  # flag emoji don't render on Windows
FUNNEL = ["SUBMITTED", "CLUSTERED", "SHORTLISTED", "APPROVED"]


def render():
    props = state.load("proposals")
    munis = state.names(state.load("municipalities"), value="name")
    ui.hero("Citizens' voice", "What the town", "asked for.",
            "Proposals arrive in Tunisian Darja and French. Person B's AI groups duplicates; the originals are always kept.",
            chips=[(f"{len(props)} proposals", None)])
    if props.empty:
        ui.empty("💬", "No proposals yet", "Citizens' proposals will appear here.")
        return

    # ---- filters (one row, above everything they affect) ----------------
    c1, c2, c3 = st.columns([1.2, 1.2, 1.1])
    statuses = c1.multiselect("Status", sorted(props["status"].unique()), placeholder="All statuses")
    cats = c2.multiselect("Category", sorted(props["category"].unique()), format_func=CATEGORY_LABELS.get,
                          placeholder="All categories")
    lang = c3.segmented_control("Language", ["DARJA", "FRENCH", "MIXED"], format_func=LANG.get,
                                selection_mode="multi", default=None)
    view = props
    if statuses:
        view = view[view["status"].isin(statuses)]
    if cats:
        view = view[view["category"].isin(cats)]
    if lang:
        view = view[view["language"].isin(lang)]

    darja = (view["language"] == "DARJA").mean() if len(view) else 0
    clustered = view["cluster"].notna().sum() if "cluster" in view else 0
    ui.kpi_row([
        ui.kpi("Proposals", len(view), f"of {len(props)} in scope", "💬", theme.BLUE),
        ui.kpi("Written in Darja", f"{darja * 100:.0f}", "the AI reads both languages", "🗣️", theme.AQUA,
               unit="%", meter=darja),
        ui.kpi("Grouped by AI", int(clustered), "linked to a cluster, originals kept", "🧩", theme.VIOLET),
        ui.kpi("Estimated cost", data.compact(view["estimated_cost_tnd"].sum()), "sum of AI estimates", "🧮",
               theme.YELLOW, unit="TND"),
    ])

    left, right = st.columns([1.2, 1], gap="large")
    with left:
        ui.section("By category", "number of proposals")
        counts = view["category"].map(CATEGORY_LABELS).value_counts().sort_values()
        fig = go.Figure(go.Bar(
            x=counts.values, y=counts.index, orientation="h", marker_color=theme.BLUE,
            text=counts.values, textposition="outside", textfont=dict(color=theme.INK_2),
            hovertemplate="%{y}: %{x} proposals<extra></extra>"))
        fig.update_layout(xaxis=dict(visible=False), bargap=0.4)
        charts.show(fig, 280)
    with right:
        ui.section("Selection funnel", "from submitted to approved")
        reached = [int(view["status"].isin(FUNNEL[i:]).sum()) for i in range(len(FUNNEL))]
        fig = go.Figure(go.Funnel(
            y=[s.title() for s in FUNNEL], x=reached, textinfo="value",
            textfont=dict(color=["#ffffff", "#ffffff", "#0b0b0b", "#0b0b0b"], size=13),
            marker=dict(color=theme.BLUE_RAMP[1:], line=dict(color=theme.SURFACE, width=2)),
            connector=dict(fillcolor="rgba(51,140,237,0.08)"),
            hovertemplate="%{y}: %{x} proposals reached this stage<extra></extra>"))
        fig.update_layout(yaxis=dict(gridcolor="rgba(0,0,0,0)"))
        charts.show(fig, 280)

    # ---- AI clusters --------------------------------------------------------
    ui.section("AI clusters", "same need, different words: Darja and French versions grouped together")
    clusters = view[view["cluster"].notna()].groupby("cluster") if "cluster" in view else []
    cards = []
    for _, members in clusters:
        first = members.iloc[0]
        langs = " ".join(ui.tag(LANG.get(l, l)) for l in members["language"])
        items = "".join(f'<div class="m">• {ui.e(t)}</div>' for t in members["title"])
        cards.append(
            f'<div class="bt-card"><div class="bt-row"><div class="t">🧩 {len(members)} proposals · '
            f'{ui.e(CATEGORY_LABELS.get(first["category"], first["category"]))}</div>{langs}</div>'
            f'<div class="d">{items}</div><div class="m" style="margin-top:8px">{ui.e(munis.get(first["municipality"], ""))}'
            f' · the originals stay visible; a human confirms the grouping</div></div>')
    if cards:
        cols = st.columns(min(3, len(cards)))
        for i, c in enumerate(cards):
            with cols[i % len(cols)]:
                ui.html(c)
    else:
        ui.empty("🧩", "No clusters in this selection", "Person B's clustering has not grouped these proposals.")

    # ---- table ---------------------------------------------------------------
    ui.section("All proposals", "click a column to sort")
    table = view.assign(
        Municipality=view["municipality"].map(munis),
        Language=view["language"].map(LANG),
        Category=view["category"].map(CATEGORY_LABELS),
        Status=view["status"].map(ui.status_text),
    ).sort_values("created_at", ascending=False)
    st.dataframe(
        table[["title", "Municipality", "Category", "Language", "estimated_cost_tnd", "Status", "created_at"]],
        hide_index=True, use_container_width=True,
        column_config={
            "title": st.column_config.TextColumn("Proposal", width="large"),
            "estimated_cost_tnd": st.column_config.NumberColumn("AI cost estimate", format="%.0f TND"),
            "created_at": st.column_config.DatetimeColumn("Submitted", format="DD MMM YYYY"),
        })
