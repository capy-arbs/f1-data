"""Box-Box Live server: feed source -> view model -> browsers over SSE.

    python -m live.server --live ARCHIVE_DIR
    python -m live.server --replay RECORDING [--speed 10] [--start-lap 20]

``--live`` records whatever session the schedule says is on track into
ARCHIVE_DIR and serves it; ``--replay`` plays a saved recording, with
``/api/replay`` controls.

One background loop advances the source and rebuilds the view (in a worker
thread) only when new records arrived; every connected browser receives the
latest view as a Server-Sent Event. Views are built once per tick no matter
how many clients are connected.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import time
import zlib
from dataclasses import asdict

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from live.sources import LiveSource, ReplaySource
from live.view_model import ViewCache, build_view, strike_detail

DIST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "live_web", "dist")
HEARTBEAT_S = 15.0


Source = LiveSource | ReplaySource


def source_status(source: Source) -> dict:
    if isinstance(source, ReplaySource):
        return {"mode": "replay", **asdict(source.status())}
    return source.status()


class Hub:
    def __init__(self, source: Source, tick_s: float):
        self.source = source
        self.tick_s = tick_s
        self.cache = ViewCache()
        self.view_json: str | None = None
        self.seq = 0
        self.build_ms = 0.0
        self._built_version = -1
        self._changed = asyncio.Condition()

    def _step(self) -> str | None:
        self.source.advance()
        with self.source.lock():
            if self.source.version == self._built_version:
                return None
            t0 = time.perf_counter()
            view = build_view(self.source.state, self.cache)
            self._built_version = self.source.version
        self.build_ms = (time.perf_counter() - t0) * 1e3
        return json.dumps(view, separators=(",", ":"), allow_nan=False)

    async def run(self) -> None:
        while True:
            started = time.monotonic()
            payload = await asyncio.to_thread(self._step)
            if payload is not None:
                async with self._changed:
                    self.view_json = payload
                    self.seq += 1
                    self._changed.notify_all()
            await asyncio.sleep(max(0.0, self.tick_s - (time.monotonic() - started)))

    async def wait_newer(self, seq: int, timeout: float) -> bool:
        async with self._changed:
            try:
                await asyncio.wait_for(self._changed.wait_for(lambda: self.seq > seq), timeout)
                return True
            except TimeoutError:
                return False


def create_app(source: Source, tick_s: float = 0.5) -> Starlette:
    hub = Hub(source, tick_s)

    async def stream(request: Request) -> StreamingResponse:
        # One gzip stream per connection, sync-flushed after every event so
        # nothing is held back. Consecutive views are near-identical, so the
        # shared compression window makes each update a fraction of its size.
        gzip_ok = "gzip" in request.headers.get("accept-encoding", "")
        comp = zlib.compressobj(6, zlib.DEFLATED, 31) if gzip_ok else None

        def encode(text: str) -> bytes:
            raw = text.encode()
            return comp.compress(raw) + comp.flush(zlib.Z_SYNC_FLUSH) if comp else raw

        async def events():
            yield encode("retry: 2000\n\n")
            seq = -1
            while not await request.is_disconnected():
                if hub.seq > seq and hub.view_json is not None:
                    seq = hub.seq
                    yield encode(f"id: {seq}\nevent: view\ndata: {hub.view_json}\n\n")
                elif not await hub.wait_newer(seq, HEARTBEAT_S):
                    yield encode(": keepalive\n\n")

        headers = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
        if comp:
            headers["Content-Encoding"] = "gzip"
            headers["Vary"] = "Accept-Encoding"
        return StreamingResponse(events(), media_type="text/event-stream", headers=headers)

    async def view(_: Request) -> Response:
        if hub.view_json is None:
            return JSONResponse({"error": "no data yet"}, status_code=503)
        return Response(hub.view_json, media_type="application/json")

    async def status(_: Request) -> JSONResponse:
        return JSONResponse({**source_status(source), "build_ms": round(hub.build_ms, 1)})

    async def strike(request: Request) -> JSONResponse:
        try:
            chaser, target = int(request.query_params["chaser"]), int(request.query_params["target"])
        except (KeyError, ValueError):
            return JSONResponse({"error": "chaser and target car numbers required"}, status_code=400)

        def compute() -> dict:
            with source.lock():
                return strike_detail(source.state, chaser, target)

        return JSONResponse(await asyncio.to_thread(compute))

    async def replay(request: Request) -> JSONResponse:
        if request.method == "POST":
            body = await request.json()
            if "lap" in body:
                try:
                    await asyncio.to_thread(source.seek_lap, int(body["lap"]))
                except ValueError as e:
                    return JSONResponse({"error": str(e)}, status_code=400)
            source.set(speed=body.get("speed"), paused=body.get("paused"))
        return JSONResponse({**asdict(source.status()), "build_ms": round(hub.build_ms, 1)})

    routes = [
        Route("/api/stream", stream),
        Route("/api/view", view),
        Route("/api/source", status),
        Route("/api/strike", strike),
    ]
    if isinstance(source, ReplaySource):
        routes.append(Route("/api/replay", replay, methods=["GET", "POST"]))
    if os.path.isdir(DIST):
        routes.append(Mount("/", StaticFiles(directory=DIST, html=True)))

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        if isinstance(source, LiveSource):
            source.start()
        task = asyncio.create_task(hub.run())
        yield
        task.cancel()
        if isinstance(source, LiveSource):
            await asyncio.to_thread(source.stop)

    return Starlette(routes=routes, lifespan=lifespan)


def main() -> None:
    ap = argparse.ArgumentParser(description="Box-Box Live server")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", metavar="ARCHIVE_DIR", help="record live sessions here and serve them")
    mode.add_argument("--replay", metavar="RECORDING", help="SignalR recording to play back")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--start-lap", type=int)
    ap.add_argument("--tick", type=float, default=0.5, help="seconds between view rebuilds")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8502)
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("fastf1").setLevel(logging.WARNING)
    if args.live:
        source: Source = LiveSource(args.live)
    else:
        source = ReplaySource(args.replay, speed=args.speed, start_lap=args.start_lap)
    uvicorn.run(create_app(source, args.tick), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
