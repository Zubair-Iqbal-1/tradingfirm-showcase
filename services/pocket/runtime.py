"""
TradingFirm — PocketTrading's running state: the database pool (retried while missing, S32), the in-memory token set
(re-read when `pocket.links_version` moves, every 5 s), and the last-seen writes (at most once per 10 minutes a link).

One process (spec §2): `main.py` starts one Runtime and both apps read it.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field

import db
from tokens import Link, TokenSet

log = logging.getLogger("pocket.runtime")

DB_RETRY_S = 30.0
TOKENS_EVERY_S = 5.0
LAST_SEEN_EVERY_S = 600.0


@dataclass
class Runtime:
    database_url: str
    tokens: TokenSet = field(default_factory=TokenSet)
    pool: object = None
    db_error: str | None = "not connected yet"
    tokens_error: str | None = None
    connect: object = None                      # injected by tests; default db.create_pool
    clock: object = time.monotonic
    _seen: dict = field(default_factory=dict)
    _tasks: list = field(default_factory=list)

    async def start(self) -> None:
        await self.try_connect()
        self._tasks = [asyncio.create_task(self._db_loop(), name="pocket-db"),
                       asyncio.create_task(self._tokens_loop(), name="pocket-tokens")]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self.pool is not None:
            await self.pool.close()

    async def try_connect(self) -> bool:
        if self.pool is not None:
            return True
        if not self.database_url:
            self.db_error = "POCKET_DATABASE_URL is not set"
            return False
        try:
            self.pool = await (self.connect or db.create_pool)(self.database_url)
        except Exception as e:  # noqa: BLE001 — any failure to connect is the same state: degraded, tried again
            self.db_error = f"database not reachable ({type(e).__name__}); tried again every {DB_RETRY_S:g} s"
            log.warning("database not reachable (%s); tried again in %g s", type(e).__name__, DB_RETRY_S)
            return False
        self.db_error = None
        await self.refresh_tokens()
        return True

    async def refresh_tokens(self) -> None:
        """Re-read the links that are on when `links_version` moved. A failed read keeps the set as it was."""
        if self.pool is None:
            return
        try:
            version = await db.links_version(self.pool)
            if version == self.tokens.version:
                self.tokens_error = None
                return
            rows = await db.links_on(self.pool)
        except db.DB_FAILURES as e:
            self.tokens_error = f"links not re-read ({type(e).__name__}); the last set is kept"
            return
        except (TypeError, ValueError, KeyError) as e:
            # fix-list P21: the one `links_version` row missing (int(None)) or a row not in its shape — the loop goes
            # on and /health says it, so a link switched off meanwhile is seen as not re-read, never silent
            self.tokens_error = (f"links not re-read: pocket.links_version or pocket.links is not in its shape "
                                 f"({type(e).__name__}); the last set is kept")
            return
        self.tokens.replace([Link(r["id"], r["name"], bytes(r["token_sha256"])) for r in rows], version)
        self.tokens_error = None
        log.info("token set re-read: %d link(s) on, version %d", len(self.tokens), version)

    def seen(self, link: Link) -> None:
        """The guard's callback: one last-seen write per link per 10 minutes, in the background, never awaited."""
        now = self.clock()
        if self.pool is None or now - self._seen.get(link.id, -LAST_SEEN_EVERY_S) < LAST_SEEN_EVERY_S:
            return
        self._seen[link.id] = now
        task = asyncio.get_running_loop().create_task(self._touch(link))
        self._tasks.append(task)
        task.add_done_callback(lambda t: self._tasks.remove(t) if t in self._tasks else None)

    async def _touch(self, link: Link) -> None:
        try:
            await db.touch(self.pool, link.id)
        except db.DB_FAILURES as e:
            log.warning("last-seen of link %s not written (%s)", link.short, type(e).__name__)

    async def _db_loop(self) -> None:
        while True:
            await asyncio.sleep(DB_RETRY_S)
            if self.pool is None:
                await self.try_connect()

    async def _tokens_loop(self) -> None:
        while True:
            await asyncio.sleep(TOKENS_EVERY_S)
            try:
                await self.refresh_tokens()
            except Exception as e:  # noqa: BLE001 — P21: the token loop never ends; /health says what stopped a read
                self.tokens_error = f"links not re-read ({type(e).__name__}); the last set is kept"
                log.exception("the token set was not re-read")
