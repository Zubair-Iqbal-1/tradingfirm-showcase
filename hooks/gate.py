#!/usr/bin/env python3
"""
TradingFirm — the gate (agent system, 2026-11-02). PreToolUse hook for Bash, in .claude/settings.json.

Reads the tool call on stdin and prints one JSON decision:
  deny  — `git push` (the owner pushes in GitHub Desktop); any write into `.claude/` or `ReviewChat docs/`
          (review-chat property); destructive git (`reset --hard`, `checkout -- .`, `clean`, `branch -D`).
  ask   — every prod step, so Claude Code shows the owner a permission prompt they click themselves (also on their
          phone through Remote Control): docker compose up/build/restart/stop/down/rm/start/create/run/pull on
          anything that is not only `-dev` services; `docker build`, `docker tag`, `docker run`, `docker rmi`,
          image/system/volume prune or rm; `docker exec`/`cp`/`stop`/`start`/`restart`/`rm`/`kill` on a prod
          container (`tf-<name>` not ending in `-dev`, incl. tf-postgres, tf-redis); `psql`.
  (silent) — everything else: the normal permission flow applies.
  Isolated-run carve-out (the owner, 3.11.2026, ceiling-study: "why … each short task permission?"): a `docker run` that cannot
  reach prod — `--rm`, `--network none`, a `--memory` cap, no --env-file / --privileged / --mount / --cap-add / --device /
  host namespaces / published ports / docker.sock, every -v read-only or a host path under TradingFirm-research, no prod
  `tf-` name — stays silent, so the allow rule `Bash(docker run *)` lets it through; any other `docker run` still asks.
  Read-only carve-out (the owner, 3.11.2026, review-5 §7: "always allow only for read-only commands … SELECTs"):
  `docker exec … tf-postgres … psql …` whose whole text holds no write SQL (INSERT/UPDATE/DELETE/ALTER/DROP/CREATE/
  TRUNCATE/GRANT/REVOKE/COPY/VACUUM/REINDEX/CLUSTER/REFRESH/CALL/DO/LOCK/\copy/\!/\o/\w/\i) and at least one
  SELECT or \d; and `docker exec … tf-<prod> curl` with only 127.0.0.1 / localhost GET URLs — these stay silent,
  so the allow rule `Bash(docker exec *)` lets them through without a click.
Ask only for what is real (review chat 13.11, the owner): a `docker run` asks only for keys, a network, docker.sock, a prod name,
a writable named volume or published ports; incomplete free offline shapes are DENIED with the exact fix (run_verdict), so the
coder rewrites them itself. Multi-line commands (`\` + newline) are joined before judging.
A secret-named -e that carries nothing (review chat, macro, 14.11.2026 — three clicks in seven minutes for the CI test list
on --network none): `-e NAME=` (a key blanked on purpose, as CI does) and a database address written out in the command are
not keys — silent; `-e NAME` alone, `NAME=$X` and any other value still ask. A database address on any network but none asks.
Withdrawn before a paid run (review chat, macro, 14.11.2026, mail 389): a `--confirm-paid` command naming a prompt sha or a code
snapshot in `WITHDRAWN` is DENIED with the mail to read — the paid line waited for the owner while the prompt was taken back.
Hidden SQL (review chat 3 of scanner-fix-2, 14.11.2026 — the owner: "why each agent keep asking again and again"): a prod
psql whose SQL the gate cannot read — made by `$(…)` or backticks in the psql command or in what is piped into it — is
DENIED with the fix (write the SQL out), never asked: the gate cannot tell such SQL from a write, and a coder's study
run `psql -c "$(python3 … --query)"` asked them six times in one hour. A visible write still asks.
The night pass (review chat, macro, 14.11.2026 ~23:20 Berlin — the owner, going to sleep: "if i allow you, 10 testing calls in
my place, can you do it tonight then? if yes. then you are allowed"): ONE paid command may run without their click, ONCE. It
exists only while `.claude/hooks/night_pass.json` does — written by the review chat after it has read the dry run's bodies —
and passes only when the command names the registered item, code snapshot, inputs file, prompt sha and image, holds one
`--confirm-paid` and one `--env-file`, the inputs file on disk has the registered sha-256 and row count (never above 10),
the prompt fixture in the snapshot has the registered sha, the time is before `until`, and the pass was not used
(`night_pass_used.json` is written at the moment it passes). Anything else about a paid run is judged as before: it asks.
It is a guard, not a sandbox: a script file that pushes or deploys from inside gets past it. The rule book
(.claude/rules/agent-system.md §3) is what the coder follows; this file catches the slip.
Exit code is always 0 with JSON, except unreadable input, which is denied.
"""

