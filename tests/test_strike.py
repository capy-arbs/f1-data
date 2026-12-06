"""Tests for queries/strike.py — the Time-to-Strike math.

These tests focus on the pure helpers (_laps_to_catch, _pace_and_deg,
_clean_laps, _gap_between) because that's where a silent regression
would produce wrong race-time predictions without anything visibly
crashing. The orchestrator (compute_strike) gets coverage through
those helpers plus one end-to-end smoke test.

Run from the repo root: `pytest tests/` (system pytest works; pytest
isn't in requirements.txt because it's a dev-only dependency).
"""

from __future__ import annotations

import sys
from pathlib import Path

# Make the project root importable so `from queries.strike import ...` works
# whether pytest is run from the repo root or the tests/ directory.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import pytest

from queries.strike import (
    MIN_DEG_LAPS,
    StrikeResult,
    _clean_laps,
    _confidence_label,
    _gap_between,
    _laps_to_catch,
    _pace_and_deg,
    compute_strike,
    eta_summary,
)

# -- Fixtures helpers -------------------------------------------------

def _laps_frame(driver, durations, pit_out=None):
    """Build a minimal laps DataFrame for one driver."""
    pit_out = pit_out or {}
    rows = [
        {
            "driver_number": driver,
            "lap_number": i,
            "lap_duration": d,
            "is_pit_out_lap": pit_out.get(i, False),
        }
        for i, d in enumerate(durations, start=1)
    ]
    return pd.DataFrame(rows)


def _intervals_frame(rows):
    """Build a minimal intervals DataFrame from (driver, gap, date) tuples."""
    return pd.DataFrame(rows, columns=["driver_number", "gap_to_leader", "date"])


# -- _laps_to_catch ---------------------------------------------------

class TestLapsToCatch:
    def test_flat_pace_collapses_to_ceil_formula(self):
        # 5.0s gap, target 0.5s/lap slower -> ceil(5/0.5) = 10 laps
        assert _laps_to_catch(
            gap=5.0, chaser_pace=80.0, target_pace=80.5,
            chaser_deg=0.0, target_deg=0.0,
        ) == 10

    def test_one_lap_when_pace_advantage_covers_gap(self):
        # 0.5s gap, 0.5s/lap advantage -> closes on lap 1
        assert _laps_to_catch(
            gap=0.5, chaser_pace=80.0, target_pace=80.5,
            chaser_deg=0.0, target_deg=0.0,
        ) == 1

    def test_chaser_slower_than_target_returns_none(self):
        # Pace delta is negative — cumulative advantage never grows, can't close
        assert _laps_to_catch(
            gap=5.0, chaser_pace=81.0, target_pace=80.0,
            chaser_deg=0.0, target_deg=0.0,
        ) is None

    def test_exceeds_max_laps_returns_none(self):
        # 100s gap at 0.5s/lap = 200 laps, but max_laps=80
        assert _laps_to_catch(
            gap=100.0, chaser_pace=80.0, target_pace=80.5,
            chaser_deg=0.0, target_deg=0.0, max_laps=80,
        ) is None

    def test_target_degrading_faster_closes_sooner(self):
        # 10s gap, 0.2s/lap base advantage. Target degrading 0.05s/lap faster
        # should reduce the catch by at least a few laps.
        flat = _laps_to_catch(
            gap=10.0, chaser_pace=80.0, target_pace=80.2,
            chaser_deg=0.0, target_deg=0.0,
        )
        with_deg = _laps_to_catch(
            gap=10.0, chaser_pace=80.0, target_pace=80.2,
            chaser_deg=0.0, target_deg=0.05,
        )
        assert flat is not None and with_deg is not None
        assert with_deg < flat

    def test_chaser_degrading_faster_extends_or_blocks_catch(self):
        # If the chaser is faster now but degrades harder than the target,
        # the catch should take longer than the flat case (or never happen).
        flat = _laps_to_catch(
            gap=5.0, chaser_pace=80.0, target_pace=80.5,
            chaser_deg=0.0, target_deg=0.0,
        )
        chaser_falling = _laps_to_catch(
            gap=5.0, chaser_pace=80.0, target_pace=80.5,
            chaser_deg=0.05, target_deg=0.0,
        )
        if chaser_falling is None:
            return  # Acceptable — chaser fell off enough that it can't close
        assert chaser_falling >= flat


