"""Past sessions: the recordings library and per-viewer replays.

Every viewer watching a past session gets their own ``ReplaySource`` and
``Hub`` (own speed, pause and lap), but viewers of the same recording share
one parsed copy of it: a full race is ~170 MB parsed, so the library keeps at
most ``CACHE_RECORDINGS`` in memory. Replays are refused while a live session
is being recorded, so the live feed always has the CPU (the service is capped
at half a core on the shared Pi).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass

from data.f1_signalr import _parse_line
from live.hub import Hub
from live.recording import Recording
from live.sources import ReplaySource

logger = logging.getLogger(__name__)

CACHE_RECORDINGS = 2
MAX_REPLAYS = 4
IDLE_S = 60.0
# Both the snapshot (JSON string) and delta (Python repr) spellings.
_CURRENT_LAP = re.compile(r"""CurrentLap['"]?\s*:\s*(\d+)""")


@dataclass(frozen=True)
class RecordingInfo:
    id: str             # file stem, e.g. "2026_Abu_Dhabi_Grand_Prix_Race"
    event: str
    session: str
    start: str | None   # SessionInfo.StartDate (local to the circuit)
    first_lap: int | None
    last_lap: int | None
    size: int
    mtime: float


def describe(path: str) -> RecordingInfo | None:
    """Label a recording from its own snapshot. None if it has no SessionInfo
    (not a session recording)."""
    info = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            parsed = _parse_line(line)
            if parsed is None:
                continue
            topic, ts, data = parsed
            if topic == "SessionInfo":
                info = data
                break
            if ts or i > 500:   # past the snapshot
                break
    if not info:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        laps = [int(m) for m in _CURRENT_LAP.findall(f.read())]
    st = os.stat(path)
    return RecordingInfo(
        id=os.path.splitext(os.path.basename(path))[0],
        event=(info.get("Meeting") or {}).get("Name") or "Unknown event",
        session=info.get("Name") or "",
        start=info.get("StartDate"),
        first_lap=min(laps) if laps else None,
        last_lap=max(laps) if laps else None,
        size=st.st_size,
        mtime=st.st_mtime,
    )


class RecordingLibrary:
    """The ``*.txt`` recordings in one directory, newest first."""

    def __init__(self, directory: str, exclude: Callable[[], str | None] = lambda: None):
        self.directory = directory
        self._exclude = exclude          # id of the recording being written right now
        self._described: dict[str, tuple[tuple, RecordingInfo | None]] = {}
        self._loaded: OrderedDict[str, Recording] = OrderedDict()
        self._lock = threading.Lock()
        self._load_locks: dict[str, threading.Lock] = {}

    def list(self) -> list[RecordingInfo]:
        out = []
        skip = self._exclude()
        for name in os.listdir(self.directory) if os.path.isdir(self.directory) else []:
            if not name.endswith(".txt") or name[:-4] == skip:
                continue
            path = os.path.join(self.directory, name)
            st = os.stat(path)
            key = (st.st_mtime, st.st_size)
            hit = self._described.get(name)
            if hit is None or hit[0] != key:
                hit = (key, describe(path))
                self._described[name] = hit
            if hit[1] is not None:
                out.append(hit[1])
        return sorted(out, key=lambda r: r.start or "", reverse=True)

    def load(self, rec_id: str) -> Recording:
        """Parsed recording, shared. KeyError for anything not in ``list()``
        (which also keeps ids from naming paths outside the directory)."""
        if rec_id not in {r.id for r in self.list()}:
            raise KeyError(rec_id)
        with self._lock:
            if rec_id in self._loaded:
                self._loaded.move_to_end(rec_id)
                return self._loaded[rec_id]
            per_id = self._load_locks.setdefault(rec_id, threading.Lock())
        with per_id:                      # two viewers starting together parse once
            with self._lock:
                if rec_id in self._loaded:
                    return self._loaded[rec_id]
            rec = Recording.load(os.path.join(self.directory, rec_id + ".txt"),
                                 cache_dir=os.path.join(self.directory, ".cache"))
            with self._lock:
                self._loaded[rec_id] = rec
                while len(self._loaded) > CACHE_RECORDINGS:
                    self._loaded.popitem(last=False)
            return rec

    def trim(self, keep: set[str]) -> None:
        """Drop parsed recordings not in ``keep`` from the cache, so a recording no
        replay uses does not sit in memory beside the ones replays pin."""
        with self._lock:
            for rec_id in [k for k in self._loaded if k not in keep]:
                del self._loaded[rec_id]


class ReplayError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Replay:
    id: str
    recording: str
    hub: Hub
    task: asyncio.Task

    @property
    def source(self) -> ReplaySource:
        return self.hub.source

    def status(self) -> dict:
        return {"id": self.id, "recording": self.recording, **asdict(self.source.status()),
                "build_ms": round(self.hub.build_ms, 1)}


class ReplayManager:
    def __init__(self, library: RecordingLibrary, tick_s: float, blocked: Callable[[], str | None]):
        self.library = library
        self.tick_s = tick_s
        self._blocked = blocked          # reason replays are unavailable, or None
        self.replays: dict[str, Replay] = {}
        self._starting: list[str] = []   # recordings of creates still loading

    def unavailable(self) -> str | None:
        return self._blocked()

    async def create(self, rec_id: str, lap: int | None = None) -> Replay:
        if reason := self._blocked():
            raise ReplayError(409, reason)
        self.reap()
        # Creates still loading count too: the checks and the claim below run with no
        # await between them, so requests arriving together cannot all pass.
        if len(self.replays) + len(self._starting) >= MAX_REPLAYS:
            raise ReplayError(503, "Too many replays running. Try again in a minute.")
        # A replay pins its parsed recording past cache eviction, so bound the
        # distinct recordings replays hold, not just the replay count.
        held = {r.recording for r in self.replays.values()} | set(self._starting)
        if rec_id not in held and len(held) >= CACHE_RECORDINGS:
            raise ReplayError(503, "Other past sessions are being replayed right now. "
                                   "Pick one of those or try again in a minute.")
        self._starting.append(rec_id)
        try:
            return await self._start(rec_id, lap, held | {rec_id})
        finally:
            self._starting.remove(rec_id)

    async def _start(self, rec_id: str, lap: int | None, keep: set[str]) -> Replay:
        self.library.trim(keep)
        try:
            recording = await asyncio.to_thread(self.library.load, rec_id)
        except KeyError:
            raise ReplayError(404, f"No recording {rec_id!r}") from None
        start = lap if lap in recording.lap_starts else None
        # Qualifying has no laps; open it at Q1's green light, not in the
        # quarter hour of empty garage before it.
        segment = 1 if start is None and 1 in recording.segment_starts else None
        source = await asyncio.to_thread(ReplaySource, recording, 1.0, start, segment)
        hub = Hub(source, self.tick_s)
        replay = Replay(secrets.token_urlsafe(9), rec_id, hub, asyncio.create_task(hub.run()))
        self.replays[replay.id] = replay
        logger.info("replay %s of %s started (%d running)", replay.id, rec_id, len(self.replays))
        return replay

    def get(self, replay_id: str) -> Replay:
        try:
            return self.replays[replay_id]
        except KeyError:
            raise ReplayError(404, "Replay ended. Start it again from the list.") from None

    def close(self, replay_id: str) -> None:
        replay = self.replays.pop(replay_id, None)
        if replay is not None:
            replay.task.cancel()

    def reap(self) -> None:
        """Close replays nobody has watched for ``IDLE_S``, and all of them
        once a live session starts."""
        blocked = self._blocked() is not None
        now = time.monotonic()
        for rid, r in list(self.replays.items()):
            if blocked or (r.hub.clients == 0 and now - r.hub.idle_since > IDLE_S):
                self.close(rid)

    async def run_reaper(self) -> None:
        while True:
            await asyncio.sleep(10)
            self.reap()

    def shutdown(self) -> None:
        for rid in list(self.replays):
            self.close(rid)
