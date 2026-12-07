"""Auth URL routes under /api/auth/."""

from django.urls import path

from apps.accounts.views import (
    LogoutView,
    MeProfileView,
    PublicMunicipalityListView,
    RegisterView,
    SovereignTokenObtainPairView,
    SovereignTokenRefreshView,
)

urlpatterns = [
    path("register/", RegisterView.as_view(), name="auth-register"),
    path("municipalities/", PublicMunicipalityListView.as_view(), name="auth-municipalities"),
    path("login/", SovereignTokenObtainPairView.as_view(), name="auth-login"),
    path("refresh/", SovereignTokenRefreshView.as_view(), name="auth-refresh"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeProfileView.as_view(), name="auth-me"),
]
