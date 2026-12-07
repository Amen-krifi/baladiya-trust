"""Real backend connection: talks to Person A's Django REST API over HTTP.

Plugs into the processor exactly like the in-memory stand-ins in backends.py:
  HttpProjectDirectory.get_project(project_id) -> ProjectInfo | None
  HttpInspectionSink.submit(msg)               -> SinkResult

Login uses the service account (role AGENT_SERVICE) with SimpleJWT:
  POST /api/auth/login/    {username, password} -> {access, refresh, user}
  POST /api/auth/refresh/  {refresh}            -> {access, [refresh]}
Access tokens expire (30 min by default), so on HTTP 401 we refresh once,
then log in again if the refresh token has expired too, and retry the call.
"""

import logging
import threading
from datetime import datetime, timezone

import requests

from grpc_service.backends import (
    BackendRejected,
    BackendUnavailable,
    ProjectInfo,
    SinkResult,
)

log = logging.getLogger("baladiya.telemetry")

LOGIN_PATH = "/api/auth/login/"
REFRESH_PATH = "/api/auth/refresh/"
PROJECT_PATH = "/api/v1/projects/{id}/"
INSPECTIONS_PATH = "/api/v1/inspections/"


class BackendAuthError(Exception):
    """The service account could not log in (wrong username/password or role)."""


class BackendClient:
    """Small authenticated HTTP client. Safe to share between server threads."""

    def __init__(self, base_url, username, password, timeout=5.0, session=None):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        self.session = session or requests.Session()
        self._access = None
        self._refresh = None
        self._lock = threading.Lock()

    # ---- low level -------------------------------------------------------
    def _post_json(self, path, payload, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self._send("POST", path, json=payload, headers=headers)

    def _send(self, method, path, **kwargs):
        try:
            response = self.session.request(
                method, self.base_url + path, timeout=self.timeout, **kwargs
            )
        except requests.RequestException as exc:  # refused, DNS, timeout...
            raise BackendUnavailable(f"{method} {path} failed: {exc.__class__.__name__}") from None
        if response.status_code >= 500:
            raise BackendUnavailable(f"{method} {path} answered HTTP {response.status_code}")
        return response

    # ---- authentication --------------------------------------------------
    def login(self):
        r = self._post_json(LOGIN_PATH, {"username": self.username, "password": self.password})
        if r.status_code != 200:
            raise BackendAuthError(
                f"Login as {self.username!r} failed (HTTP {r.status_code}). "
                "Check GRPC_BACKEND_USERNAME / GRPC_BACKEND_PASSWORD."
            )
        data = r.json()
        role = (data.get("user") or {}).get("role")
        if role != "AGENT_SERVICE":
            raise BackendAuthError(f"Account {self.username!r} has role {role!r}, not AGENT_SERVICE.")
        self._access, self._refresh = data["access"], data["refresh"]
        log.info("Logged in to backend as %s", self.username)

    def _renew(self, stale_access):
        """Get a fresh access token: try the refresh token, else log in again."""
        with self._lock:
            if self._access != stale_access:  # another thread already renewed it
                return
            if self._refresh:
                r = self._post_json(REFRESH_PATH, {"refresh": self._refresh})
                if r.status_code == 200:
                    data = r.json()
                    self._access = data["access"]
                    self._refresh = data.get("refresh", self._refresh)  # rotation, if enabled
                    return
            self.login()

    def request(self, method, path, **kwargs):
        """Authenticated call; renews the token once on HTTP 401."""
        if self._access is None:
            with self._lock:
                if self._access is None:
                    self.login()
        for attempt in (1, 2):
            token = self._access
            headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {token}"}
            response = self._send(method, path, headers=headers, **kwargs)
            if response.status_code != 401 or attempt == 2:
                return response
            self._renew(token)
        return response  # pragma: no cover


def _short_detail(response):
    """A compact, log-safe summary of an error body."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict) and "detail" in body:
        return str(body["detail"])[:200]
    return str(body)[:200]


class HttpProjectDirectory:
    """Looks projects up in the real backend (GET /api/v1/projects/{id}/)."""

    def __init__(self, client):
        self.client = client

    def get_project(self, project_id):
        r = self.client.request("GET", PROJECT_PATH.format(id=project_id))
        if r.status_code == 404:  # unknown, or not visible to this account
            return None
        if r.status_code != 200:
            raise BackendUnavailable(f"Project lookup answered HTTP {r.status_code}")
        data = r.json()
        return ProjectInfo(
            project_id=str(data["id"]),
            municipality_id=str(data["municipality"]),
            milestone_ids=tuple(str(m["id"]) for m in data.get("milestones", [])),
            site_lat=_to_float(data.get("worksite_latitude")),
            site_lon=_to_float(data.get("worksite_longitude")),
            radius_m=_to_float(data.get("worksite_radius_meters")),
        )


class HttpInspectionSink:
    """Stores inspections in the real backend (POST /api/v1/inspections/)."""

    def __init__(self, client):
        self.client = client

    def submit(self, msg):
        r = self.client.request("POST", INSPECTIONS_PATH, json=inspection_payload(msg))
        if r.status_code in (200, 201):
            data = r.json()
            return SinkResult(
                inspection_id=str(data["id"]),
                created=r.status_code == 201,  # 200 = same event_id replayed
                review_status=data.get("review_status", ""),
            )
        raise BackendRejected(r.status_code, _short_detail(r))


def inspection_payload(msg):
    """Convert our Protobuf message into the JSON the backend expects."""
    payload = {
        "event_id": msg.event_id,
        "project_id": msg.project_id,
        "milestone_id": msg.milestone_id,
        "captured_at": datetime.fromtimestamp(msg.captured_at_unix, tz=timezone.utc).isoformat(),
        # The backend accepts at most 6 decimals; a raw float could have 15.
        "latitude": f"{msg.latitude:.6f}",
        "longitude": f"{msg.longitude:.6f}",
        "progress_percentage": msg.progress_percentage,
        "evidence_ref": msg.evidence_ref,
        "evidence_hash": msg.evidence_hash,
        "source": "GRPC_STREAM",
    }
    if msg.HasField("gps_accuracy_m"):
        payload["gps_accuracy_m"] = msg.gps_accuracy_m
    return payload


def _to_float(value):
    return None if value is None else float(value)
