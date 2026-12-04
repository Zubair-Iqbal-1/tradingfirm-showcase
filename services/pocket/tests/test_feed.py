"""One day's feed (mail 021 items 1–2; spec §3.2, §4.3): every section from built answers through the real read and build
path, the one allowlist, the words of each state, and the arrows and labels. No network (MockTransport)."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import brief
import days
import feed
import fmt
import market
import scrub
from sources import Sources, Unread
from tests import answers as A

UTC = timezone.utc
EARLIER_NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)          # a Sunday: the session of now is Fri 27.11


def services_for(day=A.TUE, *, prev=A.MON, regime=None, before=None, run_list=None, asks_by_run=None, chain=None,
                 fall=None, narrative=None):
    s = A.MockServices()
    s.set("/regime/day", regime if regime is not None else A.regime_day(day), session=day.isoformat())
    s.set("/regime/day", before if before is not None else A.regime_day(prev), session=prev.isoformat())
    s.answers["/narrative/reads"] = narrative if narrative is not None else A.not_found()      # any session
    s.set("/runs", run_list if run_list is not None else A.runs(), date=day.isoformat())
    for run_id, listed in (asks_by_run or {}).items():
        s.set("/asks", {"asks": listed}, runId=run_id)
    s.set("/chain", chain if chain is not None else A.chain(), date=day.isoformat())
    s.set("/fd1/day", fall if fall is not None else A.fd1(), date=day.isoformat())
    return s


async def built(services, day=A.TUE, *, now=EARLIER_NOW, live=False):
    src = Sources({"regime": "http://r.test", "scanner": "http://s.test"}, transport=A.transport(services))
    parts = await feed.read_parts(src, day)
    return feed.dress(feed.build(day, parts, live=live, now=now), now)


def winners_day():
    """24.11: one morning run with three asks (two go, one wait), the asks step done at 13:33 UTC; a fall-day list."""
    run = "run-1"
    listed = [A.ask(run, "TSTA", A.at(A.TUE, 13, 31), the_plan=A.plan(), earnings="2026-11-27",
                    name="TSTA Ltd - Ordinary Shares"),
              A.ask(run, "TSTC", A.at(A.TUE, 13, 32), verdict="wait"),
              A.ask(run, "TSTB", A.at(A.TUE, 13, 33), the_plan=A.plan("312.00", "301.00", "328.50", None, 8),
                    name="Example Corp Inc. Common Shares")]
    return services_for(run_list=A.runs((run, "morning", "completed")), asks_by_run={run: listed},
                        chain=A.chain(asks=A.step("done", finished=A.at(A.TUE, 13, 33), run_id=run)),
                        fall=A.fd1("read", [("TSTD", "82.4", "83.0", "80.9"), ("TSTE", "118.2", "118.9182", "116.4")],
                                   read_at=A.at(A.TUE, 14, 45)),
                        regime=A.regime_day(A.TUE, checks=[
                            A.check(11, "premarket", A.at(A.TUE, 13, 0), "Choppy"),
                            A.check(12, "market", A.at(A.TUE, 14, 40), "Falling now"),
                            A.check(13, "market", A.at(A.TUE, 15, 0), "Falling now"),
                            A.check(14, "market", A.at(A.TUE, 18, 0), "Recovering")]),
                        before=A.regime_day(A.MON, checks=[A.check(9, "settle", A.at(A.MON, 21, 0), "Normal")]))


async def test_a_day_with_winners_market_changes_and_a_fall_day_list():
    f = await built(winners_day())
    w = f["winners"]
    assert w["status"] == "ok" and [i["ticker"] for i in w["items"]] == ["TSTA", "TSTB"]     # the wait is no winner
    iren, cls = w["items"]
    # R8: entry 48.20, stop 45.90 → (45.90 − 48.20) ÷ 48.20 = −4.77 % → "−4.8%"; t1 51.65 → +7.16 % → "+7.2%";
    # t2 54.00 → 5.80 ÷ 48.20 = +12.03 % → "+12.0%"
    assert (iren["entry"], iren["stop"], iren["stopPct"], iren["t1"], iren["t1Pct"], iren["t2"], iren["t2Pct"]) == \
        ("48.20", "45.90", "−4.8%", "51.65", "+7.2%", "54.00", "+12.0%")
    assert (iren["company"], iren["holdDays"], iren["tag"]) == ("TSTA Ltd", 5, None)
    # R16: earnings Fri 27.11; sessions after Tue 24.11 up to it: Wed 25, Fri 27 (Thu 26 is Thanksgiving) → E = 2 →
    # hold day 3; shown because E ≤ hold − 1 = 4 → "Earnings in 2 days"
    assert iren["earningsInDays"] == 2
    assert (cls["company"], cls["t2"], cls["t2Pct"], cls["earningsInDays"]) == ("Example Corp Inc.", None, None, None)
    assert w["scanAt"] == A.at(A.TUE, 13, 33) and w["scanStopped"] is False
    m = f["market"]
    # the first state (Choppy) is compared with Monday's settle (Normal): a change; then Falling now, Recovering
    assert [(c["state"], c["at"]) for c in m["changes"]] == [
        ("Recovering", A.at(A.TUE, 18, 0)), ("Falling now", A.at(A.TUE, 14, 40)), ("Choppy", A.at(A.TUE, 13, 0))]
    assert m["now"] == {"state": "Recovering", "since": A.at(A.TUE, 18, 0)} and m["alerts"] == 3
    fl = f["fall"]
    # D8: the fall-day list's stored levels to the cent, half-up: 118.9182 → "118.92"
    assert [(i["ticker"], i["buy"], i["target"], i["stop"]) for i in fl["items"]] == [
        ("TSTD", "82.40", "83.00", "80.90"), ("TSTE", "118.20", "118.92", "116.40")]
    assert fl["ranAt"] == A.at(A.TUE, 14, 45) and fl["closeAt"] == A.at(A.TUE, 21, 0)
    assert f["brief"]["status"] == "not_running" and f["brief"]["words"] == "Brief not running yet"
    assert feed.outside(f) == []


async def test_nothing_outside_the_allowlist_leaves_even_when_the_answers_carry_more():
    """R2: unknown keys at every level of every answer never reach the feed (it is built, never filtered)."""
    s = winners_day()
    for key, value in list(s.answers.items()):
        if isinstance(value, dict):
            value["sizeShares"] = 99
            for listed in value.values():
                if isinstance(listed, list):
                    for item in listed:
                        if isinstance(item, dict):
                            item["secretField"] = "x"
    f = await built(s)
    assert feed.outside(f) == []
    text = repr(f)
    for word in ("sizeShares", "secretField", "costUsd", "thesis", "verdictId", "run-1", "confidence", "made-up-model"):
        assert word not in text, word


def test_outside_names_any_extra_key_at_any_level():
    f = {"v": 1, "winners": {"status": "ok", "items": [{"ticker": "A", "size": 3}]}, "extra": 1,
         "market": {"now": {"state": "Calm", "since": None, "score": 40}}}
    assert sorted(feed.outside(f)) == ["extra", "market.now.score", "winners.items[0].size"]


@pytest.mark.parametrize("make,status,words", [
    (lambda: dict(), "no_run", "No winners that day — the scanner did not run"),
    (lambda: dict(run_list=A.runs(("r", "morning", "completed")), asks_by_run={"r": [
        A.ask("r", "TSTC", A.at(A.TUE, 13, 31), verdict="wait")]},
        chain=A.chain(asks=A.step("done", finished=A.at(A.TUE, 13, 33)))), "no_go", "No winners that day"),
    (lambda: dict(run_list=A.runs(("r", "morning", "completed")), asks_by_run={"r": []},
                  chain=A.chain(asks=A.step("skipped", updated=A.at(A.TUE, 16, 5)))), "skipped",
     "No winners that day — the scanner skipped its asks: the market did not recover in time"),
    (lambda: dict(run_list=A.runs(("r", "morning", "completed")), asks_by_run={"r": []},
                  chain=A.chain(asks=A.step("missed", updated=A.at(A.TUE, 16, 5)))), "missed",
     "No winners that day — the scanner's asks did not finish"),
    (lambda: dict(run_list=A.runs(("r", "manual", "completed")), asks_by_run={"r": []}, chain=A.chain(enabled=False)),
     "none_asked", "No winners that day — no stock was asked"),
])
async def test_every_winners_state_has_its_words(make, status, words):
    w = (await built(services_for(**make())))["winners"]
    assert (w["status"], w["words"], w["items"]) == (status, words, [])
    assert w["amber"] is (status == "missed")


async def test_a_plan_that_lacks_a_field_is_one_grey_card_and_the_others_are_drawn():
    broken = A.plan()
    del broken["stop"]
    run = "r"
    s = services_for(run_list=A.runs((run, "morning", "completed")), asks_by_run={run: [
        A.ask(run, "AAA", A.at(A.TUE, 13, 31), the_plan=broken), A.ask(run, "BBB", A.at(A.TUE, 13, 32))]},
        chain=A.chain(asks=A.step("done", finished=A.at(A.TUE, 13, 33))))
    items = (await built(s))["winners"]["items"]
    assert [(i["ticker"], i["readable"], i["entry"]) for i in items] == [("AAA", False, None), ("BBB", True, "48.20")]


async def test_a_rerun_winner_is_tagged_new_and_a_repeat_is_tagged_again():
    first, later = "run-1", "run-2"
    s = services_for(run_list=A.runs((first, "morning", "completed"), (later, "manual", "completed")), asks_by_run={
        first: [A.ask(first, "TSTA", A.at(A.TUE, 13, 31))],
        later: [A.ask(later, "TSTB", A.at(A.TUE, 17, 50), kind="reentry", reentry=1, finished=A.at(A.TUE, 17, 51)),
                A.ask(later, "TSTA", A.at(A.TUE, 17, 52), kind="manual")]},
        chain=A.chain(asks=A.step("done", finished=A.at(A.TUE, 13, 33), run_id=first),
                      reentry_asks_1=A.step("done", finished=A.at(A.TUE, 17, 55))))
    items = (await built(s))["winners"]["items"]
    assert [(i["ticker"], i["tag"], i["tagAt"]) for i in items] == [
        ("TSTA", None, None), ("TSTB", "rerun", A.at(A.TUE, 17, 55)), ("TSTA", "again", A.at(A.TUE, 17, 52))]


async def test_each_winner_carries_the_run_it_came_from_for_the_tabs():
    """Mail 029: a day with winners from three times — the morning asks step (done 13:33), a later scan run (its newest
    finished ask 16:50) and a manual ask (17:10) — plus a repeat that keeps its own run. The page groups by these."""
    first, later, manual = "run-1", "run-2", "run-3"
    s = services_for(run_list=A.runs((first, "morning", "completed"), (later, "morning", "completed"),
                                     (manual, "manual", "completed")), asks_by_run={
        first: [A.ask(first, "TSTA", A.at(A.TUE, 13, 31)), A.ask(first, "TSTC", A.at(A.TUE, 13, 32))],
        later: [A.ask(later, "TSTF", A.at(A.TUE, 16, 40), finished=A.at(A.TUE, 16, 45)),
                A.ask(later, "TSTG", A.at(A.TUE, 16, 41), finished=A.at(A.TUE, 16, 50)),
                A.ask(later, "TSTA", A.at(A.TUE, 16, 42), finished=A.at(A.TUE, 16, 47))],
        manual: [A.ask(manual, "TSTB", A.at(A.TUE, 17, 10), kind="manual")]},
        chain=A.chain(asks=A.step("done", finished=A.at(A.TUE, 13, 33), run_id=first)))
    f = await built(s)
    assert [(i["ticker"], i["tag"], i["tagAt"], i["runAt"], i["runKind"]) for i in f["winners"]["items"]] == [
        ("TSTA", None, None, A.at(A.TUE, 13, 33), "scan"), ("TSTC", None, None, A.at(A.TUE, 13, 33), "scan"),  # 14:33
        ("TSTF", "rerun", A.at(A.TUE, 16, 50), A.at(A.TUE, 16, 50), "scan"),
        ("TSTG", "rerun", A.at(A.TUE, 16, 50), A.at(A.TUE, 16, 50), "scan"),
        # a repeat keeps "Again · 17:47" (its own finish) on the card and sits under its run's tab (17:50)
        ("TSTA", "again", A.at(A.TUE, 16, 47), A.at(A.TUE, 16, 50), "scan"),
        ("TSTB", "asked", A.at(A.TUE, 17, 10), A.at(A.TUE, 17, 10), "asked")]
    assert f["winners"]["scanAt"] == A.at(A.TUE, 13, 33) and feed.outside(f) == []


async def test_winners_of_one_time_only_all_carry_that_time():
    f = await built(winners_day())
    assert {(i["runAt"], i["runKind"]) for i in f["winners"]["items"]} == {(A.at(A.TUE, 13, 33), "scan")}


@pytest.mark.parametrize("fall,status,words,amber", [
    (A.fd1(None), "not_run", "Fall-day list did not run that day", False),
    (A.fd1("no_trigger"), "not_run", "Fall-day list did not run that day", False),
    (A.fd1("read", [], read_at=A.at(A.TUE, 14, 45)), "none_today", "Fall-day list ran: no stock that day", False),
    (A.fd1("list_ready"), "missed", "Fall-day list was missed that day", True),
    (A.fd1("failed", reason="no bar from http://scanner:8005 at 09:40"), "failed",
     "Fall-day list failed that day: no bar from … at 09:40", True),
])
async def test_every_fall_day_state_has_its_words(fall, status, words, amber):
    f = (await built(services_for(fall=fall)))["fall"]
    assert (f["status"], f["words"], f["amber"]) == (status, words, amber)


async def test_todays_waiting_words():
    """Before 09:25 New York today the empty fall-day list is waiting; a chain that is on with no asks step yet waits."""
    now = datetime(2026, 11, 24, 13, 0, tzinfo=UTC)                 # Tue 08:00 New York
    s = services_for(run_list=A.runs(("r", "morning", "running")), asks_by_run={"r": []})
    f = await built(s, now=now, live=True)
    assert (f["fall"]["status"], f["fall"]["words"]) == ("waiting", "Fall-day list is checked 5 min before the open")
    assert (f["winners"]["status"], f["winners"]["words"]) == ("waiting", "Winners come after the scan")
    assert (f["label"], f["nextDay"]) == ("today", None)


async def test_a_source_that_cannot_be_read_is_that_section_alone():
    s = winners_day()
    s.set("/fd1/day", A.httpx.Response(503, json={}), date=A.TUE.isoformat())
    f = await built(s)
    assert f["fall"]["status"] == "unreadable" and f["fall"]["words"] == "Fall-day list not readable"
    assert f["winners"]["status"] == "ok" and f["market"]["status"] == "ok"


def test_keep_good_serves_the_last_good_copy_marked_unreadable():
    old = {"day": "2026-11-24", **{n: {"status": "ok", "readAt": "T1", "unreadable": False} for n in feed.SECTIONS}}
    new = {"day": "2026-11-24", **{n: {"status": "ok", "readAt": "T2", "unreadable": False} for n in feed.SECTIONS}}
    new["market"] = {"status": "unreadable", "readAt": None, "unreadable": True}
    out = feed.keep_good(new, old)
    assert out["market"] == {"status": "ok", "readAt": "T1", "unreadable": True}       # "not readable since T1"
    assert out["winners"]["readAt"] == "T2"
    assert feed.keep_good(new, {**old, "day": "2026-11-23"}) is new                      # never another day's copy


async def test_the_brief_shows_the_newest_answered_read_whole_and_never_a_rejected_one():
    line = " ".join(["word"] * 24) + " end."                                             # 25 words, shown whole (W2)
    night = {"kind": "night", "attempt": 1, "state": "answered", "calledAt": A.at(A.MON, 21, 30),
             "answer": {"plainLine": "Monday night line.", "direction": "falling_more",
                        "directionWhy": "see http://regime:8006/x", "story": "The story."}}
    day_read = {"kind": "day", "attempt": 1, "state": "answered", "calledAt": A.at(A.TUE, 13, 0),
                "answer": {"plainLine": line, "day": "rough", "dayWhy": "why", "today": "Today's text."}}
    rejected = {"kind": "day", "attempt": 2, "state": "rejected", "calledAt": A.at(A.TUE, 13, 30), "answer": None}
    s = services_for()
    s.set("/narrative/reads", {"session": "2026-11-23", "reads": [night]}, session="2026-11-23")
    s.set("/narrative/reads", {"session": "2026-11-24", "reads": [day_read, rejected]}, session="2026-11-24")
    b = (await built(s))["brief"]
    assert (b["status"], b["line"], b["at"], b["text"], b["textKind"]) == ("ok", line, A.at(A.TUE, 13, 0),
                                                                          "Today's text.", "day")
    assert (b["direction"], b["directionWhy"]) == ("Likely to fall more", "see …")
    assert b["note"] == "Today's read did not finish"


# ── mail 031: the Sunday read (narrative FS-3) and a kind this version does not know ─────────────────────────────────

FRI, SUN, MON30, TUE1 = date(2026, 11, 27), date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1)


def nread(kind, called_at, line, *, state="answered", attempt=1, direction="neutral"):
    """One read in N2's shape (spec §4.3): a night or Sunday read answers with a direction and a story, a day read with
    its day words and `today`; any state but answered carries no answer."""
    if state != "answered":
        answer = None
    elif kind == "day":
        answer = {"plainLine": line, "day": "calm", "dayWhy": "why", "today": f"{line} today"}
    else:
        answer = {"plainLine": line, "direction": direction, "directionWhy": f"{line} why", "story": f"{line} story"}
    return {"kind": kind, "attempt": attempt, "state": state, "calledAt": called_at, "answer": answer}


def night_at(day):
    """A night read's ask time: its session's close from the calendar + 20 minutes (`narrative/bodies.py:58-60`;
    mail 032), so a half day's is 13:20 New York."""
    return (days.bounds(day)[1] + timedelta(minutes=20)).isoformat()


