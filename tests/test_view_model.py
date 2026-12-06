"""Live view model: built from real recorded feed, JSON-safe, edge states."""

import json
import math
import os

import pandas as pd
import pytest

from live.recording import cut_at, entries_by_topic, lap_start_times, load_records
from live.view_model import build_view_from_entries as build_view

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "signalr_p2_sample.txt")
ABU_DHABI = os.path.join(
    os.environ.get("F1_RECORDINGS_DIR", os.path.expanduser("~/Desktop/f1-recordings")),
    "2026-abu-dhabi", "app_recording.txt",
)


def _assert_json_safe(obj):
    text = json.dumps(obj, allow_nan=False)  # raises on NaN/inf
    assert "NaN" not in text


@pytest.fixture(scope="module")
def p2_view():
    return build_view(entries_by_topic(load_records(FIXTURE)))


def test_practice_session_builds(p2_view):
    _assert_json_safe(p2_view)
    assert p2_view["tower"], "tower should have drivers"
    assert p2_view["session"]["lap"] == {"current": None, "total": None}


def test_tower_positions_are_contiguous(p2_view):
    assert [r["pos"] for r in p2_view["tower"]] == list(range(1, len(p2_view["tower"]) + 1))


def test_battles_pair_adjacent_running_cars(p2_view):
    running = [r for r in p2_view["tower"] if r["state"] != "retired"]
    pairs = [(b["chaser"], b["target"]) for b in p2_view["battles"]]
    assert pairs == [(b["num"], a["num"]) for a, b in zip(running, running[1:])]


def test_cut_at_keeps_snapshot_and_earlier_deltas():
    records = load_records(FIXTURE)
    timed = [r for r in records if r.ts]
    cutoff = timed[len(timed) // 2].time
    cut = cut_at(records, cutoff)
    assert all(not r.ts or r.time <= cutoff for r in cut)
    assert sum(1 for r in cut if not r.ts) == sum(1 for r in records if not r.ts)


@pytest.mark.skipif(not os.path.exists(ABU_DHABI), reason="Abu Dhabi recording not present")
class TestAbuDhabiEdgeStates:
    @pytest.fixture(scope="class")
    def records(self):
        return load_records(ABU_DHABI)

    def _view_at_lap(self, records, lap):
        start = lap_start_times(records)[lap]
        return build_view(entries_by_topic(cut_at(records, start + pd.Timedelta(seconds=45))))

    def test_leader_shown_as_leader_despite_lap_string(self, records):
        v = self._view_at_lap(records, 11)
        leader = v["tower"][0]
        assert leader["gap_raw"].startswith("LAP")
        assert leader["gap_s"] == 0.0
        assert v["session"]["lap"] == {"current": 11, "total": 58}

    def test_lapped_pit_and_retired_states(self, records):
        states = {r["tla"]: r["state"] for r in self._view_at_lap(records, 25)["tower"]}
        assert states["PER"] == "lapped"
        assert states["BOT"] == "pit"
        assert states["LIN"] == "retired"

    def test_finished_session_stops_clock(self, records):
        v = build_view(entries_by_topic(records))
        _assert_json_safe(v)
        assert v["session"]["status"] in ("Finished", "Finalised")
        assert v["session"]["clock"] == {"remaining_s": None, "running": False}
        assert not any(isinstance(x, float) and math.isnan(x) for r in v["tower"] for x in r.values())


@pytest.mark.skipif(not os.path.exists(ABU_DHABI), reason="Abu Dhabi recording not present")
def test_chain_gap_sums_intervals_and_spans_lapped_cars():
    from data.feed_state import FeedState
    from live.view_model import chain_gap

    recs = load_records(ABU_DHABI)
    state = FeedState()
    for r in cut_at(recs, lap_start_times(recs)[30] + pd.Timedelta(seconds=45)):
        state.apply(r.topic, r.ts, r.data)
    order = [int(n) for n in state.classification_df()["driver_number"]]
    iv = state.latest_intervals_df().set_index("driver_number")
    a, b = order[1], order[6]
    # Same quantity as the difference of gaps to the leader, up to update timing.
    assert chain_gap(state, b, a) == pytest.approx(iv.loc[b, "gap_to_leader"] - iv.loc[a, "gap_to_leader"], abs=0.5)
    assert chain_gap(state, a, b) == pytest.approx(-chain_gap(state, b, a))
    # PER (11) is lapped here: gap-to-leader is NaN, the interval chain isn't.
    assert iv.loc[11, "gap_to_leader"] != iv.loc[11, "gap_to_leader"]
    assert chain_gap(state, 11, order[order.index(11) - 2]) > 0
