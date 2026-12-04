"""
TradingFirm — the Winners section (spec docs/specs/pocket-trading.md §4.3; R8, R9, R16): the scanner's go asks of a session
as cards. Typed reads of `/runs`, `/asks` and `/chain` (nothing of an answer is kept that a card does not show), then pure
rules: which asks are winners, their tags, the levels with their percent, the asks step's words.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime

import days
import fmt
from market import BadAnswer, instant

MORNING, MANUAL, REENTRY = "morning", "manual", "reentry"
ASKS_STEP = "asks"
REENTRY_STEP = re.compile(r"reentry_asks_(\d+)")
#: A step that will not run again (`chain.py`); `failed` is final only without a `next_at`.
FINAL = ("done", "skipped", "missed")
ENDED_SKIPPED = "The scanner stopped asking at {at}: the market did not recover in time"
ENDED_MISSED = "The scanner's asks did not finish today"
ENDED_MISSED_EARLIER = "The scanner's asks did not finish that day"


@dataclass(frozen=True)
class Run:
    id: str
    state: str


@dataclass(frozen=True)
class Plan:
    entry: object                              # Decimals
    stop: object
    targets: tuple
    hold_days: int


@dataclass(frozen=True)
class Ask:
    run_id: str
    ticker: str
    kind: str
    started_at: datetime
    finished_at: datetime | None
    verdict: str | None
    plan_rejected: bool
    verdict_id: str | None
    name: str | None
    earnings: date | None
    reentry_pass: int | None
    plan: Plan | None                          # None: the stored plan lacks a field (one grey card, S2's item)


@dataclass(frozen=True)
class Step:
    state: str
    next_at: datetime | None
    finished_at: datetime | None
    updated_at: datetime | None
    reason: str | None
    run_id: str | None

    @property
    def final(self) -> bool:
        return self.state in FINAL or (self.state == "failed" and self.next_at is None)


@dataclass(frozen=True)
class Chain:
    enabled: bool
    asks: Step | None
    reentry: dict                              # pass number → Step


def _maybe(value):
    return None if value is None else instant(value)


def runs_of(answer: dict) -> list[Run]:
    listed = answer.get("runs")
    if not isinstance(listed, list):
        raise BadAnswer("runs is not a list")
    out = []
    for r in listed:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not isinstance(r.get("state"), str):
            raise BadAnswer("a run is not in its shape")
        out.append(Run(r["id"], r["state"]))
    return out


def oldest_run_day(answer: dict) -> date | None:
    """The oldest session date of `/runs` (no date); a run on a day that is no session names no page."""
    runs_of(answer)
    found = [days.parse(r.get("sessionDate")) for r in answer["runs"]]
    return min((d for d in found if d is not None and days.is_session(d)), default=None)


def _plan(verdict) -> Plan | None:
    try:
        p = verdict["plan"]
        targets = tuple(fmt.positive(t["price"]) for t in p["targets"])
        hold = p["horizonDays"]
        if not targets or isinstance(hold, bool) or not isinstance(hold, int) or hold < 1:
            return None
        return Plan(fmt.positive(p["entry"]), fmt.positive(p["stop"]), targets, hold)
    except (KeyError, TypeError, fmt.BadNumber):
        return None


def asks_of(answer: dict) -> list[Ask]:
    listed = answer.get("asks")
    if not isinstance(listed, list):
        raise BadAnswer("asks is not a list")
    out = []
    for a in listed:
        if not isinstance(a, dict) or not all(isinstance(a.get(k), str) and a[k] for k in ("runId", "ticker", "kind")):
            raise BadAnswer("an ask is not in its shape")
        body = a.get("answer") if isinstance(a.get("answer"), dict) else {}
        n = a.get("reentryPass")
        out.append(Ask(
            run_id=a["runId"], ticker=a["ticker"], kind=a["kind"], started_at=instant(a.get("startedAt")),
            finished_at=_maybe(a.get("finishedAt")), verdict=a.get("verdict") if isinstance(a.get("verdict"), str) else None,
            plan_rejected=body.get("planRejection") is not None,
            verdict_id=a.get("verdictId") if isinstance(a.get("verdictId"), str) else None,
            name=a.get("name") if isinstance(a.get("name"), str) else None, earnings=days.parse(a.get("aiEarnings")),
            reentry_pass=n if isinstance(n, int) and not isinstance(n, bool) else None, plan=_plan(body.get("verdict"))))
    return out


def chain_of(answer: dict) -> Chain:
    steps = answer.get("steps")
    if not isinstance(steps, dict) or not isinstance(answer.get("enabled"), bool):
        raise BadAnswer("chain is not in its shape")

    def step(s) -> Step:
        if not isinstance(s, dict) or not isinstance(s.get("state"), str):
            raise BadAnswer("a step is not in its shape")
        reason, run_id = s.get("reason"), s.get("run_id")
        return Step(s["state"], _maybe(s.get("next_at")), _maybe(s.get("finished_at")), _maybe(s.get("updated_at")),
                    reason if isinstance(reason, str) else None, run_id if isinstance(run_id, str) else None)
    reentry = {int(m.group(1)): step(s) for name, s in steps.items() if (m := REENTRY_STEP.fullmatch(name))}
    return Chain(answer["enabled"], step(steps[ASKS_STEP]) if ASKS_STEP in steps else None, reentry)


# ── the company's name (D4) ──────────────────────────────────────────────────────────────────────────────────────────

#: A trailing security phrase that is not the company's name (run over the twin's symbol table, tests/data).
_CLASS = r"(?:(?:new|voting|non-voting|subordinate voting|class [a-z])\s+)*"
_KIND = (r"(?:common stock|common shares?|ordinary shares?|capital stock|common units?|units|shares|"
         r"american depositary (?:shares?|receipts?)|depositary shares?|ads|adrs?|"
         r"limited (?:partner(?:ship)?) (?:interests?|units?)|shares of beneficial interest|trust units?|registry shares?)")
SECURITY = re.compile(rf"[\s,]+{_CLASS}{_KIND}\b.*$", re.I)


def company(name: str | None) -> str | None:
    """The symbol list's name without its security words: cut at " - ", else a trailing phrase dropped. Example: "Example
    Technologies, Inc. Common Stock" → "Example Technologies, Inc."."""
    if not name:
        return None
    text = " ".join(name.split())
    if " - " in text:
        text = text.split(" - ")[0].strip()
    cut = SECURITY.sub("", text).strip(" ,")
    return (cut or text) or None


