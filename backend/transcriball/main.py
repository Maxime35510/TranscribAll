"""Application factory and local-only request protection."""
from __future__ import annotations

import asyncio
import contextlib
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from . import __version__
from .api import automatic_exports, broadcast_loop, router, sweep_exports
from .config import FRONTEND_DIST, data_dir
from .db import Database
from .pipeline import Pipeline

# The names this server answers to, with an optional port. Anything else is DNS rebinding.
LOCAL_HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::(\d{1,5}))?", re.IGNORECASE)
MAX_BODY_BYTES = 12 * 1024 * 1024  # the largest list of URLs accepted is 5 million characters
SECURITY_HEADERS = [
    (b"content-security-policy",
     b"default-src 'self'; img-src 'self' data: https://i.ytimg.com; style-src 'self' 'unsafe-inline'; "
     b"connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
]


def refusal(scope) -> str | None:
    """Why a request is not one of this application's own pages (or a local program) asking."""
    headers: dict[bytes, list[str]] = {}
    for name, value in scope["headers"]:
        headers.setdefault(name.lower(), []).append(value.decode("latin-1"))
    if any(len(headers.get(name, ())) > 1 for name in (b"host", b"origin")):
        return "repeated headers"
    host = headers.get(b"host", [""])[0]
    match = LOCAL_HOST.fullmatch(host)
    if not match or int(match.group(1) or 80) > 65535:
        return "not a local host name"
    changes = scope["type"] == "websocket" or scope["method"] not in ("GET", "HEAD")
    api = scope["path"] == "/api" or scope["path"].startswith("/api/")
    # Browsers say where a request comes from. "same-site" includes other ports of this machine.
    if headers.get(b"sec-fetch-site", [""])[0] in ("cross-site", "same-site") and (changes or api):
        return "asked by another site"
    origin = headers.get(b"origin", [None])[0]
    if changes and origin is not None and origin.lower() != f"http://{host}".lower():
        return "foreign origin"
    return None


class LocalOnlyMiddleware:
    """Blocks DNS rebinding (foreign Host) and cross-site requests, and bounds request bodies."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        if refusal(scope):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            return await JSONResponse({"detail": "Only local requests are accepted."}, 403)(scope, receive, send)
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD"):
            receive = await _bounded(scope, receive)
            if receive is None:
                return await JSONResponse({"detail": "The request is too large."}, 413)(scope, _nothing, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *SECURITY_HEADERS]
            await send(message)

        await self.app(scope, receive, send_with_headers)


async def _nothing():
    return {"type": "http.disconnect"}


async def _bounded(scope, receive):
    """Read the body, never holding more than the limit; None if it is larger."""
    declared = dict(scope["headers"]).get(b"content-length", b"")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        return None
    body = bytearray()
    while True:
        message = await receive()
        if message["type"] != "http.request":
            break
        body += message.get("body", b"")
        if len(body) > MAX_BODY_BYTES:
            return None
        if not message.get("more_body"):
            break
    waiting = [{"type": "http.request", "body": bytes(body), "more_body": False}]

    async def replay():
        return waiting.pop() if waiting else await receive()

    return replay


def create_app(*, database: Path | None = None, provider=None, engine=None, run_pipeline: bool = True,
               dist: Path = FRONTEND_DIST, **pipeline_options) -> FastAPI:
    if provider is None:
        from .youtube import YouTubeProvider
        provider = YouTubeProvider()
    if engine is None:
        from .engine_process import SupervisedEngine
        engine = SupervisedEngine()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        root = data_dir()
        db = Database(database or root / "transcriball.db")
        db.purge_hidden()
        sweep_exports(root / "exports")  # archives abandoned by a crash or a closed window
        pipeline = Pipeline(db, provider, engine, root / "temp", **pipeline_options)
        app.state.pipeline, app.state.sockets = pipeline, set()
        if run_pipeline:
            await pipeline.start()
        stopping = asyncio.Event()
        exporter = asyncio.create_task(automatic_exports(pipeline, stopping))
        broadcaster = asyncio.create_task(broadcast_loop(app))
        try:
            yield
        finally:
            broadcaster.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await broadcaster
            if run_pipeline:
                await pipeline.stop()
            stopping.set()
            pipeline.export_ready.set()
            await exporter
            if close := getattr(engine, "close", None):
                await asyncio.to_thread(close)
            db.close()

    app = FastAPI(title="TranscribAll", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(router)

    dist = Path(dist).resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        if not (dist / "index.html").is_file():
            return HTMLResponse("<h1>TranscribAll</h1><p>The interface has not been built. Run setup.bat.</p>", 503)
        target = (dist / path).resolve()
        if path and target.is_relative_to(dist) and target.is_file():
            return FileResponse(target)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    app.add_middleware(LocalOnlyMiddleware)
    return app
