"""Citizen Participation Portal (COOP_MEMBER): simpler and friendlier than the staff pages.

Everything a citizen sees comes from the backend, already limited to their municipality and to their own
private records (proposals they wrote, contributions they made, their notifications).
Text written by citizens is always shown exactly as submitted (never translated).
"""

import uuid

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, nav, state
from dashboard.i18n import is_rtl, t
from dashboard.ui import charts, maps
from dashboard.ui import components as ui
from dashboard.ui import theme

CATEGORIES = {"ROADS": "Routes", "LIGHTING": "Éclairage", "PUBLIC_BUILDINGS": "Écoles & bâtiments publics",
              "WASTE_COLLECTION": "Gestion des déchets", "WATER_SANITATION": "Eau & assainissement",
              "GREEN_SPACES": "Espaces verts", "OTHER": "Autre"}
LANG_FORM = {"DARJA": "Darja ou arabe (écriture arabe) · دارجة / عربية",
             "MIXED": "Arabizi ou mélange Darja / français", "FRENCH": "Français"}
PROPOSAL_STEPS = ["SUBMITTED", "CLUSTERED", "SHORTLISTED", "APPROVED"]
STEP_LABEL = {"SUBMITTED": "Soumise", "CLUSTERED": "Regroupée par l'IA", "SHORTLISTED": "Présélectionnée (vote)",
              "APPROVED": "Retenue / financée", "REJECTED": "Rejetée", "ARCHIVED": "Archivée", "DRAFT": "Brouillon"}


def _muni_name():
    m = state.load("municipalities")
    return m["name"].iloc[0] if len(m) == 1 else ""


def _progress(p):
    ms = p.milestones or []
    return sum(m["completion_percentage"] for m in ms) / len(ms) if ms else 0.0


def _paid(p):
    return sum(float((m.get("tranche") or {}).get("settled_amount_tnd") or 0) for m in (p.milestones or []))


# ------------------------------------------------------------------ portal
def render_portal():
    u = state.user()
    name = u.get("first_name") or u.get("username", "")
    ui.page_header(f"{t('welcome')}, {name}", t("h_portal"), f"{t('municipality')} · {_muni_name()}",
                   [ui.e(u.get("governorate", ""))])
    props, contribs, rounds = state.load("proposals"), state.load("contributions"), state.load("rounds")
    mine = props[props["submitter_id"] == u.get("id")] if not props.empty else props
    supported = contribs["proposal"].nunique() if not contribs.empty else 0
    open_rounds = rounds[rounds["status"] == "OPEN"] if not rounds.empty else rounds
    unread = state.unread_count()
    ui.kpi_row([
        ui.kpi(t("p_proposals_mine"), len(mine), "soumises par vous", "✎", theme.NAVY),
        ui.kpi("Mes contributions", len(contribs), data.tnd(contribs["amount_tnd"].sum()) if not contribs.empty else "0 TND",
               "◈", theme.TEAL),
        ui.kpi("Projets soutenus", supported, "propositions différentes", "♥", theme.GOLD),
        ui.kpi("Tours de financement ouverts", len(open_rounds), "vous pouvez y participer", "⚖", theme.GOOD),
        ui.kpi(t("notifications"), unread, t("unread"), "✉", theme.WARNING),
    ])
    c1, c2 = st.columns([1.3, 1], gap="large")
    with c1:
        ui.section("Que voulez-vous faire ?", "")
        a, b, c = st.columns(3)
        with a:
            nav.button("my_proposals", "✎ Proposer un projet", "go_new")
        with b:
            nav.button("funding", "◈ Soutenir un projet", "go_fund")
        with c:
            nav.button("discover", "⌕ Voir les projets", "go_disc")
        ui.section("Mes propositions récentes", "")
        if mine.empty:
            ui.empty("✎", "Pas encore de proposition", "Proposez une idée pour votre commune, en darja ou en français.")
        for p in mine.sort_values("created_at", ascending=False).head(4).itertuples():
            ui.html(ui.card(p.title, f"{CATEGORIES.get(p.category, p.category)} · {data.time_ago(p.created_at)}",
                            right=ui.status_pill(p.status)))
    with c2:
        ui.section(t("notifications"), "les plus récentes")
        notes = state.load("notifications")
        if notes.empty:
            ui.empty("✉", "Aucune notification", "Vous serez prévenu quand vos propositions avancent.")
        for n in notes.head(6).itertuples():
            ui.html(ui.feed_item("●" if not n.is_read else "○", theme.kind_color(
                {"CRITICAL": "critical", "WARNING": "warning"}.get(n.severity, "info")), n.title,
                f"{n.body[:90]} · {data.time_ago(n.created_at)}"))
        nav.button("notifications", "Toutes les notifications →", "go_notes")


