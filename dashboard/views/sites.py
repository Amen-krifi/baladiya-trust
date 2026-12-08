"""Construction-site monitoring (auditors, admins): list, detail, tranches, inspections, anomalies.

Payments are never released from this page: approval and settlement go through the Approvals page,
i.e. the backend's human-approval and on-chain settlement workflow.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, nav, state
from dashboard.i18n import t
from dashboard.ui import charts, maps
from dashboard.ui import components as ui
from dashboard.ui import theme

# Person B's completion forecast (ml/forecast.py): status -> (French label, pill colour)
FORECAST_LABEL = {"COMPLETED": ("Terminé", "aqua"), "ON_TRACK": ("Dans les délais", "good"),
                  "AT_RISK": ("Risque de retard", "warning"), "LATE": ("En retard", "serious"),
                  "STALLED": ("À l'arrêt", "critical"), "NO_TARGET_DATE": ("Sans date cible", "neutral"),
                  "INSUFFICIENT_DATA": ("Données insuffisantes", "neutral")}


def _forecast(insp, target_end_date, project_id):
    """Advisory forecast from the project's inspections, or None if the ML module cannot run here."""
    try:
        from ml.forecast import ProgressForecaster

        return ProgressForecaster().forecast(
            pd.DataFrame({"captured_at": insp["captured_at"], "progress_pct": insp["progress_percentage"]}),
            target_end_date, project_id)
    except Exception:  # missing numpy / bad data: the chart still shows, without a projection
        return None


def _forecast_text(fc):
    """French wording of the forecast (ml/forecast.py writes its own explanation in English)."""
    s, pace, when = fc["status"], fc.get("pace_pct_per_week"), fc.get("predicted_completion_date")
    when_fr = pd.Timestamp(when).strftime("%d/%m/%Y") if when else "—"
    if s == "COMPLETED":
        return "Les travaux sont déclarés achevés à 100 %."
    if s == "INSUFFICIENT_DATA":
        return f"{fc.get('points_used') or 0} inspection(s) seulement : il en faut au moins 3 pour estimer un rythme."
    if s == "STALLED":
        return (f"Avancement bloqué à {fc['latest_progress_pct']:.0f} % sur les dernières inspections "
                f"({pace:.1f} points/semaine) : aucune date d'achèvement ne peut être projetée.")
    text = f"À {pace:.1f} points/semaine ({fc['latest_progress_pct']:.0f} % réalisés), fin estimée vers le {when_fr}"
    if s == "NO_TARGET_DATE":
        return text + " (aucune date cible pour comparer)."
    days = fc.get("days_late") or 0
    gap = f"{-days} jours d'avance" if days < 0 else ("dans les temps" if days == 0 else f"{days} jours de retard")
    target = pd.Timestamp(fc["target_end_date"]).strftime("%d/%m/%Y")
    return text + f", soit {gap} sur la date cible du {target}."


def _rows(projects, munis, anomalies):
    out = []
    for p in projects.itertuples():
        ms = p.milestones or []
        progress = sum(m["completion_percentage"] for m in ms) / len(ms) if ms else 0.0
        paid = sum(float((m.get("tranche") or {}).get("settled_amount_tnd") or 0) for m in ms)
        paid_pct = paid / p.contract_value_tnd * 100 if p.contract_value_tnd else 0.0
        open_an = int(((anomalies["project"] == p.id) & anomalies["review_status"].isin(["OPEN", "UNDER_REVIEW"])).sum()) \
            if not anomalies.empty else 0
        out.append({"id": p.id, "code": p.id[:8].upper(), "title": p.title, "municipality": munis.get(p.municipality, ""),
                    "contractor": p.contractor_name, "contract": p.contract_value_tnd, "progress": round(progress, 1),
                    "paid": paid, "paid_pct": round(paid_pct, 1), "lag": round(paid_pct - progress, 1),
                    "status": p.status, "open_anomalies": open_an})
    return pd.DataFrame(out)


