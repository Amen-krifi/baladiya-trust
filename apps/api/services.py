"""Transactional domain service helpers shared by REST API v1 and Phase 6 contracts."""

from decimal import Decimal
import math
from typing import Optional

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import exceptions

from apps.accounts.models import UserRole
from apps.accounts.permissions import is_assigned_contractor, user_can_access_municipality
from apps.budgeting.models import (
    Contribution,
    ContributionType,
    EligibilityStatus,
    FundingRound,
    FundingRoundStatus,
    Proposal,
    ProposalStatus,
)
from apps.governance.models import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTargetType,
    AuditEvent,
    CredentialStatus,
    ResidencyCredentialRef,
)
from apps.works.models import (
    Inspection,
    InspectionReviewStatus,
    InspectionSource,
    Milestone,
    Tranche,
    TrancheApprovalStatus,
    WorkProject,
)

EARTH_RADIUS_METERS = 6_371_000.0


class ConflictAPIException(exceptions.APIException):
    status_code = 409
    default_detail = "Idempotency or state conflict."
    default_code = "conflict"


def haversine_distance_meters(
    lat1: float | Decimal,
    lon1: float | Decimal,
    lat2: float | Decimal,
    lon2: float | Decimal,
) -> float:
    """Compute great-circle distance in meters between two WGS84 coordinate pairs."""
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lambda = math.radians(float(lon2) - float(lon1))

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(EARTH_RADIUS_METERS * c, 2)


def record_idempotent_contribution(
    *,
    funding_round_id,
    proposal_id,
    actor,
    idempotency_key: str,
    contribution_type: str,
    amount_tnd: Decimal,
    support_weight: Decimal,
    credential_ref_id: Optional[str] = None,
    nullifier_hash: str = "",
) -> tuple[Contribution, bool]:
    """
    Create or replay an idempotent contribution/support event inside a funding round.

    Enforces funding round status/time window, municipal scope, residency credential
    validity, and unique participant/nullifier rules.
    """
    with transaction.atomic():
        existing = Contribution.objects.filter(idempotency_key=idempotency_key).first()
        if existing is not None:
            if (
                str(existing.funding_round_id) == str(funding_round_id)
                and str(existing.proposal_id) == str(proposal_id)
                and existing.participant_id == actor.id
            ):
                return existing, False
            raise ConflictAPIException(
                "idempotency_key was already used for a different contribution payload."
            )

        funding_round = (
            FundingRound.objects.select_for_update()
            .select_related("municipality")
            .get(id=funding_round_id)
        )
        if not user_can_access_municipality(actor, funding_round.municipality_id):
            raise exceptions.PermissionDenied(
                "Cross-municipality contributions are not permitted."
            )

        now = timezone.now()
        if funding_round.status != FundingRoundStatus.OPEN:
            raise exceptions.ValidationError(
                {"funding_round": f"Funding round is {funding_round.status}, not OPEN."}
            )
        if not (funding_round.starts_at <= now <= funding_round.ends_at):
            raise exceptions.ValidationError(
                {"funding_round": "Funding round is outside its permitted time window."}
            )

        proposal = Proposal.objects.get(id=proposal_id)
        if proposal.municipality_id != funding_round.municipality_id:
            raise exceptions.ValidationError(
                {"proposal": "Proposal belongs to a different municipality."}
            )
        if proposal.funding_round_id and proposal.funding_round_id != funding_round.id:
            raise exceptions.ValidationError(
                {"proposal": "Proposal is assigned to a different funding round."}
            )

        if contribution_type == ContributionType.MONETARY_TND and amount_tnd <= Decimal("0.000"):
            raise exceptions.ValidationError(
                {"amount_tnd": "MONETARY_TND contributions require amount_tnd > 0."}
            )
        if (
            contribution_type == ContributionType.VERIFIED_SUPPORT_WEIGHT
            and amount_tnd != Decimal("0.000")
        ):
            raise exceptions.ValidationError(
                {"amount_tnd": "Non-monetary VERIFIED_SUPPORT_WEIGHT must have amount_tnd = 0.000."}
            )

        credential = None
        eligibility = EligibilityStatus.PENDING
        effective_nullifier = nullifier_hash.strip()

        if credential_ref_id:
            credential = ResidencyCredentialRef.objects.get(id=credential_ref_id)
            if credential.user_id != actor.id:
                raise exceptions.PermissionDenied("Residency credential belongs to another user.")
            if credential.municipality_id != funding_round.municipality_id:
                raise exceptions.ValidationError(
                    {"credential_ref": "Credential municipality does not match funding round."}
                )
            if credential.status != CredentialStatus.ACTIVE or credential.expires_at <= now:
                raise exceptions.ValidationError(
                    {"credential_ref": "Residency credential is expired or revoked."}
                )
            eligibility = EligibilityStatus.ELIGIBLE
            if not effective_nullifier:
                effective_nullifier = f"{funding_round.id}:{credential.nullifier_hash}"
        elif not funding_round.rules_config.get("require_credential_ref", False):
            # Verified Coop Member in same municipality without explicit ZK ref stays PENDING unless rules allow.
            eligibility = EligibilityStatus.ELIGIBLE if effective_nullifier else EligibilityStatus.PENDING
        else:
            raise exceptions.ValidationError(
                {"credential_ref": "This funding round requires an active ResidencyCredentialRef."}
            )

        try:
            contribution = Contribution.objects.create(
                funding_round=funding_round,
                proposal=proposal,
                participant=actor,
                credential_ref=credential,
                nullifier_hash=effective_nullifier,
                idempotency_key=idempotency_key,
                contribution_type=contribution_type,
                amount_tnd=amount_tnd,
                support_weight=support_weight,
                eligibility_status=eligibility,
            )
        except IntegrityError as exc:
            raise ConflictAPIException(
                "Duplicate contribution for this participant or nullifier in this round/proposal."
            ) from exc

        AuditEvent.objects.create(
            municipality=funding_round.municipality,
            actor=actor,
            actor_role=actor.role,
            action="CONTRIBUTION_RECORDED",
            target_type="CONTRIBUTION",
            target_id=str(contribution.id),
            after_state={
                "funding_round_id": str(funding_round.id),
                "proposal_id": str(proposal.id),
                "contribution_type": contribution.contribution_type,
                "amount_tnd": str(contribution.amount_tnd),
                "eligibility_status": contribution.eligibility_status,
            },
        )
        return contribution, True