import hashlib
import json
import os
import re
import shlex
import sys
from datetime import datetime, timezone

PROTECTED_DIRS = (".claude/", "ReviewChat docs")
WRITERS = {"sed", "gsed", "tee", "mv", "cp", "rm", "rmdir", "touch", "truncate", "chmod", "chown", "ln", "install",
           "python", "python3", "node", "perl", "ruby", "awk", "gawk", "dd", "rsync", "unzip", "tar", "git"}
GIT_WRITE_SUB = {"checkout", "restore", "rm", "mv", "stash", "clean", "apply", "am", "cherry-pick", "revert", "reset"}
GIT_SWEEP_ADD = {"-A", "--all", "-u", "--update", ".", "*", ":/", "--no-ignore-removal"}
FIND_WRITE_EXEC = {"rm", "rmdir", "unlink", "mv", "cp", "truncate", "chmod", "chown", "sed", "shred", "dd", "tee", "ln", "python", "python3", "sh", "bash"}
COMPOSE_LIVE = {"up", "build", "restart", "stop", "down", "rm", "kill", "start", "create", "run", "pull",
                # review chat 4.11 (the owner: "still asking lots of permissions" → settings.local.json gained
                # `Bash(docker compose *)`, so the gate must now hold the compose shapes that touch a running
                # prod container or rebuild on change): exec/cp like `docker exec`/`docker cp`, watch rebuilds,
                # push/publish leave the machine, scale/pause/unpause/attach act on a live service
                "exec", "cp", "watch", "push", "publish", "scale", "pause", "unpause", "attach"}
COMPOSE_SKIP_VALUE = {"-f", "--file", "-p", "--project-name", "--profile", "--env-file", "--project-directory", "--ansi",
                      "--parallel", "--progress", "--scale", "-t", "--timeout", "--exit-code-from", "-e", "--env", "-w",
                      "--workdir", "-u", "--user", "--name", "--entrypoint", "-v", "--volume",
                      # review chat 4.11 (03:35 Berlin: "docker compose up on a prod service" on the ai-agent twin
                      # start): every other compose option that takes a value, so its value is never read as a
                      # service name — a misread value made a `-dev` start ask for a click at night
                      "--pull", "--wait-timeout", "--attach", "--no-attach", "--build-arg", "--ssh", "--builder",
                      "-m", "--memory", "--publish", "-l", "--label", "--cap-add", "--cap-drop", "--index"}
DOCKER_ASK_SUB = {"build", "tag", "run", "rmi", "create", "commit", "push", "load", "import"}
DOCKER_CONTAINER_SUB = {"exec", "stop", "start", "restart", "rm", "kill", "pause", "unpause", "update", "attach", "cp"}
DOCKER_VALUE_OPTIONS = {"--context", "-c", "--config", "-H", "--host", "-l", "--log-level", "-e", "--env", "--env-file",
                        "-u", "--user", "-w", "--workdir", "--detach-keys", "--index", "-t", "--time", "-s", "--signal"}
RUN_FORBIDDEN = {"--privileged", "--cap-add", "--device", "--pid", "--ipc", "--uts", "--userns", "--volumes-from", "--mount",
                 "--env-file", "-p", "--publish", "-P", "--publish-all", "--security-opt", "--cgroup-parent", "--link",
                 "--cgroupns", "--device-cgroup-rule", "--gpus", "--runtime"}
RUN_VALUE_OPTS = {"--name", "-e", "--env", "-w", "--workdir", "-u", "--user", "--entrypoint", "--platform", "--cpus", "-c",
                  "--cpu-shares", "--cpuset-cpus", "--memory", "-m", "--memory-swap", "--memory-reservation", "--network",
                  "--net", "-v", "--volume", "-l", "--label", "--label-file", "-h", "--hostname", "--shm-size", "--ulimit",
                  "--tmpfs", "--stop-timeout", "--stop-signal", "--log-driver", "--log-opt", "--pull", "--restart",
                  "--add-host", "--dns", "--expose", "--cidfile", "--pids-limit", "--oom-score-adj", "--health-cmd",
                  "--isolation", "--mac-address", "--ip", "--ip6", "--network-alias", "--domainname", "-a", "--attach"}
