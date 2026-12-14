"""Past-sessions library and per-viewer replays (live/replays.py), plus the
live-mode HTTP routes for them. Driven by the committed P2 fixture."""

import asyncio
import os
import shutil
from dataclasses import replace

import pytest
from starlette.testclient import TestClient

from live import replays
from live.recording import Recording
from live.replays import RecordingLibrary, ReplayError, ReplayManager, describe
from live.server import create_app
from live.sources import LiveSource, ReplaySource
from live.view_model import build_view

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "signalr_p2_sample.txt")


@pytest.fixture
def library_dir(tmp_path):
    for name in ("2026_A_Grand_Prix_Practice_2", "2026_B_Grand_Prix_Practice_2", "2026_C_Grand_Prix_Practice_2"):
        shutil.copy(FIXTURE, tmp_path / f"{name}.txt")
    (tmp_path / "notes.txt").write_text("not a recording\n")
    (tmp_path / "ignored.log").write_text("x")
    return tmp_path


def test_describe_reads_the_snapshot():
    info = describe(FIXTURE)
    assert info.session == "Practice 2"
    assert info.event and info.event != "Unknown event"
    assert info.first_lap is None     # practice: no LapCount


def test_library_lists_recordings_only_and_skips_the_live_one(library_dir):
    live = {"id": None}
    lib = RecordingLibrary(str(library_dir), exclude=lambda: live["id"])
    assert len(lib.list()) == 3
    live["id"] = "2026_B_Grand_Prix_Practice_2"
    assert {r.id for r in lib.list()} == {"2026_A_Grand_Prix_Practice_2", "2026_C_Grand_Prix_Practice_2"}


def test_library_never_scans_the_recording_being_written(library_dir, monkeypatch):
    live_id = "2026_B_Grand_Prix_Practice_2"
    lib = RecordingLibrary(str(library_dir), exclude=lambda: live_id)
    real = replays.describe
    scanned = []
    monkeypatch.setattr(replays, "describe", lambda p: scanned.append(p) or real(p))
    for _ in range(3):
        with open(library_dir / f"{live_id}.txt", "a") as f:   # the feed appends between requests
            f.write("\n")
        lib.list()
    assert not [p for p in scanned if live_id in p]


def test_library_shares_and_bounds_loaded_recordings(library_dir, monkeypatch):
    lib = RecordingLibrary(str(library_dir))
    a = lib.load("2026_A_Grand_Prix_Practice_2")
    assert lib.load("2026_A_Grand_Prix_Practice_2") is a        # one parsed copy per file
    monkeypatch.setattr(replays, "CACHE_RECORDINGS", 2)
    lib.load("2026_B_Grand_Prix_Practice_2")
    lib.load("2026_C_Grand_Prix_Practice_2")
    assert lib.load("2026_A_Grand_Prix_Practice_2") is not a    # evicted, reparsed


@pytest.mark.parametrize("bad", ["../etc/passwd", "notes", "missing", ""])
def test_library_refuses_ids_outside_the_listing(library_dir, bad):
    with pytest.raises(KeyError):
        RecordingLibrary(str(library_dir)).load(bad)


def _manager(library_dir, blocked=lambda: None):
    return ReplayManager(RecordingLibrary(str(library_dir)), tick_s=0.05, blocked=blocked)


def test_viewers_get_independent_replays(library_dir):
    async def go():
        m = _manager(library_dir)
        a = await m.create("2026_A_Grand_Prix_Practice_2")
        b = await m.create("2026_A_Grand_Prix_Practice_2")
        assert a.source.recording is b.source.recording          # shared parse
        a.source.set(paused=True, speed=60)
        assert not b.source.paused and b.source.speed == 1.0
        m.shutdown()
    asyncio.run(go())


def test_limits_live_block_and_idle_reaping(library_dir, monkeypatch):
    async def go():
        live = {"on": False}
        m = _manager(library_dir, blocked=lambda: "live" if live["on"] else None)
        monkeypatch.setattr(replays, "MAX_REPLAYS", 2)
        first = await m.create("2026_A_Grand_Prix_Practice_2")
        await m.create("2026_A_Grand_Prix_Practice_2")
        with pytest.raises(ReplayError) as full:
            await m.create("2026_A_Grand_Prix_Practice_2")
        assert full.value.status == 503

        first.hub.idle_since -= replays.IDLE_S + 1                # nobody watching for a minute
        m.reap()
        assert first.id not in m.replays and len(m.replays) == 1

        live["on"] = True                                        # a session starts
        with pytest.raises(ReplayError) as blocked:
            await m.create("2026_A_Grand_Prix_Practice_2")
        assert blocked.value.status == 409
        m.reap()
        assert not m.replays
    asyncio.run(go())


