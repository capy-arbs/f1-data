# Box-Box (F1 Analytics Dashboard)

## What This Is
An F1 dashboard combining a complete historical archive (1950–today) with live race-weekend timing data from the official F1 feed. Marquee feature is **Time-to-Strike** — a live predictor that estimates how many laps until a chasing driver catches the car ahead, based on real-time gaps and recent pace differential.

Live at https://boxbox.playastrova.com — self-hosted on a Raspberry Pi behind a Cloudflare Tunnel (see Hosting & Deploy). Personal project, public repo. The live SignalR feed needs outbound WebSocket egress, which platform hosts block — self-hosting is load-bearing, not a preference (post-mortem in `project_notes.md`).

## Architecture

Layered: pages stay thin; `queries/` owns SQL, `charts/` owns figures, `data/` owns fetching
and caching, `views/` holds shared page renderers used by more than one page (e.g. Driver
Profiles and Historical Driver Profiles both call into `views/driver_profile.py` with different
driver lists + titles). **Inline SQL or chart-building inside a page is a smell — push it down a
layer.** Directory listing and the data-source rundown are in `README.md`; the deployment picture
is in `project_notes.md`; Box-Box Live conventions and the Time-to-Strike formula are in `docs/REFERENCE.md`.

**Live timing is its own app, Box-Box Live**, not Streamlit: a Starlette server (`live/`) pushing
a view model over Server-Sent Events to a Svelte frontend (`live_web/`), run as `f1-live.service`
and embedded in the site's Live Session page (`pages/20_Live.py`). The Streamlit app has no live
code. One source, the SignalR websocket (`data/f1_signalr.py`): `live/sources.py::LiveSource`
connects on the FastF1 schedule (`live/schedule.py`) and appends each session to its own
recording, and those recordings are also the past-session replays (`live/replays.py`).
`data/feed_state.py` folds records incrementally with `data/f1_live_client.py`'s parsers;
`live/view_model.py` shapes the result. Historical data comes from the committed SQLite DB;
standings and results come from Jolpica.

## Key Patterns & Conventions

### Sprint points are in a separate table
`results.points` is **main-race only**. Sprint points live in `sprint_results.points`. Anywhere we sum points for a championship total — career stats, season stats, momentum totals, head-to-head, teammate-points — we have to UNION with `sprint_results` or the totals don't match the official standings. This has bitten us repeatedly (incident history in `project_notes.md`). Helpers in `queries/drivers.py`:
- `_sprint_points_total(driver_id)` — career-long sprint points
- `_sprint_points_by_season(driver_id)` — per-year dict

Wins/podiums/poles stay main-race-only by F1 convention (sprint wins are tracked separately).

### Old-era results: shared drives and dropped scores
The DB holds every season 1950–today (backfilled 2026-12 with `tools/backfill.py`). Two rules from
the early decades break naive queries:
- **Shared drives.** Until the mid-60s a driver could drive two cars in one race, and two drivers
  could share a car (both credited with the finish, points split). `results` is one row per
  **car**, keyed `(race_id, driver_id, number)`. Anything that means "a driver's race" (starts,
  win rate, head-to-head joins) reads the **`race_entries` view**: one row per (race,
  driver), best finish, points of every car summed, grid 0 as NULL. Read `results` directly only
  for car-level detail (a race's classification, fastest laps). A shared win has two P1 rows.
- **Dropped scores.** Until 1990 only a driver's best N results counted toward the title, so
  summing `results.points` overshoots the official total (1988: Prost scored 105, counted 87).
  Season totals shown beside a championship position come from `driver_standings`
  (`queries/drivers.py::official_season_points`); career sums are labelled "Points scored" with
  `labels.POINTS_SCORED_NOTE`.

Most pre-2000 drivers have no three-letter `code`: label through `labels.driver_codes`, never by
grouping on `code` (pandas drops NULL keys).

### Circuit Explorer stats come from a complete winners archive
`races` includes current-season races that haven't run yet, and the full-season tables were only a partial slice until the 2026-12 backfill, so circuit stats read `circuit_race_winners`: winner-only rows for **every** championship race 1950–today (one Jolpica page per season via `fetch_race_winners`, backfilled by `data/loader.py::load_all_race_winners`, and kept fresh for the current year by `load_season`). Denormalized names, no FK rows forced for unloaded seasons; completed races only, so counts never include future rounds. The Current/Past scope split on the page uses `on_current_calendar` (circuit is on this season's calendar in `races`), NOT `last_race == latest season` — mid-season, a circuit whose race hasn't run yet has `last_race` = last year.

