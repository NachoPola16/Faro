"""Read-only API: /healthz (open), /api/v1/state and /api/v1/events (SSE), with Bearer token."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .auth import TokenStore
from .branding import APP_NAME
from .events import Event, EventBus
from .poller import StateStore


class StreamLimiter:
    """Counts open SSE streams per client so that one token cannot exhaust connections."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._open: dict[str, int] = {}

    def acquire(self, client: str) -> bool:
        if self._open.get(client, 0) >= self._limit:
            return False
        self._open[client] = self._open.get(client, 0) + 1
        return True

    def release(self, client: str) -> None:
        self._open[client] = max(0, self._open.get(client, 0) - 1)


def sse_format(event: Event) -> str:
    return f"id: {event.id}\nevent: {event.kind}\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"


async def sse_stream(
    bus: EventBus,
    last_id: int,
    heartbeat: float,
    max_events: int | None = None,
    keep_open: Callable[[], bool] | None = None,
) -> AsyncIterator[str]:
    """SSE text: events with id > last_id and a `: ping` heartbeat after `heartbeat` s without news.
    `max_events` (tests only) ends the stream after that many events. `keep_open` is checked on
    each pass: if it returns False (token revoked) the stream ends."""
    sent = 0
    agen = bus.subscribe(last_id, heartbeat=heartbeat)
    try:
        async for item in agen:
            if keep_open is not None and not keep_open():
                return
            if item is None:
                yield ": ping\n\n"
                continue
            yield sse_format(item)
            sent += 1
            if max_events is not None and sent >= max_events:
                return
    finally:
        await agen.aclose()


WEB_DIR = Path(__file__).parent / "web"
# Public route -> (file, content type). A fixed whitelist: no user-controlled path ever touches the disk.
WEB_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/static/icon-192.png": ("icon-192.png", "image/png"),
    "/static/icon-512.png": ("icon-512.png", "image/png"),
    "/static/icon.svg": ("icon.svg", "image/svg+xml"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
}
WEB_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


def load_web_files() -> dict[str, tuple[bytes, str]]:
    """Read the panel files once; the name placeholder is filled in from branding."""
    files: dict[str, tuple[bytes, str]] = {}
    for route, (name, ctype) in WEB_FILES.items():
        data = (WEB_DIR / name).read_bytes()
        if ctype.startswith(("text/html", "application/manifest")):
            data = data.replace(b"{{APP_NAME}}", APP_NAME.encode())
        files[route] = (data, ctype)
    return files


def create_app(
    store: StateStore,
    tokens: TokenStore,
    bus: EventBus,
    *,
    heartbeat_seconds: float = 30.0,
    sse_max_events: int | None = None,
    max_streams_per_client: int = 4,
    run_poller: bool = False,
    web_enabled: bool = True,
    web_links: list[tuple[str, str]] | None = None,
) -> FastAPI:
    limiter = StreamLimiter(max_streams_per_client)
    links = [{"name": n, "url": u} for n, u in (web_links or [])]

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(store.run()) if run_poller else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title=APP_NAME, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def require_client(authorization: str | None = Header(default=None)) -> str:
        scheme, _, token = (authorization or "").partition(" ")
        client = tokens.verify(token.strip()) if scheme.lower() == "bearer" and token.strip() else None
        if client is None:
            raise HTTPException(status_code=401, detail="invalid token", headers={"WWW-Authenticate": "Bearer"})
        return client

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        if store.stalled():
            return JSONResponse({"ok": False, "reason": "poller stalled"}, status_code=503)
        return JSONResponse({"ok": True})

    @app.get("/api/v1/state")
    async def state(_: str = Depends(require_client)) -> JSONResponse:
        return JSONResponse(store.current().model_dump(mode="json"), headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/links")
    async def get_links(_: str = Depends(require_client)) -> JSONResponse:
        return JSONResponse({"links": links}, headers={"Cache-Control": "no-store"})

    if web_enabled:
        web = load_web_files()

        def make_handler(route: str):
            async def serve() -> Response:
                data, ctype = web[route]
                return Response(data, media_type=ctype, headers=WEB_HEADERS)

            return serve

        for route in web:
            app.add_api_route(route, make_handler(route), methods=["GET"], include_in_schema=False)

    @app.get("/api/v1/events")
    async def events(
        request: Request,
        client: str = Depends(require_client),
        last_event_id: str | None = Header(default=None),
    ) -> StreamingResponse:
        try:
            last_id = int(last_event_id) if last_event_id is not None else bus.latest_id
        except ValueError:
            last_id = bus.latest_id
        if not limiter.acquire(client):
            raise HTTPException(status_code=429, detail="too many open streams for this client")

        async def guarded() -> AsyncIterator[str]:
            try:
                async for chunk in sse_stream(
                    bus, last_id, heartbeat_seconds, sse_max_events, lambda: tokens.has_client(client)
                ):
                    yield chunk
            finally:
                limiter.release(client)

        return StreamingResponse(
            guarded(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return app
