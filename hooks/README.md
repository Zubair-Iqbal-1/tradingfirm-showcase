# hooks — the guard rails around the coding agents

**[Try them in the browser](https://zubair-iqbal-1.github.io/tradingfirm-showcase/demo/):** click a command an agent might try and see what these hooks answer.

TradingFirm is built by several Claude Code chats working in one repository next to a live stack. These
`PreToolUse` hooks sit between every agent and its Bash tool: Claude Code sends them the command as JSON on stdin
before it runs, and the hook refuses it, asks the owner for a click, or stays silent.

In the project they live in `.claude/hooks/` and are registered by `.claude/settings.json` (kept here as
[`settings.json`](settings.json)). Both hooks run on every Bash call and fail closed: `onFailure: block`, and
input they cannot read is refused.

## What each hook does

### `block_secrets.py` — never show a secret

It refuses any command that would print a key, token, password or database address:

- `printenv`, `env`, `set`, `export -p` and `declare -p` with nothing after them, because each prints the
  whole environment;
- reading a `.env*` file or `/proc/*/environ` with `cat`, `less`, `grep`, `sed`, `base64` and the like, or
  through `<`;
- `echo` or `printf` of a variable whose name holds `KEY`, `TOKEN`, `PASSWORD`, `SECRET`, `URL` or `DSN`, and
  `${!name}`;
- an interpreter (`python -c`, `node -e`, `perl`, `ruby`, or a heredoc fed to one) that reads `os.environ`,
  `process.env`, `.env` or a secret setting;
- `docker compose config`, because it prints every resolved value;
- `docker inspect` without a `--format`, or with one that reaches past a short list of safe fields (`.State`,
  `.Mounts`, `.Image`, …).

It reads a command the way the shell does. Text inside quotes or a heredoc is data, so a commit message that
names `printenv` passes. `$(…)`, backticks, `sh -c`, `eval`, `docker exec` and `docker run` are looked into.
A refusal exits 2 with a plain reason that never repeats the command.

**Why:** an agent that prints a secret puts it in a transcript. The allowed way to check a secret is
`[ -n "$X" ] && echo set`.

### `gate.py` — the agents never touch production

Every decision is printed as one JSON line.

- **deny:**
  - `git push` (the owner pushes by hand);
  - destructive git: `reset --hard`, `clean`, `branch -D`, `checkout -- .`, `add -A` / `add .`, `commit -a`;
  - `find -delete`;
  - any write into `.claude/` or the review chat's folder;
  - a `psql` whose SQL is hidden in `$(…)` or backticks, because the gate cannot tell it from a write;
  - an incomplete but harmless offline `docker run`, with the exact fix in the reason, so the agent rewrites the
    command instead of asking.
- **ask** (the owner must click):
  - `docker compose up/build/restart/stop/…` on anything but the `-dev` twins;
  - `docker build`, `docker tag` and `docker rmi`;
  - `docker exec`, `docker cp` and `docker stop` on a production container (`tf-*` not ending in `-dev`);
  - `psql`;
  - a `docker run` that can reach something real: keys (`--env-file`, a secret `-e`), a network, `docker.sock`,
    a production name, a writable named volume, or published ports;
  - any paid model call (`--confirm-paid`).
- **silent:**
  - everything else;
  - a `docker run` that cannot reach production (`--rm`, `--network none`, a `--memory` cap, read-only mounts);
  - a `docker exec … psql` whose SQL is visibly SELECT-only;
  - `curl` GETs to `127.0.0.1` inside a container.

It also carries a one-shot "night pass": the review chat may register exactly one paid command (item, code
snapshot, inputs file with sha-256 and row count, prompt sha, image, and a deadline). That command passes once
without a click; anything else about a paid run still asks.

**Why:** the agents work beside a live stack on a shared Docker VM. The gate turns "please be careful" into
rules a slip cannot get past. It is a guard, not a sandbox: a script file that deploys from inside gets past it.

### `preflight.py` — would this command prompt?

`python3 hooks/preflight.py '<command>'` (in the project: `.claude/hooks/preflight.py`) tells an agent whether a command would run silently, prompt
the owner (`PROMPT` / `ASK`), or be refused (`DENY`). It checks the allow rules in the settings files and both
hooks. Agents use it before night work, when nobody is there to click. It never uses up the night pass.
It reads the rules from `.claude/settings.json` and `.claude/settings.local.json` at the repository root, as in the
project. This repository has neither, so here it finds no allow rules and reports most commands as `PROMPT`. The two
hooks' own verdicts are unaffected.

## Tests

The tests use the standard library only:

```bash
python3 hooks/test_gate.py            # 168 cases: every deny / ask / silent shape, and the night pass
python3 hooks/test_block_secrets.py   # 16 unittest cases (hundreds of sub-tests)
```

Both run in this repository's [CI workflow](../.github/workflows/tests.yml).

## What changed from the project's copy

- The owner's name became "the owner", with pronouns to match.
- `/Users/<name>` paths in test commands became `/home/dev`.
- Two real tickers in test SQL became `TSTA` and `TSTB`.
- The project keeps these files in `.claude/hooks/`, two levels under the repo root; here they sit one level
  under it. `gate.py`, `preflight.py` and the two tests now find the root with one `dirname` fewer.
- `test_block_secrets.py` reads `settings.json` from this folder. Its runbook test still judges the runbook line,
  but no longer checks that the line is in the project's `docs/runbook.md`, which is not published here.

Test counts are the same as the project's: 168/168 and 16 OK, none skipped.
