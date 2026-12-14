# Deploying Box-Box on a Raspberry Pi (self-hosted, live-timing-capable)

Box-Box's live feed (SignalR WebSocket) **cannot run on Streamlit Community Cloud** — Cloud blocks the outbound WebSocket. This runbook hosts the whole app on a Pi with open egress and exposes it publicly through a Cloudflare Tunnel. It's the reproducible version of the `boxbox.playastrova.com` deploy; use it to stand up a dedicated F1 Pi later (see `../FUTURE.md`).

Current deploy: **Raspberry Pi 4 (8GB), Debian 13 trixie, aarch64, Python 3.13**, co-located with the astrova game (capped so the game always wins). Assumes an existing Cloudflare Tunnel; adapt hostnames.

## 1. App user + code
```bash
useradd --system --create-home --home-dir /home/f1dash --shell /usr/sbin/nologin f1dash
git clone https://github.com/capy-arbs/f1-data.git /opt/f1-dashboard
chown -R f1dash:f1dash /opt/f1-dashboard
runuser -u f1dash -- git config --global --add safe.directory /opt/f1-dashboard
```

## 2. Virtualenv + deps
All runtime deps ship as prebuilt aarch64/cp313 wheels (verified 2026-07-08), so `--only-binary=:all:` installs with no source builds:
```bash
runuser -u f1dash -- python3 -m venv /opt/f1-dashboard/.venv
runuser -u f1dash -- /opt/f1-dashboard/.venv/bin/pip install -r /opt/f1-dashboard/requirements.txt --only-binary=:all:
```
`f1_data.db` is committed in the repo, so historical data works immediately — no Load Data run needed.

## 3. App service (always-on, resource-capped)
```bash
cp /opt/f1-dashboard/deploy/f1-dashboard.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now f1-dashboard.service
```
The unit binds `0.0.0.0:8501`, caps CPU at 2 cores (`CPUQuota=200%`) and RAM at 1.5GB (`MemoryMax=1500M`), and uses a disk-backed FastF1 cache.

**The RAM caps need the memory cgroup, which Raspberry Pi firmware turns off.** It adds `cgroup_disable=memory` to the kernel command line, and systemd then accepts `MemoryMax` without enforcing it. Append ` cgroup_enable=memory` to the single line in `/boot/firmware/cmdline.txt` (a later flag wins) and reboot. A fresh image needs this again.

Smoke test:
```bash
curl -sI http://localhost:8501            # expect HTTP/1.1 200 OK
cat /sys/fs/cgroup/cgroup.controllers     # must list memory
systemctl show f1-dashboard -p CPUQuotaPerSecUSec -p MemoryMax -p MemoryCurrent
systemctl show f1-live -p MemoryMax -p MemoryCurrent        # the tight 600M cap
# MemoryCurrent must be a number; "[not set]" means the RAM cap is not enforced
```

## 4. Auto-update (replaces Cloud push-to-deploy)
```bash
cp /opt/f1-dashboard/deploy/f1-dashboard-update.service /etc/systemd/system/
cp /opt/f1-dashboard/deploy/f1-dashboard-update.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now f1-dashboard-update.timer
```
The update service restarts the app unit, which needs privilege. Grant f1dash exactly that one command (nothing else):
```bash
echo 'f1dash ALL=(root) NOPASSWD: /usr/bin/systemctl restart f1-dashboard.service' \
  > /etc/sudoers.d/f1dash-restart
chmod 440 /etc/sudoers.d/f1dash-restart
visudo -c    # validate
```
The timer runs every 30 min: fetch `main`, fast-forward, and only if HEAD moved does it reinstall deps and restart. Picks up the Mon/Wed `f1_data.db` refresh commits and any code pushes.

When `main` has moved, the updater first discards local changes to `f1_data.db`. The app writes to it (pit stops are fetched the first time someone opens a race), and a dirty file made `git pull` refuse, so deploys and data refreshes silently stopped (2026-12-07). The committed database is a superset, and discarded pit stops are refetched on demand. After changing the unit file, copy it to `/etc/systemd/system/` and `systemctl daemon-reload`: the timer runs the installed copy, not the one in the checkout.

## 5. Public URL via Cloudflare Tunnel
Add an ingress rule to the existing tunnel's config (game rule untouched), then route DNS and restart:
```yaml
# /home/astrova/.cloudflared/config.yml
ingress:
  - hostname: mp.playastrova.com        # game (existing)
    service: http://localhost:8080
  - hostname: boxbox.playastrova.com    # dashboard (new)
    service: http://localhost:8501
  - service: http_status:404
```
```bash
sudo -u astrova cloudflared tunnel route dns astrova-mp boxbox.playastrova.com
systemctl restart astrova-tunnel        # ~5s tunnel blip — do it when nobody's playing
```
(A dedicated Pi with its own tunnel: `cloudflared tunnel create`, `cloudflared tunnel route dns`, and a standalone `config.yml` + service — same shape, no co-tenant.)

