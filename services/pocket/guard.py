"""
TradingFirm — the public port's front door (spec docs/specs/pocket-trading.md §5, §6; R4, R5).

A pure ASGI middleware in front of the public app. In this order, for every request:
  1. the path must be `/k/<43-character token>/…` and the token one of the links that are on (the in-memory set) —
     else **the one refusal** (`refusal_parts`), before any parsing, body read or limit (mail 003 point 7, reviewer M1);
  2. the link's own limit (429 with words);
  3. a write's body is read at most 4,096 bytes (413);
  4. the request goes on with the token cut out of its path (the inner app never sees it, so no line it logs can).
Every answer — the refusal included — carries the security headers.
"""

import logging
import re

from limits import Limits
from tokens import TokenSet

log = logging.getLogger("pocket.guard")

PATH_RE = re.compile(r"/k/([A-Za-z0-9_-]{43})(/.*)")
BODY_MAX = 4096
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

#: R4, R5 — on every public answer.
SECURITY_HEADERS = (
    ("content-security-policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                                "connect-src 'self'; manifest-src 'self'; worker-src 'self'; base-uri 'none'; "
                                "form-action 'none'; frame-ancestors 'none'"),
    ("referrer-policy", "no-referrer"),
    ("x-robots-tag", "noindex, nofollow"),
    ("x-content-type-options", "nosniff"),
    ("cross-origin-opener-policy", "same-origin"),
    ("cross-origin-resource-policy", "same-origin"),
    ("permissions-policy", "camera=(), microphone=(), geolocation=()"),
    ("cache-control", "no-store"),
    ("strict-transport-security", "max-age=31536000"),
)
REFUSAL_BODY = b"Not found"
TOO_MANY_BODY = "Too many requests — try again in a minute".encode("utf-8")
TOO_BIG_BODY = b"The body is over 4,096 bytes"


def _headers(content_type: str, body: bytes, extra=()) -> list:
    return [(b"content-type", content_type.encode()), (b"content-length", str(len(body)).encode()),
            *((k.encode(), v.encode()) for k, v in (*extra, *SECURITY_HEADERS))]


def refusal_parts() -> tuple[int, list, bytes]:
    """The one answer for an unknown path, an unknown token and a switched-off token — status, headers, body."""
    return 404, _headers("text/plain; charset=utf-8", REFUSAL_BODY), REFUSAL_BODY


async def _answer(send, status: int, headers: list, body: bytes) -> None:
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def send_refusal(send) -> None:
    await _answer(send, *refusal_parts())


class Guard:
    def __init__(self, app, tokens: TokenSet, limits: Limits, on_seen=None):
        self.app = app
        self.tokens = tokens
        self.limits = limits
        self.on_seen = on_seen
        self.names_logged = False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":                          # a websocket or anything else: never served
            return
        if not self.names_logged:
            # fix-list P20 (spec §14, mail 020): what Funnel's proxy adds, read once after a start — the header NAMES of
            # the first request, sorted; never a value (a value could be an address or a guessed token)
            self.names_logged = True
            names = sorted({k.decode("latin-1").lower() for k, _ in scope.get("headers") or []})
            log.info("the first request's header names: %s", ", ".join(names) or "none")
        m = PATH_RE.fullmatch(scope.get("path") or "")
        link = self.tokens.match(m.group(1)) if m else None
        if link is None:
            one_by_one = self.limits.stranger()
            ended = self.limits.rollover()
            if ended:                                        # one count line a minute (spec §6, reviewer M1)
                log.info("the last minute refused %d requests; %d of them were not logged one by one", *ended)
            if one_by_one:
                log.info("refused a request")                # never its path: it may hold a guessed token
            return await send_refusal(send)
        if not self.limits.link_ok(link.id):
            log.info("link %s over its limit", link.short)
            return await _answer(send, 429, _headers("text/plain; charset=utf-8", TOO_MANY_BODY,
                                                     (("retry-after", "60"),)), TOO_MANY_BODY)
        method = scope.get("method", "GET")
        replay = receive
        if method in WRITE_METHODS:
            body, too_big = await _read_capped(receive)
            if too_big:
                return await _answer(send, 413, _headers("text/plain; charset=utf-8", TOO_BIG_BODY), TOO_BIG_BODY)
            replay = _replay(body)
        rest = m.group(2)
        inner = dict(scope, path=rest, raw_path=rest.encode(), root_path="")
        inner["state"] = {**(scope.get("state") or {}), "link": link}
        if self.on_seen is not None:
            self.on_seen(link)

        async def with_headers(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k.encode(), v.encode()) for k, v in SECURITY_HEADERS if k.encode() not in names]
                message = dict(message, headers=[*message.get("headers", []), *extra])
            await send(message)

        return await self.app(inner, replay, with_headers)


async def _read_capped(receive) -> tuple[bytes, bool]:
    chunks, size = [], 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return b"", True
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > BODY_MAX:
            return b"", True
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks), False


def _replay(body: bytes):
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return receive