def narrative_days(day, prev, own, before):
    s = services_for(day, prev=prev)
    s.set("/narrative/reads", {"session": prev.isoformat(), "reads": before}, session=prev.isoformat())
    s.set("/narrative/reads", {"session": day.isoformat(), "reads": own}, session=day.isoformat())
    return s


#: Mail 031 item 3's Monday: Friday's night read asked Fri 19:20 Berlin (a half day: 13:00 New York close + 20 minutes,
#: mail 032), the Sunday read Mon 00:30 Berlin (Sun 18:30 New York, stored under Mon 30.11), Monday's day read Mon 14:03
#: Berlin.
FRI_NIGHT = nread("night", night_at(FRI), "Friday night.", direction="falling_more")
SUNDAY = nread("sunday", A.at(SUN, 23, 30), "Futures opened firm.", direction="recovering_rough")
MON_DAY = nread("day", A.at(MON30, 13, 3), "Monday day read.")


async def test_the_sunday_read_is_mondays_line_until_the_day_read_and_keeps_the_direction_after():
    assert (FRI_NIGHT["calledAt"], night_at(MON30)) == (A.at(FRI, 18, 20), A.at(MON30, 21, 20))   # 13:20 / 16:20 NY
    at_0900 = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)                                  # Mon 09:00 Berlin
    b = (await built(narrative_days(MON30, FRI, [SUNDAY], [FRI_NIGHT]), MON30, now=at_0900, live=True))["brief"]
    assert (b["status"], b["line"], b["at"], b["text"], b["textKind"]) == (
        "ok", "Futures opened firm.", SUNDAY["calledAt"], "Futures opened firm. story", "sunday")
    assert (b["direction"], b["directionAt"], b["directionWhy"]) == (
        "Recovering, but bumpy", SUNDAY["calledAt"], "Futures opened firm. why")      # newer than Friday's night read
    at_1500 = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)                                 # Mon 15:00 Berlin
    b = (await built(narrative_days(MON30, FRI, [SUNDAY, MON_DAY], [FRI_NIGHT]), MON30, now=at_1500,
                     live=True))["brief"]
    assert (b["line"], b["at"], b["text"], b["textKind"]) == ("Monday day read.", MON_DAY["calledAt"],
                                                              "Monday day read. today", "day")
    assert (b["direction"], b["directionAt"]) == ("Recovering, but bumpy", SUNDAY["calledAt"])
    # Tue 1.12 has no Sunday read: Monday's night read and Tuesday's day read, as before. Monday's own Sunday read is
    # Monday's, never Tuesday's (a Sunday read of another session is not taken).
    mon_night = nread("night", night_at(MON30), "Monday night.", direction="healthy")
    tue_day = nread("day", A.at(TUE1, 13, 3), "Tuesday day read.")
    late_sunday = nread("sunday", A.at(MON30, 22, 0), "Not Tuesday's.", direction="neutral")
    b = (await built(narrative_days(TUE1, MON30, [tue_day], [SUNDAY, MON_DAY, mon_night, late_sunday]), TUE1,
                     now=datetime(2026, 12, 1, 14, 0, tzinfo=UTC), live=True))["brief"]
    assert (b["line"], b["direction"], b["directionAt"]) == ("Tuesday day read.", "Healthy", mon_night["calledAt"])


