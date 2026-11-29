"""Phase 1 foundation verification tests."""

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
import pytest

from apps.accounts.models import StakeholderUser, UserRole
from config.logging_filters import RedactingFilter


def test_custom_user_model_configured():
    assert settings.AUTH_USER_MODEL == "accounts.User"
    user_model = get_user_model()
    assert user_model._meta.db_table == "accounts_user"
    assert StakeholderUser is user_model
    for field_name in ("role", "municipality", "governorate", "wallet_address", "preferred_dialect"):
        assert user_model._meta.get_field(field_name) is not None


def test_official_role_enum_values_preserved():
    assert set(UserRole.values) == {
        "COOP_MEMBER",
        "REGIONAL_AUDITOR",
        "NATIONAL_ADMIN",
        "AGENT_SERVICE",
    }


def test_asgi_and_wsgi_applications_importable():
    from config.asgi import application as asgi_app
    from config.wsgi import application as wsgi_app

    assert asgi_app is not None
    assert wsgi_app is not None


def test_logging_redacting_filter_masks_secrets():
    record = logging.LogRecord(
        name="baladiya.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="token=super-secret-value password=my-pass cin=12345678",
        args=(),
        exc_info=None,
    )
    assert RedactingFilter().filter(record) is True
    assert "super-secret-value" not in record.msg
    assert "my-pass" not in record.msg
    assert "12345678" not in record.msg
    assert "[REDACTED]" in record.msg


@pytest.mark.django_db
def test_health_and_readiness_endpoints(client):
    live = client.get("/api/health/")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"

    ready = client.get("/api/ready/")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "database": "ok"}
