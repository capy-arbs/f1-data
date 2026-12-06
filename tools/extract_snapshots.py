"""Freeze a recording into view-model JSON fixtures for designing the live UI.

    python -m tools.extract_snapshots RECORDING --lap 11 --lap 18 --end \
        --out live_web/public/fixtures --prefix abu-dhabi

Each ``--lap N`` cuts the feed 45s after the leader starts lap N (mid-lap, so
sectors are part-filled like a real screen). ``--end`` uses the whole recording.
"""

from __future__ import annotations

import argparse
import json
import os
import time

import pandas as pd

from live.recording import cut_at, entries_by_topic, lap_start_times, load_records
from live.view_model import build_view_from_entries

MID_LAP = pd.Timedelta(seconds=45)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recording")
    ap.add_argument("--lap", type=int, action="append", default=[])
    ap.add_argument("--end", action="store_true", help="also write the end-of-recording state")
    ap.add_argument("--out", default="live_web/public/fixtures")
    ap.add_argument("--prefix", required=True)
    args = ap.parse_args()

    records = load_records(args.recording)
    starts = lap_start_times(records)
    cuts = []
    for lap in args.lap:
        if lap not in starts:
            raise SystemExit(f"lap {lap} not in recording (have {min(starts)}-{max(starts)})")
        cuts.append((f"{args.prefix}-lap{lap:02d}", starts[lap] + MID_LAP))
    if args.end:
        cuts.append((f"{args.prefix}-end", None))

    os.makedirs(args.out, exist_ok=True)
    index_path = os.path.join(args.out, "index.json")
    index = json.load(open(index_path)) if os.path.exists(index_path) else []
    for name, cutoff in cuts:
        t0 = time.perf_counter()
        subset = records if cutoff is None else cut_at(records, cutoff)
        view = build_view_from_entries(entries_by_topic(subset))
        with open(os.path.join(args.out, f"{name}.json"), "w") as f:
            json.dump(view, f, indent=1)
        lap = view["session"]["lap"]
        label = f"{view['session']['event']} {view['session']['name']} - lap {lap['current']}/{lap['total']}"
        index = [e for e in index if e["name"] != name] + [{"name": name, "label": label}]
        print(f"{name}: {label}, {len(view['tower'])} cars, {time.perf_counter() - t0:.1f}s")
    index.sort(key=lambda e: e["name"])
    with open(index_path, "w") as f:
        json.dump(index, f, indent=1)


if __name__ == "__main__":
    main()
