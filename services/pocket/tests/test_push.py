"""Sending a push (spec §8.4, §14): the answers sorted into kinds (S2), the VAPID header (RFC 8292, Apple's rules),
what the real sender hands pywebpush (S14), the push-host check before every send, and chunk 1's hand-sent test —
all through fakes: no test reaches a push service (G7)."""

import base64
import json
import socket

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import db
import push
from push_hosts import Subscription
from tests.fakes import FakePool
from tests.keys import AUTH_BYTES, OFF_CURVE, POINT

SUB = Subscription("https://web.push.apple.com/QWxpY2U", POINT, AUTH_BYTES)


def keypair():
    key = ec.generate_private_key(ec.SECP256R1())
    priv = push.b64url(key.private_numbers().private_value.to_bytes(32, "big"))
    pub = push.b64url(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    return key, priv, pub


@pytest.mark.parametrize("http,status", [(200, "sent"), (201, "sent"), (202, "sent"), (404, "gone"), (410, "gone"),
                                         (429, "wait"), (500, "wait"), (503, "wait"), (None, "wait"),
                                         (400, "failed"), (403, "failed"), (413, "failed")])
def test_answers_are_sorted_into_kinds(http, status):
    assert push.classify(http).status == status


@pytest.mark.parametrize("given,after", [(None, 60), ("30", 30), ("600", 600), ("601", 600), ("0", 1), ("x", 60)])
def test_retry_after_is_bounded_to_10_minutes(given, after):
    assert push.classify(429, given).retry_after == after


def test_vapid_header_is_a_valid_es256_jwt_for_the_push_origin():
    key, priv, pub = keypair()
    signer = push.VapidSigner(priv, pub, "mailto:ops@example.org", clock=lambda: 1_000_000.0)
    header = signer.header("https://web.push.apple.com/QWxpY2U")
    t, k = header.removeprefix("vapid t=").split(", k=")
    assert k == pub
    head, claims, sig = t.split(".")
    body = json.loads(push.b64url_decode(claims))
    assert body == {"aud": "https://web.push.apple.com", "exp": 1_000_000 + push.JWT_LIFE_S, "sub": "mailto:ops@example.org"}
    assert json.loads(push.b64url_decode(head)) == {"typ": "JWT", "alg": "ES256"}
    raw = push.b64url_decode(sig)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))   # raises if wrong
    assert push.JWT_LIFE_S < 24 * 3600                                     # Apple refuses more than a day ahead


def test_vapid_header_is_signed_once_an_hour_per_push_service():
    _key, priv, pub = keypair()
    now = [0.0]
    signer = push.VapidSigner(priv, pub, "mailto:ops@example.org", clock=lambda: now[0])
    first = signer.header("https://web.push.apple.com/a")
    now[0] = push.JWT_REFRESH_S - 1
    assert signer.header("https://web.push.apple.com/b") == first          # same origin, inside the hour
    assert signer.header("https://fcm.googleapis.com/x") != first          # another push service
    now[0] = push.JWT_REFRESH_S
    assert signer.header("https://web.push.apple.com/a") != first          # the hour is over


class FakePusher:
    """Stands in for pywebpush.WebPusher: records what it was handed, answers a scripted response."""
    made = []

    def __init__(self, info):
        self.info = info
        FakePusher.made.append(self)

    def send(self, data, headers=None, ttl=0, content_encoding="aes128gcm", timeout=None):
        self.sent = {"data": data, "headers": headers, "ttl": ttl, "content_encoding": content_encoding,
                     "timeout": timeout}
        answer = FakePusher.answer
        if isinstance(answer, Exception):
            raise answer
        return answer


class Resp:
    def __init__(self, status, headers=None):
        self.status_code = status
        self.headers = headers or {}


@pytest.fixture
def sender():
    _key, priv, pub = keypair()
    FakePusher.made = []
    FakePusher.answer = Resp(201)
    return push.WebPushSender(push.VapidSigner(priv, pub, "mailto:ops@example.org"), pusher_factory=FakePusher)


async def test_what_the_real_sender_hands_pywebpush(sender):
    result = await sender.send(SUB, {"v": 1, "kind": "test"}, ttl=3600, urgency="high")
    assert result == push.Result("sent", 201)
    (p,) = FakePusher.made
    assert p.info == {"endpoint": SUB.endpoint,
                      "keys": {"p256dh": push.b64url(SUB.p256dh), "auth": push.b64url(SUB.auth)}}
    assert json.loads(p.sent["data"]) == {"v": 1, "kind": "test"}
    assert p.sent["headers"]["Urgency"] == "high" and p.sent["headers"]["Authorization"].startswith("vapid t=")
    assert (p.sent["ttl"], p.sent["content_encoding"], p.sent["timeout"]) == (3600, "aes128gcm", push.TIMEOUT_S)


