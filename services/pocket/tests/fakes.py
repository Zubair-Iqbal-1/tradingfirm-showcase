"""
Test doubles for PocketTrading's unit tests (no network, no database — G7).

`FakePool` keeps no rules of its own (S12: a stand-in may return rows, never re-implement a WHERE): each SQL text the
code sends is answered from `answers[sql]` (a value, a list of values used in order, or an exception to raise), and
every call is recorded in `calls` as (method, sql, args). The real SQL is run in tests/pg.
"""

import asyncio


class FakeConn:
    def __init__(self, pool):
        self.pool = pool

    def transaction(self):
        pool = self.pool

        class _Tx:
            async def __aenter__(self):
                pool.calls.append(("begin", None, ()))

            async def __aexit__(self, exc_type, exc, tb):
                pool.calls.append(("rollback" if exc_type else "commit", None, ()))
                return False
        return _Tx()

    async def fetchval(self, sql, *args):
        return await self.pool._answer("fetchval", sql, args)

    async def fetch(self, sql, *args):
        return await self.pool._answer("fetch", sql, args)

    async def fetchrow(self, sql, *args):
        return await self.pool._answer("fetchrow", sql, args)

    async def execute(self, sql, *args):
        return await self.pool._answer("execute", sql, args)

    async def close(self):
        self.pool.calls.append(("close", None, ()))


class FakePool:
    def __init__(self, answers=None, hang=False):
        self.answers = dict(answers or {})
        self.calls = []
        self.hang = hang
        self.closed = False

    async def _answer(self, method, sql, args):
        self.calls.append((method, sql, args))
        if self.hang:
            await asyncio.sleep(3600)
        if sql not in self.answers:
            return "DELETE 0" if method == "execute" else None
        value = self.answers[sql]
        if isinstance(value, list) and value and isinstance(value[0], _Seq):
            value = value[0].next()
        if isinstance(value, BaseException):
            raise value
        if isinstance(value, type) and issubclass(value, BaseException):
            raise value()
        return value

    def sent(self, sql) -> list:
        return [args for _m, s, args in self.calls if s == sql]

    def acquire(self):
        pool = self

        class _Acq:
            async def __aenter__(self):
                return FakeConn(pool)

            async def __aexit__(self, *exc):
                return False
        return _Acq()

    async def fetchval(self, sql, *args):
        return await self._answer("fetchval", sql, args)

    async def fetch(self, sql, *args):
        return await self._answer("fetch", sql, args)

    async def fetchrow(self, sql, *args):
        return await self._answer("fetchrow", sql, args)

    async def execute(self, sql, *args):
        return await self._answer("execute", sql, args)

    async def close(self):
        self.closed = True


class _Seq:
    """Answers used in order: `seq(a, b)` → first call a, then b, then b again."""

    def __init__(self, values):
        self.values = list(values)

    def next(self):
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


def seq(*values):
    return [_Seq(values)]
