"""
TradingFirm — the Market state section (spec docs/specs/pocket-trading.md §4.3, D13): the regime's stored check rows read
from `/regime/day`, one owner for every night row, the changes of a day and the state now. Pure functions over typed
rows; nothing here judges a state — its name is carried as it is stored. The late-reading amber of the spec (W1) is
dropped with mail 021 (chat 2's mail 023): the box shows the newest reading's time in grey.
"""

from dataclasses import dataclass
from datetime import date, datetime

import days

#: The six contract names (R6); any other is carried as it is, notified as "Market state: <name>" and said on /health.
STATES = ("Crash", "Falling now", "Recovering", "Choppy", "Normal", "Calm")
#: The states a change into is an alert (D2, the ones notified). Normal and Calm are never notified.
ALERT_STATES = ("Crash", "Falling now", "Recovering", "Choppy")
DAY_KINDS = ("premarket", "market", "settle", "manual")
NIGHT = "night"


class BadAnswer(ValueError):
    """The answer is not in the shape `/regime/day` has."""


@dataclass(frozen=True)
class Row:
    id: int
    kind: str
    slot_at: datetime
    state: str | None


def instant(text) -> datetime:
    """An ISO instant with its offset, else BadAnswer."""
    try:
        at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        raise BadAnswer(f"not a time: {text!r}") from None
    if at.tzinfo is None or at.utcoffset() is None:
        raise BadAnswer(f"a time without its zone: {text!r}")
    return at


def rows_of(answer: dict) -> dict[int, Row]:
    """Every check row of a `/regime/day` answer by its id (the dedupe key of an overlapping read)."""
    out = {}
    for name in ("checks", "night"):
        listed = answer.get(name)
        if not isinstance(listed, list):
            raise BadAnswer(f"{name} is not a list")
        for r in listed:
            if not isinstance(r, dict) or isinstance(r.get("id"), bool) or not isinstance(r.get("id"), int):
                raise BadAnswer(f"a row of {name} without its id")
            kind = r.get("kind")
            if kind not in (*DAY_KINDS, NIGHT):
                continue                                          # a kind this page knows nothing of carries no state
            state = r.get("state")
            # a manual press is stored with no slot (market-regime check.py:657); the regime orders it by its check time
            # (db.py: COALESCE(slot_at, checked_at)), and so does this page (reviewer B1)
            at = r.get("slotAt") or r.get("checkedAt")
            out[r["id"]] = Row(r["id"], kind, instant(at), state if isinstance(state, str) and state else None)
    return out


def owner(slot_at: datetime) -> date | None:
    """The session a night row leads into: the first whose open comes after the slot (reviewer NB1). Example: Tue 18:15 New
    York → Wed; Sat 03:00 → Mon."""
    day = days.session_of(slot_at)
    while day is not None and days.bounds(day)[0] <= slot_at:
        day = days.following(day)
    return day


def belongs(r: Row, day: date) -> bool:
    """A check row belongs to the session of its slot, a night row to the session that owns it."""
    return (owner(r.slot_at) if r.kind == NIGHT else days.session_of(r.slot_at)) == day


def day_rows(rows, day: date) -> list[Row]:
    """The stated rows of `day`: its own checks and the night rows it owns, in slot order."""
    return sorted((r for r in rows if r.state is not None and belongs(r, day)), key=lambda r: (r.slot_at, r.id))


def last_stated(rows, day: date) -> Row | None:
    """The first row of `day`'s last run of one state (its checks, never a night row): the next session's first state is
    compared with its state, and until that session states anything, it is the state now, since its time (reviewer B2).
    Example: Tue settles "Falling now", stated so since 15:38 New York → that 15:38 row."""
    mine = sorted((r for r in rows if r.kind != NIGHT and r.state is not None and belongs(r, day)),
                  key=lambda r: (r.slot_at, r.id))
    if not mine:
        return None
    start = mine[-1]
    for r in reversed(mine):
        if r.state != mine[-1].state:
            break
        start = r
    return start


def changes_of(stated: list[Row], before: Row | None) -> list[Row]:
    """The rows whose state differs from the stated row before them. With nothing before the first row, it is the day's
    opening state, not a change."""
    out, last = [], before
    for r in stated:
        if last is not None and r.state != last.state:
            out.append(r)
        last = r
    return out


def tonight(rows, day: date) -> list[Row]:
    """The stated night rows after `day`'s close (owned by the next session, D13) — shown on `day`'s page while it is
    the session of now."""
    nxt = days.following(day)
    if nxt is None:
        return []
    closed = days.bounds(day)[1]
    return [r for r in day_rows(rows, nxt) if r.kind == NIGHT and r.slot_at >= closed]


def change_rows(day: date, rows, before: Row | None, *, live: bool) -> list[Row]:
    """The one rule for the page and the notifications: `day`'s changes, and for the session of now also tonight's."""
    rows = list(rows)
    stated = day_rows(rows, day)
    out = changes_of(stated, before)
    if live:
        out += changes_of(tonight(rows, day), stated[-1] if stated else before)
    return out


@dataclass(frozen=True)
class View:
    status: str                              # ok | not_running
    now: tuple | None                        # (state, since)
    newest_at: datetime | None
    alerts: int
    changes: tuple                           # of (at, state, night)
    unknown: tuple                           # state names outside STATES


def view(day: date, rows, before: Row | None, *, live: bool) -> View:
    """The section of `day`. `rows` = every row read for it (its own answer's; for today also the next session's); `before`
    = the previous session's last stated row. `live` (the session of now): `now` is the newest stated reading whichever
    session owns it, and tonight's changes — the next session's — are listed too (D13)."""
    rows = list(rows)
    changes = change_rows(day, rows, before, live=live)
    run = day_rows(rows, day) + (tonight(rows, day) if live else [])
    shown = list(run)                                # this page's own rows: the unknown names are counted on these only
    if live and before is not None and (not run or run[0].state == before.state):
        run = [before, *run]                         # the state carried over the night is the state now (reviewer B2)
    now = None
    if run:
        since = run[-1]                              # of the rows this page shows: a run older than them starts at the first
        for r in reversed(run):
            if r.state != run[-1].state:
                break
            since = r
        now = (run[-1].state, since.slot_at)
    nxt = days.following(day) if live else None
    mine = [r for r in rows if belongs(r, day) or (nxt is not None and r.kind == NIGHT and belongs(r, nxt))]
    newest_at = max((r.slot_at for r in mine), default=None)
    return View(status="ok" if mine else "not_running", now=now, newest_at=newest_at,
                alerts=sum(r.state in ALERT_STATES or r.state not in STATES for r in changes),
                changes=tuple((r.slot_at, r.state, r.kind == NIGHT) for r in changes),
                unknown=tuple(sorted({r.state for r in shown if r.state not in STATES})))   # reviewer M5
