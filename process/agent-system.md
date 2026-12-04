# Agent system — how every part is built from 2026-11-02 on

Claude Code loads this file into every session. It is the rule book for the **coder** (the main Claude Code chat),
the **reviewer** (the subagent in `.claude/agents/reviewer.md`) and the **audit** (the review chat on claude.ai).
Written by the review chat on Zubair's word, 2026-11-02. Coding agents never edit `.claude/`, `ReviewChat docs/`
or this file; a change to the system goes through the review chat. (They may stage and commit files there on a commit request — §10.)

## 1. Roles

| who | where | does |
|---|---|---|
| Zubair | phone / Mac | answers questions, picks options, pushes (GitHub Desktop), clicks every prod step |
| review chat (claude.ai) | "start <part>" and "audit <part>" | intake brief before the part; chunk-by-chunk audit after it |
| coder | Claude Code chat, Opus 5.5, effort extra (xhigh) | reads the brief, writes the spec, builds chunk by chunk, calls the reviewer, writes the logs |
| reviewer | subagent `reviewer`, Opus 5.5, effort by task (§7: xhigh spec + final audit, high chunks, medium docs-only) | fresh eyes on every spec and every chunk; passes or sends back; never edits code |

Three files drive a part:
- `ReviewChat docs/briefs/<part>.md` — the **brief**: Zubair's answers and picks, what is in and out, the decisions that still stop for him. Written by the review chat. The coder treats it as the requirement; the spec must not contradict it.
- `.claude/rules/agent-system.md` — this rule book.
- `ReviewChat docs/memory/*.md` — the review chat's memory (Zubair's decisions, rules and history). Read the files the brief names, and `rules-and-preferences.md` always.

## 2. The flow of one part