async def test_on_an_earlier_monday_the_sunday_read_is_taken_and_mondays_own_night_read_is_not():
    mon_night = nread("night", night_at(MON30), "Monday night.", direction="healthy")
    b = (await built(narrative_days(MON30, FRI, [SUNDAY, MON_DAY, mon_night], [FRI_NIGHT]), MON30,
                     now=datetime(2026, 12, 2, 12, 0, tzinfo=UTC)))["brief"]
    assert (b["line"], b["direction"], b["directionAt"]) == ("Monday day read.", "Recovering, but bumpy",
                                                             SUNDAY["calledAt"])


@pytest.mark.parametrize("sunday,note", [
    (nread("sunday", A.at(SUN, 23, 30), "x", state="rejected"), "Today's read did not finish"),
    (nread("sunday", A.at(SUN, 23, 30), "x", state="failed"), "Today's read did not finish"),
    (nread("sunday", A.at(SUN, 23, 30), "x", state="skipped"), "Today's read did not finish"),
    (nread("sunday", A.at(SUN, 23, 30), "x", state="asking"), None),
    ({**SUNDAY, "answer": {**SUNDAY["answer"], "plainLine": None}}, "Today's read did not finish"),   # no line
    ({**SUNDAY, "answer": {**SUNDAY["answer"], "story": "w" * 6001}}, "Today's read did not finish"),  # past its cap
])
async def test_a_sunday_read_not_answered_or_not_usable_is_never_shown(sunday, note):
    b = (await built(narrative_days(MON30, FRI, [sunday], [FRI_NIGHT]), MON30,
                     now=datetime(2026, 11, 30, 8, 0, tzinfo=UTC), live=True))["brief"]
    assert (b["line"], b["at"], b["direction"], b["text"]) == ("Friday night.", FRI_NIGHT["calledAt"],
                                                               "Likely to fall more", "Friday night. story")
    assert b["note"] == note


