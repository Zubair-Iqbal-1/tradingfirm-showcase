"""
TradingFirm — sending a web push (spec docs/specs/pocket-trading.md §8.4; R5, R6).

One interface, `Sender.send(subscription, payload, ttl, urgency) -> Result`:
  - `WebPushSender` — pywebpush's `WebPusher.send` (aes128gcm) in a thread, timeout 10 s, with a VAPID header (RFC 8292)
    signed here once an hour per push-service origin (Apple refuses an `exp` more than a day ahead and asks for no more
    than one JWT refresh an hour; spec §14). pywebpush is imported only when this sender is built.
  - `RecordingSender` — every test's sender (G7): records each call, answers what the test scripted. No test reaches a
    push service.
Before every send the endpoint's host is checked against `push_hosts.PUSH_HOSTS` again (the second door, S6).
The payload never holds a link's token: the service worker opens its own scope.

The hand-sent test of chunk 1 (on the twin): `python -m push test "<link name>"` — prints one line per subscription
(its id and host, never its address) and removes the ones the push service says are gone.
"""

import asyncio
import base64
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

import push_hosts

TIMEOUT_S = 10.0
#: The VAPID token's life (Apple: at most a day ahead) and how often it is signed anew (Apple: at most once an hour).
JWT_LIFE_S = 12 * 3600
JWT_REFRESH_S = 3600
TTL_S = 3600
PAYLOAD_MAX = 4096
SENT, GONE, WAIT, FAILED = "sent", "gone", "wait", "failed"


@dataclass(frozen=True)
class Result:
    status: str                       # sent | gone | wait | failed
    http: int | None = None
    retry_after: int | None = None
    words: str = ""


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def classify(http: int | None, retry_after=None, words: str = "") -> Result:
    """A push service's answer sorted into the spec's kinds (S2)."""
    if http in (200, 201, 202):
        return Result(SENT, http)
    if http in (404, 410):
        return Result(GONE, http, words=words or "the push service says the subscription is gone")
    if http == 429:
        try:
            after = min(600, max(1, int(retry_after))) if retry_after is not None else 60
        except (TypeError, ValueError):
            after = 60
        return Result(WAIT, http, after, words or "the push service asked to wait")
    if http is None or http >= 500:
        return Result(WAIT, http, None, words or "the push service did not answer")
    return Result(FAILED, http, None, words or f"the push service refused it (HTTP {http})")


