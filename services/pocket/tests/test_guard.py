"""The public port's front door (spec §5, §6): the one refusal decided first, the link's limits, the body cap, the
security headers on every answer, the token cut out of the path."""

import hmac

import pytest

import guard
import limits as limits_mod
import tokens
from tests.conftest import TOKEN_ALPHA, TOKEN_OFF, TOKEN_BETA
from tests.fakes import FakePool
from tests.keys import AUTH, P256DH

SUB_OK = {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": P256DH, "auth": AUTH}}


def _bytes(r):
    return r.status_code, sorted((k, v) for k, v in r.headers.items() if k != "date"), r.content


async def test_every_refusal_is_the_same_bytes(client):
    """R4, mail 003 point 7, reviewer M1: eight ways a stranger can ask, one answer, byte for byte."""
    answers = [
        await client.get("/"),                                                    # an unknown path
        await client.get("/k/" + "Z" * 43 + "/"),                                 # an unknown token
        await client.get(f"/k/{TOKEN_OFF}/"),                                     # a switched-off token
        await client.get("/k/short/"),                                            # a malformed token
        await client.post("/k/" + "Z" * 43 + "/subscription", content=b"x" * 10_000),   # an oversize body
        await client.post("/k/" + "Z" * 43 + "/subscription", content=b"{not json",
                          headers={"content-type": "application/json"}),          # a malformed body
        await client.get("/k/" + "Z" * 43 + "/feed?day=not-a-day"),               # a bad day
        await client.put(f"/k/{TOKEN_ALPHA}/subscription", json=SUB_OK),            # a bad method on a real path
    ]
    first = _bytes(answers[0])
    assert first[0] == 404 and first[2] == b"Not found"
    for r in answers[1:]:
        assert _bytes(r) == first


@pytest.mark.parametrize("path", ["/docs", "/push-key/", "/app.js/", "/subscription/", "//app.js"])
async def test_unknown_inner_path_with_a_valid_link_is_the_refusal(client, path):
    """Spec §10 (reviewer B2): a trailing slash is "anything else" too — the refusal, never a 307 redirect."""
    r = await client.get(f"/k/{TOKEN_ALPHA}{path}")
    assert _bytes(r) == _bytes(await client.get("/nothing"))
    assert "location" not in r.headers


async def test_a_delete_body_over_4096_bytes_is_413(client):
    """Spec §6: POST and DELETE both read at most 4,096 bytes (reviewer V1)."""
    r = await client.request("DELETE", f"/k/{TOKEN_ALPHA}/subscription", content=b"x" * 4097,
                             headers={"content-type": "application/json"})
    assert r.status_code == 413


async def _drive(app, method, path, chunks):
    sent = []

    async def send(m):
        sent.append(m)
    pieces = list(chunks)

    async def receive():
        if not pieces:
            return {"type": "http.disconnect"}
        body = pieces.pop(0)
        return {"type": "http.request", "body": body, "more_body": bool(pieces)}
    await app({"type": "http", "method": method, "path": path, "raw_path": path.encode(), "headers": [
        (b"content-type", b"application/json")], "query_string": b""}, receive, send)
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


async def test_a_body_sent_in_pieces_is_capped_on_its_whole_size(app):
    """Reviewer V2: five 1,000-byte pieces are 5,000 bytes — over the cap, whatever each piece is."""
    assert await _drive(app, "POST", f"/k/{TOKEN_ALPHA}/subscription", [b"x" * 1000] * 5) == 413
    assert await _drive(app, "POST", f"/k/{TOKEN_ALPHA}/subscription", [b"{}", b" " * 4094]) == 422   # 4,096: read


async def test_one_count_line_a_minute_past_the_strangers_number(client, clock):
    """Spec §6, reviewer M1: past 300 a minute the refusals stop being logged one by one, and the minute's count is
    one line, written at the first refusal of a later minute."""
    import logging
    lines = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    logger = logging.getLogger("pocket.guard")
    logger.addHandler(handler)
    old = logger.level
    logger.setLevel(logging.INFO)
    try:
        clock.t = 600.0
        for _ in range(400):
            await client.get("/")
        assert lines.count("refused a request") == 300
        assert not [x for x in lines if x.startswith("the last minute")]
        clock.t = 660.0
        await client.get("/")
        assert [x for x in lines if x.startswith("the last minute")] == [
            "the last minute refused 400 requests; 100 of them were not logged one by one"]
        clock.t = 720.0
        await client.get("/")                                     # a quiet minute: no count line
        assert len([x for x in lines if x.startswith("the last minute")]) == 1
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)


async def test_valid_link_reaches_the_page_with_the_token_cut_out(client, runtime):
    r = await client.get(f"/k/{TOKEN_ALPHA}/")
    assert r.status_code == 200 and r.content == b"<html>page</html>"
    assert runtime.seen_links == [1]


async def test_inner_app_never_sees_the_token():
    seen = {}

    async def inner(scope, receive, send):
        seen.update(path=scope["path"], raw=scope["raw_path"], link=scope["state"]["link"].name)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})
    g = guard.Guard(inner, tokens.TokenSet([tokens.Link(1, "Alpha", tokens.token_hash(TOKEN_ALPHA))]),
                    limits_mod.Limits())
    sent = []

    async def send(m):
        sent.append(m)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    await g({"type": "http", "path": f"/k/{TOKEN_ALPHA}/app.js", "method": "GET", "headers": []}, receive, send)
    assert seen == {"path": "/app.js", "raw": b"/app.js", "link": "Alpha"}
    assert TOKEN_ALPHA not in repr(seen)


