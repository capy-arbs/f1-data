"""Feed entries -> the JSON view model the live frontend renders.

The view model is the only contract between server and UI. Every number the UI
shows is computed here; the frontend formats and animates but never parses
feed strings. All values are JSON-safe (NaN becomes ``None``).
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from data import f1_live_client as flc
from data.feed_state import FeedState
from queries.strike import compute_strike, eta_summary

VIEW_VERSION = 2

# TrackStatus.Status codes as sent by the feed.
_TRACK_STATUS = {
    "1": ("green", "Track clear"),
    "2": ("yellow", "Yellow flag"),
    "4": ("sc", "Safety car"),
    "5": ("red", "Red flag"),
    "6": ("vsc", "Virtual safety car"),
    "7": ("vsc_ending", "VSC ending"),
}


def _num(value) -> float | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _int(value) -> int | None:
    return flc._safe_int(value)


def _clean(obj: Any) -> Any:
    """Recursively replace NaN/NaT and numpy scalars with JSON-safe values."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if obj is None or obj is pd.NaT:
        return None
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat() + "Z"
    if hasattr(obj, "item"):  # numpy scalar
        obj = obj.item()
    if isinstance(obj, float) and math.isnan(obj):
        return None
    return obj


def _sector(raw: dict) -> dict:
    value = raw.get("Value") or ""
    shown = value or raw.get("PreviousValue") or ""
    if raw.get("OverallFastest"):
        flag = "overall"
    elif raw.get("PersonalFastest"):
        flag = "personal"
    else:
        flag = None
    return {"t": flc._parse_lap_time(shown), "flag": flag, "current": bool(value)}


def _lap_flag(raw: dict) -> str | None:
    if raw.get("OverallFastest"):
        return "overall"
    if raw.get("PersonalFastest"):
        return "personal"
    return None


def session_kind(info: dict) -> str:
    """race, sprint, qualifying, practice or testing, from SessionInfo."""
    name, typ = str(info.get("Name") or ""), str(info.get("Type") or "")
    if "Testing" in str((info.get("Meeting") or {}).get("Name") or ""):
        return "testing"
    if typ == "Race":
        return "sprint" if "Sprint" in name else "race"
    if typ == "Qualifying" or "Qualifying" in name or "Shootout" in name:
        return "qualifying"
    return "practice"


RACE_KINDS = ("race", "sprint")


def _out_in(pos: int, entries_per_part: list[int]) -> int | None:
    """Qualifying segment a knocked-out car went out in, from the cut sizes."""
    for part, n in enumerate(entries_per_part[1:], start=1):
        if pos > n:
            return part
    return None


def _best_lap(line: dict, part: int | None, kind: str) -> dict:
    """Qualifying ranks on the current segment's best, so show that; a car
    knocked out keeps the best from its last segment."""
    per_part = line.get("BestLapTimes")
    if kind != "qualifying" or not part or not isinstance(per_part, dict):
        return line.get("BestLapTime") or {}
    if line.get("KnockedOut"):
        set_ = [k for k, v in per_part.items() if (v or {}).get("Value")]
        return per_part[max(set_, key=int)] if set_ else {}
    return per_part.get(str(part - 1)) or {}


def _driver_state(line: dict) -> str:
    if line.get("Retired") or line.get("Stopped"):
        return "retired"
    if line.get("KnockedOut"):
        return "knocked_out"
    if line.get("InPit"):
        return "pit"
    if line.get("PitOut"):
        return "pit_out"
    gap_raw = str(line.get("GapToLeader") or "").upper().strip()
    if gap_raw.endswith("L") or "LAPS" in gap_raw or gap_raw.startswith("+1 LAP"):
        return "lapped"
    return "running"


_ENDED = ("Finished", "Finalised", "Ends")


