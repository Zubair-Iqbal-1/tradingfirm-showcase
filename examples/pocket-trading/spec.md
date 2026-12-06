# Spec — pocket-trading (PocketTrading, the phone app for the owner and a few friends)

Written Fri 27.11.2026 from 16:34 Berlin (10:34 New York) by the PocketTrading coder; round 2 (the reviewer's FIX, 84,
and the review chat's mail 006) 16:53–16:57 Berlin, with mails 007-review and 008 to 17:02; round 3 (the reviewer's
FIX, 90: NB1, NB2, M4–M6 and its small list) 17:04–17:10 Berlin. Round 3 **PASS, 93** (received 17:12); its M7–M9
folded in by 17:13. **Approved by the review chat at 17:29 Berlin** (mail 011, the owner's word A1), with its five lines
folded in by 17:31 (Q4 and Q5 decided, D13 yes, the direction words, the line never cut, the distance's format).
Brief: `ReviewChat docs/briefs/pocket-trading.md` (R6a of 27.11 16:20; R11b of 16:49, which supersedes R11 / R11a and
takes "cannot judge" off the app). Base: `ac61e580`. Boards: `docs/parts/pocket-trading/mockups/2026-11-27/`
(`Main.dc.html`, `Earlier.dc.html`). Mails 001–008 of `docs/parts/pocket-trading/mail/`; **mail 005 (the field map)
is part of this spec, with the corrections of §3.1**. Rules: agent-system, pre-review, the 95 standards (W1–W4 apply;
AI1–AI5 n/a — no model call), `rules-and-preferences.md`, `dashboard.md`, `fall-day-preset.md`, `regime-watcher.md`.
Decided: **Q1** option 1 (§15.1, mail 006); the brief box reads the narrative read, **N2** (§4.3, mail 007-review);
**"cannot judge" is not on the app** — no notification, no N item, no `/health` line (mail 007-review §2); D1 as mail
006 note 3, D2–D12 accepted; mail 008's notes 1–8 are in; **Q6** answered by mail 008 note 6 (a new CI job block).
The spec's `approved` comes from the review chat (mail 007-review §3). **Q4** → option 1 and **Q5** → option 1
(mail 011, §18); **D13** yes; nothing open.

## 1. What it is (G1, three sentences)
A new service, `pocket`, serves one read-only dark page per private link — today's and earlier sessions' winners with
their plans and results, the market state and its changes, the narrative read's plain line and the fall-day list — built once a
minute from GETs to the scanner, the scorer and market-regime, and nothing else. It sends a web-push notification on
the events of brief §2.5 (late ones marked "Late:", R6a) to the phones that turned the bell on. It is reachable from
the internet only through Tailscale Funnel on one port; links are made and switched off on the Mac by a script; paid
calls 0, AI calls 0, market-data vendor calls 0.

## 2. The service's shape (R1, R14)

| what | value | reason |
|---|---|---|
| code | `services/pocket/` — Python 3.12, FastAPI, asyncpg, httpx, pywebpush; the page is static files (`static/`: `index.html`, `app.css`, `app.js`, `sw.js`, icons), **no build chain** | the other services' stack; nothing to compile |
| public port | prod `127.0.0.1:8008`, twin `127.0.0.1:8018` — **the only port ever given to Funnel** | R1 |
| internal port | prod `127.0.0.1:8009`, twin `127.0.0.1:8019` — `GET /health` only | Funnel forwards *every* path of its port; `/health` must not be public (§10) |
| one process | one uvicorn process, `--workers 1`, two `uvicorn.Server`s in one event loop (public app, internal app) | one poller and one sender (S9); the limits are in memory (§6) |
| database | own schema `pocket` in the shared Postgres; migration `038_pocket.sql` (number checked free right before its commit); role `pocket_app` (prod) / `pocket_dev` (twin), each able to use and write **only** schema `pocket` of its own database (§9.4) | R5 |
| Redis | **none** — no client, no `REDIS_URL` (mail 003 point 2) | events come from GETs (§8) |
| network | **open: Q5** (§13 item 7) | — |
| compose | `pocket` (profile `pocket`) and `pocket-dev` (profile `dev`), ports on `127.0.0.1`, `mem_limit` = `memswap_limit`, healthcheck on the internal port, `logging: max-size 10m, max-file 3`, `read_only: true` + `tmpfs: /tmp`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, no Docker socket, no volume in prod (the dev block: five mounts, **every one read-only** — the source over `/app`, the migrations, `docker-compose.yml`, and two market-regime pin files, §4.3; mail 014) | R5, S31, S34 |
| image | `python:3.12-slim` pinned by tag and digest (read at chunk 1's build; renewal line in the runbook), `USER 10001`, `pip install --require-hashes -r requirements.lock`; a `dev` stage adds pytest | S34 |
| memory | chunk 1 starts at `mem_limit: 256m`; chunk 2 measures the peak (S31: `docker stats --no-stream` every 2 s while ten readers pull the largest recorded day and the poller replays it) and sets about 2× that, never below it; `/health` degraded above 80 % | S31 |

**One-machine assumptions** (VPS-ready, said so a move keeps them): one process holds the limits, the token set, the
feed cache and the poller; a second replica would need them moved to the database first — a VPS runs one replica, as
the Mac does. The roles live on a Postgres cluster shared with the other schemas (§9.4).

**Settings** (env; `pydantic-settings`; every one a compose line on both blocks, S24 test): `POCKET_PUBLIC_URL`
(e.g. `https://pocket.example.org`; no default — empty → degraded, links cannot be made), `POCKET_DATABASE_URL`
(the `pocket_app` / `pocket_dev` role), `POCKET_VAPID_PRIVATE_KEY`, `POCKET_VAPID_PUBLIC_KEY`, `POCKET_VAPID_SUBJECT`
(`mailto:` or `https:`), `SCANNER_URL`, `SCORER_URL`, `REGIME_URL`, `POCKET_EVENTS_ENABLED` (prod `true` after its
go, twin `false`), `POCKET_PUBLIC_PORT`, `POCKET_INTERNAL_PORT`. **Never**: `REDIS_URL`, `X-TF-Token` or any
`*_TOKEN`, a vendor key, a model key, the main role's `DB_PASSWORD`. `test_settings_hold_no_redis_token_or_vendor_key`
walks the `Settings` class and both compose blocks. No `ts.net` name, Mac path or `localhost` in code
(`test_no_host_or_mac_path_in_code`, R14).

**Twin locks** (`pocket-dev`, each asserted by `test_twin_locks`): `POCKET_EVENTS_ENABLED=false`,
`SCANNER_URL=http://scanner-dev:8005`, `SCORER_URL=http://scorer-dev:8007`, `REGIME_URL=http://market-regime-dev:8006`,
its own VAPID keys, its own role `pocket_dev` on `tradingfirm_dev`. The replay container (§15.1) is reached only by a
`docker compose run` override in a hand test, never by the twin's own env.

## 3. The field map and the feed's allowlist (R2)

### 3.1 Corrections to mail 005 (reviewer round 1)
- Cited: `day_route.py` `note_view` and `notes`; `fd1_steps.py` `readAt`; the midday `why` line in `notes.py`.
- M13 / M23 / D3 / D7: winners include asks of kind `reentry` (§4.3); `scanAt` comes from the chain's `asks` step (§4.3).
- M7 / M8 (brief): R11b — the narrative read's stored answer through N2 (§4.3); macro's notes are not read, and
  mail 005 §3's notes, Q2 and Q3 are history.
- E3–E8 (results): the full mapping is §4.3 "Results"; the card-vs-graded-plan question is Q4.
- §2's scorer read: by ticker, not by row key (§4.1).

### 3.2 The allowlist
Every page element comes from one feed field below; **the feed is built, never filtered** (mail 003 point 6):
`feed.py` constructs each object field by field from typed reads; no route answer, `dict` copy or `**spread` of an
upstream object reaches it.

**`pocket/feed_schema.py` `FEED_FIELDS`, the one list** (`test_feed_carries_only_allowlisted_fields` walks every
built feed against it and fails on any other key at any level; the test feeds recorded twin answers with an unknown
key added at every level and finds none of them in the feed):
```
v (1), day (YYYY-MM-DD), label ("today" | "yesterday" | "last_trading_day" | "ago" | "last_session"), agoSessions,
prevDay | null, nextDay | null, open (instant), close (instant), builtAt (instant), inPollWindow (bool),
brief:   status ("ok" | "not_running" | "not_ready" | "unreadable"), lastGoodAt, at, line,
         direction ("Likely to fall more" | "No clear direction" | "Recovering, but bumpy" | "Healthy") | null,
         directionAt | null, directionWhy | null, text | null, textKind ("night" | "day") | null, note | null
market:  status ("ok" | "not_running" | "unreadable"), lastGoodAt, newestAt, now {state, since} | null,
         alerts, changes[ {at, state, night (bool)} ]
winners: status ("ok" | "no_run" | "no_go" | "waiting" | "skipped" | "missed" | "asks_off" | "none_asked" |
         "unreadable"), lastGoodAt, scanAt | null, scanStopped (bool), endWords | null, endAt | null,
         items[ {ticker, company, holdDays, entry, stop, stopPct, t1, t1Pct, t2 | null, t2Pct | null,
                 earningsInDays | null, tag ("rerun" | "asked" | "again" | null), tagAt | null, readable (bool),
                 result {kind ("target" | "stop" | "time" | "open" | "not_entered" | "words" | "later"),
                         at | null, pct | null, days | null, words | null, graded | null, asOf | null} } ]
fall:    status ("ok" | "none_today" | "waiting" | "not_run" | "missed" | "failed" | "unreadable"), lastGoodAt,
         ranAt, closeAt, words | null,
         items[ {ticker, buy, target, stop, result {kind ("target" | "stop" | "close" | "open" | "words"),
                 at | null, pct | null, words | null} } ]
```
Prices and percents leave as **strings** made in the service with `Decimal` (R8: `"48.20"`, `"−4.8%"`), so the page
never rounds. `graded` (Q4 rec) is `{entry, t1, stop}` strings, set only when the scorer's levels differ from the card's.
**Free text** (`result.words`, `fall.words`) passes `scrub()` — cut at 300 characters at a word end, and every URL,
`host:port`, IPv4 address and UUID replaced by "…"; the narrative's stored words (`line`, `directionWhy`, `text`) are
shown as stored (R11b) but pass the same URL / host / id replacement only (never cut beyond the stored caps) —
`test_scrub_removes_hosts_urls_and_ids` (fixture words "http://scanner:8005", "10.0.0.4:5432", a UUID).
**Never on the list** (and grep-tested in the served page, feed, manifest and service worker,
`test_served_bytes_hold_no_size_host_port_or_id`): any size, share count, `riskPerShare`, cost, prompt, reasoning,
thesis, model, confidence, R, ATR, preset code, option set or hash, run / ask / verdict / row id, host, port, a
service's URL, the words "regime", "FD1", "R" as a unit, "ATR".

## 4. Reading the services (R2, R3)

### 4.1 One adapter, one budget
`pocket/sources.py` is the only module that opens an HTTP connection to another service
(`test_only_sources_opens_a_client` walks the imports). It sends **GET only** (`test_sources_sends_only_get`), from
one `httpx.AsyncClient` with `timeout=httpx.Timeout(5.0, connect=2.0)`, `follow_redirects=False`, a response cap of
2 MB read in chunks (a bigger answer is "unreadable: answer over 2 MB", S1), to these routes only (`SOURCE_ROUTES`,
the one list; each request's path and query asserted, S14):

| source | route (reads stored rows only) | today | an earlier day |
|---|---|---|---|
| R | `GET /regime/day?session=D[&since=T]` (`market-regime/main.py`) | once a minute, **around the clock and on weekends** (mail 008 note 2) — for today's session, and from today's close also for the next session (its span holds tonight's rows, §4.3 "owner"); `since` = the newest `slotAt` seen − 2 min, rows deduped by `id` | once, kept |
| R | `GET /regime/day?session=<D's previous session>` | once a day (the first state's comparison, §4.3) | once, kept |
| R | **N2, proposed, not served yet:** `GET /narrative/reads?session=D` (§4.3) | every 10 minutes, for D and D's previous session; a FastAPI `{"detail": "Not Found"}` 404 = "not served yet" | once, kept |
| R | `GET /regime/days?from=&to=` (`main.py`) | once a day (the oldest served day, §4.2) | — |
| S | `GET /runs?date=D` (`scanner/main.py`) | once a minute | once, kept |
| S | `GET /asks?runId=X` (`main.py`) | per run of D, once a minute while a chain `asks` / `reentry_asks_<n>` step of D is not final, then once more | once per run, kept |
| S | `GET /chain?date=D` (`main.py`) | once a minute | once, kept |
| S | `GET /fd1/day?date=D` (`main.py`) | once a minute | once after its exit step is final, kept |
| C | `GET /scorer/nights?limit=1` (`scorer/routes.py`) | every 10 minutes | — |
| C | `GET /scorer/rows?from=D&to=D&ticker=T&limit=50` (`routes.py`) | — (today has no scorer row before its night) | once per winner ticker per finished night; past 50 rows it follows `next` up to 3 pages (150 rows); still more → the card's result says "result not read: too many rows" (grey) and `/health` names it |

**The budget** (R3, S7 "the live service first"; `sources.Budget`, every request above goes through it,
`test_budget_is_one_gate`): at most **30 GETs a minute** to the three services together, in **two lanes**:
- **the live lane — 10 a minute, reserved for the poller** (today's feed and the events). It uses about 5–7, up to
  about 9 on a day with several runs whose asks run at once (`/asks` once a minute per such run): 4 fixed
  (`/regime/day`, `/runs`, `/chain`, `/fd1/day`), `/asks` while asks run, the next session's `/regime/day` after the
  close, and the 10-minute reads (`/scorer/nights`, N2's two) ÷ 10. Outside the poll window only the one or two
  `/regime/day` reads a minute.
- **the earlier-day lane — 20 a minute**, for builds that a phone starts. **One earlier-day build at a time** (a FIFO of
  at most 5 waiting days; a sixth request answers that day's feed `waiting` — the page shows "Loading…" and tries again
  in 20 s). A build is about 7 fixed GETs + 1 a run + 1 a winner ticker — an estimate, not a cap (15 winners → 23); the
  lane bounds it, so a big day simply takes two minutes. A request past its lane waits up to 20 s for a token, else
  the day stays `waiting`. The earlier-day lane never takes the live lane's tokens.
Ten phones on today make **zero** extra calls (`test_ten_readers_one_build`); ten phones walking 30 days make at most
20 GETs a minute and **never delay today's poll** (`test_thirty_days_walked_stay_in_budget`,
`test_walk_never_delays_the_live_lane`).

Errors (S2): a 5xx, a timeout or a refused connection is *Wait* — the section keeps its last good read and says "not
readable since HH:MM" after 2 failed minutes; a 4xx is *Stop* for that read (one log line an hour, a `/health` line);
one malformed item (a winner whose plan lacks a field) is *Item* — that card has `readable: false` ("plan not
readable", grey), the others are drawn. A 404 "not an XNYS session" from R is the calendar's answer, never an error.

### 4.2 One feed per day (R3, R13)
- **Today** is rebuilt at most once a minute by the poller (§8), whether or not a phone is open; every phone is served
  the same built object with `builtAt`.
- **An earlier day** is built on its first view (behind the one-build-at-a-time queue) and kept; its result blocks are
  marked stale when `/scorer/nights` shows a newer finished night; the next view of that day re-reads only the
  scorer (one GET a winner ticker).
- **The oldest day** (R13): the earliest session that any source serves — the minimum of the oldest scanner run's
  `sessionDate` (`/runs` without a date), the oldest `/regime/days` session with `marketRows > 0`, read once a day.
  On it `prevDay` is null and ‹ is off; a `?day=` before it answers the sections' "none" words with `nextDay` set,
  and makes no upstream call (`test_days_before_the_oldest_make_no_call`).
- **While the scorer's night runs** (its newest night `state == "running"`), no `/scorer/rows` read; results are served
  from the last build with `asOf` — "Results as of 02:15".
- **The cache**: at most 30 days (LRU); a day whose JSON passes 256 KB is served but not kept, said on `/health`
  ("day 2026-11-05 not kept: 300 KB over 256 KB") (`test_day_cache_is_bounded`, `test_oversize_day_is_said`).
- Sections fail alone (§2.4).

### 4.3 The rules each section follows
- **Brief (R11b, N2).** The narrative read's stored answers, shown as stored; macro's notes are not read.
  - **What exists today** (read from the code): `regime.narrative_reads` (`036_narrative_reads.sql`), one row
    per `(session, kind, attempt)`, `kind` night | day, `state` asking | answered | rejected | failed | skipped,
    `answer` jsonb. A **night** read is stored under the session whose close it follows (it needs that session's own
    last close, `narrative/loop.py`); its answer holds `direction` (one of `falling_more`, `neutral`,
    `recovering_rough`, `healthy`, `narrative/rules.py`), `directionWhy`, `story` (300–500 words), `plainLine`
    (`ai-agent/narrative_ask.py`). A **day** read (08:00 New York of its session) holds `day`
    (calm | rough), `dayWhy`, `today` (80–150 words), `plainLine` (`narrative_ask.py`). `plainLine`
    is one sentence of at most 25 words, capped at 240 characters (`narrative_ask.py`). **No row exists on prod
    or the twin** (prod's 036 waits for its own go; the twin has no table), and **no route serves them** (only
    `/health.narrative`, in memory).
  - **N2 — the proposal, marked as such** (one read-only GET in market-regime's narrative part; not built in this part;
    when is the owner's word): `GET /narrative/reads?session=D` → `{"session": "D", "reads": [{"kind": "night" | "day",
    "attempt": 1 | 2, "state": "...", "calledAt": instant, "answer": {"plainLine", "direction", "directionWhy",
    "story"} | {"plainLine", "day", "dayWhy", "today"} | null}]}` — `calledAt` is the stored column `called_at`
    (`036_narrative_reads.sql`, "set just before the paid call"; the table has no finish time, so the read's time is when it was asked); answered
    rows carry `answer`; any other state carries `answer: null`; never `inputs`, `raw_text`, `model`, `cost_usd`,
    `prompt_sha` or `reason`. pocket reads exactly this; when N2 is built with it, the box fills by itself (§2.8). A
    different shape is a mail first (S8).
    **As served (29.11, narrative chunk N2, mails 082 and 083):** an `answered` read's `calledAt` is its `called_at`; a read that never
    called (`asking` before its call, `skipped`, `failed` before its call) has none, so its `calledAt` is the minute its slot was
    claimed (`asked_at`). A day that is no known session is 422, never 404. Served kinds: `night`, `day` (FS-3 adds `sunday`).
  - **The reads a day's box takes** (reviewer M6): for any day D, **the night read of D's previous session** (the
    outlook going into D) **and D's day read**; for **today** also, once answered, today's own night read (written
    after today's close, the outlook into tomorrow — the freshest brief, the same way D13 shows tonight's market
    changes on today's page). An earlier day D never shows D's own night read: it belongs to the next day's page.
    The newest `answered` one among them by `calledAt` (ties: night before day, then attempt) gives `line` (its
    `plainLine`) and `at`; `direction` / `directionWhy` / `directionAt` come from the newest answered **night** read
    among them, `text` from the newest answered read (`story` for night, `today` for day; `textKind`). Example: on Tue
    1.12 at 15:00 Berlin, Mon 30.11's night read and Tue's 08:00 New York day read are answered → the line is the day
    read's `plainLine`, the tap shows Monday night's direction and why, then the day read's `today`; Wed 2.12's page,
    a day later, shows Tue 1.12's night read and Wed's day read.
  - **Mail 031 (29.11, chunk mail-031): a third kind, `sunday`** (narrative FS-3, asked about 18:30 New York the evening
    before the first session after a weekend or a holiday, stored under that session), read like a night read; day D's
    box also takes D's own Sunday read, never the previous session's; `direction` comes from the newest answered night
    or Sunday read; ties at one `calledAt`: Sunday, night, day, then the later attempt. A kind pocket does not know is
    skipped, not shown, and named on `/health` (`unknownReadKinds`, at most 20). Example: Mon 30.11 at 09:00 Berlin the
    line is the Sunday read's (asked Mon 00:30 Berlin), not Friday's 19:20 night read's.
  - **The four direction words** (decided, mail 011): `falling_more` → "Likely to fall more"; `neutral` → "No clear
    direction"; `recovering_rough` → "Recovering, but bumpy"; `healthy` → "Healthy". One map,
    `brief.DIRECTION_WORDS`, pinned to `rules.py`'s four codes by a test that reads that file; an unknown code → no
    direction line and a `/health` line.
  - **The line is never cut** (mail 011 item 2; R11b "show as it is"): a `plainLine` is one sentence of at most 25
    words, capped at 240 characters by the narrative itself; R11's 90-character cut was written for macro's notes. The
    line shows whole and wraps — the box grows to two or three lines (a W4 difference named in chunk 3). Example: the
    night read of 20.11, 127 characters, shows whole on two lines (`test_full_plain_line_is_shown_whole` with a
    240-character line).
  - **When no answer can be shown:** N2 not served, or no read of D or D's previous session → `not_running` "Brief not
    running yet" (grey, §2.8); reads exist but none `answered` (all rejected / failed / skipped / asking) → `not_ready`
    "No brief today: the read did not finish" (grey) — a rejected or failed answer is never shown; if an older answered
    read is the newest one shown while a newer read of D failed, `note` = "Today's read did not finish" (grey) under
    the line. Tests: `test_brief_not_served_is_grey`, `test_rejected_read_is_never_shown`,
    `test_brief_takes_the_newest_answered_read`, `test_direction_words_pinned_to_rules`,
    `test_full_plain_line_is_shown_whole`.
- **Market state:**
  - **One owner for every night row** (reviewer NB1). `/regime/day`'s span (the previous session's close → D's 20:00
    New York, `day_view.py`) makes rows from a close to 20:00 New York appear in **two** sessions' answers. pocket
    gives each night row exactly one owner: **the first session whose open comes after the row's slot** (the session
    the night leads into). Example: a row at Tue 18:15 New York appears in Tue's and Wed's answers; its owner is Wed.
    The one function `market.owner(slot_at)` decides it for the page, the events and "only today"
    (`test_overlap_night_row_has_one_owner`).
  - `changes` = D's stated rows of kinds premarket, market, settle, manual **and the night rows D owns** (mail 006
    note 2, mail 008 note 2), in slot order; null-state rows skipped; one entry each time a stated row's `state`
    differs from the stated row before it; a night row's entry carries `night: true`. Today the night rung (the regime's 5a2) is not
    built: every night row is a `no_reading` row — `state` null, the gate block carried as it was
    (`market-regime/check.py`, `night_futures.py`; prod 16.–27.11: 598 night rows, all null) —
    so it makes no change. The poller still reads them, so a night change counts once the regime writes one, with no
    redeploy (`test_fed_night_change_counts`).
  - **The first stated row of D** is compared with the last stated row before it: the night rows D owns, else the
    previous session's last stated row (mail 006 note 1). Example: Fri 20.11 settles "Falling now", Mon 23.11's first
    premarket row says "Choppy" → a change into Choppy (sent, §8); had Friday settled "Choppy", Monday's first row is
    no change. No stated row before it at all → the first row is the day's opening state, not a change.
  - `now` = the newest stated row's state, `since` = the first row of its run; `alerts` = the changes into Crash,
    Falling now, Recovering or Choppy (D2).
  - **Its age (W1, mail 007-review §2; reviewer M5):** `newestAt` = the newest check row of any kind, stated or not.
    The box shows "as of 16:42" and turns amber when the row is **late**: inside the regular session, `newestAt`
    older than **3 minutes** (a market row every minute); outside it, around the clock, older than **40 minutes**
    (night rows every quarter hour, premarket rows 08:00 / 08:30 / 08:47 / 09:15 New York) — **counted from the end
    of the regime's planned gaps**, named in one list `market.PLANNED_GAPS`, copied from the regime's night slot table
    (`market-regime/scheduler.py`, `_night_slots`; said so on its line): the daily futures halt 17:00–18:00
    New York (no slot from 16:45 to 18:00, so at 18:01 the age is 1 minute, not 76); Friday 17:00 → Sunday 18:00 New
    York (futures closed: never amber); an XNYS holiday's whole day (never amber); **an XNYS early-close day from its
    close** to the next 18:00 New York — on a Friday to Sunday 18:00 (reviewer M8: Fri 27.11 closes 13:00 New York and
    futures stop early too, so without it about 3 hours would read amber). Example: Tue 18:30 New York with the newest
    row 16:45 → age counted from 18:00 = 30 min → not amber; at 18:41 → amber. Edges (S3): 2:59 / 3:00 → not amber,
    3:01 → amber; 39:59 / 40:00 → not amber, 40:01 → amber; 18:00 and Sunday 18:00 the gap ends
    (`test_market_age_turns_amber_at_its_limits`, `test_planned_gaps_never_amber`). **Pinned (S6, reviewer M8):**
    `pocket-dev` and CI's `pocket` job mount `services/market-regime/scheduler.py` and
    `services/market-regime/narrative/rules.py` read-only at `/pins/market-regime/` (the dev block and the CI job only,
    never prod); `test_planned_gaps_pinned_to_the_regime` pins the md5 of `_night_slots`' source (read with `ast`) and
    fails on any change there, so the gap list is re-checked by hand before it passes again — the pattern of the
    sec gate's md5 pin of `limits.py`; `test_direction_words_pinned_to_rules` reads `DIRECTIONS` from `rules.py` the
    same way. No special words for a row without a reading: "cannot judge" is not on the app.
  - `status`: no row at all for D → `not_running` "Market state not running yet".
  - An unknown state name is carried as it is and drawn "Market state: <name>" (R6).
- **Winners (R9):** every ask of every run of D with `verdict == "go"` and `answer.planRejection == null`, any kind
  (`morning`, `manual`, `reentry`), in `startedAt` order.
  - Levels (**Q4 decided, option 1**, mail 011): the AI's go plan, `answer.verdict.plan` (`entry`, `stop`,
    `targets[0..1].price`); `holdDays` =
    `answer.verdict.plan.horizonDays`; `company` = `name` (D4: cut at " - "; else a trailing security phrase from one
    list — "Common Stock", "Ordinary Shares", "American Depositary Shares" … — is dropped, the list run once over at
    least 100 real names from the twin's symbol table, S15).
  - `scanAt` (D3, corrected) = the chain's `asks` step's `finished_at` (`/chain` serves it, `scanner/db.py`;
    set when the step ends `done`, `chain.py`) — never `updated_at` while the step is `done`, because a later
    write to the step row moves it. A `skipped` or `missed` step stores **no** `finished_at` (`chain.py` writes `{state, reason, next_at}` only, reviewer M7): then `endAt` = the step's `updated_at` as served at
    its final write (`read_chain_steps` selects it, `scanner/db.py`), `scanStopped: true`, and `scanAt` =
    that same time; the header reads "Scan stopped 16:05 · 35 min after open". `test_skipped_step_takes_its_final_write_time`.
  - **Every state of the asks step** (reviewer NB2; the step ends `done`, `skipped`, `missed` or `failed`,
    `chain.py`); `endWords` carries the line below the cards:
    | `/chain` step `asks` | winners `status` | words (go asks made before the end are always drawn) |
    |---|---|---|
    | no row yet while the chain is on (`/chain` `enabled: true`), or running, or `failed` with a `next_at` (it will try again) | `waiting` | "Winners come after the scan" (today only) |
    | `done` | `ok` / `no_go` | the cards / "No winners today" |
    | `skipped` | `ok` or `skipped` | the cards made before it, then `endWords` "The scanner stopped asking at 16:05: the market did not recover in time" (grey); none → "No winners today — the scanner skipped its asks: the market did not recover in time". These words fit the one skip path the scanner has today (`chain.py`, the regime never recovered); a new skip reason would need new words — said here, and `/health` shows the stored reason |
    | `missed`, or `failed` with no `next_at` | `ok` or `missed` | the cards made before it, then `endWords` "The scanner's asks did not finish today" (amber); none → "No winners today — the scanner's asks did not finish" (amber) |
    | no `asks` row and the chain off (`enabled: false`; a manual run only, reviewer M9) | `ok` or `asks_off` | the manual asks' go cards; none → "No winners today — the scanner's automatic asks were off" (grey) |
    | no `asks` row on an **earlier day**, runs but no ask at all | `none_asked` | "No winners that day — no stock was asked" (grey) |
    On an **earlier day** a step that started and never ended reads as `missed` ("did not finish that day"), never
    `waiting` (`test_every_asks_step_state_has_its_words`, `test_earlier_day_never_waits`,
    `test_manual_only_day_has_its_words`). The step's stored reason (it names the regime) is not on the page;
    `/health` keeps it.
  - **"New"** (B1): the first winners are the go asks of the morning asks step. A go that comes later is **new** and
    tagged: a `reentry` ask → `rerun` "New · scan rerun HH:MM" (its `reentry_asks_<n>` step's done time); a later run's
    ask → `rerun` with that run's asks' newest `finishedAt`; a `manual` ask → `asked` "New · asked HH:MM" (D7). A go
    for a ticker that was already a winner that day is its own card tagged `again` "Again · HH:MM" and is never
    notified again (§8.1).
  - `earningsInDays` (R16, D6, corrected boundary): E = XNYS sessions after the ask's session up to and including
    `aiEarnings` (ai-agent's own count, `analyze.py`); day 1 is the ask's session, so earnings fall on hold day
    E + 1; shown when **E ≤ holdDays − 1**. Edges (S3): hold 5, E 4 → shown (day 5); E 5 → not shown (day 6); E 0 →
    "Earnings today".
  - `status`: no run of D → `no_run` "No winners today — the scanner has not run"; runs but no go → `no_go`
    "No winners today"; failed runs only → `no_run` (a failed run is never "the first run").
- **Results (§2.3, R10):** per winner, the scorer rows of D for its ticker whose `verdict_id` is the ask's
  `verdictId`; one ask may have one row per preset — the lowest `id` is read (prod: 80 asks with several rows, 0
  whose rows disagree; a disagreement is said on `/health`, `test_rows_of_one_ask_disagree_is_said`).
  | stored | `result.kind` | line on the page |
  |---|---|---|
  | `main.end == "target"` | `target` | "Target 1 hit · Thu 3 Dec, 16:40 · 1 h 10 min after open · +5.2%" |
  | `main.end == "stop"` | `stop` | "Stopped · Wed 2 Dec, 19:15 · 3 h 45 min after open · −3.5%" |
  | `main.end == "time"` | `time` | "Closed after 8 days · +1.4%" (`days` = `main.endDay`) |
  | `main.end == "not entered"` | `not_entered` | "Not entered" (grey; the scorer stores no cause, `results.py`) |
  | `state == "open"` (`main.end == "open"`) | `open` | "Result so far: open · day 2" (N = XNYS sessions from the ask's session to today, inclusive) |
  | `status_line` "not graded: …" / "ended: …", `left_out`, `main == null` with `mainUnread` | `words` | the grader's own words, scrubbed, grey |
  | no row yet, or `pending` | `later` | "Result comes after tonight's scoring" (grey) |
  `pct` = (paid − entry) ÷ entry with paid = `main.entry + main.r × (main.entry − main.stop)` — the scorer's own
  numbers (twin TSTI: 70.59 + 1.8718 × 1.56 = 73.51; (73.51 − 70.59) ÷ 70.59 = +4.14 % → "+4.1%"); `r` null → no
  percent, the line ends "· percent not stored yet". `main.planMissed == true` (a ruler trade) → the line adds
  "graded on the scan's ruler" (grey). Never an end worked out by pocket.
  - **The graded levels (Q4, mail 011 item 4):** the scorer grades the scanner's own price-pass plan, not the card's
    (prod 27.11: the entry differs on 289 of 289 rows). When any of the scorer's `main.entry` / `main.stop` /
    `main.t1`, rounded to the cent half-up, differs from the card's level, `result.graded` carries the three and the
    page adds one grey line under the result, in the card's order: "graded on entry 85.43 · stop 81.46 · target 1
    93.22" (TSTG 25.11). Equal to the cent → no line (`test_graded_line_only_when_levels_differ`, with a case equal to
    the cent and one a cent apart).
  - **N3 (to the scorer; when it is built is the owner's word):** grade an ask's own plan for asked rows; once it does, the
    levels agree and the grey line goes by itself. `/health` keeps no line for N3 — the grey graded line already says
    it on each card.
- **Fall-day list** (B4; every `fd1_days.state` of `013_scanner.sql` and none):
  | `/fd1/day` | `fall.status` | words |
  |---|---|---|
  | `day == null`, before 09:25 New York of D | `waiting` | "Fall-day list is checked at 15:25" (the phone's time) |
  | `day == null` after it, or `no_list`, `no_trigger`, `skipped` | `not_run` | "Fall-day list did not run today" |
  | `list_ready` | `waiting` | "Fall-day list is being checked" |
  | `read`, 0 trades | `none_today` | "Fall-day list ran at 15:45: no stock today" |
  | `read`, ≥ 1 trade | `ok` | the rows; "Ran 15:45 · 15 min after open" |
  | `missed` | `missed` | "Fall-day list was missed today" (amber) + its stored reason, scrubbed |
  | `failed` (the day or its read step) | `failed` | "Fall-day list failed today" (amber) + its reason, scrubbed |
  Levels to the cent half-up (D8: R8's "never rounds" means never a level of its own; showing a stored unrounded
  level to the cent is the one rounding); result per D9 from `exitState` / `exitKind` / `exitAt` / `exitPrice`;
  `closeAt` = the session's close (a half day 19:00 Berlin).

### 4.4 Times and percent (R7, R8)
Every time leaves as an ISO instant with its offset; the page and the service worker format it with
`Intl.DateTimeFormat(undefined, {hour, minute})` in the phone's zone and write the distance to the open from the
day's `open` instant: "40 min after open", "2 h 05 min after open", "28 min before open", "at the open". **The
format** (mail 011 item 3): under 60 minutes "N min", from 60 "H h MM min" (minutes two digits) — 16:40 Berlin on a
15:30 open reads "1 h 10 min after open". Edges (S3): 59 → "59 min", 60 → "1 h 00 min", 61 → "1 h 01 min"
(`test_distance_format_edges`); a time within the open's minute → "at the open". The distance is on every market time
of the day (D12), never on "Updated". Tested in a week where only one of Berlin and New York
is on summer time (26.10–30.10.2026: the open is 14:30 Berlin, not 15:30) and on a half day.
Percent: `(level − entry) ÷ entry × 100`, `Decimal`, `ROUND_HALF_UP` to one decimal; the sign follows the **rounded**
value ("+" above zero, "−" U+2212 below, the board's; none on 0.0): entry 48.20, stop 45.90 → −2.30 ÷ 48.20 =
−4.7718 % → "−4.8%"; target 1 51.65 → 3.45 ÷ 48.20 = +7.1577 % → "+7.2%"; a level equal to the entry → "0.0%".
Edges (S3): +0.05 % → "+0.1%", +0.0499 % → "0.0%", −0.05 % → "−0.1%", −0.0499 % → "0.0%".

## 5. The links (R4)
- **Token:** `secrets.token_bytes(32)` → base64url without padding (43 characters). Only `sha256(token)` is stored
  (`links.token_sha256`, unique).
- **The check never touches the database per request** (mail 006 note 4): the hashes of the links that are on are
  held in memory; the set is reloaded when `pocket.links_version` (one row the script bumps in the same transaction
  as every make / on / off) changes — read every 5 s, one indexed row — and a request's token hash is compared with
  `hmac.compare_digest` against **every** hash in the set (≤ 50), so the time does not depend on which one matched.
  `test_thousand_refusals_make_no_database_read` counts the pool's queries.
- **A link:** `<POCKET_PUBLIC_URL>/k/<token>/`. The manifest is served per link: `id`, `start_url` and `scope` all
  `/k/<token>/`, `display: "standalone"`, colours `#0F1216`, name "PocketTrading", the R17 icon. The installed app
  opens with its key; no cookie (R4; proven in chunk 1).
- **Made, listed, switched off on the Mac only**, never through a route: `python -m links make "Alpha"` / `list`
  / `off "Alpha"` / `on "Alpha"`, run with `docker exec -it` **by the owner in their own Terminal** — never through this chat,
  where the token would enter the transcript (prod after the deploy; the twin's test link in chunk 1 too). `make`
  prints the link once, to that terminal only; `list` prints name, made-at, last-seen, on / off, never a token or hash.
  `off` sets the link off **and deletes its subscriptions in the same transaction**; the sender reads subscriptions
  joined to `links.state = 'on'` at send time, so the next event sends nothing to it, and its page answers the
  refusal within 5 s (`test_off_stops_page_and_sends`). The chunk-1 twin link is switched off after the test.
- **Last seen:** written at most once per 10 minutes per link.
- **The refusal** (R4, mail 003 point 7, reviewer M1): the token is looked up **first**, before any parsing, body read
  or limit. An unknown path, an unknown token, a switched-off token, a bad method, an oversize or malformed body and
  a bad `day` on an unknown token all get the one answer `refusal()` writes — `404`, `text/plain; charset=utf-8`,
  `Not found`, §6's headers. `test_every_refusal_is_the_same_bytes` compares status, headers (minus `date`) and body
  of all eight.
- **Each link its own app** (mail 003 point 9): the service worker is `/k/<token>/sw.js` with scope `/k/<token>/`;
  its cache is named `pt-<first 8 hex of sha256(token)>`; the notification tap opens `/k/<token>/`; the service worker
  never fetches outside its scope.

## 6. Limits and headers (R5) — every number here is the spec's
- **Every request reads as one address** (mail 005 §5.1: Docker bridge + Funnel), so a per-address limit would be one
  global limit. Hence, after the token check:
  - **per link**: 120 requests a minute, burst 40 (a page open is about 8); over it → `429`, `Retry-After`,
    "Too many requests — try again in a minute";
  - **feeds of uncached earlier days per link**: 10 a minute (the budget of §4.1 is the global one);
  - **writes per link**: 20 subscription writes an hour;
  - **refused requests, all strangers together**: 300 a minute; past it the same refusal bytes are still sent but
    not logged one by one (one count line a minute). A valid link's requests are never counted in this bucket
    (`test_link_requests_never_count_in_the_strangers_bucket`) — the bucket itself refuses nobody;
  - concurrency: uvicorn `--limit-concurrency 64`, `--timeout-keep-alive 5`. **A big flood slows or stops every link**
    (§13 item 6): once 64 connections are open uvicorn answers `503` to every caller; the limit is there so the process
    survives, and `tailscale funnel reset` on the Mac ends the flood's reach.
- **Body caps:** `POST` / `DELETE /k/<t>/subscription` read at most 4,096 bytes → else `413`; JSON only → else `415`;
  a bad shape → `422` with words (S21) — each only after a valid token.
- **Push hosts** (`pocket/push_hosts.py` `PUSH_HOSTS`, the one list): `https` only, port 443 or none, no userinfo,
  host exactly `web.push.apple.com` or ending in `.push.apple.com`, exactly `fcm.googleapis.com`, exactly
  `updates.push.services.mozilla.com` or ending in `.push.services.mozilla.com`; endpoint ≤ 1,024 characters;
  `p256dh` base64url decoding to 65 bytes starting `0x04` **and a point on the P-256 curve** (fix-list P16: loaded with
  `cryptography`, else `422` and nothing stored; the sender asks again, and a bad stored key is that row's `failed` with
  words), `auth` to 16 bytes. Tested with
  `push.apple.com.evil.example`, `evilpush.apple.com`, `user@web.push.apple.com`, `http://web.push.apple.com`,
  `web.push.apple.com:8443` → each `422` (`test_push_host_list`). The sender checks the host again before every send
  (one guard, two doors, S6).
- **At most 5 subscriptions a link**; a 6th replaces the link's oldest (a new phone).
- **Headers on every public answer** (`test_every_public_answer_carries_the_headers`):
  `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self';
  connect-src 'self'; manifest-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none';
  frame-ancestors 'none'`, `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex, nofollow`,
  `X-Content-Type-Options: nosniff`, `Cross-Origin-Opener-Policy: same-origin`,
  `Cross-Origin-Resource-Policy: same-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`,
  `Cache-Control: no-store` (the service worker keeps its own copy), `Strict-Transport-Security: max-age=31536000`.
  **No inline style or script** (the board's inline styles become classes in `app.css`); **no third-party request**
  — the system font (`-apple-system, system-ui, sans-serif`) instead of the board's Google Fonts link (a W4
  difference named in chunk 3).
- **No `/docs`, `/redoc`, `/openapi.json`** on either app (`test_no_docs_routes`).

## 7. The page (§2.1, §2.4, §2.8; W1–W4)
- One HTML page per link; `app.js` fetches `/k/<t>/feed?day=YYYY-MM-DD` (today without a day) and draws the sections:
  today Brief, Market state, Winners, Fall-day list, notice; an earlier day Winners, Market state, Fall-day list,
  Brief, notice (D11). Dark only, 390 px first, the boards' colours, sizes and spacing as classes. No graph, no size,
  no buy / sell button.
- **Every section's four views** (W2, four tests per section): *loading* ("Loading…" under the section's title),
  *empty* (§4.3's words), *error* ("<Section> not readable since 14:10", the last good copy below it if there is one),
  *stale* — today's feed older than 3 minutes **while `inPollWindow`**: "Updated 17:52" turns amber with "· 6 min ago"
  (W1); outside the poll window the feed's age is shown, never amber.
- **Offline** (§2.4): the service worker keeps the last feed of each day it showed; with no answer the page draws the
  saved copy under an amber banner "Offline — last update 14:10", never as fresh. **It also keeps the page shell**
  (`index.html`, `app.css`, `app.js`, the icons; the owner 29.11.2026, after C6's blank white screen): a cold start with no
  connection shows the last saved day under that banner, never a blank screen.
- **The bell** (M3): on / off / "Blocked in Settings" (grey, not a button) / "Add to Home Screen for notifications"
  (opened in Safari, not standalone; grey) / "Starting notifications…" (the worker is installing) / "Notifications
  cannot start: the app's worker did not install — reopen the app" (fix-list P17: past 10 s, or at once when the install
  fails; grey) / "Notifications cannot start: the phone did not answer — reopen the app" (the worker is there, the
  phone's push manager fails or stays silent; grey). Both come alive by themselves if the answer comes late. Every grey
  view has its words (W3); a tap on on / off is the only write a phone makes. Its behaviour is run for real by
  `tests/js/bell.test.mjs`, its breakage set is `tests/js/reds.mjs`.
- **The day bar:** ‹ the previous session (off on the oldest day), › the next (off on today); the label (D1, mail 006
  note 3): "Today"; "Yesterday" when the shown session is the calendar day before; "Last trading day" when it is the
  session before today but not the calendar day before (Monday → Friday); else "<n> trading days ago"; on a weekend
  or holiday the app opens on the last session, "Last session".
- **Click only** (P5); **plain words** (P6): no "R", "ATR", preset code, "FD1", "regime" in the app's own words; the
  narrative's words are shown as stored (R11b); macro's notes are never read.
- **A night change on today's page** (D13, proposed): a night row is owned by the session it leads into (§4.3), so a
  change after today's close belongs to the next session, whose page › cannot reach yet. Today's Market state box
  therefore shows the newest stated reading, whichever session owns it, as `now`, and lists the next session's night
  changes at the top with their date ("Tue 1 Dec, 02:15 · Falling now"); the next session's page lists them under its
  own day when it becomes today. The notification's tap (today) always lands where the change is shown
  (`test_night_change_shows_on_today_and_its_owner`).
- **W4 differences named in advance** (each in chunk 3's / 4's evidence): the system font for Inter; today's winners
  read "Result comes after tonight's scoring" where the Main board shows "Result so far: open · day 1" (a row exists
  only after the scorer's night); the fall-day result line (D9) where the board has none; the brief box grey until N2.

## 8. Notifications (§2.5, R6, R6a)

### 8.1 Events and their texts
| event | key (one function, `events.key`) | text (built on the phone from the payload's instant, R7) |
|---|---|---|
| a change **into** Crash / Falling now / Recovering / Choppy (day or night row, §4.3) | `state:<check id>` — the check id alone, whichever session's answer returned the row (reviewer NB1) | "Market: Falling now · 16:10 · 40 min after open"; a night one (Berlin phone) "Market: Falling now · 02:15 · 13 h 15 min before open" (the open is 15:30 Berlin) |
| into Normal / Calm | — | none |
| an unknown state name | `state:<check id>` | "Market state: <name> · 16:10 · …" + a `/health` line |
| the regime cannot judge | — | not on the app (brief §2.5 row 3, removed 27.11 16:49): nothing sent, nothing shown |
| the day's first winners ready (the morning asks step **final** — `done`, `skipped`, `missed`, or `failed` with no `next_at` — with ≥ 1 go made before it ended; reviewer NB2) | `winners:<session>:first` | "3 winners ready: TSTA, TSTB, TSTC" |
| a new winner later (re-entry, a later run, a manual ask; §4.3) | `winner:<session>:<ticker>` | "New winner: TSTC" (several in one poll: "New winners: TSTC, TSTD") |
| a ticker that was already a winner that day | — | none (the card shows "Again") |
| the fall-day list ran with ≥ 1 stock | `fall:<session>` | "Fall-day list: TSTE, TSTF" |
A tap opens the app on today. Ticker lists are capped at 12, then "+N more" (Apple's 4 KB payload).

### 8.2 Seeing the events
The poller (one task, `--workers 1`) reads, **around the clock and on weekends** (mail 008 note 2), `/regime/day` of
today's session and, from today's close, of the next session, once a minute (the night rows; each row's owner by
§4.3's one function); and on XNYS sessions from 03:30 to 20:30 New York
(the window `inPollWindow` names) §4.1's other "today" routes once a minute; outside that window it adds only
`/scorer/nights` and N2 every 10 minutes. So a night change is seen within about a minute, at any hour.
Waits go through wall-clock chunks of at most 60 s (Docker's monotonic clock stops while the Mac sleeps). A poll that
comes **more than 2 minutes after the one before** is a gap: today's whole day is read once (§8.3).

### 8.3 Deciding, once (R6, R6a; pre-review 1–3)
- Each poll builds today's event list from the day it read (pure: `events.day_events(day, before)`), then for each
  event whose key is not in `pocket.events` inserts it (`ON CONFLICT DO NOTHING`) with `at`, `late`, and one
  `pocket.sends` row per subscription that existed at `at` and whose link is on (state `queued`) — **in one
  transaction**; only then the sender sends.
- **A failed read decides nothing** (pre-review 1): a source that did not answer gives no events; the poll writes
  nothing for it; `/health` names the unread source. The state-change read uses `since` = newest `slotAt` − 2 min
  with rows deduped by `id` (reviewer B3: a row written after the next slot's minute is never skipped), and a gap
  read takes the whole day, so no change is lost or counted twice (`test_late_written_row_is_not_skipped`,
  `test_gap_read_sends_no_duplicate`).
- **On time vs late (R6a):** `noticed − at ≤ 10 min` → the normal text; more → late. All late events of one poll go
  as **two** notifications at most, as the brief says: the market one ("Late: Market is Recovering since 17:35.
  Before that: Falling now 16:10.") and the stocks one, winners and fall-day together ("Late: 3 winners were ready at
  15:02: TSTA, TSTB, TSTC. Fall-day list at 15:45: TSTE, TSTF."). Each late send adds to `/health`'s `lateToday` with its
  lateness. Edges (S3): 9:59 and 10:00 → on time, 10:01 → late.
- **Only today** (R6a): events are built for the session of now and for the rows the next session owns (tonight's,
  D13) — never an earlier day's. A state event's key is its check id alone, so the same row read from two sessions'
  answers, across 20:00 New York or across midnight, is one event (`test_overlap_night_row_is_one_event`: a stated row
  at Tue 18:15 New York read at 18:16 from Tue's answer and at 20:01 and 00:05 from Wed's → one notification).
- **Subscriptions made after an event** do not get it.
- **Flapping** sends one notification per change, as the brief's table says; `/health` shows today's count per kind.
  (No rule of mine limits it — prod's 25.11 had five changes into alert states; a note for the review chat.)

### 8.4 Sending (S2, S9)
- `pocket/push.py` `Sender` interface: `send(subscription, payload, ttl, urgency) -> Result(status, retry_after,
  words)`. Prod: pywebpush (`WebPusher.send`) in `asyncio.to_thread`, timeout 10 s; the VAPID header is signed once an
  hour per push-service origin (`exp` = now + 12 h; Apple refuses an `exp` more than a day ahead and asks for no more
  than one refresh an hour). Tests: `RecordingSender` only (G7; `test_no_test_reaches_a_push_service`).
- **Claim before send** (S9): the sender takes queued sends with `FOR UPDATE SKIP LOCKED`, sets them `sending` with
  `claimed_at` in that transaction, sends, then writes the answer. Two senders never take one row
  (`test_two_senders_never_share_a_send`, tests/pg, two pools).
- **At most once** (the brief: "a restart sends nothing twice"): a row still `sending` 2 minutes after `claimed_at`
  (a crash between the push service's answer and the write) is set `failed` with "unknown: the service stopped during
  the send", never sent again (`test_crash_during_send_is_never_resent`).
- Payload JSON ≤ 4,096 bytes: `{v, kind, at, open, state | names | late[], url}`; TTL 3,600 s; urgency `high` for
  market, `normal` for the rest.
- **Answers:** 201/202 → `sent`; 404/410 → `gone`: the subscription is deleted and counted; 429 → *Wait*
  (`Retry-After`, at most 10 minutes); 5xx, timeout, connection error → *Wait* at +30 s, +2 min, +10 min; 400/403/413
  → `failed` at once with words. **At most 4 attempts** (the first and 3 retries), then `failed` with the last words
  (`test_send_attempts_are_bounded`: 4 attempts, the 5th never made). Every `failed` and `gone` is a `/health` count.
- The hand-sent test (chunk 1): `python -m push test "<link name>"` sends "PocketTrading test · 16:10" to that
  link's subscriptions — on the twin; run by the owner or by me (it never prints a token).

### 8.5 Where the bell's write lands
`POST /k/<t>/subscription` `{endpoint, keys: {p256dh, auth}}` → upsert by `endpoint_sha256` under that link;
`DELETE /k/<t>/subscription` `{endpoint}` → delete. Nothing else on the public port writes.

### 8.6 Switches
`POCKET_EVENTS_ENABLED` (prod `true` from its go, twin `false`): off → the poller still builds today's feed but writes
no event and sends nothing; `/health` says "events off". Chunk 5's replay runs the real path with the
`RecordingSender` injected by the test harness. Its one real iPhone event: `python -m events replay --day
2026-11-24 --link "<the test link>" --once` on the twin — the real `day_events` + decide + send path for that one
link, through pywebpush, while the poller's switch stays off; the page is not opened through Funnel for it.

## 9. Data (schema `pocket`, migration `038_pocket.sql`)

### 9.1 Tables (every state column has a `CHECK`, S10)
| table | columns | keys / indexes |
|---|---|---|
| `links` | `id bigserial`, `name text CHECK (length 1–40)`, `token_sha256 bytea CHECK (length = 32)`, `state text CHECK (state IN ('on','off'))`, `made_at`, `last_seen_at`, `off_at` | `UNIQUE (token_sha256)`, `UNIQUE (name)` |
| `links_version` | one row: `n bigint` | — |
| `subscriptions` | `id bigserial`, `link_id → links ON DELETE CASCADE`, `endpoint text`, `endpoint_sha256 bytea`, `p256dh bytea`, `auth bytea`, `made_at`, `last_ok_at` | `UNIQUE (endpoint_sha256)`, index `(link_id)` |
| `events` | `key text PK`, `session date`, `kind text CHECK (kind IN ('state','winners','winner','fall'))`, `at timestamptz`, `noticed_at`, `late boolean`, `body jsonb` (the allowlisted payload) | index `(session)` |
| `sends` | `event_key → events ON DELETE CASCADE`, `subscription_id → subscriptions ON DELETE CASCADE`, `state text CHECK (state IN ('queued','sending','sent','failed','gone'))`, `attempts smallint CHECK (attempts BETWEEN 0 AND 4)`, `next_at`, `claimed_at`, `last_words text`, `sent_at` | `PK (event_key, subscription_id)`, partial index `(next_at) WHERE state = 'queued'`, partial index `(claimed_at) WHERE state = 'sending'` |

### 9.2 Size at one year (S10), at the caps
Links ≤ 50; subscriptions ≤ 250 (5 a link); events ≈ 8 a session × 252 = ~2,000; sends ≈ 2,000 × 250 = **~500,000
rows** a year at the caps. **Retention:** a daily job (outside the poll window) deletes events — and by cascade their
sends — older than 90 days, so the table holds at most ~125,000 sends (≈ 30 MB with indexes). The reads that run more
than once a minute: the queued and the stuck-`sending` sends (partial indexes), `links_version` (one row), `events` by
key (PK). Chunk 5 fills one year with the committed `tests/pg/fill/pocket_one_year.sql` (T3) and pastes `EXPLAIN
(ANALYZE)` + timings: no `Seq Scan` on `sends`.

### 9.3 The writes table (G1.5)
| write | writer (one each) | when | test |
|---|---|---|---|
| `links` made / on / off (+ its subscriptions deleted on off; `links_version` bumped) | `links.py` script | the owner's command | `test_make_stores_only_the_hash`, `test_off_deletes_subscriptions_in_one_step` |
| `links.last_seen_at` | the public app | ≤ once per 10 min per link | `test_last_seen_written_at_most_every_10_minutes` |
| `subscriptions` upsert / delete | the public app | a bell tap | `test_subscription_upsert_and_delete`, `test_sixth_subscription_replaces_the_oldest` |
| `subscriptions` delete (gone) | the sender | a 404 / 410 | `test_gone_subscription_is_removed` |
| `events` + `sends` (queued) | the poller | a new event key | `test_event_and_sends_in_one_transaction` (tests/pg) |
| `sends` claimed / answered | the sender | each attempt | `test_send_states_follow_the_answer`, `test_two_senders_never_share_a_send` (tests/pg) |
| old `events` (+ `sends`) deleted | the retention job | daily, outside the poll window | `test_retention_keeps_90_days` (tests/pg) |

### 9.4 The database roles (R5)
The migration (re-runnable: `DO $$ … IF NOT EXISTS …`, `CREATE SCHEMA IF NOT EXISTS`, `CREATE TABLE IF NOT EXISTS`)
creates `pocket_app` and `pocket_dev` as `NOLOGIN` roles if missing, and grants, **in the database it runs in**, `USAGE`
+ table rights on schema `pocket` to `pocket_dev` when the database's name ends in `_dev` (`tradingfirm_dev`; CI's
`pocket_pg_check_dev`) and to `pocket_app` in any other (`tradingfirm`; CI's `pocket_pg_check`) — corrected in chunk 1
from "when `current_database() = 'tradingfirm'`" (reviewer M2: the name rule is what lets tests/pg prove both roles on
two throwaway databases without making one called `tradingfirm`). No other grant, no `CREATE` on any schema. Roles are cluster-wide: the twin's run creates
`pocket_app` too (NOLOGIN, no grant in `tradingfirm_dev`), and `pocket_dev` can `CONNECT` to `tradingfirm` through
PUBLIC's default — where it has no `USAGE` on any schema but `public`, which holds no table the role can read
(`test_role_reaches_only_pocket`: each role on each database reads nothing outside `pocket`; tests/pg with two
databases). Passwords are in no file of the repo: `scripts/pocket_secrets.sh --dev|--prod <public address>` (built in
chunk 1; named `pocket_role.sh` in the approved spec, renamed because it also makes the VAPID keys) makes a random
32-byte password, sets `LOGIN PASSWORD` through `psql` **stdin** (never argv), makes the VAPID pair inside pocket's own
image with no network, and writes the five `POCKET_*` / `POCKET_DEV_*` lines into `.env` without printing them —
The owner's click (it writes `.env`), prod and twin.

## 10. Routes and their labels (S20)
| port | route | label |
|---|---|---|
| public (8008 / 8018) | `GET /k/{t}/`, `/k/{t}/app.css`, `/k/{t}/app.js`, `/k/{t}/sw.js`, `/k/{t}/manifest.webmanifest`, `/k/{t}/icon-180.png`, `/k/{t}/icon-512.png` | public, link required |
| public | `GET /k/{t}/feed[?day=YYYY-MM-DD]` | public, link required; `day` validated (422 with words, after the token) |
| public | `GET /k/{t}/push-key` | public, link required (the VAPID public key) |
| public | `POST`, `DELETE /k/{t}/subscription` | public, link required — **the only writes** |
| public | anything else | the one refusal (§5) |
| internal (8009 / 8019, loopback, never Funnel) | `GET /health` | internal |
Spends money: none. Write-token: none (links by script only). `test_public_routes_are_exactly_these` walks the public
app's routes; `test_internal_app_serves_only_health`.

## 11. `/health` (S16, S25, S32)
`{status, version, db, events: {enabled, lateToday, lateMaxMinutes, sentToday, failedToday, goneToday, byKind},
sources: {<route>: {ok, lastGoodAt, lastWords}}, budget: {usedLastMinute, waiting}, links: {on, off}, subscriptions,
cache: {days, notKept[]}, memoryMb, memoryLimitMb, n2, unknownStates[], unknownDirections[], rowsDisagree[]}`, within 2 s (each read under
`statement_timeout` 1 s; the sources part is in memory). **Degraded reasons**, each with one test on and one off: no
database (retried every 30 s, S32); VAPID keys missing or not a P-256 pair; `POCKET_PUBLIC_URL` empty; a source unread
for 5 minutes in the poll window; a send `failed` in the last hour; the poller's last poll older than 3 minutes in its
window; memory above 80 % of the limit; an unknown state name today; a day not kept (over 256 KB); the rows of one ask
disagreeing. `n2` ("brief: the narrative read is not served by market-regime (N2)") is a line, not a degrade (an N item
is a wait on another service).

## 12. Failure branches (G1.5) — each names its test
| branch | what happens | test |
|---|---|---|
| R unreachable at a poll | market keeps its last copy; "not readable since" after 2 min; no event written | `test_unread_regime_decides_nothing` |
| S unreachable | winners / fall-day the same; no winners event | `test_unread_scanner_decides_nothing` |
| C unreachable or its night running | results from the last build with `asOf` | `test_results_served_from_last_build_while_night_runs` |
| an answer over 2 MB or not JSON | that read is unreadable with words | `test_oversize_and_bad_json_are_unreadable` |
| a row written after the next slot's minute | not skipped; deduped by id | `test_late_written_row_is_not_skipped` |
| a winner whose plan lacks a field | that card grey "plan not readable", the others drawn | `test_one_broken_plan_is_one_grey_card` |
| each fall-day state | §4.3's table | `test_every_fall_day_state_has_its_words` |
| each scorer end | §4.3's table | `test_every_scorer_end_has_its_line` |
| no session today (weekend) | opens on the last session, "Last session" | `test_weekend_opens_last_session` |
| a half day | the close and "sell by the close" from the calendar (19:00 Berlin on 27.11) | `test_half_day_close` |
| the first state of a session | compared with the last stated row before it | `test_first_state_compared_with_the_day_before` (both ways) |
| a stated night row | notified like a day row; on the page of the session whose span holds it | `test_stated_night_row_notifies` |
| the Mac slept (a poll gap) | one full read of today; missed events late, two notifications at most | `test_gap_catches_up_today_only` |
| a restart mid-send | stuck `sending` → `failed`, never resent | `test_crash_during_send_is_never_resent` |
| push 410 | subscription deleted, counted | `test_gone_subscription_is_removed` |
| push 5xx four times | `failed` with words; `/health` degraded for an hour | `test_send_attempts_are_bounded` |
| a stranger's bad subscription host | 422 after a valid token, nothing stored | `test_push_host_list` |
| an unknown / off token, any method or body | the one refusal | `test_every_refusal_is_the_same_bytes` |
| strangers flood | refusals uncounted past 300/min; a link's requests never counted there; a flood past 64 connections slows every link (named, §13 item 6) | `test_link_requests_never_count_in_the_strangers_bucket` |
| one link walks 30 days | ≤ 30 GETs a minute to the services; days queue | `test_thirty_days_walked_stay_in_budget` |
| a day before the oldest | the "none" words, no upstream call | `test_days_before_the_oldest_make_no_call` |
| the database down at start | `/health` degraded, retried every 30 s, comes back | `test_db_down_at_start_comes_back` |
| N2 not served (route 404) | brief grey "Brief not running yet"; `/health` `n2` line | `test_brief_not_served_is_grey` |
| narrative reads exist, none answered | brief grey "No brief today: the read did not finish"; a rejected answer never shown | `test_rejected_read_is_never_shown` |
| a night change (fed) | counted, notified once, shown on today and its owner's page | `test_fed_night_change_counts`, `test_night_change_shows_on_today_and_its_owner` |
| a stated night row between a close and 20:00 New York (in two spans) | one owner, one event, read across 20:00 and midnight New York | `test_overlap_night_row_has_one_owner`, `test_overlap_night_row_is_one_event` |
| the asks step ends `skipped` / `missed` / `failed` | its words; go asks before it drawn and notified once | `test_every_asks_step_state_has_its_words`, `test_first_winners_sent_on_any_final_step` |
| a walk through 30 days during the session | the live lane keeps its 10 a minute | `test_walk_never_delays_the_live_lane` |
| a ticker with more than 150 scorer rows in a day | "result not read: too many rows", `/health` | `test_scorer_pages_are_bounded` |
| the market state's newest row too old | amber with its age, only where a row is due | `test_market_age_turns_amber_at_its_limits` |

## 13. The threat list (strangers; mail 003 point 11)
1. **The address is public on day one** (a `ts.net` certificate is in public certificate logs): only the token is a
   secret; 32 random bytes; nothing is served without it; every refusal is the same bytes, decided before anything
   else.
2. **A token in a log, a referrer, a mail or this chat** (mail 008 note 1: the token is in every path, and Docker keeps
   stdout for days): uvicorn's **access log is off** on the public app (`access_log=False`); the app's own lines name a
   request as `/k/<first 8 hex of sha256(token)>/…`, never its path; an error line carries the route's name, never the
   URL. `test_token_never_in_logs` builds the **real** `uvicorn.Config` the service starts with (asserting
   `access_log is False` and the log config it sets), drives a full request cycle through that app — a page, a feed,
   a subscription write, a 404, a 429 and a raised error — and captures every record of the root, `uvicorn`,
   `uvicorn.error` and `uvicorn.access` loggers: the token never appears. `Referrer-Policy: no-referrer`; links are
   made only in the owner's own Terminal.
3. **A leaked link:** switched off on the Mac; its subscriptions go in the same step; a leaked link can read the page
   and at most 30 GETs a minute reach the services (§4.1).
4. **Data that must not leave:** the allowlist (§3), the free-text scrub, the served-bytes grep test.
5. **A stranger's push address:** only the three push services; the sender re-checks before each send.
6. **Flooding** (mail 008 note 4, said plainly): the per-link limits, the strangers' bucket and the body caps keep a
   stranger's requests cheap — a refusal costs one hash and one compare, no database read — and the feed is built once
   a minute whatever the traffic. But behind Funnel every caller is one address, and `--limit-concurrency 64` answers
   `503` to **every** caller once 64 connections are open, links included: **a big flood slows or stops every link**
   while it lasts. The answer is on the Mac: `tailscale funnel reset` (one line in the runbook) takes the app off the
   internet until it passes; the services behind it are never touched by it.
7. **Code running inside pocket** (a flaw in a library): the container is non-root, read-only, without capabilities or
   Docker socket, with a role that reaches only schema `pocket`, no Redis client and no service token. pocket's
   code sends GETs only; the network does not enforce it.
   [Removed for the public copy: the list of other services' routes reachable from pocket's network position, with their file references.]
   - **Decided (Q5 → option 1, mail 011):** an accepted risk for this part. Every open door is older than this part:
     each is a **pre-existing** fix-list row, also **later part: the VPS move** (pocket on its own network, and the
     fixes in the other services). On Docker Desktop the host's loopback ports stay reachable from any compose
     network, so a separate network would close little on the Mac; on a VPS it closes most. The decisions row is in
     the owner's decisions file (not published).
8. **Third-party code in the page:** none; the CSP allows only the app's own origin.
9. **Funnel itself:** only the public port; pocket's internal port stays on `127.0.0.1` and Funnel reaches no
   other service. Funnel is on only while the owner wants it (`tailscale funnel status` in the runbook). In chunk 1
   it serves the twin reading the twins, never recorded prod data.
10. **The twin's role** can connect to the prod database (PUBLIC's default) but reads nothing there (§9.4).

## 14. What was verified first (G4) — read 27.11.2026
- **pywebpush:** PyPI's page — latest **2.5.0**, released 29.08.2026, `Requires-Python >=3.10`; `webpush()` and
  `WebPusher(sub).send(data, headers, ttl, content_encoding="aes128gcm", timeout)`; errors as `WebPushException` with
  `.response`; `aud` filled from the endpoint, `exp` 12 h when not given. Its dependency bounds and py-vapid's page
  could not be read (PyPI returned a challenge page). **The three-line probe** — `pip install pywebpush==2.5.0` in a
  throwaway `python:3.12-slim` (`--rm --memory 512m`, network on), then
  `python -c "import pywebpush, importlib.metadata as m; print(m.version('pywebpush'), m.version('py-vapid'), m.version('cryptography'))"`
  — needs the network: **click C2** (§16), before chunk 1's code reads the library; its output and the lock file's
  hashes go into chunk 1's evidence. A different version or a missing `WebPusher.send` sends this line back.
- **Apple** (developer.apple.com, "Sending web push notifications in web apps and browsers", © 2026, read from its
  JSON source; WebKit blog "Web Push for Web Apps on iOS and iPadOS", 16.02.2023; WWDC22 10098): Home Screen web apps
  on iOS 16.4 or later; permission only from a gesture (a tap); allow `*.push.apple.com`; VAPID required, `sub` a URL
  or `mailto:`; a JWT `exp` more than a day ahead is refused and it should not be refreshed more than once an hour;
  TTL required; urgency very-low / low / normal / high; payload over 4 KB → 413; an expired subscription → **410**;
  `TooManyRequests` 429 for one device; "Safari doesn't support invisible push notifications" — a push that shows
  nothing gets the permission revoked (every push of ours shows one). **Not stated by Apple's pages:** whether Home
  Screen web apps and their push work for users in the EU today. Chunk 1's test on the owner's iPhone in Berlin settles it.
- **Tailscale Funnel** (tailscale.com kb/1223 "Last validated Jan 20, 2026"; kb/1311 CLI "Last validated Jan 26,
  2026"; pricing page): public ports 443, 8443, 10000 only; the name `<machine>.<tailnet>.ts.net` with an automatic
  Let's Encrypt certificate; needs Tailscale ≥ 1.38.3, MagicDNS, HTTPS certificates and the `funnel` node attribute
  (`"nodeAttrs": [{"target": ["autogroup:member"], "attr": ["funnel"]}]`, added by the admin console's "Add Funnel to
  policy" or by the prompt `tailscale funnel` opens); "only `http://127.0.0.1` is currently supported for proxies";
  `tailscale funnel --bg 8018` (persists across reboots), `tailscale funnel status`, `tailscale funnel reset` to turn
  it off; on macOS port forwarding works with the App Store or the Standalone app; bandwidth limited, numbers not
  given; the client's address is not documented on the HTTPS proxy (only PROXY protocol on a raw TCP forward); its
  proxy may set `X-Forwarded-For` itself — one public request's header **names** are logged (built in chunk 2, read at
  the first public request after the deploy, mail 020) and settle it; the per-link design holds either way; "available for all plans"; the free Personal plan "is only suitable for
  non-commercial use" (brief §7).

## 15. Chunks (brief §6; refined, never widened)
| chunk | delivers | proof | stop |
|---|---|---|---|
| 1 | the service's shell on the twin: compose blocks, Dockerfile (prod + dev stages), migration 038 on `tradingfirm_dev`, the role script, the two apps and ports, the links script, the per-link manifest, the service worker, the bell (subscribe / unsubscribe), the push-host list, the refusal, the headers, the sender with its fake, the hand-sent test; **the test plan** (below) | unit tests with the fake sender; the iPhone proof through Funnel (added to the Home Screen, opens with its key, "Allow", the test notification arrives; one Funnel request's header names) | **The owner: Tailscale, Funnel on, the iPhone test, Funnel off.** No notification → stop, mail, nothing else built |
| 2 | `sources.py` and its budget, the allowlist, the scrub, the day feed and its cache, R3's single flight, the limits; the RAM peak and `mem_limit` | tests on recorded twin answers (+ unknown fields at every level); twin hand test: one day's feed from the recordings (§15.1), pasted; the measured size of the biggest recorded `/regime/day` and `/asks` answers (mail 008 note 8: either over 1 MB → the 2 MB cap is revisited there) | none |
| 3 | the page for today (§2.1, §2.4, §2.8); **the worker keeps the page shell too** (§7 Offline, the owner 29.11.2026) | W1–W4: screenshots at 390 px beside `Main.dc.html`, each difference named; every control clicked once with its request; **once on the owner's iPhone with Funnel off: a cold start shows the last saved day under "Offline — last update …", never a blank screen** | none |
| 4 | earlier days and the result lines (§2.2, §2.3) | the same beside `Earlier.dc.html`; 5.11's real graded rows from the recordings | none |
| 5 | the poller, the events, R6a's late rule, the sender's claim and retries, retention | a replay of 24.11's and 5.11's recorded state changes and runs through the real path to the recording sender; then one real event on the owner's iPhone (§8.6) | none |
| fix | every fix-list row except pre-existing and later-part rows | reviewer | none |
| close | `requirements.md`, findings (with the `gate.py:160` row, mail 006 note 5), the backlog row (links control), runbook (Tailscale, the role, VAPID, the disk), the final report with its deploy section (S27) | — | **the review chat's final audit** |

**The test plan** (reviewer B7; mail 008 notes 5 and 6; built in chunk 1):
- **The twin:** `docker exec tf-pocket-dev pytest <every file named> -v --cov=. --cov-report=term-missing`, the line
  copied into CLAUDE.md's commands (≤ 6 net lines for the part) after it is in the workflow.
- **CI** (mail 008 note 6: a new job block only, like the compose blocks): two new jobs in
  `.github/workflows/tests.yml`, chunk 1 — `pocket` (build the dev stage, run the named files `--network none`, the
  twin's env, then `pip-audit -r requirements.lock` that reports and never fails, S34) and `pocket_pg_check` (`tests/pg`
  on CI's throwaway Postgres with two databases, `tradingfirm` and `tradingfirm_dev`, for the roles test, the one
  transaction, the claim with two pools and the retention). No existing job or matrix entry is touched.
- **T1** — `services/pocket/tests/tools/reds.py`, the in-memory breakage harness (data-engine's pattern), chunk 1.
- **T2** — the pg-check image `pgcheck-pocket:local` (the dev stage + Postgres 16) and `scripts/pgcheck-pocket.sh`
  (agent-system §11's silent shape: `--rm --network none --memory`, the tree read-only), chunk 1; its build is click C7.
  Until it exists, "tests/pg = CI on the push", said in the post.
- **T3** — `tests/pg/fill/pocket_one_year.sql`, chunk 5.

### 15.1 The recordings (Q1, decided: option 1; mail 006)
- **What:** one isolated throwaway container (`--rm`, `--memory 256m`, on the compose network,
  `services/pocket/tools/record_prod.py` mounted read-only, no env file) runs it over this fixed list and writes each
  answer to `data/pocket-recorded/<quote(path?query)>.json` with an `index.json` (git-ignored; run 27.11 18:19 Berlin:
  29 answers, all 200). Every route reads stored rows only — no vendor call, no write, no AI call, no event written:
  - for D = **2026-11-05** and **2026-11-24**, and their previous sessions 2026-11-04 and 2026-11-23 (the first-state
    comparison): R `/regime/day?session=D` (`market-regime/main.py`: four `db` reads and one option-set read,
    "Reads only"); (no brief route to record: N2 is not served, and macro's notes are not read — R11b);
  - for D = 2026-11-05 and 2026-11-24: S `/runs?date=D` (`scanner/main.py`, `db.read_runs`); S
    `/asks?runId=<each run of D>` (`main.py`, `db.read_asks` + `_named`'s symbol read); S `/chain?date=D`
    (`main.py`, `db.read_chain_steps`); S `/fd1/day?date=D` (`main.py`, five `db` reads); C
    `/scorer/rows?from=D&to=D&ticker=<each go ticker of D>&limit=50` (`scorer/routes.py`, `serve.rows_page`);
  - once: R `/regime/days?from=2025-11-28&to=2026-11-27` (`main.py`, `db.days_summary`); S `/runs` (no date,
    the oldest run); C `/scorer/nights?limit=5` (`routes.py`, `store.read_nights`).
  29 URLs: 4 `/regime/day` + 2 × (1 + 1 + 1 + 1) (one run on each day) + 14 go tickers (9 + 5) + 3.
- **Why these two sessions** (prod counts, 27.11, go asks only): 5.11 — 9 go asks, scorer ends stop 5 / target 2 /
  time 2, two changes into alert states including Crash, a fall-day `read` with 1 trade; 24.11 — 5 go asks, scorer
  ends open 4 / target 1, three changes into alert states, a fall-day `read` with 5 trades. Together: every end (target, stop,
  time, open), go asks, alert changes and fall-day trades. (A re-entry go: none on prod yet, 0 `reentry` asks; tested
  on built fixtures.)
- **When:** not 12:40–14:45 Berlin on a session day (the scanner's morning chain) and not from 23:00 Berlin until the
  scorer's night ends; the click is asked once, in chunk 1's list.
- **Use:** `pocket-replay-dev` (pocket's own image, dev profile, a static file server of `data/pocket-recorded/` at
  the same paths, **no published port** — `pocket-dev` reaches it on the compose network only, mail 008 note 7 —
  read-only mount) answers `pocket-dev` in the hand tests of chunks 2–5 through a `docker compose run` override of the
  three URLs; the empty and waiting states are seen against the real twins.
  Recorded data is never served through Funnel. The committed test fixtures are cut from the twins' own answers, with
  go rows built from them and said so.

## 16. Clicks this part needs (batched, §12) — none before `approved`
Numbered as mail 013 gave them to the owner (chunk 1; reviewer M7 — the first list here was in another order; the twin's
image build turned out to need no click):
- C1 — Tailscale on the Mac: sign in, MagicDNS, HTTPS certificates and Funnel on (the owner's account; brief §7).
- C2 — the pywebpush probe and the hashed lock files (network; §14). *Done 27.11.*
- C3 — `scripts/dev-db.sh`: 038 on `tradingfirm_dev`. *Done 27.11.*
- C4 — `scripts/pocket_secrets.sh --dev <public address>` in their own Terminal: the twin's role password and VAPID keys
  into `.env`.
- C5 — the recording run of §15.1 (network), in its allowed hours. *Done 27.11.*
- C6 — `python -m links make "test"` in their own Terminal; `tailscale funnel --bg 8018`; the iPhone steps;
  `tailscale funnel reset`; `python -m links off "test"` (each one line, the owner's).
- C7 — the pg-check image `pgcheck-pocket:local` (an image build; T2). *Done 27.11.*
- After the final audit: the deploy steps of the close's deploy section, each on its own click.

## 17. Standards at spec time
- S5: the services' fields are quoted from recorded twin answers and the code (mail 005, §3.1); the vendors' rules
  from their own pages with dates (§14); the summer-time week test (§4.4).
- S7: pocket's one budget, 30 GETs a minute to the three services together (§4.1); no vendor window is used.
- S10: §9.2, at the caps, with retention.
- S20: §10.
- S22: the go winners rest on the scanner's plan math and reads from stored bars plus one AI answer; a headline alone
  cannot make a go (ai-agent's `merge` refuses `go` without a plan, `analyze.py`). The brief box rests on
  one AI read (the narrative) — one source, shown as the owner asked ("show as it is", 27.11), grey until N2; the market
  state rests on the regime's own price rules.
- S30: pocket adds no signal; it shows what the scanner, the scorer, the regime and the narrative already store.
  The owner's word on what reaches the phones: brief §4 rows 2 and 6 (27.11), and R11b for the narrative ("show as it
  is", 27.11 16:49). The history behind the go winners: the scorer's tables (prod, 27.11: of 155 go asks with a scorer
  row, target 18, stop 60, time 37, open 40). **The narrative's direction is an AI market call with no history count
  yet**: it runs in shadow and is graded by `narrative/grade.py`, with no stored row on prod; that is said here, and
  the box shows it only once N2 is served. The shadow switch for the notifications: `POCKET_EVENTS_ENABLED`.
- S31: §2 (measured in chunk 2); every cache bounded (§4.2).
- W1–W4: §7 and chunks 3–4. AI1–AI5: n/a.

## 18. The two questions — decided by the review chat on 27.11 17:29 (mail 011): Q4 option 1, Q5 option 1
(Kept as they were put, for the record; Q6 was answered by mail 008 note 6.)
- **Q4 — which plan the card shows.** On prod (27.11, 289 scorer rows of 155 go asks) the scorer grades the scanner's
  own price-pass plan (plan math v3), which equals **neither** the AI's go plan (entry differs on 289 of 289 rows; on
  average 0.67 %, at most 2.64 %; stop 0.06 %) **nor** the ask's stored scanner plan (9 of 289 equal).
  1. *(rec)* The card shows the AI's go plan (what the go was given on); the result line is the scorer's, and when its
     levels differ from the card's it adds them, grey: "graded on entry 85.43 · target 1 93.22 · stop 81.46". N3 to
     the scorer: grade an ask's own plan for asked rows — then the grey part goes. **Today that grey line would show
     on every graded card** (the entry differs on 289 of 289 rows).
  2. The card shows the scorer's graded levels (from the scorer row; before its night, from the scanner's price-pass
     plan row of that ask — a 465-row read on a big day, ~550 KB); card and result always agree, but the card is no
     longer the plan the AI said go on.
- **Q5 — the network** (§13 item 7).
  1. *(rec)* Record it as an accepted risk in the owner's decisions file (not published) for this part, with the list of what is
     reachable; a later part closes it (an N item to the other services). Those items
     are older than this part, so the review chat may mark them a **pre-existing** row — that decides
     whether this option caps "security for public" below 95 at the final audit.
  2. pocket on its own network with a small GET-only gate container (pocket's own image, an allowlist of §4.1's
     routes) as its only way to the services — no other service's compose block changes; residual: Docker Desktop's
     host gateway on the Mac (none on a VPS). Its cost: one more container with its own memory cap and tests, and one
     more point of failure between pocket and the services.
  3. A network shared only by pocket and the three services — edits three other services' compose blocks (outside the
     opener's list).
