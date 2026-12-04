"""
TradingFirm — PocketTrading's database reads and writes (schema `pocket` only; spec docs/specs/pocket-trading.md §9).

The service connects as `pocket_app` (prod) or `pocket_dev` (the twin), a role that can use and write schema `pocket`
and nothing else (§9.4). Every statement here is one SQL text named by a constant, so tests/pg can check each one ran.
"""

import hashlib

import asyncpg

#: Every statement's own time limit (S25: /health answers within 2 s whatever the database does).
STATEMENT_TIMEOUT_MS = 1000
CONNECT_TIMEOUT_S = 3.0
#: At most this many subscriptions a link: a newer one replaces the oldest (spec §6).
SUBSCRIPTIONS_PER_LINK = 5

DB_FAILURES = (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError)

LINKS_VERSION_SQL = "SELECT n FROM pocket.links_version WHERE one"
LINKS_ON_SQL = "SELECT id, name, token_sha256 FROM pocket.links WHERE state = 'on' ORDER BY id"
TOUCH_SQL = "UPDATE pocket.links SET last_seen_at = now() WHERE id = $1"
#: Mail 037: the same phone sent again under the same link keeps its first `made_at` (its keys are updated), because the
#: page sends its subscription at every start (mail 036 B2) and an event is sent only to subscriptions made before its
#: time (QUEUE_SENDS_SQL); moved to another link it is made now. A deleted row (`links off`, the bell off) comes back new.
UPSERT_SUBSCRIPTION_SQL = """
INSERT INTO pocket.subscriptions (link_id, endpoint, endpoint_sha256, p256dh, auth)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (endpoint_sha256) DO UPDATE
   SET link_id = EXCLUDED.link_id, endpoint = EXCLUDED.endpoint, p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth,
       made_at = CASE WHEN pocket.subscriptions.link_id = EXCLUDED.link_id THEN pocket.subscriptions.made_at
                      ELSE now() END
RETURNING id
"""
TRIM_SUBSCRIPTIONS_SQL = """
DELETE FROM pocket.subscriptions
 WHERE link_id = $1
   AND id NOT IN (SELECT id FROM pocket.subscriptions WHERE link_id = $1 ORDER BY made_at DESC, id DESC LIMIT $2)
"""
DELETE_SUBSCRIPTION_SQL = "DELETE FROM pocket.subscriptions WHERE link_id = $1 AND endpoint_sha256 = $2"
SUBSCRIPTIONS_OF_LINK_SQL = """
SELECT s.id, s.endpoint, s.p256dh, s.auth FROM pocket.subscriptions s
  JOIN pocket.links l ON l.id = s.link_id
 WHERE l.name = $1 AND l.state = 'on' ORDER BY s.id
"""
DELETE_GONE_SQL = "DELETE FROM pocket.subscriptions WHERE id = $1"
MARK_OK_SQL = "UPDATE pocket.subscriptions SET last_ok_at = now() WHERE id = $1"
#: Events and sends (spec §8.3, §8.4; events.py). An event is stored once by its key; its sends go to the subscriptions of
#: links that are on and that existed at the event's time — in the same transaction as the event (events.decide).
INSERT_EVENT_SQL = """
INSERT INTO pocket.events (key, session, kind, at, noticed_at, late, body)
VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
ON CONFLICT (key) DO NOTHING
RETURNING key
"""
QUEUE_SENDS_SQL = """
INSERT INTO pocket.sends (event_key, subscription_id, next_at)
SELECT $1, s.id, $3 FROM pocket.subscriptions s JOIN pocket.links l ON l.id = s.link_id
 WHERE l.state = 'on' AND s.made_at <= $2
ON CONFLICT DO NOTHING
"""
#: Claim before send (S9): due sends of links that are on, taken by one sender only, `sending` from now.
CLAIM_SENDS_SQL = """
WITH due AS (
    SELECT s.event_key, s.subscription_id FROM pocket.sends s
      JOIN pocket.subscriptions sub ON sub.id = s.subscription_id
      JOIN pocket.links l ON l.id = sub.link_id
     WHERE s.state = 'queued' AND s.next_at <= $1 AND l.state = 'on' AND s.attempts < 4
     ORDER BY s.next_at, s.event_key, s.subscription_id
     LIMIT $2
       FOR UPDATE OF s SKIP LOCKED)
UPDATE pocket.sends t SET state = 'sending', claimed_at = $1, attempts = t.attempts + 1
  FROM due, pocket.subscriptions sub, pocket.events e
 WHERE t.event_key = due.event_key AND t.subscription_id = due.subscription_id
   AND sub.id = t.subscription_id AND e.key = t.event_key
RETURNING t.event_key, t.subscription_id, t.attempts, sub.endpoint, sub.p256dh, sub.auth, e.body
"""
SEND_SENT_SQL = """
UPDATE pocket.sends SET state = 'sent', sent_at = $3, last_words = NULL
 WHERE event_key = $1 AND subscription_id = $2 AND state = 'sending'
"""
SEND_RETRY_SQL = """
UPDATE pocket.sends SET state = 'queued', next_at = $3, last_words = $4
 WHERE event_key = $1 AND subscription_id = $2 AND state = 'sending'
"""
SEND_FAILED_SQL = """
UPDATE pocket.sends SET state = 'failed', last_words = $3
 WHERE event_key = $1 AND subscription_id = $2 AND state = 'sending'
"""
#: At most once: a send still `sending` past its bound (a stop between the push service's answer and our write) fails.
STUCK_SENDS_SQL = """
UPDATE pocket.sends SET state = 'failed', last_words = $2
 WHERE state = 'sending' AND claimed_at < $1
RETURNING event_key, subscription_id
"""
FORGET_EVENTS_SQL = "DELETE FROM pocket.events WHERE at < $1"
#: /health's notification counts since `$1` (the start of today, New York), and the newest failed send.
EVENT_COUNTS_SQL = """
SELECT (SELECT count(*) FROM pocket.events WHERE noticed_at >= $1)               AS events,
       (SELECT count(*) FROM pocket.events WHERE noticed_at >= $1 AND late)      AS late,
       (SELECT count(*) FROM pocket.sends s JOIN pocket.events e ON e.key = s.event_key
         WHERE e.noticed_at >= $1 AND s.state = 'sent')                           AS sent,
       (SELECT count(*) FROM pocket.sends s JOIN pocket.events e ON e.key = s.event_key
         WHERE e.noticed_at >= $1 AND s.state = 'failed')                         AS failed,
       (SELECT count(*) FROM pocket.sends WHERE state IN ('queued', 'sending'))  AS waiting
"""
COUNTS_SQL = """
SELECT (SELECT count(*) FROM pocket.links WHERE state = 'on')  AS links_on,
       (SELECT count(*) FROM pocket.links WHERE state = 'off') AS links_off,
       (SELECT count(*) FROM pocket.subscriptions)              AS subscriptions
"""


