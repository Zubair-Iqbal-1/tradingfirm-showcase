"""
TradingFirm — one day's feed (spec docs/specs/pocket-trading.md §3.2, §4.2; R2; mail 021 items 1–2).

`read_parts` reads one session from the services (through `sources.py` only); `build` makes the feed **field by field**
from the typed reads — no answer, `dict` copy or spread of an upstream object reaches it — and `FEED_FIELDS` is the one
list of what may leave: `outside(feed)` names any other key at any level (pinned by tests/test_feed.py). `dress` adds
what depends on the moment it is served (the day's label and the arrows).

Sections fail alone (§2.4): a source that cannot be read gives that section `status: "unreadable"`; the poller then
serves the last good copy of it with `unreadable: true` and its `readAt` (feeds.py). Words for the page are made here,
so the page's own files never carry the system's names.
"""

from dataclasses import dataclass
from datetime import date, datetime

import brief
import days
import fall
import market
import winners
from sources import NotServed, Unread

V = 1
#: The one allowlist (R2). A leaf is None, an object a dict, a list of objects a one-item list.
_SECTION = {"status": None, "words": None, "amber": None, "readAt": None, "unreadable": None}
FEED_FIELDS = {
    "v": None, "day": None, "label": None, "agoSessions": None, "prevDay": None, "nextDay": None, "open": None,
    "close": None, "builtAt": None, "live": None,
    "brief": {**_SECTION, "at": None, "line": None, "direction": None, "directionAt": None, "directionWhy": None,
              "text": None, "textKind": None, "note": None},
    "market": {**_SECTION, "newestAt": None, "now": {"state": None, "since": None}, "alerts": None,
               "changes": [{"at": None, "state": None, "night": None}]},
    "winners": {**_SECTION, "scanAt": None, "scanStopped": None, "endWords": None, "endAt": None,
                "items": [{"ticker": None, "company": None, "holdDays": None, "entry": None, "stop": None,
                           "stopPct": None, "t1": None, "t1Pct": None, "t2": None, "t2Pct": None,
                           "earningsInDays": None, "tag": None, "tagAt": None, "runAt": None, "runKind": None,
                           "readable": None}]},
    "fall": {**_SECTION, "ranAt": None, "closeAt": None,
             "items": [{"ticker": None, "buy": None, "target": None, "stop": None}]},
}
SECTIONS = ("brief", "market", "winners", "fall")
NAMES = {"brief": "Brief", "market": "Market state", "winners": "Winners", "fall": "Fall-day list"}


def outside(value, fields=FEED_FIELDS, path="") -> list[str]:
    """Every key of `value` that the allowlist does not name, at any level (empty = the feed may leave)."""
    found = []
    if isinstance(fields, dict):
        if value is None:
            return found
        if not isinstance(value, dict):
            return [path or "/"]
        for k, v in value.items():
            if k not in fields:
                found.append(f"{path}.{k}" if path else k)
            else:
                found += outside(v, fields[k], f"{path}.{k}" if path else k)
    elif isinstance(fields, list):
        if not isinstance(value, list):
            return [path]
        for i, item in enumerate(value):
            found += outside(item, fields[0], f"{path}[{i}]")
    elif isinstance(value, (dict, list)):
        found.append(path)                                    # a leaf that carries an object
    return found


def iso(at: datetime | None) -> str | None:
    return None if at is None else at.isoformat()


# ── reading one session ─────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Parts:
    """One session's typed reads. Each is its value or the `Unread` that stopped it."""
    brief: object          # (brief.SessionReads before, own) | None (N2 not served) | Unread
    market: object         # (rows: list[market.Row], before: market.Row | None) | Unread
    winners: object        # (runs, asks, chain) | Unread
    fall: object           # the `/fd1/day` answer | Unread


def _parsed(sources, name: str, parse, answer):
    """A route's answer through its typed reader; one not in its shape is that route's failure — on the page as the
    section's "not readable" and on /health by the route's name (reviewer M2), never an empty answer."""
    try:
        return parse(answer)
    except market.BadAnswer as e:
        raise sources.shape_failed(name, f"the answer is not in its shape ({e})") from None


async def read_brief(sources, day: date):
    """The narrative reads a day's box takes (N2): the previous session's and the day's own; None while not served."""
    prev = days.previous(day)
    try:
        own = _parsed(sources, "narrative", brief.reads_of, await sources.get("narrative", session=day.isoformat()))
        before = _parsed(sources, "narrative", brief.reads_of,
                         await sources.get("narrative", session=prev.isoformat())) if prev else brief.NO_READS
    except NotServed:
        return None
    except Unread as e:
        return e
    return before, own