SQL_WRITE = re.compile(r"(?i)(?<![a-z_])(insert|update|delete|alter|drop|create|truncate|grant|revoke|copy|vacuum|reindex|cluster|refresh|call|do|lock"
                       r"|pg_terminate_backend|pg_cancel_backend|setval|nextval|lo_import|lo_export|pg_reload_conf|pg_sleep|dblink|pg_notify|pg_advisory_lock)(?![a-z_])"
                       r"|\\(?:copy|!|o\b|w\b|i\b|e\b|ir\b|g\w*|include|out|write|shell|cd\b|setenv|edit)")
SQL_READ = re.compile(r"(?i)(?<![a-z_])select(?![a-z_])|\\d")   # \d, \dt, \d+ (psql describe; review chat 3.11: was \\\\d, never matched)
LOCAL_URL = re.compile(r"https?://(127\.0\.0\.1|localhost)(:\d+)?(/\S*)?")
HIDDEN = re.compile(r"\$\(|`")   # command substitution: text the gate never sees
CURL_WRITE = {"-X", "--request", "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "-F", "--form", "-T",
              "--upload-file", "-o", "--output", "-O"}
REDIRECT = re.compile(r"^\d*(?:>>?|<|&>)(.*)$")   # a shell redirection token, never a compose service
SPLIT = re.compile(r"\s*(?:&&|\|\||\||;|\n)\s*")
SEQ = re.compile(r"\s*(?:&&|\|\||;|\n)\s*")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
WRAPPERS = {"if", "then", "elif", "else", "do", "while", "until", "!", "{", "time", "command", "builtin", "exec", "nohup",
            "sudo", "nice", "timeout", "xargs", "stdbuf", "env"}


def decision(kind, reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                             "permissionDecisionReason": reason}}))
    sys.exit(0)


def words_of(part):
    try:
        toks = shlex.split(part, posix=True)
    except ValueError:
        toks = part.split()
    while toks and (ASSIGNMENT.match(toks[0]) or toks[0] in WRAPPERS):
        toks = toks[1:]
    return toks


def in_protected(token):
    t = token.strip("'\"")
    return any(d in t for d in PROTECTED_DIRS)


def is_prod_container(name):
    n = name.split(":", 1)[0]
    return n.startswith("tf-") and not n.endswith("-dev")