async def test_a_410_is_gone_and_a_429_waits_with_its_retry_after(sender):
    FakePusher.answer = Resp(410)
    assert (await sender.send(SUB, {})).status == "gone"
    FakePusher.answer = Resp(429, {"Retry-After": "120"})
    r = await sender.send(SUB, {})
    assert (r.status, r.retry_after) == ("wait", 120)


async def test_a_dropped_connection_is_a_wait_with_its_kind(sender):
    FakePusher.answer = ConnectionError("reset")
    r = await sender.send(SUB, {})
    assert r.status == "wait" and "ConnectionError" in r.words


async def test_the_sender_checks_the_push_host_again(sender):
    r = await sender.send(Subscription("https://evil.example/x", SUB.p256dh, SUB.auth), {})
    assert r.status == "failed" and "push-host list" in r.words and FakePusher.made == []


async def test_payload_over_4096_bytes_is_refused_before_any_send(sender):
    r = await sender.send(SUB, {"x": "y" * 5000})
    assert r.status == "failed" and "over 4096" in r.words and FakePusher.made == []


async def test_payload_at_4096_is_sent_and_4097_refused(sender):
    """Reviewer V11: '{"x":"' + n × y + '"}' is 8 + n bytes."""
    assert (await sender.send(SUB, {"x": "y" * 4088})).status == "sent" and len(FakePusher.made) == 1
    r = await sender.send(SUB, {"x": "y" * 4089})
    assert r.status == "failed" and "4097 bytes" in r.words and len(FakePusher.made) == 1


async def test_a_programming_error_is_raised_not_waited(sender):
    """Reviewer M4: only transport errors are a Wait; a changed library's TypeError is seen at once."""
    FakePusher.answer = TypeError("send() got an unexpected keyword argument")
    with pytest.raises(TypeError):
        await sender.send(SUB, {})
    FakePusher.answer = TimeoutError()
    assert (await sender.send(SUB, {})).status == "wait"


