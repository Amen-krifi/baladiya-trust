"""Public, read-only pages of the API: what any visitor may see without an account.

Only aggregate, non-personal project data: no exact worksite coordinates, no contractor accounts,
no citizen identities. GET /api/v1/public/projects/
"""

from decimal import Decimal

from rest_framework import generics, permissions, serializers

from apps.works.models import WorkProject


class PublicProjectSerializer(serializers.ModelSerializer):
    municipality_name = serializers.CharField(source="municipality.name", read_only=True)
    governorate = serializers.CharField(source="municipality.governorate", read_only=True)
    progress_percentage = serializers.SerializerMethodField()
    settled_tnd = serializers.SerializerMethodField()
    milestones_total = serializers.SerializerMethodField()
    milestones_verified = serializers.SerializerMethodField()

    class Meta:
        model = WorkProject
        fields = ("id", "title", "scope_summary", "municipality_name", "governorate", "contractor_name", "status",
                  "contract_value_tnd", "start_date", "target_end_date", "progress_percentage", "settled_tnd",
                  "milestones_total", "milestones_verified")
        read_only_fields = fields

    def _milestones(self, obj):
        return list(obj.milestones.all())

    def get_progress_percentage(self, obj):
        ms = self._milestones(obj)
        return round(sum(float(m.completion_percentage or 0) for m in ms) / len(ms), 1) if ms else 0.0

    def get_settled_tnd(self, obj):
        total = Decimal("0.000")
        for m in self._milestones(obj):
            tranche = getattr(m, "tranche", None)
            if tranche is not None and tranche.settled_amount_tnd:
                total += tranche.settled_amount_tnd
        return str(total)

    def get_milestones_total(self, obj):
        return len(self._milestones(obj))

    def get_milestones_verified(self, obj):
        return sum(1 for m in self._milestones(obj) if m.status == "VERIFIED")


class PublicProjectListView(generics.ListAPIView):
    serializer_class = PublicProjectSerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_queryset(self):
        return (WorkProject.objects.filter(municipality__is_active=True)
                .select_related("municipality").prefetch_related("milestones__tranche")
                .order_by("municipality__name", "title"))
