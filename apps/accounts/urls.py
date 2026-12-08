"""Auth URL routes under /api/auth/."""

from django.urls import path

from apps.accounts.password_views import ChangePasswordView, ResetConfirmView, ResetRequestView
from apps.accounts.registration import (
    AccountRequestCancelView,
    AccountRequestRespondView,
    AccountRequestStatusView,
    AccountRequestSubmitView,
    BootstrapAdminView,
)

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
    path("registration-requests/", AccountRequestSubmitView.as_view(), name="auth-registration-request"),
    path("registration-requests/status/", AccountRequestStatusView.as_view(), name="auth-registration-status"),
    path("registration-requests/respond/", AccountRequestRespondView.as_view(), name="auth-registration-respond"),
    path("registration-requests/cancel/", AccountRequestCancelView.as_view(), name="auth-registration-cancel"),
    path("bootstrap-admin/", BootstrapAdminView.as_view(), name="auth-bootstrap-admin"),
    path("municipalities/", PublicMunicipalityListView.as_view(), name="auth-municipalities"),
    path("login/", SovereignTokenObtainPairView.as_view(), name="auth-login"),
    path("refresh/", SovereignTokenRefreshView.as_view(), name="auth-refresh"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeProfileView.as_view(), name="auth-me"),
    path("password/change/", ChangePasswordView.as_view(), name="auth-password-change"),
    path("password/reset/", ResetRequestView.as_view(), name="auth-password-reset"),
    path("password/reset/confirm/", ResetConfirmView.as_view(), name="auth-password-reset-confirm"),
]