# ------------------------------------------------------------------ discover + detail
def render_discover():
    pid = nav.selected("project_id")
    projects = state.load("projects")
    if pid and not projects.empty and pid in set(projects["id"]):
        _project_detail(projects[projects["id"] == pid].iloc[0])
        return
    ui.page_header(t("p_discover"), "Les projets de votre commune, leur financement et l'avancement des travaux.",
                   t("nav_participation"))
    props = state.load("proposals")
    rounds = state.load("rounds")
    cards = []
    for p in projects.itertuples() if not projects.empty else []:
        cards.append({"kind": "project", "id": p.id, "title": p.title, "category": getattr(p, "category", "OTHER"),
                      "desc": p.scope_summary, "cost": p.contract_value_tnd, "funded": _paid(p),
                      "progress": _progress(p), "status": p.status, "municipality": p.municipality})
    open_round_ids = set(rounds[rounds["status"] == "OPEN"]["id"]) if not rounds.empty else set()
    linked = set(projects["proposal"]) if not projects.empty else set()
    for p in props.itertuples() if not props.empty else []:
        if p.id in linked or p.status in ("REJECTED", "ARCHIVED", "DRAFT"):
            continue
        cards.append({"kind": "proposal", "id": p.id, "title": p.title, "category": p.category, "desc": p.description,
                      "cost": p.estimated_cost_tnd, "funded": 0.0, "progress": 0.0, "status": p.status,
                      "municipality": p.municipality, "in_open_round": p.funding_round in open_round_ids})
    if not cards:
        ui.empty("⌂", t("no_data"), t("no_projects"))
        return
    df = pd.DataFrame(cards)
    c1, c2, c3, c4 = st.columns([1.4, 1, 1, 1])
    q = c1.text_input(t("search"), key="disc_q", placeholder="route, éclairage, ماء…")
    cat = c2.selectbox(t("category"), ["*"] + list(CATEGORIES), format_func=lambda c: t("all") if c == "*" else CATEGORIES[c],
                       key="disc_cat")
    stat = c3.selectbox(t("status"), ["*"] + sorted(df["status"].unique()),
                        format_func=lambda s: t("all") if s == "*" else ui.status_text(s), key="disc_stat")
    fund = c4.selectbox("Financement", ["*", "open", "funded", "none"], key="disc_fund", format_func={
        "*": t("all"), "open": "Ouvert aux contributions", "funded": "Paiements en cours", "none": "Pas encore financé"}.get)
    view = df
    if q.strip():
        view = view[view["title"].str.contains(q.strip(), case=False) | view["desc"].str.contains(q.strip(), case=False)]
    if cat != "*":
        view = view[view["category"] == cat]
    if stat != "*":
        view = view[view["status"] == stat]
    if fund == "open":
        view = view[view.get("in_open_round", pd.Series(False, index=view.index)).fillna(False).astype(bool)]
    elif fund == "funded":
        view = view[view["funded"] > 0]
    elif fund == "none":
        view = view[view["funded"] == 0]
    st.caption(f"{len(view)} résultat(s)")
    if view.empty:
        ui.empty("⌕", "Aucun résultat", "Essayez un autre mot ou une autre catégorie.")
    cols = st.columns(2)
    for i, r in enumerate(view.itertuples()):
        with cols[i % 2]:
            cost = f"{ui.money(r.cost, 0)}" if pd.notna(r.cost) and r.cost else "coût à estimer"
            share = (r.funded / r.cost) if pd.notna(r.cost) and r.cost else 0
            label = "Projet en travaux" if r.kind == "project" else "Proposition citoyenne"
            ui.html(f"""<div class="bt-card"><div class="bt-row"><div style="min-width:0">
<div class="m">{ui.e(label)} · {ui.e(CATEGORIES.get(r.category, r.category))}</div>
<div class="t" {'dir="auto"'}>{ui.e(r.title)}</div></div>{ui.status_pill(r.status)}</div>
<div class="d" dir="auto">{ui.e(str(r.desc)[:220])}</div>
<div class="m" style="margin-top:8px">Coût estimé : <b>{ui.e(cost)}</b> · payé : {ui.e(ui.money(r.funded, 0))}</div>
<div class="m">Financement {share * 100:.0f}%</div>{ui.progress(share)}
<div class="m" style="margin-top:4px">Avancement physique {r.progress:.0f}%</div>{ui.progress(r.progress / 100)}</div>""")
            if r.kind == "project" and st.button(t("details"), key=f"disc_open_{r.id}"):
                nav.go("discover", project_id=r.id)


