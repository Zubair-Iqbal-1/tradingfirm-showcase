#!/usr/bin/env python3
"""
TradingFirm — preflight: would this Bash command run SILENTLY in a coder chat, or would it prompt the owner?

    python3 .claude/hooks/preflight.py 'docker exec tf-market-regime-dev pytest tests/test_health.py -q'
    python3 .claude/hooks/preflight.py --file cmd.txt

Prints one line per sub-command and a final verdict:
    SILENT      — every part is allowed by .claude/settings.local.json and neither hook objects: run it.
    PROMPT      — a part is not covered by an allow rule: Claude Code would show the owner a prompt. Do not run it
                  at night; park it (exact line + what it proves) and take another route.
    ASK         — gate.py would ask (a prod step): same as PROMPT, park it.
    DENY        — gate.py or block_secrets.py refuses it: never run it.
    (ALLOW      — gate.py's night pass would let this one registered paid command through, once: the verdict is SILENT.
                  A preflight never spends the pass.)
Exit code: 0 SILENT, 1 PROMPT/ASK, 2 DENY.

Why this exists (4.11): at night nobody clicks. A prompt stalls the coder until morning, so a coder checks any
command it is not sure about here first. The emulation of the allow list is deliberately conservative: a
compound command (&&, ||, |, ;) must have every part allowed, and a rule `Bash(x *)` matches a part that starts
with `x ` (or equals `x`); `Bash(x*)` matches a part that starts with `x`. If this says SILENT and Claude Code
still prompts, write the exact command under "prompted:" in your next mail — the review chat fixes the rule.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)   # showcase: hooks/ sits one level under the repo root
SPLIT = re.compile(r"\s*(?:&&|\|\||\||;|\n)\s*")
WRAPPERS = ("time ", "timeout ", "nohup ", "env ", "command ")


def _rules(path, key):
    try:
        with open(path, encoding="utf-8") as fh:
            return [r for r in json.load(fh).get("permissions", {}).get(key, []) if r.startswith("Bash(")]
    except (OSError, ValueError):
        return []


def _pattern(rule):
    return rule[len("Bash("):-1]


def _matches(pattern, part):
    part = part.strip()
    if pattern.endswith(" *"):
        head = pattern[:-2]
        return part == head or part.startswith(head + " ")
    if pattern.endswith("*"):
        return part.startswith(pattern[:-1])
    return part == pattern


def _strip_wrappers(part):
    changed = True
    while changed:
        changed = False
        for w in WRAPPERS:
            if part.startswith(w):
                part = part[len(w):].lstrip()
                # drop a wrapper's own options/values (timeout 60, env X=1)
                toks = part.split(" ", 1)
                if w in ("timeout ",) and toks and toks[0].replace(".", "").isdigit():
                    part = toks[1] if len(toks) > 1 else ""
                while w == "env " and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", part):
                    toks = part.split(" ", 1)
                    part = toks[1] if len(toks) > 1 else ""
                changed = True
    return part


def _hook(script, command):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    try:
        # TF_GATE_PREFLIGHT: the gate's night pass (14.11.2026) is asked what it would say, never spent, by a preflight
        run = subprocess.run([sys.executable, os.path.join(HERE, script)], input=payload, text=True,
                             capture_output=True, timeout=10, env=dict(os.environ, TF_GATE_PREFLIGHT="1"))
    except Exception as e:  # noqa: BLE001
        return "deny", f"{script} could not run ({type(e).__name__})"
    if run.returncode == 2:
        return "deny", (run.stderr.strip() or f"{script} refused it")
    for line in run.stdout.splitlines():
        try:
            out = json.loads(line).get("hookSpecificOutput", {})
        except ValueError:
            continue
        if out.get("permissionDecision") in ("ask", "deny", "allow"):
            return out["permissionDecision"], out.get("permissionDecisionReason", "")
    return None, ""


def main(argv):
    if len(argv) >= 3 and argv[1] == "--file":
        with open(argv[2], encoding="utf-8") as fh:
            command = fh.read().strip()
    elif len(argv) >= 2:
        command = " ".join(argv[1:])
    else:
        print(__doc__)
        return 1

    allow = [_pattern(r) for r in _rules(os.path.join(ROOT, ".claude", "settings.local.json"), "allow")]
    allow += [_pattern(r) for r in _rules(os.path.join(ROOT, ".claude", "settings.json"), "allow")]
    deny = [_pattern(r) for r in _rules(os.path.join(ROOT, ".claude", "settings.json"), "deny")]

    worst = "SILENT"
    for raw in SPLIT.split(command):
        part = _strip_wrappers(raw.strip())
        if not part or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=\S*$", part):
            continue
        if any(_matches(p, part) for p in deny):
            print(f"DENY    settings.json deny rule        : {part}")
            worst = "DENY"
            continue
        if not any(_matches(p, part) for p in allow):
            print(f"PROMPT  no allow rule covers this part : {part}")
            if worst == "SILENT":
                worst = "PROMPT"
        else:
            print(f"ok      allowed                        : {part}")

    allowed_by_hook = False
    for script in ("block_secrets.py", "gate.py"):
        kind, why = _hook(script, command)
        if kind == "deny":
            print(f"DENY    {script}: {why}")
            worst = "DENY"
        elif kind == "ask":
            print(f"ASK     {script}: {why}")
            if worst != "DENY":
                worst = "ASK"
        elif kind == "allow":
            print(f"ALLOW   {script}: {why}")
            allowed_by_hook = True
    # a hook's "allow" skips the prompt for parts no allow rule covers (deny rules and another hook's ask still hold)
    if allowed_by_hook and worst == "PROMPT":
        worst = "SILENT"

    print(f"VERDICT {worst}" + ("" if worst == "SILENT" else "  -> do not run this at night; park it"))
    return {"SILENT": 0, "PROMPT": 1, "ASK": 1, "DENY": 2}[worst]


if __name__ == "__main__":
    sys.exit(main(sys.argv))
