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
from queries.strike import compute_strike, eta_summary

VIEW_VERSION = 1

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


def _merged(entries) -> dict:
    state: dict = {}
    for _, data in entries or ():
        flc._deep_merge(state, data)
    return state


def _merged_lines(entries, normalize=None) -> dict[str, dict]:
    lines: dict[str, dict] = {}
    for _, data in entries or ():
        for drv, upd in (data.get("Lines") or {}).items():
            if not isinstance(upd, dict):
                continue
            if normalize is not None:
                upd = normalize(upd)
            flc._deep_merge(lines.setdefault(drv, {}), upd)
    return lines


def _feed_time(entries: dict) -> pd.Timestamp:
    latest = pd.NaT
    for topic_entries in entries.values():
        for ts, _ in reversed(topic_entries):
            if ts:
                t = pd.Timestamp(ts).tz_localize(None)
                if latest is pd.NaT or t > latest:
                    latest = t
                break
    return latest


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


def _driver_state(line: dict) -> str:
    if line.get("Retired") or line.get("Stopped"):
        return "retired"
    if line.get("InPit"):
        return "pit"
    if line.get("PitOut"):
        return "pit_out"
    gap_raw = str(line.get("GapToLeader") or "").upper().strip()
    if gap_raw.endswith("L") or "LAPS" in gap_raw or gap_raw.startswith("+1 LAP"):
        return "lapped"
    return "running"


_ENDED = ("Finished", "Finalised", "Ends")


def _clock(entries: dict, feed_time: pd.Timestamp, status: str | None) -> dict:
    if status in _ENDED:
        return {"remaining_s": None, "running": False}
    clk = _merged(entries.get("ExtrapolatedClock"))
    remaining = clk.get("Remaining")
    secs = None
    if remaining:
        h, m, s = (int(x) for x in str(remaining).split(":"))
        secs = h * 3600 + m * 60 + s
        if clk.get("Extrapolating") and clk.get("Utc") and feed_time is not pd.NaT:
            since = (feed_time - pd.Timestamp(clk["Utc"]).tz_localize(None)).total_seconds()
            secs = max(0, int(secs - since))
    return {"remaining_s": secs, "running": bool(clk.get("Extrapolating"))}


def _race_control(entries, limit: int = 20) -> list[dict]:
    msgs: list[dict] = []
    for _, data in entries or ():
        raw = data.get("Messages", {})
        items = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else ()
        msgs.extend(m for m in items if isinstance(m, dict))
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


def _weather(entries) -> dict | None:
    w = _merged(entries)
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


def build_view(entries: dict[str, list[tuple[str, dict]]], session_start=None) -> dict:
    """Build the full view model from per-topic feed entries.

    ``entries`` maps topic name (``"TimingData"``, ``"DriverList"``, ...) to the
    ``[(ts, data), ...]`` list ``f1_live_client`` consumes.
    """
    timing = entries.get("TimingData", [])
    timing_app = entries.get("TimingAppData", [])
    feed_time = _feed_time(entries)

    info = _merged(entries.get("SessionInfo"))
    status = _merged(entries.get("SessionStatus")).get("Status")
    track = _merged(entries.get("TrackStatus"))
    track_code, track_label = _TRACK_STATUS.get(str(track.get("Status")), ("unknown", track.get("Message") or ""))
    current_lap, total_laps = flc.lap_count_from_entries(entries.get("LapCount"))

    drivers_df = flc.drivers_from_entries(entries.get("DriverList"))
    intervals_df = flc.intervals_from_entries(timing, session_start)
    laps_df = flc.laps_from_entries(timing, timing_app, session_start)
    stints_df = flc.stints_from_entries(timing_app, timing)
    order_df = flc.classification_from_entries(timing)

    lines = _merged_lines(timing, flc._normalize_timing_line)
    app_lines = _merged_lines(timing_app)
    stint_state = flc._collect_stint_state(timing_app)
    stats = _merged_lines(entries.get("TimingStats"))
    driver_info = {str(r.driver_number): r for r in drivers_df.itertuples()}

    tower = []
    for row in order_df.itertuples():
        num = str(int(row.driver_number))
        line = lines.get(num, {})
        d = driver_info.get(num)
        stints = stint_state.get(num, {})
        cur = stints[max(stints, key=int)] if stints else {}
        pos = int(row.position)
        grid = _int(app_lines.get(num, {}).get("GridPos"))
        last = line.get("LastLapTime") or {}
        best = line.get("BestLapTime") or {}
        interval = line.get("IntervalToPositionAhead") or {}
        state = _driver_state(line)
        gap_raw = line.get("GapToLeader") or ""
        tower.append({
            "pos": pos,
            "num": int(num),
            "tla": d.name_acronym if d else num,
            "name": d.full_name if d else "",
            "team": d.team_name if d else "",
            "colour": f"#{d.team_colour}" if d else "#888888",
            "state": state,
            "grid": grid,
            "pos_change": (grid - pos) if grid else None,
            "gap_s": 0.0 if pos == 1 and state != "retired" else _num(flc._parse_gap(gap_raw)),
            "gap_raw": gap_raw,
            "interval_s": None if pos == 1 else _num(flc._parse_gap(interval.get("Value"))),
            "interval_raw": interval.get("Value") or "",
            "catching": bool(interval.get("Catching")),
            "laps": _int(line.get("NumberOfLaps")),
            "pits": _int(line.get("NumberOfPitStops")) or 0,
            "last_lap": {"t": flc._parse_lap_time(last.get("Value")), "flag": _lap_flag(last)},
            "best_lap": {
                "t": flc._parse_lap_time(best.get("Value")),
                "lap": _int(best.get("Lap")),
                "fastest": (stats.get(num, {}).get("PersonalBestLapTime") or {}).get("Position") == 1,
            },
            "sectors": [_sector((line.get("Sectors") or {}).get(str(i)) or {}) for i in range(3)],
            "tyre": {
                "compound": cur.get("Compound"),
                "age": _int(cur.get("TotalLaps")),
                "new": str(cur.get("New")).lower() == "true" if cur else None,
            },
        })

    running = [t for t in tower if t["state"] != "retired"]
    battles = []
    for ahead, behind in zip(running, running[1:]):
        r = compute_strike(behind["num"], ahead["num"], intervals_df, laps_df, stints_df,
                           drivers_df, total_laps=total_laps)
        head, detail = eta_summary(r)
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
        "feed_time": feed_time,
        "session": {
            "event": (info.get("Meeting") or {}).get("Name"),
            "circuit": ((info.get("Meeting") or {}).get("Circuit") or {}).get("ShortName"),
            "name": info.get("Name"),
            "type": info.get("Type"),
            "status": status,
            "lap": {"current": current_lap, "total": total_laps},
            "track": {"code": track_code, "label": track_label},
            "clock": _clock(entries, feed_time, status),
        },
        "tower": tower,
        "battles": battles,
        "race_control": _race_control(entries.get("RaceControlMessages")),
        "weather": _weather(entries.get("WeatherData")),
    }
    return _clean(view)
