"""Backend added for the role-based dashboard: notifications, user management, passwords, stats, agent."""

import re
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User, UserRole
from apps.budgeting.models import BudgetEnvelope, FundingRound, FundingRoundStatus, Proposal
from apps.governance.models import AuditEvent, Municipality
from apps.integrations.models import AgentExecution
from apps.notifications.models import Notification
from apps.works.models import AnomalyEvent, Milestone, Tranche, WorkProject

pytestmark = pytest.mark.django_db
PW = "test-password-123"


def _user(name, role, muni=None, **kw):
    return User.objects.create_user(username=name, password=PW, role=role, municipality=muni,
                                    email=f"{name}@example.test", **kw)


def client(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


def rows(resp):
    return resp.data["results"] if isinstance(resp.data, dict) and "results" in resp.data else resp.data


@pytest.fixture(autouse=True)
def _clear_throttles():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def town():
    now = timezone.now()
    muni = Municipality.objects.create(code="TN-TUN-01", name="Tunis", governorate="Tunis",
                                       center_latitude=Decimal("36.8"), center_longitude=Decimal("10.18"))
    other = Municipality.objects.create(code="TN-SFX-01", name="Sfax", governorate="Sfax")
    env = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026, total_amount_tnd=Decimal("500000.000"),
                                        allocated_amount_tnd=Decimal("20000.000"), disbursed_amount_tnd=Decimal("5000.000"))
    BudgetEnvelope.objects.create(municipality=other, fiscal_year=2026, total_amount_tnd=Decimal("90000.000"))
    rnd = FundingRound.objects.create(municipality=muni, budget_envelope=env, title="Round",
                                      status=FundingRoundStatus.DRAFT, matching_pool_tnd=Decimal("1000.000"),
                                      budget_cap_tnd=Decimal("50000.000"),
                                      starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=10))
    t = {"muni": muni, "other": other, "round": rnd, "env": env,
         "citizen": _user("citizen", UserRole.COOP_MEMBER, muni),
         "auditor": _user("auditor", UserRole.REGIONAL_AUDITOR, muni),
         "foreign_auditor": _user("auditor_sfax", UserRole.REGIONAL_AUDITOR, other),
         "admin": _user("admin", UserRole.NATIONAL_ADMIN, None, governorate="Tunis"),
         "agent": _user("agent_service", UserRole.AGENT_SERVICE, None)}
    proposal = Proposal.objects.create(municipality=muni, funding_round=rnd, submitter=t["citizen"], title="Road",
                                       description="Fix the road", category="ROADS")
    project = WorkProject.objects.create(
        municipality=muni, proposal=proposal, budget_envelope=env, title="Road works", scope_summary="400 m2",
        contractor_name="Voirie SARL", contract_value_tnd=Decimal("20000.000"), status="ACTIVE",
        worksite_latitude=Decimal("36.8"), worksite_longitude=Decimal("10.18"))
    ms = Milestone.objects.create(project=project, sequence_number=1, title="Prep")
    t.update(proposal=proposal, project=project,
             tranche=Tranche.objects.create(project=project, milestone=ms, amount_tnd=Decimal("5000.000")))
    return t


# ------------------------------------------------------------------ notifications
def test_new_proposal_notifies_reviewers_not_citizens(town):
    assert Notification.objects.filter(kind="PROPOSAL_CREATED", recipient=town["auditor"]).count() == 1
    assert Notification.objects.filter(kind="PROPOSAL_CREATED", recipient=town["admin"]).count() == 1
    assert not Notification.objects.filter(recipient=town["foreign_auditor"]).exists()
    assert not Notification.objects.filter(kind="PROPOSAL_CREATED", recipient=town["citizen"]).exists()


def test_status_change_notifies_submitter_once(town):
    p = town["proposal"]
    p.status = "APPROVED"
    p.save()
    p.save()  # re-save without change: no second notification
    assert Notification.objects.filter(kind="PROPOSAL_STATUS", recipient=town["citizen"]).count() == 1


