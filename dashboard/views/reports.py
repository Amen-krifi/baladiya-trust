"""Reports & exports. Data = what this account may read from the backend (permissions apply as usual).

Formats: CSV (one table), Excel (one sheet per table), PDF (title, date, filters, KPI summary, charts and
tables, source note) built with matplotlib, which the project already depends on.
"""

import io
from datetime import date, datetime, timedelta, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from dashboard import state  # noqa: E402
from dashboard.i18n import t  # noqa: E402
from dashboard.ui import components as ui  # noqa: E402

NAVY, TEAL, GOLD = "#17324D", "#1F7A78", "#C7A45D"
SOURCE = "Source : API Baladiya-Trust (REST /api/v1), données limitées au périmètre du compte connecté."


def _clean(df):
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.tz_localize(None) if getattr(out[c].dt, "tz", None) is not None else out[c]
        elif out[c].map(lambda v: isinstance(v, (dict, list))).any():
            out[c] = out[c].map(lambda v: str(v) if isinstance(v, (dict, list)) else v)
    return out


def to_excel(sheets):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter") as xw:
        for name, df in sheets.items():
            _clean(df if not df.empty else pd.DataFrame({"info": ["aucune donnée"]})).to_excel(
                xw, sheet_name=name[:31], index=False)
    return buf.getvalue()


def to_pdf(title, sheets, filters=None, kpis=None, chart=None):
    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(0.08, 0.93, "BALADIYA-TRUST", color=GOLD, fontsize=11, weight="bold")
        fig.text(0.08, 0.89, title, color=NAVY, fontsize=18, weight="bold", wrap=True)
        fig.text(0.08, 0.86, f"Généré le {datetime.now():%d/%m/%Y %H:%M} par {state.user().get('username', '')}",
                 color="#718096", fontsize=9)
        y = 0.81
        for k, v in (filters or {}).items():
            fig.text(0.08, y, f"{k} : {v}", fontsize=9, color="#263238")
            y -= 0.022
        y -= 0.02
        if kpis:
            fig.text(0.08, y, "Indicateurs clés", fontsize=12, color=NAVY, weight="bold")
            y -= 0.03
            for k, v in kpis.items():
                fig.text(0.1, y, f"• {k} : {v}", fontsize=10, color="#263238")
                y -= 0.024
        if chart is not None:
            labels, values, name = chart
            ax = fig.add_axes([0.1, 0.12, 0.8, max(0.1, y - 0.2)])
            ax.barh([str(x)[:30] for x in labels], values, color=TEAL)
            ax.set_title(name, fontsize=10, color=NAVY)
            ax.tick_params(labelsize=7)
            ax.invert_yaxis()
        fig.text(0.08, 0.04, SOURCE, fontsize=7, color="#718096")
        pdf.savefig(fig)
        plt.close(fig)
        for name, df in sheets.items():
            df = _clean(df)
            for start in range(0, max(len(df), 1), 30):
                part = df.iloc[start:start + 30]
                fig, ax = plt.subplots(figsize=(11.69, 8.27))
                ax.axis("off")
                ax.set_title(f"{name}" + (f" (suite {start + 1}–)" if start else ""), color=NAVY, fontsize=12, loc="left")
                if part.empty:
                    ax.text(0, 0.9, "Aucune donnée.", fontsize=10)
                else:
                    cols = list(part.columns)[:9]
                    cells = [[str(v)[:28] for v in r] for r in part[cols].itertuples(index=False)]
                    tbl = ax.table(cellText=cells, colLabels=[str(c)[:20] for c in cols], loc="upper left",
                                   cellLoc="left")
                    tbl.auto_set_font_size(False)
                    tbl.set_fontsize(7)
                    tbl.scale(1, 1.25)
                    for (r, _), cell in tbl.get_celld().items():
                        if r == 0:
                            cell.set_facecolor(NAVY)
                            cell.set_text_props(color="white", weight="bold")
                    if len(df.columns) > 9:
                        ax.text(0, -0.02, f"{len(df.columns) - 9} colonne(s) de plus dans l'export Excel.", fontsize=7,
                                transform=ax.transAxes)
                fig.text(0.02, 0.02, SOURCE, fontsize=7, color="#718096")
                pdf.savefig(fig)
                plt.close(fig)
    return buf.getvalue()


