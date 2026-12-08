"""Public sign-up support: the anonymous municipality list used by the dashboard's sign-up form."""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import UserRole
from apps.governance.models import Municipality


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def municipalities(db):
    tunis = Municipality.objects.create(code="TN-TUN-01", name="Tunis", governorate="Tunis")
    sfax = Municipality.objects.create(code="TN-SFX-01", name="Sfax", governorate="Sfax")
    closed = Municipality.objects.create(code="TN-OLD-01", name="Old", governorate="Tunis", is_active=False)
    return tunis, sfax, closed


@pytest.mark.django_db
def test_public_municipality_list_is_anonymous_and_minimal(api_client, municipalities):
    tunis, sfax, closed = municipalities
    resp = api_client.get("/api/auth/municipalities/")
    assert resp.status_code == 200
    ids = {row["id"] for row in resp.data}
    assert ids == {str(tunis.id), str(sfax.id)}  # inactive municipality is not offered
    for row in resp.data:
        assert set(row) == {"id", "name", "governorate"}  # no coordinates, budgets or codes


@pytest.mark.django_db
def test_public_municipality_list_is_read_only(api_client, municipalities):
    assert api_client.post("/api/auth/municipalities/", {"name": "X"}, format="json").status_code == 405


@pytest.mark.django_db
def test_signup_flow_used_by_dashboard(api_client, municipalities):
    """List municipalities anonymously, register in one, then log in with the new account."""
    muni_id = api_client.get("/api/auth/municipalities/").data[0]["id"]
    reg = api_client.post("/api/auth/register/", {
        "username": "new_citizen", "email": "new@example.tn", "password": "StrongPassword!2026",
        "first_name": "New", "last_name": "Citizen", "municipality_id": muni_id, "accept_terms": True,
    }, format="json")
    assert reg.status_code == 201
    assert reg.data["role"] == UserRole.COOP_MEMBER
    login = api_client.post("/api/auth/login/", {"username": "new_citizen", "password": "StrongPassword!2026"},
                            format="json")
    assert login.status_code == 200
    assert login.data["user"]["role"] == UserRole.COOP_MEMBER
