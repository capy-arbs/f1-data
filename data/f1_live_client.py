"""Parsers and shapers for F1 live-timing data.

Turns the feed's ``(timestamp, delta)`` entries per topic into the DataFrames
the live app and Time-to-Strike use. ``data/feed_state.py`` folds records
incrementally with these helpers; the ``*_from_entries`` functions build the
same frames from a whole recording at once and are the reference the
FeedState parity tests check against. Fetching lives in ``live/sources.py``
(the SignalR websocket); there is no polling client any more.
"""

from __future__ import annotations

import re

import pandas as pd

_TS_SPLIT = re.compile(r"[:.]+")
_LEADER_LAP = re.compile(r"LAP\s*\d+")


# -- State helpers --------------------------------------------------------

def _deep_merge(base: dict, update) -> dict:
    # Nested dicts are copied in, never aliased: recorded records are shared
    # by every replay of a recording (live/recording.py), so storing a
    # reference would let a later merge rewrite the shared record itself.
    if not isinstance(update, dict):
        return base
    for key, value in update.items():
        if isinstance(value, dict):
            target = base.get(key)
            if not isinstance(target, dict):
                target = base[key] = {}
            _deep_merge(target, value)
        else:
            base[key] = value
    return base


def _build_state(entries: list[tuple[str, dict]]) -> dict:
    state: dict = {}
    for _, data in entries:
        _deep_merge(state, data)
    return state


# -- Value parsers --------------------------------------------------------

def _parse_ts(ts_str: str, session_start: pd.Timestamp | None) -> pd.Timestamp:
    if not ts_str:
        return pd.NaT
    # The SignalR live feed stamps records with an absolute ISO time
    # ("2026-06-26T15:13:30.843Z"); the static .jsonStream archive uses a
    # session-relative "H:MM:SS.mmm". Detect ISO and parse it as an absolute
    # naive-UTC datetime so both sources flow through one code path.
    if "T" in ts_str:
        # pd.Timestamp's C ISO parser, not pd.to_datetime: the latter guesses
        # the format with dateutil on every call and was 95% of the cost of
        # folding a race (FeedState.apply, ~1.8 ms per record on the Pi).
        try:
            ts = pd.Timestamp(ts_str)
        except ValueError:
            return pd.NaT
        if ts is pd.NaT:
            return pd.NaT
        return ts.tz_convert("UTC").tz_localize(None) if ts.tzinfo is not None else ts
    try:
        parts = _TS_SPLIT.split(ts_str.strip())
        h = int(parts[0]) if len(parts) > 0 else 0
        m = int(parts[1]) if len(parts) > 1 else 0
        s = int(parts[2]) if len(parts) > 2 else 0
        ms = int(parts[3]) if len(parts) > 3 else 0
        delta = pd.Timedelta(hours=h, minutes=m, seconds=s, milliseconds=ms)
        if session_start is not None:
            return session_start + delta
        return pd.Timestamp("2000-01-01") + delta
    except (ValueError, IndexError):
        return pd.NaT


def _parse_lap_time(value) -> float | None:
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        if ":" in s:
            parts = s.split(":")
            return float(parts[0]) * 60 + float(parts[1])
        return float(s)
    except (ValueError, IndexError):
        return None


def _parse_gap(value) -> float | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    upper = s.upper()
    # The leader's GapToLeader (and IntervalToPositionAhead) is its current lap,
    # "LAP 12". Every lapped-car spelling carries a count before the L/LAP
    # ("1L", "1 L", "+1 LAP", "+2 LAPS"), so a leading "LAP" means P1.
    if _LEADER_LAP.fullmatch(upper):
        return 0.0
    if "LAP" in upper or upper.endswith("L"):
        return float("nan")
    s = s.lstrip("+")
    try:
        return float(s)
    except ValueError:
        return None


def _safe_int(value) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _safe_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def _normalize_stints(raw) -> dict:
    """Convert Stints payload to ``{stint_index_str: dict}`` regardless of
    whether the feed sent a list or a dict."""
    if isinstance(raw, list):
        return {str(i): s for i, s in enumerate(raw) if isinstance(s, dict)}
    if isinstance(raw, dict):
        return raw
    return {}


def _normalize_timing_line(updates: dict) -> dict:
    """Normalise a single TimingData ``Lines`` update for clean merging.

    Like Stints, the ``Sectors`` field arrives as a **list** in the initial
    snapshot (indexed 0,1,2) but as an index-keyed **dict** (``{"0": {...}}``)
    in subsequent deltas. Converting the list form to a dict before merging
    keeps the snapshot's sector values and lets later deltas update them in
    place instead of replacing the whole field. Returns a shallow copy with
    only the rewritten key swapped, leaving the source dict untouched.
    """
    for key in _INDEXED_FIELDS:
        value = updates.get(key)
        if isinstance(value, list):
            updates = {**updates, key: {str(i): s for i, s in enumerate(value) if isinstance(s, dict)}}
    return updates


