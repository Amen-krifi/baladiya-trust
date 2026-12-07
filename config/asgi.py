"""
ASGI config for Baladiya-Trust project.

Supports HTTP via Django and WebSocket routes via Django Channels.
Person D integrates Channels consumers onto ``websocket_urlpatterns``.
"""

import os

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from django.core.asgi import get_asgi_application
from django.urls import path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()

from apps.realtime.auth import JwtAuthMiddleware  # noqa: E402
from apps.realtime.consumers import MunicipalEventsConsumer  # noqa: E402

websocket_urlpatterns: list = [
    path(
        "ws/municipalities/<uuid:municipality_id>/events/",
        MunicipalEventsConsumer.as_asgi(),
    ),
]

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        # Session cookie first, then a JWT bearer header (dashboard) overrides it if present.
        "websocket": AuthMiddlewareStack(JwtAuthMiddleware(URLRouter(websocket_urlpatterns))),
    }
)
