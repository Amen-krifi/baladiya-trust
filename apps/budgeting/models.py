"""Domain models for municipal budgets, funding rounds, proposals, and QF support."""

from decimal import Decimal
import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.governance.models import Municipality, ResidencyCredentialRef


class FundingRoundStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    OPEN = "OPEN", "Open for Proposals & Support"
    CLOSED = "CLOSED", "Closed"
    CALCULATED = "CALCULATED", "QF Calculated"
    FINALIZED = "FINALIZED", "Finalized"
    CANCELLED = "CANCELLED", "Cancelled"


class ClusterReviewStatus(models.TextChoices):
    PENDING_REVIEW = "PENDING_REVIEW", "Pending Human Review"
    CONFIRMED = "CONFIRMED", "Confirmed"
    MERGED = "MERGED", "Merged"
    REJECTED = "REJECTED", "Rejected"


class ProposalLanguage(models.TextChoices):
    DARJA = "DARJA", "Tunisian Darja"
    FRENCH = "FRENCH", "French"
    MIXED = "MIXED", "Darja / French Mixed"


class ProposalCategory(models.TextChoices):
    ROADS = "ROADS", "Roads & Pavements"
    LIGHTING = "LIGHTING", "Street Lighting"
    WATER_SANITATION = "WATER_SANITATION", "Water & Sanitation"
    WASTE_COLLECTION = "WASTE_COLLECTION", "Waste Collection & Sanitation"
    GREEN_SPACES = "GREEN_SPACES", "Green Spaces & Parks"
    PUBLIC_BUILDINGS = "PUBLIC_BUILDINGS", "Public Buildings"
    OTHER = "OTHER", "Other Municipal Works"


class ProposalStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SUBMITTED = "SUBMITTED", "Submitted"
    CLUSTERED = "CLUSTERED", "Clustered"
    SHORTLISTED = "SHORTLISTED", "Shortlisted"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    ARCHIVED = "ARCHIVED", "Archived"


class ContributionType(models.TextChoices):
    MONETARY_TND = "MONETARY_TND", "Monetary Contribution (TND)"
    VERIFIED_SUPPORT_WEIGHT = "VERIFIED_SUPPORT_WEIGHT", "Verified Non-Monetary Support Weight"


class EligibilityStatus(models.TextChoices):
    PENDING = "PENDING", "Pending Verification"
    ELIGIBLE = "ELIGIBLE", "Eligible"
    INELIGIBLE = "INELIGIBLE", "Ineligible"
    REVOKED = "REVOKED", "Revoked"