def judge(part, raw):
    toks = words_of(part)
    if not toks:
        return None
    cmd = toks[0].rsplit("/", 1)[-1]
    args = toks[1:]

    # --- deny: git push, destructive git
    if cmd == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub == "push":
            return ("deny", "git push is the owner's step (GitHub Desktop). The coder never pushes.")
        if sub == "reset" and "--hard" in args:
            return ("deny", "git reset --hard throws work away; ask the owner in chat instead.")
        if sub == "clean" or (sub == "branch" and ("-D" in args or "-d" in args)):
            return ("deny", "destructive git command; ask the owner in chat instead.")
        if sub in ("checkout", "restore") and ("--" in args or "." in args):
            return ("deny", "git checkout/restore of working files throws edits away; ask the owner in chat instead.")
        if sub == "add" and (any(a in GIT_SWEEP_ADD for a in args) or not any(not a.startswith("-") for a in args[1:])):
            return ("deny", "git add must name the exact files (other chats' edits sit in this tree): git add -- <path> <path>")
        if sub == "commit" and any(a in ("-a", "--all", "--include", "-i") for a in args):
            return ("deny", "git commit -a sweeps other chats' edits; stage the exact files first.")
    if cmd == "find":
        if "-delete" in args:
            return ("deny", "find -delete removes files; ask the owner in chat instead.")
        for i, a in enumerate(args):
            if a in ("-exec", "-execdir", "-ok", "-okdir") and i + 1 < len(args) and args[i + 1].rsplit("/", 1)[-1] in FIND_WRITE_EXEC:
                return ("deny", f"find {a} {args[i + 1]} changes files; ask the owner in chat instead.")

    # --- deny: writes into the review chat's folders
    if cmd in ("python", "python3", "node", "perl", "ruby") and any(d in raw for d in PROTECTED_DIRS):
        return ("deny", "`.claude/` and `ReviewChat docs/` belong to the review chat; coding agents only read them (use cat/grep to read).")
    if any(in_protected(a) for a in args):
        if cmd in WRITERS and not (cmd == "git" and (not args or args[0] not in GIT_WRITE_SUB)):
            return ("deny", "`.claude/` and `ReviewChat docs/` belong to the review chat; coding agents only read them.")
    if re.search(r">>?\s*['\"]?[^'\"\s]*(\.claude/|ReviewChat docs)", raw):
        return ("deny", "`.claude/` and `ReviewChat docs/` belong to the review chat; coding agents only read them.")

    # --- ask: prod docker / compose / psql
    if cmd == "psql" or cmd == "pg_restore":
        return ("ask", "database command — a prod step needs the owner's click.")
    if cmd == "docker-compose" or (cmd == "docker" and args and args[0] == "compose"):
        rest = args[1:] if cmd == "docker" else args
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            i += 2 if rest[i] in COMPOSE_SKIP_VALUE else 1
        if i >= len(rest):
            return None
        sub = rest[i]
        if sub not in COMPOSE_LIVE:
            return None
        services, j = [], i + 1
        while j < len(rest):
            a = rest[j]
            r = REDIRECT.match(a)
            if r:                          # review chat 16.11 (sec-filings, 23:5x Berlin): `2>&1` was read as a service
                j += 1 if r.group(1) else 2   # `2>&1`, `>/tmp/x` alone; `>` / `2>` take the next token (the file)
                continue
            if a.startswith("-"):
                j += 2 if a in COMPOSE_SKIP_VALUE else 1
                continue
            services.append(a)
            j += 1
        if sub in ("run", "exec"):
            services = services[:1]        # the first bare token is the service; the rest is its command
        if services and all(s.endswith("-dev") for s in services):
            return None
        return ("ask", f"docker compose {sub} on a prod service — one prod step, one click from the owner.")
    if cmd == "docker" and args:
        sub = args[0]
        if sub in DOCKER_ASK_SUB:
            if sub == "run":
                return run_verdict(args[1:])
            return ("ask", f"docker {sub} touches prod images — needs the owner's click.")
        if sub in ("image", "system", "volume", "container", "network") and len(args) > 1 and args[1] in ("rm", "prune", "remove"):
            return ("ask", f"docker {sub} {args[1]} — needs the owner's click.")
        if sub in DOCKER_CONTAINER_SUB:
            k = 1
            while k < len(args) and args[k].startswith("-"):
                k += 2 if args[k] in DOCKER_VALUE_OPTIONS else 1
            names = args[k:k + 2] if sub == "cp" else args[k:k + 1]
            if any(is_prod_container(n) for n in names):
                if sub == "exec" and names[0].startswith("tf-postgres") and "psql" in " ".join(args[k + 1:]) \
                        and hidden_sql(part, raw):
                    return ("deny", HIDDEN_SQL_FIX)
                if sub == "exec" and read_only_exec(names[0], args[k + 1:], raw):
                    return None
                return ("ask", f"docker {sub} on a prod container — one prod step, one click from the owner.")
    return None


def volume_ok(spec):
    """A -v spec is harmless when it is read-only, or its host path lies under TradingFirm-research; never docker.sock."""
    if "docker.sock" in spec:
        return False
    parts = spec.strip("'\"").split(":")
    host, opts = parts[0], (parts[2] if len(parts) > 2 else "")
    if "ro" in opts.split(","):
        return True
    if ".." in host:
        return False
    if "TradingFirm-research" in host and host.startswith(("/", "~", "$HOME", "${HOME}")):
        return True
    # review chat 13.11 (the owner: "every coder asks such commands … every 5 min"): a writable mount of a sub-folder of the
    # repo is no prod step — the coder edits those files anyway. Never the repo root, .git, .claude/, ReviewChat docs, .env.
    rel = None
    for root in ("/Desktop/TradingFirm/", "$PWD/", "${PWD}/"):
        if root in host:
            rel = host.split(root, 1)[1].strip("/")
            break
    if not rel:
        return False
    return not any(b in rel for b in (".git", ".claude", "ReviewChat docs", ".env"))


