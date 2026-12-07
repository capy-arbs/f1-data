"""Plotly charts for the Race Breakdown page."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import (
    COLOR_NEGATIVE,
    COLOR_NEUTRAL,
    COLOR_POSITIVE,
    PLOTLY_TEMPLATE,
    TEAM_COLORS,
    TOKENS,
)
from labels import driver_codes


def _team_color(constructor_id: str) -> str:
    return TEAM_COLORS.get(constructor_id, "#AAAAAA")


def grid_vs_finish_chart(df: pd.DataFrame) -> go.Figure:
    """Dumbbell chart of grid slot to finish, one row per car, P1 at the top.

    Cars without a classified finish (retired, disqualified, too far behind)
    end in an NC column past the last grid slot, and pit-lane starts (grid 0)
    begin in a PIT column. Withdrawn entries never started, so they are left out.
    """
    if df.empty:
        return go.Figure()

    df = df[df["position_text"] != "W"].copy()
    df["driver"] = driver_codes(df)
    repeated = df["driver"].duplicated(keep=False)
    df.loc[repeated, "driver"] = df["driver"] + " #" + df["number"].astype(str)

    slots = int(max(df["grid"].max(), df["position"].max(), len(df)))
    pit_x, out_x = slots + 1, slots + 2
    df["start_x"] = df["grid"].where(df["grid"] > 0, pit_x)
    df["end_x"] = df["position"].fillna(out_x)
    df = df.sort_values(["end_x", "start_x"])

    fig = go.Figure()
    for _, row in df.iterrows():
        start, end = row["start_x"], row["end_x"]
        start_label = "pit lane" if start == pit_x else f"P{int(start)}"
        if pd.isna(row["position"]):
            end_label = "DSQ" if row["position_text"] == "D" else f"NC ({row['status']})"
            color = COLOR_NEUTRAL
        else:
            end_label = f"P{int(end)}"
            color = COLOR_POSITIVE if end < start else COLOR_NEGATIVE if end > start else COLOR_NEUTRAL
        fig.add_trace(go.Scatter(
            x=[start, end],
            y=[row["driver"], row["driver"]],
            mode="lines+markers",
            line=dict(color=color, width=2),
            marker=dict(size=10, symbol=["circle", "x" if pd.isna(row["position"]) else "circle"]),
            showlegend=False,
            hovertemplate=f"{row['driver']}: {start_label} → {end_label}<extra></extra>",
        ))

    tickvals = list(range(1, slots + 1))
    ticktext = [str(t) for t in tickvals]
    for x, label in ((pit_x, "PIT"), (out_x, "NC")):
        if ((df["start_x"] == x) | (df["end_x"] == x)).any():
            tickvals.append(x)
            ticktext.append(label)
    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        xaxis_title="Position",
        xaxis=dict(
            tickvals=tickvals,
            ticktext=ticktext,
            autorange="reversed",
        ),
        yaxis=dict(categoryorder="array", categoryarray=df["driver"].tolist(), autorange="reversed"),
        height=max(400, len(df) * 28),
        margin=dict(l=100),
    )
    return fig


def _laptime_to_seconds(t) -> float | None:
    """Parse "M:SS.mmm" lap-time strings into seconds. Returns None on parse failure."""
    if pd.isna(t):
        return None
    try:
        mins, rest = str(t).split(":", 1)
        return int(mins) * 60 + float(rest)
    except (ValueError, AttributeError):
        return None


def fastest_laps_chart(df: pd.DataFrame) -> go.Figure:
    """Gap-to-fastest visualization: each driver as a horizontal bar showing
    how far behind the session's fastest lap they were, in seconds.

    The pole-sitter is at 0 (a marker, not a zero-width bar), and the spread
    of bars reveals true pace differences instead of just re-stating the rank.
    Bars are coloured by constructor.
    """
    if df.empty:
        return go.Figure()

    df = df.copy()
    df["driver"] = driver_codes(df)
    df["lap_seconds"] = df["fastest_lap_time"].apply(_laptime_to_seconds)
    fl = df[df["lap_seconds"].notna()].copy()
    if fl.empty:
        return go.Figure().update_layout(
            template=PLOTLY_TEMPLATE,
            title="No fastest-lap data for this race",
        )

    fastest = fl["lap_seconds"].min()
    fl["delta"] = fl["lap_seconds"] - fastest
    # Sort fastest-first; with autorange='reversed' on the y-axis, fastest
    # ends up at the top.
    fl = fl.sort_values("delta")

    colors = [_team_color(cid) for cid in fl["constructor_id"]]

    fig = go.Figure(go.Bar(
        y=fl["driver"],
        x=fl["delta"],
        orientation="h",
        marker=dict(color=colors, line=dict(color=TOKENS["bg"], width=0.5)),
        text=[
            f"{t}" if d == 0 else f"+{d:.3f}s"
            for d, t in zip(fl["delta"], fl["fastest_lap_time"])
        ],
        textposition="outside",
        cliponaxis=False,
        customdata=list(zip(fl["fastest_lap_time"], fl["constructor"])),
        hovertemplate=(
            "<b>%{y}</b><br>"
            "Lap: %{customdata[0]} (%{customdata[1]})<br>"
            "Gap to fastest: +%{x:.3f}s"
            "<extra></extra>"
        ),
    ))

    # Vertical guide at zero so the "fastest" baseline is unambiguous.
    fig.add_vline(x=0, line_color="#888", line_width=1, line_dash="dot")

    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        xaxis_title="Gap to fastest lap (seconds)",
        yaxis_title=None,
        height=max(400, len(fl) * 26),
        yaxis=dict(autorange="reversed"),
        margin=dict(l=70, r=80),
        showlegend=False,
    )
    return fig


def pit_stop_chart(df: pd.DataFrame) -> go.Figure:
    """Stacked bar chart of pit-stop durations by driver, drivers in finishing
    order (``finish_order``), stops chronological within each bar.

    Stop 1 sits at the bottom, stop 2 above, stop 3 above that. Total bar
    height = total stationary time in the pits across the race. Stops are
    coloured by their order so the legend reads top-down 1 -> 2 -> 3.

    Stops longer than ~2 minutes are filtered out — those are repairs,
    red-flag pit-lane waits, or recoveries (e.g. Stroll's 18-minute
    "stop" at Australia 2026), not normal tire changes. Including them
    would crush every other bar to invisibility. A caption notes any that
    were excluded.
    """
    if df.empty:
        return go.Figure()

    df = df.copy()
    df["driver"] = driver_codes(df)
    df["stop_number"] = df["stop_number"].astype(int)
    df = df.sort_values(["finish_order", "stop_number"])
    driver_order = df["driver"].unique().tolist()

    # Filter out abnormal "stops" (>120s = clearly an incident, not a tire change).
    OUTLIER_S = 120.0
    excluded = df[df["duration_s"] > OUTLIER_S]
    df = df[(df["duration_s"].notna()) & (df["duration_s"] <= OUTLIER_S)]

    # Stop-number palette — desaturated, cohesive, evenly-lit colours so no
    # single segment dominates the eye. Each stop gets a clearly different
    # hue (slate -> copper -> sage -> plum -> teal) for distinguishability
    # without the broadcast-graphic intensity of the team-colour scheme.
    stop_colors = ["#5B7C99", "#C29A6E", "#7A9B6E", "#8E7AA0", "#6B8B8E"]

    fig = go.Figure()
    for stop_num in sorted(df["stop_number"].unique()):
        stop_df = df[df["stop_number"] == stop_num]
        color = stop_colors[(stop_num - 1) % len(stop_colors)]
        fig.add_trace(go.Bar(
            x=stop_df["driver"],
            y=stop_df["duration_s"],
            name=f"Stop {stop_num}",
            marker_color=color,
            text=stop_df["duration"].apply(lambda d: f"{d}s" if pd.notna(d) else ""),
            textposition="inside",
            textfont=dict(size=10),
            hovertemplate=(
                "<b>%{x}</b><br>"
                f"Stop {stop_num}: %{{y:.3f}}s"
                "<extra></extra>"
            ),
        ))

    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        barmode="stack",
        xaxis_title=None,
        xaxis=dict(categoryorder="array", categoryarray=driver_order),
        yaxis_title="Pit time (s)",
        height=420,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, traceorder="normal"),
    )

    # Surface any excluded outliers so the chart doesn't quietly drop them.
    if not excluded.empty:
        notes = ", ".join(
            f"{r['driver']} stop {int(r['stop_number'])} ({r['duration']})"
            for _, r in excluded.iterrows()
        )
        fig.add_annotation(
            x=0.5, y=1.06, xref="paper", yref="paper",
            showarrow=False, xanchor="center",
            text=f"Excluded (likely repair/red-flag delay): {notes}",
            font=dict(color=TOKENS["text-muted"], size=11),
        )
    return fig


def dnf_chart(df: pd.DataFrame) -> go.Figure:
    """Pie chart of DNF causes."""
    if df.empty:
        return go.Figure()

    dnfs = df[df["position"].isna() & (df["position_text"] != "W")].copy()
    if dnfs.empty:
        return go.Figure()

    status_counts = dnfs["status"].value_counts().reset_index()
    status_counts.columns = ["status", "count"]

    fig = px.pie(
        status_counts,
        values="count",
        names="status",
        template=PLOTLY_TEMPLATE,
        hole=0.4,
    )
    fig.update_layout(height=350)
    return fig