@pytest.mark.parametrize("reads,line,direction", [
    # the Sunday read and the previous session's night read at one calledAt: the Sunday read
    ([("prev", "night", 1), ("own", "sunday", 1)], "sunday 1", "Recovering, but bumpy"),
    # a night read's later attempt does not outrank the Sunday read: the kind comes before the attempt
    ([("prev", "night", 2), ("own", "sunday", 1)], "sunday 1", "Recovering, but bumpy"),
    # the live box after Monday's close: Monday's own night read at the Sunday read's calledAt
    ([("own", "night", 1), ("own", "sunday", 1)], "sunday 1", "Recovering, but bumpy"),
    # two Sunday attempts at one calledAt: the later attempt
    ([("own", "sunday", 1), ("own", "sunday", 2)], "sunday 2", "Recovering, but bumpy"),
    # the day read at the Sunday read's calledAt: the Sunday read's line; the direction is the Sunday read's either way
    ([("own", "day", 1), ("own", "sunday", 1)], "sunday 1", "Recovering, but bumpy"),
    # spec §4.3's own tie, kept: the previous session's night read and the day read at one calledAt — the night read
    ([("prev", "night", 1), ("own", "day", 1)], "night 1", "Likely to fall more"),
    # and the day read's later attempt does not outrank it
    ([("prev", "night", 1), ("own", "day", 2)], "night 1", "Likely to fall more"),
])
def test_ties_at_one_called_at_sunday_then_night_then_day_then_the_later_attempt(reads, line, direction):
    at = A.at(SUN, 23, 30)
    lists = {"prev": [], "own": []}
    for where, kind, attempt in reads:
        lists[where].append(nread(kind, at, f"{kind} {attempt}", attempt=attempt,
                                  direction="recovering_rough" if kind == "sunday" else "falling_more"))
    v = brief.view(brief.for_day(brief.reads_of({"reads": lists["prev"]}), brief.reads_of({"reads": lists["own"]}),
                                 live=True))
    assert (v["line"], v["direction"]) == (line, direction)