def test_replays_hold_at_most_the_cached_number_of_recordings(library_dir):
    async def go():
        m = _manager(library_dir)
        assert replays.CACHE_RECORDINGS == 2
        await m.create("2026_A_Grand_Prix_Practice_2")
        b = await m.create("2026_B_Grand_Prix_Practice_2")
        with pytest.raises(ReplayError) as third:
            await m.create("2026_C_Grand_Prix_Practice_2")
        assert third.value.status == 503
        await m.create("2026_A_Grand_Prix_Practice_2")           # more viewers of a loaded one
        m.close(b.id)
        await m.create("2026_C_Grand_Prix_Practice_2")           # room again
        m.shutdown()
    asyncio.run(go())


def test_concurrent_creates_cannot_pass_the_recording_cap_together(library_dir):
    # Review of 11623c4 (2026-12-14): the cap was checked before the slow load and the replay
    # registered after it, so requests arriving together all passed the check.
    async def go():
        m = _manager(library_dir)
        ids = ["2026_A_Grand_Prix_Practice_2", "2026_B_Grand_Prix_Practice_2", "2026_C_Grand_Prix_Practice_2"]
        out = await asyncio.gather(*(m.create(i) for i in ids), return_exceptions=True)
        made = [r for r in out if not isinstance(r, Exception)]
        refused = [r for r in out if isinstance(r, ReplayError)]
        assert len({r.recording for r in made}) <= replays.CACHE_RECORDINGS
        assert refused and all(e.status == 503 for e in refused)
        m.shutdown()
    asyncio.run(go())


def test_parsed_recordings_in_memory_stay_within_the_cap(library_dir):
    # The library cache could keep a recording no replay uses beside two that replays pin.
    async def go():
        m = _manager(library_dir)
        a1 = await m.create("2026_A_Grand_Prix_Practice_2")
        b = await m.create("2026_B_Grand_Prix_Practice_2")
        a2 = await m.create("2026_A_Grand_Prix_Practice_2")
        m.close(a1.id)
        m.close(a2.id)
        c = await m.create("2026_C_Grand_Prix_Practice_2")
        resident = {id(r.source.recording) for r in m.replays.values()}
        resident |= {id(rec) for rec in m.library._loaded.values()}
        assert len(resident) <= replays.CACHE_RECORDINGS
        assert {b.recording, c.recording} == {r.recording for r in m.replays.values()}
        m.shutdown()
    asyncio.run(go())


def test_http_routes(library_dir):
    src = LiveSource(str(library_dir), sessions_loader=lambda years: [])
    with TestClient(create_app(src, tick_s=0.05)) as client:
        lib = client.get("/api/recordings").json()
        assert lib["available"] and len(lib["recordings"]) == 3
        rid = lib["recordings"][0]["id"]

        created = client.post("/api/replays", json={"recording": rid})
        assert created.status_code == 201
        replay_id = created.json()["id"]
        assert client.post(f"/api/replays/{replay_id}", json={"speed": 20}).json()["speed"] == 20

        detail = client.get(f"/api/replays/{replay_id}/strike?chaser=4&target=1")
        assert detail.status_code == 200 and detail.json()["chaser"]["num"] == 4

        assert client.post("/api/replays", json={"recording": "../x"}).status_code == 404
        assert client.delete(f"/api/replays/{replay_id}").status_code == 200
        assert client.get(f"/api/replays/{replay_id}").status_code == 404


# -- Checkpoints: a state restored from one must equal a straight fold --------

def _view_at(src: ReplaySource, t) -> dict:
    src.seek(t)
    return build_view(src.state)


