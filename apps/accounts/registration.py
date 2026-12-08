"""Account requests: citizens register directly; auditors, national admins and service accounts ask.

Rules enforced here (never in the dashboard):
  * choosing a role grants nothing. A staff applicant gets an INACTIVE account with the citizen role and no
    municipality; only a NATIONAL_ADMIN approval turns it into a REGIONAL_AUDITOR / NATIONAL_ADMIN account.
  * a service request creates no account at all until it is approved; its password is generated on the
    server and returned once, in the approval response, and never stored in clear.
  * nobody approves their own request; a request is decided once (row lock); every decision is audited.
  * the first NATIONAL_ADMIN can be created once with BOOTSTRAP_ADMIN_SECRET (environment), and never again.

Public endpoints (throttled, scope "registration"):
  POST /api/auth/registration-requests/              submit (multipart when a document is attached)
  POST /api/auth/registration-requests/status/       applicant checks status (username/email + password,
                                                     or request id + contact email for a service request)
  POST /api/auth/registration-requests/respond/      applicant answers "additional information required"
  POST /api/auth/registration-requests/cancel/       applicant withdraws an open request
  POST /api/auth/bootstrap-admin/                    first national admin, secret-protected, one time only
National admin endpoints:
  GET  /api/v1/admin/registration-requests/          list (filters: status, requested_role)
  GET  /api/v1/admin/registration-requests/{id}/
  GET  /api/v1/admin/registration-requests/{id}/document/
  POST /api/v1/admin/registration-requests/{id}/approve/ | reject/ | request-info/
  GET  /api/v1/admin/service-accounts/               POST {id}/rotate/ | {id}/revoke/
"""

import hmac
from datetime import datetime, time
import re
import secrets
import types
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.storage import default_storage
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import FileResponse
from django.utils import timezone
from rest_framework import exceptions, mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import (
    OPEN_REQUEST_STATUSES,
    AccountRequest,
    AccountRequestStatus,
    ServiceEnvironment,
    ServiceIdentity,
    ServicePermission,
    UserRole,
)
from apps.accounts.permissions import IsNationalAdmin
from apps.governance.models import AuditEvent, Municipality

User = get_user_model()
REQUESTABLE_ROLES = (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN, UserRole.AGENT_SERVICE)
HUMAN_ROLES = (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN)


# ------------------------------------------------------------------ helpers
def _audit(action_name, actor, request_obj, reason="", before=None, after=None, municipality=None):
    AuditEvent.objects.create(
        municipality=municipality, actor=actor, actor_role=getattr(actor, "role", "") or "",
        action=action_name, target_type="ACCOUNT_REQUEST", target_id=str(request_obj.pk), reason=reason,
        before_state=before or {}, after_state=after or {})


def _email(to, subject, body):
    """Best effort: a mail failure never blocks a decision (the status page shows it too)."""
    if not to:
        return
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to], fail_silently=True)
    except Exception:  # noqa: BLE001
        pass


def _notify_admins(req):
    from apps.notifications.services import notify

    who = req.username or req.service_name
    notify(User.objects.filter(role=UserRole.NATIONAL_ADMIN, is_active=True), "ACCOUNT_REQUEST",
           f"Demande de compte {req.requested_role} : {who}",
           f"Soumise le {timezone.localtime(req.submitted_at):%d/%m/%Y %H:%M}. À examiner dans "
           f"« Demandes de création de comptes ».", severity="WARNING",
           municipality_id=req.requested_municipality_id, target_type="ACCOUNT_REQUEST", target_id=req.pk)


def expire_stale_requests():
    """Open requests older than ACCOUNT_REQUEST_TTL_DAYS become EXPIRED (checked whenever requests are read)."""
    limit = timezone.now() - timedelta(days=settings.ACCOUNT_REQUEST_TTL_DAYS)
    return AccountRequest.objects.filter(status__in=OPEN_REQUEST_STATUSES, submitted_at__lt=limit).update(
        status=AccountRequestStatus.EXPIRED, updated_at=timezone.now())


