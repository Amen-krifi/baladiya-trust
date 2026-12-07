"""Public projects: what any visitor can see without an account (aggregate, non-personal data only)."""

import pandas as pd
import streamlit as st

from dashboard import data, state
from dashboard.api import ApiError
from dashboard.ui import components as ui
from dashboard.ui import theme


def render():
    ui.section("Public projects", "open to everyone, no account needed · no exact coordinates or personal data")
    try:
        rows = state.public_projects()
    except ApiError as exc:
        st.error(f"Public projects are unavailable right now: {exc}")
        return
    if not rows:
        ui.empty("🏗️", "No public project yet", "Approved projects will be listed here.")
        return
    df = pd.DataFrame(rows)
    for col in ("contract_value_tnd", "settled_tnd", "progress_percentage"):
        df[col] = pd.to_numeric(df[col])

    places = ["All municipalities"] + sorted(df["municipality_name"].unique())
    c1, c2 = st.columns([1, 2])
    place = c1.selectbox("Municipality", places, key="public_place")
    query = c2.text_input("Search", placeholder="road, lighting, water…", key="public_query")
    view = df if place == places[0] else df[df["municipality_name"] == place]
    if query.strip():
        q = query.strip().lower()
        view = view[view["title"].str.lower().str.contains(q) | view["scope_summary"].str.lower().str.contains(q)]

    ui.kpi_row([
        ui.kpi("Projects", len(view), f"in {view['municipality_name'].nunique()} municipalities", "🏗️", theme.BLUE),
        ui.kpi("Contracted", data.compact(view["contract_value_tnd"].sum()), "total contract value", "📄",
               theme.VIOLET, unit="TND"),
        ui.kpi("Paid on-chain", data.compact(view["settled_tnd"].sum()), "only chain-confirmed payments", "⛓️",
               theme.GREEN, unit="TND"),
        ui.kpi("Average progress", f"{view['progress_percentage'].mean() if len(view) else 0:.0f}",
               "milestone completion", "📈", theme.AQUA, unit="%"),
    ])
    cols = st.columns(2)
    for i, p in enumerate(view.itertuples()):
        with cols[i % 2]:
            share = p.settled_tnd / p.contract_value_tnd if p.contract_value_tnd else 0
            ui.html(f"""<div class="bt-card"><div class="bt-row"><div style="min-width:0">
<div class="t">{ui.e(p.title)}</div><div class="m">📍 {ui.e(p.municipality_name)} · {ui.e(p.governorate)} ·
{ui.e(p.contractor_name)}</div></div>{ui.status_pill(p.status)}</div>
<div class="d">{ui.e(p.scope_summary)}</div>
<div class="m" style="margin-top:8px">{p.milestones_verified}/{p.milestones_total} milestones verified ·
progress {p.progress_percentage:.0f}% · paid {data.tnd(p.settled_tnd)} of {data.tnd(p.contract_value_tnd)}
({share * 100:.0f}%)</div></div>""")
    if view.empty:
        ui.empty("🔍", "No match", "Try another municipality or search word.")