# Fields sent as a list in the snapshot and as an index-keyed dict in deltas.
# BestLapTimes and Stats are qualifying's per-segment (Q1/Q2/Q3) values.
_INDEXED_FIELDS = ("Sectors", "BestLapTimes", "Stats")


def timing_gaps(line: dict, session_part: int | None = None) -> tuple:
    """Raw (gap, interval) strings for a merged TimingData line, whatever the
    session. Races send GapToLeader / IntervalToPositionAhead; practice sends
    TimeDiffToFastest / TimeDiffToPositionAhead; qualifying sends those per
    segment under Stats, with a lowercase-t "TimeDifftoPositionAhead"."""
    if "GapToLeader" in line or "IntervalToPositionAhead" in line:
        return line.get("GapToLeader"), (line.get("IntervalToPositionAhead") or {}).get("Value")
    stats = line.get("Stats")
    if isinstance(stats, dict) and stats:
        seg = stats.get(str(session_part - 1)) if session_part else stats[max(stats, key=int)]
        seg = seg or {}
        return seg.get("TimeDiffToFastest"), seg.get("TimeDifftoPositionAhead", seg.get("TimeDiffToPositionAhead"))
    return line.get("TimeDiffToFastest"), line.get("TimeDiffToPositionAhead")


def _collect_stint_state(timing_app_entries) -> dict[str, dict]:
    """Replay TimingAppData to build cumulative stint state per driver."""
    drv_stints: dict[str, dict] = {}
    for _, data in timing_app_entries:
        for drv, updates in (data.get("Lines") or {}).items():
            stints = updates.get("Stints")
            if stints is None:
                continue
            norm = _normalize_stints(stints)
            if norm:
                _deep_merge(drv_stints.setdefault(drv, {}), norm)
    return drv_stints


def _stint_boundaries(drv_stints: dict, cur_laps: dict[str, int]) -> dict[str, list[dict]]:
    """Compute per-driver stint lap ranges from TotalLaps / StartLaps.

    Returns ``{driver_num_str: [{"compound", "lap_start", "lap_end",
    "start_laps", "stint"}, ...]}``.

    The ``TotalLaps`` field in the feed is cumulative tire wear (including
    pre-race laps from ``StartLaps``).  Stint length = TotalLaps − StartLaps.
    """
    result: dict[str, list[dict]] = {}
    for drv, stints in drv_stints.items():
        sorted_s = sorted(stints.items(), key=lambda x: int(x[0]))
        boundaries: list[dict] = []
        lap_cursor = 1
        for idx, (snum, sd) in enumerate(sorted_s):
            if not isinstance(sd, dict):
                continue
            start_laps = _safe_int(sd.get("StartLaps")) or 0
            total_laps = _safe_int(sd.get("TotalLaps")) or 0
            stint_len = max(0, total_laps - start_laps)

            lap_start = lap_cursor
            if idx + 1 < len(sorted_s) and stint_len > 0:
                lap_end = lap_start + stint_len - 1
            else:
                computed = (lap_start + stint_len - 1) if stint_len > 0 else lap_start
                lap_end = max(computed, cur_laps.get(drv, lap_start))

            boundaries.append({
                "stint": int(snum),
                "compound": sd.get("Compound", "UNKNOWN"),
                "lap_start": lap_start,
                "lap_end": lap_end,
                "start_laps": start_laps,
            })
            lap_cursor = lap_end + 1
        result[drv] = boundaries
    return result


# -- Public data functions (matching data/live.py contracts) ---------------


def drivers_from_entries(entries) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["driver_number", "name_acronym", "full_name",
                                   "team_name", "team_colour"])
    if not entries:
        return empty

    return drivers_from_state(_build_state(entries))


def drivers_from_state(state: dict) -> pd.DataFrame:
    """Driver table from an already-merged DriverList state."""
    empty = pd.DataFrame(columns=["driver_number", "name_acronym", "full_name",
                                   "team_name", "team_colour"])
    rows = []
    for num, info in state.items():
        if not isinstance(info, dict):
            continue
        dn = _safe_int(info.get("RacingNumber", num))
        if dn is None:
            continue
        rows.append({
            "driver_number": dn,
            "name_acronym": info.get("Tla", ""),
            "full_name": info.get("FullName", info.get("BroadcastName", "")),
            "team_name": info.get("TeamName", ""),
            "team_colour": str(info.get("TeamColour", "888888")).lstrip("#"),
        })
    return pd.DataFrame(rows) if rows else empty


