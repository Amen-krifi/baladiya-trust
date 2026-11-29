"""Server-side RBAC, municipality scoping, and contractor assignment permissions."""

from django.db.models import QuerySet
from rest_framework import permissions

from apps.accounts.models import UserRole
from apps.works.models import ContractorAssignment


def user_can_access_municipality(user, municipality_id) -> bool:
    """
    Enforce server-side municipal tenant scoping.

    NATIONAL_ADMIN operates nationally; COOP_MEMBER and REGIONAL_AUDITOR are strictly
    restricted to their assigned municipality. AGENT_SERVICE requires an explicit
    target municipality (never grants implicit wildcard bypass on user-facing routes).
    """
    if not user or not user.is_authenticated:
        return False
    if user.role == UserRole.NATIONAL_ADMIN:
        return True
    if user.municipality_id is None or municipality_id is None:
        return False
    return str(user.municipality_id) == str(municipality_id)


def scope_queryset_to_municipality(
    queryset: QuerySet,
    user,
    municipality_field: str = "municipality_id",
) -> QuerySet:
    """Filter a queryset by the caller's authorized municipal scope."""
    if not user or not user.is_authenticated:
        return queryset.none()
    if user.role == UserRole.NATIONAL_ADMIN:
        return queryset
    if user.municipality_id is None:
        return queryset.none()
    return queryset.filter(**{municipality_field: user.municipality_id})


def is_assigned_contractor(user, project_id) -> bool:
    """
    Verify active ContractorAssignment on a specific WorkProject.

    Coexists with the four official roles: a COOP_MEMBER (with is_contractor=True)
    gains milestone submission rights ONLY on explicitly assigned projects and
    still cannot approve milestones or payments.
    """
    if not user or not user.is_authenticated or not user.is_contractor:
        return False
    return ContractorAssignment.objects.filter(
        project_id=project_id,
        user=user,
        is_active=True,
    ).exists()


class IsAuthenticatedWithMunicipality(permissions.BasePermission):
    """Require an authenticated user (and assigned municipality unless NATIONAL_ADMIN)."""

    message = "Authenticated user with valid municipal scope required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.role == UserRole.NATIONAL_ADMIN:
            return True
        return user.municipality_id is not None

    def has_object_permission(self, request, view, obj) -> bool:
        muni_id = getattr(obj, "municipality_id", None)
        if muni_id is None and hasattr(obj, "project"):
            muni_id = obj.project.municipality_id
        if muni_id is None and hasattr(obj, "funding_round"):
            muni_id = obj.funding_round.municipality_id
        return user_can_access_municipality(request.user, muni_id)


class IsCoopMemberOrReadOnlyScoped(permissions.BasePermission):
    """Citizens/Coop Members can read scoped municipal records; writes checked per-object."""

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.role == UserRole.NATIONAL_ADMIN:
            return True
        return user.municipality_id is not None

    def has_object_permission(self, request, view, obj) -> bool:
        muni_id = getattr(obj, "municipality_id", None)
        return user_can_access_municipality(request.user, muni_id)


class IsRegionalAuditor(permissions.BasePermission):
    """
    Regional Auditor (scoped to municipality) or National Admin.

    AGENT_SERVICE is explicitly excluded: AI agents cannot exercise human audit
    or financial approval powers.
    """

    message = "Regional Auditor or National Admin privileges required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.role == UserRole.NATIONAL_ADMIN:
            return True
        return user.role == UserRole.REGIONAL_AUDITOR and user.municipality_id is not None

    def has_object_permission(self, request, view, obj) -> bool:
        muni_id = getattr(obj, "municipality_id", None)
        if muni_id is None and hasattr(obj, "project"):
            muni_id = obj.project.municipality_id
        return user_can_access_municipality(request.user, muni_id)


class IsNationalAdmin(permissions.BasePermission):
    """Restrict operation to NATIONAL_ADMIN only."""

    message = "National Administrator privileges required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.role == UserRole.NATIONAL_ADMIN)


class IsAgentService(permissions.BasePermission):
    """Restrict designated machine-to-machine persistence endpoints to AGENT_SERVICE."""

    message = "AGENT_SERVICE role required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.role == UserRole.AGENT_SERVICE)


class IsHumanApprover(permissions.BasePermission):
    """
    Human/policy approval gate: only REGIONAL_AUDITOR (within own municipality) or
    NATIONAL_ADMIN may approve proposals/milestones/tranches. Never AGENT_SERVICE,
    never proposal submitter, and never assigned contractor.
    """

    message = "Authorized human approver required; AI agents and self-approvals are forbidden."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.role == UserRole.NATIONAL_ADMIN:
            return True
        return user.role == UserRole.REGIONAL_AUDITOR and user.municipality_id is not None

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        muni_id = getattr(obj, "municipality_id", None)
        if muni_id is None and hasattr(obj, "project"):
            muni_id = obj.project.municipality_id
        if not user_can_access_municipality(user, muni_id):
            return False

        # Prevent self-approval by proposal submitter or project contractor.
        submitter_id = getattr(obj, "submitter_id", None)
        if submitter_id is not None and submitter_id == user.id:
            return False
        contractor_user_id = getattr(obj, "contractor_user_id", None)
        if contractor_user_id is not None and contractor_user_id == user.id:
            return False
        if hasattr(obj, "project"):
            if obj.project.contractor_user_id == user.id or is_assigned_contractor(
                user, obj.project_id
            ):
                return False
        return True


class IsAssignedContractorOrAuditor(permissions.BasePermission):
    """
    Allows assigned contractors (on their own active WorkProject) or scoped auditors/admins
    to submit milestone progress or inspection evidence. Does NOT grant payment approval.
    """

    message = "Assigned contractor, Regional Auditor, or National Admin privileges required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if user.role == UserRole.NATIONAL_ADMIN:
            return True
        project = getattr(obj, "project", obj)
        muni_id = getattr(project, "municipality_id", None)
        if not user_can_access_municipality(user, muni_id):
            return False
        if user.role == UserRole.REGIONAL_AUDITOR:
            return True
        return (
            getattr(project, "contractor_user_id", None) == user.id
            or is_assigned_contractor(user, project.id)
        )