class VapidSigner:
    """Signs `vapid t=<JWT>, k=<public key>` with the service's P-256 key; one token per audience per hour."""

    def __init__(self, private_b64: str, public_b64: str, subject: str, clock=time.time):
        from cryptography.hazmat.primitives.asymmetric import ec

        self._key = ec.derive_private_key(int.from_bytes(b64url_decode(private_b64), "big"), ec.SECP256R1())
        self.public_b64 = public_b64
        self.subject = subject
        self.clock = clock
        self._cache: dict[str, tuple[float, str]] = {}

    def header(self, endpoint: str) -> str:
        parts = urlsplit(endpoint)
        audience = f"{parts.scheme}://{parts.netloc}"
        now = self.clock()
        cached = self._cache.get(audience)
        if cached and now - cached[0] < JWT_REFRESH_S:
            return cached[1]
        value = f"vapid t={self._jwt(audience, int(now) + JWT_LIFE_S)}, k={self.public_b64}"
        self._cache[audience] = (now, value)
        return value

    def _jwt(self, audience: str, exp: int) -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

        head = b64url(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        claims = b64url(json.dumps({"aud": audience, "exp": exp, "sub": self.subject}, separators=(",", ":")).encode())
        signing_input = f"{head}.{claims}".encode("ascii")
        r, s = decode_dss_signature(self._key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
        return f"{head}.{claims}.{b64url(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def refused(subscription) -> Result | None:
    """The sender's own door (S6), the same two checks as the route's: a stored subscription whose host is not on the
    list or whose key is not a P-256 point is this one row's `failed` with words, never a raise (fix-list P16)."""
    if not push_hosts.endpoint_allowed(subscription.endpoint):
        return Result(FAILED, None, None, "refused: the endpoint is not on the push-host list")
    try:
        push_hosts.check_point(subscription.p256dh)
    except push_hosts.BadSubscription as e:
        return Result(FAILED, None, None, f"refused: {e}")
    return None


@dataclass
class RecordingSender:
    """Every test's sender: no network. `answers` is consumed in order; when it runs out every send is `sent`."""
    answers: list = field(default_factory=list)
    calls: list = field(default_factory=list)

    async def send(self, subscription, payload: dict, ttl: int = TTL_S, urgency: str = "normal") -> Result:
        no = refused(subscription)
        if no is not None:
            return no
        self.calls.append({"endpoint": subscription.endpoint, "payload": payload, "ttl": ttl, "urgency": urgency})
        return self.answers.pop(0) if self.answers else Result(SENT, 201)


#: The errors that mean "no answer from the push service" — a Wait (S2). Anything else (a TypeError from a changed
#: library, a bug) is not a Wait: it raises, so it is seen at once instead of being retried as silence (reviewer M4).
TRANSPORT_ERRORS: tuple = (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError)


class WebPushSender:
    def __init__(self, signer: VapidSigner, pusher_factory=None, transport_errors=None):
        if pusher_factory is None:
            from pywebpush import WebPusher        # imported only here (the real door)
            from requests import RequestException  # pywebpush's HTTP client
            pusher_factory = WebPusher
            transport_errors = (*TRANSPORT_ERRORS, RequestException)
        self.signer = signer
        self.pusher_factory = pusher_factory
        self.transport_errors = transport_errors or TRANSPORT_ERRORS

    async def send(self, subscription, payload: dict, ttl: int = TTL_S, urgency: str = "normal") -> Result:
        no = refused(subscription)
        if no is not None:
            return no
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if len(data) > PAYLOAD_MAX:
            return Result(FAILED, None, None, f"refused: the payload is {len(data)} bytes, over {PAYLOAD_MAX}")
        info = {"endpoint": subscription.endpoint,
                "keys": {"p256dh": b64url(subscription.p256dh), "auth": b64url(subscription.auth)}}
        headers = {"Authorization": self.signer.header(subscription.endpoint), "Urgency": urgency}

        def call():
            return self.pusher_factory(info).send(data, headers=headers, ttl=ttl, content_encoding="aes128gcm",
                                                  timeout=TIMEOUT_S)
        try:
            response = await asyncio.wait_for(asyncio.to_thread(call), TIMEOUT_S + 2)
        except self.transport_errors as e:       # a timeout or a dropped connection is a Wait (S2), said by its kind
            return Result(WAIT, None, None, f"no answer: {type(e).__name__}")
        http = getattr(response, "status_code", None)
        retry = (getattr(response, "headers", None) or {}).get("Retry-After")
        return classify(http, retry)


def test_payload(now: datetime | None = None) -> dict:
    """The hand-sent test's payload: its instant only; the phone writes "PocketTrading test · 16:10"."""
    return {"v": 1, "kind": "test", "at": (now or datetime.now(timezone.utc)).isoformat(), "url": "./"}


def host_of(endpoint: str) -> str:
    """The push service's host, the only part of a push address that is ever printed."""
    try:
        return urlsplit(endpoint).hostname or "unreadable address"
    except ValueError:                           # e.g. "https://[x/": a row written past the route's own check
        return "unreadable address"


async def send_test(pool, name: str, sender, out=print) -> int:
    """Chunk 1's hand-sent test to one link's subscriptions. One row's trouble is that row's line and the others go on
    (S2's item; fix-list P16): an unexpected error of the send, and a database that does not note the answer, are said
    by their kind only (an error's own words could hold the push address) and make the exit code 1, so they are seen.
    0 when at least one was sent and nothing raised."""
    import db
    from push_hosts import Subscription

    rows = await db.subscriptions_of_link(pool, name)
    if not rows:
        out(f"no subscription for a link named {name!r} that is on — tap the bell on the phone first")
        return 1
    sent, raised = 0, 0
    for r in rows:
        sub = Subscription(r["endpoint"], bytes(r["p256dh"]), bytes(r["auth"]))
        row = f"subscription {r['id']} ({host_of(sub.endpoint)})"
        try:
            result = await sender.send(sub, test_payload(), TTL_S, "normal")
        except Exception as e:  # noqa: BLE001 — one row, said by its kind; the next rows still get their test
            raised += 1
            out(f"{row}: failed — {type(e).__name__}")
            continue
        out(f"{row}: {result.status}" + (f" — {result.words}" if result.words else ""))
        try:
            if result.status == SENT:
                sent += 1
                await db.mark_ok(pool, r["id"])
            elif result.status == GONE:
                await db.delete_gone(pool, r["id"])
        except db.DB_FAILURES as e:              # the answer stands; only its note in the database is missing
            raised += 1
            out(f"{row}: the database did not note it — {type(e).__name__}")
    return 0 if sent and not raised else 1


async def _main(argv) -> int:
    if len(argv) != 2 or argv[0] != "test":
        print('usage: python -m push test "<link name>"')
        return 2
    import db
    from config import settings

    signer = VapidSigner(settings.pocket_vapid_private_key.get_secret_value(), settings.pocket_vapid_public_key,
                         settings.pocket_vapid_subject)
    pool = await db.create_pool(settings.pocket_database_url.get_secret_value())
    try:
        return await send_test(pool, argv[1], WebPushSender(signer))
    finally:
        await pool.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
