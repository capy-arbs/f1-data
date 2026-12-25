# Changelog

Notable changes to Box-Box, newest first. Every push to `main` deploys (the Pi pulls within
about 30 minutes), so entries are grouped by date rather than version number. Data-only
refreshes from the Monday/Wednesday bot are not listed.

Sections follow [Keep a Changelog](https://keepachangelog.com/en/1.1.0/): Added, Changed,
Fixed, Removed.

## 2026-12-25

### Changed
- Charts and tables use Streamlit's current sizing option instead of one due for removal, so
  a library update can't take the pages down. Nothing should look different.
- Both services run with tighter system permissions, and the web server library is held at a
  version that fixes an upload denial-of-service bug (CVE-2026-155725).

## 2026-12-14

### Fixed
- Box-Box Live: the two-recording replay limit now also holds when several people start
  replays at the same moment, and a past session nobody is replaying no longer stays loaded
  beside the two that are, so the server stays within its memory limit.

## 2026-12-13

### Changed
- Box-Box Live: past sessions can be replayed from at most two different recordings at once,
  so the server stays within its memory limit. Starting a third shows a message to pick one of
  those or try again in a minute; more viewers of a session already playing are not affected.

## 2026-12-07 (later)

### Fixed
- Chart hover labels are larger and full contrast; they were small, faint text.
- Race Breakdown: Grid vs Finish puts P1 at the top and shows every starter, with retirements
  in an NC column and pit-lane starts in a PIT column.
- Race Breakdown: cars still running at the flag but too far behind to be classified are
  listed as "Not classified" rather than as retirements.

### Changed
- Race Breakdown: pit stops are ordered by finishing position instead of alphabetically.
- The Circuit Map page is now Circuit Explorer.

### Removed
- The What-If Simulator page and its Play section in the sidebar.
- Circuit Explorer: the track outline and the location map fallback. Matching outlines to
  circuits was unreliable.

## 2026-12-07 (archive)

### Added
- The full archive: results, qualifying (from 1994) and standings for every season since 1950,
  not just 2022 onward. Historical driver profiles, Head-to-Head, Era Comparison, records,
  What-If and Championship Momentum now cover every era, checked season by season against
  the official standings.

### Changed
- Season points beside a championship position are the official totals. Until 1990 only a
  driver's best results counted, so career totals are now labelled "Points scored", with a note.
- In the 1950s and 60s drivers sometimes drove two cars in a race or shared one: a shared race
  counts once, and a shared win lists both drivers on the Race Calendar.
- The Load Data page is gone; the data refreshes itself.

### Fixed
- DNFs showed 0 for every driver, Race Breakdown never listed retirements, and withdrawn entries
  counted as race starts.
- 1950 to 1954 were missing about a third of their races.
- Stewards' changes after a race (penalties, disqualifications) now update stored results and
  standings; before, the first version stuck. This had left the 2026 final standings 2 points
  out for Norris and Russell.
- What-If left out drivers without a three-letter code and crashed when changing a result below
  P20; Championship Momentum merged drivers with the same surname; a driver who changed teams
  mid-season had that season counted twice in their cumulative wins.

## 2026-12-07

### Changed
- Team colours follow F1's 2026 timing feed (Alpine is blue, not pink), with Audi, Cadillac and
  Racing Bulls moved to a livery shade so no two teams look alike.

### Fixed
- Drivers without an official three-letter code (Rafael Camara) show one derived from their
  surname ("CAM") instead of their full name, and no longer drop out of the Sprint Analysis
  average chart.
- 2026 races from October on showed the previous race's results: the "Bahrain Grand Prix in
  Malaysia" (Sepang, Oct 4) was added to the calendar as round 16 after the season was loaded,
  and the stored calendar never updated. The data refresh now updates the calendar, so every
  race carries its own results and Abu Dhabi shows as completed.
- Standings charts: the legend no longer sits on top of the round numbers, teammates are told
  apart by solid vs dotted lines and different markers, team names read properly ("RB", not
  "Rb"), and the axes stop at the rounds and places actually used.

## 2026-12-06 (late)

### Fixed
- Streamlit 1.68 (was 1.59 on the server): its older sidebar markup failed an accessibility
  check on every page.

## 2026-12-06 (night)

### Changed
- The whole site now uses Box-Box Live's look: one set of colours, the Titillium Web and
  JetBrains Mono fonts (self-hosted), charts on the page background with matching tooltips,
  and the fastest lap in purple on Lap Time Evolution.

### Fixed
- Captions, slider values and coloured names met WCAG AA contrast on only 4 of 16 pages; all 16
  pass now.
- Head-to-head stat cards wrap long values ("121.0 vs 420.0") instead of cutting them off.

## 2026-12-06 (evening)

### Added
- Past sessions: 2026 Belgian GP qualifying, rebuilt from F1's archive, so the qualifying view
  can be watched before any 2027 qualifying is recorded live.
- Qualifying replays open at Q1's green light and can jump to Q1, Q2 or Q3.

## 2026-12-06 (later)

### Added
- Box-Box Live records pre-season testing days, each under its own name (2026's two test
  weeks would otherwise have shared one recording).
- Box-Box Live in practice, qualifying and testing: gaps to the fastest time (they were blank),
  a best-lap column, the qualifying segment in the header, and knocked-out cars marked "Out in
  Q1/Q2". Battles and Time to Strike now show only in races and sprints.

### Fixed
- Time to Strike no longer names a lap that is already under way in the second after each lap
  starts.

## 2026-12-06

Offseason worklist from the 2026 Abu Dhabi GP is in `docs/RACE_LOG_2026_ABU_DHABI.md`.

### Added
- Box-Box Live tyre strategy chart: every driver's stints by lap, coloured by compound, with
  used sets striped and the current lap marked. Your chosen drivers are underlined.
- Box-Box Live Time to Strike for any two drivers, not just neighbours: pace, tyre wear,
  tyres and the reasons behind the confidence rating. "Details" on a battle card opens it.
  The gap between non-adjacent cars adds up the intervals between them, so it still works
  when a lapped car sits in between.
- Box-Box Live replays of past sessions: every recorded session is listed (on the idle page
  and under "Watch a past session"), and each viewer gets their own replay with pause, speed
  and jump-to-lap, plus Time to Strike against it. `?replay=<recording>` links straight to
  one. Replays pause while a session is live.
- The Live Session page can show Box-Box Live inside the site (full height, with an "Open Live
  full screen" link) once it is served at `/live/`; until then the existing page stays.
- Box-Box Live design preview (`live_web/`, not deployed): broadcast-style timing tower and
  battle cards, rendered from real race snapshots frozen out of saved feed recordings
  (`tools/extract_snapshots.py`, `live/view_model.py`).
- Box-Box Live replay (not deployed): `live/server.py` streams the view over Server-Sent
  Events from a recording played at any speed, with pause and jump-to-lap. Rows slide on
  overtakes and flash green or red. Stream is gzipped per connection (about 0.75 KB/s per
  viewer at 1x, 53x smaller than raw).

- Box-Box Live records live sessions by itself (not deployed yet): `python -m live.server
  --live DIR` connects from the F1 schedule, keeps one append-only recording per session,
  reconnects a silent feed after 45s and survives restarts mid-session. Between sessions the
  page shows the next one. Measured on the Pi: 8% of one core at 1x with a viewer.
- Box-Box Live battle cards stay in position order (fight for P1, then P2, ...) and no
  longer re-sort as gaps change. "Choose drivers" limits them to the fights involving your
  drivers and highlights those drivers in the tower; the choice is remembered. Replaces the
  per-pair pin.

### Changed
- Box-Box Live replays open and jump between laps much faster: about half a second for a lap
  jump on the Pi instead of up to seven, and opening a session shows a loading message
  instead of nothing.
- The Live Session page now shows Box-Box Live, served at `/live/`.
- Box-Box Live's Time to Strike panel sits under the timing tower instead of below the battle
  cards, with the prediction and its inputs side by side on wide screens. "Details" on a
  battle brings the whole panel into view.
- The tyre strategy chart sits under Time to Strike, beside race control, with tighter rows,
  instead of across the bottom of the page.
- The "results missing for recent races" warning moved from the Live page to Standings.

### Fixed
- Box-Box Live's timing tower no longer cuts off its right-hand columns in mid-width windows
  (including inside the site); the team name drops out first and the colour bar stays.
- Time-to-Strike notes said a target whose tyres fade faster makes the gap widen; it
  shrinks. A chaser that is currently slower no longer gets a "+-0.40 s/lap" advantage note.
- Live view cost no longer grows with session length (bug 11): `data/feed_state.py` folds each
  feed record once. Median view build is 3 ms from lap 10 to the flag of a full race, where
  the Streamlit page's render grew from 10s to 90s. Parity with the existing shaping
  functions is pinned by tests.
- Time-to-Strike now covers the race leader: the leader's "LAP N" gap was read as lapped,
  so no prediction ever involved P1 (bug 1).
- A retired car no longer shows as tied with the leader (bug 9).
- Time-to-Strike stops predicting once the race distance is complete (bug 12).
- Time-to-Strike pace comes from each driver's current tyre stint only, and needs 5 clean laps
  before it projects degradation. Confidence is capped when only a few laps are available.
  Against the Abu Dhabi and Qatar recordings, predicted catches came true 56% of the time
  (was 52%), with an average error of 1.5 laps (was 2.0). Medium-confidence predictions now
  come true 59% of the time (was 40%). (Bugs 2, 3, 7)
- Live battles use the feed's interval to the car ahead, so lapped cars get predictions
  (bug 10).
- Live timestamp parsing (`_parse_ts`) no longer guesses the date format on every record.
  It was 95% of the cost of reading the feed: on the Pi, folding records went from 24.5 ms
  to 0.9 ms per update.

### Removed
- The old Streamlit Live Session page and its in-process feed recorder. Box-Box Live replaces
  it, including the stall it could not recover from quickly (a half-dead socket held up to
  ~9 min of data; the new service reconnects after 45s of silence).

## 2026-11-29

### Fixed
- Live Session: the page no longer slows down as a session goes on. The SignalR recording
  is now read incrementally instead of re-parsed from the start on every refresh, which had
  stopped Time-to-Strike rendering mid-race. (`ca501f1`)

## 2026-09-06

### Changed
- Live Session refreshes through `st.fragment` instead of a blocking sleep. (`71b790f`)

### Fixed
- Live gaps no longer freeze at the value from connect time. (`48ad8ab`)

## 2026-07-26

### Changed
- Time-to-Strike headline shows an ETA. (`e2f9b46`)
- Race distance is read from the feed's LapCount topic, so "won't catch before the flag"
  checks now work. (`1bcec3f`)

### Fixed
- Restored the four-column strike metric row. (`bca532d`)
- Recordings truncate on start again; appending starved the Pi. (`1ef8eff`)

## 2026-07-21

### Added
- CI: ruff and pytest on every push and pull request. (`a1bded3`)

### Fixed
- Corrected First Grand Prix facts for two circuits. (`5d7f448`)

## 2026-07-08

### Changed
- Self-hosted on the Raspberry Pi at boxbox.playastrova.com; Streamlit Cloud retired
  because it blocks the live websocket. (`e811a5c`, `c40096e`)

## 2026-07-07

### Changed
- Circuit Explorer all-time stats come from a complete 1950-onward winners archive instead
  of the loaded seasons. (`324421c`)

## 2026-07-04

### Fixed
- Live page only classifies DNFs in race sessions. (`436bab3`)

## 2026-06-28

### Added
- Live recorder status shown on the page for diagnosing the feed. (`64d09bb`)

### Fixed
- Live page recognises the feed's warming-up state. (`a611608`)

## 2026-06-26

### Added
- Live SignalR feed for sessions on track now; the static archive is not served during a
  session. (`ac85c32`)

### Fixed
- Live driver list is not cached while the feed warms up. (`f213616`)

## 2026-06-23

### Added
- ruff and pytest gate; dependencies pinned. (`cc8fcc1`)

### Changed
- Live Session page: session-aware naming, DNF classification, feed diagnostics. (`ad96c3f`)
- What-If and Sprint Analysis moved into the queries/charts layers. (`6ecd837`)

### Fixed
- Loader staleness check uses UTC. (`cc8fcc1`)

## 2026-05-25 and earlier

### Added
- Direct F1 live timing client for race data. (`108b480`)
- Live session detection with auto-refresh during a race. (`c9c5cb2`)
- Live Race quality features. (`5988221`)
- Tyre-degradation-aware Time-to-Strike. (`cbd593d`)

### Changed
- Live data moved from OpenF1 to FastF1. (`dfd25ed`)
- Standings split into a styled display and a click-to-fill selector. (`894c475`)
- Tyre strategy chart sorted by finishing position. (`5049dbc`)
- Driver Profiles and Head-to-Head pages de-duplicated. (`990cd67`)
- Data refresh moved off the top of the hour (06:13 UTC). (`b784326`)

### Fixed
- Jolpica pagination cap: seasons 2022-2025 had only 5-6 rounds of results; backfilled.
  (`990cd67`)
- Points progression no longer double-counts (cumulative standings were summed again).
  (`9e2f216`)
- Live session detection estimates duration from session type. (`6b697da`)
- Sector colour styling, tyre data parsing, sidebar crash on Streamlit 1.57+. (`1b22ebf`,
  `02fcd4b`, `76ab8b2`)

### Removed
- GOAT, DNF Analysis, Trivia and Prediction Tracker pages. (`2e056d6`)
