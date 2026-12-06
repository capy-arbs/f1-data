# Box-Box Live: 2027 readiness

Box-Box Live had only ever run on race replays when the Streamlit Live page was retired
(2026-12-06). This tracks getting it ready for testing (mid-Feb 2027) and every session type.

| Item | Status |
|---|---|
| A1 Testing in the schedule | Done. `include_testing=True`; testing events numbered per year by date (`Pre-Season Testing 1/2`, sessions `Day 1-3`) because FastF1 names both 2026 tests identically, which would have merged two weeks into one recording; 9.5h window. Checked on the real 2025 (123 sessions) and 2026 (121) schedules: every slug unique |
| A2 Practice/qualifying/testing view | Done. A real qualifying source turned up in the archived FastF1 HTTP cache (2026 Belgian GP Q, raw `.jsonStream`s); `tools/jsonstream_to_recording.py` converts it, and a trimmed copy is the test fixture. Gaps via `timing_gaps()`, segment best laps, knock-outs, no battles/strike outside race/sprint. Also fixed: qualifying's `BestLapTimes`/`Stats` lists were being wiped by the first delta. Practice/qualifying fixtures added to the design review; axe clean at 1440/1040/390 |
| A3 Lap-tick glitch in strike ETAs | Done. `LapCount` ticks under a second before the completed lap's rows; `compute_strike` now takes `leader_laps` from the counter, and the per-pair cache keys on it. Abu Dhabi, every lap start +0.2s: 31 of 316 ETAs named a lap already under way before, 0 of 315 after. Strike backtest passes |
| A4 Pre-season dry run checklist | Done: `deploy/pi-setup.md` section 6. Run it at 2027 testing |
| Qualifying replay on the public site | Done (2026-12-06). 2026 Belgian GP qualifying, converted from F1's archive (not a live capture; timestamps rebuilt from SessionInfo), is in the Pi's past-sessions library. Qualifying replays open at Q1 green and jump by segment (`Recording.segment_starts`), since there are no laps to jump to |
