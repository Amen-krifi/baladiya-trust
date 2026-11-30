"""Transactional financial, budget-locking, and QF traceability services (Phase 7)."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
import uuid

from django.db import transaction
from rest_framework import exceptions

from apps.accounts.models import UserRole
from apps.accounts.permissions import user_can_access_municipality
from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    ContributionType,
    EligibilityStatus,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalStatus,
    QFAllocationResult,
)
from apps.governance.models import AuditEvent
from apps.works.models import WorkProject

MILLIME_QUANT = Decimal("0.001")
SCORE_QUANT = Decimal("0.000001")


@dataclass(frozen=True)
class QFProposalAllocationInput:
    proposal_id: uuid.UUID
    qf_score: Decimal
    raw_matching_amount_tnd: Decimal
    allocated_matching_tnd: Decimal


def compute_qf_standard_v1(monetary_amounts: list[Decimal]) -> tuple[Decimal, Decimal]:
    """
    Canonical Track 4 QF calculation (qf_standard_v1, matching Person B's math skill):
    - QF score = (SUM sqrt(c_i))^2
    - Raw matching amount before pool normalization = (SUM sqrt(c_i))^2 - SUM c_i
    Uses exact Decimal.sqrt() on MONETARY_TND amounts only.
    """
    if not monetary_amounts:
        return Decimal("0.000000"), Decimal("0.000")
    sqrt_sum = sum((Decimal(c).sqrt() for c in monetary_amounts), Decimal("0"))
    total_direct = sum((Decimal(c) for c in monetary_amounts), Decimal("0"))
    qf_score = (sqrt_sum * sqrt_sum).quantize(SCORE_QUANT, rounding=ROUND_HALF_UP)
    raw_matching = max(
        Decimal("0.000"),
        ((sqrt_sum * sqrt_sum) - total_direct).quantize(MILLIME_QUANT, rounding=ROUND_HALF_UP),
    )
    return qf_score, raw_matching


def reserve_budget_for_round(
    *,
    envelope_id: uuid.UUID,
    amount_tnd: Decimal,
    actor,
    reason: str = "Funding round pool reservation",
) -> BudgetEnvelope:
    """Atomically reserve available funds in a BudgetEnvelope using row locking."""
    if actor.role != UserRole.NATIONAL_ADMIN:
        raise exceptions.PermissionDenied("Only NATIONAL_ADMIN may reserve municipal budgets.")
    if amount_tnd <= Decimal("0.000"):
        raise exceptions.ValidationError({"amount_tnd": "Reservation amount must be > 0."})

    with transaction.atomic():
        envelope = BudgetEnvelope.objects.select_for_update().get(id=envelope_id)
        if amount_tnd > envelope.remaining_amount_tnd:
            raise exceptions.ValidationError(
                {
                    "amount_tnd": (
                        f"Insufficient remaining budget ({envelope.remaining_amount_tnd} TND available, "
                        f"requested {amount_tnd} TND)."
                    )
                }
            )
        before = {
            "reserved_amount_tnd": str(envelope.reserved_amount_tnd),
            "remaining_amount_tnd": str(envelope.remaining_amount_tnd),
        }
        envelope.reserved_amount_tnd += amount_tnd
        envelope.save(update_fields=["reserved_amount_tnd", "updated_at"])

        AuditEvent.objects.create(
            municipality=envelope.municipality,
            actor=actor,
            actor_role=actor.role,
            action="BUDGET_RESERVED",
            target_type="BUDGET_ENVELOPE",
            target_id=str(envelope.id),
            reason=reason,
            before_state=before,
            after_state={
                "reserved_amount_tnd": str(envelope.reserved_amount_tnd),
                "remaining_amount_tnd": str(envelope.remaining_amount_tnd),
            },
        )
        return envelope


def release_reserved_budget(
    *,
    envelope_id: uuid.UUID,
    amount_tnd: Decimal,
    actor,
    reason: str = "Release unused funding round reservation",
) -> BudgetEnvelope:
    """Atomically release reserved funds back to remaining_amount_tnd."""
    if actor.role != UserRole.NATIONAL_ADMIN:
        raise exceptions.PermissionDenied("Only NATIONAL_ADMIN may release reserved budgets.")
    if amount_tnd <= Decimal("0.000"):
        raise exceptions.ValidationError({"amount_tnd": "Release amount must be > 0."})

    with transaction.atomic():
        envelope = BudgetEnvelope.objects.select_for_update().get(id=envelope_id)
        if amount_tnd > envelope.reserved_amount_tnd:
            raise exceptions.ValidationError(
                {"amount_tnd": "Cannot release more than currently reserved_amount_tnd."}
            )
        envelope.reserved_amount_tnd -= amount_tnd
        envelope.save(update_fields=["reserved_amount_tnd", "updated_at"])

        AuditEvent.objects.create(
            municipality=envelope.municipality,
            actor=actor,
            actor_role=actor.role,
            action="BUDGET_RESERVATION_RELEASED",
            target_type="BUDGET_ENVELOPE",
            target_id=str(envelope.id),
            reason=reason,
            after_state={
                "reserved_amount_tnd": str(envelope.reserved_amount_tnd),
                "remaining_amount_tnd": str(envelope.remaining_amount_tnd),
            },
        )
        return envelope


def allocate_budget_to_project(
    *,
    envelope_id: uuid.UUID,
    proposal_id: uuid.UUID,
    title: str,
    scope_summary: str,
    contractor_name: str,
    contract_value_tnd: Decimal,
    worksite_latitude: Decimal,
    worksite_longitude: Decimal,
    from_reserved_tnd: Decimal = Decimal("0.000"),
    contractor_user=None,
    worksite_radius_meters: int = 500,
    actor,
) -> WorkProject:
    """
    Atomically commit budget funds to an APPROVED proposal and create its WorkProject.

    Converts `from_reserved_tnd` from reserved -> allocated and draws any additional
    needed value from `remaining_amount_tnd`, guaranteeing `reserved + allocated <= total`.
    """
    if actor.role != UserRole.NATIONAL_ADMIN:
        raise exceptions.PermissionDenied("Only NATIONAL_ADMIN may allocate budgets to projects.")
    if contract_value_tnd <= Decimal("0.000") or from_reserved_tnd < Decimal("0.000"):
        raise exceptions.ValidationError("Invalid contract_value_tnd or from_reserved_tnd.")
    if from_reserved_tnd > contract_value_tnd:
        raise exceptions.ValidationError(
            {"from_reserved_tnd": "from_reserved_tnd cannot exceed contract_value_tnd."}
        )

    with transaction.atomic():
        envelope = BudgetEnvelope.objects.select_for_update().get(id=envelope_id)
        proposal = Proposal.objects.select_for_update().get(id=proposal_id)

        if proposal.municipality_id != envelope.municipality_id:
            raise exceptions.ValidationError(
                {"proposal_id": "Proposal and BudgetEnvelope belong to different municipalities."}
            )
        if proposal.status != ProposalStatus.APPROVED:
            raise exceptions.ValidationError(
                {"proposal_id": f"Proposal must be APPROVED before project allocation (got {proposal.status})."}
            )
        if from_reserved_tnd > envelope.reserved_amount_tnd:
            raise exceptions.ValidationError(
                {"from_reserved_tnd": "Exceeds BudgetEnvelope reserved_amount_tnd."}
            )
        additional_needed = contract_value_tnd - from_reserved_tnd
        if additional_needed > envelope.remaining_amount_tnd:
            raise exceptions.ValidationError(
                {
                    "contract_value_tnd": (
                        f"Insufficient unencumbered budget ({envelope.remaining_amount_tnd} TND free, "
                        f"need {additional_needed} TND beyond reservation)."
                    )
                }
            )

        envelope.reserved_amount_tnd -= from_reserved_tnd
        envelope.allocated_amount_tnd += contract_value_tnd
        envelope.save(update_fields=["reserved_amount_tnd", "allocated_amount_tnd", "updated_at"])

        project = WorkProject.objects.create(
            municipality=envelope.municipality,
            proposal=proposal,
            budget_envelope=envelope,
            title=title,
            scope_summary=scope_summary,
            contractor_name=contractor_name,
            contractor_user=contractor_user,
            contract_value_tnd=contract_value_tnd,
            worksite_latitude=worksite_latitude,
            worksite_longitude=worksite_longitude,
            worksite_radius_meters=worksite_radius_meters,
        )
        AuditEvent.objects.create(
            municipality=envelope.municipality,
            actor=actor,
            actor_role=actor.role,
            action="PROJECT_BUDGET_ALLOCATED",
            target_type="WORK_PROJECT",
            target_id=str(project.id),
            after_state={
                "contract_value_tnd": str(contract_value_tnd),
                "allocated_amount_tnd": str(envelope.allocated_amount_tnd),
                "remaining_amount_tnd": str(envelope.remaining_amount_tnd),
            },
        )
        return project


def record_qf_allocations(
    *,
    funding_round_id: uuid.UUID,
    formula_version: str,
    allocations: list[QFProposalAllocationInput],
    actor,
    agent_execution_id: Optional[uuid.UUID] = None,
) -> list[QFAllocationResult]:
    """
    Persist Person B's QF calculation results with full DB-verified traceability.

    Enforces:
    - Total allocated_matching_tnd across the round <= matching_pool_tnd.
    - Total (direct MONETARY_TND + allocated_matching_tnd) <= budget_cap_tnd.
    - Only ELIGIBLE MONETARY_TND contributions enter QF money calculations;
      VERIFIED_SUPPORT_WEIGHT signals are tracked separately.
    - For formula_version='qf_standard_v1', cross-checks submitted qf_score and
      raw_matching_amount_tnd against deterministic Decimal arithmetic.
    """
    if actor.role not in (UserRole.AGENT_SERVICE, UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN):
        raise exceptions.PermissionDenied("Not authorized to record QF allocations.")

    with transaction.atomic():
        round_obj = FundingRound.objects.select_for_update().get(id=funding_round_id)
        if actor.role != UserRole.AGENT_SERVICE and not user_can_access_municipality(
            actor, round_obj.municipality_id
        ):
            raise exceptions.PermissionDenied("Cross-municipality QF allocation write forbidden.")

        if round_obj.status not in (FundingRoundStatus.CLOSED, FundingRoundStatus.OPEN, FundingRoundStatus.CALCULATED):
            raise exceptions.ValidationError(
                {"funding_round": f"Cannot record QF allocations when round is {round_obj.status}."}
            )

        total_allocated = sum((item.allocated_matching_tnd for item in allocations), Decimal("0.000"))
        if total_allocated > round_obj.matching_pool_tnd:
            raise exceptions.ValidationError(
                {
                    "allocations": (
                        f"Total QF matching allocation ({total_allocated} TND) exceeds "
                        f"matching_pool_tnd ({round_obj.matching_pool_tnd} TND)."
                    )
                }
            )

        results: list[QFAllocationResult] = []
        total_direct_round = Decimal("0.000")

        for item in allocations:
            if (
                item.qf_score < Decimal("0.000000")
                or item.raw_matching_amount_tnd < Decimal("0.000")
                or item.allocated_matching_tnd < Decimal("0.000")
            ):
                raise exceptions.ValidationError("QF scores and allocations must be non-negative.")

            proposal = Proposal.objects.get(id=item.proposal_id)
            if proposal.municipality_id != round_obj.municipality_id:
                raise exceptions.ValidationError(
                    {"proposal_id": "Proposal belongs to a different municipality."}
                )

            eligible_qs = Contribution.objects.filter(
                funding_round=round_obj,
                proposal=proposal,
                eligibility_status=EligibilityStatus.ELIGIBLE,
            ).order_by("created_at", "id")
            monetary_amounts = [
                c.amount_tnd
                for c in eligible_qs.filter(contribution_type=ContributionType.MONETARY_TND)
            ]
            support_weights = [
                c.support_weight
                for c in eligible_qs.filter(
                    contribution_type=ContributionType.VERIFIED_SUPPORT_WEIGHT
                )
            ]

            direct_sum = sum(monetary_amounts, Decimal("0.000"))
            total_direct_round += direct_sum

            if formula_version == "qf_standard_v1":
                expected_score, expected_raw = compute_qf_standard_v1(monetary_amounts)
                if abs(item.qf_score - expected_score) > Decimal("0.001000"):
                    raise exceptions.ValidationError(
                        {
                            "qf_score": (
                                f"Submitted qf_score {item.qf_score} does not match deterministic "
                                f"qf_standard_v1 calculation {expected_score} on MONETARY_TND inputs."
                            )
                        }
                    )
                if abs(item.raw_matching_amount_tnd - expected_raw) > Decimal("0.010"):
                    raise exceptions.ValidationError(
                        {
                            "raw_matching_amount_tnd": (
                                f"Submitted raw_matching_amount_tnd {item.raw_matching_amount_tnd} "
                                f"does not match {expected_raw}."
                            )
                        }
                    )

            inputs_snapshot = {
                "formula_version": formula_version,
                "monetary_contributions_tnd": [str(a) for a in monetary_amounts],
                "verified_support_weights": [str(w) for w in support_weights],
                "matching_pool_tnd": str(round_obj.matching_pool_tnd),
            }

            qf_row, _ = QFAllocationResult.objects.update_or_create(
                funding_round=round_obj,
                proposal=proposal,
                formula_version=formula_version,
                defaults={
                    "eligible_contributor_count": len(monetary_amounts),
                    "verified_support_count": len(support_weights),
                    "total_support_weight": sum(support_weights, Decimal("0.0000")),
                    "direct_contributions_tnd": direct_sum,
                    "qf_score": item.qf_score,
                    "raw_matching_amount_tnd": item.raw_matching_amount_tnd,
                    "allocated_matching_tnd": item.allocated_matching_tnd,
                    "calculation_inputs": inputs_snapshot,
                    "agent_execution_id": agent_execution_id,
                },
            )
            results.append(qf_row)

        if (total_direct_round + total_allocated) > round_obj.budget_cap_tnd:
            raise exceptions.ValidationError(
                {
                    "budget_cap_tnd": (
                        f"Combined direct ({total_direct_round}) + matching ({total_allocated}) "
                        f"exceeds round budget_cap_tnd ({round_obj.budget_cap_tnd})."
                    )
                }
            )

        round_obj.status = FundingRoundStatus.CALCULATED
        round_obj.formula_version = formula_version
        round_obj.save(update_fields=["status", "formula_version", "updated_at"])

        AuditEvent.objects.create(
            municipality=round_obj.municipality,
            actor=actor,
            actor_role=actor.role,
            action="QF_ALLOCATIONS_RECORDED",
            target_type="FUNDING_ROUND",
            target_id=str(round_obj.id),
            after_state={
                "formula_version": formula_version,
                "total_allocated_matching_tnd": str(total_allocated),
                "total_direct_tnd": str(total_direct_round),
            },
        )
        return results
