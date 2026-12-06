# pocket-trading chunk 1 — the service's shell on the twin
built: Fri 27.11.2026 17:32–23:20 Berlin (11:32–17:20 New York)   commits: `3797507b`   base for diff: `a8a21023`
delivers:
- `services/pocket`: one process, two servers — the public app (8008, twin 8018; the only port Funnel gets) behind the
  guard, the internal `/health` (8009 / 8019). Example: any stranger's request gets the same `404 Not found`, headers
  and all, before anything is parsed.
- Private links made and switched off on the Mac only (`python -m links make "Alpha"`, printed once), the per-link
  manifest and service worker, the bell (subscribe / unsubscribe), push sending to Apple / Google / Mozilla only, and
  the hand-sent test (`python -m push test "test"` → "PocketTrading test · HH:MM" on the phone).
- Migration 038 (schema `pocket`, roles `pocket_app` / `pocket_dev`), the two compose blocks (every twin mount
  read-only), two CI jobs, T1 and T2, `scripts/pocket_secrets.sh`.
spec lines covered: §2, §5, §6, §8.4 (sender), §8.5, §9, §10, §11 (chunk 1's reasons), §13 items 1–2, 5–10, §14, §15
chunk 1 + the test plan, §16. not covered yet: the iPhone proof (C4 + C6, the owner tomorrow — chunk 1's stop point);
everything of chunks 2–5.
tests: pocket 0 → 211 passed, 0 failed, 0 skipped (twin, read-only mount, the twin's env); tests/pg 0 → 13 passed
(`pgcheck-pocket:local`, `--network none`); new tests: 13 unit files + `tests/pg/test_pocket_pg.py` (names in
`evidence/chunk-1.md`).
diff: `git diff --stat a8a21023..3797507b` → 59 files changed, 8789 insertions(+) (0 deletions; the two lock files
are 4,000+ lines of hashes; the icons are binary).
removed: nothing — `docker-compose.yml` +109 −0 and `.github/workflows/tests.yml` +121 −0, all inside pocket's own
new blocks and jobs.
hidden fails checked: every refusal / degrade has words — `/health` names a missing database, keys, address, a token
set not re-read, memory over 80 %; a strangers' flood is one count line a minute and `/health` `refused`; a push
answer is sent / gone / wait / failed with words; a programming error raises (M4); a token never reaches a log
(uvicorn's access logger dropped, every handler redacts).
numbers recomputed: R8 n/a here; token 32 bytes → 43 base64url characters; VAPID 32 / 65 bytes → 43 / 87 characters;
link refill 120 / 60 = 2 a second (0.49 s → 0.98, 0.51 s → 1.02); writes 3,600 / 20 = 180 s; memory 0.8 × 256 =
204.8 MB; payload '{"x":"' + 4,088 + '"}' = 4,096 bytes; file counts 11+27+16+8+16+5+6+21+32+34+20+7+8 = 211.
reviewer: high. Round 1 FIX (its 28 faults: 20 caught = 71 %; B2 a trailing-slash 307) — fixed: 9 tests for the
survivors, `redirect_slashes=False`, M1 the count line, M2 spec §9.4's `_dev` rule, M3, M4, M5, M6, M7. Round 2 PASS
(37 / 38 = 97.4 %; my own set 40 / 40). Small issues → fix-list P13–P20.
fields: code 94 · arch 95 · tests 95 · as-req 94 · security 94 · vps 95 · 100k 95 — headline 94; breakage 37/38
(reviewer) + 40/40 (coder); evidence: `docs/parts/pocket-trading/evidence/chunk-1.md`. "To 95" rows: P16 (security:
an off-curve p256dh), P17 (code: a hung `serviceWorker.ready`), P20 (as-required: the iPhone proof) — due chunk 2, or
before C6 (rec).
clicks done (the owner's prompts, 27.11): C2 probe + locks (pywebpush 2.5.0), C3 038 on `tradingfirm_dev`, C5 the
recordings (29 answers, all 200), C7 the pg-check image.
open for the audit: `.env.example` (P15); pandas / numpy pins before chunk 2 (P13).

**Fix round of P16 / P17 (review mail 017; Sun 29.11, 11:25–12:00 Berlin): `7c29792a`**, base `3797507b`, 16 files,
+678 −64. A phone's key off the P-256 curve is a 422 and never stored; one bad stored subscription is that row's
`failed` with words and the next row is sent; the bell's start is bounded at 10 s and ends in grey with words.
tests: pocket 211 → 225 passed, 0 failed, 0 skipped; tests/pg 13; the bell's own tests 0 → 27 (`tests/js/bell.test.mjs`,
a step of CI's `pocket` job). removed: nothing (the removed lines are replaced: `current()` became `show()` plus the
view a tap ends in). reviewer (high, the fix's diff): round 1 FIX 86 (B1 an unreadable stored address stopped the loop;
B2 the bell could say "Starting…" forever; B3 56 / 65 = 86.2 % caught) → round 2 **PASS 90**: code 94 · arch 95 ·
tests 90 · as-req 94 · security 95 · vps n/a · 100k n/a; breakage 79 / 87 = 90.8 % over every fault on the chunk
(this round's lines alone 23 / 28 = 82.1 %, said by the reviewer); coder 53 / 53 + JS 43 / 43. New rows P21–P30.
The real-row hand test is done (29.11 12:00) and **the iPhone proof is in** (29.11 12:30 and 12:35, both tests arrived;
Funnel and the link are off; `evidence/chunk-1.md`). A tap with Funnel off opened a blank screen → chunk 3 (P31).