def _project_detail(p):
    if st.button(t("back"), key="disc_back"):
        nav.clear("project_id")
        st.rerun()
    ui.page_header(p["title"], p["scope_summary"], CATEGORIES.get(p.get("category"), "Projet"))
    progress = _progress(type("P", (), {"milestones": p["milestones"]}))
    paid = _paid(type("P", (), {"milestones": p["milestones"]}))
    contract = float(p["contract_value_tnd"] or 0)
    ui.kpi_row([
        ui.kpi(t("budget"), data.compact(contract), "valeur du contrat", "▣", theme.NAVY, unit="TND"),
        ui.kpi("Payé", data.compact(paid), "confirmé sur la blockchain", "✓", theme.GOOD, unit="TND",
               meter=paid / contract if contract else 0),
        ui.kpi("Avancement physique", f"{progress:.0f}", "moyenne des jalons", "⚒", theme.TEAL, unit="%",
               meter=progress / 100),
        ui.kpi(t("status"), ui.status_text(p["status"]), p["contractor_name"], "●", theme.GOLD),
    ])
    c1, c2 = st.columns([1.2, 1], gap="large")
    with c1:
        ui.section("Calendrier et jalons", "")
        start, end = p.get("start_date"), p.get("target_end_date")
        st.caption(f"Début : {start:%d/%m/%Y}" if pd.notna(start) else "Début : à planifier")
        st.caption(f"Fin prévue : {end:%d/%m/%Y}" if pd.notna(end) else "Fin prévue : —")
        items = []
        for m in sorted(p["milestones"] or [], key=lambda m: m["sequence_number"]):
            tr = m.get("tranche") or {}
            kind = ui.STATUS_KIND.get(m["status"], "neutral")
            items.append((f"{m['sequence_number']}. {m['title']} · {m['completion_percentage']}%",
                          f"{ui.status_text(m['status'])} · tranche {ui.money(tr.get('amount_tnd'), 0)} · "
                          f"{ui.status_text(tr.get('payment_status', 'UNPAID'))}",
                          theme.kind_color(kind), ui.KIND_ICON.get(kind, "•")))
        if items:
            ui.timeline(items)
        else:
            ui.empty("⚒", "Pas encore de jalon", "Le calendrier des travaux sera publié ici.")
        ui.section("Financement participatif", "")
        prop = state.load("proposals")
        prop = prop[prop["id"] == p["proposal"]] if not prop.empty else prop
        rid = prop["funding_round"].iloc[0] if not prop.empty else None
        if rid and isinstance(rid, str):
            ok, summary = state.get(f"/api/v1/funding-rounds/{rid}/summary/")
            row = next((r for r in summary.get("proposals", []) if r["proposal_id"] == p["proposal"]), None) if ok else None
            if row:
                st.markdown(f"**{row['contributors']}** contributeurs · contributions **{ui.money(row['contributions_tnd'])}** · "
                            f"fonds de contrepartie {'**' + ui.money(row['allocated_matching_tnd']) + '** (calculé)' if row['allocated_matching_tnd'] else 'estimé ' + ui.money(row['estimated_matching_tnd'])}")
            elif not ok:
                st.caption(summary)
        else:
            st.caption("Ce projet n'est rattaché à aucun tour de financement participatif.")
    with c2:
        ui.section("Localisation", "position approximative (≈ 1 km) pour les citoyens")
        lat, lon = p["worksite_latitude"], p["worksite_longitude"]
        if pd.notna(lat) and pd.notna(lon):
            exact = data.can_see_exact_coordinates(state.role())
            lat, lon = (float(lat), float(lon)) if exact else (round(float(lat), 2), round(float(lon), 2))
            m = maps.base_map((lat, lon), 14)
            maps.add_point(m, lat, lon, maps.project_level(p["status"]), p["title"],
                           [("Avancement", f"{progress:.0f}%")], icon="wrench")
            if exact:
                maps.add_radius(m, lat, lon, p["worksite_radius_meters"])
            maps.show(m, key=f"pmap_{p['id']}", height=320)
        ui.section("Inspections", "rapports de terrain vérifiés")
        insp = state.load("inspections")
        insp = insp[insp["project"] == p["id"]] if not insp.empty else insp
        if insp.empty:
            st.caption("Aucune inspection publiée pour ce projet.")
        else:
            st.caption(f"{len(insp)} inspections · {int((insp['review_status'] == 'ACCEPTED').sum())} acceptées · "
                       f"dernière {data.time_ago(insp['captured_at'].max())}")
        st.caption("Les anomalies détectées sont examinées par les auditeurs ; elles ne sont pas publiées tant "
                   "qu'une décision humaine n'a pas été prise.")


