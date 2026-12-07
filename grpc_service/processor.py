"""Core logic of the telemetry service: validate -> geo-check -> hand to backend.

No network code lives here, so everything can be unit-tested directly.
Rejections are returned as InspectionResponse(accepted=False, error_code=...)
instead of raising, so one bad inspection never stops a whole stream.
"""

import logging
import time
import uuid

from grpc_service import geo
from grpc_service.backends import BackendRejected, BackendUnavailable
from grpc_service.generated import telemetry_pb2 as pb

log = logging.getLogger("baladiya.telemetry")

MAX_FUTURE_SKEW_S = 300  # same 5 minutes as the backend
MAX_ID_LEN = 128
MAX_EVIDENCE_REF_LEN = 512
MIN_EVIDENCE_HASH_LEN = 8
MAX_EVIDENCE_HASH_LEN = 128


def _canonical_uuid(value):
    """Return the canonical text of a UUID, or None if it is not one."""
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


class InspectionProcessor:
    def __init__(self, directory, sink, clock=time.time):
        self.directory = directory
        self.sink = sink
        self.clock = clock

    # ---- public entry point ------------------------------------------------
    def process(self, msg) -> "pb.InspectionResponse":
        try:
            return self._process(msg)
        except Exception:  # never let one inspection crash the server
            log.exception("Unexpected error while processing %s", msg.event_id)
            return self._reject(msg, "INTERNAL_ERROR", "Unexpected server error.")

    # ---- steps -------------------------------------------------------------
    def _process(self, msg):
        # 1. Field validation
        problem = self._validate_fields(msg)
        if problem:
            return self._reject(msg, *problem)

        project_id = _canonical_uuid(msg.project_id)
        municipality_id = _canonical_uuid(msg.municipality_id)
        milestone_id = _canonical_uuid(msg.milestone_id)

        # 2. Does the project / milestone exist, and do they belong together?
        try:
            project = self.directory.get_project(project_id)
        except BackendUnavailable:
            return self._reject(msg, "BACKEND_UNAVAILABLE", "Backend unreachable.")
        if project is None:
            return self._reject(msg, "UNKNOWN_PROJECT", "Unknown project_id.")
        if project.municipality_id != municipality_id:
            return self._reject(
                msg, "MUNICIPALITY_MISMATCH", "municipality_id does not match the project."
            )
        if milestone_id not in project.milestone_ids:
            return self._reject(
                msg, "UNKNOWN_MILESTONE", "Milestone does not belong to this project."
            )

        # 3. Geographic verification
        accuracy = msg.gps_accuracy_m if msg.HasField("gps_accuracy_m") else None
        try:
            result = geo.verify_location(
                msg.latitude,
                msg.longitude,
                project.site_lat,
                project.site_lon,
                project.radius_m,
                accuracy,
            )
        except geo.GeoConfigError as exc:
            return self._reject(msg, "PROJECT_NOT_CONFIGURED", str(exc))
        if result.status == geo.GEO_INVALID:
            return self._reject(
                msg, "INVALID_COORDINATES", result.reason, geo_status=result.status
            )

        # 4. Hand over to the backend
        try:
            stored = self.sink.submit(msg)
        except BackendUnavailable:
            return self._reject(msg, "BACKEND_UNAVAILABLE", "Backend unreachable.")
        except BackendRejected as exc:
            return self._reject(
                msg, "BACKEND_REJECTED", str(exc), geo_status=result.status
            )

        # 5. Answer. Outside / uncertain are ACCEPTED but flagged for a human.
        if not stored.created:
            text = "Duplicate event_id: already stored, nothing changed."
        elif result.status == geo.GEO_VERIFIED:
            text = "Inspection stored."
        elif result.status == geo.GEO_OUTSIDE_RADIUS:
            text = "Inspection stored and flagged for human review: outside the worksite radius."
        else:
            text = "Inspection stored and flagged for human review: location is uncertain."

        return pb.InspectionResponse(
            accepted=True,
            event_id=msg.event_id,
            inspection_id=stored.inspection_id,
            geo_status=pb.GeoStatus.Value(result.status),
            distance_to_site_m=result.distance_m or 0.0,
            within_worksite_radius=result.status == geo.GEO_VERIFIED,
            review_status=stored.review_status,
            created=stored.created,
            error_code="",
            message=text,
        )

    def _validate_fields(self, msg):
        """Return (error_code, message) for the first problem, else None."""
        for name, code in (
            ("event_id", "INVALID_EVENT_ID"),
            ("municipality_id", "INVALID_MUNICIPALITY_ID"),
            ("project_id", "INVALID_PROJECT_ID"),
            ("milestone_id", "INVALID_MILESTONE_ID"),
        ):
            if _canonical_uuid(getattr(msg, name)) is None:
                return code, name + " must be a valid UUID."
        if len(msg.inspector_service_id) > MAX_ID_LEN:
            return "INVALID_INSPECTOR_ID", "inspector_service_id is too long."
        if msg.captured_at_unix <= 0:
            return "INVALID_TIMESTAMP", "captured_at_unix is missing or not positive."
        if msg.captured_at_unix > self.clock() + MAX_FUTURE_SKEW_S:
            return "INVALID_TIMESTAMP", "captured_at_unix is in the future."
        if not 0 <= msg.progress_percentage <= 100:
            return "INVALID_PROGRESS", "progress_percentage must be between 0 and 100."
        ref = msg.evidence_ref.strip()
        if not ref or len(ref) > MAX_EVIDENCE_REF_LEN:
            return "INVALID_EVIDENCE_REF", "evidence_ref is empty or too long."
        if not MIN_EVIDENCE_HASH_LEN <= len(msg.evidence_hash) <= MAX_EVIDENCE_HASH_LEN:
            return "INVALID_EVIDENCE_HASH", "evidence_hash length is not valid."
        return None

    def _reject(self, msg, code, text, geo_status=None):
        return pb.InspectionResponse(
            accepted=False,
            event_id=msg.event_id,
            geo_status=pb.GeoStatus.Value(geo_status or "GEO_STATUS_UNSPECIFIED"),
            error_code=code,
            message=text,
        )
