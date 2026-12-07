"""One-off: rebuild ``results`` with the car-number key.

``results`` was ``UNIQUE(race_id, driver_id)``, which silently dropped a
driver's second car in a race (1950s-60s shared drives). SQLite can't alter a
constraint, so the table is recreated from ``db/schema.py``. Its rows are
dropped, not patched (they carry no car numbers), and the ``results`` fetch log
is cleared so ``tools/backfill.py`` reloads every season. Safe to rerun: it
does nothing once the table has a ``number`` column.

    python -m tools.migrate_results_key path/to/f1_data.db
"""

from __future__ import annotations

import argparse
import sqlite3

from db.schema import SCHEMA_SQL


def migrate(conn: sqlite3.Connection) -> bool:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(results)")}
    if "number" in cols:
        return False
    with conn:
        conn.execute("DROP VIEW IF EXISTS race_entries")
        conn.execute("DROP TABLE results")
        conn.execute("DELETE FROM fetch_log WHERE endpoint = 'results'")
    conn.executescript(SCHEMA_SQL)
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("db")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)
    print("migrated" if migrate(conn) else "already migrated")
    conn.execute("VACUUM")
    conn.close()


if __name__ == "__main__":
    main()
