"""Public account pages, shown before sign-in: account requests for staff and service accounts, and request
tracking for applicants.

The backend decides everything: /api/auth/registration-requests/ validates each request, keeps staff and service
accounts inactive until a national administrator approves them, and answers status questions only to someone who
proves they made the request (login + password, or request number + contact email). Nothing typed here is trusted.
"""

import datetime as dt
import os

import streamlit as st

from dashboard import state
from dashboard.api import ApiError, BackendDown, RateLimited
from dashboard.i18n import t
from dashboard.ui import components as ui

REQUEST_PATH = "/api/auth/registration-requests/"
STATUS_PATH = REQUEST_PATH + "status/"
RESPOND_PATH = REQUEST_PATH + "respond/"
CANCEL_PATH = REQUEST_PATH + "cancel/"
OPEN = ("PENDING_APPROVAL", "ADDITIONAL_INFORMATION_REQUIRED")
STATUS_KIND = {"PENDING_APPROVAL": "warn", "ADDITIONAL_INFORMATION_REQUIRED": "warn", "APPROVED": "good",
               "REJECTED": "critical", "EXPIRED": "neutral", "CANCELLED": "neutral"}
PERMISSIONS = ["READ_MONITORING", "SUBMIT_INSPECTIONS", "RECORD_QF_ALLOCATIONS"]
ENVIRONMENTS = ["LOCAL_DEMO", "STAGING", "PRODUCTION"]
DOC_TYPES = ["pdf", "jpg", "jpeg", "png"]


def status_pill(status):
    return ui.pill(t(f"req_{status}"), STATUS_KIND.get(status, "neutral"))


def _when(value):
    if not value:
        return "—"
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return str(value)


def _show_errors(exc):
    st.error(str(exc) or t("err_backend"))


def _confirmation(key):
    """After a successful submission: show the request number once and offer a fresh form."""
    body = st.session_state.get(key)
    if not body:
        return False
    st.success(t("request_sent"))
    st.info(t("request_id_keep", id=body.get("id", "—")))
    st.markdown(f"{t('status')} : {status_pill(body.get('status', 'PENDING_APPROVAL'))}", unsafe_allow_html=True)
    if st.button(t("new_request"), key=f"{key}_again"):
        st.session_state.pop(key, None)
        st.rerun()
    return True


def _post(payload, document=None):
    """Send a request: JSON without a document, multipart with one (the list field is repeated)."""
    if document is None:
        return state.api().public("POST", REQUEST_PATH, payload=payload)
    data = {k: v for k, v in payload.items() if v not in (None, "")}
    files = {"document": (document.name, document.getvalue(), document.type or "application/octet-stream")}
    return state.api().public("POST", REQUEST_PATH, data=data, files=files)