def isolated_run(run_args):
    """`docker run` that cannot touch prod: --rm, --network none, a --memory cap (options before the image), nothing in
    RUN_FORBIDDEN and no docker.sock anywhere in the line, every -v harmless, no prod container name.

    review chat 4.11: the forbidden-flag and -v scans cover the **docker options only** (before the image). The
    command after the image is the container's own argv — `pytest -p no:cacheprovider` was read as docker's `-p`
    (publish) and the coder's read-only CI-shape test run asked the owner for a click, twice, at midnight. docker.sock
    is still refused anywhere in the line."""
    if any("docker.sock" in t for t in run_args):
        return False
    # the docker options end at the first bare token: the image
    end = 0
    while end < len(run_args):
        t = run_args[end]
        if not t.startswith("-"):
            break
        key, eq, _ = t.partition("=")
        end += 1 if (eq or key not in RUN_VALUE_OPTS) else 2
    options = run_args[:end]
    image = run_args[end] if end < len(run_args) else ""
    for t in options:
        if t.split("=", 1)[0] in RUN_FORBIDDEN:
            return False
    for i, t in enumerate(options):
        key, eq, val = t.partition("=")
        spec = None
        if key in ("-v", "--volume"):
            spec = val if eq else (options[i + 1] if i + 1 < len(options) else "")
        elif t.startswith("-v") and not t.startswith("--") and len(t) > 2:
            spec = t[2:]
        if spec is not None and not volume_ok(spec):
            return False
    rm = net = mem = False
    i = 0
    while i < len(options):
        t = options[i]
        key, eq, val = t.partition("=")
        value = val if eq else (options[i + 1] if i + 1 < len(options) else "")
        if t == "--rm":
            rm = True
        if key in ("--network", "--net"):
            if value != "none":
                return False
            net = True
        if key in ("-m", "--memory"):
            mem = True
        if key == "--name" and is_prod_container(value):
            return False
        i += 1 if (eq or key not in RUN_VALUE_OPTS) else 2
    # review chat 4.11 (the owner, 00:10 and 00:22 Berlin, "docker run touches prod images — needs the owner's click",
    # twice, on the coder's read-only CI-shape test run): the twin test image `tf-<svc>-dev:ci` run with --rm,
    # --network none and read-only mounts is a pytest run and nothing else — the --memory cap is not required
    # for it. Every other image keeps all three conditions.
    ci_test_image = image.startswith("tf-") and image.endswith("-dev:ci")
    return rm and net and (mem or ci_test_image)


#: Prompts and code snapshots the review took back before a paid run (mark → why, with the mail to read). A paid run
#: (`--confirm-paid`) naming one is denied in `main`. A row leaves when its part is closed.
WITHDRAWN = {
    "04c4670341d6e5f4": "version 3's prompt without the hindsight rule — read docs/parts/macro/mail/389-review-… and "
                        "pin the rebuilt prompt.",
    "code-cc80d3e": "the snapshot that sends prompt 04c4670341d6e5f4 — read docs/parts/macro/mail/389-review-… and "
                    "take a new snapshot.",
}

SECRET_ENV = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD|DATABASE_URL|_DSN)")
KEY_ENV = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD)")


def harmless_secret_env(name, has_eq, value):
    """review chat 14.11 (the owner: three clicks in seven minutes for the market-regime CI test list, run offline): a
    secret-named -e that hands the container nothing real. `NAME=` — blanked on purpose, as .github/workflows/tests.yml
    does for every key (the twin guards in tests/test_config.py assert the blanks); and a database address written out
    in the command (no `$`, no backtick) — it reaches nothing without a network, and run_verdict asks for or denies every
    network but none. `-e NAME` alone (the host's own value passed through), `NAME=$X` and any other value stay secrets."""
    if not has_eq:
        return False
    v = value.strip("'\" \t")
    if v == "":
        return True
    return not KEY_ENV.search(name) and "$" not in v and "`" not in v


# review chat 13.11 (the owner: downloads need no click — "he can do, but make sure don't get us blocked"). The free vendor
# downloads of market-regime, each read by the review chat: none calls the AI (ai-agent) or writes the database; their pace
# rule lives in the adapter (shared Redis counter, hence `tradingfirm_default` + `.env`). A NEW download tool is added here
# by the review chat after reading it — never by a coder.
DOWNLOAD_MODULES = {"macro.tests.knob_bars_live", "macro.tests.knob_bars_2025_live", "macro.tests.knob_news_2025_live",
                    "macro.tests.knob_night_futures_live", "macro.tests.knob_bars_yahoo_live",
                    "macro.tests.knob_batch_2025_live", "macro.tests.futures_live", "macro.tests.finnhub_general_live",
                    "macro.tests.fred_live",
                    "macro.tests.knob_year_bars_live"}  # review chat 13.11 (macro mail 350), read in full
