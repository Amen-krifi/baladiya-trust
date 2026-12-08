"""Notifications and profile (every human user)."""

import streamlit as st

from dashboard import data, i18n, state
from dashboard.i18n import t
from dashboard.ui import components as ui
from dashboard.ui import theme

KIND_LABEL = {"PROPOSAL_CREATED": "Nouvelle proposition", "PROPOSAL_STATUS": "Statut de proposition",
              "CONTRIBUTION": "Contribution", "ROUND_OPENED": "Tour ouvert", "ROUND_CLOSED": "Tour clôturé",
              "CRITICAL_ANOMALY": "Anomalie critique", "PROJECT_FROZEN": "Projet gelé", "INSPECTION": "Inspection",
              "APPROVAL_REQUIRED": "Approbation requise", "APPROVAL_DONE": "Approbation effectuée",
              "CHAIN_FAILURE": "Échec blockchain", "SETTLEMENT_DONE": "Règlement confirmé"}
SEV_KIND = {"CRITICAL": "critical", "WARNING": "warning", "INFO": "info"}


def render_notifications():
    ui.page_header(t("notifications"), "Les événements qui vous concernent, enregistrés par le serveur.", t("nav_account"))
    notes = state.load("notifications")
    if notes.empty:
        ui.empty("✉", "Aucune notification", "Vous serez prévenu des événements de votre périmètre.")
        return
    unread = int((~notes["is_read"]).sum())
    c1, c2, c3 = st.columns([1, 1, 1])
    only = c1.toggle("Non lues seulement", key="nt_unread")
    kinds = c2.multiselect("Type", sorted(notes["kind"].unique()), format_func=lambda k: KIND_LABEL.get(k, k), key="nt_kind")
    if c3.button(f"{t('mark_all_read')} ({unread})", disabled=not unread, key="nt_all"):
        state.act("POST", "/api/v1/notifications/read-all/")
        st.rerun()
    view = notes[~notes["is_read"]] if only else notes
    if kinds:
        view = view[view["kind"].isin(kinds)]
    for n in view.head(100).itertuples():
        c1, c2 = st.columns([7, 1])
        with c1:
            ui.html(f'<div class="bt-card" style="margin-bottom:6px;{"" if n.is_read else "border-left:4px solid " + theme.TEAL}">'
                    f'<div class="bt-row"><div style="min-width:0"><div class="t">{"" if n.is_read else "● "}{ui.e(n.title)}</div>'
                    f'<div class="m">{ui.e(KIND_LABEL.get(n.kind, n.kind))} · {n.created_at:%d/%m/%Y %H:%M} · '
                    f'{ui.e(n.target_type)} {ui.e(str(n.target_id)[:8])}</div></div>'
                    f'{ui.pill(n.severity.title(), SEV_KIND.get(n.severity, "info"))}</div>'
                    f'<div class="d" dir="auto">{ui.e(n.body)}</div></div>')
        with c2:
            if not n.is_read and st.button(t("mark_read"), key=f"nt_{n.id}"):
                state.act("POST", f"/api/v1/notifications/{n.id}/read/")
                st.rerun()


def render_profile():
    u = state.user()
    ui.page_header(t("profile"), "Vos informations. Le rôle et le périmètre sont gérés par un administrateur.",
                   t("nav_account"))
    state.show_flash()
    ok, me = state.get("/api/auth/me/")
    if not ok:
        st.error(me)
        return
    munis = state.names(state.load("municipalities"), value="name")
    c1, c2 = st.columns([1, 1], gap="large")
    with c1:
        ui.section("Identité", "")
        st.markdown(f"- **{t('username')}** : {me['username']}\n- **Rôle** : {t('role_' + me['role'])} (non modifiable)\n"
                    f"- **{t('governorate')}** : {me['governorate']}\n- **{t('municipality')}** : "
                    f"{munis.get(me.get('municipality_id'), '—')}\n- **Statut** : actif\n"
                    f"- **Inscrit le** : {data.time_ago(__import__('pandas').to_datetime(me['date_joined'], utc=True))}")
        with st.form("profile"):
            email = st.text_input(t("email"), value=me.get("email") or "")
            first = st.text_input(t("first_name"), value=me.get("first_name") or "")
            last = st.text_input(t("last_name"), value=me.get("last_name") or "")
            dialects = ["ar-TN", "fr-TN", "ar", "en"]
            dialect = st.selectbox(t("preferred_language"), dialects,
                                   index=dialects.index(me["preferred_dialect"]) if me["preferred_dialect"] in dialects else 0)
            go_ = st.form_submit_button(t("save"), type="primary")
        if go_:
            ok, body = state.act("PATCH", "/api/auth/me/", {"email": email.strip(), "first_name": first.strip(),
                                                           "last_name": last.strip(), "preferred_dialect": dialect})
            if ok:
                state.auth()["user"].update(body)
                state.flash("success", "Profil mis à jour.")
                st.rerun()
            st.error(body)
    with c2:
        ui.section("Préférences", "")
        i18n.selector(key="profile_lang")
        st.toggle(t("live_updates"), value=st.session_state.get("live_autorefresh", True), key="live_autorefresh")
        ui.section(t("set_password"), "")
        with st.form("pw", clear_on_submit=True):
            cur = st.text_input("Mot de passe actuel", type="password")
            new = st.text_input(t("new_password"), type="password")
            new2 = st.text_input(t("confirm_password"), type="password")
            go2 = st.form_submit_button(t("set_password"))
        if go2:
            if new != new2:
                st.error(t("err_pw_match"))
            else:
                ok, body = state.act("POST", "/api/auth/password/change/", {"current_password": cur, "new_password": new})
                if ok:
                    state.sign_out()
                    st.session_state["flash"] = [("success", "Mot de passe changé. Reconnectez-vous.")]
                    st.rerun()
                st.error(body)
