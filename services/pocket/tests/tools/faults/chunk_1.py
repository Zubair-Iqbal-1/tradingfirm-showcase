"""
pocket-trading chunk 1 — the coder's own breakage set (S11): one fault per rule of the chunk, each a snippet swapped in
memory by tests/tools/reds.py. Run in the twin from /app:
  python -m tests.tools.reds tests/tools/faults/chunk_1.py --files <the chunk's test files>
"""

FAULTS = [
    # R1 — the refusal is decided first: an unknown token reaches the app instead
    ("R1-refusal-first", "guard:Guard.__call__", "    if link is None:\n        one_by_one = self.limits.stranger()",
     "    if link is None and False:\n        one_by_one = self.limits.stranger()"),
    # R1b — the refusal's bytes
    ("R1b-refusal-body", "guard:REFUSAL_BODY", None, "b'Not Found'"),
    # R2 — every stored hash is compared (a matched one stops the loop)
    ("R2-compare-every-hash", "tokens:TokenSet.match", "            found = link",
     "            return link"),
    # R2b — a malformed token is refused before any hash
    ("R2b-token-shape", "tokens:TOKEN_RE", None, "re.compile(r'[A-Za-z0-9_-]{40,44}')"),
    # R3 — the link's burst
    ("R3-link-burst", "limits:LINK_BURST", None, "41"),
    # R3b — 120 a minute
    ("R3b-link-rate", "limits:LINK_PER_MINUTE", None, "121"),
    # R4 — 20 writes an hour
    ("R4-writes-per-hour", "limits:WRITES_PER_HOUR", None, "21"),
    # R5 — the strangers' count, at its value
    ("R5-strangers-count", "limits:Limits.stranger", "if self.refused_this_minute <= STRANGERS_PER_MINUTE:",
     "if self.refused_this_minute < STRANGERS_PER_MINUTE:"),
    # R6 — the body cap
    ("R6-body-cap", "guard:BODY_MAX", None, "4095"),
    # R7 — the headers on every answer
    ("R7-headers", "guard:SECURITY_HEADERS", None, "SECURITY_HEADERS[1:]"),
    # R8 — the push-host suffix needs its dot
    ("R8-host-suffix", "push_hosts:host_allowed", "if host.endswith(entry) and len(host) > len(entry):",
     "if host.endswith(entry.lstrip('.')):"),
    # R8b — https only
    ("R8b-https-only", "push_hosts:endpoint_allowed", 'if parts.scheme != "https"', 'if parts.scheme not in ("https", "http")'),
    # R8c — port 443 or none
    ("R8c-port", "push_hosts:endpoint_allowed", "if port not in (None, 443):", "if port not in (None, 443, 8443):"),
    # R8d — the 1,024-character bound, at its value
    ("R8d-endpoint-max", "push_hosts:ENDPOINT_MAX", None, "1025"),
    # R9 — base64url only
    ("R9-b64url-strict", "push_hosts:B64URL_RE", None, "re.compile(r'[A-Za-z0-9_+/-]+')"),
    # R9b — an uncompressed point
    ("R9b-p256dh-point", "push_hosts:parse", "if p256dh[0] != 0x04:", "if p256dh[0] not in (0x02, 0x03, 0x04):"),
    # R10 — five subscriptions a link
    ("R10-five-a-link", "db:SUBSCRIPTIONS_PER_LINK", None, "6"),
    # R11 — off removes the link's subscriptions
    ("R11-off-deletes", "links:off", "        status = await conn.execute(OFF_SUBSCRIPTIONS_SQL, link_id)\n",
     "        status = 'DELETE 0'\n"),
    # R11b — every change bumps the version
    ("R11b-bump", "links:on", "        await conn.execute(BUMP_SQL)\n", "        pass\n"),
    # R12 — only an https address makes a link
    ("R12-https-link", "links:link_url", 'if not base.startswith("https://"):', 'if not base:'),
    # R13 — a 410 is gone
    ("R13-gone", "push:classify", "if http in (404, 410):", "if http == 404:"),
    # R13b — Retry-After at most 10 minutes
    ("R13b-retry-cap", "push:classify", "after = min(600, max(1, int(retry_after)))", "after = max(1, int(retry_after))"),
    # R13c — a 5xx waits
    ("R13c-5xx-waits", "push:classify", "if http is None or http >= 500:", "if http is None:"),
    # R14 — the token's life
    ("R14-jwt-life", "push:JWT_LIFE_S", None, "25 * 3600"),
    # R14b — signed once an hour per push service
    ("R14b-jwt-refresh", "push:VapidSigner.header", "if cached and now - cached[0] < JWT_REFRESH_S:",
     "if cached:"),
    # R15 — the sender checks the host again
    ("R15-second-door", "push:refused",
     "    if not push_hosts.endpoint_allowed(subscription.endpoint):\n        return Result(FAILED, None, None, \"refused: the endpoint is not on the push-host list\")\n",
     ""),
    # R15c — the real sender asks its door before anything else
    ("R15c-real-sender-door", "push:WebPushSender.send", "    no = refused(subscription)\n    if no is not None:\n        return no\n", ""),
    # R15b — the 4 KB payload
    ("R15b-payload-cap", "push:PAYLOAD_MAX", None, "8192"),
    # R16 — re-read only when the version moves
    ("R16-version-gate", "runtime:Runtime.refresh_tokens", "        if version == self.tokens.version:",
     "        if False:"),
    # R16b — a failed re-read keeps the set
    ("R16b-keep-set", "runtime:Runtime.refresh_tokens",
     "        self.tokens_error = f\"links not re-read ({type(e).__name__}); the last set is kept\"\n        return",
     "        self.tokens.replace([], None)\n        return"),
    # R17 — last seen at most every 10 minutes
    ("R17-last-seen", "runtime:LAST_SEEN_EVERY_S", None, "599.0"),
    # R18 — memory above 80 % degrades, at its value
    ("R18-memory-80", "internal:build", "if used is not None and limit and used > MEMORY_WARN * limit:",
     "if used is not None and limit and used >= MEMORY_WARN * limit:"),
    # R18b — the VAPID pair check
    ("R18b-vapid-pair", "internal:vapid_problem", "    if derived != b64url_decode(public_b64):",
     "    if False:"),
    # R18c — the public URL must be https
    ("R18c-public-url", "internal:build", 'if not (settings.pocket_public_url or "").startswith("https://"):',
     "if not settings.pocket_public_url:"),
    # R19 — /health's database bound
    ("R19-health-bound", "internal:COUNTS_BOUND_S", None, "30.0"),
    # R20 — the access logger dropped
    ("R20-access-drop", "logsafe:DropAll.filter", "    return False", "    return True"),
    # R20b — tokens redacted
    ("R20b-redact", "logsafe:redact", 'return TOKEN_IN_PATH.sub(lambda m: "/k/" + tokens.short(m.group(1)), text)',
     "return text"),
    # R21 — the manifest opens the link itself
    ("R21-manifest-scope", "public:MANIFEST", None, "{**MANIFEST, 'start_url': '/'}"),
    # R22 — the internal app is /health only (S20)
    ("R22-no-docs", "public:build",
     "app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)",
     "app = FastAPI(redirect_slashes=False)"),
    # R23 — no 307 for a trailing slash (reviewer B2)
    ("R23-no-redirect", "public:build",
     "app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)",
     "app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)"),
    # R25 — a key off the P-256 curve is a 422 (fix-list P16): the route's door
    ("R25-point-at-the-route", "push_hosts:parse", "    check_point(p256dh)\n", "    pass\n"),
    # R25b — the curve itself
    ("R25b-any-point", "push_hosts:check_point", "ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)", "True"),
    # R25c — the sender's own door (the real one and the recording one share `refused`)
    ("R25c-point-at-the-sender", "push:refused", "push_hosts.check_point(subscription.p256dh)", "pass"),
    # R25d — one bad row never stops the others
    ("R25d-loop-goes-on", "push:send_test", "            continue\n", "            raise\n"),
    # R25e — an unexpected error is seen in the exit code
    ("R25e-exit-code", "push:send_test", "return 0 if sent and not raised else 1", "return 0 if sent else 1"),
    # R25f — its words are its kind only, never the push address
    ("R25f-kind-only", "push:send_test", "failed — {type(e).__name__}", "failed — {e}"),
    # R25g — an unreadable stored address never stops the loop (reviewer B1 of the fix round)
    ("R25g-unreadable-host", "push:host_of", "except ValueError:", "except KeyError:"),
    ("R25h-no-host", "push:host_of", ' or "unreadable address"', ""),
    # R25i — the printed part of an address is its host only
    ("R25i-host-only", "push:host_of", "urlsplit(endpoint).hostname or", "endpoint or"),
    # R25j — a database that does not note the answer never stops the loop, and is seen
    ("R25j-note-failure", "push:send_test", "except db.DB_FAILURES as e:", "except KeyError as e:"),
    ("R25k-note-unseen", "push:send_test",
     "            raised += 1\n            out(f\"{row}: the database did not note it", "            out(f\"{row}: the database did not note it"),
    # R25l — only a sent row counts as sent
    ("R25l-sent-count", "push:send_test", "    sent, raised = 0, 0", "    sent, raised = 1, 0"),
    # R24 — one count line a minute (reviewer M1)
    ("R24-count-line", "limits:Limits.rollover", "return rolled if rolled and rolled[1] else None", "return None"),
]
