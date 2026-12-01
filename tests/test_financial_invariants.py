"""Phase 7 financial, Decimal arithmetic, row-locking, and QF invariant tests."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
import pytest
from rest_framework import exceptions

from apps.accounts.models import UserRole
from apps.budgeting.models import (
    BudgetEnvelope,
    Contribution,
    ContributionType,
    EligibilityStatus,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalStatus,
)
from apps.budgeting.services import (
    QFProposalAllocationInput,
    allocate_budget_to_project,
    compute_qf_standard_v1,
    record_qf_allocations,
    release_reserved_budget,
    reserve_budget_for_round,
)
from apps.governance.models import Municipality

User = get_user_model()


@pytest.mark.django_db
def test_budget_lifecycle_decimal_precision_and_no_negative_remaining():
    muni = Municipality.objects.create(code="TN-FIN-01", name="Nabeul", governorate="Nabeul")
    admin = User.objects.create_user(username="fin_admin", password="pw", role=UserRole.NATIONAL_ADMIN)
    citizen = User.objects.create_user(
        username="fin_cit", password="pw", role=UserRole.COOP_MEMBER, municipality=muni
    )

    envelope = BudgetEnvelope.objects.create(
        municipality=muni,
        fiscal_year=2026,
        total_amount_tnd=Decimal("1000.000"),
    )

    # Reserve 400.125 TND (exact millimes).
    reserve_budget_for_round(envelope_id=envelope.id, amount_tnd=Decimal("400.125"), actor=admin)
    envelope.refresh_from_db()
    assert envelope.reserved_amount_tnd == Decimal("400.125")
    assert envelope.remaining_amount_tnd == Decimal("599.875")

    # Over-reservation beyond remaining_amount_tnd is rejected.
    with pytest.raises(exceptions.ValidationError):
        reserve_budget_for_round(
            envelope_id=envelope.id, amount_tnd=Decimal("600.000"), actor=admin
        )

    # Cannot allocate unapproved proposal.
    proposal = Proposal.objects.create(
        municipality=muni,
        submitter=citizen,
        title="Drainage project",
        description="Fix stormwater drainage",
        status=ProposalStatus.SUBMITTED,
    )
    with pytest.raises(exceptions.ValidationError):
        allocate_budget_to_project(
            envelope_id=envelope.id,
            proposal_id=proposal.id,
            title="Drainage Works",
            scope_summary="Scope",
            contractor_name="BTP Cap Bon",
            contract_value_tnd=Decimal("500.000"),
            from_reserved_tnd=Decimal("300.000"),
            worksite_latitude=Decimal("36.456100"),
            worksite_longitude=Decimal("10.737600"),
            actor=admin,
        )

    # Approve proposal, then allocate 500.000 using 300.000 from reserved + 200.000 from remaining.
    proposal.status = ProposalStatus.APPROVED
    proposal.save(update_fields=["status"])
    project = allocate_budget_to_project(
        envelope_id=envelope.id,
        proposal_id=proposal.id,
        title="Drainage Works",
        scope_summary="Scope",
        contractor_name="BTP Cap Bon",
        contract_value_tnd=Decimal("500.000"),
        from_reserved_tnd=Decimal("300.000"),
        worksite_latitude=Decimal("36.456100"),
        worksite_longitude=Decimal("10.737600"),
        actor=admin,
    )
    assert project.contract_value_tnd == Decimal("500.000")

    envelope.refresh_from_db()
    assert envelope.reserved_amount_tnd == Decimal("100.125")
    assert envelope.allocated_amount_tnd == Decimal("500.000")
    assert envelope.disbursed_amount_tnd == Decimal("0.000")
    assert envelope.remaining_amount_tnd == Decimal("399.875")

    # Release leftover 100.125 reservation -> remaining becomes 500.000.
    release_reserved_budget(envelope_id=envelope.id, amount_tnd=Decimal("100.125"), actor=admin)
    envelope.refresh_from_db()
    assert envelope.reserved_amount_tnd == Decimal("0.000")
    assert envelope.remaining_amount_tnd == Decimal("500.000")


@pytest.mark.django_db
def test_qf_allocation_excludes_non_monetary_support_and_enforces_pool_cap():
    muni = Municipality.objects.create(code="TN-QF-01", name="Gabes", governorate="Gabes")
    c1 = User.objects.create_user(
        username="qf_c1", password="pw", role=UserRole.COOP_MEMBER, municipality=muni
    )
    c2 = User.objects.create_user(
        username="qf_c2", password="pw", role=UserRole.COOP_MEMBER, municipality=muni
    )
    c3 = User.objects.create_user(
        username="qf_c3", password="pw", role=UserRole.COOP_MEMBER, municipality=muni
    )
    agent = User.objects.create_user(
        username="qf_agent", password="pw", role=UserRole.AGENT_SERVICE
    )
    envelope = BudgetEnvelope.objects.create(
        municipality=muni, fiscal_year=2026, total_amount_tnd=Decimal("50000.000")
    )
    now = timezone.now()
    round_obj = FundingRound.objects.create(
        municipality=muni,
        budget_envelope=envelope,
        title="Gabes QF 2026",
        matching_pool_tnd=Decimal("50.000"),
        budget_cap_tnd=Decimal("100.000"),
        status=FundingRoundStatus.CLOSED,
        starts_at=now - timedelta(days=5),
        ends_at=now - timedelta(days=1),
    )
    proposal = Proposal.objects.create(
        municipality=muni,
        funding_round=round_obj,
        submitter=c1,
        title="Oasis solar pump",
        description="Solar irrigation repair",
    )

    # 2 monetary contributions: 9.000 TND and 16.000 TND.
    # (sqrt(9) + sqrt(16))^2 = (3 + 4)^2 = 49.000000 ; raw matching = 49 - 25 = 24.000 TND.
    Contribution.objects.create(
        funding_round=round_obj,
        proposal=proposal,
        participant=c1,
        idempotency_key="qf-m1",
        contribution_type=ContributionType.MONETARY_TND,
        amount_tnd=Decimal("9.000"),
        eligibility_status=EligibilityStatus.ELIGIBLE,
    )
    Contribution.objects.create(
        funding_round=round_obj,
        proposal=proposal,
        participant=c2,
        idempotency_key="qf-m2",
        contribution_type=ContributionType.MONETARY_TND,
        amount_tnd=Decimal("16.000"),
        eligibility_status=EligibilityStatus.ELIGIBLE,
    )
    # 1 non-monetary VERIFIED_SUPPORT_WEIGHT contribution must NOT enter monetary QF math.
    Contribution.objects.create(
        funding_round=round_obj,
        proposal=proposal,
        participant=c3,
        idempotency_key="qf-s1",
        contribution_type=ContributionType.VERIFIED_SUPPORT_WEIGHT,
        amount_tnd=Decimal("0.000"),
        support_weight=Decimal("5.0000"),
        eligibility_status=EligibilityStatus.ELIGIBLE,
    )

    expected_score, expected_raw = compute_qf_standard_v1([Decimal("9.000"), Decimal("16.000")])
    assert expected_score == Decimal("49.000000")
    assert expected_raw == Decimal("24.000")

    # Exceeding matching_pool_tnd (50.000) is rejected.
    with pytest.raises(exceptions.ValidationError):
        record_qf_allocations(
            funding_round_id=round_obj.id,
            formula_version="qf_standard_v1",
            allocations=[
                QFProposalAllocationInput(
                    proposal_id=proposal.id,
                    qf_score=expected_score,
                    raw_matching_amount_tnd=expected_raw,
                    allocated_matching_tnd=Decimal("60.000"),
                )
            ],
            actor=agent,
        )

    # Wrong qf_score (e.g. mistakenly treating support_weight=5 as TND) is rejected.
    with pytest.raises(exceptions.ValidationError):
        record_qf_allocations(
            funding_round_id=round_obj.id,
            formula_version="qf_standard_v1",
            allocations=[
                QFProposalAllocationInput(
                    proposal_id=proposal.id,
                    qf_score=Decimal("85.300000"),
                    raw_matching_amount_tnd=Decimal("55.300"),
                    allocated_matching_tnd=Decimal("24.000"),
                )
            ],
            actor=agent,
        )

    # Valid allocation stores monetary and non-monetary support counts separately.
    results = record_qf_allocations(
        funding_round_id=round_obj.id,
        formula_version="qf_standard_v1",
        allocations=[
            QFProposalAllocationInput(
                proposal_id=proposal.id,
                qf_score=expected_score,
                raw_matching_amount_tnd=expected_raw,
                allocated_matching_tnd=Decimal("24.000"),
            )
        ],
        actor=agent,
    )
    assert len(results) == 1
    row = results[0]
    assert row.eligible_contributor_count == 2
    assert row.direct_contributions_tnd == Decimal("25.000")
    assert row.verified_support_count == 1
    assert row.total_support_weight == Decimal("5.0000")
    assert row.allocated_matching_tnd == Decimal("24.000")
    assert row.calculation_inputs["monetary_contributions_tnd"] == ["9.000", "16.000"]
    assert row.calculation_inputs["verified_support_weights"] == ["5.0000"]
