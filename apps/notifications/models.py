"""In-app notifications: one row per recipient, created by signals when the domain changes.

A notification never carries personal data of another citizen: titles and bodies only name
projects, proposals, rounds and amounts that the recipient is already allowed to read.
"""

import uuid

from django.conf import settings
from django.db import models


class NotificationKind(models.TextChoices):
    PROPOSAL_CREATED = "PROPOSAL_CREATED", "New proposal"
    PROPOSAL_STATUS = "PROPOSAL_STATUS", "Proposal status changed"
    CONTRIBUTION = "CONTRIBUTION", "New contribution"
    ROUND_OPENED = "ROUND_OPENED", "Funding round opened"
    ROUND_CLOSED = "ROUND_CLOSED", "Funding round closed"
    CRITICAL_ANOMALY = "CRITICAL_ANOMALY", "New critical anomaly"
    PROJECT_FROZEN = "PROJECT_FROZEN", "Project frozen"
    INSPECTION = "INSPECTION", "Inspection submitted"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED", "Approval required"
    APPROVAL_DONE = "APPROVAL_DONE", "Approval completed"
    CHAIN_FAILURE = "CHAIN_FAILURE", "Blockchain verification failure"
    SETTLEMENT_DONE = "SETTLEMENT_DONE", "Settlement completed"
    ACCOUNT_REQUEST = "ACCOUNT_REQUEST", "Account request to review"


class NotificationSeverity(models.TextChoices):
    INFO = "INFO", "Info"
    WARNING = "WARNING", "Warning"
    CRITICAL = "CRITICAL", "Critical"


class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                  related_name="notifications")
    municipality = models.ForeignKey("governance.Municipality", null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField(max_length=32, choices=NotificationKind.choices, db_index=True)
    severity = models.CharField(max_length=16, choices=NotificationSeverity.choices,
                                default=NotificationSeverity.INFO)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    target_type = models.CharField(max_length=32, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notifications_notification"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "read_at"], name="idx_notif_recipient_read")]

    def __str__(self) -> str:
        return f"{self.kind} -> {self.recipient_id}"
