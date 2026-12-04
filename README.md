# TradingFirm — showcase

A production market-analysis platform, built in three months by directing AI coding agents under an engineering process I designed.

> This is the public showcase of a private project. The full source stays private; I am happy to walk through it on a call.

![Dashboard](screenshots/01-dashboard.jpg)

## At a glance

| | |
| --- | --- |
| Build time | September to December 2026 |
| Backend | 6 services: Python 3.12, FastAPI, Postgres 16, Redis 7, Docker Compose |
| Front end | Next.js dashboard, 24 pages |
| Tests | about 10,400 Python test functions and 1,290 web test cases, CI on every push |
| AI coding cost | $400 on a standard Claude subscription |
| My role | Product owner and project lead. AI agents wrote the code; I approved every spec and made every push and production step |

Read the full story in the [case study](docs/case-study.md), or watch the [55-second walkthrough](media/TradingFirm_walkthrough.mp4).

## Architecture

![Architecture](docs/architecture.svg)

Services talk only over HTTP and Redis pub/sub. Every service has a locked dev twin with empty keys, zero paid-call caps and its own database, so tests can never reach production or a paid API.

## How it was built

The interesting part of this project is the process, not the product.

1. A written **brief** per feature, then a **spec** that names the test for every failure branch.
2. A **coder agent** builds in small chunks, each with tests and a log.
3. An **independent reviewer agent** with read-only tools checks every spec and every chunk, injects faults to prove the tests catch them, and rates seven fields against a bar of 95.
4. A **human gate**: a hook turns every push, deploy, migration and paid call into a prompt only I can approve.
5. All state lives in the repository, so any new agent in a new chat continues from one line: `build <part>`.

The actual rule files the agents load are in [`process/`](process/):

- [`agent-system.md`](process/agent-system.md): roles, the flow of one feature, what always stops for a human
- [`pre-review.md`](process/pre-review.md): the checklist a coder ticks before calling the reviewer
- [`reviewer-agent.md`](process/reviewer-agent.md): the reviewer's instructions
- [`examples/spec-ci-coverage.md`](examples/spec-ci-coverage.md): one real spec, as approved

## Screens

| | |
| --- | --- |
| ![Scanner](screenshots/02-scanner.jpg) Scheduled pipeline with health on the first screen | ![Chain](screenshots/03-chain-of-the-day.jpg) Every automatic step, logged with its reason |
| ![Health](screenshots/04-health.jpg) Every failed check is shown, never hidden | ![Stock](screenshots/05-stock-plan.jpg) Each decision names the rule behind it |
| ![Scorer](screenshots/06-scorer-health.jpg) A nightly job that reports on its own run | ![Spend](screenshots/07-llm-spend.jpg) LLM spend and daily caps, per call |

## Code and CI

[![tests](https://github.com/Zubair-Iqbal-1/tradingfirm-showcase/actions/workflows/tests.yml/badge.svg)](https://github.com/Zubair-Iqbal-1/tradingfirm-showcase/actions/workflows/tests.yml)

- [`services/pocket`](services/pocket): one full service, the phone view, with its unit and front-end tests
  running in CI on every push.
- [`hooks/`](hooks): the guard-rail hooks that keep the coding agents away from secrets and production, with
  their tests.

## Contact

Zubair Iqbal, Berlin · [LinkedIn](https://www.linkedin.com/in/zubair-iqbal-00013354)

Copyright 2026 Zubair Iqbal. All rights reserved. The files here are for review only.
