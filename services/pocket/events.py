"""
TradingFirm — the notifications (spec docs/specs/pocket-trading.md §8; brief §2.5, R6, R6a; mail 021 item 3).

Four kinds of event, one notification each, never grouped (mail 021):
  - `state:<check id>`          the market state changes into Crash, Falling now, Recovering or Choppy (or a name outside
                                the six: "Market state: <name>"); Normal and Calm send nothing;
  - `winners:<session>:first`   the day's first winners, once the morning asks step has ended with at least one go;
  - `winner:<session>:<ticker>` a later winner (a scan rerun, a later run, a manual ask); "Again" cards send nothing;
  - `fall:<session>`            the fall-day list ran with at least one stock.
`day_events` is pure: it builds the list from the same typed reads and rules the page uses (feed.Parts, market,
winners, fall). `decide` stores each new key in `pocket.events` with one `pocket.sends` row per subscription of a link
that is on and existed at the event's time — in one transaction, `ON CONFLICT DO NOTHING` — so a restart sends nothing
twice. A source that was not read gives no event (pre-review 1). Only today's events are sent (R6a): an earlier day's,
or Friday's on a Saturday, never. One noticed more than 10 minutes after its time is still sent, once, starting "Late:"
with its real time (R6a).

`Sender` loop (§8.4): claims due sends (`FOR UPDATE SKIP LOCKED`), sends, writes the answer; at most 4 attempts; a send
still `sending` 2 minutes after its claim is `failed`, never sent again (at most once). Retention: events older than 90
days go, with their sends.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import days
import db
import fall
import market
import winners
from push import FAILED, GONE, SENT, TTL_S, WAIT
from push_hosts import Subscription
from sources import Unread

log = logging.getLogger("pocket.events")

LATE_AFTER = timedelta(minutes=10)
#: Ticker lists in one notification: at most 12, then "+N more" (Apple's 4 KB payload).
NAMES_MAX = 12
MAX_ATTEMPTS = 4
#: The waits after a "wait" answer by attempt (S2): +30 s, +2 min, +10 min; a Retry-After (≤ 10 min) wins.
RETRY_S = (30, 120, 600)
STUCK_AFTER = timedelta(minutes=2)
KEEP_DAYS = 90
CLAIM_BATCH = 50
WORDS_MAX = 300


@dataclass(frozen=True)
class Event:
    key: str
    session: date
    kind: str                     # state | winners | winner | fall
    at: datetime
    body: dict                    # the payload's own fields (kind, at, open, state | names, more)


def _iso(at: datetime) -> str:
    return at.isoformat()


def _names(tickers: list[str]) -> dict:
    return {"names": tickers[:NAMES_MAX], "more": max(0, len(tickers) - NAMES_MAX)}


def eligible_sessions(now: datetime) -> tuple[date | None, date]:
    """(the session whose day events may be sent now, the session whose night rows may be sent now). The first is today's
    New York date when it is a session, else None (a weekend or a holiday sends nothing of the day before); the second
    is the session after the session of now — tonight's night rows lead into it (D13)."""
    today = days.ny_date(now)
    return (today if days.is_session(today) else None), days.following(days.session_of(now))


