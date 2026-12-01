"""Consistent DRF exception handler for Baladiya-Trust API."""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from pydantic import ValidationError as PydanticValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler


def custom_exception_handler(exc, context):
    """Normalize Django/Pydantic ValidationError and DB IntegrityError into HTTP 400/409."""
    if isinstance(exc, DjangoValidationError):
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)

    if isinstance(exc, PydanticValidationError):
        return Response({"detail": exc.errors()}, status=status.HTTP_400_BAD_REQUEST)

    response = exception_handler(exc, context)
    if response is not None:
        return response

    if isinstance(exc, IntegrityError):
        return Response(
            {"detail": "Database constraint violation or duplicate unique identifier."},
            status=status.HTTP_409_CONFLICT,
        )

    return None
