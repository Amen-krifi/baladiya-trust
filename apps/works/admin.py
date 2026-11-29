from django.contrib import admin

from apps.works.models import (
    AnomalyEvent,
    ContractorAssignment,
    Inspection,
    Milestone,
    Tranche,
    WorkProject,
)


@admin.register(WorkProject)
class WorkProjectAdmin(admin.ModelAdmin):
    list_display = ("title", "municipality", "contractor_name", "contract_value_tnd", "status")
    list_filter = ("status", "municipality")
    search_fields = ("title", "contractor_name")


@admin.register(ContractorAssignment)
class ContractorAssignmentAdmin(admin.ModelAdmin):
    list_display = ("project", "user", "can_submit_milestones", "can_submit_inspections", "is_active")
    list_filter = ("is_active",)


@admin.register(Milestone)
class MilestoneAdmin(admin.ModelAdmin):
    list_display = ("project", "sequence_number", "title", "completion_percentage", "status")
    list_filter = ("status",)


@admin.register(Tranche)
class TrancheAdmin(admin.ModelAdmin):
    list_display = (
        "project",
        "milestone",
        "amount_tnd",
        "approved_amount_tnd",
        "settled_amount_tnd",
        "approval_status",
        "payment_status",
    )
    list_filter = ("approval_status", "payment_status")


@admin.register(Inspection)
class InspectionAdmin(admin.ModelAdmin):
    list_display = (
        "event_id",
        "project",
        "milestone",
        "source",
        "progress_percentage",
        "within_worksite_radius",
        "review_status",
    )
    list_filter = ("source", "review_status", "within_worksite_radius")


@admin.register(AnomalyEvent)
class AnomalyEventAdmin(admin.ModelAdmin):
    list_display = (
        "event_id",
        "project",
        "anomaly_type",
        "severity",
        "score",
        "review_status",
        "detected_at",
    )
    list_filter = ("severity", "review_status", "detector_name")