async def read_regime(sources, day: date, since: datetime | None = None):
    """One `/regime/day` read → its rows by id, or `Unread`."""
    try:
        answer = await sources.get("regime_day", session=day.isoformat(), since=iso(since))
        return _parsed(sources, "regime_day", market.rows_of, answer)
    except Unread as e:
        return e


async def read_before(sources, day: date):
    """The previous session's last stated row (the first state of `day` is compared with it)."""
    prev = days.previous(day)
    if prev is None or prev < days.FIRST_DAY:
        return None
    rows = await read_regime(sources, prev)
    return rows if isinstance(rows, Unread) else market.last_stated(rows.values(), prev)


async def read_winners(sources, day: date):
    try:
        runs = _parsed(sources, "runs", winners.runs_of, await sources.get("runs", date=day.isoformat()))
        chain = _parsed(sources, "chain", winners.chain_of, await sources.get("chain", date=day.isoformat()))
        asks = []
        for r in runs:
            asks += _parsed(sources, "asks", winners.asks_of, await sources.get("asks", runId=r.id))
    except Unread as e:
        return e
    return runs, asks, chain


async def read_fall(sources, day: date):
    try:
        return _parsed(sources, "fall", fall.check, await sources.get("fall", date=day.isoformat()))
    except Unread as e:
        return e


async def read_parts(sources, day: date) -> Parts:
    """An earlier day, read whole and once (the poller reads today its own way, feeds.py)."""
    rows = await read_regime(sources, day)
    before = await read_before(sources, day) if not isinstance(rows, Unread) else None
    mkt = rows if isinstance(rows, Unread) else before if isinstance(before, Unread) else (list(rows.values()), before)
    return Parts(await read_brief(sources, day), mkt, await read_winners(sources, day), await read_fall(sources, day))


# ── building, field by field ────────────────────────────────────────────────────────────────────────────────────────

def _unreadable(name: str) -> dict:
    return {"status": "unreadable", "words": f"{NAMES[name]} not readable", "amber": True, "readAt": None,
            "unreadable": True}


def _good(status: str, words: str | None, built_at: datetime, amber: bool = False) -> dict:
    return {"status": status, "words": words, "amber": amber, "readAt": iso(built_at), "unreadable": False}


def brief_section(part, day: date, *, live: bool, built_at: datetime) -> dict:
    if isinstance(part, Unread):
        return _unreadable("brief")
    reads = None if part is None else brief.for_day(part[0], part[1], live=live)
    v = brief.view(reads)
    words = {"not_running": "Brief not running yet", "not_ready": "No brief today: the read did not finish"}
    return {**_good(v["status"], words.get(v["status"]), built_at), "at": iso(v["at"]), "line": v["line"],
            "direction": v["direction"], "directionAt": iso(v["directionAt"]), "directionWhy": v["directionWhy"],
            "text": v["text"], "textKind": v["textKind"], "note": v["note"]}


def market_section(part, day: date, *, live: bool, today: bool, built_at: datetime) -> dict:
    if isinstance(part, Unread):
        return _unreadable("market")
    rows, before = part
    v = market.view(day, rows, before, live=live)
    if v.status != "ok":
        words = "Market state not running yet" if today else "No market reading that day"
    else:                                            # rows, but none with a state (the regime's night rows today)
        words = None if v.now is not None else "No market state yet today" if today else "No market state that day"
    return {**_good(v.status, words, built_at), "newestAt": iso(v.newest_at),
            "now": None if v.now is None else {"state": v.now[0], "since": iso(v.now[1])}, "alerts": v.alerts,
            "changes": [{"at": iso(at), "state": state, "night": night} for at, state, night in reversed(v.changes)]}


#: The words of each winners status: (today, an earlier day). Grey unless named in WINNERS_AMBER.
WINNERS_WORDS = {
    "waiting": ("Winners come after the scan", "Winners come after the scan"),
    "no_run": ("No winners today — the scanner has not run", "No winners that day — the scanner did not run"),
    "no_go": ("No winners today", "No winners that day"),
    "skipped": ("No winners today — the scanner skipped its asks: the market did not recover in time",
                "No winners that day — the scanner skipped its asks: the market did not recover in time"),
    "missed": ("No winners today — the scanner's asks did not finish",
               "No winners that day — the scanner's asks did not finish"),
    "asks_off": ("No winners today — the scanner's automatic asks were off",
                 "No winners that day — the scanner's automatic asks were off"),
    "none_asked": ("No winners today — no stock was asked", "No winners that day — no stock was asked"),
}
WINNERS_AMBER = ("missed",)


