"""Dashboard sign-up: the REST client's register and public municipality calls (no backend needed)."""

import pytest

from dashboard.api import ApiError, BackendDown, DashboardApi, RegistrationFailed
from tests.test_dashboard import BASE, FakeResponse, FakeSession


def make_api(routes):
    return DashboardApi(BASE + "/", session=FakeSession(routes))


def test_public_municipalities_returns_list():
    rows = [{"id": "m1", "name": "Tunis", "governorate": "Tunis"}]
    api = make_api({("GET", BASE + "/api/auth/municipalities/"): FakeResponse(200, rows)})
    assert api.public_municipalities() == rows


def test_public_municipalities_accepts_paginated_body():
    rows = [{"id": "m1", "name": "Sfax", "governorate": "Sfax"}]
    api = make_api({("GET", BASE + "/api/auth/municipalities/"): FakeResponse(200, {"results": rows, "next": None})})
    assert api.public_municipalities() == rows


def test_public_municipalities_error_raises_api_error():
    api = make_api({("GET", BASE + "/api/auth/municipalities/"): FakeResponse(404, {"detail": "nope"})})
    with pytest.raises(ApiError):
        api.public_municipalities()


def test_register_posts_citizen_fields_without_role():
    created = {"id": "u1", "username": "amina", "role": "COOP_MEMBER"}
    api = make_api({("POST", BASE + "/api/auth/register/"): FakeResponse(201, created)})
    assert api.register("amina", "amina@example.tn", "StrongPassword!2026", "m1", "Amina", "B") == created
    _, _, kwargs = api.session.calls[0]
    assert kwargs["json"] == {
        "username": "amina", "email": "amina@example.tn", "password": "StrongPassword!2026",
        "first_name": "Amina", "last_name": "B", "municipality_id": "m1", "accept_terms": True,
    }
    assert "role" not in kwargs["json"]  # the backend forces COOP_MEMBER; the UI never asks for a role


def test_register_rejection_carries_field_errors():
    body = {"username": ["A user with that username already exists."],
            "password": ["This password is too common.", "This password is entirely numeric."]}
    api = make_api({("POST", BASE + "/api/auth/register/"): FakeResponse(400, body)})
    with pytest.raises(RegistrationFailed) as info:
        api.register("amina", "a@example.tn", "12345678", "m1")
    assert info.value.errors["username"] == ["A user with that username already exists."]
    assert len(info.value.errors["password"]) == 2
    assert isinstance(info.value, ApiError)


def test_register_rejection_with_non_list_detail():
    api = make_api({("POST", BASE + "/api/auth/register/"): FakeResponse(400, {"detail": "Bad request"})})
    with pytest.raises(RegistrationFailed) as info:
        api.register("x", "x@example.tn", "pw", "m1")
    assert info.value.errors == {"detail": ["Bad request"]}


def test_register_server_error_raises_backend_down():
    api = make_api({("POST", BASE + "/api/auth/register/"): FakeResponse(503, {})})
    with pytest.raises(BackendDown):
        api.register("x", "x@example.tn", "pw", "m1")


# ---- actions (send) --------------------------------------------------------------
from dashboard.api import Forbidden, ServiceUnavailable, TokenExpired, error_message  # noqa: E402


def test_send_returns_body_on_success():
    api = make_api({("POST", BASE + "/api/v1/approvals/"): FakeResponse(201, {"id": "a1"})})
    assert api.send("POST", "/api/v1/approvals/", "tok", {"x": 1}) == {"id": "a1"}
    _, _, kwargs = api.session.calls[0]
    assert kwargs["headers"]["Authorization"] == "Bearer tok" and kwargs["json"] == {"x": 1}


@pytest.mark.parametrize("code,body,exc,text", [
    (401, {"detail": "expired"}, TokenExpired, ""),
    (403, {"detail": "REGIONAL_AUDITOR role required."}, Forbidden, "REGIONAL_AUDITOR"),
    (503, {"detail": "The blockchain service is unavailable: node down"}, ServiceUnavailable, "node down"),
    (400, {"detail": "This tranche has no human approval yet"}, ApiError, "no human approval"),
    (409, {"detail": "Duplicate contribution."}, ApiError, "Duplicate"),
    (500, {}, BackendDown, "HTTP 500"),
])
def test_send_maps_failures_honestly(code, body, exc, text):
    api = make_api({("POST", BASE + "/x/"): FakeResponse(code, body)})
    with pytest.raises(exc) as info:
        api.send("POST", "/x/", "tok", {})
    assert text in str(info.value)


def test_error_message_flattens_drf_bodies():
    assert error_message({"detail": {"detail": "Refused"}}) == "Refused"
    assert error_message({"amount_tnd": ["Too big."], "detail": "x"}) == "amount tnd: Too big.; x"


def test_public_projects_list():
    api = make_api({("GET", BASE + "/api/v1/public/projects/"): FakeResponse(200, [{"id": "p1"}])})
    assert api.public_projects() == [{"id": "p1"}]
