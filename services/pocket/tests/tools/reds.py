"""
TradingFirm — the in-memory breakage harness (sec-filings fix chunk A, X130 = the 95 standards' tool T1).

A fault is a tuple (id, target, old, new), listed in a faults file as `FAULTS = [...]`:
  target  "package.module:function", "package.module:Class.method" or "package.module:NAME";
  old     a snippet of that function's source, replaced once by `new` — it must be there, so a stale fault is said and
          never run; "*" = `new` is the function's whole new source; None = NAME is set to `new`, a Python expression
          evaluated in the module's namespace (plus `re` and `dataclasses`).
The function is rebuilt from its own source with the module's own globals, so every caller that looks the name up in
the module gets the fault; a copy taken with `from x import f` keeps the original (target the module the caller reads).
Nothing is written to the tree: the swap lives in the test process's memory, made before collection; bytecode and
pytest's cache are switched off.

PocketTrading's copy (part pocket-trading, chunk 1: the standards' T1 for this service; data-engine's file, the run
line below the only change). Run inside the twin, from /app (example: chunk 1's set on its test files):
  docker exec -w /app -e PYTHONPATH=/app tf-pocket-dev python -m tests.tools.reds \\
      tests/tools/faults/chunk_1.py --files tests/test_guard.py tests/test_public.py \\
      [--only ID,ID] [--full <the CI list>] [--jobs 2]
First one run with no fault (it must be green). Then each fault: one pytest run of the named files with `-x`; red =
caught; green = missed, rerun once on the `--full` list when given before it counts as missed (the standards' rule);
any other end (a crash, nothing collected) = broken, with its last line. The plugin side is `-p tests.tools.reds` with
REDS_FAULTS=<file> and REDS_ID=<id> in the environment. Exit 0 only when every fault is caught.
"""

import argparse
import dataclasses
import importlib
import inspect
import os
import re
import runpy
import subprocess
import sys
import textwrap
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

Fault = namedtuple("Fault", "id target old new")
WHOLE = "*"


class StaleFault(Exception):
    """The fault cannot be applied as written (its snippet is gone, its target moved): said, never run."""


def load(path: str) -> list[Fault]:
    """The faults file's `FAULTS`, each as a Fault; an id listed twice is refused."""
    faults = [Fault(*f) for f in runpy.run_path(path)["FAULTS"]]
    ids = [f.id for f in faults]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        raise ValueError(f"fault ids listed twice: {twice}")
    return faults


def _resolve(target: str):
    modname, _, attr = target.partition(":")
    if not modname or not attr:
        raise StaleFault(f"target {target!r} is not 'module:name'")
    module = importlib.import_module(modname)
    *path, name = attr.split(".")
    owner = module
    for part in path:
        owner = getattr(owner, part, None)
        if owner is None:
            raise StaleFault(f"{target}: {part!r} is not in {modname}")
    if not hasattr(owner, name):
        raise StaleFault(f"{target}: {name!r} is not there")
    return module, owner, name


def build(fault: Fault):
    """(owner, name, the faulty object) — nothing set yet. Raises StaleFault when it cannot be built as written."""
    module, owner, name = _resolve(fault.target)
    if fault.old is None:                                              # a constant: `new` is an expression
        env = {**vars(module), "re": re, "dataclasses": dataclasses}
        new = eval(fault.new, env)                                     # noqa: S307 — the tool's own fault files only
        before = getattr(owner, name)
        if new == before or (isinstance(new, re.Pattern) and isinstance(before, re.Pattern)
                             and (new.pattern, new.flags) == (before.pattern, before.flags)):
            raise StaleFault(f"{fault.id}: the new value of {fault.target} is the old one — the fault changes nothing")
        return owner, name, new
    fn = inspect.getattr_static(owner, name)
    wrap = type(fn) if isinstance(fn, (staticmethod, classmethod)) else None
    fn = fn.__func__ if wrap else fn
    if not inspect.isfunction(fn):
        raise StaleFault(f"{fault.id}: {fault.target} is a {type(fn).__name__}, not a function")
    src = textwrap.dedent(inspect.getsource(fn))
    if fault.old == WHOLE:
        new_src = textwrap.dedent(fault.new)
    elif fault.old == fault.new:
        raise StaleFault(f"{fault.id}: old and new are the same — the fault changes nothing")
    elif fault.old in src:
        new_src = src.replace(fault.old, fault.new, 1)
    else:
        raise StaleFault(f"{fault.id}: the snippet is not in {fault.target}: {fault.old!r}")
    if owner is not module and (re.search(r"\bsuper\(\)", new_src) or re.search(r"\bself\.__\w", new_src)):
        raise StaleFault(f"{fault.id}: a method using super() or a private name cannot be rebuilt outside its class")
    local: dict = {}
    exec(compile(new_src, inspect.getsourcefile(fn) or module.__file__, "exec"), vars(module), local)   # noqa: S102
    if name not in local:
        raise StaleFault(f"{fault.id}: the new source defines no {name!r}")
    new = local[name]
    if wrap and not isinstance(new, wrap):                             # the source's own decorator may wrap it already
        new = wrap(new)
    return owner, name, new


