"""Backend -> n8n forwarding (Person D), against a small fake n8n over real HTTP.

Run inside Docker with DJANGO_ENV=test.
"""

from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import uuid

from django.contrib.auth import get_user_model
from django.utils import timezone as dj_timezone
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import UserRole
from apps.budgeting.models import BudgetEnvelope, Proposal, ProposalStatus
from apps.governance.models import Municipality
from apps.integrations.contracts import DomainEventDTO
from apps.realtime import n8n
from apps.works.models import Milestone, WorkProject

User = get_user_model()


class FakeN8n:
    def __init__(self, status=200, delay=0.0):
        self.received = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.received.append((self.path, dict(self.headers), body))
                time.sleep(delay)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/webhook/baladiya-events"

    def close(self):
        self.server.shutdown()


@pytest.fixture
def fake_n8n(monkeypatch):
    server = FakeN8n()
    monkeypatch.setenv("N8N_WEBHOOK_URL", server.url)
    monkeypatch.setenv("N8N_WEBHOOK_SECRET", "s3cret")
    yield server
    server.close()


@pytest.fixture
def world(transactional_db):
    muni = Municipality.objects.create(code="TN-N8-01", name="Sbeitla", governorate="Kasserine")
    auditor = User.objects.create_user(username="n8_aud", password="pw", role=UserRole.REGIONAL_AUDITOR,
                                       municipality=muni)
    envelope = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026,
                                             total_amount_tnd=Decimal("50000.000"))
    proposal = Proposal.objects.create(municipality=muni, submitter=auditor, title="Market road",
                                       description="Resurface", status=ProposalStatus.APPROVED)
    project = WorkProject.objects.create(
        municipality=muni, proposal=proposal, budget_envelope=envelope, title="Market road repair",
        scope_summary="Scope", contractor_name="Demo BTP", contract_value_tnd=Decimal("10000.000"),
        worksite_latitude=Decimal("35.233000"), worksite_longitude=Decimal("9.125000"),
        worksite_radius_meters=500)
    milestone = Milestone.objects.create(project=project, sequence_number=1, title="Phase 1")
    return dict(muni=muni, auditor=auditor, project=project, milestone=milestone)


def wait_for(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


def event(event_type="ANOMALY_RECORDED", municipality_id=None, payload=None):
    return DomainEventDTO(event_type=event_type, municipality_id=municipality_id or uuid.uuid4(),
                          entity_type="X", entity_id=uuid.uuid4(), payload=payload or {},
                          emitted_at=dj_timezone.now())


def test_off_when_no_webhook_url(db, monkeypatch):
    monkeypatch.delenv("N8N_WEBHOOK_URL", raising=False)
    assert n8n.webhook_settings() is None
    assert n8n.notify(event()) is None


def test_only_relevant_event_types_are_forwarded(db, fake_n8n):
    assert n8n.notify(event("AGENT_STEP_RECORDED")) is None
    assert n8n.notify(event("ANOMALY_RECORDED")).result(5) == 200


def test_body_has_secret_header_and_display_names(world, fake_n8n):
    future = n8n.notify(event("ANOMALY_RECORDED", world["muni"].id,
                              {"severity": "HIGH", "project_id": str(world["project"].id)}))
    assert future.result(5) == 200
    path, headers, body = fake_n8n.received[0]
    assert path == "/webhook/baladiya-events"
    assert headers["X-Baladiya-Secret"] == "s3cret"
    assert body["event_type"] == "ANOMALY_RECORDED"
    assert body["context"] == {"municipality": "Sbeitla", "project": "Market road repair"}


def test_new_inspection_reaches_n8n_without_coordinates(world, fake_n8n):
    client = APIClient()
    client.force_authenticate(world["auditor"])
    response = client.post("/api/v1/inspections/", {
        "event_id": str(uuid.uuid4()), "project_id": str(world["project"].id),
        "milestone_id": str(world["milestone"].id), "captured_at": datetime.now(timezone.utc).isoformat(),
        "latitude": "35.260000", "longitude": "9.125000", "gps_accuracy_m": 5.0, "progress_percentage": 30,
        "evidence_ref": "s3://demo/p.jpg", "evidence_hash": "c" * 64,
    }, format="json")
    assert response.status_code == 201
    assert wait_for(lambda: len(fake_n8n.received) == 1)
    _, _, body = fake_n8n.received[0]
    assert body["event_type"] == "INSPECTION_RECORDED"
    assert body["payload"]["within_worksite_radius"] is False
    assert body["context"]["project"] == "Market road repair"
    text = json.dumps(body)
    assert "latitude" not in text and "longitude" not in text and "35.26" not in text


def test_unreachable_n8n_never_raises(db, monkeypatch):
    monkeypatch.setenv("N8N_WEBHOOK_URL", "http://127.0.0.1:9/webhook/x")
    assert n8n.notify(event()).result(10) is None


def test_slow_n8n_does_not_block_the_caller(db, monkeypatch):
    slow = FakeN8n(delay=1.5)
    monkeypatch.setenv("N8N_WEBHOOK_URL", slow.url)
    try:
        start = time.monotonic()
        future = n8n.notify(event())
        assert time.monotonic() - start < 0.5  # queued, not waited for
        assert future.result(5) == 200
    finally:
        slow.close()


def test_n8n_refusal_is_reported_not_raised(db, monkeypatch):
    refusing = FakeN8n(status=401)
    monkeypatch.setenv("N8N_WEBHOOK_URL", refusing.url)
    try:
        assert n8n.notify(event()).result(5) == 401
    finally:
        refusing.close()
