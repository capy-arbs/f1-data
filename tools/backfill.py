"""Load full seasons (results, qualifying, sprints, standings) into a database.

Runs ``data.loader.load_season`` one season at a time, paced for Jolpica's
hourly limit. Resumable: finished steps are recorded in ``fetch_log``, so
rerunning after an interruption picks up where it stopped. Run it off the Pi
against a copy of the database, then commit the result.

    python -m tools.backfill --db ~/Desktop/f1-backfill/f1_data.db --from 1950 --to 2026 \\
        --refetch 1950-1955

``--refetch`` forgets what is stored for those seasons first (all but the race
winners archive), for seasons loaded by an older, buggy loader.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
import traceback
from datetime import UTC, datetime

import requests

from data import fetcher
from data.loader import load_season

_SEASON_TABLES = ("driver_standings", "constructor_standings")
_RACE_TABLES = ("results", "qualifying", "sprint_results", "pit_stops")


def forget(conn: sqlite3.Connection, first: int, last: int) -> None:
    with conn:
        conn.execute("DELETE FROM fetch_log WHERE season BETWEEN ? AND ? AND endpoint != 'race_winners'",
                     (first, last))
        for t in _SEASON_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE season BETWEEN ? AND ?", (first, last))
        for t in _RACE_TABLES:
            conn.execute(f"DELETE FROM {t} WHERE race_id IN "
                         f"(SELECT race_id FROM races WHERE season BETWEEN ? AND ?)", (first, last))


def _log(msg: str) -> None:
    print(f"{datetime.now(UTC):%Y-%m-%d %H:%M:%S}Z {msg}", flush=True)


def _counts(conn: sqlite3.Connection, year: int) -> str:
    q = conn.execute(
        "SELECT (SELECT COUNT(*) FROM races WHERE season=?1), "
        "(SELECT COUNT(*) FROM results JOIN races USING(race_id) WHERE season=?1), "
        "(SELECT COUNT(*) FROM qualifying JOIN races USING(race_id) WHERE season=?1), "
        "(SELECT COUNT(DISTINCT round) FROM driver_standings WHERE season=?1), "
        "(SELECT COUNT(DISTINCT round) FROM constructor_standings WHERE season=?1)", (year,)).fetchone()
    return "races {} results {} qualifying {} driver-standing rounds {} constructor rounds {}".format(*q)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--from", dest="first", type=int, required=True)
    ap.add_argument("--to", dest="last", type=int, required=True)
    ap.add_argument("--refetch", help="season range to forget first, e.g. 1950-1955")
    ap.add_argument("--interval", type=float, default=8.0, help="seconds between requests")
    ap.add_argument("--attempts", type=int, default=5)
    args = ap.parse_args()

    fetcher.MIN_INTERVAL = args.interval
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if args.refetch:
        a, b = (int(x) for x in args.refetch.split("-"))
        forget(conn, a, b)
        _log(f"forgot {a}-{b}")

    failed = []
    for year in range(args.first, args.last + 1):
        for attempt in range(1, args.attempts + 1):
            try:
                load_season(conn, year)
                break
            except requests.RequestException as e:  # network or API trouble: pause and retry
                conn.rollback()
                _log(f"{year} attempt {attempt} failed: {e!r}")
                time.sleep(120 * attempt)
            except Exception:  # a data shape the loader doesn't handle: retrying won't help
                conn.rollback()
                _log(f"{year} FAILED:\n{traceback.format_exc()}")
                failed.append(year)
                break
        else:
            failed.append(year)
        if year not in failed:
            _log(f"{year} {_counts(conn, year)}")
    _log(f"done; failed seasons: {failed or 'none'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