_LAP_COLS = [
    "driver_number", "lap_number", "lap_duration",
    "duration_sector_1", "duration_sector_2", "duration_sector_3",
    "is_pit_out_lap", "date_start", "compound", "tyre_life", "position",
]


def laps_from_entries(timing, timing_app, session_start) -> pd.DataFrame:
    cols = _LAP_COLS
    empty = pd.DataFrame(columns=cols)
    if not timing:
        return empty

    drv_stint_state = _collect_stint_state(timing_app)

    # Get current lap per driver for boundary computation.
    cur_laps: dict[str, int] = {}
    for _, data in timing:
        for drv, updates in (data.get("Lines") or {}).items():
            nl = _safe_int(updates.get("NumberOfLaps"))
            if nl is not None:
                cur_laps[drv] = nl

    boundaries = _stint_boundaries(drv_stint_state, cur_laps)

    def _tire_at_lap(drv: str, lap: int) -> tuple[str | None, int | None]:
        for b in boundaries.get(drv, []):
            if b["lap_start"] <= lap <= b["lap_end"]:
                tyre_life = b["start_laps"] + (lap - b["lap_start"]) + 1
                return b["compound"], tyre_life
        return None, None

    drv_state: dict[str, dict] = {}
    laps: list[dict] = []

    for ts, data in timing:
        for drv, updates in (data.get("Lines") or {}).items():
            if drv not in drv_state:
                drv_state[drv] = {"_n": 0, "_pit_out": False}
            st = drv_state[drv]
            old_n = st["_n"]

            if updates.get("PitOut") in (True, "true", "True"):
                st["_pit_out"] = True

            _deep_merge(st, _normalize_timing_line(updates))
            new_n = _safe_int(st.get("NumberOfLaps"))
            if new_n is None:
                continue
            st["_n"] = new_n

            if new_n > old_n >= 0:
                sectors = st.get("Sectors", {})
                comp, tlife = _tire_at_lap(drv, new_n)
                laps.append({
                    "driver_number": int(drv),
                    "lap_number": new_n,
                    "lap_duration": _parse_lap_time(
                        (st.get("LastLapTime") or {}).get("Value")),
                    "duration_sector_1": _parse_lap_time(
                        (sectors.get("0") or {}).get("Value")),
                    "duration_sector_2": _parse_lap_time(
                        (sectors.get("1") or {}).get("Value")),
                    "duration_sector_3": _parse_lap_time(
                        (sectors.get("2") or {}).get("Value")),
                    "is_pit_out_lap": st.get("_pit_out", False),
                    "date_start": _parse_ts(ts, session_start),
                    "compound": comp,
                    "tyre_life": tlife,
                    "position": _safe_int(st.get("Position")),
                })
                st["_pit_out"] = False

    if not laps:
        return empty
    return pd.DataFrame(laps)[cols].reset_index(drop=True)


def intervals_from_entries(timing, session_start) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["driver_number", "gap_to_leader", "interval", "date"])
    if not timing:
        return empty

    drv_state: dict[str, dict] = {}
    rows: list[dict] = []

    part = None
    for ts, data in timing:
        part = _safe_int(data.get("SessionPart")) or part
        for drv, updates in (data.get("Lines") or {}).items():
            if drv not in drv_state:
                drv_state[drv] = {}
            _deep_merge(drv_state[drv], _normalize_timing_line(updates))
            st = drv_state[drv]

            gap_raw, iv_raw = timing_gaps(st, part)
            gap, iv = _parse_gap(gap_raw), _parse_gap(iv_raw)

            if gap is None and _safe_int(st.get("Position")) == 1:
                gap = 0.0
            # A retired car keeps its last numeric gap until the feed relabels
            # it laps down; that stale value must not be compared to anyone.
            if st.get("Retired") or st.get("Stopped"):
                gap = iv = float("nan")

            if gap is not None or iv is not None:
                rows.append({
                    "driver_number": int(drv),
                    "gap_to_leader": gap if gap is not None else float("nan"),
                    "interval": iv if iv is not None else float("nan"),
                    "date": _parse_ts(ts, session_start),
                })

    return pd.DataFrame(rows) if rows else empty


def positions_from_entries(timing, session_start) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["driver_number", "position", "date"])
    if not timing:
        return empty

    rows: list[dict] = []

    for ts, data in timing:
        for drv, updates in (data.get("Lines") or {}).items():
            pos = _safe_int(updates.get("Position"))
            if pos is not None:
                rows.append({
                    "driver_number": int(drv),
                    "position": pos,
                    "date": _parse_ts(ts, session_start),
                })

    if not rows:
        return empty
    df = pd.DataFrame(rows)
    df["position"] = df["position"].astype("Int64")
    return df


