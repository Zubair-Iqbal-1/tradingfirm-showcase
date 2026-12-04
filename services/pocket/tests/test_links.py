"""The links script (spec §5, R4): only the hash stored, the link printed once, off removes its subscriptions in one
transaction, every change bumps the version, the list never shows a token or a hash."""

import asyncpg
import pytest

import links
import tokens
from tests.fakes import FakeConn, FakePool

TOKEN = "T" * 42 + "t"
URL = "https://pocket.example.org"


def conn(answers=None):
    pool = FakePool(answers)
    return FakeConn(pool), pool


async def test_make_stores_only_the_hash():
    c, pool = conn()
    url = await links.make(c, "Alpha", URL, new_token=lambda: TOKEN)
    assert url == f"{URL}/k/{TOKEN}/"
    (name, digest), = pool.sent(links.MAKE_SQL)
    assert (name, digest) == ("Alpha", tokens.token_hash(TOKEN))
    assert TOKEN not in repr(pool.calls)
    assert [x[0] for x in pool.calls] == ["begin", "fetchval", "execute", "commit"]
    assert pool.sent(links.BUMP_SQL) == [()]


@pytest.mark.parametrize("public_url", ["", "http://mac.example", "pocket.example.org"])
async def test_make_refuses_without_an_https_address_and_writes_nothing(public_url):
    c, pool = conn()
    with pytest.raises(links.LinkError, match="https"):
        await links.make(c, "Alpha", public_url, new_token=lambda: TOKEN)
    assert pool.calls == []


@pytest.mark.parametrize("name", ["", " ", "x" * 41, "a\nb", None])
async def test_make_refuses_a_bad_name(name):
    c, pool = conn()
    with pytest.raises(links.LinkError, match="1 to 40"):
        await links.make(c, name, URL)
    assert pool.calls == []


async def test_make_a_second_link_with_the_same_name_says_so():
    c, pool = conn({links.MAKE_SQL: asyncpg.UniqueViolationError("dup")})
    with pytest.raises(links.LinkError, match="already exists"):
        await links.make(c, "Alpha", URL, new_token=lambda: TOKEN)
    assert pool.sent(links.BUMP_SQL) == []


async def test_off_deletes_subscriptions_in_one_step():
    c, pool = conn({links.OFF_SQL: 9, links.OFF_SUBSCRIPTIONS_SQL: "DELETE 2"})
    assert await links.off(c, "Alpha") == 2
    assert pool.sent(links.OFF_SUBSCRIPTIONS_SQL) == [(9,)]
    assert [x[0] for x in pool.calls] == ["begin", "fetchval", "execute", "execute", "commit"]
    assert pool.sent(links.BUMP_SQL) == [()]


async def test_off_of_a_link_that_is_not_on_says_so_and_changes_nothing():
    c, pool = conn({links.OFF_SQL: None})
    with pytest.raises(links.LinkError, match="is on"):
        await links.off(c, "Nobody")
    assert pool.sent(links.OFF_SUBSCRIPTIONS_SQL) == [] and pool.sent(links.BUMP_SQL) == []


async def test_on_bumps_the_version():
    c, pool = conn({links.ON_SQL: 9})
    await links.on(c, "Alpha")
    assert pool.sent(links.BUMP_SQL) == [()]


async def test_run_on_says_the_phone_sends_its_subscription_again():
    """Mail 036 B2: after `links on` the page's next start sends the phone's subscription again (static/app.js
    `resend`); nobody has to tap a bell that already shows on."""
    c, _pool = conn({links.ON_SQL: 9})

    async def connect():
        return c
    out = []
    assert await links.run(["on", "Alpha"], out=out.append, connect=connect) == 0
    assert out == ["Alpha is on again; its phone sends its subscription again when it next opens the app"]


async def test_list_never_shows_a_token_or_hash():
    from datetime import datetime, timezone
    rows = [{"name": "Alpha", "made_at": datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc), "last_seen_at": None,
             "state": "on"}]
    c, _pool = conn({links.LIST_SQL: rows})
    (line,) = await links.listing(c)
    assert line.startswith("Alpha") and "30.11.2026 09:00 UTC" in line and "never" in line and line.endswith("on")


async def test_run_prints_the_link_once_and_closes(monkeypatch):
    c, pool = conn()
    monkeypatch.setattr(links.settings, "pocket_public_url", URL)
    monkeypatch.setattr(links.tokens, "new_token", lambda: TOKEN)
    out = []

    async def connect():
        return c
    assert await links.run(["make", "Alpha"], out=out.append, connect=connect) == 0
    assert sum(TOKEN in line for line in out) == 1 and ("close", None, ()) in pool.calls


async def test_run_usage_and_refusals_are_words():
    out = []
    assert await links.run(["make"], out=out.append) == 2 and "usage" in out[0]
    c, _pool = conn({links.OFF_SQL: None})

    async def connect():
        return c
    out.clear()
    assert await links.run(["off", "Nobody"], out=out.append, connect=connect) == 1
    assert "is on" in out[0]
