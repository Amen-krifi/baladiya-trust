"""National Governance Dashboard (NATIONAL_ADMIN) and Regional Monitoring Center (REGIONAL_AUDITOR).

Every number comes from the backend: KPIs from /api/v1/stats/overview/ (computed and scoped on the server),
lists from the scoped REST resources. Nothing here is a hard-coded demo figure.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, nav, state
from dashboard.i18n import t
from dashboard.ui import charts, maps
from dashboard.ui import components as ui
from dashboard.ui import theme

CATEGORY = {"ROADS": "Routes", "LIGHTING": "Éclairage", "SCHOOLS": "Écoles", "WASTE": "Déchets",
            "WATER": "Eau", "GREEN_SPACES": "Espaces verts", "OTHER": "Autre"}
SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "WARNING": 2, "MEDIUM": 2, "LOW": 3, "INFO": 4}


def _context():
    u = state.user()
    return [f"{ui.e(u.get('username', ''))} · {ui.e(t('role_' + state.role()))}",
            f"{ui.e(u.get('governorate', ''))}"]


def _ratio(part, whole):
    return part / whole if part is not None and whole else None


def _kpis(k, national):
    tiles = []
    if national:
        tiles += [ui.kpi(t("governorates"), k.get("governorates"), "représentés", "◈", theme.NAVY),
                  ui.kpi(t("municipalities"), k.get("municipalities"), "actives", "⌂", theme.NAVY)]
    else:
        tiles += [ui.kpi(t("municipalities"), k.get("municipalities"), "dans votre périmètre", "⌂", theme.NAVY)]
    tiles += [
        ui.kpi(t("citizens"), k.get("citizens"), "comptes citoyens actifs", "☺", theme.TEAL),
        ui.kpi(t("budget"), data.compact(k.get("budget_tnd")), "budget municipal total", "▣", theme.GOLD, unit="TND"),
        ui.kpi(t("committed"), data.compact(k.get("committed_tnd")), "réservé + alloué", "▤", theme.BLUE, unit="TND",
               meter=_ratio(k.get("committed_tnd"), k.get("budget_tnd"))),
    ]
    row2 = [
        ui.kpi(t("disbursed"), data.compact(k.get("disbursed_tnd")), "payé", "✓", theme.GOOD, unit="TND",
               meter=_ratio(k.get("disbursed_tnd"), k.get("committed_tnd"))),
        ui.kpi(t("active_works"), k.get("active_projects"), f"{k.get('suspended_projects', '—')} suspendus", "⚒", theme.TEAL),
        ui.kpi(t("completed"), k.get("completed_projects"), "projets terminés", "✔", theme.GOOD),
        ui.kpi(t("critical_anomalies"), k.get("critical_anomalies"), f"{k.get('open_anomalies', '—')} ouvertes au total", "!",
               theme.CRITICAL),
        ui.kpi(t("pending_approvals"), k.get("pending_approvals"), "tranches + recommandations IA", "⚖", theme.WARNING),
    ]
    if not national:
        row2.append(ui.kpi(t("pending_inspections"), k.get("pending_inspections"), "à vérifier", "⌖", theme.VIOLET))
    ui.kpi_row(tiles)
    ui.kpi_row(row2)


# ------------------------------------------------------------------ alerts
def build_alerts(projects, anomalies, settlements, agent_runs, budgets):
    """One row per thing that needs attention (all from backend data)."""
    titles = state.names(projects)
    munis = state.names(state.load("municipalities"), value="name")
    out = []
    if not anomalies.empty:
        for a in anomalies[anomalies["review_status"].isin(["OPEN", "UNDER_REVIEW", "CONFIRMED_ANOMALY"])
                           & anomalies["severity"].isin(["CRITICAL", "HIGH"])].itertuples():
            funding = bool(getattr(a, "funding_round", None)) or "VOTE" in a.anomaly_type or "SYBIL" in a.anomaly_type
            out.append({"severity": a.severity, "date": a.detected_at, "municipality": munis.get(a.municipality, ""),
                        "project": titles.get(a.project, "—"),
                        "type": "Financement suspect" if funding else "Anomalie",
                        "description": f"{a.anomaly_type}: {a.explanation}", "status": a.review_status,
                        "page": "telemetry", "sel": {"anomaly_id": a.id}})
    if not projects.empty:
        for p in projects[projects["status"] == "SUSPENDED"].itertuples():
            out.append({"severity": "CRITICAL", "date": pd.NaT, "municipality": munis.get(p.municipality, ""),
                        "project": p.title, "type": "Projet gelé", "description": "Projet suspendu : paiements bloqués.",
                        "status": p.status, "page": "sites", "sel": {"project_id": p.id}})
        for p in projects.itertuples():
            for m in p.milestones or []:
                tr = m.get("tranche") or {}
                if tr.get("approval_status") == "PENDING_APPROVAL":
                    out.append({"severity": "WARNING", "date": pd.NaT, "municipality": munis.get(p.municipality, ""),
                                "project": p.title, "type": "Approbation requise",
                                "description": f"Tranche {m['sequence_number']} · {ui.money(tr.get('amount_tnd'))}",
                                "status": "PENDING_APPROVAL", "page": "approvals", "sel": {}})
    if not agent_runs.empty:
        for r in agent_runs[agent_runs["status"] == "WAITING_HUMAN"].itertuples():
            summary = (r.recommendation or {}).get("summary", "")
            out.append({"severity": "WARNING", "date": r.started_at, "municipality": munis.get(r.municipality, ""),
                        "project": "—", "type": "Recommandation IA à décider", "description": str(summary)[:200],
                        "status": r.status, "page": "ai", "sel": {"thread_id": r.thread_id}})
    if not settlements.empty:
        bad = settlements[settlements["status"].isin(["SETTLEMENT_FAILED", "SETTLEMENT_REVERTED", "CHAIN_UNAVAILABLE"])]
        for s in bad.itertuples():
            out.append({"severity": "CRITICAL", "date": s.created_at, "municipality": munis.get(s.municipality, ""),
                        "project": titles.get(s.project, ""), "type": "Échec de vérification blockchain",
                        "description": f"Règlement {s.status.replace('_', ' ').lower()}", "status": s.status,
                        "page": "chain", "sel": {}})
    if not budgets.empty:
        for b in budgets.itertuples():
            committed = (b.reserved_amount_tnd or 0) + (b.allocated_amount_tnd or 0)
            if b.total_amount_tnd and committed / b.total_amount_tnd >= 0.9:
                out.append({"severity": "WARNING" if committed <= b.total_amount_tnd else "CRITICAL", "date": pd.NaT,
                            "municipality": munis.get(b.municipality, ""), "project": "—", "type": "Budget",
                            "description": f"{committed / b.total_amount_tnd:.0%} de l'enveloppe {b.fiscal_year} engagée",
                            "status": "BUDGET_LIMIT", "page": None, "sel": {}})
    out.sort(key=lambda r: (SEV_ORDER.get(r["severity"], 5), -(r["date"].value if pd.notna(r["date"]) else 0)))
    return out


def alerts_panel(alerts, key, limit=12):
    ui.section(t("alerts"), f"{len(alerts)} éléments à traiter · les plus graves d'abord")
    if not alerts:
        ui.empty("✓", "Aucune alerte", "Rien ne demande votre attention pour le moment.")
        return
    kinds = ["Tous"] + sorted({a["type"] for a in alerts})
    pick = st.selectbox("Type d'alerte", kinds, key=f"{key}_kind")
    shown = [a for a in alerts if pick == "Tous" or a["type"] == pick][:limit]
    for i, a in enumerate(shown):
        sev = {"WARNING": "MEDIUM"}.get(a["severity"], a["severity"])
        when = data.time_ago(a["date"]) if pd.notna(a["date"]) else ""
        c1, c2 = st.columns([6, 1])
        with c1:
            ui.html(f'<div class="bt-card" style="margin-bottom:6px"><div class="bt-row"><div style="min-width:0">'
                    f'<div class="t">{ui.e(a["type"])} · {ui.e(a["project"])}</div>'
                    f'<div class="m">{ui.e(a["municipality"])} {("· " + ui.e(when)) if when else ""}</div></div>'
                    f'<div>{ui.severity_pill(sev)} {ui.status_pill(a["status"])}</div></div>'
                    f'<div class="d">{ui.e(a["description"])}</div></div>')
        with c2:
            if a["page"]:
                st.write("")
                nav.button(a["page"], "Ouvrir →", f"{key}_open_{i}", **a["sel"])


# ------------------------------------------------------------------ map
def municipality_map(stats_rows, projects, anomalies, key, height=480):
    m = maps.base_map()
    crit = anomalies[anomalies["severity"] == "CRITICAL"].groupby("project").size().to_dict() \
        if not anomalies.empty else {}
    opened = anomalies[anomalies["review_status"].isin(["OPEN", "UNDER_REVIEW"])].groupby("project").size().to_dict() \
        if not anomalies.empty else {}
    pts = []
    for r in stats_rows:
        if r.get("latitude") and r.get("longitude"):
            level = "critical" if r["critical_anomalies"] or r["suspended_projects"] else \
                "warning" if r["open_anomalies"] or r["pending_approvals"] else "normal"
            maps.add_point(m, r["latitude"], r["longitude"], level, r["municipality"], [
                (t("governorate"), r["governorate"]), (t("budget"), ui.money(r["budget_tnd"], 0)),
                (t("committed"), ui.money(r["committed_tnd"], 0)), (t("disbursed"), ui.money(r["disbursed_tnd"], 0)),
                ("Projets actifs", r["active_projects"]), ("Anomalies ouvertes", r["open_anomalies"])],
                icon="building")
            pts.append((r["latitude"], r["longitude"]))
    if not projects.empty:
        for p in projects.dropna(subset=["worksite_latitude", "worksite_longitude"]).itertuples():
            level = maps.project_level(p.status, crit.get(p.id, 0), opened.get(p.id, 0))
            progress = max([m_["completion_percentage"] for m_ in (p.milestones or [])] or [0])
            maps.add_point(m, p.worksite_latitude, p.worksite_longitude, level, p.title, [
                ("Statut", p.status), ("Entreprise", p.contractor_name),
                ("Contrat", ui.money(p.contract_value_tnd, 0)), ("Avancement max. jalon", f"{progress}%"),
                ("Anomalies ouvertes", opened.get(p.id, 0))], radius=7)
            pts.append((p.worksite_latitude, p.worksite_longitude))
    if pts:
        lats, lons = [float(a) for a, _ in pts], [float(b) for _, b in pts]
        m.fit_bounds([[min(lats) - 0.05, min(lons) - 0.05], [max(lats) + 0.05, max(lons) + 0.05]])
    maps.legend(m)
    maps.show(m, key=key, height=height)
    missing = sorted(f"{r['municipality']} ({r['governorate']})" for r in stats_rows
                     if not (r.get("latitude") and r.get("longitude")))
    if missing:  # say which communes are missing instead of dropping them silently
        with st.expander(f"{len(missing)} commune(s) sans coordonnées enregistrées : absentes de la carte"):
            st.caption(", ".join(missing))


# ------------------------------------------------------------------ pages
def _filters(st_rows, key):
    df = pd.DataFrame(st_rows)
    c1, c2, c3, c4 = st.columns(4)
    govs = ["Tous"] + sorted(df["governorate"].unique()) if not df.empty else ["Tous"]
    gov = c1.selectbox(t("governorate"), govs, key=f"{key}_gov")
    sub = df if gov == "Tous" or df.empty else df[df["governorate"] == gov]
    mlist = ["Toutes"] + sorted(sub["municipality"].unique()) if not sub.empty else ["Toutes"]
    muni = c2.selectbox(t("municipality"), mlist, key=f"{key}_muni")
    years = state.stats() or {}
    fy = c3.selectbox("Exercice", ["Tous"] + [str(y) for y in years.get("fiscal_years", [])], key=f"{key}_fy")
    pstat = c4.selectbox("Statut projet", ["Tous", "ACTIVE", "PLANNED", "SUSPENDED", "COMPLETED", "CANCELLED"],
                         key=f"{key}_ps")
    return gov, muni, (None if fy == "Tous" else fy), pstat


def render_national():
    ui.page_header(t("h_national"), t("s_national"), "NATIONAL_ADMIN", _context())
    base = state.stats()
    if base is None:
        return
    gov, muni, fy, pstat = _filters(base["municipalities"], "nat")
    s = state.stats(fy) if fy else base
    rows = [r for r in s["municipalities"] if (gov == "Tous" or r["governorate"] == gov)
            and (muni == "Toutes" or r["municipality"] == muni)]
    k = dict(s["kpis"])
    if gov != "Tous" or muni != "Toutes":  # recompute the per-municipality sums for the filter
        for f in ("budget_tnd", "committed_tnd", "disbursed_tnd", "active_projects", "completed_projects",
                  "suspended_projects", "critical_anomalies", "open_anomalies", "pending_approvals", "citizens"):
            k[f] = sum(r[f] for r in rows)
        k["municipalities"], k["governorates"] = len(rows), len({r["governorate"] for r in rows})
    _kpis(k, national=True)

    projects, anomalies = state.load("projects"), state.load("anomalies")
    ids = {r["municipality_id"] for r in rows}
    projects = projects[projects["municipality"].isin(ids)] if not projects.empty else projects
    if pstat != "Tous" and not projects.empty:
        projects = projects[projects["status"] == pstat]
    anomalies = anomalies[anomalies["municipality"].isin(ids)] if not anomalies.empty else anomalies

    tab_cmp, tab_map, tab_fin, tab_alert = st.tabs(["Comparaison des gouvernorats", t("map"), "Finances", t("alerts")])
    with tab_cmp:
        df = pd.DataFrame(rows)
        if df.empty:
            ui.empty("◈", "Aucune commune", "Aucune commune ne correspond aux filtres.")
        else:
            g = df.groupby("governorate").agg(budget=("budget_tnd", "sum"), committed=("committed_tnd", "sum"),
                                              disbursed=("disbursed_tnd", "sum"), active=("active_projects", "sum"),
                                              completed=("completed_projects", "sum"),
                                              critical=("critical_anomalies", "sum")).reset_index()
            fig = go.Figure()
            for col, name, color in (("budget", t("budget"), theme.NAVY), ("committed", t("committed"), theme.TEAL),
                                     ("disbursed", t("disbursed"), theme.GOLD)):
                fig.add_bar(x=g["governorate"], y=g[col], name=name, marker_color=color,
                            hovertemplate="%{x}<br>" + name + ": %{y:,.0f} TND<extra></extra>")
            fig.update_layout(barmode="group")
            charts.fmt_axis_tnd(fig, "y")
            charts.show(fig, 340, key="nat_cmp")
            fig2 = go.Figure()
            for col, name, color in (("active", "Projets actifs", theme.TEAL), ("completed", "Terminés", theme.GOOD),
                                     ("critical", "Anomalies critiques", theme.CRITICAL)):
                fig2.add_bar(x=g["governorate"], y=g[col], name=name, marker_color=color)
            fig2.update_layout(barmode="group")
            charts.show(fig2, 260, key="nat_cmp2")
            st.dataframe(g.rename(columns={"governorate": t("governorate"), "budget": "Budget (TND)",
                                           "committed": "Engagé (TND)", "disbursed": "Décaissé (TND)",
                                           "active": "Actifs", "completed": "Terminés", "critical": "Critiques"}),
                         hide_index=True, width="stretch")
    with tab_map:
        st.caption("Cliquez sur un marqueur : commune (icône) ou chantier (cercle).")
        municipality_map(rows, projects, anomalies, key="nat_map")
    with tab_fin:
        _finance(rows, s)
    with tab_alert:
        alerts = build_alerts(projects, anomalies, _scoped("settlements", ids), _scoped("agent", ids),
                              _scoped("budgets", ids))
        alerts_panel(alerts, "nat")


def _scoped(name, ids):
    df = state.load(name)
    return df[df["municipality"].isin(ids)] if not df.empty and "municipality" in df else df


def _finance(rows, s):
    df = pd.DataFrame(rows)
    c1, c2 = st.columns(2)
    with c1:
        ui.section("Budget par gouvernorat", "TND")
        if not df.empty:
            g = df.groupby("governorate")["budget_tnd"].sum().sort_values()
            fig = go.Figure(go.Bar(x=g.values, y=g.index, orientation="h", marker_color=theme.NAVY,
                                   hovertemplate="%{y}: %{x:,.3f} TND<extra></extra>"))
            charts.fmt_axis_tnd(fig)
            charts.show(fig, 280, key="fin_gov")
    with c2:
        ui.section("Répartition par catégorie", "valeur des contrats")
        cat = pd.DataFrame(s.get("budget_by_category", []))
        if cat.empty:
            ui.empty("▤", "Aucun contrat", "Aucun projet sous contrat.")
        else:
            fig = go.Figure(go.Pie(labels=[CATEGORY.get(c, c) for c in cat["category"]],
                                   values=cat["contract_value_tnd"], hole=0.55,
                                   hovertemplate="%{label}: %{value:,.0f} TND (%{percent})<extra></extra>"))
            charts.show(fig, 280, key="fin_cat")
    c3, c4 = st.columns(2)
    with c3:
        ui.section("Engagé vs disponible", "par commune")
        if not df.empty:
            free = (df["budget_tnd"] - df["committed_tnd"]).clip(lower=0)
            fig = go.Figure()
            fig.add_bar(y=df["municipality"], x=df["committed_tnd"], name=t("committed"), orientation="h",
                        marker_color=theme.TEAL)
            fig.add_bar(y=df["municipality"], x=free, name="Disponible", orientation="h", marker_color=theme.NEUTRAL)
            fig.update_layout(barmode="stack")
            charts.fmt_axis_tnd(fig)
            charts.show(fig, 60 + 34 * len(df), key="fin_free")
    with c4:
        ui.section("Décaissé vs engagé", "par commune")
        if not df.empty:
            fig = go.Figure()
            fig.add_bar(y=df["municipality"], x=df["disbursed_tnd"], name=t("disbursed"), orientation="h",
                        marker_color=theme.GOLD)
            fig.add_bar(y=df["municipality"], x=(df["committed_tnd"] - df["disbursed_tnd"]).clip(lower=0),
                        name="Engagé non payé", orientation="h", marker_color=theme.NEUTRAL)
            fig.update_layout(barmode="stack")
            charts.fmt_axis_tnd(fig)
            charts.show(fig, 60 + 34 * len(df), key="fin_paid")
    ui.section("Dépenses mensuelles", "règlements confirmés sur la blockchain")
    monthly = pd.DataFrame(s.get("monthly_settlements", []))
    if monthly.empty:
        ui.empty("▦", "Aucun règlement confirmé", "Les paiements confirmés apparaîtront ici mois par mois.")
    else:
        fig = go.Figure(go.Scatter(x=monthly["month"], y=monthly["settled_tnd"], mode="lines+markers",
                                   line=dict(color=theme.TEAL, width=3),
                                   hovertemplate="%{x}: %{y:,.3f} TND<extra></extra>"))
        charts.fmt_axis_tnd(fig, "y")
        charts.show(fig, 260, key="fin_month")


def render_regional():
    u = state.user()
    ui.page_header(t("h_regional"), t("s_regional"), f"{t('governorate')} · {u.get('governorate', '')}", _context())
    s = state.stats()
    if s is None:
        return
    rows = s["municipalities"]
    _kpis(s["kpis"], national=False)
    st.caption("Périmètre fixé par votre profil côté serveur : les données d'autres gouvernorats ou communes "
               "ne vous sont jamais envoyées.")
    projects, anomalies = state.load("projects"), state.load("anomalies")

    tab_m, tab_map, tab_a = st.tabs(["Communes", t("map"), t("alerts")])
    with tab_m:
        df = pd.DataFrame(rows)
        if df.empty:
            ui.empty("⌂", "Aucune commune", "Votre compte n'est rattaché à aucune commune active.")
        else:
            q = st.text_input(t("search"), key="reg_q", placeholder="Nom de commune")
            view = df[df["municipality"].str.contains(q.strip(), case=False)] if q.strip() else df
            view = view.assign(statut=view.apply(lambda r: "✕ Critique" if r["critical_anomalies"] or r["suspended_projects"]
                                                 else "! Attention" if r["open_anomalies"] or r["pending_approvals"]
                                                 else "✓ Normal", axis=1))
            st.dataframe(view[["municipality", "budget_tnd", "committed_tnd", "disbursed_tnd", "active_projects",
                               "completed_projects", "critical_anomalies", "statut"]], hide_index=True,
                         width="stretch", column_config={
                             "municipality": t("municipality"),
                             "budget_tnd": st.column_config.NumberColumn(t("budget"), format="%.3f TND"),
                             "committed_tnd": st.column_config.NumberColumn(t("committed"), format="%.3f TND"),
                             "disbursed_tnd": st.column_config.NumberColumn(t("disbursed"), format="%.3f TND"),
                             "active_projects": "Actifs", "completed_projects": "Terminés",
                             "critical_anomalies": "Critiques", "statut": t("status")})
            ui.section("Projets de la commune", "filtrer par catégorie et statut")
            if projects.empty:
                ui.empty("⚒", "Aucun projet", t("no_projects"))
            else:
                c1, c2 = st.columns(2)
                cats = ["Toutes"] + sorted(projects["category"].dropna().unique()) if "category" in projects else ["Toutes"]
                cat = c1.selectbox(t("category"), cats, key="reg_cat")
                stat = c2.selectbox(t("status"), ["Tous"] + sorted(projects["status"].unique()), key="reg_stat")
                pv = projects
                if cat != "Toutes" and "category" in pv:
                    pv = pv[pv["category"] == cat]
                if stat != "Tous":
                    pv = pv[pv["status"] == stat]
                for i, p in enumerate(pv.itertuples()):
                    c1, c2 = st.columns([6, 1])
                    c1.markdown(f"**{p.title}** · {ui.status_text(p.status)} · {ui.money(p.contract_value_tnd, 0)}")
                    with c2:
                        nav.button("sites", t("details"), f"reg_p_{i}", project_id=p.id)
    with tab_map:
        sev = st.multiselect("Afficher les chantiers", ["ACTIVE", "PLANNED", "SUSPENDED", "COMPLETED", "CANCELLED"],
                             default=["ACTIVE", "PLANNED", "SUSPENDED"], key="reg_map_f")
        only_anom = st.toggle("Seulement les chantiers avec anomalies ouvertes", key="reg_map_a")
        pv = projects[projects["status"].isin(sev)] if not projects.empty else projects
        if only_anom and not pv.empty and not anomalies.empty:
            open_ids = set(anomalies[anomalies["review_status"].isin(["OPEN", "UNDER_REVIEW"])]["project"])
            pv = pv[pv["id"].isin(open_ids)]
        municipality_map(rows, pv, anomalies, key="reg_map")
    with tab_a:
        ids = {r["municipality_id"] for r in rows}
        alerts_panel(build_alerts(projects, anomalies, _scoped("settlements", ids), _scoped("agent", ids),
                                  _scoped("budgets", ids)), "reg")
