"""JWT login for WebSockets (Person D).

The REST API uses SimpleJWT bearer tokens, but Channels' ``AuthMiddlewareStack``
only knows browser session cookies. This middleware reads an
``Authorization: Bearer <access token>`` header from the WebSocket handshake
(the dashboard's server-side client sends one) and sets ``scope["user"]``.

Tokens are never read from the URL: query strings end up in access logs.
Without a valid header the user from the session middleware is kept.
"""

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from apps.accounts.authentication import AccountJWTAuthentication as JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken, TokenError


def bearer_token(scope):
    """The raw token from the handshake's Authorization header, or None."""
    for name, value in scope.get("headers", []):
        if name.lower() == b"authorization":
            parts = value.decode("latin-1").split()
            if len(parts) == 2 and parts[0].lower() == "bearer":
                return parts[1]
            return None
    return None


@database_sync_to_async
def user_from_token(raw_token):
    """Validate the access token and load its active user; None if anything is wrong."""
    auth = JWTAuthentication()
    try:
        validated = auth.get_validated_token(raw_token)
        return auth.get_user(validated)
    except (InvalidToken, TokenError, AuthenticationFailed):
        return None


class JwtAuthMiddleware(BaseMiddleware):
    async def __call__(self, scope, receive, send):
        token = bearer_token(scope)
        if token is not None:
            user = await user_from_token(token)
            if user is not None:
                scope = dict(scope, user=user)
            else:
                from django.contrib.auth.models import AnonymousUser

                scope = dict(scope, user=AnonymousUser())  # a bad token never falls back to a cookie
        return await super().__call__(scope, receive, send)
