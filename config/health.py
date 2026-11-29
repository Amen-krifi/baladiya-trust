"""Health and readiness endpoints for Docker and service orchestration."""

from django.db import connections
from django.db.utils import OperationalError
from django.http import HttpRequest, JsonResponse


def liveness_view(request: HttpRequest) -> JsonResponse:
    """Lightweight liveness check confirming Django is serving HTTP requests."""
    return JsonResponse({"status": "ok", "service": "baladiya-trust-backend"})


def readiness_view(request: HttpRequest) -> JsonResponse:
    """Readiness check verifying database connectivity."""
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except OperationalError:
        return JsonResponse(
            {"status": "unavailable", "database": "error"},
            status=503,
        )
    return JsonResponse({"status": "ready", "database": "ok"})
