"""Governance models: Municipality, ResidencyCredentialRef, ApprovalRecord, AuditEvent."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class CredentialStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    REVOKED = "REVOKED", "Revoked"
    EXPIRED = "EXPIRED", "Expired"


class ApprovalTargetType(models.TextChoices):
    PROPOSAL = "PROPOSAL", "Proposal"
    CLUSTER = "CLUSTER", "Proposal Cluster"
    FUNDING_ROUND = "FUNDING_ROUND", "Funding Round"
    WORK_PROJECT = "WORK_PROJECT", "Work Project"
    MILESTONE = "MILESTONE", "Milestone"
    TRANCHE = "TRANCHE", "Tranche"
    ANOMALY = "ANOMALY", "Anomaly Event"


class ApprovalDecision(models.TextChoices):
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    ESCALATED = "ESCALATED", "Escalated"
    REVOKED = "REVOKED", "Revoked"


class Municipality(models.Model):
    """Administrative municipal scope (Baladiya) within a Tunisian governorate."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=128)
    governorate = models.CharField(max_length=128, db_index=True)
    # Generalized municipal center coordinates only — never exact citizen home addresses.
    center_latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    center_longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    worksite_radius_meters = models.PositiveIntegerField(default=500)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "governance_municipality"
        ordering = ["governorate", "name"]
        verbose_name_plural = "municipalities"
        indexes = [
            models.Index(fields=["governorate", "is_active"], name="idx_muni_gov_active"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(worksite_radius_meters__gt=0),
                name="chk_muni_worksite_radius_pos",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.governorate})"


class ResidencyCredentialRef(models.Model):
    """
    Verified residency/voter commitment reference (Person C/B boundary).

    A salted commitment reference is NOT by itself a formal zero-knowledge proof.
    Never store raw national IDs (CIN) or private residency documents here or on-chain.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="residency_credentials",
    )
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="residency_credentials",
    )
    credential_commitment_hash = models.CharField(max_length=128, unique=True)
    nullifier_hash = models.CharField(max_length=128, unique=True)
    status = models.CharField(
        max_length=16,
        choices=CredentialStatus.choices,
        default=CredentialStatus.ACTIVE,
        db_index=True,
    )
    verifier_reference = models.CharField(max_length=128, blank=True)
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "governance_residency_credential_ref"
        ordering = ["-issued_at"]
        indexes = [
            models.Index(
                fields=["user", "municipality", "status"],
                name="idx_cred_user_muni_status",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_at__gt=models.F("issued_at")),
                name="chk_cred_expiry_after_issue",
            ),
        ]

    def __str__(self) -> str:
        return f"Credential({self.municipality.code}, {self.status})"


class ApprovalRecord(models.Model):
    """Explicit human/policy decision record (AI recommendations are never approvals)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="approval_records",
    )
    target_type = models.CharField(
        max_length=32, choices=ApprovalTargetType.choices, db_index=True
    )
    target_id = models.UUIDField(db_index=True)
    decision = models.CharField(
        max_length=16, choices=ApprovalDecision.choices, db_index=True
    )
    approver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approval_decisions",
    )
    reason = models.TextField()
    agent_execution_id = models.UUIDField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "governance_approval_record"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["target_type", "target_id", "decision"],
                name="idx_approval_target",
            ),
        ]

    def clean(self) -> None:
        if self.approver_id and getattr(self.approver, "role", None) in (
            "AGENT_SERVICE",
            "COOP_MEMBER",
        ):
            raise ValidationError(
                {
                    "approver": (
                        f"Role {self.approver.role} cannot issue human ApprovalRecord decisions."
                    )
                }
            )

    def __str__(self) -> str:
        return f"{self.target_type}:{self.target_id} -> {self.decision}"


class AuditEvent(models.Model):
    """Immutable audit log of state transitions and administrative actions."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    correlation_id = models.UUIDField(default=uuid.uuid4, db_index=True)
    municipality = models.ForeignKey(
        Municipality,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_events",
    )
    actor_role = models.CharField(max_length=32, blank=True)
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=64, db_index=True)
    target_id = models.CharField(max_length=64, db_index=True)
    reason = models.TextField(blank=True)
    # Sanitized snapshots only — never store secrets, raw CINs, or home addresses.
    before_state = models.JSONField(default=dict, blank=True)
    after_state = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "governance_audit_event"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["target_type", "target_id", "created_at"],
                name="idx_audit_target_time",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.action}] {self.target_type}:{self.target_id}"
