"""Telemetry & anomalies (auditors, admins).

Telemetry here is what the platform really receives: geo-tagged inspection packets from the field
(REST and the gRPC stream of the simulator): progress %, distance to the worksite and GPS accuracy.
Moisture / flow / temperature / stock / light sensors are NOT connected to this platform: there is no
data source for them, so they are listed as unavailable instead of being drawn with invented values.

The ML classification is never changed here: a human records a review status, the backend keeps both.
"""

from datetime import datetime, timedelta, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, nav, state
from dashboard.i18n import t
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme

METRICS = {
    "PROGRESS": ("progress_percentage", "Avancement déclaré (%)"),
    "DISTANCE": ("distance_to_worksite_m", "Distance au chantier (m)"),
    "GPS_ACCURACY": ("gps_accuracy_m", "Précision GPS (± m)"),
}
NOT_CONNECTED = ["MOISTURE", "FLOW", "TEMP", "STOCK", "LUX"]
SEV = ["CRITICAL", "HIGH", "MEDIUM", "LOW"]
OPEN = ["OPEN", "UNDER_REVIEW"]


def render():
    aid = nav.selected("anomaly_id")
    anomalies = state.load("anomalies")
    if aid and not anomalies.empty and aid in set(anomalies["id"]):
        _anomaly_detail(anomalies[anomalies["id"] == aid].iloc[0])
        return
    ui.page_header(t("p_telemetry"), "Mesures reçues du terrain, détections du modèle et revue humaine.",
                   t("nav_monitoring"))
    tab_live, tab_an = st.tabs(["Mesures en direct", "Anomalies"])
    with tab_live:
        _filters_and_live()
    with tab_an:
        _anomaly_board(anomalies)


def _filters_and_live():
    projects = state.load("projects")
    munis = state.names(state.load("municipalities"), value="name")
    c1, c2, c3, c4 = st.columns(4)
    mopts = ["*"] + list(munis)
    muni = c1.selectbox(t("municipality"), mopts, format_func=lambda m: t("all") if m == "*" else munis[m], key="tel_muni")
    plist = projects if muni == "*" or projects.empty else projects[projects["municipality"] == muni]
    popts = ["*"] + (list(plist["id"]) if not plist.empty else [])
    ptitles = state.names(projects)
    site = c2.selectbox("Chantier", popts, format_func=lambda p: t("all") if p == "*" else ptitles.get(p, p), key="tel_site")
    metrics = c3.multiselect("Mesures", list(METRICS), default=list(METRICS), key="tel_metrics")
    days = c4.selectbox("Période", [1, 7, 30, 90, 365], index=2, format_func=lambda d: f"{d} jours", key="tel_days")
    sev = st.multiselect("Sévérité des anomalies affichées", SEV, default=SEV, key="tel_sev")
    live = st.toggle("Actualisation automatique (toutes les 15 s)", value=False, key="tel_live",
                     help="Interroge l'API à intervalle fixe ; désactivez-la pour éviter des requêtes inutiles.")
    st.caption("Capteurs non connectés à la plateforme (aucune source de données) : " + ", ".join(NOT_CONNECTED))
    _live_charts(muni, site, metrics, days, sev, live)


def _live_charts(muni, site, metrics, days, sev, live):
    (_draw_live if live else _draw_static)(muni, site, metrics, days, sev, live)


def _draw(muni, site, metrics, days, sev, live):
    if live:  # this fragment re-runs alone every 15 s: drop the cache once per tick, then read again
        state.refresh_data()
    insp = state.load("inspections")
    anomalies = state.load("anomalies")
    st.caption(f"{t('last_update')} : {datetime.now():%H:%M:%S}")
    if insp.empty:
        ui.empty("⌖", "Aucune mesure", "Les inspections du terrain apparaîtront ici.")
        return
    since = datetime.now(timezone.utc) - timedelta(days=days)
    insp = insp[insp["captured_at"] >= since]
    if muni != "*":
        insp = insp[insp["municipality"] == muni]
    if site != "*":
        insp = insp[insp["project"] == site]
    if insp.empty:
        ui.empty("⌖", "Aucune mesure sur cette période", "Élargissez la période ou changez de chantier.")
        return
    an = anomalies[anomalies["severity"].isin(sev)] if not anomalies.empty else anomalies
    flagged = set(an["inspection"].dropna()) if not an.empty and "inspection" in an else set()
    titles = state.names(state.load("projects"))
    for m in metrics:
        col, label = METRICS[m]
        ui.section(label, m)
        fig = go.Figure()
        for pid, g in insp.sort_values("captured_at").groupby("project"):
            fig.add_scatter(x=g["captured_at"], y=g[col], mode="lines+markers", name=titles.get(pid, pid[:8]),
                            hovertemplate="%{x|%d/%m %H:%M}<br>" + label + ": %{y}<extra>%{fullData.name}</extra>")
        hit = insp[insp["id"].isin(flagged)]
        if not hit.empty:
            sev_of = an.dropna(subset=["inspection"]).set_index("inspection")["severity"].to_dict()
            fig.add_scatter(x=hit["captured_at"], y=hit[col], mode="markers", name="Anomalie",
                            marker=dict(symbol="x", size=13, color=theme.CRITICAL, line=dict(width=2)),
                            text=[sev_of.get(i, "") for i in hit["id"]],
                            hovertemplate="Anomalie %{text}<br>%{x|%d/%m %H:%M}: %{y}<extra></extra>")
        charts.show(fig, 260, key=f"tel_{m}")


