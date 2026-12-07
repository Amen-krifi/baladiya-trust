"""Tests for the real-backend connection, against a small fake backend over real HTTP.

The fake copies the parts of Person A's API we use (login, refresh, project
detail, inspection create), so these tests run without Docker.
"""

import json
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from grpc_service.backends import (
    SAMPLE_MILESTONE_ID,
    SAMPLE_MUNICIPALITY_ID,
    SAMPLE_PROJECT_ID,
    BackendRejected,
    BackendUnavailable,
)
from grpc_service.generated import telemetry_pb2 as pb
from grpc_service.http_backend import (
    BackendAuthError,
    BackendClient,
    HttpInspectionSink,
    HttpProjectDirectory,
    inspection_payload,
)
from grpc_service.processor import InspectionProcessor
from grpc_service.server import build_processor_from_env

USERNAME, PASSWORD = "grpc-telemetry", "test-only-password"


class FakeBackend:
    """State shared with the request handler."""

    def __init__(self):
        self.role = "AGENT_SERVICE"
        self.valid_access = set()
        self.refresh_ok = True
        self.inspections = {}  # event_id -> id
        self.last_payload = None
        self.calls = []

    def issue(self):
        token = uuid.uuid4().hex
        self.valid_access.add(token)
        return token

    def expire_all_access_tokens(self):
        self.valid_access.clear()


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep test output quiet
            pass

        def _reply(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            length = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(length) or b"{}")

        def _authorized(self):
            header = self.headers.get("Authorization", "")
            return header.startswith("Bearer ") and header[7:] in state.valid_access

        def do_POST(self):
            state.calls.append(("POST", self.path))
            body = self._body()
            if self.path == "/api/auth/login/":
                if body.get("username") == USERNAME and body.get("password") == PASSWORD:
                    return self._reply(200, {
                        "access": state.issue(), "refresh": "refresh-token",
                        "user": {"username": USERNAME, "role": state.role},
                    })
                return self._reply(401, {"detail": "No active account found"})
            if self.path == "/api/auth/refresh/":
                if state.refresh_ok and body.get("refresh") == "refresh-token":
                    return self._reply(200, {"access": state.issue()})
                return self._reply(401, {"detail": "Token is invalid or expired"})
            if not self._authorized():
                return self._reply(401, {"detail": "Token expired"})
            if self.path == "/api/v1/inspections/":
                state.last_payload = body
                if body["progress_percentage"] == 77:  # trigger a validation error
                    return self._reply(400, {"progress_percentage": ["Rejected for test."]})
                event = body["event_id"]
                if event in state.inspections:
                    return self._reply(200, {"id": state.inspections[event],
                                             "review_status": "PENDING_REVIEW"})
                state.inspections[event] = str(uuid.uuid4())
                return self._reply(201, {"id": state.inspections[event],
                                         "review_status": "PENDING_REVIEW"})
            return self._reply(404, {"detail": "Not found."})

        def do_GET(self):
            state.calls.append(("GET", self.path))
            if not self._authorized():
                return self._reply(401, {"detail": "Token expired"})
            if self.path == f"/api/v1/projects/{SAMPLE_PROJECT_ID}/":
                return self._reply(200, {
                    "id": SAMPLE_PROJECT_ID,
                    "municipality": SAMPLE_MUNICIPALITY_ID,
                    "worksite_latitude": "35.233000",
                    "worksite_longitude": "9.125000",
                    "worksite_radius_meters": 500,
                    "milestones": [{"id": SAMPLE_MILESTONE_ID}],
                })
            if self.path == "/api/v1/projects/boom/":
                return self._reply(503, {"detail": "down"})
            return self._reply(404, {"detail": "Not found."})

    return Handler


@pytest.fixture
def backend():
    state = FakeBackend()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    state.url = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield state
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def client(backend):
    return BackendClient(backend.url, USERNAME, PASSWORD, timeout=3)


def make_msg(**overrides):
    fields = dict(
        event_id=str(uuid.uuid4()),
        municipality_id=SAMPLE_MUNICIPALITY_ID,
        project_id=SAMPLE_PROJECT_ID,
        milestone_id=SAMPLE_MILESTONE_ID,
        captured_at_unix=int(time.time()) - 60,
        latitude=35.2335 + 1e-12,  # float noise that must not leak into the payload
        longitude=9.1255,
        gps_accuracy_m=8.0,
        progress_percentage=40,
        evidence_ref="evidence/photo-001.jpg",
        evidence_hash="a1b2c3d4e5f6a7b8",
    )
    fields.update(overrides)
    return pb.InspectionTelemetry(**fields)


