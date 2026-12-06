# Race-day log: 2026 Abu Dhabi GP (season finale), 2026-12-06

Live observation of the SignalR path and Time-to-Strike during the last race of the
season. Written as it happens. Nothing here is fixed yet; this is the offseason worklist.

## Setup

| Item | Value |
|---|---|
| Deployed commit | `7103954` (includes the `ca501f1` tail-reader fix) |
| App recording | `/tmp/f1_live/2026_Abu_Dhabi_Grand_Prix_Race.txt`, started 13:16:27 UTC |
| Archived copies | `/opt/f1-dashboard/watch/2026-abu-dhabi/` on the Pi (survives reboot) |
| Watcher | `f1-race-watch` transient unit, own recording in `/opt/f1-dashboard/watch/rec`, JSONL in `watch/watch.jsonl` |

## Wrap-up (14:43 UTC)

- Race finished 14:31:08. Feed and recorder stayed connected the whole race; no
  stalled-but-alive socket this time (the open watchdog bug did not recur).
- Final recordings: app 8.06 MB, watcher 7.91 MB, both ending in post-race heartbeats.
  Mirrored to `~/Desktop/f1-recordings/` on the laptop.
- Static archive still 401 after the flag, including this race's stream. Recheck Monday.
- **Offseason priority order:** 11 (tick cost), 1 (leader gap), 6 (selection reset),
  8 (archive 401 / FastF1 path), 7 + 2 + 3 (solver quality, together), 4 (recorder
  auto-start), 9 + 10 (retired/lapped gaps), 12, 5; features F1, F2.
- Not yet done offline: regenerate the strike matrix and the position-vs-gap comparison from
  the recordings (stopped on the Pi at 14:06 for load); check the predicted catches
  (RUS -> HAD, VER -> LEC, RUS -> ANT) against what happened.

## Offseason replay data

Goal: replay real feed data through the live pipeline in the offseason so the Live page
can be exercised without a race. The archive that used to provide past sessions in feed
format is 401 (bug 8), so these files are the source.

| File (on the Pi) | Contents | Replay fidelity |
|---|---|---|
| `watch/2026-abu-dhabi/app_recording.txt` | Abu Dhabi race, raw SignalR, from ~lap 8 | Full: same format the recorder writes |
| `watch/2026-abu-dhabi/watcher_recording.txt` | Same race, independent connection from 13:17 | Full; second copy |
| `watch/archive/2026_Qatar_Grand_Prix_Race.txt` | Qatar race, raw SignalR (rescued from `/tmp`), **laps 42-57 only**: the recorder started when the page was first opened (bug 4) | Full detail, partial race |
| `watch/archive/2026_Hungarian_Grand_Prix_Race.txt` | Hungary race, raw SignalR, partial (92 KB) | Partial |
| `watch/archive/fastf1cache-2026.tgz` | FastF1 parsed caches: GB, BEL (Q+R), HUN, ITA, BAH races, USA P2 | Processed tables only; would need re-synthesising into messages |
| `tests/fixtures/signalr_p2_sample.txt` | P2 sample (in repo) | Short |

Local mirror: `~/Desktop/f1-recordings/` (synced from the Pi every 5 min during the race).

**Topics captured:** everything the free feed sends (TimingData, TimingAppData, TimingStats, DriverList, LapCount, TrackStatus, SessionStatus, RaceControlMessages, WeatherData, TopThree, TeamRadio, ...). `CarData.z` (telemetry) and `Position.z` (track map) are subscribed but never arrive without an F1TV token.

Jolpica laps/pitstops can fill any race at per-lap granularity (no tyres, no intervals between
laps) as a low-fidelity fallback.

## Bugs

