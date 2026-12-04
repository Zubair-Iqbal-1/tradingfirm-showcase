"""
TradingFirm — no token in any log line (spec §13 item 2; mail 008 note 1).

Two filters, set by main.LOG_CONFIG:
  - `DropAll` on the `uvicorn.access` logger itself: uvicorn writes its access line whenever that logger *has a
    handler*, whatever `access_log=False` says (found in chunk 1: a handler added later — a debugging aid, a library —
    would have printed every path, each with its token). A logger-level filter drops the record before any handler.
  - `RedactTokens` on every handler: any `/k/<43-character token>` left in a message becomes `/k/<8 hex of its
    hash>` — the only name a log line ever gives a link.
"""

import logging
import re

import tokens

TOKEN_IN_PATH = re.compile(r"/k/([A-Za-z0-9_-]{43})")


class DropAll(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return False


def redact(text: str) -> str:
    return TOKEN_IN_PATH.sub(lambda m: "/k/" + tokens.short(m.group(1)), text)


class RedactTokens(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        clean = redact(message)
        if clean != message:
            record.msg, record.args = clean, ()
        # a formatter prints `exc_text` when it is set, so the redacted traceback is the one every handler shows
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True
