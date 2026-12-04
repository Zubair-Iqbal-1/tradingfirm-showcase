"""
TradingFirm — PocketTrading's request limits (spec docs/specs/pocket-trading.md §6). Every number here is the spec's.

Behind Funnel and Docker every caller reads as one address, so there is no per-address limit: limits are per link,
taken after the token check, and the strangers' bucket only counts refused requests (it refuses nobody — past its
number the refusals are no longer logged one by one). In memory, one process (§2's one-machine assumption).
"""

import time
from dataclasses import dataclass, field

#: Per link: 120 requests a minute, burst 40 (a page open is about 8 requests).
LINK_PER_MINUTE = 120
LINK_BURST = 40
#: Subscription writes per link: 20 an hour.
WRITES_PER_HOUR = 20
#: Earlier days a link may have read from the services (not yet kept): 10 a minute — one is about 7 GETs (spec §6).
UNKEPT_DAYS_PER_MINUTE = 10
#: Refused requests, all strangers together: 300 a minute logged one by one, then one count line a minute.
STRANGERS_PER_MINUTE = 300


@dataclass
class Bucket:
    """A token bucket: `rate` tokens per `per` seconds, at most `burst` held."""
    rate: float
    per: float
    burst: float
    tokens: float = field(default=-1.0)
    at: float = field(default=-1.0)

    def take(self, now: float) -> bool:
        if self.at < 0:
            self.tokens, self.at = self.burst, now
        self.tokens = min(self.burst, self.tokens + (now - self.at) * self.rate / self.per)
        self.at = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


class Limits:
    """The limits (per link: requests, writes, unkept earlier days; strangers' refusals); `clock` is injected (tests set
    it). Buckets per link are created on first use."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._links: dict[int, Bucket] = {}
        self._writes: dict[int, Bucket] = {}
        self._days: dict[int, Bucket] = {}
        self._minute: int | None = None
        self.refused_this_minute = 0
        self.refused_unlogged = 0                 # this minute's refusals past STRANGERS_PER_MINUTE
        #: The minute that ended last: (refused, not logged one by one) — /health shows it; `rollover` hands it to the
        #: guard once, for its one count line a minute (reviewer M1).
        self.last_minute: tuple[int, int] = (0, 0)
        self._rolled: tuple[int, int] | None = None

    def link_ok(self, link_id: int) -> bool:
        bucket = self._links.setdefault(link_id, Bucket(LINK_PER_MINUTE, 60.0, LINK_BURST))
        return bucket.take(self.clock())

    def write_ok(self, link_id: int) -> bool:
        bucket = self._writes.setdefault(link_id, Bucket(WRITES_PER_HOUR, 3600.0, WRITES_PER_HOUR))
        return bucket.take(self.clock())

    def day_ok(self, link_id: int) -> bool:
        bucket = self._days.setdefault(link_id, Bucket(UNKEPT_DAYS_PER_MINUTE, 60.0, UNKEPT_DAYS_PER_MINUTE))
        return bucket.take(self.clock())

    def stranger(self) -> bool:
        """Count one refused request; True while it may still be logged one by one this minute."""
        minute = int(self.clock() // 60)
        if minute != self._minute:
            if self._minute is not None:
                self.last_minute = (self.refused_this_minute, self.refused_unlogged)
                self._rolled = self.last_minute
            self._minute, self.refused_this_minute, self.refused_unlogged = minute, 0, 0
        self.refused_this_minute += 1
        if self.refused_this_minute <= STRANGERS_PER_MINUTE:
            return True
        self.refused_unlogged += 1
        return False

    def rollover(self) -> tuple[int, int] | None:
        """The minute that just ended, once — (refused, not logged one by one) — when some were not logged; else None.
        Its line is written at the first refusal of a later minute."""
        rolled, self._rolled = self._rolled, None
        return rolled if rolled and rolled[1] else None
