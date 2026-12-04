"""`/health` on the internal port (spec §11; S16, S25): every degraded reason on and off, an answer within 2 s whatever
the database does."""

import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import db
import events
import internal
import push
import sources
from config import Settings
from feeds import Feeds
from sources import Sources
from tests.conftest import StubRuntime
from tests.fakes import FakePool


def pair():
    key = ec.generate_private_key(ec.SECP256R1())
    return (push.b64url(key.private_numbers().private_value.to_bytes(32, "big")),
            push.b64url(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)))


PRIV, PUB = pair()
GOOD = dict(pocket_vapid_private_key=PRIV, pocket_vapid_public_key=PUB, pocket_vapid_subject="mailto:ops@example.org",
            pocket_public_url="https://pocket.example.org")
COUNTS = {"links_on": 2, "links_off": 1, "subscriptions": 3}


async def get_health(runtime, memory=(100.0, 256.0), **overrides):
    app = internal.build(runtime, Settings(**{**GOOD, **overrides}), memory_reader=lambda: memory)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://internal") as c:
        return (await c.get("/health")).json()


def healthy_runtime():
    return StubRuntime(FakePool({db.COUNTS_SQL: COUNTS}))


async def test_all_good_is_ok_with_its_counts():
    h = await get_health(healthy_runtime())
    assert h["status"] == "ok" and h["degradedReasons"] == []
    assert (h["links"], h["subscriptions"], h["tokenSet"]) == ({"on": 2, "off": 1}, 3, 2)


async def test_no_database_is_degraded_with_its_words():
    rt = StubRuntime(None)
    rt.db_error = "database not reachable (OSError); tried again every 30 s"
    h = await get_health(rt)
    assert h["status"] == "degraded" and h["degradedReasons"] == ["no database: " + rt.db_error]


async def test_health_answers_within_2_seconds_when_the_database_hangs():
    started = time.monotonic()
    h = await get_health(StubRuntime(FakePool(hang=True)))
    assert time.monotonic() - started < 2.0
    assert any(f"did not answer within {internal.COUNTS_BOUND_S:g} s" in r for r in h["degradedReasons"])


async def test_tokens_not_reread_is_degraded():
    rt = healthy_runtime()
    rt.tokens_error = "links not re-read (OSError); the last set is kept"
    assert (await get_health(rt))["degradedReasons"] == [rt.tokens_error]


@pytest.mark.parametrize("priv,pub,words", [
    ("", "", "VAPID keys missing"),
    (PRIV, "", "VAPID keys missing"),
    (PRIV, pair()[1], "not a P-256 pair"),
    ("not-a-key!", PUB, "not a P-256 pair"),
])
async def test_vapid_keys_missing_or_mismatched(priv, pub, words):
    h = await get_health(healthy_runtime(), pocket_vapid_private_key=priv, pocket_vapid_public_key=pub)
    assert any(words in r for r in h["degradedReasons"])


@pytest.mark.parametrize("url", ["", "http://pocket.example.org"])
async def test_public_url_must_be_https(url):
    h = await get_health(healthy_runtime(), pocket_public_url=url)
    assert any("POCKET_PUBLIC_URL" in r for r in h["degradedReasons"])


@pytest.mark.parametrize("used,degraded", [(204.7, False), (204.8, False), (204.9, True)])
async def test_memory_above_80_percent_at_below_above(used, degraded):
    h = await get_health(healthy_runtime(), memory=(used, 256.0))     # 80 % of 256 MB = 204.8 MB
    assert (h["status"] == "degraded") is degraded


def test_memory_reads_cgroup_v2(tmp_path):
    (tmp_path / "memory.current").write_text("104857600\n")
    (tmp_path / "memory.max").write_text("268435456\n")
    assert internal.memory(tmp_path) == (100.0, 256.0)
    (tmp_path / "memory.max").write_text("max\n")
    assert internal.memory(tmp_path) == (100.0, None)
    assert internal.memory(tmp_path / "missing") == (None, None)


async def test_health_shows_the_strangers_counts():
    from limits import Limits
    from tests.conftest import ManualClock
    clock = ManualClock(t=60.0)
    lim = Limits(clock=clock)
    for _ in range(305):
        lim.stranger()
    clock.t = 120.0
    lim.stranger()
    app = internal.build(healthy_runtime(), Settings(**GOOD), memory_reader=lambda: (100.0, 256.0), limits=lim)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://internal") as c:
        h = (await c.get("/health")).json()
    assert h["refused"] == {"thisMinute": 1, "lastMinute": {"refused": 305, "notLogged": 5}}


