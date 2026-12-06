"""Time-to-Strike against what actually happened at Abu Dhabi 2026.

Gates the solver on outcomes rather than on hand-built inputs: every adjacent
pair at every leader lap is predicted and checked against the rest of the
race (``tools/backtest_strike.py``). Thresholds sit a little under the
figures measured when the Phase 3 fixes landed (precision 0.56, mean lap
error 1.45, confidence ordered high > medium > low); the pre-fix solver
scored 0.52 and 2.02 with medium-confidence catches coming true 40% of the
time. Skips when the recording isn't on this machine.
"""

import os

import pytest

from live.recording import entries_by_topic, load_records
from live.view_model import build_view_from_entries
from tools.backtest_strike import _snapshots, evaluate

RECORDING = os.path.join(
    os.environ.get("F1_RECORDINGS_DIR", os.path.expanduser("~/Desktop/f1-recordings")),
    "2026-abu-dhabi", "app_recording.txt",
)

pytestmark = pytest.mark.skipif(not os.path.exists(RECORDING), reason="Abu Dhabi recording not present")


@pytest.fixture(scope="module")
def snaps():
    return _snapshots(RECORDING)


@pytest.fixture(scope="module")
def rows(snaps):
    return evaluate(snaps, horizon=10)


def _predicted(rows):
    return [r for r in rows if r["pred"] is not None]


def test_precision(rows):
    pred = _predicted(rows)
    hits = sum(1 for r in pred if r["actual"] is not None)
    assert hits / len(pred) >= 0.5


def test_lap_error(rows):
    err = [abs(r["pred"] - r["actual"]) for r in _predicted(rows) if r["actual"] is not None]
    assert sum(err) / len(err) <= 1.7


def test_confidence_is_ordered(rows):
    rate = {}
    for conf in ("high", "medium", "low"):
        group = [r for r in _predicted(rows) if r["confidence"] == conf]
        if group:
            rate[conf] = sum(1 for r in group if r["actual"] is not None) / len(group)
    ordered = [rate[c] for c in ("high", "medium", "low") if c in rate]
    assert ordered == sorted(ordered, reverse=True)


def test_leader_pairs_have_a_gap(snaps):
    # Bug 1: the P2 -> P1 pair had no gap all race. The only gapless laps left
    # are lead changes caught mid-update (position flipped, interval not yet).
    p1 = [b for s in snaps for b in s.battles if b["for_pos"] == 1]
    assert sum(b["gap_s"] is not None for b in p1) / len(p1) >= 0.9


def test_no_predictions_after_flag():
    # Bug 12
    view = build_view_from_entries(entries_by_topic(load_records(RECORDING)))
    assert view["session"]["status"] in ("Finished", "Finalised")
    assert all(b["laps_to_catch"] is None for b in view["battles"])