# -- _clean_laps ------------------------------------------------------

class TestCleanLaps:
    def test_drops_pit_out_laps(self):
        df = _laps_frame(1, [80, 79, 95, 79, 80], pit_out={3: True})
        cleaned = _clean_laps(df, driver_number=1, window=5)
        assert 95 not in cleaned["lap_duration"].values

    def test_drops_outlier_slow_laps(self):
        # Median of [80, 79, 81, 90, 80, 79] sorted = 79.5. Outlier cutoff
        # is median * 1.05 ≈ 83.5. The 90 should drop; the 81 should stay.
        df = _laps_frame(1, [80, 79, 81, 90, 80, 79])
        cleaned = _clean_laps(df, driver_number=1, window=5)
        assert 90 not in cleaned["lap_duration"].values
        assert 81 in cleaned["lap_duration"].values

    def test_returns_at_most_window_rows(self):
        df = _laps_frame(1, [80] * 20)
        cleaned = _clean_laps(df, driver_number=1, window=5)
        assert len(cleaned) <= 5

    def test_empty_input_returns_empty(self):
        df = pd.DataFrame(columns=["driver_number", "lap_number", "lap_duration"])
        assert _clean_laps(df, driver_number=1).empty

    def test_filters_to_requested_driver(self):
        df = pd.concat([
            _laps_frame(1, [80, 79, 80]),
            _laps_frame(2, [70, 69, 70]),
        ], ignore_index=True)
        cleaned = _clean_laps(df, driver_number=1)
        assert (cleaned["driver_number"] == 1).all()


# -- _pace_and_deg ----------------------------------------------------

class TestPaceAndDeg:
    def test_too_few_clean_laps_returns_none(self):
        df = _laps_frame(1, [80])
        pace, slope = _pace_and_deg(df, driver_number=1, current_lap=1)
        assert pace is None and slope is None

    def test_two_clean_laps_returns_mean_and_zero_slope(self):
        # 2 clean laps -> not enough to fit, return (mean, 0.0)
        df = _laps_frame(1, [80.0, 80.5])
        pace, slope = _pace_and_deg(df, driver_number=1, current_lap=2)
        assert pace == pytest.approx(80.25)
        assert slope == 0.0

    def test_short_samples_get_no_slope(self):
        # Bug 2: a line through 3-4 noisy laps invented degradation trends.
        df = _laps_frame(1, [80.0, 80.1, 80.2, 80.3][: MIN_DEG_LAPS - 1])
        pace, slope = _pace_and_deg(df, driver_number=1, current_lap=4)
        assert slope == 0.0
        assert pace == pytest.approx(df["lap_duration"].mean())

    def test_enough_clean_laps_fits_a_line(self):
        # Ramp 80.0 .. 80.4 over laps 1-5: slope 0.1, pace at lap 5 is 80.4.
        df = _laps_frame(1, [80.0, 80.1, 80.2, 80.3, 80.4])
        pace, slope = _pace_and_deg(df, driver_number=1, current_lap=5)
        assert slope == pytest.approx(0.1, abs=1e-6)
        assert pace == pytest.approx(80.4, abs=1e-6)

    def test_fit_projects_future_lap_pace(self):
        df = _laps_frame(1, [80.0, 80.1, 80.2, 80.3, 80.4])
        pace, _ = _pace_and_deg(df, driver_number=1, current_lap=7)
        assert pace == pytest.approx(80.6, abs=1e-6)

    def test_since_lap_drops_previous_stint(self):
        # Bug 7: old-tyre laps (and the in-lap) must not leak into new-tyre pace.
        df = _laps_frame(1, [82.0, 82.5, 95.0, 79.0, 79.2])
        pace, _ = _pace_and_deg(df, driver_number=1, current_lap=5, since_lap=4)
        assert pace == pytest.approx(79.1)


