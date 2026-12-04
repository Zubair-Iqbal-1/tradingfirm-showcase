"""The running state (spec §5, S32): the database tried again while missing, the token set re-read only when
`links_version` moves, last-seen written at most once per 10 minutes a link."""

import asyncio

import asyncpg
import pytest

import db
import runtime as runtime_mod
from tests.conftest import ManualClock
from tests.fakes import FakePool, seq
from tokens import Link, token_hash

ROWS = [{"id": 1, "name": "Alpha", "token_sha256": token_hash("A" * 43)}]


async def test_db_down_at_start_comes_back():
    pools = [OSError("refused"), FakePool({db.LINKS_VERSION_SQL: 1, db.LINKS_ON_SQL: ROWS})]

    async def connect(_url):
        p = pools.pop(0)
        if isinstance(p, Exception):
            raise p
        return p
    rt = runtime_mod.Runtime("postgresql://x", connect=connect)
    assert await rt.try_connect() is False
    assert rt.pool is None and "tried again every 30 s" in rt.db_error
    assert await rt.try_connect() is True
    assert rt.db_error is None and len(rt.tokens) == 1 and rt.tokens.version == 1


async def test_no_url_is_said():
    rt = runtime_mod.Runtime("")
    assert await rt.try_connect() is False and rt.db_error == "POCKET_DATABASE_URL is not set"


async def test_token_set_is_reread_only_when_the_version_moves():
    pool = FakePool({db.LINKS_VERSION_SQL: seq(1, 1, 2), db.LINKS_ON_SQL: ROWS})
    rt = runtime_mod.Runtime("x")
    rt.pool = pool
    await rt.refresh_tokens()
    await rt.refresh_tokens()
    assert len(pool.sent(db.LINKS_ON_SQL)) == 1                   # same version: no re-read
    pool.answers[db.LINKS_ON_SQL] = []
    await rt.refresh_tokens()
    assert len(pool.sent(db.LINKS_ON_SQL)) == 2 and len(rt.tokens) == 0 and rt.tokens.version == 2


async def test_failed_reread_keeps_the_last_set_and_says_so():
    pool = FakePool({db.LINKS_VERSION_SQL: 1, db.LINKS_ON_SQL: ROWS})
    rt = runtime_mod.Runtime("x")
    rt.pool = pool
    await rt.refresh_tokens()
    pool.answers[db.LINKS_VERSION_SQL] = asyncpg.PostgresConnectionError("gone")
    await rt.refresh_tokens()
    assert len(rt.tokens) == 1 and "the last set is kept" in rt.tokens_error


async def test_a_missing_links_version_row_is_said_and_the_set_is_kept():
    """Fix-list P21: `links_version` deleted by hand → int(None) → TypeError; said on /health, never a dead loop."""
    pool = FakePool({db.LINKS_VERSION_SQL: 1, db.LINKS_ON_SQL: ROWS})
    rt = runtime_mod.Runtime("x")
    rt.pool = pool
    await rt.refresh_tokens()
    pool.answers[db.LINKS_VERSION_SQL] = None
    await rt.refresh_tokens()
    assert len(rt.tokens) == 1
    assert rt.tokens_error.startswith("links not re-read: pocket.links_version or pocket.links is not in its shape")


async def test_the_token_loop_outlives_a_surprise(monkeypatch):
    rt = runtime_mod.Runtime("x")
    calls = []

    async def refresh():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("surprise")
        raise asyncio.CancelledError
    monkeypatch.setattr(rt, "refresh_tokens", refresh)

    async def no_sleep(_s):
        return None
    monkeypatch.setattr(runtime_mod.asyncio, "sleep", no_sleep)
    with pytest.raises(asyncio.CancelledError):
        await rt._tokens_loop()
    assert len(calls) == 2 and rt.tokens_error == "links not re-read (RuntimeError); the last set is kept"


async def test_last_seen_written_at_most_every_10_minutes():
    pool = FakePool()
    clock = ManualClock(t=5000.0)
    rt = runtime_mod.Runtime("x", clock=clock)
    rt.pool = pool
    link = Link(3, "Alpha", token_hash("A" * 43))

    async def writes_after(step: float) -> int:
        clock.t += step
        rt.seen(link)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return len(pool.sent(db.TOUCH_SQL))
    assert await writes_after(0.0) == 1                      # the first request writes
    assert await writes_after(599.0) == 1                    # 9 min 59 s later: no write
    assert await writes_after(1.0) == 2                      # 10 min after the first: the second write
    assert await writes_after(0.0) == 2


async def test_seen_without_a_database_starts_nothing():
    """Reviewer V19: no pool → no last-seen task and no write attempt."""
    rt = runtime_mod.Runtime("x", clock=ManualClock())
    rt.seen(Link(3, "Alpha", token_hash("A" * 43)))
    assert rt._tasks == [] and rt._seen == {}


async def test_start_and_stop_close_the_pool(monkeypatch):
    pool = FakePool({db.LINKS_VERSION_SQL: 0, db.LINKS_ON_SQL: []})

    async def connect(_url):
        return pool
    rt = runtime_mod.Runtime("x", connect=connect)
    await rt.start()
    assert len(rt._tasks) == 2
    await rt.stop()
    assert pool.closed
