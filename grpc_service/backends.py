"""Stand-ins for Person A's backend, so the gRPC slice can work on its own.

The real implementations that call the Django REST API live in http_backend.py.
The processor only depends on the two small interfaces below
(get_project / submit), so either pair can be plugged in.
"""

import uuid
from dataclasses import dataclass
from typing import Optional

# Fixed example IDs, used by the tests, the client and the simulator.
SAMPLE_MUNICIPALITY_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SAMPLE_PROJECT_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
SAMPLE_MILESTONE_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SAMPLE_UNCONFIGURED_PROJECT_ID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
SAMPLE_SITE_LAT = 35.2330
SAMPLE_SITE_LON = 9.1250
SAMPLE_RADIUS_M = 500.0


class BackendUnavailable(Exception):
    """The backend could not be reached."""


class BackendRejected(Exception):
    """The backend answered, but refused this inspection (e.g. HTTP 400/403/409)."""

    def __init__(self, status_code, detail):
        super().__init__(f"Backend refused the inspection (HTTP {status_code}): {detail}")
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class ProjectInfo:
    project_id: str
    municipality_id: str
    milestone_ids: tuple
    site_lat: Optional[float]
    site_lon: Optional[float]
    radius_m: Optional[float]


@dataclass(frozen=True)
class SinkResult:
    inspection_id: str
    created: bool          # False when this event_id was already stored
    review_status: str


class InMemoryProjectDirectory:
    """Knows a few example projects (the real one will ask the backend)."""

    def __init__(self, projects=None):
        if projects is None:
            projects = [
                ProjectInfo(
                    SAMPLE_PROJECT_ID,
                    SAMPLE_MUNICIPALITY_ID,
                    (SAMPLE_MILESTONE_ID,),
                    SAMPLE_SITE_LAT,
                    SAMPLE_SITE_LON,
                    SAMPLE_RADIUS_M,
                ),
                # A project whose worksite was never configured.
                ProjectInfo(
                    SAMPLE_UNCONFIGURED_PROJECT_ID,
                    SAMPLE_MUNICIPALITY_ID,
                    (SAMPLE_MILESTONE_ID,),
                    None,
                    None,
                    None,
                ),
            ]
        self._projects = {p.project_id: p for p in projects}
        self.available = True

    def get_project(self, project_id: str) -> Optional[ProjectInfo]:
        if not self.available:
            raise BackendUnavailable("Project directory unreachable.")
        return self._projects.get(project_id)


class InMemoryInspectionSink:
    """Pretends to be the backend: stores inspections, idempotent on event_id."""

    def __init__(self):
        self.stored = {}  # event_id -> inspection_id
        self.available = True

    def submit(self, msg) -> SinkResult:
        if not self.available:
            raise BackendUnavailable("Backend unreachable.")
        if msg.event_id in self.stored:
            return SinkResult(self.stored[msg.event_id], False, "PENDING_REVIEW")
        inspection_id = str(uuid.uuid4())
        self.stored[msg.event_id] = inspection_id
        return SinkResult(inspection_id, True, "PENDING_REVIEW")
