"""Evidence upload validation, inspection review, and milestone verification (Phase 8)."""

import hashlib
import os
from pathlib import Path
import uuid

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from rest_framework import exceptions

from apps.accounts.models import UserRole
from apps.accounts.permissions import is_assigned_contractor, user_can_access_municipality
from apps.governance.models import AuditEvent
from apps.works.models import (
    Inspection,
    InspectionReviewStatus,
    Milestone,
    MilestoneStatus,
)

ALLOWED_EVIDENCE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".pdf"})
ALLOWED_EVIDENCE_CONTENT_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "application/pdf",
    }
)


def validate_and_store_evidence_upload(uploaded_file, *, actor) -> dict:
    """
    Validate file size, extension, and MIME type; compute SHA-256; store under a UUID filename.

    Raw file bytes are never returned in API responses; only safe reference + digest.
    """
    if uploaded_file is None:
        raise exceptions.ValidationError({"file": "No evidence file provided."})

    max_bytes = getattr(settings, "MAX_UPLOAD_SIZE_BYTES", 5 * 1024 * 1024)
    if uploaded_file.size <= 0 or uploaded_file.size > max_bytes:
        raise exceptions.ValidationError(
            {"file": f"File size must be between 1 byte and {max_bytes} bytes."}
        )

    ext = Path(os.path.basename(uploaded_file.name)).suffix.lower()
    if ext not in ALLOWED_EVIDENCE_EXTENSIONS:
        raise exceptions.ValidationError(
            {"file": f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_EVIDENCE_EXTENSIONS)}"}
        )

    content_type = (getattr(uploaded_file, "content_type", "") or "").lower()
    if content_type and content_type not in ALLOWED_EVIDENCE_CONTENT_TYPES:
        raise exceptions.ValidationError(
            {"file": f"Unsupported content_type '{content_type}'."}
        )

    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    evidence_hash = digest.hexdigest()

    # Always generate a UUID filename — never trust client-supplied path segments.
    rel_path = f"evidence/{uuid.uuid4().hex}{ext}"
    uploaded_file.seek(0)
    saved_path = default_storage.save(rel_path, uploaded_file)

    return {
        "evidence_ref": saved_path,
        "evidence_hash": evidence_hash,
        "size_bytes": uploaded_file.size,
        "content_type": content_type or "application/octet-stream",
        "uploaded_by": str(actor.id),
    }


def review_inspection_record(
    *,
    inspection_id: uuid.UUID,
    review_status: str,
    actor,
    reason: str = "",
) -> Inspection:
    """Human auditor review of a geo-tagged inspection (never callable by AGENT_SERVICE)."""
    if actor.role not in (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN):
        raise exceptions.PermissionDenied(
            "Only REGIONAL_AUDITOR or NATIONAL_ADMIN may review inspections."
        )
    if review_status not in (
        InspectionReviewStatus.ACCEPTED,
        InspectionReviewStatus.FLAGGED,
        InspectionReviewStatus.REJECTED,
    ):
        raise exceptions.ValidationError({"review_status": "Invalid review_status."})

    with transaction.atomic():
        inspection = (
            Inspection.objects.select_for_update()
            .select_related("municipality")
            .get(id=inspection_id)
        )
        if not user_can_access_municipality(actor, inspection.municipality_id):
            raise exceptions.PermissionDenied("Cross-municipality inspection review forbidden.")

        before = {"review_status": inspection.review_status}
        inspection.review_status = review_status
        inspection.reviewed_by = actor
        inspection.save(update_fields=["review_status", "reviewed_by"])

        AuditEvent.objects.create(
            municipality=inspection.municipality,
            actor=actor,
            actor_role=actor.role,
            action="INSPECTION_REVIEWED",
            target_type="INSPECTION",
            target_id=str(inspection.id),
            reason=reason,
            before_state=before,
            after_state={"review_status": inspection.review_status},
        )
        return inspection


def verify_milestone_completion(
    *,
    milestone_id: uuid.UUID,
    decision_status: str,
    actor,
    reason: str = "",
) -> Milestone:
    """
    Explicit human verification of a Milestone (VERIFIED or REJECTED).

    GPS proximity or contractor evidence uploads NEVER auto-verify a milestone.
    """
    if actor.role not in (UserRole.REGIONAL_AUDITOR, UserRole.NATIONAL_ADMIN):
        raise exceptions.PermissionDenied(
            "Only REGIONAL_AUDITOR or NATIONAL_ADMIN may verify milestones."
        )
    if decision_status not in (MilestoneStatus.VERIFIED, MilestoneStatus.REJECTED):
        raise exceptions.ValidationError(
            {"status": "decision_status must be VERIFIED or REJECTED."}
        )

    with transaction.atomic():
        milestone = (
            Milestone.objects.select_for_update()
            .select_related("project", "project__municipality")
            .get(id=milestone_id)
        )
        project = milestone.project
        if not user_can_access_municipality(actor, project.municipality_id):
            raise exceptions.PermissionDenied("Cross-municipality milestone verification forbidden.")
        if project.contractor_user_id == actor.id or is_assigned_contractor(actor, project.id):
            raise exceptions.PermissionDenied("Contractors cannot verify their own milestone.")

        if decision_status == MilestoneStatus.VERIFIED:
            has_accepted_inspection = Inspection.objects.filter(
                milestone=milestone,
                review_status=InspectionReviewStatus.ACCEPTED,
            ).exists()
            if not has_accepted_inspection:
                raise exceptions.ValidationError(
                    {
                        "milestone": (
                            "Cannot mark milestone VERIFIED without at least one ACCEPTED inspection."
                        )
                    }
                )

        before = {"status": milestone.status}
        milestone.status = decision_status
        milestone.save(update_fields=["status", "updated_at"])

        AuditEvent.objects.create(
            municipality=project.municipality,
            actor=actor,
            actor_role=actor.role,
            action=f"MILESTONE_{decision_status}",
            target_type="MILESTONE",
            target_id=str(milestone.id),
            reason=reason,
            before_state=before,
            after_state={"status": milestone.status},
        )
        return milestone