def ingest_inspection_packet(
    *,
    event_id,
    project_id,
    milestone_id,
    captured_at,
    latitude: Decimal,
    longitude: Decimal,
    gps_accuracy_m: Optional[float],
    progress_percentage: int,
    evidence_ref: str,
    evidence_hash: str,
    source: str = InspectionSource.REST,
    actor=None,
    inspector_service_id: str = "",
) -> tuple[Inspection, bool]:
    """
    Validate and idempotently persist an inspection packet (REST or gRPC stream).

    Calculates worksite geodesic distance; flags out-of-radius packets without
    auto-approving milestones or tranches.
    """
    with transaction.atomic():
        existing = Inspection.objects.filter(event_id=event_id).first()
        if existing is not None:
            if str(existing.project_id) == str(project_id) and str(existing.milestone_id) == str(
                milestone_id
            ):
                return existing, False
            raise ConflictAPIException("event_id already exists for a different project/milestone.")

        project = WorkProject.objects.select_related("municipality").get(id=project_id)
        milestone = Milestone.objects.get(id=milestone_id)
        if milestone.project_id != project.id:
            raise exceptions.ValidationError(
                {"milestone": "Milestone does not belong to the specified project."}
            )

        if actor is not None and actor.role != UserRole.AGENT_SERVICE:
            if not user_can_access_municipality(actor, project.municipality_id):
                raise exceptions.PermissionDenied(
                    "Cross-municipality inspection submission is forbidden."
                )

        distance_m = haversine_distance_meters(
            latitude,
            longitude,
            project.worksite_latitude,
            project.worksite_longitude,
        )
        within_radius = distance_m <= float(project.worksite_radius_meters)
        review_status = (
            InspectionReviewStatus.PENDING_REVIEW
            if within_radius
            else InspectionReviewStatus.FLAGGED
        )

        inspection = Inspection.objects.create(
            event_id=event_id,
            municipality=project.municipality,
            project=project,
            milestone=milestone,
            inspector=actor if (actor and actor.role != UserRole.AGENT_SERVICE) else None,
            inspector_service_id=inspector_service_id or (actor.username if actor else ""),
            source=source,
            captured_at=captured_at,
            latitude=latitude,
            longitude=longitude,
            gps_accuracy_m=gps_accuracy_m,
            distance_to_worksite_m=distance_m,
            within_worksite_radius=within_radius,
            progress_percentage=progress_percentage,
            evidence_ref=evidence_ref,
            evidence_hash=evidence_hash,
            review_status=review_status,
        )

        AuditEvent.objects.create(
            municipality=project.municipality,
            actor=actor,
            actor_role=actor.role if actor else "SYSTEM",
            action="INSPECTION_INGESTED",
            target_type="INSPECTION",
            target_id=str(inspection.id),
            after_state={
                "event_id": str(inspection.event_id),
                "distance_to_worksite_m": distance_m,
                "within_worksite_radius": within_radius,
                "review_status": review_status,
            },
        )
        return inspection, True


