"""Raw API calls to the Jolpica (Ergast successor) F1 API."""

import time

import requests

from config import API_BASE_URL, API_RATE_LIMIT_DELAY

# Minimum seconds between requests. Unpaced by default (the refresh makes a
# few dozen calls); tools/backfill.py sets it, since Jolpica's sustained limit
# is per hour and a multi-thousand-request backfill would otherwise spend most
# of its time in 429 backoff.
MIN_INTERVAL = 0.0
_last_request = 0.0


def _paced_get(url: str) -> requests.Response:
    global _last_request
    wait = _last_request + MIN_INTERVAL - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()
    return requests.get(url, timeout=30)


def _get(endpoint: str, limit: int = 100) -> list[dict]:
    """Fetch all pages from an API endpoint, respecting rate limits.

    Jolpica caps page size at 100 regardless of the requested ``limit`` — advancing
    ``offset`` by the requested limit instead of the served limit caused
    pagination to exit after one page, leaving full seasons stuck at ~5 rounds.
    """
    limit = min(limit, 100)
    results = []
    offset = 0
    while True:
        url = f"{API_BASE_URL}/{endpoint}.json?limit={limit}&offset={offset}"
        backoff = 2.0
        while True:
            resp = _paced_get(url)
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", backoff))
                time.sleep(retry_after)
                backoff = min(backoff * 2, 60)
                continue
            resp.raise_for_status()
            break
        data = resp.json()["MRData"]
        total = int(data["total"])
        served_limit = int(data.get("limit", limit)) or limit

        table_key = [k for k in data if k.endswith("Table")][0]
        table = data[table_key]
        list_key = [k for k in table if isinstance(table[k], list)][0]
        items = table[list_key]
        results.extend(items)

        offset += served_limit
        if offset >= total:
            break
        time.sleep(API_RATE_LIMIT_DELAY)

    return results


def fetch_seasons() -> list[dict]:
    return _get("seasons", limit=100)


def fetch_races(year: int) -> list[dict]:
    return _get(f"{year}", limit=30)


def fetch_results(year: int) -> list[dict]:
    return _get(f"{year}/results", limit=1000)


def fetch_qualifying(year: int) -> list[dict]:
    return _get(f"{year}/qualifying", limit=1000)


def fetch_sprint_results(year: int) -> list[dict]:
    return _get(f"{year}/sprint", limit=1000)


def fetch_race_winners(year: int) -> list[dict]:
    """Fetch only the winning result for every race of a season (one page)."""
    return _get(f"{year}/results/1", limit=100)


def fetch_pit_stops(year: int, round_num: int) -> list[dict]:
    return _get(f"{year}/{round_num}/pitstops", limit=100)


def fetch_driver_standings_for_round(year: int, round_num: int) -> list[dict]:
    """Fetch driver standings after a specific round."""
    return _get(f"{year}/{round_num}/driverStandings", limit=100)


def fetch_constructor_standings_for_round(year: int, round_num: int) -> list[dict]:
    """Fetch constructor standings after a specific round."""
    return _get(f"{year}/{round_num}/constructorStandings", limit=100)