Pre-championship history (Spa's first GP was 1925, not 1950) isn't in Ergast/Jolpica at all. `data/circuit_facts.py::FIRST_GRAND_PRIX` is a Wikipedia-curated static dict (circuit_id → (year, note)) shown as the "First Grand Prix" metric when it predates the first F1 race. Static history — never needs refreshing; only add entries for new circuits with pre-F1 GP pasts.

### Pit-stop durations come in two formats
- Normal: `"22.630"` (seconds as string)
- Long incidents: `"M:SS.mmm"` like `"18:01.553"` (red flag, repair, etc.)

`data/loader.py::_parse_pit_duration` handles both. The pit-stop chart filters anything > 120s out and lists them in an annotation above the chart so they don't dwarf normal stops.

### Lapped cars become NaN gaps
Gap data can be NaN for lapped/retired drivers. The FastF1 path derives gaps from cumulative timestamps (lapped drivers have no comparable time). The live client parses F1's gap strings directly — formats include `"+1.234"` (seconds), `""` (leader → 0.0), `"LAP 1"` / `"1L"` / `"1 L"` (all → NaN). Time-to-Strike's `_gap_between` handles NaN with `pd.isna` checks — returns None rather than crashing.

### Jolpica caps `limit` at 100 silently
Requesting `limit=1000` returns only 100 rows; the API echoes `"limit": 100` in the response without erroring. `data/fetcher.py::_get` clamps the requested limit to 100 and advances `offset` by the **served** limit (read back from the response), not the requested one — otherwise the `offset >= total` exit condition trips after a single page. Paired with a 429 retry loop with exponential backoff (Jolpica rate-limits hard during long backfills) — `Retry-After` is honoured if present. The limit is hourly as well as per second: a multi-season load must pace itself (`fetcher.MIN_INTERVAL`; `tools/backfill.py` uses 8 s), not lean on the retry loop.

### Loading data
The public site has no load page. The Mon/Wed GitHub Action refreshes the current season;
`tools/backfill.py` loads past seasons off the Pi (resumable via `fetch_log`), then the DB is
committed. Loaders upsert, so a refetch picks up stewards' changes.

### `pd.merge_asof` chokes on NaN keys
Drop NaN dates before any time-series merge. Used in `gap_evolution_chart`.

### Custom sidebar nav
Streamlit's `st.navigation` doesn't natively collapse section groups. `app.py` uses `position="hidden"` to keep it as a router only, then renders the sidebar manually with `st.expander` per group. CSS in `app.py` hides Streamlit's auto-generated nav (`[data-testid="stSidebarNav"] { display: none }`).

### Plotly modebar is monkey-patched
`app.py` patches `st.plotly_chart` so every chart gets `displayModeBar=True` and `displaylogo=False` without touching the individual call sites.

### `driver_standings.points` is already cumulative
The Jolpica `/standings` endpoint returns season-to-date championship totals, not per-round points. So `driver_standings.points[round=4]` IS the total championship points after R4, not the points scored AT R4. **Don't `cumsum` on top of it** in charts that show progression — just plot it directly.

### Team-aware Head-to-Head colours
`queries/drivers.py::get_latest_constructor(driver_id)` returns the constructor a driver most recently raced for. The H2H pages look up `TEAM_COLORS[<that id>]` and pass it through `season_comparison_bar`, `cumulative_wins_chart`, `h2h_qualifying_chart` as optional `d1_color` / `d2_color` kwargs. Falls back to the default red/blue palette if the team isn't in `TEAM_COLORS`.

### Stint data quirks
F1's `TimingAppData` has two gotchas for tire/stint parsing (handled in `data/f1_live_client.py`):

1. **Initial stint data arrives as a list, not a dict.** The very first `Stints` update per driver is `[{...}]` (list with one element), while all subsequent updates are `{"0": {...}}` (dict keyed by stint index). `_normalize_stints()` handles both.

2. **`LapNumber` in stint data is the fastest-lap number, not the stint start.** Stint boundaries are instead computed from `TotalLaps` (cumulative tire wear including pre-race laps from `StartLaps`). Stint length = `TotalLaps − StartLaps`. The first stint starts at lap 1; each subsequent stint starts at the prior stint's end + 1. `_stint_boundaries()` centralises this logic; `FeedState` and the `*_from_entries` reference functions both use it.

### The live feed (SignalR)
F1's static `.jsonStream` archive is only written after a session ends, and in late 2026 it
returned 401 even then (race log, bug 8), so nothing reads it. The live feed is the **SignalR Core
websocket** at `wss://livetiming.formula1.com/signalrcore`:
- **Auth.** F1 put the feed behind an F1TV-subscription token. FastF1's `no_auth=True` escape hatch is **broken in 3.8.3** (it passes `access_token_factory=None` where signalrcore requires a callable). `data/f1_signalr.py::FreeSignalRClient` passes `lambda: ""` instead; the core timing topics (TimingData, DriverList, TimingAppData, WeatherData, RaceControlMessages, ...) stream **without a valid token**. The legacy `/signalr` endpoint 401s, so this is the only free path.
- **The feed is global, not addressable.** It streams whichever session is on track *now*. `LiveSource` decides what it is recording from the schedule (10 min lead, per-session windows in `live/schedule.py`), not from the feed.
- **Half-dead sockets.** The socket can stay "connected" while delivering nothing (seen live: ~9 min outage). `LiveSource` reconnects after 45s of silence (heartbeats arrive every 15s), and shuts the socket down before signalrcore's `stop()`, whose close-then-join otherwise hangs on a blocked `recv()`.
- **Snapshot vs delta, and the Sectors list gotcha.** The Subscribe response is a full-state snapshot (payload a JSON *string*, no timestamp); later messages are deltas (payload a dict, absolute ISO timestamp). Like Stints, **`Sectors` (and qualifying's `BestLapTimes`/`Stats`) arrive as a list in the snapshot but an index-keyed dict in deltas**; `_normalize_timing_line()` converts the list form before merging, or a delta would wipe the other entries.
- **The snapshot's `date` is `NaT`** and it is the *oldest* state. pandas sorts `NaT` **last**, so any "latest row per driver" reduction over parsed frames must pass `na_position="first"` or it freezes the snapshot value for the whole session.
- **Recorded records are shared and read-only.** Every replay of a recording shares one parsed copy (`live/recording.py::Recording`, with lap checkpoints), so `_deep_merge` copies nested dicts rather than aliasing them.
- **Gap fields differ by session type.** Races send `GapToLeader`/`IntervalToPositionAhead`; practice and testing send `TimeDiffToFastest`/`TimeDiffToPositionAhead`; qualifying sends those per segment under `Stats` (lowercase-t `TimeDifftoPositionAhead`), with `SessionPart` and `KnockedOut`. Read gaps only through `f1_live_client.timing_gaps()`. Battles and Time to Strike exist only for race and sprint (`view_model.session_kind`). FastF1 names both 2026 test weeks "Pre-Season Testing" with sessions "Practice 1-3"; `live/schedule.py` renames them (`Pre-Season Testing 1`, `Day 1`) so each day gets its own recording.
- Data quirks to expect: the P2-P1 pair often has no computable gap, and the `position` topic lags `intervals` slightly, so adjacent-pair pickers can be one spot stale.
- Tests pin parsing against a real captured P2 sample (`tests/fixtures/signalr_p2_sample.txt`) and 2026 Belgian GP qualifying (`signalr_quali_sample.txt`, converted from F1's archive by `tools/jsonstream_to_recording.py`); no network or threads.

## Theme
Pitwall: broadcast-style dark, one design system for the site and Box-Box Live.
- **`live_web/src/tokens.css` is the single source.** `theme.py` reads its `:root` block into `TOKENS`, `app.py` inlines it as CSS variables, and its rules use `var(--...)`. Never hardcode a hex in a page or chart: use `config.TOKENS[...]`, `COLOR_POSITIVE`/`COLOR_NEGATIVE`/`COLOR_NEUTRAL`/`COLOR_ACCENT`, or `TEAM_COLORS`.
- **`.streamlit/config.toml` holds copies** (TOML can't read CSS variables); `tests/test_theme.py` fails CI when they drift, so change a colour in `tokens.css` first, then the TOML.
- **Brand red `--red` is a fill colour, not text** (3.95:1 on the background). Text uses `--red-text`. Streamlit draws some text in `primaryColor` (slider values); `app.py` overrides those.
- **Plotly:** `PLOTLY_TEMPLATE` is the `boxbox` template registered by `theme.py` (backgrounds, grid, hover labels, font). Don't set per-chart backgrounds or hoverlabel colours; layout-specific options (`font_size`, `align`) are fine.
- **Fonts are self-hosted** in `static/fonts/` (Titillium Web, JetBrains Mono, OFL): Streamlit loads them via `[theme] fontFaces` + `enableStaticServing`, and Vite bundles the same files into `live_web/dist`. No font CDN.
- Pirelli compound colours are tokens too (Box-Box Live).
- **Team colours (`config.TEAM_COLORS`) are F1's feed colours, de-clashed.** Audi, Cadillac and Racing Bulls are deliberately off-feed because the feed's versions were near-identical to Ferrari, Haas and Red Bull; `tests/test_season_charts.py` holds every current pair at CIELAB dE >= 20. Teammates share the colour and differ by line dash and marker (`charts/season_charts.py::_teammate_style`).

Page titles get a red rule via the `h1` CSS rule; subheaders are uppercase small caps; metric values are monospace and wrap rather than truncate.

## Hosting & Deploy
Self-hosted on the **astrova Raspberry Pi**, public at **https://boxbox.playastrova.com** via a second ingress rule on the game's Cloudflare tunnel. **The Pi is shared infrastructure — the tunnel, SSH access, and the resource caps that keep the game ahead of this app are documented in the global `~/.claude/CLAUDE.md`. Verify the SSH user against the tailnet ACL; do not copy an ssh command from a project file.** F1-specific operational facts:
- The app runs as user `f1dash` from `/opt/f1-dashboard` (venv `.venv`); git/venv ops via `runuser -u f1dash -- …`.
- **App service:** `systemd` unit `f1-dashboard.service` runs `streamlit run app.py` on `0.0.0.0:8501`. Box-Box Live is a second unit, `f1-live.service` (`python -m live.server --live`, `:8502`, public at `boxbox.playastrova.com/live/`), same checkout and venv. Its recordings dir doubles as the in-app past-sessions library. The site's Live Session entry embeds it (`pages/20_Live.py`, `/live/` unless `BOXBOX_LIVE_URL` overrides it). Public `/live/` is a path rule on the shared tunnel (`deploy/pi-setup.md` §8); the server answers under both `/` and `/live/`, so frontend URLs must stay relative. It serves the **committed** `live_web/dist` (CI fails if it is stale, so rebuild and commit it with any `live_web/src` change). Unit files + runbook committed in `deploy/` (`deploy/pi-setup.md`). Deploy problems: `journalctl -u f1-dashboard`, `systemctl restart f1-dashboard`.
- **Deploy on push:** `f1-dashboard-update.timer` pulls `main` every ~30 min and, only if HEAD moved, pip-installs + restarts the app (f1dash restarts it via a narrow sudoers rule). So `git push` still ≈ deploys, just on a ≤30-min lag instead of instant. Private admin view over the tailnet: `http://astrova-pi:8501`.
- **Single branch** workflow: push to `main`. **Public repo** on GitHub.
- **Database is committed** (`f1_data.db`) so a fresh clone ships with full historical data immediately. Size grows with each weekly refresh commit — check `ls -lh f1_data.db` for the current figure rather than trusting a number here.
- **Don't move to a platform host without checking WebSocket egress.** Streamlit Cloud is retired — it blocked the outbound SignalR socket at the network layer (post-mortem in `project_notes.md`). `.streamlit/config.toml` (theme) and the `streamlit` dep still matter; the Cloud platform doesn't.

### Auto-refresh action
`.github/workflows/refresh-data.yml` runs Mondays + Wednesdays at **06:13 UTC** (deliberately off the hour — top-of-the-hour cron times collide with GitHub's shared-runner pool and frequently fail with "could not acquire runner" or get delayed 30-90 minutes). Calls `load_season(conn, current_year)`, commits any DB changes as `f1-data-refresh-bot`, pushes to `main` — which the Pi's `f1-dashboard-update.timer` pulls within ~30 min. Manually triggerable from the Actions tab.

The Mon refresh catches Sunday race results once they've settled. The Wed refresh catches mid-week steward decisions, DSQs, post-race penalty changes that retroactively shift positions.

The Standings page shows a stale-data warning when a completed race is missing from the DB: `queries/standings.py::get_missing_completed_races()` finds races in the current season whose date has passed but that have no rows in `results`. Not a day-count check — a calendar gap between races (e.g. the summer break) doesn't trigger it.

## Page → File Map

`app.py`'s `GROUPS` dict is the single source of truth for routing - read it rather than a
table here. Two things it will not tell you: sidebar **labels are not filenames**, and the
numeric prefixes on page files **do not route**.

## Drivers split: current vs historical
- **Drivers** group in the nav: filtered to the most-recent season's grid via `queries/drivers.py::get_current_drivers()`.
- **Records & History** group: full archive via `get_all_drivers()`. Same rendering, different filter.

## Development & CI
- **Tests:** `pytest` (config in `pyproject.toml`, `testpaths = ["tests"]`). Suite covers the sprint-points invariant (incl. `historical.get_normalized_season_points`), the Time-to-Strike solver, the Jolpica fetcher pagination, the timing parsers (`_parse_gap`, `_normalize_stints`, `_stint_boundaries`, retired-driver classification), the SignalR record format and replay through the parsers against a real captured P2 sample (`tests/test_signalr.py`), `FeedState` parity, and Box-Box Live (`tests/test_live_*.py`, `tests/test_replays.py`, `tests/test_view_model.py`). `tests/test_strike_backtest.py` gates Time-to-Strike on outcomes against the saved Abu Dhabi recording (`F1_RECORDINGS_DIR`, default `~/Desktop/f1-recordings`) and skips without it, so run it locally before changing `queries/strike.py` thresholds; CI can't.
- **Lint:** `ruff check .` — rule selection and deliberate ignores live in `pyproject.toml`. `ruff check --fix .` auto-fixes most issues.
- **CI:** `.github/workflows/test.yml` runs ruff + pytest on every push/PR (Python 3.13, same as the Pi's venv). Deprecation warnings fail the suite, and `tests/test_pages_render.py` renders every page and fails on Streamlit's own notices, because the Pi upgrades to the newest releases within the caps. The Pi auto-deploys `main` within ~30 min of a push, so this gate is the only thing between a bad commit and prod — keep it green. Dev tooling is in `requirements-dev.txt` (not installed on the Pi).
- **Changelog:** written at the ship step, not per commit. Before pushing to `main` (which deploys), add one dated entry to `CHANGELOG.md` for the user-facing changes since the last entry, from `git log` and `project_notes.md`. Fix history goes in `project_notes.md`. Docs-only and bot data refreshes are not listed.
- **Dependency pinning:** `requirements.txt` floors stay, with upper bounds capped at the next major (no lockfile: whenever `main` moves, including the twice-weekly data refresh, the Pi runs an eager `pip install --upgrade`, so transitive deps move to their latest too; prebuilt aarch64 wheels only). Bump caps deliberately after testing a new major locally.

## Verification
- `streamlit run app.py` then click each section
- For Box-Box Live: `python -m live.server --live <dir with a recording>` and open a past session (or `--replay <file>`); `cd live_web && npm run dev` for the frontend
- For sprint-point parity: any driver's dashboard total for a season must equal their main-race points (`results.points`) **plus** sprint points (`sprint_results.points`) — the two live in separate tables. Cross-check a driver's dashboard total against the official F1 standings for whatever rounds are currently loaded; a mismatch means a sprint-UNION was missed somewhere. (The DB loads the current season progressively via the Mon/Wed refresh, so the exact round count moves through the year.)
- For pit-stop outlier handling: Australia 2026 should show Stroll's stops 1, 2, 4 stacked, with stops 3 + Alonso's stop 2 listed in the annotation above the chart

## Don't
- Don't add docstrings or comments that re-state what well-named code already says
- Don't add fallback paths for things that can't happen (frameworks have invariants — trust them)
- Don't drop the `legendgroup` / `legendgrouptitle_text` from multi-driver charts — they keep teammates grouped in the legend
- Don't switch to `hovermode="x unified"` on the Standings charts — 22 drivers don't fit; we use the driver+teammate model instead

## Future ideas

Tracked in `FUTURE.md`. This section used to restate it near-verbatim; it no longer does.
