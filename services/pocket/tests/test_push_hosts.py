"""The push-host list (spec §6, R5): only Apple's, Google's and Mozilla's push services, https on 443, no userinfo."""

import pytest

import push_hosts
from push import b64url
from tests.keys import AUTH, OFF_CURVE, P256DH, POINT


@pytest.mark.parametrize("endpoint", [
    "https://web.push.apple.com/QWxpY2U",
    "https://api.push.apple.com/x",
    "https://fcm.googleapis.com/fcm/send/abc",
    "https://updates.push.services.mozilla.com/wpush/v2/abc",
    "https://eu.push.services.mozilla.com/x",
    "https://web.push.apple.com:443/x",
])
def test_push_hosts_allowed(endpoint):
    assert push_hosts.endpoint_allowed(endpoint)


@pytest.mark.parametrize("endpoint", [
    "https://push.apple.com.evil.example/x",          # the list's name inside a stranger's
    "https://evilpush.apple.com/x",                     # a suffix without its dot
    "https://push.apple.com/x",                         # the bare suffix is not a host on the list
    "https://user@web.push.apple.com/x",                # userinfo
    "https://user:pw@web.push.apple.com/x",
    "http://web.push.apple.com/x",                      # not https
    "https://web.push.apple.com:8443/x",                # another port
    "https://fcm.googleapis.com.evil.example/x",
    "https://evil.example/fcm.googleapis.com",
    "https://evilfcm.googleapis.com/x",                 # the exact-host half of the list (reviewer V6)
    "https://googleapis.com/x",
    "https://x.fcm.googleapis.com/x",                   # fcm is exact, not a suffix
    "https://web.push.apple.com:notaport/x",
    "https://" + "a" * 1100 + ".push.apple.com/x",     # over 1,024 characters
    "", None, 5,
])
def test_push_host_list(endpoint):
    assert not push_hosts.endpoint_allowed(endpoint)


def test_endpoint_at_1024_characters_passes_and_1025_fails():
    head = "https://web.push.apple.com/"
    assert push_hosts.endpoint_allowed(head + "x" * (1024 - len(head)))
    assert not push_hosts.endpoint_allowed(head + "x" * (1025 - len(head)))


def test_a_point_on_the_curve_passes_and_one_off_it_is_refused():
    """Fix-list P16: 0x04 + 64 bytes is the right shape for both; only a point on P-256 may pass."""
    push_hosts.check_point(POINT)
    off_by_one = POINT[:-1] + bytes([POINT[-1] ^ 1])              # the real point with one bit changed
    for bad in (OFF_CURVE, off_by_one, b"\x04" + b"\x01" * 64, b"\x04" + b"\xff" * 64, b"", b"\x04"):
        with pytest.raises(push_hosts.BadSubscription, match="not a point on the P-256 curve"):
            push_hosts.check_point(bad)


def test_parse_refuses_a_key_off_the_curve():
    with pytest.raises(push_hosts.BadSubscription, match="P-256 curve"):
        push_hosts.parse({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": b64url(OFF_CURVE), "auth": AUTH}})


def test_parse_keeps_the_raw_keys():
    sub = push_hosts.parse({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": P256DH, "auth": AUTH}})
    assert (len(sub.p256dh), sub.p256dh[0], len(sub.auth)) == (65, 4, 16)


@pytest.mark.parametrize("body,words", [
    ([], "the body is"),
    ({"endpoint": "https://web.push.apple.com/x"}, "keys must be"),
    ({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "!!!", "auth": AUTH}}, "not base64url"),
    ({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "AA" + "A" * 85, "auth": AUTH}}, "uncompressed"),
    ({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "Ag" + "A" * 85, "auth": AUTH}}, "uncompressed"),
    ({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": P256DH, "auth": "A" * 24}}, "16 bytes"),
    ({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": P256DH, "auth": "A" * 21}}, "not base64url"),
    ({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "BA" + "A" * 84 + "+", "auth": AUTH}},
     "not base64url"),                                   # standard base64's "+" is not base64url
    ({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": P256DH, "auth": 7}}, "base64url string"),
])
def test_parse_refuses_with_words(body, words):
    with pytest.raises(push_hosts.BadSubscription, match=words):
        push_hosts.parse(body)
