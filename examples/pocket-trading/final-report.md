# pocket-trading — final report (PocketTrading, the phone page for the owner and a few friends)

Written Sun 29.11.2026 13:45 Berlin (07:45 New York) by the PocketTrading coder, chat 2. Brief: `ReviewChat
docs/briefs/pocket-trading.md`; spec `docs/specs/pocket-trading.md` (approved 27.11, mail 011); **mail 021 (the owner's
scope cut S1, 29.11) replaced the spec's chunks 2–5 by one chunk "2-lite"**. Nothing is pushed, nothing is deployed.

## 1. What was built
| chunk | delivers | tests before → after | reviewer |
|---|---|---|---|
| step 1 | the field map and the spec | — | spec PASS 93 (round 3) |
| 1 (`3797507b`) | the service's shell: two apps (public 8008, `/health` 8009), the private links and their one refusal, the bell (subscribe / unsubscribe), the push sender, migration 038, the compose blocks, two CI jobs | 0 → 211 unit, 13 pg | PASS 94 |
| P16 / P17 (`7c29792a`) | a bad phone key is a 422; the bell's start is bounded | 211 → 225, bell 27 | PASS 90 |
| C6, 29.11 | the iPhone proof: "PocketTrading test · 12:30" and "· 12:35" arrived | — | evidence/chunk-1.md |
| **2-lite (`efda7503`)** | today's page and earlier days; one poller and one cached feed; the notifications; offline (mail 021 items 1–5); P14, P18, P20, P21, P23 | unit 225 → 350, pg 13 → 23, bell 27 → 28, page/worker 0 → 10 | round 1 FIX 84 (B1, B2) → round 2 **PASS 94** |
| mails 027–029 (after the close) | a distance counts from the minute shown ("Scan 14:33 · 57 min before open", was 56); "n trading days ago" counts from today (Sun 29.11: Wed 25.11 is 2, was 1); the winners in tabs by run time ("All · 5", "14:33 · 3", "17:50 · 1", "Asked 18:10 · 1"); the deploy's step 0 | unit 350 → 356, page/worker 10 → 13, pg 23, bell 28 | no reviewer round (mails 027, 029); the review chat checks it on the tree |
| mail-031 (`chunk-mail-031.md`) | the narrative's Sunday read (`kind: "sunday"`, FS-3) read like a night read and taken into its own session's box (Mon 30.11 at 09:00 Berlin: "Futures opened firm.", direction "Recovering, but bumpy"); a read kind this version does not know is skipped and named on `/health` (`unknownReadKinds`), never blanking the box | unit 356 → 375, node 41 and pg 23 unchanged | round 1 PASS 93 (M1–M3 fixed before the commit) → round 2 **PASS 96** |
| mail-036 (`chunk-mail-036.md`) | after the iPhone look (P31 passed): the bell offline shows on / off, never "the worker did not install" (B1); the phone's subscription sent at every start, the save keeping a row's first time so no event is cut (B2, mail 037); an install card in a browser tab for friends (B3, mail 038) | unit 375 → 377, node 41 → 60, pg 23 → 26 | round 1 PASS 92 (M1, M3 fixed before the commit; M2 → P48 open) → round 2 **PASS 95** |

Plain words, one example each:
- **The page:** a dark page per private link, close to the board: "Updated 13:33", the bell, the day bar, the brief box
  (grey "Brief not running yet" until market-regime serves its narrative reads, N2), the market state now and its
  changes, the winners, the fall-day list, the notice. Wed 25.11: TSTG entry 85.78, stop 81.54 (−4.9%), target 1 93.15
  (+8.6%), target 2 95.00 (+10.7%), "Hold up to 8 days"; no result lines (mail 021).
- **Earlier days:** ‹ › move by trading day from Mon 2.11 (row C1); each day read once and kept.
- **Notifications:** "Market: Falling now · 16:10 · 40 min after open", "3 winners ready: TSTA, TSTB, TSTC · 15:02 · 28 min
  before open", "New winner: TSTC · 17:50 · 2 h 20 min after open", "Fall-day list: TSTE, TSTF · 15:45 · 15 min after
  open"; more than 10 minutes late → "Late: Market went Falling now at 16:10 · 40 min after open". One per event; a
  restart sends nothing twice; only today's.
