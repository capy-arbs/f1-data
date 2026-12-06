"""Load a SignalR recording and cut it at a point in the session.

Recordings are the files ``data/f1_signalr.py`` writes: one
``[topic, payload, ts]`` record per line, snapshot records first (``ts == ""``),
then deltas with absolute ISO timestamps in arrival order.
"""

from __future__ import annotations

import bisect
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pandas as pd

from data.f1_signalr import _parse_line

if TYPE_CHECKING:
    from data.feed_state import FeedState

# Replays keep a copy of their state every this many laps (shared per
# recording), so jumping laps refolds at most this many laps. A full-race
# state copies in ~5 ms (~50 ms on the Pi) and pickles to ~0.2 MB.
CHECKPOINT_LAPS = 10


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


def _parse_times(records: list[Record]) -> list[pd.Timestamp]:
    """``flc._parse_ts`` for every record (all ISO in recordings) in one
    vectorised call: naive UTC, NaT for the untimestamped snapshot."""
    if not records:
        return []
    s = pd.to_datetime(pd.Series([r.ts or None for r in records], dtype=object), format="ISO8601", utc=True)
    return s.dt.tz_localize(None).tolist()


def _load_cached(path: str, cache_dir: str | None) -> list[Record]:
    """``load_records``, through a JSON copy in ``cache_dir`` when given.

    Recordings are Python-literal lines (``ast.literal_eval``, ~10 s for a full
    race on the Pi); the JSON copy reads ~3x faster and is safe to load. It is
    keyed by the source's mtime and size, so a recording that grows is reparsed.
    """
    if cache_dir is None:
        return load_records(path)
    st = os.stat(path)
    key = [st.st_mtime_ns, st.st_size]
    cache = os.path.join(cache_dir, os.path.splitext(os.path.basename(path))[0] + ".json")
    try:
        with open(cache, encoding="utf-8") as f:
            if json.loads(f.readline()) == key:
                return [Record(*json.loads(line)) for line in f]
    except (OSError, ValueError):
        pass
    records = load_records(path)
    os.makedirs(cache_dir, exist_ok=True)
    tmp = f"{cache}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(key) + "\n")
        for r in records:
            f.write(json.dumps([r.topic, r.ts, r.data], separators=(",", ":")) + "\n")
    os.replace(tmp, cache)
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


def lap_start_times(records: list[Record], times: list[pd.Timestamp] | None = None) -> dict[int, pd.Timestamp]:
    """When the leader started each lap, from ``LapCount.CurrentLap`` deltas."""
    starts: dict[int, pd.Timestamp] = {}
    for i, r in enumerate(records):
        if r.topic == "LapCount" and r.ts:
            lap = r.data.get("CurrentLap")
            if isinstance(lap, int) and lap not in starts:
                starts[lap] = times[i] if times is not None else r.time
    return starts


def segment_start_times(records: list[Record], times: list[pd.Timestamp] | None = None) -> dict[int, pd.Timestamp]:
    """When each qualifying segment went green: the first ``SessionStatus``
    "Started" after ``TimingData.SessionPart`` moves to it. A red-flag restart
    within a segment doesn't move its start. Empty for other sessions."""
    starts: dict[int, pd.Timestamp] = {}
    part = None
    for i, r in enumerate(records):
        if not r.ts:
            continue
        if r.topic == "TimingData" and isinstance(r.data.get("SessionPart"), int):
            part = r.data["SessionPart"]
        elif r.topic == "SessionStatus" and r.data.get("Status") == "Started" and part and part not in starts:
            starts[part] = times[i] if times is not None else r.time
    return starts


def due_times(records: list[Record], times: list[pd.Timestamp] | None = None) -> list[pd.Timestamp]:
    """When each record is due in playback: its own timestamp, made monotonic
    with a running max (a few records carry stale stamps; without this one of
    them would stall playback). The untimestamped snapshot is due at t0."""
    due, latest = [], pd.NaT
    for i, r in enumerate(records):
        t = times[i] if times is not None else r.time
        if t is not pd.NaT and (latest is pd.NaT or t > latest):
            latest = t
        due.append(latest)
    first = next((t for t in due if t is not pd.NaT), pd.NaT)
    return [first if t is pd.NaT else t for t in due]


@dataclass(frozen=True)
class Recording:
    """A parsed recording plus its playback index, shared by every replay of
    the same file (a full race is ~170 MB parsed, ~8 MB on disk). The records
    never change; ``checkpoints`` fills in as replays pass checkpoint laps.

    ``times`` is each record's own timestamp, parsed once here rather than by
    every fold (it was a quarter of folding cost on the Pi)."""
    path: str
    records: list[Record]
    times: list[pd.Timestamp]
    due: list[pd.Timestamp]
    lap_starts: dict[int, pd.Timestamp]
    segment_starts: dict[int, pd.Timestamp] = field(default_factory=dict)
    # Record index -> state with records[:index] folded. Read-only once stored.
    checkpoints: dict[int, FeedState] = field(default_factory=dict, compare=False)

    @classmethod
    def load(cls, path: str, cache_dir: str | None = None) -> Recording:
        records = _load_cached(path, cache_dir)
        times = _parse_times(records)
        return cls(path, records, times, due_times(records, times), lap_start_times(records, times),
                   segment_start_times(records, times))

    def index_at(self, t: pd.Timestamp) -> int:
        """How many records are due at or before ``t``."""
        return bisect.bisect_right(self.due, t)

    @property
    def checkpoint_indexes(self) -> frozenset[int]:
        return frozenset(self.index_at(t) for lap, t in self.lap_starts.items() if lap % CHECKPOINT_LAPS == 0)
