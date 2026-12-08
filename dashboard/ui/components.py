"""Reusable visual building blocks. Every value from the API is HTML-escaped."""

from html import escape

import streamlit as st

from dashboard.ui import theme

e = lambda v: escape("" if v is None else str(v))


def html(markup):
    st.markdown(markup, unsafe_allow_html=True)


def hero(eyebrow, title, highlight, subtitle, chips=()):
    """Big gradient banner. chips: list of (text, live_state) where live_state in None/True/False."""
    chip_html = ""
    for text, live in chips:
        dot = "" if live is None else f'<span class="bt-live{"" if live else " off"}"></span>'
        chip_html += f'<span class="bt-chip">{dot}{e(text)}</span>'
    html(f"""<div class="bt-hero"><div class="eyebrow">{e(eyebrow)}</div>
<h1>{e(title)} <span class="grad">{e(highlight)}</span></h1><p>{e(subtitle)}</p>
<div class="bt-chips">{chip_html}</div></div>""")


def sparkline(values, color):
    """Tiny inline SVG line (no axes) for KPI tiles."""
    vals = [float(v) for v in values] or [0.0]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    n = max(len(vals) - 1, 1)
    pts = " ".join(f"{i * 92 / n:.1f},{28 - (v - lo) / span * 24:.1f}" for i, v in enumerate(vals))
    area = f"0,30 {pts} 92,30"
    return (f'<svg class="spark" viewBox="0 0 92 30" preserveAspectRatio="none">'
            f'<polygon points="{area}" fill="{color}" opacity="0.15"/>'
            f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2" '
            f'stroke-linejoin="round" stroke-linecap="round"/></svg>')