_draw_live = st.fragment(run_every=15)(_draw)
_draw_static = st.fragment(_draw)


def _anomaly_board(an):
    if an.empty:
        ui.empty("✓", "Aucune anomalie", "Rien n'a été détecté dans votre périmètre.")
        return
    unresolved = an[~an["review_status"].isin(["RESOLVED", "FALSE_POSITIVE"])]
    ui.kpi_row([
        ui.kpi("Total", len(an), "détectées", "Σ", theme.NAVY),
        ui.kpi("Critiques", int((an["severity"] == "CRITICAL").sum()), "", "✕", theme.CRITICAL),
        ui.kpi("Moyennes", int(an["severity"].isin(["HIGH", "MEDIUM"]).sum()), "haute + moyenne", "!", theme.WARNING),
        ui.kpi("Faibles", int((an["severity"] == "LOW").sum()), "", "•", theme.INK_3),
        ui.kpi("Résolues", int(an["review_status"].isin(["RESOLVED", "FALSE_POSITIVE"]).sum()), "", "✓", theme.GOOD),
        ui.kpi("Non résolues", len(unresolved), "", "○", theme.SERIOUS),
    ])
    titles = state.names(state.load("projects"))
    feats = an["features_summary"].apply(lambda f: f if isinstance(f, dict) else {})
    table = pd.DataFrame({
        "id": an["id"], "Détectée": an["detected_at"], "Chantier": an["project"].map(titles).fillna("Tour de financement"),
        "Type": an["anomaly_type"], "Sévérité": an["severity"], "Score IsolationForest": an["score"],
        "z-score robuste": feats.apply(lambda f: f.get("zscore")),
        "Retard (pts)": feats.apply(lambda f: f.get("lag_pp")),
        "Déficit prévu": "—", "Statut": an["review_status"]}).sort_values("Détectée", ascending=False)
    c1, c2 = st.columns(2)
    types = c1.multiselect("Type", sorted(an["anomaly_type"].unique()), key="an_types")
    stats = c2.multiselect(t("status"), sorted(an["review_status"].unique()), key="an_stats")
    if types:
        table = table[table["Type"].isin(types)]
    if stats:
        table = table[table["Statut"].isin(stats)]
    st.dataframe(table.drop(columns=["id"]), hide_index=True, width="stretch", column_config={
        "Détectée": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm"),
        "Score IsolationForest": st.column_config.NumberColumn(format="%.3f")})
    st.caption("« Déficit prévu » : le détecteur actuel ne produit pas de prévision ; la colonne reste vide plutôt "
               "que d'afficher une valeur inventée.")
    labels = {r.id: f"{r.Type} · {r.Chantier} · {r.Sévérité}" for r in table.itertuples()}
    if labels:
        c1, c2 = st.columns([4, 1])
        pick = c1.selectbox("Ouvrir une anomalie", list(labels), format_func=labels.get, key="an_pick")
        c2.write("")
        if c2.button(t("details"), key="an_open", type="primary"):
            nav.go("telemetry", anomaly_id=pick)