def test_round_open_critical_anomaly_frozen_project_and_pending_tranche(town):
    rnd = town["round"]
    rnd.status = "OPEN"
    rnd.save()
    assert Notification.objects.filter(kind="ROUND_OPENED", recipient=town["citizen"]).exists()
    AnomalyEvent.objects.create(event_id="00000000-0000-0000-0000-000000000001", municipality=town["muni"],
                                project=town["project"], detector_name="d", detector_version="1",
                                anomaly_type="PROGRESS_LAG_CRITICAL", score=Decimal("0.9"), severity="CRITICAL",
                                explanation="paid 80% but 20% done", detected_at=timezone.now())
    assert Notification.objects.get(kind="CRITICAL_ANOMALY", recipient=town["auditor"]).severity == "CRITICAL"
    town["project"].status = "SUSPENDED"
    town["project"].save()
    assert Notification.objects.filter(kind="PROJECT_FROZEN", recipient=town["admin"]).exists()
    town["tranche"].approval_status = "PENDING_APPROVAL"
    town["tranche"].save()
    assert Notification.objects.filter(kind="APPROVAL_REQUIRED", recipient=town["auditor"]).exists()


def test_notification_api_is_private_and_marks_read(town):
    mine = rows(client(town["auditor"]).get("/api/v1/notifications/"))
    assert mine and all(n["is_read"] is False for n in mine)
    other = client(town["foreign_auditor"])
    assert other.post(f"/api/v1/notifications/{mine[0]['id']}/read/").status_code == 404  # not theirs
    c = client(town["auditor"])
    assert c.post(f"/api/v1/notifications/{mine[0]['id']}/read/").data["is_read"] is True
    assert c.get("/api/v1/notifications/unread-count/").data["unread"] == len(mine) - 1
    c.post("/api/v1/notifications/read-all/")
    assert c.get("/api/v1/notifications/unread-count/").data["unread"] == 0
    assert client().get("/api/v1/notifications/").status_code == 401


# ------------------------------------------------------------------ user management
def test_only_national_admin_manages_users(town):
    for who in ("citizen", "auditor", "agent"):
        assert client(town[who]).get("/api/v1/admin/users/").status_code == 403
    listed = rows(client(town["admin"]).get("/api/v1/admin/users/?search=audit"))
    assert {u["username"] for u in listed} == {"auditor", "auditor_sfax"}
    assert all("password" not in u for u in listed)


def test_admin_creates_auditor_with_municipality_and_audit_trail(town):
    c = client(town["admin"])
    bad = c.post("/api/v1/admin/users/", {"username": "aud2", "email": "a2@example.test", "role": "REGIONAL_AUDITOR",
                                          "password": "Strong-pass-2026"}, format="json")
    assert bad.status_code == 400 and "municipality_id" in bad.data
    ok = c.post("/api/v1/admin/users/", {"username": "aud2", "email": "a2@example.test", "role": "REGIONAL_AUDITOR",
                                         "municipality_id": str(town["other"].id), "password": "Strong-pass-2026"},
                format="json")
    assert ok.status_code == 201 and ok.data["governorate"] == "Sfax"
    user = User.objects.get(username="aud2")
    assert user.check_password("Strong-pass-2026")
    event = AuditEvent.objects.get(action="USER_CREATED", target_id=str(user.id))
    assert event.actor == town["admin"] and "password" not in str(event.after_state)


def test_admin_cannot_create_service_accounts_or_admins_without_step_up(town):
    c = client(town["admin"])
    svc = c.post("/api/v1/admin/users/", {"username": "bot", "role": "AGENT_SERVICE", "password": "Strong-pass-2026"},
                 format="json")
    assert svc.status_code == 400 and "role" in svc.data
    admin2 = {"username": "admin2", "email": "ad2@example.test", "role": "NATIONAL_ADMIN", "password": "Strong-pass-2026"}
    assert c.post("/api/v1/admin/users/", admin2, format="json").status_code == 400
    assert c.post("/api/v1/admin/users/", {**admin2, "confirm_admin_password": "wrong"}, format="json").status_code == 400
    assert c.post("/api/v1/admin/users/", {**admin2, "confirm_admin_password": PW}, format="json").status_code == 201
    assert c.patch(f"/api/v1/admin/users/{town['agent'].id}/", {"is_active": False}, format="json").status_code == 400


