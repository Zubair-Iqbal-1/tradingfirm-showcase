"""
TradingFirm — PocketTrading (part pocket-trading, spec docs/specs/pocket-trading.md).

One process, two uvicorn servers in one event loop (spec §2):
  - the **public** app on POCKET_PUBLIC_PORT (8008, the twin 8018) behind `guard.Guard` — the only port ever given to
    Tailscale Funnel;
  - the **internal** app on POCKET_INTERNAL_PORT (8009, the twin 8019) — `GET /health` only.
uvicorn's access log is off on both (every public path holds a token; mail 008 note 1), the `server` header off, no
`/docs`. `--workers 1` by construction: one poller (`feeds.Feeds.run`) and, where `POCKET_EVENTS_ENABLED` is true and
the VAPID keys are one pair, one sender (`events.sender_loop`, S9).

Start: `python main.py` (the Dockerfile's CMD).
"""

import asyncio
import contextlib
import logging.config

import uvicorn

import events
import internal
import public
import push
from config import settings
from feeds import Feeds
from guard import Guard
from limits import Limits
from runtime import Runtime
from sources import Sources

#: uvicorn's own loggers kept; its access logger dropped by a logger-level filter (uvicorn logs access whenever that
#: logger has a handler, `access_log=False` or not — logsafe.py); every handler redacts a token left in a message.
LOG_CONFIG = {
    "version": 1, "disable_existing_loggers": False,
    "filters": {"drop": {"()": "logsafe.DropAll"}, "redact": {"()": "logsafe.RedactTokens"}},
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"out": {"class": "logging.StreamHandler", "formatter": "plain", "stream": "ext://sys.stdout",
                         "filters": ["redact"]}},
    "root": {"handlers": ["out"], "level": "WARNING"},
    "loggers": {"uvicorn": {"handlers": ["out"], "level": "INFO", "propagate": False},
                "uvicorn.error": {"handlers": ["out"], "level": "INFO", "propagate": False},
                "uvicorn.access": {"handlers": [], "filters": ["drop"], "level": "CRITICAL", "propagate": False},
                "pocket": {"handlers": ["out"], "level": "INFO", "propagate": False}},
}
LIMIT_CONCURRENCY = 64
KEEP_ALIVE_S = 5


class InnerServer(uvicorn.Server):
    """The internal server: it never takes the process's signals; the public server's exit stops it."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


def configs(public_app, internal_app, s=settings) -> tuple[uvicorn.Config, uvicorn.Config]:
    """The two servers' configs — the real ones the service starts with (`test_token_never_in_logs` builds these)."""
    common = dict(host="0.0.0.0", access_log=False, server_header=False, lifespan="off", log_config=LOG_CONFIG,
                  proxy_headers=False)
    return (uvicorn.Config(public_app, port=s.pocket_public_port, limit_concurrency=LIMIT_CONCURRENCY,
                           timeout_keep_alive=KEEP_ALIVE_S, **common),
            uvicorn.Config(internal_app, port=s.pocket_internal_port, **common))


def apps(runtime: Runtime, limits: Limits, s=settings, feeds=None, notifier=None, counters=None):
    public_app = Guard(public.build(runtime, limits, s.pocket_vapid_public_key, feeds=feeds), runtime.tokens, limits,
                       on_seen=runtime.seen)
    return public_app, internal.build(runtime, s, limits=limits, feeds=feeds, notifier=notifier, counters=counters)


def make_sender(s=settings):
    """The real push sender, or None (no loop) when the VAPID keys are not one P-256 pair — /health says so."""
    if internal.vapid_problem(s.pocket_vapid_private_key.get_secret_value(), s.pocket_vapid_public_key):
        return None
    signer = push.VapidSigner(s.pocket_vapid_private_key.get_secret_value(), s.pocket_vapid_public_key,
                              s.pocket_vapid_subject)
    return push.WebPushSender(signer)


async def serve(s=settings) -> None:
    runtime = Runtime(s.pocket_database_url.get_secret_value())
    limits = Limits()
    counters = events.Counters()
    notifier = events.Notifier(runtime, s.pocket_events_enabled, counters)
    reader = Sources({"regime": s.regime_url, "scanner": s.scanner_url})
    feeds = Feeds(reader, on_built=notifier)
    public_app, internal_app = apps(runtime, limits, s, feeds, notifier, counters)
    public_cfg, internal_cfg = configs(public_app, internal_app, s)
    outer, inner = uvicorn.Server(public_cfg), InnerServer(internal_cfg)
    await runtime.start()
    loops = [asyncio.create_task(feeds.run(), name="pocket-poller")]
    sender = make_sender(s) if s.pocket_events_enabled else None
    if sender is not None:                       # one sender (S9); off on the twin (POCKET_EVENTS_ENABLED=false)
        loops.append(asyncio.create_task(events.sender_loop(runtime, sender, counters), name="pocket-sender"))
    try:
        inner_task = asyncio.create_task(inner.serve())
        await outer.serve()
        inner.should_exit = True
        await inner_task
    finally:
        for task in loops:
            task.cancel()
        await asyncio.gather(*loops, return_exceptions=True)
        await reader.close()
        await runtime.stop()


if __name__ == "__main__":
    logging.config.dictConfig(LOG_CONFIG)
    asyncio.run(serve())
