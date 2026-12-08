"""Step H2 - DjangoTreasuryRepository: the MCP server reads Person A's real database.

Selected with BALADIYA_MCP_DATA=django. Same methods and the same dict keys as the demo
repository, so the MCP tools do not change. Everything here is READ-ONLY: writes go through
Person A's services (agent/persistence.py).

Ids: funding rounds, projects and proposals are UUIDs (strings); municipalities use their code.
Money stays a string with 3 decimals, like a Django DecimalField.
"""
from __future__ import annotations

import os
import uuid
from decimal import Decimal


def _setup_django() -> None:
    """Lets the MCP server run on its own (stdio) as well as inside Django / pytest."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    from django.apps import apps
    if not apps.ready:
        django.setup()


_setup_django()

from apps.budgeting.models import BudgetEnvelope, Contribution, FundingRound, Proposal  # noqa: E402
from apps.governance.models import Municipality  # noqa: E402
from apps.works.models import Inspection, Tranche, WorkProject  # noqa: E402
from mcp_server.treasury_data import TreasuryRepository  # noqa: E402

ACTIVE_ROUND_STATUSES = ("OPEN", "CLOSED", "CALCULATED")


def _money(value) -> str:
    return f"{Decimal(value or 0):.3f}"


def _valid_uuid(value) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


class DjangoTreasuryRepository(TreasuryRepository):

    # ------------------------------------------------------------------ catalog / municipality
    def list_catalog(self) -> dict:
        munis = Municipality.objects.filter(is_active=True).order_by("code")
        rounds = FundingRound.objects.select_related("municipality").filter(
            status__in=ACTIVE_ROUND_STATUSES).order_by("-starts_at")[:50]
        projects = WorkProject.objects.select_related("municipality").exclude(
            status__in=("CANCELLED",)).order_by("title")[:50]
        return {
            "municipalities": [self._muni(m) for m in munis],
            "funding_rounds": [{"id": str(r.id), "municipality_code": r.municipality.code, "title": r.title}
                               for r in rounds],
            "projects": [{"id": str(p.id), "title": p.title, "municipality_code": p.municipality.code}
                         for p in projects],
            "data_source": "django",
        }

    @staticmethod
    def _muni(m: Municipality) -> dict:
        return {"code": m.code, "name": m.name, "governorate": m.governorate}

    def get_municipality(self, code):
        m = Municipality.objects.filter(code__iexact=code or "").first()
        return self._muni(m) if m else None

    def get_budget_envelope(self, municipality_code, fiscal_year=None):
        qs = BudgetEnvelope.objects.select_related("municipality").filter(
            municipality__code__iexact=municipality_code or "")
        if fiscal_year:
            qs = qs.filter(fiscal_year=fiscal_year)
        env = qs.order_by("-fiscal_year").first()
        if env is None:
            return None
        return {"municipality_code": env.municipality.code, "fiscal_year": env.fiscal_year,
                "total_amount_tnd": _money(env.total_amount_tnd),
                "reserved_amount_tnd": _money(env.reserved_amount_tnd),
                "allocated_amount_tnd": _money(env.allocated_amount_tnd),
                "disbursed_amount_tnd": _money(env.disbursed_amount_tnd)}

    # ------------------------------------------------------------------ funding rounds
    def get_funding_round(self, round_id):
        rid = _valid_uuid(round_id)
        r = FundingRound.objects.select_related("municipality").filter(id=rid).first() if rid else None
        if r is None:
            return None
        return {"id": str(r.id), "municipality_code": r.municipality.code, "title": r.title,
                "matching_pool_tnd": _money(r.matching_pool_tnd), "budget_cap_tnd": _money(r.budget_cap_tnd),
                "formula_version": r.formula_version, "rules_config": r.rules_config or {},
                "status": r.status, "starts_at": r.starts_at.isoformat(), "ends_at": r.ends_at.isoformat()}

    def list_contributions(self, round_id):
        """All contributions of the round. The QF skill keeps only ELIGIBLE + MONETARY_TND ones,
        which is exactly the set Person A recomputes in record_qf_allocations."""
        rid = _valid_uuid(round_id)
        if rid is None:
            return []
        rows = Contribution.objects.filter(funding_round_id=rid).order_by("created_at", "id")
        return [{"id": str(c.id), "funding_round_id": str(c.funding_round_id), "proposal_id": str(c.proposal_id),
                 "participant_id": str(c.participant_id), "amount_tnd": _money(c.amount_tnd),
                 "support_weight": f"{Decimal(c.support_weight):.4f}", "contribution_type": c.contribution_type,
                 "eligibility_status": c.eligibility_status} for c in rows]

    def list_proposals(self, round_id):
        rid = _valid_uuid(round_id)
        if rid is None:
            return []
        rows = Proposal.objects.select_related("municipality").filter(funding_round_id=rid).exclude(
            status__in=("REJECTED", "ARCHIVED")).order_by("created_at")
        return [{"id": str(p.id), "title": p.title, "description": p.description,
                 "municipality": p.municipality.name} for p in rows]

    # ------------------------------------------------------------------ works
    def get_project(self, project_id):
        pid = _valid_uuid(project_id)
        p = WorkProject.objects.select_related("municipality").filter(id=pid).first() if pid else None
        if p is None:
            return None
        tranches = Tranche.objects.select_related("milestone").filter(project=p).order_by(
            "milestone__sequence_number")
        return {
            "id": str(p.id), "municipality_code": p.municipality.code,
            "proposal_id": str(p.proposal_id) if p.proposal_id else None, "title": p.title,
            "contractor_name": p.contractor_name, "contract_value_tnd": _money(p.contract_value_tnd),
            "worksite_radius_meters": p.worksite_radius_meters, "status": p.status,
            "target_end_date": p.target_end_date.isoformat() if p.target_end_date else None,
            "tranches": [{"id": str(t.id), "milestone_sequence": t.milestone.sequence_number,
                          "milestone_title": t.milestone.title, "amount_tnd": _money(t.amount_tnd),
                          "settled_amount_tnd": _money(t.settled_amount_tnd),
                          "approval_status": t.approval_status, "payment_status": t.payment_status}
                         for t in tranches],
        }

    def list_inspections(self, project_id):
        """Inspections in time order, with the % of the contract already paid at that moment
        (tranches SETTLED, counted from the time they were approved)."""
        pid = _valid_uuid(project_id)
        p = WorkProject.objects.filter(id=pid).first() if pid else None
        if p is None:
            return []
        contract = Decimal(p.contract_value_tnd) or Decimal("1")
        settled = list(Tranche.objects.filter(project=p, payment_status="SETTLED")
                       .values_list("approved_at", "settled_amount_tnd"))
        out = []
        for ins in Inspection.objects.filter(project=p).exclude(review_status="REJECTED").order_by("captured_at"):
            paid = sum((Decimal(a or 0) for when, a in settled if when is None or when <= ins.captured_at),
                       Decimal("0"))
            out.append({
                "project_id": str(p.id), "inspection_id": str(ins.id),
                "milestone_id": str(ins.milestone_id) if ins.milestone_id else None,
                "captured_at": ins.captured_at.isoformat(),
                "progress_pct": float(ins.progress_percentage),
                "paid_pct": float(paid / contract * 100),
                "distance_to_worksite_m": float(ins.distance_to_worksite_m or 0.0),
                "worksite_radius_m": p.worksite_radius_meters,
                "gps_accuracy_m": float(ins.gps_accuracy_m if ins.gps_accuracy_m is not None else 10.0),
            })
        return out