| # | Severity | Area | Summary |
|---|---|---|---|
| 11 | **Critical** | Live page performance | Live fragment render time grows linearly with session time (10s -> 90s by lap 45); app pinned at 100% of a core. Qatar slowdown is back despite the tail-reader fix |
| 1 | High | Live gap parsing | Leader's `GapToLeader` = `"LAP N"` parsed as NaN, so no Time-to-Strike for any pair involving P1 |
| 2 | Medium | Time-to-Strike solver | Degradation slopes fitted on ~3 laps extrapolate into impossible catches |
| 3 | Medium | Time-to-Strike confidence | Confidence ignores sample size ("high" on 3 laps) |
| 4 | Medium | Recorder lifecycle | Recorder only starts on first page view, so laps before the first visitor are never recorded |
| 6 | High | Time-to-Strike UI | Chaser/target selection resets to P2 -> P1 whenever either picked driver changes position |
| 7 | Medium | Time-to-Strike solver | Pace/deg window spans pit stops; in-laps unflagged; pending stops not modelled |
| 8 | High (unconfirmed scope) | Static archive / FastF1 | `livetiming.formula1.com/static/*` returns 401 (CloudFront function) for 2025 and 2026, so FastF1 and the static-archive fallback cannot load |
| 9 | Medium | Live gap parsing | Retired car's `GapToLeader` is cleared to `""`, which parses as 0.0 (the leader value), so a retired car looks tied with the leader |
| 10 | Low | Time-to-Strike | Lapped cars get no prediction at all, though `IntervalToPositionAhead` is still numeric for them |
| 12 | Low | Time-to-Strike | Keeps predicting after the chequered flag ("overtake imminent" at 14:37, race finished 14:31); no check on `SessionStatus: Finished` |
| 13 | High | Recorder lifecycle | A recorder revived after the flag (still inside the 3h `_is_live_now` race window) truncates the full-race recording; both the app's and the watcher's files were overwritten |
| 5 | Low | Logs | Journal flooded with `use_container_width` deprecation (removal date already passed) and NumPy generic-timedelta warning at `pages/14_Live_Race.py` `cutoff = latest_ts - pd.Timedelta(minutes=5)` |

### Phase 3 status (2026-12-06, branch `live-app/phase3-solver`)

Measured with `tools/backtest_strike.py` on this race plus the Qatar recording: every
adjacent pair at every leader lap is predicted, then checked against the next 10 laps. Pairs
where either car pits or retires, or the track goes non-green, are excluded. Catch means the
gap falls within 1.0s or the cars swap places. 355 samples.

| Step | Precision (predicted catches that happened) | Mean lap error | Confidence came true (high / med / low) |
|---|---|---|---|
| Before | 0.52 | 2.02 | 78% / 40% / 33% |
| Bugs 1, 9, 10, 12 (gaps, flag) | 0.46 | 2.08 | 74% / 34% / 31% |
| + bug 7 (pace from current stint only) | 0.56 | 1.58 | 64% / 49% / 33% |
| + bug 2 (slope needs 5 clean laps) | 0.56 | 1.45 | 63% / 52% / 25% |
| + bug 3 (confidence capped by sample size) | 0.56 | 1.45 | **70% / 59% / 46%** |

The gap fixes alone lower precision because they add predictions the solver previously
couldn't make (every P1 pair, lapped cars). Those predictions then improve with the pace fixes.
`tests/test_strike_backtest.py` gates precision >= 0.5, error <= 1.7 and confidence ordering
on this recording, and skips in CI where the recording is absent. Tried and rejected: a
3-lap pace minimum (blanked most fresh-tyre battles for no precision gain), clamping the
slope to -0.10..+0.25 s/lap (raised error), and never using a slope (recall fell to 0.37).

