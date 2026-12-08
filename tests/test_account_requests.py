"""Account requests: citizens register directly; staff and service accounts are approved by a national admin."""

from datetime import date, timedelta

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountRequest, ServiceIdentity, User, UserRole
from apps.governance.models import AuditEvent, Municipality
from apps.notifications.models import Notification

pytestmark = pytest.mark.django_db
PW = "Admin-Strong-pass-2026"
APPLICANT_PW = "Applicant-Strong-pass-2026"


@pytest.fixture(autouse=True)
def _clear_throttles():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def world():
    muni = Municipality.objects.create(code="TN-11-001", name="Tunis", governorate="Tunis")
    closed = Municipality.objects.create(code="TN-11-002", name="Closed", governorate="Tunis", is_active=False)
    admin = User.objects.create_user("admin1", "admin1@gov.tn", PW, role=UserRole.NATIONAL_ADMIN)
    auditor = User.objects.create_user("aud1", "aud1@gov.tn", PW, role=UserRole.REGIONAL_AUDITOR, municipality=muni)
    citizen = User.objects.create_user("cit1", "cit1@ex.tn", PW, role=UserRole.COOP_MEMBER, municipality=muni)
    return {"muni": muni, "closed": closed, "admin": admin, "auditor": auditor, "citizen": citizen}


