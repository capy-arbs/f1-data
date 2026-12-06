"""Backtest Time-to-Strike against what actually happened in a recording.

    python -m tools.backtest_strike RECORDING [RECORDING ...] [--horizon 10] [--show 15]

At the start of every leader lap, every adjacent running pair gets a
prediction from the live view model's battle logic. The truth is read from
the same recording afterwards: the first later lap boundary where the chaser
is within ``CATCH_S`` of the target or ahead of it.

A sample is discarded when its outcome is decided by something the solver
can't see: either car pits or retires inside the window, or the track goes
non-green (SC/VSC/red compresses gaps). Pairs already within ``CATCH_S`` at
prediction time are skipped (nothing left to predict).
"""

from __future__ import annotations

import argparse
import statistics
from dataclasses import dataclass

import pandas as pd

from data.feed_state import FeedState
from live.recording import load_records
from live.view_model import BattleCache, build_view

CATCH_S = 1.0


@dataclass
class Snap:
    lap: int
    gap: dict[int, float | None]      # gap to leader, None when not comparable
    pos: dict[int, int]
    pits: dict[int, int]
    retired: set[int]
    green: bool
    battles: list[dict]


def _snapshots(path: str) -> list[Snap]:
    state, cache = FeedState(), BattleCache()
    snaps: list[Snap] = []
    last_lap = None
    for r in load_records(path):
        state.apply(r.topic, r.ts, r.data)
        if r.topic != "LapCount" or not r.ts:
            continue
        lap = state.lap_count()[0]
        if lap is None or lap == last_lap:
            continue
        last_lap = lap
        view = build_view(state, cache)
        tower = view["tower"]
        snaps.append(Snap(
            lap=lap,
            gap={t["num"]: t["gap_s"] for t in tower},
            pos={t["num"]: t["pos"] for t in tower},
            pits={t["num"]: t["pits"] for t in tower},
            retired={t["num"] for t in tower if t["state"] == "retired"},
            green=view["session"]["track"]["code"] == "green",
            battles=view["battles"],
        ))
    return snaps


def _direct_gap(s: Snap, chaser: int, target: int) -> float | None:
    gc, gt = s.gap.get(chaser), s.gap.get(target)
    if gc is None or gt is None:
        return None
    return gc - gt


def evaluate(snaps: list[Snap], horizon: int) -> list[dict]:
    rows = []
    for i, s in enumerate(snaps):
        future = snaps[i + 1: i + 1 + horizon]
        if len(future) < horizon:
            break
        for b in s.battles:
            c, t, g0 = b["chaser"], b["target"], b["gap_s"]
            if g0 is None or g0 <= CATCH_S:
                continue
            invalid = None
            actual = None
            for k, f in enumerate(future, start=1):
                if not f.green or not s.green:
                    invalid = "track not green"
                elif f.pits.get(c) != s.pits.get(c) or f.pits.get(t) != s.pits.get(t):
                    invalid = "pit stop"
                elif c in f.retired or t in f.retired:
                    invalid = "retired"
                if invalid:
                    break
                passed = f.pos.get(c, 99) < f.pos.get(t, 0)
                gap = _direct_gap(f, c, t)
                if passed or (gap is not None and gap <= CATCH_S):
                    actual = k
                    break
            if invalid:
                continue
            pred = b["laps_to_catch"]
            rows.append({
                "lap": s.lap, "chaser": c, "target": t, "gap": g0,
                "pace_delta": b["pace_delta"], "confidence": b["confidence"],
                "pred": pred if pred is not None and pred <= horizon else None,
                "predicted_any": b["eta"] != "–" and b["laps_to_catch"] is not None,
                "actual": actual, "verdict": b["verdict"],
            })
    return rows


def report(rows: list[dict], show: int) -> None:
    n = len(rows)
    tp = [r for r in rows if r["pred"] is not None and r["actual"] is not None]
    fp = [r for r in rows if r["pred"] is not None and r["actual"] is None]
    fn = [r for r in rows if r["pred"] is None and r["actual"] is not None]
    tn = [r for r in rows if r["pred"] is None and r["actual"] is None]
    no_pred = [r for r in rows if r["pace_delta"] is None]
    print(f"samples {n}  (no prediction possible: {len(no_pred)})")
    print(f"  predicted catch & caught      {len(tp):4d}")
    print(f"  predicted catch, never caught {len(fp):4d}")
    print(f"  no catch predicted, caught    {len(fn):4d}")
    print(f"  no catch predicted, no catch  {len(tn):4d}")
    precision = len(tp) / (len(tp) + len(fp)) if tp or fp else float("nan")
    recall = len(tp) / (len(tp) + len(fn)) if tp or fn else float("nan")
    print(f"  precision {precision:.2f}  recall {recall:.2f}")
    if tp:
        err = [abs(r["pred"] - r["actual"]) for r in tp]
        print(f"  lap error when both: median {statistics.median(err):.1f}  mean {statistics.mean(err):.2f}")
    slower = [r for r in fp + tp if r["pace_delta"] is not None and r["pace_delta"] < 0]
    print(f"  catches predicted while chaser currently SLOWER: {len(slower)} "
          f"(of which caught: {sum(1 for r in slower if r['actual'] is not None)})")
    by_conf: dict[str, list[dict]] = {}
    for r in tp + fp:
        by_conf.setdefault(r["confidence"], []).append(r)
    for conf in ("high", "medium", "low"):
        group = by_conf.get(conf, [])
        if group:
            hits = sum(1 for r in group if r["actual"] is not None)
            print(f"  confidence {conf:<6} predicted catches {len(group):3d}  came true {hits / len(group):.0%}")
    if show and fp:
        print(f"\nworst false catches (first {show}):")
        for r in sorted(fp, key=lambda r: r["pred"])[:show]:
            print(f"  L{r['lap']:>2} {r['chaser']:>2}->{r['target']:<2} gap {r['gap']:5.2f} "
                  f"pace {r['pace_delta']:+.2f} pred {r['pred']} ({r['confidence']})  {r['verdict']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recordings", nargs="+")
    ap.add_argument("--horizon", type=int, default=10)
    ap.add_argument("--show", type=int, default=10)
    args = ap.parse_args()
    rows: list[dict] = []
    for path in args.recordings:
        snaps = _snapshots(path)
        got = evaluate(snaps, args.horizon)
        print(f"{path}: {len(snaps)} laps, {len(got)} valid samples")
        rows += got
    report(rows, args.show)


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    main()