async def test_every_public_answer_carries_the_headers(client):
    for r in (await client.get("/"), await client.get(f"/k/{TOKEN_ALPHA}/"), await client.get(f"/k/{TOKEN_ALPHA}/push-key"),
              await client.post(f"/k/{TOKEN_ALPHA}/subscription", content=b"x", headers={"content-type": "text/plain"})):
        for name, value in guard.SECURITY_HEADERS:
            assert r.headers.get(name) == value, (r.status_code, name)
        assert "server" not in r.headers


async def test_csp_allows_only_the_apps_own_origin():
    csp = dict(guard.SECURITY_HEADERS)["content-security-policy"]
    assert "default-src 'none'" in csp and "http" not in csp and "*" not in csp and "unsafe" not in csp


async def test_link_over_its_limit_gets_429_with_words(client, clock):
    for _ in range(limits_mod.LINK_BURST):
        assert (await client.get(f"/k/{TOKEN_ALPHA}/app.css")).status_code == 200
    r = await client.get(f"/k/{TOKEN_ALPHA}/app.css")
    assert r.status_code == 429 and r.headers["retry-after"] == "60"
    assert "Too many requests" in r.text
    assert (await client.get(f"/k/{TOKEN_BETA}/app.css")).status_code == 200      # another link is untouched
    clock.t += 1.0                                                               # 120 a minute = 2 a second back
    assert (await client.get(f"/k/{TOKEN_ALPHA}/app.css")).status_code == 200


async def test_body_over_4096_bytes_is_413_and_at_4096_passes(client):
    big = b"{" + b" " * 4094 + b"}"
    assert len(big) == 4096
    r = await client.post(f"/k/{TOKEN_ALPHA}/subscription", content=big, headers={"content-type": "application/json"})
    assert r.status_code != 413
    r = await client.post(f"/k/{TOKEN_ALPHA}/subscription", content=big + b" ", headers={"content-type": "application/json"})
    assert r.status_code == 413


async def test_link_requests_never_count_in_the_strangers_bucket(client, limits):
    for _ in range(5):
        await client.get(f"/k/{TOKEN_ALPHA}/app.css")
    assert limits.refused_this_minute == 0
    await client.get("/k/" + "Z" * 43 + "/")
    assert limits.refused_this_minute == 1


async def test_thousand_refusals_make_no_database_read(app, client, runtime):
    """Mail 006 note 4: the token check reads memory only."""
    pool = FakePool()
    runtime.pool = pool
    for i in range(1000):
        await client.get(f"/k/{'Z' * 42}{i % 10}/")
    assert pool.calls == []


def test_match_compares_every_hash(monkeypatch):
    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(tokens.hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    s = tokens.TokenSet([tokens.Link(i, f"n{i}", tokens.token_hash(f"{i:043d}")) for i in range(1, 6)])
    assert s.match(f"{1:043d}").id == 1                 # matched first: still five compares
    assert len(calls) == 5
    assert s.match("Z" * 43) is None and len(calls) == 10


@pytest.mark.parametrize("bad", ["", "A" * 42, "A" * 44, "A" * 42 + "!", None, 42])
def test_malformed_token_is_none_before_any_hash(bad, monkeypatch):
    s = tokens.TokenSet([tokens.Link(1, "Alpha", tokens.token_hash(TOKEN_ALPHA))])
    hashed = []
    real = tokens.token_hash
    monkeypatch.setattr(tokens, "token_hash", lambda t: hashed.append(t) or real(t))
    assert s.match(bad) is None
    assert hashed == []                                  # refused on its shape, no hash made


def test_new_tokens_are_43_urlsafe_characters_and_unique():
    made = {tokens.new_token() for _ in range(200)}
    assert len(made) == 200
    assert all(tokens.TOKEN_RE.fullmatch(t) for t in made)


def test_the_stored_hash_is_sha256_of_the_token_text():
    """R4: only the SHA-256 is stored — 32 bytes, the CHECK on links.token_sha256 (reviewer V9)."""
    import hashlib
    assert tokens.token_hash(TOKEN_ALPHA) == hashlib.sha256(TOKEN_ALPHA.encode("ascii")).digest()
    assert len(tokens.token_hash(TOKEN_ALPHA)) == 32


def test_short_name_is_8_hex_of_the_hash_never_the_token():
    assert tokens.short(TOKEN_ALPHA) == tokens.token_hash(TOKEN_ALPHA).hex()[:8]
    assert TOKEN_ALPHA[:8] != tokens.short(TOKEN_ALPHA)


async def test_the_first_requests_header_names_are_logged_once_and_never_a_value(client, monkeypatch):
    """Fix-list P20 (mail 020): what Funnel's proxy adds is read from one line after the deploy — names only."""
    lines = []
    monkeypatch.setattr(guard.log, "info", lambda msg, *a: lines.append(msg % a if a else msg))
    await client.get("/k/" + "Z" * 43 + "/", headers={"X-Forwarded-For": "203.0.113.9", "X-Probe": "value-x"})
    await client.get(f"/k/{TOKEN_ALPHA}/", headers={"X-Second": "y"})
    named = [x for x in lines if x.startswith("the first request's header names:")]
    assert named == [named[0]] and "x-forwarded-for" in named[0] and "x-probe" in named[0]
    assert "203.0.113.9" not in " ".join(lines) and "value-x" not in " ".join(lines) and "x-second" not in named[0]