## 6. Live check on a race weekend
The Streamlit live page (and its in-process recorder) was retired on 2026-12-06; its
2026-07-19 acceptance test is in `project_notes.md`. Box-Box Live checks itself: during a
session, `curl -s localhost:8502/api/source` should show `"recording": true`,
`"connected": true` and a `last_record_age_s` under ~15 (heartbeats). The 45s watchdog
reconnects a half-dead socket; `reconnects` counts how often.

**Pre-season testing dry run (first run of each season).** Testing is the first live feed after
the winter, and the only full rehearsal before round 1:

| When | Check | Expect |
|---|---|---|
| Once FastF1 lists the new season | `curl -s localhost:8502/api/source` | `next_session` is testing day 1, named `Pre-Season Testing` (`... 1`/`2` if the year has two test weeks), session `Day 1` |
| Day 1, ~10 min before the start | the same | `"recording": true`, `"connected": true`, `last_record_age_s` under ~15 |
| During the day | `ls /var/lib/f1-live/recordings/` | a new `<year>_Pre_Season_Testing[_N]_Day_1.txt`, growing; one file per day, never shared |
| During the day | the public Live page | timed-session view: gaps to fastest, a best-lap column, no Battles or Time to Strike |
| After the day | "Watch a past session" | the day is listed and replays |
| Whole day | `journalctl -u f1-live` | reconnects explained by outages, no tracebacks |

Write what happened to a `docs/` testing log for that season, the way
`docs/RACE_LOG_2026_ABU_DHABI.md` covers its race.

## 7. Box-Box Live service
The push-based live view (`live/`, `live_web/dist`). It records every scheduled session on its
own into `/var/lib/f1-live/recordings/` (append-only, one file per session) and serves
`http://astrova-pi:8502`. Runs from the same checkout and venv as the Streamlit app.
```bash
cp deploy/f1-live.service /etc/systemd/system/
cp deploy/f1-dashboard-update.service /etc/systemd/system/   # also restarts f1-live when enabled
echo 'f1dash ALL=(root) NOPASSWD: /usr/bin/systemctl restart f1-dashboard.service, /usr/bin/systemctl restart f1-live.service' \
  > /etc/sudoers.d/f1dash-restart
chmod 440 /etc/sudoers.d/f1dash-restart
visudo -c
systemctl daemon-reload
systemctl enable --now f1-live
curl -s localhost:8502/api/source     # {"mode": "live", "next_session": {...}, ...}
```
Logs: `journalctl -u f1-live -f`. Between sessions the page shows the next session; it goes
live on its own. A restart mid-session rebuilds state from that session's recording.

Recordings that weren't captured live can be added the same way. 2026 Belgian GP qualifying came
from F1's archive via the FastF1 HTTP cache (`tools/jsonstream_to_recording.py`; timestamps are
rebuilt from SessionInfo): `scp` it in as root, then `chown f1dash:f1dash` and `chmod 640` to
match the live ones.

Only this service records the feed. Recordings are never truncated, and the same directory is the in-app past-sessions
list: any `*.txt` SignalR recording dropped in there (owned by `f1dash`) shows up under
"Watch a past session". Each viewer gets their own replay (at most 4, closed after a minute
unwatched, all paused while a session is live).

## 8. Public route: Box-Box Live inside the site (done 2026-12-06)
Box-Box Live is served at `boxbox.playastrova.com/live/` by a **path rule on the shared
tunnel**, and the site's Live Session entry embeds it. The server answers under both `/` and
`/live/`, and the frontend uses relative URLs, so nothing else changes. The path rule must
come **before** the hostname-only boxbox rule (first match wins):
```yaml
# /home/astrova/.cloudflared/config.yml
  - hostname: boxbox.playastrova.com
    path: ^/live(/.*)?$
    service: http://localhost:8502
  - hostname: boxbox.playastrova.com    # existing dashboard rule, unchanged
    service: http://localhost:8501
```
```bash
cloudflared tunnel ingress validate --config /home/astrova/.cloudflared/config.yml
cloudflared tunnel ingress rule https://boxbox.playastrova.com/live/ --config /home/astrova/.cloudflared/config.yml
systemctl restart astrova-tunnel        # ~5s blip for the game too: pick a quiet moment
curl -s https://boxbox.playastrova.com/live/api/source
```
The Live Session page frames `/live/` by default (`BOXBOX_LIVE_URL` overrides it). The
pre-change tunnel config is backed up at `/root/cloudflared-config.yml.bak.2026-12-06`.

## Notes
- No F1TV token needed — the free-token SignalR path (`lambda: ""` in `data/f1_signalr.py`) is unchanged.
- Logs: `journalctl -u f1-dashboard -f` (app), `journalctl -u f1-dashboard-update -f` (updater).
- The GitHub refresh action (`.github/workflows/refresh-data.yml`) keeps committing `f1_data.db` to `main`; the Pi's timer pulls it. No change to the action.
