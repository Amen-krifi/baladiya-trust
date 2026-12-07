"""Tests for the dashboard's non-visual code: the REST client and the data helpers.

No Streamlit and no backend needed: the API client gets a fake requests session.
"""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
import requests

from dashboard import data
from dashboard.api import ApiError, AuthFailed, BackendDown, DashboardApi, TokenExpired


# ---- fake HTTP session ------------------------------------------------------------
class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class FakeSession:
    """Answers from a dict {(method, url): response or exception}; records every call."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def request(self, method, url, timeout=None, **kwargs):
        self.calls.append((method, url, kwargs))
        answer = self.routes[(method, url)]
        if isinstance(answer, Exception):
            raise answer
        return answer


BASE = "http://backend:8000"


def make_api(routes):
    return DashboardApi(BASE + "/", session=FakeSession(routes))


# ---- DashboardApi -----------------------------------------------------------------
def test_login_returns_tokens_and_user():
    api = make_api({("POST", BASE + "/api/auth/login/"): FakeResponse(
        200, {"access": "a1", "refresh": "r1", "user": {"username": "demo-auditor", "role": "REGIONAL_AUDITOR"}})})
    result = api.login("demo-auditor", "pw")
    assert result["access"] == "a1" and result["refresh"] == "r1"
    assert result["user"]["role"] == "REGIONAL_AUDITOR"
    method, url, kwargs = api.session.calls[0]
    assert kwargs["json"] == {"username": "demo-auditor", "password": "pw"}


def test_login_with_wrong_password_raises_auth_failed():
    api = make_api({("POST", BASE + "/api/auth/login/"): FakeResponse(401, {"detail": "no"})})
    with pytest.raises(AuthFailed):
        api.login("x", "y")


def test_unreachable_backend_raises_backend_down():
    api = make_api({("POST", BASE + "/api/auth/login/"): requests.ConnectionError("refused")})
    with pytest.raises(BackendDown):
        api.login("x", "y")


def test_server_error_raises_backend_down():
    api = make_api({("GET", BASE + "/api/v1/projects/"): FakeResponse(502)})
    with pytest.raises(BackendDown):
        api.get_all("/api/v1/projects/", "tok")


def test_is_ready_is_false_when_backend_is_down():
    api = make_api({("GET", BASE + "/api/ready/"): requests.Timeout("slow")})
    assert api.is_ready() is False


def test_refresh_keeps_old_refresh_token_when_not_rotated():
    api = make_api({("POST", BASE + "/api/auth/refresh/"): FakeResponse(200, {"access": "a2"})})
    assert api.refresh("r1") == ("a2", "r1")


def test_refresh_failure_asks_to_sign_in_again():
    api = make_api({("POST", BASE + "/api/auth/refresh/"): FakeResponse(401, {})})
    with pytest.raises(AuthFailed):
        api.refresh("r1")


def test_get_all_follows_pagination_and_sends_bearer_token():
    page2 = BASE + "/api/v1/proposals/?page=2"
    api = make_api({
        ("GET", BASE + "/api/v1/proposals/"): FakeResponse(200, {"results": [{"id": 1}, {"id": 2}], "next": page2}),
        ("GET", page2): FakeResponse(200, {"results": [{"id": 3}], "next": None}),
    })
    assert [r["id"] for r in api.get_all("/api/v1/proposals/", "tok")] == [1, 2, 3]
    assert all(kw["headers"]["Authorization"] == "Bearer tok" for _, _, kw in api.session.calls)


def test_get_all_accepts_unpaginated_lists():
    api = make_api({("GET", BASE + "/api/v1/municipalities/"): FakeResponse(200, [{"id": "m"}])})
    assert api.get_all("/api/v1/municipalities/", "tok") == [{"id": "m"}]


def test_get_all_401_means_token_expired():
    api = make_api({("GET", BASE + "/api/v1/projects/"): FakeResponse(401)})
    with pytest.raises(TokenExpired):
        api.get_all("/api/v1/projects/", "old")


def test_get_all_403_gives_an_empty_list_not_an_error():
    api = make_api({("GET", BASE + "/api/v1/anomalies/"): FakeResponse(403)})
    assert api.get_all("/api/v1/anomalies/", "tok") == []


def test_get_all_other_client_errors_raise_api_error():
    api = make_api({("GET", BASE + "/api/v1/projects/"): FakeResponse(404)})
    with pytest.raises(ApiError):
        api.get_all("/api/v1/projects/", "tok")


def test_get_all_stops_after_max_pages():
    loop = BASE + "/api/v1/inspections/"
    api = make_api({("GET", loop): FakeResponse(200, {"results": [{"id": 1}], "next": loop})})
    rows = api.get_all("/api/v1/inspections/", "tok")
    assert len(rows) == len(api.session.calls) == 40


# ---- data helpers ---------------------------------------------------------------
def test_frame_parses_mixed_iso_dates_and_numbers():
    df = data.frame(
        [{"t": "2026-12-01T10:00:12+01:00", "n": "12.5"},
         {"t": "2026-12-02T10:00:12.025191+01:00", "n": "7"}],
        numeric=("n",), dates=("t",))
    assert df["t"].notna().all()  # both formats parsed, none became NaT
    assert str(df["t"].dt.tz) == "UTC"
    assert df["n"].sum() == pytest.approx(19.5)


def test_frame_of_empty_list_is_empty():
    assert data.frame([], numeric=("x",), dates=("y",)).empty


@pytest.mark.parametrize("role,exact", [
    ("NATIONAL_ADMIN", True), ("REGIONAL_AUDITOR", True), ("COOP_MEMBER", False), ("AGENT_SERVICE", False),
])
def test_only_auditors_and_admins_see_exact_coordinates(role, exact):
    assert data.can_see_exact_coordinates(role) is exact


def test_mask_coordinates_rounds_for_citizens_only():
    df = pd.DataFrame({"latitude": [35.233411], "longitude": [9.125877]})
    masked = data.mask_coordinates(df, "COOP_MEMBER")
    assert masked["latitude"].iloc[0] == pytest.approx(35.23)
    assert masked["longitude"].iloc[0] == pytest.approx(9.13)
    assert df["latitude"].iloc[0] == 35.233411  # original untouched
    assert data.mask_coordinates(df, "REGIONAL_AUDITOR") is df


def _project():
    return pd.DataFrame([{"id": "p1", "title": "Road", "worksite_latitude": 35.233,
                          "worksite_longitude": 9.125, "worksite_radius_meters": 500.0}])


def test_enrich_inspections_classifies_inside_and_outside():
    insp = pd.DataFrame([
        {"project": "p1", "latitude": 35.2331, "longitude": 9.1251, "gps_accuracy_m": 5.0,
         "distance_to_worksite_m": 14.0},
        {"project": "p1", "latitude": 35.260, "longitude": 9.125, "gps_accuracy_m": 5.0,
         "distance_to_worksite_m": 3000.0},
    ])
    out = data.enrich_inspections(insp, _project())
    assert list(out["geo_status"]) == ["GEO_VERIFIED", "GEO_OUTSIDE_RADIUS"]
    assert list(out["project_title"]) == ["Road", "Road"]
    assert out["distance_ratio"].iloc[1] == pytest.approx(6.0)


def test_enrich_inspections_with_missing_accuracy_does_not_crash():
    insp = pd.DataFrame([{"project": "p1", "latitude": 35.2331, "longitude": 9.1251,
                          "gps_accuracy_m": None, "distance_to_worksite_m": 14.0}])
    assert data.enrich_inspections(insp, _project())["geo_status"].iloc[0] in {
        "GEO_VERIFIED", "GEO_UNCERTAIN"}


def test_budget_breakdown_parts_add_up_to_the_total():
    env = {"total_amount_tnd": "1000000", "disbursed_amount_tnd": "100000",
           "allocated_amount_tnd": "400000", "reserved_amount_tnd": "150000"}
    parts = data.budget_breakdown(env)
    assert parts == {"Disbursed": 100000.0, "Committed, not paid": 300000.0,
                     "Reserved (QF pool)": 150000.0, "Free": 450000.0}
    assert sum(parts.values()) == pytest.approx(1_000_000)


def test_daily_counts_zero_fills_missing_days():
    now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    df = pd.DataFrame({"t": pd.to_datetime([now, now, now - timedelta(days=2)], utc=True)})
    counts = data.daily_counts(df, "t", days=4, now=now)["count"].tolist()
    assert counts == [0, 1, 0, 2]


def test_time_ago():
    now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    assert data.time_ago(now - timedelta(seconds=20), now) == "just now"
    assert data.time_ago(now - timedelta(minutes=5), now) == "5 min ago"
    assert data.time_ago(now - timedelta(hours=3), now) == "3 h ago"
    assert data.time_ago(now - timedelta(days=2), now) == "2 d ago"
    assert data.time_ago(None) == "-"


def test_money_formatting():
    assert data.tnd(1234567) == "1 234 567 TND"  # narrow no-break spaces
    assert data.tnd(None) == "-"
    assert data.compact(1_960_000) == "2.0M"
    assert data.compact(52_000) == "52k"
    assert data.compact(1_500) == "1.5k"
    assert data.compact(950) == "950"


def test_short_hash():
    h = "0x" + "a" * 60 + "b" * 4
    assert data.short_hash(h) == h[:8] + "…" + h[-6:]
    assert data.short_hash("0xabc") == "0xabc"
    assert data.short_hash(None) == "-"
