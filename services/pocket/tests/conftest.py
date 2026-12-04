"""Shared fixtures: two known links in an in-memory token set, a fake pool, and the public app behind its guard."""

import httpx
import pytest

import public
import tokens
from guard import Guard
from limits import Limits
from tests.fakes import FakePool

#: Fixed test tokens (43 base64url characters each) — test values only, never a real link.
TOKEN_ALPHA = "A" * 42 + "a"
TOKEN_BETA = "B" * 42 + "b"
TOKEN_OFF = "C" * 42 + "c"          # a well-formed token whose link is off (not in the set)
VAPID_PUBLIC = "BPublicKeyForTestsOnly"


class StubRuntime:
    def __init__(self, pool=None, links=None):
        self.tokens = tokens.TokenSet(links if links is not None else [
            tokens.Link(1, "Alpha", tokens.token_hash(TOKEN_ALPHA)),
            tokens.Link(2, "Beta", tokens.token_hash(TOKEN_BETA)),
        ])
        self.pool = pool
        self.db_error = None if pool is not None else "not connected yet"
        self.tokens_error = None
        self.seen_links = []

    def seen(self, link):
        self.seen_links.append(link.id)


class ManualClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def pool():
    import db
    return FakePool({db.UPSERT_SUBSCRIPTION_SQL: 11})


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def runtime(pool):
    return StubRuntime(pool)


@pytest.fixture
def limits(clock):
    return Limits(clock=clock)


@pytest.fixture
def app(runtime, limits):
    files = {"index.html": b"<html>page</html>", "app.css": b"css", "app.js": b"js", "sw.js": b"sw",
             "icon-180.png": b"png180", "icon-512.png": b"png512"}
    inner = public.build(runtime, limits, VAPID_PUBLIC, read=lambda name: files[name])
    return Guard(inner, runtime.tokens, limits, on_seen=runtime.seen)


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://pocket.test") as c:
        yield c