def test_an_unknown_kind_is_skipped_and_named_and_a_read_with_no_kind_is_still_a_shape_failure():
    weekly = {"kind": "weekly", "attempt": "junk", "state": 7, "calledAt": "not a time", "answer": [1]}   # never read
    reads = brief.reads_of({"reads": [FRI_NIGHT, weekly, {**weekly, "kind": "x" * 50 + " http://regime:8006/y"}]})
    assert [r.kind for r in reads.reads] == ["night"] and reads.skipped == {"weekly", "x" * 40}
    assert brief.skipped_kinds(reads, brief.NO_READS, brief.reads_of({"reads": [SUNDAY]})) == {"weekly", "x" * 40}
    assert brief.skipped_kinds(brief.reads_of({"reads": [{**weekly, "kind": "http://regime:8006/y"}]})) == {"…"}
    for broken in ({**weekly, "kind": None}, {**weekly, "kind": ""}, {**weekly, "kind": 3}, "night"):
        with pytest.raises(market.BadAnswer):
            brief.reads_of({"reads": [FRI_NIGHT, broken]})
    # a Sunday read's direction goes through the same map: an unknown code is named, never shown
    odd = nread("sunday", A.at(SUN, 23, 30), "x", direction="sideways")
    reads = brief.for_day(brief.NO_READS, brief.reads_of({"reads": [odd]}), live=True)
    assert brief.unknown_directions(reads) == ["sideways"] and brief.view(reads)["direction"] is None


