"""Phase 3 authentication, SimpleJWT, RBAC, and municipality isolation tests."""

from decimal import Decimal

from django.contrib.auth import get_user_model
import pytest
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import UserRole
from apps.accounts.permissions import (
    IsAgentService,
    IsAssignedContractorOrAuditor,
    IsHumanApprover,
    IsNationalAdmin,
    IsRegionalAuditor,
    scope_queryset_to_municipality,
)
from apps.budgeting.models import BudgetEnvelope, Proposal
from apps.governance.models import Municipality
from apps.works.models import ContractorAssignment, Milestone, Tranche, WorkProject

User = get_user_model()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def municipalities(db):
    tunis = Municipality.objects.create(code="TN-TUN-01", name="Tunis", governorate="Tunis")
    sfax = Municipality.objects.create(code="TN-SFX-01", name="Sfax", governorate="Sfax")
    return tunis, sfax


@pytest.mark.django_db
def test_register_login_refresh_logout_and_jwt_claims(api_client, municipalities):
    tunis, _ = municipalities

    reg_resp = api_client.post(
        "/api/auth/register/",
        {
            "username": "amina_tunis",
            "email": "amina@example.tn",
            "password": "StrongPassword!2026",
            "municipality_id": str(tunis.id),
            "preferred_dialect": "ar-TN",
            "accept_terms": True,
        },
        format="json",
    )
    assert reg_resp.status_code == 201
    assert reg_resp.data["role"] == UserRole.COOP_MEMBER
    assert reg_resp.data["municipality_id"] == str(tunis.id)

    login_resp = api_client.post(
        "/api/auth/login/",
        {"username": "amina_tunis", "password": "StrongPassword!2026"},
        format="json",
    )
    assert login_resp.status_code == 200
    access_str = login_resp.data["access"]
    refresh_str = login_resp.data["refresh"]

    token = AccessToken(access_str)
    assert token["role"] == UserRole.COOP_MEMBER
    assert token["municipality_id"] == str(tunis.id)
    assert token["governorate"] == "Tunis"
    assert token["preferred_dialect"] == "ar-TN"

    refresh_resp = api_client.post(
        "/api/auth/refresh/",
        {"refresh": refresh_str},
        format="json",
    )
    assert refresh_resp.status_code == 200
    assert "access" in refresh_resp.data

    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh_resp.data['access']}")
    me_resp = api_client.get("/api/auth/me/")
    assert me_resp.status_code == 200
    assert me_resp.data["username"] == "amina_tunis"

    logout_resp = api_client.post(
        "/api/auth/logout/",
        {"refresh": refresh_str},
        format="json",
    )
    assert logout_resp.status_code == 205

    # Refreshing a blacklisted token must fail.
    reuse_resp = api_client.post(
        "/api/auth/refresh/",
        {"refresh": refresh_str},
        format="json",
    )
    assert reuse_resp.status_code == 401


@pytest.mark.django_db
def test_privilege_escalation_blocked_on_register_and_profile_patch(api_client, municipalities):
    tunis, sfax = municipalities

    for elevated_role in (
        UserRole.REGIONAL_AUDITOR,
        UserRole.NATIONAL_ADMIN,
        UserRole.AGENT_SERVICE,
    ):
        resp = api_client.post(
            "/api/auth/register/",
            {
                "username": f"attacker_{elevated_role.lower()}",
                "password": "StrongPassword!2026",
                "role": elevated_role,
                "municipality_id": str(tunis.id),
            },
            format="json",
        )
        assert resp.status_code == 400

    citizen = User.objects.create_user(
        username="citizen_patch",
        password="StrongPassword!2026",
        role=UserRole.COOP_MEMBER,
        municipality=tunis,
    )
    api_client.force_authenticate(user=citizen)
    patch_resp = api_client.patch(
        "/api/auth/me/",
        {
            "role": UserRole.NATIONAL_ADMIN,
            "municipality_id": str(sfax.id),
            "is_contractor": True,
            "preferred_dialect": "fr-TN",
        },
        format="json",
    )
    assert patch_resp.status_code == 200
    citizen.refresh_from_db()
    assert citizen.role == UserRole.COOP_MEMBER
    assert citizen.municipality_id == tunis.id
    assert citizen.is_contractor is False
    assert citizen.preferred_dialect == "fr-TN"


