"""
ASGI config for Baladiya-Trust project.

Supports HTTP via Django and WebSocket routes via Django Channels.
Person D integrates Channels consumers onto ``websocket_urlpatterns``.
"""

import os

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()

# WebSocket routes will be populated as realtime contracts are added.
websocket_urlpatterns: list = []

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": AuthMiddlewareStack(URLRouter(websocket_urlpatterns)),
    }
)
