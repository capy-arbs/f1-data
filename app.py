"""F1 Analytics Dashboard — entry point and navigation."""

import streamlit as st

from db.schema import init_db
from theme import root_css

st.set_page_config(
    page_title="Box-Box",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Idempotent — only runs DDL on first launch.
init_db()

# Pitwall theme: Box-Box Live's design tokens (theme.py, from
# live_web/src/tokens.css) layered on the config.toml palette. Hides
# Streamlit's auto-nav (we render our own), tightens the sidebar, and gives
# headings and metrics the timing-board look (uppercase labels, mono figures,
# red rule under page titles).
_CSS = """
/* --- Sidebar: hide auto-nav, narrow width, flatten expander chrome --- */
[data-testid="stSidebarNav"] { display: none !important; }
section[data-testid="stSidebar"] {
    width: 15rem !important;
    min-width: 15rem !important;
    max-width: 15rem !important;
    background: linear-gradient(180deg, var(--surface) 0%, var(--bg) 100%);
    border-right: 1px solid var(--line);
}
section[data-testid="stSidebar"] > div:first-child { width: 15rem !important; }
section[data-testid="stSidebar"] [data-testid="stExpander"] {
    border: none;
    margin-bottom: 0 !important;
}
section[data-testid="stSidebar"] [data-testid="stExpander"] details {
    border: none !important;
    box-shadow: none !important;
    background: transparent !important;
}
section[data-testid="stSidebar"] [data-testid="stExpander"] summary {
    font-size: 0.75rem !important;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    color: var(--text-muted);
    font-weight: 600;
    padding-top: 0.125rem !important;
    padding-bottom: 0.125rem !important;
}
section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
    gap: 0.25rem !important;
}
section[data-testid="stSidebar"] a[data-testid="stPageLink"] {
    font-size: 0.875rem !important;
    padding: var(--space-1) var(--space-2) !important;
    border-radius: var(--radius) !important;
}
a:focus-visible, button:focus-visible, summary:focus-visible,
section[data-testid="stSidebar"] a[data-testid="stPageLink"]:focus-visible {
    outline: 0.125rem solid var(--red-text) !important;
    outline-offset: 0.125rem;
}

/* --- Headings: same uppercase section style as Box-Box Live --- */
h1, h2, h3 { font-weight: 700; }
h1 {
    text-transform: uppercase;
    letter-spacing: 0.02em;
    border-bottom: 0.125rem solid var(--red);
    padding-bottom: var(--space-2);
    margin-bottom: var(--space-4) !important;
}
h2 {
    text-transform: uppercase;
    font-size: 1.15rem !important;
    letter-spacing: 0.04em;
    color: var(--text);
    margin-top: var(--space-6) !important;
}
h3 {
    text-transform: uppercase;
    font-size: 0.875rem !important;
    letter-spacing: 0.1em;
    color: var(--text-muted);
}

/* --- Metric cards: surface card, small-caps label, monospace figure --- */
[data-testid="stMetric"] {
    container-type: inline-size;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: var(--space-3) var(--space-4);
}
[data-testid="stMetricValue"] {
    font-family: var(--font-mono) !important;
    font-variant-numeric: tabular-nums;
    font-size: clamp(1rem, 12cqi, 1.375rem) !important;
    font-weight: 600;
    color: var(--text);
}
/* Head-to-head values ("121.0 vs 45.0") are wider than six cards allow: wrap, don't clip. */
[data-testid="stMetricValue"] .stMarkdownEllipsis, [data-testid="stMetricValue"] p,
[data-testid="stMetricLabel"] .stMarkdownEllipsis, [data-testid="stMetricLabel"] p {
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: clip !important;
}
[data-testid="stMetricLabel"] {
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-size: clamp(0.6875rem, 9cqi, 0.75rem) !important;
    color: var(--text-muted) !important;
}
[data-testid="stMetricLabel"] * { word-break: normal !important; overflow-wrap: normal !important; }

/* --- Buttons: filled F1 red --- */
.stButton > button[kind="primary"] {
    background: var(--red);
    border: none;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
}
.stButton > button[kind="primary"]:hover { background: #b30500; }

/* --- Captions: muted, at full opacity (Streamlit's 0.6 failed AA) --- */
.stCaption, [data-testid="stCaptionContainer"] {
    color: var(--text-muted) !important;
    opacity: 1 !important;
    font-size: 0.8125rem !important;
}

/* --- Slider values: brand red is a fill colour, too dark for text --- */
[data-testid="stSliderThumbValue"], [data-testid="stSliderTickBarMin"],
[data-testid="stSliderTickBarMax"] { color: var(--red-text) !important; }
"""

st.markdown(f"<style>{root_css()}{_CSS}</style>", unsafe_allow_html=True)


# Plotly always-visible modebar — patches st.plotly_chart so every chart
# call gets a consistent toolbar (with the reset-axes button visible) and
# Plotly's logo dropped. Avoids touching 37 individual call sites.
_original_plotly_chart = st.plotly_chart


def _plotly_chart_with_modebar(*args, **kwargs):
    config = dict(kwargs.get("config") or {})
    config.setdefault("displaylogo", False)
    config.setdefault("displayModeBar", True)
    kwargs["config"] = config
    return _original_plotly_chart(*args, **kwargs)


st.plotly_chart = _plotly_chart_with_modebar


# -- Page registry ---------------------------------------------------------
# Each page is created once and used twice: once in the navigation dict
# (which handles routing) and once via st.page_link in our custom sidebar.

# Live Session is the default landing page: Box-Box Live (live/, its own
# service) embedded by pages/20_Live.py.
live_race_page = st.Page("pages/20_Live.py", title="Live Session", default=True)

# Each tuple: (group_label, [page, ...])
GROUPS: list[tuple[str, list[st.Page]]] = [
    ("Live", [
        live_race_page,
    ]),
    ("This Season", [
        st.Page("pages/1_Season_Tracker.py", title="Standings"),
        st.Page("pages/9_Race_Calendar.py", title="Race Calendar"),
        st.Page("pages/2_Race_Breakdown.py", title="Race Breakdown"),
        st.Page("pages/11_Sprint_Analysis.py", title="Sprint Analysis"),
        st.Page("pages/16_Championship_Momentum.py", title="Championship Momentum"),
    ]),
    ("Drivers", [
        st.Page("pages/6_Driver_Profiles.py", title="Driver Profiles"),
        st.Page("pages/3_Head_to_Head.py", title="Head-to-Head"),
    ]),
    ("Circuits", [
        st.Page("pages/5_Circuit_Map.py", title="Circuit Map"),
    ]),
    ("Play", [
        st.Page("pages/8_What_If.py", title="What-If Simulator"),
    ]),
    ("Records & History", [
        st.Page("pages/18_Driver_Profiles_Historical.py", title="Historical Driver Profiles"),
        st.Page("pages/19_Head_to_Head_Historical.py", title="Historical Head-to-Head"),
        st.Page("pages/4_Historical.py", title="Era Comparison"),
        st.Page("pages/15_Pit_Stop_Records.py", title="Pit Stop Records"),
        st.Page("pages/17_Lap_Time_Evolution.py", title="Lap Time Evolution"),
    ]),
    ("Settings", [
        st.Page("pages/0_Load_Data.py", title="Load Data"),
    ]),
]

# Flatten for st.navigation — it just needs the registry, position="hidden"
# means it handles routing without rendering anything.
nav_dict: dict[str, list[st.Page]] = {label: pages for label, pages in GROUPS}

current = st.navigation(nav_dict, position="hidden")


# -- Custom sidebar (collapsed groups by default) --------------------------
with st.sidebar:
    for group_label, pages in GROUPS:
        # Auto-expand the group containing the current page, so the user
        # always sees where they are without losing context.
        # Compare by title rather than url_path — Streamlit 1.57+ has a
        # bug where url_path raises AttributeError on non-default pages
        # (its own property accesses a private attr that no longer exists).
        # Titles are unique across our GROUPS so this is equivalent.
        contains_current = any(p.title == current.title for p in pages)
        with st.expander(group_label, expanded=contains_current):
            for page in pages:
                st.page_link(page)


# Run the routed page
current.run()
