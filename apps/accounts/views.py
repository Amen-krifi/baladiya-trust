"""Authentication views for registration, JWT login, refresh, logout, and profile."""

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.accounts.serializers import (
    LogoutSerializer,
    RegisterSerializer,
    SovereignTokenObtainPairSerializer,
    UserProfileSerializer,
)


class RegisterView(generics.CreateAPIView):
    """POST /api/auth/register/ — Register a COOP_MEMBER bound to an active municipality."""

    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            UserProfileSerializer(user).data,
            status=status.HTTP_201_CREATED,
        )


class SovereignTokenObtainPairView(TokenObtainPairView):
    """POST /api/auth/login/ — Issue access and refresh JWT tokens with role/scope claims."""

    serializer_class = SovereignTokenObtainPairSerializer
    permission_classes = [permissions.AllowAny]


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