def _clock(clk: dict, feed_time: pd.Timestamp, status: str | None) -> dict:
    if status in _ENDED:
        return {"remaining_s": None, "running": False}
    remaining = clk.get("Remaining")
    secs = None
    if remaining:
        h, m, s = (int(x) for x in str(remaining).split(":"))
        secs = h * 3600 + m * 60 + s
        if clk.get("Extrapolating") and clk.get("Utc") and feed_time is not pd.NaT:
            since = (feed_time - pd.Timestamp(clk["Utc"]).tz_localize(None)).total_seconds()
            secs = max(0, int(secs - since))
    return {"remaining_s": secs, "running": bool(clk.get("Extrapolating"))}


def _race_control(msgs: list[dict], limit: int = 20) -> list[dict]:
    out = []
    for m in reversed(msgs[-limit:]):
        flag = m.get("Flag")
        out.append({
            "utc": m.get("Utc"),
            "lap": _int(m.get("Lap")),
            "category": m.get("Category") or "",
            "flag": None if flag in (None, "", "None") else flag,
            "message": m.get("Message") or "",
        })
    return out


def _weather(w: dict) -> dict | None:
    if not w:
        return None
    return {
        "air_c": _num(w.get("AirTemp")),
        "track_c": _num(w.get("TrackTemp")),
        "humidity_pct": _num(w.get("Humidity")),
        "wind_ms": _num(w.get("WindSpeed")),
        "wind_dir_deg": _num(w.get("WindDirection")),
        "rain": str(w.get("Rainfall", "0")) not in ("0", "", "0.0"),
    }


class ViewCache:
    """What build_view can reuse between ticks.

    Per-pair strike predictions are recomputed only when one of the pair
    completes a lap (or the pair is new): a full recompute of ~21 pairs costs
    ~150 ms on x86 and several times that on the Pi, and a lap completion
    touches at most two pairs. Between recomputes the card's gap still moves,
    read live from the tower. Stint history is rebuilt only when the stints
    frame changes."""

    def __init__(self) -> None:
        self.results: dict[tuple[int, int], tuple[tuple, tuple]] = {}
        self.stint_history: tuple | None = None   # (stints_df frame, history)


def _stint_history(state: FeedState, cache: ViewCache) -> dict[int, list[dict]]:
    """Per driver, every stint so far: compound, first and last lap, and the
    tyre's age when fitted (0 for a new set). The current stint ends at the
    driver's latest lap. Reuses the previous result while stints_df is the
    same (cached) frame."""
    frame = state.stints_df()
    if cache.stint_history is not None and cache.stint_history[0] is frame:
        return cache.stint_history[1]
    out: dict[int, list[dict]] = {}
    for r in frame.sort_values(["driver_number", "stint_number"]).itertuples():
        out.setdefault(int(r.driver_number), []).append({
            "compound": r.compound,
            "from": _int(r.lap_start),
            "to": _int(r.lap_end),
            "age_start": _int(r.tyre_age_at_start),
        })
    cache.stint_history = (frame, out)
    return out


def build_view_from_entries(entries: dict[str, list[tuple[str, dict]]], session_start=None) -> dict:
    return build_view(FeedState.from_entries(entries, session_start))