def dsn(url: str) -> str:
    """The repo's SQLAlchemy-style `postgresql+asyncpg://` becomes asyncpg's `postgresql://`."""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def endpoint_hash(endpoint: str) -> bytes:
    return hashlib.sha256(endpoint.encode("utf-8")).digest()


async def create_pool(url: str):
    return await asyncpg.create_pool(dsn(url), min_size=1, max_size=4, timeout=CONNECT_TIMEOUT_S,
                                     command_timeout=STATEMENT_TIMEOUT_MS / 1000,
                                     server_settings={"statement_timeout": str(STATEMENT_TIMEOUT_MS),
                                                      "application_name": "pocket"})


async def links_version(pool) -> int:
    return int(await pool.fetchval(LINKS_VERSION_SQL))


async def links_on(pool) -> list:
    return list(await pool.fetch(LINKS_ON_SQL))


async def touch(pool, link_id: int) -> None:
    await pool.execute(TOUCH_SQL, link_id)


async def save_subscription(pool, link_id: int, sub) -> int:
    """Upsert one subscription under its link, then keep that link's newest SUBSCRIPTIONS_PER_LINK — one transaction."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            sid = await conn.fetchval(UPSERT_SUBSCRIPTION_SQL, link_id, sub.endpoint, endpoint_hash(sub.endpoint),
                                      sub.p256dh, sub.auth)
            await conn.execute(TRIM_SUBSCRIPTIONS_SQL, link_id, SUBSCRIPTIONS_PER_LINK)
    return int(sid)


async def delete_subscription(pool, link_id: int, endpoint: str) -> int:
    status = await pool.execute(DELETE_SUBSCRIPTION_SQL, link_id, endpoint_hash(endpoint))
    return int(status.split()[-1]) if status else 0


async def subscriptions_of_link(pool, name: str) -> list:
    return list(await pool.fetch(SUBSCRIPTIONS_OF_LINK_SQL, name))


async def delete_gone(pool, subscription_id: int) -> None:
    await pool.execute(DELETE_GONE_SQL, subscription_id)


async def mark_ok(pool, subscription_id: int) -> None:
    await pool.execute(MARK_OK_SQL, subscription_id)


async def event_counts(pool, since) -> dict:
    row = await pool.fetchrow(EVENT_COUNTS_SQL, since)
    return {k: int(row[k]) for k in ("events", "late", "sent", "failed", "waiting")}


async def counts(pool) -> dict:
    row = await pool.fetchrow(COUNTS_SQL)
    return {"linksOn": int(row["links_on"]), "linksOff": int(row["links_off"]),
            "subscriptions": int(row["subscriptions"])}
