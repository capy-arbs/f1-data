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


def test_practice_reads_gap_to_fastest_and_has_no_battles(p2_view):
    # Practice sends TimeDiffToFastest / TimeDiffToPositionAhead, not GapToLeader.
    assert p2_view["session"]["kind"] == "practice"
    assert p2_view["battles"] == []
    timed = [r for r in p2_view["tower"] if r["best_lap"]["t"] is not None]
    assert len(timed) > 15
    assert all(r["gap_s"] is not None for r in timed)
    assert all(r["interval_s"] is not None for r in timed[1:])
    assert timed[1]["gap_s"] == pytest.approx(timed[1]["best_lap"]["t"] - timed[0]["best_lap"]["t"])


def test_battles_pair_adjacent_running_cars():
    entries = entries_by_topic(load_records(FIXTURE))
    entries["SessionInfo"] = [(ts, {**d, "Type": "Race", "Name": "Race"}) for ts, d in entries["SessionInfo"]]
    view = build_view(entries)
    assert view["session"]["kind"] == "race"
    running = [r for r in view["tower"] if r["state"] != "retired"]
    pairs = [(b["chaser"], b["target"]) for b in view["battles"]]
    assert pairs and pairs == [(b["num"], a["num"]) for a, b in zip(running, running[1:])]


QUALI = os.path.join(os.path.dirname(__file__), "fixtures", "signalr_quali_sample.txt")


@pytest.fixture(scope="module")
def quali_records():
    # 2026 Belgian GP qualifying, converted from F1's archive by
    # tools/jsonstream_to_recording.py, with sector-only deltas dropped.
    return load_records(QUALI)


def _quali_view(records, frac):
    timed = [r for r in records if r.ts]
    return build_view(entries_by_topic(cut_at(records, timed[int(len(timed) * frac)].time)))


def test_qualifying_segments_and_knockouts(quali_records):
    q1, q3 = _quali_view(quali_records, 0.3), _quali_view(quali_records, 0.97)
    assert (q1["session"]["kind"], q1["session"]["part"]) == ("qualifying", 1)
    assert q3["session"]["part"] == 3
    assert q1["battles"] == q3["battles"] == []
    assert not any(r["state"] == "knocked_out" for r in q1["tower"])
    out = {r["pos"]: r["out_in"] for r in q3["tower"] if r["state"] == "knocked_out"}
    assert out == {**{p: 2 for p in range(11, 17)}, **{p: 1 for p in range(17, 23)}}
    top = [r for r in q3["tower"][:10] if r["best_lap"]["t"] is not None]
    assert len(top) == 9                                    # Hadjar set no Q3 time
    # Q3 ranks on Q3 times: the shown best laps are in order and gaps match them.
    assert [r["best_lap"]["t"] for r in top] == sorted(r["best_lap"]["t"] for r in top)
    assert top[1]["gap_s"] == pytest.approx(top[1]["best_lap"]["t"] - top[0]["best_lap"]["t"])


def test_session_kind():
    from live.view_model import session_kind
    def k(typ, name, meeting="Belgian Grand Prix"):
        return session_kind({"Type": typ, "Name": name, "Meeting": {"Name": meeting}})
    assert k("Race", "Race") == "race"
    assert k("Race", "Sprint") == "sprint"
    assert k("Qualifying", "Sprint Qualifying") == "qualifying"
    assert k("Practice", "Practice 1") == "practice"
    assert k("Practice", "Day 1", "Pre-Season Testing") == "testing"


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
    @classmethod
    def records(cls):
        return load_records(ABU_DHABI)

    def _view_at_lap(self, records, lap):
        start = lap_start_times(records)[lap]
        return build_view(entries_by_topic(cut_at(records, start + pd.Timedelta(45, unit="s"))))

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
    for r in cut_at(recs, lap_start_times(recs)[30] + pd.Timedelta(45, unit="s")):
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