async def test_an_unknown_kind_beside_a_good_night_read_leaves_the_box_as_usual():
    weekly = {"kind": "weekly", "attempt": 1, "state": "answered", "calledAt": A.at(SUN, 23, 50),
              "answer": {"plainLine": "A weekly line."}}
    b = (await built(narrative_days(MON30, FRI, [weekly], [FRI_NIGHT]), MON30,
                     now=datetime(2026, 11, 30, 8, 0, tzinfo=UTC), live=True))["brief"]
    assert (b["status"], b["line"], b["direction"], b["note"]) == ("ok", "Friday night.", "Likely to fall more", None)


def test_direction_words_pinned_to_the_narratives_rules():
    """The four codes are market-regime's own (`narrative/rules.py` DIRECTIONS, mounted read-only at /pins on the twin
    and in CI); a new code there fails here until its words are given."""
    text = Path("/pins/market-regime/narrative/rules.py").read_text()
    line = next(x for x in text.splitlines() if x.startswith("DIRECTIONS = "))
    assert set(brief.DIRECTION_WORDS) == set(eval(line.split("=", 1)[1]))       # a tuple of string literals


@pytest.mark.parametrize("day,now,label,ago,prev,nxt", [
    (date(2026, 11, 27), EARLIER_NOW, "last_session", 1, "2026-11-25", None),       # Sunday: Friday is the last session
    # mail 027 item 2, counted from today across a weekend and a holiday: on Sun 29.11 the sessions from Wed 25.11 up
    # to today are Wed 25 and Fri 27 (Thu 26 Thanksgiving, Sat 28 closed) → 2, never 1
    (date(2026, 11, 25), EARLIER_NOW, "ago", 2, "2026-11-24", "2026-11-27"),
    (date(2026, 11, 24), EARLIER_NOW, "ago", 3, "2026-11-23", "2026-11-25"),
    # 2.11 → 27.11 is 19 sessions (5 + 5 + 5 + Mon 23, Tue 24, Wed 25, Fri 27)
    (date(2026, 11, 2), EARLIER_NOW, "ago", 19, None, "2026-11-03"),                 # the first day: ‹ is off
    # a session day counts the same way: on Tue 1.12, Fri 27.11 is Fri + Mon 30 = 2 back
    (date(2026, 11, 27), datetime(2026, 12, 1, 15, 0, tzinfo=UTC), "ago", 2, "2026-11-25", "2026-11-30"),
    # Thanksgiving Thu 26.11 (a holiday, no session): on it Wed 25.11 is "Last session", 1 back; Tue 24.11 is 2 back
    (date(2026, 11, 25), datetime(2026, 11, 26, 15, 0, tzinfo=UTC), "last_session", 1, "2026-11-24", None),
    (date(2026, 11, 24), datetime(2026, 11, 26, 15, 0, tzinfo=UTC), "ago", 2, "2026-11-23", "2026-11-25"),
    (date(2026, 11, 27), datetime(2026, 11, 30, 15, 0, tzinfo=UTC), "last_trading_day", 1, "2026-11-25", "2026-11-30"),
    (date(2026, 11, 30), datetime(2026, 12, 1, 15, 0, tzinfo=UTC), "yesterday", 1, "2026-11-27", "2026-12-01"),
])
def test_labels_and_arrows(day, now, label, ago, prev, nxt):
    f = feed.dress({"day": day.isoformat()}, now)
    assert (f["label"], f["agoSessions"], f["prevDay"], f["nextDay"]) == (label, ago, prev, nxt)