def download_buttons(basename, sheets, title, key, filters=None, kpis=None, chart=None):
    base = "".join(c if c.isalnum() or c in "-_" else "_" for c in basename)[:60]
    first = next(iter(sheets))
    c1, c2, c3 = st.columns(3)
    pick = first
    if len(sheets) > 1:
        pick = c1.selectbox("Table CSV", list(sheets), key=f"{key}_csv_pick")
    c1.download_button("⬇ CSV", _clean(sheets[pick]).to_csv(index=False).encode("utf-8-sig"),
                       f"{base}_{pick}.csv", "text/csv", key=f"{key}_csv", width="stretch")
    c2.download_button("⬇ Excel", to_excel(sheets), f"{base}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"{key}_xlsx",
                       width="stretch")
    if c3.button("Préparer le PDF", key=f"{key}_pdfprep", width="stretch"):
        st.session_state[f"{key}_pdf"] = to_pdf(title, sheets, filters, kpis, chart)
    if st.session_state.get(f"{key}_pdf"):
        c3.download_button("⬇ PDF", st.session_state[f"{key}_pdf"], f"{base}.pdf", "application/pdf",
                           key=f"{key}_pdfdl", width="stretch")


CATEGORIES = {
    "national": "Budget national", "regional": "Budget régional", "municipality": "Performance des communes",
    "construction": "Avancement des chantiers", "anomaly": "Anomalies", "qf": "Financement quadratique",
    "ai": "Exécutions de l'IA", "chain": "Vérification blockchain",
}


def render():
    ui.page_header(t("p_reports"), "Rapports générés à partir des données réelles de votre périmètre.", t("nav_admin"))
    allowed = dict(CATEGORIES)
    if state.role() != "NATIONAL_ADMIN":
        allowed.pop("national")
    c1, c2 = st.columns([1.2, 1])
    cat = c1.selectbox("Catégorie de rapport", list(allowed), format_func=allowed.get, key="rep_cat")
    today = date.today()
    period = c2.date_input("Période", (today - timedelta(days=365), today), key="rep_period")
    start, end = (period if isinstance(period, tuple) and len(period) == 2 else (today - timedelta(days=365), today))
    s0 = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    s1 = datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc)
    munis = state.load("municipalities")
    c3, c4, c5 = st.columns(3)
    govs = ["Tous"] + sorted(munis["governorate"].unique()) if not munis.empty else ["Tous"]
    gov = c3.selectbox(t("governorate"), govs, key="rep_gov")
    msub = munis if gov == "Tous" or munis.empty else munis[munis["governorate"] == gov]
    mopts = {"*": "Toutes", **dict(zip(msub["id"], msub["name"]))} if not msub.empty else {"*": "Toutes"}
    muni = c4.selectbox(t("municipality"), list(mopts), format_func=mopts.get, key="rep_muni")
    projects = state.load("projects")
    ids = set(msub["id"]) if muni == "*" else {muni}
    pscope = projects[projects["municipality"].isin(ids)] if not projects.empty else projects
    popts = {"*": "Tous", **dict(zip(pscope["id"], pscope["title"]))} if not pscope.empty else {"*": "Tous"}
    proj = c5.selectbox("Projet", list(popts), format_func=popts.get, key="rep_proj")
    filters = {"Catégorie": allowed[cat], "Période": f"{start:%d/%m/%Y} – {end:%d/%m/%Y}", t("governorate"): gov,
               t("municipality"): mopts[muni], "Projet": popts[proj]}

    def scope(df, date_col=None):
        if df.empty:
            return df
        if "municipality" in df:
            df = df[df["municipality"].isin(ids)]
        if proj != "*" and "project" in df:
            df = df[df["project"] == proj]
        if date_col and date_col in df:
            df = df[(df[date_col] >= s0) & (df[date_col] <= s1)]
        return df

    sheets, kpis, chart = _build(cat, scope, ids, proj, pscope, munis)
    if sheets is None:
        return
    st.caption(" · ".join(f"{k} : {v}" for k, v in filters.items()))
    if kpis:
        ui.kpi_row([ui.kpi(k, v, "", "•", "#1F7A78") for k, v in list(kpis.items())[:6]])
    for name, df in sheets.items():
        with st.expander(f"{name} ({len(df)} lignes)", expanded=name == next(iter(sheets))):
            st.dataframe(_clean(df), hide_index=True, width="stretch")
    download_buttons(f"baladiya_{cat}_{date.today():%Y%m%d}", sheets, f"Rapport · {allowed[cat]}", "rep",
                     filters, kpis, chart)