# ------------------------------------------------------------------ my proposals (submit + track)
def render_proposals():
    ui.page_header(t("p_proposals_mine"), "Proposez une idée pour votre commune et suivez-la jusqu'à la décision.",
                   t("nav_participation"))
    state.show_flash()
    tab_track, tab_new = st.tabs(["Suivi de mes propositions", "Nouvelle proposition"])
    with tab_new:
        _submit_form()
    with tab_track:
        _track()


def _submit_form():
    rounds = state.load("rounds")
    open_rounds = rounds[rounds["status"] == "OPEN"] if not rounds.empty else rounds
    labels = {"": "Aucun tour de financement", **{r.id: f"{r.title} · ouvert" for r in open_rounds.itertuples()}}
    with st.form("new_proposal"):
        title = st.text_input("Titre de la proposition", max_chars=255, key="np_title",
                              placeholder="ex. Réparer la route du marché · نصلحو الثنية متاع السوق")
        description = st.text_area("Description", key="np_desc", height=140,
                                   placeholder="Écrivez en darja, arabizi, arabe ou français : le texte est gardé tel quel.")
        c1, c2 = st.columns(2)
        category = c1.selectbox(t("category"), list(CATEGORIES), format_func=CATEGORIES.get, key="np_cat")
        language = c2.selectbox("Langue du texte", list(LANG_FORM), format_func=LANG_FORM.get, key="np_lang")
        place = st.text_input("Lieu (rue ou repère, facultatif)", max_chars=255, key="np_place")
        st.text_input(t("municipality"), value=_muni_name(), disabled=True,
                      help="Votre proposition est rattachée à votre commune par le serveur.")
        rid = st.selectbox("Tour de financement", list(labels), format_func=labels.get, key="np_round")
        photo = st.file_uploader("Photo ou PDF (facultatif, 5 Mo max.)", type=["jpg", "jpeg", "png", "webp", "pdf"],
                                 key="np_photo")
        st.caption("Le coût estimé est calculé ensuite par le modèle de coût de la plateforme, pas saisi à la main.")
        go_ = st.form_submit_button("Envoyer la proposition", type="primary")
    if not go_:
        return
    if len(title.strip()) < 3 or len(description.strip()) < 10:
        st.error("Donnez un titre (3 caractères min.) et une description (10 caractères min.).")
        return
    nonce = st.session_state.setdefault("np_nonce", str(uuid.uuid4()))
    if st.session_state.get("np_done") == nonce:  # a rerun must not send the same proposal twice
        return
    payload = {"title": title.strip(), "description": description.strip(), "category": category,
               "language": language, "worksite_label": place.strip()}
    if rid:
        payload["funding_round"] = rid
    with st.spinner("Envoi au serveur…"):
        ok, body = state.act("POST", "/api/v1/proposals/", payload)
    if not ok:
        st.error(body)
        return
    st.session_state["np_done"] = nonce
    msg = f"Proposition envoyée. Référence : {body['id'][:8].upper()} · statut : {STEP_LABEL.get(body['status'], body['status'])}."
    if photo is not None:
        a = state.auth()
        try:
            state.api().upload(f"/api/v1/proposals/{body['id']}/attachment/", a["access"],
                               files={"file": (photo.name, photo.getvalue(), photo.type)})
            msg += " Pièce jointe enregistrée."
        except Exception as exc:  # noqa: BLE001 - the proposal itself was saved; say what failed
            state.flash("warning", f"La proposition est enregistrée, mais la pièce jointe a été refusée : {exc}")
    state.flash("success", msg)
    for key in ("np_title", "np_desc", "np_place", "np_photo", "np_nonce"):
        st.session_state.pop(key, None)
    st.rerun()