def day_events(day: date, parts, now: datetime) -> list[Event]:
    """Every event of the session of now that its reads show. Pure; unread parts give nothing."""
    today, tonight = eligible_sessions(now)
    out: list[Event] = []
    if not isinstance(parts.market, Unread):
        rows, before = parts.market
        for r in market.change_rows(day, rows, before, live=True):
            if r.state in market.ALERT_STATES or r.state not in market.STATES:
                session = market.owner(r.slot_at) if r.kind == market.NIGHT else days.session_of(r.slot_at)
                if session in (today, tonight) and session is not None:
                    out.append(Event(f"state:{r.id}", session, "state", r.slot_at,
                                     {"kind": "state", "at": _iso(r.slot_at), "open": _iso(days.bounds(session)[0]),
                                      "state": r.state, "known": r.state in market.STATES}))
    if day != today:
        return out
    opened = _iso(days.bounds(day)[0])
    if not isinstance(parts.winners, Unread):
        runs, asks, chain = parts.winners
        cards = winners.cards(asks, chain)
        step = chain.asks
        first = [c.ask.ticker for c in cards if c.tag is None]
        if step is not None and step.final and first:
            at = step.finished_at or step.updated_at or max(c.ask.started_at for c in cards if c.tag is None)
            out.append(Event(f"winners:{day.isoformat()}:first", day, "winners", at,
                             {"kind": "winners", "at": _iso(at), "open": opened, **_names(first)}))
        for c in cards:
            if c.tag in ("rerun", "asked"):
                at = c.tag_at or c.ask.started_at
                out.append(Event(f"winner:{day.isoformat()}:{c.ask.ticker}", day, "winner", at,
                                 {"kind": "winner", "at": _iso(at), "open": opened, **_names([c.ask.ticker])}))
    if not isinstance(parts.fall, Unread):
        try:
            s = fall.section(day, parts.fall, live=True, now=now)
        except market.BadAnswer:
            s = None
        if s is not None and s.status == "ok" and s.ran_at is not None:
            out.append(Event(f"fall:{day.isoformat()}", day, "fall", s.ran_at,
                             {"kind": "fall", "at": _iso(s.ran_at), "open": opened,
                              **_names([t.ticker for t in s.trades])}))
    return out


def payload(event: Event, noticed: datetime) -> dict:
    """What a phone receives (≤ 4 KB): the event's own fields, its key (the notification's tag, fix-list P14) and
    whether it is late. The text is written on the phone from these (R7: its own time zone)."""
    return {"v": 1, "key": event.key, "late": noticed - event.at > LATE_AFTER, "url": "./", **event.body}


# ── deciding, once ──────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Counters:
    """In memory, for /health (the database holds the rows; these say what this process did)."""
    decided: int = 0
    late: int = 0
    late_max_minutes: int = 0
    sent: int = 0
    failed: int = 0
    gone: int = 0
    last_failed_at: datetime | None = None
    last_error: str | None = None


