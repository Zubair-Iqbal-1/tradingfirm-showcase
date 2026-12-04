"""The public app behind a valid link (spec §5, §8.5, §10): the page, the per-link manifest, the push key and the only
two writes a phone can make."""

import json

import asyncpg
import pytest

import db
import limits as limits_mod
import public
from push import b64url
from tests.conftest import TOKEN_ALPHA
from tests.keys import AUTH, OFF_CURVE, P256DH

BASE = f"/k/{TOKEN_ALPHA}"
SUB = {"endpoint": "https://web.push.apple.com/QWxpY2U", "keys": {"p256dh": P256DH, "auth": AUTH}}


@pytest.mark.parametrize("path,body,ctype", [
    ("/", b"<html>page</html>", "text/html; charset=utf-8"),
    ("/app.css", b"css", "text/css; charset=utf-8"),
    ("/app.js", b"js", "text/javascript; charset=utf-8"),
    ("/sw.js", b"sw", "text/javascript; charset=utf-8"),
    ("/icon-180.png", b"png180", "image/png"),
    ("/icon-512.png", b"png512", "image/png"),
])
async def test_static_files(client, path, body, ctype):
    r = await client.get(BASE + path)
    assert r.status_code == 200 and r.content == body and r.headers["content-type"] == ctype


async def test_manifest_opens_the_link_itself_and_never_holds_the_token(client):
    r = await client.get(BASE + "/manifest.webmanifest")
    assert r.headers["content-type"] == "application/manifest+json"
    m = r.json()
    assert (m["id"], m["start_url"], m["scope"], m["display"]) == ("./", "./", "./", "standalone")
    assert m["name"] == "PocketTrading" and m["background_color"] == "#0F1216"
    assert TOKEN_ALPHA not in r.text


async def test_push_key_and_its_missing_words(client, runtime, limits):
    assert (await client.get(BASE + "/push-key")).json() == {"key": "BPublicKeyForTestsOnly"}
    import httpx
    from guard import Guard
    app = Guard(public.build(runtime, limits, ""), runtime.tokens, limits)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://p") as c:
        r = await c.get(BASE + "/push-key")
    assert r.status_code == 503 and "not set up" in r.json()["error"]


async def test_subscription_is_saved_under_its_link(client, pool):
    r = await client.post(BASE + "/subscription", json=SUB)
    assert r.status_code == 201 and r.json() == {"notifications": "on"}
    (link_id, endpoint, digest, p256dh, auth), = pool.sent(db.UPSERT_SUBSCRIPTION_SQL)
    assert (link_id, endpoint, len(p256dh), len(auth)) == (1, SUB["endpoint"], 65, 16)
    assert digest == db.endpoint_hash(SUB["endpoint"])
    assert pool.sent(db.TRIM_SUBSCRIPTIONS_SQL) == [(1, 5)]                  # spec §6: five a link
    assert [c[0] for c in pool.calls] == ["begin", "fetchval", "execute", "commit"]      # one transaction


@pytest.mark.parametrize("body,ctype,status,words", [
    (b"{}", "text/plain", 415, "must be JSON"),
    (b"{not json", "application/json", 422, "not valid JSON"),
    (json.dumps({"endpoint": "https://evil.example/x", "keys": {"p256dh": P256DH, "auth": AUTH}}).encode(),
     "application/json", 422, "push service"),
    (json.dumps({"endpoint": SUB["endpoint"], "keys": {"p256dh": "AAAA", "auth": AUTH}}).encode(),
     "application/json", 422, "p256dh"),
    # fix-list P16: 65 bytes starting 0x04 that are not a point on the curve — a 422 with words, nothing stored
    (json.dumps({"endpoint": SUB["endpoint"], "keys": {"p256dh": b64url(OFF_CURVE), "auth": AUTH}}).encode(),
     "application/json", 422, "not a point on the P-256 curve"),
])
async def test_bad_subscription_is_refused_with_words_and_nothing_saved(client, pool, body, ctype, status, words):
    r = await client.post(BASE + "/subscription", content=body, headers={"content-type": ctype})
    assert r.status_code == status and words in r.json()["error"]
    assert pool.calls == []


async def test_unsubscribe_deletes_only_under_its_link(client, pool):
    pool.answers[db.DELETE_SUBSCRIPTION_SQL] = "DELETE 1"
    r = await client.request("DELETE", BASE + "/subscription", json={"endpoint": SUB["endpoint"]})
    assert r.status_code == 200 and r.json() == {"notifications": "off"}
    assert pool.sent(db.DELETE_SUBSCRIPTION_SQL) == [(1, db.endpoint_hash(SUB["endpoint"]))]


async def test_unsubscribe_needs_an_endpoint(client, pool):
    r = await client.request("DELETE", BASE + "/subscription", json={"x": 1})
    assert r.status_code == 422 and pool.calls == []


async def test_unsubscribe_endpoint_at_1024_passes_and_1025_is_422(client, pool):
    """Reviewer V7: the endpoint's bound at, and above, its value."""
    head = "https://web.push.apple.com/"
    r = await client.request("DELETE", BASE + "/subscription", json={"endpoint": head + "x" * (1025 - len(head))})
    assert r.status_code == 422 and "endpoint" in r.json()["error"] and pool.calls == []
    r = await client.request("DELETE", BASE + "/subscription", json={"endpoint": head + "x" * (1024 - len(head))})
    assert r.status_code == 200 and len(pool.sent(db.DELETE_SUBSCRIPTION_SQL)) == 1


async def test_writes_per_link_stop_at_20_an_hour(client, clock):
    for _ in range(limits_mod.WRITES_PER_HOUR):
        assert (await client.post(BASE + "/subscription", json=SUB)).status_code == 201
    r = await client.post(BASE + "/subscription", json=SUB)
    assert r.status_code == 429 and "an hour" in r.json()["error"]
    clock.t += 180.0                                     # 20 an hour = one back every 3 minutes
    assert (await client.post(BASE + "/subscription", json=SUB)).status_code == 201


async def test_no_database_is_503_with_words(client, runtime):
    runtime.pool = None
    r = await client.post(BASE + "/subscription", json=SUB)
    assert r.status_code == 503 and "try again" in r.json()["error"]


async def test_database_error_on_save_is_503_with_words(client, pool):
    pool.answers[db.UPSERT_SUBSCRIPTION_SQL] = asyncpg.PostgresConnectionError("gone")
    r = await client.post(BASE + "/subscription", json=SUB)
    assert r.status_code == 503 and "try again" in r.json()["error"]


def test_public_routes_are_exactly_these(runtime, limits):
    app = public.build(runtime, limits, "k")
    routes = sorted((sorted(r.methods)[0], r.path) for r in app.routes if hasattr(r, "methods"))
    assert routes == sorted([("GET", p) for p in public.FILES] + [
        ("GET", "/manifest.webmanifest"), ("GET", "/push-key"), ("GET", "/feed"),
        ("POST", "/subscription"), ("DELETE", "/subscription")])


async def test_no_docs_routes(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await client.get(BASE + path)).status_code == 404