def staff_request_form(role, online):
    """Request form for REGIONAL_AUDITOR and NATIONAL_ADMIN accounts (inactive until approved)."""
    key = f"req_done_{role}"
    if _confirmation(key):
        return
    st.caption(t("staff_request_note"))
    if role == "NATIONAL_ADMIN":
        st.warning(t("admin_request_warn"))
    muni_id = None
    if role == "REGIONAL_AUDITOR":
        try:
            munis = state.public_municipalities() if online else []
        except ApiError:
            munis = []
        if not munis:
            st.info(t("err_backend"))
            return
        govs = sorted({m["governorate"] for m in munis})
        gov = st.selectbox(t("governorate"), govs, key=f"rq_gov_{role}")
        options = {m["id"]: m["name"] for m in munis if m["governorate"] == gov}
        muni_id = st.selectbox(t("requested_municipality"), list(options), format_func=options.get,
                               key=f"rq_muni_{role}")
    with st.form(f"req_form_{role}"):
        c1, c2 = st.columns(2)
        first = c1.text_input(t("first_name"), key=f"rq_first_{role}")
        last = c2.text_input(t("last_name"), key=f"rq_last_{role}")
        username = c1.text_input(t("username"), key=f"rq_user_{role}")
        email = c2.text_input(t("email"), key=f"rq_email_{role}")
        phone = c1.text_input(t("phone"), key=f"rq_phone_{role}", placeholder="+216 …")
        org = c2.text_input(t("organization"), key=f"rq_org_{role}")
        position = st.text_input(t("position"), key=f"rq_pos_{role}")
        reason = st.text_area(t("reason_for_request"), key=f"rq_reason_{role}", help=t("reason_help"), height=90)
        document = st.file_uploader(t("supporting_doc"), type=DOC_TYPES, key=f"rq_doc_{role}")
        c3, c4 = st.columns(2)
        pw = c3.text_input(t("password"), type="password", key=f"rq_pw_{role}",
                           help="8 caractères minimum, pas trop courant, pas uniquement des chiffres.")
        pw2 = c4.text_input(t("confirm_password"), type="password", key=f"rq_pw2_{role}")
        st.caption(f"{t('terms_version', v=_terms_version())} — {t('terms_text')}")
        terms = st.checkbox(t("accept_terms"), key=f"rq_terms_{role}")
        go = st.form_submit_button(t("send_request"), type="primary", width="stretch", disabled=not online)
    if not go:
        return
    missing = [label for label, value in ((t("first_name"), first), (t("last_name"), last), (t("username"), username),
                                          (t("email"), email), (t("organization"), org), (t("position"), position),
                                          (t("password"), pw)) if not str(value).strip()]
    if missing:
        st.error("Champs obligatoires : " + ", ".join(missing))
        return
    if len(reason.strip()) < 20:
        st.error(t("reason_help"))
        return
    if pw != pw2:
        st.error(t("err_pw_match"))
        return
    if not terms:
        st.error(t("err_terms"))
        return
    payload = {"requested_role": role, "first_name": first.strip(), "last_name": last.strip(),
               "username": username.strip(), "email": email.strip(), "phone": phone.strip(),
               "organization": org.strip(), "position": position.strip(), "reason": reason.strip(), "password": pw}
    if muni_id:
        payload["requested_municipality_id"] = muni_id
    try:
        body = _post(payload, document)
    except (ApiError, BackendDown, RateLimited) as exc:
        _show_errors(exc)
        return
    for k in (f"rq_pw_{role}", f"rq_pw2_{role}"):
        st.session_state.pop(k, None)
    st.session_state[key] = body
    st.rerun()


def service_request_form(online):
    """Request form for an AGENT_SERVICE account. No password here: the server generates one on approval."""
    key = "req_done_AGENT_SERVICE"
    if _confirmation(key):
        return
    st.caption(t("service_request_note"))
    with st.form("req_form_service"):
        c1, c2 = st.columns(2)
        name = c1.text_input(t("service_name"), key="rs_name", placeholder="ex. inspection-ingest")
        env = c2.selectbox(t("environment"), ENVIRONMENTS, format_func=lambda e: t(f"env_{e}"), key="rs_env")
        desc = st.text_area(t("service_description"), key="rs_desc", height=80)
        owner = c1.text_input(t("technical_owner"), key="rs_owner")
        admin = c2.text_input(t("responsible_admin"), key="rs_admin")
        email = c1.text_input(t("contact_email"), key="rs_email")
        expires = c2.date_input(t("expires_on"), value=dt.date.today() + dt.timedelta(days=90),
                                min_value=dt.date.today() + dt.timedelta(days=1), key="rs_exp")
        perms = st.multiselect(t("requested_permissions"), PERMISSIONS, default=["READ_MONITORING"],
                               format_func=lambda p: t(f"perm_{p}"), key="rs_perms")
        reason = st.text_area(t("reason_for_request"), key="rs_reason", help=t("reason_help"), height=80)
        go = st.form_submit_button(t("send_request"), type="primary", width="stretch", disabled=not online)
    if not go:
        return
    if not all(str(v).strip() for v in (name, desc, owner, admin, email)) or not perms:
        st.error("Tous les champs sont obligatoires, avec au moins une permission.")
        return
    if len(reason.strip()) < 20:
        st.error(t("reason_help"))
        return
    payload = {"requested_role": "AGENT_SERVICE", "service_name": name.strip(), "service_description": desc.strip(),
               "technical_owner": owner.strip(), "responsible_admin": admin.strip(), "email": email.strip(),
               "requested_permissions": perms, "environment": env, "service_expires_at": expires.isoformat(),
               "reason": reason.strip()}
    try:
        body = _post(payload)
    except (ApiError, BackendDown, RateLimited) as exc:
        _show_errors(exc)
        return
    st.session_state[key] = body
    st.rerun()


