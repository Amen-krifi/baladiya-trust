"""« Demandes de création de comptes » (NATIONAL_ADMIN only; the backend answers 403 to everyone else).

Every decision is made by /api/v1/admin/registration-requests/{id}/approve|reject|request-info/: the backend
locks the request, refuses self-approval and double decisions, asks for the admin's own password before granting
NATIONAL_ADMIN, activates the applicant or provisions the service account, and writes the audit trail.

Service credentials come back once in the approval (or rotation) response. They are shown in this run only and are
never put in st.session_state, logs or caches.
"""

import pandas as pd
import streamlit as st

from dashboard import state
from dashboard.api import ApiError, Forbidden, TokenExpired
from dashboard.i18n import t
from dashboard.ui import components as ui
from dashboard.views.registration import OPEN, status_pill

BASE = "/api/v1/admin/registration-requests/"
SERVICE_BASE = "/api/v1/admin/service-accounts/"
STATUSES = ["PENDING_APPROVAL", "ADDITIONAL_INFORMATION_REQUIRED", "APPROVED", "REJECTED", "EXPIRED", "CANCELLED"]
ROLES = ["COOP_MEMBER", "REGIONAL_AUDITOR", "NATIONAL_ADMIN", "AGENT_SERVICE"]


def render():
    ui.page_header(t("p_account_requests"),
                   "Les comptes auditeur, administrateur et service restent inactifs jusqu'à votre décision. "
                   "Chaque décision est journalisée.", t("nav_admin"))
    state.show_flash()
    reqs = state.load("account_requests")
    pending = int(reqs["status"].isin(OPEN).sum()) if not reqs.empty else 0
    tab_req, tab_svc = st.tabs([f"{t('p_account_requests')} ({pending})", "Comptes de service"])
    with tab_req:
        _requests(reqs)
    with tab_svc:
        _services()


# ------------------------------------------------------------------ requests
def _name(r):
    if r.get("requested_role") == "AGENT_SERVICE":
        return r.get("service_name") or "—"
    full = f"{r.get('first_name') or ''} {r.get('last_name') or ''}".strip()
    return f"{full} (@{r.get('username')})" if full else (r.get("username") or "—")


def _requests(reqs):
    if reqs.empty:
        ui.empty("📝", "Aucune demande", "Les demandes envoyées depuis la page de connexion apparaîtront ici.")
        return
    c1, c2, c3 = st.columns([1.5, 1, 1])
    q = c1.text_input(t("search"), key="ar_q", placeholder="nom, e-mail, organisation…").strip().lower()
    status = c2.selectbox(t("status"), ["OPEN", "*"] + STATUSES, key="ar_status",
                          format_func=lambda s: {"OPEN": "À traiter", "*": t("all")}.get(s) or t(f"req_{s}"))
    role = c3.selectbox(t("role"), ["*"] + ROLES, key="ar_role",
                        format_func=lambda r: t("all") if r == "*" else t(f"role_{r}"))
    view = reqs
    if status == "OPEN":
        view = view[view["status"].isin(OPEN)]
    elif status != "*":
        view = view[view["status"] == status]
    if role != "*":
        view = view[view["requested_role"] == role]
    if q:
        hay = view.apply(lambda r: " ".join(str(r.get(c) or "") for c in (
            "username", "email", "first_name", "last_name", "organization", "service_name")).lower(), axis=1)
        view = view[hay.str.contains(q, regex=False)]
    view = view.sort_values("submitted_at", ascending=False)
    if view.empty:
        ui.empty("✓", "Rien dans cette sélection", "")
        return
    table = pd.DataFrame({
        "demandeur": [_name(r) for _, r in view.iterrows()],
        "role": view["requested_role"].map(lambda r: t(f"role_{r}")),
        "email": view["email"],
        "commune": view.get("requested_municipality_name", pd.Series(index=view.index, dtype=object)).fillna("—"),
        "statut": view["status"].map(lambda s: t(f"req_{s}")),
        "envoyee": view["submitted_at"].dt.strftime("%d/%m/%Y %H:%M"),
    })
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "demandeur": "Demandeur", "role": t("role"), "email": t("email"), "commune": t("requested_municipality"),
        "statut": t("status"), "envoyee": t("submitted_on")})
    labels = {r["id"]: f"{_name(r)} · {t('role_' + r['requested_role'])} · {t('req_' + r['status'])}"
              for _, r in view.iterrows()}
    pick = st.selectbox(t("details"), list(labels), format_func=labels.get, key="ar_pick")
    _detail(view[view["id"] == pick].iloc[0].to_dict())


