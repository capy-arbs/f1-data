"""LiveSource lifecycle against a fake feed client: schedule-driven start
(bug 4), append-only archive (bug 13), silence watchdog, session changes."""

import os
import threading

import pandas as pd
import pytest
from starlette.testclient import TestClient

from live import sources
from live.schedule import LEAD_TIME, Session, current_session, next_session, sessions_from_schedule
from live.server import create_app
from live.sources import LiveSource

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "signalr_p2_sample.txt")
with open(FIXTURE, encoding="utf-8") as f:
    LINES = [ln.rstrip("\n") for ln in f if ln.strip()]

FP2 = Session("2026|Test Grand Prix|Practice 2", "Test Grand Prix", "Practice 2", pd.Timestamp("2026-06-05 13:00"))
RACE = Session("2026|Test Grand Prix|Race", "Test Grand Prix", "Race", pd.Timestamp("2026-06-07 13:00"))


class FakeClient:
    """Writes the fixture to the archive and hands each line over, like
    _FeedClient, then idles until killed."""
    instances: list["FakeClient"] = []

    def __init__(self, path, on_line):
        self.path, self.on_line = path, on_line
        self._is_connected = False
        self._kill = threading.Event()
        self.delivered = threading.Event()
        FakeClient.instances.append(self)

    def start(self):
        self._is_connected = True
        with open(self.path, "a", encoding="utf-8") as f:
            for line in LINES:
                f.write(line + "\n")
                self.on_line(line)
        self.delivered.set()
        self._kill.wait()

    def kill(self):
        self._kill.set()


class Clock:
    def __init__(self, at):
        self.t = pd.Timestamp(at).timestamp()

    def __call__(self):
        return self.t


@pytest.fixture
def make(tmp_path):
    FakeClient.instances = []
    made = []

    def _make(at, sessions=(FP2, RACE)):
        clock = Clock(at)
        src = LiveSource(str(tmp_path), sessions_loader=lambda years: list(sessions),
                         client_cls=FakeClient, clock=clock)
        made.append(src)
        return src, clock

    yield _make
    for src in made:
        src.stop()


def _deliver(src):
    assert FakeClient.instances[-1].delivered.wait(5)
    src.advance()


# -- schedule -----------------------------------------------------------------

def test_sessions_from_schedule_uses_utc_and_skips_blanks():
    sched = pd.DataFrame([{
        "EventName": "Test Grand Prix",
        "Session1": "Practice 1", "Session1DateUtc": pd.Timestamp("2026-06-05 09:30"),
        "Session2": "", "Session2DateUtc": pd.NaT,
        "Session3": None, "Session3DateUtc": pd.NaT,
        "Session4": "Qualifying", "Session4DateUtc": pd.Timestamp("2026-06-06 14:00", tz="UTC"),
        "Session5": "Race", "Session5DateUtc": pd.Timestamp("2026-06-07 13:00"),
    }])
    got = sessions_from_schedule(sched)
    assert [s.name for s in got] == ["Practice 1", "Qualifying", "Race"]
    assert got[1].start == pd.Timestamp("2026-06-06 14:00")
    assert got[2].key == "2026|Test Grand Prix|Race"


def _testing_event(start):
    days = [pd.Timestamp(start) + pd.Timedelta(d, unit="D") for d in range(3)]
    return {"EventName": "Pre-Season Testing", "EventFormat": "testing",
            **{f"Session{i}": f"Practice {i}" for i in (1, 2, 3)},
            **{f"Session{i}DateUtc": days[i - 1] for i in (1, 2, 3)},
            "Session4": "", "Session4DateUtc": pd.NaT, "Session5": "", "Session5DateUtc": pd.NaT}


def test_two_testing_weeks_get_distinct_sessions():
    # 2026's real shape: two events both called "Pre-Season Testing", each with
    # "Practice 1-3". Without renaming, week 2 would append to week 1's files.
    race = {"EventName": "Australian Grand Prix", "EventFormat": "conventional",
            "Session1": "Practice 1", "Session1DateUtc": pd.Timestamp("2026-03-06 01:30"),
            "Session2": "Race", "Session2DateUtc": pd.Timestamp("2026-03-08 04:00"),
            "Session3": "", "Session3DateUtc": pd.NaT, "Session4": "", "Session4DateUtc": pd.NaT,
            "Session5": "", "Session5DateUtc": pd.NaT}
    sched = pd.DataFrame([_testing_event("2026-02-18 07:00"), _testing_event("2026-02-11 07:00"), race])
    got = sessions_from_schedule(sched)
    tests = [s for s in got if s.testing]
    assert [s.key for s in tests] == [
        "2026|Pre-Season Testing 1|Day 1", "2026|Pre-Season Testing 1|Day 2", "2026|Pre-Season Testing 1|Day 3",
        "2026|Pre-Season Testing 2|Day 1", "2026|Pre-Season Testing 2|Day 2", "2026|Pre-Season Testing 2|Day 3",
    ]
    assert len({s.slug for s in got}) == len(got)
    assert tests[0].start == pd.Timestamp("2026-02-11 07:00")          # numbered by date, not row order
    assert all(s.kind == "testing" and s.end - s.start == pd.Timedelta(9.5, unit="h") for s in tests)
    assert [s.kind for s in got if not s.testing] == ["practice", "race"]
    assert [s.end - s.start for s in got if not s.testing] == [pd.Timedelta(2, unit="h"), pd.Timedelta(3, unit="h")]


