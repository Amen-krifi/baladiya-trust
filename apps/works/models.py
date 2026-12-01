"""Domain models for approved public works, milestones, tranches, inspections, and ML anomalies."""

from decimal import Decimal
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.budgeting.models import BudgetEnvelope, FundingRound, Proposal
from apps.governance.models import Municipality


class WorkProjectStatus(models.TextChoices):
    PLANNED = "PLANNED", "Planned"
    ACTIVE = "ACTIVE", "Active"
    SUSPENDED = "SUSPENDED", "Suspended"
    COMPLETED = "COMPLETED", "Completed"
    CANCELLED = "CANCELLED", "Cancelled"


class MilestoneStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    IN_PROGRESS = "IN_PROGRESS", "In Progress"
    EVIDENCE_SUBMITTED = "EVIDENCE_SUBMITTED", "Evidence Submitted"
    UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
    VERIFIED = "VERIFIED", "Verified"
    REJECTED = "REJECTED", "Rejected"


class TrancheApprovalStatus(models.TextChoices):
    NOT_REQUESTED = "NOT_REQUESTED", "Not Requested"
    PENDING_APPROVAL = "PENDING_APPROVAL", "Pending Human Approval"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class TranchePaymentStatus(models.TextChoices):
    UNPAID = "UNPAID", "Unpaid"
    SETTLEMENT_PENDING = "SETTLEMENT_PENDING", "Settlement Pending"
    SETTLED = "SETTLED", "Settled (Verified On-Chain)"
    FAILED = "FAILED", "Settlement Failed"
    REVERTED = "REVERTED", "Settlement Reverted"


class InspectionSource(models.TextChoices):
    REST = "REST", "REST API"
    GRPC_STREAM = "GRPC_STREAM", "gRPC Stream"
    SIMULATOR = "SIMULATOR", "Telemetry Simulator"


class InspectionReviewStatus(models.TextChoices):
    PENDING_REVIEW = "PENDING_REVIEW", "Pending Review"
    ACCEPTED = "ACCEPTED", "Accepted"
    FLAGGED = "FLAGGED", "Flagged"
    REJECTED = "REJECTED", "Rejected"


class AnomalySeverity(models.TextChoices):
    LOW = "LOW", "Low"
    MEDIUM = "MEDIUM", "Medium"
    HIGH = "HIGH", "High"
    CRITICAL = "CRITICAL", "Critical"


class AnomalyReviewStatus(models.TextChoices):
    OPEN = "OPEN", "Open"
    UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
    CONFIRMED_ANOMALY = "CONFIRMED_ANOMALY", "Confirmed Anomaly"
    FALSE_POSITIVE = "FALSE_POSITIVE", "False Positive"
    RESOLVED = "RESOLVED", "Resolved"


class WorkProject(models.Model):
    """Approved municipal public-works project backed by a BudgetEnvelope."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="work_projects",
    )
    proposal = models.OneToOneField(
        Proposal,
        on_delete=models.PROTECT,
        related_name="work_project",
    )
    budget_envelope = models.ForeignKey(
        BudgetEnvelope,
        on_delete=models.PROTECT,
        related_name="work_projects",
    )
    title = models.CharField(max_length=255)
    scope_summary = models.TextField()
    contractor_name = models.CharField(max_length=200)
    contractor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="contracted_projects",
    )
    contract_value_tnd = models.DecimalField(max_digits=14, decimal_places=3)
    worksite_latitude = models.DecimalField(max_digits=9, decimal_places=6)
    worksite_longitude = models.DecimalField(max_digits=9, decimal_places=6)
    worksite_radius_meters = models.PositiveIntegerField(default=500)
    status = models.CharField(
        max_length=24,
        choices=WorkProjectStatus.choices,
        default=WorkProjectStatus.PLANNED,
        db_index=True,
    )
    start_date = models.DateField(null=True, blank=True)
    target_end_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "works_work_project"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["municipality", "status"], name="idx_proj_muni_status"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(contract_value_tnd__gte=Decimal("0.000"))
                & Q(worksite_radius_meters__gt=0),
                name="chk_project_value_radius_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.status})"


class ContractorAssignment(models.Model):
    """
    Scoped contractor assignment preserving the four official roles.

    Allows a COOP_MEMBER (with is_contractor=True) to submit milestone evidence on
    assigned projects without approving their own milestones or payments.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        WorkProject,
        on_delete=models.CASCADE,
        related_name="contractor_assignments",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="project_assignments",
    )
    can_submit_milestones = models.BooleanField(default=True)
    can_submit_inspections = models.BooleanField(default=False)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_contractors",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "works_contractor_assignment"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user"],
                name="uq_contractor_assignment_project_user",
            ),
        ]

    def __str__(self) -> str:
        return f"Assignment({self.user_id} -> {self.project_id})"


