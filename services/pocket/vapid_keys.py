"""
TradingFirm — a new VAPID key pair (RFC 8292), for scripts/pocket_secrets.sh only.

Prints one line, `<private> <public>`, both base64url without padding (the private P-256 scalar, 32 bytes; the public
point, 65 bytes uncompressed). The script reads it into shell variables and writes the .env lines itself; nothing is
printed to a terminal or a log.
"""

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from push import b64url


def new_pair() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private = b64url(key.private_numbers().private_value.to_bytes(32, "big"))
    public = b64url(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    return private, public


if __name__ == "__main__":
    print(*new_pair())
