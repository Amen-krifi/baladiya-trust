"""Session state, cached data loading and the municipality scope filter."""

import base64
import json
import os
import time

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
    "notifications": ("/api/v1/notifications/", (), ("created_at", "read_at")),
    "users": ("/api/v1/admin/users/", (), ("date_joined", "last_login")),
    "account_requests": ("/api/v1/admin/registration-requests/", (), ("submitted_at", "reviewed_at", "updated_at")),
    "service_accounts": ("/api/v1/admin/service-accounts/", (), ("expires_at", "revoked_at", "last_rotated_at",
                                                                  "created_at", "last_used_at")),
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
    a = api().login(username, password)
    try:  # the full profile (email, names) for the header and profile page
        a["user"] = {**a["user"], **api().get_json("/api/auth/me/", a["access"])}
    except ApiError:
        pass
    st.session_state["auth"] = a
    if "lang_chosen" not in st.session_state:
        from dashboard import i18n
        st.session_state["lang"] = i18n.default_for(a["user"])


def _expires_at(token):
    """exp claim of a JWT, read without verifying (the backend verifies; this only avoids a useless 401)."""
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("exp", 0)
    except (IndexError, ValueError):
        return 0


def ensure_fresh_token():
    """Renew the access token shortly before it expires."""
    a = auth()
    if a and _expires_at(a["access"]) - time.time() < 60:
        renew_token()


@st.cache_data(ttl=60, show_spinner=False)
def public_municipalities():
    """Municipalities offered on the sign-up form (public endpoint, no login needed)."""
    return api().public_municipalities()


def sign_up(username, email, password, municipality_id, first_name="", last_name=""):
    """Register a new citizen account, then sign straight in with it."""
    api().register(username, email, password, municipality_id, first_name, last_name)
    sign_in(username, password)


KEEP_ON_SIGN_OUT = {"lang", "lang_chosen", "login_role"}


def sign_out(server=True):
    """Blacklist the refresh token on the server, stop the live feed and forget everything else."""
    a = auth()
    if server and a:
        api().logout(a["access"], a["refresh"])
    feed = st.session_state.get("live_feed")
    if feed is not None:
        feed.stop()
    for key in list(st.session_state.keys()):
        if key not in KEEP_ON_SIGN_OUT:
            del st.session_state[key]
    _fetch.clear()
    _stats.clear()


def renew_token():
    """Swap the expired access token for a new one; sign out if the refresh token is dead too."""
    a = auth()
    try:
        a["access"], a["refresh"] = api().refresh(a["refresh"])
    except AuthFailed:
        sign_out(server=False)
        st.session_state["flash"] = [("warning", "Your session has expired. Please log in again.")]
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
        _stats.clear()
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
    _stats.clear()


# ---- aggregates, notifications, generic reads ----------------------------------------------
@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _stats(access_token, fiscal_year):
    return api().get_json("/api/v1/stats/overview/", access_token,
                          params={"fiscal_year": fiscal_year} if fiscal_year else None)


def stats(fiscal_year=None):
    """Server-computed KPIs, scoped by the backend to what this account may see."""
    a = auth()
    try:
        return _stats(a["access"], fiscal_year)
    except TokenExpired:
        renew_token()
        return _stats(a["access"], fiscal_year)
    except ApiError as exc:
        st.error(f"⚠ {exc}")
        return None


def get(path, params=None):
    """One GET as the signed-in user: (ok, body_or_message). Not cached (may be private)."""
    a = auth()
    for attempt in (1, 2):
        try:
            return True, api().get_json(path, a["access"], params)
        except TokenExpired:
            if attempt == 2:
                return False, "Your session has expired. Please log in again."
            renew_token()
        except Forbidden as exc:
            return False, f"Not allowed: {exc}"
        except ApiError as exc:
            return False, str(exc)
    return False, "Unexpected error."


def unread_count():
    ok, body = get("/api/v1/notifications/unread-count/")
    return body.get("unread", 0) if ok else 0
