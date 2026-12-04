"""
TradingFirm — the internal app: `GET /health` only (spec docs/specs/pocket-trading.md §10, §11). Its port is published
on the Mac's loopback and never given to Funnel. It answers within 2 s whatever the database does (S25): its two
database reads have 0.9 s each, and everything else is in memory.

Degraded reasons (each with a test on and off, S16): no database; the VAPID keys missing or not a P-256 pair;
POCKET_PUBLIC_URL empty or not https; the links not re-read; memory above 80 % of the container's limit; and from 2-lite
a source unread for 5 minutes, the poller silent for 3, an unknown market state name today, events not decided, the
sender's pass failing, a notification failed within the hour.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI

import days
import db
from push import b64url_decode

VERSION = "0.2.0"
COUNTS_BOUND_S = 0.9
MEMORY_WARN = 0.80
CGROUP = Path("/sys/fs/cgroup")
#: 2-lite's degraded reasons (spec §11): a source unread for 5 minutes, the poller silent for 3, a send failed within
#: the hour.
SOURCE_DOWN = timedelta(minutes=5)
#: …and still being asked: a route not asked for 15 minutes (an old run's `/asks`) keeps its last words, not a degrade.
SOURCE_TRIED = timedelta(minutes=15)
POLL_LATE = timedelta(minutes=3)
FAILED_RECENT = timedelta(hours=1)


def vapid_problem(private_b64: str, public_b64: str) -> str | None:
    """None when the two keys are one P-256 pair; else the words /health says."""
    if not private_b64 or not public_b64:
        return "VAPID keys missing: notifications cannot be sent"
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        key = ec.derive_private_key(int.from_bytes(b64url_decode(private_b64), "big"), ec.SECP256R1())
        derived = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    except Exception:  # noqa: BLE001 — any unreadable key is the same state
        return "VAPID keys are not a P-256 pair"
    if derived != b64url_decode(public_b64):
        return "VAPID keys are not a P-256 pair"
    return None


def memory(root: Path = CGROUP) -> tuple[float | None, float | None]:
    """(used MB, limit MB) from cgroup v2; None where the file is missing or says `max`."""
    def read(name):
        try:
            text = (root / name).read_text().strip()
        except OSError:
            return None
        return None if text == "max" else int(text) / 1048576
    return read("memory.current"), read("memory.max")


def _iso(at):
    return None if at is None else at.isoformat()


def feeds_view(feeds, now: datetime, reasons: list) -> dict:
    """The poller, the sources and the cache (mail 021 item 4), with their degraded reasons. All in memory."""
    if feeds is None:
        return {}
    sources = feeds.sources
    lines = {}
    for name, st in sources.states.items():
        lines[name] = {"ok": st.ok, "lastGoodAt": _iso(st.last_good_at), "failedSince": _iso(st.failed_since),
                       "words": st.last_words, "sent": sources.sent.get(name, 0)}
        tried = st.last_try_at is not None and now - st.last_try_at <= SOURCE_TRIED
        if st.ok is False and st.failed_since is not None and now - st.failed_since > SOURCE_DOWN and tried:
            reasons.append(f"{name} not read since {st.failed_since.isoformat(timespec='minutes')}: {st.last_words}")
    since = feeds.last_poll_at or feeds.started_at
    if since is not None and now - since > POLL_LATE:
        reasons.append(f"the poller's last poll was {int((now - since).total_seconds() // 60)} min ago")
    if feeds.last_error:
        reasons.append(feeds.last_error)
    for name in feeds.unknown_states:
        reasons.append(f"an unknown market state name today: {name!r}")
    narrative = sources.states.get("narrative")
    n2 = narrative is not None and narrative.last_words == "not served yet"
    return {"poll": {"lastAt": _iso(feeds.last_poll_at), "error": feeds.last_error}, "sources": lines,
            "n2": "brief: the narrative read is not served by market-regime (N2)" if n2 else None,
            "cache": {"days": len(feeds.kept)}, "unknownStates": list(feeds.unknown_states),
            "unknownDirections": list(feeds.unknown_directions),
            "unknownReadKinds": feeds.unknown_kinds_named()}      # skipped, never shown (mail 031): a line, not a degrade


def build(runtime, settings, memory_reader=memory, limits=None, feeds=None, notifier=None, counters=None,
          now=None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    now = now or (lambda: datetime.now(timezone.utc))

    @app.get("/health")
    async def health():
        reasons = []
        counts = None
        at = now()
        today_counts = None
        if runtime.pool is None:
            reasons.append(f"no database: {runtime.db_error or 'not connected'}")
        else:
            try:
                counts = await asyncio.wait_for(db.counts(runtime.pool), COUNTS_BOUND_S)
                if settings.pocket_events_enabled:
                    start = days.at_ny(days.ny_date(at), 0)
                    today_counts = await asyncio.wait_for(db.event_counts(runtime.pool, start), COUNTS_BOUND_S)
            except (asyncio.TimeoutError, *db.DB_FAILURES) as e:
                reasons.append(f"database did not answer within {COUNTS_BOUND_S:g} s ({type(e).__name__})")
        polled = feeds_view(feeds, at, reasons)
        events = {"enabled": settings.pocket_events_enabled, "today": today_counts}
        if counters is not None:
            events["process"] = {"decided": counters.decided, "late": counters.late,
                                 "lateMaxMinutes": counters.late_max_minutes, "sent": counters.sent,
                                 "failed": counters.failed, "gone": counters.gone,
                                 "lastFailedAt": _iso(counters.last_failed_at)}
            if counters.last_error:
                reasons.append(counters.last_error)
            if counters.last_failed_at is not None and at - counters.last_failed_at < FAILED_RECENT:
                reasons.append("a notification failed in the last hour")
        if notifier is not None and notifier.last_error:
            reasons.append(notifier.last_error)
        if runtime.tokens_error:
            reasons.append(runtime.tokens_error)
        vapid = vapid_problem(settings.pocket_vapid_private_key.get_secret_value(), settings.pocket_vapid_public_key)
        if vapid:
            reasons.append(vapid)
        if not (settings.pocket_public_url or "").startswith("https://"):
            reasons.append("POCKET_PUBLIC_URL is not set to an https address: no link can be made")
        used, limit = memory_reader()
        if used is not None and limit and used > MEMORY_WARN * limit:
            reasons.append(f"memory {used:.0f} MB is above 80 % of its {limit:.0f} MB limit")
        return {
            "service": settings.service_name, "version": VERSION,
            "status": "degraded" if reasons else "ok", "degradedReasons": reasons,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "db": runtime.pool is not None, "links": None if counts is None else
            {"on": counts["linksOn"], "off": counts["linksOff"]},
            "subscriptions": None if counts is None else counts["subscriptions"],
            "tokenSet": len(runtime.tokens), "eventsEnabled": settings.pocket_events_enabled,
            # strangers' refusals (spec §6): this minute's count and the last minute's (refused, not logged one by one)
            "refused": None if limits is None else {
                "thisMinute": limits.refused_this_minute,
                "lastMinute": {"refused": limits.last_minute[0], "notLogged": limits.last_minute[1]}},
            "memoryMb": None if used is None else round(used, 1),
            "memoryLimitMb": None if limit is None else round(limit, 1),
            "events": events, **polled,
        }

    return app
