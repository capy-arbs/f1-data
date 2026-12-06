"""Feed sources for the live server. A source owns a ``FeedState`` and advances
it; the server only asks for the state and a monotonically increasing
``version`` that changes whenever new records have been applied."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import pandas as pd

from data.feed_state import FeedState
from live.recording import Record, lap_start_times, load_records


@dataclass
class ReplayStatus:
    speed: float
    paused: bool
    feed_time: str | None
    progress: float          # 0..1 through the recording
    laps: list[int]          # seekable laps
    finished: bool


class ReplaySource:
    """Plays a recording against a virtual clock.

    Records are due at their own timestamps, made monotonic with a running max
    (a few records carry stale stamps; without this one of them would stall
    playback). The untimestamped snapshot is applied at t0. Seeking backwards
    rebuilds the state from the start, which is a one-off fold of the recording
    (about a second for a full race on x86).
    """

    def __init__(self, path: str, speed: float = 1.0, start_lap: int | None = None):
        self.path = path
        self.records: list[Record] = load_records(path)
        self._due = self._due_times(self.records)
        self._lap_starts = lap_start_times(self.records)
        self._lock = threading.Lock()
        self.speed = speed
        self.paused = False
        self.version = 0
        self._reset()
        if start_lap is not None:
            self.seek_lap(start_lap)

    @staticmethod
    def _due_times(records: list[Record]) -> list[pd.Timestamp]:
        due, latest = [], pd.NaT
        for r in records:
            t = r.time
            if t is not pd.NaT and (latest is pd.NaT or t > latest):
                latest = t
            due.append(latest)
        first = next((t for t in due if t is not pd.NaT), pd.NaT)
        return [first if t is pd.NaT else t for t in due]

    def _reset(self) -> None:
        self.state = FeedState()
        self._i = 0
        self._clock = self._due[0]
        self._wall = time.monotonic()
        self._apply_until(self._clock)

    def _apply_until(self, t: pd.Timestamp) -> bool:
        applied = False
        while self._i < len(self.records) and self._due[self._i] <= t:
            r = self.records[self._i]
            self.state.apply(r.topic, r.ts, r.data)
            self._i += 1
            applied = True
        if applied:
            self.version += 1
        return applied

    def advance(self) -> None:
        """Move the virtual clock forward by elapsed wall time x speed."""
        with self._lock:
            now = time.monotonic()
            elapsed, self._wall = now - self._wall, now
            if self.paused or self._i >= len(self.records):
                return
            self._clock += pd.Timedelta(seconds=elapsed * self.speed)
            self._apply_until(self._clock)

    def seek(self, t: pd.Timestamp) -> None:
        with self._lock:
            if t < self._clock:
                self._reset()
            self._clock = t
            self._wall = time.monotonic()
            self._apply_until(t)
            self.version += 1

    def seek_lap(self, lap: int) -> None:
        if lap not in self._lap_starts:
            raise ValueError(f"lap {lap} not in recording")
        self.seek(self._lap_starts[lap])

    def set(self, speed: float | None = None, paused: bool | None = None) -> None:
        with self._lock:
            self._wall = time.monotonic()
            if speed is not None:
                self.speed = max(0.1, min(speed, 600.0))
            if paused is not None:
                self.paused = paused

    def status(self) -> ReplayStatus:
        ft = self.state.feed_time
        return ReplayStatus(
            speed=self.speed,
            paused=self.paused,
            feed_time=None if ft is pd.NaT else ft.isoformat() + "Z",
            progress=self._i / max(1, len(self.records)),
            laps=sorted(self._lap_starts),
            finished=self._i >= len(self.records),
        )

    def lock(self) -> threading.Lock:
        return self._lock
