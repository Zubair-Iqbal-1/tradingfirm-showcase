# TradingFirm — showcase

### AI coding agents say "done" when it isn't. I designed the process that catches them, and used it to deliver a six-service production platform in three months.

AI agents wrote the code. I defined the product, approved every spec, and made every push and every production step myself. It runs every trading day, and a small private group uses it daily.

> "I check it on my phone every trading day. It explains what the market is doing in plain words, and I understand the market better than I did before."
>
> — Alexander, CEO of a clothing brand, one of the platform's daily users

![The six steps every feature goes through: brief, spec, my approval, coder agent, reviewer agent, human gate](media/process.gif)

<table>
<tr>
<td align="center" valign="top" width="50%"><h3>37 of 38</h3>planted faults caught by the tests in one feature. The first round caught 20 of 28 and was sent back.</td>
<td align="center" valign="top" width="50%"><h3>25 %</h3>lower cost per AI verdict call, after measuring every call and adding prompt caching</td>
</tr>
<tr>
<td align="center" valign="top" width="50%"><h3>3 days</h3>from the first line of the spec to reviewed, tested code for one feature</td>
<td align="center" valign="top" width="50%"><h3>8</h3>real failures found during the build, each one now a written rule</td>
</tr>
</table>

**[Try to get a command past the gate](https://zubair-iqbal-1.github.io/tradingfirm-showcase/demo/)** · **[Watch the walkthrough (1.5 min)](https://zubair-iqbal-1.github.io/tradingfirm-showcase/)** · **[Read the case study](docs/case-study.md)** · **[Follow one feature from spec to reviewed code](examples/pocket-trading/)**

> This is the public showcase of a private project. The full source stays private; I am happy to walk through it on a call.

| You are | Start here | Time |
| --- | --- | --- |
| A recruiter | [In 60 seconds](#in-60-seconds) | 1 min |
| A CEO or a client | [What this means for your project](#what-this-means-for-your-project) | 2 min |
| An engineer | [Check it yourself](#check-it-yourself) | 5 min |
| A QA or test lead | [How it is tested](#how-it-is-tested) | 2 min |

## In 60 seconds

- **Who.** Zubair Iqbal, software engineer in Berlin, 5+ years shipping software: Unity and C#, real-time multiplayer on a live mobile title, and founder of a small software studio where I led 4–5 engineers and designers on client web and mobile projects.
- **What.** TradingFirm is a market-analysis platform for US stocks: six backend services, a 24-page dashboard, and LLM analysis in which every number is computed in code. It is in production and runs every trading day. A small private group, 5+ people, uses it daily, mostly through the phone view.
- **My role.** Product owner and project lead. I directed AI coding agents under an engineering process I designed, in a stack that was new to me (Python, FastAPI, Postgres, Redis, Next.js).
- **Looking for.** AI delivery lead, technical project manager (AI) or AI solutions roles. Berlin on site or hybrid, or remote.
- **Contact.** [LinkedIn](https://www.linkedin.com/in/zubair-iqbal-00013354)

## What this means for your project

The method is not tied to trading. It fits any project where the hard part is control.

| You want | How this process gives it |
| --- | --- |
| AI speed without AI risk | The agents cannot push, deploy, run a migration or make a paid call. A tested hook turns each of those into a prompt that only a person can approve. |
| A known AI bill | Every paid AI call is a ledger row under a daily cap (LLM cost observability). Measuring showed that a batch cost $0.039 against a planned $0.030; prompt caching then cut the cost of a verdict call by 25 %. The coding agents ran on one standard AI subscription, with no API-scale coding bill. |
| Work you can check | Each feature has a written spec, a build log with test counts and an independent review. Nothing rests on an agent saying "done". |
| No lock-in | Each vendor sits behind one adapter, so changing a data plan or an LLM provider is a setting, not a rewrite. |
| Work that survives a handover | All state lives in the repository. A new agent, or a new engineer, continues from one line: `build <part>`. |
| Pace | The phone view went from the first line of its spec to reviewed code with 350 unit tests in three days (27–29 Nov 2026). |

**What you can hire me for.**

- **A build, delivered this way.** You bring the product idea; I run the brief, the specs, the agents and the gates, and you approve what ships.
- **This process, set up in your team's repository.** The rule book, the reviewer agent and the guard-rail hooks, fitted to your stack and your approval rules.

Message me on [LinkedIn](https://www.linkedin.com/in/zubair-iqbal-00013354).

## What the process caught

Each problem below became a written rule, so the same mistake cannot pass review twice.

| What went wrong | What changed |
| --- | --- |
| An AI agent reported wrong test counts in three completion reports | Counts are measured from test output and recomputed by the reviewer, never taken from a report |
| A database JSON column was read as text, one letter at a time; 1,457 passing unit tests missed it | Every chunk needs a real run on the dev twin (an isolated staging copy), and JSON readers are tested with the exact shape Postgres returns |
| Two agent sessions shared one git staging area, and one commit carried ten of the other's files | Commits name exact file paths only; the hook refuses broad adds |
| Tests with hard-coded dates would have failed once the real date passed them | Clock injection, verified with simulated runs through September 2027 |
| The planned LLM cost per batch was $0.030; the measured cost was $0.039 | Every paid call is a ledger row with daily caps; prompt caching cut a verdict call from $0.0190 to $0.0142 |

All eight are in the [case study](docs/case-study.md#problems-found-and-fixed).

## How every feature is built

Every feature goes through six steps in a spec-driven, multi-agent workflow: a coder agent and an independent reviewer agent.

1. **Brief.** A review chat interviews me and writes down what is in, what is out, and the budget for paid calls.
2. **Spec.** The coder agent writes a spec before any code. Each failure case names the test that proves it, and an independent reviewer agent must pass the spec.
3. **My approval.** Nothing is built before it.
4. **Coder agent.** It builds in small chunks: code, tests, one commit, and a log with test counts before and after.
5. **Reviewer agent.** It has read-only tools and no view of the coder's chat. It recomputes every number, plants faults (fault injection, also called mutation testing) to prove that the tests catch them, and rates seven fields.
6. **Human gate (human-in-the-loop approval).** A hook turns every push, deploy, migration and paid call into a prompt that only I can approve.

**How a chunk passes.** A blocker, a field under 90, or under 90 % of the planted faults caught sends the chunk back. A field from 90 to 94 passes only with a dated fix row. A feature closes when every field is at 95 or more. That is why the example trail shows passes at 93 and 94, with fixes still owed.

All state lives in the repository, so any new agent in a new chat continues from one line: `build <part>`.

The actual rule files the agents load are in [`process/`](process/):

- [`agent-system.md`](process/agent-system.md): roles, the flow of one feature, what always stops for a human
- [`pre-review.md`](process/pre-review.md): the checklist a coder ticks before calling the reviewer
- [`reviewer-agent.md`](process/reviewer-agent.md): the reviewer's instructions
- [`examples/spec-ci-coverage.md`](examples/spec-ci-coverage.md): one real spec, as approved
- [`examples/pocket-trading/`](examples/pocket-trading/): one feature followed from spec to reviewed code

## Built, tested, deployed, secured, maintained

| | |
| --- | --- |
| **Built** | Python 3.12, FastAPI, Postgres 16, Redis 7 and a Next.js front end. Six backend services, one schema per service; they talk only over HTTP and Redis pub/sub. |
| <a id="how-it-is-tested"></a>**Tested** | About 10,400 Python test functions and 1,290 web test cases. CI fails on any failed or skipped test. Fault injection: under 90 % of planted faults caught sends a chunk back. SQL rules run on a throwaway Postgres. Each chunk includes one real run on the dev twin. |
| **Deployed** | Docker Compose. New images are checked in a throwaway container first, and each deploy keeps a rollback tag. 39 database migrations, all re-runnable. A person approves every deploy and every migration. |
| **Secured** | The agents cannot push, deploy, run a migration or print a secret; the hooks that enforce it are tested by 168 gate cases and 16 secret-blocking cases. Dev twins run with empty keys and zero paid-call caps. |
| **Maintained** | A scheduled pipeline stores a reason for every skipped step. A nightly job reports on its own run. Every data provider is kept under its limit. Every paid LLM call is a ledger row under daily caps. About 250 decisions logged, append-only. A new agent or engineer continues from one line: `build <part>`. |

## Decisions I made, and why

| Decision | Why |
| --- | --- |
| The LLM never supplies a number. Price levels, risk figures and position sizes are computed in code, and an answer that breaks the contract is rejected whole (LLM guardrails: structured-output validation). | A wrong number from a model looks exactly like a right one. |
| Every service has a locked dev twin: empty keys, zero paid-call caps, its own database. | Tests and agents can never reach production or a paid API, even by mistake. |
| The reviewer agent is read-only and cannot see the coder's chat. | It has to judge the diff and the test output, not the coder's account of them. Three wrong completion reports showed why. |
| All state lives in the repository, none in a chat. | Chats stay short and cheap, a session can end at any moment, and any agent or engineer can pick the work up. |
| Services talk only over HTTP and Redis pub/sub, with one schema per service. | One service can change or fail without another's data being touched. |
| Each vendor sits behind one adapter. | A data plan or an LLM provider can be changed by a setting. |
| Every step that costs money or cannot be undone waits for a person. | Agents are fast at work that can be redone. The steps that cannot be redone are few enough for me to own every one. |

## Limits, stated plainly

- **A small private group, not the public.** I and a few friends, 5+ people, use it every day to follow the market. It has not been opened to outside users.
- **I did not hand-write this code.** I own the product, the architecture decisions, the process and every approval, and I can walk through any service at that level.
- **The hooks are a guard, not a sandbox.** A script file that deploys from inside gets past them; [`hooks/README.md`](hooks/README.md) says so.
- **This repository's CI runs the unit and front-end tests.** The Postgres tests are included as code. They need the project's own two-database setup and are not run here.
- **No trading results are shown, by choice.** This is an engineering showcase, not investment advice.

## Architecture

![Architecture](docs/architecture.svg)

Services talk only over HTTP and Redis pub/sub. Every service has a locked dev twin with empty keys, zero paid-call caps and its own database, so tests can never reach production or a paid API.

## Screens

| | |
| --- | --- |
| ![Chain](screenshots/08-chain-today.jpg) A scheduled pipeline: what ran, when, and why a step was skipped | ![Providers](screenshots/09-data-providers.jpg) Every data provider kept under its limit, every refusal counted |
| ![Live checks](screenshots/10-live-checks.jpg) Two services compute the same plan and must agree | ![Stock checks](screenshots/11-stock-checks.jpg) Each decision lists its checks in plain words |
| ![Scorer](screenshots/06-scorer-health.jpg) A nightly job that reports on its own run | ![Nights](screenshots/12-scorer-nights.jpg) Every night logged, a late one marked late |
| ![Spend](screenshots/07-llm-spend.jpg) LLM spend and daily caps, per call | ![Chain day](screenshots/03-chain-of-the-day.jpg) Every automatic step with its stored reason |

## Check it yourself

[![tests](https://github.com/Zubair-Iqbal-1/tradingfirm-showcase/actions/workflows/tests.yml/badge.svg)](https://github.com/Zubair-Iqbal-1/tradingfirm-showcase/actions/workflows/tests.yml)

- [`services/pocket`](services/pocket): one full service, the phone view. Its 377 unit tests and 60 front-end tests run offline in CI on every push, and a skipped test fails the run.
- [`hooks/`](hooks): the guard-rail hooks (Claude Code hooks) that keep the coding agents away from secrets and production, with their own tests: 168 gate cases and 16 secret-blocking cases.
- [`examples/pocket-trading/`](examples/pocket-trading/): the same feature's paper trail. The spec went FIX 84, FIX 90, then PASS 93, and one chunk was rejected with two blockers before it passed.

The hook tests need only Python:

```bash
python3 hooks/test_gate.py
python3 hooks/test_block_secrets.py
```

## The whole project in numbers

| | |
| --- | --- |
| Build time | September to December 2026, after a one-day prototype in July |
| Backend | 6 services: Python 3.12, FastAPI, Postgres 16, Redis 7, Docker Compose |
| Front end | Next.js dashboard, 24 pages |
| Users | 5+ people daily, a private group |
| Tests | about 10,400 Python test functions and 1,290 web test cases, CI on every push |
| Written specs | 70 |
| Logged decisions | about 250, append-only |
| AI coding cost | one standard AI subscription, no API-scale coding bill |

Counts are taken from the source tree on 3 Dec 2026, not from a CI report.

## Contact

Zubair Iqbal, Berlin · [LinkedIn](https://www.linkedin.com/in/zubair-iqbal-00013354)

Copyright 2026 Zubair Iqbal. All rights reserved. The files here are for review only.
