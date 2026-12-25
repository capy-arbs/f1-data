"""Feed sources for the live server. A source owns a ``FeedState`` and advances
it; the server only asks for the state and a monotonically increasing
``version`` that changes whenever new records have been applied."""

from __future__ import annotations

import contextlib
import copy
import json
import logging
import os
import queue
import socket
import threading
import time
from dataclasses import dataclass

import pandas as pd
from signalrcore.messages.completion_message import CompletionMessage

from data.f1_signalr import FreeSignalRClient, _parse_line
from data.feed_state import FeedState
from live.recording import Recording, load_records
from live.schedule import Session, current_session, load_sessions, next_session

logger = logging.getLogger(__name__)


@dataclass
class ReplayStatus:
    speed: float
    paused: bool
    feed_time: str | None
    progress: float          # 0..1 through the recording
    laps: list[int]          # seekable laps
    segments: list[int]      # seekable qualifying segments (1-3)
    finished: bool


class ReplaySource:
    """Plays a recording against a virtual clock.

    Records are due at ``Recording.due`` (see ``due_times``). Takes a path
    or an already-loaded ``Recording``, shared so several replays of one file
    cost one copy. Folding through a checkpoint lap stores a copy of the state
    on the recording; seeking (either way) starts from the nearest stored
    checkpoint at or before the target, or from the start.
    """

    def __init__(self, recording: Recording | str, speed: float = 1.0, start_lap: int | None = None,
                 start_segment: int | None = None):
        if isinstance(recording, str):
            recording = Recording.load(recording)
        self.recording = recording
        self.path = recording.path
        self.records = recording.records
        self._times = recording.times
        self._due = recording.due
        self._marks = recording.checkpoint_indexes
        self._lap_starts = recording.lap_starts
        self._lock = threading.Lock()
        self.speed = speed
        self.paused = False
        self.version = 0
        self._reset()
        if start_lap is not None:
            self.seek_lap(start_lap)
        elif start_segment is not None:
            self.seek_segment(start_segment)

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
            self.state.apply(r.topic, r.ts, r.data, self._times[self._i])
            self._i += 1
            applied = True
            if self._i in self._marks and self._i not in self.recording.checkpoints:
                self.recording.checkpoints.setdefault(self._i, copy.deepcopy(self.state))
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
            self._clock += pd.Timedelta(elapsed * self.speed, unit="s")
            self._apply_until(self._clock)

    def seek(self, t: pd.Timestamp) -> None:
        with self._lock:
            target = self.recording.index_at(t)
            best = max((i for i in self.recording.checkpoints if i <= target), default=0)
            if t < self._clock or best > self._i:
                if best:
                    self.state = copy.deepcopy(self.recording.checkpoints[best])
                    self._i = best
                else:
                    self._reset()
            self._clock = t
            self._wall = time.monotonic()
            self._apply_until(t)
            self.version += 1

    def seek_lap(self, lap: int) -> None:
        if lap not in self._lap_starts:
            raise ValueError(f"lap {lap} not in recording")
        self.seek(self._lap_starts[lap])

    def seek_segment(self, part: int) -> None:
        if part not in self.recording.segment_starts:
            raise ValueError(f"Q{part} not in recording")
        self.seek(self.recording.segment_starts[part])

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
            segments=sorted(self.recording.segment_starts),
            finished=self._i >= len(self.records),
        )

    def lock(self) -> threading.Lock:
        return self._lock


# -- Live ---------------------------------------------------------------------

# The feed sends a Heartbeat every 15s (max gap 17.3s across the Abu Dhabi
# 2026 race, and no gap between any two records over 15.1s), so three missed
# heartbeats means the socket is dead even if it still reports connected.
# Abu Dhabi sat half-dead for ~5 minutes before the old recorder noticed.
SILENCE_S = 45.0
CHECK_S = 15.0
SCHEDULE_REFRESH_S = 6 * 3600


class _FeedClient(FreeSignalRClient):
    """SignalR client that hands every record to a callback as well as
    appending it to the session archive, and that can be stopped from outside.

    Records are formatted exactly as FastF1 writes them, so the archive is a
    normal recording (replayable with ``ReplaySource``) and the callback sees
    the same lines ``load_records`` would parse from it.
    """

    def __init__(self, archive_path: str, on_line):
        # timeout=0: the LiveSource watchdog owns silence detection.
        super().__init__(filename=archive_path, filemode="a", timeout=0)
        self._on_line = on_line
        self._kill = threading.Event()

    def _on_message(self, msg):
        if self._stop:
            return
        self._t_last_message = time.time()
        if isinstance(msg, CompletionMessage):
            lines = [str([k, json.dumps(v), ""]) for k, v in msg.result.items()]
        elif isinstance(msg, list):
            lines = [str(msg)]
        else:
            return
        self._output_file.write("\n".join(lines) + "\n")
        self._output_file.flush()
        for line in lines:
            self._on_line(line)

    def _supervise(self):
        self._kill.wait()
        # FastF1 then calls connection.stop(), which in signalrcore 1.0 closes
        # the socket and joins its receive thread. close() does not wake a
        # recv() blocked in another thread on Linux, so that join hangs until
        # the server next sends something (forever, on a dead socket).
        # shutdown() does wake it.
        transport = getattr(self._connection, "transport", None)
        sock = getattr(getattr(transport, "_client", None), "sock", None)
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

    def kill(self) -> None:
        self._kill.set()


@dataclass
class _Connection:
    client: _FeedClient
    thread: threading.Thread
    started: float


