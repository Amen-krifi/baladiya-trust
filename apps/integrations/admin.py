from django.contrib import admin

from apps.integrations.models import (
    AgentExecution,
    AgentExecutionStep,
    OnChainReceipt,
    SettlementRecord,
)


@admin.register(AgentExecution)
class AgentExecutionAdmin(admin.ModelAdmin):
    list_display = (
        "thread_id",
        "trigger_type",
        "target_type",
        "status",
        "approval_state",
        "started_at",
    )
    list_filter = ("status", "approval_state", "trigger_type")


@admin.register(AgentExecutionStep)
class AgentExecutionStepAdmin(admin.ModelAdmin):
    list_display = ("execution", "step_index", "node_name", "tool_or_skill_name", "status")
    list_filter = ("status",)


@admin.register(SettlementRecord)
class SettlementRecordAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "tranche",
        "approved_amount_tnd",
        "network",
        "status",
        "created_at",
    )
    list_filter = ("status", "network")


@admin.register(OnChainReceipt)
class OnChainReceiptAdmin(admin.ModelAdmin):
    list_display = (
        "transaction_hash",
        "settlement",
        "network",
        "block_number",
        "confirmation_status",
        "verified_at",
    )
    list_filter = ("confirmation_status", "network")
