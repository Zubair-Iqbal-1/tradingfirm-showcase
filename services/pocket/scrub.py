"""
TradingFirm — free text on its way to a phone (spec docs/specs/pocket-trading.md §3.2; R2, P6). Every stored sentence that
reaches the feed passes here: an address, a host and port, an IPv4 address or a UUID becomes "…". The grader's and the
fall-day list's own words are also cut at 300 characters at a word end and lose the system's own names; the narrative's
words are shown as stored (R11b): replaced the same way, never cut and never reworded.
"""

import re

CUT = 300
GONE = "…"
#: Order matters: an address before its host, a host with its port before the bare names.
PATTERNS = (
    re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.I),                                              # http://scanner:8005/x
    re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),      # a UUID
    re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d{1,5})?\b"),                                    # 10.0.0.4:5432
    re.compile(r"\b(?=[\w.-]*[a-z])[\w-]+(?:\.[\w-]+)*:\d{2,5}\b", re.I),                       # scanner:8005 (never 15:45)
    re.compile(r"\b(?:local(?:host)|[\w-]+(?:\.[\w-]+)*\.ts\.net|host\.docker\.internal)\b", re.I),
)
#: P6: the system's own names in a stored reason, in the page's words.
WORDS = ((re.compile(r"\bFD1\b"), "fall-day list"), (re.compile(r"\bregime\b", re.I), "market state"),
         (re.compile(r"\bATR\b"), "daily range"))


def redact(text) -> str:
    """The narrative's words: as stored, minus addresses, hosts and ids. Its paragraphs stay (R11b "show as it is"):
    spaces inside a line are joined, line breaks kept, at most one empty line between paragraphs."""
    lines = [" ".join(line.split()) for line in str(text).strip().splitlines()]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    for pattern in PATTERNS:
        out = pattern.sub(GONE, out)
    return out


def words(text) -> str | None:
    """A stored reason for the page: redacted, in the page's words, one line, at most 300 characters at a word end;
    None if empty."""
    if text is None:
        return None
    out = " ".join(redact(text).split())
    for pattern, plain in WORDS:
        out = pattern.sub(plain, out)
    if not out:
        return None
    if len(out) <= CUT:
        return out
    head = out[:CUT - 1]
    at = head.rfind(" ")
    return (head[:at] if at > 0 else head).rstrip() + GONE
