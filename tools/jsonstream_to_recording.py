"""Convert F1's archived ``.jsonStream`` topics into a Box-Box Live recording.

F1's static archive (and FastF1's HTTP cache, which stores its responses) keeps
one file per topic, each line ``HH:MM:SS.mmm{json}`` relative to the start of
the stream. A recording (``data/f1_signalr.py``) is one ``[topic, payload, ts]``
record per line: a snapshot first (payload a JSON string, ``ts == ""``), then
deltas with absolute ISO timestamps. This writes each topic's first entry as
its snapshot record and every later entry as a delta.

Absolute times are anchored at SessionInfo's ``StartDate - GmtOffset``, so they
are consistent across topics but only approximately the wall-clock time.

Usage (from FastF1's HTTP cache):
    python -m tools.jsonstream_to_recording \\
        --cache .fastf1cache/fastf1_http_cache.sqlite \\
        --session 2026/2026-07-19_Belgian_Grand_Prix/2026-07-18_Qualifying \\
        -o 2026_Belgian_Grand_Prix_Qualifying.txt
"""

from __future__ import annotations

import argparse
import json
import re

import pandas as pd

_LINE = re.compile(r"^(\d+):(\d+):(\d+)\.(\d+)(\{.*\})\s*$")
TOPICS = ("SessionInfo", "DriverList", "LapCount", "TimingData", "TimingAppData",
          "TrackStatus", "SessionStatus", "WeatherData", "RaceControlMessages")


def parse_stream(text: str) -> list[tuple[pd.Timedelta, dict]]:
    out = []
    for line in text.lstrip("﻿").splitlines():
        m = _LINE.match(line.lstrip("﻿"))
        if m:
            h, mi, s, frac, body = m.groups()
            out.append((pd.Timedelta(hours=int(h), minutes=int(mi), seconds=int(s),
                                     milliseconds=int(frac.ljust(3, "0")[:3])), json.loads(body)))
    return out


def _base_time(session_info: list[tuple[pd.Timedelta, dict]]) -> pd.Timestamp:
    info = session_info[0][1]
    start = pd.Timestamp(info["StartDate"])
    h, m, s = (int(x) for x in str(info.get("GmtOffset") or "00:00:00").lstrip("-").split(":"))
    offset = pd.Timedelta(hours=h, minutes=m, seconds=s)
    return start + offset if str(info.get("GmtOffset", "")).startswith("-") else start - offset


def convert(streams: dict[str, str]) -> list[str]:
    """``{topic: jsonStream text}`` to recording lines. Needs SessionInfo."""
    parsed = {t: parse_stream(text) for t, text in streams.items() if text}
    base = _base_time(parsed["SessionInfo"])
    lines, deltas = [], []
    for topic in TOPICS:
        entries = parsed.get(topic) or []
        if not entries:
            continue
        lines.append(repr([topic, json.dumps(entries[0][1]), ""]))
        deltas += [(off, topic, data) for off, data in entries[1:]]
    deltas.sort(key=lambda d: d[0])
    for off, topic, data in deltas:
        ts = (base + off).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        lines.append(repr([topic, data, ts]))
    return lines


def streams_from_cache(cache_path: str, session_path: str) -> dict[str, str]:
    import requests_cache

    cache = requests_cache.SQLiteCache(cache_path)
    out = {}
    for resp in cache.responses.values():
        if f"/{session_path.strip('/')}/" in resp.url and resp.url.endswith(".jsonStream"):
            topic = resp.url.rsplit("/", 1)[1].removesuffix(".jsonStream")
            if topic in TOPICS:
                out[topic] = resp.content.decode("utf-8-sig")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cache", required=True, help="FastF1 fastf1_http_cache.sqlite")
    ap.add_argument("--session", required=True, help="archive path, e.g. 2026/<event>/<session>")
    ap.add_argument("-o", "--out", required=True)
    args = ap.parse_args()
    streams = streams_from_cache(args.cache, args.session)
    if "SessionInfo" not in streams:
        raise SystemExit(f"no SessionInfo for {args.session} in {args.cache}")
    lines = convert(streams)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"{len(lines)} records, topics: {', '.join(sorted(streams))} -> {args.out}")


if __name__ == "__main__":
    main()
