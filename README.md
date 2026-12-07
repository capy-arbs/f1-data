# Box-Box — F1 Analytics Dashboard

**Live: [boxbox.playastrova.com](https://boxbox.playastrova.com)**

A Formula 1 dashboard combining a complete historical archive (1950–today) with a real-time timing feed during race weekends. The marquee feature is **Time-to-Strike**, a live predictor that estimates how many laps a chasing driver needs to close on the car ahead.

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Streamlit](https://img.shields.io/badge/streamlit-1.30%2B-FF4B4B)
![Data](https://img.shields.io/badge/data-Jolpica%20%2B%20FastF1-success)

---

## Time-to-Strike

The marquee feature. Pick a chaser and a target on track; the dashboard answers "how many laps until they catch up?"

The solver walks forward lap by lap, accumulating per-lap pace advantage until it covers the current gap. With both drivers' degradation slopes at zero this collapses to the simple flat formula; with real degradation it accounts for both cars' lap times trending up over the next stint.

```
Catches on smallest lap k such that
  Σ_{i=1..k} (target_pace_i − chaser_pace_i) ≥ gap_seconds
where pace_i for each driver = base_pace + deg_slope × i
```

- **gap_seconds** — chaser's `gap_to_leader` minus target's, derived from each driver's most recent lap-completion timestamp (via FastF1's per-lap timing data).
- **base_pace + deg_slope** — a linear fit on the driver's last 5 clean laps. Pit-out laps and any lap more than 5% slower than the driver's own median are dropped first to reject yellow-flag noise. With fewer than 3 clean laps the slope falls back to 0 and the formula above collapses to `ceil(gap / pace_delta)`.
- **confidence** label (high / medium / low) layered on top, derived from the pace-delta magnitude, lap-time consistency, tire-age delta, degradation-slope gap, and close proximity (sub-second gaps signal overtake range). Every verdict ships with a bulleted list of *why* — so you can tell when the model is confident vs. when it's about to be wrong.

If the chaser isn't actually faster — or the cumulative advantage never covers the gap within an 80-lap projection window — the widget says so plainly ("can't close on current pace") rather than producing a meaningless number.

A "closest battles" leaderboard runs the same calculation across every adjacent pair on the grid in one shot.

## Features

### Live (during race weekends)
- **Live Session** (Box-Box Live) — a timing tower that updates in place as the feed arrives: gaps, intervals, sectors, tyres, pit stops, retirements. Battle cards for each fight for position with Time-to-Strike, Time-to-Strike for any two drivers, a tyre strategy chart, and race control. Records every session on its own; between sessions, any recorded session can be replayed with pause, speed and jump-to-lap. Default landing page, also at `/live/` full screen.

### This Season
- **Standings** — Championship table with position progression and points-accumulation charts. Hover any driver line to see them and their teammate's value at that round.
- **Race Calendar** — Schedule with results filled in as races complete.
- **Race Breakdown** — Grid vs finish, gap-to-fastest lap, stacked pit stops, DNFs for any single race.
- **Sprint Analysis** — Sprint race results and sprint-vs-main-race performance (2021+).
- **Championship Momentum** — Rolling sum of points over the trailing N races; surfaces in-form drivers a leaderboard can't.

### Drivers
- **Driver Profiles** — Career summaries with season-by-season breakdowns. Filtered to the current grid.
- **Head-to-Head** — Compare two current drivers across careers, seasons, teammate stints.

### Circuits
- **Circuit Map** — F1.com-style track outlines (via the open-source bacinger/f1-circuits GeoJSON dataset), race history, and per-circuit records. Current/Past picker above the dropdown.

### Play
- **What-If Simulator** — Three thought experiments: give one driver another driver's whole season; replay a season under any historical points system; or override a single race's result and watch the standings cascade.

### Records & History
- **Historical Driver Profiles** — Full archive of every driver in the database.
- **Historical Head-to-Head** — Compare any two drivers across all eras.
- **Era Comparison** — Cross-era stats with normalized point systems and all-time records.
- **Pit Stop Records** — Fastest pit-stop leaderboard (2011+ data), filterable by season and team.
- **Lap Time Evolution** — Year-over-year fastest race lap at any circuit. Reveals regulation-era pace shifts.

### Settings

## Architecture

Layered, each with one job:

```
data/      raw fetch + persistence (Jolpica REST + FastF1 live + GeoJSON)
queries/   pure SQL/compute helpers — no Streamlit, no I/O beyond the DB
charts/    Plotly figure builders — no I/O at all, take DataFrames in, return Figures out
views/     shared page renderers used by more than one page
pages/     Streamlit views — orchestrate queries + charts, handle UI state
```

`views/` holds renderers shared across pages — `views/driver_profile.py` backs both Driver
Profiles and Historical Driver Profiles, and `views/head_to_head.py` backs both Head-to-Head
and Historical Head-to-Head, each called with a different driver list and title.

Two distinct data feeds live in `data/`:

- **`data/fetcher.py` + `data/loader.py`** — pulls historical data from the Jolpica API into local SQLite. The current season is refreshed by the GitHub Action; past seasons are loaded with `tools/backfill.py`.
- **`data/f1_signalr.py`** + **`data/f1_live_client.py`** + **`data/feed_state.py`** — the live-timing feed: the **SignalR websocket** client, the timing parsers, and the incremental state they fold into. They serve Box-Box Live (below), not Streamlit. (Evolution: OpenF1 → FastF1-only → static archive → SignalR in Streamlit → a separate push-based app, after the Streamlit page's refresh cost grew with race length.)

**Box-Box Live** is its own app: `live/` (Starlette server; records sessions on the FastF1 schedule, replays recordings, pushes a view model over Server-Sent Events) and `live_web/` (Svelte frontend, built `dist` committed). It runs as a second service and the Live Session page frames it.

The Time-to-Strike compute helpers live in `queries/strike.py` as a pure function returning a `StrikeResult` dataclass with verdict text, confidence label, and a `notes[]` list of factors; nothing in the math layer knows about the UI.

Track outlines come from the [bacinger/f1-circuits](https://github.com/bacinger/f1-circuits) GeoJSON repo (MIT licensed) — fetched on demand and cached.

## Data sources

- **[Jolpica API](https://api.jolpi.ca/ergast/f1)** — historical F1 data, 1950 to present. Ergast successor with the same response shape.
- **F1 live timing** (`livetiming.formula1.com`) — the SignalR websocket (the genuinely-live feed the broadcast uses). **[FastF1](https://github.com/theOehrly/Fast-F1)** (community-maintained, free) provides the event schedule and the `SignalRClient` we subclass for the feed.
- **[bacinger/f1-circuits](https://github.com/bacinger/f1-circuits)** — MIT-licensed GeoJSON track outlines.

All three projects are unaffiliated with Formula 1.

## Local setup

```bash
pip install -r requirements.txt
streamlit run app.py
```

The repository ships with a populated `f1_data.db` (every season since 1950) so the dashboard works immediately on a fresh checkout. To reload seasons, run `python -m tools.backfill --db f1_data.db --from <year> --to <year>`; it paces itself for Jolpica's rate limit and resumes if interrupted.

## Deployment

Self-hosted on a Raspberry Pi and served publicly over a Cloudflare Tunnel — moved off Streamlit Community Cloud because Cloud blocks the outbound WebSocket the live SignalR feed needs (the live feature only works with open egress). The app runs as a resource-capped `systemd` service; a timer pulls `main` every ~30 minutes and restarts on change. Full runbook and unit files in [`deploy/`](deploy/pi-setup.md).

A GitHub Action (`.github/workflows/refresh-data.yml`) runs Mondays and Wednesdays at 06:13 UTC (deliberately off the hour — see CLAUDE.md), refreshes the current season's data, and pushes any DB changes back to `main` — which the Pi's update timer then pulls. The Mon run catches Sunday race results once they settle; the Wed run catches mid-week steward decisions and post-race penalty changes that retroactively shift positions.

The Standings page surfaces a "data may be stale" warning when a completed race is missing from the DB (`queries/standings.py::get_missing_completed_races()`), not on a day-count threshold.

## Project structure

```
app.py              Entry point — page config, theme CSS, custom nav, plotly modebar patch
config.py           API URLs, team colors, point systems
requirements.txt    Python dependencies
f1_data.db          SQLite (committed) — historical F1 data

.streamlit/
  config.toml       Pitwall theme palette
.github/workflows/
  refresh-data.yml  Auto-refresh data Mon/Wed 06:13 UTC

db/
  connection.py     SQLite context manager (WAL mode, foreign keys on)
  schema.py         Schema (13 tables) and idempotent init

data/
  fetcher.py        Jolpica API calls with pagination
  loader.py         Fetch -> transform -> insert orchestration
  normalizer.py     Cross-era point system recalculation
  f1_live_client.py Live-timing parsers (gaps, laps, stints, classification)
  f1_signalr.py     Live SignalR websocket client and recording format
  feed_state.py     Incremental live state, one record at a time
  track_geojson.py  bacinger/f1-circuits track outline fetcher

queries/
  standings.py      Season standings & progression
  races.py          Race results, qualifying, pit stops
  drivers.py        Career stats, head-to-head, sprint-points helpers
  historical.py     Records, momentum, lap evolution
  circuits.py       Circuit data and race history
  strike.py         Time-to-Strike compute (pure, framework-free)
  sprint.py         Sprint Analysis queries — sprint-only leaderboard
  what_if.py        What-If Simulator queries — season results, standings recalculation

charts/
  season_charts.py     Position progression, points accumulation
  race_charts.py       Grid vs finish, gap-to-fastest, stacked pit stops
  comparison_charts.py H2H bars, cumulative wins, radar charts
  sprint_charts.py     Sprint points leaderboard, sprint-vs-race comparison
  what_if_charts.py    Standings comparison, position-change bars

views/
  driver_profile.py    Shared renderer for Driver Profiles + Historical Driver Profiles
  head_to_head.py      Shared renderer for Head-to-Head + Historical Head-to-Head

pages/              16 Streamlit pages

live/               Box-Box Live server: sources, schedule, recordings, replays, view model
live_web/           Box-Box Live frontend (Svelte); dist/ is the committed build
tools/              Strike backtest, Pi replay benchmark, fixture extraction
deploy/             systemd units and the Pi runbook
```

## License

Personal project, no warranty. F1, FORMULA 1, and related marks are trademarks of Formula One Licensing BV — this dashboard is unaffiliated with F1, the FIA, or any team.

## Box-Box Live (in development)

A push-based live race view is being built alongside the Streamlit app:
`data/feed_state.py` (incremental feed state), `live/` (view model, replay source, Starlette
server streaming views over SSE) and `live_web/` (Svelte frontend).

Replay a saved recording and watch it in the browser:

```bash
python -m live.server --replay RECORDING --speed 10 --start-lap 20   # :8502
cd live_web && npm install && npm run dev                            # http://localhost:5173
```

Live, as the Pi runs it (`deploy/f1-live.service`): `python -m live.server --live DIR` records
each scheduled session to `DIR/<session>.txt` on its own and serves the committed
`live_web/dist`. After changing `live_web/src`, run `npm run build` and commit `dist/`; CI
fails on a stale build.

The replay bar sets speed, pause and lap. `?fixture=NAME` shows the frozen design snapshots
instead of the stream.

| Command | Purpose |
|---|---|
| `npm run review` | Screenshot every fixture and run axe (WCAG A/AA) |
| `node scripts/live_check.mjs OUT [URL]` | Smoke-test the running stream: order changes, page errors |
| `node scripts/axe_live.mjs [URL]` | axe against the running live page |
| `python -m tools.bench_replay RECORDING` | Per-tick view cost over a full race (bug 11 gate) |
| `python -m tools.backtest_strike RECORDING ...` | Time-to-Strike predictions vs what happened |
| `python -m tools.extract_snapshots RECORDING --lap N --end --prefix NAME` | Freeze design fixtures |