def _anomaly_detail(a):
    if st.button(t("back"), key="an_back"):
        nav.clear("anomaly_id")
        st.rerun()
    state.show_flash()
    titles = state.names(state.load("projects"))
    f = a["features_summary"] if isinstance(a["features_summary"], dict) else {}
    ui.page_header(a["anomaly_type"].replace("_", " ").title(), a["explanation"],
                   f"{titles.get(a['project'], 'Tour de financement')} · {data.time_ago(a['detected_at'])}")
    ui.html(f"<div>{ui.severity_pill(a['severity'])} {ui.status_pill(a['review_status'])}</div>")
    c1, c2 = st.columns([1.3, 1], gap="large")
    with c1:
        ui.section("Mesures d'origine", "inspections du chantier ; ✕ = l'inspection signalée")
        insp = state.load("inspections")
        insp = insp[insp["project"] == a["project"]].sort_values("captured_at") if not insp.empty else insp
        if insp.empty:
            st.caption("Aucune inspection liée.")
        else:
            fig = go.Figure()
            fig.add_scatter(x=insp["captured_at"], y=insp["progress_percentage"], mode="lines+markers",
                            name="Avancement déclaré", line=dict(color=theme.TEAL, width=3))
            if f.get("paid_pct") is not None:
                fig.add_hline(y=f["paid_pct"], line_dash="dash", line_color=theme.GOLD,
                              annotation_text=f"payé {f['paid_pct']:.0f}% (attendu : avancement ≥ payé)")
            hit = insp[insp["id"] == a.get("inspection")]
            if not hit.empty:
                fig.add_scatter(x=hit["captured_at"], y=hit["progress_percentage"], mode="markers", name="Signalée",
                                marker=dict(symbol="x", size=15, color=theme.CRITICAL, line=dict(width=3)))
            fig.update_layout(yaxis=dict(range=[0, 105], title="%"))
            charts.show(fig, 300, key="an_detail_chart")
            st.dataframe(insp.tail(8)[["captured_at", "progress_percentage", "distance_to_worksite_m", "gps_accuracy_m",
                                       "review_status"]], hide_index=True, width="stretch")
        ui.section("Écart détecté", "")
        if f:
            st.markdown(f"- Avancement **{f.get('progress_pct', '—')}%** contre **{f.get('paid_pct', '—')}%** payé "
                        f"(écart **{f.get('lag_pp', '—')}** points)\n- Variation d'avancement : {f.get('progress_delta_pp', '—')} pts · "
                        f"z-score robuste **{f.get('zscore', '—')}**\n- Distance / rayon : {f.get('distance_ratio', '—')} · "
                        f"précision GPS ± {f.get('gps_accuracy_m', '—')} m")
        else:
            st.caption("Le détecteur n'a pas fourni de résumé de caractéristiques.")
    with c2:
        ui.section("Modèle", "")
        st.markdown(f"**{a['detector_name']}** version `{a['detector_version']}` · score **{float(a['score']):.3f}**"
                    + (f" · détecteurs déclenchés : {', '.join(f.get('detectors_fired', []))}" if f.get("detectors_fired") else ""))
        ui.section("Recommandation de l'agent IA", "consultative")
        runs = state.load("agent")
        runs = runs[runs["target_id"] == a["project"]].sort_values("started_at", ascending=False) if not runs.empty and a["project"] else runs.iloc[0:0]
        if runs.empty:
            st.caption("Aucune analyse IA pour ce chantier.")
        else:
            rec = runs.iloc[0]["recommendation"] or {}
            st.markdown(f"{rec.get('summary', '—')}  \n*verdict : {rec.get('verdict', '—')} · confiance "
                        f"{float(rec.get('confidence', 0) or 0) * 100:.0f}%*")
        ui.section("Historique de résolution", "")
        appr = state.load("approvals")
        hist = appr[(appr["target_type"] == "ANOMALY") & (appr["target_id"] == a["id"])] if not appr.empty else appr
        if hist.empty:
            st.caption(f"Statut actuel : {ui.status_text(a['review_status'])}. Les revues sont enregistrées dans le journal d'audit.")
        else:
            ui.timeline([(h.decision, f"{h.reason} · {h.created_at:%d/%m/%Y}", theme.TEAL, "•") for h in hist.itertuples()])
        ui.section("Actions", "enregistrées à votre nom")
        cols = st.columns(2)
        for i, (decision, label) in enumerate((("UNDER_REVIEW", "En examen"), ("CONFIRMED_ANOMALY", "Confirmer"),
                                               ("FALSE_POSITIVE", "Faux positif"), ("RESOLVED", "Résolue"))):
            if cols[i % 2].button(label, key=f"and_{decision}", disabled=a["review_status"] == decision,
                                  width="stretch"):
                ok, body = state.act("POST", f"/api/v1/anomalies/{a['id']}/review/", {"review_status": decision})
                state.flash("success" if ok else "error", f"Revue enregistrée : {label}." if ok else f"Refusé : {body}")
                st.rerun()
        if a["project"] and isinstance(a["project"], str):
            if st.button("⚡ Déclencher un audit IA urgent", key="an_audit", type="primary", width="stretch"):
                with st.spinner("L'agent analyse le chantier…"):
                    ok, body = state.act("POST", "/api/v1/agent/run/",
                                         {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": a["project"]})
                state.flash("success" if ok else "error",
                            f"Audit lancé : {body.get('status')} · fil {body.get('thread_id')}" if ok else f"Refusé : {body}")
                st.rerun()
