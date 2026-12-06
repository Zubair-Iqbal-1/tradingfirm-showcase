# pocket-trading chunk 2-lite — the day page, earlier days, the notifications, offline (mail 021)
built: Sun 29.11.2026 12:56–13:37 Berlin (06:56–07:37 New York)   commits: `efda7503` (feat) + this docs commit   base for diff: 05201295
delivers:
- **Today's page and earlier days**: one feed per day built field by field from GETs to the scanner and market-regime
  (brief grey until N2, market state now + changes, winners with entry / stop / targets / % / hold / tags / earnings,
  fall-day list with "sell by the close"); ‹ › move by session from 2.11. Example: 24.11 shows TSTH 157.90 / 142.07
  (−10.0%) / 182.24 (+15.4%), hold up to 10 days; no result line anywhere.
- **One poller, one cache**: today rebuilt each minute (market state with `since`, a whole read after a 2-min gap; the
  scanner each minute 03:30–20:30 New York, else every 10 min; N2 every 10 min); an earlier day read once and kept (LRU
  30). Example: ten phones on today → 0 extra GETs (test).
- **Notifications**: a change into Crash / Falling now / Recovering / Choppy, "N winners ready", "New winner: X",
  "Fall-day list: …" — one per key in `pocket.events`, sends queued in the same transaction, a restart sends nothing;
  > 10 min late → "Late: … at 16:10"; never grouped; only today's; each its own tag (P14). Sender: claim before send,
  4 attempts, stuck → failed, retention 90 days.
- **Offline**: the worker keeps the page shell and each day's feed; no connection → the saved day under "Offline —
  last update HH:MM" (P31); a switched-off link's 404 empties the cache.
- Chunk-1 rows: P18 (`/health/` test), P20 (first request's header names logged once), P21 (missing `links_version`
  row said, loop kept alive), P23 (`Notification` in `supported()`).
spec lines covered: mail 021 items 1–5 (overrides spec §4.1 budget, §4.3 results, §8.3 grouping, §7 amber, §15.1 replay)
not covered yet: the iPhone look (Funnel, the owner's clicks); the close (mail 024's real-day look is done: evidence §3)
tests (after the review's fixes): pocket unit 225 → 350 passed, 0 failed, 0 skipped; tests/pg 13 → 23; the bell's node
  tests 27 → 28; new node page/worker tests 0 → 10. Round 1 counts were 327 / 23 / 28 / 8; round 2 added 21 unit tests
  (B1 ×2, B2, M2, M3 ×6 with cases, rows 1, 2, 5, 7, the earlier-day no-state words, the health cases) and 2 page tests;
  M4/M5 added 2. New files: test_sources, test_feed, test_feeds, test_events, tests/pg/test_events_pg (10),
  tests/js/page.test.mjs (10); added to: test_guard (P20), test_runtime (P21), test_health (P18, the degraded reasons
  and their quiet sides), test_static (day.js fetches only its feed), bell.test.mjs (P23).
diff: `git show --stat efda7503` — 35 files changed, 3397 insertions(+), 181 deletions(−) (services/pocket and the
  `pocket` job of `.github/workflows/tests.yml`; round 1's tree was 33 files, +3073 −173)
removed (each allowed by mail 021 or replaced):
- `sources.Budget`, its lanes and the routes `nights`, `rows` (scorer) and `regime_days` (the oldest day is now
  `days.FIRST_DAY` = 2.11.2026) — mail 021 "no two-lane budget", "no scorer reads".
- `market.late_from`, `planned_gaps`, `LATE_*` — the amber age, dropped in mail 023, accepted in mail 024.
- test_static: `test_the_service_worker_fetches_nothing_and_opens_its_own_scope` **renamed and changed** to
  `…fetches_only_its_own_scope_and_opens_it` (the worker now fetches its own scope for the offline copy, item 5).
- changed asserts: the 1.5 s health bound → `COUNTS_BOUND_S` (0.9 s, two reads under 2 s); the route list +`/feed`;
  the script list +`day.js`.
hidden fails checked: every unread source is a section "not readable since HH:MM" on the page and a `/health` line after
  5 min; poll errors, events not decided, the sender's pass failing, a send failed within the hour, an unknown state
  name → `/health` degraded; N2 not served is a `/health` line (`n2`), not a degrade.
numbers recomputed: R8 (45.90 − 48.20) ÷ 48.20 = −4.77 % → "−4.8%"; (51.65 − 48.20) ÷ 48.20 = +7.16 % → "+7.2%";
  TSTH (142.07 − 157.90) ÷ 157.90 = −10.03 % → "−10.0%", (182.24 − 157.90) ÷ 157.90 = +15.41 % → "+15.4%";
  earnings Fri 27.11 from Tue 24.11: sessions Wed 25, Fri 27 (Thu 26 Thanksgiving) = 2 ≤ hold 5 − 1 → shown;
  distance 16:10 Berlin on a 15:30 open = 40 min; 17:35 → 125 min = "2 h 05 min"; 15:02 → −28 → "28 min before open".
hand test (twin, pasted in the ready post): the poller on scanner-dev / market-regime-dev (every empty state's words,
  allowlist clean, 10 more reads of today = 0 GETs); the events' real SQL on tradingfirm_dev (1 row written, a restart
  wrote 0, then removed: left 0); the 24.11 and 5.11 recordings through the real read → build → events path (5 + 9
  winners, 4 and 3 market events, the fall-day lists); the page drawn at 390 px in the browser pane from 24.11's feed.
reviewer (effort high, the one pass of mail 021): round 1 **FIX 84** — B1 (a manual press with no slot blanked two
  sessions' Market state, hidden), B2 (no state now 00:00–08:00 New York); M1–M3 and 11 list rows. Round 2 (the fix
  only) **PASS 94**, no blockers; its M4, M5 fixed after it with two tests. Fix-list P32–P42 (P39–P41 open, later).
real-day look (mail 024, 13:28 Berlin): prod's scanner + market-regime, GET only, events off, no port, Funnel off:
  Fri 27.11 (today's view) 2 winners / 2 changes; Wed 25.11 3 winners / 6 changes / 2 fall-day stocks; Tue 24.11 5 / 4
  / 5; 22 GETs, allowlist clean; two page captures in evidence/.
open for the audit: the browser pane refuses service workers on a local origin, so the worker's offline copy is proven
  by the node test and gets its real check on the iPhone (P31).
