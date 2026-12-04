#!/usr/bin/env python3
"""
TradingFirm — refuses a Bash command that would show a secret (N112; the owner, 2026-10-31)

PreToolUse hook for Bash, in .claude/settings.json. It reads the tool call on stdin: exit 2 with a plain reason refuses the
command, exit 0 lets it run, and input it cannot read is refused. It executes nothing and never repeats the command.

It reads a command as the shell does, so words inside quotes or a heredoc are text, not commands: a commit message or a grep
pattern naming these words passes. $(...), backticks, sh -c, eval, docker exec and a heredoc fed to a shell or an interpreter are
read too. It is a guard, not a sandbox: a script file that prints a secret, or a file name held in a variable, gets past it.
"""

import json
import os
import re
import sys
from fnmatch import fnmatch

SECRET_WORDS = ("URL", "KEY", "TOKEN", "PASSWORD", "SECRET", "DSN")
SECRET_VAR = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)([^}\s\"']*)")
INDIRECT_VAR = re.compile(r"\$\{!")
SECRET_CODE = re.compile(r"os\s*\.\s*environ|getenv\s*\(|process\s*\.\s*env|Deno\s*\.\s*env|\bENV\s*\[|\$ENV\s*\{|dotenv"
                         r"|open\s*\([^)]*\.env|settings\s*\.\s*\w*(?:url|key|token|password|secret|dsn)", re.IGNORECASE)
PROC_ENVIRON = re.compile(r"/proc/[^/]+/environ")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")

WRAPPERS = {"if", "then", "elif", "else", "do", "while", "until", "!", "{", "time", "command", "builtin", "exec", "nohup", "sudo", "nice"}
SCANNED = {"timeout", "xargs", "stdbuf", "watch"}          # the command they run comes after their own options
READERS = {"cat", "less", "more", "head", "tail", "strings", "bat", "tac", "nl", "cut", "sort", "uniq", "xxd", "od", "hexdump", "base64",
           "tee", "view", "vim", "nano", "zcat"}
SCRIPT_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "sed", "gsed", "awk", "gawk", "mawk"}    # their first word is a pattern, not a file
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
INTERPRETER = re.compile(r"^(python[\d.]*|pypy[\d.]*|node|nodejs|deno|bun|perl|ruby|php)$")

DOCKER_VALUE_OPTIONS = {"--context", "-c", "--config", "-H", "--host", "-l", "--log-level"}
COMPOSE_VALUE_OPTIONS = {"-f", "--file", "-p", "--project-name", "--profile", "--env-file", "--project-directory", "--ansi", "--parallel",
                         "--progress"}
EXEC_VALUE_OPTIONS = {"-e", "--env", "--env-file", "-u", "--user", "-w", "--workdir", "--detach-keys", "--index"}
ENV_VALUE_OPTIONS = {"-u", "--unset", "-C", "--chdir"}
MAX_DEPTH = 8

# docker inspect's --format: only these fields (the owner, 2026-10-31). A field read inside range or with is under one of them.
INSPECT_FIELDS = {".Image", ".Id", ".Name", ".Created"}
INSPECT_TREES = (".Mounts", ".State", ".NetworkSettings.Ports", ".HostConfig.PortBindings")
INSPECT_NEVER = re.compile(r"\b(config|env|args|cmd|labels|volumes)\b", re.IGNORECASE)
TEMPLATE_TOKEN = re.compile(r'\s*("(?:[^"\\\n]|\\.)*"|\.[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*|[a-z]+)')


class Command:
    def __init__(self):
        self.words, self.live, self.inputs, self.heredocs, self.herestrings = [], [], [], [], []

    def __bool__(self):
        return bool(self.words or self.inputs or self.heredocs or self.herestrings)


def _balanced(src: str, i: int) -> tuple[str, int]:
    """src[i:] up to the ")" closing a "$(" already read: (inside, after it). An unclosed one runs to the end."""
    depth, j = 1, i
    while j < len(src):
        c = src[j]
        if c == "\\":
            j += 2
            continue
        if c == "'":
            k = src.find("'", j + 1)
            j = len(src) if k < 0 else k + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return src[i:j], j + 1
        j += 1
    return src[i:], len(src)


