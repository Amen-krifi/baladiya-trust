"""Telemetry gRPC server: receives inspections and hands them to the processor.

Run from the repository root:   python -m grpc_service.server
Environment variables (all optional):
  GRPC_BIND_HOST   address to listen on   (default 127.0.0.1; use 0.0.0.0 in Docker)
  GRPC_SERVER_PORT port to listen on      (default 50051)
  TELEMETRY_BACKEND      memory (default, stand-ins) or http (Person A's real API)
  BACKEND_API_URL        backend address for http mode (default http://localhost:8000)
  GRPC_BACKEND_USERNAME  service account (default grpc-telemetry)
  GRPC_BACKEND_PASSWORD  its password (required for http mode; never hard-code it)
"""

import logging
import os
from concurrent import futures

import grpc

from grpc_service.backends import (
    BackendUnavailable,
    InMemoryInspectionSink,
    InMemoryProjectDirectory,
)
from grpc_service.generated import telemetry_pb2 as pb
from grpc_service.generated import telemetry_pb2_grpc as pb_grpc
from grpc_service.http_backend import (
    BackendAuthError,
    BackendClient,
    HttpInspectionSink,
    HttpProjectDirectory,
)
from grpc_service.processor import InspectionProcessor

log = logging.getLogger("baladiya.telemetry")

MAX_MESSAGE_BYTES = 64 * 1024  # anything bigger is refused by gRPC itself


def _log_result(response):
    # Log IDs and statuses only: never exact coordinates or evidence links.
    log.info(
        "event=%s accepted=%s geo=%s code=%s",
        response.event_id,
        response.accepted,
        pb.GeoStatus.Name(response.geo_status),
        response.error_code or "-",
    )


class TelemetryServicer(pb_grpc.TelemetryServiceServicer):
    def __init__(self, processor):
        self.processor = processor

    def SendInspection(self, request, context):
        response = self.processor.process(request)
        _log_result(response)
        return response

    def StreamInspections(self, request_iterator, context):
        results = []
        for msg in request_iterator:
            response = self.processor.process(msg)
            _log_result(response)
            results.append(response)
        accepted = sum(1 for r in results if r.accepted)
        return pb.StreamSummary(
            received_count=len(results),
            accepted_count=accepted,
            rejected_count=len(results) - accepted,
            results=results,
        )


def create_server(processor, host="127.0.0.1", port=0, max_workers=4):
    """Build (not start) a server. port=0 lets the OS pick a free port."""
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=max_workers),
        options=[("grpc.max_receive_message_length", MAX_MESSAGE_BYTES)],
    )
    pb_grpc.add_TelemetryServiceServicer_to_server(TelemetryServicer(processor), server)
    bound_port = server.add_insecure_port(f"{host}:{port}")
    if bound_port == 0:
        raise RuntimeError(f"Could not listen on {host}:{port} (already in use?)")
    return server, bound_port


def build_processor_from_env(env):
    """TELEMETRY_BACKEND=memory (default) uses stand-ins; =http uses the real backend."""
    mode = env.get("TELEMETRY_BACKEND", "memory").lower()
    if mode == "memory":
        log.info("Using in-memory stand-in backend (TELEMETRY_BACKEND=memory)")
        return InspectionProcessor(InMemoryProjectDirectory(), InMemoryInspectionSink())
    if mode != "http":
        raise ValueError(f"TELEMETRY_BACKEND must be 'memory' or 'http', not {mode!r}")
    password = env.get("GRPC_BACKEND_PASSWORD")
    if not password:
        raise ValueError("TELEMETRY_BACKEND=http needs GRPC_BACKEND_PASSWORD to be set")
    client = BackendClient(
        base_url=env.get("BACKEND_API_URL", "http://localhost:8000"),
        username=env.get("GRPC_BACKEND_USERNAME", "grpc-telemetry"),
        password=password,
    )
    client.login()  # fail fast at startup if the account is wrong or the backend is down
    log.info("Using real backend at %s", client.base_url)
    return InspectionProcessor(HttpProjectDirectory(client), HttpInspectionSink(client))


def main():
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    host = os.environ.get("GRPC_BIND_HOST", "127.0.0.1")
    port = int(os.environ.get("GRPC_SERVER_PORT", "50051"))
    try:
        processor = build_processor_from_env(os.environ)
    except (BackendAuthError, BackendUnavailable, ValueError) as exc:
        log.error("Cannot start: %s", exc)
        raise SystemExit(1)
    server, bound_port = create_server(processor, host, port)
    server.start()
    log.info("Telemetry gRPC server listening on %s:%s (Ctrl+C to stop)", host, bound_port)
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        log.info("Stopping...")
        server.stop(grace=3).wait()


if __name__ == "__main__":
    main()
