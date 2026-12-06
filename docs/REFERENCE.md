# f1-dashboard reference

Moved out of `CLAUDE.md` (2026-08-18) so it is read on demand. Box-Box Live conventions
and the Time-to-Strike formula only matter when you are working on those surfaces.

## Box-Box Live conventions

The Live Session page is Box-Box Live (`live/` + `live_web/`) in a frame; the Streamlit page
that preceded it was removed on 2026-12-06 (git history has it). Layers:

| Layer | Owns |
|---|---|
| `live/sources.py` | `LiveSource` (schedule-driven recording + watchdog) and `ReplaySource` (virtual clock, seek, lap checkpoints) |
| `data/feed_state.py` | Folds one record at a time into running state; DataFrames are cached by version |
| `live/view_model.py` | State to the JSON view (tower, battles, strategy, race control); strike results cached per pair until a lap completes |
| `live/hub.py`, `live/server.py` | One view build per tick per source, pushed to every viewer over SSE |
| `live/replays.py` | Recordings library and per-viewer replays |
| `live_web/` | Svelte frontend; the built `dist` is committed |

### Running order = classification, not last lap
A retired car keeps its last on-track `Position` in the feed, which duplicated whoever is
really in that place (2026 Spain: Antonelli stayed "P2" after a DNF). Classification
(`f1_live_client.classification_from_lines`) re-ranks `Retired`/`Stopped` cars to the back, by
laps completed; their gap and interval are NaN and the tower shows `OUT`.

### Timed sessions rank on best laps
Practice, qualifying and testing have no race gaps: the tower's gap is to the fastest time,
interval is to the car ahead, the best lap gets its own column, and Battles and Time to Strike
are not built (`view.session.kind`). In qualifying the gaps and best laps are the current
segment's (`session.part`), and knocked-out cars stay where the feed puts them, dimmed, labelled
with the segment they went out in (worked out from the cut sizes in `NoEntries`).

### A tick must stay cheap at the end of a race
The Streamlit page re-parsed the whole recording every refresh, so its tick grew with session
length (10s at the start of Abu Dhabi 2026, 90s by lap 45) and the page stayed permanently
dimmed. `FeedState` folds each record once and caches derived frames by version. Anything
added to the per-tick path must be measured against a full-race recording, not the 100-second
fixture: `tools/bench_replay.py` on the Pi (budget: view build p95 well under the 0.5s tick).

### Replays
Each viewer gets their own `ReplaySource`; viewers of one file share one parsed `Recording`
(LRU of 2). Lap jumps start from the nearest checkpoint (every 10 laps, filled as replays pass
them). The library caches each recording as JSON in `.cache/` (keyed by mtime and size)
because parsing the Python-literal original takes ~20s on the Pi. Replays are refused, and
running ones closed, while a session is live.

### Time-to-Strike formula
Implemented in `queries/strike.py` as a pure function returning `StrikeResult`. The solver walks forward lap by lap, accumulating per-lap pace advantage until it covers the current gap:
```
catches on smallest k such that
  Σ_{i=1..k} (target_pace_i − chaser_pace_i) >= gap_seconds
where pace_i for each driver = base_pace + deg_slope * i
```
- `gap_seconds` = chaser's `gap_to_leader` − target's `gap_to_leader`
- `base_pace` and `deg_slope` come from a linear fit on the last 5 clean laps (pit-out and outlier-slow laps stripped). With <3 clean laps the slope falls back to 0 and the math collapses to the old flat-pace `ceil(gap / Δpace)`.
- Returns `None` (→ "can't close") when the cumulative advantage never covers the gap within 80 projected laps. This handles the case where current pace_delta is small but degradation closes the gap — and the inverse, where the chaser is currently faster but is degrading harder.

Confidence label (high/medium/low) is heuristic from pace-delta magnitude, lap-time stdev, tire-age delta, **deg-slope gap** (target degrading faster widens the window), and close proximity (sub-second gaps). The function fills `result.notes[]` so the UI can show *why* a verdict was given.

**2026 reg note:** DRS no longer exists; overtaking uses manual override mode (electrical boost) plus active aero. There's no "within 1 second" technical trigger anymore, but a sub-second gap still indicates "overtake imminent" because slipstream + override windows favour the chaser at that range. The constant in `strike.py` is named `PROXIMITY_THRESHOLD_S`, not the legacy `DRS_THRESHOLD_S`.