def parse(src: str) -> tuple[list[Command], list[str]]:
    """The shell's simple commands, and the text of every $(...) and backtick to read in its turn. `live` keeps what the shell would
    expand: a word's text outside single quotes."""
    commands, nested, pending = [], [], []
    cur, val, live, redirect = Command(), None, "", None
    i, n = 0, len(src)

    def end_word():
        nonlocal val, live, redirect
        if val is None:
            return
        if redirect == "in":
            cur.inputs.append(val)
        elif redirect == "heredoc":
            pending.append((cur, val))
        elif redirect == "herestring":
            cur.herestrings.append(live)
        elif redirect is None:
            cur.words.append(val)
            cur.live.append(live)
        val, live, redirect = None, "", None

    def end_command():
        nonlocal cur
        end_word()
        if cur:
            commands.append(cur)
        cur = Command()

    def add(text: str, is_live: bool = True):
        nonlocal val, live
        val = (val or "") + text
        if is_live:
            live += text

    while i < n:
        c = src[i]
        if c == "\\":
            if src[i + 1:i + 2] != "\n":
                add(src[i + 1:i + 2])
            i += 2
        elif c == "'":
            j = src.find("'", i + 1)
            j = n if j < 0 else j
            add(src[i + 1:j], False)
            i = j + 1
        elif c == '"':
            add("", False)
            i += 1
            while i < n and src[i] != '"':
                if src[i] == "\\" and i + 1 < n:
                    add(src[i + 1] if src[i + 1] in '"\\$`' else src[i:i + 2])
                    i += 2
                elif src.startswith("$(", i):
                    inner, i = _balanced(src, i + 2)
                    nested.append(inner)
                    add("$()", False)
                elif src[i] == "`":
                    j = src.find("`", i + 1)
                    j = n if j < 0 else j
                    nested.append(src[i + 1:j])
                    add("``", False)
                    i = j + 1
                else:
                    add(src[i])
                    i += 1
            i += 1
        elif src.startswith("$(", i):
            inner, i = _balanced(src, i + 2)
            nested.append(inner)
            add("$()", False)
        elif c == "`":
            j = src.find("`", i + 1)
            j = n if j < 0 else j
            nested.append(src[i + 1:j])
            add("``", False)
            i = j + 1
        elif c == "#" and val is None:
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif c in " \t\r":
            end_word()
            i += 1
        elif c == "\n":
            end_command()
            i += 1
            for command, delimiter in pending:
                body, line_end = [], i
                while line_end < n:
                    j = src.find("\n", line_end)
                    j = n if j < 0 else j
                    line = src[line_end:j]
                    line_end = j + 1
                    if line.strip() == delimiter:
                        break
                    body.append(line)
                command.heredocs.append("\n".join(body))
                if command not in commands:
                    commands.append(command)
                i = line_end
            pending.clear()
        elif c in ";|&()":
            end_command()
            i += 1
        elif c in "<>":
            if val is not None and val.isdigit():       # the 2 of 2>&1 is no word of the command
                val, live = None, ""
            end_word()
            if src.startswith("<<<", i):
                redirect, i = "herestring", i + 3
            elif src.startswith("<<", i):
                redirect, i = "heredoc", i + 2
                i += 1 if src[i:i + 1] == "-" else 0
            elif c == "<" and src[i + 1:i + 2] == "(":  # <(...): the "(" ends the command and the inside is read as one
                i += 1
            elif c == "<":
                redirect, i = "in", i + 1
            else:
                redirect, i = "out", i + 1
                i += 1 if src[i:i + 1] in (">", "|", "&") else 0
        else:
            add(c)
            i += 1
    end_command()
    return commands, nested


def _env_file(word: str) -> bool:
    """A .env* file, or a glob that would name one; `--include=.env*` too. Plain options are no file."""
    if word.startswith("-"):
        if "=" not in word:
            return False
        word = word.split("=", 1)[1]
    if PROC_ENVIRON.search(word):
        return True
    base = word.rstrip("/").rsplit("/", 1)[-1]
    if base.startswith(".env"):
        return True
    return base.startswith(".") and any(g in base for g in "*?[") and fnmatch(".env", base)


