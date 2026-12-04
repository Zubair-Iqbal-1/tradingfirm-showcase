"""The notifications (mail 021 item 3; brief §2.5, R6, R6a): which events a day's reads give, each once by its key, the
"Late:" rule at 10 minutes, only today, nothing from an unread source, and the sender's answers and bounds. The
database is a FakePool (the real SQL runs in tests/pg); the push service is the RecordingSender (G7)."""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

import db
import events
import feed
from push import FAILED, GONE, SENT, WAIT, RecordingSender, Result
from sources import Sources, Unread
from tests import answers as A
from tests.fakes import FakePool, seq
from tests.keys import AUTH_BYTES, POINT
from tests.test_feed import winners_day

UTC = timezone.utc
TUE_EVENING = datetime(2026, 11, 24, 23, 0, tzinfo=UTC)          # Tue 18:00 New York: today is still Tue 24.11


async def parts_of(services, day=A.TUE):
    src = Sources({"regime": "http://r.test", "scanner": "http://s.test"}, transport=A.transport(services))
    return await feed.read_parts(src, day)


async def test_a_day_gives_its_state_changes_first_winners_and_fall_day_list():
    evs = events.day_events(A.TUE, await parts_of(winners_day()), TUE_EVENING)
    assert [(e.key, e.kind) for e in evs] == [
        ("state:11", "state"), ("state:12", "state"), ("state:14", "state"),
        ("winners:2026-11-24:first", "winners"), ("fall:2026-11-24", "fall")]
    first = evs[3]
    assert first.body["names"] == ["TSTA", "TSTB"] and first.at == datetime(2026, 11, 24, 13, 33, tzinfo=UTC)
    assert evs[4].body["names"] == ["TSTD", "TSTE"]
    assert evs[0].body == {"kind": "state", "at": A.at(A.TUE, 13, 0), "open": A.at(A.TUE, 14, 30),
                           "state": "Choppy", "known": True}


async def test_normal_and_calm_send_nothing_and_an_unknown_name_is_sent_as_it_is():
    s = winners_day()
    s.set("/regime/day", A.regime_day(A.TUE, checks=[
        A.check(1, "market", A.at(A.TUE, 14, 31), "Falling now"), A.check(2, "market", A.at(A.TUE, 15, 0), "Normal"),
        A.check(3, "market", A.at(A.TUE, 16, 0), "Calm"), A.check(4, "market", A.at(A.TUE, 17, 0), "Panic")]),
        session="2026-11-24")
    evs = [e for e in events.day_events(A.TUE, await parts_of(s), TUE_EVENING) if e.kind == "state"]
    assert [(e.key, e.body["state"], e.body["known"]) for e in evs] == [
        ("state:1", "Falling now", True), ("state:4", "Panic", False)]


async def test_a_manual_press_with_no_slot_is_notified_at_its_check_time():
    """Reviewer B1: a manual row (`slotAt` null) never blanks the section; it is an event like any other change."""
    s = winners_day()
    s.set("/regime/day", A.regime_day(A.TUE, checks=[
        A.check(11, "market", A.at(A.TUE, 15, 0), "Normal"),
        A.check(20, "manual", None, "Choppy", checkedAt=A.at(A.TUE, 16, 0))]), session="2026-11-24")
    evs = [e for e in events.day_events(A.TUE, await parts_of(s), TUE_EVENING) if e.kind == "state"]
    assert [(e.key, e.at) for e in evs] == [("state:20", datetime(2026, 11, 24, 16, 0, tzinfo=UTC))]


async def test_first_winners_wait_for_the_asks_step_to_end():
    s = winners_day()
    s.set("/chain", A.chain(asks=A.step("running", updated=A.at(A.TUE, 13, 32))), date="2026-11-24")
    kinds = [e.kind for e in events.day_events(A.TUE, await parts_of(s), TUE_EVENING)]
    assert "winners" not in kinds
    s.set("/chain", A.chain(asks=A.step("failed", updated=A.at(A.TUE, 13, 40), next_at=A.at(A.TUE, 13, 50))),
          date="2026-11-24")
    assert "winners" not in [e.kind for e in events.day_events(A.TUE, await parts_of(s), TUE_EVENING)]
    s.set("/chain", A.chain(asks=A.step("skipped", updated=A.at(A.TUE, 16, 5))), date="2026-11-24")
    sent = [e for e in events.day_events(A.TUE, await parts_of(s), TUE_EVENING) if e.kind == "winners"]
    assert sent[0].at == datetime(2026, 11, 24, 16, 5, tzinfo=UTC)          # a skipped step's final write time


