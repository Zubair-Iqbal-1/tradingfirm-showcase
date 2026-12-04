"""The notifications' SQL on Postgres 16 (mail 021 item 3; spec §8.3, §8.4, §9.2): an event and its sends in one
transaction, once by its key; sends only to links that are on and subscriptions made by the event's time; the claim
shared by two pools never twice; a stuck send failed, never resent; retention; /health's counts. The push service is
the RecordingSender (G7). Named to run before test_pocket_pg.py, whose last test checks every SQL text ran."""

import json
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest

import db
import events
import links
from push import WAIT, RecordingSender, Result
from push_hosts import Subscription
from tests.keys import AUTH_BYTES as AUTH
from tests.keys import POINT as P256DH
from tests.pg import conftest as pg

UTC = timezone.utc
URL = "https://pocket.example.org"
AT = datetime(2026, 11, 24, 15, 10, tzinfo=UTC)


def sub(n: int) -> Subscription:
    return Subscription(f"https://web.push.apple.com/e{n}", P256DH, AUTH)


def event(key="state:12", at=AT):
    return events.Event(key, at.date(), "state", at, {"kind": "state", "at": at.isoformat(), "state": "Falling now"})


async def two_links(admin, pool, made_at=AT - timedelta(hours=1)):
    """Alpha (on) with two subscriptions made before the event; Beta (off) with one left behind (written past the
    script, so the send query's own `links.state = 'on'` is what keeps it out)."""
    await links.make(admin, "Alpha", URL, new_token=lambda: "T" * 43)
    await links.make(admin, "Beta", URL, new_token=lambda: "U" * 43)
    ids = {r["name"]: r["id"] for r in await db.links_on(admin)}
    await links.off(admin, "Beta")
    a1 = await db.save_subscription(pool, ids["Alpha"], sub(1))
    a2 = await db.save_subscription(pool, ids["Alpha"], sub(2))
    await db.save_subscription(pool, ids["Beta"], sub(3))
    await admin.execute("UPDATE pocket.subscriptions SET made_at = $1", made_at)
    return a1, a2


class ByEndpoint(RecordingSender):
    """Answers by the subscription's address: the order of a claim's rows is Postgres's to choose."""

    def __init__(self, answers):
        super().__init__()
        self.by = answers

    async def send(self, subscription, payload, ttl=0, urgency="normal"):
        self.calls.append(subscription.endpoint)
        return self.by[subscription.endpoint]


async def test_an_event_and_its_sends_once_by_key_to_links_that_are_on(admin, pool):
    a1, a2 = await two_links(admin, pool)
    counters = events.Counters()
    assert await events.decide(pool, [event()], AT + timedelta(minutes=1), counters) == 1
    assert await events.decide(pool, [event()], AT + timedelta(minutes=2), counters) == 0       # a restart: nothing
    rows = await admin.fetch("SELECT subscription_id, state, attempts FROM pocket.sends ORDER BY subscription_id")
    assert [(r["subscription_id"], r["state"], r["attempts"]) for r in rows] == [(a1, "queued", 0), (a2, "queued", 0)]
    stored = await admin.fetchrow("SELECT late, body FROM pocket.events WHERE key = 'state:12'")
    assert stored["late"] is False and json.loads(stored["body"])["key"] == "state:12"    # jsonb read back as text


async def test_a_subscription_made_after_the_event_does_not_get_it(admin, pool):
    a1, a2 = await two_links(admin, pool)
    await admin.execute("UPDATE pocket.subscriptions SET made_at = $1 WHERE id = $2", AT + timedelta(minutes=5), a2)
    await events.decide(pool, [event()], AT + timedelta(minutes=30), events.Counters())
    assert [r["subscription_id"] for r in await admin.fetch("SELECT subscription_id FROM pocket.sends")] == [a1]


async def test_a_phone_that_sent_its_subscription_again_after_the_event_still_gets_it(admin, pool):
    """Mail 037: the market goes Falling now at 16:10 Berlin (15:10 UTC), the phone opens the app at 16:10:30 and sends
    its subscription again (mail 036 B2), the poller notices at 16:11. The row keeps its first time, so the send goes."""
    a1, a2 = await two_links(admin, pool)                                       # made 15:10 Berlin, an hour before
    alpha = (await db.links_on(admin))[0]["id"]
    assert await db.save_subscription(pool, alpha, sub(1)) == a1                  # the re-send, on the real clock
    assert await admin.fetchval("SELECT made_at FROM pocket.subscriptions WHERE id = $1", a1) == AT - timedelta(hours=1)
    await events.decide(pool, [event()], AT + timedelta(minutes=1), events.Counters())
    assert sorted(r["subscription_id"] for r in await admin.fetch("SELECT subscription_id FROM pocket.sends")) == [a1, a2]