def record_human_approval(
    *,
    actor,
    target_type: str,
    target_id,
    decision: str,
    reason: str,
    approved_amount_tnd: Optional[Decimal] = None,
    agent_execution_id=None,
) -> ApprovalRecord:
    """
    Record an explicit human approval decision (REGIONAL_AUDITOR or NATIONAL_ADMIN).

    Enforces municipality scoping, anti-self-approval, and separation between
    approved tranche amounts and settled/paid states.
    """
    if actor.role not in (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN):
        raise exceptions.PermissionDenied(
            "Only REGIONAL_AUDITOR or NATIONAL_ADMIN may record approvals."
        )

    with transaction.atomic():
        if target_type == ApprovalTargetType.PROPOSAL:
            proposal = Proposal.objects.select_for_update().get(id=target_id)
            if not user_can_access_municipality(actor, proposal.municipality_id):
                raise exceptions.PermissionDenied("Cross-municipality approval forbidden.")
            if proposal.submitter_id == actor.id:
                raise exceptions.PermissionDenied("Submitters cannot approve their own proposal.")

            before = {"status": proposal.status}
            if decision == ApprovalDecision.APPROVED:
                proposal.status = ProposalStatus.APPROVED
            elif decision == ApprovalDecision.REJECTED:
                proposal.status = ProposalStatus.REJECTED
            proposal.save(update_fields=["status", "updated_at"])
            municipality = proposal.municipality
            after = {"status": proposal.status}

        elif target_type == ApprovalTargetType.TRANCHE:
            tranche = (
                Tranche.objects.select_for_update()
                .select_related("project", "project__municipality")
                .get(id=target_id)
            )
            project = tranche.project
            if not user_can_access_municipality(actor, project.municipality_id):
                raise exceptions.PermissionDenied("Cross-municipality tranche approval forbidden.")
            if project.contractor_user_id == actor.id or is_assigned_contractor(
                actor, project.id
            ):
                raise exceptions.PermissionDenied(
                    "Contractors cannot approve their own milestone payment tranche."
                )

            before = {
                "approval_status": tranche.approval_status,
                "approved_amount_tnd": str(tranche.approved_amount_tnd),
                "payment_status": tranche.payment_status,
            }
            if decision == ApprovalDecision.APPROVED:
                amount = approved_amount_tnd or tranche.amount_tnd
                if amount > tranche.amount_tnd:
                    raise exceptions.ValidationError(
                        {"approved_amount_tnd": "Approved amount cannot exceed tranche ceiling."}
                    )
                tranche.approval_status = TrancheApprovalStatus.APPROVED
                tranche.approved_amount_tnd = amount
                tranche.approved_by = actor
                tranche.approved_at = timezone.now()
            elif decision == ApprovalDecision.REJECTED:
                tranche.approval_status = TrancheApprovalStatus.REJECTED
            tranche.save(
                update_fields=[
                    "approval_status",
                    "approved_amount_tnd",
                    "approved_by",
                    "approved_at",
                    "updated_at",
                ]
            )
            municipality = project.municipality
            after = {
                "approval_status": tranche.approval_status,
                "approved_amount_tnd": str(tranche.approved_amount_tnd),
                "payment_status": tranche.payment_status,
            }
        else:
            raise exceptions.ValidationError(
                {"target_type": f"Unsupported approval target_type: {target_type}."}
            )

        approval = ApprovalRecord.objects.create(
            municipality=municipality,
            target_type=target_type,
            target_id=target_id,
            decision=decision,
            approver=actor,
            reason=reason,
            agent_execution_id=agent_execution_id,
        )
        AuditEvent.objects.create(
            municipality=municipality,
            actor=actor,
            actor_role=actor.role,
            action=f"HUMAN_{decision}_{target_type}",
            target_type=target_type,
            target_id=str(target_id),
            reason=reason,
            before_state=before,
            after_state=after,
        )
        return approval