async def test_a_new_winner_is_one_event_each_and_again_sends_nothing():
    first, later = "run-1", "run-2"
    s = winners_day()
    s.set("/runs", A.runs((first, "morning", "completed"), (later, "manual", "completed")), date="2026-11-24")
    s.set("/asks", {"asks": [A.ask(first, "TSTA", A.at(A.TUE, 13, 31))]}, runId=first)
    s.set("/asks", {"asks": [A.ask(later, "TSTB", A.at(A.TUE, 17, 50), kind="manual"),
                             A.ask(later, "TSTF", A.at(A.TUE, 17, 51), kind="manual"),
                             A.ask(later, "TSTA", A.at(A.TUE, 17, 52), kind="manual")]}, runId=later)
    s.set("/chain", A.chain(asks=A.step("done", finished=A.at(A.TUE, 13, 33), run_id=first)), date="2026-11-24")
    evs = [e for e in events.day_events(A.TUE, await parts_of(s), TUE_EVENING) if e.kind in ("winners", "winner")]
    assert [(e.key, e.body["names"]) for e in evs] == [
        ("winners:2026-11-24:first", ["TSTA"]), ("winner:2026-11-24:TSTB", ["TSTB"]), ("winner:2026-11-24:TSTF", ["TSTF"])]


async def test_an_unread_source_gives_no_event():
    p = await parts_of(winners_day())
    e = Unread("answered 503")
    assert events.day_events(A.TUE, feed.Parts(e, e, e, e), TUE_EVENING) == []
    only_market = events.day_events(A.TUE, feed.Parts(p.brief, p.market, e, e), TUE_EVENING)
    assert {x.kind for x in only_market} == {"state"}


async def test_only_today_is_sent_never_an_earlier_day_or_friday_on_a_saturday():
    p = await parts_of(winners_day())
    wednesday = datetime(2026, 11, 25, 15, 0, tzinfo=UTC)
    assert events.day_events(A.TUE, p, wednesday) == []                     # Tuesday's events on Wednesday: none
    saturday = datetime(2026, 11, 28, 15, 0, tzinfo=UTC)
    fri = date(2026, 11, 27)
    assert events.eligible_sessions(saturday) == (None, date(2026, 11, 30))  # Friday's day events never; Monday's night
    assert events.day_events(fri, p, saturday) == []


async def test_a_night_change_after_the_close_is_tomorrows_and_sent_tonight():
    """D13: a stated night row after Tue's close is owned by Wed and sent on Tue evening, with Wed's open."""
    s = winners_day()
    night = A.check(90, "night", A.at(A.TUE, 23, 15), "Falling now")
    s.set("/regime/day", A.regime_day(A.TUE, checks=[A.check(14, "market", A.at(A.TUE, 18, 0), "Recovering")],
                                      night=[night]), session="2026-11-24")
    evs = [e for e in events.day_events(A.TUE, await parts_of(s), datetime(2026, 11, 24, 23, 20, tzinfo=UTC))
           if e.kind == "state"]
    tonight = [e for e in evs if e.key == "state:90"]
    assert tonight and tonight[0].session == A.WED and tonight[0].body["open"] == A.at(A.WED, 14, 30)


@pytest.mark.parametrize("minutes,late", [(9.99, False), (10, False), (10.02, True), (120, True)])
def test_late_is_more_than_ten_minutes_after_the_event(minutes, late):
    at = datetime(2026, 11, 24, 15, 10, tzinfo=UTC)
    e = events.Event("state:1", A.TUE, "state", at, {"kind": "state", "at": at.isoformat()})
    assert events.payload(e, at + timedelta(minutes=minutes))["late"] is late


