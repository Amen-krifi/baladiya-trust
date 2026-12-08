"""Public projects: what any visitor can see without an account (aggregate, non-personal data only)."""

import pandas as pd
import streamlit as st

from dashboard import data, state
from dashboard.api import ApiError
from dashboard.i18n import t
from dashboard.ui import components as ui
from dashboard.ui import theme


def render():
    ui.section(t("public_projects"), t("public_projects_sub"))
    try:
        rows = state.public_projects()
        munis = state.public_municipalities()
    except ApiError as exc:
        st.error(f"Public projects are unavailable right now: {exc}")
        return
    if not rows:
        ui.empty("🏗️", "No public project yet", "Approved projects will be listed here.")
        return
    df = pd.DataFrame(rows)
    for col in ("contract_value_tnd", "settled_tnd", "progress_percentage"):
        df[col] = pd.to_numeric(df[col])

    # Every municipality of the country is offered, not only those that already have a project.
    govs = sorted({m["governorate"] for m in munis} | set(df["governorate"]))
    c0, c1, c2 = st.columns([1, 1, 2])
    gov = c0.selectbox(t("governorate"), [""] + govs, key="public_gov",
                       format_func=lambda g: g or t("all_governorates"))
    names = sorted({m["name"] for m in munis if not gov or m["governorate"] == gov}
                   | set(df.loc[df["governorate"] == gov, "municipality_name"] if gov else df["municipality_name"]))
    place = c1.selectbox(t("municipality"), [""] + names, key="public_place",
                         format_func=lambda n: n or t("all_municipalities"))
    query = c2.text_input(t("search"), placeholder="road, lighting, water…", key="public_query")
    view = df[df["governorate"] == gov] if gov else df
    if place:
        view = view[view["municipality_name"] == place]
    if query.strip():
        q = query.strip().lower()
        view = view[view["title"].str.lower().str.contains(q) | view["scope_summary"].str.lower().str.contains(q)]

    ui.kpi_row([
        ui.kpi(t("pp_projects"), len(view), t("pp_in_munis", n=view["municipality_name"].nunique()), "🏗️",
               theme.BLUE),
        ui.kpi(t("pp_contracted"), data.compact(view["contract_value_tnd"].sum()), t("pp_contracted_d"), "📄",
               theme.VIOLET, unit="TND"),
        ui.kpi(t("pp_paid"), data.compact(view["settled_tnd"].sum()), t("pp_paid_d"), "⛓️",
               theme.GREEN, unit="TND"),
        ui.kpi(t("pp_progress"), f"{view['progress_percentage'].mean() if len(view) else 0:.0f}",
               t("pp_progress_d"), "📈", theme.AQUA, unit="%"),
    ])
    cols = st.columns(2)
    for i, p in enumerate(view.itertuples()):
        with cols[i % 2]:
            share = p.settled_tnd / p.contract_value_tnd if p.contract_value_tnd else 0
            ui.html(f"""<div class="bt-card"><div class="bt-row"><div style="min-width:0">
<div class="t">{ui.e(p.title)}</div><div class="m">📍 {ui.e(p.municipality_name)} · {ui.e(p.governorate)} ·
{ui.e(p.contractor_name)}</div></div>{ui.status_pill(p.status)}</div>
<div class="d">{ui.e(p.scope_summary)}</div>
<div class="m" style="margin-top:8px">{ui.e(t("pp_card", done=p.milestones_verified, total=p.milestones_total,
    progress=f"{p.progress_percentage:.0f}", paid=data.tnd(p.settled_tnd), value=data.tnd(p.contract_value_tnd),
    share=f"{share * 100:.0f}"))}</div></div>""")
    if view.empty:
        ui.empty("🔍", t("no_project_here"), "")
