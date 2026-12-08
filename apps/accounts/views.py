"""Authentication views for registration, JWT login, refresh, logout, and profile."""

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.accounts.serializers import (
    LogoutSerializer,
    PublicMunicipalitySerializer,
    RegisterSerializer,
    SovereignTokenObtainPairSerializer,
    UserProfileSerializer,
)
from apps.accounts.models import UserRole
from apps.governance.models import Municipality


class RegisterView(generics.CreateAPIView):
    """POST /api/auth/register/ — Register a COOP_MEMBER bound to an active municipality."""

    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "registration"

    def create(self, request, *args, **kwargs):
        from apps.accounts.models import AccountRequest, AccountRequestStatus

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        AccountRequest.objects.create(
            requested_role=UserRole.COOP_MEMBER, status=AccountRequestStatus.APPROVED, auto_approved=True,
            applicant=user, first_name=user.first_name, last_name=user.last_name, username=user.username,
            email=user.email, requested_municipality=user.municipality, governorate=user.governorate,
            reason="Citizen self-registration (active immediately).", reviewed_at=user.date_joined)
        return Response(
            UserProfileSerializer(user).data,
            status=status.HTTP_201_CREATED,
        )


class PublicMunicipalityListView(generics.ListAPIView):
    """GET /api/auth/municipalities/ — Active municipalities a citizen can register in.

    Public on purpose (the sign-up form needs it before anyone is logged in), so it exposes
    only id, name and governorate: no coordinates, budgets or other data.
    """

    serializer_class = PublicMunicipalitySerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_queryset(self):
        return Municipality.objects.filter(is_active=True).order_by("governorate", "name")


class SovereignTokenObtainPairView(TokenObtainPairView):
    """POST /api/auth/login/ — Issue access and refresh JWT tokens with role/scope claims."""

    serializer_class = SovereignTokenObtainPairSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    # Codes the serializer only raises after the password was checked, so they leak nothing to a guesser.
    EXPLAINED_CODES = ("account_pending", "account_not_approved", "service_account_unavailable")

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        codes = exc.get_codes() if hasattr(exc, "get_codes") else None
        if isinstance(codes, str) and codes in self.EXPLAINED_CODES and isinstance(response.data, dict):
            response.data["code"] = codes
        return response


class SovereignTokenRefreshView(TokenRefreshView):
    """POST /api/auth/refresh/ — Exchange valid refresh token for a new access token."""

    permission_classes = [permissions.AllowAny]


class LogoutView(APIView):
    """POST /api/auth/logout/ — Blacklist the provided refresh token."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"detail": "Logged out successfully."}, status=status.HTTP_205_RESET_CONTENT)


class MeProfileView(generics.RetrieveUpdateAPIView):
    """GET/PATCH /api/auth/me/ — Read or safely update own non-privileged profile fields."""

    serializer_class = UserProfileSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user
