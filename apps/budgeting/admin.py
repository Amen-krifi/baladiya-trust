from django.contrib import admin

from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    FundingRound,
    Proposal,
    ProposalCluster,
    QFAllocationResult,
)


@admin.register(BudgetEnvelope)
class BudgetEnvelopeAdmin(admin.ModelAdmin):
    list_display = (
        "municipality",
        "fiscal_year",
        "total_amount_tnd",
        "reserved_amount_tnd",
        "allocated_amount_tnd",
        "disbursed_amount_tnd",
    )
    list_filter = ("fiscal_year", "municipality")


@admin.register(FundingRound)
class FundingRoundAdmin(admin.ModelAdmin):
    list_display = ("title", "municipality", "status", "matching_pool_tnd", "starts_at", "ends_at")
    list_filter = ("status", "municipality")


@admin.register(ProposalCluster)
class ProposalClusterAdmin(admin.ModelAdmin):
    list_display = ("canonical_title", "municipality", "similarity_score", "review_status")
    list_filter = ("review_status", "municipality")


@admin.register(Proposal)
class ProposalAdmin(admin.ModelAdmin):
    list_display = ("title", "municipality", "category", "language", "estimated_cost_tnd", "status")
    list_filter = ("status", "category", "language", "municipality")
    search_fields = ("title", "description")


@admin.register(Contribution)
class ContributionAdmin(admin.ModelAdmin):
    list_display = (
        "funding_round",
        "proposal",
        "participant",
        "contribution_type",
        "amount_tnd",
        "eligibility_status",
    )
    list_filter = ("contribution_type", "eligibility_status", "funding_round")


@admin.register(QFAllocationResult)
class QFAllocationResultAdmin(admin.ModelAdmin):
    list_display = (
        "funding_round",
        "proposal",
        "formula_version",
        "qf_score",
        "allocated_matching_tnd",
    )
    list_filter = ("formula_version", "funding_round")
