"""Small Plotly helpers shared by the pages (the template lives in theme.py)."""

import plotly.graph_objects as go
import streamlit as st

from dashboard import data
from dashboard.ui import theme


def show(fig, height=320, key=None, scroll_zoom=False):
    """Render a figure. Scroll-zoom stays off so the mouse wheel scrolls the page, not the chart or map."""
    fig.update_layout(height=height)
    config = {**theme.PLOTLY_CONFIG, "scrollZoom": scroll_zoom}
    st.plotly_chart(fig, use_container_width=True, config=config, key=key)


def budget_bars(rows):
    """One segmented horizontal bar per (label, breakdown dict). 2px surface gap between parts."""
    colors = {"Disbursed": theme.BLUE, "Committed, not paid": theme.AQUA,
              "Reserved (QF pool)": theme.VIOLET, "Free": theme.NEUTRAL}
    fig = go.Figure()
    labels = [label for label, _ in rows]
    for part, color in colors.items():
        fig.add_bar(
            y=labels, x=[b[part] for _, b in rows], name=part, orientation="h",
            marker=dict(color=color, line=dict(color=theme.SURFACE, width=2)),
            hovertemplate="%{y}<br>" + part + ": %{x:,.0f} TND<extra></extra>",
        )
    fig.update_layout(barmode="stack", bargap=0.45, xaxis=dict(ticksuffix=" TND", tickformat="~s"),
                      yaxis=dict(autorange="reversed"), legend=dict(traceorder="normal"))
    return fig


def fmt_axis_tnd(fig, axis="x"):
    fig.update_layout(**{f"{axis}axis": dict(tickformat="~s", ticksuffix=" TND")})
    return fig


__all__ = ["show", "budget_bars", "fmt_axis_tnd", "data"]