def test_internal_app_serves_only_health():
    app = internal.build(healthy_runtime(), Settings(**GOOD))
    assert [(sorted(r.methods)[0], r.path) for r in app.routes if hasattr(r, "methods")] == [("GET", "/health")]


async def test_health_with_a_slash_is_not_redirected():
    """Fix-list P18: `redirect_slashes=False` — `/health/` is a plain 404, never a 307 to `/health`."""
    app = internal.build(healthy_runtime(), Settings(**GOOD))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://pocket.test") as c:
        r = await c.get("/health/")
    assert r.status_code == 404


# ── 2-lite: the poller, the sources and the notifications on /health (mail 021) ───────────────────────────────────

NOW = datetime(2026, 11, 24, 15, 10, tzinfo=timezone.utc)


def poller(**kw):
    src = Sources({"regime": "http://r.test", "scanner": "http://s.test"})
    f = Feeds(src, now=lambda: NOW)
    f.started_at = NOW - timedelta(minutes=10)
    f.last_poll_at = NOW - timedelta(seconds=30)
    for k, v in kw.items():
        setattr(f, k, v)
    return f


async def health_with(feeds=None, notifier=None, counters=None, **overrides):
    app = internal.build(healthy_runtime(), Settings(**{**GOOD, **overrides}), memory_reader=lambda: (100.0, 256.0),
                         feeds=feeds, notifier=notifier, counters=counters, now=lambda: NOW)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://internal") as c:
        return (await c.get("/health")).json()


async def test_a_quiet_healthy_poller_is_ok_and_says_n2_as_a_line_not_a_degrade():
    f = poller()
    f.sources.states["narrative"].last_words = "not served yet"
    h = await health_with(f, counters=events.Counters())
    assert h["status"] == "ok" and h["n2"] == "brief: the narrative read is not served by market-regime (N2)"
    assert set(h["sources"]) == set(sources.SOURCE_ROUTES) and h["poll"]["lastAt"] == (NOW - timedelta(seconds=30)).isoformat()


@pytest.mark.parametrize("change,reason", [
    (lambda f, c, n: setattr(f, "last_poll_at", NOW - timedelta(minutes=4)), "the poller's last poll was 4 min ago"),
    (lambda f, c, n: setattr(f, "last_error", "the poll failed (RuntimeError)"), "the poll failed (RuntimeError)"),
    (lambda f, c, n: setattr(f, "unknown_states", ("Panic",)), "an unknown market state name today: 'Panic'"),
    (lambda f, c, n: down(f, "runs", "answered 503", NOW - timedelta(minutes=6), NOW - timedelta(seconds=30)),
     "runs not read since 2026-11-24T15:04+00:00: answered 503"),
    (lambda f, c, n: down(f, "fall", "the answer is not in its shape (an unknown fall-day state 'new')",
                          NOW - timedelta(minutes=6), NOW - timedelta(seconds=30)),
     "fall not read since 2026-11-24T15:04+00:00: the answer is not in its shape (an unknown fall-day state 'new')"),
    (lambda f, c, n: setattr(c, "last_failed_at", NOW - timedelta(minutes=59)), "a notification failed in the last hour"),
    (lambda f, c, n: setattr(c, "last_error", "sends not read (OSError)"), "sends not read (OSError)"),
    (lambda f, c, n: setattr(n, "last_error", "events not decided: no database"), "events not decided: no database"),
])
async def test_each_new_degraded_reason_and_its_quiet_side(change, reason):
    f, c = poller(), events.Counters()
    n = events.Notifier(healthy_runtime(), True, c)
    assert (await health_with(f, n, c))["status"] == "ok"                 # off: quiet
    change(f, c, n)
    h = await health_with(f, n, c)
    assert h["status"] == "degraded" and reason in h["degradedReasons"]


def down(f, name, words, since, tried):
    st = f.sources.states[name]
    st.ok, st.last_words, st.failed_since, st.last_try_at = False, words, since, tried


async def test_quiet_sides_a_short_failure_an_old_send_failure_and_a_route_no_longer_asked():
    f, c = poller(), events.Counters()
    down(f, "runs", "answered 503", NOW - timedelta(minutes=4), NOW - timedelta(seconds=30))    # under 5 minutes
    down(f, "asks", "answered 503", NOW - timedelta(hours=3), NOW - timedelta(minutes=16))      # an old run's asks
    c.last_failed_at = NOW - timedelta(minutes=61)
    h = await health_with(f, counters=c)
    assert h["status"] == "ok" and h["sources"]["asks"]["words"] == "answered 503"     # still shown, not a degrade
