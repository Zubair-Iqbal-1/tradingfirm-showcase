"""The page's own files (spec §6, §7; R5, R15, P6): no inline style or script (the CSP forbids both), no third-party
address, the notice word for word, relative addresses only, and nothing a phone must not see."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
NOTICE = ("Not investment advice. Information only, made by an automated system. Prices can be late or wrong. "
          "Trading can lose money. You decide your own trades.")
TEXT = {p.name: p.read_text() for p in STATIC.iterdir() if p.suffix in (".html", ".css", ".js")}


def test_the_notice_is_r15_word_for_word():
    assert NOTICE in TEXT["index.html"]


def test_no_inline_style_or_script():
    html = TEXT["index.html"]
    assert " style=" not in html and "<style" not in html
    assert re.findall(r"<script[^>]*>", html) == ['<script src="app.js" defer>', '<script src="day.js" defer>']
    assert not re.search(r"\son[a-z]+=", html)                           # no inline handlers


def test_no_third_party_address_anywhere():
    """R5: the page asks nothing of any other site (the SVG namespace is a name, never fetched)."""
    for name, text in TEXT.items():
        urls = set(re.findall(r"https?://[^\s\"')]+", text))
        assert urls <= {"http://www.w3.org/2000/svg"}, (name, urls)
        assert not re.search(r"[\"'(=]\s*//[a-z0-9]", text, re.I), name          # no protocol-relative address
        assert "fonts.googleapis" not in text and "@import" not in text, name


def test_page_addresses_are_relative():
    html = TEXT["index.html"]
    for ref in re.findall(r'(?:href|src)="([^"]+)"', html):
        assert not ref.startswith(("/", "http")), ref
    js = TEXT["app.js"]
    assert set(re.findall(r'fetch\("([^"]+)"', js)) == {"subscription", "push-key"}
    assert 'register("sw.js", { scope: "./" })' in js


def _body(js: str, head: str) -> str:
    """The text of one function or handler, from its head to the matching closing brace."""
    start = js.index(head)
    i, depth = js.index("{", start), 0
    for j in range(i, len(js)):
        depth += {"{": 1, "}": -1}.get(js[j], 0)
        if depth == 0:
            return re.sub(r"//[^\n]*", "", js[i:j + 1])          # code only: a comment's words are not calls
    raise AssertionError(head)


def test_the_tap_asks_permission_first_and_subscribes_with_the_key_in_hand():
    """Apple's gesture rule (review mail 014): no network before the prompt; the key is fetched at start."""
    js = TEXT["app.js"]
    turn_on = _body(js, "async function turnOn()")
    awaits = re.findall(r"await\s+([\w.]+)", turn_on)
    assert awaits[:2] == ["Notification.requestPermission", "registration.pushManager.subscribe"]
    assert "fetch(" not in turn_on and "getSubscription" not in turn_on
    handler = _body(js, 'bell.addEventListener("click"')
    assert "fetch(" not in handler and "getSubscription" not in handler
    assert re.findall(r"await\s+([\w.]+)", handler)[0] == "turnOn"
    start = _body(js, "async function start()")
    assert "loadKey()" in start
    # an active worker before any tap (M5), its wait bounded and the key loaded first (fix-list P17); the behaviour
    # itself is run for real by tests/js/bell.test.mjs (node's own test runner, CI's `pocket` job)
    assert "navigator.serviceWorker.ready" in _body(js, "async function install()")
    assert "Promise.race([install()" in start and "START_WAIT_MS" in start
    assert start.index("loadKey()") < start.index("install()")
    assert re.search(r"const START_WAIT_MS = 10000;", js)


def test_the_bell_and_the_install_card_read_the_home_screen_app_the_same_way():
    """Mail 038: day.js's install card and app.js's bell each test "is this the Home Screen app"; a drift would show the
    card in the app or hide it in a tab while the bell says otherwise."""
    def test_of(js):
        return " ".join(_body(js, "function standalone()").split())
    assert test_of(TEXT["app.js"]) == test_of(TEXT["day.js"])
    assert 'window.navigator.standalone === true' in test_of(TEXT["day.js"])


def test_the_service_worker_fetches_only_its_own_scope_and_opens_it():
    """2-lite (mail 021 item 5) gave the worker its offline copy, so it fetches now — its own scope only: the two
    fetches are the page's own request (after `keyOf` checked it starts with the scope) and the shell's files, each
    made from `self.registration.scope`; nothing is imported (chunk 1's "fetches nothing" is replaced by this)."""
    sw = TEXT["sw.js"]
    assert "importScripts" not in sw
    assert re.findall(r"fetch\(([^,)]+)", sw) == ["request", "self.registration.scope + rest"]
    assert "request.url.startsWith(scope)" in _body(sw, "function keyOf(request)")
    assert "self.registration.scope" in sw and "showNotification" in sw


def test_the_day_page_fetches_only_its_feed():
    js = TEXT["day.js"]
    assert re.findall(r"fetch\(([^\n]+)", js) == ['day ? "feed?day=" + encodeURIComponent(day) : "feed",']
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js     # feed words go in as text, never as markup


#: P4 / R2: size and money fields, hosts and ports, internal names — none may be in a file a phone loads.
SERVED_NEVER = (r"size_?shares", r"position_?size", r"risk_?budget", r"risk_?per_?share", r"\bshares\b", r"\baccount",
                r"\bcost", r"localhost", r"127\.0\.0\.1", r":80[01]\d", r"\bscanner", r"\bscorer", r"\bregime",
                r"\bverdict", r"\batr\b", r"\bfd1\b")


def test_served_bytes_hold_no_size_host_port_or_id():
    for name, text in TEXT.items():
        for bad in SERVED_NEVER:
            assert not re.search(bad, text, re.I), (name, bad)


def test_icons_are_pngs_of_the_r17_tile():
    for size in (180, 512):
        data = (STATIC / f"icon-{size}.png").read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert int.from_bytes(data[16:20], "big") == size and int.from_bytes(data[20:24], "big") == size
