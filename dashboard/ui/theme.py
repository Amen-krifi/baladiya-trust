"""Design tokens, global CSS and the Plotly template for the dashboard.

Light public-sector look: navy ink on a light grey page, teal for actions, a gold accent for official
elements. Status colours (success / warning / critical) are reserved for status and always ship with an
icon and a word, never colour alone.
"""

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# ---- brand -------------------------------------------------------------------
NAVY = "#17324D"
TEAL = "#1F7A78"
GOLD = "#C7A45D"

# ---- surfaces & ink --------------------------------------------------------
PAGE = "#F5F7F7"
SURFACE = "#FFFFFF"
SURFACE_2 = "#EEF2F3"
BORDER = "#DDE3E6"
INK = "#263238"
INK_2 = "#4A5560"
INK_3 = "#718096"
GRID = "#E6EBEE"
AXIS = "#B8C2C9"
NEUTRAL = "#D5DCE0"  # "free / nothing" segments
TUNISIA_RED = "#C8102E"

# ---- data colors (categorical, readable on white) ----------------------------
SERIES = ["#17324D", "#1F7A78", "#C7A45D", "#5B7DB1", "#B5654A", "#4F8A3B", "#7A5C99", "#8A94A0"]
BLUE, AQUA, YELLOW, ORANGE, MAGENTA, GREEN, VIOLET, RED = (SERIES[3], SERIES[1], SERIES[2], SERIES[4],
                                                          "#A8467A", SERIES[5], SERIES[6], "#B04A4A")

GEO_COLORS = {"GEO_VERIFIED": TEAL, "GEO_UNCERTAIN": VIOLET, "GEO_OUTSIDE_RADIUS": "#E6A23C"}
GEO_ICONS = {"GEO_VERIFIED": "✓", "GEO_UNCERTAIN": "?", "GEO_OUTSIDE_RADIUS": "▲", "GEO_INVALID": "✕"}

# Reserved status palette (never used for series).
GOOD, WARNING, SERIOUS, CRITICAL = "#27865C", "#E6A23C", "#D9783F", "#D9534F"
INFO = "#3D6FA8"

# Sequential ramp (ordinal steps).
BLUE_RAMP = ["#0F2236", "#17324D", "#2E5478", "#5B7DB1", "#9DB4D6"]


def kind_color(kind):
    return {"good": GOOD, "warning": WARNING, "warn": WARNING, "serious": SERIOUS, "critical": CRITICAL,
            "info": INFO, "neutral": INK_3, "violet": VIOLET, "aqua": TEAL, "gold": GOLD,
            "navy": NAVY}.get(kind, INK_3)


def _template():
    t = go.layout.Template()
    t.layout = go.Layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, system-ui, -apple-system, 'Segoe UI', sans-serif", color=INK_2, size=12),
        colorway=SERIES,
        margin=dict(l=8, r=8, t=8, b=8),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=AXIS, font=dict(color=INK, size=12)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text="",
                    font=dict(color=INK_2, size=11), bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(gridcolor=GRID, linecolor=AXIS, zeroline=False, tickcolor=AXIS, title_font=dict(color=INK_3)),
        yaxis=dict(gridcolor=GRID, linecolor="rgba(0,0,0,0)", zeroline=False, title_font=dict(color=INK_3)),
        barcornerradius=4,
        bargap=0.35,
    )
    return t


pio.templates["baladiya"] = _template()
pio.templates.default = "baladiya"

PLOTLY_CONFIG = {"displayModeBar": False, "responsive": True}