def _missing(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return True
    try:
        return value != value  # NaN
    except (TypeError, ValueError):
        return False


def kpi(label, value, sub="", icon="•", accent=theme.BLUE, unit="", spark=None, meter=None):
    """One KPI tile (HTML string). meter: 0..1 progress bar; spark: list of numbers.

    A missing value (None, NaN, "") reads "Données indisponibles", never a misleading 0."""
    if _missing(value):
        from dashboard.i18n import t

        value, unit, meter, spark = t("data_unavailable"), "", None, None
    extra = ""
    if meter is not None:
        extra += f'<div class="bt-meter"><span style="width:{max(0, min(1, meter)) * 100:.0f}%"></span></div>'
    if spark is not None:
        extra += sparkline(spark, accent)
    unit_html = f"<small>{e(unit)}</small>" if unit else ""
    return (f'<div class="bt-kpi" style="--accent:{accent}"><div class="top"><span class="ico">{e(icon)}</span>{e(label)}</div>'
            f'<div class="val">{e(value)}{unit_html}</div><div class="sub">{e(sub)}</div>{extra}</div>')


def kpi_row(tiles):
    html(f'<div class="bt-kpis" style="--n:{max(len(tiles), 1)}">{"".join(tiles)}</div>')


def section(title, caption=""):
    html(f'<div class="bt-section"><h3>{e(title)}</h3><span>{e(caption)}</span></div>')


def pill(text, kind="neutral", icon=""):
    color = theme.kind_color(kind) if not kind.startswith("#") else kind
    icon_html = f"<i>{e(icon)}</i>" if icon else ""
    return f'<span class="bt-pill" style="--c:{color}">{icon_html}{e(text)}</span>'


def tag(text):
    return f'<span class="bt-tag">{e(text)}</span>'


def progress(fraction):
    return f'<div class="bt-progress"><span style="width:{max(0, min(1, fraction)) * 100:.0f}%"></span></div>'


def note(markup_text):
    """Info callout. Pass already-safe text (constants written in the code)."""
    html(f'<div class="bt-note">{markup_text}</div>')


def empty(icon, title, text):
    html(f'<div class="bt-empty"><div class="i">{e(icon)}</div><div class="t">{e(title)}</div><div>{e(text)}</div></div>')


def feed_item(icon, color, title, meta, right=""):
    return (f'<div class="bt-feed"><div class="bt-dot" style="background:{color}">{e(icon)}</div>'
            f'<div style="flex:1;min-width:0"><div class="t">{e(title)}</div><div class="m">{e(meta)}</div></div>{right}</div>')


def card(title, meta="", body="", right=""):
    body_html = f'<div class="d">{e(body)}</div>' if body else ""
    return (f'<div class="bt-card"><div class="bt-row"><div style="min-width:0"><div class="t">{e(title)}</div>'
            f'<div class="m">{e(meta)}</div></div><div>{right}</div></div>{body_html}</div>')


def stepper(steps):
    """steps: list of (label, sublabel, color, icon)."""
    items = "".join(
        f'<div class="bt-step" style="--c:{c};--line:{c if i else "transparent"}">'
        f'<div class="n">{e(ic)}</div><div class="l">{e(l)}</div><div class="s">{e(s)}</div></div>'
        for i, (l, s, c, ic) in enumerate(steps)
    )
    html(f'<div class="bt-steps">{items}</div>')


def timeline(items):
    """items: list of (title, meta, color, icon)."""
    rows = "".join(
        f'<div class="it" data-icon="{e(ic)}" style="--c:{c}"><div class="t">{e(t)}</div><div class="m">{e(m)}</div></div>'
        for t, m, c, ic in items
    )
    html(f'<div class="bt-tl">{rows}</div>')


# ---- status vocabularies (color + icon + label, never color alone) ---------
GEO = {
    "GEO_VERIFIED": ("Vérifiée sur site", theme.AQUA, "✓"),
    "GEO_UNCERTAIN": ("Incertaine", theme.VIOLET, "?"),
    "GEO_OUTSIDE_RADIUS": ("Hors périmètre", theme.ORANGE, "▲"),
    "GEO_INVALID": ("Invalid", theme.CRITICAL, "✕"),
}
SEVERITY = {
    "CRITICAL": ("Critical", "critical", "✕"),
    "HIGH": ("High", "serious", "▲"),
    "MEDIUM": ("Medium", "warning", "!"),
    "LOW": ("Low", "neutral", "•"),
}
STATUS_KIND = {
    # proposals / clusters
    "SUBMITTED": "info", "CLUSTERED": "violet", "SHORTLISTED": "aqua", "APPROVED": "good",
    "REJECTED": "critical", "ARCHIVED": "neutral", "DRAFT": "neutral", "CONFIRMED": "good",
    "MERGED": "violet", "PENDING_REVIEW": "warning",
    # works
    "PLANNED": "info", "ACTIVE": "good", "SUSPENDED": "warning", "COMPLETED": "aqua", "CANCELLED": "neutral",
    "PENDING": "neutral", "IN_PROGRESS": "info", "EVIDENCE_SUBMITTED": "violet", "UNDER_REVIEW": "warning",
    "VERIFIED": "good", "NOT_REQUESTED": "neutral", "PENDING_APPROVAL": "warning",
    "UNPAID": "neutral", "SETTLEMENT_PENDING": "warning", "SETTLED": "good", "FAILED": "critical", "REVERTED": "critical",
    "ACCEPTED": "good", "FLAGGED": "serious",
    # anomalies
    "OPEN": "serious", "CONFIRMED_ANOMALY": "critical", "FALSE_POSITIVE": "neutral", "RESOLVED": "good",
    # agent
    "STARTED": "info", "RUNNING": "info", "WAITING_HUMAN": "warning", "PENDING_HUMAN": "warning",
    "NOT_REQUIRED": "neutral", "SUCCEEDED": "good", "SKIPPED": "neutral",
    # chain
    "SETTLEMENT_CONFIRMED": "good", "SETTLEMENT_FAILED": "critical", "SETTLEMENT_REVERTED": "critical",
    "CHAIN_UNAVAILABLE": "serious",
    # funding rounds
    "CLOSED": "neutral", "CALCULATED": "aqua", "FINALIZED": "good",
    # completion forecast (ml/forecast.py)
    "ON_TRACK": "good", "AT_RISK": "warning", "LATE": "serious", "STALLED": "critical",
    "NO_TARGET_DATE": "neutral", "INSUFFICIENT_DATA": "neutral",
}
KIND_ICON = {"good": "✓", "warning": "!", "serious": "▲", "critical": "✕", "info": "•",
             "neutral": "•", "violet": "◆", "aqua": "●"}


def status_pill(status):
    kind = STATUS_KIND.get(status, "neutral")
    return pill(str(status).replace("_", " ").title(), kind, KIND_ICON.get(kind, "•"))


def status_text(status):
    """Plain-text version for tables (icon + words)."""
    kind = STATUS_KIND.get(status, "neutral")
    return f"{KIND_ICON.get(kind, '•')} {str(status).replace('_', ' ').title()}"


def geo_pill(geo_status):
    label, color, icon = GEO.get(geo_status, ("Inconnu", theme.INK_3, "•"))
    return pill(label, color, icon)


def severity_pill(sev):
    label, kind, icon = SEVERITY.get(sev, (sev, "neutral", "•"))
    return pill(label, kind, icon)


def page_header(title, subtitle, eyebrow="", context_lines=(), chips=()):
    """Page title, short description, today's date and who is looking (escaped)."""
    import datetime as _dt

    ctx = "".join(f"<div>{line}</div>" for line in context_lines)
    chip_html = "".join(f'<span class="bt-chip">{e(c)}</span>' for c in chips)
    html(f"""<div class="bt-hero"><div class="ctx"><div><b>{_dt.date.today():%d/%m/%Y}</b></div>{ctx}</div>
<div class="eyebrow">{e(eyebrow)}</div><h1>{e(title)}</h1><p>{e(subtitle)}</p>
{f'<div class="bt-chips">{chip_html}</div>' if chip_html else ''}</div>""")


def money(value, decimals=3):
    """Exact TND amount with millimes (official figures)."""
    try:
        return f"{float(value):,.{decimals}f} TND".replace(",", " ")
    except (TypeError, ValueError):
        return "–"