| Bug | Status |
|---|---|
| 1 | Fixed in the parser (`"LAP N"` -> 0.0), so the Streamlit page gets it too. P1 pairs have a gap on 47 of 49 laps; the other two are lead changes caught mid-update |
| 9 | Fixed in both `intervals_from_entries` and `FeedState`: `Retired`/`Stopped` cars get NaN gaps |
| 10 | Fixed for the live app: battles pass the feed's interval to `compute_strike(gap_seconds=...)`. The Streamlit Strike page still differences gaps to the leader |
| 12 | Fixed: `compute_strike` returns "Race distance complete" once the lap count reaches the race distance |
| 2 | Fixed: slope only from 5+ clean laps, otherwise flat mean pace |
| 3 | Fixed: confidence capped at low under 3 clean laps and medium under 5 |
| 7 | Partly fixed: pace and slope come from the current stint only, so in-laps and old tyres drop out. Still open: pending stops are not modelled (a car that must still pit is predicted as if it won't) |

Still open from this list: 5, 6 (gone by design in the live app, still present on the
Streamlit page) and 8.

### Phase 4 status (2026-12-06, branch `live-app/phase4-pi`)

| Item | Status |
|---|---|
| Bug 4 | Fixed in the live app: `LiveSource` connects from the FastF1 schedule (10 min before each session), no page view needed |
| Bug 13 | Fixed in the live app: one append-only recording per session in `/var/lib/f1-live/recordings/`; reconnects and restarts add to it, and a restart rebuilds state from it |
| Half-dead socket | Watchdog reconnects after 45s of silence. Heartbeats arrive every 15s (max gap 17.3s, and no gap between any records over 15.1s, across this race) |
| New finding | signalrcore 1.0's `stop()` closes the socket, then joins its receive thread. `close()` doesn't wake a blocked `recv()` on Linux, so a stopped client hangs until the server next sends. Likely part of the half-dead outage: the Streamlit recorder's idle-timeout path calls the same `stop()`. The live client shuts the socket down first, so a kill returns in <0.01s. Streamlit recorder unchanged |
| Bug 11, other half | `_parse_ts` used `pd.to_datetime`, which guesses the format with dateutil per call: 95% of fold time, ~1.8 ms/record on the Pi. `pd.Timestamp` gives identical results on all 76,111 recorded stamps at 2.4 us. The Streamlit page shares this function, so it gets faster too (not yet measured live) |

Pi 4 figures (this race replayed through `tools/bench_replay.py`, capped at one core, Nice 10):

| | Phase 2 code | After fixes |
|---|---|---|
| Fold records, median per 0.5s tick | 24.5 ms | 0.9 ms |
| View build, median | 20.3 ms | 15.0 ms |
| View build, p95 | 137 ms | 92 ms |
| Whole server at 1x with a viewer (systemd CPU accounting, 60s) | n/a | 8% of one core, 244 MB |

The view-build gains come from `compute_strike` cleaning each driver's laps once, not 3 to 4
times; classification built from the merged lines with no deep copy; and the driver table
cached until DriverList changes.

### After Phase 4: closing the gaps before the old Live page retires (2026-12-06, branch `live-app/gaps`)

| Item | Status |
|---|---|
| Tyre strategy chart | Done (`867128b`) |
| Time to Strike for any two drivers | Done (`29bf049`); also fixed notes that said the gap would widen when it shrinks |
| Past-session replays | Done (`0b6e57a`). The archive dir is the library; one replay per viewer, shared parse, max 4, closed after 60s unwatched, refused while live. Abu Dhabi and Qatar copied into `/var/lib/f1-live/recordings/` on the Pi |
| Served under `/live/` + embedded in Box-Box | Done (`0c49199`), gated on `BOXBOX_LIVE_URL`, so it deploys as a no-op. Tested locally: no outer scroll at 1440 and 390 wide, replay and strike work inside the frame |
| Tunnel path rule (`deploy/pi-setup.md` section 8) | Done 19:23 UTC, nobody on the game. `/live/` public; Live Session embeds it (`BOXBOX_LIVE_URL` drop-in). Verified through Cloudflare: SSE unbuffered, replay + strike in the frame, no outer scroll at 1440/390 |
| Replay speed (`e930f5d`) | Checkpoints every 10 laps + JSON recording cache. Capped service on the Pi: lap jumps 0.16-2.3s (were 4-7s), reopen after restart 3.8s (was ~24s) |
| Retire `pages/14_Live_Race.py` | Next |

### 11. Live tick cost still grows with session length (Qatar regression, second layer)

- **Measured** from the journal: time between successive renders of `pages/14_Live_Race.py`
  (one NumPy timedelta warning per render, at the `cutoff = latest_ts - ...` line):

| UTC bucket | Renders | Median gap | Max gap |
|---|---|---|---|
| 13:10 | 18 | 10s | 12s |
| 13:20 | 25 | 29s | 33s |
| 13:30 | 19 | 33s | 36s |
| 13:40 | 13 | 46s | 51s |
| 13:50 | 10 | 63s | 68s |
| 14:00 | 8 | 73s | 89s |
| 14:10 | 1 | 90s | 90s |

- `streamlit` process at **101% of one core** over a 20s sample at 14:11 (Pi 4; the unit is
  capped at `CPUQuota=200%`). Two connections on :8501.
- The race watcher (separate process, same `data.live` code, 50% CPU cap) shows the same
  shape: its 60s loop stretched to 2:39 -> 3:44 per iteration between 13:46 and 14:08.
- **This is the user's "constantly dark refreshing screen"**: once a render outruns the 10s
  `st.fragment` interval the page sits permanently in Streamlit's stale/dimmed state.
- **Likely cause (unverified):** `ca501f1` made *reading* the recording incremental, but the
  shaping layer in `data/f1_live_client.py` (deep-merging every TimingData delta into
  per-driver state, then building DataFrames) still walks all entries on every call, and
  each tick calls ~11 fetchers. ~13k TimingData records by lap 30. The 11-29 x86 benchmark
  (0.32s at 90 min) does not transfer to the Pi.
- **Fixed in the live app (Phase 2):** `data/feed_state.py` folds each record once.
  `tools/bench_replay.py` on this race (x86): median build 3.0 ms in every 10-lap bucket from
  lap 10 to 58, p95 15.8 ms; spikes to ~190 ms on pit-stop ticks when many battle pairs
  reshuffle. Pi figures: see Phase 4 status above. The Streamlit page itself still has the bug.
- **Fix direction:** profile offline against `app_recording.txt` on the Pi's CPU; make shaping
  incremental (keep merged state and fold in only new entries) or compute once per tick
  and share across fetchers; add a tick-time budget test at full race length.

### 1. Leader gap is `"LAP N"`, parsed as lapped (NaN)

- **Seen:** 13:19 UTC, lap 11. All 41 pairs that include the leader (ANT, #12) return
  "No live gap data yet". The page's default pair is P2 chasing P1, so the default
  Time-to-Strike view is empty for the whole race.
- **Evidence:** the recording has `'12': {'GapToLeader': 'LAP 10'}`, `'LAP 11'`, `'LAP 12'`.
  `data/f1_live_client.py::_parse_gap` treats any string containing `LAP` as lapped.
- **Test encodes the bug:** `tests/test_live_client.py` asserts `"LAP 1"` -> NaN.
- **This is the root cause** of the long-standing "P2-P1 pair often has no computable gap"
  note in `CLAUDE.md`. It is not a feed gap.
- **Fix direction:** `"LAP N"` (no `+`, no trailing `L`/`LAPS`) -> 0.0. Lapped forms
  (`1L`, `1 L`, `+1 LAP`, `+2 LAPS`) stay NaN. Check the interval column too.

### 2. Short-window degradation slopes produce impossible catches

- **Seen:** lap 11, with 3 laps of lap-time history per driver (laps 8-10).

| Pair | Gap | Current pace | Prediction | Confidence |
|---|---|---|---|---|
| STR -> LEC | 20.9s | 1.32 s/lap slower | catches in 13 laps | medium |
| LAW -> PIA | 21.4s | 1.27 s/lap slower | catches in 29 laps | high |
| HUL -> GAS | 7.4s | 0.34 s/lap slower | catches in 48 laps | medium |

- **Cause:** STR's fitted deg slope is -0.28 s/lap (tyres "getting faster", really fuel burn
  and noise) against LEC's +0.16. Projected 30+ laps that divergence becomes a catch.
- **Fix direction:** minimum lap count before using a slope; clamp slopes to a plausible
  range; correct for fuel burn; exclude in/out laps and laps under SC/VSC.
- Adjacent pairs looked sane (RUS -> HAD 0.41s, 3 laps; BOR -> BEA 0.68s, 3 laps).
- **Recheck later in the race** once more laps exist (see Timeline).

### 3. Confidence does not reflect sample size

- LAW -> PIA rated "high" from 3 laps of data. Confidence should be capped by the number
  of clean laps in the window.

### 4. Recorder starts only on the first page view

- `ensure_recording` is called from page fetchers, so nothing records until someone opens
  the Live page. Today the first view was 13:16:27, about lap 8. The snapshot restores
  current state, but lap-time history before that is lost, which feeds bug 2.
- **Fix direction:** start the recorder from a timer or the app process at session start,
  not on demand.

### 5. Log noise

- Every rerun logs several `use_container_width` deprecation blocks (Streamlit's removal date,
  2025-12-31, has passed, so this will break on a future Streamlit bump) plus the NumPy
  generic-timedelta `DeprecationWarning`. Real errors are hard to spot in the journal.

### 6. Time-to-Strike selection resets on position change

- **Seen:** ~13:25 UTC, reported live by the user ("randomly reset").
- **Cause:** option labels embed the live position (`f"P{position}: {acronym}"`) and Streamlit
  keeps the selection by label. An overtake or pit stop renames the option, the stored
  value no longer exists, and the selectbox falls back to the default index (P2 chasing P1).
  Lands on the bug-1 pair, so it looks like the widget wiped itself.
- **Second trigger:** widget keys are `strike_chaser_{default_chaser_idx}` /
  `strike_target_{default_target_idx}`, so a standings-row click changes the key and
  creates a fresh widget, dropping the user's pick.
- **Fix direction:** options keyed by driver number (stable), position shown via
  `format_func`; fixed widget keys; apply the row-click default by writing to
  `st.session_state` once, not by changing the key.

### 7. Pit stops corrupt the pace/degradation fit

- `queries/strike.py::_clean_laps` takes the last `PACE_WINDOW` (5) laps, dropping only
  `is_pit_out_lap` rows and laps slower than `OUTLIER_FACTOR` (1.05) x median. It is not
  restricted to the current stint.
- **Mixed-stint fit:** for ~5 laps after a stop the window holds old- and new-tyre laps;
  fresh rubber is faster, so the fitted slope goes negative. Seen: LAW, tyre age 0,
  slope -0.06 s/lap at lap 11. Feeds the impossible catches in bug 2.
- **In-laps:** the live client only sets `is_pit_out_lap` (from `PitOut`); there is no
  in-lap flag, so an in-lap under +5% (~4.5s here) passes the outlier filter.
- **Pending stops:** a chaser that has stopped vs a target that hasn't gets no pit-loss
  adjustment, so the verdict compares strategies, not a chase.
- **Fix direction:** restrict the window to the current stint (stint boundaries already
  exist in `_stint_boundaries`); flag in-laps (lap before `PitOut`, or `InPit`); fall back
  to the pre-stop pace for the first laps of a new stint with low confidence; optionally
  mark "strategy offset" when stop counts differ.

### 8. F1 static archive returns 401

- **Seen:** 13:40 UTC, during the race, from both this laptop and the Pi:
  `static/2026/Index.json`, `static/2025/Index.json` and the Qatar 2026 `TimingData.jsonStream`
  all return 401. `x-cache: FunctionGeneratedResponse from cloudfront`, so it is a deliberate
  edge rule, not an outage.
- **Impact:** timing sources 2 (static archive) and 3 (FastF1 `session.load()`) both read
  this archive. FastF1 3.8.3: "Failed to load timing data", `session.laps` unavailable.
  After this race ends, the Live page has nothing to fall back to once the SignalR
  recording goes stale.
- **Unknown:** whether it is permanent (like the SignalR feed moving behind F1TV auth) or
  only while a session is live. **Recheck after the race and again on Monday.** No 401s in
  the app journal since 2026-11-01, but the app may simply not have hit the archive.
- **Workaround for historical laps:** Jolpica `/{season}/{round}/laps/` and `/pitstops/` work
  (Qatar 2026: 1139 timing rows, 41 stops). Lap time + position per driver per lap; no tyre
  compound, sectors or track status.
- **Still 401 at 18:09 UTC, 5h after the race** (app journal, `TimingData.jsonStream` for the
  race). The same minute the journal shows `RateLimitExceededError: any API: 500 calls/h`
  from FastF1: with the archive refusing, the Streamlit Live page falls back to a FastF1
  load on its reruns and runs through the hourly budget. Box-Box Live doesn't use the archive
  or FastF1 for timing (only `get_event_schedule`, every 6h), so this stays on the Streamlit
  side.

### 9. Retired car's empty gap parses as the leader's 0.0

- **Seen:** BOT (#77) pitted 13:39:47 (`InPit`, `Status 80`), then at 13:41:50 the feed sent
  `GapToLeader: ''` followed 0.2s later by `Retired: True, Stopped: True, Status: 92`.
- `_parse_gap("")` -> 0.0 by design (the leader convention), so BOT's latest gap is 0.0,
  identical to a leader. Any gap arithmetic against BOT is nonsense, and anything sorting by
  gap puts a retired car at the front.
- Combined with bug 1, the leader is the one car *without* 0.0 and a retired car is the one
  *with* it: the convention is inverted in practice.
- **Fix direction:** honour `Retired`/`Stopped` from TimingData (drop or NaN those rows);
  with bug 1 fixed, decide what `""` means from context (leader vs cleared) rather than
  a blanket 0.0.

### 10. Lapped cars excluded from Time-to-Strike entirely

- PER (#11): `GapToLeader: '1 L'` (NaN, correct) but `IntervalToPositionAhead: '+29.026'`.
  The interval to the car ahead is still a real number, yet every pair involving PER returns
  "No live gap data yet". Lapped cars fighting each other near the back get nothing.
- **Fix direction:** for adjacent pairs use `IntervalToPositionAhead` directly; for
  non-adjacent pairs, chain intervals down the order when gap-to-leader is NaN.

### 13. Post-race recorder revival overwrites the race recording

- **Seen:** by 15:38 UTC the app's `/tmp/f1_live/2026_Abu_Dhabi_Grand_Prix_Race.txt` was
  103 KB (was 8.06 MB at 14:43), and the watcher's own file likewise (103 KB at 15:35).
  The watcher's row counts dropped to 21 intervals, the signature of a fresh recording.
- **Cause:** `_is_live_now` treats a Race as live for 3h from its start (until ~16:00 here),
  so a page view after the flag calls `ensure_recording`. If the recorder thread has exited
  (idle timeout after the feed goes quiet), a new `_Recorder` opens the file with
  `filemode "w"` and truncates the race. The July "append starved the Pi" revert
  (`1ef8eff`) is why it truncates.
- **Saved by:** the 14:43 archive copies (`watch/2026-abu-dhabi/`, `~/Desktop/f1-recordings/`).
- **Fix direction:** gate recording on `SessionStatus` (stop after `Finished`/`Finalised`,
  never start once finished); write each recorder run to a new file (timestamped) instead
  of truncating; move recording ownership to the Phase 4 `LiveSource`, which knows the
  session lifecycle.

## Feature requests (from the user, during the race)

| # | Request | Notes |
|---|---|---|
| F1 | Header shows **"Lap X / Y"** instead of "Current Lap" | Header metric in `pages/14_Live_Race.py` uses `laps["lap_number"].max()`, which is the last *completed* lap (one behind the leader's current lap) and has no total. `get_lap_count(session_key)` already returns `(current, total)` from the feed's `LapCount` topic and is fetched for Time-to-Strike in the same render; use it, fall back to the laps max when `LapCount` is absent (FastF1 path). Non-race sessions have no total: show the lap alone |
| F2 | Live page updates smoothly (cards move, no dimmed refresh) | See the discussion around bug 11: hide Streamlit's stale fade (quick), custom component, or a separate push-based live page (recommended) |

## Timeline

| UTC | Lap | Note |
|---|---|---|
| 13:16:27 | ~8 | App recorder starts (first Live page view), connected 13:16:28 |
| 13:17:49 | ~9 | Watcher started |
| 13:19 | 11 | Bugs 1-3 found from a full chaser/target matrix against a copy of the app recording |
| ~13:25 | ~14 | User sees Time-to-Strike selection reset (bug 6) |
| ~13:28 | ~16 | Pit-stop handling in the solver reviewed after the reset report (bug 7) |
| 13:28 | ~18 | Pit window open (stints 23 -> 30). LEC -> HAM: 5.3s gap, "catches in ~3 laps" (~1.8 s/lap closing), suspect fresh-vs-old tyre fit (bug 7); recheck in matrix log |
| 13:32 | 19 | Matrix: no-gap pairs 82 -> 120. Explained: PIA now leads (`LAP 21`, bug 1 moves with the leader) and PER has no comparable gap (lapped/NaN, expected). The 13:32 position topic still showed RUS P1 mid-stop; by 13:34 it matched the timing order (known position-lags-intervals quirk, transient) |
| 13:40 | ~23 | F1 static archive returns 401 for all years (bug 8); Jolpica laps work |
| 13:43 | ~24 | Matrix: one pair where position order and gap disagree (REVERSED but positive gap, scored high confidence); one ahead-pair with gap but no pace. Likely position-topic lag around a stop; data in `strike_matrix.log` for offseason |
| 13:41:50 | ~25 | BOT retires; gap cleared to `''` -> 0.0 (bug 9) |
| 13:55 | ~32 | Matrix: no-gap pairs 120 -> 156; PER lapped (`1 L`) with numeric interval (bug 10), BOT retired (bug 9) |
| 14:06 | ~40 | Matrix: 8 pairs where position order and gap order disagree, during the second pit wave. A position-vs-gap check timed out (full-file parse in a fresh process, ~6 MB, ran past 90s at 100% of one core). On-Pi matrix snapshots stopped to keep load off the shared Pi; regenerate offline from the recordings |
| 14:11 | ~45 | Live page render interval measured at 90s (bug 11); app at 101% of a core; watcher loop also slowing |
| 14:29:39 | 58 | Final lap (`LapCount` 58) |
| 14:31:08 | - | `SessionStatus: Finished`. Post-race: NOR Turn 6 incident (leaving the track, gaining an advantage) to be investigated after the race; Wednesday refresh catches any change |
| 14:37 | - | Watcher still reporting live strike predictions after the flag (bug 12). Static archive still 401 for Index and the Abu Dhabi race stream |
| 15:35-15:38 | - | Watcher's and app's recordings both overwritten by post-race recorder revival (bug 13); archives from 14:43 intact. Watcher stopped manually at ~15:40 |