def _detail(r):
    rid = r["id"]
    is_service = r["requested_role"] == "AGENT_SERVICE"
    rows = [(t("role"), ui.e(t(f"role_{r['requested_role']}"))), (t("status"), status_pill(r["status"])),
            (t("email"), ui.e(r.get("email") or "—"))]
    if is_service:
        rows += [(t("service_name"), ui.e(r.get("service_name"))),
                 (t("service_description"), ui.e(r.get("service_description"))),
                 (t("technical_owner"), ui.e(r.get("technical_owner"))),
                 (t("responsible_admin"), ui.e(r.get("responsible_admin"))),
                 (t("requested_permissions"), ui.e(", ".join(t(f"perm_{p}") for p in (r.get("requested_permissions") or [])))),
                 (t("environment"), ui.e(t(f"env_{r.get('environment')}") if r.get("environment") else "—")),
                 (t("expires_on"), ui.e(str(r.get("service_expires_at") or "—")))]
    else:
        rows += [(t("username"), ui.e(r.get("username"))), (t("phone"), ui.e(r.get("phone") or "—")),
                 (t("organization"), ui.e(r.get("organization"))), (t("position"), ui.e(r.get("position"))),
                 (t("requested_municipality"), ui.e(r.get("requested_municipality_name") or "—"))]
    rows += [(t("reason_for_request"), ui.e(r.get("reason"))),
             (t("submitted_on"), ui.e(_fmt(r.get("submitted_at"))))]
    if r.get("information_requested"):
        rows.append((t("info_requested"), ui.e(r["information_requested"])))
    if r.get("applicant_response"):
        rows.append((t("your_answer"), ui.e(r["applicant_response"])))
    if r.get("reviewed_by_username"):
        rows.append(("Décision", ui.e(f"{r['reviewed_by_username']} · {_fmt(r.get('reviewed_at'))} · "
                                      f"{r.get('decision_reason') or ''}")))
    ui.html('<div class="bt-card">' + "".join(f"<div><b>{ui.e(k)}</b> : {v}</div>" for k, v in rows) + "</div>")
    if r.get("has_document"):
        _document(rid)
    if r["status"] not in OPEN:
        st.caption("Demande clôturée : aucune action possible.")
        return
    a_ok, a_reject, a_info = st.tabs(["Approuver", "Refuser", "Demander des informations"])
    with a_ok:
        _approve(r)
    with a_reject:
        with st.form(f"ar_reject_{rid}", clear_on_submit=True):
            reason = st.text_area(t("decision_reason"), height=80, help="Communiqué au demandeur (5 caractères minimum).")
            go = st.form_submit_button("Refuser la demande", type="primary")
        if go:
            _decide(f"{BASE}{rid}/reject/", {"reason": reason.strip()}, "Demande refusée.")
    with a_info:
        with st.form(f"ar_info_{rid}", clear_on_submit=True):
            reason = st.text_area(t("info_requested"), height=80, help="Ce que le demandeur doit préciser.")
            go = st.form_submit_button("Envoyer la question", type="primary")
        if go:
            _decide(f"{BASE}{rid}/request-info/", {"reason": reason.strip()}, "Question envoyée au demandeur.")


def _approve(r):
    rid, role = r["id"], r["requested_role"]
    payload = {}
    if role == "REGIONAL_AUDITOR":
        munis = state.load("municipalities")
        if not munis.empty:
            opts = dict(zip(munis["id"], munis["name"] + " · " + munis["governorate"]))
            current = r.get("requested_municipality")
            keys = list(opts)
            idx = keys.index(current) if current in keys else 0
            payload["municipality_id"] = st.selectbox(t("municipality"), keys, index=idx, format_func=opts.get,
                                                      key=f"ar_muni_{rid}",
                                                      help="Vous pouvez corriger la commune demandée.")
    if role == "NATIONAL_ADMIN":
        st.warning("Accorder le rôle d'administrateur national : saisissez votre propre mot de passe pour confirmer.")
    with st.form(f"ar_approve_{rid}", clear_on_submit=True):
        reason = st.text_input("Commentaire (facultatif)")
        pw = st.text_input("Votre mot de passe", type="password") if role == "NATIONAL_ADMIN" else ""
        sure = st.checkbox("Je confirme l'approbation de cette demande")
        go = st.form_submit_button("Approuver", type="primary")
    if not go:
        return
    if not sure:
        st.error("Cochez la confirmation.")
        return
    payload["reason"] = reason.strip()
    if pw:
        payload["confirm_admin_password"] = pw
    ok, body = state.act("POST", f"{BASE}{rid}/approve/", payload)
    if not ok:
        st.error(body)
        return
    creds = body.get("credentials") if isinstance(body, dict) else None
    if creds:
        _show_credentials(creds)  # this run only; a rerun would lose them, on purpose
        return
    state.flash("success", "Demande approuvée : le compte est actif.")
    st.rerun()


