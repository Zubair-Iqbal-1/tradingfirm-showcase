"""
TradingFirm — the private links' tokens (spec docs/specs/pocket-trading.md §5, R4).

A token is 32 random bytes, base64url without padding (43 characters). Only its SHA-256 is ever stored. A request's
token is checked against the in-memory set of the links that are on — every stored hash compared with
`hmac.compare_digest`, so the time spent does not depend on which one matched — and the set is reloaded only when the
links script bumps `pocket.links_version` (mail 006 note 4: no database read per request).
"""

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

TOKEN_BYTES = 32
TOKEN_CHARS = 43
#: The only token shape a path may carry; anything else is refused before any hash is made.
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")


def new_token() -> str:
    """32 random bytes as base64url without padding."""
    return base64.urlsafe_b64encode(secrets.token_bytes(TOKEN_BYTES)).rstrip(b"=").decode("ascii")


def token_hash(token: str) -> bytes:
    """The SHA-256 of the token's text — what `pocket.links.token_sha256` holds."""
    return hashlib.sha256(token.encode("ascii")).digest()


def short(token_or_hash) -> str:
    """The first 8 hex of the hash: the only name a log line, a cache or a test output ever gives a link."""
    digest = token_or_hash if isinstance(token_or_hash, bytes) else token_hash(token_or_hash)
    return digest.hex()[:8]


@dataclass(frozen=True)
class Link:
    id: int
    name: str
    token_sha256: bytes

    @property
    def short(self) -> str:
        return short(self.token_sha256)


class TokenSet:
    """The links that are on, in memory. `match` compares the request's hash with every stored hash."""

    def __init__(self, links=()):
        self._links: tuple[Link, ...] = tuple(links)
        self.version: int | None = None

    def replace(self, links, version: int | None) -> None:
        self._links = tuple(links)
        self.version = version

    def __len__(self) -> int:
        return len(self._links)

    def match(self, token: str):
        """The link whose hash equals the token's, or None. A malformed token is None before any hash is made."""
        if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
            return None
        wanted = token_hash(token)
        found = None
        for link in self._links:                       # every hash is compared, matched or not (constant per set)
            if hmac.compare_digest(link.token_sha256, wanted):
                found = link
        return found