def test_unread_parts_build_unreadable_sections():
    e = Unread("answered 503")
    f = feed.build(A.TUE, feed.Parts(e, e, e, e), live=False, now=EARLIER_NOW)
    assert [f[n]["status"] for n in feed.SECTIONS] == ["unreadable"] * 4
    assert days.FIRST_DAY == date(2026, 11, 2)


# ── the reviewer's B1, B2 and M3 (one pass, 29.11) ─────────────────────────────────────────────────────────────────

async def test_a_manual_press_with_no_slot_is_ordered_by_its_check_time():
    """B1: market-regime stores a manual press with `slot_at` null (check.py:657); it is a change at its check time."""
    s = winners_day()
    s.set("/regime/day", A.regime_day(A.TUE, checks=[
        A.check(11, "market", A.at(A.TUE, 15, 0), "Falling now"),
        A.check(20, "manual", None, "Calm", checkedAt=A.at(A.TUE, 16, 0)),
        A.check(21, "market", A.at(A.TUE, 16, 1), "Calm")]), session="2026-11-24")
    m = (await built(s))["market"]
    assert m["status"] == "ok"
    assert [(c["at"], c["state"]) for c in m["changes"]] == [(A.at(A.TUE, 16, 0), "Calm"), (A.at(A.TUE, 15, 0), "Falling now")]


async def test_before_the_first_state_of_a_session_the_state_carried_over_the_night_is_now():
    """B2: Wed 02:00 New York, the night rows hold no state (the regime's night rung is not built): the state now is
    Tuesday's last, since the first row of its last run."""
    tue = A.regime_day(A.TUE, checks=[A.check(1, "market", A.at(A.TUE, 18, 0), "Recovering"),
                                      A.check(2, "market", A.at(A.TUE, 20, 38), "Falling now"),
                                      A.check(3, "settle", A.at(A.TUE, 21, 0), "Falling now")])
    wed = A.regime_day(A.WED, night=[A.check(9, "night", A.at(A.WED, 6, 45), None)])
    s = services_for(A.WED, prev=A.TUE, regime=wed, before=tue)
    f = await built(s, A.WED, now=datetime(2026, 11, 25, 7, 0, tzinfo=UTC), live=True)
    m = f["market"]
    assert m["now"] == {"state": "Falling now", "since": A.at(A.TUE, 20, 38)} and m["words"] is None
    assert m["changes"] == [] and m["newestAt"] == A.at(A.WED, 6, 45)


async def test_an_earlier_day_with_rows_but_no_state_says_so():
    s = services_for(regime=A.regime_day(A.TUE, night=[A.check(9, "night", A.at(A.TUE, 6, 45), None)]))
    m = (await built(s))["market"]
    assert (m["status"], m["now"], m["words"]) == ("ok", None, "No market state that day")


@pytest.mark.parametrize("earnings,shown", [("2026-11-24", 0), ("2026-12-01", 4), ("2026-12-02", None)])
async def test_the_earnings_warning_edges(earnings, shown):
    """R16, hold 5 from Tue 24.11: sessions after it are Wed 25 (1), Fri 27 (2), Mon 30 (3), Tue 1.12 (4), Wed 2.12 (5).
    E 4 → hold day 5, shown; E 5 → hold day 6, not shown; E 0 → "Earnings today"."""
    run = "r"
    s = services_for(run_list=A.runs((run, "morning", "completed")), chain=A.chain(asks=A.step(
        "done", finished=A.at(A.TUE, 13, 33))), asks_by_run={run: [A.ask(run, "AAA", A.at(A.TUE, 13, 31),
                                                                          earnings=earnings)]})
    assert (await built(s))["winners"]["items"][0]["earningsInDays"] == shown


async def test_todays_asks_off_and_a_skipped_step_with_cards_drawn():
    now = datetime(2026, 11, 24, 20, 0, tzinfo=UTC)                  # Tue 15:00 New York, today
    off = services_for(run_list=A.runs(("r", "manual", "completed")), asks_by_run={"r": []},
                       chain=A.chain(enabled=False))
    w = (await built(off, now=now, live=True))["winners"]
    assert (w["status"], w["words"]) == ("asks_off", "No winners today — the scanner's automatic asks were off")
    run = "r"
    skipped = services_for(run_list=A.runs((run, "morning", "completed")), asks_by_run={run: [
        A.ask(run, "AAA", A.at(A.TUE, 13, 31))]}, chain=A.chain(asks=A.step("skipped", updated=A.at(A.TUE, 21, 5))))
    w = (await built(skipped, now=now, live=True))["winners"]
    assert w["status"] == "ok" and [i["ticker"] for i in w["items"]] == ["AAA"]
    assert w["endWords"] == "The scanner stopped asking at {at}: the market did not recover in time"
    assert (w["endAt"], w["scanStopped"], w["amber"]) == (A.at(A.TUE, 21, 5), True, False)


