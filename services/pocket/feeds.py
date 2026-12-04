"""
TradingFirm — the feeds every phone is served (spec docs/specs/pocket-trading.md §4.2, §8.2; R3; mail 021 item 4).

One poller, `Feeds.run`: today's session is read and its feed rebuilt once a minute, whether or not a phone is open, and
every phone is served that one built feed — ten phones refreshing cause no read at all. The market state is read once a
minute around the clock (`/regime/day` with `since`, rows merged by id; a whole read after a gap of more than 2 minutes,
e.g. the Mac woke up); the scanner's routes once a minute inside the poll window (03:30–20:30 New York on a session) and
every 10 minutes outside it; the brief (N2) every 10 minutes. After each build, `on_built` (the events) runs on the
same reads.

An earlier day is read once, on its first view, one build at a time, and kept in a small LRU of 30 days. A day with a
section that could not be read is served but not kept, so the next view reads it again.

Waits are wall-clock chunks of at most 60 s (Docker's clock stops while the Mac sleeps).
"""

import asyncio
import logging
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone

import brief
import days
import feed
import market
from sources import Unread

log = logging.getLogger("pocket.feeds")

POLL_S = 60
GAP = timedelta(minutes=2)
SINCE_BACK = timedelta(minutes=2)
SCANNER_OUTSIDE = timedelta(minutes=10)
BRIEF_EVERY = timedelta(minutes=10)
KEEP_DAYS = 30
#: How long a phone's first request waits for the poller's first build after a start.
FIRST_BUILD_WAIT_S = 20.0
NOT_READ = object()
#: At most this many unknown narrative read kinds are named on /health; past it one "… more not listed" (reviewer M3).
UNKNOWN_KINDS_MAX = 20
MORE_KINDS = "… more not listed"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Feeds:
    def __init__(self, sources, now=utc_now, on_built=None):
        self.sources = sources
        self.now = now
        self.on_built = on_built                 # async (day, parts, now) — the events (main.py); None on the twin
        self.today: dict | None = None           # today's built feed (undressed)
        self.ready = asyncio.Event()
        self.started_at: datetime | None = None
        self.last_poll_at: datetime | None = None
        self.last_error: str | None = None
        self.unknown_states: tuple = ()
        self.unknown_directions: list = []
        #: narrative read kinds this version skipped since its start, today's or an earlier day's (mail 031 item 1):
        #: kept until a restart, because only a version that knows the kind can show it
        self.unknown_kinds: set = set()
        self.unknown_kinds_more = False          # a kind past UNKNOWN_KINDS_MAX was met and not named
        self._rows: dict[date, dict] = {}        # session → {check id: market.Row}
        self._before: dict[date, object] = {}    # session → the previous session's last stated row (or Unread)
        self._parts: dict = {}                   # (session, name) → (read at, value)
        self.kept: OrderedDict[date, dict] = OrderedDict()
        self._without_n2: set = set()            # kept days built while N2 was not served
        self._building: dict[date, asyncio.Task] = {}
        self._one_build = asyncio.Lock()

    # ── today ───────────────────────────────────────────────────────────────────────────────────────────────────────

    async def _regime(self, session: date, now: datetime, gap: bool):
        """Merge one session's rows; a whole read on its first poll and after a gap, else only rows since the newest."""
        rows = self._rows.get(session)
        since = None
        if rows and not gap:
            since = max(r.slot_at for r in rows.values()) - SINCE_BACK
        got = await feed.read_regime(self.sources, session, since)
        if isinstance(got, Unread):
            return got
        if since is None:
            self._rows[session] = dict(got)
        else:
            self._rows[session] = {**rows, **got}
        return None

    async def _market(self, day: date, now: datetime, gap: bool):
        sessions = [day]
        nxt = days.following(day)
        if nxt is not None and now >= days.bounds(day)[1]:
            sessions.append(nxt)                 # tonight's night rows lead into the next session (D13)
        for s in sessions:
            failed = await self._regime(s, now, gap)
            if failed is not None:
                return failed
        before = self._before.get(day, NOT_READ)
        if before is NOT_READ or isinstance(before, Unread):       # None (a day with no stated row) is an answer
            before = await feed.read_before(self.sources, day)
            self._before[day] = before
            if isinstance(before, Unread):
                return before
        merged = {}                              # a row in both sessions' spans (a close → 20:00 New York) is one row
        for s in sessions:
            merged.update(self._rows[s])
        return list(merged.values()), before

    async def _every(self, day: date, name: str, now: datetime, every: timedelta, read):
        """A part read at most once per `every`; a failed read is tried again at the next poll."""
        got = self._parts.get((day, name))
        if got is not None and not isinstance(got[1], Unread) and now - got[0] < every:
            return got[1]
        value = await read()
        self._parts[(day, name)] = (now, value)
        return value

    def _name_kinds(self, sessions) -> None:
        """Mail 031 item 1: the narrative read kinds both sessions' reads skipped, named once on /health, kept until a
        restart; at most UNKNOWN_KINDS_MAX names, any further one only marks "more" (reviewer M3)."""
        for kind in sorted(brief.skipped_kinds(*sessions) - self.unknown_kinds):
            if len(self.unknown_kinds) >= UNKNOWN_KINDS_MAX:
                self.unknown_kinds_more = True
                return
            self.unknown_kinds.add(kind)

    def unknown_kinds_named(self) -> list[str]:
        """/health's `unknownReadKinds`: the names in order, then MORE_KINDS once any kind went unnamed."""
        return sorted(self.unknown_kinds) + ([MORE_KINDS] if self.unknown_kinds_more else [])

    def _forget_other_days(self, day: date) -> None:
        nxt = days.following(day)
        for s in [s for s in self._rows if s not in (day, nxt)]:
            del self._rows[s]
        for s in [s for s in self._before if s != day]:
            del self._before[s]
        for k in [k for k in self._parts if k[0] != day]:
            del self._parts[k]

    async def poll(self) -> dict:
        """One poll: today's reads, today's feed rebuilt, then the events on the same reads."""
        now = self.now()
        day = days.session_of(now)
        gap = self.last_poll_at is None or now - self.last_poll_at > GAP
        self._forget_other_days(day)
        scanner_every = timedelta(0) if days.in_poll_window(now) else SCANNER_OUTSIDE
        parts = feed.Parts(
            brief=await self._every(day, "brief", now, BRIEF_EVERY, lambda: feed.read_brief(self.sources, day)),
            market=await self._market(day, now, gap),
            winners=await self._every(day, "winners", now, scanner_every, lambda: feed.read_winners(self.sources, day)),
            fall=await self._every(day, "fall", now, scanner_every, lambda: feed.read_fall(self.sources, day)))
        built = feed.keep_good(feed.build(day, parts, live=True, now=now), self.today)
        self.today = built
        self.last_poll_at = now
        if not isinstance(parts.market, Unread):
            self.unknown_states = market.view(day, *parts.market, live=True).unknown
        if parts.brief is not None and not isinstance(parts.brief, Unread):
            self.unknown_directions = brief.unknown_directions(brief.for_day(*parts.brief, live=True))
            self._name_kinds(parts.brief)
            if self._without_n2:
                self._n2_served()
        self.ready.set()
        if self.on_built is not None:
            await self.on_built(day, parts, now)
        return built

    async def run(self) -> None:
        """The poller: a poll each minute, never ending on an error (it is said on /health)."""
        self.started_at = self.now()
        while True:
            started = self.now()
            try:
                await self.poll()
                self.last_error = None
            except Exception as e:  # noqa: BLE001 — the loop must outlive a surprise; /health says it
                self.last_error = f"the poll failed ({type(e).__name__})"
                log.exception("the poll failed")
            spent = (self.now() - started).total_seconds()
            await asyncio.sleep(max(1.0, min(60.0, POLL_S - spent)))

    # ── any day a phone asks for ────────────────────────────────────────────────────────────────────────────────────

    async def day_feed(self, day: date | None) -> dict | None:
        """The served feed of `day` (None = today), dressed for now; None while today's first build has not come."""
        now = self.now()
        current = days.session_of(now)
        if day is None or day == current:
            if self.today is None:
                try:
                    await asyncio.wait_for(self.ready.wait(), FIRST_BUILD_WAIT_S)
                except asyncio.TimeoutError:
                    return None
            return feed.dress(self.today, now)
        if day in self.kept:
            self.kept.move_to_end(day)
            return feed.dress(self.kept[day], now)
        task = self._building.get(day)
        if task is None:
            task = asyncio.get_running_loop().create_task(self._build(day))
            self._building[day] = task
            task.add_done_callback(lambda _t: self._building.pop(day, None))
        return feed.dress(await asyncio.shield(task), now)

    async def _build(self, day: date) -> dict:
        async with self._one_build:                      # one earlier-day build at a time
            if day in self.kept:
                return self.kept[day]
            parts = await feed.read_parts(self.sources, day)
            if isinstance(parts.brief, tuple):
                self._name_kinds(parts.brief)
            built = feed.build(day, parts, live=False, now=self.now())
            if all(built[s]["status"] != "unreadable" for s in feed.SECTIONS):
                self.kept[day] = built
                if parts.brief is None:                  # N2 not served: read again once it is (brief §2.8)
                    self._without_n2.add(day)
                while len(self.kept) > KEEP_DAYS:
                    self._without_n2.discard(self.kept.popitem(last=False)[0])
            return built

    def _n2_served(self) -> None:
        """N2 answered today's poll: the kept days built while it was not served are read again on their next view."""
        for day in self._without_n2:
            self.kept.pop(day, None)
        self._without_n2.clear()
