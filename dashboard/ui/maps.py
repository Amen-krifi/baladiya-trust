"""Folium maps. Markers: green normal, orange warning, red critical/frozen, grey inactive.

Popups are built from escaped text only. Exact worksite coordinates are shown to staff; the backend
already decides which projects an account may read.
"""

from html import escape

import folium
from streamlit_folium import st_folium

TUNISIA = (34.2, 9.6)
COLORS = {"normal": "green", "warning": "orange", "critical": "red", "inactive": "gray"}
HEX = {"normal": "#27865C", "warning": "#E6A23C", "critical": "#D9534F", "inactive": "#8A94A0"}


def _popup(title, lines):
    body = "".join(f"<div>{escape(str(k))}: <b>{escape(str(v))}</b></div>" for k, v in lines)
    return folium.Popup(f"<div style='font-family:sans-serif;font-size:12px;min-width:190px'>"
                        f"<div style='font-weight:700;color:#17324D;margin-bottom:4px'>{escape(str(title))}</div>"
                        f"{body}</div>", max_width=320)


def base_map(center=None, zoom=6):
    return folium.Map(location=center or TUNISIA, zoom_start=zoom, tiles="OpenStreetMap", control_scale=True)


def add_point(m, lat, lon, level, title, lines, radius=9, icon=None, tooltip=None):
    if lat is None or lon is None:
        return
    lat, lon, radius = float(lat), float(lon), float(radius)  # numpy numbers are not JSON-serialisable
    color = HEX.get(level, HEX["inactive"])
    if icon:
        folium.Marker((lat, lon), popup=_popup(title, lines), tooltip=tooltip or title,
                      icon=folium.Icon(color=COLORS.get(level, "gray"), icon=icon, prefix="fa")).add_to(m)
    else:
        folium.CircleMarker((lat, lon), radius=radius, color=color, fill=True, fill_color=color, fill_opacity=0.75,
                            weight=2, popup=_popup(title, lines), tooltip=tooltip or title).add_to(m)


def add_radius(m, lat, lon, meters, level="normal"):
    folium.Circle((float(lat), float(lon)), radius=float(meters), color=HEX.get(level), weight=1, fill=True, fill_opacity=0.06).add_to(m)


def legend(m):
    items = "".join(f"<div><span style='display:inline-block;width:10px;height:10px;border-radius:50%;"
                    f"background:{c};margin-right:6px'></span>{escape(label)}</div>"
                    for label, c in (("Normal", HEX["normal"]), ("Warning", HEX["warning"]),
                                     ("Critical / frozen", HEX["critical"]), ("Inactive", HEX["inactive"])))
    m.get_root().html.add_child(folium.Element(
        f"<div style='position:fixed;bottom:18px;left:18px;z-index:9999;background:white;padding:8px 10px;"
        f"border:1px solid #DDE3E6;border-radius:8px;font:12px sans-serif;color:#263238'>{items}</div>"))


def show(m, key, height=460):
    """Render; returns the last clicked object's popup/tooltip info (st_folium)."""
    return st_folium(m, key=key, height=height, use_container_width=True,
                     returned_objects=["last_object_clicked_tooltip"])


def project_level(status, critical_count=0, open_count=0):
    if status in ("SUSPENDED",) or critical_count:
        return "critical"
    if status in ("CANCELLED",):
        return "inactive"
    if status == "PLANNED":
        return "inactive" if not open_count else "warning"
    if open_count:
        return "warning"
    return "normal"