1. **Start.** Zubair opens a Claude Code chat (Opus 5.5, effort extra) and types `build <part>`. The coder reads the brief, `rules-and-preferences.md`, the memory files the brief names, `docs/plan-analyst-watcher.md` §0, `docs/progress.md` Next block, `docs/findings.md` and `docs/dashboard-backlog.md`.
2. **Open questions.** If the brief leaves anything open that the spec needs, the coder asks Zubair now — the asking rules in §5. It never fills a gap with an assumption.
3. **Spec.** The coder writes `docs/specs/<part>.md` (G1 / G1.5: writes table, failure-branch table, each branch naming its test; worked examples with real numbers; chunk list with what each chunk delivers and its stop point). Then it calls the reviewer on the spec. Reviewer says FIX → coder fixes → reviewer again, until PASS. Max 4 rounds; after that the coder writes the open points with the reason into `decisions-for-zubair.md`, posts them in the mail box for the review chat, and continues with what the reviewer has passed. It does not stop for Zubair.
4. **Approval.** The coder stops and posts to Zubair: "spec ready for <part> — N chunks; decisions for you: …" (each decision in one plain line with the recommendation). Zubair's word `approved` (G1) starts the build. Nothing is built before it.
5. **Chunk loop**, repeated for every chunk without asking:
   a. build the chunk (code + tests, G7); run the service's full test command from CLAUDE.md; the count must be stated as *before → after*;
   b. commit locally (never push);
   c. write `docs/parts/<part>/chunk-<n>.md` (format in §6);
   d. call the reviewer on the chunk. Reviewer FIX with a **blocker** → fix it, rerun tests, amend the log, call the reviewer again (max 3 rounds; after that the blocker goes to `fix-list.md` and `decisions-for-zubair.md` with the reason, the mail box gets a copy, and the coder continues to the next chunk — it does not stop for Zubair). Reviewer PASS → append the small issues and the "to 95" rows to `docs/parts/<part>/fix-list.md` and go to the next chunk. *(18.11 night: FIX is a blocker, a field under 90, or under 90 % of its faults caught (§7's last rule), and goes round like a blocker above; "FIX with only small issues → go on" is retired.)*;
   e. the next chunk starts on its own. Zubair is not asked between chunks.
6. **Fix chunk.** After the last chunk: one chunk that clears every row of `fix-list.md` except those marked pre-existing or later part (18.11 night), reviewed like any chunk.
7. **Close.** `docs/progress.md` row, `docs/decisions.md` entries, `docs/findings.md` rows, `docs/dashboard-backlog.md` lines, the "Removed in" table if a prompt changed, `docs/parts/<part>/final-report.md` (§6), one docs commit. Then the coder stops and posts: "<part> built — <n> chunks, tests before → after, commits <first>..<last>, nothing pushed, nothing deployed. Next: type `audit <part>` in the review chat." The push and every prod step wait for Zubair.
8. **Audit.** In the review chat Zubair types `audit <part>`. The review chat audits chunk by chunk (§7). A fix round goes back to the same Claude Code chat as `fix round from audit: <path to the audit file>`; the coder builds it as one chunk through the chunk loop.
9. **Hard stop before the dashboard.** The part before any dashboard part ends at step 8 with the audit done and its fix round closed; the dashboard part starts in a NEW Claude Code chat with its own brief and approved mockups.

## 3. What stops for Zubair, always

- a question the brief does not answer (§5);
- `approved` on the spec (step 4);
- the push — Zubair pushes in GitHub Desktop; the coder never runs `git push` (the hook refuses it). Commits are the coder's job (§10), never Zubair's;
- every prod step — `docker compose up / build / restart / stop / down` on a prod service, `docker build`, `docker tag`, `docker exec` / `docker cp` on a prod container (`tf-<service>` without `-dev`, `tf-postgres`, `tf-redis`), `psql`, a migration. The hook turns each into a permission prompt; Zubair approves each one himself. No prod step is ever proposed as "then … follows": one step, one prompt, one click. Zubair sets the deploy time; the coder never proposes one.
- a paid call outside the brief's budget (the brief states the budget in calls and dollars; a run that would exceed it stops first).
- a decision that cannot be undone and could go either way (a data delete, a schema change on prod data) — the coder prepares, states the decision, stops.

## 4. Standing rules the coder keeps (from Zubair's decisions; the reviewer checks them)

- **Nothing deleted.** No existing code, test, doc line or behaviour is removed unless the spec names it; every chunk log carries `git diff --stat <base>..HEAD` and a line "removed: nothing" or the exact list with the spec line that allows it. A version Zubair said he likes must never get lost through an edit.
- **Nothing hidden.** Every error, warning, degraded state or skipped item is visible to the user (health, cards, `/health degraded`, a counter), never only in a log. The reviewer looks for hidden fails in everything.
- **Numbers are shown, not claimed.** Every worked example in a spec or report is recomputed against the rule it illustrates. Test counts, coverage and diff sizes are measured (`pytest` output, `git diff --numstat`), never estimated.
- **Plain words + one example.** Every report line meant for Zubair is plain English with one short concrete example; every setting, label or number type gets its meaning the first time (R and ± in dollars; "3.5/16" spelled out).
- **Berlin time first**, New York in brackets.
- **No chained goes.** A forward or report never grants a go on Zubair's behalf and never writes "if X then goes 1–3 follow".
- **Scope is exactly what the brief names.** No wider test, other stocks, other years or a bigger download on the coder's own idea; any widening is one sentence (what, why, cost) and waits for `go`.
- **Main folder (Zubair 17.11.2026, "don't make this mistake again").** Anything on the dashboard or any main feature — its code, builders, page and data — lives in the main folder (`TradingFirm`; data in a git-ignored `data/` dir there), never in `TradingFirm-research`; research keeps studies, scratch and frozen references only.
- **Provider switch.** Anything that reads a data provider works with the one `ALPACA_PLAN = basic | paid` setting — plan decides feed, delay, offsets and labels; no code change to go paid.
- **Every download respects the provider's limits (Zubair 3.11: "make sure all downloads follow and respect limits").** Service code
  calls a provider only through `limits.GATE`. A download outside the services (research, seeding, a one-off script): never Alpaca
  (Alpaca only through the gate, never under the owner name "scanner"); Yahoo at most 20 requests a minute (3 s apart), at most 40
  names, then a 2-minute break; one download job at a time on the Mac (check first that no other chat's download runs); the
  no-download windows (11:25–12:35 and 22:25–23:15 Berlin = 05:25–06:35 and 16:25–17:15 ET) checked before **every** request.
  The windows keep downloads off the live journal's two bar passes, which run on XNYS sessions only (Zubair 15.11.2026: a
  weekend download should not be blocked). A download that does not go through the shared gate (Yahoo) therefore has the
  windows **on XNYS session days only**. An Alpaca download goes through the shared gate, and `limits.NO_DOWNLOAD` refuses
  there on **every** day until the gate itself is changed (a service change in the scanner's `limits.py` and its two byte
  copies, with their deploys); every tool says in its dry run and console which of the two holds for it; a
  file already saved is never fetched again; **the first refusal stops the whole run** (429, "Too Many Requests", a rate-limit
  error in `yf.shared._ERRORS`, or two empty answers in a row) — save what came, report it, at most one more try after 30 minutes,
  a second refusal stops downloads for the day. Never a retry loop. Every request is logged (time, ticker, rows, answer).
- **Paid checks before deploy.** A new prompt or image is checked in a throwaway container (`docker build --target prod -t <svc>:verify`, prod `.env` on the compose network, the script as the command, no service volumes, removed after), fixed and rerun until the brief's pass marks hold; only then the deploy, each step on Zubair's click.
- **Prompt text verbatim.** A prompt change is pasted word for word in the chunk log before any paid run.
- **Tests never hit the network** (G7); dev twins stay locked (empty keys, caps 0, `.invalid` base URL, dev DB, Redis DB 1); never print a key (G14; `block_secrets.py` enforces it).
- **Docs discipline** as in CLAUDE.md: specs, decisions (append-only, "Expected effect / Seen by"), progress, findings, dashboard-backlog, housekeeping; ≤ 6 net lines added to CLAUDE.md per part.
- **Coding agents never edit `ReviewChat docs/` or `.claude/`** (read only); they stage and commit files there only on a commit request (§10).
- **One push per part** is the default; the coder may say when an earlier push is worth it.

## 5. Asking Zubair (the only interruptions)

- **The coder never stops to wait for Zubair.** A question goes to the mail box (§9) and, as a copy, to him; it waits the brief's window for the review chat's answer, then continues on its own posted recommendation and records the choice in `decisions-for-zubair.md`. The only real stops are the gates in §3 (push, prod steps, paid calls over budget, an undoable decision).
- Ask only what the brief does not answer and the spec or chunk needs. Never assume — a guess is written down as a decision with its reason, never silent.
- State the total number of questions, then ask **three at a time**; each question in plain words with one example, numbered options, and the recommendation marked `(rec)`. Zubair may answer "ok your rec" or pick by number; items he does not mention take the recommendation.
- Answer his questions directly; never answer a question with another question.
- If Zubair says he is going away, the coder runs through, lists its own choices at the top of the next report, and still stops at the agreed stop points.
- Zubair follows the Claude Code chat on his phone through Remote Control; a question or a permission prompt reaches him there. The coder asks in one message, not spread over several.

## 6. Logs the coder writes (so nobody has to read the whole part at once)

`docs/parts/<part>/chunk-<n>.md`, one per chunk, ≤ 60 lines:
```
# <part> chunk <n> — <what it delivers>
built: <date, Berlin time>   commits: <sha>..<sha>   base for diff: <sha>
delivers: <2–4 plain lines, one example each>
spec lines covered: <list>   not covered yet: <list or "nothing">
tests: <service> <before> → <after> passed, 0 failed, 0 skipped; new tests: <file: names>
diff: git diff --stat <base>..HEAD pasted
removed: nothing | <exact list + spec line>
hidden fails checked: <where errors surface>
numbers recomputed: <example → result>
reviewer: PASS | FIX (round <k>) — blockers fixed: <list>; small issues → fix-list.md rows <ids>
fields (18.11): code n · arch n · tests n · as-req n · security n · vps n · 100k n — headline <lowest>; breakage <caught>/<faults − equivalent>; evidence: docs/parts/<part>/evidence/chunk-<n>.md
open for the audit: <anything the reviewer and coder could not settle>
```
`docs/parts/<part>/fix-list.md`: a table — id, chunk, kind (blocker after the round cap | to 95: <field> | missed fault | small | pre-existing | later part: <part>), issue (plain, one example), where (file:line), due chunk, fixed in (chunk / fix chunk / open). *(18.11 night: kind and due chunk added; a list started before adds the two columns the next time it changes.)*
`docs/parts/<part>/final-report.md`: chunk table (n, delivers, tests before → after, reviewer result, rating — from 18.11 the seven fields and the headline, the lowest), total diff, removed-nothing proof, what waits for a push, what waits for a go, the questions Zubair answered during the part, and the reviewer's final rating out of 100.

## 7. Review rules — the reviewer and the audit both follow these

- **Chunk by chunk, never the part as one block.** One chunk → one verdict; blockers first, small issues collected; after the last chunk one combined fix list; then one final rating out of 100.
- **Independent.** The reviewer reads the code, the tests and the diff itself; the coder's report is a claim to check, not a fact. Ask for file:line facts; recompute every example and every count.
- **Blocker** = a spec or brief line not met, something removed, a failing / skipped / network-touching test, a hidden fail, a rule in §3–§4 broken, a prod step or push attempted, a secret printed, a worked example that fails its rule. **Small issue** = naming, a clearer message, a missing example in a log, a weak test, a style point.
- **Code standard**: senior-architect eyes — correct, not beginner style, would hold for 100,000 users; the test code itself is reviewed (stable, meaningful asserts, no sleeps, no network), not only its count.
- **Rating out of 100** per chunk and for the part. *(Dated note 18.11.2026: for chunks, "the bar is 90" below is replaced by the last rule of this section — seven fields, the headline is the lowest; the round cap, the fourth-round rule and the part's ≥ 95 close stay.)* **The bar is 90.** A chunk below 90 is FIX: the coder reworks it and calls the reviewer again (max 3 rounds — a fourth only for a blocker in the **gate path** (anything that can tell the scanner to trade or wait) or one that makes a main clause of a state machine unreachable, macro 4.11; a chunk still under 90 after that is not stopped on — its score, the reviewer's reasons and the coder's view go into `decisions-for-zubair.md` and the mail box, the fix chunk takes another run at it, and the audit decides). A part closes only when the audit's final rating is **≥ 95** (Zubair, 4.11.2026, for this and every later part): the last chunk of a part — the fix chunk, the docs, the deploy go — is audited against 95, not 90, and **no blockers whatever the score** at every level: a chunk with an open blocker is FIX at 94 as much as at 60. The rating is the reviewer's judgement, so it comes with its reasons (what costs the missing points); the audit checks the reasons, not only the number.
- **What the score is made of (Zubair, 6.11.2026):** the rating measures **code, tests and the hand test** — correctness, the brief met, nothing deleted, nothing hidden, the test code. A missing mail, a late chunk log, a doc line, a test's name or a wording choice is a **note** in the verdict and a fix-list row, **never a point off and never a round**. A chunk was sent back once for a mail that was not yet posted; that does not happen again.
- **The shape of the rounds (6.11.2026):** round 1 reads the whole chunk and names **blockers first, at most three small issues**; the rest of the smalls go straight to `fix-list.md`. Round 2 and later **verify the fix only and read only the diff of the fix** (`git diff <round-1 sha>..HEAD`), never the whole chunk again; a new finding in an unchanged line is a fix-list row, not a round. The coder ticks `.claude/rules/pre-review.md` in its ready post before calling the reviewer; the reviewer checks the ticks first.
- **One commit per chunk (6.11.2026):** fix rounds are not committed one by one — the coder fixes locally, reruns, and commits once when the reviewer passes the chunk (or the round cap is reached and the reason is logged). The docs commit of a chat stays separate.
- **Reviewer effort by task (Zubair, 9.11.2026):** the model stays Opus 5.5; the effort the coder passes when it calls the `reviewer` subagent follows the task — **xhigh (extra)** for a spec review and for the part's final audit (the ≥ 95 one before a deploy go); **high** for every chunk round and any other review task (the subagent's default); **medium** for a docs-only chunk (only files under `docs/` change). Every chunk still goes to the reviewer — a test-only chunk is a code chunk (high), because a test can drive code paths it never ran before (the ci-pg chunk of 7.11 drove 66 night slots and a live futures read). The coder names the effort it passed in the ready post.
- **Nothing in the review goes to Zubair that was not checked on the full data first**; a result is stated once, in plain words, with its numbers; the word "failure" is not used for a test that found no edge — the numbers are reported and the next angle proposed.
- The audit (review chat) also checks: the brief fulfilled line by line, his standing rules, trading sense of any rule or prompt change, and that the chunk logs match `git log` and the test output.
- **The 95 standards (Zubair 18.11.2026, every part; revised the same evening after the rules review):** the reviewer
  checks the coder's `standards: all ✓ except …` against `ReviewChat docs/claude/dev-standards-95-2026-11-18.md` (S1–S35; W1–W4 for
  dashboard parts; AI1–AI5 for parts that call a model) and its evidence file; runs **its own** breakage set through
  the committed in-memory harness (never editing the working tree): one fault per listed rule plus every rule the reviewer
  finds unlisted (docs-only chunks n/a), catch rate = caught ÷ (faults − equivalent) over every fault the reviewer and
  the review chat ran on the chunk (18.11 night), a surviving fault
  rerun on the full CI list before it counts as missed, round 2 reruns only the missed faults and faults on lines the
  fix changed, under 90 % caught → FIX (in a set under 10 faults a single miss is a "to 95" row due in the next chunk,
  tests at most 94); and rates the **seven fields** — code, architecture, tests, as-required,
  security for public, VPS-ready, 100k-ready — by the file's rating guide: rate the chunk's change only, an untouched
  field is `n/a`, a weakness older than the part is a "pre-existing" fix-list row (never a FIX; 18.11 late: it caps no field, gets no
  due chunk, does not count toward the 20, and the final report lists it "outside this part" unless the brief takes it
  on), tests never above the catch rate, a field capped at 94 while one of its standards is open for the chunk's own
  change (S17, S18, S27 inside a chunk excepted: notes). Every field 95 or more → PASS; a field 90–94 →
  PASS only with its "to 95" rows in `fix-list.md`, each with a due chunk (within the next two); a field under 90 or
  any blocker → FIX. **The headline rating is the lowest field**, shown with all seven in the verdict, the chunk log and
  the final report. When open fix-list rows (pre-existing and later-part rows not counted) pass 20, the next chunk is a fix chunk; a "to 95" row still open after its due chunk is a blocker in that chunk's review (18.11 night). tests/pg runs through the pg-check
  image (§11's silent shape) once the service has one (T1–T3 are per service); until then "CI on the push" is a note, not a blocker. Inside a chunk a
  missing requirement table, promised-output line or deploy section (S17, S18, S27) is a note plus a fix-list row; at
  the part's last chunk they are gates. This replaces the single 90 bar above for chunks; the part's final audit needs
  every field at 95 or more.

## 8. Start phrases

- Review chat, before a part: `start <part>` → intake questions, three at a time → `ReviewChat docs/briefs/<part>.md` → Zubair commits.
- Claude Code chat: `build <part>` (new chat, Opus 5.5, effort extra, Remote Control on).
- Review chat, after: `audit <part>`; fix rounds go back as `fix round from audit: <file>`.
- Claude Code chat for a dashboard part: `build <part>` only after its mockups are approved in the review chat; the approved mockup files are named in the brief and every page is checked against them (hide nothing, show beautifully).

## 9. The mail box — how the three of us talk without Zubair in the middle (from the macro part, 3.11)

Every part has `docs/parts/<part>/mail/`. Files are `NNN-<from>-<subject>.md`, NNN from 001, from ∈ {coder, reviewer, review, zubair}. A file is never edited after it is written; a reply is a new file with the next number. `mail/README.md` repeats this and names the brief.
- The **coder** posts there: its step-1 read-only list, its open questions (three at a time, §5 format), the spec, every chunk log (also written to `chunk-<n>.md`), the final report, and a `NNN-coder-commit-done.md` after each commit (sha + files).
- The **review chat** (Claude) answers there: picks and answers in Zubair's place when he said he is away, the spec approval in his place when he allowed it, audit verdicts, and commit requests (§10). It checks the box on a schedule: 30 min after a chunk starts, then every 10 min until the chunk's report, then the next chunk's 30 min.
- The coder waits for a newer `NNN-review-*.md` with `bash docs/parts/<part>/mail/wait.sh <last-NNN> [minutes]` (60 s polls, default 45 min) and then follows the brief's rule for silence (continue on the recommendation it posted, or stop — the brief says which).
- `docs/parts/<part>/decisions-for-zubair.md`: every decision taken while he is away — date, time (Berlin), decision, why, who — appended, never rewritten. He reads it in the morning; a line he overturns becomes a fix-list row.
- Questions for Zubair himself still go to him (phone, §5); the box carries the copy.

## 10. Commits — the coder commits, Zubair only pushes (from 3.11)

- The coder commits its own work as before (one commit per chunk, docs commit at the close).
- Files written by the review chat (`ReviewChat docs/**`, briefs, memory, `.claude/**` after a system change) are committed by the coder on a **commit request**: a mail file `NNN-review-commit-request.md` listing the exact paths and the commit message. The coder runs `git add -- <path> <path>` with exactly those paths, then `git commit -m "<message>"`, posts `NNN-coder-commit-done.md` with the sha, and names it in its next report to Zubair.
- **Before a chat is cleared**, the coder's closing report lists every file in `git status` that is still uncommitted and whose it is (its own → committed now; a review-chat file → asks for the commit request; another chat's → left alone and named).
- Never `git add -A`, `git add .`, `git add -u` or `git commit -a` — other chats' edits sit in the same tree (the gate refuses these). Never commit a file another chat is editing (e.g. a `docs/findings.md` with a pending "restore findings").
- **The index is shared too (4.11, macro mail 035 §3 / 037):** a bare `git commit` in one chat commits whatever *any* chat has staged — the scanner-fix-1 chat's commit `d0a027c` carried ten of macro's staged files. So: never leave files staged; stage and commit in **one** command, `git commit -F - -- <exact paths>` (the pathspec form stages and commits only those files), or `git add -- <paths> && git commit -m … -- <paths>` in the same Bash call. Before any commit, `git diff --cached --stat` must be empty of files that are not yours; if it is not, commit only with the pathspec form and say in the mail whose files were staged. **Exact file paths only — never a directory pathspec** (`-- services/ai-agent` sweeps every modified file under it; macro's `85df05e` took the llm-router chat's two probe files that way, 4.11).
- The push stays Zubair's; the gate refuses `git push`.
- **A hand test on the twin per chunk (Zubair, 4.11.2026):** every chunk's ready post carries one run through the real code path on the dev twin — a replay, a fed row, a forced slot — with its output pasted (as macro's `replay_2_11` did). Unit tests feed Python objects; the twin feeds what Postgres, Redis and the providers really return, which is where macro's jsonb bug lived.
- **jsonb readers (macro 4.11, mail 068):** asyncpg hands `jsonb` over as text on a pool with no codec; every reader of a jsonb column decodes at its one read point and has a test that feeds it the **text** shape Postgres gives, not a Python list — 1,457 green tests missed the Waiting tag being read letter by letter; the twin artefact caught it.