def as_user(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def login(username, password):
    return APIClient().post("/api/auth/login/", {"username": username, "password": password}, format="json")


def auditor_request(world, **over):
    data = {"requested_role": "REGIONAL_AUDITOR", "first_name": "Sami", "last_name": "B", "username": "sami",
            "email": "sami@gov.tn", "phone": "+216 20 000 000", "password": APPLICANT_PW,
            "requested_municipality_id": str(world["muni"].id), "organization": "Cour des comptes",
            "position": "Auditeur", "reason": "Contrôle des chantiers de la commune de Tunis."}
    data.update(over)
    return APIClient().post("/api/auth/registration-requests/", data, format="json")


def admin_request(**over):
    data = {"requested_role": "NATIONAL_ADMIN", "first_name": "Leila", "last_name": "T", "username": "leila",
            "email": "leila@gov.tn", "password": APPLICANT_PW, "organization": "Ministère de l'Intérieur",
            "position": "Directrice", "reason": "Supervision nationale des communes et des comptes."}
    data.update(over)
    return APIClient().post("/api/auth/registration-requests/", data, format="json")


def service_request(**over):
    data = {"requested_role": "AGENT_SERVICE", "email": "ops@gov.tn", "service_name": "Telemetry gateway",
            "service_description": "Receives gRPC inspection packets.", "technical_owner": "Équipe D",
            "responsible_admin": "admin1", "requested_permissions": ["SUBMIT_INSPECTIONS"],
            "environment": "LOCAL_DEMO", "reason": "Needed to store field inspection packets via REST."}
    data.update(over)
    return APIClient().post("/api/auth/registration-requests/", data, format="json")


# ------------------------------------------------------------------ citizens
def test_citizen_registration_records_consent_and_is_active_at_once(world):
    r = APIClient().post("/api/auth/register/", {
        "username": "amina", "email": "amina@ex.tn", "password": APPLICANT_PW,
        "municipality_id": str(world["muni"].id), "accept_terms": True}, format="json")
    assert r.status_code == 201 and r.data["role"] == "COOP_MEMBER"
    user = User.objects.get(username="amina")
    assert user.is_active and user.terms_accepted_at is not None and user.terms_version
    assert AccountRequest.objects.get(applicant=user).auto_approved
    assert login("amina", APPLICANT_PW).status_code == 200


def test_citizen_registration_requires_terms(world):
    r = APIClient().post("/api/auth/register/", {
        "username": "amina", "email": "amina@ex.tn", "password": APPLICANT_PW,
        "municipality_id": str(world["muni"].id)}, format="json")
    assert r.status_code == 400 and "accept_terms" in r.data


# ------------------------------------------------------------------ regional auditor
def test_auditor_request_creates_inactive_account_without_privileges(world, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        r = auditor_request(world)
    assert r.status_code == 201 and r.data["status"] == "PENDING_APPROVAL"
    user = User.objects.get(username="sami")
    assert not user.is_active and user.role == "COOP_MEMBER" and user.municipality is None
    req = AccountRequest.objects.get(applicant=user)
    assert req.requested_municipality == world["muni"] and req.organization == "Cour des comptes"
    assert Notification.objects.filter(recipient=world["admin"], kind="ACCOUNT_REQUEST").exists()
    # Pending: the right password gets a clear message, never a token
    r = login("sami", APPLICANT_PW)
    assert r.status_code == 401 and "PENDING_APPROVAL" in str(r.data) and r.data["code"] == "account_pending"
    r = login("sami", "wrong-password")
    assert r.status_code == 401 and "PENDING" not in str(r.data) and "code" not in r.data


def test_auditor_request_validation(world):
    assert auditor_request(world, requested_municipality_id=str(world["closed"].id)).status_code == 400
    assert auditor_request(world, reason="too short").status_code == 400
    assert auditor_request(world, password="123").status_code == 400
    assert auditor_request(world, email="cit1@ex.tn").status_code == 400  # email already used
    assert auditor_request(world, username="cit1").status_code == 400


def test_duplicate_open_request_is_refused(world):
    assert auditor_request(world).status_code == 201
    r = auditor_request(world, username="sami2")
    assert r.status_code == 400


def test_admin_approves_auditor_and_it_is_audited(world):
    auditor_request(world)
    req = AccountRequest.objects.get(username="sami")
    r = as_user(world["admin"]).post(f"/api/v1/admin/registration-requests/{req.id}/approve/",
                                     {"reason": "Vérifié"}, format="json")
    assert r.status_code == 200 and r.data["status"] == "APPROVED"
    user = User.objects.get(username="sami")
    assert user.is_active and user.role == "REGIONAL_AUDITOR" and user.municipality == world["muni"]
    req.refresh_from_db()
    assert req.reviewed_by == world["admin"] and req.reviewed_at is not None
    assert AuditEvent.objects.filter(action="ACCOUNT_REQUEST_APPROVED", target_id=str(req.id)).exists()
    assert login("sami", APPLICANT_PW).status_code == 200
    # processed once only
    again = as_user(world["admin"]).post(f"/api/v1/admin/registration-requests/{req.id}/approve/", {}, format="json")
    assert again.status_code == 400


def test_only_national_admins_decide(world):
    auditor_request(world)
    req = AccountRequest.objects.get(username="sami")
    url = f"/api/v1/admin/registration-requests/{req.id}/approve/"
    service = User.objects.create_user("svc", password=PW, role=UserRole.AGENT_SERVICE)
    for user in (world["citizen"], world["auditor"], service):
        assert as_user(user).post(url, {}, format="json").status_code == 403
    assert APIClient().post(url, {}, format="json").status_code == 401
    assert as_user(world["auditor"]).get("/api/v1/admin/registration-requests/").status_code == 403


def test_self_approval_is_refused(world):
    req = AccountRequest.objects.create(requested_role="NATIONAL_ADMIN", applicant=world["admin"],
                                        email="admin1@gov.tn", reason="x" * 30)
    r = as_user(world["admin"]).post(f"/api/v1/admin/registration-requests/{req.id}/approve/",
                                     {"confirm_admin_password": PW}, format="json")
    assert r.status_code == 403


def test_reject_needs_reason_and_grants_nothing(world):
    auditor_request(world)
    req = AccountRequest.objects.get(username="sami")
    url = f"/api/v1/admin/registration-requests/{req.id}/reject/"
    assert as_user(world["admin"]).post(url, {}, format="json").status_code == 400
    r = as_user(world["admin"]).post(url, {"reason": "Pas de mandat officiel."}, format="json")
    assert r.status_code == 200 and r.data["status"] == "REJECTED"
    user = User.objects.get(username="sami")
    assert not user.is_active and user.role == "COOP_MEMBER"
    r = login("sami", APPLICANT_PW)
    assert r.status_code == 401 and "REJECTED" in str(r.data) and r.data["code"] == "account_not_approved"
    status_r = APIClient().post("/api/auth/registration-requests/status/",
                                {"login": "sami", "password": APPLICANT_PW}, format="json")
    assert status_r.data["status"] == "REJECTED" and "mandat" in status_r.data["decision_reason"]


def test_users_page_cannot_bypass_the_request(world):
    auditor_request(world)
    user = User.objects.get(username="sami")
    r = as_user(world["admin"]).patch(f"/api/v1/admin/users/{user.id}/", {"is_active": True}, format="json")
    assert r.status_code == 400
    user.refresh_from_db()
    assert not user.is_active


def test_request_info_then_answer_then_cancel(world):
    auditor_request(world)
    req = AccountRequest.objects.get(username="sami")
    r = as_user(world["admin"]).post(f"/api/v1/admin/registration-requests/{req.id}/request-info/",
                                     {"reason": "Joignez votre ordre de mission."}, format="json")
    assert r.data["status"] == "ADDITIONAL_INFORMATION_REQUIRED"
    creds = {"login": "sami@gov.tn", "password": APPLICANT_PW}
    s = APIClient().post("/api/auth/registration-requests/status/", creds, format="json")
    assert "ordre de mission" in s.data["information_requested"]
    r = APIClient().post("/api/auth/registration-requests/respond/", {**creds, "response": "Ordre n° 12/2026."},
                         format="json")
    assert r.data["status"] == "PENDING_APPROVAL"
    r = APIClient().post("/api/auth/registration-requests/cancel/", creds, format="json")
    assert r.data["status"] == "CANCELLED"
    bad = APIClient().post("/api/auth/registration-requests/status/", {"login": "sami", "password": "nope"},
                           format="json")
    assert bad.status_code == 404


def test_supporting_document_is_stored_and_only_admins_read_it(world, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    doc = SimpleUploadedFile("ordre.pdf", b"%PDF-1.4 fake", content_type="application/pdf")
    data = {"requested_role": "REGIONAL_AUDITOR", "first_name": "Sami", "last_name": "B", "username": "sami",
            "email": "sami@gov.tn", "password": APPLICANT_PW, "requested_municipality_id": str(world["muni"].id),
            "organization": "Cour des comptes", "position": "Auditeur",
            "reason": "Contrôle des chantiers de la commune de Tunis.", "document": doc}
    r = APIClient().post("/api/auth/registration-requests/", data, format="multipart")
    assert r.status_code == 201
    req = AccountRequest.objects.get(username="sami")
    assert len(req.document_hash) == 64
    url = f"/api/v1/admin/registration-requests/{req.id}/document/"
    assert as_user(world["admin"]).get(url).status_code == 200
    assert as_user(world["auditor"]).get(url).status_code == 403


# ------------------------------------------------------------------ national admin
def test_admin_request_needs_step_up_password(world):
    assert admin_request().status_code == 201
    req = AccountRequest.objects.get(username="leila")
    url = f"/api/v1/admin/registration-requests/{req.id}/approve/"
    assert as_user(world["admin"]).post(url, {}, format="json").status_code == 400
    assert not User.objects.get(username="leila").is_active
    r = as_user(world["admin"]).post(url, {"confirm_admin_password": PW}, format="json")
    assert r.status_code == 200
    assert User.objects.get(username="leila").role == "NATIONAL_ADMIN"


# ------------------------------------------------------------------ service accounts
def test_service_request_creates_nothing_until_approved(world):
    before = User.objects.count()
    r = service_request()
    assert r.status_code == 201 and User.objects.count() == before
    req = AccountRequest.objects.get(service_name="Telemetry gateway")
    r = as_user(world["admin"]).post(f"/api/v1/admin/registration-requests/{req.id}/approve/", {}, format="json")
    assert r.status_code == 200
    creds = r.data["credentials"]
    assert creds["username"].startswith("svc-")
    ident = ServiceIdentity.objects.get(user__username=creds["username"])
    assert ident.user.role == "AGENT_SERVICE" and ident.permissions == ["SUBMIT_INSPECTIONS"]
    assert not ident.user.check_password("") and ident.user.password != creds["password"]  # stored hashed
    detail = as_user(world["admin"]).get(f"/api/v1/admin/registration-requests/{req.id}/")
    assert "password" not in str(detail.data) and creds["password"] not in str(detail.data)
    assert login(creds["username"], creds["password"]).status_code == 200


def test_service_account_cannot_approve_and_can_be_rotated_and_revoked(world):
    service_request()
    req = AccountRequest.objects.get(service_name="Telemetry gateway")
    creds = as_user(world["admin"]).post(f"/api/v1/admin/registration-requests/{req.id}/approve/", {},
                                         format="json").data["credentials"]
    token = login(creds["username"], creds["password"]).data["access"]
    svc = APIClient()
    svc.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert svc.get("/api/v1/projects/").status_code == 200
    assert svc.post("/api/v1/approvals/", {}, format="json").status_code == 403
    assert svc.get("/api/v1/admin/registration-requests/").status_code == 403
    ident = ServiceIdentity.objects.get(user__username=creds["username"])
    rot = as_user(world["admin"]).post(f"/api/v1/admin/service-accounts/{ident.id}/rotate/", {}, format="json")
    assert rot.status_code == 200
    assert login(creds["username"], creds["password"]).status_code == 401
    assert login(creds["username"], rot.data["credentials"]["password"]).status_code == 200
    assert as_user(world["admin"]).post(f"/api/v1/admin/service-accounts/{ident.id}/revoke/", {},
                                        format="json").status_code == 400  # reason required
    r = as_user(world["admin"]).post(f"/api/v1/admin/service-accounts/{ident.id}/revoke/",
                                     {"reason": "Service retiré."}, format="json")
    assert r.status_code == 200 and r.data["state"] == "REVOKED"
    assert svc.get("/api/v1/projects/").status_code == 401  # existing token refused at once
    assert login(creds["username"], rot.data["credentials"]["password"]).status_code == 401


def test_expired_service_account_is_refused(world):
    user = User.objects.create_user("svc-old", password=PW, role=UserRole.AGENT_SERVICE)
    ident = ServiceIdentity.objects.create(user=user, service_name="Old")
    token = login("svc-old", PW).data["access"]
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert c.get("/api/v1/projects/").status_code == 200
    ident.expires_at = timezone.now() - timedelta(minutes=1)
    ident.save()
    assert c.get("/api/v1/projects/").status_code == 401
    r = login("svc-old", PW)
    assert r.status_code == 401 and "expired" in str(r.data) and r.data["code"] == "service_account_unavailable"


def test_service_request_validation(world):
    assert service_request(requested_permissions=[]).status_code == 400
    assert service_request(requested_permissions=["NATIONAL_ADMIN"]).status_code == 400
    assert service_request(service_expires_at=str(date.today())).status_code == 400
    assert service_request().status_code == 201
    assert service_request().status_code == 400  # same service already pending


# ------------------------------------------------------------------ bootstrap
def test_bootstrap_first_admin_once(settings, db):
    url = "/api/auth/bootstrap-admin/"
    body = {"secret": "s3cret-value-for-tests", "username": "first", "email": "first@gov.tn",
            "password": "First-admin-pass-2026"}
    settings.BOOTSTRAP_ADMIN_SECRET = ""
    assert APIClient().post(url, body, format="json").status_code == 404
    settings.BOOTSTRAP_ADMIN_SECRET = "s3cret-value-for-tests"
    assert APIClient().post(url, {**body, "secret": "wrong"}, format="json").status_code == 403
    assert APIClient().post(url, {**body, "password": "short"}, format="json").status_code == 400
    r = APIClient().post(url, body, format="json")
    assert r.status_code == 201 and User.objects.get(username="first").role == "NATIONAL_ADMIN"
    assert AuditEvent.objects.filter(action="ADMIN_BOOTSTRAPPED").count() == 1
    # closed for good, even if every admin is later deactivated
    User.objects.filter(username="first").update(is_active=False)
    r = APIClient().post(url, {**body, "username": "second", "email": "second@gov.tn"}, format="json")
    assert r.status_code == 403


def test_bootstrap_refused_when_an_admin_exists(world, settings):
    settings.BOOTSTRAP_ADMIN_SECRET = "s3cret-value-for-tests"
    r = APIClient().post("/api/auth/bootstrap-admin/", {
        "secret": "s3cret-value-for-tests", "username": "first", "email": "first@gov.tn",
        "password": "First-admin-pass-2026"}, format="json")
    assert r.status_code == 403


# ------------------------------------------------------------------ contractors
def test_assigned_projects_only_for_explicit_assignments(world):
    from decimal import Decimal

    from apps.budgeting.models import BudgetEnvelope
    from apps.works.models import ContractorAssignment, WorkProject

    env = BudgetEnvelope.objects.create(municipality=world["muni"], fiscal_year=2026,
                                        total_amount_tnd=Decimal("100000.000"))
    from apps.budgeting.models import Proposal

    def project(title):
        prop = Proposal.objects.create(municipality=world["muni"], submitter=world["citizen"], title=title,
                                       description="Réparer la route", category="ROADS")
        return WorkProject.objects.create(municipality=world["muni"], proposal=prop, budget_envelope=env, title=title,
                                          scope_summary="x", contractor_name="SARL",
                                          contract_value_tnd=Decimal("1000.000"),
                                          worksite_latitude=Decimal("36.8"), worksite_longitude=Decimal("10.18"))

    mine = project("Mine")
    project("Other")
    contractor = User.objects.create_user("btp", password=PW, role=UserRole.COOP_MEMBER, municipality=world["muni"],
                                          is_contractor=True)
    ContractorAssignment.objects.create(project=mine, user=contractor, assigned_by=world["admin"])
    r = as_user(contractor).get("/api/v1/projects/assigned/")
    assert [p["title"] for p in r.data] == ["Mine"]
    assert as_user(world["citizen"]).get("/api/v1/projects/assigned/").data == []
    # Progress only on assigned projects, and never on a milestone a human already verified
    from apps.works.models import Milestone

    other = WorkProject.objects.get(title="Other")
    m_mine = Milestone.objects.create(project=mine, sequence_number=1, title="Terrassement")
    m_other = Milestone.objects.create(project=other, sequence_number=1, title="Terrassement")
    c = as_user(contractor)
    assert c.post(f"/api/v1/milestones/{m_mine.id}/submit-progress/", {"completion_percentage": 60},
                  format="json").status_code == 200
    assert c.post(f"/api/v1/milestones/{m_other.id}/submit-progress/", {"completion_percentage": 60},
                  format="json").status_code == 403
    m_mine.status = "VERIFIED"
    m_mine.save()
    assert c.post(f"/api/v1/milestones/{m_mine.id}/submit-progress/", {"completion_percentage": 10},
                  format="json").status_code == 400
    m_mine.refresh_from_db()
    assert m_mine.status == "VERIFIED"
