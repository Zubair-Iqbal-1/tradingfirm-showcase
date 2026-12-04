"""
TradingFirm — the public app (spec docs/specs/pocket-trading.md §10): what a phone with a valid link reaches.

Mounted behind `guard.Guard`, which has already checked the link, cut the token out of the path and added the
security headers. Routes, relative to `/k/<token>/` (the only writes are the two subscription routes):
  GET  /  /app.css  /app.js  /day.js  /sw.js  /manifest.webmanifest  /icon-180.png  /icon-512.png  /push-key  /feed[?day=]
  POST /subscription   DELETE /subscription
Anything else — an unknown path or a method a route does not take — gets the guard's one refusal. No `/docs`.
"""

import json
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

import days
import db
import push_hosts
from guard import refusal_parts
from limits import Limits

log = logging.getLogger("pocket.public")

STATIC = Path(__file__).parent / "static"
#: path → (file, content type). The same bytes for every link; the manifest is built per request (relative URLs).
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/day.js": ("day.js", "text/javascript; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
#: R4: the installed app opens with its key — `id`, `start_url` and `scope` are the link's own `/k/<token>/`, written
#: relative ("./"), which the phone resolves against the manifest's own address, so the token is never in the body.
MANIFEST = {
    "name": "PocketTrading", "short_name": "PocketTrading", "id": "./", "start_url": "./", "scope": "./",
    "display": "standalone", "background_color": "#0F1216", "theme_color": "#0F1216",
    "icons": [{"src": "icon-180.png", "sizes": "180x180", "type": "image/png"},
              {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"}],
}


def _refusal() -> Response:
    status, headers, body = refusal_parts()
    return Response(content=body, status_code=status,
                    headers={k.decode(): v.decode() for k, v in headers if k != b"content-length"})


def _words(status: int, words: str) -> JSONResponse:
    return JSONResponse({"error": words}, status_code=status)


def build(runtime, limits: Limits, vapid_public_key: str, read=None, feeds=None) -> FastAPI:
    """The public app over one Runtime. `read(name) -> bytes` is injected by tests (default: the static folder);
    `feeds` is the one `feeds.Feeds` (None: `/feed` answers 503 with words)."""
    read = read or (lambda name: (STATIC / name).read_bytes())
    # redirect_slashes off (reviewer B2): Starlette would answer `/push-key/` with a 307 — a different answer from the
    # one refusal that spec §10 gives anything else
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_request, _exc):                     # 404, 405: the one refusal (mail 003 point 7)
        return _refusal()

    @app.exception_handler(RequestValidationError)
    async def _invalid(_request, _exc):
        return _words(422, "the request is not in the shape this route takes")

    def _static(path: str):
        name, content_type = FILES[path]

        async def serve():
            return Response(content=read(name), media_type=None, headers={"content-type": content_type})
        return serve

    for path in FILES:
        app.add_api_route(path, _static(path), methods=["GET"])

    @app.get("/manifest.webmanifest")
    async def manifest():
        return Response(content=json.dumps(MANIFEST), headers={"content-type": "application/manifest+json"})

    @app.get("/feed")
    async def get_feed(request: Request):
        """One day's feed (mail 021 items 1–2): today without `day`, an earlier session with `?day=YYYY-MM-DD`."""
        if feeds is None:
            return _words(503, "the day cannot be read right now — try again in a minute")
        raw = request.query_params.get("day")
        day = None
        if raw is not None:
            day = days.parse(raw)
            if day is None or not days.is_session(day) or not days.FIRST_DAY <= day <= days.session_of(feeds.now()):
                return _words(422, f"day is a trading day from {days.FIRST_DAY.isoformat()} to today, as YYYY-MM-DD")
            if day != days.session_of(feeds.now()) and day not in feeds.kept \
                    and not limits.day_ok(request.state.link.id):
                return _words(429, "too many earlier days at once — try again in a minute")
        served = await feeds.day_feed(day)
        if served is None:
            return _words(503, "the day is being read — try again in a moment")
        return JSONResponse(served)

    @app.get("/push-key")
    async def push_key():
        if not vapid_public_key:
            return _words(503, "notifications are not set up on this server yet")
        return {"key": vapid_public_key}

    async def _body(request: Request):
        if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
            return None, _words(415, "the body must be JSON (Content-Type: application/json)")
        try:
            return json.loads(await request.body()), None
        except (ValueError, UnicodeDecodeError):
            return None, _words(422, "the body is not valid JSON")

    def _gate(request: Request):
        link = request.state.link
        if not limits.write_ok(link.id):
            return link, _words(429, "too many changes to notifications — try again in an hour")
        if runtime.pool is None:
            return link, _words(503, "the server cannot save this right now — try again in a minute")
        return link, None

    @app.post("/subscription", status_code=201)
    async def subscribe(request: Request):
        link, refused = _gate(request)
        if refused:
            return refused
        body, bad = await _body(request)
        if bad:
            return bad
        try:
            sub = push_hosts.parse(body)
        except push_hosts.BadSubscription as e:
            return _words(422, str(e))
        try:
            await db.save_subscription(runtime.pool, link.id, sub)
        except db.DB_FAILURES as e:
            log.warning("subscription of link %s not saved (%s)", link.short, type(e).__name__)
            return _words(503, "the server cannot save this right now — try again in a minute")
        log.info("link %s: notifications on (%s)", link.short, sub.endpoint.split("/")[2])
        return JSONResponse({"notifications": "on"}, status_code=201)

    @app.delete("/subscription")
    async def unsubscribe(request: Request):
        link, refused = _gate(request)
        if refused:
            return refused
        body, bad = await _body(request)
        if bad:
            return bad
        endpoint = body.get("endpoint") if isinstance(body, dict) else None
        if not isinstance(endpoint, str) or not 0 < len(endpoint) <= push_hosts.ENDPOINT_MAX:
            return _words(422, "the body is {endpoint}")
        try:
            gone = await db.delete_subscription(runtime.pool, link.id, endpoint)
        except db.DB_FAILURES as e:
            log.warning("subscription of link %s not removed (%s)", link.short, type(e).__name__)
            return _words(503, "the server cannot save this right now — try again in a minute")
        log.info("link %s: notifications off (%d removed)", link.short, gone)
        return {"notifications": "off"}

    return app
