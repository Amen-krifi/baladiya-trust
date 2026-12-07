"""Design tokens, global CSS and the Plotly template for the dashboard.

Chart colors follow the data-viz method: the categorical slots are the validated
dark-mode palette (checked against our navy surface #131a2b: CVD dE >= 10.1,
normal-vision dE >= 21.1, all >= 3:1 contrast). Geo statuses use a 3-color set
validated for all-pairs use on maps. Status colors always ship with an icon + label.
"""

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# ---- surfaces & ink --------------------------------------------------------
PAGE = "#0a0f1e"
SURFACE = "#131a2b"
SURFACE_2 = "#1a2338"
BORDER = "rgba(255,255,255,0.08)"
INK = "#eef1f7"
INK_2 = "#98a2b8"
INK_3 = "#6b7590"
GRID = "#222c44"
AXIS = "#3a4663"
NEUTRAL = "#2f3a55"  # "free / nothing" segments
TUNISIA_RED = "#e70013"

# ---- data colors -------------------------------------------------------------
SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = SERIES

GEO_COLORS = {"GEO_VERIFIED": AQUA, "GEO_UNCERTAIN": VIOLET, "GEO_OUTSIDE_RADIUS": ORANGE}
GEO_ICONS = {"GEO_VERIFIED": "✓", "GEO_UNCERTAIN": "?", "GEO_OUTSIDE_RADIUS": "▲", "GEO_INVALID": "✕"}

# Reserved status palette (never used for series).
GOOD, WARNING, SERIOUS, CRITICAL = "#0aac23", "#fbb315", "#f18a59", "#dc3c3d"
INFO = "#5b9cf0"

# Sequential blue ramp (ordinal steps that stay visible on the dark surface).
BLUE_RAMP = ["#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7"]


def kind_color(kind):
    return {"good": GOOD, "warning": WARNING, "serious": SERIOUS, "critical": CRITICAL,
            "info": INFO, "neutral": INK_3, "violet": VIOLET, "aqua": AQUA}.get(kind, INK_3)