def _terms_version():
    """Same variable the backend reads (TERMS_VERSION); the backend records the version it applies."""
    return os.environ.get("TERMS_VERSION", "2026-12")


# ------------------------------------------------------------------ request tracking
def _ident():
    """What proves the visitor made the request, read from the tracking form's widgets."""
    if st.session_state.get("tr_mode") == "service":
        return {"request_id": st.session_state.get("tr_id", "").strip(),
                "email": st.session_state.get("tr_email", "").strip()}
    return {"login": st.session_state.get("tr_login", "").strip(), "password": st.session_state.get("tr_pw", "")}


def track_form(online):
    st.radio(t("track_request"), ["person", "service"], key="tr_mode", label_visibility="collapsed",
             format_func=lambda m: t("track_as_person") if m == "person" else t("track_as_service"))
    with st.form("track"):
        if st.session_state.get("tr_mode") == "service":
            st.text_input(t("request_number"), key="tr_id")
            st.text_input(t("contact_email"), key="tr_email")
        else:
            st.text_input(t("username_or_email"), key="tr_login")
            st.text_input(t("password"), type="password", key="tr_pw")
        go = st.form_submit_button(t("check_status"), type="primary", width="stretch", disabled=not online)
    if go:
        st.session_state.pop("tr_result", None)
        try:
            st.session_state["tr_result"] = state.api().public("POST", STATUS_PATH, payload=_ident())
        except RateLimited as exc:
            st.error(str(exc))
        except (ApiError, BackendDown):
            st.error(t("not_found_request"))
    result = st.session_state.get("tr_result")
    if result:
        _show_status(result, online)


def _show_status(r, online):
    rows = [(t("request_number"), ui.e(r.get("id", "—"))),
            (t("role"), ui.e(t(f"role_{r.get('requested_role', '')}"))),
            (t("status"), status_pill(r.get("status", ""))),
            (t("submitted_on"), _when(r.get("submitted_at"))),
            (t("reviewed_on"), _when(r.get("reviewed_at")))]
    ui.html('<div class="bt-card">' + "".join(f"<div><b>{ui.e(k)}</b> : {v}</div>" for k, v in rows) + "</div>")
    if r.get("decision_reason"):
        st.warning(f"{t('decision_reason')} : {r['decision_reason']}")
    if r.get("status") == "APPROVED":
        st.success(t("citizen_immediate") if r.get("requested_role") == "COOP_MEMBER" else
                   "Votre compte est actif : vous pouvez vous connecter avec le rôle demandé.")
    if r.get("status") == "ADDITIONAL_INFORMATION_REQUIRED":
        st.info(f"{t('info_requested')} : {r.get('information_requested', '')}")
        with st.form("track_respond", clear_on_submit=True):
            answer = st.text_area(t("your_answer"), height=90)
            go = st.form_submit_button(t("send_answer"), type="primary", disabled=not online)
        if go:
            if len(answer.strip()) < 5:
                st.error(t("your_answer") + " : 5 caractères minimum.")
            else:
                _self_service(RESPOND_PATH, {**_ident(), "response": answer.strip()})
    if r.get("status") in OPEN:
        with st.expander(t("cancel_request")):
            sure = st.checkbox(t("cancel_confirm"), key="tr_cancel_sure")
            if st.button(t("cancel_request"), key="tr_cancel", disabled=not (online and sure)):
                _self_service(CANCEL_PATH, _ident())


def _self_service(path, payload):
    try:
        st.session_state["tr_result"] = state.api().public("POST", path, payload=payload)
    except RateLimited as exc:
        st.error(str(exc))
        return
    except (ApiError, BackendDown) as exc:
        st.error(str(exc) or t("not_found_request"))
        return
    st.rerun()
