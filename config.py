"""Central configuration for the F1 Analytics Dashboard."""

import os

import theme

# API
API_BASE_URL = "https://api.jolpi.ca/ergast/f1"
API_RATE_LIMIT_DELAY = 0.5  # seconds between API calls

# Database
DB_PATH = os.path.join(os.path.dirname(__file__), "f1_data.db")

# Historical F1 point systems
POINT_SYSTEMS = {
    "2010-present": {1: 25, 2: 18, 3: 15, 4: 12, 5: 10, 6: 8, 7: 6, 8: 4, 9: 2, 10: 1},
    "2003-2009": {1: 10, 2: 8, 3: 6, 4: 5, 5: 4, 6: 3, 7: 2, 8: 1},
    "1991-2002": {1: 10, 2: 6, 3: 4, 4: 3, 5: 2, 6: 1},
    "1961-1990": {1: 9, 2: 6, 3: 4, 4: 3, 5: 2, 6: 1},
    "1950-1960": {1: 8, 2: 6, 3: 4, 4: 3, 5: 2},
}

# Team colors — current + historical constructors
TEAM_COLORS = {
    # Current grid: F1's 2026 timing-feed colours (what Box-Box Live and the
    # broadcast use), except where two teams were near-identical. Audi (feed
    # #F50537, vs Ferrari #ED1131), Cadillac (feed #909090, vs Haas #9C9FA2)
    # and Racing Bulls (feed #6C98FF, vs Red Bull #4781D7) are moved to a
    # livery shade so every pair is at least CIELAB dE 21 apart and all clear
    # 3:1 on the page background.
    "red_bull": "#4781D7",
    "ferrari": "#ED1131",
    "mercedes": "#00D7B6",
    "mclaren": "#F47600",
    "aston_martin": "#229971",
    "alpine": "#00A1E8",
    "williams": "#1868DB",
    "haas": "#9C9FA2",
    "rb": "#B9CCFF",
    "audi": "#FF5C8A",
    "cadillac": "#E8E8E8",
    "sauber": "#52E252",
    # Recent / rebranded
    "alphatauri": "#4E7C9B",
    "alfa": "#B12025",
    "renault": "#FFF500",
    "racing_point": "#F596C8",
    "force_india": "#FF80C7",
    "toro_rosso": "#469BFF",
    # Classic teams
    "lotus_f1": "#FFB800",
    "brawn": "#C8FF00",
    "jordan": "#F5D000",
    "benetton": "#00B050",
    "tyrrell": "#0048BA",
    "brabham": "#00A550",
    "minardi": "#FFD700",
    "jaguar": "#006400",
    "toyota": "#CC0000",
    "bmw_sauber": "#0066CC",
    "honda": "#FFFFFF",
    "manor": "#E2001A",
    "marussia": "#6E0000",
    "caterham": "#005030",
    "hrt": "#968C6D",
    "lotus_racing": "#DAA520",
    "virgin": "#CC0000",
}

# Plotly template and design tokens, shared with Box-Box Live (theme.py).
PLOTLY_TEMPLATE = theme.PLOTLY_TEMPLATE
TOKENS = theme.TOKENS

# Semantic chart colours (gained / lost / unchanged) — used by delta charts so
# the green/red meaning is defined once rather than hard-coded per call site.
COLOR_POSITIVE = TOKENS["green"]
COLOR_NEGATIVE = TOKENS["loss"]
COLOR_NEUTRAL = TOKENS["text-muted"]
COLOR_ACCENT = TOKENS["red"]