def _template():
    t = go.layout.Template()
    t.layout = go.Layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, system-ui, -apple-system, 'Segoe UI', sans-serif", color=INK_2, size=12),
        colorway=SERIES,
        margin=dict(l=8, r=8, t=8, b=8),
        hoverlabel=dict(bgcolor=SURFACE_2, bordercolor=AXIS, font=dict(color=INK, size=12)),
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
  --ink:{INK}; --ink-2:{INK_2}; --ink-3:{INK_3};
  --aqua:{AQUA}; --blue:{BLUE}; --violet:{VIOLET}; --red:{TUNISIA_RED};
}}
html, body, [class*="css"] {{ font-family: Inter, system-ui, -apple-system, "Segoe UI", sans-serif; }}
.stApp {{
  background:
    radial-gradient(1100px 600px at 85% -10%, rgba(51,140,237,0.16), transparent 60%),
    radial-gradient(900px 500px at -10% 10%, rgba(0,168,136,0.12), transparent 55%),
    radial-gradient(700px 500px at 50% 120%, rgba(152,135,239,0.10), transparent 60%),
    var(--page);
}}
[data-testid="stHeader"] {{ background: rgba(10,15,30,0.82); backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border); }}
.block-container {{ padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1400px; }}
[data-testid="stSidebar"] {{
  background: linear-gradient(180deg, #0d1426 0%, #0a0f1e 100%);
  border-right: 1px solid var(--border);
}}
h1, h2, h3 {{ letter-spacing: -0.02em; }}
[data-testid="stHeaderActionElements"], .bt-hero h1 a, .bt-login-hero h1 a {{ display: none !important; }}

/* ---------- hero ---------- */
.bt-hero {{
  position: relative; overflow: hidden; border-radius: 22px; padding: 28px 30px 24px;
  background:
    linear-gradient(135deg, rgba(0,168,136,0.22) 0%, rgba(51,140,237,0.18) 45%, rgba(152,135,239,0.22) 100%),
    var(--surface);
  border: 1px solid rgba(255,255,255,0.10); margin-bottom: 18px;
  box-shadow: 0 20px 60px -30px rgba(51,140,237,0.55);
}}
.bt-hero::after {{
  content: ""; position: absolute; inset: 0; pointer-events: none; opacity: .35;
  background-image:
    linear-gradient(rgba(255,255,255,0.05) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,0.05) 1px, transparent 1px);
  background-size: 28px 28px;
  mask-image: linear-gradient(90deg, transparent 0%, black 60%);
}}
.bt-hero .eyebrow {{ font-size: 12px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase; color: var(--ink-2); }}
.bt-hero h1 {{ font-size: 34px; line-height: 1.1; margin: 6px 0 6px; padding: 0; color: var(--ink); font-weight: 750; }}
.bt-hero h1 .grad {{ background: linear-gradient(90deg, #5ce1c3, #6aabf1 50%, #b9adf6); -webkit-background-clip: text; background-clip: text; color: transparent; }}
.bt-hero p {{ color: var(--ink-2); margin: 0; max-width: 760px; font-size: 15px; }}
.bt-chips {{ display: flex; gap: 8px; flex-wrap: wrap; margin-top: 16px; position: relative; z-index: 1; }}
.bt-chip {{
  display: inline-flex; align-items: center; gap: 7px; padding: 5px 12px; border-radius: 999px;
  background: rgba(10,15,30,0.55); border: 1px solid rgba(255,255,255,0.12); color: var(--ink); font-size: 12.5px;
  backdrop-filter: blur(6px);
}}
.bt-live {{ width: 8px; height: 8px; border-radius: 50%; background: {GOOD}; box-shadow: 0 0 0 0 rgba(10,172,35,.7); animation: btpulse 1.8s infinite; }}
.bt-live.off {{ background: {CRITICAL}; animation: none; }}
.bt-live.wait {{ background: {WARNING}; animation: none; }}

/* ---------- live panel (sidebar) ---------- */
.bt-livebox {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 10px 12px 6px; margin-top: 6px; }}
.bt-livebox .hd {{ display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--ink-2); font-weight: 600; margin-bottom: 4px; }}
.bt-livebox .hd small {{ margin-left: auto; color: var(--ink-3); font-weight: 500; }}
.bt-livebox .bt-feed {{ padding: 7px 0; gap: 9px; align-items: flex-start; }}
.bt-livebox .bt-dot {{ width: 24px; height: 24px; border-radius: 8px; font-size: 12px; }}
.bt-livebox .bt-feed .t {{ font-size: 12.5px; line-height: 1.3; }}
.bt-livebox .bt-feed .m {{ font-size: 11.5px; line-height: 1.3; }}
.bt-livebox .quiet {{ color: var(--ink-3); font-size: 12px; padding: 6px 0 8px; }}
.bt-new {{ animation: btarrive 2.4s ease-out; border-radius: 8px; }}
@keyframes btarrive {{ 0% {{ background: rgba(51,140,237,.28); transform: translateX(-4px); }} 100% {{ background: transparent; transform: none; }} }}
@keyframes btpulse {{ 0% {{ box-shadow: 0 0 0 0 rgba(10,172,35,.6); }} 70% {{ box-shadow: 0 0 0 9px rgba(10,172,35,0); }} 100% {{ box-shadow: 0 0 0 0 rgba(10,172,35,0); }} }}

/* ---------- KPI tiles ---------- */
.bt-kpis {{ display: grid; grid-template-columns: repeat(var(--n, 4), minmax(0, 1fr)); gap: 12px; margin: 4px 0 18px; }}
@media (max-width: 1100px) {{ .bt-kpis {{ grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); }} }}
.bt-kpi {{
  position: relative; border-radius: 18px; padding: 16px 18px 14px; background: var(--surface);
  border: 1px solid var(--border); overflow: hidden; transition: transform .15s ease, border-color .15s ease;
}}
.bt-kpi:hover {{ transform: translateY(-2px); border-color: rgba(255,255,255,0.16); }}
.bt-kpi::before {{ content: ""; position: absolute; left: 0; top: 0; right: 0; height: 3px; background: var(--accent); opacity: .9; }}
.bt-kpi::after {{ content: ""; position: absolute; right: -40px; top: -40px; width: 120px; height: 120px; border-radius: 50%;
  background: radial-gradient(circle, var(--accent) 0%, transparent 70%); opacity: .14; }}
.bt-kpi .top {{ display: flex; align-items: center; gap: 10px; color: var(--ink-2); font-size: 12.5px; font-weight: 600; }}
.bt-kpi .ico {{ width: 28px; height: 28px; border-radius: 9px; display: grid; place-items: center; font-size: 15px;
  background: color-mix(in srgb, var(--accent) 22%, transparent); color: var(--ink); }}
