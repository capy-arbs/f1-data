"""Tick-cost benchmark: replay a recording record by record and build the view
every ``--every`` seconds of feed time, as the live server does.

    python -m tools.bench_replay RECORDING [--every 1.0]

Reports per-tick build time over the race. Bug 11's gate is that the tail of a
full race stays as cheap as the start (budget: 100 ms per tick on the Pi).
"""

from __future__ import annotations

import argparse
import statistics
import time

import pandas as pd

from data.feed_state import FeedState
from live.recording import load_records
from live.view_model import BattleCache, build_view


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("recording")
    ap.add_argument("--every", type=float, default=1.0)
    args = ap.parse_args()

    records = load_records(args.recording)
    state, cache = FeedState(), BattleCache()
    step = pd.Timedelta(seconds=args.every)
    next_tick = None
    ticks: list[tuple[int, float, float]] = []  # (lap, apply_ms, build_ms)
    apply_s = 0.0
    for r in records:
        t0 = time.perf_counter()
        state.apply(r.topic, r.ts, r.data)
        apply_s += time.perf_counter() - t0
        if state.feed_time is pd.NaT:
            continue
        if next_tick is None:
            next_tick = state.feed_time
        if state.feed_time >= next_tick:
            t1 = time.perf_counter()
            view = build_view(state, cache)
            ticks.append((view["session"]["lap"]["current"] or 0, apply_s * 1e3, (time.perf_counter() - t1) * 1e3))
            apply_s = 0.0
            next_tick = state.feed_time + step

    builds = [b for _, _, b in ticks]
    applies = [a for _, a, _ in ticks]
    print(f"{len(records)} records, {len(ticks)} ticks")
    print(f"build ms  median {statistics.median(builds):.1f}  p95 {sorted(builds)[int(len(builds) * .95)]:.1f}  max {max(builds):.1f}")
    print(f"apply ms per tick  median {statistics.median(applies):.2f}  max {max(applies):.1f}")
    print("by lap bucket (median build ms / max):")
    buckets: dict[int, list[float]] = {}
    for lap, _, b in ticks:
        buckets.setdefault(lap // 10 * 10, []).append(b)
    for k in sorted(buckets):
        v = buckets[k]
        print(f"  laps {k:>2}-{k + 9:<2}  {statistics.median(v):6.1f}  {max(v):6.1f}  ({len(v)} ticks)")


if __name__ == "__main__":
    main()