#: review chat 13.11 ~22:40 (macro mail 356): the repo's own `.env`, also by its absolute path (chat 18's year run used it and
#: the owner was asked). Only the repo's file: the path is built from this hook's own place, never a pattern.
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # showcase: hooks/ sits one level under the repo root
ENV_FILES = (".env", "./.env", os.path.join(_REPO, ".env"), "$PWD/.env", "${PWD}/.env")
DOWNLOAD_IMAGE = re.compile(r"^(tradingfirm-market-regime(-dev)?|tf-market-regime-dev)(:[\w.-]+)?$")


def download_verdict(run_args):
    """False when the run is not one of the listed downloads (the normal rules judge it). For a listed download: silent
    when --rm, a --memory cap, network none / bridge / tradingfirm_default, `--env-file .env` allowed, -e DATABASE_URL only
    to a `.invalid` host, no other secret -e, mounts as for any run, no prod name; otherwise the normal rules judge it."""
    end = 0
    while end < len(run_args):
        t = run_args[end]
        if not t.startswith("-"):
            break
        key, eq, _ = t.partition("=")
        end += 1 if (eq or key not in RUN_VALUE_OPTS | {"--env-file"}) else 2
    options, rest = run_args[:end], run_args[end:]
    if len(rest) < 4 or not DOWNLOAD_IMAGE.match(rest[0]) or rest[1] not in ("python", "python3") or rest[2] != "-m" \
            or rest[3] not in DOWNLOAD_MODULES:
        return False
    rm = mem = False
    i = 0
    while i < len(options):
        t = options[i]
        key, eq, val = t.partition("=")
        value = val if eq else (options[i + 1] if i + 1 < len(options) else "")
        if key == "--env-file" and value.strip("'\"") not in ENV_FILES:
            return False
        if key in RUN_FORBIDDEN and key != "--env-file":
            return False
        if key in ("-e", "--env"):
            name, _, v = value.partition("=")
            if name == "DATABASE_URL":
                if ".invalid" not in v:
                    return False
            elif SECRET_ENV.search(name):
                return False
        if key in ("--network", "--net") and value not in ("none", "bridge", "tradingfirm_default"):
            return False
        if key == "--name" and is_prod_container(value):
            return False
        if key in ("-v", "--volume") and not volume_ok(value):
            return False
        if t.startswith("-v") and not t.startswith("--") and len(t) > 2 and not volume_ok(t[2:]):
            return False
        if t == "--rm":
            rm = True
        if key in ("-m", "--memory"):
            mem = True
        i += 1 if (eq or key not in RUN_VALUE_OPTS | {"--env-file"}) else 2
    if not (rm and mem):
        return ("deny", "A listed download, but add --rm and --memory 2g --memory-swap 2g, then rerun — not asking the owner.")
    return None


