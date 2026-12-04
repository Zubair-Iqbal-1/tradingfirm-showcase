"""The tests' phone key: a real point on P-256 (the curve's generator, private value 1) — never a phone's key, never a
secret. Until fix-list P16 the tests' "valid" key was 0x04 and 64 filler bytes, a point that is not on the curve, so no
test could see that such a key was stored.
"""

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from push import b64url

POINT = ec.derive_private_key(1, ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
P256DH = b64url(POINT)                                   # 87 characters, as a browser sends it
AUTH_BYTES = b"\x02" * 16
AUTH = b64url(AUTH_BYTES)
#: 0x04 and 64 zero bytes: 65 bytes, the right first byte, not on the curve.
OFF_CURVE = b"\x04" + b"\x00" * 64
