"""Load a SignalR recording and cut it at a point in the session.

Recordings are the files ``data/f1_signalr.py`` writes: one
``[topic, payload, ts]`` record per line, snapshot records first (``ts == ""``),
then deltas with absolute ISO timestamps in arrival order.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import pandas as pd

from data.f1_signalr import _parse_line


@dataclass(frozen=True)
class Record:
    topic: str
    ts: str
    data: dict

    @property
    def time(self) -> pd.Timestamp:
        if not self.ts:
            return pd.NaT
        return pd.Timestamp(self.ts).tz_localize(None)


def load_records(path: str) -> list[Record]:
    records = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parsed = _parse_line(line)
            if parsed is not None:
                records.append(Record(*parsed))
    return records


def entries_by_topic(records: list[Record]) -> dict[str, list[tuple[str, dict]]]:
    """Group records into the ``{topic: [(ts, data), ...]}`` shape the
    ``f1_live_client.*_from_entries`` functions consume."""
    out: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for r in records:
        out[r.topic].append((r.ts, r.data))
    return out


def cut_at(records: list[Record], cutoff: pd.Timestamp) -> list[Record]:
    """Records as a live client would have seen them at ``cutoff``: the
    untimestamped snapshot plus every delta stamped at or before it."""
    return [r for r in records if not r.ts or r.time <= cutoff]


def lap_start_times(records: list[Record]) -> dict[int, pd.Timestamp]:
    """When the leader started each lap, from ``LapCount.CurrentLap`` deltas."""
    starts: dict[int, pd.Timestamp] = {}
    for r in records:
        if r.topic == "LapCount" and r.ts:
            lap = r.data.get("CurrentLap")
            if isinstance(lap, int) and lap not in starts:
                starts[lap] = r.time
    return starts


def due_times(records: list[Record]) -> list[pd.Timestamp]:
    """When each record is due in playback: its own timestamp, made monotonic
    with a running max (a few records carry stale stamps; without this one of
    them would stall playback). The untimestamped snapshot is due at t0."""
    due, latest = [], pd.NaT
    for r in records:
        t = r.time
        if t is not pd.NaT and (latest is pd.NaT or t > latest):
            latest = t
        due.append(latest)
    first = next((t for t in due if t is not pd.NaT), pd.NaT)
    return [first if t is pd.NaT else t for t in due]


@dataclass(frozen=True)
class Recording:
    """A parsed recording plus its playback index. Immutable once loaded, so
    every replay of the same file can share one copy (a full race is ~170 MB
    parsed, ~8 MB on disk)."""
    path: str
    records: list[Record]
    due: list[pd.Timestamp]
    lap_starts: dict[int, pd.Timestamp]

    @classmethod
    def load(cls, path: str) -> Recording:
        records = load_records(path)
        return cls(path, records, due_times(records), lap_start_times(records))
