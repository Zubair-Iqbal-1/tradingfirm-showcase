"""The poller and the cache (mail 021 item 4; R3): today read once a minute and served to every phone from one build,
the market state read with `since` and whole after a gap, a failed read keeping the last good copy, an earlier day read
once and kept, and the route's day check. No network (MockTransport); the clock is set by each test."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

import feeds as feeds_mod
import internal
import public
from feeds import Feeds
from guard import Guard
from sources import Sources
from tests import answers as A
from tests.conftest import TOKEN_ALPHA
from tests.test_feed import services_for, winners_day

UTC = timezone.utc


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


def poller(services, at):
    clock = Clock(at)
    src = Sources({"regime": "http://r.test", "scanner": "http://s.test"}, transport=A.transport(services), now=clock)
    return Feeds(src, now=clock), clock


TUE_1610 = datetime(2026, 11, 24, 15, 10, tzinfo=UTC)          # Tue 24.11, 10:10 New York: in the poll window


async def test_ten_readers_make_no_read_of_their_own():
    """R3: ten phones on today cost no GET; the poll alone reads."""
    s = winners_day()
    f, _clock = poller(s, TUE_1610)
    await f.poll()
    before = s.count()
    served = [await f.day_feed(None) for _ in range(10)]
    assert s.count() == before
    assert all(x["day"] == "2026-11-24" and x["label"] == "today" for x in served)
    assert [i["ticker"] for i in served[0]["winners"]["items"]] == ["TSTA", "TSTB"]


async def test_the_market_state_is_read_with_since_and_whole_after_a_gap():
    s = winners_day()
    f, clock = poller(s, TUE_1610)
    await f.poll()
    first = [q for _m, p, q in s.requests if p == "/regime/day" and q.get("session") == "2026-11-24"]
    assert first == [{"session": "2026-11-24"}]                       # the first poll reads the whole day
    clock.at += timedelta(minutes=1)
    await f.poll()
    second = [q for _m, p, q in s.requests if p == "/regime/day" and q.get("session") == "2026-11-24"][-1]
    # since = the newest slot seen (18:00 UTC) − 2 min
    assert second == {"session": "2026-11-24", "since": "2026-11-24T17:58:00+00:00"}
    clock.at += timedelta(minutes=5)                                   # the Mac slept: a gap of more than 2 minutes
    await f.poll()
    third = [q for _m, p, q in s.requests if p == "/regime/day" and q.get("session") == "2026-11-24"][-1]
    assert third == {"session": "2026-11-24"}


async def test_the_day_before_is_read_once_a_day_even_when_it_has_no_stated_row():
    s = winners_day()
    s.set("/regime/day", A.regime_day(A.MON), session="2026-11-23")          # Monday: nothing stated
    f, clock = poller(s, TUE_1610)
    for _ in range(3):
        await f.poll()
        clock.at += timedelta(minutes=1)
    assert [q for _m, p, q in s.requests if p == "/regime/day" and q["session"] == "2026-11-23"] == [
        {"session": "2026-11-23"}]


async def test_rows_read_with_since_are_merged_by_id():
    s = winners_day()
    f, clock = poller(s, TUE_1610)
    await f.poll()
    late = A.regime_day(A.TUE, checks=[A.check(14, "market", A.at(A.TUE, 18, 0), "Recovering"),
                                      A.check(15, "market", A.at(A.TUE, 18, 1), "Crash")])
    s.set("/regime/day", late, session="2026-11-24", since="2026-11-24T17:58:00+00:00")
    clock.at += timedelta(minutes=1)
    served = await f.poll()
    assert [c["state"] for c in served["market"]["changes"]] == ["Crash", "Recovering", "Falling now", "Choppy"]


async def test_a_failed_read_keeps_the_last_good_copy_and_says_since_when():
    s = winners_day()
    f, clock = poller(s, TUE_1610)
    good = await f.poll()
    s.set("/fd1/day", httpx.Response(503, json={}), date="2026-11-24")
    clock.at += timedelta(minutes=1)
    served = await f.poll()
    assert served["fall"]["unreadable"] is True and served["fall"]["status"] == "ok"
    assert served["fall"]["readAt"] == good["fall"]["readAt"] == TUE_1610.isoformat()
    assert [i["ticker"] for i in served["fall"]["items"]] == ["TSTD", "TSTE"]


async def test_scanner_routes_rest_outside_the_poll_window():
    night = datetime(2026, 11, 25, 3, 0, tzinfo=UTC)                  # Tue 22:00 New York: outside 03:30–20:30
    s = winners_day()
    f, clock = poller(s, night)
    await f.poll()
    runs_after_first = s.count("/runs")
    clock.at += timedelta(minutes=1)
    await f.poll()
    assert s.count("/runs") == runs_after_first                       # every 10 minutes outside the window
    clock.at += timedelta(minutes=10)
    await f.poll()
    assert s.count("/runs") == runs_after_first + 1


async def test_after_the_close_tonights_rows_of_the_next_session_are_read_too():
    night = datetime(2026, 11, 25, 3, 0, tzinfo=UTC)
    s = winners_day()
    s.set("/regime/day", A.regime_day(A.WED), session="2026-11-25")
    f, _clock = poller(s, night)
    await f.poll()
    assert {q.get("session") for _m, p, q in s.requests if p == "/regime/day"} == {"2026-11-23", "2026-11-24",
                                                                                 "2026-11-25"}


async def test_an_earlier_day_is_read_once_and_kept():
    s = winners_day()
    f, _clock = poller(s, datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    one = await f.day_feed(A.TUE)
    n = s.count()
    two = await f.day_feed(A.TUE)
    assert s.count() == n and one == two and A.TUE in f.kept


async def test_an_earlier_day_with_an_unread_section_is_served_but_not_kept():
    s = winners_day()
    s.set("/chain", httpx.Response(503, json={}), date="2026-11-24")
    f, _clock = poller(s, datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    got = await f.day_feed(A.TUE)
    assert got["winners"]["status"] == "unreadable" and A.TUE not in f.kept


async def test_the_cache_is_bounded_and_drops_the_least_recently_viewed_day(monkeypatch):
    monkeypatch.setattr(feeds_mod, "KEEP_DAYS", 2)                    # 30 in the service; 2 here to see it move
    s = A.MockServices({"/regime/day": A.regime_day(A.TUE), "/narrative/reads": A.not_found(), "/runs": A.runs(),
                        "/chain": A.chain(), "/fd1/day": A.fd1()})
    f, _clock = poller(s, datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    d2, d3, d4 = A.date(2026, 11, 2), A.date(2026, 11, 3), A.date(2026, 11, 4)
    await f.day_feed(d2)
    await f.day_feed(d3)
    await f.day_feed(d2)                                              # 2.11 viewed again: 3.11 is now the oldest view
    await f.day_feed(d4)
    assert list(f.kept) == [d2, d4]


async def test_a_day_kept_while_n2_was_not_served_is_read_again_once_it_is():
    """Fix-list row 1 (brief §2.8): the brief fills by itself — a kept earlier day is no exception."""
    s = winners_day()
    s.answers.update({"/regime/day": A.regime_day(A.MON), "/runs": A.runs(), "/chain": A.chain(),
                      "/fd1/day": A.fd1()})                                  # Monday reads whole (any query)
    f, clock = poller(s, TUE_1610)
    await f.day_feed(A.MON)
    assert A.MON in f.kept and f.kept[A.MON]["brief"]["status"] == "not_running"
    s.answers["/narrative/reads"] = {"session": "x", "reads": []}           # market-regime now serves N2
    await f.poll()
    assert A.MON not in f.kept
    again = await f.day_feed(A.MON)
    assert again["brief"]["status"] == "not_running" and A.MON in f.kept    # read again; no read of that day yet


async def test_an_unknown_read_kind_is_named_once_on_health_from_today_and_from_an_earlier_day():
    """Mail 031 item 1: a narrative read of a kind this version does not know is skipped — the box shows the other reads
    as usual — and /health names each such kind once, as a line, never a degrade."""
    weekly = {"kind": "weekly", "attempt": 1, "state": "answered", "calledAt": A.at(A.TUE, 12, 0),
              "answer": {"plainLine": "A weekly line."}}
    night = {"kind": "night", "attempt": 1, "state": "answered", "calledAt": A.at(A.MON, 21, 20),   # close + 20 min
             "answer": {"plainLine": "Monday night.", "direction": "neutral", "directionWhy": "w", "story": "s"}}
    s = winners_day()
    # "monthly" only in the previous session's answer, "weekly" only in the day's own (reviewer M2): both must be named
    s.set("/narrative/reads", {"session": "2026-11-23", "reads": [night, {**weekly, "kind": "monthly"}]},
          session="2026-11-23")
    s.set("/narrative/reads", {"session": "2026-11-24", "reads": [weekly, weekly]}, session="2026-11-24")
    f, _ = poller(s, TUE_1610)
    await f.poll()
    await f.poll()                                                    # the same kinds again: still named once
    assert (f.today["brief"]["status"], f.today["brief"]["line"], f.today["brief"]["direction"]) == (
        "ok", "Monday night.", "No clear direction")
    reasons = []
    assert internal.feeds_view(f, TUE_1610, reasons)["unknownReadKinds"] == ["monthly", "weekly"] and reasons == []
    # an earlier day's build names its kinds too: a new poller on Sunday 29.11, no poll, Tue 24.11 viewed
    earlier, _clock = poller(s, datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    got = await earlier.day_feed(A.TUE)
    assert (got["brief"]["status"], got["brief"]["line"]) == ("ok", "Monday night.") and A.TUE in earlier.kept
    assert internal.feeds_view(earlier, _clock.at, [])["unknownReadKinds"] == ["monthly", "weekly"]
    s.answers["/narrative/reads"] = {"session": "x", "reads": []}     # today's (Fri 27.11) reads: no unknown kind
    await earlier.poll()
    assert sorted(earlier.unknown_kinds) == ["monthly", "weekly"]     # kept until a restart, never cleared by a poll


async def test_at_most_twenty_unknown_kinds_are_named_then_more_not_listed():
    """Reviewer M3: a misbehaving N2 cannot grow the /health line without end; the 21st kind on only says "more"."""
    kinds = [f"kind{n:02d}" for n in range(25)]
    s = winners_day()
    s.set("/narrative/reads", {"session": "2026-11-24", "reads": [
        {"kind": k, "attempt": 1, "state": "answered", "calledAt": A.at(A.TUE, 12, 0), "answer": None} for k in kinds]},
        session="2026-11-24")
    s.set("/narrative/reads", {"session": "2026-11-23", "reads": []}, session="2026-11-23")    # N2 served, no read
    f, _ = poller(s, TUE_1610)
    await f.poll()
    assert internal.feeds_view(f, TUE_1610, [])["unknownReadKinds"] == kinds[:20] + [feeds_mod.MORE_KINDS]
    assert f.unknown_kinds_named() == kinds[:20] + ["… more not listed"]


async def test_a_poll_that_raises_is_said_and_the_loop_goes_on(monkeypatch):
    f, _clock = poller(winners_day(), TUE_1610)

    async def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(f, "poll", boom)
    sleeps = []

    async def no_sleep(s):
        sleeps.append(s)
        if len(sleeps) == 2:
            raise SystemExit
    monkeypatch.setattr(feeds_mod.asyncio, "sleep", no_sleep)
    with pytest.raises(SystemExit):
        await f.run()
    assert f.last_error == "the poll failed (RuntimeError)" and len(sleeps) == 2


# ── the route ───────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
async def feed_client(runtime, limits):
    f, clock = poller(winners_day(), datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    app = Guard(public.build(runtime, limits, "k", read=lambda n: b"", feeds=f), runtime.tokens, limits)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://pocket.test") as c:
        yield c, f


@pytest.mark.parametrize("day", ["2026-11-01", "2026-11-28", "2026-11-30", "2026-11-26", "24.11.2026", "2026-11-5"])
async def test_the_route_refuses_a_day_that_is_no_shown_session(feed_client, day):
    client, _f = feed_client
    r = await client.get(f"/k/{TOKEN_ALPHA}/feed", params={"day": day})
    assert r.status_code == 422 and "trading day from 2026-11-02" in r.json()["error"]


async def test_the_route_serves_an_earlier_day_and_today(feed_client):
    client, f = feed_client
    r = await client.get(f"/k/{TOKEN_ALPHA}/feed", params={"day": "2026-11-24"})
    assert r.status_code == 200 and r.json()["day"] == "2026-11-24" and r.json()["label"] == "ago"
    f.today = {"day": "2026-11-27", "v": 1}
    r = await client.get(f"/k/{TOKEN_ALPHA}/feed")
    assert r.json()["day"] == "2026-11-27" and r.json()["label"] == "last_session"


async def test_the_route_says_when_todays_first_build_has_not_come(feed_client, monkeypatch):
    client, _f = feed_client
    monkeypatch.setattr(feeds_mod, "FIRST_BUILD_WAIT_S", 0.01)
    r = await client.get(f"/k/{TOKEN_ALPHA}/feed")
    assert r.status_code == 503 and r.json()["error"] == "the day is being read — try again in a moment"


async def test_a_link_reads_at_most_ten_unkept_earlier_days_a_minute(feed_client, clock):
    """Spec §6: one earlier day not yet kept is about 7 GETs; a link walking days is bounded, a kept day never is."""
    client, f = feed_client
    url = f"/k/{TOKEN_ALPHA}/feed"
    codes = [(await client.get(url, params={"day": "2026-11-03"})).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]                                       # 3.11 is unreadable here: never kept
    r = await client.get(url, params={"day": "2026-11-03"})
    assert r.json()["error"] == "too many earlier days at once — try again in a minute"
    f.kept[A.date(2026, 11, 4)] = {"day": "2026-11-04"}
    assert (await client.get(url, params={"day": "2026-11-04"})).status_code == 200      # a kept day: no limit
    f.today = {"day": "2026-11-27", "v": 1}
    assert (await client.get(url)).status_code == 200                                    # today: no limit
    clock.t += 60
    assert (await client.get(url, params={"day": "2026-11-03"})).status_code == 200


async def test_a_stranger_gets_the_one_refusal_on_the_feed(feed_client):
    client, _f = feed_client
    r = await client.get("/k/" + "Z" * 43 + "/feed")
    assert (r.status_code, r.text) == (404, "Not found")