async def test_on_a_saturday_fridays_page_says_that_day_never_today():
    """Fix-list row 5: Friday's unfinished asks and list read in Friday's past on the Saturday, never "today"."""
    fri = date(2026, 11, 27)
    s = services_for(fri, prev=A.WED, run_list=A.runs(("r", "morning", "completed")), asks_by_run={"r": []},
                     chain=A.chain(asks=A.step("running", updated=A.at(fri, 14, 0))), fall=A.fd1("list_ready"))
    f = await built(s, fri, now=datetime(2026, 11, 28, 15, 0, tzinfo=UTC), live=True)
    assert (f["winners"]["status"], f["winners"]["words"]) == ("missed",
                                                               "No winners that day — the scanner's asks did not finish")
    assert (f["fall"]["status"], f["fall"]["words"]) == ("missed", "Fall-day list was missed that day")
    # the half day: 27.11 closes 13:00 New York → "sell by the close" at 18:00 UTC (19:00 Berlin)
    assert f["fall"]["closeAt"] == "2026-11-27T18:00:00+00:00" and f["label"] == "last_session"


@pytest.mark.parametrize("level,text", [("100.05", "+0.1%"), ("100.0499", "0.0%"), ("99.95", "−0.1%"),
                                        ("99.9501", "0.0%"), ("100", "0.0%"), ("100.15", "+0.2%")])
def test_percent_rounds_half_up_and_signs_the_rounded_value(level, text):
    """R8 edges on entry 100: (100.05 − 100) ÷ 100 = +0.05 % → "+0.1%" (half-up; half-even would give "0.0%");
    +0.0499 % → "0.0%"; −0.05 % → "−0.1%"; the sign follows the rounded value, none on 0.0."""
    assert fmt.percent(level, "100") == text


def test_a_weekend_night_row_leads_into_monday():
    assert market.owner(datetime(2026, 11, 28, 8, 0, tzinfo=UTC)) == date(2026, 11, 30)     # Sat 03:00 New York


def test_the_narrative_keeps_its_paragraphs_and_loses_its_addresses():
    assert scrub.redact("One  para.\n\n\n\nTwo http://scanner:8005/x  here.") == "One para.\n\nTwo … here."
    assert scrub.words("a\nb  c") == "a b c"                                   # a stored reason stays one line


async def test_an_answer_not_in_its_shape_is_the_routes_failure_on_health():
    """M2: the page says "Fall-day list not readable", and the route's state carries the words /health shows."""
    s = services_for(fall=A.fd1("new_state"))
    src = Sources({"regime": "http://r.test", "scanner": "http://s.test"}, transport=A.transport(s))
    f = feed.build(A.TUE, await feed.read_parts(src, A.TUE), live=False, now=EARLIER_NOW)
    assert f["fall"]["status"] == "unreadable"
    st = src.states["fall"]
    assert st.ok is False and st.failed_since is not None
    assert st.last_words == "the answer is not in its shape (an unknown fall-day state 'new_state')"


async def test_a_shape_failure_is_no_good_read_and_keeps_its_first_time_while_it_repeats():
    """Reviewer M4: the refused answer's minute is never "the last good read"; a failure at every poll keeps its first
    time, so /health names it after 5 minutes."""
    good = services_for()
    clock = {"at": datetime(2026, 11, 24, 15, 0, tzinfo=UTC)}
    src = Sources({"regime": "http://r.test", "scanner": "http://s.test"}, transport=A.transport(good),
                  now=lambda: clock["at"])
    await feed.read_fall(src, A.TUE)
    good.set("/fd1/day", A.fd1("new_state"), date="2026-11-24")
    for minutes in (1, 7):
        clock["at"] = datetime(2026, 11, 24, 15, minutes, tzinfo=UTC)
        await feed.read_fall(src, A.TUE)
    st = src.states["fall"]
    assert st.last_good_at == datetime(2026, 11, 24, 15, 0, tzinfo=UTC)
    assert st.failed_since == datetime(2026, 11, 24, 15, 1, tzinfo=UTC)          # 6 min before 15:07: degraded


def test_yesterdays_unknown_name_carried_over_is_not_todays():
    """Reviewer M5: a name outside the six at yesterday's close is the state now this morning, not a name seen today."""
    before = market.Row(1, "settle", datetime(2026, 11, 24, 21, 0, tzinfo=UTC), "Panic")
    v = market.view(A.WED, [], before, live=True)
    assert v.now == ("Panic", before.slot_at) and v.unknown == ()
