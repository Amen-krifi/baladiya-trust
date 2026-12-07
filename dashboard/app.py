"""Baladiya-Trust command center (Person D).  Run from the repository root:

    streamlit run dashboard/app.py

Environment: BACKEND_API_URL (default http://localhost:8000).
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

st.set_page_config(page_title="Baladiya-Trust · Command Center", page_icon="🏛️", layout="wide",
                   initial_sidebar_state="expanded")

from dashboard import data, live, state  # noqa: E402
from dashboard.api import ApiError, AuthFailed, BackendDown, RegistrationFailed  # noqa: E402
from dashboard.ui import components as ui  # noqa: E402
from dashboard.ui import theme  # noqa: E402
from dashboard.views import (  # noqa: E402
    agent, anomalies, blockchain, budgeting, geo_monitoring, overview, proposals, public, review, workspace, works,
)

ROLE_LABELS = {
    "NATIONAL_ADMIN": "National admin",
    "REGIONAL_AUDITOR": "Regional auditor",
    "COOP_MEMBER": "Citizen",
    "AGENT_SERVICE": "Service account",
}

theme.inject_css()


def login_screen():
    ui.html("""<div class="bt-login-hero"><div class="logo">B</div>
<h1>Baladiya-Trust</h1>
<p>Participatory budgets, public works and field inspections, in one transparent command center.</p>
<div class="bt-features"><div><b>QF</b>citizen-weighted budgets</div><div><b>GPS</b>verified field reports</div>
<div><b>⛓</b>on-chain settlements</div></div></div>""")
    _, mid, _ = st.columns([1, 1.1, 1])
    with mid:
        online = state.backend_ready()
        ui.html(f'<div style="text-align:center;margin:-4px 0 12px">{ui.pill("Backend online" if online else "Backend offline", "good" if online else "critical", "●")}</div>')
        tab_in, tab_up = st.tabs(["Sign in", "Create account"])
        with tab_in:
            _sign_in_form()
        with tab_up:
            _sign_up_form(online)
    st.write("")
    if online:
        public.render()
    else:
        st.info("Public projects will be listed here when the backend is back online.")


def _finish_sign_in():
    """Common checks after a successful login (also used right after sign-up)."""
    if state.role() == "AGENT_SERVICE":
        state.sign_out()
        st.error("Service accounts are for machines, not for the dashboard.")
        return
    st.rerun()


def _sign_in_form():
    with st.form("login"):
        username = st.text_input("Username", placeholder="e.g. demo-auditor")
        password = st.text_input("Password", type="password")
        go = st.form_submit_button("Sign in", type="primary", use_container_width=True)
    st.caption("Local demo accounts are listed at the top of `dashboard/demo_seed.py`; their password is "
               "`DEMO_USER_PASSWORD` in your `.env`. Accounts you create in the next tab sign in here too.")
    if go:
        try:
            state.sign_in(username.strip(), password)
        except (AuthFailed, BackendDown) as exc:
            st.error(str(exc))
            return
        _finish_sign_in()


def _sign_up_form(online):
    if not online:
        st.info("The backend is offline, so new accounts cannot be created right now.")
        return
    try:
        munis = state.public_municipalities()
    except ApiError as exc:
        st.error(f"Could not load the municipality list: {exc}")
        return
    if not munis:
        st.info("No active municipality is open for registration yet.")
        return
    options = {m["id"]: f'{m["name"]} ({m["governorate"]})' for m in munis}
    with st.form("signup", clear_on_submit=False):
        username = st.text_input("Username", key="su_username")
        email = st.text_input("Email", key="su_email")
        c1, c2 = st.columns(2)
        first_name = c1.text_input("First name", key="su_first")
        last_name = c2.text_input("Last name", key="su_last")
        municipality = st.selectbox("Municipality", list(options), format_func=options.get, key="su_muni")
        password = st.text_input("Password", type="password", key="su_pw",
                                 help="At least 8 characters, not too common, not all digits.")
        confirm = st.text_input("Confirm password", type="password", key="su_pw2")
        go = st.form_submit_button("Create account", type="primary", use_container_width=True)
    st.caption("New accounts are citizen (cooperative member) accounts tied to one municipality. "
               "Auditor and admin accounts are created by a national admin.")
    if not go:
        return
    username = username.strip()
    if not username or not email.strip() or not password:
        st.error("Username, email and password are required.")
        return
    if password != confirm:
        st.error("The two passwords do not match.")
        return
    try:
        state.sign_up(username, email.strip(), password, municipality, first_name.strip(), last_name.strip())
    except RegistrationFailed as exc:
        for field, msgs in exc.errors.items():
            label = field.replace("_", " ").replace("municipality id", "municipality").capitalize()
            st.error(f"{label}: {' '.join(msgs)}")
        return
    except (AuthFailed, BackendDown) as exc:
        st.error(str(exc))
        return
    st.session_state["just_registered"] = True
    _finish_sign_in()


def sidebar():
    with st.sidebar:
        ui.html("""<div class="bt-brand"><div class="logo">B</div><div><div class="n">Baladiya-Trust</div>
