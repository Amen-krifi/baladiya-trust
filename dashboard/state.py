"""Session state, cached data loading and the municipality scope filter."""

import os

import pandas as pd
import streamlit as st

from dashboard import data
from dashboard.api import ApiError, AuthFailed, BackendDown, DashboardApi, Forbidden, ServiceUnavailable, TokenExpired
from dashboard.live import LiveFeed

BACKEND_URL = os.environ.get("BACKEND_API_URL", "http://localhost:8000")
CACHE_SECONDS = 20

# resource -> (path, numeric columns, date columns)
RESOURCES = {
    "municipalities": ("/api/v1/municipalities/", ("center_latitude", "center_longitude", "worksite_radius_meters"), ()),
    "budgets": ("/api/v1/budgets/", ("total_amount_tnd", "reserved_amount_tnd", "allocated_amount_tnd",
                                     "disbursed_amount_tnd", "remaining_amount_tnd", "unpaid_committed_tnd"), ()),
    "rounds": ("/api/v1/funding-rounds/", ("matching_pool_tnd", "budget_cap_tnd"), ("starts_at", "ends_at")),
    "proposals": ("/api/v1/proposals/", ("estimated_cost_tnd", "worksite_latitude", "worksite_longitude"), ("created_at",)),
    "contributions": ("/api/v1/contributions/", ("amount_tnd", "support_weight"), ("created_at",)),
    "projects": ("/api/v1/projects/", ("contract_value_tnd", "worksite_latitude", "worksite_longitude",
                                       "worksite_radius_meters"), ("start_date", "target_end_date")),
    "inspections": ("/api/v1/inspections/", ("latitude", "longitude", "gps_accuracy_m", "distance_to_worksite_m",
                                             "progress_percentage"), ("captured_at", "created_at")),
    "anomalies": ("/api/v1/anomalies/", ("score",), ("detected_at",)),
    "agent": ("/api/v1/agent-executions/", (), ("started_at", "completed_at")),
    "approvals": ("/api/v1/approvals/", (), ("created_at",)),
    "settlements": ("/api/v1/settlements/", ("approved_amount_tnd",), ("created_at",)),
}

PRIVILEGED = {"REGIONAL_AUDITOR", "NATIONAL_ADMIN"}


@st.cache_resource
def api():
    return DashboardApi(BACKEND_URL)


@st.cache_data(ttl=10, show_spinner=False)
def backend_ready():
    return api().is_ready()


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _fetch(path, access_token):
    return api().get_all(path, access_token)


def auth():
    return st.session_state.get("auth")


def user():
    return (auth() or {}).get("user", {})


def role():
    return user().get("role", "")


def is_privileged():
    return role() in PRIVILEGED


def sign_in(username, password):
    st.session_state["auth"] = api().login(username, password)


@st.cache_data(ttl=60, show_spinner=False)
def public_municipalities():
    """Municipalities offered on the sign-up form (public endpoint, no login needed)."""
    return api().public_municipalities()


def sign_up(username, email, password, municipality_id, first_name="", last_name=""):
    """Register a new citizen account, then sign straight in with it."""
    api().register(username, email, password, municipality_id, first_name, last_name)
    sign_in(username, password)


def sign_out():
    feed = st.session_state.get("live_feed")
    if feed is not None:
        feed.stop()
    for key in ("auth", "scope", "live_feed", "live_key", "live_seen", "live_recent", "live_toasts", "flash", "qf_last"):
        st.session_state.pop(key, None)
    st.cache_data.clear()


def renew_token():
    """Swap the expired access token for a new one; sign out if the refresh token is dead too."""
    a = auth()
    try:
        a["access"], a["refresh"] = api().refresh(a["refresh"])
    except AuthFailed:
        sign_out()
        st.warning("Your session expired. Please sign in again.")
        st.rerun()


def load(name):
    """DataFrame for a resource, scoped to the selected municipality. Renews tokens."""
    path, numeric, dates = RESOURCES[name]
    a = auth()
    try:
        rows = _fetch(path, a["access"])
    except TokenExpired:
        renew_token()
        rows = _fetch(path, a["access"])
    except BackendDown as exc:
        st.error(f"⚠ {exc} Showing nothing rather than stale data.")
        rows = []
    df = data.frame(rows, numeric=numeric, dates=dates)
    return _scope(df, name)


def _scope(df, name):
    scope = st.session_state.get("scope")
    if not scope or df.empty:
        return df
    if name == "municipalities":
        return df[df["id"] == scope]
    if "municipality" in df:
        return df[df["municipality"] == scope]
    return df


def names(df, key="id", value="title"):
    if df.empty:
        return {}
    return dict(zip(df[key], df[value]))


def scope_label():
    munis = load("municipalities")
    if len(munis) == 1:
        return munis["name"].iloc[0]
    return "All municipalities"


def empty_frame():
    return pd.DataFrame()


# ---- live updates ------------------------------------------------------------------------
def live_feed():
    """The session's LiveFeed for the municipalities in scope (started or restarted as needed)."""
    a = auth()
    if not a:
        return None
    scope = st.session_state.get("scope")
    if scope:
        ids = [scope]
    else:
        munis = load("municipalities")
        ids = sorted(munis["id"]) if not munis.empty else []
    if not ids:
        return None
    key = (user().get("username"), tuple(ids))
    feed = st.session_state.get("live_feed")
    if feed is not None and (st.session_state.get("live_key") != key or not feed.running):
        feed.stop()
        feed = None
    if feed is None:
        feed = LiveFeed(BACKEND_URL, ids, a["access"]).start()
        st.session_state["live_feed"] = feed
        st.session_state["live_key"] = key
        st.session_state["live_seen"] = 0
    else:
        feed.set_token(a["access"])
    return feed


# ---- actions -------------------------------------------------------------------------------
def act(method, path, payload=None):
    """Run a backend action as the signed-in user. Returns (ok, body_or_message).

    Renews an expired access token once. On success the cached lists are dropped so every page
    shows the new state. Failures come back as the backend's own explanation.
    """
    a = auth()
    if not a:
        return False, "Please sign in first."
    for attempt in (1, 2):
        try:
            body = api().send(method, path, a["access"], payload)
        except TokenExpired:
            if attempt == 2:
                return False, "Your session expired. Please sign in again."
            renew_token()
            continue
        except Forbidden as exc:
            return False, f"Not allowed: {exc}"
        except ServiceUnavailable as exc:
            return False, f"Service unavailable: {exc}"
        except BackendDown as exc:
            return False, str(exc)
        except ApiError as exc:
            return False, str(exc) or "The backend refused this action."
        _fetch.clear()
        return True, body
    return False, "Unexpected error."


def flash(kind, message):
    """Show a message once, after the next rerun (st.rerun would otherwise erase it)."""
    st.session_state.setdefault("flash", []).append((kind, message))


def show_flash():
    for kind, message in st.session_state.pop("flash", []):
        getattr(st, kind)(message)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def public_projects():
    return api().public_projects()


def refresh_data():
    """Drop cached API answers so the next run shows fresh numbers."""
    _fetch.clear()
