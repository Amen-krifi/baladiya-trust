"""Live updates (Person D): domain events and new inspections reach the right WebSockets.

Runs against the real ASGI app with Channels' test communicator. Uses
``transactional_db`` because events are sent only after a real commit.
Run inside Docker with DJANGO_ENV=test (in-memory channel layer).
"""

from datetime import datetime, timezone
from decimal import Decimal
import uuid

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.utils import timezone as dj_timezone
import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import UserRole
from apps.budgeting.models import BudgetEnvelope, Proposal, ProposalStatus
from apps.governance.models import Municipality
from apps.integrations.contracts import DomainEventDTO
from apps.integrations.services import publish_domain_event
from apps.realtime import bridge
from apps.realtime.auth import bearer_token
from apps.works.models import Milestone, WorkProject
from config.asgi import application

User = get_user_model()


@pytest.fixture
def world(transactional_db):
    muni = Municipality.objects.create(code="TN-RT-01", name="Sbeitla", governorate="Kasserine")
    other = Municipality.objects.create(code="TN-RT-02", name="Thala", governorate="Kasserine")
    citizen = User.objects.create_user(username="rt_cit", password="pw", role=UserRole.COOP_MEMBER,
                                       municipality=muni)
    auditor = User.objects.create_user(username="rt_aud", password="pw", role=UserRole.REGIONAL_AUDITOR,
                                       municipality=muni)
    admin = User.objects.create_user(username="rt_admin", password="pw", role=UserRole.NATIONAL_ADMIN)
    envelope = BudgetEnvelope.objects.create(municipality=muni, fiscal_year=2026,
                                             total_amount_tnd=Decimal("50000.000"))
    proposal = Proposal.objects.create(municipality=muni, submitter=citizen, title="Market road",
                                       description="Resurface", status=ProposalStatus.APPROVED)
    project = WorkProject.objects.create(
        municipality=muni, proposal=proposal, budget_envelope=envelope, title="Market road repair",
        scope_summary="Scope", contractor_name="Demo BTP", contract_value_tnd=Decimal("10000.000"),
        worksite_latitude=Decimal("35.233000"), worksite_longitude=Decimal("9.125000"),
        worksite_radius_meters=500)
    milestone = Milestone.objects.create(project=project, sequence_number=1, title="Phase 1")
    return dict(muni=muni, other=other, citizen=citizen, auditor=auditor, admin=admin,
                project=project, milestone=milestone)


def ws(municipality, user=None, token=None):
    headers = []
    if user is not None:
        token = str(AccessToken.for_user(user))
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    return WebsocketCommunicator(application, f"/ws/municipalities/{municipality.id}/events/",
                                 headers=headers)


def run(coro_fn):
    """Run an async test body (no pytest-asyncio in the image)."""
    return async_to_sync(coro_fn)()


def post_inspection(user, project, milestone, lat, lon):
    client = APIClient()
    client.force_authenticate(user)
    return client.post("/api/v1/inspections/", {
        "event_id": str(uuid.uuid4()), "project_id": str(project.id), "milestone_id": str(milestone.id),
        "captured_at": datetime.now(timezone.utc).isoformat(), "latitude": lat, "longitude": lon,
        "gps_accuracy_m": 6.0, "progress_percentage": 40,
        "evidence_ref": "s3://demo/photo.jpg", "evidence_hash": "a" * 64, "source": "GRPC_STREAM",
    }, format="json")


# ---- handshake auth -----------------------------------------------------------------
def test_bearer_token_parsing():
    assert bearer_token({"headers": [(b"authorization", b"Bearer abc.def")]}) == "abc.def"
    assert bearer_token({"headers": [(b"Authorization", b"bearer xyz")]}) == "xyz"
    assert bearer_token({"headers": [(b"authorization", b"Basic xyz")]}) is None
    assert bearer_token({"headers": []}) is None


def test_jwt_user_connects_to_own_municipality_only(world):
    async def body():
        own = ws(world["muni"], world["auditor"])
        assert (await own.connect())[0] is True
        await own.disconnect()

        foreign = ws(world["other"], world["auditor"])
        assert await foreign.connect() == (False, 4403)

    run(body)


def test_admin_connects_anywhere(world):
    async def body():
        c = ws(world["other"], world["admin"])
        assert (await c.connect())[0] is True
        await c.disconnect()

    run(body)


def test_missing_or_bad_token_is_refused(world):
    async def body():
        assert await ws(world["muni"]).connect() == (False, 4403)
        assert await ws(world["muni"], token="not-a-jwt").connect() == (False, 4403)

    run(body)


