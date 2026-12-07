"""Tests for data/loader.py helpers.

Covers _parse_pit_duration because it handles two genuinely different
input formats (seconds "22.630" and M:SS.mmm "18:01.553") plus the
malformed edge cases that Jolpica occasionally emits.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from data.loader import _parse_pit_duration


class TestParsePitDuration:
    def test_normal_seconds_string(self):
        assert _parse_pit_duration("22.630") == pytest.approx(22.63)

    def test_minutes_seconds_string(self):
        # Long red-flag / repair stops come back as M:SS.mmm.
        assert _parse_pit_duration("18:01.553") == pytest.approx(1081.553, abs=1e-3)

    def test_integer_seconds_string(self):
        assert _parse_pit_duration("3") == 3.0

    def test_strips_whitespace(self):
        assert _parse_pit_duration("  22.630  ") == pytest.approx(22.63)

    def test_none_returns_none(self):
        assert _parse_pit_duration(None) is None

    def test_empty_string_returns_none(self):
        assert _parse_pit_duration("") is None

    def test_whitespace_only_returns_none(self):
        assert _parse_pit_duration("   ") is None

    def test_unparseable_garbage_returns_none(self):
        assert _parse_pit_duration("not-a-number") is None

    def test_malformed_minutes_returns_none(self):
        # "1:2:3" — split(":", 1) → ("1", "2:3"); float("2:3") raises.
        assert _parse_pit_duration("1:2:3") is None

    def test_minute_part_must_be_int(self):
        # "abc:30.5" — int("abc") raises → None.
        assert _parse_pit_duration("abc:30.5") is None


# -- Calendar renumbering ------------------------------------------------------

import sqlite3  # noqa: E402
from datetime import UTC, datetime  # noqa: E402

from data import loader  # noqa: E402
from db.schema import SCHEMA_SQL  # noqa: E402

YEAR = datetime.now(UTC).year      # the current season is the one that refetches


def _race(rnd, name, circuit):
    return {"season": str(YEAR), "round": str(rnd), "raceName": name, "date": f"{YEAR}-01-{rnd:02d}",
            "Circuit": {"circuitId": circuit, "circuitName": circuit, "Location": {}}}


@pytest.fixture
def conn(monkeypatch):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA_SQL)
    monkeypatch.setattr(loader, "API_RATE_LIMIT_DELAY", 0)
    return c


def _load(conn, monkeypatch, calendar):
    conn.execute("DELETE FROM fetch_log")
    monkeypatch.setattr(loader, "fetch_races", lambda year: calendar)
    loader.load_races(conn, YEAR)
    return {r["round"]: r["race_name"] for r in conn.execute("SELECT round, race_name FROM races")}


def test_inserted_race_renumbers_our_rows(conn, monkeypatch):
    # 2026: "Bahrain Grand Prix in Malaysia" was added as round 16 mid-season.
    # Results attach by round, so rows that kept their old names showed each
    # race's results under the previous race's name.
    _load(conn, monkeypatch, [_race(1, "A", "a"), _race(2, "B", "b"), _race(3, "C", "c")])
    got = _load(conn, monkeypatch, [_race(1, "A", "a"), _race(2, "X", "x"), _race(3, "B", "b"), _race(4, "C", "c")])
    assert got == {1: "A", 2: "X", 3: "B", 4: "C"}
    assert conn.execute("SELECT circuit_id FROM races WHERE round=2").fetchone()[0] == "x"


def test_dropped_race_is_removed_only_when_empty(conn, monkeypatch):
    _load(conn, monkeypatch, [_race(1, "A", "a"), _race(2, "B", "b"), _race(3, "C", "c"), _race(4, "D", "d")])
    conn.execute("INSERT INTO drivers (driver_id, given_name, family_name) VALUES ('x', 'X', 'X')")
    conn.execute("INSERT INTO constructors (constructor_id, name) VALUES ('t', 'T')")
    race4 = conn.execute("SELECT race_id FROM races WHERE round=4").fetchone()[0]
    conn.execute("INSERT INTO results (race_id, driver_id, number, constructor_id, grid, position_text, points, laps, status) "
                 "VALUES (?, 'x', 1, 't', 1, '1', 25, 50, 'Finished')", (race4,))
    got = _load(conn, monkeypatch, [_race(1, "A", "a"), _race(2, "B", "b")])
    assert got == {1: "A", 2: "B", 4: "D"}          # empty round 3 deleted, round 4 kept (has results)


def test_unclassified_constructor_standing_is_skipped(conn, monkeypatch):
    # 1958 lists teams with no championship position (positionText "-").
    _load(conn, monkeypatch, [_race(1, "A", "a")])
    team = lambda cid, **pos: {"Constructor": {"constructorId": cid, "name": cid}, "points": "8", "wins": "1", **pos}  # noqa: E731
    monkeypatch.setattr(loader, "fetch_constructor_standings_for_round", lambda y, r: [{"ConstructorStandings": [
        team("vanwall", position="1"), team("porsche", positionText="-")]}])
    loader.load_constructor_standings(conn, YEAR)
    assert [r[0] for r in conn.execute("SELECT constructor_id FROM constructor_standings")] == ["vanwall"]


def test_car_number_missing_is_zero():
    # 1961 French GP: Bordeu's withdrawn entry has number "None".
    assert loader._car_number({"number": "None"}) == 0
    assert loader._car_number({}) == 0
    assert loader._car_number({"number": "34"}) == 34


def test_position_comes_from_the_classification():
    # Jolpica numbers every car in "position"; positionText says if it was classified.
    assert loader._classified_position({"position": "3", "positionText": "3"}) == 3
    for text in ("R", "D", "W", "N"):
        assert loader._classified_position({"position": "13", "positionText": text}) is None
