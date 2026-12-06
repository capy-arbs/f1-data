"""Direct F1 live timing REST client.

Polls F1's static timing endpoints (livetiming.formula1.com/static/...) for
real-time data during active sessions.  Used as the primary data source when
FastF1's ``session.load()`` can't return data — i.e. during live races.

The static endpoints serve ``.jsonStream`` files: cumulative logs where each
line is a relative timestamp plus a JSON delta-update.  We replay all updates
to build the current state, then reshape into the DataFrame contracts that
``data/live.py`` consumers expect so pages don't need changes.
"""

from __future__ import annotations

import json
import logging
import re
import time as _time

import fastf1
import pandas as pd
import requests

from data import f1_signalr

logger = logging.getLogger(__name__)

BASE_URL = "https://livetiming.formula1.com"
_TIMEOUT = 10

_SHORT_TO_FULL = {
    "FP1": "Practice 1",
    "FP2": "Practice 2",
    "FP3": "Practice 3",
    "SQ": "Sprint Qualifying",
    "SS": "Sprint Shootout",
    "S": "Sprint",
    "Q": "Qualifying",
    "R": "Race",
}

_LAST_STATUS: dict = {"code": None, "message": None}
_SESSION_INFO_CACHE: dict[str, tuple[str | None, pd.Timestamp | None]] = {}
_STREAM_CACHE: dict[str, tuple[float, list]] = {}
_STREAM_CACHE_TTL = 5  # seconds — deduplicates within a single page render
_TS_SPLIT = re.compile(r"[:.]+")
_LEADER_LAP = re.compile(r"LAP\s*\d+")


def feed_status() -> dict:
    return dict(_LAST_STATUS)


# -- Path + HTTP infrastructure -------------------------------------------

def _get_session_info(session_key: str) -> tuple[str | None, pd.Timestamp | None]:
    """Return ``(url_path, session_start_utc)`` for a session key.

    Cached in module-level dict since session info doesn't change.
    """
    if session_key in _SESSION_INFO_CACHE:
        return _SESSION_INFO_CACHE[session_key]

    parts = str(session_key).split("|")
    if len(parts) != 3:
        _SESSION_INFO_CACHE[session_key] = (None, None)
        return None, None
    year, gp_name, ident = int(parts[0]), parts[1], parts[2]

    # ident may be a full name ("Race") or short identifier ("R").
    # Normalise to the full name for path construction.
    sname = _SHORT_TO_FULL.get(ident, ident)

    try:
        sched = fastf1.get_event_schedule(year, include_testing=False)
    except Exception:
        return None, None  # don't cache transient failures

    evt = sched[sched["EventName"] == gp_name]
    if evt.empty:
        _SESSION_INFO_CACHE[session_key] = (None, None)
        return None, None
    evt = evt.iloc[0]

    event_date = pd.Timestamp(evt["EventDate"]).strftime("%Y-%m-%d")

    session_date = None
    session_start = None
    for i in range(1, 6):
        col = f"Session{i}"
        dcol = f"Session{i}Date"
        if col not in evt.index or pd.isna(evt[col]):
            continue
        # Schedule uses full names; normalise both sides to compare.
        sched_full = _SHORT_TO_FULL.get(str(evt[col]), str(evt[col]))
        if sched_full == sname:
            raw_ts = pd.Timestamp(evt[dcol])
            session_date = raw_ts.strftime("%Y-%m-%d")
            if raw_ts.tzinfo is not None:
                session_start = raw_ts.tz_convert("UTC").tz_localize(None)
            else:
                session_start = raw_ts
            break

    if session_date is None:
        _SESSION_INFO_CACHE[session_key] = (None, None)
        return None, None

    path = f"/static/{year}/{event_date}_{gp_name}/{session_date}_{sname}/"
    path = path.replace(" ", "_")
    _SESSION_INFO_CACHE[session_key] = (path, session_start)
    return path, session_start