async def test_two_senders_never_share_a_send(admin, pool):
    await two_links(admin, pool)
    await events.decide(pool, [event()], AT, events.Counters())
    other = await asyncpg.create_pool(pg.url("POCKET_PG_TEST_URL"), min_size=1, max_size=2)
    try:
        async with pool.acquire() as c1, other.acquire() as c2:
            t1, t2 = c1.transaction(), c2.transaction()
            await t1.start()
            await t2.start()
            got1 = await c1.fetch(db.CLAIM_SENDS_SQL, AT + timedelta(seconds=1), 1)
            got2 = await c2.fetch(db.CLAIM_SENDS_SQL, AT + timedelta(seconds=1), 5)       # skips the locked row
            await t1.commit()
            await t2.commit()
    finally:
        await other.close()
    assert len(got1) == 1 and len(got2) == 1
    assert got1[0]["subscription_id"] != got2[0]["subscription_id"]
    assert {r["state"] for r in await admin.fetch("SELECT state FROM pocket.sends")} == {"sending"}


async def test_the_send_states_follow_the_answers(admin, pool):
    a1, a2 = await two_links(admin, pool)
    await events.decide(pool, [event()], AT, events.Counters())
    sender = ByEndpoint({sub(1).endpoint: Result("sent", 201),
                         sub(2).endpoint: Result(WAIT, 503, words="the push service did not answer")})
    counters = events.Counters()
    assert await events.send_due(pool, sender, AT + timedelta(seconds=10), counters) == 1
    rows = {r["subscription_id"]: r for r in await admin.fetch("SELECT * FROM pocket.sends")}
    assert rows[a1]["state"] == "sent" and rows[a1]["sent_at"] is not None
    assert rows[a2]["state"] == "queued" and rows[a2]["attempts"] == 1
    assert rows[a2]["next_at"] == AT + timedelta(seconds=40) and rows[a2]["last_words"].startswith("the push")
    # not due yet: nothing is claimed
    assert await events.send_due(pool, RecordingSender(), AT + timedelta(seconds=20), counters) == 0
    # a 403 at the next try is failed at once; the counts say it
    await events.send_due(pool, RecordingSender([Result("failed", 403, words="refused (HTTP 403)")]),
                          AT + timedelta(seconds=41), counters)
    assert (await admin.fetchval("SELECT state FROM pocket.sends WHERE subscription_id = $1", a2)) == "failed"
    counts = await db.event_counts(pool, AT - timedelta(hours=1))
    assert counts == {"events": 1, "late": 0, "sent": 1, "failed": 1, "waiting": 0}


async def test_gone_deletes_the_subscription_and_its_sends(admin, pool):
    a1, a2 = await two_links(admin, pool)
    await events.decide(pool, [event()], AT, events.Counters())
    await events.send_due(pool, ByEndpoint({sub(1).endpoint: Result("gone", 410), sub(2).endpoint: Result("sent", 201)}),
                          AT, events.Counters())
    assert await admin.fetchval("SELECT count(*) FROM pocket.subscriptions WHERE id = $1", a1) == 0
    assert [r["subscription_id"] for r in await admin.fetch("SELECT subscription_id FROM pocket.sends")] == [a2]


async def test_a_stuck_send_is_failed_and_never_claimed_again(admin, pool):
    await two_links(admin, pool)
    await events.decide(pool, [event()], AT, events.Counters())
    claimed = await pool.fetch(db.CLAIM_SENDS_SQL, AT, 1)                    # claimed, then the process stops
    counters = events.Counters()
    await events.send_due(pool, RecordingSender(), AT + timedelta(minutes=3), counters)
    stuck = await admin.fetchrow("SELECT state, last_words FROM pocket.sends WHERE subscription_id = $1",
                                 claimed[0]["subscription_id"])
    assert (stuck["state"], stuck["last_words"]) == ("failed", "unknown: the service stopped during the send")
    assert counters.failed == 1 and counters.sent == 1                       # the other one went; the stuck one never


async def test_retention_drops_events_older_than_ninety_days_with_their_sends(admin, pool):
    old = AT - timedelta(days=91)
    await two_links(admin, pool, made_at=old - timedelta(days=1))
    await events.decide(pool, [event("state:1", old), event("state:2")], AT, events.Counters())
    assert await admin.fetchval("SELECT count(*) FROM pocket.sends") == 4
    await events.forget_old(pool, AT)
    assert [r["key"] for r in await admin.fetch("SELECT key FROM pocket.events")] == ["state:2"]
    assert {r["event_key"] for r in await admin.fetch("SELECT event_key FROM pocket.sends")} == {"state:2"}
    assert await admin.fetchval("SELECT count(*) FROM pocket.sends") == 2        # only state:2's two are left


@pytest.mark.parametrize("column,value", [("kind", "other"), ("state", "maybe"), ("attempts", 5)])
async def test_the_event_and_send_checks_refuse_bad_values(admin, pool, column, value):
    """Fix-list P29: every state CHECK of the two tables is proved on Postgres, not only read as text."""
    await two_links(admin, pool)
    await events.decide(pool, [event()], AT, events.Counters())
    sql = {"kind": "UPDATE pocket.events SET kind = $1",
           "state": "UPDATE pocket.sends SET state = $1",
           "attempts": "UPDATE pocket.sends SET attempts = $1"}[column]
    with pytest.raises(asyncpg.CheckViolationError):
        await admin.execute(sql, value)
