"""Standings progression charts: teammates must be told apart without
colour (they share it), and the legend/axes fit the season."""

import pandas as pd

from charts.season_charts import points_accumulation_chart, position_progression_chart
from config import TEAM_COLORS


def _season() -> pd.DataFrame:
    rows = []
    for rnd in (1, 2, 3):
        for pos, (code, cid, name) in enumerate([
            ("ANT", "mercedes", "Mercedes"), ("RUS", "mercedes", "Mercedes"),
            ("LAW", "rb", "RB F1 Team"), ("LIN", "rb", "RB F1 Team"), ("TSU", "rb", "RB F1 Team"),
        ], start=1):
            rows.append({"round": rnd, "code": code, "family_name": code.title(), "position": pos,
                         "points": 10.0 * rnd / pos, "constructor_id": cid, "constructor_name": name})
    return pd.DataFrame(rows)


def test_teammates_share_colour_but_not_line_style():
    for fig in (position_progression_chart(_season()), points_accumulation_chart(_season())):
        traces = {t.name: t for t in fig.data}
        assert traces["ANT"].line.color == traces["RUS"].line.color == TEAM_COLORS["mercedes"]
        styles = [(traces[d].line.dash, traces[d].marker.symbol) for d in ("LAW", "LIN", "TSU")]
        assert len(set(styles)) == 3


def test_team_names_and_axes():
    fig = position_progression_chart(_season())
    assert {t.legendgrouptitle.text for t in fig.data} == {"Mercedes", "RB"}
    assert list(fig.layout.xaxis.range) == [0.5, 3.5]
    assert list(fig.layout.yaxis.range) == [5.5, 0.5]                # P1 at the top, no empty rows
    # Pinned to the figure's bottom with room reserved above it: placed as a
    # fraction of the plot, it moved with the plot's height and hit the axis title.
    assert (fig.layout.legend.yref, fig.layout.legend.yanchor, fig.layout.legend.y) == ("container", "bottom", 0)
    assert fig.layout.margin.b >= 250


def _lab(hex_colour: str) -> tuple[float, float, float]:
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(int(hex_colour[i:i + 2], 16) / 255) for i in (1, 3, 5))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def test_current_team_colours_are_distinct():
    # The feed's Ferrari/Audi reds were dE 4 apart and Haas/Cadillac greys dE 6.
    current = ["red_bull", "ferrari", "mercedes", "mclaren", "aston_martin", "alpine",
               "williams", "haas", "rb", "audi", "cadillac"]
    labs = {t: _lab(TEAM_COLORS[t]) for t in current}
    closest = min(
        (sum((p - q) ** 2 for p, q in zip(labs[a], labs[b])) ** 0.5, a, b)
        for i, a in enumerate(current) for b in current[i + 1:]
    )
    assert closest[0] >= 20, closest
