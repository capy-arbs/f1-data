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
# Pre-season testing days run ~9h from the scheduled start.
TESTING_DURATION_H = 9.5
# Connect this early so the pre-session snapshot (grid, driver list, weather)
# is in the recording before the lights.
LEAD_TIME = pd.Timedelta(10, unit="min")


@dataclass(frozen=True)
class Session:
    key: str            # "2026|Abu Dhabi Grand Prix|Race"; also names the recording
    event: str
    name: str
    start: pd.Timestamp  # UTC, tz-naive
    testing: bool = False

    @property
    def kind(self) -> str:
        """race, sprint, qualifying, practice or testing."""
        if self.testing:
            return "testing"
        if self.name in ("Race", "Sprint"):
            return self.name.lower()
        if "Qualifying" in self.name or "Shootout" in self.name:
            return "qualifying"
        return "practice"

    @property
    def end(self) -> pd.Timestamp:
        if self.testing:
            return self.start + pd.Timedelta(TESTING_DURATION_H, unit="h")
        return self.start + pd.Timedelta(LIVE_DURATIONS_H.get(self.name, DEFAULT_DURATION_H), unit="h")

    def is_live(self, now: pd.Timestamp) -> bool:
        return self.start - LEAD_TIME <= now <= self.end

    @property
    def slug(self) -> str:
        return "".join(c if c.isalnum() else "_" for c in self.key)


def _utc(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    return ts.tz_convert("UTC").tz_localize(None) if ts.tzinfo is not None else ts


def _testing_names(sched: pd.DataFrame) -> dict:
    """Distinct names for testing events. FastF1 calls every test "Pre-Season
    Testing" with sessions "Practice 1-3" (2026 had two such weeks), which
    would give both weeks the same session keys and so the same recording."""
    tests = [(i, evt) for i, evt in sched.iterrows() if evt.get("EventFormat") == "testing"]
    tests.sort(key=lambda t: min((_utc(t[1][f"Session{n}DateUtc"]) for n in range(1, 6)
                                  if not pd.isna(t[1].get(f"Session{n}DateUtc"))), default=pd.Timestamp.max))
    numbered = len(tests) > 1
    return {i: f"{evt['EventName']} {k}" if numbered else str(evt["EventName"])
            for k, (i, evt) in enumerate(tests, start=1)}


def sessions_from_schedule(sched: pd.DataFrame) -> list[Session]:
    testing = _testing_names(sched)
    out = []
    for idx, evt in sched.iterrows():
        day = 0
        for i in range(1, 6):
            name, start = evt.get(f"Session{i}"), evt.get(f"Session{i}DateUtc")
            if not isinstance(name, str) or not name or pd.isna(start):
                continue
            start = _utc(start)
            event = testing.get(idx, str(evt["EventName"]))
            if idx in testing:
                day += 1
                name = f"Day {day}"
            out.append(Session(
                key=f"{start.year}|{event}|{name}",
                event=event, name=name, start=start, testing=idx in testing,
            ))
    return sorted(out, key=lambda s: s.start)


def load_sessions(years: list[int]) -> list[Session]:
    """Sessions for each year whose schedule is published. A missing year
    (next season before its calendar is out) is skipped, not an error."""
    import fastf1

    out: list[Session] = []
    for year in years:
        try:
            sched = fastf1.get_event_schedule(year, include_testing=True)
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
