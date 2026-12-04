"""
TradingFirm — the Brief section (spec docs/specs/pocket-trading.md §4.3; R11b): the narrative read's stored answers through
N2 (`GET /narrative/reads?session=D`, proposed, not served yet), shown as stored. Nothing is written or cut here; a rejected,
failed or skipped read is never shown. Mail 031 (the narrative review chat, 29.11): the Sunday read is a third kind, and a
kind this version does not know is skipped — not shown, named on /health — so it never blanks the box.
"""

from dataclasses import dataclass
from datetime import datetime

import scrub
from market import BadAnswer, instant

#: The narrative's four direction codes in the page's words (mail 011; pinned to `narrative/rules.py` by a test).
DIRECTION_WORDS = {"falling_more": "Likely to fall more", "neutral": "No clear direction",
                   "recovering_rough": "Recovering, but bumpy", "healthy": "Healthy"}
NIGHT, DAY, SUNDAY = "night", "day", "sunday"
#: The reads that carry a direction, with the night read's answer fields (`plainLine`, `direction`, `directionWhy`,
#: `story`). The Sunday read (narrative FS-3) is asked the evening before the first session after a weekend or a holiday
#: and is stored under that session: asked Sun 29.11 → `session` 2026-11-30.
OUTLOOKS = (NIGHT, SUNDAY)
KINDS = (NIGHT, DAY, SUNDAY)
#: Ties at one `calledAt`: the Sunday read, then the night read, then the day read (night before day is spec §4.3's),
#: then the later attempt. The Sunday read outranks a night read because in every box it sits beside the previous
#: session's night read, which is asked two days before it; D's own night read joins only the live box after D's close.
TIE_RANK = {DAY: 0, NIGHT: 1, SUNDAY: 2}
#: An unknown kind's name is cut to this length on /health, then redacted like the narrative's words.
KIND_NAME_MAX = 40
ANSWERED = "answered"
#: The narrative's own caps (ai-agent/narrative_ask.py): past one the answer is not its contract's, so it is not shown.
LINE_MAX, TEXT_MAX = 240, 6000
NOTE_FAILED = "Today's read did not finish"


@dataclass(frozen=True)
class Read:
    kind: str
    attempt: int
    state: str
    called_at: datetime
    line: str | None = None
    direction: str | None = None
    direction_why: str | None = None
    text: str | None = None


def _text(value, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise BadAnswer("a narrative text is not in its shape")
    return scrub.redact(value) or None


@dataclass(frozen=True)
class SessionReads:
    """One session's reads of the kinds this version knows, and the names of the kinds it skipped (mail 031 item 1).
    Both travel together, so no copy of the reads can lose the names (reviewer M3)."""
    reads: tuple[Read, ...] = ()
    skipped: frozenset[str] = frozenset()


NO_READS = SessionReads()                          # a session before the calendar's first: nothing read, nothing skipped


def reads_of(answer: dict) -> SessionReads:
    """N2's answer → typed reads. An answered read without its line is not a usable one (its state becomes "unusable").
    A read of a kind not in KINDS is skipped whole, its other fields unread: the other reads are shown as usual and the
    kind is named on /health (mail 031 item 1). A read with no kind at all is still a shape failure."""
    listed = answer.get("reads")
    if not isinstance(listed, list):
        raise BadAnswer("reads is not a list")
    out, skipped = [], set()
    for r in listed:
        if not isinstance(r, dict) or not isinstance(r.get("kind"), str) or not r["kind"]:
            raise BadAnswer("a read is not in its shape")
        if r["kind"] not in KINDS:
            skipped.add(scrub.redact(r["kind"][:KIND_NAME_MAX]))      # an address in it never reaches /health
            continue
        if not isinstance(r.get("state"), str):
            raise BadAnswer("a read is not in its shape")
        attempt = r.get("attempt")
        if isinstance(attempt, bool) or not isinstance(attempt, int):
            raise BadAnswer("a read without its attempt")
        kind, state, at = r["kind"], r["state"], instant(r.get("calledAt"))
        a = r.get("answer")
        if state != ANSWERED:
            out.append(Read(kind, attempt, state, at))
            continue
        try:
            if not isinstance(a, dict):
                raise BadAnswer("an answered read without its answer")
            line = _text(a.get("plainLine"), LINE_MAX)
            if line is None:
                raise BadAnswer("an answered read without its line")
            outlook = kind in OUTLOOKS
            code = a.get("direction") if outlook else None
            out.append(Read(kind, attempt, state, at, line, code if isinstance(code, str) else None,
                            _text(a.get("directionWhy"), TEXT_MAX) if outlook else None,
                            _text(a.get("story" if outlook else "today"), TEXT_MAX)))
        except BadAnswer:
            out.append(Read(kind, attempt, "unusable", at))
    return SessionReads(tuple(out), frozenset(skipped))


def skipped_kinds(*sessions: SessionReads) -> set[str]:
    """The kind names `reads_of` skipped in these sessions' reads."""
    return {k for s in sessions for k in s.skipped}


def for_day(of_previous: SessionReads, of_day: SessionReads, *, live: bool) -> list[Read]:
    """The reads a day's box takes (reviewer M6): the previous session's night read and the day's own day read and own
    Sunday read (mail 031 item 3: its session is D); for the session of now also its own night read. An earlier day never
    shows its own night read: it belongs to the next day. The previous session's Sunday read is its own day's, never D's."""
    return ([r for r in of_previous.reads if r.kind == NIGHT] + [r for r in of_day.reads if r.kind in (DAY, SUNDAY)]
            + ([r for r in of_day.reads if r.kind == NIGHT] if live else []))


def _order(r: Read):
    return r.called_at, TIE_RANK[r.kind], r.attempt


def view(reads: list[Read] | None) -> dict:
    """The section's fields. `reads` None = N2 is not served."""
    empty = {"status": "not_running", "at": None, "line": None, "direction": None, "directionAt": None,
             "directionWhy": None, "text": None, "textKind": None, "note": None}
    if not reads:
        return empty
    answered = [r for r in reads if r.state == ANSWERED]
    if not answered:
        return {**empty, "status": "not_ready"}
    newest = max(answered, key=_order)
    nights = [r for r in answered if r.kind in OUTLOOKS]           # the direction: the newest night or Sunday read
    night = max(nights, key=_order) if nights else None
    known = night is not None and night.direction in DIRECTION_WORDS
    failed_later = any(r.state not in (ANSWERED, "asking") and _order(r) > _order(newest) for r in reads)
    return {"status": "ok", "at": newest.called_at, "line": newest.line,
            "direction": DIRECTION_WORDS[night.direction] if known else None,
            "directionAt": night.called_at if known else None, "directionWhy": night.direction_why if known else None,
            "text": newest.text, "textKind": newest.kind if newest.text else None,
            "note": NOTE_FAILED if failed_later else None}


def unknown_directions(reads: list[Read] | None) -> list[str]:
    return sorted({r.direction for r in reads or [] if r.kind in OUTLOOKS and r.state == ANSWERED
                   and r.direction not in DIRECTION_WORDS and r.direction is not None})