def render():
    projects = state.load("projects")
    anomalies = state.load("anomalies")
    pid = nav.selected("project_id")
    if pid and not projects.empty and pid in set(projects["id"]):
        _detail(projects[projects["id"] == pid].iloc[0], anomalies)
        return
    ui.page_header(t("p_sites"), "Avancement physique, paiements, inspections et anomalies de chaque chantier.",
                   t("nav_monitoring"))
    if projects.empty:
        ui.empty("⚒", "Aucun chantier", t("no_projects"))
        return
    munis = state.names(state.load("municipalities"), value="name")
    df = _rows(projects, munis, anomalies)
    c1, c2, c3 = st.columns([1.5, 1, 1])
    q = c1.text_input(t("search"), placeholder="code, titre, entreprise…", key="sites_q")
    stat = c2.multiselect(t("status"), sorted(df["status"].unique()), key="sites_stat")
    lag_only = c3.toggle("Retard > 10 points", key="sites_lag",
                         help="Paiements en avance de plus de 10 points sur l'avancement physique.")
    view = df
    if q.strip():
        s = q.strip().lower()
        view = view[view.apply(lambda r: s in f"{r['code']} {r['title']} {r['contractor']}".lower(), axis=1)]
    if stat:
        view = view[view["status"].isin(stat)]
    if lag_only:
        view = view[view["lag"] > 10]
    ui.kpi_row([
        ui.kpi("Chantiers", len(view), f"{int((view['status'] == 'ACTIVE').sum())} actifs", "⚒", theme.NAVY),
        ui.kpi("Valeur des contrats", data.compact(view["contract"].sum()), "", "▣", theme.GOLD, unit="TND"),
        ui.kpi("Décaissé", data.compact(view["paid"].sum()), "règlements confirmés", "✓", theme.GOOD, unit="TND"),
        ui.kpi("En retard", int((view["lag"] > 10).sum()), "paiements > avancement", "!", theme.CRITICAL),
    ])
    st.dataframe(view.drop(columns=["id"]), hide_index=True, width="stretch", column_config={
        "code": "Code", "title": "Projet", "municipality": t("municipality"), "contractor": "Entreprise",
        "contract": st.column_config.NumberColumn("Contrat", format="%.3f TND"),
        "progress": st.column_config.ProgressColumn("Avancement", format="%.0f%%", min_value=0, max_value=100),
        "paid": st.column_config.NumberColumn(t("disbursed"), format="%.3f TND"),
        "paid_pct": st.column_config.NumberColumn("% payé", format="%.0f%%"),
        "lag": st.column_config.NumberColumn("Écart (pts)", help="% payé − % avancement", format="%+.0f"),
        "status": t("status"), "open_anomalies": "Anomalies"})
    labels = dict(zip(view["id"], view["code"] + " · " + view["title"]))
    if labels:
        c1, c2 = st.columns([4, 1])
        pick = c1.selectbox("Ouvrir un chantier", list(labels), format_func=labels.get, key="sites_pick")
        c2.write("")
        if c2.button(t("details"), key="sites_open", type="primary"):
            nav.go("sites", project_id=pick)