def test_a_long_ticker_list_is_capped_at_twelve():
    assert events._names([f"T{i}" for i in range(15)]) == {"names": [f"T{i}" for i in range(12)], "more": 3}


# ── deciding ────────────────────────────────────────────────────────────────────────────────────────────────────────

def one_event(at=datetime(2026, 11, 24, 15, 10, tzinfo=UTC)):
    return events.Event("state:12", A.TUE, "state", at, {"kind": "state", "at": at.isoformat(), "state": "Falling now"})


async def test_a_new_event_and_its_sends_are_written_in_one_transaction():
    pool = FakePool({db.INSERT_EVENT_SQL: "state:12"})
    counters = events.Counters()
    noticed = datetime(2026, 11, 24, 17, 10, tzinfo=UTC)                  # two hours late
    assert await events.decide(pool, [one_event()], noticed, counters) == 1
    names = [c[0] if c[1] is None else c[1] for c in pool.calls]
    assert names == ["begin", db.INSERT_EVENT_SQL, db.QUEUE_SENDS_SQL, "commit"]
    key, session, kind, at, seen, late, body = pool.sent(db.INSERT_EVENT_SQL)[0]
    assert (key, kind, late) == ("state:12", "state", True) and json.loads(body)["late"] is True
    assert pool.sent(db.QUEUE_SENDS_SQL)[0] == ("state:12", one_event().at, noticed)   # subscriptions made by its time
    assert (counters.late, counters.late_max_minutes) == (1, 120)


async def test_a_known_event_queues_nothing_again():
    """A restart sends nothing twice: the key is already stored (ON CONFLICT DO NOTHING returns no row)."""
    pool = FakePool({db.INSERT_EVENT_SQL: None})
    assert await events.decide(pool, [one_event()], one_event().at, events.Counters()) == 0
    assert pool.sent(db.QUEUE_SENDS_SQL) == []


async def test_the_notifier_off_decides_nothing_and_a_dead_database_is_said():
    class Rt:
        pool = FakePool({db.INSERT_EVENT_SQL: OSError("down")})
    p = await parts_of(winners_day())
    off = events.Notifier(Rt(), False, events.Counters())
    await off(A.TUE, p, TUE_EVENING)
    assert Rt.pool.calls == []
    on = events.Notifier(Rt(), True, events.Counters())
    await on(A.TUE, p, TUE_EVENING)
    assert on.last_error == "events not decided (OSError); tried again at the next poll"


# ── sending ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def claimed(attempts=1, body=None):
    return {"event_key": "state:12", "subscription_id": 7, "attempts": attempts,
            "endpoint": "https://web.push.apple.com/abc", "p256dh": POINT, "auth": AUTH_BYTES,
            # asyncpg hands jsonb over as text on a pool with no codec (agent-system §10): the reader decodes it
            "body": json.dumps(body or {"v": 1, "key": "state:12", "kind": "state", "late": False})}


NOW = datetime(2026, 11, 24, 15, 11, tzinfo=UTC)


async def test_a_sent_answer_is_noted_and_market_changes_go_with_high_urgency():
    pool = FakePool({db.CLAIM_SENDS_SQL: [claimed()], db.STUCK_SENDS_SQL: []})
    sender = RecordingSender()
    counters = events.Counters()
    assert await events.send_due(pool, sender, NOW, counters) == 1
    assert sender.calls[0]["urgency"] == "high" and sender.calls[0]["payload"]["key"] == "state:12"
    assert pool.sent(db.SEND_SENT_SQL) == [("state:12", 7, NOW)] and pool.sent(db.MARK_OK_SQL) == [(7,)]
    assert pool.sent(db.CLAIM_SENDS_SQL) == [(NOW, events.CLAIM_BATCH)] and counters.sent == 1


@pytest.mark.parametrize("attempts,answer,next_s", [
    (1, Result(WAIT, 503), 30), (2, Result(WAIT, None, None, "no answer: TimeoutError"), 120),
    (3, Result(WAIT, 503), 600), (1, Result(WAIT, 429, 90), 90)])