.bt-kpi .val {{ font-size: 30px; font-weight: 750; color: var(--ink); margin-top: 10px; letter-spacing: -0.02em; line-height: 1; }}
.bt-kpi .val small {{ font-size: 14px; color: var(--ink-2); font-weight: 600; margin-left: 4px; }}
.bt-kpi .sub {{ color: var(--ink-3); font-size: 12px; margin-top: 7px; }}
.bt-kpi svg.spark {{ position: absolute; right: 14px; bottom: 12px; width: 92px; height: 30px; }}
.bt-meter {{ height: 6px; border-radius: 99px; background: rgba(255,255,255,0.07); margin-top: 10px; overflow: hidden; }}
.bt-meter > span {{ display: block; height: 100%; border-radius: 99px; background: var(--accent); }}

/* ---------- cards & sections ---------- */
.bt-section {{ display: flex; align-items: baseline; gap: 10px; margin: 22px 0 10px; }}
.bt-section h3 {{ margin: 0; padding: 0; font-size: 18px; color: var(--ink); font-weight: 700; }}
.bt-section span {{ color: var(--ink-3); font-size: 13px; }}
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {{ border-radius: 18px; }}
div[data-testid="stVerticalBlockBorderWrapper"] {{ background: rgba(19,26,43,0.72); border-color: var(--border) !important; }}
.bt-card {{ border-radius: 16px; background: var(--surface); border: 1px solid var(--border); padding: 14px 16px; margin-bottom: 10px; }}
.bt-card .t {{ color: var(--ink); font-weight: 650; font-size: 14.5px; }}
.bt-card .m {{ color: var(--ink-3); font-size: 12.5px; margin-top: 3px; }}
.bt-card .d {{ color: var(--ink-2); font-size: 13.5px; margin-top: 8px; line-height: 1.45; }}
.bt-row {{ display: flex; align-items: center; gap: 10px; justify-content: space-between; }}
.bt-feed {{ display: flex; align-items: center; gap: 12px; padding: 10px 4px; border-bottom: 1px solid var(--border); }}
.bt-feed:last-child {{ border-bottom: 0; }}
.bt-dot {{ width: 30px; height: 30px; border-radius: 10px; display: grid; place-items: center; font-size: 13px; font-weight: 800; color: #0b0b0b; flex: none; }}
.bt-feed .t {{ color: var(--ink); font-size: 13.5px; font-weight: 600; }}
.bt-feed .m {{ color: var(--ink-3); font-size: 12px; }}

/* ---------- pills ---------- */
.bt-pill {{
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px;
  font-size: 11.5px; font-weight: 650; letter-spacing: .02em; white-space: nowrap;
  color: var(--ink); background: color-mix(in srgb, var(--c) 18%, transparent);
  border: 1px solid color-mix(in srgb, var(--c) 45%, transparent);
}}
.bt-pill i {{ font-style: normal; color: var(--c); font-weight: 800; }}
.bt-tag {{ display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; letter-spacing: .04em;
  background: rgba(255,255,255,0.06); color: var(--ink-2); border: 1px solid var(--border); }}
.bt-mono {{ font-family: "JetBrains Mono", ui-monospace, "Cascadia Code", Consolas, monospace; font-size: 12.5px; color: #b9c6e4; }}

/* ---------- progress & steppers ---------- */
.bt-progress {{ height: 8px; border-radius: 99px; background: rgba(255,255,255,0.07); overflow: hidden; }}
.bt-progress > span {{ display: block; height: 100%; border-radius: 99px; background: linear-gradient(90deg, {AQUA}, {BLUE}); }}
.bt-steps {{ display: flex; gap: 0; margin: 8px 0 4px; }}
.bt-step {{ flex: 1; position: relative; padding-top: 34px; text-align: center; }}
.bt-step::before {{ content: ""; position: absolute; top: 13px; left: -50%; right: 50%; height: 3px; background: var(--line, rgba(255,255,255,0.1)); }}
.bt-step:first-child::before {{ display: none; }}
.bt-step .n {{ position: absolute; top: 0; left: 50%; transform: translateX(-50%); width: 28px; height: 28px; border-radius: 50%;
  display: grid; place-items: center; font-weight: 800; font-size: 13px; color: #0b0b0b; background: var(--c); box-shadow: 0 0 0 4px rgba(10,15,30,0.9); }}
.bt-step .l {{ color: var(--ink); font-size: 13px; font-weight: 600; }}
.bt-step .s {{ color: var(--ink-3); font-size: 11.5px; margin-top: 2px; }}

/* ---------- timeline (agent steps) ---------- */
.bt-tl {{ position: relative; margin: 6px 0 0 6px; padding-left: 26px; border-left: 2px solid rgba(255,255,255,0.08); }}
.bt-tl .it {{ position: relative; padding: 2px 0 16px; }}
.bt-tl .it::before {{ content: attr(data-icon); position: absolute; left: -38px; top: 0; width: 22px; height: 22px; border-radius: 50%;
  display: grid; place-items: center; font-size: 11px; font-weight: 900; color: #0b0b0b; background: var(--c); box-shadow: 0 0 0 4px var(--page); }}
.bt-tl .t {{ color: var(--ink); font-weight: 650; font-size: 14px; }}
.bt-tl .m {{ color: var(--ink-3); font-size: 12.5px; }}

/* ---------- callouts & empty states ---------- */
.bt-note {{ border-radius: 14px; padding: 12px 14px; background: rgba(91,156,240,0.08); border: 1px solid rgba(91,156,240,0.28);
  color: var(--ink-2); font-size: 13.5px; }}
.bt-note b {{ color: var(--ink); }}
.bt-empty {{ text-align: center; padding: 34px 16px; border-radius: 16px; border: 1px dashed rgba(255,255,255,0.14); color: var(--ink-3); }}
.bt-empty .i {{ font-size: 30px; }}
.bt-empty .t {{ color: var(--ink); font-weight: 650; margin-top: 6px; }}

/* ---------- sidebar brand & user ---------- */
.bt-brand {{ display: flex; align-items: center; gap: 10px; padding: 4px 2px 14px; }}
.bt-brand .logo {{ width: 38px; height: 38px; border-radius: 12px; display: grid; place-items: center; position: relative;
  background: linear-gradient(135deg, {AQUA}, {BLUE} 55%, {VIOLET}); font-weight: 900; color: white; font-size: 18px; }}
.bt-brand .logo::after {{ content: ""; position: absolute; right: -3px; top: -3px; width: 11px; height: 11px; border-radius: 50%;
  background: {TUNISIA_RED}; box-shadow: 0 0 0 3px #0d1426; }}
.bt-brand .n {{ color: var(--ink); font-weight: 800; font-size: 16px; letter-spacing: -0.01em; }}
.bt-brand .s {{ color: var(--ink-3); font-size: 11.5px; }}
.bt-user {{ border-radius: 14px; padding: 10px 12px; background: rgba(255,255,255,0.04); border: 1px solid var(--border); margin-bottom: 10px; }}
.bt-user .n {{ color: var(--ink); font-weight: 650; font-size: 14px; }}

/* ---------- login ---------- */
.bt-login-hero {{ text-align: center; margin: 4vh auto 18px; max-width: 560px; }}
.bt-login-hero .logo {{ width: 64px; height: 64px; margin: 0 auto 14px; border-radius: 20px; display: grid; place-items: center; position: relative;
  background: linear-gradient(135deg, {AQUA}, {BLUE} 55%, {VIOLET}); font-weight: 900; color: white; font-size: 30px;
  box-shadow: 0 20px 50px -18px rgba(51,140,237,.8); }}
.bt-login-hero .logo::after {{ content: ""; position: absolute; right: -4px; top: -4px; width: 16px; height: 16px; border-radius: 50%; background: {TUNISIA_RED}; box-shadow: 0 0 0 4px var(--page); }}
.bt-login-hero h1 {{ font-size: 38px; margin: 0; color: var(--ink); font-weight: 800; letter-spacing: -0.03em; }}
.bt-login-hero p {{ color: var(--ink-2); margin-top: 8px; }}
.bt-features {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; max-width: 560px; margin: 18px auto 0; }}
.bt-features div {{ border-radius: 14px; padding: 12px; background: rgba(255,255,255,0.03); border: 1px solid var(--border);
  color: var(--ink-2); font-size: 12.5px; text-align: center; }}
.bt-features b {{ display: block; color: var(--ink); font-size: 18px; margin-bottom: 2px; }}

/* streamlit widgets polish */
div[data-testid="stForm"] {{ border-radius: 18px; border: 1px solid var(--border); background: rgba(19,26,43,0.8); }}
[data-testid="stDataFrame"] {{ border-radius: 14px; overflow: hidden; }}
button[kind="primary"] {{ background: linear-gradient(90deg, #00a888, #338ced) !important; border: 0 !important; font-weight: 700 !important; }}
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)