def _track():
    u = state.user()
    props = state.load("proposals")
    mine = props[props["submitter_id"] == u.get("id")] if not props.empty else props
    if mine.empty:
        ui.empty("✎", "Aucune proposition", "Utilisez l'onglet « Nouvelle proposition ».")
        return
    for p in mine.sort_values("created_at", ascending=False).itertuples():
        with st.expander(f"{p.title} · {STEP_LABEL.get(p.status, p.status)} · réf. {p.id[:8].upper()}"):
            if p.status in ("REJECTED", "ARCHIVED"):
                ui.stepper([("Soumise", "", theme.GOOD, "✓"), (STEP_LABEL[p.status], "", theme.CRITICAL, "✕")])
            else:
                reached = PROPOSAL_STEPS.index(p.status) if p.status in PROPOSAL_STEPS else 0
                ui.stepper([(STEP_LABEL[s], "", theme.GOOD if i <= reached else theme.NEUTRAL,
                             "✓" if i <= reached else str(i + 1)) for i, s in enumerate(PROPOSAL_STEPS)])
            ui.html(f'<div class="d" dir="auto">{ui.e(p.description)}</div>')
            st.caption(f"{CATEGORIES.get(p.category, p.category)} · envoyée {data.time_ago(p.created_at)}"
                       + (f" · coût estimé {ui.money(p.estimated_cost_tnd, 0)}" if pd.notna(p.estimated_cost_tnd) else "")
                       + (f" · {len(p.evidence_refs)} pièce(s) jointe(s)" if p.evidence_refs else ""))


