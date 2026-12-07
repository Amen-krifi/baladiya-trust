import socket

import grpc
import pytest

from grpc_service import client
from grpc_service.backends import InMemoryInspectionSink, InMemoryProjectDirectory
from grpc_service.generated import telemetry_pb2 as pb
from grpc_service.processor import InspectionProcessor
from grpc_service.server import create_server


@pytest.fixture
def target():
    """A real gRPC server on a free local port, stopped after each test."""
    processor = InspectionProcessor(InMemoryProjectDirectory(), InMemoryInspectionSink())
    server, port = create_server(processor, host="127.0.0.1", port=0)
    server.start()
    yield f"127.0.0.1:{port}"
    server.stop(grace=None)


def test_single_valid_inspection_round_trip(target):
    r = client.send_one(target, client.build_sample_inspection())
    assert r.accepted and r.created
    assert r.geo_status == pb.GEO_VERIFIED
    assert r.inspection_id


def test_invalid_progress_is_rejected_with_an_answer_not_a_crash(target):
    r = client.send_one(target, client.build_sample_inspection(progress_percentage=150))
    assert not r.accepted and r.error_code == "INVALID_PROGRESS"


def test_outside_radius_is_flagged_for_review(target):
    msg = client.build_sample_inspection(latitude=35.2330 + 0.01)
    r = client.send_one(target, msg)
    assert r.accepted and r.geo_status == pb.GEO_OUTSIDE_RADIUS
    assert "human review" in r.message


def test_repeated_submission_is_idempotent(target):
    msg = client.build_sample_inspection()
    first = client.send_one(target, msg)
    second = client.send_one(target, msg)
    assert first.created and not second.created
    assert first.inspection_id == second.inspection_id


def test_stream_reports_each_failure_individually(target):
    good = client.build_sample_inspection()
    bad = client.build_sample_inspection(progress_percentage=-5)
    outside = client.build_sample_inspection(latitude=35.2330 + 0.01)
    summary = client.send_stream(target, [good, bad, outside])
    assert (summary.received_count, summary.accepted_count, summary.rejected_count) == (3, 2, 1)
    assert [r.accepted for r in summary.results] == [True, False, True]
    assert summary.results[1].error_code == "INVALID_PROGRESS"
    assert summary.results[2].geo_status == pb.GEO_OUTSIDE_RADIUS


def test_empty_stream(target):
    summary = client.send_stream(target, [])
    assert summary.received_count == 0


def test_oversized_message_is_refused(target):
    msg = client.build_sample_inspection(evidence_ref="x" * 200_000)
    with pytest.raises(grpc.RpcError) as err:
        client.send_one(target, msg)
    assert err.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED


def test_unreachable_server_gives_a_useful_error():
    with socket.socket() as s:  # find a port nobody listens on
        s.bind(("127.0.0.1", 0))
        dead_target = f"127.0.0.1:{s.getsockname()[1]}"
    with pytest.raises(client.ServerUnreachable) as err:
        client.send_one(dead_target, client.build_sample_inspection(), connect_timeout=1.0)
    text = str(err.value)
    assert "Cannot reach" in text and "python -m grpc_service.server" in text