# ---- payload conversion ----------------------------------------------------
def test_payload_matches_the_backend_contract():
    msg = make_msg(captured_at_unix=1_800_000_000)
    p = inspection_payload(msg)
    assert p["latitude"] == "35.233500" and p["longitude"] == "9.125500"
    assert p["captured_at"] == "2027-01-15T08:00:00+00:00"
    assert p["source"] == "GRPC_STREAM"
    assert p["gps_accuracy_m"] == 8.0
    assert "municipality_id" not in p  # the REST API derives it from the project


def test_missing_accuracy_is_left_out():
    msg = make_msg()
    msg.ClearField("gps_accuracy_m")
    assert "gps_accuracy_m" not in inspection_payload(msg)


# ---- authentication ---------------------------------------------------------
def test_wrong_password_gives_a_clear_error(backend):
    with pytest.raises(BackendAuthError, match="GRPC_BACKEND_PASSWORD"):
        BackendClient(backend.url, USERNAME, "wrong").login()


def test_account_with_wrong_role_is_refused(backend, client):
    backend.role = "COOP_MEMBER"
    with pytest.raises(BackendAuthError, match="AGENT_SERVICE"):
        client.login()


def test_expired_token_is_refreshed_and_the_call_retried(backend, client):
    directory = HttpProjectDirectory(client)
    assert directory.get_project(SAMPLE_PROJECT_ID) is not None
    backend.expire_all_access_tokens()
    assert directory.get_project(SAMPLE_PROJECT_ID) is not None
    assert ("POST", "/api/auth/refresh/") in backend.calls


def test_expired_refresh_token_falls_back_to_a_new_login(backend, client):
    directory = HttpProjectDirectory(client)
    directory.get_project(SAMPLE_PROJECT_ID)
    backend.expire_all_access_tokens()
    backend.refresh_ok = False
    assert directory.get_project(SAMPLE_PROJECT_ID) is not None
    assert backend.calls.count(("POST", "/api/auth/login/")) == 2


# ---- project directory ------------------------------------------------------
def test_project_is_mapped_to_project_info(client):
    p = HttpProjectDirectory(client).get_project(SAMPLE_PROJECT_ID)
    assert p.municipality_id == SAMPLE_MUNICIPALITY_ID
    assert p.milestone_ids == (SAMPLE_MILESTONE_ID,)
    assert (p.site_lat, p.site_lon, p.radius_m) == (35.233, 9.125, 500.0)


def test_unknown_project_is_none(client):
    assert HttpProjectDirectory(client).get_project(str(uuid.uuid4())) is None


def test_backend_error_is_unavailable(client):
    with pytest.raises(BackendUnavailable):
        HttpProjectDirectory(client).get_project("boom")


def test_backend_down_is_unavailable():
    with socket.socket() as s:  # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        dead = f"http://127.0.0.1:{s.getsockname()[1]}"
    with pytest.raises(BackendUnavailable):
        BackendClient(dead, USERNAME, PASSWORD, timeout=1).login()


# ---- inspection sink --------------------------------------------------------
def test_created_then_replayed(backend, client):
    sink = HttpInspectionSink(client)
    msg = make_msg()
    first, second = sink.submit(msg), sink.submit(msg)
    assert first.created and not second.created
    assert first.inspection_id == second.inspection_id


def test_validation_error_becomes_backend_rejected(client):
    with pytest.raises(BackendRejected) as err:
        HttpInspectionSink(client).submit(make_msg(progress_percentage=77))
    assert err.value.status_code == 400


# ---- end to end through the processor ---------------------------------------
def test_processor_with_http_backend(backend, client):
    proc = InspectionProcessor(HttpProjectDirectory(client), HttpInspectionSink(client))
    ok = proc.process(make_msg())
    assert ok.accepted and ok.created and ok.geo_status == pb.GEO_VERIFIED
    unknown = proc.process(make_msg(project_id=str(uuid.uuid4())))
    assert unknown.error_code == "UNKNOWN_PROJECT"
    refused = proc.process(make_msg(progress_percentage=77))
    assert not refused.accepted and refused.error_code == "BACKEND_REJECTED"


# ---- server configuration ---------------------------------------------------
def test_memory_mode_is_the_default():
    assert isinstance(build_processor_from_env({}), InspectionProcessor)


def test_http_mode_requires_a_password():
    with pytest.raises(ValueError, match="GRPC_BACKEND_PASSWORD"):
        build_processor_from_env({"TELEMETRY_BACKEND": "http"})


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        build_processor_from_env({"TELEMETRY_BACKEND": "carrier-pigeon"})


def test_http_mode_logs_in_at_startup(backend):
    proc = build_processor_from_env({
        "TELEMETRY_BACKEND": "http",
        "BACKEND_API_URL": backend.url,
        "GRPC_BACKEND_PASSWORD": PASSWORD,
    })
    assert isinstance(proc.directory, HttpProjectDirectory)
    assert ("POST", "/api/auth/login/") in backend.calls
