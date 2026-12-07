"""Race Breakdown charts: grid vs finish covers every starter, pit stops follow
the finishing order, and running-but-unclassified cars are not retirements."""

from __future__ import annotations

import pandas as pd

from charts.race_charts import grid_vs_finish_chart, pit_stop_chart
from queries.races import _mark_not_classified


def _results(rows):
    cols = ["number", "code", "family_name", "given_name", "grid", "position", "position_text", "status", "laps"]
    return pd.DataFrame(rows, columns=cols)


RESULTS = _results([
    (1, "VER", "Verstappen", "Max", 3, 1, "1", "Finished", 58),
    (4, "NOR", "Norris", "Lando", 1, 2, "2", "Finished", 58),
    (16, "LEC", "Leclerc", "Charles", 0, 3, "3", "Finished", 58),
    (18, "STR", "Stroll", "Lance", 2, None, "R", "Lapped", 43),
    (14, "ALO", "Alonso", "Fernando", 4, None, "R", "Engine", 20),
    (10, "GAS", "Gasly", "Pierre", 0, None, "W", "Withdrew", 0),
])


def test_grid_vs_finish_lists_every_starter_with_p1_on_top():
    fig = grid_vs_finish_chart(RESULTS)
    assert fig.layout.yaxis.categoryarray == ("VER", "NOR", "LEC", "STR", "ALO")
    assert fig.layout.yaxis.autorange == "reversed"
    assert len(fig.data) == 5


def test_grid_vs_finish_places_pit_lane_starts_and_unclassified_cars():
    fig = grid_vs_finish_chart(RESULTS)
    by_driver = {t.y[0]: t.x for t in fig.data}
    labels = dict(zip(fig.layout.xaxis.tickvals, fig.layout.xaxis.ticktext))
    assert labels[by_driver["LEC"][0]] == "PIT"
    assert labels[by_driver["ALO"][1]] == "NC"


def test_grid_vs_finish_separates_a_driver_in_two_cars():
    shared = _results([
        (34, None, "Fangio", "Juan", 3, 1, "1", "Finished", 98),
        (30, None, "Fangio", "Juan", 1, None, "R", "Fuel pump", 22),
    ])
    fig = grid_vs_finish_chart(shared)
    assert set(fig.layout.yaxis.categoryarray) == {"FAN #34", "FAN #30"}


def test_running_at_the_flag_is_not_classified_not_retired():
    marked = _mark_not_classified(_results([
        (18, "STR", "Stroll", "Lance", 2, None, "R", "Lapped", 43),
        (7, "MSC", "Schumacher", "Michael", 2, None, "R", "+11 Laps", 58),
        (14, "ALO", "Alonso", "Fernando", 4, None, "R", "Engine", 20),
        (1, "VER", "Verstappen", "Max", 3, 5, "5", "+1 Lap", 57),
    ]))
    assert marked["status"].tolist() == ["Not classified", "Not classified", "Engine", "+1 Lap"]
    assert marked["position_text"].tolist() == ["NC", "NC", "R", "5"]


def test_pit_stops_follow_finishing_order():
    stops = pd.DataFrame({
        "code": ["ALB", "VER", "VER", "NOR"],
        "family_name": ["Albon", "Verstappen", "Verstappen", "Norris"],
        "stop_number": [1, 1, 2, 1],
        "duration": ["22.1", "21.9", "23.0", "22.4"],
        "duration_s": [22.1, 21.9, 23.0, 22.4],
        "finish_order": [5, 1, 1, 2],
    })
    fig = pit_stop_chart(stops)
    assert fig.layout.xaxis.categoryarray == ("VER", "NOR", "ALB")
