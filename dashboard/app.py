"""Baladiya-Trust command center (Person D).  Run from the repository root:

    streamlit run dashboard/app.py

Environment: BACKEND_API_URL (default http://localhost:8000).
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import streamlit as st  # noqa: E402

st.set_page_config(page_title="Baladiya-Trust · Command Center", page_icon="🏛️", layout="wide",
                   initial_sidebar_state="expanded")

from dashboard import state  # noqa: E402
from dashboard.api import AuthFailed, BackendDown  # noqa: E402
from dashboard.ui import components as ui  # noqa: E402
from dashboard.ui import theme  # noqa: E402
from dashboard.views import (  # noqa: E402
    agent, anomalies, blockchain, budgeting, geo_monitoring, overview, proposals, works,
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
        with st.form("login"):
            username = st.text_input("Username", placeholder="e.g. demo-auditor")
            password = st.text_input("Password", type="password")
            go = st.form_submit_button("Sign in", type="primary", use_container_width=True)
        st.caption("Local demo accounts are listed at the top of `dashboard/demo_seed.py`.")
        if go:
            try:
                state.sign_in(username.strip(), password)
            except AuthFailed as exc:
                st.error(str(exc))
                return
            except BackendDown as exc:
                st.error(str(exc))
                return
            if state.role() == "AGENT_SERVICE":
                state.sign_out()
                st.error("Service accounts are for machines, not for the dashboard.")
                return
            st.rerun()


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


if not state.auth():
    login_screen()
else:
    sidebar()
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
    if state.is_privileged():
        pages["Trust"] = [
            st.Page(anomalies.render, title="Anomalies", icon="🚨", url_path="anomalies"),
            st.Page(agent.render, title="AI agent", icon="🤖", url_path="agent"),
        ] + pages["Trust"]
    st.navigation(pages, position="top").run()
