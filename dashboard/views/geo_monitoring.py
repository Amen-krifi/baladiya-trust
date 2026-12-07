"""Geo monitoring: where field inspections were taken, compared with each worksite radius.

Outside the radius means "a human should look", never "fraud".
Exact field coordinates are shown only to auditors and admins.
"""

import math
from datetime import datetime, timedelta, timezone

import plotly.graph_objects as go
import streamlit as st

from dashboard import data, state
from dashboard.ui import charts
from dashboard.ui import components as ui
from dashboard.ui import theme

STATUSES = ("GEO_VERIFIED", "GEO_UNCERTAIN", "GEO_OUTSIDE_RADIUS")
PERIODS = {"24 h": 1, "7 days": 7, "21 days": 21, "All": None}


def circle(lat, lon, radius_m, n=72):
    lats, lons = [], []
    for k in range(n + 1):
        b = 2 * math.pi * k / n
        lats.append(lat + radius_m * math.cos(b) / 111_195)
        lons.append(lon + radius_m * math.sin(b) / (111_195 * math.cos(math.radians(lat))))
    return lats, lons


def render():
    projects = state.load("projects")
    raw = state.load("inspections")
    exact = data.can_see_exact_coordinates(state.role())
    ui.hero("Geo monitoring", "Were they really", "on site?",
            "Each field report is checked against its worksite with the Haversine distance and the GPS accuracy.",
            chips=[("Exact coordinates: visible" if exact else "Exact coordinates: hidden for your role", None)])
    if projects.empty:
        ui.empty("🗺️", "No worksites", "Projects with a worksite will appear on the map.")
        return
    insp = data.enrich_inspections(raw, projects) if not raw.empty else raw

    # ---- filters ----------------------------------------------------------
    titles = state.names(projects)
    c1, c2, c3 = st.columns([1.6, 1.3, 1.6])
    pid = c1.selectbox("Worksite", [""] + list(titles), format_func=lambda k: titles.get(k, "🌍  All worksites"))
    period = c2.segmented_control("Period", list(PERIODS), default="21 days")
    shown = c3.segmented_control(
        "Location check", list(STATUSES), selection_mode="multi", default=list(STATUSES),
        format_func=lambda s: f"{ui.GEO[s][2]} {ui.GEO[s][0]}")
    sites = projects[projects["id"] == pid] if pid else projects
    view = insp
    if not view.empty:
        if pid:
            view = view[view["project"] == pid]
        days = PERIODS.get(period or "All")
        if days:
            view = view[view["captured_at"] >= datetime.now(timezone.utc) - timedelta(days=days)]
        view = view[view["geo_status"].isin(shown or [])]

    counts = view["geo_status"].value_counts() if not view.empty else {}
    n = len(view)
    share = lambda s: (counts.get(s, 0) / n) if n else 0
    ui.kpi_row([
        ui.kpi("Field reports", n, f"{period or 'All'} · {len(sites)} worksite(s)", "📡", theme.BLUE),
        ui.kpi("Verified on site", counts.get("GEO_VERIFIED", 0), f"{share('GEO_VERIFIED') * 100:.0f}% inside the radius",
               "✓", theme.AQUA, meter=share("GEO_VERIFIED")),
        ui.kpi("Uncertain", counts.get("GEO_UNCERTAIN", 0), "weak GPS or near the edge", "?", theme.VIOLET,
               meter=share("GEO_UNCERTAIN")),
        ui.kpi("Outside radius", counts.get("GEO_OUTSIDE_RADIUS", 0), "flagged for a human to check", "▲",
               theme.ORANGE, meter=share("GEO_OUTSIDE_RADIUS")),
        ui.kpi("Median distance", f"{view['distance_to_worksite_m'].median():.0f}" if n else "-", "from the worksite centre",
               "📏", theme.YELLOW, unit="m"),
    ])

    # ---- map ----------------------------------------------------------------
    left, right = st.columns([1.75, 1], gap="large")
    with left:
        fig = go.Figure()
        for s in sites.itertuples():
            lats, lons = circle(s.worksite_latitude, s.worksite_longitude, s.worksite_radius_meters)
            fig.add_trace(go.Scattermap(lat=lats, lon=lons, mode="lines", fill="toself",
                                        fillcolor="rgba(51,140,237,0.10)", line=dict(color=theme.BLUE, width=2),
                                        hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scattermap(
            lat=sites["worksite_latitude"], lon=sites["worksite_longitude"], mode="markers+text",
            marker=dict(size=13, color=theme.INK), text=sites["title"], textposition="top center",
            textfont=dict(color=theme.INK, size=12), name="Worksite",
            customdata=sites["worksite_radius_meters"],
            hovertemplate="<b>%{text}</b><br>Radius %{customdata:.0f} m<extra></extra>"))
        if exact and n:
            for status in STATUSES:
                part = view[view["geo_status"] == status]
                if part.empty:
                    continue
                label, color, icon = ui.GEO[status]
                fig.add_trace(go.Scattermap(
                    lat=part["latitude"], lon=part["longitude"], mode="markers", name=f"{icon} {label}",
                    marker=dict(size=11, color=color, opacity=0.92),
                    customdata=list(zip(part["project_title"], part["distance_to_worksite_m"].round(0),
                                        part["gps_accuracy_m"].fillna(-1).round(0),
                                        part["captured_at"].dt.strftime("%d %b %H:%M"), part["progress_percentage"])),
                    hovertemplate=("<b>" + label + "</b> · %{customdata[0]}<br>%{customdata[1]} m from centre · "
                                   "GPS ±%{customdata[2]} m<br>%{customdata[3]} · %{customdata[4]}% progress<extra></extra>")))
        lat0, lon0 = sites["worksite_latitude"].mean(), sites["worksite_longitude"].mean()
        spread = max(sites["worksite_latitude"].max() - sites["worksite_latitude"].min(),
                     sites["worksite_longitude"].max() - sites["worksite_longitude"].min())
        zoom = (14.2 if spread < 0.01 else 12 if spread < 0.05 else 10 if spread < 0.25
                else 8.4 if spread < 1.0 else 7)
        fig.update_layout(map=dict(style="carto-darkmatter", center=dict(lat=lat0, lon=lon0), zoom=zoom),
                          legend=dict(x=0.01, y=0.99, yanchor="top", bgcolor="rgba(10,15,30,0.75)",
                                      bordercolor=theme.BORDER, borderwidth=1),
                          margin=dict(l=0, r=0, t=0, b=0))
        with st.container(border=True):
            charts.show(fig, 520, key="geo-map")
        st.caption("Drag to move the map, double-click to zoom in.")
        if not exact:
            ui.note("🔒 <b>Field positions are hidden for your role.</b> Exact inspection coordinates are visible "
                    "to regional auditors and national admins only. You see worksites and totals.")
    with right:
        ui.section("Distance vs radius", "100% = the edge of the worksite")
        if not n:
            ui.empty("📡", "No reports for this filter", "Widen the period or the status filter.")
        else:
            fig = go.Figure()
            for status in STATUSES:
                part = view[view["geo_status"] == status]
                label, color, icon = ui.GEO[status]
                fig.add_histogram(x=(part["distance_ratio"] * 100).clip(upper=400), name=f"{icon} {label}",
                                  xbins=dict(start=0, end=400, size=20),
                                  marker=dict(color=color, line=dict(color=theme.SURFACE, width=2)),
                                  hovertemplate="%{x}% of radius: %{y} reports<extra></extra>")
            fig.add_vline(x=100, line=dict(color=theme.INK, width=1.5, dash="dot"),
                          annotation_text="radius edge", annotation_font_color=theme.INK_2)
            fig.update_layout(barmode="stack", bargap=0.08, xaxis=dict(ticksuffix="%", range=[0, 400]),
                              legend=dict(y=1.12))
            charts.show(fig, 300)
        ui.note("<b>Outside the radius ≠ fraud.</b> GPS drift, a storage yard across the street or a wrong "
                "worksite pin can all explain it. It only means <b>a human should look</b>.")

    # ---- review list ------------------------------------------------------------
    if exact and n:
        ui.section("To review", "outside the radius or uncertain, newest first")
        todo = view[view["geo_status"] != "GEO_VERIFIED"].sort_values("captured_at", ascending=False)
        if todo.empty:
            ui.empty("✅", "Nothing to review", "Every report in this filter is verified on site.")
        else:
            table = todo.assign(
                Check=todo["geo_status"].map(lambda s: f"{ui.GEO[s][2]} {ui.GEO[s][0]}"),
                Review=todo["review_status"].map(ui.status_text))
            st.dataframe(
                table[["captured_at", "project_title", "Check", "distance_to_worksite_m", "gps_accuracy_m",
                       "progress_percentage", "inspector_service_id", "Review"]],
                hide_index=True, use_container_width=True,
                column_config={
                    "captured_at": st.column_config.DatetimeColumn("Captured", format="DD MMM, HH:mm"),
                    "project_title": "Worksite",
                    "distance_to_worksite_m": st.column_config.NumberColumn("Distance", format="%.0f m"),
                    "gps_accuracy_m": st.column_config.NumberColumn("GPS ±", format="%.0f m"),
                    "progress_percentage": st.column_config.ProgressColumn("Progress", min_value=0, max_value=100, format="%d%%"),
                    "inspector_service_id": "Sent by",
                })