@pytest.mark.django_db
def test_municipality_scoping_and_role_permissions(municipalities):
    tunis, sfax = municipalities
    citizen_tunis = User.objects.create_user(
        username="cit_tunis", password="pw", role=UserRole.COOP_MEMBER, municipality=tunis
    )
    auditor_tunis = User.objects.create_user(
        username="aud_tunis", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=tunis
    )
    auditor_sfax = User.objects.create_user(
        username="aud_sfax", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=sfax
    )
    admin = User.objects.create_user(
        username="nat_admin", password="pw", role=UserRole.NATIONAL_ADMIN
    )
    agent = User.objects.create_user(
        username="agent_svc", password="pw", role=UserRole.AGENT_SERVICE
    )

    p_tunis = Proposal.objects.create(
        municipality=tunis, submitter=citizen_tunis, title="Tunis road", description="desc"
    )
    p_sfax = Proposal.objects.create(
        municipality=sfax, submitter=citizen_tunis, title="Sfax lighting", description="desc"
    )

    assert list(scope_queryset_to_municipality(Proposal.objects.all(), auditor_tunis)) == [p_tunis]
    assert list(scope_queryset_to_municipality(Proposal.objects.all(), auditor_sfax)) == [p_sfax]
    assert scope_queryset_to_municipality(Proposal.objects.all(), admin).count() == 2

    factory = APIRequestFactory()
    req_agent = factory.post("/")
    req_agent.user = agent
    assert IsAgentService().has_permission(req_agent, None) is True
    assert IsRegionalAuditor().has_permission(req_agent, None) is False
    assert IsNationalAdmin().has_permission(req_agent, None) is False
    assert IsHumanApprover().has_permission(req_agent, None) is False


@pytest.mark.django_db
def test_self_approval_and_cross_municipality_approval_blocked(municipalities):
    tunis, sfax = municipalities
    citizen = User.objects.create_user(
        username="cit1", password="pw", role=UserRole.COOP_MEMBER, municipality=tunis
    )
    contractor = User.objects.create_user(
        username="contractor1",
        password="pw",
        role=UserRole.COOP_MEMBER,
        municipality=tunis,
        is_contractor=True,
    )
    # Edge case: even if a contractor also held REGIONAL_AUDITOR, self-approval must fail.
    contractor_auditor = User.objects.create_user(
        username="contractor_aud",
        password="pw",
        role=UserRole.REGIONAL_AUDITOR,
        municipality=tunis,
        is_contractor=True,
    )
    auditor_tunis = User.objects.create_user(
        username="aud_t", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=tunis
    )
    auditor_sfax = User.objects.create_user(
        username="aud_s", password="pw", role=UserRole.REGIONAL_AUDITOR, municipality=sfax
    )

    envelope = BudgetEnvelope.objects.create(
        municipality=tunis, fiscal_year=2026, total_amount_tnd=Decimal("50000.000")
    )
    proposal = Proposal.objects.create(
        municipality=tunis, submitter=citizen, title="Park", description="Build park"
    )
    project = WorkProject.objects.create(
        municipality=tunis,
        proposal=proposal,
        budget_envelope=envelope,
        title="Park Build",
        scope_summary="Scope",
        contractor_name="Co SARL",
        contractor_user=contractor,
        contract_value_tnd=Decimal("10000.000"),
        worksite_latitude=Decimal("36.800000"),
        worksite_longitude=Decimal("10.180000"),
    )
    ContractorAssignment.objects.create(
        project=project, user=contractor, assigned_by=auditor_tunis
    )
    ContractorAssignment.objects.create(
        project=project, user=contractor_auditor, assigned_by=auditor_tunis
    )
    milestone = Milestone.objects.create(project=project, sequence_number=1, title="Phase 1")
    tranche = Tranche.objects.create(
        project=project, milestone=milestone, amount_tnd=Decimal("5000.000")
    )

    factory = APIRequestFactory()
    perm_approver = IsHumanApprover()
    perm_contractor = IsAssignedContractorOrAuditor()

    # Contractor can submit work/evidence on assigned project, but CANNOT approve tranche.
    req_c = factory.post("/")
    req_c.user = contractor
    assert perm_contractor.has_object_permission(req_c, None, milestone) is True
    assert perm_approver.has_permission(req_c, None) is False

    req_ca = factory.post("/")
    req_ca.user = contractor_auditor
    assert perm_approver.has_object_permission(req_ca, None, tranche) is False

    # Cross-municipality auditor is blocked.
    req_sfax = factory.post("/")
    req_sfax.user = auditor_sfax
    assert perm_approver.has_object_permission(req_sfax, None, tranche) is False

    # Same-municipality independent auditor is allowed.
    req_tunis = factory.post("/")
    req_tunis.user = auditor_tunis
    assert perm_approver.has_object_permission(req_tunis, None, tranche) is True
