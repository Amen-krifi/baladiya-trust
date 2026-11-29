"""Django-filter FilterSets for REST API v1 endpoints."""

import django_filters

from apps.budgeting.models import FundingRound, Proposal
from apps.works.models import AnomalyEvent, Inspection, WorkProject


class ProposalFilter(django_filters.FilterSet):
    class Meta:
        model = Proposal
        fields = ("municipality", "funding_round", "status", "category", "language", "cluster")


class FundingRoundFilter(django_filters.FilterSet):
    class Meta:
        model = FundingRound
        fields = ("municipality", "status", "formula_version")


class WorkProjectFilter(django_filters.FilterSet):
    class Meta:
        model = WorkProject
        fields = ("municipality", "status")


class InspectionFilter(django_filters.FilterSet):
    class Meta:
        model = Inspection
        fields = ("municipality", "project", "milestone", "source", "review_status", "within_worksite_radius")


class AnomalyEventFilter(django_filters.FilterSet):
    class Meta:
        model = AnomalyEvent
        fields = ("municipality", "project", "milestone", "severity", "review_status", "anomaly_type")