def _shows_secret_var(text: str) -> bool:
    if INDIRECT_VAR.search(text):
        return True
    for m in SECRET_VAR.finditer(text):
        name, modifier = m.group(1).upper(), m.group(2)
        if any(w in name for w in SECRET_WORDS) and not modifier.startswith((":+", "+")):     # ${X:+set} prints only "set"
            return True
    return False


def _after_options(words: list[str], value_options: set[str]) -> list[str]:
    i = 0
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in value_options else 1
    return words[i:]


def _scan(words: list[str], command: Command, depth: int) -> str | None:
    for i in range(len(words)):
        why = check_words(words[i:], command, depth)
        if why:
            return why
    return None


def _safe_field(field: str, rooted: bool) -> bool:
    if not field.startswith("."):
        return False
    return not rooted or field in INSPECT_FIELDS or any(field == t or field.startswith(t + ".") for t in INSPECT_TREES)


def _safe_action(tokens: list[str], stack: list[bool]) -> bool:
    """One {{...}}. stack[-1] says whether the dot is still the whole container: range and with move it under the field they name."""
    head, rest = tokens[0], tokens[1:]
    if head == "end":
        if rest or len(stack) < 2:
            return False
        stack.pop()
        return True
    if head == "else":
        if len(stack) < 2:
            return False
        stack[-1] = stack[-2]                       # an else branch sees the dot of the block's outside
        if not rest:
            return True
        if rest[0] not in ("if", "with") or len(rest) != 2 or not _safe_field(rest[1], stack[-1]):
            return False
        stack[-1] = stack[-1] if rest[0] == "if" else False
        return True
    if head in ("range", "with", "if"):
        if len(rest) != 1 or not _safe_field(rest[0], stack[-1]):
            return False
        stack.append(stack[-1] if head == "if" else False)
        return True
    if head == "println":
        return all(t.startswith('"') or _safe_field(t, stack[-1]) for t in rest)
    return not rest and (head.startswith('"') or _safe_field(head, stack[-1]))


def _safe_template(template: str) -> bool:
    """Every {{...}} only the safe fields, range, end, if, else, with, println and quoted text. A template with no {{...}} is refused:
    docker reads the bare word json as the whole object. A $ or a backtick could hide anything, and the text outside {{...}} counts."""
    if "$" in template or "`" in template or INSPECT_NEVER.search(template):
        return False
    stack, seen, i, n = [True], False, 0, len(template)
    while True:
        start = template.find("{{", i)
        if start < 0:
            return seen and len(stack) == 1
        j = start + 2
        while j < n and not template.startswith("}}", j):
            if template[j] == '"':
                j += 1
                while j < n and template[j] != '"':
                    j += 2 if template[j] == "\\" else 1
            j += 1
        if j >= n:
            return False
        tokens, pos, body = [], 0, template[start + 2:j]
        while body[pos:].strip():
            m = TEMPLATE_TOKEN.match(body, pos)
            if not m:
                return False
            tokens.append(m.group(1))
            pos = m.end()
        if not tokens or not _safe_action(tokens, stack):
            return False
        seen, i = True, j + 2


def _inspect(args: list[str]) -> str | None:
    """Why this docker inspect is refused. Every --format or -f it carries is judged; docker uses the last."""
    templates = []
    for k, a in enumerate(args):
        if a in ("--format", "-f"):
            templates.append(args[k + 1] if k + 1 < len(args) else "")
        elif a.startswith("--format="):
            templates.append(a.split("=", 1)[1])
        elif a.startswith("-f"):
            templates.append(a[2:].removeprefix("="))
    if not templates:
        return "docker inspect with no --format shows a container's environment"
    if not all(_safe_template(t) for t in templates):
        return ("docker inspect's --format may read only .Mounts, .Image, .Id, .Name, .State, .Created, .NetworkSettings.Ports and "
                ".HostConfig.PortBindings, with range, end, if, else, with, println and quoted text")
    return None