def classification_from_entries(timing) -> pd.DataFrame:
    cols = ["driver_number", "position", "status", "retired"]
    empty = pd.DataFrame(columns=cols)
    if not timing:
        return empty

    drv_state: dict[str, dict] = {}
    for _, data in timing:
        for drv, updates in (data.get("Lines") or {}).items():
            drv_state.setdefault(drv, {})
            _deep_merge(drv_state[drv], updates)
    return classification_from_lines(drv_state)


def classification_from_lines(drv_state: dict[str, dict]) -> pd.DataFrame:
    """Classification from already-merged per-driver TimingData lines."""
    cols = ["driver_number", "position", "status", "retired"]
    empty = pd.DataFrame(columns=cols)
    rows = []
    for drv, st in drv_state.items():
        dn = _safe_int(drv)
        if dn is None:
            continue
        rows.append({
            "driver_number": dn,
            "_pos": _safe_int(st.get("Position")),
            "_laps": _safe_int(st.get("NumberOfLaps")) or 0,
            "retired": bool(st.get("Retired") or st.get("Stopped")),
        })
    if not rows:
        return empty

    df = pd.DataFrame(rows)
    running = df[~df["retired"]].sort_values("_pos", na_position="last")
    out = df[df["retired"]].sort_values("_laps", ascending=False)
    ordered = pd.concat([running, out], ignore_index=True)
    ordered["position"] = pd.Series(range(1, len(ordered) + 1), dtype="Int64")
    ordered["status"] = ordered["retired"].map(lambda r: "Retired" if r else "Running")
    ordered["driver_number"] = ordered["driver_number"].astype("Int64")
    return ordered[cols]


def stints_from_entries(timing_app, timing) -> pd.DataFrame:
    cols = ["driver_number", "stint_number", "compound",
            "lap_start", "lap_end", "tyre_age_at_start"]
    empty = pd.DataFrame(columns=cols)
    if not timing_app:
        return empty

    drv_stints = _collect_stint_state(timing_app)
    if not drv_stints:
        return empty

    cur_laps: dict[str, int] = {}
    for _, data in timing:
        for drv, updates in (data.get("Lines") or {}).items():
            nl = _safe_int(updates.get("NumberOfLaps"))
            if nl is not None:
                cur_laps[drv] = nl

    bounds = _stint_boundaries(drv_stints, cur_laps)

    rows: list[dict] = []
    for drv, blist in bounds.items():
        for b in blist:
            rows.append({
                "driver_number": int(drv),
                "stint_number": b["stint"] + 1,
                "compound": b["compound"],
                "lap_start": b["lap_start"],
                "lap_end": b["lap_end"],
                "tyre_age_at_start": b["start_laps"],
            })

    return pd.DataFrame(rows) if rows else empty


def weather_from_entries(entries, session_start) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["date", "air_temperature", "track_temperature",
                                   "humidity", "rainfall", "wind_speed", "wind_direction"])
    if not entries:
        return empty

    rows: list[dict] = []
    for ts, data in entries:
        if not isinstance(data, dict):
            continue
        try:
            rainfall = bool(int(float(data.get("Rainfall", "0") or "0")))
        except (ValueError, TypeError):
            rainfall = False
        rows.append({
            "date": _parse_ts(ts, session_start),
            "air_temperature": _safe_float(data.get("AirTemp")),
            "track_temperature": _safe_float(data.get("TrackTemp")),
            "humidity": _safe_float(data.get("Humidity")),
            "rainfall": rainfall,
            "wind_speed": _safe_float(data.get("WindSpeed")),
            "wind_direction": _safe_float(data.get("WindDirection")),
        })

    if not rows:
        return empty
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def lap_count_from_entries(entries) -> tuple[int | None, int | None]:
    if not entries:
        return None, None

    state = _build_state(entries)
    return _safe_int(state.get("CurrentLap")), _safe_int(state.get("TotalLaps"))


def race_control_from_entries(entries) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["date", "message", "flag", "category"])
    if not entries:
        return empty

    all_msgs: list[dict] = []
    for _, data in entries:
        msgs = data.get("Messages", {})
        if isinstance(msgs, dict):
            for _, msg in sorted(msgs.items(),
                                 key=lambda x: int(x[0]) if x[0].isdigit() else 0):
                if isinstance(msg, dict):
                    all_msgs.append(msg)
        elif isinstance(msgs, list):
            all_msgs.extend(m for m in msgs if isinstance(m, dict))

    rows: list[dict] = []
    for msg in all_msgs:
        flag = msg.get("Flag")
        if flag in (None, "None", "nan", ""):
            flag = None
        rows.append({
            "date": pd.to_datetime(msg.get("Utc"), errors="coerce"),
            "message": msg.get("Message", ""),
            "flag": flag,
            "category": msg.get("Category", ""),
        })

    if not rows:
        return empty
    return pd.DataFrame(rows).sort_values("date", ascending=False).reset_index(drop=True)
