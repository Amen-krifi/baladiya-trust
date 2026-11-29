from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.accounts.models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin configuration preserving role and contractor visibility."""

    list_display = (
        "username",
        "email",
        "role",
        "governorate",
        "municipality",
        "is_contractor",
        "is_staff",
        "is_active",
    )
    list_filter = ("role", "governorate", "municipality", "is_contractor", "is_staff", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (
        (
            "Baladiya-Trust Role & Scope",
            {
                "fields": (
                    "role",
                    "governorate",
                    "municipality",
                    "wallet_address",
                    "preferred_dialect",
                    "is_contractor",
                )
            },
        ),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        (
            "Baladiya-Trust Role & Scope",
            {
                "fields": (
                    "role",
                    "governorate",
                    "municipality",
                    "wallet_address",
                    "preferred_dialect",
                    "is_contractor",
                )
            },
        ),
    )
