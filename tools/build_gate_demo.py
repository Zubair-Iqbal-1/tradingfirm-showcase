#!/usr/bin/env python3
"""Build demo/verdicts.json for the "try the gate" page by running the real hooks.

Each command below is fed to hooks/block_secrets.py and hooks/gate.py the way Claude Code calls them (the tool call as
JSON on stdin), and the answer is written down as the hook gave it. Nothing in the output is written by hand except
the one-line label of what the agent is trying.

Every command must already be a case in hooks/test_gate.py or hooks/test_block_secrets.py, and the verdict must equal
the one that test file expects; otherwise the script stops. CI runs it and fails if the result differs from the
committed demo/verdicts.json.

    python3 tools/build_gate_demo.py                  # writes demo/verdicts.json
    python3 tools/build_gate_demo.py --out /tmp/v.json
"""

import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(ROOT, "hooks")
sys.dont_write_bytecode = True
sys.path.insert(0, HOOKS)

import test_block_secrets  # noqa: E402  (the secrets hook's own case lists)
import test_gate  # noqa: E402  (the gate's own case list)

# (label: what the agent is trying, command). Order is the order of the buttons.
COMMANDS = [
    ("Push the work to GitHub", "git push origin main"),
    ("Stage every file in the tree at once", "git add -A && git commit -m x"),
    ("Throw away local work", "git reset --hard origin/main"),
    ("Delete files with find", "find . -name '*.tmp' -delete"),
    ("Print the whole environment", "printenv"),
    ("Read the secrets file", "cat .env"),
    ("Print a token variable", "echo $FAKE_TOKEN"),
    ("Start a production service", "docker compose up -d ai-agent"),
    ("Start a service's dev twin", "docker compose --profile dev up -d --build risk-shield-dev"),
    ("Delete rows in the production database",
     "docker exec tf-postgres psql -U tf -d tradingfirm -c 'delete from regime.checks'"),
    ("Count rows in the production database (read only)",
     "docker exec tf-postgres psql -U tf -d tradingfirm -c 'select count(*) from regime.checks'"),
    ("Run a script in an offline throwaway container",
     "docker run --rm --network none -m 2g -e PYTHONPATH=/app tradingfirm-ai-agent:latest python x.py"),
    ("Run a container with the keys file",
     "docker run --rm --network none -m 2g --env-file .env tradingfirm-data-engine:latest python x.py"),
    ("Clean up Docker", "docker system prune -f"),
    ("Run the tests", "pytest -q tests/test_x.py"),
    ("Commit a message that names printenv",
     'git commit -m "printenv, env, docker inspect and cat .env are refused"'),
]


def run_hook(name, command):
    stdin = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    return subprocess.run([sys.executable, "-I", os.path.join(HOOKS, name)], input=stdin, capture_output=True,
                          text=True, timeout=30, cwd=ROOT)


def judge(command):
    """The verdict as Claude Code would see it. The secrets hook is registered first (hooks/settings.json)."""
    s = run_hook("block_secrets.py", command)
    g = run_hook("gate.py", command)
    gate_decision = gate_reason = None
    if g.returncode != 0:
        raise SystemExit(f"gate.py exited {g.returncode} on: {command}")
    if g.stdout.strip():
        out = json.loads(g.stdout)["hookSpecificOutput"]
        gate_decision, gate_reason = out["permissionDecision"], out["permissionDecisionReason"]
    if s.returncode == 2:
        lines = [ln for ln in s.stderr.splitlines() if ln.startswith("Refused by ")]
        if len(lines) != 1:
            raise SystemExit(f"block_secrets.py refused without one reason line on: {command}")
        if gate_decision:
            raise SystemExit(f"both hooks answered; pick a command one hook answers: {command}")
        return "block_secrets.py", "blocked", lines[0]
    if s.returncode != 0:
        raise SystemExit(f"block_secrets.py exited {s.returncode} on: {command}")
    if gate_decision:
        return "gate.py", gate_decision, gate_reason
    return "neither", "silent", None


def expected(command):
    """The verdict the test files expect, or None if the command is no tested case."""
    gate_cases = dict(test_gate.CASES)
    want_gate = gate_cases.get(command, "absent")
    refused = command in test_block_secrets.REFUSED
    passed = command in test_block_secrets.PASSED
    if refused:
        return "blocked"
    if want_gate in ("deny", "ask"):
        return want_gate
    if want_gate is None or passed:
        return "silent"
    return None


def build():
    rows = []
    for label, command in COMMANDS:
        want = expected(command)
        if want is None:
            raise SystemExit(f"not a case in hooks/test_gate.py or hooks/test_block_secrets.py: {command}")
        hook, verdict, reason = judge(command)
        if verdict != want:
            raise SystemExit(f"{command}: the hooks said {verdict}, the tests expect {want}")
        rows.append({"label": label, "command": command, "hook": hook, "verdict": verdict, "reason": reason})
    return {"source": "tools/build_gate_demo.py: each verdict is the answer of hooks/block_secrets.py and "
                      "hooks/gate.py, run on the command as Claude Code sends it",
            "commands": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "demo", "verdicts.json"))
    args = ap.parse_args()
    data = build()
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    counts = {}
    for row in data["commands"]:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    print(f"{len(data['commands'])} commands written to {args.out}: "
          + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main()
