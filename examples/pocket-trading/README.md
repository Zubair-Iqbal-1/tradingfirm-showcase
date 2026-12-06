# pocket-trading: one feature from spec to reviewed code

These are the real planning and review files behind [`services/pocket`](../../services/pocket), the phone view of
TradingFirm. They show the process in [`process/agent-system.md`](../../process/agent-system.md) on one feature,
written 27–29 Nov 2026. Names, link names, host names and tickers were replaced (tickers are `TSTA` … `TSTI`).
Nothing else was changed.

## Reading order

1. [`spec.md`](spec.md): the approved spec. It covers every route, limit, failure branch and test name. It also
   records the three review rounds (FIX 84, FIX 90, then PASS 93) and the two questions the review chat decided.
2. [`chunk-1.md`](chunk-1.md): the first build log, for the service's shell. It lists the faults the reviewer
   injected, how many of them the tests caught, and the seven field ratings.
3. [`chunk-2-lite.md`](chunk-2-lite.md): the second build log, after the owner cut the scope. The reviewer
   rejected round 1 with two blockers, and the fix passed round 2.
4. [`fix-list.md`](fix-list.md): every issue the reviewers raised, with its kind, its place in the code, and
   where it was fixed or why it is still open.
5. [`requirements.md`](requirements.md): each requirement traced to a file, a test and a state (met, half or
   missed).
6. [`final-report.md`](final-report.md): what was built, what was removed, what waits, and the deploy steps.

## Test counts and ratings

| Step | Unit tests | Postgres tests | Browser tests (node) | Reviewer |
| --- | --- | --- | --- | --- |
| Spec | — | — | — | FIX 84 → FIX 90 → PASS 93 |
| Chunk 1 | 0 → 211 | 0 → 13 | — | FIX (20 of 28 faults caught, 71 %) → PASS 94 |
| Fix round P16 / P17 | 211 → 225 | 13 | bell 0 → 27 | FIX 86 → PASS 90 |
| Chunk 2-lite | 225 → 350 | 13 → 23 | bell 27 → 28, page 0 → 10 | **FIX 84 → PASS 94** |
| Later small chunks | 350 → 377 | 23 → 26 | 38 → 60 | no round (mails 027–029); PASS 96; PASS 95 |

A pass under 95 carries dated fix rows; a feature closes only when every field is at 95 or more ([`process/agent-system.md`](../../process/agent-system.md), §7).

Chunk 1's seven fields were code 94, architecture 95, tests 95, as-required 94, security 94, VPS-ready 95 and
100k-ready 95. In round 2 of chunk 1 the tests caught 37 of the reviewer's 38 injected faults. In chunk 2-lite,
round 1 found two blockers: a manual check with no slot time blanked two sessions' market state, and no state was
shown between New York midnight and the first premarket check. Both were fixed with tests, and round 2 passed at 94.
The final counts, 377 unit and 60 node tests, are the ones this repository's CI runs.

**Left out:** the mail folder between the agents, the owner's decisions file, the handover note, the design mockups and the
evidence screenshots are not included. The files above sometimes name them.