def run_verdict(run_args):
    """review chat 13.11 (the owner: "find a way that he won't ask such commands but only which are really important —
    prod, image, paid calls"). A `docker run` asks the owner only when it can reach something real: keys (--env-file or a
    secret -e), a network (anything but none), docker.sock, a prod container name, a writable named volume (prod data),
    host namespaces / published ports. Everything else is free offline work: when its shape is merely incomplete
    (no --rm, no --memory cap, no --network flag, a writable mount outside the repo / research) the gate DENIES with the
    exact fix, so the coder rewrites the command itself and the owner is never asked."""
    if any("docker.sock" in t for t in run_args):
        return ("ask", "docker run with docker.sock — needs the owner's click.")
    dl = download_verdict(run_args)
    if dl is not False:
        return dl
    end = 0
    while end < len(run_args):
        t = run_args[end]
        if not t.startswith("-"):
            break
        key, eq, _ = t.partition("=")
        end += 1 if (eq or key not in RUN_VALUE_OPTS) else 2
    options = run_args[:end]
    image = run_args[end] if end < len(run_args) else ""
    rm = mem = False
    network = None
    fixes = []
    i = 0
    while i < len(options):
        t = options[i]
        key, eq, val = t.partition("=")
        value = val if eq else (options[i + 1] if i + 1 < len(options) else "")
        if key == "--env-file":
            return ("ask", "docker run with --env-file (keys) — a keyed / paid run needs the owner's click.")
        if key in RUN_FORBIDDEN:
            return ("ask", f"docker run {key} — needs the owner's click.")
        env = value if key in ("-e", "--env") else (t[2:] if t.startswith("-e") and not t.startswith("--") and len(t) > 2 else None)
        if env is not None:
            name, has_eq, v = env.strip("'\"").partition("=")
            if SECRET_ENV.search(name) and not harmless_secret_env(name, has_eq, v):
                return ("ask", "docker run with a secret in -e — a keyed / paid run needs the owner's click.")
        if key == "--name" and is_prod_container(value):
            return ("ask", "docker run with a prod container name — needs the owner's click.")
        if t == "--rm":
            rm = True
        if key in ("-m", "--memory"):
            mem = True
        if key in ("--network", "--net"):
            network = value
        spec = None
        if key in ("-v", "--volume"):
            spec = value
        elif t.startswith("-v") and not t.startswith("--") and len(t) > 2:
            spec = t[2:]
        if spec is not None and not volume_ok(spec):
            host = spec.strip("'\"").split(":")[0]
            if not host.startswith(("/", "~", "$", ".")):
                return ("ask", f"docker run with a writable named volume ({host}) — prod data, needs the owner's click.")
            fixes.append(f"mount {host} read-only (:ro), or write under TradingFirm-research or a repo sub-folder")
        i += 1 if (eq or key not in RUN_VALUE_OPTS) else 2
    if network is not None and network != "none":
        return ("ask", f"docker run on network {network} — can reach prod or the internet, needs the owner's click.")
    if network is None:
        fixes.append("add --network none (an offline run); a run that truly needs a network must name it with --network <name>, which asks the owner")
    if not rm:
        fixes.append("add --rm")
    ci_test_image = image.startswith("tf-") and image.endswith("-dev:ci")
    if not mem and not ci_test_image:
        fixes.append("add --memory 2g --memory-swap 2g")
    if fixes:
        return ("deny", "Not asking the owner for free offline work — fix the command and rerun: " + "; ".join(fixes) + ".")
    return None


def hidden_sql(part, raw):
    """True when this psql part, or anything piped into it, carries `$(…)` or a backtick: the SQL sent is made at run time
    and the gate cannot read it (review chat 3 of scanner-fix-2, 14.11.2026). Parts after psql in the pipe (the consumer
    of its rows) are not read: `psql -c "select …" | python x.py --day "$(date +%F)"` stays a read."""
    want = part.strip()
    for seg in SEQ.split(raw):
        pieces = re.split(r"\s*\|\s*", seg)
        for i, piece in enumerate(pieces):
            if piece.strip() == want:
                return any(HIDDEN.search(x) for x in pieces[:i + 1])
    return bool(HIDDEN.search(part))


HIDDEN_SQL_FIX = ("The SQL is hidden from the gate (`$(…)` or backticks): it cannot tell a read from a write, so it would ask "
                  "the owner — not asking them for a read. Write the SQL out: print it first on the host (e.g. your script's "
                  "--query), then run `docker exec tf-postgres psql -U tf_user -d tradingfirm -At -c \"SELECT …\" | …` with "
                  "the text itself; preflight must say SILENT. A real prod write written out still asks them.")


def read_only_exec(container, inner, raw):
    """A prod `docker exec` that only reads: psql with SELECT-only text, or curl GET on 127.0.0.1 / localhost."""
    inner_text = " ".join(inner)
    if "psql" in inner_text:
        if not container.startswith("tf-postgres"):
            return False
        # review chat 13.11: a `grep -n "INSERT … ON CONFLICT" store.py && docker exec … psql -c "select …"` asked them —
        # the code text searched by grep is not SQL sent to the database
        # (split on && ; || and newlines only, so anything piped into psql stays in its segment and is always read)
        sql_text = " ".join(seg for seg in SEQ.split(raw) if "psql" in seg or not words_of(seg)[:1]
                            or words_of(seg)[0].rsplit("/", 1)[-1] not in ("grep", "rg", "git", "ls", "wc", "find", "diff"))
        if SQL_WRITE.search(sql_text) or not SQL_READ.search(sql_text):
            return False
        return True
    if inner and inner[0].rsplit("/", 1)[-1] == "curl":
        if any(a in CURL_WRITE for a in inner):
            return False
        urls = [a for a in inner if a.startswith("http")]
        return bool(urls) and all(LOCAL_URL.fullmatch(u.strip("'\"")) for u in urls)
    return False


