"""Strawberry GraphQL view with SimpleJWT authentication and per-request DataLoaders."""

from django.http import HttpRequest, HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from apps.accounts.authentication import AccountJWTAuthentication as JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from strawberry.django.views import GraphQLView

from apps.graphql.dataloaders import BaladiyaDataLoaders


@method_decorator(csrf_exempt, name="dispatch")
class JwtGraphQLView(GraphQLView):
    """Authenticates Bearer JWT tokens and injects request-scoped batching DataLoaders."""

    def get_context(self, request: HttpRequest, response: HttpResponse) -> dict:
        user = getattr(request, "user", None)

        if not user or not user.is_authenticated:
            auth_header = request.META.get("HTTP_AUTHORIZATION", "")
            if auth_header.startswith("Bearer "):
                jwt_auth = JWTAuthentication()
                try:
                    auth_result = jwt_auth.authenticate(request)
                    if auth_result is not None:
                        user, _ = auth_result
                except InvalidToken:
                    pass

        return {
            "request": request,
            "response": response,
            "user": user,
            "loaders": BaladiyaDataLoaders(),
        }