async def decide(pool, events: list[Event], noticed: datetime, counters: Counters) -> int:
    """Store each new event and queue its sends, one transaction per event. Returns how many were new."""
    new = 0
    for e in events:
        body = payload(e, noticed)
        async with pool.acquire() as conn:
            async with conn.transaction():
                key = await conn.fetchval(db.INSERT_EVENT_SQL, e.key, e.session, e.kind, e.at, noticed, body["late"],
                                          json.dumps(body, separators=(",", ":")))
                if key is None:
                    continue
                await conn.execute(db.QUEUE_SENDS_SQL, e.key, e.at, noticed)
        new += 1
        counters.decided += 1
        if body["late"]:
            counters.late += 1
            counters.late_max_minutes = max(counters.late_max_minutes, int((noticed - e.at).total_seconds() // 60))
        log.info("event %s (%s)%s", e.key, e.kind, " late" if body["late"] else "")
    return new


class Notifier:
    """The poller's `on_built`: today's events decided after each build. Off (`POCKET_EVENTS_ENABLED=false`, the twin)
    it decides nothing; a database that does not answer decides nothing either and is said on /health."""

    def __init__(self, runtime, enabled: bool, counters: Counters):
        self.runtime, self.enabled, self.counters = runtime, enabled, counters
        self.last_error: str | None = None

    async def __call__(self, day: date, parts, now: datetime) -> None:
        if not self.enabled:
            return
        if self.runtime.pool is None:
            self.last_error = "events not decided: no database"
            return
        try:
            await decide(self.runtime.pool, day_events(day, parts, now), now, self.counters)
            self.last_error = None
        except db.DB_FAILURES as e:
            self.last_error = f"events not decided ({type(e).__name__}); tried again at the next poll"
            log.warning("events not decided (%s)", type(e).__name__)


# ── sending ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _body(value) -> dict:
    """A jsonb column as asyncpg gives it on a pool with no codec: text (agent-system §10, the jsonb readers rule)."""
    return json.loads(value) if isinstance(value, (str, bytes)) else dict(value)


def _words(text: str) -> str:
    return (text or "")[:WORDS_MAX]


async def send_due(pool, sender, now: datetime, counters: Counters) -> int:
    """One pass: stuck sends failed, due sends claimed and sent, each answer written. Returns the number sent."""
    stuck = await pool.fetch(db.STUCK_SENDS_SQL, now - STUCK_AFTER, "unknown: the service stopped during the send")
    for _ in stuck:
        counters.failed += 1
        counters.last_failed_at = now
    claimed = await pool.fetch(db.CLAIM_SENDS_SQL, now, CLAIM_BATCH)
    sent = 0
    for row in claimed:
        sub = Subscription(row["endpoint"], bytes(row["p256dh"]), bytes(row["auth"]))
        data = _body(row["body"])
        urgency = "high" if data.get("kind") == "state" else "normal"
        try:
            result = await sender.send(sub, data, TTL_S, urgency)
        except Exception as e:  # noqa: BLE001 — one send's surprise is that row's `failed`, said by its kind
            await pool.execute(db.SEND_FAILED_SQL, row["event_key"], row["subscription_id"],
                               _words(f"failed: {type(e).__name__}"))
            counters.failed += 1
            counters.last_failed_at = now
            log.warning("send %s failed (%s)", row["event_key"], type(e).__name__)
            continue
        key, sid = row["event_key"], row["subscription_id"]
        if result.status == SENT:
            await pool.execute(db.SEND_SENT_SQL, key, sid, now)
            await pool.execute(db.MARK_OK_SQL, sid)
            counters.sent += 1
            sent += 1
        elif result.status == GONE:
            await pool.execute(db.DELETE_GONE_SQL, sid)       # its sends go with it (ON DELETE CASCADE)
            counters.gone += 1
            log.info("subscription %d is gone (%s)", sid, result.http)
        elif result.status == WAIT and row["attempts"] < MAX_ATTEMPTS:
            wait = result.retry_after or RETRY_S[min(row["attempts"], len(RETRY_S)) - 1]
            await pool.execute(db.SEND_RETRY_SQL, key, sid, now + timedelta(seconds=wait), _words(result.words))
        else:
            words = result.words if result.status == FAILED else f"gave up after {MAX_ATTEMPTS} tries: {result.words}"
            await pool.execute(db.SEND_FAILED_SQL, key, sid, _words(words))
            counters.failed += 1
            counters.last_failed_at = now
            log.warning("send %s failed: %s", key, _words(words))
    return sent


async def forget_old(pool, now: datetime) -> None:
    """Retention (§9.2): events older than 90 days go, their sends with them. The bound is computed here, never in SQL."""
    await pool.execute(db.FORGET_EVENTS_SQL, now - timedelta(days=KEEP_DAYS))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def sender_loop(runtime, sender, counters: Counters, now=utc_now, every_s: float = 10.0) -> None:
    """The one sender (S9): a pass every 10 s, retention once an hour. Never ends on an error; it is said on /health."""
    last_forget = None
    while True:
        try:
            if runtime.pool is not None:
                at = now()
                await send_due(runtime.pool, sender, at, counters)
                if last_forget is None or at - last_forget >= timedelta(hours=1):
                    await forget_old(runtime.pool, at)
                    last_forget = at
                counters.last_error = None
        except db.DB_FAILURES as e:
            counters.last_error = f"sends not read ({type(e).__name__})"
            log.warning("the sender's pass did not run (%s)", type(e).__name__)
        except Exception as e:  # noqa: BLE001 — the loop must outlive a surprise; /health says it
            counters.last_error = f"the sender's pass failed ({type(e).__name__})"
            log.exception("the sender's pass failed")
        await asyncio.sleep(every_s)
