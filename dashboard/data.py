"""Pure data helpers for the dashboard (no Streamlit, no network) - unit-tested.

The dashboard DISPLAYS what Persons A, B and C produce. The only thing it
computes itself is the geo status of stored inspections, using Person D's own
rule (grpc_service/geo.py), because the backend stores distance and a
within-radius flag but not the 4-way status.
"""

from datetime import datetime, timezone

import pandas as pd

from grpc_service import geo

# Roles allowed to see exact field coordinates (PDF privacy rule).
EXACT_COORDS_ROLES = {"REGIONAL_AUDITOR", "NATIONAL_ADMIN"}
COARSE_DECIMALS = 2  # ~1 km: enough to show a neighbourhood, not a person

GEO_LABELS = {
    geo.GEO_VERIFIED: "Vérifiée sur site",
    geo.GEO_UNCERTAIN: "Incertaine",
    geo.GEO_OUTSIDE_RADIUS: "Hors périmètre",
    geo.GEO_INVALID: "Invalide",
}


def frame(rows, numeric=(), dates=()):
    """List of dicts -> DataFrame with numbers and dates parsed (empty-safe)."""
    df = pd.DataFrame(rows)
    for col in numeric:
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in dates:
        if col in df:
            # ISO8601: the API mixes "…:12+01:00" and "…:12.025191+01:00".
            df[col] = pd.to_datetime(df[col], errors="coerce", utc=True, format="ISO8601")
    return df


def can_see_exact_coordinates(role):
    return role in EXACT_COORDS_ROLES


def classify_inspection(lat, lon, site_lat, site_lon, radius_m, accuracy_m):
    """Geo status of a stored inspection, with the same rule as the gRPC server."""
    if pd.isna(accuracy_m):
        accuracy_m = None
    try:
        return geo.verify_location(lat, lon, site_lat, site_lon, radius_m, accuracy_m).status
    except geo.GeoConfigError:
        return geo.GEO_INVALID


def enrich_inspections(inspections, projects):
    """Add project title, worksite, geo status and distance ratio to inspections."""
    if inspections.empty:
        return inspections.assign(geo_status=[], project_title=[], distance_ratio=[])
    sites = projects.set_index("id")[
        ["title", "worksite_latitude", "worksite_longitude", "worksite_radius_meters"]
    ]
    df = inspections.join(sites, on="project")
    df = df.rename(columns={"title": "project_title"})
    df["geo_status"] = [
        classify_inspection(r.latitude, r.longitude, r.worksite_latitude,
                            r.worksite_longitude, r.worksite_radius_meters, r.gps_accuracy_m)
        for r in df.itertuples()
    ]
    df["geo_label"] = df["geo_status"].map(GEO_LABELS)
    df["distance_ratio"] = df["distance_to_worksite_m"] / df["worksite_radius_meters"]
    return df


def mask_coordinates(df, role, lat="latitude", lon="longitude"):
    """Round coordinates for roles that may not see exact positions."""
    if can_see_exact_coordinates(role) or df.empty:
        return df
    out = df.copy()
    out[lat] = out[lat].round(COARSE_DECIMALS)
    out[lon] = out[lon].round(COARSE_DECIMALS)
    return out


def budget_breakdown(envelope):
    """Split a budget envelope into the 4 non-overlapping parts of its total."""
    total = float(envelope["total_amount_tnd"])
    disbursed = float(envelope["disbursed_amount_tnd"])
    allocated = float(envelope["allocated_amount_tnd"])
    reserved = float(envelope["reserved_amount_tnd"])
    return {
        "Disbursed": disbursed,
        "Committed, not paid": max(allocated - disbursed, 0.0),
        "Reserved (QF pool)": reserved,
        "Free": max(total - allocated - reserved, 0.0),
    }


def daily_counts(df, date_col, days, by=None, now=None):
    """Counts per calendar day for the last `days` days (zero-filled)."""
    now = now or datetime.now(timezone.utc)
    index = pd.date_range(end=pd.Timestamp(now).normalize(), periods=days, freq="D")
    if df.empty:
        return pd.DataFrame(index=index).assign(count=0)
    day = df[date_col].dt.tz_convert("UTC").dt.normalize()
    if by is None:
        return day.value_counts().reindex(index, fill_value=0).to_frame("count")
    table = pd.crosstab(day, df[by])
    return table.reindex(index, fill_value=0)


def time_ago(ts, now=None):
    """'5 min ago', '3 h ago', '2 d ago' for a timezone-aware timestamp."""
    if ts is None or pd.isna(ts):
        return "-"
    now = now or datetime.now(timezone.utc)
    seconds = (pd.Timestamp(now) - pd.Timestamp(ts)).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


def tnd(value, decimals=0):
    """Format an amount: 1 234 567 TND (narrow spaces, Tunisian style)."""
    if value is None or pd.isna(value):
        return "-"
    return f"{float(value):,.{decimals}f}".replace(",", " ") + " TND"


def compact(value):
    """1.2M / 820k / 950 for big numbers in KPI tiles. None stays None (shown as unavailable)."""
    if value is None:
        return None
    v = float(value)
    if v != v:
        return None
    if abs(v) >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if abs(v) >= 10_000:
        return f"{v / 1_000:.0f}k"
    if abs(v) >= 1_000:
        return f"{v / 1_000:.1f}k"
    return f"{v:.0f}"


def short_hash(value, keep=6):
    if not value:
        return "-"
    return f"{value[:keep + 2]}…{value[-keep:]}" if len(value) > 2 * keep + 3 else value


CONFIDENCE_WORDS = {"LOW": "faible", "MEDIUM": "moyenne", "HIGH": "élevée"}


def confidence_label(value) -> str:
    """Agent confidence as text. Older runs store a number (0-1), the live agent a word (LOW/MEDIUM/HIGH):
    show each as it is instead of inventing a number for the words."""
    if value is None or value == "":
        return "—"
    try:
        return f"{float(value) * 100:.0f} %"
    except (TypeError, ValueError):
        return CONFIDENCE_WORDS.get(str(value).upper(), str(value))
