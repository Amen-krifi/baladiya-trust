"""Baladiya-Trust role-based municipal governance dashboard.  Run from the repository root:

    streamlit run dashboard/app.py

Environment: BACKEND_API_URL (default http://localhost:8000), DASHBOARD_DEMO_MODE=1 to list the demo
accounts on the sign-in page (passwords are never shown: they stay in DEMO_USER_PASSWORD).

Streamlit session state is NOT a security boundary: every page reads and writes through the Django API,
which checks the JWT, the role and the municipality scope on each request.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

st.set_page_config(page_title="Baladiya-Trust", page_icon="🏛️", layout="wide", initial_sidebar_state="expanded")

from dashboard import data, i18n, live, nav, state  # noqa: E402
from dashboard.api import ApiError, AuthFailed, BackendDown, RateLimited, RegistrationFailed  # noqa: E402
from dashboard.i18n import t  # noqa: E402
from dashboard.ui import components as ui  # noqa: E402
from dashboard.ui import theme  # noqa: E402
from dashboard.views import (  # noqa: E402
    account, account_requests, ai_center, blockchain, budgeting, citizen, command, contractor, geo_monitoring, proposals, qf_admin,
    registration, reports, service, sites, telemetry, users,
)

DEMO_ACCOUNTS = [a.strip() for a in os.environ.get("DASHBOARD_DEMO_ACCOUNTS",
                                                   "demo-admin,demo-auditor,demo-citizen,demo-contractor").split(",") if a.strip()]
DIALECTS = {"ar-TN": "Darja (ar-TN)", "fr-TN": "Français (fr-TN)", "ar": "العربية", "en": "English"}

theme.inject_css(rtl=i18n.is_rtl())


# ------------------------------------------------------------------ landing & authentication
def _demo_mode():
    return os.environ.get("DASHBOARD_DEMO_MODE", "").lower() in ("1", "true", "yes")


def _show_service_option():
    """The service account is a technical, read-only monitor: hidden from the production sign-in page."""
    flag = os.environ.get("DASHBOARD_SHOW_SERVICE_ACCOUNTS", "").lower() in ("1", "true", "yes")
    return flag or _demo_mode()


def landing():
    _, top_r = st.columns([4, 1])
    with top_r:
        i18n.selector(key="landing_lang")
    left, right = st.columns([1, 1.2], gap="large")
    with left:
        ui.html(f"""<div class="bt-login-hero bt-login-side"><div class="logo">B</div><h1>{ui.e(t('brand'))}</h1>
