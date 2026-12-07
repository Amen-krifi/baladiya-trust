"""Budget & QF: the envelope, the funding round, and how quadratic funding split the pool.

All QF numbers are displayed exactly as Person B's engine stored them; nothing is recalculated here.
"""

import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme


def render():
    rounds = state.load("rounds")
    budgets = state.load("budgets")
    props = state.load("proposals")
    contribs = state.load("contributions")
    munis = state.names(state.load("municipalities"), value="name")

    ui.hero("Participatory budget", "Many voices", "beat big wallets.",
            "Quadratic Funding rewards the number of supporters, not just the size of their contributions.")
    if rounds.empty:
        ui.empty("⚖️", "No funding round", "There is no participatory budgeting round in this scope yet.")
        return

    labels = {r.id: f"{r.title} · {r.status.title()}" for r in rounds.itertuples()}
    rid = st.selectbox("Funding round", list(labels), format_func=labels.get)
    rnd = rounds[rounds["id"] == rid].iloc[0]
    alloc = data.frame(rnd["qf_allocations"] or [], numeric=(
        "direct_contributions_tnd", "allocated_matching_tnd", "qf_score", "eligible_contributor_count"))
    round_contribs = contribs[contribs["funding_round"] == rid] if not contribs.empty else contribs
    eligible = round_contribs[round_contribs["eligibility_status"] == "ELIGIBLE"] if not round_contribs.empty else round_contribs

    ui.html(f'<div style="margin:-4px 0 12px">{ui.status_pill(rnd["status"])} '
            f'{ui.tag(rnd["formula_version"])} {ui.tag(munis.get(rnd["municipality"], ""))} '
            f'<span style="color:{theme.INK_3};font-size:12.5px;margin-left:6px">'
            f'{rnd["starts_at"]:%d %b} → {rnd["ends_at"]:%d %b %Y}</span></div>')
    ui.kpi_row([
        ui.kpi("Matching pool", data.compact(rnd["matching_pool_tnd"]), "municipal money QF distributes", "🏦",
               theme.VIOLET, unit="TND"),
        ui.kpi("Citizen contributions", data.compact(eligible["amount_tnd"].sum() if len(eligible) else 0),
               f"{len(eligible)} eligible of {len(round_contribs)}", "🤝", theme.BLUE, unit="TND"),
        ui.kpi("Unique supporters", eligible["participant"].nunique() if len(eligible) else 0,
               "verified residents", "👥", theme.AQUA),
        ui.kpi("Budget cap", data.compact(rnd["budget_cap_tnd"]), "maximum for this round", "🧱",
               theme.YELLOW, unit="TND"),
    ])

    left, right = st.columns([1.6, 1], gap="large")
    with left:
        ui.section("How the money is split", "direct contributions + QF matching, per proposal")
        if alloc.empty:
            ui.empty("⏳", "QF not calculated yet",
                     "The round is still collecting support. Person B's engine runs when it closes.")
        else:
            titles = state.names(props)
            alloc["title"] = alloc["proposal"].map(titles).fillna("(proposal)").str.slice(0, 42)
            alloc["total"] = alloc["direct_contributions_tnd"] + alloc["allocated_matching_tnd"]
            alloc = alloc.sort_values("total")
            fig = go.Figure()
            fig.add_bar(y=alloc["title"], x=alloc["direct_contributions_tnd"], name="Direct from citizens",
                        orientation="h", marker=dict(color=theme.BLUE, line=dict(color=theme.SURFACE, width=2)),
                        customdata=alloc["eligible_contributor_count"],
                        hovertemplate="%{y}<br>Direct: %{x:,.0f} TND from %{customdata} supporters<extra></extra>")
            fig.add_bar(y=alloc["title"], x=alloc["allocated_matching_tnd"], name="QF matching",
                        orientation="h", marker=dict(color=theme.AQUA, line=dict(color=theme.SURFACE, width=2)),
                        hovertemplate="%{y}<br>Matching: %{x:,.0f} TND<extra></extra>")
            fig.add_scatter(y=alloc["title"], x=alloc["total"], mode="text",
                            text=[f"  {v:,.0f}" for v in alloc["total"]], textposition="middle right",
                            textfont=dict(color=theme.INK_2, size=11), showlegend=False, hoverinfo="skip")
            fig.update_layout(barmode="stack", bargap=0.35, legend=dict(traceorder="normal"),
                              xaxis=dict(tickformat="~s", ticksuffix=" TND", range=[0, alloc["total"].max() * 1.18]))
            charts.show(fig, max(300, 46 * len(alloc)))
    with right:
        ui.section("Why QF?", "the idea in one line")
        st.latex(r"\text{score} = \Big(\sum_i \sqrt{c_i}\Big)^2")
        ui.note("Each supporter's contribution <b>c</b> counts by its square root, so "
                "<b>10 people giving 10 TND</b> outweigh <b>one person giving 100 TND</b>. "
                "Person B owns the official formula; the numbers here are what the engine stored.")
        if not alloc.empty:
            best = alloc.assign(ratio=alloc["allocated_matching_tnd"] / alloc["direct_contributions_tnd"].clip(lower=1))
            top = best.sort_values("ratio", ascending=False).iloc[0]
            ui.html(ui.card(f"Biggest boost: {top['title']}",
                            f"{int(top['eligible_contributor_count'])} supporters · {data.tnd(top['direct_contributions_tnd'])} direct",
                            f"Received {data.tnd(top['allocated_matching_tnd'])} in matching, "
                            f"{top['ratio']:.1f}× what citizens gave directly.",
                            ui.pill("broad support", "aqua", "●")))
        if len(round_contribs):
            ui.section("Contribution checks", "eligibility of every contribution")
            counts = round_contribs["eligibility_status"].value_counts()
            rows = "".join(
                f'<div class="bt-row" style="padding:5px 0">{ui.status_pill(s) if s != "ELIGIBLE" else ui.pill("Eligible", "good", "✓")}'
                f'<b style="color:{theme.INK}">{n}</b></div>'
                for s, n in counts.items())
            ui.html(f'<div class="bt-card">{rows}</div>')

    # ---- envelope -------------------------------------------------------------
    ui.section("Municipal budget envelope", "FY 2026 · total = disbursed + committed + reserved + free")
    env = budgets[budgets["municipality"] == rnd["municipality"]]
    if env.empty:
        ui.empty("💰", "No envelope", "No budget envelope for this municipality.")
    else:
        b = env.iloc[0]
        parts = data.budget_breakdown(b)
        charts.show(charts.budget_bars([(munis.get(b["municipality"], ""), parts)]), 150)
        ui.kpi_row([ui.kpi(k, data.compact(v), data.tnd(v), "•", c, unit="TND") for (k, v), c in zip(
            parts.items(), [theme.BLUE, theme.AQUA, theme.VIOLET, theme.INK_3])])