async def test_recording_sender_never_reaches_a_network(monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    rec = push.RecordingSender(answers=[push.Result("gone", 410)])
    assert (await rec.send(SUB, {"kind": "test"})).status == "gone"
    assert (await rec.send(SUB, {"kind": "test"})).status == "sent"
    assert len(rec.calls) == 2


def test_test_payload_carries_its_instant_and_no_token():
    from datetime import datetime, timezone
    p = push.test_payload(datetime(2026, 12, 3, 15, 10, tzinfo=timezone.utc))
    assert p == {"v": 1, "kind": "test", "at": "2026-12-03T15:10:00+00:00", "url": "./"}


async def test_hand_sent_test_sends_marks_and_removes_gone():
    pool = FakePool({db.SUBSCRIPTIONS_OF_LINK_SQL: [
        {"id": 7, "endpoint": SUB.endpoint, "p256dh": SUB.p256dh, "auth": SUB.auth},
        {"id": 8, "endpoint": "https://fcm.googleapis.com/fcm/send/x", "p256dh": SUB.p256dh, "auth": SUB.auth}]})
    rec = push.RecordingSender(answers=[push.Result("sent", 201), push.Result("gone", 410)])
    lines = []
    assert await push.send_test(pool, "test", rec, out=lines.append) == 0
    assert pool.sent(db.MARK_OK_SQL) == [(7,)] and pool.sent(db.DELETE_GONE_SQL) == [(8,)]
    assert lines[0] == "subscription 7 (web.push.apple.com): sent"
    assert "QWxpY2U" not in " ".join(lines)                                 # never the push address


@pytest.mark.parametrize("make", ["real", "recording"])
async def test_a_stored_key_off_the_curve_is_this_rows_failed_with_words(sender, make):
    """Fix-list P16: the sender's own door — a raise out of pywebpush's encryption would stop the whole test."""
    s = sender if make == "real" else push.RecordingSender()
    r = await s.send(Subscription(SUB.endpoint, OFF_CURVE, AUTH_BYTES), {"v": 1})
    assert r.status == "failed" and "not a point on the P-256 curve" in r.words
    assert FakePusher.made == [] and getattr(s, "calls", []) == []


async def test_one_bad_stored_subscription_never_stops_the_others():
    """Fix-list P16: row 7's key is off the curve, row 8's push service raises, row 9 gets its test."""
    pool = FakePool({db.SUBSCRIPTIONS_OF_LINK_SQL: [
        {"id": 7, "endpoint": SUB.endpoint, "p256dh": OFF_CURVE, "auth": AUTH_BYTES},
        {"id": 8, "endpoint": SUB.endpoint, "p256dh": POINT, "auth": AUTH_BYTES},
        {"id": 9, "endpoint": SUB.endpoint, "p256dh": POINT, "auth": AUTH_BYTES}]})

    class Sender(push.RecordingSender):
        async def send(self, subscription, payload, ttl=0, urgency="normal"):
            if len(self.calls) == 0 and subscription.p256dh == POINT:
                self.calls.append("raised once")
                raise ValueError(f"cannot send to {subscription.endpoint}")
            return await super().send(subscription, payload, ttl, urgency)
    lines = []
    assert await push.send_test(pool, "test", Sender(), out=lines.append) == 1        # seen: the exit code says so
    assert lines == ["subscription 7 (web.push.apple.com): failed — refused: keys.p256dh is not a point on the P-256 curve",
                     "subscription 8 (web.push.apple.com): failed — ValueError",
                     "subscription 9 (web.push.apple.com): sent"]
    assert pool.sent(db.MARK_OK_SQL) == [(9,)]
    assert "QWxpY2U" not in " ".join(lines)                       # an error's own words could hold the push address


@pytest.mark.parametrize("endpoint", ["https://[bad/x", "", "not an address"])
async def test_an_unreadable_stored_address_is_that_rows_failed_and_the_next_row_is_sent(endpoint):
    """Reviewer B1: the host printed on the line is never a raise, whatever was written past the route's check."""
    pool = FakePool({db.SUBSCRIPTIONS_OF_LINK_SQL: [
        {"id": 7, "endpoint": endpoint, "p256dh": POINT, "auth": AUTH_BYTES},
        {"id": 8, "endpoint": SUB.endpoint, "p256dh": POINT, "auth": AUTH_BYTES}]})
    lines = []
    assert await push.send_test(pool, "test", push.RecordingSender(), out=lines.append) == 0
    assert lines == ["subscription 7 (unreadable address): failed — refused: the endpoint is not on the push-host list",
                     "subscription 8 (web.push.apple.com): sent"]
    assert pool.sent(db.MARK_OK_SQL) == [(8,)]


@pytest.mark.parametrize("status,http", [("gone", 410), ("wait", 503), ("failed", 403)])
async def test_the_exit_code_is_1_when_nothing_was_sent(status, http):
    pool = FakePool({db.SUBSCRIPTIONS_OF_LINK_SQL: [
        {"id": 7, "endpoint": SUB.endpoint, "p256dh": POINT, "auth": AUTH_BYTES}]})
    rec = push.RecordingSender(answers=[push.Result(status, http, words="its words")])
    lines = []
    assert await push.send_test(pool, "test", rec, out=lines.append) == 1
    assert lines == [f"subscription 7 (web.push.apple.com): {status} — its words"]
    assert pool.sent(db.MARK_OK_SQL) == []
    assert pool.sent(db.DELETE_GONE_SQL) == ([(7,)] if status == "gone" else [])


@pytest.mark.parametrize("status,sql", [("sent", db.MARK_OK_SQL), ("gone", db.DELETE_GONE_SQL)])
async def test_a_database_that_does_not_note_the_answer_is_said_and_the_next_row_goes_on(status, sql):
    """Reviewer M1: the answer stands, its missing note is a line and the exit code; the second row is still sent."""
    pool = FakePool({db.SUBSCRIPTIONS_OF_LINK_SQL: [
        {"id": 7, "endpoint": SUB.endpoint, "p256dh": POINT, "auth": AUTH_BYTES},
        {"id": 8, "endpoint": SUB.endpoint, "p256dh": POINT, "auth": AUTH_BYTES}]})
    real = pool.execute

    async def execute(text, *args):
        if text == sql and args == (7,):
            raise OSError("connection lost")
        return await real(text, *args)
    pool.execute = execute
    lines = []
    rec = push.RecordingSender(answers=[push.Result(status, 201)])
    assert await push.send_test(pool, "test", rec, out=lines.append) == 1
    assert lines == [f"subscription 7 (web.push.apple.com): {status}",
                     "subscription 7 (web.push.apple.com): the database did not note it — OSError",
                     "subscription 8 (web.push.apple.com): sent"]
    assert pool.sent(db.MARK_OK_SQL)[-1] == (8,)


async def test_hand_sent_test_with_no_subscription_says_so():
    lines = []
    assert await push.send_test(FakePool({db.SUBSCRIPTIONS_OF_LINK_SQL: []}), "x", push.RecordingSender(),
                                out=lines.append) == 1
    assert "tap the bell" in lines[0]


def test_b64url_round_trip():
    raw = bytes(range(40))
    assert push.b64url_decode(push.b64url(raw)) == raw and "=" not in push.b64url(raw)
    assert base64.urlsafe_b64decode(push.b64url(raw) + "==") == raw
