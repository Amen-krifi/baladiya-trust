"""Custom User model and official Track 4 role definitions."""

import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models


class UserRole(models.TextChoices):
    """Official DS2 2026-2027 role enum values — do not rename or replace."""

    COOP_MEMBER = "COOP_MEMBER", "Citizen / Coop Member"
    REGIONAL_AUDITOR = "REGIONAL_AUDITOR", "Regional Auditor"
    NATIONAL_ADMIN = "NATIONAL_ADMIN", "National Administrator"
    AGENT_SERVICE = "AGENT_SERVICE", "AI Agent / Service Account"


class User(AbstractUser):
    """Custom user configured before initial migrations (AUTH_USER_MODEL)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role = models.CharField(
        max_length=32,
        choices=UserRole.choices,
        default=UserRole.COOP_MEMBER,
        db_index=True,
    )
    municipality = models.ForeignKey(
        "governance.Municipality",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="users",
        help_text="Assigned municipal scope for COOP_MEMBER and REGIONAL_AUDITOR.",
    )
    governorate = models.CharField(
        max_length=64,
        db_index=True,
        default="Tunis",
        help_text="Aligned with starter template StakeholderUser.governorate.",
    )
    wallet_address = models.CharField(
        max_length=42,
        blank=True,
        null=True,
        help_text="Optional EVM address for Web3/Anvil participant or auditor flows.",
    )
    preferred_dialect = models.CharField(
        max_length=16,
        default="ar-TN",
        help_text="Preferred language/dialect (e.g. ar-TN, fr-TN).",
    )
    is_contractor = models.BooleanField(
        default=False,
        help_text=(
            "Scoped contractor-participant marker; coexists with the four official roles "
            "and requires explicit WorkProject assignment in Phase 2/3."
        ),
    )
    terms_accepted_at = models.DateTimeField(
        null=True, blank=True, help_text="When the account holder accepted the terms of use at sign-up."
    )
    terms_version = models.CharField(
        max_length=32, blank=True, help_text="Version of the terms accepted (settings.TERMS_VERSION)."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "accounts_user"
        ordering = ["username"]
        indexes = [
            models.Index(fields=["role", "is_active"], name="idx_user_role_active"),
        ]

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"


# Compatibility alias matching the professor's starter template naming.
StakeholderUser = User


class AccountRequestStatus(models.TextChoices):
    PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    ADDITIONAL_INFORMATION_REQUIRED = "ADDITIONAL_INFORMATION_REQUIRED", "Additional information required"
    EXPIRED = "EXPIRED", "Expired"
    CANCELLED = "CANCELLED", "Cancelled"


OPEN_REQUEST_STATUSES = (AccountRequestStatus.PENDING_APPROVAL,
                         AccountRequestStatus.ADDITIONAL_INFORMATION_REQUIRED)


class ServiceEnvironment(models.TextChoices):
    LOCAL_DEMO = "LOCAL_DEMO", "Local demonstration"
    STAGING = "STAGING", "Staging"
    PRODUCTION = "PRODUCTION", "Production"


class ServicePermission(models.TextChoices):
    """What a service may be used for. AGENT_SERVICE rights are enforced per role by the API; this list
    records the intended use, it does not widen or narrow what the role can do."""

    READ_MONITORING = "READ_MONITORING", "Read-only monitoring"
    SUBMIT_INSPECTIONS = "SUBMIT_INSPECTIONS", "Submit field inspection packets (gRPC/REST)"
    RECORD_QF_ALLOCATIONS = "RECORD_QF_ALLOCATIONS", "Record quadratic-funding allocations (AI agent)"


class AccountRequest(models.Model):
    """A request to open an account. Selecting a role grants nothing: staff and service accounts stay
    inactive until a NATIONAL_ADMIN approves the request. Citizen sign-ups are logged here as
    auto-approved rows so the registration history is in one place."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requested_role = models.CharField(max_length=32, choices=UserRole.choices, db_index=True)
    status = models.CharField(max_length=40, choices=AccountRequestStatus.choices,
                              default=AccountRequestStatus.PENDING_APPROVAL, db_index=True)
    applicant = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="account_requests",
                                  help_text="Inactive account holding the applicant's login (human roles).")
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    username = models.CharField(max_length=150, blank=True)
    email = models.EmailField(db_index=True)
    phone = models.CharField(max_length=32, blank=True)
    requested_municipality = models.ForeignKey("governance.Municipality", null=True, blank=True,
                                               on_delete=models.SET_NULL, related_name="account_requests")
    governorate = models.CharField(max_length=64, blank=True)
    organization = models.CharField(max_length=200, blank=True)
    position = models.CharField(max_length=200, blank=True)
    reason = models.TextField(blank=True)
    document_ref = models.CharField(max_length=255, blank=True)
    document_hash = models.CharField(max_length=64, blank=True)
    document_content_type = models.CharField(max_length=100, blank=True)
    # Service-account requests
    service_name = models.CharField(max_length=100, blank=True)
    service_description = models.TextField(blank=True)
    technical_owner = models.CharField(max_length=200, blank=True)
    responsible_admin = models.CharField(max_length=200, blank=True)
    requested_permissions = models.JSONField(default=list, blank=True)
    environment = models.CharField(max_length=20, choices=ServiceEnvironment.choices, blank=True)
    service_expires_at = models.DateField(null=True, blank=True)
    service_account = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+")
    # Review
    auto_approved = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True)
    information_requested = models.TextField(blank=True)
    applicant_response = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "accounts_account_request"
        ordering = ["-submitted_at"]

    def __str__(self) -> str:
        return f"{self.requested_role} request {self.username or self.service_name} ({self.status})"


class ServiceIdentity(models.Model):
    """Machine identity behind an AGENT_SERVICE account: owner, intended use, expiry, revocation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="service_identity")
    service_name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    technical_owner = models.CharField(max_length=200, blank=True)
    responsible_admin = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+")
    permissions = models.JSONField(default=list, blank=True)
    environment = models.CharField(max_length=20, choices=ServiceEnvironment.choices,
                                   default=ServiceEnvironment.LOCAL_DEMO)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    last_rotated_at = models.DateTimeField(null=True, blank=True)
    request = models.ForeignKey(AccountRequest, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_service_identity"
        ordering = ["service_name"]

    def is_expired(self, now=None) -> bool:
        from django.utils import timezone
        return bool(self.expires_at and self.expires_at <= (now or timezone.now()))