class Milestone(models.Model):
    """Deliverable milestone within a WorkProject."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        WorkProject,
        on_delete=models.CASCADE,
        related_name="milestones",
    )
    sequence_number = models.PositiveIntegerField()
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    completion_percentage = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(
        max_length=24,
        choices=MilestoneStatus.choices,
        default=MilestoneStatus.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "works_milestone"
        ordering = ["project_id", "sequence_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "sequence_number"],
                name="uq_milestone_project_seq",
            ),
            models.CheckConstraint(
                condition=Q(completion_percentage__gte=0) & Q(completion_percentage__lte=100),
                name="chk_milestone_completion_pct",
            ),
        ]

    def __str__(self) -> str:
        return f"M{self.sequence_number}: {self.title} ({self.status})"


class Tranche(models.Model):
    """
    Payment tranche tied to a milestone.

    Explicitly separates approved_amount_tnd / approval_status from
    settled_amount_tnd / payment_status.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        WorkProject,
        on_delete=models.PROTECT,
        related_name="tranches",
    )
    milestone = models.OneToOneField(
        Milestone,
        on_delete=models.PROTECT,
        related_name="tranche",
    )
    amount_tnd = models.DecimalField(max_digits=14, decimal_places=3)
    approved_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, null=True, blank=True
    )
    settled_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    approval_status = models.CharField(
        max_length=24,
        choices=TrancheApprovalStatus.choices,
        default=TrancheApprovalStatus.NOT_REQUESTED,
        db_index=True,
    )
    payment_status = models.CharField(
        max_length=24,
        choices=TranchePaymentStatus.choices,
        default=TranchePaymentStatus.UNPAID,
        db_index=True,
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_tranches",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "works_tranche"
        ordering = ["created_at"]
        indexes = [
            models.Index(
                fields=["approval_status", "payment_status"],
                name="idx_tranche_approval_payment",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_tnd__gt=Decimal("0.000"))
                & Q(settled_amount_tnd__gte=Decimal("0.000"))
                & (
                    Q(approved_amount_tnd__isnull=True)
                    | Q(approved_amount_tnd__gt=Decimal("0.000"))
                ),
                name="chk_tranche_amounts_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"Tranche({self.amount_tnd} TND, {self.approval_status}/{self.payment_status})"


class Inspection(models.Model):
    """
    Geo-tagged inspection evidence packet (from REST or Person D's gRPC stream).

    GPS/EXIF metadata are untrusted signals, never standalone proof of completion.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_id = models.UUIDField(unique=True)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="inspections",
    )
    project = models.ForeignKey(
        WorkProject,
        on_delete=models.PROTECT,
        related_name="inspections",
    )
    milestone = models.ForeignKey(
        Milestone,
        on_delete=models.PROTECT,
        related_name="inspections",
    )
    inspector = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="inspections",
    )
    inspector_service_id = models.CharField(max_length=128, blank=True)
    source = models.CharField(
        max_length=16,
        choices=InspectionSource.choices,
        default=InspectionSource.REST,
    )
    captured_at = models.DateTimeField(db_index=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    gps_accuracy_m = models.FloatField(null=True, blank=True)
    distance_to_worksite_m = models.FloatField(null=True, blank=True)
    within_worksite_radius = models.BooleanField(default=False)
    progress_percentage = models.PositiveSmallIntegerField()
    evidence_ref = models.CharField(max_length=512)
    evidence_hash = models.CharField(max_length=128)
    review_status = models.CharField(
        max_length=24,
        choices=InspectionReviewStatus.choices,
        default=InspectionReviewStatus.PENDING_REVIEW,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_inspections",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "works_inspection"
        ordering = ["-captured_at"]
        indexes = [
            models.Index(
                fields=["project", "milestone", "captured_at"],
                name="idx_insp_proj_ms_time",
            ),
            models.Index(
                fields=["municipality", "review_status"],
                name="idx_insp_muni_review",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(progress_percentage__gte=0) & Q(progress_percentage__lte=100),
                name="chk_inspection_progress_pct",
            ),
            models.CheckConstraint(
                condition=Q(latitude__gte=Decimal("-90.000000"))
                & Q(latitude__lte=Decimal("90.000000"))
                & Q(longitude__gte=Decimal("-180.000000"))
                & Q(longitude__lte=Decimal("180.000000")),
                name="chk_inspection_lat_lon_bounds",
            ),
        ]

    def __str__(self) -> str:
        return f"Inspection({self.event_id}, {self.progress_percentage}%, {self.review_status})"


class AnomalyEvent(models.Model):
    """ML anomaly event produced by Person B (IsolationForest / Rolling Z-Score)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_id = models.UUIDField(unique=True)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="anomaly_events",
    )
    project = models.ForeignKey(
        WorkProject,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="anomaly_events",
    )
    milestone = models.ForeignKey(
        Milestone,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="anomaly_events",
    )
    inspection = models.ForeignKey(
        Inspection,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="anomaly_events",
    )
    funding_round = models.ForeignKey(
        FundingRound,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="anomaly_events",
    )
    detector_name = models.CharField(max_length=100)
    detector_version = models.CharField(max_length=64)
    anomaly_type = models.CharField(max_length=100, db_index=True)
    score = models.DecimalField(max_digits=10, decimal_places=6)
    severity = models.CharField(
        max_length=16,
        choices=AnomalySeverity.choices,
        default=AnomalySeverity.MEDIUM,
        db_index=True,
    )
    # Non-PII feature summary and human-readable explanation.
    features_summary = models.JSONField(default=dict, blank=True)
    explanation = models.TextField()
    detected_at = models.DateTimeField(db_index=True)
    review_status = models.CharField(
        max_length=24,
        choices=AnomalyReviewStatus.choices,
        default=AnomalyReviewStatus.OPEN,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_anomalies",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "works_anomaly_event"
        ordering = ["-detected_at"]
        indexes = [
            models.Index(
                fields=["municipality", "severity", "review_status"],
                name="idx_anom_muni_sev_rev",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(project__isnull=False) | Q(funding_round__isnull=False),
                name="chk_anomaly_project_or_round_required",
            ),
        ]

    def __str__(self) -> str:
        return f"Anomaly({self.anomaly_type}, {self.severity}, {self.review_status})"
