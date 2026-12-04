"""PocketTrading's SQL on Postgres 16 (S12): migration 038 run twice, the roles reaching only their own schema, the
subscription upsert and its trim to five, the links script's transactions, and every SQL text run at least once."""

import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

import db
import links
import tokens
from push_hosts import Subscription
from tests.keys import AUTH_BYTES as AUTH
from tests.keys import POINT as P256DH
from tests.pg import conftest as pg

URL = "https://pocket.example.org"          # links.make needs https only; no real address


def sub(n: int) -> Subscription:
    return Subscription(f"https://web.push.apple.com/s{n}", P256DH, AUTH)


async def test_migration_038_ran_twice_cleanly(admin):
    tables = {r["table_name"] for r in await admin.fetch(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'pocket'")}
    assert tables == {"links", "links_version", "subscriptions", "events", "sends"}
    assert await admin.fetchval("SELECT count(*) FROM pocket.links_version") == 1


async def test_links_make_off_on_in_one_transaction(admin, pool):
    url = await links.make(admin, "Alpha", URL, new_token=lambda: "T" * 43)
    assert url == f"{URL}/k/{'T' * 43}/"
    row = await admin.fetchrow("SELECT name, state, token_sha256 FROM pocket.links")
    assert (row["name"], row["state"], bytes(row["token_sha256"])) == ("Alpha", "on", tokens.token_hash("T" * 43))
    assert await db.links_version(admin) == 1
    link_id = (await db.links_on(admin))[0]["id"]
    await db.save_subscription(pool, link_id, sub(1))
    assert await links.off(admin, "Alpha") == 1
    assert await admin.fetchval("SELECT count(*) FROM pocket.subscriptions") == 0
    assert await db.links_on(admin) == [] and await db.links_version(admin) == 2
    await links.on(admin, "Alpha")
    assert len(await db.links_on(admin)) == 1 and await db.links_version(admin) == 3
    assert any(line.startswith("Alpha") for line in await links.listing(admin))


async def test_a_second_link_with_the_same_name_is_refused(admin):
    await links.make(admin, "Alpha", URL, new_token=lambda: "T" * 43)
    with pytest.raises(links.LinkError, match="already exists"):
        await links.make(admin, "Alpha", URL, new_token=lambda: "U" * 43)
    assert await db.links_version(admin) == 1            # the refused one bumped nothing


async def test_subscription_upsert_and_trim_to_five(admin, pool):
    await links.make(admin, "Alpha", URL, new_token=lambda: "T" * 43)
    link_id = (await db.links_on(admin))[0]["id"]
    for n in range(1, 7):
        await db.save_subscription(pool, link_id, sub(n))
    kept = [r["endpoint"] for r in await db.subscriptions_of_link(pool, "Alpha")]
    assert len(kept) == 5 and sub(1).endpoint not in kept     # the oldest went
    await db.save_subscription(pool, link_id, sub(6))          # the same endpoint again: an update, not a sixth
    assert len(await db.subscriptions_of_link(pool, "Alpha")) == 5
    assert await db.delete_subscription(pool, link_id, sub(6).endpoint) == 1
    assert await db.delete_subscription(pool, link_id + 99, sub(5).endpoint) == 0   # never under another link


async def test_a_phone_sent_again_keeps_its_first_time_and_a_new_link_or_a_deleted_row_makes_it_new(admin, pool):
    """Mail 037: the page sends its subscription at every start (mail 036 B2). Under the same link the row keeps its
    first `made_at` and takes the new keys; moved to another link, or saved again after a delete, it is made now."""
    await links.make(admin, "Alpha", URL, new_token=lambda: "T" * 43)
    await links.make(admin, "Beta", URL, new_token=lambda: "U" * 43)
    ids = {r["name"]: r["id"] for r in await db.links_on(admin)}
    row = await db.save_subscription(pool, ids["Alpha"], sub(1))
    old = datetime.now(timezone.utc) - timedelta(days=3)
    await admin.execute("UPDATE pocket.subscriptions SET made_at = $1 WHERE id = $2", old, row)
    renewed = Subscription(sub(1).endpoint, P256DH, b"\x03" * 16)
    assert await db.save_subscription(pool, ids["Alpha"], renewed) == row
    got = await admin.fetchrow("SELECT made_at, auth FROM pocket.subscriptions WHERE id = $1", row)
    assert (got["made_at"], bytes(got["auth"])) == (old, b"\x03" * 16)          # first time kept, keys new
    await db.save_subscription(pool, ids["Beta"], renewed)                        # the same phone under another link
    got = await admin.fetchrow("SELECT link_id, made_at FROM pocket.subscriptions WHERE id = $1", row)
    assert got["link_id"] == ids["Beta"] and got["made_at"] > old + timedelta(days=2)
    assert await db.delete_subscription(pool, ids["Beta"], sub(1).endpoint) == 1  # the bell tapped off
    await admin.execute("UPDATE pocket.subscriptions SET made_at = $1", old)
    back = await db.save_subscription(pool, ids["Beta"], sub(1))
    assert await admin.fetchval("SELECT made_at FROM pocket.subscriptions WHERE id = $1", back) > old + timedelta(days=2)


async def test_links_off_then_on_and_the_first_start_brings_the_row_back(admin, pool):
    """Mail 036 B2: `links off` deletes the link's rows while the phone keeps its subscription; after `links on` the
    page's start sends it again (static/app.js `resend`) and the row is back, made now — never an old time."""
    await links.make(admin, "Alpha", URL, new_token=lambda: "T" * 43)
    link_id = (await db.links_on(admin))[0]["id"]
    await db.save_subscription(pool, link_id, sub(1))
    assert await links.off(admin, "Alpha") == 1 and await db.subscriptions_of_link(pool, "Alpha") == []
    await links.on(admin, "Alpha")
    before = datetime.now(timezone.utc) - timedelta(seconds=5)
    await db.save_subscription(pool, link_id, sub(1))                            # the first start after `links on`
    rows = await db.subscriptions_of_link(pool, "Alpha")
    assert [r["endpoint"] for r in rows] == [sub(1).endpoint]
    assert await admin.fetchval("SELECT made_at FROM pocket.subscriptions") >= before


async def test_gone_and_ok_marks_and_counts(admin, pool):
    await links.make(admin, "Alpha", URL, new_token=lambda: "T" * 43)
    link_id = (await db.links_on(admin))[0]["id"]
    sid = await db.save_subscription(pool, link_id, sub(1))
    await db.mark_ok(pool, sid)
    assert await admin.fetchval("SELECT last_ok_at IS NOT NULL FROM pocket.subscriptions WHERE id = $1", sid)
    await db.touch(pool, link_id)
    assert await db.counts(pool) == {"linksOn": 1, "linksOff": 0, "subscriptions": 1}
    await db.delete_gone(pool, sid)
    assert (await db.counts(pool))["subscriptions"] == 0


@pytest.mark.parametrize("column,value", [("state", "maybe"), ("name", ""), ("token_sha256", b"short")])
async def test_links_checks_refuse_bad_values(admin, column, value):
    values = {"name": "Alpha", "token_sha256": tokens.token_hash("T" * 43), "state": "on", column: value}
    with pytest.raises(asyncpg.CheckViolationError):
        await admin.execute("INSERT INTO pocket.links (name, token_sha256, state) VALUES ($1, $2, $3)",
                            values["name"], values["token_sha256"], values["state"])


async def _as(url: str, role: str, password: str):
    parts = urlsplit(url)
    netloc = f"{role}:{password}@{parts.hostname}" + (f":{parts.port}" if parts.port else "")
    return await asyncpg.connect(urlunsplit((parts.scheme, netloc, parts.path, "", "")))


@pytest.mark.parametrize("role,url_name,reaches", [
    ("pocket_app", "POCKET_PG_TEST_URL", True), ("pocket_dev", "POCKET_PG_TEST_URL", False),
    ("pocket_dev", "POCKET_PG_TEST_DEV_URL", True), ("pocket_app", "POCKET_PG_TEST_DEV_URL", False)])
async def test_role_reaches_only_pocket(role, url_name, reaches):
    """Spec §9.4: each role uses schema `pocket` of its own database only; nothing else anywhere."""
    url = pg.url(url_name)
    password = secrets.token_hex(16)                              # a throwaway role password in a throwaway server
    admin = await asyncpg.connect(url)
    try:
        await admin.execute(f"ALTER ROLE {role} LOGIN PASSWORD '{password}'")
        await admin.execute("CREATE SCHEMA IF NOT EXISTS scanner")
        await admin.execute("CREATE TABLE IF NOT EXISTS scanner.runs (id int)")
        await admin.execute("CREATE TABLE IF NOT EXISTS public.other (id int)")
    finally:
        await admin.close()
    conn = await _as(url, role, password)
    try:
        if reaches:
            assert await conn.fetchval("SELECT count(*) FROM pocket.links") >= 0
            await conn.execute("UPDATE pocket.links_version SET n = n")
        else:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.fetchval("SELECT count(*) FROM pocket.links")
        for sql in ("SELECT count(*) FROM scanner.runs", "SELECT count(*) FROM public.other",
                    "CREATE TABLE public.mine (id int)", "CREATE SCHEMA mine"):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(sql)
    finally:
        await conn.close()


def test_zz_every_sql_text_ran():
    """TA14: every SQL constant the service sends ran on Postgres in this suite (run last by name)."""
    assert sorted(set(pg.SQL_TEXTS) - pg.RAN) == []