def _docker(args: list[str], compose: bool, command: Command, depth: int) -> str | None:
    if not compose:
        args = _after_options(args, DOCKER_VALUE_OPTIONS)
        compose = args[:1] == ["compose"]
        args = args[1:] if compose else args
    if compose:
        args = _after_options(args, COMPOSE_VALUE_OPTIONS)
        if args[:1] in (["config"], ["convert"]):
            return "docker compose config prints every value it resolves, secrets included"
    else:
        if "inspect" in args[:2]:
            return _inspect(args[args.index("inspect") + 1:])
        args = args[1:] if args[:1] == ["container"] else args
    if args[:1] == ["exec"]:
        inner = _after_options(args[1:], EXEC_VALUE_OPTIONS)[1:]
        return check_words(inner, command, depth) if inner else None
    if args[:1] == ["run"]:
        return _scan(args[1:], command, depth)
    return None


def check_words(words: list[str], command: Command, depth: int) -> str | None:
    i = 0
    while i < len(words) and (words[i] in WRAPPERS or ASSIGNMENT.match(words[i])):
        i += 1
    words = words[i:]
    if not words:
        return None
    name, args = os.path.basename(words[0]), words[1:]
    if name == "printenv":
        return "printenv shows the environment"
    if name == "env":
        rest = args
        while rest and (rest[0].startswith("-") or ASSIGNMENT.match(rest[0])):
            rest = rest[2:] if rest[0] in ENV_VALUE_OPTIONS else rest[1:]
        return check_words(rest, command, depth) if rest else "env with no command after it shows the environment"
    if name == "set" and not args:
        return "set with no arguments shows every variable"
    if name == "export" and all(a == "-p" for a in args):
        return "export with no arguments shows the environment"
    if name in ("declare", "typeset") and (not [a for a in args if not a.startswith("-")] or any(a.startswith("-") and "p" in a for a in args)):
        return f"{name} with no name, or with -p, shows variables"
    if name in ("echo", "printf") and any(_shows_secret_var(t) for t in command.live):
        return f"{name} of a variable whose name may hold a secret (or of ${{!name}})"
    if name in READERS and any(_env_file(a) for a in args):
        return f"{name} on a .env* file or a process's environ"
    if name in SCRIPT_FIRST:
        files = args
        if not {"-e", "-f", "--file", "--regexp"} & set(args):
            first = next((k for k, a in enumerate(args) if not a.startswith("-")), None)
            files = args if first is None else args[:first] + args[first + 1:]
        if any(_env_file(a) for a in files):
            return f"{name} on a .env* file or a process's environ"
    if name in ("docker", "docker-compose"):
        return _docker(args, name == "docker-compose", command, depth)
    if name in SHELLS:
        for k, a in enumerate(args[:-1]):
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", a):
                return reason(args[k + 1], depth + 1)
        return next(filter(None, (reason(b, depth + 1) for b in command.heredocs)), None)
    if name == "eval":
        return reason(" ".join(args), depth + 1)
    if INTERPRETER.match(name) and any(SECRET_CODE.search(t) for t in [*args, *command.heredocs]):
        return f"{name} reading the environment, a .env* file or a secret setting"
    if name in SCANNED:
        return _scan(args, command, depth)
    return None


def reason(src: str, depth: int = 0) -> str | None:
    """Why the command is refused, or None."""
    if depth > MAX_DEPTH:
        return "a command nested too deep to read"
    commands, nested = parse(src)
    for text in nested:
        why = reason(text, depth + 1)
        if why:
            return why
    for command in commands:
        if any(_env_file(f) for f in command.inputs):
            return "reading a .env* file or a process's environ through <"
        if any(_shows_secret_var(t) for t in command.herestrings):
            return "a here-string of a variable whose name may hold a secret"
        why = check_words(command.words, command, depth)
        if why:
            return why
    return None


def main() -> int:
    try:
        command = json.load(sys.stdin)["tool_input"]["command"]
        if not isinstance(command, str):
            raise TypeError
        why = reason(command)
    except Exception as e:
        why = f"the hook could not read this command ({type(e).__name__})"
    if why:
        print(f"Refused by .claude/hooks/block_secrets.py: {why}. To check a secret, test only that it is set or its length, e.g. "
              '[ -n "$X" ] && echo set. Never bypass this hook.', file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
