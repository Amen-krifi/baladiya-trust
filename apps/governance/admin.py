from django.contrib import admin

from apps.governance.models import (
    ApprovalRecord,
    AuditEvent,
    Municipality,
    ResidencyCredentialRef,
)


@admin.register(Municipality)
class MunicipalityAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "governorate", "worksite_radius_meters", "is_active")
    list_filter = ("governorate", "is_active")
    search_fields = ("code", "name", "governorate")


@admin.register(ResidencyCredentialRef)
class ResidencyCredentialRefAdmin(admin.ModelAdmin):
    list_display = ("user", "municipality", "status", "issued_at", "expires_at")
    list_filter = ("status", "municipality")
    readonly_fields = ("credential_commitment_hash", "nullifier_hash", "created_at")


@admin.register(ApprovalRecord)
class ApprovalRecordAdmin(admin.ModelAdmin):
    list_display = ("target_type", "target_id", "decision", "approver", "municipality", "created_at")
    list_filter = ("target_type", "decision", "municipality")
    readonly_fields = ("created_at",)


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("action", "target_type", "target_id", "actor_role", "municipality", "created_at")
    list_filter = ("action", "target_type", "municipality")
    readonly_fields = ("created_at",)
