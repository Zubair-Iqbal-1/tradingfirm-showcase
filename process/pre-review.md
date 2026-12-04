# Pre-review checklist — the coder ticks it BEFORE calling the reviewer (Zubair, 6.11.2026)

Why: the blockers of 5.–6.11 all belonged to a few families, and the reviewer kept finding the same families round
after round. The coder checks them itself first; the reviewer reads the ticks first and verifies them. A round spent on
wording, a test rename or a missing doc line is waste — those go to the fix list, never to a round.

Tick every line in the chunk's ready post (`pre-review: 1 ✓ 2 ✓ …`); an unticked line says why.

1. **A failed read decides nothing.** Every read on a path that writes a day, a state or a gate goes through the watcher
   (`store.watch_reads` or the service's equivalent); on failure the tick says so and writes nothing. No `None`/`[]`
   default is ever read as "there is nothing" where a write follows. (macro 5.–6.11: three blockers)
2. **Nothing is timed by the clock.** A window, a hold, a retry is derived from stored rows (the call's minute, the fire's
   minute), so a restart finds the same state. `now` is never the start of anything stored. (macro N3 round 1)
3. **Two loops, one row.** If another loop or process reads an end time, a flag or a gate from a row, the stored value is
   the **latest** it could ever be (`maxEnd`), never the current guess — a second reader must not release what the first
   is still deciding. (macro item 4 round 2)
4. **A wait never becomes a run.** Any change to the scanner's block, the gate or the ladder is checked both ways: the
   old wait paths still wait; a held/false-alarm day cannot latch a ring. One test per direction.
5. **Hand test on the twin, pasted.** One real row through the real code path (replay, fed headline, forced slot), rows
   written and removed, output in the post. Unit tests alone do not close a chunk.
6. **Numbers recomputed.** Every worked example, count, percent and $ in the post is recomputed from its inputs and the
   arithmetic is shown once (`(683.38 − 690.53) / 690.53 = −1.035 %`).
7. **Nothing deleted.** `git diff --stat <base>..HEAD` in the log; removed lines listed with the brief line that allows
   each; a renamed test is named as a rename.
8. **Tests on the exact CI list**, before → after, 0 failed, 0 skipped; pg tests that cannot run on the Mac are named as
   "CI on the push". The test code itself is read once for sleeps, network, weak asserts.
9. **Nothing hidden.** Every new failure path is an event (named kind, level) and a line a human reads; `/health` or the
   row says it where the brief asks.
10. **Provider and plan.** Any vendor call goes through the service's adapter; any limit, delay or age bound comes from
    the one plan table (`ALPACA_PLAN`), never a number in a feature; downloads stay inside the provider's limits.
11. **The post itself:** chunk log written, the mail numbered, the decisions rows for Zubair's words, prompt text
    verbatim if a prompt changed. **Missing here is a note for the reviewer, never a score cut** (rule 7 of agent-system §7).
12. **No day graded without its price path (Zubair 11.11, all testing):** every graded day carries gap, open → low (time),
    prior close → low, low → close, open → close on its row; flat by open → close is never called calm; no verdict from one
    yardstick.
13. **Every download paces itself below the shared limit (Zubair 12.11, ALL tools, coders and agents, every vendor):**
    a bulk or one-off download never uses more than **60 % of the vendor's shared window** — Alpaca: **≤ 90 requests a
    minute** of the gate's 150, leaving ≥ 60 for the live services — read from **one** shared setting, printed in the dry run
    and the console, with a test that a run never exceeds it. A download must never stop on "gate busy" or a rate refusal
    caused by its own speed, and must never slow the live services.
14. **No click for a read (Zubair 14.11, every coder):** this chunk asked Zubair only for a prod write, an image, a paid,
    keyed or network call (agent-system §12); every new docker / psql shape was checked with `preflight.py` first; no
    finished work was re-run to check it; the clicks it needs are listed once in the post.
15. **Docker clean-up (Zubair 17.11, every coder):** start every throwaway container with `--rm`; remove one by hand
    only with `docker rm -fv <name>`. Never use `-v` with `compose down` on the live stack. Every chat's closing mail
    prints the output of: `docker volume ls -qf dangling=true | wc -l` (17.11: 448 unused unnamed volumes held 138.6 GB).
16. **The 95 standards (Zubair 18.11, every coder, every part; revised the same evening after the rules review):**
    the ready post says `standards: all ✓ except …` for S1–S35 of `ReviewChat docs/claude/dev-standards-95-2026-11-18.md`
    (e.g. `except S12 n/a (no SQL), S31 n/a (no cache, job or big read)`), plus W1–W4 in a dashboard part and AI1–AI5
    in a part that calls a model; every ✓ names its test or file:line in `docs/parts/<part>/evidence/chunk-<n>.md`;
    the requirement table lives in `docs/parts/<part>/requirements.md`; the post carries the coder's own rating of the
    seven fields (`n/a` where the chunk does not touch one) and a due chunk for every "to 95" row (18.11 late: none for a
    pre-existing row, older than the part). tests/pg runs
    through the service's pg-check image once it has one; until then "CI on the push" (item 8) stays allowed, said in the post.