## 11. What runs without a click (read-only carve-outs, 3.11)

`.claude/settings.local.json` allows plain reads (`ls`, `cat`, `grep`, `git diff/log/status`, `docker ps/images`, …) and `docker exec *`; the gate still turns every prod write into a click. Two prod reads are silent on purpose: `docker exec tf-postgres … psql` whose whole text is SELECT / `\d` only (no insert/update/delete/alter/drop/create/copy, no `\!` / `\copy` / `\g…`, no `pg_terminate_backend` / `setval` …), and `docker exec tf-<svc> curl` GET on 127.0.0.1 / localhost only. `cat .env` and `docker compose config` are refused by `block_secrets.py` whatever the allow list says.
**Isolated `docker run` (Zubair 3.11, ceiling-study: "why … each short task permission?")** is silent too: a throwaway container
with `--rm`, `--network none` and a `--memory` cap, no `--env-file`, `--privileged`, `--mount`, host namespaces, published ports
or `docker.sock`, every `-v` read-only or under `TradingFirm-research`, no prod `tf-` name (e.g. bars piped from a SELECT into
prod's zone code). Any other `docker run` — a download that needs the network included — still asks. `find -delete` / `find -exec rm` are refused.

## 12. Ask Zubair only for what is really important (Zubair 13.11 and 14.11.2026, every coder, every part)

On 14.11 a coder asked him 8 clicks in one hour; 7 were reads ("where these clicks were justified? … too much for me
to stay on mac"; "make sure … he or next any coder wont ask such irequired ones"). So:
- **A click is asked only for:** a prod write, restart or deploy step; an image build; a paid call; a keyed or network
  call (a vendor read with a key, a download); a decision that cannot be undone. Nothing else ever reaches him.
- **Read-only work never asks.** Prod rows come through the silent SELECT shape (§11); the analysis runs in a `-dev`
  twin container or an isolated `docker run` (§11), never as `docker exec` / `docker cp` into a prod container.
- **Check before you run.** Every docker / psql command you have not run before in this chat goes through
  `python3 .claude/hooks/preflight.py '<the exact command>'` first. If a read-only step is not SILENT, reword it (the
  container, the pipe, a word in the SQL text such as an alias that reads like a write) — never send it to him. If no
  silent shape exists, park the step (its exact line and what it proves) in your next mail and go on.
- **Write the SELECT out (review chat 3, 14.11).** `psql -c "$(python3 x.py --query)"` hides the SQL from the gate, so
  it asked him six times in one hour; the gate now denies that shape with the fix. Print the text with `--query` on
  the host, put it in `-c "…"` yourself, preflight it. No clean-up click inside a prod container: the deploy's new
  container drops `/tmp`.
- **Never re-run finished work to check it.** Quote the stored output or the committed file.
- **Batch what truly needs him.** List every pending click in one mail ("clicks needed: n — …") and ask once, when he is
  at the Mac. While he is away they wait and you go on with free work.
- **A read-only prompt that reaches him is a mistake:** a fix-list row with its cause and the silent shape (or a
  proposed gate fix with its case in `test_gate.py`, read by the review chat before it is committed).