def apply(fault: Fault) -> None:
    owner, name, new = build(fault)
    setattr(owner, name, new)


def pytest_configure(config):
    """The plugin side: REDS_ID's fault from REDS_FAULTS swapped in before collection."""
    fid = os.environ.get("REDS_ID")
    if fid:
        faults = {f.id: f for f in load(os.environ["REDS_FAULTS"])}
        apply(faults[fid])


# ── the runner ───────────────────────────────────────────────────────────

Result = namedtuple("Result", "fault verdict red detail")             # verdict: caught | missed | stale | broken


def command(files) -> list[str]:
    """One run's pytest line (never named `pytest_…`: pytest reads such a name in a plugin as a hook)."""
    return [sys.executable, "-m", "pytest", "-p", "tests.tools.reds", "-x", "-q", "-p", "no:cacheprovider",
            "--no-header", "-rf", *files]


TIMED_OUT = 124                          # batch 6b: a run past its time limit — a hang is never green in CI


def run_files(faults_file: str, fid: str, files, run=subprocess.run, timeout: float = 300.0):
    """(pytest's exit code, the first failed test or None, the output's last line) for one fault ('' = none). A run
    past `timeout` seconds is stopped and answers TIMED_OUT (a fault that makes a test hang: batch 6b's lesson)."""
    env = {**os.environ, "REDS_FAULTS": os.path.abspath(faults_file), "REDS_ID": fid, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        p = run(command(files), env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return TIMED_OUT, None, f"timed out after {timeout:g} s"
    red = re.search(r"^FAILED (\S+)", p.stdout or "", re.M)
    lines = [ln for ln in ((p.stdout or "") + (p.stderr or "")).splitlines() if ln.strip()]
    return p.returncode, (red.group(1) if red else None), (lines[-1] if lines else "")


def judge(fault: Fault, faults_file: str, files, full=None, run=subprocess.run, timeout: float = 300.0) -> Result:
    """One fault's verdict: stale before any run; red on `files` = caught; a run that times out = caught (a hang);
    green → once on `full` (when given)."""
    try:
        build(fault)
    except StaleFault as e:
        return Result(fault, "stale", None, str(e))
    code, red, last = run_files(faults_file, fault.id, files, run, timeout)
    if code == 0 and full:
        code, red, last = run_files(faults_file, fault.id, full, run, timeout)
    if code == 1:
        return Result(fault, "caught", red, last)
    if code == TIMED_OUT:
        return Result(fault, "caught", "a test hung", last)
    if code == 0:
        return Result(fault, "missed", None, last)
    return Result(fault, "broken", None, f"pytest exit {code}: {last}")


def main(argv=None, run=subprocess.run, out=print) -> int:
    ap = argparse.ArgumentParser(prog="python -m tests.tools.reds", description=__doc__.split("\n\n")[1])
    ap.add_argument("faults")
    ap.add_argument("--files", nargs="+", required=True)
    ap.add_argument("--full", nargs="+", default=None, help="the CI list: a green fault is run on it once more")
    ap.add_argument("--only", default="", help="fault ids, comma separated")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=300.0, help="seconds a pytest run may take; past it = a hang")
    a = ap.parse_args(argv)
    faults = load(a.faults)
    if a.only:
        wanted = [s.strip() for s in a.only.split(",") if s.strip()]
        unknown = sorted(set(wanted) - {f.id for f in faults})
        if unknown:
            out(f"unknown fault ids: {unknown}")
            return 2
        faults = [f for f in faults if f.id in wanted]
    code, red, last = run_files(a.faults, "", a.files, run, a.timeout)
    if code != 0:
        why = f"RED without a fault — {red or last}" if code == 1 else f"BROKEN without a fault — pytest exit {code}: {last}"
        out(f"(no fault): {why}; nothing judged")
        return 2
    out(f"(no fault): green — {last}")
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        results = list(pool.map(lambda f: judge(f, a.faults, a.files, a.full, run, a.timeout), faults))
    for r in results:
        out(f"{r.fault.id}: {r.verdict.upper()}" + (f" — {r.red}" if r.red else f" — {r.detail}" if r.detail else ""))
    judged = [r for r in results if r.verdict in ("caught", "missed")]
    caught = sum(r.verdict == "caught" for r in judged)
    other = {v: sum(r.verdict == v for r in results) for v in ("stale", "broken")}
    pct = f"{100 * caught / len(judged):.1f} %" if judged else "n/a"
    out(f"caught {caught} / {len(judged)} ({pct}); stale {other['stale']}, broken {other['broken']}")
    return 0 if caught == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