class BudgetEnvelope(models.Model):
    """
    Municipal fiscal-year budget envelope using exact Decimal arithmetic (millimes precision).

    Invariants enforced at DB level:
    - total_amount_tnd, reserved_amount_tnd, allocated_amount_tnd, disbursed_amount_tnd >= 0
    - disbursed_amount_tnd <= allocated_amount_tnd
    - reserved_amount_tnd + allocated_amount_tnd <= total_amount_tnd
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="budget_envelopes",
    )
    fiscal_year = models.PositiveIntegerField()
    total_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    reserved_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    allocated_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    disbursed_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "budgeting_budget_envelope"
        ordering = ["-fiscal_year", "municipality__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["municipality", "fiscal_year"],
                name="uq_budget_municipality_year",
            ),
            models.CheckConstraint(
                condition=Q(total_amount_tnd__gte=Decimal("0.000"))
                & Q(reserved_amount_tnd__gte=Decimal("0.000"))
                & Q(allocated_amount_tnd__gte=Decimal("0.000"))
                & Q(disbursed_amount_tnd__gte=Decimal("0.000")),
                name="chk_budget_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(disbursed_amount_tnd__lte=F("allocated_amount_tnd")),
                name="chk_budget_disbursed_lte_allocated",
            ),
            models.CheckConstraint(
                condition=Q(
                    total_amount_tnd__gte=F("reserved_amount_tnd") + F("allocated_amount_tnd")
                ),
                name="chk_budget_reserved_plus_allocated_lte_total",
            ),
        ]

    @property
    def remaining_amount_tnd(self) -> Decimal:
        """Unencumbered budget available for new reservations or allocations."""
        return self.total_amount_tnd - self.reserved_amount_tnd - self.allocated_amount_tnd

    @property
    def unpaid_committed_tnd(self) -> Decimal:
        """Allocated funds committed to works/tranches not yet disbursed."""
        return self.allocated_amount_tnd - self.disbursed_amount_tnd

    def __str__(self) -> str:
        return f"{self.municipality.code} FY{self.fiscal_year} ({self.remaining_amount_tnd} TND free)"


class FundingRound(models.Model):
    """Participatory budgeting round with matching pool and formula traceability."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="funding_rounds",
    )
    budget_envelope = models.ForeignKey(
        BudgetEnvelope,
        on_delete=models.PROTECT,
        related_name="funding_rounds",
    )
    title = models.CharField(max_length=200)
    matching_pool_tnd = models.DecimalField(max_digits=14, decimal_places=3)
    budget_cap_tnd = models.DecimalField(max_digits=14, decimal_places=3)
    # Canonical QF formula definition documented with Person B:
    # Score = (SUM sqrt(c_i))^2 ; raw matching = (SUM sqrt(c_i))^2 - SUM c_i before pool normalization.
    formula_version = models.CharField(max_length=64, default="qf_standard_v1")
    rules_config = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=16,
        choices=FundingRoundStatus.choices,
        default=FundingRoundStatus.DRAFT,
        db_index=True,
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "budgeting_funding_round"
        ordering = ["-starts_at"]
        indexes = [
            models.Index(
                fields=["municipality", "status"],
                name="idx_round_muni_status",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(matching_pool_tnd__gte=Decimal("0.000"))
                & Q(budget_cap_tnd__gte=F("matching_pool_tnd")),
                name="chk_round_pool_and_cap",
            ),
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")),
                name="chk_round_window_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.municipality.code} - {self.status})"


class ProposalCluster(models.Model):
    """Semantic similarity cluster linking Darja/French submissions while preserving originals."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="proposal_clusters",
    )
    funding_round = models.ForeignKey(
        FundingRound,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="proposal_clusters",
    )
    canonical_title = models.CharField(max_length=255)
    canonical_summary = models.TextField(blank=True)
    similarity_score = models.DecimalField(
        max_digits=5, decimal_places=4, null=True, blank=True
    )
    model_version = models.CharField(max_length=64, blank=True)
    review_status = models.CharField(
        max_length=24,
        choices=ClusterReviewStatus.choices,
        default=ClusterReviewStatus.PENDING_REVIEW,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_clusters",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "budgeting_proposal_cluster"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["municipality", "review_status"],
                name="idx_cluster_muni_review",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(similarity_score__isnull=True)
                | (
                    Q(similarity_score__gte=Decimal("0.0000"))
                    & Q(similarity_score__lte=Decimal("1.0000"))
                ),
                name="chk_cluster_similarity_range",
            ),
        ]

    def __str__(self) -> str:
        return f"Cluster({self.canonical_title[:40]}, {self.review_status})"


class Proposal(models.Model):
    """Citizen infrastructure proposal in Tunisian Darja and/or French."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        related_name="proposals",
    )
    funding_round = models.ForeignKey(
        FundingRound,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="proposals",
    )
    cluster = models.ForeignKey(
        ProposalCluster,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="proposals",
    )
    submitter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_proposals",
    )
    title = models.CharField(max_length=255)
    description = models.TextField()
    language = models.CharField(
        max_length=16,
        choices=ProposalLanguage.choices,
        default=ProposalLanguage.MIXED,
    )
    category = models.CharField(
        max_length=32,
        choices=ProposalCategory.choices,
        default=ProposalCategory.OTHER,
        db_index=True,
    )
    estimated_cost_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, null=True, blank=True
    )
    cost_model_version = models.CharField(max_length=64, blank=True)
    # Worksite/neighborhood coordinates only — never private citizen home addresses.
    worksite_latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    worksite_longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    worksite_label = models.CharField(max_length=255, blank=True)
    evidence_refs = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=24,
        choices=ProposalStatus.choices,
        default=ProposalStatus.SUBMITTED,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "budgeting_proposal"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["municipality", "status"], name="idx_prop_muni_status"),
            models.Index(fields=["funding_round", "status"], name="idx_prop_round_status"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(estimated_cost_tnd__isnull=True)
                | Q(estimated_cost_tnd__gte=Decimal("0.000")),
                name="chk_proposal_cost_non_neg",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title[:50]} ({self.status})"