#: The night pass's registration (see the module text). `TF_GATE_NIGHT_PASS` is for the self-test only: the hook's own
#: environment is the app's, a judged command cannot set it.
NIGHT_PASS_FILE = os.environ.get("TF_GATE_NIGHT_PASS") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                        "night_pass.json")
NIGHT_PASS_MAX_ROWS = 10


def night_pass(raw):
    """The reason text when `raw` is the one registered paid command, in time and unused — and the pass is then marked
    used; None in every other case, so the normal judging asks the owner. Fails closed: any error is None."""
    try:
        with open(NIGHT_PASS_FILE, encoding="utf-8") as f:
            p = json.load(f)
        if datetime.now(timezone.utc) >= datetime.fromisoformat(p["until"]):
            return None
        marker = NIGHT_PASS_FILE[:-len(".json")] + "_used.json"
        if os.path.exists(marker):
            return None
        if raw.count("--confirm-paid") != 1 or raw.count("--env-file") != 1:
            return None
        items = re.findall(r"--item[ =]+(\S+)", raw)
        if not items or any(i != str(p["item"]) for i in items):
            return None
        for mark in (p["snapshot"], os.path.basename(p["inputs_path"]), "sha " + p["prompt_sha"], p["image"]):
            if not mark or mark not in raw:
                return None
        with open(p["inputs_path"], "rb") as f:
            blob = f.read()
        if hashlib.sha256(blob).hexdigest() != p["inputs_sha256"]:
            return None
        rows = sum(len(d.get("rows") or []) for d in json.loads(blob).get("days") or [])
        if rows != int(p["rows"]) or not 0 < rows <= NIGHT_PASS_MAX_ROWS:
            return None
        with open(p["prompt_path"], "rb") as f:
            prompt = f.read()
        if len(p["prompt_sha"]) < 16 or not hashlib.sha256(prompt).hexdigest().startswith(p["prompt_sha"]):
            return None
        # preflight.py asks what the gate WOULD say: it must never spend the pass (it sets this in its own child's
        # environment; the real hook's environment is the app's, which a judged command cannot set)
        if os.environ.get("TF_GATE_PREFLIGHT") != "1":
            with open(marker, "x", encoding="utf-8") as f:
                json.dump({"usedAt": datetime.now(timezone.utc).isoformat(),
                           "commandSha256": hashlib.sha256(raw.encode()).hexdigest()}, f)
        return ("The review chat's registered night run — the owner, 14.11.2026 ~23:20 Berlin: 10 test calls in their place. "
                "One command, once; this was it.")
    except Exception:
        return None


def main():
    try:
        data = json.load(sys.stdin)
        raw = data.get("tool_input", {}).get("command", "")
        if not isinstance(raw, str):
            raise ValueError
    except Exception:
        decision("deny", "gate.py could not read the tool call")
    # review chat 4.11 (macro mail 051): the preflight checker and the two hook self-tests take a whole command
    # as their ARGUMENT, so splitting the raw text would judge the quoted command instead of the check. They
    # read only (.claude/ stays protected for writes by the deny rules and the lines below), so they are silent.
    if re.match(r"^\s*python3\s+\.claude/hooks/(preflight|test_gate|test_block_secrets)\.py(\s|$)", raw):
        sys.exit(0)
    # review chat 13.11: a command written over several lines with `\` was split per line, so `--network none` on the
    # second line was not seen (a click asked for free work) and a mount on a later line was never checked.
    raw = re.sub(r"\\\r?\n", " ", raw)
    # review chat (macro) 14.11, mail 389: a paid run (`--confirm-paid`) that names a withdrawn prompt or the code
    # snapshot built with it is DENIED with the mail to read, never asked — the owner was away, and a click on the
    # waiting command would have paid for a prompt the review had just taken back.
    if "--confirm-paid" in raw:
        for mark, why in WITHDRAWN.items():
            if mark in raw:
                decision("deny", f"This paid run names {mark}, which is withdrawn: {why} Not asking the owner.")
    verdict = None
    for part in SPLIT.split(raw):
        if not part.strip():
            continue
        v = judge(part, raw)
        if v and (verdict is None or v[0] == "deny"):
            verdict = v
    # the night pass: only a command no part of which is denied, and only where the gate would otherwise ask or stay silent
    if "--confirm-paid" in raw and (verdict is None or verdict[0] == "ask"):
        why = night_pass(raw)
        if why:
            decision("allow", why)
    if verdict:
        decision(*verdict)
    sys.exit(0)


if __name__ == "__main__":
    main()
