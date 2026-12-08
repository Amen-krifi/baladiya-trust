"""GET /api/v1/stats/overview/ — aggregate numbers for the national and regional dashboards.

Scoped on the server: a NATIONAL_ADMIN gets every municipality, anyone else only their own (the same
municipality scope as every other endpoint). Only counts and sums are returned: no names of citizens.
"""

from collections import defaultdict
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import UserRole
from apps.accounts.permissions import scope_queryset_to_municipality
from apps.budgeting.models import BudgetEnvelope, Contribution, FundingRound, Proposal
from apps.governance.models import Municipality
from apps.integrations.models import AgentExecution, OnChainReceipt, SettlementRecord
from apps.works.models import AnomalyEvent, Inspection, Tranche, WorkProject

ZERO = Decimal("0")
OPEN_ANOMALY = ("OPEN", "UNDER_REVIEW", "CONFIRMED_ANOMALY")


def _f(value):
    return float(value or 0)


class StatsOverviewView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user = request.user
        scope = lambda qs, field="municipality_id": scope_queryset_to_municipality(qs, user, field)  # noqa: E731
        fiscal_year = request.query_params.get("fiscal_year")

        munis = scope(Municipality.objects.filter(is_active=True), "id")
        budgets = scope(BudgetEnvelope.objects.all())
        if fiscal_year:
            budgets = budgets.filter(fiscal_year=fiscal_year)
        projects = scope(WorkProject.objects.all())
        anomalies = scope(AnomalyEvent.objects.all())
        tranches = scope(Tranche.objects.all(), "project__municipality_id")
        agents = scope(AgentExecution.objects.all())
        citizens = scope(get_user_model().objects.filter(role=UserRole.COOP_MEMBER, is_active=True))

        rows = {m.id: {"municipality_id": str(m.id), "municipality": m.name, "governorate": m.governorate,
                       "latitude": _f(m.center_latitude) or None, "longitude": _f(m.center_longitude) or None,
                       "budget_tnd": 0.0, "committed_tnd": 0.0, "disbursed_tnd": 0.0, "active_projects": 0,
                       "completed_projects": 0, "suspended_projects": 0, "critical_anomalies": 0,
                       "open_anomalies": 0, "pending_approvals": 0, "pending_inspections": 0, "citizens": 0}
                for m in munis}

        for b in budgets.values("municipality_id").annotate(t=Sum("total_amount_tnd"), r=Sum("reserved_amount_tnd"),
                                                            a=Sum("allocated_amount_tnd"), d=Sum("disbursed_amount_tnd")):
            if b["municipality_id"] in rows:
                r = rows[b["municipality_id"]]
                r["budget_tnd"] = _f(b["t"])
                r["committed_tnd"] = _f(b["r"]) + _f(b["a"])
                r["disbursed_tnd"] = _f(b["d"])
        for p in projects.values("municipality_id", "status").annotate(n=Count("id")):
            r = rows.get(p["municipality_id"])
            if r:
                key = {"ACTIVE": "active_projects", "COMPLETED": "completed_projects",
                       "SUSPENDED": "suspended_projects"}.get(p["status"])
                if key:
                    r[key] += p["n"]
        for a in anomalies.filter(review_status__in=OPEN_ANOMALY).values("municipality_id", "severity").annotate(n=Count("id")):
            r = rows.get(a["municipality_id"])
            if r:
                r["open_anomalies"] += a["n"]
                if a["severity"] == "CRITICAL":
                    r["critical_anomalies"] += a["n"]
        for t in tranches.filter(approval_status="PENDING_APPROVAL").values("project__municipality_id").annotate(n=Count("id")):
            if t["project__municipality_id"] in rows:
                rows[t["project__municipality_id"]]["pending_approvals"] += t["n"]
        for a in agents.filter(status="WAITING_HUMAN").values("municipality_id").annotate(n=Count("id")):
            if a["municipality_id"] in rows:
                rows[a["municipality_id"]]["pending_approvals"] += a["n"]
        for i in scope(Inspection.objects.filter(review_status__in=("PENDING_REVIEW", "FLAGGED"))).values(
                "municipality_id").annotate(n=Count("id")):
            if i["municipality_id"] in rows:
                rows[i["municipality_id"]]["pending_inspections"] = i["n"]
        for c in citizens.values("municipality_id").annotate(n=Count("id")):
            if c["municipality_id"] in rows:
                rows[c["municipality_id"]]["citizens"] = c["n"]

        by_category = defaultdict(float)
        for p in projects.values("proposal__category").annotate(v=Sum("contract_value_tnd")):
            by_category[p["proposal__category"] or "OTHER"] += _f(p["v"])

        monthly = [{"month": m["month"].strftime("%Y-%m"), "settled_tnd": _f(m["v"])}
                   for m in scope(SettlementRecord.objects.filter(status="SETTLEMENT_CONFIRMED"))
                   .annotate(month=TruncMonth("created_at")).values("month").annotate(v=Sum("approved_amount_tnd"))
                   .order_by("month") if m["month"]]

        receipts = scope(OnChainReceipt.objects.all(), "settlement__municipality_id")
        rounds = scope(FundingRound.objects.all())
        per = list(rows.values())
        total = lambda k: sum(r[k] for r in per)  # noqa: E731
        return Response({
            "scope": "national" if user.role == UserRole.NATIONAL_ADMIN else "municipality",
            "kpis": {
                "governorates": len({r["governorate"] for r in per}),
                "municipalities": len(per),
                "citizens": total("citizens"),
                "budget_tnd": total("budget_tnd"),
                "committed_tnd": total("committed_tnd"),
                "disbursed_tnd": total("disbursed_tnd"),
                "active_projects": total("active_projects"),
                "completed_projects": total("completed_projects"),
                "suspended_projects": total("suspended_projects"),
                "critical_anomalies": total("critical_anomalies"),
                "open_anomalies": total("open_anomalies"),
                "pending_approvals": total("pending_approvals"),
                "pending_inspections": total("pending_inspections"),
                "proposals": scope(Proposal.objects.all()).count(),
                "open_rounds": rounds.filter(status="OPEN").count(),
                "contributions": scope(Contribution.objects.all(), "funding_round__municipality_id").count(),
                "receipts": receipts.count(),
                "receipts_confirmed": receipts.filter(confirmation_status="CONFIRMED").count(),
                "receipts_failed": receipts.filter(confirmation_status__in=("FAILED", "REVERTED")).count(),
            },
            "municipalities": per,
            "budget_by_category": [{"category": k, "contract_value_tnd": v} for k, v in sorted(by_category.items())],
            "monthly_settlements": monthly,
            "fiscal_years": sorted(set(scope(BudgetEnvelope.objects.all()).values_list("fiscal_year", flat=True))),
        })
