# pocket — PocketTrading, the phone view

`pocket` is the TradingFirm service that puts the trading day on a phone. It is a small installable web app
(PWA): the day's feed (market state, the scanner's winners, the fall-day list, the brief) and push notifications
when the market state changes. It reads the other services and never writes to them.

## How it is built

- **One process, two servers.** `main.py` starts two uvicorn apps in one event loop:
  - a **public** app, the only port ever exposed to the phone (through Tailscale Funnel);
  - an **internal** app with `GET /health` only, published on loopback.
- **The front door** (`guard.py`):
  - A pure ASGI middleware. Every public path must be `/k/<43-character token>/…` with a token that is switched on.
  - Anything else gets one identical refusal, before any parsing, body read or rate limit.
  - The token is cut out of the path before the app sees it. Logs redact any token left in a message
    (`logsafe.py`), and uvicorn's access log is off.
- **Private links** (`links.py`) are made, listed and switched off by the owner in a terminal on the host, never
  in a chat, so a token never enters a transcript.
- **Reading the other services** (`sources.py`):
  - GET only, a fixed list of routes, bounded timeouts, from one client.
  - The feed (`feed.py`) is built field by field from typed reads, and `FEED_FIELDS` is the one list of what
    may leave the service.
- **Notifications** (`events.py`, `push.py`): Web Push (RFC 8291 / aes128gcm, VAPID per RFC 8292). Push
  services are allowed by host (`push_hosts.py`), and each event sends one notification, never grouped.
- **Storage** is the project's Postgres (`db.py`, migration `038_pocket.sql`): links, subscriptions and the
  event ledger.
- **The front end** (`static/`) is plain JavaScript with no build step: `app.js` (the bell), `day.js` (the day
  page) and `sw.js` (the service worker).

## Running the tests

The unit tests need nothing outside this repository: no network, no database, no keys. They are the same list
the project's CI runs. From the repository root:

```bash
docker build --target dev -t showcase-pocket-dev:local services/pocket
```

```bash
docker run --rm --network none --memory 2g --memory-swap 2g \
  -e PYTHONDONTWRITEBYTECODE=1 -e COVERAGE_FILE=/tmp/.coverage \
  -e SERVICE_NAME=pocket-dev -e POCKET_EVENTS_ENABLED=false \
  -e SCANNER_URL=http://scanner-dev:8005 -e SCORER_URL=http://scorer-dev:8007 \
  -e REGIME_URL=http://market-regime-dev:8006 \
  -v "$PWD/services/pocket:/app:ro" \
  -v "$PWD/ci/migrations:/migrations:ro" \
  -v "$PWD/ci/compose/docker-compose.yml:/compose/docker-compose.yml:ro" \
  -v "$PWD/ci/pins:/pins:ro" \
  showcase-pocket-dev:local \
  pytest tests/test_config.py tests/test_guard.py tests/test_health.py tests/test_limits.py \
    tests/test_links.py tests/test_logs.py tests/test_migration.py tests/test_public.py tests/test_push.py \
    tests/test_push_hosts.py tests/test_reds_tool.py tests/test_runtime.py tests/test_static.py \
    tests/test_sources.py tests/test_feed.py tests/test_feeds.py tests/test_events.py -v -rs -p no:cacheprovider
```

The front-end tests run in node's own test runner:

```bash
docker run --rm --network none -v "$PWD/services/pocket:/app:ro" -w /app node:20-alpine node --test tests/js/bell.test.mjs
```

```bash
docker run --rm --network none -e TZ=Europe/Berlin -v "$PWD/services/pocket:/app:ro" -w /app node:20-alpine node --test tests/js/page.test.mjs
```

Results on this copy: **pytest 377 collected, 377 passed, 0 failed, 0 skipped**; bell **43/43**; page **17/17**,
none skipped. These are the same counts as the project's own run. The [workflow](../../.github/workflows/tests.yml)
runs the same commands on every push and pull request, and fails if any test is skipped.

### Files the tests read from outside the service

In the project, three tests read files from elsewhere in the repository. This copy carries public stand-ins
under [`ci/`](../../ci):

| Mount | Test | Stand-in |
| --- | --- | --- |
| `/migrations/038_pocket.sql` | `test_migration.py` | the project's migration 038 (one comment reworded) |
| `/compose/docker-compose.yml` | `test_config.py` | only the `pocket` and `pocket-dev` service blocks, comments removed |
| `/pins/market-regime/narrative/rules.py` | `test_feed.py` | the one `DIRECTIONS = (…)` line pocket pins against |

### Not run here: the Postgres tests

`tests/pg` checks the migration, grants and queries against a real Postgres 16. In the project, CI starts a
throwaway Postgres on an internal Docker network, creates two databases with two roles, applies migration 038
twice to each, and only then runs the tests. The tests' own conftest refuses `localhost` and the usual service
names, so a plain GitHub service container cannot stand in for that setup, and this repository's workflow does not
rebuild it. The tests are included as code. Their counts in the project (13, then 23, then 26 passing) are in
[`examples/pocket-trading`](../../examples/pocket-trading/README.md).

## What was removed for the public copy

The service was copied from the project with `git archive`, then read file by file. Changes:

- **Names:**
  - The owner's name became "the owner".
  - The two example link names became "Alpha" and "Beta". In the tests, `TOKEN_ALI` and `TOKEN_SAM` became
    `TOKEN_ALPHA` and `TOKEN_BETA`.
- **Host names:** placeholder host names in tests (`*.ts.net`, `mac.example.ts`) became `pocket.example.org`.
- **Market data:**
  - Real tickers in test fixtures became invented ones (`TSTA` … `TSTH`).
  - Two company names became "Example Corp" and "Example Technologies".
- **Kept on purpose:**
  - the product name "Tailscale Funnel";
  - Docker Compose service names (`scanner:8005`, `tradingfirm_default`, `tf-postgres` in the pg conftest's
    refusal list);
  - the public push-service hosts of Apple, Google and Mozilla;
  - the `/Users/` pattern that `test_config.py` searches for;
  - one invented base64 test endpoint.

There were no keys, tokens, VAPID material, private links or push endpoints in the service's files. Keys are
read from the environment at run time. The tests use invented keys, such as the P-256 generator point with
private value 1, never a real secret.
