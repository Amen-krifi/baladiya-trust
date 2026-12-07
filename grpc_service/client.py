"""Small command-line client: sends sample inspections to the telemetry server.

Run from the repository root (server must be running):
  python -m grpc_service.client                one valid inspection
  python -m grpc_service.client --outside      one inspection ~1.1 km from the site
  python -m grpc_service.client --stream 5     five inspections in one stream
Environment variables (optional): GRPC_SERVER_HOST (127.0.0.1), GRPC_SERVER_PORT (50051)
"""

import argparse
import contextlib
import os
import sys
import time
import uuid

import grpc

from grpc_service.backends import (
    SAMPLE_MILESTONE_ID,
    SAMPLE_MUNICIPALITY_ID,
    SAMPLE_PROJECT_ID,
    SAMPLE_SITE_LAT,
    SAMPLE_SITE_LON,
)
from grpc_service.generated import telemetry_pb2 as pb
from grpc_service.generated import telemetry_pb2_grpc as pb_grpc


def default_target():
    host = os.environ.get("GRPC_SERVER_HOST", "127.0.0.1")
    port = os.environ.get("GRPC_SERVER_PORT", "50051")
    return f"{host}:{port}"


def build_sample_inspection(**overrides):
    """A valid inspection about 72 m from the sample worksite."""
    fields = dict(
        event_id=str(uuid.uuid4()),
        municipality_id=SAMPLE_MUNICIPALITY_ID,
        project_id=SAMPLE_PROJECT_ID,
        milestone_id=SAMPLE_MILESTONE_ID,
        inspector_service_id="inspector-sami",
        captured_at_unix=int(time.time()) - 30,
        latitude=SAMPLE_SITE_LAT + 0.0005,
        longitude=SAMPLE_SITE_LON + 0.0005,
        gps_accuracy_m=8.0,
        progress_percentage=40,
        evidence_ref="evidence/photo-001.jpg",
        evidence_hash="a1b2c3d4e5f6a7b8",
    )
    fields.update(overrides)
    return pb.InspectionTelemetry(**fields)


class ServerUnreachable(Exception):
    """The server did not accept a connection in time."""


@contextlib.contextmanager
def _open_channel(target, connect_timeout):
    """Open a channel, but first make sure a server really answers.

    Without this check, an unreachable server shows up as a vague timeout
    on some systems (for example Windows) instead of a clear 'unavailable'.
    """
    channel = grpc.insecure_channel(target)
    try:
        try:
            grpc.channel_ready_future(channel).result(timeout=connect_timeout)
        except grpc.FutureTimeoutError:
            raise ServerUnreachable(
                f"Cannot reach the telemetry server at {target}. "
                "Is it running? Start it with: python -m grpc_service.server"
            ) from None
        yield channel
    finally:
        channel.close()


def send_one(target, msg, timeout=5.0, connect_timeout=3.0):
    with _open_channel(target, connect_timeout) as channel:
        stub = pb_grpc.TelemetryServiceStub(channel)
        return stub.SendInspection(msg, timeout=timeout)


def send_stream(target, messages, timeout=10.0, connect_timeout=3.0):
    with _open_channel(target, connect_timeout) as channel:
        stub = pb_grpc.TelemetryServiceStub(channel)
        return stub.StreamInspections(iter(messages), timeout=timeout)


def friendly_error(exc, target):
    """Turn a gRPC error into a message a human can act on."""
    code = exc.code()
    if code == grpc.StatusCode.UNAVAILABLE:
        return (
            f"Cannot reach the telemetry server at {target}. "
            "Is it running? Start it with: python -m grpc_service.server"
        )
    if code == grpc.StatusCode.DEADLINE_EXCEEDED:
        return f"The server at {target} did not answer in time."
    if code == grpc.StatusCode.RESOURCE_EXHAUSTED:
        return "The message was too large for the server."
    return f"gRPC error {code.name}: {exc.details()}"


def print_response(r):
    status = "ACCEPTED" if r.accepted else "REJECTED"
    print(f"{status}  event={r.event_id}")
    print(f"  geo_status : {pb.GeoStatus.Name(r.geo_status)}")
    if r.accepted:
        print(f"  distance   : {r.distance_to_site_m:.1f} m")
        print(f"  inspection : {r.inspection_id}  (created={r.created})")
        print(f"  review     : {r.review_status}")
    else:
        print(f"  error_code : {r.error_code}")
    print(f"  message    : {r.message}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Send sample inspections.")
    parser.add_argument("--outside", action="store_true", help="place the point ~1.1 km away")
    parser.add_argument("--stream", type=int, metavar="N", help="send N inspections in one stream")
    args = parser.parse_args(argv)

    target = default_target()
    overrides = {"latitude": SAMPLE_SITE_LAT + 0.01} if args.outside else {}
    try:
        if args.stream:
            summary = send_stream(
                target, [build_sample_inspection(**overrides) for _ in range(args.stream)]
            )
            print(
                f"received={summary.received_count} accepted={summary.accepted_count} "
                f"rejected={summary.rejected_count}"
            )
            for r in summary.results:
                print_response(r)
        else:
            print_response(send_one(target, build_sample_inspection(**overrides)))
    except ServerUnreachable as exc:
        print(exc, file=sys.stderr)
        return 1
    except grpc.RpcError as exc:
        print(friendly_error(exc, target), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