# ------------------------------------------------------------------ funding
def render_funding():
    ui.page_header(t("h_funding"), "Soutenez les propositions de votre commune pendant un tour ouvert. "
                                   "Le financement quadratique favorise les projets soutenus par beaucoup de citoyens.",
                   t("nav_participation"))
    state.show_flash()
    rounds = state.load("rounds")
    ok, cred = state.get("/api/v1/chain/credentials/mine/")
    if not ok:
        st.warning(f"Impossible de vérifier votre attestation de résidence : {cred}")
        cred = {}
    if cred.get("eligible"):
        ui.note("✓ <b>Attestation de résidence active</b> (vérifiée sur la blockchain). Seul un engagement "
                "cryptographique est publié, jamais votre identité.")
    else:
        ui.note(f"<b>Pas d'attestation de résidence active</b> ({ui.e(cred.get('reason', 'inconnue'))}). Un "
                "administrateur national la délivre après vérification hors ligne de votre résidence. En attendant, "
                "vous pouvez proposer des projets, mais pas les soutenir.")
    if rounds.empty:
        ui.empty("⚖", "Aucun tour de financement", "Les tours de votre commune apparaîtront ici.")
        return
    ui.section("Tours de financement", "")
    table = rounds.assign(**{"Commune": _muni_name()})
    st.dataframe(table[["title", "Commune", "matching_pool_tnd", "starts_at", "ends_at", "status"]], hide_index=True,
                 width="stretch", column_config={
                     "title": "Tour", "matching_pool_tnd": st.column_config.NumberColumn("Fonds de contrepartie", format="%.3f TND"),
                     "starts_at": st.column_config.DatetimeColumn("Ouverture", format="DD/MM/YYYY"),
                     "ends_at": st.column_config.DatetimeColumn("Clôture", format="DD/MM/YYYY"), "status": t("status")})
    open_rounds = rounds[rounds["status"] == "OPEN"]
    if open_rounds.empty:
        ui.empty("⚖", "Aucun tour ouvert", "On ne peut soutenir des propositions que pendant un tour OUVERT.")
        return
    labels = {r.id: r.title for r in open_rounds.itertuples()}
    rid = st.selectbox("Tour ouvert", list(labels), format_func=labels.get, key="fund_round")
    ok, summary = state.get(f"/api/v1/funding-rounds/{rid}/summary/")
    if not ok:
        st.error(summary)
        return
    rows = pd.DataFrame(summary["proposals"])
    if rows.empty:
        ui.empty("✎", "Aucune proposition dans ce tour", "Les propositions rattachées à ce tour apparaîtront ici.")
        return
    for col in ("contributions_tnd", "estimated_matching_tnd"):
        rows[col] = pd.to_numeric(rows[col])
    st.caption(f"{len(rows)} propositions éligibles · {summary['contributors']} contributeurs · fonds de contrepartie "
               f"{ui.money(summary['matching_pool_tnd'])}")
    fig = go.Figure()
    fig.add_bar(y=rows["title"], x=rows["contributions_tnd"], name="Contributions citoyennes", orientation="h",
                marker_color=theme.TEAL)
    fig.add_bar(y=rows["title"], x=rows["estimated_matching_tnd"], name="Contrepartie estimée", orientation="h",
                marker_color=theme.GOLD)
    fig.update_layout(barmode="stack", yaxis=dict(autorange="reversed"))
    charts.fmt_axis_tnd(fig)
    charts.show(fig, 70 + 40 * len(rows), key="fund_chart")
    st.dataframe(rows[["title", "contributors", "contributions_tnd", "estimated_matching_tnd"]], hide_index=True,
                 width="stretch", column_config={
                     "title": "Proposition", "contributors": "Contributeurs",
                     "contributions_tnd": st.column_config.NumberColumn("Contributions", format="%.3f TND"),
                     "estimated_matching_tnd": st.column_config.NumberColumn("Contrepartie estimée", format="%.3f TND")})
    with st.expander("Comment fonctionne le vote et le financement ?"):
        st.markdown("- Une seule contribution par citoyen **et par proposition** dans un tour (base de données **et** "
                    "« nullifier » sur la blockchain).\n- Le financement quadratique attribue la contrepartie selon "
                    "le **nombre** de soutiens plus que selon les montants.\n- L'estimation ci-dessus est recalculée "
                    "par le serveur ; le résultat officiel est calculé puis vérifié par un auditeur.\n- **Vie privée** : "
                    "la blockchain ne reçoit qu'un engagement et un nullifier, jamais votre nom ni votre identifiant.")
    ui.section("Soutenir une proposition", "")
    choices = dict(zip(rows["proposal_id"], rows["title"]))
    with st.form("support"):
        pid = st.selectbox("Proposition", list(choices), format_func=choices.get)
        amount = st.number_input("Montant (TND)", min_value=1.0, max_value=1000.0, value=10.0, step=1.0)
        agree = st.checkbox("Je confirme cette contribution. Je comprends qu'elle est définitive pour ce tour.")
        go_ = st.form_submit_button("Envoyer ma contribution", type="primary", disabled=not cred.get("eligible"))
    if go_:
        if not agree:
            st.error("Cochez la case de confirmation.")
            return
        key = st.session_state.setdefault("fund_idem", f"dash-{uuid.uuid4()}")  # same key on any rerun
        with st.spinner("Enregistrement et inscription sur la blockchain…"):
            ok, body = state.act("POST", "/api/v1/chain/participate/", {
                "funding_round_id": rid, "proposal_id": pid, "amount_tnd": f"{amount:.3f}", "idempotency_key": key})
        st.session_state.pop("fund_idem", None)
        if ok and body.get("eligibility_status") == "ELIGIBLE":
            state.flash("success", f"Contribution confirmée par le serveur : {ui.money(amount)} · référence "
                                   f"{body['id'][:8].upper()} · statut ELIGIBLE (nullifier enregistré sur la blockchain).")
            st.rerun()
        elif ok:
            st.error(f"Contribution enregistrée mais refusée ({body.get('eligibility_status')}) : vous avez déjà "
                     "soutenu cette proposition dans ce tour.")
        else:
            st.error(body)