def _check_checkpoints(rec: Recording, targets) -> None:
    ReplaySource(rec).seek(rec.due[-1])                   # one pass fills every checkpoint
    assert rec.checkpoints and set(rec.checkpoints) <= rec.checkpoint_indexes
    stored = {i: build_view(s) for i, s in rec.checkpoints.items()}
    for t in targets:
        fresh = replace(rec, checkpoints={})                # same records, no checkpoints
        jumper = ReplaySource(rec)
        jumper.seek(rec.due[-1])
        assert _view_at(jumper, t) == _view_at(ReplaySource(fresh), t)   # backwards via checkpoint
        assert _view_at(ReplaySource(rec), t) == _view_at(ReplaySource(fresh), t)  # forwards via checkpoint
    # Restoring copies: replays never wrote back into the shared checkpoints.
    assert {i: build_view(s) for i, s in rec.checkpoints.items()} == stored


def test_checkpoints_match_a_straight_fold():
    rec = Recording.load(FIXTURE)
    n = len(rec.due)
    marks = {10: rec.due[n // 4], 20: rec.due[n // 2], 30: rec.due[3 * n // 4]}
    rec = replace(rec, lap_starts=marks)
    _check_checkpoints(rec, [rec.due[n // 2 + 5], rec.due[3 * n // 4], rec.due[n - 1], rec.due[n // 8]])


ABU_DHABI = os.path.join(
    os.environ.get("F1_RECORDINGS_DIR", os.path.expanduser("~/Desktop/f1-recordings")),
    "2026-abu-dhabi", "app_recording.txt",
)


@pytest.mark.skipif(not os.path.exists(ABU_DHABI), reason="Abu Dhabi recording not present")
def test_checkpoints_match_a_straight_fold_full_race():
    rec = Recording.load(ABU_DHABI)
    _check_checkpoints(rec, [rec.lap_starts[lap] for lap in (25, 40, 58)])


def test_json_cache_round_trips_and_follows_the_source(tmp_path):
    src = tmp_path / "rec.txt"
    shutil.copy(FIXTURE, src)
    cache = tmp_path / ".cache"
    plain = Recording.load(str(src))
    first = Recording.load(str(src), cache_dir=str(cache))       # writes the cache
    assert (cache / "rec.json").exists()
    again = Recording.load(str(src), cache_dir=str(cache))       # reads it
    for r in (first, again):
        assert r.records == plain.records and r.times == plain.times and r.due == plain.due

    with open(src, "a", encoding="utf-8") as f:                   # the recording grows
        f.write(open(FIXTURE, encoding="utf-8").readlines()[-1])
    assert len(Recording.load(str(src), cache_dir=str(cache)).records) == len(plain.records) + 1

    (cache / "rec.json").write_text("not json\n")                 # corrupt cache: reparsed
    assert len(Recording.load(str(src), cache_dir=str(cache)).records) == len(plain.records) + 1


# -- Qualifying: no laps, so replays seek by segment ---------------------------

QUALI = os.path.join(os.path.dirname(__file__), "fixtures", "signalr_quali_sample.txt")


def test_qualifying_segments_are_green_lights():
    import pandas as pd
    rec = Recording.load(QUALI)
    assert rec.lap_starts == {}
    # Q3's red-flag restart (15:18) doesn't move the segment start.
    assert rec.segment_starts == {p: pd.Timestamp(t) for p, t in (
        (1, "2026-07-18 14:14:19.693"), (2, "2026-07-18 14:39:19.728"), (3, "2026-07-18 15:04:19.689"))}
    src = ReplaySource(rec)
    src.seek_segment(2)
    assert src.state.session_part == 2 and src.status().segments == [1, 2, 3]
    with pytest.raises(ValueError):
        src.seek_segment(4)


def test_qualifying_replay_opens_at_q1_and_jumps_by_segment(tmp_path):
    shutil.copy(QUALI, tmp_path / "2026_Belgian_Grand_Prix_Qualifying.txt")
    src = LiveSource(str(tmp_path), sessions_loader=lambda years: [])
    with TestClient(create_app(src, tick_s=0.05)) as client:
        rid = client.post("/api/replays", json={"recording": "2026_Belgian_Grand_Prix_Qualifying"}).json()["id"]
        status = client.get(f"/api/replays/{rid}").json()
        assert status["segments"] == [1, 2, 3] and status["laps"] == []
        assert status["feed_time"] >= "2026-07-18T14:14:19"           # not the garage before Q1
        assert client.post(f"/api/replays/{rid}", json={"segment": 3, "paused": True}).json()["feed_time"] >= "2026-07-18T15:04:19"
        assert client.post(f"/api/replays/{rid}", json={"segment": 9}).status_code == 400