CSS = f"""
<style>
:root {{
  --page:{PAGE}; --surface:{SURFACE}; --surface-2:{SURFACE_2}; --border:{BORDER};
  --ink:{INK}; --ink-2:{INK_2}; --ink-3:{INK_3}; --navy:{NAVY}; --teal:{TEAL}; --gold:{GOLD};
  --shadow: 0 1px 2px rgba(23,50,77,.06), 0 4px 14px -6px rgba(23,50,77,.12);
}}
html, body, [class*="css"] {{ font-family: Inter, system-ui, -apple-system, "Segoe UI", "Noto Sans Arabic", sans-serif; }}
.stApp {{ background: var(--page); color: var(--ink); }}
[data-testid="stHeader"] {{ background: rgba(245,247,247,.92); backdrop-filter: blur(8px); border-bottom: 1px solid var(--border); }}
.block-container {{ padding-top: 2rem; padding-bottom: 3rem; max-width: 1400px; }}
[data-testid="stSidebar"] {{ background: var(--navy); border-right: 0; }}
[data-testid="stSidebar"] * {{ color: #E8EEF3; }}
[data-testid="stSidebar"] [data-baseweb="select"] *, [data-testid="stSidebar"] input {{ color: var(--ink) !important; }}
[data-testid="stSidebar"] button {{ background: rgba(255,255,255,.08) !important; border: 1px solid rgba(255,255,255,.18) !important; }}
[data-testid="stSidebar"] button:hover {{ border-color: var(--gold) !important; }}
h1, h2, h3 {{ letter-spacing: -0.01em; color: var(--navy); }}
[data-testid="stHeaderActionElements"], .bt-hero h1 a, .bt-login-hero h1 a {{ display: none !important; }}
[dir="rtl"], .bt-rtl {{ direction: rtl; text-align: right; }}

/* ---------- page header ---------- */
.bt-hero {{ border-radius: 14px; padding: 20px 24px 18px; background: var(--surface); border: 1px solid var(--border);
  border-left: 5px solid var(--teal); margin-bottom: 16px; box-shadow: var(--shadow); }}
.bt-hero .eyebrow {{ font-size: 11.5px; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; color: var(--teal); }}
.bt-hero h1 {{ font-size: 28px; line-height: 1.2; margin: 4px 0 4px; padding: 0; color: var(--navy); font-weight: 750; }}
.bt-hero h1 .grad {{ color: var(--teal); }}
.bt-hero p {{ color: var(--ink-2); margin: 0; max-width: 820px; font-size: 14.5px; }}
.bt-hero .ctx {{ float: right; text-align: right; font-size: 12px; color: var(--ink-3); line-height: 1.5; }}
.bt-hero .ctx b {{ color: var(--navy); }}
.bt-chips {{ display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }}
.bt-chip {{ display: inline-flex; align-items: center; gap: 7px; padding: 4px 11px; border-radius: 999px;
  background: var(--surface-2); border: 1px solid var(--border); color: var(--ink-2); font-size: 12.5px; }}
.bt-live {{ width: 8px; height: 8px; border-radius: 50%; background: {GOOD}; animation: btpulse 2s infinite; }}
.bt-live.off {{ background: {CRITICAL}; animation: none; }}
.bt-live.wait {{ background: {WARNING}; animation: none; }}

/* ---------- live panel (sidebar) ---------- */
.bt-livebox {{ background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.14); border-radius: 12px; padding: 10px 12px 6px; margin-top: 6px; }}
.bt-livebox .hd {{ display: flex; align-items: center; gap: 8px; font-size: 12.5px; font-weight: 600; margin-bottom: 4px; }}
.bt-livebox .hd small {{ margin-left: auto; opacity: .7; font-weight: 500; }}
.bt-livebox .bt-feed {{ padding: 7px 0; gap: 9px; align-items: flex-start; border-color: rgba(255,255,255,.1); }}
.bt-livebox .bt-dot {{ width: 24px; height: 24px; border-radius: 8px; font-size: 12px; }}
.bt-livebox .bt-feed .t {{ font-size: 12.5px; line-height: 1.3; color: #fff; }}
.bt-livebox .bt-feed .m {{ font-size: 11.5px; line-height: 1.3; opacity: .75; }}
.bt-livebox .quiet {{ opacity: .7; font-size: 12px; padding: 6px 0 8px; }}
.bt-new {{ animation: btarrive 2.4s ease-out; border-radius: 8px; }}
@keyframes btarrive {{ 0% {{ background: rgba(199,164,93,.35); }} 100% {{ background: transparent; }} }}
@keyframes btpulse {{ 0% {{ box-shadow: 0 0 0 0 rgba(39,134,92,.5); }} 70% {{ box-shadow: 0 0 0 8px rgba(39,134,92,0); }} 100% {{ box-shadow: 0 0 0 0 rgba(39,134,92,0); }} }}

/* ---------- KPI tiles ---------- */
.bt-kpis {{ display: grid; grid-template-columns: repeat(var(--n, 4), minmax(0, 1fr)); gap: 12px; margin: 4px 0 16px; }}
@media (max-width: 1200px) {{ .bt-kpis {{ grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); }} }}
.bt-kpi {{ position: relative; border-radius: 12px; padding: 14px 16px 12px; background: var(--surface);
  border: 1px solid var(--border); border-top: 3px solid var(--accent, var(--teal)); box-shadow: var(--shadow); overflow: hidden; }}
.bt-kpi .top {{ display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--ink-3); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; }}
.bt-kpi .ico {{ font-size: 13px; color: var(--accent, var(--teal)); }}
.bt-kpi .val {{ font-size: 25px; font-weight: 750; color: var(--navy); margin-top: 6px; line-height: 1.15; overflow-wrap: anywhere; }}
.bt-kpi .val small {{ font-size: 12px; color: var(--ink-3); font-weight: 600; margin-left: 4px; }}
.bt-kpi .sub {{ font-size: 12px; color: var(--ink-3); margin-top: 3px; }}
.bt-kpi svg.spark {{ width: 100%; height: 28px; margin-top: 6px; }}
.bt-meter {{ height: 6px; border-radius: 99px; background: var(--surface-2); margin-top: 8px; overflow: hidden; }}
.bt-meter > span {{ display: block; height: 100%; background: var(--accent, var(--teal)); border-radius: 99px; }}

/* ---------- sections, pills, cards ---------- */
.bt-section {{ display: flex; align-items: baseline; gap: 10px; margin: 18px 0 8px; flex-wrap: wrap; }}
.bt-section h3 {{ font-size: 17px; margin: 0; padding: 0; color: var(--navy); font-weight: 700; }}
.bt-section span {{ font-size: 12.5px; color: var(--ink-3); }}
.bt-pill {{ display: inline-flex; align-items: center; gap: 5px; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600;
  color: var(--c); background: color-mix(in srgb, var(--c) 12%, white); border: 1px solid color-mix(in srgb, var(--c) 35%, white); white-space: nowrap; }}
.bt-pill i {{ font-style: normal; }}
.bt-tag {{ display: inline-block; padding: 1px 8px; border-radius: 6px; font-size: 11.5px; background: var(--surface-2); color: var(--ink-2); border: 1px solid var(--border); }}
.bt-progress {{ height: 7px; border-radius: 99px; background: var(--surface-2); overflow: hidden; }}
.bt-progress > span {{ display: block; height: 100%; background: var(--teal); border-radius: 99px; }}
.bt-note {{ background: #FBF7EE; border: 1px solid #EADCB9; border-left: 4px solid var(--gold); border-radius: 10px; padding: 10px 14px; color: var(--ink-2); font-size: 13.5px; margin: 6px 0 10px; }}
.bt-note b {{ color: var(--navy); }}
.bt-empty {{ text-align: center; padding: 26px 16px; border: 1px dashed var(--border); border-radius: 12px; color: var(--ink-3); background: var(--surface); font-size: 13.5px; }}
.bt-empty .i {{ font-size: 24px; }}
.bt-empty .t {{ color: var(--navy); font-weight: 700; margin: 4px 0 2px; }}
.bt-feed {{ display: flex; gap: 12px; align-items: center; padding: 10px 0; border-bottom: 1px solid var(--border); }}
.bt-feed:last-child {{ border-bottom: 0; }}
.bt-feed .t {{ font-weight: 600; color: var(--ink); font-size: 13.5px; }}
.bt-feed .m {{ color: var(--ink-3); font-size: 12px; }}
.bt-dot {{ width: 30px; height: 30px; border-radius: 9px; display: flex; align-items: center; justify-content: center; color: #fff; font-size: 14px; flex: none; }}
.bt-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; margin-bottom: 10px; box-shadow: var(--shadow); }}
.bt-card .t {{ font-weight: 700; color: var(--navy); font-size: 15px; }}
.bt-card .m {{ color: var(--ink-3); font-size: 12.5px; margin-top: 2px; }}
.bt-card .d {{ color: var(--ink-2); font-size: 13.5px; margin-top: 8px; }}
.bt-row {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }}
.bt-mono {{ font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: 12px; overflow-wrap: anywhere; }}

/* ---------- stepper & timeline ---------- */
.bt-steps {{ display: flex; gap: 0; margin: 8px 0 14px; flex-wrap: wrap; }}
.bt-step {{ flex: 1; min-width: 110px; text-align: center; position: relative; padding-top: 2px; }}
.bt-step::before {{ content: ""; position: absolute; top: 16px; left: -50%; width: 100%; height: 2px; background: var(--line); }}
.bt-step:first-child::before {{ display: none; }}
.bt-step .n {{ position: relative; z-index: 1; width: 30px; height: 30px; border-radius: 50%; margin: 0 auto; display: flex; align-items: center; justify-content: center;
  background: var(--c); color: #fff; font-size: 13px; font-weight: 700; }}
.bt-step .l {{ font-size: 12.5px; font-weight: 600; color: var(--ink); margin-top: 6px; }}
.bt-step .s {{ font-size: 11.5px; color: var(--ink-3); }}
.bt-tl {{ border-left: 2px solid var(--border); margin-left: 12px; padding-left: 18px; }}
.bt-tl .it {{ position: relative; padding: 4px 0 12px; }}
.bt-tl .it::before {{ content: attr(data-icon); position: absolute; left: -31px; top: 3px; width: 22px; height: 22px; border-radius: 50%; background: var(--c);
  color: #fff; font-size: 11px; display: flex; align-items: center; justify-content: center; }}
.bt-tl .t {{ font-weight: 600; color: var(--ink); font-size: 13.5px; }}
.bt-tl .m {{ color: var(--ink-3); font-size: 12px; }}

/* ---------- sidebar brand & user ---------- */
.bt-brand {{ display: flex; align-items: center; gap: 10px; padding: 4px 0 12px; border-bottom: 1px solid rgba(255,255,255,.14); margin-bottom: 12px; }}
.bt-brand .logo, .bt-login-hero .logo {{ width: 40px; height: 40px; border-radius: 10px; background: var(--surface); color: var(--navy) !important;
  display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 19px; border: 2px solid var(--gold); flex: none; }}
.bt-brand .n {{ font-weight: 800; letter-spacing: .06em; font-size: 14px; color: #fff; }}
.bt-brand .s {{ font-size: 11.5px; opacity: .75; }}
.bt-user {{ background: rgba(255,255,255,.07); border: 1px solid rgba(255,255,255,.14); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }}
.bt-user .n {{ font-weight: 700; color: #fff; }}
.bt-user .m {{ font-size: 12px; opacity: .8; margin-top: 4px; line-height: 1.45; }}
.bt-user .bt-pill {{ background: rgba(255,255,255,.92); }}

/* ---------- landing / login ---------- */
.bt-login-hero {{ text-align: center; padding: 26px 16px 10px; }}
.bt-login-hero .logo {{ width: 64px; height: 64px; font-size: 30px; margin: 0 auto 10px; border-radius: 16px; background: var(--navy); color: #fff !important; }}
.bt-login-hero h1 {{ font-size: 34px; margin: 0; color: var(--navy); font-weight: 800; letter-spacing: .08em; }}
.bt-login-hero .tag {{ color: var(--teal); font-weight: 600; margin-top: 6px; font-size: 15.5px; }}
.bt-login-hero p {{ color: var(--ink-2); margin: 8px auto 0; max-width: 680px; }}
.bt-features {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; max-width: 720px; margin: 18px auto 4px; }}
@media (max-width: 760px) {{ .bt-features {{ grid-template-columns: 1fr; }} }}
.bt-features div {{ border-radius: 12px; padding: 12px; background: var(--surface); border: 1px solid var(--border); color: var(--ink-2); font-size: 12.5px; text-align: center; box-shadow: var(--shadow); }}
.bt-features b {{ display: block; color: var(--navy); font-size: 15px; margin-bottom: 2px; }}
.bt-login-side {{ text-align: start; padding: 18px 4px 6px; }}
.bt-login-side .logo {{ margin: 0 0 10px; }}
.bt-login-side h1 {{ font-size: 30px; }}
.bt-login-side p {{ margin: 8px 0 0; }}
.bt-login-side .bt-features {{ grid-template-columns: 1fr; max-width: 460px; margin: 16px 0 4px; }}
.bt-login-side .bt-features div {{ text-align: start; padding: 10px 12px; }}

/* streamlit widgets polish */
div[data-testid="stForm"] {{ border-radius: 12px; border: 1px solid var(--border); background: var(--surface); box-shadow: var(--shadow); }}
[data-testid="stDataFrame"] {{ border-radius: 10px; overflow: hidden; }}
button[kind="primary"], button[kind="primaryFormSubmit"] {{ background: var(--teal) !important; border: 0 !important; font-weight: 700 !important; color: #fff !important; }}
button[kind="primary"]:hover, button[kind="primaryFormSubmit"]:hover {{ background: #18625F !important; }}
</style>
"""


def inject_css(rtl=False):
    st.markdown(CSS, unsafe_allow_html=True)
    if rtl:
        st.markdown("<style>.block-container{direction:rtl;text-align:right}</style>", unsafe_allow_html=True)