def build_view(state: FeedState, cache: ViewCache | None = None) -> dict:
    """Build the full view model from folded feed state."""
    m = state.merged
    info = m.get("SessionInfo", {})
    status = m.get("SessionStatus", {}).get("Status")
    track = m.get("TrackStatus", {})
    track_code, track_label = _TRACK_STATUS.get(str(track.get("Status")), ("unknown", track.get("Message") or ""))
    current_lap, total_laps = state.lap_count()
    kind = session_kind(info)
    racing = kind in RACE_KINDS
    leader_laps = current_lap - 1 if current_lap else None

    drivers_df = state.drivers_df()
    order_df = state.classification_df()
    lines = state.lines
    app_lines = state.app_lines
    stats = state.other_lines.get("TimingStats", {})
    driver_info = {str(r.driver_number): r for r in drivers_df.itertuples()}
    cache = cache or ViewCache()
    stint_history = _stint_history(state, cache)

    tower = []
    for row in order_df.itertuples():
        num = str(int(row.driver_number))
        line = lines.get(num, {})
        d = driver_info.get(num)
        stints = state.stints.get(num, {})
        cur = stints[max(stints, key=int)] if stints else {}
        pos = int(row.position)
        grid = _int(app_lines.get(num, {}).get("GridPos"))
        last = line.get("LastLapTime") or {}
        best = _best_lap(line, state.session_part, kind)
        interval = line.get("IntervalToPositionAhead") or {}
        status_now = _driver_state(line)
        gap_raw, interval_raw = (v or "" for v in flc.timing_gaps(line, state.session_part))
        best_t = flc._parse_lap_time(best.get("Value"))
        # A timed session's P1 has no gap until someone sets a time.
        is_ref = pos == 1 and status_now != "retired" and (racing or best_t is not None)
        tower.append({
            "pos": pos,
            "num": int(num),
            "tla": d.name_acronym if d else num,
            "name": d.full_name if d else "",
            "team": d.team_name if d else "",
            "colour": f"#{d.team_colour}" if d else "#888888",
            "state": status_now,
            "grid": grid,
            "pos_change": (grid - pos) if grid else None,
            "gap_s": 0.0 if is_ref else _num(flc._parse_gap(gap_raw)),
            "gap_raw": gap_raw,
            "interval_s": None if pos == 1 else _num(flc._parse_gap(interval_raw)),
            "interval_raw": interval_raw,
            "out_in": _out_in(pos, state.entries_per_part) if status_now == "knocked_out" else None,
            "catching": bool(interval.get("Catching")),
            "laps": _int(line.get("NumberOfLaps")),
            "pits": _int(line.get("NumberOfPitStops")) or 0,
            "last_lap": {"t": flc._parse_lap_time(last.get("Value")), "flag": _lap_flag(last)},
            "best_lap": {
                "t": best_t,
                "lap": _int(best.get("Lap")),
                "fastest": (stats.get(num, {}).get("PersonalBestLapTime") or {}).get("Position") == 1,
            },
            "sectors": [_sector((line.get("Sectors") or {}).get(str(i)) or {}) for i in range(3)],
            "tyre": {
                "compound": cur.get("Compound"),
                "age": _int(cur.get("TotalLaps")),
                "new": str(cur.get("New")).lower() == "true" if cur else None,
            },
            "stints": stint_history.get(int(num), []),
        })

    running = [t for t in tower if t["state"] != "retired"] if racing else []
    pairs = [(behind["num"], ahead["num"]) for ahead, behind in zip(running, running[1:])]
    laps_of = {t["num"]: t["laps"] for t in running}
    gaps = {(behind["num"], ahead["num"]): behind["interval_s"] for ahead, behind in zip(running, running[1:])}
    frames = None
    fresh: dict[tuple[int, int], tuple[tuple, tuple]] = {}
    for pair in pairs:
        sig = (laps_of[pair[0]], laps_of[pair[1]], total_laps, leader_laps)
        hit = cache.results.get(pair)
        if hit is not None and hit[0] == sig:
            fresh[pair] = hit
            continue
        if frames is None:
            frames = (state.latest_intervals_df(), state.laps_df(), state.stints_df())
        r = compute_strike(pair[0], pair[1], *frames, drivers_df, total_laps=total_laps,
                           gap_seconds=gaps.get(pair), leader_laps=leader_laps)
        fresh[pair] = (sig, (r, *eta_summary(r)))
    cache.results = fresh

    battles = []
    for ahead, behind in zip(running, running[1:]):
        r, head, detail = fresh[(behind["num"], ahead["num"])][1]
        battles.append({
            "chaser": behind["num"],
            "target": ahead["num"],
            "for_pos": ahead["pos"],
            "gap_s": behind["interval_s"],
            "catching": behind["catching"],
            "pace_delta": r.pace_delta,
            "laps_to_catch": r.laps_to_catch,
            "on_lap": r.on_lap,
            "eta": head,
            "eta_detail": detail,
            "verdict": r.verdict,
            "confidence": r.confidence,
        })

    view = {
        "v": VIEW_VERSION,
        "feed_time": state.feed_time,
        "session": {
            "event": (info.get("Meeting") or {}).get("Name"),
            "circuit": ((info.get("Meeting") or {}).get("Circuit") or {}).get("ShortName"),
            "name": info.get("Name"),
            "type": info.get("Type"),
            "kind": kind,
            "part": state.session_part if kind == "qualifying" else None,
            "status": status,
            "lap": {"current": current_lap, "total": total_laps},
            "track": {"code": track_code, "label": track_label},
            "clock": _clock(m.get("ExtrapolatedClock", {}), state.feed_time, status),
        },
        "tower": tower,
        "battles": battles,
        "race_control": _race_control(state.race_control),
        "weather": _weather(m.get("WeatherData", {})),
    }
    return _clean(view)


