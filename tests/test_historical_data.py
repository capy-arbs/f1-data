"""Old-era data rules: shared drives and pre-1991 dropped scores.

1956 Argentine GP, simplified: Fangio retired car 30, took over Musso's car 34
and won, so Fangio has two result rows and car 34 has two drivers, each
credited P1 with half the points. That season only the best five results
counted, so the official total is below the sum of every result.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager

import pytest

from db.schema import SCHEMA_SQL

FIXTURE = """
INSERT INTO circuits (circuit_id, name) VALUES ('galvez', 'Autódromo Oscar Gálvez'), ('monaco', 'Monaco');
INSERT INTO races (race_id, season, round, race_name, circuit_id, date) VALUES
    (1, 1956, 1, 'Argentine Grand Prix', 'galvez', '1956-01-22'),
    (2, 1956, 2, 'Monaco Grand Prix', 'monaco', '1956-05-13');
INSERT INTO drivers (driver_id, given_name, family_name) VALUES
    ('fangio', 'Juan', 'Fangio'), ('musso', 'Luigi', 'Musso'), ('moss', 'Stirling', 'Moss'),
    ('collins', 'Peter', 'Collins');
INSERT INTO constructors (constructor_id, name) VALUES ('ferrari', 'Ferrari'), ('maserati', 'Maserati');
INSERT INTO results (race_id, driver_id, number, constructor_id, grid, position, position_text, points, status) VALUES
    (1, 'fangio', 34, 'ferrari', 3, 1, '1', 4.5, 'Finished'),
    (1, 'musso', 34, 'ferrari', 5, 1, '1', 4.0, 'Finished'),
    (1, 'fangio', 30, 'ferrari', 1, NULL, 'R', 0, 'Fuel pump'),
    (1, 'moss', 7, 'maserati', 0, 2, '2', 6, 'Finished'),
    (2, 'fangio', 20, 'maserati', 1, 2, '2', 6, 'Finished'),
    (2, 'moss', 28, 'maserati', 2, 1, '1', 8, 'Finished'),
    (2, 'musso', 22, 'ferrari', 0, NULL, 'W', 0, 'Withdrew'),
    (2, 'collins', 26, 'ferrari', 4, NULL, 'R', 0, 'Engine');
INSERT INTO driver_standings (season, round, driver_id, constructor_id, position, points, wins) VALUES
    (1956, 2, 'fangio', 'ferrari', 2, 10.0, 1),
    (1956, 2, 'moss', 'maserati', 1, 14.0, 1),
    (1956, 2, 'musso', 'ferrari', 3, 4.0, 1);
"""


@pytest.fixture
def db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    conn.executescript(FIXTURE)

    @contextmanager
    def fake_get_db():
        yield conn

    from queries import circuits, drivers, historical, what_if
    for mod in (circuits, drivers, historical, what_if):
        monkeypatch.setattr(mod, "get_db", fake_get_db)
    return conn


def test_race_entries_is_one_row_per_driver_per_race(db):
    rows = db.execute("SELECT driver_id, number, position, points, grid, cars FROM race_entries "
                      "WHERE race_id = 1 ORDER BY driver_id").fetchall()
    assert [tuple(r) for r in rows] == [
        ("fangio", 34, 1, 4.5, 1, 2),        # best car, points of both, best grid
        ("moss", 7, 2, 6, None, 1),          # grid 0 is unknown, not "ahead of pole"
        ("musso", 34, 1, 4.0, 5, 1),
    ]


def test_counts_a_two_car_race_once(db):
    from queries.drivers import get_career_stats
    stats = get_career_stats("fangio")
    assert (stats["races"], stats["wins"], stats["dnfs"], stats["total_points"]) == (2, 1, 0, 10.5)


def test_withdrawals_are_not_starts_and_retirements_are_dnfs(db):
    from queries.drivers import get_career_stats
    musso, collins = get_career_stats("musso"), get_career_stats("collins")
    assert (musso["races"], musso["dnfs"]) == (1, 0)       # withdrew from Monaco: not a start
    assert (collins["races"], collins["dnfs"]) == (1, 1)


def test_season_points_are_official_and_scored_is_kept(db):
    from queries.drivers import get_season_stats
    row = get_season_stats("fangio").iloc[0]
    db.execute("UPDATE driver_standings SET points = 9 WHERE driver_id = 'fangio'")   # best results only
    assert (row["points"], row["points_scored"]) == (10.0, 10.5)
    assert get_season_stats("fangio").iloc[0]["points"] == 9


def test_head_to_head_and_teammates_do_not_multiply(db):
    from queries.drivers import get_head_to_head, get_teammate_seasons
    assert len(get_head_to_head("fangio", "musso")) == 1
    assert len(get_head_to_head("fangio", "moss")) == 2
    assert len(get_teammate_seasons("fangio", "musso")) == 1


def test_calendar_lists_a_shared_win_once(db):
    from queries.circuits import get_race_calendar
    cal = get_race_calendar(1956)
    assert len(cal) == 2
    assert set(cal.iloc[0]["winner"].split(" / ")) == {"Juan Fangio", "Luigi Musso"}


def test_season_supplements_one_row_per_season_with_every_team(db):
    from queries.drivers import get_season_supplements
    sup = get_season_supplements("fangio")
    assert sup.to_dict("records") == [{"season": 1956, "champ_pos": 2, "team": "Ferrari / Maserati"}]


def test_what_if_keeps_drivers_without_a_code(db):
    from queries.what_if import calculate_standings, get_season_results
    results = get_season_results(1956)
    assert len(results) == 7                     # one row per driver per race
    standings = calculate_standings(results)
    assert list(standings["driver_id"])[:3] == ["moss", "fangio", "musso"]


def test_momentum_and_normalization(db):
    from queries.historical import get_championship_momentum, get_normalized_season_points
    m = get_championship_momentum(1956)
    assert m.groupby("driver")["points"].sum().to_dict() == {"Collins": 0.0, "Fangio": 10.5, "Moss": 14.0,
                                                             "Musso": 4.0}
    n = get_normalized_season_points("fangio", "2010-present")
    assert (n.iloc[0]["races"], n.iloc[0]["actual_points"]) == (2, 10.0)
