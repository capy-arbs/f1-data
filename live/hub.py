"""One feed source -> views -> any number of SSE clients.

A ``Hub`` advances its source and rebuilds the view (in a worker thread) only
when new records arrived, once per tick however many clients are connected.
The live feed has one hub; each replay viewer gets its own.
"""

from __future__ import annotations

import asyncio
import json
import time
import zlib
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import StreamingResponse

from live.view_model import ViewCache, build_view

HEARTBEAT_S = 15.0


class Hub:
    def __init__(self, source, tick_s: float):
        self.source = source
        self.tick_s = tick_s
        self.cache = ViewCache()
        self.view_json: str | None = None
        self.seq = 0
        self.build_ms = 0.0
        self.clients = 0
        self.idle_since = time.monotonic()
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


def sse_response(request: Request, hub: Hub, on_close: Callable[[], None] | None = None) -> StreamingResponse:
    """Stream the hub's views to one client.

    One gzip stream per connection, sync-flushed after every event so nothing
    is held back. Consecutive views are near-identical, so the shared
    compression window makes each update a fraction of its size.
    """
    gzip_ok = "gzip" in request.headers.get("accept-encoding", "")
    comp = zlib.compressobj(6, zlib.DEFLATED, 31) if gzip_ok else None

    def encode(text: str) -> bytes:
        raw = text.encode()
        return comp.compress(raw) + comp.flush(zlib.Z_SYNC_FLUSH) if comp else raw

    async def events():
        hub.clients += 1
        try:
            yield encode("retry: 2000\n\n")
            seq = -1
            while not await request.is_disconnected():
                if hub.seq > seq and hub.view_json is not None:
                    seq = hub.seq
                    yield encode(f"id: {seq}\nevent: view\ndata: {hub.view_json}\n\n")
                elif not await hub.wait_newer(seq, HEARTBEAT_S):
                    yield encode(": keepalive\n\n")
        finally:
            hub.clients -= 1
            hub.idle_since = time.monotonic()
            if on_close:
                on_close()

    headers = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
    if comp:
        headers["Content-Encoding"] = "gzip"
        headers["Vary"] = "Accept-Encoding"
    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)