def winners_section(part, day: date, *, live: bool, today: bool, now: datetime, built_at: datetime) -> dict:
    if isinstance(part, Unread):
        return _unreadable("winners")
    runs, asks, chain = part
    # waiting and "did not finish today" are today's words only: on a weekend, Friday is "that day" (fix-list row 5)
    s = winners.section(day, runs, asks, chain, live=today, now=now)
    words = WINNERS_WORDS[s.status][0 if today else 1] if s.status != "ok" else None
    items = []
    for c in s.cards:
        lv = winners.levels(c, day)
        items.append({"ticker": c.ask.ticker, "company": winners.company(c.ask.name), "holdDays": lv["holdDays"],
                      "entry": lv["entry"], "stop": lv["stop"], "stopPct": lv["stopPct"], "t1": lv["t1"],
                      "t1Pct": lv["t1Pct"], "t2": lv["t2"], "t2Pct": lv["t2Pct"], "earningsInDays": lv["earningsInDays"],
                      "tag": c.tag, "tagAt": iso(c.tag_at), "runAt": iso(c.run_at), "runKind": c.run_kind,
                      "readable": lv["readable"]})
    # the line below the cards when the asks step ended early ("{at}" is the page's to fill with the phone's time)
    end_words = s.end_words if s.cards else None
    amber = s.status in WINNERS_AMBER or end_words in (winners.ENDED_MISSED, winners.ENDED_MISSED_EARLIER)
    return {**_good(s.status, words, built_at, amber), "scanAt": iso(s.scan_at), "scanStopped": s.scan_stopped,
            "endWords": end_words, "endAt": iso(s.end_at), "items": items}


FALL_WORDS = {
    "waiting": "Fall-day list is checked 5 min before the open",
    "checking": "Fall-day list is being checked",
    "none_today": "Fall-day list ran: no stock {day}",
    "not_run": "Fall-day list did not run {day}",
    "missed": "Fall-day list was missed {day}",
    "failed": "Fall-day list failed {day}",
}
FALL_AMBER = ("missed", "failed")


def fall_section(part, day: date, *, live: bool, today: bool, now: datetime, built_at: datetime) -> dict:
    if isinstance(part, Unread):
        return _unreadable("fall")
    try:
        s = fall.section(day, part, live=today, now=now)       # checked in read_fall; today's words on today only
    except market.BadAnswer:
        return _unreadable("fall")
    words = FALL_WORDS.get(s.status)
    words = words.format(day="today" if today else "that day") if words else None
    if words and s.reason:
        words = f"{words}: {s.reason}"
    return {**_good(s.status, words, built_at, s.status in FALL_AMBER), "ranAt": iso(s.ran_at),
            "closeAt": iso(days.bounds(day)[1]),
            "items": [{"ticker": t.ticker, "buy": t.buy, "target": t.target, "stop": t.stop} for t in s.trades]}


def build(day: date, parts: Parts, *, live: bool, now: datetime) -> dict:
    """The feed of `day` built at `now`. `live` = `day` is the session of now (waiting states, tonight's changes)."""
    today = live and days.ny_date(now) == day
    opened, closed = days.bounds(day)
    return {"v": V, "day": day.isoformat(), "open": iso(opened), "close": iso(closed), "builtAt": iso(now),
            "live": live,
            "brief": brief_section(parts.brief, day, live=live, built_at=now),
            "market": market_section(parts.market, day, live=live, today=today, built_at=now),
            "winners": winners_section(parts.winners, day, live=live, today=today, now=now, built_at=now),
            "fall": fall_section(parts.fall, day, live=live, today=today, now=now, built_at=now)}


def keep_good(new: dict, old: dict | None) -> dict:
    """Today's rebuild (§2.4): a section that could not be read keeps its last good copy, marked `unreadable` with the
    time of that read (`readAt`); with no good copy it stays the plain unreadable section."""
    if old is None or old.get("day") != new["day"]:
        return new
    out = dict(new)
    for name in SECTIONS:
        if new[name]["status"] == "unreadable" and old[name]["status"] != "unreadable":
            out[name] = {**old[name], "unreadable": True}
    return out


def dress(feed: dict, now: datetime) -> dict:
    """What depends on the moment the feed is served: the day's label and the two arrows (R13)."""
    day = date.fromisoformat(feed["day"])
    label, ago = days.label(day, now)
    prev, nxt = days.previous(day), days.following(day)
    return {**feed, "label": label, "agoSessions": ago,
            "prevDay": prev.isoformat() if prev is not None and prev >= days.FIRST_DAY else None,
            "nextDay": nxt.isoformat() if nxt is not None and nxt <= days.session_of(now) else None}