def test_single_testing_week_keeps_its_name():
    got = sessions_from_schedule(pd.DataFrame([_testing_event("2027-02-24 07:00")]))
    assert [s.key for s in got] == [f"2027|Pre-Season Testing|Day {d}" for d in (1, 2, 3)]


def test_session_kinds():
    kinds = {n: Session("k", "E", n, pd.Timestamp("2026-01-01")).kind for n in
             ("Practice 1", "Qualifying", "Sprint Qualifying", "Sprint Shootout", "Sprint", "Race")}
    assert kinds == {"Practice 1": "practice", "Qualifying": "qualifying", "Sprint Qualifying": "qualifying",
                     "Sprint Shootout": "qualifying", "Sprint": "sprint", "Race": "race"}


def test_live_window():
    assert current_session([FP2, RACE], FP2.start - LEAD_TIME) == FP2
    assert current_session([FP2, RACE], FP2.start - LEAD_TIME - pd.Timedelta(1, unit="s")) is None
    assert current_session([FP2, RACE], RACE.start + pd.Timedelta(2.9, unit="h")) == RACE
    assert current_session([FP2, RACE], RACE.start + pd.Timedelta(3.1, unit="h")) is None
    assert next_session([FP2, RACE], FP2.start + pd.Timedelta(1, unit="h")) == RACE


# -- live source --------------------------------------------------------------

def test_idle_outside_session(make):
    src, _ = make("2026-06-04 12:00")
    src.check()
    st = src.status()
    assert not st["recording"] and st["session"] is None
    assert st["next_session"]["key"] == FP2.key
    assert not FakeClient.instances


def test_starts_from_schedule_and_folds_records(make):
    # Bug 4: nobody has opened a page; the schedule alone starts recording.
    src, _ = make(FP2.start + pd.Timedelta(5, unit="min"))
    src.check()
    _deliver(src)
    assert src.status()["recording"]
    assert src.state.records > 0
    assert not src.state.drivers_df().empty
    assert src.version > 0


def test_silent_socket_reconnects_and_archive_appends(make):
    src, clock = make(FP2.start + pd.Timedelta(5, unit="min"))
    src.check()
    _deliver(src)
    archive = src.archive_path(FP2)
    size = os.path.getsize(archive)

    clock.t += sources.SILENCE_S - 1
    src.check()
    assert len(FakeClient.instances) == 1          # still inside the grace period

    clock.t += 2
    src.check()
    _deliver(src)
    assert len(FakeClient.instances) == 2 and src.reconnects == 1
    # Bug 13: the second connection adds to the recording, never truncates it.
    assert os.path.getsize(archive) == 2 * size
    # The resent snapshot doesn't duplicate race-control history.
    msgs = [(m.get("Utc"), m.get("Message")) for m in src.state.race_control]
    assert len(msgs) == len(set(msgs))


def test_dead_thread_reconnects(make):
    src, _ = make(FP2.start + pd.Timedelta(5, unit="min"))
    src.check()
    _deliver(src)
    FakeClient.instances[-1].kill()
    src._conn.thread.join(5)
    src.check()
    assert len(FakeClient.instances) == 2


def test_new_session_resets_state_and_ignores_old_client(make):
    src, clock = make(FP2.start + pd.Timedelta(5, unit="min"))
    src.check()
    _deliver(src)
    old = FakeClient.instances[-1]

    clock.t = (RACE.start - pd.Timedelta(5, unit="min")).timestamp()
    src.check()
    assert src.session == RACE
    assert src.state.records == 0
    _deliver(src)                    # the new client's own lines, on its thread
    old.on_line(LINES[0])            # a straggler from the replaced connection
    assert src._inbox.empty()


def test_live_server_routes(make):
    src, _ = make("2026-06-04 12:00")
    src.check()
    with TestClient(create_app(src, tick_s=0.05)) as client:
        body = client.get("/api/source").json()
        assert body["mode"] == "live" and body["next_session"]["key"] == FP2.key
        assert client.get("/api/replay").status_code == 404


def test_feed_client_writes_fastf1_format(tmp_path):
    import io

    from signalrcore.messages.completion_message import CompletionMessage

    from data.f1_signalr import _parse_line
    from live.sources import _FeedClient

    got = []
    client = _FeedClient(str(tmp_path / "rec.txt"), got.append)
    client._output_file = io.StringIO()
    client._on_message(CompletionMessage("1", {"LapCount": {"CurrentLap": 1, "TotalLaps": 58}}, None))
    client._on_message(["LapCount", {"CurrentLap": 2}, "2026-12-06T13:05:00.000Z"])
    assert client._output_file.getvalue().splitlines() == got
    assert [_parse_line(ln) for ln in got] == [
        ("LapCount", "", {"CurrentLap": 1, "TotalLaps": 58}),
        ("LapCount", "2026-12-06T13:05:00.000Z", {"CurrentLap": 2}),
    ]


def test_restart_mid_session_restores_lap_history(make):
    first, _ = make(FP2.start + pd.Timedelta(5, unit="min"))
    first.check()
    _deliver(first)
    laps = len(first.state.laps_df())
    first.stop()

    second, _ = make(FP2.start + pd.Timedelta(6, unit="min"))   # e.g. a deploy restarted the service
    second.check()
    assert len(second.state.laps_df()) == laps > 0
