"""User management (NATIONAL_ADMIN only; the backend refuses everyone else with 403).

Role rules are enforced by /api/v1/admin/users/: no AGENT_SERVICE from here, municipality required for
citizens and auditors, step-up password to grant NATIONAL_ADMIN, no self-demotion, every change audited.
"""

import pandas as pd
import streamlit as st

from dashboard import data, state
from dashboard.i18n import t
from dashboard.ui import components as ui

ROLES = ["COOP_MEMBER", "REGIONAL_AUDITOR", "NATIONAL_ADMIN"]
DIALECTS = {"ar-TN": "Darja (ar-TN)", "fr-TN": "Français (fr-TN)", "ar": "Arabe", "en": "English"}


def render():
    ui.page_header(t("p_users"), "Comptes, rôles et rattachements géographiques. Chaque modification est journalisée.",
                   t("nav_admin"))
    state.show_flash()
    users = state.load("users")
    munis = state.load("municipalities")
    mopts = dict(zip(munis["id"], munis["name"] + " (" + munis["governorate"] + ")")) if not munis.empty else {}
    tab_list, tab_new = st.tabs(["Comptes", "Créer un compte"])
    with tab_list:
        _list(users, mopts)
    with tab_new:
        _form(None, mopts)


def _list(users, mopts):
    if users.empty:
        ui.empty("☺", "Aucun compte", "")
        return
    c1, c2, c3, c4 = st.columns([1.5, 1, 1, 1])
    q = c1.text_input(t("search"), key="usr_q", placeholder="nom, e-mail…").strip().lower()
    role = c2.selectbox("Rôle", ["*"] + ROLES + ["AGENT_SERVICE"], format_func=lambda r: t("all") if r == "*" else t("role_" + r),
                        key="usr_role")
    gov = c3.selectbox(t("governorate"), ["*"] + sorted(users["governorate"].dropna().unique()),
                       format_func=lambda g: t("all") if g == "*" else g, key="usr_gov")
    act = c4.selectbox(t("status"), ["*", True, False], format_func={"*": t("all"), True: "Actifs", False: "Désactivés"}.get,
                       key="usr_act")
    view = users
    if q:
        view = view[view.apply(lambda r: q in f"{r['username']} {r['email']} {r['first_name']} {r['last_name']}".lower(), axis=1)]
    if role != "*":
        view = view[view["role"] == role]
    if gov != "*":
        view = view[view["governorate"] == gov]
    if act != "*":
        view = view[view["is_active"] == act]
    per = 25
    pages = max(1, (len(view) + per - 1) // per)
    page = st.number_input("Page", 1, pages, 1, key="usr_page") if pages > 1 else 1
    part = view.iloc[(page - 1) * per: page * per]
    st.dataframe(part.assign(nom=part["first_name"].fillna("") + " " + part["last_name"].fillna(""))[
        ["username", "nom", "email", "role", "governorate", "municipality_name", "is_active", "date_joined"]],
        hide_index=True, width="stretch", column_config={
            "username": t("username"), "nom": "Nom complet", "email": t("email"), "role": "Rôle",
            "governorate": t("governorate"), "municipality_name": t("municipality"), "is_active": "Actif",
            "date_joined": st.column_config.DatetimeColumn("Inscription", format="DD/MM/YYYY")})
    st.caption(f"{len(view)} compte(s) · page {page}/{pages}")
    labels = dict(zip(view["id"], view["username"] + " · " + view["role"]))
    if not labels:
        return
    uid = st.selectbox("Modifier un compte", list(labels), format_func=labels.get, key="usr_pick")
    u = users[users["id"] == uid].iloc[0]
    with st.expander(f"Détail : {u['username']}", expanded=True):
        if u["role"] == "AGENT_SERVICE":
            st.info("Compte de service : il se gère sur le serveur avec `python manage.py create_service_account`.")
        else:
            _form(u, mopts)
        ok, events = state.get(f"/api/v1/admin/users/{uid}/activity/")
        ui.section("Activité récente", "journal d'audit")
        if ok and events:
            st.dataframe(pd.DataFrame(events), hide_index=True, width="stretch")
        elif ok:
            st.caption("Aucune activité enregistrée.")
        else:
            st.caption(events)


def _form(u, mopts):
    editing = u is not None
    key = f"usr_{u['id'] if editing else 'new'}"
    me = editing and u["id"] == state.user().get("id")
    with st.form(key):
        c1, c2 = st.columns(2)
        username = c1.text_input(t("username"), value=u["username"] if editing else "", disabled=editing)
        email = c2.text_input(t("email"), value=(u["email"] or "") if editing else "")
        first = c1.text_input(t("first_name"), value=(u["first_name"] or "") if editing else "")
        last = c2.text_input(t("last_name"), value=(u["last_name"] or "") if editing else "")
        role = c1.selectbox("Rôle", ROLES, index=ROLES.index(u["role"]) if editing and u["role"] in ROLES else 0,
                            format_func=lambda r: t("role_" + r), disabled=me,
                            help="Les comptes de service ne se créent pas ici." + (" Vous ne pouvez pas changer votre propre rôle." if me else ""))
        mkeys = [""] + list(mopts)
        cur = u["municipality_id"] if editing and u["municipality_id"] in mopts else ""
        muni = c2.selectbox(t("municipality"), mkeys, index=mkeys.index(cur), format_func=lambda m: mopts.get(m, "— aucune —"),
                            help="Obligatoire pour les citoyens et les auditeurs ; le gouvernorat en découle.")
        dialect = c1.selectbox(t("preferred_language"), list(DIALECTS), format_func=DIALECTS.get,
                               index=list(DIALECTS).index(u["preferred_dialect"]) if editing and u["preferred_dialect"] in DIALECTS else 0)
        active = c2.checkbox("Compte actif", value=bool(u["is_active"]) if editing else True, disabled=me)
        pw = st.text_input("Mot de passe initial" if not editing else "Nouveau mot de passe (laisser vide pour ne pas changer)",
                           type="password")
        step = st.text_input("Votre propre mot de passe (obligatoire pour accorder NATIONAL_ADMIN)", type="password")
        go_ = st.form_submit_button("Enregistrer" if editing else "Créer le compte", type="primary")
    if not go_:
        return
    payload = {"email": email.strip(), "first_name": first.strip(), "last_name": last.strip(), "role": role,
               "municipality_id": muni or None, "preferred_dialect": dialect, "is_active": active}
    if not editing:
        payload["username"] = username.strip()
    if pw:
        payload["password"] = pw
    if step:
        payload["confirm_admin_password"] = step
    if me:
        payload.pop("role")
        payload.pop("is_active")
    if editing:
        ok, body = state.act("PATCH", f"/api/v1/admin/users/{u['id']}/", payload)
    else:
        ok, body = state.act("POST", "/api/v1/admin/users/", payload)
    if ok:
        state.flash("success", f"Compte {body['username']} {'mis à jour' if editing else 'créé'} ({body['role']}).")
        st.rerun()
    st.error(f"Refusé : {body}")