def blacklist_all_tokens(user):
    """End every refresh token of this account (used on rotation and revocation)."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def _service_username(name):
    base = "svc-" + (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "service")
    candidate, n = base, 2
    while User.objects.filter(username=candidate).exists():
        candidate, n = f"{base}-{n}", n + 1
    return candidate


def public_status(req):
    """What the applicant may see about their own request (no reviewer identity, no internal notes)."""
    return {"id": str(req.pk), "requested_role": req.requested_role, "status": req.status,
            "submitted_at": req.submitted_at, "reviewed_at": req.reviewed_at,
            "decision_reason": req.decision_reason if req.status == AccountRequestStatus.REJECTED else "",
            "information_requested": req.information_requested
            if req.status == AccountRequestStatus.ADDITIONAL_INFORMATION_REQUIRED else ""}


# ------------------------------------------------------------------ submission
class AccountRequestSubmitSerializer(serializers.Serializer):
    requested_role = serializers.ChoiceField(choices=[r.value for r in REQUESTABLE_ROLES])
    # human applicants
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField()
    phone = serializers.RegexField(r"^[+0-9 ()-]{6,32}$", required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    requested_municipality_id = serializers.UUIDField(required=False, allow_null=True)
    organization = serializers.CharField(max_length=200, required=False, allow_blank=True)
    position = serializers.CharField(max_length=200, required=False, allow_blank=True)
    reason = serializers.CharField(max_length=4000)
    document = serializers.FileField(required=False, allow_null=True)
    # service requests
    service_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    service_description = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    technical_owner = serializers.CharField(max_length=200, required=False, allow_blank=True)
    responsible_admin = serializers.CharField(max_length=200, required=False, allow_blank=True)
    requested_permissions = serializers.ListField(
        child=serializers.ChoiceField(choices=ServicePermission.choices), required=False)
    environment = serializers.ChoiceField(choices=ServiceEnvironment.choices, required=False)
    service_expires_at = serializers.DateField(required=False, allow_null=True)

    def validate(self, attrs):
        role = attrs["requested_role"]
        email = attrs["email"].strip()
        attrs["email"] = email
        errors = {}
        if len(attrs.get("reason", "").strip()) < 20:
            errors["reason"] = "Explain the request in at least 20 characters."
        if role in HUMAN_ROLES:
            for field in ("first_name", "last_name", "username", "password", "organization", "position"):
                if not str(attrs.get(field) or "").strip():
                    errors[field] = "This field is required."
            username = str(attrs.get("username") or "").strip()
            attrs["username"] = username
            if username and User.objects.filter(username__iexact=username).exists():
                errors["username"] = "This username is already taken."
            if User.objects.filter(email__iexact=email).exists():
                errors["email"] = "An account already uses this email address."
            if attrs.get("password"):
                try:
                    validate_password(attrs["password"], user=User(username=username, email=email))
                except Exception as exc:  # noqa: BLE001  (django ValidationError -> field error)
                    errors["password"] = list(getattr(exc, "messages", [str(exc)]))
            if role == UserRole.REGIONAL_AUDITOR:
                mid = attrs.get("requested_municipality_id")
                muni = Municipality.objects.filter(id=mid, is_active=True).first() if mid else None
                if muni is None:
                    errors["requested_municipality_id"] = "Choose an active municipality."
                attrs["municipality"] = muni
            else:
                attrs["municipality"] = None
        else:
            for field in ("service_name", "service_description", "technical_owner", "responsible_admin"):
                if not str(attrs.get(field) or "").strip():
                    errors[field] = "This field is required."
            if not attrs.get("requested_permissions"):
                errors["requested_permissions"] = "Choose at least one permission."
            if not attrs.get("environment"):
                errors["environment"] = "Choose an environment."
            if attrs.get("service_expires_at") and attrs["service_expires_at"] <= timezone.localdate():
                errors["service_expires_at"] = "The expiry date must be in the future."
            attrs["municipality"] = None
        duplicate = AccountRequest.objects.filter(status__in=OPEN_REQUEST_STATUSES, requested_role=role)
        if role in HUMAN_ROLES:
            duplicate = duplicate.filter(email__iexact=email)
        else:
            duplicate = duplicate.filter(service_name__iexact=str(attrs.get("service_name") or "").strip())
        if duplicate.exists():
            errors["non_field_errors"] = ["An open request already exists for this applicant or service."]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


def _store_document(upload, owner_id):
    if not upload:
        return {}
    from apps.works.evidence import validate_and_store_evidence_upload

    stored = validate_and_store_evidence_upload(upload, actor=types.SimpleNamespace(id=owner_id))
    return {"document_ref": stored["evidence_ref"], "document_hash": stored["evidence_hash"],
            "document_content_type": stored["content_type"]}


@transaction.atomic
def submit_request(data):
    role = data["requested_role"]
    applicant = None
    if role in HUMAN_ROLES:
        # Inactive, citizen role, no municipality: holds the login, grants nothing until approved.
        applicant = User(username=data["username"], email=data["email"], first_name=data["first_name"].strip(),
                         last_name=data["last_name"].strip(), role=UserRole.COOP_MEMBER, is_active=False,
                         governorate=data["municipality"].governorate if data["municipality"] else "")
        applicant.set_password(data["password"])
        try:
            applicant.save()
        except IntegrityError as exc:
            raise exceptions.ValidationError({"username": "This username is already taken."}) from exc
    req = AccountRequest.objects.create(
        requested_role=role, applicant=applicant,
        first_name=(data.get("first_name") or "").strip(), last_name=(data.get("last_name") or "").strip(),
        username=data.get("username") or "", email=data["email"], phone=data.get("phone") or "",
        requested_municipality=data["municipality"],
        governorate=data["municipality"].governorate if data["municipality"] else "",
        organization=(data.get("organization") or "").strip(), position=(data.get("position") or "").strip(),
        reason=data["reason"].strip(),
        service_name=(data.get("service_name") or "").strip(),
        service_description=(data.get("service_description") or "").strip(),
        technical_owner=(data.get("technical_owner") or "").strip(),
        responsible_admin=(data.get("responsible_admin") or "").strip(),
        requested_permissions=sorted(set(data.get("requested_permissions") or [])),
        environment=data.get("environment") or "", service_expires_at=data.get("service_expires_at"))
    doc = _store_document(data.get("document"), applicant.pk if applicant else f"request-{req.pk}")
    if doc:
        for k, v in doc.items():
            setattr(req, k, v)
        req.save(update_fields=[*doc.keys(), "updated_at"])
    _audit("ACCOUNT_REQUEST_SUBMITTED", None, req, after={"requested_role": role, "status": req.status},
           municipality=req.requested_municipality)
    transaction.on_commit(lambda: _notify_admins(req))
    return req


class AccountRequestSubmitView(APIView):
    permission_classes = [permissions.AllowAny]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "registration"

    def post(self, request):
        data = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
        if hasattr(request.data, "getlist"):  # multipart: lists arrive as repeated keys
            data = {k: request.data.get(k) for k in request.data}
            data["requested_permissions"] = request.data.getlist("requested_permissions")
            if request.FILES.get("document"):
                data["document"] = request.FILES["document"]
        serializer = AccountRequestSubmitSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        req = submit_request(serializer.validated_data)
        return Response(public_status(req), status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ applicant self-service
def _find_own_request(data):
    """Identify the applicant without a session: login + password for people, request id + contact email
    for a service request. The same 404 answer is given whatever was wrong (no account enumeration)."""
    not_found = exceptions.NotFound("No request matches these details.")
    login = str(data.get("login") or "").strip()
    if login:
        user = (User.objects.filter(email__iexact=login).first() if "@" in login
                else User.objects.filter(username=login).first())
        if user is None or not user.check_password(str(data.get("password") or "")):
            raise not_found
        req = AccountRequest.objects.filter(applicant=user).order_by("-submitted_at").first()
    else:
        try:
            req = AccountRequest.objects.filter(pk=data.get("request_id"),
                                                email__iexact=str(data.get("email") or "").strip()).first()
        except (ValueError, DjangoValidationError):  # not a UUID: same answer as a wrong email
            req = None
    if req is None:
        raise not_found
    return req


class _SelfServiceView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "registration"


class AccountRequestStatusView(_SelfServiceView):
    def post(self, request):
        expire_stale_requests()
        return Response(public_status(_find_own_request(request.data)))


class AccountRequestRespondView(_SelfServiceView):
    @transaction.atomic
    def post(self, request):
        req = _find_own_request(request.data)
        req = AccountRequest.objects.select_for_update().get(pk=req.pk)
        if req.status != AccountRequestStatus.ADDITIONAL_INFORMATION_REQUIRED:
            raise exceptions.ValidationError({"status": "No additional information is being requested."})
        answer = str(request.data.get("response") or "").strip()
        if len(answer) < 5:
            raise exceptions.ValidationError({"response": "Write your answer."})
        req.applicant_response = (req.applicant_response + "\n\n" if req.applicant_response else "") + answer
        req.status = AccountRequestStatus.PENDING_APPROVAL
        req.save(update_fields=["applicant_response", "status", "updated_at"])
        _audit("ACCOUNT_REQUEST_INFO_PROVIDED", None, req, after={"status": req.status})
        transaction.on_commit(lambda: _notify_admins(req))
        return Response(public_status(req))


class AccountRequestCancelView(_SelfServiceView):
    @transaction.atomic
    def post(self, request):
        req = _find_own_request(request.data)
        req = AccountRequest.objects.select_for_update().get(pk=req.pk)
        if req.status not in OPEN_REQUEST_STATUSES:
            raise exceptions.ValidationError({"status": "This request is no longer open."})
        req.status = AccountRequestStatus.CANCELLED
        req.save(update_fields=["status", "updated_at"])
        _audit("ACCOUNT_REQUEST_CANCELLED", None, req, after={"status": req.status})
        return Response(public_status(req))


# ------------------------------------------------------------------ first administrator
def bootstrap_first_admin(*, secret, username, email, password, first_name="", last_name=""):
    configured = getattr(settings, "BOOTSTRAP_ADMIN_SECRET", "") or ""
    if not configured:
        raise exceptions.NotFound("Bootstrap is not enabled on this server.")
    if not hmac.compare_digest(str(secret or "").encode(), configured.encode()):
        raise exceptions.PermissionDenied("Invalid bootstrap secret.")
    if AuditEvent.objects.filter(action="ADMIN_BOOTSTRAPPED").exists() or \
            User.objects.filter(role=UserRole.NATIONAL_ADMIN, is_active=True).exists():
        raise exceptions.PermissionDenied("Bootstrap is closed: a national administrator already exists.")
    if User.objects.filter(username__iexact=username).exists() or User.objects.filter(email__iexact=email).exists():
        raise exceptions.ValidationError({"username": "This username or email is already used."})
    if len(password or "") < 12:
        raise exceptions.ValidationError({"password": "Use at least 12 characters."})
    validate_password(password, user=User(username=username, email=email))
    with transaction.atomic():
        user = User(username=username, email=email, first_name=first_name, last_name=last_name,
                    role=UserRole.NATIONAL_ADMIN, is_active=True, governorate="Tunis")
        user.set_password(password)
        user.save()
        AuditEvent.objects.create(actor=user, actor_role=user.role, action="ADMIN_BOOTSTRAPPED",
                                  target_type="USER", target_id=str(user.pk),
                                  reason="First national administrator (secret-protected bootstrap).",
                                  after_state={"username": user.username, "role": user.role})
    return user


class BootstrapAdminView(_SelfServiceView):
    def post(self, request):
        d = request.data
        user = bootstrap_first_admin(secret=d.get("secret"), username=str(d.get("username") or "").strip(),
                                     email=str(d.get("email") or "").strip(), password=d.get("password"),
                                     first_name=str(d.get("first_name") or ""), last_name=str(d.get("last_name") or ""))
        return Response({"username": user.username, "role": user.role}, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ national admin review
class AdminAccountRequestSerializer(serializers.ModelSerializer):
    requested_municipality_name = serializers.CharField(source="requested_municipality.name", read_only=True,
                                                        default=None)
    reviewed_by_username = serializers.CharField(source="reviewed_by.username", read_only=True, default=None)
    has_document = serializers.SerializerMethodField()

    class Meta:
        model = AccountRequest
        exclude = ("document_ref", "service_account")

    def get_has_document(self, obj):
        return bool(obj.document_ref)


class DecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    municipality_id = serializers.UUIDField(required=False, allow_null=True)
    confirm_admin_password = serializers.CharField(write_only=True, required=False, allow_blank=True)


class AdminAccountRequestViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = AdminAccountRequestSerializer
    permission_classes = [IsNationalAdmin]
    filterset_fields = ("status", "requested_role")
    search_fields = ("username", "email", "first_name", "last_name", "organization", "service_name")

    def get_queryset(self):
        expire_stale_requests()
        return AccountRequest.objects.select_related("requested_municipality", "reviewed_by").order_by("-submitted_at")

    def _locked_open(self, pk):
        req = AccountRequest.objects.select_for_update().filter(pk=pk).first()
        if req is None:
            raise exceptions.NotFound()
        if req.status not in OPEN_REQUEST_STATUSES:
            raise exceptions.ValidationError({"status": f"This request was already processed ({req.status})."})
        if req.applicant_id and req.applicant_id == self.request.user.pk:
            raise exceptions.PermissionDenied("You cannot decide on your own account request.")
        return req

    @action(detail=True, methods=["get"])
    def document(self, request, pk=None):
        req = self.get_object()
        if not req.document_ref or not default_storage.exists(req.document_ref):
            raise exceptions.NotFound("No document.")
        _audit("ACCOUNT_REQUEST_DOCUMENT_VIEWED", request.user, req)
        return FileResponse(default_storage.open(req.document_ref, "rb"),
                            content_type=req.document_content_type or "application/octet-stream")

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request, pk=None):
        params = DecisionSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        req = self._locked_open(pk)
        reason = params.validated_data.get("reason", "").strip()
        before = {"status": req.status}
        body = {}
        if req.requested_role == UserRole.NATIONAL_ADMIN and not request.user.check_password(
                params.validated_data.get("confirm_admin_password") or ""):
            raise exceptions.ValidationError({"confirm_admin_password":
                                              "Re-enter your own password to grant NATIONAL_ADMIN."})
        if req.requested_role in HUMAN_ROLES:
            user = req.applicant
            if user is None:
                raise exceptions.ValidationError({"applicant": "The applicant account no longer exists."})
            muni = None
            if req.requested_role == UserRole.REGIONAL_AUDITOR:
                mid = params.validated_data.get("municipality_id") or req.requested_municipality_id
                muni = Municipality.objects.filter(id=mid, is_active=True).first() if mid else None
                if muni is None:
                    raise exceptions.ValidationError({"municipality_id": "Choose an active municipality."})
            user.role = req.requested_role
            user.municipality = muni
            user.governorate = muni.governorate if muni else (user.governorate or "Tunis")
            user.is_active = True
            user.save(update_fields=["role", "municipality", "governorate", "is_active", "updated_at"])
            if muni is not None and muni.pk != req.requested_municipality_id:
                reason = (reason + " " if reason else "") + f"(municipality set to {muni.name})"
            AuditEvent.objects.create(municipality=muni, actor=request.user, actor_role=request.user.role,
                                      action="USER_ACTIVATED_FROM_REQUEST", target_type="USER",
                                      target_id=str(user.pk), reason=reason,
                                      after_state={"role": user.role, "is_active": True,
                                                   "municipality": str(muni.pk) if muni else None})
            _email(user.email, "Baladiya-Trust : compte activé",
                   f"Votre demande de compte {req.requested_role} a été approuvée. Vous pouvez vous connecter.")
        else:
            password = secrets.token_urlsafe(32)
            user = User(username=_service_username(req.service_name), email="", role=UserRole.AGENT_SERVICE,
                        is_active=True, governorate="Tunis")
            user.set_password(password)
            user.save()
            expires = None
            if req.service_expires_at:
                expires = timezone.make_aware(datetime.combine(req.service_expires_at, time.min))
            ServiceIdentity.objects.create(
                user=user, service_name=req.service_name, description=req.service_description,
                technical_owner=req.technical_owner, responsible_admin=request.user,
                permissions=req.requested_permissions, environment=req.environment or ServiceEnvironment.LOCAL_DEMO,
                expires_at=expires, request=req)
            req.service_account = user
            # Shown once to the approving admin, in this response only. Never stored in clear.
            body["credentials"] = {"username": user.username, "password": password,
                                   "note": "Shown once. Store it in the service's secret manager now."}
        req.status = AccountRequestStatus.APPROVED
        req.reviewed_by, req.reviewed_at, req.decision_reason = request.user, timezone.now(), reason
        req.save(update_fields=["status", "reviewed_by", "reviewed_at", "decision_reason", "service_account",
                                "updated_at"])
        _audit("ACCOUNT_REQUEST_APPROVED", request.user, req, reason, before, {"status": req.status},
               municipality=req.requested_municipality)
        body.update(AdminAccountRequestSerializer(req).data)
        return Response(body)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reject(self, request, pk=None):
        params = DecisionSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        reason = params.validated_data.get("reason", "").strip()
        if len(reason) < 5:
            raise exceptions.ValidationError({"reason": "Give the reason for the rejection."})
        req = self._locked_open(pk)
        before = {"status": req.status}
        req.status = AccountRequestStatus.REJECTED
        req.reviewed_by, req.reviewed_at, req.decision_reason = request.user, timezone.now(), reason
        req.save(update_fields=["status", "reviewed_by", "reviewed_at", "decision_reason", "updated_at"])
        _audit("ACCOUNT_REQUEST_REJECTED", request.user, req, reason, before, {"status": req.status},
               municipality=req.requested_municipality)
        _email(req.email, "Baladiya-Trust : demande de compte refusée",
               f"Votre demande de compte {req.requested_role} a été refusée. Motif : {reason}")
        return Response(AdminAccountRequestSerializer(req).data)

    @action(detail=True, methods=["post"], url_path="request-info")
    @transaction.atomic
    def request_info(self, request, pk=None):
        params = DecisionSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        question = params.validated_data.get("reason", "").strip()
        if len(question) < 5:
            raise exceptions.ValidationError({"reason": "Say what information is missing."})
        req = self._locked_open(pk)
        before = {"status": req.status}
        req.status = AccountRequestStatus.ADDITIONAL_INFORMATION_REQUIRED
        req.information_requested = question
        req.save(update_fields=["status", "information_requested", "updated_at"])
        _audit("ACCOUNT_REQUEST_INFO_REQUESTED", request.user, req, question, before, {"status": req.status},
               municipality=req.requested_municipality)
        _email(req.email, "Baladiya-Trust : informations complémentaires demandées",
               f"Pour votre demande de compte {req.requested_role} : {question}")
        return Response(AdminAccountRequestSerializer(req).data)


# ------------------------------------------------------------------ service accounts
class ServiceIdentitySerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    is_active = serializers.BooleanField(source="user.is_active", read_only=True)
    last_used_at = serializers.DateTimeField(source="user.last_login", read_only=True)
    responsible_admin_username = serializers.CharField(source="responsible_admin.username", read_only=True,
                                                       default=None)
    state = serializers.SerializerMethodField()

    class Meta:
        model = ServiceIdentity
        fields = ("id", "username", "service_name", "description", "technical_owner", "responsible_admin_username",
                  "permissions", "environment", "expires_at", "revoked_at", "last_rotated_at", "created_at",
                  "is_active", "last_used_at", "state")

    def get_state(self, obj):
        if obj.revoked_at:
            return "REVOKED"
        if obj.is_expired():
            return "EXPIRED"
        return "ACTIVE" if obj.user.is_active else "INACTIVE"


class ServiceIdentityViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = ServiceIdentitySerializer
    permission_classes = [IsNationalAdmin]

    def get_queryset(self):
        return ServiceIdentity.objects.select_related("user", "responsible_admin")

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def rotate(self, request, pk=None):
        ident = ServiceIdentity.objects.select_for_update().select_related("user").get(pk=self.get_object().pk)
        if ident.revoked_at:
            raise exceptions.ValidationError({"state": "A revoked service account cannot be rotated."})
        password = secrets.token_urlsafe(32)
        ident.user.set_password(password)
        ident.user.save(update_fields=["password", "updated_at"])
        blacklist_all_tokens(ident.user)
        ident.last_rotated_at = timezone.now()
        ident.save(update_fields=["last_rotated_at"])
        AuditEvent.objects.create(actor=request.user, actor_role=request.user.role, action="SERVICE_CREDENTIAL_ROTATED",
                                  target_type="USER", target_id=str(ident.user.pk),
                                  reason=str(request.data.get("reason") or ""))
        return Response({**ServiceIdentitySerializer(ident).data,
                         "credentials": {"username": ident.user.username, "password": password,
                                         "note": "Shown once. Earlier refresh tokens are revoked."}})

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def revoke(self, request, pk=None):
        ident = ServiceIdentity.objects.select_for_update().select_related("user").get(pk=self.get_object().pk)
        if ident.revoked_at:
            raise exceptions.ValidationError({"state": "Already revoked."})
        reason = str(request.data.get("reason") or "").strip()
        if len(reason) < 5:
            raise exceptions.ValidationError({"reason": "Give the reason for the revocation."})
        ident.revoked_at, ident.revoked_by = timezone.now(), request.user
        ident.save(update_fields=["revoked_at", "revoked_by"])
        ident.user.is_active = False  # every token is refused from now on (SimpleJWT checks is_active)
        ident.user.save(update_fields=["is_active", "updated_at"])
        blacklist_all_tokens(ident.user)
        AuditEvent.objects.create(actor=request.user, actor_role=request.user.role, action="SERVICE_ACCOUNT_REVOKED",
                                  target_type="USER", target_id=str(ident.user.pk), reason=reason)
        return Response(ServiceIdentitySerializer(ident).data)
