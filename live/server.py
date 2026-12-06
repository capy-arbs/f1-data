"""Box-Box Live server: feed source -> view model -> browsers over SSE.

    python -m live.server --live ARCHIVE_DIR
    python -m live.server --replay RECORDING [--speed 10] [--start-lap 20]

``--live`` records whatever session the schedule says is on track into
ARCHIVE_DIR and serves it. The same directory is the past-sessions library:
``/api/recordings`` lists it and ``/api/replays`` gives each viewer their own
replay (``live/replays.py``). ``--replay`` plays one recording for everyone,
with ``/api/replay`` controls (development).

One background loop advances the source and rebuilds the view (in a worker
thread) only when new records arrived; every connected browser receives the
latest view as a Server-Sent Event. Views are built once per tick no matter
how many clients are connected.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
from dataclasses import asdict

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from live.hub import Hub, sse_response
from live.replays import RecordingLibrary, ReplayError, ReplayManager
from live.sources import LiveSource, ReplaySource
from live.view_model import strike_detail

DIST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "live_web", "dist")


Source = LiveSource | ReplaySource


def source_status(source: Source) -> dict:
    if isinstance(source, ReplaySource):
        return {"mode": "replay", **asdict(source.status())}
    return source.status()


async def _control(source: ReplaySource, request: Request) -> JSONResponse | None:
    """Apply a replay control body ({lap | segment, speed, paused}); an error response or None."""
    body = await request.json()
    for key, seek in (("lap", source.seek_lap), ("segment", source.seek_segment)):
        if key in body:
            try:
                await asyncio.to_thread(seek, int(body[key]))
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
    source.set(speed=body.get("speed"), paused=body.get("paused"))
    return None


async def _strike(source, request: Request) -> JSONResponse:
    try:
        chaser, target = int(request.query_params["chaser"]), int(request.query_params["target"])
    except (KeyError, ValueError):
        return JSONResponse({"error": "chaser and target car numbers required"}, status_code=400)

    def compute() -> dict:
        with source.lock():
            return strike_detail(source.state, chaser, target)

    return JSONResponse(await asyncio.to_thread(compute))


def _replay_routes(manager: ReplayManager) -> list[Route]:
    """Past sessions, live mode only: the library plus one replay per viewer."""

    def guarded(handler):
        async def wrapped(request: Request):
            try:
                return await handler(request)
            except ReplayError as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
        return wrapped

    async def recordings(_: Request) -> JSONResponse:
        reason = manager.unavailable()
        items = await asyncio.to_thread(manager.library.list)
        return JSONResponse({"available": reason is None, "reason": reason,
                             "recordings": [asdict(r) for r in items]})

    async def create(request: Request) -> JSONResponse:
        body = await request.json()
        lap = body.get("lap")
        replay = await manager.create(str(body.get("recording", "")), int(lap) if lap is not None else None)
        return JSONResponse(replay.status(), status_code=201)

    async def one(request: Request) -> JSONResponse:
        replay = manager.get(request.path_params["rid"])
        if request.method == "DELETE":
            manager.close(replay.id)
            return JSONResponse({"closed": replay.id})
        if request.method == "POST" and (err := await _control(replay.source, request)):
            return err
        return JSONResponse(replay.status())

    async def stream(request: Request) -> StreamingResponse:
        return sse_response(request, manager.get(request.path_params["rid"]).hub)

    async def strike(request: Request) -> JSONResponse:
        return await _strike(manager.get(request.path_params["rid"]).source, request)

    return [
        Route("/api/recordings", guarded(recordings)),
        Route("/api/replays", guarded(create), methods=["POST"]),
        Route("/api/replays/{rid}", guarded(one), methods=["GET", "POST", "DELETE"]),
        Route("/api/replays/{rid}/stream", guarded(stream)),
        Route("/api/replays/{rid}/strike", guarded(strike)),
    ]


def create_app(source: Source, tick_s: float = 0.5) -> Starlette:
    hub = Hub(source, tick_s)
    manager = None
    if isinstance(source, LiveSource):
        library = RecordingLibrary(source.archive_dir, exclude=source.live_recording_id)
        manager = ReplayManager(
            library, tick_s,
            blocked=lambda: "Replays pause while a session is live." if source.live_recording_id() else None,
        )

    async def stream(request: Request) -> StreamingResponse:
        return sse_response(request, hub)

    async def view(_: Request) -> Response:
        if hub.view_json is None:
            return JSONResponse({"error": "no data yet"}, status_code=503)
        return Response(hub.view_json, media_type="application/json")

    async def status(_: Request) -> JSONResponse:
        return JSONResponse({**source_status(source), "build_ms": round(hub.build_ms, 1)})

    async def strike(request: Request) -> JSONResponse:
        return await _strike(source, request)

    async def replay(request: Request) -> JSONResponse:
        if request.method == "POST" and (err := await _control(source, request)):
            return err
        return JSONResponse({**asdict(source.status()), "build_ms": round(hub.build_ms, 1)})

    routes = [
        Route("/api/stream", stream),
        Route("/api/view", view),
        Route("/api/source", status),
        Route("/api/strike", strike),
    ]
    if isinstance(source, ReplaySource):
        routes.append(Route("/api/replay", replay, methods=["GET", "POST"]))
    if manager is not None:
        routes += _replay_routes(manager)
    if os.path.isdir(DIST):
        routes.append(Mount("/", StaticFiles(directory=DIST, html=True)))
    # The public route is a path rule on the shared Cloudflare tunnel
    # (boxbox.playastrova.com/live/ -> here), which forwards the full path, so
    # everything is also served under /live. The frontend uses relative URLs
    # and works under either.
    routes = [
        Route("/live", lambda _: RedirectResponse("/live/", status_code=308)),
        Mount("/live", routes=list(routes)),
        *routes,
    ]

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        if isinstance(source, LiveSource):
            source.start()
        tasks = [asyncio.create_task(hub.run())]
        if manager is not None:
            tasks.append(asyncio.create_task(manager.run_reaper()))
        yield
        for t in tasks:
            t.cancel()
        if manager is not None:
            manager.shutdown()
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
