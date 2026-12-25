"""Replay source and live server endpoints, driven by the committed P2 fixture."""

import json
import os
import time

import pandas as pd
import pytest
from starlette.testclient import TestClient

from live.server import Hub, create_app
from live.sources import ReplaySource

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "signalr_p2_sample.txt")


@pytest.fixture
def source():
    return ReplaySource(FIXTURE, speed=1.0)


def test_starts_with_snapshot_applied(source):
    assert source.state.records == sum(1 for t in source._due if t <= source._due[0])
    assert not source.state.drivers_df().empty
    assert not source.status().finished


def test_due_times_are_monotonic(source):
    assert all(a <= b for a, b in zip(source._due, source._due[1:]))


def test_seek_forward_then_back_rebuilds(source):
    end = source._due[-1]
    source.seek(end)
    assert source.status().finished
    full_laps = len(source.state.laps_df())
    source.seek(source._due[0])
    assert not source.status().finished
    assert len(source.state.laps_df()) <= full_laps


def test_advance_respects_speed_and_pause(source):
    before = source._clock
    source.set(speed=600.0)
    source._wall -= 1.0  # pretend a second of wall time passed
    source.advance()
    assert source._clock - before >= pd.Timedelta(599, unit="s")
    source.set(paused=True)
    paused_at = source._clock
    source._wall -= 1.0
    source.advance()
    assert source._clock == paused_at


def test_hub_builds_only_on_new_records(source):
    hub = Hub(source, tick_s=0.5)
    first = hub._step()
    assert first is not None and json.loads(first)["tower"]
    source.set(paused=True)
    assert hub._step() is None


def test_endpoints(source):
    source.set(speed=600.0)
    with TestClient(create_app(source, tick_s=0.05)) as client:
        deadline = time.monotonic() + 10
        while (r := client.get("/api/view")).status_code == 503 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert r.status_code == 200
        assert r.json()["v"] == 2

        status = client.post("/api/replay", json={"speed": 5, "paused": True}).json()
        assert status["speed"] == 5 and status["paused"] is True
        assert client.post("/api/replay", json={"lap": 999}).status_code == 400


def test_strike_endpoint(source):
    source.seek(source._due[-1])
    order = [int(n) for n in source.state.classification_df()["driver_number"]]
    with TestClient(create_app(source, tick_s=0.05)) as client:
        body = client.get(f"/api/strike?chaser={order[5]}&target={order[1]}").json()
        assert body["chaser"]["num"] == order[5] and body["target"]["num"] == order[1]
        assert {"gap_s", "pace_delta", "eta", "verdict", "confidence", "notes"} <= body.keys()
        assert client.get("/api/strike?chaser=x").status_code == 400


def test_served_under_live_prefix_too(source):
    # The public route forwards /live/... unchanged (Cloudflare path rule).
    with TestClient(create_app(source, tick_s=0.05)) as client:
        assert client.get("/live", follow_redirects=False).headers["location"] == "/live/"
        assert client.get("/live/api/source").json()["mode"] == "replay"
        assert client.get("/api/source").status_code == 200
        index = client.get("/live/")
        if index.status_code == 200:            # dist present (always in the repo)
            assert 'src="./assets/' in index.text
