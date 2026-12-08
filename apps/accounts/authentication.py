"""JWT authentication that also refuses expired or revoked service identities.

SimpleJWT already refuses inactive users on every request. A service account can also carry an expiry
date (ServiceIdentity.expires_at): once it is past, its tokens are refused everywhere (REST, GraphQL and
WebSocket all authenticate through this class).
"""

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed


def service_identity_problem(user):
    """None when the account may be used, else a short reason."""
    ident = getattr(user, "service_identity", None) if getattr(user, "role", "") == "AGENT_SERVICE" else None
    if ident is None:
        return None
    if ident.revoked_at:
        return "This service account was revoked."
    if ident.is_expired():
        return "This service account has expired."
    return None


class AccountJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        problem = service_identity_problem(user)
        if problem:
            raise AuthenticationFailed(problem, code="service_account_unavailable")
        return user
