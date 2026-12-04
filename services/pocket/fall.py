"""
TradingFirm — the Fall-day list section (spec docs/specs/pocket-trading.md §4.3 "Fall-day list"; mail 021 item 1): the
scanner's `GET /fd1/day` → buy, target, stop per stock and "sell by the close". No result line (mail 021: no result
lines on any day). Levels to the cent, half-up (D8: the stored levels are unrounded; the cent is the one rounding).
"""

from dataclasses import dataclass
from datetime import date, datetime

import days
import fmt
import scrub
from market import BadAnswer, instant

#: Every `scanner.fd1_days.state` (013_scanner.sql:646-647); none of them is an alert by itself.
NOT_RUN = ("no_list", "no_trigger", "skipped")
#: The list is checked from 09:25 New York (the scanner's `fd1_qqq` step); before it an empty day is "waiting".
CHECK_AT = (9, 25)


@dataclass(frozen=True)
class Trade:
    ticker: str
    buy: str
    target: str
    stop: str


@dataclass(frozen=True)
class Section:
    status: str                    # ok | none_today | waiting | checking | not_run | missed | failed
    ran_at: datetime | None
    reason: str | None             # a missed / failed day's stored reason, scrubbed
    trades: tuple


def trades_of(answer: dict) -> tuple:
    listed = answer.get("trades")
    if not isinstance(listed, list):
        raise BadAnswer("trades is not a list")
    out = []
    for t in listed:
        if not isinstance(t, dict) or not isinstance(t.get("ticker"), str) or not t["ticker"]:
            raise BadAnswer("a trade is not in its shape")
        try:
            out.append(Trade(t["ticker"], fmt.price_cents(t.get("entry")), fmt.price_cents(t.get("target")),
                             fmt.price_cents(t.get("stop"))))
        except fmt.BadNumber:
            raise BadAnswer(f"the trade {t['ticker']} lacks a level") from None
    return tuple(out)


KNOWN = ("read", "list_ready", *NOT_RUN, "missed", "failed")


def check(answer: dict) -> dict:
    """The answer's shape, checked where it is read (feed.read_fall), so a wrong one is the route's /health line."""
    d = answer.get("day")
    if d is not None:
        if not isinstance(d, dict) or d.get("state") not in KNOWN:
            raise BadAnswer(f"an unknown fall-day state {d.get('state') if isinstance(d, dict) else d!r}")
        if d.get("readAt"):
            instant(d["readAt"])
    trades_of(answer)
    return answer


def section(day: date, answer: dict, *, live: bool, now: datetime) -> Section:
    """The section of `day` from its `/fd1/day` answer. `live` = the session of now: before 09:25 New York an empty day
    is waiting; an earlier day, or today past it, is "did not run"."""
    d = answer.get("day")
    if d is not None and not isinstance(d, dict):
        raise BadAnswer("day is not in its shape")
    trades = trades_of(answer)
    if d is None:
        early = live and now < days.at_ny(day, *CHECK_AT)
        return Section("waiting" if early else "not_run", None, None, ())
    state = d.get("state")
    ran_at = instant(d["readAt"]) if d.get("readAt") else None
    if state == "read":
        return Section("ok" if trades else "none_today", ran_at, None, trades)
    if state == "list_ready":
        return Section("checking" if live else "missed", None, None, ())
    if state in NOT_RUN:
        return Section("not_run", None, None, ())
    if state in ("missed", "failed"):
        return Section(state, ran_at, scrub.words(d.get("reason")), trades)
    raise BadAnswer(f"an unknown fall-day state {state!r}")
