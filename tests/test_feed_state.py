"""FeedState must match f1_live_client's rebuild-from-scratch functions."""

import os

import pandas as pd
import pytest

from data import f1_live_client as flc
from data.feed_state import FeedState
from live.recording import cut_at, entries_by_topic, lap_start_times, load_records

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "signalr_p2_sample.txt")
ABU_DHABI = os.path.join(
    os.environ.get("F1_RECORDINGS_DIR", os.path.expanduser("~/Desktop/f1-recordings")),
    "2026-abu-dhabi", "app_recording.txt",
)


def _latest(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return (df.sort_values("date", na_position="first", kind="stable")
              .groupby("driver_number", as_index=False).tail(1))


def _norm(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    return df.sort_values(by).reset_index(drop=True)


def assert_parity(entries):
    state = FeedState.from_entries(entries)
    timing = entries.get("TimingData", [])
    app = entries.get("TimingAppData", [])

    pd.testing.assert_frame_equal(
        _norm(state.drivers_df(), ["driver_number"]),
        _norm(flc.drivers_from_entries(entries.get("DriverList")), ["driver_number"]))

    pd.testing.assert_frame_equal(
        _norm(state.laps_df(), ["driver_number", "lap_number"]),
        _norm(flc.laps_from_entries(timing, app, None), ["driver_number", "lap_number"]),
        check_dtype=False)

    pd.testing.assert_frame_equal(
        _norm(state.stints_df(), ["driver_number", "stint_number"]),
        _norm(flc.stints_from_entries(app, timing), ["driver_number", "stint_number"]),
        check_dtype=False)

    pd.testing.assert_frame_equal(
        state.classification_df().reset_index(drop=True),
        flc.classification_from_entries(timing).reset_index(drop=True))

    pd.testing.assert_frame_equal(
        _norm(state.latest_intervals_df(), ["driver_number"]),
        _norm(_latest(flc.intervals_from_entries(timing, None)), ["driver_number"]),
        check_dtype=False)

    pd.testing.assert_frame_equal(
        _norm(state.latest_positions_df(), ["driver_number"]),
        _norm(_latest(flc.positions_from_entries(timing, None)), ["driver_number"]),
        check_dtype=False)

    assert state.lap_count() == flc.lap_count_from_entries(entries.get("LapCount"))


def test_parity_on_p2_fixture():
    assert_parity(entries_by_topic(load_records(FIXTURE)))


def test_records_fold_incrementally_like_a_batch():
    records = load_records(FIXTURE)
    incremental = FeedState()
    for r in records:
        incremental.apply(r.topic, r.ts, r.data)
    batch = FeedState.from_entries(entries_by_topic(records))
    pd.testing.assert_frame_equal(incremental.laps_df(), batch.laps_df())
    pd.testing.assert_frame_equal(incremental.latest_intervals_df(), batch.latest_intervals_df())
    assert incremental.feed_time == batch.feed_time


@pytest.mark.skipif(not os.path.exists(ABU_DHABI), reason="Abu Dhabi recording not present")
@pytest.mark.parametrize("lap", [11, 25, 45, None])
def test_parity_on_abu_dhabi(lap):
    records = load_records(ABU_DHABI)
    if lap is not None:
        records = cut_at(records, lap_start_times(records)[lap] + pd.Timedelta(45, unit="s"))
    assert_parity(entries_by_topic(records))
