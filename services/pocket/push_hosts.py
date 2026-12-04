"""
TradingFirm — the only push services PocketTrading ever sends to (spec docs/specs/pocket-trading.md §6, R5).

One list, used at two doors (S6): the subscription route refuses an endpoint on any other host, and the sender checks
again before every send, so the service never sends to an address a stranger picked. The same two doors check the
phone's key (fix-list P16): a 65-byte value starting 0x04 that is not a point on P-256 would be stored, and later raise
out of the encryption — it is a 422 at the route and never stored, and a `failed` with words at the sender.
"""

import base64
import binascii
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec

#: (exact host) or (".suffix" = any host ending in it). Apple's web push, Google's FCM, Mozilla's autopush.
PUSH_HOSTS = ("web.push.apple.com", ".push.apple.com", "fcm.googleapis.com",
              "updates.push.services.mozilla.com", ".push.services.mozilla.com")
ENDPOINT_MAX = 1024
P256DH_BYTES = 65
AUTH_BYTES = 16


class BadSubscription(ValueError):
    """A subscription refused, with words that say how to fix it (a 422)."""


@dataclass(frozen=True)
class Subscription:
    endpoint: str
    p256dh: bytes
    auth: bytes


def host_allowed(host: str) -> bool:
    host = (host or "").lower()
    for entry in PUSH_HOSTS:
        if entry.startswith("."):
            if host.endswith(entry) and len(host) > len(entry):
                return True
        elif host == entry:
            return True
    return False


def endpoint_allowed(endpoint) -> bool:
    """https only, port 443 or none, no userinfo, a host on the list, at most 1,024 characters."""
    if not isinstance(endpoint, str) or not 0 < len(endpoint) <= ENDPOINT_MAX:
        return False
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return False
    if port not in (None, 443):
        return False
    return host_allowed(parts.hostname or "")


B64URL_RE = re.compile(r"[A-Za-z0-9_-]+")


def _b64(value, name: str, size: int) -> bytes:
    if not isinstance(value, str) or not value or len(value) > 200:
        raise BadSubscription(f"keys.{name} must be a base64url string")
    if not B64URL_RE.fullmatch(value):    # "+", "/" and "=" belong to standard base64, not base64url
        raise BadSubscription(f"keys.{name} is not base64url")
    try:                                   # validate=True: a stray character is an error, never silently dropped
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise BadSubscription(f"keys.{name} is not base64url") from None
    if len(raw) != size:
        raise BadSubscription(f"keys.{name} must decode to {size} bytes")
    return raw


def check_point(p256dh: bytes) -> None:
    """BadSubscription unless the bytes are a point **on** P-256, the curve web push encrypts to (the 65 bytes and the
    0x04 of an uncompressed one are held by `parse`, and the 65 by the table's CHECK)."""
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    except ValueError:
        raise BadSubscription("keys.p256dh is not a point on the P-256 curve") from None


def parse(body) -> Subscription:
    """A browser's `PushSubscription.toJSON()` → a Subscription, or BadSubscription with its words."""
    if not isinstance(body, dict):
        raise BadSubscription("the body is {endpoint, keys: {p256dh, auth}}")
    endpoint = body.get("endpoint")
    if not endpoint_allowed(endpoint):
        raise BadSubscription("endpoint must be an https address of Apple's, Google's or Mozilla's push service")
    keys = body.get("keys")
    if not isinstance(keys, dict):
        raise BadSubscription("keys must be {p256dh, auth}")
    p256dh = _b64(keys.get("p256dh"), "p256dh", P256DH_BYTES)
    if p256dh[0] != 0x04:
        raise BadSubscription("keys.p256dh must be an uncompressed P-256 point")
    check_point(p256dh)
    return Subscription(endpoint=endpoint, p256dh=p256dh, auth=_b64(keys.get("auth"), "auth", AUTH_BYTES))