# ── the section ──────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Card:
    ask: Ask
    tag: str | None                           # rerun | asked | again
    tag_at: datetime | None
    # the run the card came from, for the page's tabs (mail 029): its time and "scan" (the morning asks step, a later
    # run, a re-entry pass) or "asked" (a manual ask). An "again" card keeps the run it came from.
    run_at: datetime | None = None
    run_kind: str = "scan"


def goes(asks: list[Ask]) -> list[Ask]:
    """R9: every ask answered `go` with an accepted plan, in the order the asks started."""
    return sorted((a for a in asks if a.verdict == "go" and not a.plan_rejected), key=lambda a: (a.started_at, a.ticker))


def cards(asks: list[Ask], chain: Chain) -> list[Card]:
    """The winners with their tags (B1): the first are the go asks of the morning asks step; a later one is "rerun" (a
    re-entry pass or a later run), "asked" (a manual ask) or "again" (its ticker was already a winner that day)."""
    first_run = chain.asks.run_id if chain.asks is not None else None
    newest = {}
    for a in asks:
        if a.finished_at is not None and (a.run_id not in newest or a.finished_at > newest[a.run_id]):
            newest[a.run_id] = a.finished_at
    morning_at = chain.asks.finished_at if chain.asks is not None else None
    out, seen = [], set()
    for a in goes(asks):
        if a.kind == REENTRY:
            step = chain.reentry.get(a.reentry_pass)
            source, source_at = "rerun", (step.finished_at if step is not None else None) or a.finished_at or a.started_at
        elif a.kind == MANUAL:
            source, source_at = "asked", a.started_at
        elif first_run is not None and a.run_id != first_run:
            source, source_at = "rerun", newest.get(a.run_id) or a.started_at
        else:
            # the morning asks step's own time (the "Scan HH:MM" line); without one, its run's newest finished ask
            source = None
            source_at = (morning_at if a.run_id == first_run else None) or newest.get(a.run_id) or a.started_at
        if a.ticker in seen:
            tag, at = "again", a.finished_at or a.started_at
        elif source is None:
            tag, at = None, None
        else:
            tag, at = source, source_at
        seen.add(a.ticker)
        out.append(Card(a, tag, at, source_at, "asked" if source == "asked" else "scan"))
    return out