<div class="tag">{ui.e(t('tagline'))}</div><p>{ui.e(t('intro'))}</p>
<div class="bt-features"><div><b>{ui.e(t('feat_qf'))}</b>{ui.e(t('feat_qf_d'))}</div>
<div><b>{ui.e(t('feat_gps'))}</b>{ui.e(t('feat_gps_d'))}</div><div><b>{ui.e(t('feat_chain'))}</b>{ui.e(t('feat_chain_d'))}</div></div></div>""")
    params = st.query_params
    with right:
        state.show_flash()
        status_box = st.empty()
        status_box.caption(t("backend_checking"))
        online = state.backend_ready()
        status_box.html(f'<div style="margin:4px 0 6px">'
                        f'{ui.pill(t("backend_online") if online else t("backend_offline"), "good" if online else "critical", "●")}</div>')
        if not online:
            st.warning(t("backend_down_forms"))
            if st.button(t("retry"), key="retry_backend"):
                st.rerun()
        if params.get("reset_uid") and params.get("reset_token"):
            _reset_confirm(params["reset_uid"], params["reset_token"])
            return
        role = _role_picker()
        tab_in, tab_up, tab_track, tab_pw = st.tabs([t("sign_in"), t("create_account"), t("track_request"),
                                                     t("forgot_password")])
        with tab_in:
            _sign_in_form(online, role)
        with tab_up:
            if role == "COOP_MEMBER":
                st.caption(t("citizen_immediate"))
                _sign_up_form(online)
            elif role == "AGENT_SERVICE":
                registration.service_request_form(online)
            else:
                registration.staff_request_form(role, online)
        with tab_track:
            registration.track_form(online)
        with tab_pw:
            _forgot_form(online)


ROLES = ["COOP_MEMBER", "REGIONAL_AUDITOR", "NATIONAL_ADMIN", "AGENT_SERVICE"]
ROLE_ICONS = {"COOP_MEMBER": "🧑‍🌾", "REGIONAL_AUDITOR": "🔎", "NATIONAL_ADMIN": "🏛️", "AGENT_SERVICE": "🛠️"}


def _role_picker():
    """First step of the sign-in page: say who you are. The backend still decides: this choice only picks the
    registration form and checks, after sign-in, that the account really has this role."""
    roles = ROLES if _show_service_option() else ROLES[:3]
    if st.session_state.get("login_role") not in roles:
        st.session_state["login_role"] = "COOP_MEMBER"
    role = st.radio(t("who_are_you"), roles, key="login_role", horizontal=True,
                    format_func=lambda r: f"{ROLE_ICONS[r]} {t(f'role_{r}')}")
    st.caption(t(f"role_hint_{role}"))
    return role


def _demo_role(name):
    for part, role in (("admin", "NATIONAL_ADMIN"), ("auditor", "REGIONAL_AUDITOR"), ("citizen", "COOP_MEMBER"),
                       ("contractor", "COOP_MEMBER"), ("service", "AGENT_SERVICE")):
        if part in name:
            return role
    return None


def _pick_demo(name):
    """Button callback (runs before widgets are drawn, so it may set their values)."""
    st.session_state["li_user"] = name
    if _demo_role(name):
        st.session_state["login_role"] = _demo_role(name)


def _sign_in_form(online, role):
    if _demo_mode():
        with st.expander("Mode démonstration : comptes de test", expanded=False):
            st.caption("Ces comptes existent dans la base de démonstration (seed). Leur mot de passe est "
                       "`DEMO_USER_PASSWORD` dans votre `.env` ; il n'est jamais affiché ici. La connexion passe par "
                       "l'authentification réelle du serveur.")
            cols = st.columns(len(DEMO_ACCOUNTS))
            for i, name in enumerate(DEMO_ACCOUNTS):
                cols[i].button(name, key=f"demo_{name}", width="stretch", on_click=_pick_demo, args=(name,))
    with st.form("login"):
        username = st.text_input(t("username_or_email"), key="li_user")
        password = st.text_input(t("password"), type="password", key="li_pw")
        go = st.form_submit_button(t("sign_in"), type="primary", width="stretch", disabled=not online)
    st.caption("La session dure le temps de cet onglet : aucun jeton n'est enregistré dans le navigateur.")
    if not go:
        return
    if not username.strip():
        st.error(t("err_empty_user"))
        return
    if not password:
        st.error(t("err_empty_pw"))
        return
    lang_before = st.session_state.get("lang")
    try:
        state.sign_in(username.strip(), password)
    except AuthFailed as exc:
        if exc.code:  # right password, but the account is waiting for approval or was revoked
            st.warning(t(f"login_{exc.code}"))
        else:
            st.error(t("err_bad_login"))
        return
    except RateLimited:
        st.error(t("err_rate_limited"))
        return
    except BackendDown:
        st.error(t("err_backend"))
        return
    actual = state.role()
    if actual != role:
        state.sign_out(server=True)  # wrong door: do not keep a session the user did not mean to open
        if lang_before is None:  # sign-in switched to the account's language; the visitor never chose it
            st.session_state.pop("lang", None)
        else:
            st.session_state["lang"] = lang_before
        st.error(t("role_mismatch", actual=t(f"role_{actual}"), chosen=t(f"role_{role}")))
        return
    st.session_state.pop("li_pw", None)
    st.rerun()


def _sign_up_form(online):
    if not online:
        return
    try:
        munis = state.public_municipalities()
    except ApiError:
        st.error(t("err_backend"))
        return
    if not munis:
        st.info("Aucune commune n'est ouverte à l'inscription pour le moment.")
        return
    govs = sorted({m["governorate"] for m in munis})
    gov = st.selectbox(t("governorate"), govs, key="su_gov")
    options = {m["id"]: m["name"] for m in munis if m["governorate"] == gov}
    with st.form("signup", clear_on_submit=False):
        c1, c2 = st.columns(2)
        first_name = c1.text_input(t("first_name"), key="su_first")
        last_name = c2.text_input(t("last_name"), key="su_last")
        username = c1.text_input(t("username"), key="su_username")
        email = c2.text_input(t("email"), key="su_email")
        municipality = st.selectbox(t("municipality"), list(options), format_func=options.get, key="su_muni")
        dialect = st.selectbox(t("preferred_language"), list(DIALECTS), format_func=DIALECTS.get, key="su_dialect")
        c3, c4 = st.columns(2)
        password = c3.text_input(t("password"), type="password", key="su_pw",
                                 help="8 caractères minimum, pas trop courant, pas uniquement des chiffres.")
        confirm = c4.text_input(t("confirm_password"), type="password", key="su_pw2")
        st.caption(f"{t('terms_version', v=os.environ.get('TERMS_VERSION', '2026-12'))} — {t('terms_text')}")
        terms = st.checkbox(t("accept_terms"), key="su_terms")
        go = st.form_submit_button(t("create_account"), type="primary", width="stretch")
    st.caption(t("public_signup_note"))
    if not go:
        return
    username = username.strip()
    if not username or not email.strip() or not password:
        st.error("Nom d'utilisateur, e-mail et mot de passe sont obligatoires.")
        return
    if "@" not in email or "." not in email.split("@")[-1]:
        st.error("Adresse e-mail invalide.")
        return
    if password != confirm:
        st.error(t("err_pw_match"))
        return
    if not terms:
        st.error(t("err_terms"))
        return
    try:
        state.api().register(username, email.strip(), password, municipality, first_name.strip(), last_name.strip(),
                             preferred_dialect=dialect)
        state.sign_in(username, password)
    except RegistrationFailed as exc:
        for field, msgs in exc.errors.items():
            label = field.replace("_", " ").replace("municipality id", "municipality").capitalize()
            st.error(f"{label} : {' '.join(msgs)}")
        return
    except (AuthFailed, BackendDown, RateLimited) as exc:
        st.error(str(exc))
        return
    for k in ("su_pw", "su_pw2"):
        st.session_state.pop(k, None)
    st.session_state["just_registered"] = True
    st.rerun()


def _forgot_form(online):
    with st.form("forgot", clear_on_submit=True):
        email = st.text_input(t("email"))
        go = st.form_submit_button(t("send_reset"), width="stretch", disabled=not online)
    if go:
        if "@" not in email:
            st.error("Adresse e-mail invalide.")
            return
        try:
            state.api().password_reset(email.strip())
            st.success(t("reset_sent_note"))
        except ApiError as exc:
            st.error(str(exc))


def _reset_confirm(uid, token):
    ui.section(t("new_password"), "lien de réinitialisation")
    if st.button(t("back_to_login"), key="reset_back"):
        st.query_params.clear()
        st.rerun()
    with st.form("reset_confirm", clear_on_submit=True):
        p1 = st.text_input(t("new_password"), type="password")
        p2 = st.text_input(t("confirm_password"), type="password")
        go = st.form_submit_button(t("set_password"), type="primary", width="stretch")
    if go:
        if p1 != p2:
            st.error(t("err_pw_match"))
            return
        try:
            msg = state.api().password_reset_confirm(uid, token, p1)
        except ApiError as exc:
            st.error(str(exc))
            return
        st.query_params.clear()  # the token must not stay in the address bar
        state.flash("success", msg)
        st.rerun()


# ------------------------------------------------------------------ navigation by role
def pages_for(role):
    P = st.Page
    reg = {}

    def page(key, fn, title, icon, **kw):
        reg[key] = P(fn, title=title, icon=icon, url_path=key, **kw)
        return reg[key]

    if role == "AGENT_SERVICE":
        groups = {t("nav_monitoring"): [page("service", service.render, t("p_service"), "🛠️", default=True)]}
        return groups, reg
    account_pages = [page("notifications", account.render_notifications, t("notifications"), "✉️"),
                     page("profile", account.render_profile, t("profile"), "👤")]
    if role == "COOP_MEMBER":
        groups = {
            t("nav_home"): [page("portal", citizen.render_portal, t("p_portal"), "🏠", default=True)],
            t("nav_participation"): [
                page("discover", citizen.render_discover, t("p_discover"), "🏗️"),
                page("my_proposals", citizen.render_proposals, t("p_proposals_mine"), "✍️"),
                page("funding", citizen.render_funding, t("p_funding"), "⚖️"),
                page("history", citizen.render_history, t("p_history"), "🗂️"),
                page("assistant", ai_center.render_assistant, t("p_assistant"), "💬"),
            ],
            t("nav_trust"): [page("chain", blockchain.render, t("p_chain"), "⛓️")],
            t("nav_account"): account_pages,
        }
        if state.user().get("is_contractor"):  # the backend still checks each assignment
            groups[t("nav_participation")].append(page("worksites", contractor.render, "Mes chantiers", "🏗️"))
        return groups, reg
    national = role == "NATIONAL_ADMIN"
    home = (page("national", command.render_national, t("p_national"), "🇹🇳", default=True) if national
            else page("regional", command.render_regional, t("p_regional"), "🛰️", default=True))
    groups = {
        t("nav_home"): [home],
        t("nav_monitoring"): [
            page("sites", sites.render, t("p_sites"), "🏗️"),
            page("telemetry", telemetry.render, t("p_telemetry"), "📡"),
            page("geo", geo_monitoring.render, t("p_geo"), "🗺️"),
            page("proposals", proposals.render, t("p_proposals"), "💬"),
            page("budget", budgeting.render, t("p_budget"), "💰"),
        ],
        t("nav_decisions"): [
            page("approvals", ai_center.render_approvals, t("p_approvals"), "🧑‍⚖️"),
            page("qf", qf_admin.render, t("p_qf"), "⚖️"),
            page("ai", ai_center.render_center, t("p_ai"), "🤖"),
        ],
        t("nav_trust"): [page("chain", blockchain.render, t("p_chain"), "⛓️"),
                         page("reports", reports.render, t("p_reports"), "📄")],
        t("nav_account"): account_pages,
    }
    if national:
        groups[t("nav_admin")] = [page("users", users.render, t("p_users"), "👥"),
                                  page("account_requests", account_requests.render, t("p_account_requests"), "📝")]
    return groups, reg


def sidebar(groups):
    with st.sidebar:
        ui.html(f'<div class="bt-brand"><div class="logo">B</div><div><div class="n">{ui.e(t("brand"))}</div>'
                f'<div class="s">{ui.e(t("tagline").split(".")[0])}</div></div></div>')
        u, r = state.user(), state.role()
        munis = state.load("municipalities") if r != "AGENT_SERVICE" else pd.DataFrame()
        mname = munis["name"].iloc[0] if len(munis) == 1 else ""
        full = f"{u.get('first_name', '')} {u.get('last_name', '')}".strip() or u.get("username", "")
        kind = {"NATIONAL_ADMIN": "gold", "REGIONAL_AUDITOR": "aqua", "AGENT_SERVICE": "neutral"}.get(r, "navy")
        ui.html(f'<div class="bt-user"><div class="bt-row"><div class="n">{ui.e(full)}</div>{ui.pill(t("role_" + r), kind)}</div>'
                f'<div class="m">@{ui.e(u.get("username", ""))}<br>{ui.e(t("governorate"))} : {ui.e(u.get("governorate", "—"))}'
                + (f'<br>{ui.e(t("municipality"))} : {ui.e(mname)}' if mname and r != "NATIONAL_ADMIN" else "") + "</div></div>")
        if r == "NATIONAL_ADMIN":
            saved = st.session_state.get("scope", "")
            st.session_state["scope"] = ""
            allm = state.load("municipalities")
            st.session_state["scope"] = saved
            if not allm.empty:
                labels = {"": t("all_municipalities"), **dict(zip(allm["id"], allm["name"] + " · " + allm["governorate"]))}
                st.selectbox(t("scope"), list(labels), format_func=labels.get, key="scope")
        for group, pages in groups.items():
            st.caption(group.upper())
            for p in pages:
                st.page_link(p, label=p.title, icon=p.icon)
        st.divider()
        if r != "AGENT_SERVICE":
            unread = state.unread_count()
            c1, c2 = st.columns(2)
            if c1.button(f"✉ {unread}", help=f"{t('notifications')} ({unread} {t('unread')})", width="stretch"):
                nav.go("notifications")
            if c2.button(f"👤 {t('profile')}", width="stretch"):
                nav.go("profile")
        i18n.selector(key="sidebar_lang")
        c1, c2 = st.columns(2)
        if c1.button(f"⟳ {t('refresh')}", width="stretch"):
            state.refresh_data()
            st.rerun()
        if c2.button(t("sign_out"), width="stretch"):
            state.sign_out()
            st.rerun()
        if r in ("REGIONAL_AUDITOR", "NATIONAL_ADMIN"):
            st.toggle(t("live_updates"), value=True, key="live_autorefresh",
                      help="Quand un événement arrive du terrain, la page se met à jour.")
            live_panel()


LIVE_STATES = {live.LIVE: ("", "En direct"), live.CONNECTING: ("wait", "Connexion…"),
               live.RETRYING: ("wait", "Reconnexion…"), live.DENIED: ("wait", "Renouvellement…"),
               live.STOPPED: ("off", "En pause")}


@st.fragment(run_every=5)
def live_panel():
    """Sidebar ticker: polls the background WebSocket listener every 5 s."""
    feed = state.live_feed()
    if feed is None:
        return
    status = feed.status()
    if status == live.DENIED:
        state.renew_token()
        feed.set_token(state.auth()["access"])
    titles = state.names(state.load("projects"))
    new = feed.poll(st.session_state.get("live_seen", 0))
    if new:
        st.session_state["live_seen"] = new[-1][0]
        st.session_state["live_recent"] = (st.session_state.get("live_recent", []) + [e for _, e in new])[-5:]
        toasts = [live.describe(e, titles) for _, e in new[-3:]]
        if st.session_state.get("live_autorefresh", True):
            st.session_state["live_toasts"] = toasts
            st.session_state["live_fresh"] = len(new)
            state.refresh_data()
            st.rerun(scope="app")
        for icon, _, title, _ in toasts:
            st.toast(title, icon=icon if icon != "•" else "🔔")
    dot, words = LIVE_STATES.get(status, ("off", status))
    fresh = len(new) if new else st.session_state.pop("live_fresh", 0)
    rows = ""
    for i, event in enumerate(reversed(st.session_state.get("live_recent", []))):
        icon, kind, title, detail = live.describe(event, titles)
        when = data.time_ago(pd.Timestamp(event.get("_received_at", 0), unit="s", tz="UTC"))
        item = ui.feed_item(icon, theme.kind_color(kind), title, f"{detail} · {when}" if detail else when)
        rows += f'<div class="bt-new">{item}</div>' if i < fresh else item
    if not rows:
        rows = '<div class="quiet">En attente d\'activité du terrain…</div>'
    ui.html(f'<div class="bt-livebox"><div class="hd"><span class="bt-live {dot}"></span>{ui.e(words)}'
            f'<small>{len(feed.municipality_ids)} commune(s)</small></div>{rows}</div>')


def show_pending_toasts():
    for icon, _, title, _ in st.session_state.pop("live_toasts", []):
        st.toast(title, icon=icon if icon != "•" else "🔔")


if not state.auth():
    landing()
else:
    state.ensure_fresh_token()
    groups, registry = pages_for(state.role())
    nav.PAGES.clear()
    nav.PAGES.update(registry)
    current = st.navigation(groups, position="hidden")
    sidebar(groups)
    show_pending_toasts()
    if st.session_state.pop("just_registered", False):
        st.toast(f"{t('welcome')}, {state.user().get('username', '')} !", icon="🎉")
    current.run()