def _fetch_stream_raw(session_key: str, topic: str) -> list[tuple[str, dict]]:
    """Fetch a ``.jsonStream`` file and parse into ``(timestamp, data)`` pairs."""
    path, _ = _get_session_info(session_key)
    if path is None:
        _LAST_STATUS.update(code="error", message="Could not resolve session path")
        return []

    url = f"{BASE_URL}{path}{topic}"
    try:
        resp = requests.get(url, timeout=_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as e:
        _LAST_STATUS.update(code="error", message=f"F1 live timing: {e}")
        return []

    _LAST_STATUS.update(code=None, message=None)
    entries: list[tuple[str, dict]] = []
    for raw_line in resp.text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        brace = line.find("{")
        bracket = line.find("[")
        candidates = [x for x in (brace, bracket) if x >= 0]
        if not candidates:
            continue
        split_at = min(candidates)
        ts = line[:split_at]
        try:
            data = json.loads(line[split_at:])
        except json.JSONDecodeError:
            continue
        entries.append((ts, data))
    return entries


def _fetch_stream(session_key: str, topic: str) -> list[tuple[str, dict]]:
    """Entries for a topic — live SignalR recording first, static archive next.

    During a live session the static ``.jsonStream`` files don't exist yet (F1
    publishes them only after the session archives), so we prefer the live
    websocket recording captured by ``data/f1_signalr.py`` when one is present.
    Falls through to the cached static-archive HTTP fetch otherwise.
    """
    live = f1_signalr.topic_entries(session_key, topic)
    if live is not None:
        _LAST_STATUS.update(code=None, message=None)
        return live

    key = f"{session_key}|{topic}"
    now = _time.monotonic()
    cached = _STREAM_CACHE.get(key)
    if cached is not None:
        ts, data = cached
        if now - ts < _STREAM_CACHE_TTL:
            return data
    result = _fetch_stream_raw(session_key, topic)
    _STREAM_CACHE[key] = (now, result)
    return result


# -- State helpers --------------------------------------------------------

def _deep_merge(base: dict, update) -> dict:
    # Nested dicts are copied in, never aliased: stream entries are cached and
    # shared across calls (f1_signalr's tail cache, _STREAM_CACHE), so storing
    # a reference would let a later merge rewrite the cached delta itself.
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
    sectors = updates.get("Sectors")
    if isinstance(sectors, list):
        updates = {**updates,
                   "Sectors": {str(i): s for i, s in enumerate(sectors)
                               if isinstance(s, dict)}}
    return updates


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

def get_drivers(session_key) -> pd.DataFrame:
    return drivers_from_entries(_fetch_stream(session_key, "DriverList.jsonStream"))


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


def get_laps(session_key, driver_number: int | None = None) -> pd.DataFrame:
    empty = pd.DataFrame(columns=_LAP_COLS)

    timing = _fetch_stream(session_key, "TimingData.jsonStream")
    if not timing:
        return empty

    _, session_start = _get_session_info(session_key)
    timing_app = _fetch_stream(session_key, "TimingAppData.jsonStream")
    df = laps_from_entries(timing, timing_app, session_start)
    if driver_number is not None and not df.empty:
        df = df[df["driver_number"] == driver_number].reset_index(drop=True)
    return df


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


def get_intervals(session_key) -> pd.DataFrame:
    timing = _fetch_stream(session_key, "TimingData.jsonStream")
    if not timing:
        return intervals_from_entries(timing, None)
    _, session_start = _get_session_info(session_key)
    return intervals_from_entries(timing, session_start)


def intervals_from_entries(timing, session_start) -> pd.DataFrame:
    empty = pd.DataFrame(columns=["driver_number", "gap_to_leader", "interval", "date"])
    if not timing:
        return empty

    drv_state: dict[str, dict] = {}
    rows: list[dict] = []

    for ts, data in timing:
        for drv, updates in (data.get("Lines") or {}).items():
            if drv not in drv_state:
                drv_state[drv] = {}
            _deep_merge(drv_state[drv], updates)
            st = drv_state[drv]

            gap = _parse_gap(st.get("GapToLeader"))
            iv = _parse_gap((st.get("IntervalToPositionAhead") or {}).get("Value"))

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


def get_position(session_key) -> pd.DataFrame:
    timing = _fetch_stream(session_key, "TimingData.jsonStream")
    if not timing:
        return positions_from_entries(timing, None)
    _, session_start = _get_session_info(session_key)
    return positions_from_entries(timing, session_start)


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


def get_classification(session_key) -> pd.DataFrame:
    """Authoritative running order: still-running cars first (by live position),
    retired cars pushed to the back (by laps completed). F1's feed flags a car
    ``Retired``/``Stopped`` but keeps its last position, so we re-rank rather
    than trust the frozen number.
    """
    return classification_from_entries(_fetch_stream(session_key, "TimingData.jsonStream"))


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


def get_stints(session_key) -> pd.DataFrame:
    cols = ["driver_number", "stint_number", "compound",
            "lap_start", "lap_end", "tyre_age_at_start"]
    timing_app = _fetch_stream(session_key, "TimingAppData.jsonStream")
    if not timing_app:
        return pd.DataFrame(columns=cols)
    return stints_from_entries(timing_app, _fetch_stream(session_key, "TimingData.jsonStream"))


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


def get_pits(session_key) -> pd.DataFrame:
    stints_df = get_stints(session_key)
    empty = pd.DataFrame(columns=["driver_number", "lap_number", "pit_duration", "date"])
    if stints_df.empty:
        return empty

    rows: list[dict] = []
    for drv, grp in stints_df.groupby("driver_number"):
        grp = grp.sort_values("stint_number")
        for i in range(1, len(grp)):
            rows.append({
                "driver_number": int(drv),
                "lap_number": int(grp.iloc[i - 1]["lap_end"]),
                "pit_duration": float("nan"),
                "date": pd.NaT,
            })
    return pd.DataFrame(rows) if rows else empty


def get_weather(session_key) -> pd.DataFrame:
    entries = _fetch_stream(session_key, "WeatherData.jsonStream")
    if not entries:
        return weather_from_entries(entries, None)
    _, session_start = _get_session_info(session_key)
    return weather_from_entries(entries, session_start)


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


def get_lap_count(session_key) -> tuple[int | None, int | None]:
    """``(current_lap, total_laps)`` from the feed's ``LapCount`` topic.

    The snapshot carries both (``{"CurrentLap": 67, "TotalLaps": 70}``) and
    each subsequent delta ticks ``CurrentLap`` only, so merging snapshot over
    deltas gives the live lap against the scheduled distance. Either value is
    None when the topic hasn't arrived — practice and qualifying never send it.
    """
    return lap_count_from_entries(_fetch_stream(session_key, "LapCount.jsonStream"))


def lap_count_from_entries(entries) -> tuple[int | None, int | None]:
    if not entries:
        return None, None

    state = _build_state(entries)
    return _safe_int(state.get("CurrentLap")), _safe_int(state.get("TotalLaps"))


def get_race_control(session_key) -> pd.DataFrame:
    return race_control_from_entries(_fetch_stream(session_key, "RaceControlMessages.jsonStream"))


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
