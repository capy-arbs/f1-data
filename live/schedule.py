"""Which F1 session is on track now, from FastF1's event schedule.

The SignalR feed always streams whatever session is live and can't be asked
for a particular one, so the live source decides when to record (and what to
call the recording) from the published schedule. No Streamlit import: the
live server runs outside it. ``data/live.py`` imports the window constants
from here so both apps agree on when a session is live.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

logger = logging.getLogger(__name__)

# Hours a session can stay live after its scheduled start (red flags, a
# suspended race). Practice and qualifying are an hour plus buffer.
LIVE_DURATIONS_H = {"Race": 3.0, "Sprint": 1.5}
DEFAULT_DURATION_H = 2.0
# Connect this early so the pre-session snapshot (grid, driver list, weather)
# is in the recording before the lights.
LEAD_TIME = pd.Timedelta(minutes=10)


@dataclass(frozen=True)
class Session:
    key: str            # "2026|Abu Dhabi Grand Prix|Race", data/live.py's format
    event: str
    name: str
    start: pd.Timestamp  # UTC, tz-naive

    @property
    def end(self) -> pd.Timestamp:
        return self.start + pd.Timedelta(hours=LIVE_DURATIONS_H.get(self.name, DEFAULT_DURATION_H))

    def is_live(self, now: pd.Timestamp) -> bool:
        return self.start - LEAD_TIME <= now <= self.end

    @property
    def slug(self) -> str:
        return "".join(c if c.isalnum() else "_" for c in self.key)


def sessions_from_schedule(sched: pd.DataFrame) -> list[Session]:
    out = []
    for _, evt in sched.iterrows():
        for i in range(1, 6):
            name, start = evt.get(f"Session{i}"), evt.get(f"Session{i}DateUtc")
            if not isinstance(name, str) or not name or pd.isna(start):
                continue
            start = pd.Timestamp(start)
            if start.tzinfo is not None:
                start = start.tz_convert("UTC").tz_localize(None)
            out.append(Session(
                key=f"{start.year}|{evt['EventName']}|{name}",
                event=str(evt["EventName"]), name=name, start=start,
            ))
    return sorted(out, key=lambda s: s.start)


def load_sessions(years: list[int]) -> list[Session]:
    """Sessions for each year whose schedule is published. A missing year
    (next season before its calendar is out) is skipped, not an error."""
    import fastf1

    out: list[Session] = []
    for year in years:
        try:
            sched = fastf1.get_event_schedule(year, include_testing=False)
        except Exception as exc:
            logger.warning("No %s schedule: %s", year, exc)
            continue
        out += sessions_from_schedule(sched)
    return sorted(out, key=lambda s: s.start)


def current_session(sessions: list[Session], now: pd.Timestamp) -> Session | None:
    live = [s for s in sessions if s.is_live(now)]
    # Back-to-back windows can overlap (a long race window and nothing else is
    # the usual case); the most recently started session is the one on track.
    started = [s for s in live if s.start <= now]
    return (started or live)[-1] if live else None


def next_session(sessions: list[Session], now: pd.Timestamp) -> Session | None:
    return next((s for s in sessions if s.start - LEAD_TIME > now), None)
