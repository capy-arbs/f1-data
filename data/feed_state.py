"""Incremental live-timing state: each feed record is folded in exactly once.

``f1_live_client``'s ``*_from_entries`` functions rebuild their output by
walking every entry since the session began, and the Streamlit page calls ~11
of them per tick, so a tick costs O(session length). That is bug 11 in
``docs/RACE_LOG_2026_ABU_DHABI.md`` (10s -> 90s per render over the Abu Dhabi
race). ``FeedState.apply`` does the same per-record work once and keeps only
what consumers read, so producing a view costs O(drivers + laps), not
O(records).

Semantics deliberately mirror the ``*_from_entries`` functions (parity is
pinned in ``tests/test_feed_state.py``); fixes to that behaviour belong in
both places until the Streamlit page is retired.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from data import f1_live_client as flc

_MERGED_TOPICS = (
    "DriverList", "SessionInfo", "SessionStatus", "TrackStatus", "LapCount",
    "ExtrapolatedClock", "WeatherData",
)
_LINE_TOPICS = ("TimingStats",)


@dataclass
class _Latest:
    """Latest row per driver under ``sort_values('date', na_position='first')
    .groupby().tail(1)``: highest timestamp wins, the untimestamped snapshot
    (NaT) only when nothing newer exists, later arrival wins a tie."""
    date: pd.Timestamp
    values: dict

    def offer(self, date: pd.Timestamp, values: dict) -> None:
        if date is pd.NaT:
            if self.date is pd.NaT:
                self.date, self.values = date, values
            return
        if self.date is pd.NaT or date >= self.date:
            self.date, self.values = date, values


@dataclass
class FeedState:
    session_start: pd.Timestamp | None = None
    records: int = 0
    feed_time: pd.Timestamp = pd.NaT

    merged: dict[str, dict] = field(default_factory=dict)
    lines: dict[str, dict] = field(default_factory=dict)          # TimingData, normalised
    app_lines: dict[str, dict] = field(default_factory=dict)      # TimingAppData
    other_lines: dict[str, dict[str, dict]] = field(default_factory=dict)
    stints: dict[str, dict] = field(default_factory=dict)         # _collect_stint_state
    cur_laps: dict[str, int] = field(default_factory=dict)
    race_control: list[dict] = field(default_factory=list)
    session_part: int | None = None                               # qualifying segment, 1-3
    entries_per_part: list[int] = field(default_factory=list)     # TimingData NoEntries
    _rc_seen: set[tuple] = field(default_factory=set)

    _lap_counter: dict[str, dict] = field(default_factory=dict)   # {"n": int, "pit_out": bool}
    _lap_rows: list[dict] = field(default_factory=list)
    _intervals: dict[int, _Latest] = field(default_factory=dict)
    _positions: dict[int, _Latest] = field(default_factory=dict)
    _laps_cache: tuple | None = None
    _drivers_cache: tuple | None = None
    _stints_cache: tuple | None = None
    _stints_version: int = 0
    _driverlist_version: int = 0

    # -- folding -------------------------------------------------------------

    @classmethod
    def from_entries(cls, entries: dict[str, list[tuple[str, dict]]], session_start=None) -> FeedState:
        state = cls(session_start=session_start)
        for topic, topic_entries in entries.items():
            for ts, data in topic_entries:
                state.apply(topic, ts, data)
        return state

    def apply(self, topic: str, ts: str, data: dict, date: pd.Timestamp | None = None) -> None:
        """Fold one record. ``date`` is ``ts`` already parsed, for callers that
        fold the same records many times (replays)."""
        self.records += 1
        if date is None:
            date = flc._parse_ts(ts, self.session_start)
        if date is not pd.NaT and (self.feed_time is pd.NaT or date > self.feed_time):
            self.feed_time = date

        if topic == "TimingData":
            self._apply_timing(date, data)
        elif topic == "TimingAppData":
            self._apply_timing_app(data)
        elif topic == "RaceControlMessages":
            self._apply_race_control(data)
        elif topic in _MERGED_TOPICS:
            flc._deep_merge(self.merged.setdefault(topic, {}), data)
            if topic == "DriverList":
                self._driverlist_version += 1
        elif topic in _LINE_TOPICS:
            target = self.other_lines.setdefault(topic, {})
            for drv, upd in (data.get("Lines") or {}).items():
                if isinstance(upd, dict):
                    flc._deep_merge(target.setdefault(drv, {}), upd)

    def _apply_timing(self, date: pd.Timestamp, data: dict) -> None:
        part = flc._safe_int(data.get("SessionPart"))
        if part:
            self.session_part = part
        entries = data.get("NoEntries")
        if isinstance(entries, list):
            entries = dict(enumerate(entries))
        if isinstance(entries, dict):
            for k, n in entries.items():
                i, n = flc._safe_int(k), flc._safe_int(n)
                if i is not None and n:
                    self.entries_per_part += [0] * (i + 1 - len(self.entries_per_part))
                    self.entries_per_part[i] = n
        for drv, upd in (data.get("Lines") or {}).items():
            if not isinstance(upd, dict):
                continue
            line = self.lines.setdefault(drv, {})
            counter = self._lap_counter.setdefault(drv, {"n": 0, "pit_out": False})
            old_n = counter["n"]
            if upd.get("PitOut") in (True, "true", "True"):
                counter["pit_out"] = True
            flc._deep_merge(line, flc._normalize_timing_line(upd))

            raw_n = flc._safe_int(upd.get("NumberOfLaps"))
            if raw_n is not None:
                self.cur_laps[drv] = raw_n

            num = flc._safe_int(drv)
            if num is not None:
                self._offer_interval(num, date, line)
                pos = flc._safe_int(upd.get("Position"))
                if pos is not None:
                    self._positions.setdefault(num, _Latest(pd.NaT, {})).offer(date, {"position": pos})

            new_n = flc._safe_int(line.get("NumberOfLaps"))
            if new_n is None:
                continue
            counter["n"] = new_n
            if new_n > old_n >= 0:
                sectors = line.get("Sectors", {})
                self._lap_rows.append({
                    "driver_number": int(drv),
                    "lap_number": new_n,
                    "lap_duration": flc._parse_lap_time((line.get("LastLapTime") or {}).get("Value")),
                    "duration_sector_1": flc._parse_lap_time((sectors.get("0") or {}).get("Value")),
                    "duration_sector_2": flc._parse_lap_time((sectors.get("1") or {}).get("Value")),
                    "duration_sector_3": flc._parse_lap_time((sectors.get("2") or {}).get("Value")),
                    "is_pit_out_lap": counter["pit_out"],
                    "date_start": date,
                    "position": flc._safe_int(line.get("Position")),
                })
                counter["pit_out"] = False

    def _offer_interval(self, num: int, date: pd.Timestamp, line: dict) -> None:
        gap_raw, iv_raw = flc.timing_gaps(line, self.session_part)
        gap, iv = flc._parse_gap(gap_raw), flc._parse_gap(iv_raw)
        if gap is None and flc._safe_int(line.get("Position")) == 1:
            gap = 0.0
        if line.get("Retired") or line.get("Stopped"):
            gap = iv = float("nan")
        if gap is None and iv is None:
            return
        self._intervals.setdefault(num, _Latest(pd.NaT, {})).offer(date, {
            "gap_to_leader": gap if gap is not None else float("nan"),
            "interval": iv if iv is not None else float("nan"),
        })

    def _apply_timing_app(self, data: dict) -> None:
        for drv, upd in (data.get("Lines") or {}).items():
            if not isinstance(upd, dict):
                continue
            flc._deep_merge(self.app_lines.setdefault(drv, {}), upd)
            raw = upd.get("Stints")
            if raw is not None:
                norm = flc._normalize_stints(raw)
                if norm:
                    flc._deep_merge(self.stints.setdefault(drv, {}), norm)
                    self._stints_version += 1

    def _apply_race_control(self, data: dict) -> None:
        msgs = data.get("Messages", {})
        if isinstance(msgs, dict):
            items = [m for _, m in sorted(msgs.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 0)]
        elif isinstance(msgs, list):
            items = msgs
        else:
            return
        # A reconnect resends the whole message history in its snapshot.
        for m in items:
            if not isinstance(m, dict):
                continue
            key = (m.get("Utc"), m.get("Category"), m.get("Message"))
            if key not in self._rc_seen:
                self._rc_seen.add(key)
                self.race_control.append(m)

    # -- frames (same columns as f1_live_client.*_from_entries) --------------

    def drivers_df(self) -> pd.DataFrame:
        if self._drivers_cache is None or self._drivers_cache[0] != self._driverlist_version:
            df = flc.drivers_from_state(self.merged.get("DriverList") or {})
            self._drivers_cache = (self._driverlist_version, df)
        return self._drivers_cache[1]

    def latest_intervals_df(self) -> pd.DataFrame:
        """One row per driver: what ``data.live.latest_intervals`` returns."""
        rows = [{"driver_number": n, **lt.values, "date": lt.date} for n, lt in self._intervals.items()]
        return pd.DataFrame(rows, columns=["driver_number", "gap_to_leader", "interval", "date"])

    def latest_positions_df(self) -> pd.DataFrame:
        rows = [{"driver_number": n, **lt.values, "date": lt.date} for n, lt in self._positions.items()]
        df = pd.DataFrame(rows, columns=["driver_number", "position", "date"])
        df["position"] = df["position"].astype("Int64")
        return df

    def laps_df(self) -> pd.DataFrame:
        key = (len(self._lap_rows), self._stints_version, tuple(sorted(self.cur_laps.items())))
        if self._laps_cache is not None and self._laps_cache[0] == key:
            return self._laps_cache[1]
        if not self._lap_rows:
            df = pd.DataFrame(columns=flc._LAP_COLS)
        else:
            boundaries = flc._stint_boundaries(self.stints, self.cur_laps)
            rows = []
            for r in self._lap_rows:
                comp, tlife = None, None
                for b in boundaries.get(str(r["driver_number"]), []):
                    if b["lap_start"] <= r["lap_number"] <= b["lap_end"]:
                        comp = b["compound"]
                        tlife = b["start_laps"] + (r["lap_number"] - b["lap_start"]) + 1
                        break
                rows.append({**r, "compound": comp, "tyre_life": tlife})
            df = pd.DataFrame(rows)[flc._LAP_COLS]
        self._laps_cache = (key, df)
        return df

    def stints_df(self) -> pd.DataFrame:
        """Cached until a stint update or a lap count change (the current
        stint's ``lap_end`` follows the driver's lap count)."""
        key = (self._stints_version, tuple(sorted(self.cur_laps.items())))
        if self._stints_cache is None or self._stints_cache[0] != key:
            self._stints_cache = (key, self._build_stints_df())
        return self._stints_cache[1]

    def _build_stints_df(self) -> pd.DataFrame:
        cols = ["driver_number", "stint_number", "compound", "lap_start", "lap_end", "tyre_age_at_start"]
        bounds = flc._stint_boundaries(self.stints, self.cur_laps) if self.stints else {}
        rows = [{
            "driver_number": int(drv), "stint_number": b["stint"] + 1, "compound": b["compound"],
            "lap_start": b["lap_start"], "lap_end": b["lap_end"], "tyre_age_at_start": b["start_laps"],
        } for drv, blist in bounds.items() for b in blist]
        return pd.DataFrame(rows, columns=cols)

    def classification_df(self) -> pd.DataFrame:
        return flc.classification_from_lines(self.lines)

    def lap_count(self) -> tuple[int | None, int | None]:
        lc = self.merged.get("LapCount")
        return flc.lap_count_from_entries([("", lc)] if lc else [])