async def test_a_wait_is_tried_again_later(attempts, answer, next_s):
    pool = FakePool({db.CLAIM_SENDS_SQL: [claimed(attempts)], db.STUCK_SENDS_SQL: []})
    await events.send_due(pool, RecordingSender([answer]), NOW, events.Counters())
    key, sid, next_at, _words = pool.sent(db.SEND_RETRY_SQL)[0]
    assert next_at == NOW + timedelta(seconds=next_s)


async def test_the_fourth_wait_is_the_last_attempt():
    pool = FakePool({db.CLAIM_SENDS_SQL: [claimed(4)], db.STUCK_SENDS_SQL: []})
    counters = events.Counters()
    await events.send_due(pool, RecordingSender([Result(WAIT, 503, words="the push service did not answer")]), NOW,
                          counters)
    assert pool.sent(db.SEND_RETRY_SQL) == []
    assert pool.sent(db.SEND_FAILED_SQL) == [("state:12", 7, "gave up after 4 tries: the push service did not answer")]
    assert counters.failed == 1 and counters.last_failed_at == NOW


async def test_gone_removes_the_subscription_and_a_refusal_fails_at_once():
    pool = FakePool({db.CLAIM_SENDS_SQL: seq([claimed()], [claimed()]), db.STUCK_SENDS_SQL: []})
    counters = events.Counters()
    await events.send_due(pool, RecordingSender([Result(GONE, 410)]), NOW, counters)
    assert pool.sent(db.DELETE_GONE_SQL) == [(7,)] and counters.gone == 1
    await events.send_due(pool, RecordingSender([Result(FAILED, 403, words="refused (HTTP 403)")]), NOW, counters)
    assert pool.sent(db.SEND_FAILED_SQL)[-1] == ("state:12", 7, "refused (HTTP 403)")


async def test_a_send_that_raises_is_that_rows_failure_and_the_next_still_goes():
    rows = [claimed(), {**claimed(), "subscription_id": 8}]
    pool = FakePool({db.CLAIM_SENDS_SQL: rows, db.STUCK_SENDS_SQL: []})

    class Half(RecordingSender):
        async def send(self, sub, payload, ttl=0, urgency="normal"):
            if not self.calls:
                self.calls.append("x")
                raise TypeError("a library changed")
            return Result(SENT, 201)
    await events.send_due(pool, Half(), NOW, events.Counters())
    assert pool.sent(db.SEND_FAILED_SQL) == [("state:12", 7, "failed: TypeError")]
    assert pool.sent(db.SEND_SENT_SQL) == [("state:12", 8, NOW)]


async def test_a_send_stuck_past_two_minutes_fails_and_is_never_sent_again():
    pool = FakePool({db.STUCK_SENDS_SQL: [{"event_key": "state:12", "subscription_id": 7}], db.CLAIM_SENDS_SQL: []})
    counters = events.Counters()
    await events.send_due(pool, RecordingSender(), NOW, counters)
    assert pool.sent(db.STUCK_SENDS_SQL) == [(NOW - timedelta(minutes=2), "unknown: the service stopped during the send")]
    assert counters.failed == 1


async def test_the_sender_loop_sends_forgets_once_an_hour_and_outlives_a_dead_database(monkeypatch):
    class Rt:
        pool = FakePool({db.CLAIM_SENDS_SQL: seq([claimed()], OSError("down"), []), db.STUCK_SENDS_SQL: []})
    counters, passes = events.Counters(), []

    async def tick(_s):
        passes.append(counters.last_error)
        if len(passes) == 3:
            raise asyncio.CancelledError
    monkeypatch.setattr(events.asyncio, "sleep", tick)
    with pytest.raises(asyncio.CancelledError):
        await events.sender_loop(Rt(), RecordingSender(), counters, now=lambda: NOW)
    assert passes == [None, "sends not read (OSError)", None]          # said while it lasts, cleared after
    assert counters.sent == 1 and len(Rt.pool.sent(db.FORGET_EVENTS_SQL)) == 1     # retention once in the hour


async def test_retention_bound_is_ninety_days_computed_in_python():
    pool = FakePool()
    await events.forget_old(pool, NOW)
    assert pool.sent(db.FORGET_EVENTS_SQL) == [(NOW - timedelta(days=90),)]
