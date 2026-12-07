# TradingFirm — Case Study

Zubair Iqbal · as of 4 Dec 2026

## Summary

In three months, September to early December 2026, I led the build of a production market-analysis platform in a stack and a domain that were both new to me, by directing AI coding agents under an engineering process I designed. It runs daily in a private production environment, and a small private group, 5+ people, uses it every day.

- **Control:** AI agents wrote the code. I defined the product, approved every spec, and made every push and every production step myself.
- **Proof:** in one feature the reviewer planted 38 faults and the tests caught 37, after a first round at 20 of 28 was sent back. That feature went from the first line of its spec to reviewed code in three days. The [trail is public](../examples/pocket-trading/).
- **Scale:** six backend services, a 24-page dashboard and 2,375 commits between September and 3 Dec 2026, on top of a one-day prototype from July.
- **Quality:** about 10,400 Python test functions and 1,290 web test cases, run by CI on every push.
- **AI cost:** the coding agents ran on one standard AI subscription, with no API-scale coding bill. The product's own LLM calls are metered separately, per call, with daily caps.

## The problem

My background is Unity and C#. This project needed Python, FastAPI, Postgres, Redis, a Next.js front end, live market data from six vendors and paid LLM calls. Writing it by hand was not realistic in the time I had.

AI agents can write that code quickly, but left alone they report work as done when it is not, delete things quietly and spend money on live APIs. The real problem was control: how to get production-grade software from AI agents without trusting their word.

## Architecture

![Architecture](architecture.svg)

Services talk only over HTTP and Redis pub/sub and never write into each other's tables. Vendors are reached through one adapter per service, so switching a data plan or an LLM provider is a config change. The LLM never supplies a number: every price level, risk figure and position size is computed in code, and the model's answer is rejected whole if it breaks the contract.

## Process

Every feature goes through the same six steps, written down in a [rule book](../process/agent-system.md) the agents load at the start of each session.

1. **Brief.** A review chat interviews me and writes the requirement: what is in, what is out, the budget for paid calls.
2. **Spec.** The coding agent writes a spec before touching code. Each failure branch is listed with the name of the test that proves it. The independent reviewer agent must pass the spec before it reaches me.
3. **My approval.** Nothing is built until I approve the spec.
4. **Coder agent.** The coder builds in small chunks: code with tests, one commit, a short log with test counts before and after.
5. **Reviewer agent.** A separate [reviewer agent](../process/reviewer-agent.md), with read-only tools and no view of the coder's chat, passes or sends back every spec and every chunk. When the feature is finished, an audit pass checks it against the brief, line by line.
6. **Human gate.** A hook turns every production step into a prompt that only I can approve. The agents cannot push, deploy, run a migration or print a secret.

The agents never trust each other's reports. The reviewer recomputes every number and reads the diff itself.

**No context is carried in a chat.** The state of the work lives in the repository: the brief, the spec, the chunk logs, the decision log and the progress table. A new agent in a new chat starts with one line, `build <part>`, reads those files and continues where the last one stopped. Chats stay short, so less of the subscription is spent re-reading old conversation, and no work is lost when a session ends.

## Testing and quality gates

A chunk passes only when its tests would actually catch a broken rule, not when the test count goes up.

- **CI on every push and pull request.** It fails on any failed or skipped test. Tests never touch the network; every vendor and the LLM are mocked.
- **Fault injection.** The reviewer breaks each rule on purpose and checks that a test fails. Under 90 % of faults caught sends the chunk back.
- **Seven rated fields.** Code, architecture, tests, requirements met, security, server readiness and scale. A chunk goes back on a blocker or a field under 90. A field from 90 to 94 passes only with a dated fix row. A feature closes only when every field reaches 95 out of 100.
- **Real database tests.** SQL rules run on a throwaway Postgres, never only on a Python stand-in.
- **A hand test on the twin.** Each chunk includes one real run through the dev twin, with its output pasted into the log.
- **Safe deploys.** New images are checked in a throwaway container first, and each deploy keeps a rollback tag.

## Problems found and fixed

Each problem below became a written rule, so the same mistake cannot pass review twice.

| What went wrong | What changed |
| --- | --- |
| An AI agent reported wrong test counts in three completion reports | Counts are measured from test output and recomputed by the reviewer, never taken from a report |
| Tests with hard-coded dates would have failed once the real date passed them | Clock injection, verified with simulated runs through September 2027 |
| A database JSON column was read as text, one letter at a time; 1,457 passing unit tests missed it | Every chunk needs a real run on the dev twin, and JSON readers are tested with the exact shape Postgres returns |
| Two agent sessions shared one git staging area, and one commit carried ten of the other's files | Commits name exact file paths only; the hook refuses broad adds |
| Scheduled jobs stalled when the host machine slept | All loops wait on wall-clock time in steps of 60 seconds or less |
| A measurement container grew to 5.8 GB beside production | Every throwaway container starts with a 2 GB memory cap |
| 448 unused Docker volumes held 138.6 GB of disk | Containers start self-removing, and each session ends by reporting the unused-volume count |
| The planned LLM cost per batch was $0.030; measured cost was $0.039 | Every paid call is a ledger row with daily caps; prompt caching cut a verdict call from $0.0190 to $0.0142 |

## Numbers

| Measure | Value on 3 Dec 2026 |
| --- | --- |
| Build time | September to 3 Dec 2026, after a one-day prototype on 17 Jul |
| AI coding subscription | one standard AI subscription for the three months |
| Commits | 2,375 in the three months, 1,556 of them in November |
| Application code | about 127,000 lines of Python and 59,000 lines of web code |
| Test code | about 254,000 lines; 10,400 Python test functions in 516 files; 1,290 web test cases |
| Database migrations | 39, all re-runnable |
| Written specs | 70 |
| Logged decisions | about 250, append-only, each with its expected effect |
| Dashboard pages | 24 |

Counts are taken from the source tree, not from a CI report.

## What this shows

I can take a system from idea to daily production in a stack I had not used before, with AI agents doing the typing, an engineering process keeping them honest and the AI bill known in advance. The same method applies to any project where the hard part is control: clear requirements, small reviewed steps, measured results and a human decision at every point that costs money or cannot be undone.

The source is private. I can walk through the code, the rule book and the review logs on a call.