class LiveSource:
    """Records the live F1 feed whenever the schedule says a session is on,
    folding each record into ``state`` as it arrives.

    - Starts on its own from the schedule (bug 4: the Streamlit recorder only
      started when someone opened the page).
    - Archives every session to ``archive_dir/<session>.txt`` in append mode,
      so a reconnect or a restart adds to the recording instead of truncating
      it (bug 13). A restart mid-session rebuilds state from that archive.
    - Reconnects a socket that has gone silent for ``SILENCE_S``, or whose
      thread died, while the session window is open.

    A new session gets a fresh ``FeedState``. Between sessions the last one's
    final state stays on screen.
    """

    def __init__(self, archive_dir: str, sessions_loader=load_sessions, client_cls=_FeedClient,
                 clock=time.time):
        self.archive_dir = archive_dir
        self._load_sessions = sessions_loader
        self._client_cls = client_cls
        self._clock = clock
        self._lock = threading.Lock()
        self._inbox: queue.SimpleQueue = queue.SimpleQueue()
        self._stop = threading.Event()
        self.state = FeedState()
        self.version = 0
        self.session: Session | None = None
        self.reconnects = 0
        self.last_error: str | None = None
        self._conn: _Connection | None = None
        self._last_line = 0.0
        self._sessions: list[Session] = []
        self._sessions_at: float | None = None
        os.makedirs(archive_dir, exist_ok=True)

    # -- lifecycle -------------------------------------------------------------

    def start(self) -> None:
        threading.Thread(target=self._supervise, name="f1-live-supervisor", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._disconnect()

    def _supervise(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("live supervisor check failed")
            self._stop.wait(CHECK_S)

    def _now(self) -> pd.Timestamp:
        return pd.Timestamp(self._clock(), unit="s")

    def check(self) -> None:
        """One supervisor pass: refresh the schedule, then connect, reconnect
        or disconnect so the recorder matches what is on track."""
        now = self._now()
        if self._sessions_at is None or self._clock() - self._sessions_at > SCHEDULE_REFRESH_S:
            sessions = self._load_sessions([now.year, now.year + 1])
            if sessions:
                self._sessions, self._sessions_at = sessions, self._clock()
        live = current_session(self._sessions, now)
        if live is None:
            self._disconnect()
            return
        if live != self.session:
            self._disconnect()
            state = self._restore(live)
            with self._lock:
                self.session, self.state = live, state
                self.version += 1
        conn = self._conn
        if conn is not None and conn.thread.is_alive():
            quiet_since = max(self._last_line, conn.started)
            if self._clock() - quiet_since < SILENCE_S:
                return
            logger.warning("live feed silent for %.0fs, reconnecting", self._clock() - quiet_since)
        if conn is not None:
            self.reconnects += 1
        self._disconnect()
        self._connect(live)

    def _restore(self, session: Session) -> FeedState:
        """State rebuilt from the session's archive, if a previous process
        recorded part of it. A reconnect's snapshot restores current timing
        but not lap history, which Time-to-Strike's pace needs."""
        state = FeedState()
        path = self.archive_path(session)
        if os.path.exists(path):
            for r in load_records(path):
                state.apply(r.topic, r.ts, r.data)
            logger.info("restored %d records for %s from %s", state.records, session.key, path)
        return state

    def _connect(self, session: Session) -> None:
        client = None

        def on_line(line: str) -> None:
            # A replaced client can still deliver a few lines while it shuts
            # down; they belong to the old connection (maybe the old session).
            conn = self._conn
            if conn is not None and conn.client is client:
                self._on_line(line)

        client = self._client_cls(self.archive_path(session), on_line)
        thread = threading.Thread(target=self._run_client, args=(client,), name="f1-live-feed", daemon=True)
        self._conn = _Connection(client, thread, self._clock())
        thread.start()
        logger.info("recording %s -> %s", session.key, self.archive_path(session))

    def _run_client(self, client) -> None:
        try:
            client.start()
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            logger.warning("live feed client ended: %s", self.last_error)

    def _disconnect(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            conn.client.kill()
            conn.thread.join(timeout=5)

    def live_recording_id(self) -> str | None:
        """Recording id (file stem) of the session being recorded right now,
        None outside a session window."""
        return self.session.slug if self._conn is not None and self.session else None

    def archive_path(self, session: Session) -> str:
        return os.path.join(self.archive_dir, f"{session.slug}.txt")

    # -- data ------------------------------------------------------------------

    def _on_line(self, line: str) -> None:
        self._last_line = self._clock()
        parsed = _parse_line(line)
        if parsed is not None:
            self._inbox.put(parsed)

    def advance(self) -> None:
        with self._lock:
            applied = False
            while True:
                try:
                    topic, ts, data = self._inbox.get_nowait()
                except queue.Empty:
                    break
                self.state.apply(topic, ts, data)
                applied = True
            if applied:
                self.version += 1

    def lock(self) -> threading.Lock:
        return self._lock

    def status(self) -> dict:
        conn = self._conn
        now = self._now()
        nxt = next_session(self._sessions, now)
        return {
            "mode": "live",
            "session": self.session.key if self.session else None,
            "recording": conn is not None and conn.thread.is_alive(),
            "connected": bool(conn and getattr(conn.client, "_is_connected", False)),
            "last_record_age_s": round(self._clock() - self._last_line, 1) if self._last_line else None,
            "reconnects": self.reconnects,
            "last_error": self.last_error,
            "next_session": {"key": nxt.key, "start": nxt.start.isoformat() + "Z"} if nxt else None,
        }