class TestConfidenceSampleCap:
    STRONG = dict(pace_delta=1.0, chaser_consistency=0.1, target_consistency=0.1,
                  chaser_age=2, target_age=20, gap=0.8)

    def test_strong_case_is_high_with_enough_laps(self):
        assert _confidence_label(**self.STRONG, sample_laps=MIN_DEG_LAPS)[0] == "high"

    def test_capped_to_medium_on_short_stint(self):
        assert _confidence_label(**self.STRONG, sample_laps=MIN_DEG_LAPS - 1)[0] == "medium"

    def test_capped_to_low_on_two_laps(self):
        label, notes = _confidence_label(**self.STRONG, sample_laps=2)
        assert label == "low"
        assert any("2 clean laps" in n for n in notes)


# -- _gap_between -----------------------------------------------------

class TestGapBetween:
    def test_positive_when_chaser_further_back(self):
        df = _intervals_frame([
            (1, 2.0, "2026-05-22T13:00:00"),   # target, closer to leader
            (4, 5.5, "2026-05-22T13:00:00"),   # chaser, further back
        ])
        # Chaser is 3.5s further from the leader than target -> 3.5s gap.
        assert _gap_between(df, chaser=4, target=1) == pytest.approx(3.5)

    def test_returns_none_when_either_driver_missing(self):
        df = _intervals_frame([(1, 2.0, "2026-05-22T13:00:00")])
        assert _gap_between(df, chaser=4, target=1) is None

    def test_returns_none_when_either_gap_is_nan(self):
        # Lapped cars come back as NaN — should bail rather than crash.
        df = _intervals_frame([
            (1, 2.0, "2026-05-22T13:00:00"),
            (4, float("nan"), "2026-05-22T13:00:00"),
        ])
        assert _gap_between(df, chaser=4, target=1) is None

    def test_uses_latest_snapshot_per_driver(self):
        df = _intervals_frame([
            (1, 2.0, "2026-05-22T13:00:00"),
            (1, 1.5, "2026-05-22T13:00:30"),   # newer snapshot for driver 1
            (4, 5.0, "2026-05-22T13:00:30"),
        ])
        # With newer values: chaser 5.0 - target 1.5 = 3.5
        assert _gap_between(df, chaser=4, target=1) == pytest.approx(3.5)

    def test_empty_frame_returns_none(self):
        assert _gap_between(pd.DataFrame(), chaser=1, target=4) is None

    def test_untimestamped_snapshot_row_does_not_win_as_latest(self):
        """Regression: the SignalR snapshot has no timestamp, so its date is NaT.

        pandas sorts NaT last by default, which made .tail(1) pick the snapshot
        for every driver — freezing the live gap at its connect-time value for
        the rest of the session. The snapshot is the oldest state in the stream,
        so it must sort first.
        """
        df = pd.DataFrame(
            [
                # Connect-time snapshot: chaser was 1.0s behind the target.
                (4, 9.0, pd.NaT),
                (1, 8.0, pd.NaT),
                # Deltas since: the real gap has opened out to 7.0s.
                (4, 15.0, pd.Timestamp("2026-05-22T13:20:00")),
                (1, 8.0, pd.Timestamp("2026-05-22T13:20:01")),
            ],
            columns=["driver_number", "gap_to_leader", "date"],
        )
        assert _gap_between(df, chaser=4, target=1) == pytest.approx(7.0)


# -- compute_strike: end-to-end smoke --------------------------------

def test_compute_strike_returns_cant_close_when_chaser_is_slower():
    """End-to-end: chaser slower than target -> 'can't close' verdict."""
    intervals = _intervals_frame([
        (1, 0.0, "2026-05-22T13:00:00"),
        (4, 3.0, "2026-05-22T13:00:00"),
    ])
    # Driver 4 (chaser) is genuinely slower than driver 1 (target).
    chaser_laps = _laps_frame(4, [81.0, 81.1, 81.0, 81.2, 81.0])
    target_laps = _laps_frame(1, [80.0, 80.1, 80.0, 80.1, 80.0])
    laps = pd.concat([chaser_laps, target_laps], ignore_index=True)
    stints = pd.DataFrame(
        columns=["driver_number", "stint_number", "lap_start",
                 "tyre_age_at_start", "compound"]
    )
    drivers = pd.DataFrame(columns=["driver_number", "name_acronym"])

    result = compute_strike(
        chaser_number=4, target_number=1,
        intervals_df=intervals, laps_df=laps,
        stints_df=stints, drivers_df=drivers,
    )

    assert isinstance(result, StrikeResult)
    assert result.laps_to_catch is None
    assert "can't close" in result.verdict.lower()