def test_admin_edits_deactivates_but_not_self(town):
    c = client(town["admin"])
    me = f"/api/v1/admin/users/{town['admin'].id}/"
    assert c.patch(me, {"role": "COOP_MEMBER", "municipality_id": str(town["muni"].id)}, format="json").status_code == 400
    assert c.patch(me, {"is_active": False}, format="json").status_code == 400
    r = c.patch(f"/api/v1/admin/users/{town['citizen'].id}/", {"is_active": False}, format="json")
    assert r.status_code == 200 and r.data["is_active"] is False
    assert AuditEvent.objects.filter(action="USER_UPDATED", target_id=str(town["citizen"].id)).exists()
    act = c.get(f"/api/v1/admin/users/{town['citizen'].id}/activity/")
    assert act.status_code == 200 and act.data[0]["action"] == "USER_UPDATED"
    assert c.delete(f"/api/v1/admin/users/{town['citizen'].id}/").status_code == 405


def test_profile_cannot_change_own_role(town):
    c = client(town["citizen"])
    r = c.patch("/api/auth/me/", {"role": "NATIONAL_ADMIN", "preferred_dialect": "fr-TN"}, format="json")
    assert r.status_code == 200 and r.data["role"] == "COOP_MEMBER" and r.data["preferred_dialect"] == "fr-TN"


# ------------------------------------------------------------------ passwords
def test_change_password_needs_current_password(town):
    c = client(town["citizen"])
    assert c.post("/api/auth/password/change/", {"current_password": "nope", "new_password": "New-pass-2026!"},
                  format="json").status_code == 400
    assert c.post("/api/auth/password/change/", {"current_password": PW, "new_password": "New-pass-2026!"},
                  format="json").status_code == 200
    town["citizen"].refresh_from_db()
    assert town["citizen"].check_password("New-pass-2026!")