# ------------------------------------------------------------------ history
def render_history():
    ui.page_header(t("p_history"), "Vos propositions, contributions et changements de statut. Visibles par vous seul.",
                   t("nav_participation"))
    u = state.user()
    props = state.load("proposals")
    mine = props[props["submitter_id"] == u.get("id")] if not props.empty else props
    contribs = state.load("contributions")
    notes = state.load("notifications")
    tab_c, tab_p, tab_s = st.tabs(["Contributions", "Propositions", "Changements de statut"])
    with tab_c:
        if contribs.empty:
            ui.empty("◈", "Aucune contribution", "Vos contributions apparaîtront ici.")
        else:
            titles = dict(zip(props["id"], props["title"])) if not props.empty else {}
            table = contribs.assign(Proposition=contribs["proposal"].map(titles).fillna("—"),
                                    Référence=contribs["id"].str[:8].str.upper())
            st.dataframe(table[["created_at", "Proposition", "amount_tnd", "eligibility_status", "Référence"]],
                         hide_index=True, width="stretch", column_config={
                             "created_at": st.column_config.DatetimeColumn("Date", format="DD/MM/YYYY HH:mm"),
                             "amount_tnd": st.column_config.NumberColumn("Montant", format="%.3f TND"),
                             "eligibility_status": "Éligibilité"})
            st.caption(f"Total : {ui.money(contribs['amount_tnd'].sum())} · {contribs['proposal'].nunique()} propositions soutenues")
    with tab_p:
        if mine.empty:
            ui.empty("✎", "Aucune proposition", "")
        else:
            st.dataframe(mine[["created_at", "title", "category", "status"]].assign(
                category=mine["category"].map(CATEGORIES)), hide_index=True, width="stretch",
                column_config={"created_at": st.column_config.DatetimeColumn("Date", format="DD/MM/YYYY"),
                               "title": "Titre", "category": t("category"), "status": t("status")})
    with tab_s:
        changes = notes[notes["kind"].isin(["PROPOSAL_STATUS", "CONTRIBUTION", "ROUND_OPENED", "ROUND_CLOSED"])] \
            if not notes.empty else notes
        if changes.empty:
            ui.empty("↻", "Aucun changement", "Les décisions sur vos propositions apparaîtront ici.")
        else:
            ui.timeline([(n.title, f"{n.body} · {n.created_at:%d/%m/%Y %H:%M}", theme.TEAL, "•")
                         for n in changes.itertuples()])
