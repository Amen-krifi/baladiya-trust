"""Authentication, registration, JWT claim, and profile serializers."""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import exceptions, serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken, TokenError

from apps.accounts.models import UserRole
from apps.governance.models import Municipality

User = get_user_model()


class SovereignTokenObtainPairSerializer(TokenObtainPairSerializer):
    """
    Custom SimpleJWT serializer aligned with the DS2 starter template.

    Embeds official role, municipality_id, governorate, wallet_address, and
    preferred_dialect claims in the issued JWT.
    """

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = user.role
        token["municipality_id"] = str(user.municipality_id) if user.municipality_id else None
        token["governorate"] = user.governorate
        token["wallet_address"] = user.wallet_address or ""
        token["preferred_dialect"] = user.preferred_dialect
        token["is_contractor"] = user.is_contractor
        return token

    def validate(self, attrs):
        # "Username or email": an address that belongs to exactly one account signs in as that account.
        login = str(attrs.get(self.username_field, "")).strip()
        if "@" in login:
            matches = list(User.objects.filter(email__iexact=login).values_list("username", flat=True)[:2])
            if len(matches) == 1:
                attrs[self.username_field] = matches[0]
        try:
            data = super().validate(attrs)
        except exceptions.AuthenticationFailed:
            self._explain_unavailable(attrs)
            raise
        from apps.accounts.authentication import service_identity_problem

        problem = service_identity_problem(self.user)
        if problem:  # active password but revoked/expired machine identity: no new token
            raise exceptions.AuthenticationFailed(problem, code="service_account_unavailable")
        data["user"] = {
            "id": str(self.user.id),
            "username": self.user.username,
            "role": self.user.role,
            "municipality_id": (
                str(self.user.municipality_id) if self.user.municipality_id else None
            ),
            "governorate": self.user.governorate,
            "preferred_dialect": self.user.preferred_dialect,
            "is_contractor": self.user.is_contractor,
        }
        return data


    def _explain_unavailable(self, attrs):
        """Correct password but no access yet: say why (pending request, revoked or expired service).
        Wrong passwords keep the generic answer, so nobody learns which accounts exist."""
        from apps.accounts.authentication import service_identity_problem
        from apps.accounts.models import OPEN_REQUEST_STATUSES, AccountRequest

        user = User.objects.filter(username=attrs.get(self.username_field)).first()
        if user is None or not user.check_password(attrs.get("password") or ""):
            return
        req = AccountRequest.objects.filter(applicant=user).order_by("-submitted_at").first()
        if not user.is_active and req is not None and req.status in OPEN_REQUEST_STATUSES:
            raise exceptions.AuthenticationFailed(
                f"Your {req.requested_role} account request is {req.status}: access is not active yet.",
                code="account_pending")
        if not user.is_active and req is not None:
            raise exceptions.AuthenticationFailed(
                f"Your {req.requested_role} account request was {req.status}.", code="account_not_approved")
        problem = service_identity_problem(user)
        if problem:
            raise exceptions.AuthenticationFailed(problem, code="service_account_unavailable")


class PublicMunicipalitySerializer(serializers.ModelSerializer):
    """Minimal municipality fields for the public sign-up form (no coordinates or budgets)."""

    class Meta:
        model = Municipality
        fields = ("id", "name", "governorate")
        read_only_fields = fields


class RegisterSerializer(serializers.ModelSerializer):
    """
    Public citizen registration serializer.

    Privilege escalation guard: rejects any attempt to self-assign elevated roles
    (REGIONAL_AUDITOR, NATIONAL_ADMIN, AGENT_SERVICE) or is_contractor / staff flags.
    """

    password = serializers.CharField(write_only=True, validators=[validate_password])
    municipality_id = serializers.UUIDField(required=True, write_only=True)
    role = serializers.CharField(required=False, default=UserRole.COOP_MEMBER)
    accept_terms = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "password",
            "first_name",
            "last_name",
            "role",
            "municipality_id",
            "governorate",
            "wallet_address",
            "preferred_dialect",
            "accept_terms",
            "terms_accepted_at",
            "terms_version",
        )
        read_only_fields = ("id", "terms_accepted_at", "terms_version")

    def validate_accept_terms(self, value):
        if not value:
            raise serializers.ValidationError("You must accept the terms of use to create an account.")
        return value

    def validate_role(self, value: str) -> str:
        if value != UserRole.COOP_MEMBER:
            raise serializers.ValidationError(
                "Self-registration is restricted to COOP_MEMBER. Elevated roles must be "
                "provisioned by a NATIONAL_ADMIN."
            )
        return value

    def validate_email(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("An email address is required.")
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account already uses this email address.")
        return value

    def validate_municipality_id(self, value):
        try:
            municipality = Municipality.objects.get(id=value, is_active=True)
        except Municipality.DoesNotExist as exc:
            raise serializers.ValidationError("Active municipality not found.") from exc
        return municipality

    def create(self, validated_data):
        municipality = validated_data.pop("municipality_id")
        password = validated_data.pop("password")
        validated_data["role"] = UserRole.COOP_MEMBER
        validated_data["is_contractor"] = False
        validated_data.setdefault("governorate", municipality.governorate)
        validated_data.pop("accept_terms", None)
        from django.conf import settings
        from django.utils import timezone

        validated_data["terms_accepted_at"] = timezone.now()
        validated_data["terms_version"] = settings.TERMS_VERSION

        user = User(municipality=municipality, **validated_data)
        user.set_password(password)
        user.save()
        return user


class UserProfileSerializer(serializers.ModelSerializer):
    """Authenticated user self-profile serializer (role and municipality are read-only)."""

    municipality_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "role",
            "municipality_id",
            "governorate",
            "wallet_address",
            "preferred_dialect",
            "is_contractor",
            "date_joined",
        )
        read_only_fields = (
            "id",
            "username",
            "role",
            "municipality_id",
            "governorate",
            "is_contractor",
            "date_joined",
        )


class LogoutSerializer(serializers.Serializer):
    """Blacklist a SimpleJWT refresh token on logout."""

    refresh = serializers.CharField(required=True)

    def save(self, **kwargs):
        token_str = self.validated_data["refresh"]
        try:
            token = RefreshToken(token_str)
            token.blacklist()
        except TokenError as exc:
            raise serializers.ValidationError({"refresh": "Invalid or expired refresh token."}) from exc