def test_password_reset_flow_and_no_enumeration(town, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    c = client()
    unknown = c.post("/api/auth/password/reset/", {"email": "nobody@example.test"}, format="json")
    known = c.post("/api/auth/password/reset/", {"email": "citizen@example.test"}, format="json")
    assert unknown.status_code == known.status_code == 200 and unknown.data == known.data
    assert len(mail.outbox) == 1
    uid, token = re.search(r"reset_uid=([^&\s]+)&reset_token=(\S+)", mail.outbox[0].body).groups()
    bad = c.post("/api/auth/password/reset/confirm/", {"uid": uid, "token": "x-bad", "new_password": "Reset-pass-2026!"},
                 format="json")
    assert bad.status_code == 400
    ok = c.post("/api/auth/password/reset/confirm/", {"uid": uid, "token": token, "new_password": "Reset-pass-2026!"},
                format="json")
    assert ok.status_code == 200
    again = c.post("/api/auth/password/reset/confirm/", {"uid": uid, "token": token, "new_password": "Other-pass-2026!"},
                   format="json")
    assert again.status_code == 400  # one-time token


def test_password_reset_is_throttled(town, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    codes = [client().post("/api/auth/password/reset/", {"email": "x@example.test"}, format="json").status_code
             for _ in range(7)]
    assert 429 in codes


# ------------------------------------------------------------------ stats
def test_stats_are_scoped(town):
    national = client(town["admin"]).get("/api/v1/stats/overview/").data
    assert national["scope"] == "national" and national["kpis"]["municipalities"] == 2
    assert national["kpis"]["governorates"] == 2 and national["kpis"]["budget_tnd"] == 590000.0
    assert national["kpis"]["active_projects"] == 1 and national["kpis"]["citizens"] == 1
    local = client(town["foreign_auditor"]).get("/api/v1/stats/overview/").data
    assert local["kpis"]["municipalities"] == 1 and local["municipalities"][0]["municipality"] == "Sfax"
    assert local["kpis"]["active_projects"] == 0 and local["kpis"]["budget_tnd"] == 90000.0
    assert client().get("/api/v1/stats/overview/").status_code == 401


# ------------------------------------------------------------------ agent
def test_agent_run_is_scoped_and_human_only(town):
    body = {"trigger_type": "TRANCHE_RELEASE_REQUEST", "target_id": str(town["project"].id)}
    assert client(town["citizen"]).post("/api/v1/agent/run/", body, format="json").status_code == 403
    assert client(town["agent"]).post("/api/v1/agent/run/", body, format="json").status_code == 403
    assert client(town["foreign_auditor"]).post("/api/v1/agent/run/", body, format="json").status_code == 403
    fake = mock.Mock(run_agent=mock.Mock(return_value={"thread_id": "agent-1", "status": "WAITING_HUMAN"}))
    with mock.patch("apps.api.agent_views._service", return_value=fake):
        r = client(town["auditor"]).post("/api/v1/agent/run/", body, format="json")
    assert r.status_code == 201 and r.data["thread_id"] == "agent-1"
    fake.run_agent.assert_called_once_with("TRANCHE_RELEASE_REQUEST", str(town["project"].id), "TN-TUN-01")


def test_agent_unavailable_is_reported_honestly(town):
    import builtins
    real_import = builtins.__import__

    def no_agent(name, *a, **k):
        if name == "agent" or name.startswith("agent."):
            raise ImportError("No module named 'langgraph'", name="langgraph")
        return real_import(name, *a, **k)

    with mock.patch("builtins.__import__", side_effect=no_agent):
        r = client(town["citizen"]).post("/api/v1/agent/ask/", {"text": "chnowa sar fil triq?"}, format="json")
    assert r.status_code == 503 and "langgraph" in str(r.data)


def test_agent_decide_checks_state_and_scope(town):
    run = AgentExecution.objects.create(thread_id="agent-x", municipality=town["muni"], trigger_type="TRANCHE_RELEASE_REQUEST",
                                        target_type="WORK_PROJECT", target_id=town["project"].id, status="COMPLETED")
    body = {"thread_id": "agent-x", "decision": "APPROVED", "reason": "Evidence is fine"}
    assert client(town["foreign_auditor"]).post("/api/v1/agent/decide/", body, format="json").status_code == 403
    r = client(town["auditor"]).post("/api/v1/agent/decide/", body, format="json")
    assert r.status_code == 400 and "no longer waiting" in str(r.data)
    run.status = "WAITING_HUMAN"
    run.save()
    fake = mock.Mock(decide=mock.Mock(return_value={"status": "COMPLETED"}))
    with mock.patch("apps.api.agent_views._service", return_value=fake):
        assert client(town["auditor"]).post("/api/v1/agent/decide/", body, format="json").status_code == 200
    assert fake.decide.call_args.args[1] == town["auditor"]


# ------------------------------------------------------------------ login, sign-up, rounds, attachments
def test_login_accepts_username_or_unique_email(town):
    c = APIClient()
    assert c.post("/api/auth/login/", {"username": "citizen", "password": PW}, format="json").status_code == 200
    assert c.post("/api/auth/login/", {"username": "citizen@example.test", "password": PW},
                  format="json").status_code == 200
    assert c.post("/api/auth/login/", {"username": "citizen@example.test", "password": "wrong-password"},
                  format="json").status_code == 401


def test_register_refuses_an_email_already_in_use(town):
    r = APIClient().post("/api/auth/register/", {
        "username": "newcomer", "email": "CITIZEN@example.test", "password": "a-Strong-pass-2026",
        "municipality_id": str(town["muni"].id), "accept_terms": True}, format="json")
    assert r.status_code == 400 and "email" in r.data


def test_round_summary_hides_identities_and_staff_fields(town):
    from apps.budgeting.models import Contribution
    for i, amount in enumerate(("9.000", "16.000")):
        voter = _user(f"voter{i}", UserRole.COOP_MEMBER, town["muni"])
        Contribution.objects.create(funding_round=town["round"], proposal=town["proposal"], participant=voter,
                                    idempotency_key=f"sum-{i}", amount_tnd=Decimal(amount),
                                    eligibility_status="ELIGIBLE")
    url = f"/api/v1/funding-rounds/{town['round'].id}/summary/"
    r = client(town["citizen"]).get(url)
    assert r.status_code == 200
    row = r.data["proposals"][0]
    assert row["contributors"] == 2 and Decimal(row["contributions_tnd"]) == Decimal("25.000")
    assert "risk_flags" not in r.data and "participant" not in str(r.data)
    staff = client(town["auditor"]).get(url)
    assert staff.status_code == 200 and "risk_flags" in staff.data
    assert client(town["foreign_auditor"]).get(url).status_code == 404


def test_proposal_attachment_owner_only_and_capped(town, settings, tmp_path):
    from django.core.files.uploadedfile import SimpleUploadedFile
    settings.MEDIA_ROOT = tmp_path
    url = f"/api/v1/proposals/{town['proposal'].id}/attachment/"

    def upload(user):
        f = SimpleUploadedFile("photo.png", b"\x89PNG\r\n\x1a\nfake", content_type="image/png")
        return client(user).post(url, {"file": f}, format="multipart")

    other = _user("neighbour", UserRole.COOP_MEMBER, town["muni"])
    assert upload(other).status_code in (403, 404)
    for _ in range(3):
        r = upload(town["citizen"])
        assert r.status_code == 201 and len(r.data["evidence_hash"]) == 64
    assert upload(town["citizen"]).status_code == 400
    town["proposal"].refresh_from_db()
    assert len(town["proposal"].evidence_refs) == 3


def test_agent_status_never_leaks_keys(town, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_value")
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    r = client(town["citizen"]).get("/api/v1/agent/status/")
    assert r.status_code == 200 and r.data["llm_provider"] == "groq"
    assert "gsk_secret_value" not in str(r.data)
    assert APIClient().get("/api/v1/agent/status/").status_code == 401


def test_agent_status_treats_placeholder_key_as_offline(town, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "replace-with-your-groq-api-key")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    r = client(town["citizen"]).get("/api/v1/agent/status/")
    assert r.status_code == 200 and r.data["llm_provider"] == "offline" and r.data["offline_mode"] is True


# ------------------------------------------------------------------ data commands
def test_load_municipalities_adds_all_350_once_and_skips_existing(town):
    from django.core.management import call_command
    Municipality.objects.create(code="TN-DEMO-SBT", name="Sbeitla (demo)", governorate="Kasserine")
    before = Municipality.objects.count()  # Tunis, Sfax and the demo Sbeitla already exist
    call_command("load_municipalities", "--apply")
    assert Municipality.objects.count() == before + 350 - 3
    assert not Municipality.objects.filter(name="Sbeïtla").exists()
    assert Municipality.objects.filter(governorate="Kébili", name="Douz").exists()
    assert Municipality.objects.values("governorate").distinct().count() == 24
    call_command("load_municipalities", "--apply")
    assert Municipality.objects.count() == before + 347
    r = APIClient().get("/api/auth/municipalities/")
    assert r.status_code == 200 and len(r.data) == before + 347


def test_repair_text_encoding_fixes_double_encoded_text_only(town):
    from django.core.management import call_command
    broken = "Réseau d'eau cité".encode("utf-8").decode("cp1252")
    town["proposal"].title, town["proposal"].description = broken, "Déjà correct"
    town["proposal"].save()
    call_command("repair_text_encoding")  # dry run changes nothing
    town["proposal"].refresh_from_db()
    assert town["proposal"].title == broken
    call_command("repair_text_encoding", "--apply")
    town["proposal"].refresh_from_db()
    assert town["proposal"].title == "Réseau d'eau cité" and town["proposal"].description == "Déjà correct"