# ---- events reach the screen -----------------------------------------------------------
def test_new_inspection_over_rest_is_pushed_without_coordinates(world):
    async def body():
        c = ws(world["muni"], world["citizen"])
        assert (await c.connect())[0]
        response = await database_sync_to_async(post_inspection)(
            world["auditor"], world["project"], world["milestone"], "35.260000", "9.125000")
        assert response.status_code == 201
        event = await c.receive_json_from(timeout=3)
        assert event["event_type"] == "INSPECTION_RECORDED"
        assert event["entity_id"] == response.json()["id"]
        assert event["municipality_id"] == str(world["muni"].id)
        assert event["payload"]["within_worksite_radius"] is False
        assert event["payload"]["review_status"] == "FLAGGED"
        assert event["payload"]["source"] == "GRPC_STREAM"
        text = str(event)
        assert "35.26" not in text and "latitude" not in text and "longitude" not in text
        assert await c.receive_nothing(timeout=0.3)  # sent once, not twice
        await c.disconnect()

    run(body)


def test_replayed_inspection_is_not_pushed_again(world):
    async def body():
        c = ws(world["muni"], world["auditor"])
        assert (await c.connect())[0]
        client = APIClient()
        client.force_authenticate(world["auditor"])
        packet = {
            "event_id": str(uuid.uuid4()), "project_id": str(world["project"].id),
            "milestone_id": str(world["milestone"].id), "captured_at": dj_timezone.now().isoformat(),
            "latitude": "35.233100", "longitude": "9.125100", "progress_percentage": 10,
            "evidence_ref": "s3://demo/p.jpg", "evidence_hash": "b" * 64,
        }
        first = await database_sync_to_async(client.post)("/api/v1/inspections/", packet, format="json")
        again = await database_sync_to_async(client.post)("/api/v1/inspections/", packet, format="json")
        assert (first.status_code, again.status_code) == (201, 200)
        await c.receive_json_from(timeout=3)
        assert await c.receive_nothing(timeout=0.3)
        await c.disconnect()

    run(body)


def test_published_domain_event_is_forwarded(world):
    async def body():
        c = ws(world["muni"], world["citizen"])
        assert (await c.connect())[0]
        await database_sync_to_async(publish_domain_event)(DomainEventDTO(
            event_type="PROPOSAL_CREATED", municipality_id=world["muni"].id, entity_type="PROPOSAL",
            entity_id=uuid.uuid4(), payload={"category": "ROADS"}, emitted_at=dj_timezone.now()))
        event = await c.receive_json_from(timeout=3)
        assert event["event_type"] == "PROPOSAL_CREATED"
        await c.disconnect()

    run(body)


def test_anomaly_events_reach_auditors_but_not_citizens(world):
    async def body():
        auditor = ws(world["muni"], world["auditor"])
        citizen = ws(world["muni"], world["citizen"])
        assert (await auditor.connect())[0] and (await citizen.connect())[0]
        await database_sync_to_async(bridge.send_to_group)(DomainEventDTO(
            event_type="ANOMALY_RECORDED", municipality_id=world["muni"].id, entity_type="ANOMALY",
            entity_id=uuid.uuid4(), payload={"severity": "HIGH"}, emitted_at=dj_timezone.now()))
        assert (await auditor.receive_json_from(timeout=3))["event_type"] == "ANOMALY_RECORDED"
        assert await citizen.receive_nothing(timeout=0.3)
        await auditor.disconnect()
        await citizen.disconnect()

    run(body)


def test_events_stay_inside_their_municipality(world):
    async def body():
        c = ws(world["other"], world["admin"])
        assert (await c.connect())[0]
        await database_sync_to_async(post_inspection)(
            world["auditor"], world["project"], world["milestone"], "35.233100", "9.125100")
        assert await c.receive_nothing(timeout=0.4)
        await c.disconnect()

    run(body)


# ---- safety -------------------------------------------------------------------------------
def test_service_layer_inspection_event_is_not_forwarded_twice(db, django_capture_on_commit_callbacks):
    event = DomainEventDTO(event_type="INSPECTION_RECORDED", municipality_id=uuid.uuid4(),
                           entity_type="INSPECTION", entity_id=uuid.uuid4(), emitted_at=dj_timezone.now())
    with django_capture_on_commit_callbacks() as callbacks:
        bridge.forward_domain_event(event)
    assert callbacks == []


def test_channel_layer_failure_never_breaks_the_write(monkeypatch):
    class BrokenLayer:
        async def group_send(self, group, message):
            raise ConnectionError("redis down")

    monkeypatch.setattr(bridge, "get_channel_layer", lambda: BrokenLayer())
    event = DomainEventDTO(event_type="PROPOSAL_CREATED", municipality_id=uuid.uuid4(),
                           entity_type="PROPOSAL", entity_id=uuid.uuid4(), emitted_at=dj_timezone.now())
    assert bridge.send_to_group(event) is False


def test_events_without_municipality_are_dropped():
    event = DomainEventDTO(event_type="SYSTEM", entity_type="X", entity_id=uuid.uuid4(),
                           emitted_at=dj_timezone.now())
    assert bridge.send_to_group(event) is False
