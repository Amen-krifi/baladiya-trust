"""Password change (signed in) and password reset by email (signed out).

* Reset answers the same thing whether or not the email exists (no account enumeration).
* The reset link carries Django's one-time token: it expires (PASSWORD_RESET_TIMEOUT) and stops
  working as soon as the password changes. Tokens and passwords are never logged.
* Both reset endpoints are throttled.
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import permissions, serializers, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

User = get_user_model()
GENERIC = "If an active account uses this email, a reset link has been sent to it."


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField()
    new_password = serializers.CharField()

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError({"current_password": "Your current password is not correct."})
        validate_password(attrs["new_password"], user=user)
        return attrs


class ChangePasswordView(APIView):
    """POST /api/auth/password/change/"""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        s = ChangePasswordSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        request.user.set_password(s.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response({"detail": "Password changed. Please sign in again with the new password."})


class ResetRequestView(APIView):
    """POST /api/auth/password/reset/  {email}"""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        email = str(request.data.get("email", "")).strip()
        if not email or "@" not in email:
            raise serializers.ValidationError({"email": "Enter a valid email address."})
        for user in User.objects.filter(email__iexact=email, is_active=True):
            if not user.has_usable_password():
                continue
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            link = f"{settings.DASHBOARD_URL.rstrip('/')}/?reset_uid={uid}&reset_token={token}"
            send_mail("Baladiya-Trust: reset your password",
                      f"Hello {user.username},\n\nOpen this link to choose a new password:\n{link}\n\n"
                      "It works once and expires soon. If you did not ask for it, ignore this email.",
                      settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True)
        return Response({"detail": GENERIC})


class ResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField()

    def validate(self, attrs):
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(attrs["uid"])), is_active=True)
        except (User.DoesNotExist, ValueError, TypeError, OverflowError, Exception):
            user = None
        if user is None or not default_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError({"token": "This reset link is invalid or has expired. Ask for a new one."})
        validate_password(attrs["new_password"], user=user)
        attrs["user"] = user
        return attrs


class ResetConfirmView(APIView):
    """POST /api/auth/password/reset/confirm/  {uid, token, new_password}"""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        s = ResetConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = s.validated_data["user"]
        user.set_password(s.validated_data["new_password"])
        user.save(update_fields=["password"])
        return Response({"detail": "Your password has been changed. You can sign in now."},
                        status=status.HTTP_200_OK)