- **Load:** ten phones on today make 0 extra reads; the services see one poller (about 6 GETs a minute in the window).
- **Offline:** with no connection the phone shows the last saved day under "Offline — last update 13:33", never blank.

Total diff of the part's code (`git diff --shortstat ac61e580..HEAD` on services/pocket, 038, the two pocket scripts,
compose, the workflow): **81 files, +12,771 −5** (the 5 are chunk 1's compose lines, named in its log).

## 2. Removed (each allowed)
In 2-lite, of chat 1's unreviewed drafts (`fd81de00`) only: the two-lane budget and the scorer routes (mail 021), the
`/regime/days` read (row C1), the late-reading amber (mails 023/024, row C2). One test renamed and changed:
`test_the_service_worker_fetches_nothing…` → `…fetches_only_its_own_scope_and_opens_it` (the worker now keeps the
offline copy, mail 021 item 5). Nothing of chunk 1's behaviour was removed.

## 3. What waits
- **The iPhone look** (mail 025): done 29.11 17:32–17:34 (mail 036): the page through Funnel, and a cold start with
  Funnel off showed the saved day under "Offline — last update 17:32" (P31 closed); its bell words led to chunk
  mail-036. No second look (mail 036).
- **The push** (the owner, GitHub Desktop): CI runs pocket's unit suite, the bell and page node tests, and tests/pg.
- **The review chat's final audit.**
- **Open, later** (fix-list): P39 (`/asks` read each minute after the step ended: load only), P40 (≤ 1 minute after New
  York midnight serves the day before's feed for the new day), P41 (one malformed ask blanks the winners section), P3
  (the skipped words name the one skip path), P5, P19, P22, P24–P28; P6–P12 pre-existing (the VPS move).
- **Rows for files other chats hold** (their uncommitted rows sit in them; the review chat adds these when free):
  - `docs/findings.md`, section pocket-trading:
    `| GAP | The rule book's preflight line is refused by the gate (agent-system §12 vs gate.py:160); this part ran it through a scratchpad runpy runner. | pocket-trading step 1, 27.11 | every coder | open (review chat) |`
    `| BUG | uvicorn writes its access log whenever the uvicorn.access logger has any handler, access_log=False or not: with a token in every path one stray handler prints every link. logsafe.DropAll + RedactTokens close it. | pocket-trading chunk 1, 27.11 | any service with a secret in a path | fixed in pocket-trading chunk 1 (3797507b) |`
    `| NOTE | The App Store's Tailscale installs no tailscale command: the CLI is /Applications/Tailscale.app/Contents/MacOS/Tailscale. | pocket-trading, 29.11 | the deploy's Funnel line | runbook "PocketTrading" |`
    `| BUG | market-regime stores a manual press with slot_at null (check.py); a reader that takes slotAt alone refuses the whole /regime/day answer. Use slotAt or checkedAt, as the regime's own SQL does. | pocket-trading 2-lite review, 29.11 | any reader of /regime/day | fixed in pocket-trading 2-lite (efda7503) |`
  - `docs/dashboard-backlog.md`: `| the PocketTrading links (name, made, last seen, on/off; make / off) | pocket.links via a Mac-only route or script | pocket-trading |`
  - `.env.example`: the ten `POCKET_*` / `POCKET_DEV_*` names (P15; listed in the runbook).
  - `docs/decisions.md` (another chat's rows sit in it uncommitted): `## 2026-11-29 — pocket-trading: the Sunday read is
    a third kind; an unknown kind is skipped` / **Decision (mail 031, the owner's "sure do it too"):** pocket reads N2's
    `kind: "sunday"` like a night read and takes day D's own Sunday read into D's box; the direction comes from the newest
    answered night or Sunday read; ties at one `calledAt`: Sunday, night, day, then the later attempt. A kind pocket does
    not know is skipped, not shown, and named on `/health` (`unknownReadKinds`) until a restart. Example: Mon 30.11 at
    09:00 Berlin the box shows the Sunday read (asked Mon 00:30 Berlin), not Friday's 19:20 night read. **Why:** a new
    kind on N2 must never blank the box, so either deploy can go first. **Supersedes:** spec §4.3's two kinds and its
    "direction from the newest night read". Expected effect: none (no metric). Seen by: the Brief box on a Monday or a
    day after a holiday; `/health` `unknownReadKinds`.
- **Deploy order with narrative FS-3 (mail 031):** pocket with this chunk must be live before FS-3's deploy (FS-3's
  deploy list checks it); N2 serves no `sunday` row until then.

## 4. The deploy — each step one line, one click, at the time the owner picks
**Deployed Sun 29.11.2026, 19:44–19:53 Berlin** (mail 044): migrations 038 and 040 applied, image `b53062c8819b`,
Funnel on 8008, events on from step 9 (`7b38fd4b`); steps 3, 6 and 8 were the owner's.
After the push and the final audit. A quiet time is better (row C4): on a weekend, or before 15:30 Berlin on a session
day, the first start sends none or one "Late:" notification; at 20:00 on a busy day it sends the day's (about six).
0. `mkdir -p ~/tf-backups && docker exec tf-postgres sh -c 'pg_dump -U "$POSTGRES_USER" --schema-only tradingfirm' | gzip > ~/tf-backups/tf-schema-before-pocket-$(date +%Y%m%d-%H%M).sql.gz`
   — the backup before the write (mail 028, S27): a read, the schema of `tradingfirm` to
   `~/tf-backups/tf-schema-before-pocket-<YYYYMMDD-HHMM>.sql.gz`; `ls -la ~/tf-backups` shows it is not empty.
1. `./scripts/migrate.sh` — prod applies 038 only (036 and 037 are recorded already; read 29.11 13:40); the plan is
   printed first.
2. `docker compose --profile pocket build pocket` — the prod image `tradingfirm-pocket`.
3. `bash scripts/pocket_secrets.sh --prod https://<the Funnel address>` — in the owner's own Terminal: `pocket_app` can log
   in, five `POCKET_*` lines into `.env`, nothing printed.
4. `docker compose --profile pocket up -d --no-deps pocket` — starts with events **off**.
5. `curl -s 127.0.0.1:8009/health` — a read: `ok`, `poll.lastAt` this minute, the `n2` line.
6. `docker exec -it tf-pocket python -m links make "Beta"` — in their own Terminal; the link is printed there once.
7. `/Applications/Tailscale.app/Contents/MacOS/Tailscale funnel --bg 8008` — Funnel on for prod (never 8009).
8. On the iPhone: open the link in Safari, Add to Home Screen, open it, tap the bell, Allow.
9. Events on: the one compose line `POCKET_EVENTS_ENABLED: "true"` (the coder commits it on the owner's word), then
   `docker compose --profile pocket up -d --no-deps pocket`.
10. After the first request through Funnel: `docker logs tf-pocket 2>&1 | grep "header names"` — a read (P20).
Back out at any point: `/Applications/Tailscale.app/Contents/MacOS/Tailscale funnel reset`, then
`docker compose --profile pocket stop pocket`. Friends' links: `python -m links make "<name>"`, sent by the owner.

## 5. The owner's answers during the part
A1 (the review chat approves the spec), R6a (late ones still sent, marked "Late:"), R7, R11b (the narrative read, shown
as it is), Q3b (no "cannot judge" on the app), S1 (keep it simple: mail 021), the iPhone proof C6 (passed 29.11), and
their ask in mail 024 (one real-day look before the iPhone look: done, evidence §3).

## 6. Rating
The reviewer's: round 1 84 (two blockers in the Market state section, both fixed), round 2 **94** (no blockers; the 6
points: P41 3, P39 and P40 1, M4/M5 1 — fixed after the round — and the iPhone look not yet done 1). Mail 021 dropped the
seven-field rating and the breakage sets for this chunk.
