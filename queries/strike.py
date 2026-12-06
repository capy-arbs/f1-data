"""Time-to-Strike: predict when a chasing driver will catch a target.

Core idea: walk forward lap by lap, accumulating per-lap pace advantage
until it exceeds the current gap. With flat pace this collapses to
``ceil(gap / pace_delta)``; with degradation slopes it accounts for both
drivers' lap times trending up over the next stint.

Per lap k, projected pace = base_pace + deg_slope * k. The chaser catches
the target on the smallest k such that

    sum_{i=1..k} (target_pace_i - chaser_pace_i)  >=  gap_seconds

Both ``base_pace`` and ``deg_slope`` come from a linear fit on recent clean
laps (pit-out and outlier-slow laps stripped). Confidence and tire-age
notes still layer on top so the UI can show *why* a verdict was given.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

# Number of recent laps used to estimate pace. Long enough to reject one-off
# blips (lap-to-lap noise on the order of 0.3-0.5s), short enough that a stint
# change or tire degradation phase shows up quickly.
PACE_WINDOW = 5

# Clean laps needed in the current stint before trusting a pace (mean) or a
# degradation slope (line fit). Chosen with tools/backtest_strike.py against
# the 2026 Abu Dhabi and Qatar recordings: a 3-lap pace minimum blanked most
# fresh-tyre battles for no precision gain, and fitting slopes below 5 laps
# worsened lap error. A slope clamp was also tried and did not help. Rerun the
# backtest before changing these.
MIN_PACE_LAPS = 2
MIN_DEG_LAPS = 5
# (fewer than N clean laps, highest confidence allowed), checked in order.
SAMPLE_CAPS = ((3, "low"), (MIN_DEG_LAPS, "medium"))
_CONF_RANK = {"low": 0, "medium": 1, "high": 2}

# Outliers (yellow flags, lifts) — clip laps that are this much slower than
# the driver's median over the window before computing the mean.
OUTLIER_FACTOR = 1.05

# Proximity threshold (seconds). Under 2026 regs DRS is gone — overtaking
# uses manual override (electrical boost) instead, deployable anywhere with
# charge. There's no "within 1 second" technical trigger anymore, but a sub-
# second gap still indicates "overtake imminent" because slipstream and
# manual-override windows favour the chaser at that range.
PROXIMITY_THRESHOLD_S = 1.0


@dataclass
class StrikeResult:
    """Outcome of a Time-to-Strike calculation. All fields are JSON-safe."""
    chaser: str
    target: str
    gap_seconds: float | None
    chaser_pace: float | None
    target_pace: float | None
    pace_delta: float | None       # target_pace - chaser_pace; positive = chaser is faster
    laps_to_catch: int | None
    eta_seconds: float | None
    on_lap: int | None
    laps_remaining: int | None
    verdict: str = ""              # short headline, e.g. "Catches in 4 laps"
    confidence: str = "unknown"    # high | medium | low | unknown
    factors: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# -- ETA formatting ---------------------------------------------------------

def _fmt_clock(seconds: float) -> str:
    total = int(round(seconds))
    m, s = divmod(total, 60)
    return f"{m}m {s:02d}s" if m else f"{s}s"


def eta_summary(result: StrikeResult) -> tuple[str, str]:
    """Plain-language ETA for a result: ``(headline, detail)``.

    The headline is the at-a-glance answer the UI puts in the big slot
    ("ETA 4 laps"); the detail says which lap that lands on and roughly how
    long it is in wall-clock terms. When there's no catch to report, the
    headline collapses to an en dash and the detail carries the reason.
    """
    if result.laps_to_catch is None:
        return "–", result.verdict

    k = result.laps_to_catch

    if result.laps_remaining is not None and k > result.laps_remaining:
        return "Not before flag", f"needs {k} laps, only {result.laps_remaining} left"

    if k <= 1 and result.gap_seconds is not None and result.gap_seconds <= PROXIMITY_THRESHOLD_S:
        headline = "ETA this lap"
    elif k == 1:
        headline = "ETA next lap"
    else:
        headline = f"ETA {k} laps"

    detail = []
    if result.on_lap is not None:
        detail.append(f"on lap {result.on_lap}")
    if result.eta_seconds is not None:
        detail.append(f"~{_fmt_clock(result.eta_seconds)}")
    return headline, " · ".join(detail)


# -- Internal helpers -------------------------------------------------------

def _clean_laps(
    laps_df: pd.DataFrame, driver_number: int, window: int = PACE_WINDOW, since_lap: int | None = None,
) -> pd.DataFrame:
    """Recent valid laps for one driver: drop pit in/out and outlier-slow laps.

    ``since_lap`` restricts the window to the driver's current tyre stint, so
    a fit never mixes old-tyre laps (and the in-lap) with new-tyre laps.
    """
    if laps_df.empty:
        return laps_df

    d = laps_df[laps_df["driver_number"] == driver_number].copy()
    if since_lap is not None:
        d = d[d["lap_number"] >= since_lap]
    if d.empty:
        return d

    # Drop pit-out laps (slow) and any rows missing a lap_duration.
    d = d.dropna(subset=["lap_duration"])
    if "is_pit_out_lap" in d.columns:
        d = d[d["is_pit_out_lap"] != True]  # noqa: E712 — explicit boolean check

    if d.empty:
        return d

    d = d.sort_values("lap_number").tail(window * 2)  # take a wider slice, then prune outliers
    if d.empty:
        return d

    median = d["lap_duration"].median()
    d = d[d["lap_duration"] <= median * OUTLIER_FACTOR]
    return d.tail(window)


def _pace(laps_df: pd.DataFrame, driver_number: int, window: int = PACE_WINDOW,
          since_lap: int | None = None) -> float | None:
    """Mean lap duration over the last ``window`` clean laps."""
    clean = _clean_laps(laps_df, driver_number, window=window, since_lap=since_lap)
    if clean.empty or len(clean) < 2:
        return None
    return float(clean["lap_duration"].mean())


def _pace_and_deg(
    laps_df: pd.DataFrame,
    driver_number: int,
    current_lap: int,
    window: int = PACE_WINDOW,
    since_lap: int | None = None,
) -> tuple[float | None, float | None]:
    """Projected pace at ``current_lap`` plus per-lap degradation slope.

    Returns ``(pace_at_current_lap, slope_s_per_lap)``, or ``(None, None)``
    with fewer than ``MIN_PACE_LAPS`` clean laps. Below ``MIN_DEG_LAPS`` the
    slope is 0 and pace is the plain mean: a line through three noisy laps
    swings by tenths per lap and, projected forward, invents catches (Abu
    Dhabi 2026, bug 2). With enough laps pace is read off the fitted line at
    ``current_lap``.
    """
    return _fit(_clean_laps(laps_df, driver_number, window=window, since_lap=since_lap), current_lap)


def _fit(clean: pd.DataFrame, current_lap: int) -> tuple[float | None, float | None]:
    """``_pace_and_deg`` on laps already passed through ``_clean_laps``."""
    if len(clean) < MIN_PACE_LAPS:
        return None, None
    y = clean["lap_duration"].astype(float).values
    if len(clean) < MIN_DEG_LAPS:
        return float(y.mean()), 0.0
    x = clean["lap_number"].astype(float).values
    slope = float(np.polyfit(x, y, 1)[0])
    return float(y.mean() + slope * (current_lap - x.mean())), slope


def _laps_to_catch(
    gap: float,
    chaser_pace: float, target_pace: float,
    chaser_deg: float, target_deg: float,
    max_laps: int = 80,
) -> int | None:
    """Smallest k such that cumulative pace advantage over k future laps ≥ gap.

    Pace at future lap k for each driver is ``base + deg * k``. With both
    slopes at zero this matches the flat ``ceil(gap / pace_delta)``.
    Returns ``None`` if the cumulative advantage never reaches the gap
    within ``max_laps`` (chaser can't close).
    """
    cumulative = 0.0
    for k in range(1, max_laps + 1):
        delta_k = (target_pace + target_deg * k) - (chaser_pace + chaser_deg * k)
        cumulative += delta_k
        if cumulative >= gap:
            return k
    return None


def _spread(clean: pd.DataFrame) -> float | None:
    if len(clean) < 3:
        return None
    return float(clean["lap_duration"].std(ddof=0))


def _gap_between(intervals_df: pd.DataFrame, chaser: int, target: int) -> float | None:
    """Time gap (s) chaser → target using the most recent gap_to_leader values.

    Positive value = target is ahead of chaser. None if either driver has no
    snapshot yet.
    """
    if intervals_df.empty:
        return None

    latest = (
        # NaT dates are the untimestamped SignalR snapshot, i.e. the oldest state
        # in the stream; they must sort first or they win .tail(1) and pin the gap
        # to its connect-time value for the rest of the session.
        intervals_df.sort_values("date", na_position="first")
        .groupby("driver_number", as_index=False)
        .tail(1)
    )
    rows = latest.set_index("driver_number")
    if chaser not in rows.index or target not in rows.index:
        return None

    gc = rows.loc[chaser, "gap_to_leader"]
    gt = rows.loc[target, "gap_to_leader"]
    # Lapped cars come through as NaN (the API uses "+1 LAP" strings, coerced
    # to NaN in get_intervals). Treat that as "can't compute gap".
    if pd.isna(gc) or pd.isna(gt):
        return None
    try:
        return float(gc) - float(gt)
    except (TypeError, ValueError):
        return None


def _stint_start(stints_df: pd.DataFrame, driver_number: int) -> int | None:
    """First lap worth timing in the driver's current stint: the lap after the
    stint began, since that first lap is an out-lap (or the standing start)."""
    if stints_df.empty:
        return None
    d = stints_df[stints_df["driver_number"] == driver_number]
    if d.empty:
        return None
    return int(d.sort_values("stint_number").iloc[-1]["lap_start"]) + 1


def _tire_info(stints_df: pd.DataFrame, laps_df: pd.DataFrame, driver_number: int) -> dict:
    """Current compound and tire age for a driver."""
    if stints_df.empty:
        return {"compound": None, "tyre_age": None}

    d = stints_df[stints_df["driver_number"] == driver_number]
    if d.empty:
        return {"compound": None, "tyre_age": None}

    cur = d.sort_values("stint_number").iloc[-1]
    current_lap = int(laps_df["lap_number"].max()) if not laps_df.empty else int(cur["lap_start"])
    age = int(cur["tyre_age_at_start"]) + max(0, current_lap - int(cur["lap_start"]))
    return {"compound": cur.get("compound"), "tyre_age": age}


def _confidence_label(
    pace_delta: float,
    chaser_consistency: float | None,
    target_consistency: float | None,
    chaser_age: int | None,
    target_age: int | None,
    gap: float,
    chaser_deg: float | None = None,
    target_deg: float | None = None,
    sample_laps: int | None = None,
) -> tuple[str, list[str]]:
    """Heuristic confidence rating with human-readable factors driving it.

    ``sample_laps`` is the smaller of the two drivers' clean-lap counts in
    their current stints. A pace read off a handful of laps can't be rated
    above ``SAMPLE_CAPS`` allows, however clear it looks (bug 3).
    """
    notes: list[str] = []
    score = 0  # higher = more confident

    # Magnitude of pace delta vs. lap-to-lap noise. > 0.5 s/lap is a clear gap.
    if pace_delta >= 0.6:
        score += 2
        notes.append(f"Strong pace advantage (+{pace_delta:.2f} s/lap)")
    elif pace_delta >= 0.25:
        score += 1
        notes.append(f"Moderate pace advantage (+{pace_delta:.2f} s/lap)")
    elif pace_delta >= 0:
        notes.append(f"Small pace advantage (+{pace_delta:.2f} s/lap), could swing either way")
    else:
        notes.append(f"Currently {-pace_delta:.2f} s/lap slower; any catch depends on tyre wear")

    # Consistency: large stdev means recent laps are noisy.
    noise = max(chaser_consistency or 0.0, target_consistency or 0.0)
    if noise > 0:
        if noise < 0.3:
            score += 1
            notes.append(f"Both drivers running consistent laps (σ={noise:.2f}s)")
        elif noise > 0.8:
            score -= 1
            notes.append(f"Lap times unsettled (σ={noise:.2f}s), so the pace estimate is shaky")

    # Tire age delta — fresher tires for the chaser supports a hold-up.
    if chaser_age is not None and target_age is not None:
        diff = target_age - chaser_age
        if diff >= 5:
            score += 1
            notes.append(f"Chaser's tyres are {diff} laps fresher")
        elif diff <= -5:
            score -= 1
            notes.append(f"Target's tyres are {abs(diff)} laps fresher, which may flip the gap")

    # Degradation slope gap — target falling off faster than chaser opens
    # the window even further; the reverse closes it. ~0.05 s/lap per lap
    # (i.e. a half-second gap after 10 laps) is the threshold of "material".
    if chaser_deg is not None and target_deg is not None:
        deg_diff = target_deg - chaser_deg
        if deg_diff >= 0.05:
            score += 1
            notes.append(f"Target's tyres fading {deg_diff:.2f} s/lap faster each lap, so the gap shrinks faster")
        elif deg_diff <= -0.05:
            score -= 1
            notes.append(f"Chaser's tyres fading {-deg_diff:.2f} s/lap faster each lap, so the advantage fades")

    # Sub-second gap — overtake window is open.
    if gap <= PROXIMITY_THRESHOLD_S:
        notes.append("Within 1 second: slipstream and override range")
        score += 1

    label = "high" if score >= 3 else "medium" if score >= 1 else "low"
    if sample_laps is not None:
        for below, cap in SAMPLE_CAPS:
            if sample_laps < below and _CONF_RANK[label] > _CONF_RANK[cap]:
                notes.append(f"Only {sample_laps} clean laps on these tyres, so rated {cap} at most")
                label = cap
                break
    return label, notes


# -- Public API -------------------------------------------------------------

def compute_strike(
    chaser_number: int,
    target_number: int,
    intervals_df: pd.DataFrame,
    laps_df: pd.DataFrame,
    stints_df: pd.DataFrame,
    drivers_df: pd.DataFrame,
    total_laps: int | None = None,
    gap_seconds: float | None = None,
    leader_laps: int | None = None,
) -> StrikeResult:
    """Predict laps until the chaser catches the target.

    Parameters
    ----------
    chaser_number, target_number : car numbers (e.g. 1, 4, 16)
    intervals_df : output of ``data.live.get_intervals``
    laps_df : output of ``data.live.get_laps``
    stints_df : output of ``data.live.get_stints``
    drivers_df : output of ``data.live.get_drivers`` — used for display names
    total_laps : optional total race distance to compute laps remaining
    gap_seconds : the chaser's gap to the target when the caller knows it
        directly (the feed's interval to the car ahead, for adjacent cars).
        It stays numeric when gap-to-leader doesn't (the leader's "LAP N",
        lapped cars), so it beats differencing gaps to the leader.
    leader_laps : laps the leader has completed, from the lap counter. The
        counter ticks a few seconds before the completed lap's timing rows
        arrive; without it, a prediction made in that window counts from a
        lap behind ("on lap 30" while lap 30 is already shown).
    """
    def _name(num: int) -> str:
        if drivers_df.empty:
            return str(num)
        row = drivers_df[drivers_df["driver_number"] == num]
        return row.iloc[0]["name_acronym"] if not row.empty else str(num)

    result = StrikeResult(
        chaser=_name(chaser_number),
        target=_name(target_number),
        gap_seconds=None,
        chaser_pace=None,
        target_pace=None,
        pace_delta=None,
        laps_to_catch=None,
        eta_seconds=None,
        on_lap=None,
        laps_remaining=None,
    )

    if gap_seconds is not None and not pd.isna(gap_seconds):
        gap = float(gap_seconds)
    else:
        gap = _gap_between(intervals_df, chaser_number, target_number)
    current_lap = max(int(laps_df["lap_number"].max()) if not laps_df.empty else 0, leader_laps or 0)
    # Each driver's clean current-stint laps, computed once and shared by the
    # pace fit, the consistency check and the sample-size cap.
    chaser_clean = _clean_laps(laps_df, chaser_number, since_lap=_stint_start(stints_df, chaser_number))
    target_clean = _clean_laps(laps_df, target_number, since_lap=_stint_start(stints_df, target_number))
    chaser_pace, chaser_deg = _fit(chaser_clean, current_lap)
    target_pace, target_deg = _fit(target_clean, current_lap)

    result.gap_seconds = gap
    result.chaser_pace = chaser_pace
    result.target_pace = target_pace

    chaser_tire = _tire_info(stints_df, laps_df, chaser_number)
    target_tire = _tire_info(stints_df, laps_df, target_number)
    result.factors = {
        "chaser_compound": chaser_tire["compound"],
        "chaser_tyre_age": chaser_tire["tyre_age"],
        "target_compound": target_tire["compound"],
        "target_tyre_age": target_tire["tyre_age"],
        "chaser_deg_slope": chaser_deg,
        "target_deg_slope": target_deg,
    }

    # Bail-out conditions ---------------------------------------------------
    if total_laps and current_lap >= total_laps:
        result.verdict = "Race distance complete"
        return result
    if gap is None:
        result.verdict = "No live gap data yet"
        return result
    if gap <= 0:
        result.verdict = f"{result.chaser} is already ahead of {result.target}"
        return result
    if chaser_pace is None or target_pace is None:
        result.verdict = "Not enough laps to estimate pace"
        result.notes.append(
            f"Need {MIN_PACE_LAPS} clean laps each on current tyres. Try again in a few laps.")
        return result

    pace_delta = target_pace - chaser_pace
    result.pace_delta = pace_delta

    deg_slopes_known = chaser_deg is not None and target_deg is not None
    deg_diff = (target_deg - chaser_deg) if deg_slopes_known else 0.0
    laps_to_catch = _laps_to_catch(
        gap, chaser_pace, target_pace,
        chaser_deg or 0.0, target_deg or 0.0,
    )

    if laps_to_catch is None:
        # Cumulative advantage never closes the gap within the projection window.
        result.verdict = f"{result.chaser} can't close on current pace"
        result.confidence = "high" if pace_delta < -0.1 and deg_diff <= 0 else "low"
        if pace_delta <= 0.05 and deg_diff <= 0:
            result.notes.append(
                f"Pace delta is {pace_delta:+.2f} s/lap and tyre wear isn't in the chaser's favour. "
                "Catching requires the target to slow (traffic, pit, mistake) or the chaser to find time."
            )
        else:
            result.notes.append(
                f"Pace delta {pace_delta:+.2f} s/lap, tyre wear difference {deg_diff:+.3f} s/lap per lap: "
                "not enough to close the gap within the projection window."
            )
        return result

    eta_seconds = laps_to_catch * chaser_pace
    on_lap = current_lap + laps_to_catch
    laps_remaining = (total_laps - current_lap) if total_laps else None

    result.laps_to_catch = laps_to_catch
    result.eta_seconds = eta_seconds
    result.on_lap = on_lap
    result.laps_remaining = laps_remaining

    if laps_remaining is not None and laps_to_catch > laps_remaining:
        result.verdict = f"Won't catch before flag (needs {laps_to_catch}, only {laps_remaining} left)"
    elif laps_to_catch <= 1 and gap <= PROXIMITY_THRESHOLD_S:
        result.verdict = "Within 1 second, overtake imminent"
    elif laps_to_catch == 1:
        result.verdict = f"Catches {result.target} on the next lap"
    else:
        result.verdict = f"Catches {result.target} in ~{laps_to_catch} laps (lap {on_lap})"

    confidence, why = _confidence_label(
        pace_delta=pace_delta,
        chaser_consistency=_spread(chaser_clean),
        target_consistency=_spread(target_clean),
        chaser_age=chaser_tire["tyre_age"],
        target_age=target_tire["tyre_age"],
        gap=gap,
        chaser_deg=chaser_deg,
        target_deg=target_deg,
        sample_laps=min(len(chaser_clean), len(target_clean)),
    )
    result.confidence = confidence
    result.notes.extend(why)

    return result


def all_strike_pairs(
    grid_df: pd.DataFrame,
    intervals_df: pd.DataFrame,
    laps_df: pd.DataFrame,
    stints_df: pd.DataFrame,
    drivers_df: pd.DataFrame,
    total_laps: int | None = None,
    only_close: bool = True,
) -> pd.DataFrame:
    """Compute Time-to-Strike for every adjacent pair on the grid.

    Useful as a leaderboard ("which battle is closest?"). When ``only_close``
    is True, returns just the pairs where the chaser is faster than the target.
    """
    if grid_df.empty or "position" not in grid_df.columns:
        return pd.DataFrame()

    ordered = grid_df.dropna(subset=["position"]).sort_values("position")
    rows = []
    pairs = list(zip(ordered.iloc[1:].itertuples(index=False), ordered.iloc[:-1].itertuples(index=False)))
    for chaser, target in pairs:
        res = compute_strike(
            int(chaser.driver_number),
            int(target.driver_number),
            intervals_df, laps_df, stints_df, drivers_df,
            total_laps=total_laps,
        )
        rows.append({
            "Chaser": res.chaser,
            "Target": res.target,
            "ETA": eta_summary(res)[0],
            "On Lap": res.on_lap,
            "Gap (s)": res.gap_seconds,
            "Δ Pace (s/lap)": res.pace_delta,
            "Laps to Catch": res.laps_to_catch,
            "Verdict": res.verdict,
            "Confidence": res.confidence,
        })

    df = pd.DataFrame(rows)
    if only_close and not df.empty:
        df = df[df["Laps to Catch"].notna()]
    return df.reset_index(drop=True)