def _two_car_inputs(gap_to_leader):
    intervals = _intervals_frame([(1, 0.0, "2026-05-22T13:00:00"), (4, gap_to_leader, "2026-05-22T13:00:00")])
    laps = pd.concat([_laps_frame(4, [80.0] * 6), _laps_frame(1, [81.0] * 6)], ignore_index=True)
    stints = pd.DataFrame(columns=["driver_number", "stint_number", "lap_start", "tyre_age_at_start", "compound"])
    drivers = pd.DataFrame(columns=["driver_number", "name_acronym"])
    return dict(intervals_df=intervals, laps_df=laps, stints_df=stints, drivers_df=drivers)


def test_compute_strike_uses_explicit_gap_when_leader_gap_is_nan():
    # Bug 1/10: gap-to-leader isn't comparable (lapped car, or the leader's
    # "LAP N"), but the feed's interval to the car ahead still is.
    result = compute_strike(4, 1, **_two_car_inputs(float("nan")), gap_seconds=2.5)
    assert result.gap_seconds == 2.5
    assert result.laps_to_catch == 3


def test_lap_counter_ahead_of_lap_rows_counts_from_the_counter():
    # The lap counter ticks seconds before the completed lap's rows arrive.
    # Rows say 6 laps done, the counter says the leader has done 7: the catch
    # lap must count from 7, or "on lap N" names a lap already under way.
    rows_only = compute_strike(4, 1, **_two_car_inputs(2.5))
    ticked = compute_strike(4, 1, **_two_car_inputs(2.5), leader_laps=7)
    assert ticked.laps_to_catch == rows_only.laps_to_catch == 3
    assert (rows_only.on_lap, ticked.on_lap) == (9, 10)
    # A counter behind the rows (stale snapshot) never moves the reference back.
    assert compute_strike(4, 1, **_two_car_inputs(2.5), leader_laps=3).on_lap == 9


def test_compute_strike_stops_after_race_distance():
    # Bug 12: predictions kept running after the chequered flag.
    result = compute_strike(4, 1, **_two_car_inputs(2.5), total_laps=6)
    assert result.laps_to_catch is None
    assert result.verdict == "Race distance complete"


# -- ETA summary ------------------------------------------------------

def _result(**kw):
    """StrikeResult with the fields eta_summary reads, defaulted to a catch."""
    base = dict(
        chaser="VER", target="NOR", gap_seconds=2.5,
        chaser_pace=90.0, target_pace=91.0, pace_delta=1.0,
        laps_to_catch=4, eta_seconds=360.0, on_lap=34,
        laps_remaining=20,
    )
    base.update(kw)
    return StrikeResult(**base)


def test_eta_summary_headline_counts_laps():
    head, detail = eta_summary(_result())
    assert head == "ETA 4 laps"
    assert "on lap 34" in detail
    assert "6m 00s" in detail


def test_eta_summary_next_lap_reads_naturally():
    head, _ = eta_summary(_result(laps_to_catch=1, gap_seconds=2.5, on_lap=31))
    assert head == "ETA next lap"


def test_eta_summary_sub_second_gap_is_this_lap():
    head, _ = eta_summary(_result(laps_to_catch=1, gap_seconds=0.4, on_lap=31))
    assert head == "ETA this lap"


def test_eta_summary_flags_a_catch_past_the_flag():
    head, detail = eta_summary(_result(laps_to_catch=12, laps_remaining=8))
    assert head == "Not before flag"
    assert "needs 12" in detail and "only 8" in detail


def test_eta_summary_falls_back_to_verdict_when_no_catch():
    head, detail = eta_summary(
        _result(laps_to_catch=None, eta_seconds=None, on_lap=None,
                verdict="VER can't close on current pace")
    )
    assert head == "–"
    assert detail == "VER can't close on current pace"


def test_eta_summary_omits_missing_detail_parts():
    _, detail = eta_summary(_result(eta_seconds=None))
    assert detail == "on lap 34"
