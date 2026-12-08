"""Quadratic funding administration (auditors, admins).

Official numbers are computed by the backend (Person B's QuadraticFundingMath skill, re-checked by
record_qf_allocations). The dashboard only displays them, and asks for confirmation before triggering
the calculation or the agent workflow.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import nav, state
from dashboard.i18n import t
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme


def render():
    ui.page_header(t("p_qf"), "Tours, contributions, contreparties, risques de type Sybil et règlement.", t("nav_decisions"))
    state.show_flash()
    rounds = state.load("rounds")
    if rounds.empty:
        ui.empty("⚖", "Aucun tour de financement", "")
        return
    munis = state.load("municipalities")
    mname = dict(zip(munis["id"], munis["name"])) if not munis.empty else {}
    mgov = dict(zip(munis["id"], munis["governorate"])) if not munis.empty else {}
    props = state.load("proposals")
    contribs = state.load("contributions")
    table = rounds.assign(
        Commune=rounds["municipality"].map(mname), Gouvernorat=rounds["municipality"].map(mgov),
        Mode=rounds["formula_version"] if "formula_version" in rounds else "qf_standard_v1",
        Propositions=rounds["id"].map(props.groupby("funding_round").size() if not props.empty else {}).fillna(0).astype(int),
        Contributeurs=rounds["id"].map(contribs.groupby("funding_round")["participant"].nunique()
                                       if not contribs.empty else {}).fillna(0).astype(int))
    ui.section("Tours de financement", "")
    st.dataframe(table[["title", "Commune", "Gouvernorat", "matching_pool_tnd", "Mode", "starts_at", "ends_at",
                        "Propositions", "Contributeurs", "status"]], hide_index=True, width="stretch",
                 column_config={"title": "Tour",
                                "matching_pool_tnd": st.column_config.NumberColumn("Contrepartie", format="%.3f TND"),
                                "starts_at": st.column_config.DatetimeColumn("Ouverture", format="DD/MM/YYYY"),
                                "ends_at": st.column_config.DatetimeColumn("Clôture", format="DD/MM/YYYY"),
                                "status": t("status")})
    st.caption("Racine de Merkle des résidents : non utilisée dans cette version (les attestations sont des "
               "engagements individuels vérifiés par le contrat).")
    labels = {r.id: f"{r.title} · {mname.get(r.municipality, '')} · {r.status}" for r in rounds.itertuples()}
    rid = st.selectbox("Tour à examiner", list(labels), format_func=labels.get, key="qfa_round")
    rnd = rounds[rounds["id"] == rid].iloc[0]
    ok, summ = state.get(f"/api/v1/funding-rounds/{rid}/summary/")
    if not ok:
        st.error(summ)
        return
    rows = pd.DataFrame(summ["proposals"])
    tabs = st.tabs(["Répartition", "Risques Sybil", "Contributions rejetées", "Calcul & règlement", "Rapport"])
    with tabs[0]:
        if rows.empty:
            ui.empty("✎", "Aucune proposition", "")
        else:
            for c in ("contributions_tnd", "estimated_matching_tnd"):
                rows[c] = pd.to_numeric(rows[c])
            rows["allocated"] = pd.to_numeric(rows["allocated_matching_tnd"])
            match = rows["allocated"].where(rows["allocated"].notna(), rows["estimated_matching_tnd"])
            fig = go.Figure()
            fig.add_bar(x=rows["title"], y=rows["contributions_tnd"], name="Contributions citoyennes", marker_color=theme.TEAL)
            fig.add_bar(x=rows["title"], y=match, name="Contrepartie " + ("calculée" if summ["calculated"] else "estimée"),
                        marker_color=theme.GOLD)
            fig.update_layout(barmode="stack")
            charts.fmt_axis_tnd(fig, "y")
            charts.show(fig, 340, key="qfa_stack")
            fig2 = go.Figure(go.Bar(x=rows["title"], y=rows["contributors"], marker_color=theme.NAVY,
                                    hovertemplate="%{x}: %{y} contributeurs<extra></extra>"))
            charts.show(fig2, 220, key="qfa_n")
            st.dataframe(rows.assign(final=rows["contributions_tnd"] + match.fillna(0))[
                ["title", "status", "contributors", "contributions_tnd", "estimated_matching_tnd", "allocated", "final"]],
                hide_index=True, width="stretch", column_config={
                    "title": "Proposition", "status": t("status"), "contributors": "Contributeurs",
                    "contributions_tnd": st.column_config.NumberColumn("Contributions", format="%.3f TND"),
                    "estimated_matching_tnd": st.column_config.NumberColumn("Estimation", format="%.3f TND"),
                    "allocated": st.column_config.NumberColumn("Contrepartie officielle", format="%.3f TND"),
                    "final": st.column_config.NumberColumn("Allocation finale", format="%.3f TND")})
    with tabs[1]:
        flags = pd.DataFrame(summ.get("risk_flags", []))
        if flags.empty:
            ui.empty("✓", "Aucun signalement", "Aucune anomalie de vote n'a été détectée sur ce tour.")
        else:
            flags["score"] = pd.to_numeric(flags["score"])
            ui.kpi_row([ui.kpi("Signalements", len(flags), "", "!", theme.WARNING),
                        ui.kpi("Score de risque max.", f"{flags['score'].max():.2f}", "IsolationForest", "▲", theme.CRITICAL),
                        ui.kpi("En investigation", int(flags["review_status"].isin(["OPEN", "UNDER_REVIEW"]).sum()), "",
                               "⌕", theme.NAVY)])
            st.dataframe(flags, hide_index=True, width="stretch")
            st.caption("Aucune identité de résident n'est affichée : seuls des agrégats et des scores.")
    with tabs[2]:
        rej = pd.DataFrame(summ.get("rejected", []))
        if rej.empty:
            ui.empty("✓", "Aucune contribution rejetée", "")
        else:
            titles = dict(zip(rows["proposal_id"], rows["title"])) if not rows.empty else {}
            rej["proposition"] = rej.get("proposal_id", pd.Series(dtype=str)).map(titles)
            st.dataframe(rej.drop(columns=[c for c in ("proposal_id",) if c in rej]), hide_index=True,
                         width="stretch")
    with tabs[3]:
        st.markdown(f"Statut du tour : **{rnd['status']}** · contrepartie **{ui.money(rnd['matching_pool_tnd'])}**")
        ok_calc = rnd["status"] in ("OPEN", "CLOSED", "CALCULATED")
        c1, c2 = st.columns(2)
        with c1:
            ui.section("Calcul officiel", "moteur QuadraticFundingMath")
            confirm = st.checkbox("Je confirme le calcul (le résultat est enregistré à mon nom).", key="qfa_ok",
                                  disabled=not ok_calc)
            if st.button("Calculer le financement quadratique", type="primary", disabled=not (ok_calc and confirm),
                         key="qfa_calc"):
                ok, body = state.act("POST", f"/api/v1/funding-rounds/{rid}/calculate-qf/")
                state.flash("success" if ok else "error",
                            f"Calcul enregistré : {body['n_accepted']} contributions retenues, "
                            f"{ui.money(body['total_allocated_tnd'])} attribués." if ok else f"Refusé : {body}")
                st.rerun()
        with c2:
            ui.section("Workflow de l'agent", "analyse + recommandation, puis décision humaine")
            confirm2 = st.checkbox("Je confirme le lancement de l'agent sur ce tour.", key="qfa_ok2")
            if st.button("Lancer le workflow d'allocation", disabled=not confirm2, key="qfa_agent"):
                with st.spinner("L'agent analyse le tour…"):
                    ok, body = state.act("POST", "/api/v1/agent/run/", {"trigger_type": "FUNDING_ROUND_CLOSED",
                                                                       "target_id": rid})
                state.flash("success" if ok else "error",
                            f"Workflow lancé : {body.get('status')} · fil {body.get('thread_id')}" if ok else f"Refusé : {body}")
                st.rerun()
        runs = state.load("agent")
        mine = runs[runs["target_id"] == rid] if not runs.empty else runs
        if not mine.empty:
            last = mine.sort_values("started_at").iloc[-1]
            st.markdown(f"Dernière exécution de l'agent : **{last['status']}** · fil `{last['thread_id']}`")
            nav.button("ai", "Inspecter l'exécution →", "qfa_trace", thread_id=last["thread_id"])
        st.caption("Le règlement des montants passe par les tranches des projets (page Approbations) puis par le "
                   "contrat ; leurs reçus se vérifient sur la page Transparence blockchain.")
    with tabs[4]:
        if rows.empty:
            st.caption("Rien à exporter.")
        else:
            from dashboard.views import reports

            reports.download_buttons(f"rapport_qf_{rnd['title']}", {
                "Tour": pd.DataFrame([{"tour": rnd["title"], "commune": mname.get(rnd["municipality"]),
                                       "contrepartie_tnd": rnd["matching_pool_tnd"], "statut": rnd["status"],
                                       "contributeurs": summ["contributors"], "calculé": summ["calculated"]}]),
                "Allocations": rows.drop(columns=["proposal_id"], errors="ignore"),
                "Risques": pd.DataFrame(summ.get("risk_flags", [])),
                "Rejets": pd.DataFrame(summ.get("rejected", []))}, title=f"Financement quadratique · {rnd['title']}",
                key="qfa_rep")
