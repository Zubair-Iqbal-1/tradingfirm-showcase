"""
TradingFirm — the one door to the other services (spec docs/specs/pocket-trading.md §4.1; R2, R3; mail 021 item 4).
GET only, the routes of `SOURCE_ROUTES` only, from one client with bounded timeouts. Mail 021 dropped the two-lane
budget and the scorer's routes: the poller reads today once a minute and an earlier day is read once, one build at a
time (`feeds.py`), so the load is bounded where the reads are made.

An answer is read in chunks up to 2 MB and parsed with every number as Decimal (R8: a level is never a float). What cannot
be read is an `Unread` with words — *wait* (a 5xx, a timeout, a refused connection: try again) or *stop* (a 4xx: the
request itself is wrong, one log line an hour) — never an empty answer (pre-review 1). A 404 of a route that is not
served yet is `NotServed` (N2).
"""

import asyncio
import json
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

import httpx

log = logging.getLogger("pocket.sources")

#: name → (service, path, the query names it may carry, in order). The only routes pocket reads.
SOURCE_ROUTES = {
    "regime_day": ("regime", "/regime/day", ("session", "since")),
    "narrative": ("regime", "/narrative/reads", ("session",)),
    "runs": ("scanner", "/runs", ("date",)),
    "asks": ("scanner", "/asks", ("runId",)),
    "chain": ("scanner", "/chain", ("date",)),
    "fall": ("scanner", "/fd1/day", ("date",)),
}
#: N2: proposed, not built yet in market-regime's narrative part. Any other missing route is a failure.
MAY_BE_ABSENT = ("narrative",)
BODY_MAX = 2 * 1024 * 1024
CONNECT_S, READ_S, TOTAL_S = 2.0, 5.0, 15.0
STOP_LOG_S = 3600.0


class Unread(Exception):
    """A read that gave nothing: `kind` wait | stop, and its words (never a URL or a host)."""

    def __init__(self, words: str, kind: str = "wait"):
        super().__init__(words)
        self.words, self.kind = words, kind


class NotServed(Unread):
    """The route itself does not exist on the other service yet (FastAPI's own 404)."""

    def __init__(self):
        super().__init__("not served yet", "stop")


@dataclass
class RouteState:
    """One route's reading, for `/health`: the last good read, the first failure since it, and its words."""
    ok: bool | None = None
    last_good_at: datetime | None = None
    failed_since: datetime | None = None
    last_words: str | None = None
    #: The last time the route was asked at all: a failure of a route no longer asked (an old run's `/asks`) is stale,
    #: never "down" (reviewer list row 4).
    last_try_at: datetime | None = None
    #: (last good read, failing since) as they were before the newest answer, which a typed reader may still refuse.
    before_this: tuple | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


@dataclass
class Sources:
    bases: dict                                    # service → base URL
    transport: object = None                       # tests: httpx.MockTransport
    now: object = _utc_now
    states: dict = field(default_factory=lambda: {name: RouteState() for name in SOURCE_ROUTES})
    #: GETs sent per route since start (R3's count: ten phones make no more of these than one; /health shows them).
    sent: Counter = field(default_factory=Counter)
    _client: object = None
    _stop_logged: dict = field(default_factory=dict)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(READ_S, connect=CONNECT_S), follow_redirects=False,
                                             trust_env=False, transport=self.transport,
                                             headers={"accept": "application/json", "user-agent": "pocket"})
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def get(self, name: str, **query):
        """One read of one listed route → its JSON (numbers as Decimal), or `Unread`."""
        service, path, allowed = SOURCE_ROUTES[name]
        unknown = set(query) - set(allowed)
        if unknown:
            raise ValueError(f"{name} takes {allowed}, not {sorted(unknown)}")
        params = [(k, str(query[k])) for k in allowed if query.get(k) is not None]
        state = self.states[name]
        state.last_try_at = self.now()
        try:
            base = self.bases.get(service) or ""
            if not base:
                raise Unread(f"the {service}'s address is not set", "stop")
            self.sent[name] += 1
            data = await asyncio.wait_for(self._read(base.rstrip("/") + path, params), TOTAL_S)
        except NotServed as e:
            if name not in MAY_BE_ABSENT:            # a route pocket relies on is gone: a plain failure, never "N2"
                raise self._failed(name, Unread("the route is not served (404)", "stop")) from None
            state.ok, state.failed_since, state.last_words = False, None, e.words
            raise
        except (asyncio.TimeoutError, httpx.TimeoutException):
            raise self._failed(name, Unread("no answer in time")) from None
        except httpx.HTTPError as e:
            raise self._failed(name, Unread(f"not reachable ({type(e).__name__})")) from None
        except Unread as e:
            raise self._failed(name, e) from None
        state.before_this = (state.last_good_at, state.failed_since)
        state.ok, state.last_good_at, state.failed_since, state.last_words = True, self.now(), None, None
        return data

    def shape_failed(self, name: str, words: str) -> Unread:
        """An answer that came but is not in its shape (the typed reader said so): the route's failure, with words. The
        read is undone first (reviewer M4): its time is no "last good read", and a failure that repeats at every poll
        keeps its first time, so /health names it after 5 minutes."""
        state = self.states[name]
        if state.before_this is not None:
            state.last_good_at, state.failed_since = state.before_this
        return self._failed(name, Unread(words, "stop"))

    def _failed(self, name: str, e: Unread) -> Unread:
        state = self.states[name]
        state.ok, state.last_words = False, e.words
        state.failed_since = state.failed_since or self.now()
        if e.kind == "stop":
            at = self.now()
            last = self._stop_logged.get(name)
            if last is None or (at - last).total_seconds() >= STOP_LOG_S:
                self._stop_logged[name] = at
                log.warning("%s: %s", name, e.words)
        return e

    async def _read(self, url: str, params: list):
        async with self._http().stream("GET", url, params=params) as r:
            chunks, size = [], 0
            async for chunk in r.aiter_bytes():
                size += len(chunk)
                if size > BODY_MAX:
                    raise Unread("the answer is over 2 MB")
                chunks.append(chunk)
            body = b"".join(chunks)
            if r.status_code != 200:
                if r.status_code == 404 and _is_no_route(body):
                    raise NotServed()
                raise Unread(f"answered {r.status_code}", "stop" if 400 <= r.status_code < 500 else "wait")
        try:
            data = json.loads(body, parse_float=Decimal, parse_constant=_no_constant)
        except (ValueError, RecursionError):
            raise Unread("the answer is not JSON") from None
        if not isinstance(data, dict):
            raise Unread("the answer is not in the expected shape")
        return data


def _is_no_route(body: bytes) -> bool:
    """FastAPI's own answer for a path no route takes — told apart from a route's own 404 by its exact words."""
    try:
        return json.loads(body) == {"detail": "Not Found"}
    except (ValueError, RecursionError):
        return False