# -- any-pair Time-to-Strike ------------------------------------------------------

def chain_gap(state: FeedState, chaser: int, target: int) -> float | None:
    """Gap from ``target`` back to ``chaser`` as the sum of the intervals of
    every running car between them (negative when the chaser is ahead).

    Intervals stay numeric when gap-to-leader doesn't (a lapped car between
    them, the leader's "LAP N"), so this covers pairs that differencing gaps
    to the leader can't. None if either car isn't running or a link is
    missing."""
    order = [int(r.driver_number) for r in state.classification_df().itertuples()
             if not (state.lines.get(str(int(r.driver_number)), {}).get("Retired")
                     or state.lines.get(str(int(r.driver_number)), {}).get("Stopped"))]
    if chaser not in order or target not in order or chaser == target:
        return None
    i, j = order.index(target), order.index(chaser)
    lo, hi, sign = (i, j, 1.0) if i < j else (j, i, -1.0)
    total = 0.0
    for num in order[lo + 1: hi + 1]:
        iv = flc._parse_gap((state.lines.get(str(num), {}).get("IntervalToPositionAhead") or {}).get("Value"))
        if iv is None or iv != iv:   # None or NaN
            return None
        total += iv
    return sign * total


def strike_detail(state: FeedState, chaser: int, target: int) -> dict:
    """Full Time-to-Strike for any two drivers: the prediction plus the
    inputs behind it (pace, degradation, tyres) and the confidence notes."""
    current_lap, total_laps = state.lap_count()
    r = compute_strike(chaser, target, state.latest_intervals_df(), state.laps_df(), state.stints_df(),
                       state.drivers_df(), total_laps=total_laps, gap_seconds=chain_gap(state, chaser, target),
                       leader_laps=current_lap - 1 if current_lap else None)
    head, detail = eta_summary(r)
    f = r.factors

    def side(num: int, name: str, pace, prefix: str) -> dict:
        return {"num": num, "tla": name, "pace": pace, "deg": f.get(f"{prefix}_deg_slope"),
                "compound": f.get(f"{prefix}_compound"), "tyre_age": f.get(f"{prefix}_tyre_age")}

    return _clean({
        "chaser": side(chaser, r.chaser, r.chaser_pace, "chaser"),
        "target": side(target, r.target, r.target_pace, "target"),
        "gap_s": r.gap_seconds,
        "pace_delta": r.pace_delta,
        "laps_to_catch": r.laps_to_catch,
        "on_lap": r.on_lap,
        "laps_remaining": r.laps_remaining,
        "eta": head,
        "eta_detail": detail,
        "verdict": r.verdict,
        "confidence": r.confidence,
        "notes": r.notes,
    })
