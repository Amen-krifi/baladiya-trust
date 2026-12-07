"""Geographic verification: is an inspection close enough to its worksite?

This is a location CONSISTENCY check, not proof that an inspection is genuine.
An outside-radius result means "a human should look", never "fraud".
"""

import math
from dataclasses import dataclass
from typing import Optional

EARTH_RADIUS_M = 6_371_000  # mean Earth radius in metres

# Team rule (proposal, to confirm with Person A / B):
#  - GPS accuracy worse than MAX_ACCEPTABLE_ACCURACY_M  -> GEO_UNCERTAIN
#  - the true position may lie anywhere within +/- margin of the reported one,
#    so if the radius boundary falls inside that margin  -> GEO_UNCERTAIN
#  - margin = max(reported accuracy, MIN_BOUNDARY_MARGIN_M)
MAX_ACCEPTABLE_ACCURACY_M = 100.0
MIN_BOUNDARY_MARGIN_M = 10.0

GEO_VERIFIED = "GEO_VERIFIED"
GEO_OUTSIDE_RADIUS = "GEO_OUTSIDE_RADIUS"
GEO_UNCERTAIN = "GEO_UNCERTAIN"
GEO_INVALID = "GEO_INVALID"


class GeoConfigError(Exception):
    """Worksite coordinates or radius are missing or unusable."""


@dataclass(frozen=True)
class GeoResult:
    status: str
    distance_m: Optional[float]
    radius_m: Optional[float]
    reason: str


def is_valid_coordinate(lat, lon) -> bool:
    """True only for real numbers inside -90..90 / -180..180."""
    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    """Great-circle distance in metres between two lat/lon points (degrees)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return EARTH_RADIUS_M * c


def verify_location(
    lat, lon, site_lat, site_lon, radius_m, accuracy_m=None
) -> GeoResult:
    """Classify an inspection position against its worksite."""
    # 1. The inspection coordinates must be valid.
    if not is_valid_coordinate(lat, lon):
        return GeoResult(GEO_INVALID, None, None, "Invalid or missing coordinates.")

    # 2. The worksite configuration must be usable (comes from the project record).
    if not is_valid_coordinate(site_lat, site_lon):
        raise GeoConfigError("Worksite coordinates are missing or invalid.")
    if radius_m is None or not math.isfinite(radius_m) or radius_m <= 0:
        raise GeoConfigError("Worksite radius is missing or not positive.")

    distance = haversine_m(float(lat), float(lon), float(site_lat), float(site_lon))

    # 3. Accuracy rule.
    if accuracy_m is not None and (
        not math.isfinite(accuracy_m) or accuracy_m < 0
    ):
        return GeoResult(GEO_INVALID, distance, radius_m, "Invalid GPS accuracy.")
    if accuracy_m is not None and accuracy_m > MAX_ACCEPTABLE_ACCURACY_M:
        return GeoResult(
            GEO_UNCERTAIN, distance, radius_m, "GPS accuracy too poor to decide."
        )

    margin = max(accuracy_m or 0.0, MIN_BOUNDARY_MARGIN_M)
    if distance <= radius_m - margin:
        return GeoResult(GEO_VERIFIED, distance, radius_m, "Inside the worksite radius.")
    if distance > radius_m + margin:
        return GeoResult(
            GEO_OUTSIDE_RADIUS, distance, radius_m, "Outside the worksite radius."
        )
    return GeoResult(
        GEO_UNCERTAIN, distance, radius_m, "Too close to the radius boundary."
    )
