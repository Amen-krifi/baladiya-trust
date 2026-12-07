"""Blockchain ledger: settlements and on-chain receipts, exactly as the backend reports them.

The dashboard never invents a status: a tranche is "paid" only when the
backend says the settlement is confirmed on-chain.
"""

import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme


def render():
    sets = state.load("settlements")
    projects = state.names(state.load("projects"))
    ui.hero("Blockchain ledger", "Payments you can", "verify yourself.",
            "Each approved tranche is settled through Person C's smart contract. Receipts cannot be edited afterwards.")
    if sets.empty:
        ui.empty("⛓️", "No settlements yet", "Approved tranches will be settled on-chain and listed here.")
        return

    ok = sets[sets["status"] == "SETTLEMENT_CONFIRMED"]
    pending = sets[sets["status"] == "SETTLEMENT_PENDING"]
    problems = sets[~sets["status"].isin(["SETTLEMENT_CONFIRMED", "SETTLEMENT_PENDING"])]
    ui.kpi_row([
        ui.kpi("Settled on-chain", data.compact(ok["approved_amount_tnd"].sum()), f"{len(ok)} confirmed settlements",
               "⛓️", theme.GREEN, unit="TND"),
        ui.kpi("Waiting for the chain", len(pending), data.tnd(pending["approved_amount_tnd"].sum()), "⏳", theme.WARNING),
        ui.kpi("Failed / reverted", len(problems), "need a retry by Person C's service", "✕", theme.CRITICAL),
        ui.kpi("Network", sets["network"].iloc[0], f"chain id {sets['chain_id'].iloc[0]}", "🌐", theme.VIOLET),
    ])

    left, right = st.columns([1.7, 1], gap="large")
    with left:
        ui.section("Ledger", "newest first · hashes are the public proof")
        for s in sets.sort_values("created_at", ascending=False).itertuples():
            r = s.receipt or {}
            ui.html(f"""<div class="bt-card"><div class="bt-row"><div style="min-width:0">
<div class="t">{ui.e(projects.get(s.project, 'Project'))}</div>
<div class="m">{data.tnd(s.approved_amount_tnd)} · {data.time_ago(s.created_at)}</div></div>{ui.status_pill(s.status)}</div>
<div style="display:grid;grid-template-columns:auto 1fr;gap:4px 14px;margin-top:10px;font-size:12.5px;color:{theme.INK_3}">
<span>Transaction</span><span class="bt-mono">{ui.e(data.short_hash(r.get('transaction_hash')))}</span>
<span>Block</span><span class="bt-mono">#{ui.e(r.get('block_number', '-'))} · {ui.e(r.get('event_name', '-'))}</span>
<span>Confirmation</span><span>{ui.status_pill(r.get('confirmation_status', 'PENDING')) if r else '-'}</span>
<span>Commitment</span><span class="bt-mono">{ui.e(data.short_hash(s.commitment_hash))}</span>
<span>Contract</span><span class="bt-mono">{ui.e(data.short_hash(s.contract_address, 5))}</span></div></div>""")
    with right:
        ui.section("Money per worksite", "on-chain settlements, by status")
        per = sets.assign(Worksite=sets["project"].map(projects).fillna("Project").map(
        lambda t: t if len(t) <= 24 else t[:23].rstrip() + "…"))
        order = per.groupby("Worksite")["approved_amount_tnd"].sum().sort_values().index.tolist()
        fig = go.Figure()
        for status, name, color in (("SETTLEMENT_CONFIRMED", "✓ Confirmed", theme.AQUA),
                                    ("SETTLEMENT_PENDING", "! Waiting for the chain", theme.VIOLET)):
            part = per[per["status"] == status].groupby("Worksite")["approved_amount_tnd"].sum()
            if part.empty:
                continue
            fig.add_bar(y=order, x=[part.get(w, 0) for w in order], name=name, orientation="h",
                        marker=dict(color=color, line=dict(color=theme.SURFACE, width=2)),
                        hovertemplate="%{y}<br>" + name + ": %{x:,.0f} TND<extra></extra>")
        fig.update_layout(barmode="stack", bargap=0.4, legend=dict(traceorder="normal"),
                          xaxis=dict(tickformat="~s", ticksuffix=" TND"))
        charts.show(fig, max(220, 70 * len(order) + 80))
        ui.note("🔍 <b>Statuses come straight from the backend.</b> The dashboard never marks a payment as done "
                "on its own; only a confirmed on-chain receipt does.")

        ui.section("Verify a receipt", "ask the smart contract itself, not the database")
        labels = {s.id: f"{projects.get(s.project, 'Project')} · {data.tnd(s.approved_amount_tnd)} · "
                        f"{data.short_hash((s.receipt or {}).get('transaction_hash'))}"
                  for s in sets.sort_values("created_at", ascending=False).itertuples()}
        sid = st.selectbox("Settlement", list(labels), format_func=labels.get, key="verify_sid")
        if st.button("🔍 Verify on-chain", key="verify_go", use_container_width=True):
            with st.spinner("Reading the contract and the transaction receipt…"):
                ok, body = state.act("GET", f"/api/v1/chain/settlements/{sid}/verify/")
            if not ok:
                st.warning(f"Could not verify right now. {body}")
            elif body.get("consistent"):
                st.success(f"✓ Genuine: the contract holds this settlement ({data.tnd(body['onchain_amount_tnd'])}), "
                           "the transaction is confirmed and the commitment matches the accepted evidence.")
            else:
                problems = []
                if not body.get("found_on_chain"):
                    problems.append("the contract has no settlement with this commitment")
                if body.get("transaction") != "CONFIRMED":
                    problems.append(f"transaction: {body.get('transaction') or 'no receipt'}")
                if not body.get("commitment_matches_evidence"):
                    problems.append("the commitment does not match the recorded evidence")
                st.error("✕ Not verified: " + "; ".join(problems or ["amounts differ"]) + ".")