<div class="s">Municipal command center</div></div></div>""")
        u = state.user()
        r = state.role()
        kind = {"NATIONAL_ADMIN": "violet", "REGIONAL_AUDITOR": "aqua"}.get(r, "info")
        ui.html(f'<div class="bt-user"><div class="bt-row"><div class="n">{ui.e(u.get("username", ""))}</div>'
                f'{ui.pill(ROLE_LABELS.get(r, r), kind)}</div></div>')

        if r == "NATIONAL_ADMIN":
            st.session_state.setdefault("scope", "")
            saved = st.session_state["scope"]
            st.session_state["scope"] = ""  # list every municipality for the selector
            munis = state.load("municipalities")
            st.session_state["scope"] = saved
        else:
            munis = state.load("municipalities")
        if r == "NATIONAL_ADMIN" and not munis.empty:
            options = [""] + list(munis["id"])
            labels = {"": "🌍  All municipalities", **{m.id: f"📍  {m.name}" for m in munis.itertuples()}}
            st.selectbox("Scope", options, format_func=labels.get, key="scope")
        elif not munis.empty:
            ui.html(f'<div class="bt-note">📍 <b>{ui.e(munis["name"].iloc[0])}</b> · your municipality</div>')

        st.write("")
        c1, c2 = st.columns(2)
        if c1.button("⟳ Refresh", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
        if c2.button("Sign out", use_container_width=True):
            state.sign_out()
            st.rerun()

        st.write("")
        st.toggle("Update pages on new events", value=True, key="live_autorefresh",
                  help="When something happens in the field, the numbers on this page refresh by themselves.")
        live_panel()


LIVE_STATES = {  # feed status -> (dot class, words)
    live.LIVE: ("", "Live"),
    live.CONNECTING: ("wait", "Connecting…"),
    live.RETRYING: ("wait", "Reconnecting…"),
    live.DENIED: ("wait", "Renewing sign-in…"),
    live.STOPPED: ("off", "Paused"),
}


@st.fragment(run_every=3)
def live_panel():
    """Sidebar ticker: polls the background WebSocket listener every 3 s."""
    feed = state.live_feed()
    if feed is None:
        return
    status = feed.status()
    if status == live.DENIED:
        state.renew_token()  # the access token expired: get a new one, the listener reconnects
        feed.set_token(state.auth()["access"])

    titles = state.names(state.load("projects"))
    new = feed.poll(st.session_state.get("live_seen", 0))
    if new:
        st.session_state["live_seen"] = new[-1][0]
        recent = st.session_state.get("live_recent", []) + [e for _, e in new]
        st.session_state["live_recent"] = recent[-5:]
        toasts = [live.describe(e, titles) for _, e in new[-3:]]
        if st.session_state.get("live_autorefresh", True):
            st.session_state["live_toasts"] = toasts
            st.session_state["live_fresh"] = len(new)
            state.refresh_data()
            st.rerun(scope="app")
        for icon, _, title, _ in toasts:
            st.toast(title, icon=icon if icon != "•" else "🔔")

    dot, words = LIVE_STATES.get(status, ("off", status))
    count = len(feed.municipality_ids)
    rows = ""
    # Highlight the events that just arrived (after an auto-refresh they were counted before the rerun).
    fresh = len(new) if new else st.session_state.pop("live_fresh", 0)
    for i, event in enumerate(reversed(st.session_state.get("live_recent", []))):
        icon, kind, title, detail = live.describe(event, titles)
        when = data.time_ago(pd.Timestamp(event.get("_received_at", 0), unit="s", tz="UTC"))
        item = ui.feed_item(icon, theme.kind_color(kind), title, f"{detail} · {when}" if detail else when)
        rows += f'<div class="bt-new">{item}</div>' if i < fresh else item
    if not rows:
        rows = '<div class="quiet">Waiting for activity… new field reports, proposals and flags appear here.</div>'
    ui.html(f'<div class="bt-livebox"><div class="hd"><span class="bt-live {dot}"></span>{ui.e(words)}'
            f'<small>{count} municipalit{"y" if count == 1 else "ies"}</small></div>{rows}</div>')


def show_pending_toasts():
    """Toasts queued by the live panel just before it refreshed the whole page."""
    for icon, _, title, _ in st.session_state.pop("live_toasts", []):
        st.toast(title, icon=icon if icon != "•" else "🔔")


if not state.auth():
    login_screen()
else:
    sidebar()
    show_pending_toasts()
    if st.session_state.pop("just_registered", False):
        st.toast(f"Welcome, {state.user().get('username', '')}! Your citizen account is ready.", icon="🎉")
    pages = {
        "Command": [st.Page(overview.render, title="Overview", icon="🛰️", url_path="overview", default=True)],
        "Citizens & money": [
            st.Page(proposals.render, title="Proposals", icon="💬", url_path="proposals"),
            st.Page(budgeting.render, title="Budget & QF", icon="⚖️", url_path="budget"),
        ],
        "Field": [
            st.Page(works.render, title="Public works", icon="🏗️", url_path="works"),
            st.Page(geo_monitoring.render, title="Geo monitoring", icon="🗺️", url_path="geo"),
        ],
        "Trust": [st.Page(blockchain.render, title="Blockchain ledger", icon="⛓️", url_path="ledger")],
    }
    if state.role() == "COOP_MEMBER":
        pages["Citizens & money"].insert(0, st.Page(workspace.render, title="My workspace", icon="📝",
                                                    url_path="workspace"))
    if state.is_privileged():
        pages["Command"].append(st.Page(review.render, title="Review desk", icon="🧑‍⚖️", url_path="review"))
        pages["Trust"] = [
            st.Page(anomalies.render, title="Anomalies", icon="🚨", url_path="anomalies"),
            st.Page(agent.render, title="AI agent", icon="🤖", url_path="agent"),
        ] + pages["Trust"]
    st.navigation(pages, position="top").run()
