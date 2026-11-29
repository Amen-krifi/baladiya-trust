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
