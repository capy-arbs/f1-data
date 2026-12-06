"""Unit tests for the SignalR live-timing path.

F1's static ``.jsonStream`` archive isn't published until a session finishes
archiving, so genuinely-live data comes from the SignalR Core websocket
(``data/f1_signalr.py``). These tests cover the record format and the replay
through ``data/f1_live_client.py``'s shaping functions, pinned against a real
captured sample of Austrian GP 2026 Practice 2 (no network, no threads).
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import data.f1_live_client as flc
import data.f1_signalr as sg
from data.feed_state import FeedState
from live.recording import entries_by_topic, load_records

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "signalr_p2_sample.txt"
ENTRIES = entries_by_topic(load_records(str(FIXTURE)))


class TestParseLine:
    def test_snapshot_line_json_string_payload(self):
        # Initial-state records carry the payload as a JSON *string*.
        line = "['Heartbeat', '{\"Utc\": \"2026-06-26T15:14:51Z\", \"_kf\": true}', '']"
        topic, ts, data = sg._parse_line(line)
        assert topic == "Heartbeat"
        assert ts == ""
        assert data == {"Utc": "2026-06-26T15:14:51Z", "_kf": True}

    def test_delta_line_dict_payload(self):
        # Feed deltas carry the payload as an already-parsed dict + ISO ts.
        line = "['TimingData', {'Lines': {'1': {'NumberOfLaps': 7}}}, '2026-06-26T15:15:00.5Z']"
        topic, ts, data = sg._parse_line(line)
        assert topic == "TimingData"
        assert ts == "2026-06-26T15:15:00.5Z"
        assert data == {"Lines": {"1": {"NumberOfLaps": 7}}}

    def test_blank_and_partial_lines_are_none(self):
        assert sg._parse_line("") is None
        assert sg._parse_line("   ") is None
        # A truncated last line (recorder mid-write) must not raise.
        assert sg._parse_line("['TimingData', {'Lines': {'1': {'Num") is None

    def test_non_list_record_is_none(self):
        assert sg._parse_line("{'not': 'a list'}") is None

    def test_unparseable_payload_is_none(self):
        assert sg._parse_line("['Heartbeat', '{not valid json', '']") is None


class TestRecordedEntries:
    def test_grouped_by_topic_in_arrival_order(self):
        td, wx = ENTRIES["TimingData"], ENTRIES["WeatherData"]
        assert td and wx
        assert td[0][0] == ""                       # snapshot first, untimestamped
        assert all(ts for ts, _ in td[1:])           # then ISO-stamped deltas
        assert "Lines" in td[0][1]

    def test_folding_never_modifies_a_shared_recording(self):
        # Every replay of a recording shares its records (live/recording.py),
        # so the fold must copy nested dicts rather than alias them; an
        # aliased merge would rewrite the first delta into the final state.
        records = load_records(str(FIXTURE))
        before = repr([r.data for r in records])
        state = FeedState()
        for r in records:
            state.apply(r.topic, r.ts, r.data)
        assert repr([r.data for r in records]) == before


class TestParseTsIso:
    def test_iso_timestamp_absolute(self):
        # SignalR stamps absolute ISO times; session_start is irrelevant.
        ts = flc._parse_ts("2026-06-26T15:15:01.298Z", None)
        assert ts.year == 2026 and ts.hour == 15 and ts.minute == 15
        assert ts.tzinfo is None  # normalised to naive UTC

    def test_relative_timestamp_still_works(self):
        import pandas as pd
        start = pd.Timestamp("2026-06-26 15:00:00")
        ts = flc._parse_ts("00:05:30.000", start)
        assert ts == pd.Timestamp("2026-06-26 15:05:30")

    def test_empty_is_nat(self):
        import pandas as pd
        assert flc._parse_ts("", None) is pd.NaT


class TestNormalizeTimingLine:
    def test_sectors_list_becomes_index_dict(self):
        upd = {"Sectors": [{"Value": "17.1"}, {"Value": "52.7"}, {"Value": "40.4"}]}
        out = flc._normalize_timing_line(upd)
        assert out["Sectors"] == {"0": {"Value": "17.1"},
                                  "1": {"Value": "52.7"},
                                  "2": {"Value": "40.4"}}

    def test_sectors_dict_passthrough(self):
        upd = {"Sectors": {"2": {"Value": "40.4"}}}
        assert flc._normalize_timing_line(upd)["Sectors"] == {"2": {"Value": "40.4"}}

    def test_does_not_mutate_source(self):
        upd = {"Sectors": [{"Value": "17.1"}], "NumberOfLaps": 5}
        flc._normalize_timing_line(upd)
        assert isinstance(upd["Sectors"], list)  # original untouched


class TestReplayThroughParsers:
    def test_drivers(self):
        df = flc.drivers_from_entries(ENTRIES["DriverList"])
        assert len(df) == 22
        nor = df[df["driver_number"] == 1].iloc[0]
        assert nor["name_acronym"] == "NOR"
        assert nor["team_name"] == "McLaren"

    def test_classification_orders_by_position(self):
        df = flc.classification_from_entries(ENTRIES["TimingData"])
        assert len(df) == 22
        assert df.iloc[0]["position"] == 1
        # Positions are a dense 1..N ranking.
        assert list(df["position"]) == list(range(1, 23))

    def test_laps_have_sector_times(self):
        laps = flc.laps_from_entries(ENTRIES["TimingData"], ENTRIES["TimingAppData"], None)
        assert not laps.empty
        # Car 3 completed a lap 5 with three real sector times in the sample.
        row = laps[(laps["driver_number"] == 3) & (laps["lap_number"] == 5)].iloc[0]
        assert math.isclose(row["duration_sector_1"], 17.120, abs_tol=0.01)
        assert math.isclose(row["lap_duration"], 110.359, abs_tol=0.01)
        assert row["compound"] == "MEDIUM"

    def test_weather_parsed(self):
        w = flc.weather_from_entries(ENTRIES["WeatherData"], None)
        assert not w.empty
        assert 25 <= w["air_temperature"].iloc[0] <= 45
        assert w["track_temperature"].iloc[0] > w["air_temperature"].iloc[0]

    def test_intervals_leader_zero(self):
        iv = flc.intervals_from_entries(ENTRIES["TimingData"], None)
        assert not iv.empty
        # The session leader's gap_to_leader is 0.
        assert (iv["gap_to_leader"] == 0.0).any()