def earnings_in(ask: Ask, day: date) -> int | None:
    """XNYS sessions from the ask's session to its earnings date, inclusive (ai-agent's count), when they fall inside the
    hold (R16: E ≤ hold − 1); 0 = today. None: not inside it, or no date."""
    if ask.earnings is None or ask.plan is None or ask.earnings < day:
        return None
    # a date that is no session (a Saturday's report) falls into the next one: never "today"
    e = 0 if ask.earnings == day else max(1, days.count_after(day, ask.earnings))
    return e if e <= ask.plan.hold_days - 1 else None


@dataclass(frozen=True)
class Section:
    status: str
    scan_at: datetime | None
    scan_stopped: bool
    end_words: str | None
    end_at: datetime | None
    cards: tuple


def section(day: date, runs: list[Run], asks: list[Ask], chain: Chain, *, live: bool, now: datetime) -> Section:
    """`live` = the session of now. An earlier day, or a session that has closed, never reads as waiting."""
    drawn = tuple(cards(asks, chain))
    step = chain.asks
    waiting_ok = live and now < days.bounds(day)[1]

    def out(status, *, scan_at=None, stopped=False, words=None, end_at=None):
        return Section(status, scan_at, stopped, words, end_at, drawn)

    if step is None:
        if waiting_ok and chain.enabled:
            return out("ok" if drawn else "waiting")
        if drawn:
            return out("ok")
        if not any(r.state != "failed" for r in runs):
            return out("no_run")
        if live and not chain.enabled:
            return out("asks_off")
        return out("no_go" if asks else "none_asked")
    if step.state == "done":
        return out("ok" if drawn else "no_go", scan_at=step.finished_at)
    ended_at = step.finished_at or step.updated_at
    if step.state == "skipped":
        return out("ok" if drawn else "skipped", scan_at=ended_at, stopped=True, words=ENDED_SKIPPED, end_at=ended_at)
    if step.final or not waiting_ok:
        return out("ok" if drawn else "missed", scan_at=ended_at, stopped=True, end_at=ended_at,
                   words=ENDED_MISSED if live else ENDED_MISSED_EARLIER)
    return out("ok" if drawn else "waiting")


def levels(card: Card, day: date) -> dict:
    """One card's plan as strings (Q4: the AI's go plan). A plan that lacks a field is one grey card, the others drawn."""
    a, p = card.ask, card.ask.plan
    empty = {"holdDays": None, "entry": None, "stop": None, "stopPct": None, "t1": None, "t1Pct": None, "t2": None,
             "t2Pct": None, "earningsInDays": None}
    if p is None:
        return {**empty, "readable": False}
    t2 = p.targets[1] if len(p.targets) > 1 else None
    return {"holdDays": p.hold_days, "entry": fmt.price(p.entry), "stop": fmt.price(p.stop),
            "stopPct": fmt.percent(p.stop, p.entry), "t1": fmt.price(p.targets[0]),
            "t1Pct": fmt.percent(p.targets[0], p.entry), "t2": fmt.price(t2) if t2 is not None else None,
            "t2Pct": fmt.percent(t2, p.entry) if t2 is not None else None,
            "earningsInDays": earnings_in(a, day), "readable": True}