def _build(cat, scope, ids, proj, pscope, munis):
    if cat in ("national", "regional", "municipality"):
        s = state.stats()
        if s is None:
            return None, None, None
        rows = pd.DataFrame([r for r in s["municipalities"] if r["municipality_id"] in ids])
        if rows.empty:
            st.info("Aucune donnée pour ces filtres.")
            return None, None, None
        rows = rows.drop(columns=["municipality_id", "latitude", "longitude"], errors="ignore")
        kpis = {"Communes": len(rows), "Budget": ui.money(rows["budget_tnd"].sum(), 0),
                "Engagé": ui.money(rows["committed_tnd"].sum(), 0), "Décaissé": ui.money(rows["disbursed_tnd"].sum(), 0),
                "Chantiers actifs": int(rows["active_projects"].sum()),
                "Anomalies critiques": int(rows["critical_anomalies"].sum())}
        sheets = {"Communes": rows}
        if cat != "municipality":
            sheets["Gouvernorats"] = rows.groupby("governorate")[["budget_tnd", "committed_tnd", "disbursed_tnd",
                                                                  "active_projects", "critical_anomalies"]].sum().reset_index()
        return sheets, kpis, (rows["municipality"], rows["budget_tnd"], "Budget par commune (TND)")
    if cat == "construction":
        from dashboard.views.sites import _rows

        an = state.load("anomalies")
        pv = pscope if proj == "*" else pscope[pscope["id"] == proj]
        rows = _rows(pv, dict(zip(munis["id"], munis["name"])), an) if not pv.empty else pd.DataFrame()
        if rows.empty:
            st.info("Aucun chantier pour ces filtres.")
            return None, None, None
        kpis = {"Chantiers": len(rows), "Avancement moyen": f"{rows['progress'].mean():.0f}%",
                "Payé": ui.money(rows["paid"].sum(), 0), "En retard (> 10 pts)": int((rows["lag"] > 10).sum())}
        return {"Chantiers": rows.drop(columns=["id"])}, kpis, (rows["title"], rows["progress"], "Avancement (%)")
    if cat == "anomaly":
        an = scope(state.load("anomalies"), "detected_at")
        if an.empty:
            st.info("Aucune anomalie pour ces filtres.")
            return None, None, None
        an = an.drop(columns=["features_summary"], errors="ignore")
        by = an.groupby("anomaly_type").size()
        return ({"Anomalies": an}, {"Total": len(an), "Critiques": int((an["severity"] == "CRITICAL").sum()),
                                    "Ouvertes": int(an["review_status"].isin(["OPEN", "UNDER_REVIEW"]).sum())},
                (by.index, by.values, "Anomalies par type"))
    if cat == "qf":
        rounds = scope(state.load("rounds"))
        if rounds.empty:
            st.info("Aucun tour pour ces filtres.")
            return None, None, None
        allocs = []
        for r in rounds.itertuples():
            ok, summ = state.get(f"/api/v1/funding-rounds/{r.id}/summary/")
            if ok:
                for p in summ["proposals"]:
                    allocs.append({"tour": r.title, **{k: v for k, v in p.items() if k != "proposal_id"}})
        al = pd.DataFrame(allocs)
        contribs = state.load("contributions")
        contribs = contribs[contribs["funding_round"].isin(set(rounds["id"]))] if not contribs.empty else contribs
        return ({"Tours": rounds, "Allocations": al,
                 "Contributions": contribs.drop(columns=["participant", "idempotency_key", "credential_ref"], errors="ignore")},
                {"Tours": len(rounds), "Contributions": len(contribs)}, None)
    if cat == "ai":
        runs = scope(state.load("agent"), "started_at")
        if runs.empty:
            st.info("Aucune exécution pour ces filtres.")
            return None, None, None
        rec = runs["recommendation"].apply(lambda r: r if isinstance(r, dict) else {})
        flat = runs.drop(columns=["steps", "recommendation"], errors="ignore").assign(
            recommandation=rec.apply(lambda r: r.get("summary", "")), confiance=rec.apply(lambda r: r.get("confidence")))
        by = runs.groupby("status").size()
        return {"Exécutions": flat}, {"Exécutions": len(runs), "En attente humaine": int((runs["status"] == "WAITING_HUMAN").sum()),
                                      "Échecs": int((runs["status"] == "FAILED").sum())}, (by.index, by.values, "Par statut")
    if cat == "chain":
        sets = scope(state.load("settlements"), "created_at")
        if sets.empty:
            st.info("Aucun règlement pour ces filtres.")
            return None, None, None
        rec = sets["receipt"].apply(lambda r: r if isinstance(r, dict) else {})
        flat = sets.drop(columns=["receipt", "idempotency_key"], errors="ignore").assign(
            tx=rec.apply(lambda r: r.get("transaction_hash")), bloc=rec.apply(lambda r: r.get("block_number")),
            verification=rec.apply(lambda r: r.get("confirmation_status")))
        return {"Règlements": flat}, {"Règlements": len(flat),
                                      "Confirmés": int((flat["verification"] == "CONFIRMED").sum()),
                                      "Montant": ui.money(flat["approved_amount_tnd"].sum(), 0)}, None
    return None, None, None
