import time
import uuid

import pytest

from grpc_service.backends import (
    SAMPLE_MILESTONE_ID,
    SAMPLE_MUNICIPALITY_ID,
    SAMPLE_PROJECT_ID,
    SAMPLE_SITE_LAT,
    SAMPLE_SITE_LON,
    SAMPLE_UNCONFIGURED_PROJECT_ID,
    InMemoryInspectionSink,
    InMemoryProjectDirectory,
)
from grpc_service.generated import telemetry_pb2 as pb
from grpc_service.processor import InspectionProcessor

NOW = 1_800_000_000  # fixed clock so tests never depend on the real time


@pytest.fixture
def parts():
    directory = InMemoryProjectDirectory()
    sink = InMemoryInspectionSink()
    return InspectionProcessor(directory, sink, clock=lambda: NOW), directory, sink


def make_msg(**overrides):
    """A valid inspection, ~72 m from the worksite; override what you want to break."""
    fields = dict(
        event_id=str(uuid.uuid4()),
        municipality_id=SAMPLE_MUNICIPALITY_ID,
        project_id=SAMPLE_PROJECT_ID,
        milestone_id=SAMPLE_MILESTONE_ID,
        inspector_service_id="inspector-sami",
        captured_at_unix=NOW - 60,
        latitude=SAMPLE_SITE_LAT + 0.0005,
        longitude=SAMPLE_SITE_LON + 0.0005,
        gps_accuracy_m=8.0,
        progress_percentage=40,
        evidence_ref="evidence/photo-001.jpg",
        evidence_hash="a1b2c3d4e5f6a7b8",
    )
    fields.update(overrides)
    return pb.InspectionTelemetry(**fields)


def test_valid_inspection_is_accepted(parts):
    proc, _, _ = parts
    r = proc.process(make_msg())
    assert r.accepted and r.created
    assert r.geo_status == pb.GEO_VERIFIED
    assert r.within_worksite_radius
    assert r.inspection_id and r.error_code == ""
    assert r.distance_to_site_m == pytest.approx(72, abs=2)


def test_missing_accuracy_is_accepted(parts):
    proc, _, _ = parts
    msg = make_msg()
    msg.ClearField("gps_accuracy_m")
    assert proc.process(msg).accepted


def test_outside_radius_is_accepted_but_flagged(parts):
    proc, _, _ = parts
    r = proc.process(make_msg(latitude=SAMPLE_SITE_LAT + 0.01))
    assert r.accepted
    assert r.geo_status == pb.GEO_OUTSIDE_RADIUS
    assert not r.within_worksite_radius
    assert "human review" in r.message
    assert "fraud" not in r.message.lower()


def test_poor_gps_accuracy_is_uncertain(parts):
    proc, _, _ = parts
    r = proc.process(make_msg(gps_accuracy_m=250.0))
    assert r.accepted and r.geo_status == pb.GEO_UNCERTAIN


def test_invalid_coordinates_are_rejected(parts):
    proc, _, sink = parts
    r = proc.process(make_msg(latitude=400.0))
    assert not r.accepted
    assert r.error_code == "INVALID_COORDINATES"
    assert r.geo_status == pb.GEO_INVALID
    assert sink.stored == {}  # nothing reached the backend


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"event_id": "not-a-uuid"}, "INVALID_EVENT_ID"),
        ({"event_id": ""}, "INVALID_EVENT_ID"),
        ({"municipality_id": "x"}, "INVALID_MUNICIPALITY_ID"),
        ({"project_id": ""}, "INVALID_PROJECT_ID"),
        ({"milestone_id": "123"}, "INVALID_MILESTONE_ID"),
        ({"progress_percentage": -1}, "INVALID_PROGRESS"),
        ({"progress_percentage": 101}, "INVALID_PROGRESS"),
        ({"captured_at_unix": 0}, "INVALID_TIMESTAMP"),
        ({"captured_at_unix": NOW + 3600}, "INVALID_TIMESTAMP"),
        ({"evidence_ref": "   "}, "INVALID_EVIDENCE_REF"),
        ({"evidence_hash": "abc"}, "INVALID_EVIDENCE_HASH"),
        ({"inspector_service_id": "x" * 200}, "INVALID_INSPECTOR_ID"),
    ],
)
def test_invalid_fields_are_rejected(parts, overrides, code):
    proc, _, sink = parts
    r = proc.process(make_msg(**overrides))
    assert not r.accepted and r.error_code == code
    assert sink.stored == {}


def test_unknown_project(parts):
    proc, _, _ = parts
    r = proc.process(make_msg(project_id=str(uuid.uuid4())))
    assert not r.accepted and r.error_code == "UNKNOWN_PROJECT"


def test_municipality_mismatch(parts):
    proc, _, _ = parts
    r = proc.process(make_msg(municipality_id=str(uuid.uuid4())))
    assert not r.accepted and r.error_code == "MUNICIPALITY_MISMATCH"


def test_unknown_milestone(parts):
    proc, _, _ = parts
    r = proc.process(make_msg(milestone_id=str(uuid.uuid4())))
    assert not r.accepted and r.error_code == "UNKNOWN_MILESTONE"


def test_unconfigured_project_is_reported_clearly(parts):
    proc, _, _ = parts
    r = proc.process(make_msg(project_id=SAMPLE_UNCONFIGURED_PROJECT_ID))
    assert not r.accepted and r.error_code == "PROJECT_NOT_CONFIGURED"


def test_duplicate_event_is_idempotent(parts):
    proc, _, sink = parts
    msg = make_msg()
    first = proc.process(msg)
    second = proc.process(msg)
    assert first.created and not second.created
    assert second.accepted
    assert first.inspection_id == second.inspection_id
    assert len(sink.stored) == 1


def test_backend_down_is_a_clear_error(parts):
    proc, _, sink = parts
    sink.available = False
    r = proc.process(make_msg())
    assert not r.accepted and r.error_code == "BACKEND_UNAVAILABLE"


def test_project_lookup_down_is_a_clear_error(parts):
    proc, directory, _ = parts
    directory.available = False
    r = proc.process(make_msg())
    assert not r.accepted and r.error_code == "BACKEND_UNAVAILABLE"


def test_unexpected_crash_becomes_internal_error(parts):
    proc, _, sink = parts

    def boom(msg):
        raise RuntimeError("boom")

    sink.submit = boom
    r = proc.process(make_msg())
    assert not r.accepted and r.error_code == "INTERNAL_ERROR"