def _detail(p, anomalies):
    if st.button(t("back"), key="site_back"):
        nav.clear("project_id")
        st.rerun()
    munis = state.names(state.load("municipalities"), value="name")
    df = _rows(pd.DataFrame([p]), munis, anomalies).iloc[0]
    ui.page_header(p["title"], p["scope_summary"], f"{df['code']} · {munis.get(p['municipality'], '')}")
    ui.kpi_row([
        ui.kpi("Contrat", data.compact(p["contract_value_tnd"]), p["contractor_name"], "▣", theme.NAVY, unit="TND"),
        ui.kpi("Avancement physique", f"{df['progress']:.0f}", "moyenne des jalons", "⚒", theme.TEAL, unit="%",
               meter=df["progress"] / 100),
        ui.kpi("Décaissé", f"{df['paid_pct']:.0f}", ui.money(df["paid"], 0), "✓", theme.GOLD, unit="%",
               meter=df["paid_pct"] / 100),
        ui.kpi("Écart", f"{df['lag']:+.0f}", "points (payé − avancement)", "!",
               theme.CRITICAL if df["lag"] > 10 else theme.GOOD),
        ui.kpi(t("status"), ui.status_text(p["status"]), f"{df['open_anomalies']} anomalies ouvertes", "●", theme.VIOLET),
    ])
    tabs = st.tabs(["Tranches", "Avancement vs paiements", "Inspections", "Anomalies", "Localisation"])
    ms = sorted(p["milestones"] or [], key=lambda m: m["sequence_number"])
    with tabs[0]:
        rows = []
        for m in ms:
            tr = m.get("tranche") or {}
            rows.append({"n": m["sequence_number"], "jalon": m["title"], "montant": float(tr.get("amount_tnd") or 0),
                         "requis": m["completion_percentage"], "statut_jalon": m["status"],
                         "approbation": tr.get("approval_status", "—"), "paiement": tr.get("payment_status", "—"),
                         "approuvé": float(tr.get("approved_amount_tnd") or 0),
                         "réglé": float(tr.get("settled_amount_tnd") or 0),
                         "date": tr.get("approved_at") or ""})
        tdf = pd.DataFrame(rows)
        if tdf.empty:
            ui.empty("▤", "Aucune tranche", "Ce projet n'a pas encore de jalon payant.")
        else:
            frozen = p["status"] == "SUSPENDED"
            c = st.columns(4)
            c[0].metric("En attente", int((tdf["approbation"] == "PENDING_APPROVAL").sum()))
            c[1].metric("Réglées", int((tdf["paiement"] == "SETTLED").sum()))
            c[2].metric("Gelées", len(tdf[tdf["paiement"] != "SETTLED"]) if frozen else 0)
            c[3].metric("Reste à payer", ui.money(float(p["contract_value_tnd"]) - tdf["réglé"].sum(), 0))
            st.dataframe(tdf, hide_index=True, width="stretch", column_config={
                "n": "N°", "jalon": "Jalon", "montant": st.column_config.NumberColumn("Montant", format="%.3f TND"),
                "requis": st.column_config.NumberColumn("Avancement du jalon", format="%d%%"),
                "statut_jalon": "Vérification", "approbation": "Approbation", "paiement": "Paiement",
                "approuvé": st.column_config.NumberColumn("Approuvé", format="%.3f TND"),
                "réglé": st.column_config.NumberColumn("Réglé", format="%.3f TND"), "date": "Approuvé le"})
            st.caption("Les tranches sont approuvées puis réglées depuis la page Approbations : le serveur vérifie "
                       "le rôle, les preuves d'inspection et la confirmation blockchain.")
            nav.button("approvals", "Aller aux approbations →", "site_to_appr")
    with tabs[1]:
        insp = state.load("inspections")
        insp = insp[insp["project"] == p["id"]].sort_values("captured_at") if not insp.empty else insp
        fig = go.Figure()
        if not insp.empty:
            fig.add_scatter(x=insp["captured_at"], y=insp["progress_percentage"], mode="lines+markers",
                            name="Avancement mesuré (inspections)", line=dict(color=theme.TEAL, width=3))
        settled = state.load("settlements")
        settled = settled[(settled["project"] == p["id"]) & (settled["status"] == "SETTLEMENT_CONFIRMED")] \
            .sort_values("created_at") if not settled.empty else settled
        if not settled.empty and p["contract_value_tnd"]:
            cum = settled["approved_amount_tnd"].cumsum() / float(p["contract_value_tnd"]) * 100
            fig.add_scatter(x=settled["created_at"], y=cum, mode="lines+markers", line_shape="hv",
                            name="Payé cumulé (% du contrat)", line=dict(color=theme.GOLD, width=3))
        fc = _forecast(insp, p.get("target_end_date"), p["id"]) if not insp.empty else None
        if fc and fc["predicted_completion_date"] and fc["status"] != "COMPLETED":
            fig.add_scatter(x=[insp["captured_at"].iloc[-1], pd.Timestamp(fc["predicted_completion_date"])],
                            y=[fc["latest_progress_pct"], 100], mode="lines", name="Projection au rythme actuel",
                            line=dict(color=theme.WARNING, width=2, dash="dash"))
        if insp.empty and settled.empty:
            ui.empty("▦", "Pas encore de données", "Les inspections et règlements tracent ces courbes.")
        else:
            fig.update_layout(yaxis=dict(title="%", range=[0, 105]))
            charts.show(fig, 320, key="site_pv")
        if fc:
            ui.html(ui.card("Prévision d'achèvement", "ML · rythme linéaire des dernières inspections · indicatif, "
                            "ne bloque ni ne libère aucun paiement", _forecast_text(fc),
                            ui.pill(*FORECAST_LABEL.get(fc["status"], (fc["status"], "neutral")))))
    with tabs[2]:
        insp = state.load("inspections")
        insp = insp[insp["project"] == p["id"]] if not insp.empty else insp
        if insp.empty:
            ui.empty("⌖", "Aucune inspection", "Les rapports de terrain apparaîtront ici.")
        else:
            st.dataframe(insp[["captured_at", "progress_percentage", "within_worksite_radius", "distance_to_worksite_m",
                               "gps_accuracy_m", "source", "review_status", "evidence_hash"]], hide_index=True,
                         width="stretch", column_config={
                             "captured_at": st.column_config.DatetimeColumn("Prise le", format="DD/MM/YYYY HH:mm"),
                             "progress_percentage": "Avancement %", "within_worksite_radius": "Dans le périmètre",
                             "distance_to_worksite_m": st.column_config.NumberColumn("Distance", format="%.0f m"),
                             "gps_accuracy_m": st.column_config.NumberColumn("Précision GPS", format="± %.0f m"),
                             "source": "Source", "review_status": "Revue", "evidence_hash": "Empreinte"})
    with tabs[3]:
        an = anomalies[anomalies["project"] == p["id"]] if not anomalies.empty else anomalies
        if an.empty:
            ui.empty("✓", "Aucune anomalie", "Aucune anomalie détectée sur ce chantier.")
        else:
            for a in an.sort_values("detected_at", ascending=False).itertuples():
                c1, c2 = st.columns([6, 1])
                c1.markdown(f"{ui.SEVERITY.get(a.severity, (a.severity,))[0]} · **{a.anomaly_type}** · "
                            f"{ui.status_text(a.review_status)} · {data.time_ago(a.detected_at)}")
                with c2:
                    nav.button("telemetry", t("details"), f"site_an_{a.id}", anomaly_id=a.id)
    with tabs[4]:
        lat, lon = p["worksite_latitude"], p["worksite_longitude"]
        if pd.notna(lat) and pd.notna(lon):
            m = maps.base_map((float(lat), float(lon)), 15)
            maps.add_point(m, float(lat), float(lon), maps.project_level(p["status"], 0, df["open_anomalies"]),
                           p["title"], [("Rayon de géorepérage", f"{p['worksite_radius_meters']} m")], icon="wrench")
            maps.add_radius(m, float(lat), float(lon), p["worksite_radius_meters"])
            insp = state.load("inspections")
            insp = insp[insp["project"] == p["id"]] if not insp.empty else insp
            for i in insp.itertuples():
                maps.add_point(m, i.latitude, i.longitude, "normal" if i.within_worksite_radius else "warning",
                               f"Inspection {i.progress_percentage}%", [("Distance", f"{i.distance_to_worksite_m:.0f} m"),
                                                                         ("Revue", i.review_status)], radius=5)
            st.caption(f"Coordonnées : {float(lat):.5f}, {float(lon):.5f} · géorepérage {p['worksite_radius_meters']} m")
            maps.show(m, key=f"site_map_{p['id']}", height=420)
