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
The unit binds `0.0.0.0:8501`, caps CPU at 2 cores (`CPUQuota=200%`) and RAM at 1.5GB (`MemoryMax=1500M`), and uses a disk-backed FastF1 cache. Smoke test:
```bash
curl -sI http://localhost:8501            # expect HTTP/1.1 200 OK
systemctl show f1-dashboard -p CPUQuotaPerSecUSec -p MemoryMax   # caps applied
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
The timer runs every 30 min: `git pull --ff-only`, and only if HEAD moved does it reinstall deps and restart. Picks up the Mon/Wed `f1_data.db` refresh commits and any code pushes.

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

## 6. Live acceptance test (PASSED 2026-07-19, Belgian GP race)
During a live session, open the **Live Session** page and confirm the diagnostic reads:
```
Recorder — thread alive: True · ws connected: True · file: <growing> bytes
```
`ws connected: True` with a growing file is the whole point — it's what Cloud could never do. If it reads `ws connected: False`, the host is blocking egress (the Cloud failure mode).

Passed on this Pi during the 2026-07-19 Belgian GP race: the recorder streamed the full race (~4.6MB, all 22 drivers) with Time-to-Strike running clean against the live data. One caveat found: a half-dead websocket (`ws connected: True` but file frozen) stalls the feed until the thread dies and revives (~9 min observed) — see project_notes.md → Known Issues (stall watchdog).

## 7. Box-Box Live service (tailnet only until a tunnel route is approved)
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

Both apps record the feed during a session (two sockets) until the Streamlit Live page is
retired. Recordings are never truncated, and the same directory is the in-app past-sessions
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
Then switch the Live Session entry to the embed (unset, the old Streamlit page serves it):
```bash
systemctl edit f1-dashboard     # [Service]  Environment=BOXBOX_LIVE_URL=/live/
systemctl restart f1-dashboard
```
The drop-in on the Pi is `/etc/systemd/system/f1-dashboard.service.d/live-embed.conf`; the
pre-change tunnel config is backed up at `/root/cloudflared-config.yml.bak.2026-12-06`.
Rolling back is the reverse: remove the drop-in, `systemctl daemon-reload`, restart
f1-dashboard; the path rule can stay.

## Notes
- No F1TV token needed — the free-token SignalR path (`lambda: ""` in `data/f1_signalr.py`) is unchanged.
- Logs: `journalctl -u f1-dashboard -f` (app), `journalctl -u f1-dashboard-update -f` (updater).
- The GitHub refresh action (`.github/workflows/refresh-data.yml`) keeps committing `f1_data.db` to `main`; the Pi's timer pulls it. No change to the action.