def _decide(path, payload, success):
    if len(payload.get("reason", "")) < 5:
        st.error("Le motif doit faire au moins 5 caractères.")
        return
    ok, body = state.act("POST", path, payload)
    if not ok:
        st.error(body)
        return
    state.flash("success", success)
    st.rerun()


def _show_credentials(creds):
    st.success("Compte de service créé. Identifiants affichés une seule fois : copiez-les maintenant dans le "
               "gestionnaire de secrets du service. Ils ne seront plus jamais affichés.")
    st.code(f"username: {creds.get('username')}\npassword: {creds.get('password')}", language="yaml")
    st.caption(creds.get("note", ""))


def _document(rid):
    a = state.auth()
    if st.button("Préparer le justificatif", key=f"ar_doc_{rid}"):
        try:
            content, ctype = state.api().get_bytes(f"{BASE}{rid}/document/", a["access"])
        except TokenExpired:
            st.error("Session expirée : actualisez la page.")
            return
        except (Forbidden, ApiError) as exc:
            st.error(str(exc))
            return
        ext = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(ctype, "bin")
        st.download_button("Télécharger le justificatif", content, file_name=f"justificatif-{rid[:8]}.{ext}",
                           mime=ctype, key=f"ar_dl_{rid}")


def _fmt(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    try:
        return pd.Timestamp(value).tz_convert("Africa/Tunis").strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return str(value)


# ------------------------------------------------------------------ service accounts
STATE_KIND = {"ACTIVE": "good", "EXPIRED": "warn", "REVOKED": "critical", "INACTIVE": "neutral"}


def _services():
    svc = state.load("service_accounts")
    if svc.empty:
        ui.empty("🛠️", "Aucun compte de service", "Ils sont créés en approuvant une demande de compte de service.")
        return
    table = pd.DataFrame({
        "service": svc["service_name"], "compte": svc["username"], "etat": svc["state"],
        "env": svc["environment"].map(lambda e: t(f"env_{e}")),
        "perms": svc["permissions"].map(lambda ps: ", ".join(t(f"perm_{p}") for p in (ps or []))),
        "expire": svc["expires_at"].dt.strftime("%d/%m/%Y").fillna("—"),
        "rotation": svc["last_rotated_at"].dt.strftime("%d/%m/%Y").fillna("—"),
        "utilise": svc["last_used_at"].dt.strftime("%d/%m/%Y %H:%M").fillna("jamais"),
    })
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "service": t("service_name"), "compte": t("username"), "etat": t("status"), "env": t("environment"),
        "perms": t("requested_permissions"), "expire": t("expires_on"), "rotation": "Dernière rotation",
        "utilise": "Dernière connexion"})
    labels = dict(zip(svc["id"], svc["service_name"] + " · " + svc["state"]))
    pick = st.selectbox("Compte de service", list(labels), format_func=labels.get, key="sv_pick")
    row = svc[svc["id"] == pick].iloc[0]
    st.markdown(ui.pill(row["state"], STATE_KIND.get(row["state"], "neutral")), unsafe_allow_html=True)
    if row["state"] == "REVOKED":
        st.caption("Compte révoqué : aucune action possible.")
        return
    c1, c2 = st.columns(2)
    with c1.form(f"sv_rotate_{pick}", clear_on_submit=True):
        st.markdown("**Rotation des identifiants**")
        reason = st.text_input("Motif (facultatif)")
        sure = st.checkbox("Les anciens jetons seront révoqués")
        go = st.form_submit_button("Générer un nouveau mot de passe")
    if go:
        if not sure:
            st.error("Cochez la confirmation.")
        else:
            ok, body = state.act("POST", f"{SERVICE_BASE}{pick}/rotate/", {"reason": reason.strip()})
            if ok:
                _show_credentials(body.get("credentials") or {})
            else:
                st.error(body)
    with c2.form(f"sv_revoke_{pick}", clear_on_submit=True):
        st.markdown("**Révocation**")
        reason = st.text_input("Motif (obligatoire)")
        sure = st.checkbox("Révocation définitive du compte")
        go = st.form_submit_button("Révoquer", type="primary")
    if go:
        if not sure or len(reason.strip()) < 5:
            st.error("Cochez la confirmation et donnez un motif (5 caractères minimum).")
        else:
            ok, body = state.act("POST", f"{SERVICE_BASE}{pick}/revoke/", {"reason": reason.strip()})
            if ok:
                state.flash("success", "Compte de service révoqué ; ses jetons ne sont plus acceptés.")
                st.rerun()
            else:
                st.error(body)
