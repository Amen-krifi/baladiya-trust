"""National-admin user management: /api/v1/admin/users/ (NATIONAL_ADMIN only).

Rules (checked here, on the server, whatever the dashboard sends):
  * AGENT_SERVICE accounts cannot be created or assigned here: they are machine accounts created with
    `python manage.py create_service_account` by someone with shell access to the server;
  * creating a NATIONAL_ADMIN, or promoting someone to it, needs the acting admin's own password again;
  * COOP_MEMBER and REGIONAL_AUDITOR need an active municipality; their governorate is taken from it;
  * an admin cannot change their own role or deactivate themselves;
  * no deletion (deactivate instead, so the audit trail keeps pointing at a real account);
  * every change is written to AuditEvent (without any password).
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import UserRole
from apps.accounts.permissions import IsNationalAdmin
from apps.governance.models import AuditEvent, Municipality

User = get_user_model()
HUMAN_ROLES = (UserRole.COOP_MEMBER, UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN)
SCOPED_ROLES = (UserRole.COOP_MEMBER, UserRole.REGIONAL_AUDITOR)
SNAPSHOT = ("username", "email", "first_name", "last_name", "role", "municipality_id", "governorate",
            "is_active", "preferred_dialect")


def snapshot(user):
    return {f: (str(getattr(user, f)) if getattr(user, f) is not None else None) for f in SNAPSHOT}


class AdminUserSerializer(serializers.ModelSerializer):
    municipality_id = serializers.PrimaryKeyRelatedField(
        source="municipality", queryset=Municipality.objects.filter(is_active=True),
        required=False, allow_null=True)
    municipality_name = serializers.CharField(source="municipality.name", read_only=True, default=None)
    password = serializers.CharField(write_only=True, required=False)
    confirm_admin_password = serializers.CharField(write_only=True, required=False)

    class Meta:
        model = User
        fields = ("id", "username", "email", "first_name", "last_name", "role", "municipality_id",
                  "municipality_name", "governorate", "preferred_dialect", "is_active", "is_contractor",
                  "date_joined", "last_login", "password", "confirm_admin_password")
        read_only_fields = ("id", "governorate", "is_contractor", "date_joined", "last_login")

    def validate_role(self, value):
        if value not in HUMAN_ROLES:
            raise serializers.ValidationError(
                "AGENT_SERVICE accounts are machine accounts: create them on the server with "
                "`python manage.py create_service_account`, not from the dashboard.")
        return value

    def validate_email(self, value):
        value = (value or "").strip()
        if value and User.objects.filter(email__iexact=value).exclude(pk=getattr(self.instance, "pk", None)).exists():
            raise serializers.ValidationError("Another account already uses this email.")
        return value

    def validate(self, attrs):
        request = self.context["request"]
        instance = self.instance
        role = attrs.get("role", instance.role if instance else None)
        if role is None:
            raise serializers.ValidationError({"role": "A role is required."})
        if instance is not None and instance.role == UserRole.AGENT_SERVICE:
            raise serializers.ValidationError({"role": "Service accounts are not managed here."})
        municipality = attrs.get("municipality", instance.municipality if instance else None)
        if role in SCOPED_ROLES and municipality is None:
            raise serializers.ValidationError({"municipality_id": f"A {role} account needs a municipality."})
        if instance is None and not attrs.get("password"):
            raise serializers.ValidationError({"password": "An initial password is required."})
        if attrs.get("password"):
            validate_password(attrs["password"], user=instance)
        if instance is not None and instance.pk == request.user.pk:
            if "role" in attrs and attrs["role"] != instance.role:
                raise serializers.ValidationError({"role": "You cannot change your own role."})
            if attrs.get("is_active") is False:
                raise serializers.ValidationError({"is_active": "You cannot deactivate your own account."})
        if instance is not None and attrs.get("is_active") is True and not instance.is_active:
            from apps.accounts.models import OPEN_REQUEST_STATUSES, AccountRequest
            if AccountRequest.objects.filter(applicant=instance, status__in=OPEN_REQUEST_STATUSES).exists():
                raise serializers.ValidationError({"is_active": "This account has an open account request: "
                                                                "approve or reject it on the account requests page."})
        becomes_admin = role == UserRole.NATIONAL_ADMIN and (instance is None or instance.role != role)
        if becomes_admin and not request.user.check_password(attrs.get("confirm_admin_password") or ""):
            raise serializers.ValidationError({"confirm_admin_password":
                                               "Re-enter your own password to grant NATIONAL_ADMIN."})
        return attrs

    def _apply(self, user, data):
        data.pop("confirm_admin_password", None)
        password = data.pop("password", None)
        for field, value in data.items():
            setattr(user, field, value)
        if user.role == UserRole.NATIONAL_ADMIN and "municipality" in data and data["municipality"] is None:
            user.municipality = None
        if user.municipality is not None:
            user.governorate = user.municipality.governorate
        if password:
            user.set_password(password)
        return user

    def create(self, validated_data):
        user = self._apply(User(), validated_data)
        user.save()
        return user

    def update(self, instance, validated_data):
        user = self._apply(instance, validated_data)
        user.save()
        return user


class AdminUserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                       mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = AdminUserSerializer
    permission_classes = [IsNationalAdmin]
    search_fields = ("username", "email", "first_name", "last_name")
    filterset_fields = ("role", "is_active", "governorate", "municipality")
    ordering_fields = ("username", "date_joined", "role")

    def get_queryset(self):
        return User.objects.select_related("municipality").order_by("username")

    def _audit(self, action_name, user, before, reason=""):
        AuditEvent.objects.create(
            municipality=user.municipality, actor=self.request.user, actor_role=self.request.user.role,
            action=action_name, target_type="USER", target_id=str(user.pk), reason=reason,
            before_state=before, after_state=snapshot(user))

    @transaction.atomic
    def perform_create(self, serializer):
        user = serializer.save()
        self._audit("USER_CREATED", user, {})

    @transaction.atomic
    def perform_update(self, serializer):
        before = snapshot(serializer.instance)
        password_changed = bool(serializer.validated_data.get("password"))
        user = serializer.save()
        self._audit("USER_UPDATED", user, before, "password reset by admin" if password_changed else "")

    @action(detail=True, methods=["get"])
    def activity(self, request, pk=None):
        """The last 50 audit events this account performed, or that targeted it."""
        user = self.get_object()
        events = (AuditEvent.objects.filter(actor=user) | AuditEvent.objects.filter(
            target_type="USER", target_id=str(user.pk))).order_by("-created_at")[:50]
        return Response([{"created_at": e.created_at, "action": e.action, "target_type": e.target_type,
                          "target_id": e.target_id, "actor": e.actor.username if e.actor else None,
                          "reason": e.reason} for e in events])
