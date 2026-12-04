"""
TradingFirm — PocketTrading's days (spec docs/specs/pocket-trading.md §4.2, §7; R13): a day is an XNYS session by its New
York date. Everything that is "the session of now", a session's bounds, the day before or after, the day's label and the
poll window is decided here, from the calendar the services use (`exchange_calendars`, the same pin).
"""

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import exchange_calendars
import pandas as pd

NY = ZoneInfo("America/New_York")
#: The window in which today's scanner reads are repeated every minute (spec §8.2), New York time, on a session day.
WINDOW_START, WINDOW_END = time(3, 30), time(20, 30)
#: The oldest day the arrows reach (R13, simplified by mail 021): the first session after scanner-v2 went live
#: (01.11.2026); every source serves its rows from it on. ‹ is off on it, and a day before it is never read.
FIRST_DAY = date(2026, 11, 2)


@lru_cache(maxsize=1)
def _xnys():
    return exchange_calendars.get_calendar("XNYS")


def _sessions():
    return _xnys().sessions


def first_known() -> date:
    return _sessions()[0].date()


def last_known() -> date:
    return _sessions()[-1].date()


def ny_date(now: datetime) -> date:
    return now.astimezone(NY).date()


def is_session(day: date) -> bool:
    return first_known() <= day <= last_known() and _xnys().is_session(pd.Timestamp(day))


def session_of(now: datetime) -> date:
    """The session of now: today's New York date when it is a session, else the last session before it."""
    return _session_on(ny_date(now))


@lru_cache(maxsize=4096)
def _session_on(day: date) -> date:
    return _xnys().date_to_session(pd.Timestamp(day), direction="previous").date()


def previous(day: date) -> date | None:
    """The session before `day`; None at the calendar's first."""
    at = _sessions().searchsorted(pd.Timestamp(day))
    return _sessions()[at - 1].date() if at > 0 else None


def following(day: date) -> date | None:
    """The session after `day`; None at the calendar's last."""
    at = _sessions().searchsorted(pd.Timestamp(day), side="right")
    return _sessions()[at].date() if at < len(_sessions()) else None


@lru_cache(maxsize=2048)
def bounds(day: date) -> tuple[datetime, datetime]:
    """A session's open and close as aware UTC instants (a half day's 13:00 New York close comes from the calendar)."""
    stamp = pd.Timestamp(day)
    return (_xnys().session_open(stamp).to_pydatetime(), _xnys().session_close(stamp).to_pydatetime())


def is_early_close(day: date) -> bool:
    """A session that closes before 16:00 New York."""
    return bounds(day)[1].astimezone(NY).time() < time(16, 0)


def count_after(first: date, last: date) -> int:
    """How many sessions lie after `first`, up to and including `last`; 0 when `last` is not after `first`."""
    s = _sessions()
    return max(0, int(s.searchsorted(pd.Timestamp(last), side="right") - s.searchsorted(pd.Timestamp(first), side="right")))


def at_ny(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), NY)


def in_poll_window(now: datetime) -> bool:
    local = now.astimezone(NY)
    return is_session(local.date()) and WINDOW_START <= local.time() < WINDOW_END


def label(day: date, now: datetime) -> tuple[str, int]:
    """(label, trading days ago) of a shown session (D1, mail 006 note 3). On a weekend or a holiday the last session is
    "last_session". The count is the sessions from the shown day up to today, today not counted (mail 027 item 2): on
    Sun 29.11, Fri 27.11 is 1 back and Wed 25.11 is 2 back (Fri, then Wed; Thu 26.11 was closed)."""
    today = ny_date(now)
    current = session_of(now)
    ago = count_after(day, current) + (0 if current == today else 1)
    if day == current:
        return ("today", 0) if current == today else ("last_session", ago)
    if current == today and ago == 1:
        return ("yesterday" if day == today - timedelta(days=1) else "last_trading_day"), 1
    return "ago", ago


def parse(text) -> date | None:
    """`YYYY-MM-DD` exactly → a date, else None (never a lenient form)."""
    if not isinstance(text, str) or len(text) != 10:
        return None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return None
    return day if day.isoformat() == text else None
