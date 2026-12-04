"""
tests/pg — PocketTrading's SQL on a real, throwaway Postgres 16 (S12): CI's `pocket_pg_check` job, or
scripts/pgcheck-pocket.sh in the pg-check image. Two databases, both with migration 038 applied twice:
`pocket_pg_check` (grants to `pocket_app`) and `pocket_pg_check_dev` (a name ending in `_dev`: grants to `pocket_dev`).

The guard refuses anything but a throwaway: the URLs must name exactly those two databases, and never a shared host
(the Mac's Postgres on 127.0.0.1 / localhost, compose's `postgres`, `tf-postgres`), so these tests can never touch
tradingfirm or tradingfirm_dev.
"""

import os
from urllib.parse import urlsplit

import asyncpg
import pytest

import db
import links

DBS = {"POCKET_PG_TEST_URL": "pocket_pg_check", "POCKET_PG_TEST_DEV_URL": "pocket_pg_check_dev"}
SHARED_HOSTS = {"127.0.0.1", "localhost", "::1", "postgres", "tf-postgres", "host.docker.internal"}
#: Every SQL text the service sends, each must run in tests/pg at least once (TA14's rule).
SQL_TEXTS = {f"{m.__name__}.{k}": v for m in (db, links) for k, v in vars(m).items()
             if k.endswith("_SQL") and isinstance(v, str)}
RAN: set = set()


def url(name: str) -> str:
    value = os.environ.get(name, "")
    parts = urlsplit(value)
    if not value or parts.path.lstrip("/") != DBS[name] or (parts.hostname or "") in SHARED_HOSTS:
        pytest.fail(f"{name} must name the throwaway database {DBS[name]} on a throwaway host (got none or another)")
    return value


class Recording:
    """A connection proxy that notes every SQL text it is sent."""

    def __init__(self, inner):
        self.inner = inner

    def _note(self, sql):
        for key, text in SQL_TEXTS.items():
            if sql == text:
                RAN.add(key)

    async def fetchval(self, sql, *a):
        self._note(sql)
        return await self.inner.fetchval(sql, *a)

    async def fetch(self, sql, *a):
        self._note(sql)
        return await self.inner.fetch(sql, *a)

    async def fetchrow(self, sql, *a):
        self._note(sql)
        return await self.inner.fetchrow(sql, *a)

    async def execute(self, sql, *a):
        self._note(sql)
        return await self.inner.execute(sql, *a)

    def transaction(self):
        return self.inner.transaction()

    def acquire(self):
        outer = self

        class _Acq:
            async def __aenter__(self):
                self.cm = outer.inner.acquire()
                return Recording(await self.cm.__aenter__())

            async def __aexit__(self, *exc):
                return await self.cm.__aexit__(*exc)
        return _Acq()


@pytest.fixture
async def admin():
    conn = await asyncpg.connect(url("POCKET_PG_TEST_URL"))
    await conn.execute("TRUNCATE pocket.sends, pocket.events, pocket.subscriptions, pocket.links RESTART IDENTITY CASCADE")
    await conn.execute("UPDATE pocket.links_version SET n = 0")
    yield Recording(conn)
    await conn.close()


@pytest.fixture
async def pool():
    p = await asyncpg.create_pool(url("POCKET_PG_TEST_URL"), min_size=1, max_size=2)
    yield Recording(p)
    await p.close()
