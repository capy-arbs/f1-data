"""Past-sessions library and per-viewer replays (live/replays.py), plus the
live-mode HTTP routes for them. Driven by the committed P2 fixture."""

import asyncio
import os
import shutil

import pytest
from starlette.testclient import TestClient

from live import replays
from live.replays import RecordingLibrary, ReplayError, ReplayManager, describe
from live.server import create_app
from live.sources import LiveSource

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