class Contribution(models.Model):
    """
    Eligible citizen contribution or verified non-monetary support event.

    Enforces idempotency_key uniqueness and per-(round, proposal) participant/nullifier
    uniqueness to prevent retry duplicates and double-voting.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    funding_round = models.ForeignKey(
        FundingRound,
        on_delete=models.PROTECT,
        related_name="contributions",
    )
    proposal = models.ForeignKey(
        Proposal,
        on_delete=models.PROTECT,
        related_name="contributions",
    )
    participant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="contributions",
    )
    credential_ref = models.ForeignKey(
        ResidencyCredentialRef,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="contributions",
    )
    nullifier_hash = models.CharField(max_length=128, blank=True, db_index=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    contribution_type = models.CharField(
        max_length=32,
        choices=ContributionType.choices,
        default=ContributionType.MONETARY_TND,
    )
    amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    support_weight = models.DecimalField(
        max_digits=10, decimal_places=4, default=Decimal("1.0000")
    )
    eligibility_status = models.CharField(
        max_length=16,
        choices=EligibilityStatus.choices,
        default=EligibilityStatus.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "budgeting_contribution"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["funding_round", "proposal", "eligibility_status"],
                name="idx_contrib_round_prop_elig",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["funding_round", "proposal", "participant"],
                name="uq_contrib_round_proposal_user",
            ),
            models.UniqueConstraint(
                fields=["funding_round", "proposal", "nullifier_hash"],
                condition=Q(nullifier_hash__gt=""),
                name="uq_contrib_round_proposal_nullifier",
            ),
            models.CheckConstraint(
                condition=Q(amount_tnd__gte=Decimal("0.000"))
                & Q(support_weight__gt=Decimal("0.0000")),
                name="chk_contrib_positive_weight",
            ),
        ]

    def __str__(self) -> str:
        return f"Contrib({self.contribution_type}: {self.amount_tnd} TND / w={self.support_weight})"


class QFAllocationResult(models.Model):
    """Persisted output of Person B's Quadratic Funding calculation with full input auditability."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    funding_round = models.ForeignKey(
        FundingRound,
        on_delete=models.PROTECT,
        related_name="qf_allocations",
    )
    proposal = models.ForeignKey(
        Proposal,
        on_delete=models.PROTECT,
        related_name="qf_allocations",
    )
    formula_version = models.CharField(max_length=64, default="qf_standard_v1")
    eligible_contributor_count = models.PositiveIntegerField(default=0)
    verified_support_count = models.PositiveIntegerField(default=0)
    total_support_weight = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )
    direct_contributions_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    qf_score = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("0.000000")
    )
    raw_matching_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    allocated_matching_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    calculation_inputs = models.JSONField(default=dict, blank=True)
    agent_execution_id = models.UUIDField(null=True, blank=True, db_index=True)
    calculated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "budgeting_qf_allocation_result"
        ordering = ["-qf_score"]
        constraints = [
            models.UniqueConstraint(
                fields=["funding_round", "proposal", "formula_version"],
                name="uq_qf_round_proposal_formula",
            ),
            models.CheckConstraint(
                condition=Q(direct_contributions_tnd__gte=Decimal("0.000"))
                & Q(qf_score__gte=Decimal("0.000000"))
                & Q(raw_matching_amount_tnd__gte=Decimal("0.000"))
                & Q(allocated_matching_tnd__gte=Decimal("0.000")),
                name="chk_qf_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"QF({self.proposal_id}, alloc={self.allocated_matching_tnd} TND)"
