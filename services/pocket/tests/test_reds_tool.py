"""
TradingFirm — sec-filings fix chunk A (X130 = the standards' tool T1): the in-memory breakage harness
`tests/tools/reds.py` itself. No network and no subprocess: every swap runs on a throwaway module written to
`tmp_path`, and the runner's pytest calls are a fake that records what it was asked.
"""

import importlib
import subprocess
import sys

import pytest

from tests.tools import reds

MOD = '''
import re
LIMIT = 50
WORDS = re.compile(r"\\bcboe\\b", re.I)


def cap(n):
    return min(n, LIMIT)


def uses_cap(n):
    return cap(n) + 1


def twice(n):
    a = n + 1
    b = n + 1
    return a * 10 + b


class Budget:
    def __init__(self, n, cap: int = LIMIT):
        self.n, self.cap = n, cap

    def take(self):
        if self.n >= self.cap:
            return False
        self.n += 1
        return True

    @staticmethod
    def name():
        return "budget"
'''


@pytest.fixture
def mod(tmp_path, monkeypatch):
    (tmp_path / "reds_target.py").write_text(MOD)
    monkeypatch.syspath_prepend(str(tmp_path))
    sys.modules.pop("reds_target", None)
    yield importlib.import_module("reds_target")
    sys.modules.pop("reds_target", None)


def test_a_snippet_swap_reaches_every_caller_in_the_module(mod):
    """`cap` rebuilt with `max` in the module's own globals: its caller `uses_cap`, which looks the name up in the
    module, gets the fault too (50 → 60 + 1)."""
    reds.apply(reds.Fault("a", "reds_target:cap", "min(n, LIMIT)", "max(n, LIMIT)"))
    assert (mod.cap(10), mod.uses_cap(60)) == (50, 61)


def test_a_snippet_found_twice_is_replaced_once(mod):
    """r1 B3: the docstring's "replaced once" — `twice` holds `n + 1` two times; only the first becomes `n + 2`, so
    twice(0) = 2 × 10 + 1 = 21 (every match swapped would give 22)."""
    reds.apply(reds.Fault("once", "reds_target:twice", "n + 1", "n + 2"))
    assert mod.twice(0) == 21


def test_a_method_and_a_staticmethod_are_swapped_on_their_class(mod):
    reds.apply(reds.Fault("b", "reds_target:Budget.take", "if self.n >= self.cap:", "if False:"))
    assert mod.Budget(5, cap=5).take() is True                         # the cap no longer holds
    reds.apply(reds.Fault("c", "reds_target:Budget.name", "*", "def name():\n    return 'y'\n"))
    assert mod.Budget.name() == "y" and isinstance(vars(mod.Budget)["name"], staticmethod)
    reds.apply(reds.Fault("d", "reds_target:Budget.name", "*", "@staticmethod\ndef name():\n    return 'z'\n"))
    assert mod.Budget.name() == "z"                                    # its own decorator: never wrapped twice


def test_a_constant_is_read_at_call_time_but_a_default_is_held_by_its_def(mod):
    """Why review 067's cap fault swaps `DocBudget.__init__`: a constant swapped in memory reaches `cap` (read at call
    time), not a default argument bound when the def ran."""
    reds.apply(reds.Fault("e", "reds_target:LIMIT", None, "51"))
    assert mod.cap(60) == 51 and mod.Budget(0).cap == 50
    reds.apply(reds.Fault("f", "reds_target:WORDS", None, 're.compile(WORDS.pattern.replace("cboe", "nyse"), re.I)'))
    assert mod.WORDS.search("to the NYSE") and not mod.WORDS.search("to Cboe")


@pytest.mark.parametrize("fault, words", [
    (reds.Fault("g", "reds_target:cap", "min(n, 99)", "max(n, 99)"), "the snippet is not in"),
    (reds.Fault("h", "reds_target:cap", "min(n, LIMIT)", "min(n, LIMIT)"), "changes nothing"),
    (reds.Fault("i", "reds_target:LIMIT", None, "50"), "changes nothing"),
    (reds.Fault("j", "reds_target:WORDS", None, 're.compile(WORDS.pattern, re.I)'), "changes nothing"),
    (reds.Fault("k", "reds_target:gone", "x", "y"), "is not there"),
    (reds.Fault("l", "reds_target:Gone.take", "x", "y"), "is not in"),
    (reds.Fault("m", "reds_target", "x", "y"), "is not 'module:name'"),
    (reds.Fault("n", "reds_target:LIMIT", "x", "y"), "not a function"),
])
def test_a_stale_fault_is_said_and_never_applied(mod, fault, words):
    with pytest.raises(reds.StaleFault, match=words):
        reds.build(fault)
    assert (mod.cap(60), mod.LIMIT, mod.WORDS.pattern) == (50, 50, r"\bcboe\b")


def test_build_alone_sets_nothing(mod):
    owner, name, new = reds.build(reds.Fault("o", "reds_target:cap", "min(n, LIMIT)", "max(n, LIMIT)"))
    assert (owner, name, new(1)) == (mod, "cap", 50) and mod.cap(1) == 1


def test_load_refuses_an_id_listed_twice(tmp_path):
    good = tmp_path / "good.py"
    good.write_text('FAULTS = [("a", "m:f", "x", "y"), ("b", "m:C", None, "1")]\n')
    assert reds.load(str(good)) == [reds.Fault("a", "m:f", "x", "y"), reds.Fault("b", "m:C", None, "1")]
    twice = tmp_path / "twice.py"
    twice.write_text('FAULTS = [("a", "m:f", "x", "y"), ("a", "m:g", "x", "y")]\n')
    with pytest.raises(ValueError, match=r"\['a'\]"):
        reds.load(str(twice))


def test_the_plugin_applies_its_id_only(mod, tmp_path, monkeypatch):
    faults = tmp_path / "f.py"
    faults.write_text('FAULTS = [("cap-max", "reds_target:cap", "min(n, LIMIT)", "max(n, LIMIT)"),'
                      ' ("limit-1", "reds_target:LIMIT", None, "1")]\n')
    monkeypatch.delenv("REDS_ID", raising=False)
    reds.pytest_configure(None)
    assert mod.cap(60) == 50                                           # no id: nothing swapped
    monkeypatch.setenv("REDS_FAULTS", str(faults))
    monkeypatch.setenv("REDS_ID", "cap-max")
    reds.pytest_configure(None)
    assert mod.cap(10) == 50 and mod.LIMIT == 50                       # its fault only, not the other


# ── the runner, on a fake pytest ─────────────────────────────────────────

class FakeRun:
    """Answers each pytest call by (REDS_ID, the files' first name) → exit code; records what was asked."""

    def __init__(self, codes):
        self.codes, self.calls = codes, []

    def __call__(self, cmd, env, capture_output, text, timeout=None):
        files = cmd[cmd.index("-rf") + 1:]
        self.calls.append((env["REDS_ID"], files, env["PYTHONDONTWRITEBYTECODE"], cmd))
        code = self.codes.get((env["REDS_ID"], files[0]), self.codes.get(env["REDS_ID"], 0))
        if code == "hang":                                            # batch 6b: a fault that makes a test hang
            raise subprocess.TimeoutExpired(cmd, timeout)
        out = "FAILED tests/test_x.py::test_red - assert 1 == 2\n1 failed, 3 passed\n" if code == 1 else "4 passed\n"
        return subprocess.CompletedProcess(cmd, code, out, "")


@pytest.fixture
def faults_file(mod, tmp_path):
    p = tmp_path / "faults.py"
    p.write_text('FAULTS = [("caught", "reds_target:cap", "min(n, LIMIT)", "max(n, LIMIT)"),'
                 ' ("missed", "reds_target:LIMIT", None, "51"),'
                 ' ("stale", "reds_target:cap", "min(n, 7)", "max(n, 7)")]\n')
    return str(p)


def test_each_verdict_of_one_fault(faults_file):
    f = {x.id: x for x in reds.load(faults_file)}
    run = FakeRun({"caught": 1, "missed": 0, "broken": 3})
    caught = reds.judge(f["caught"], faults_file, ["tests/a.py"], run=run)
    assert (caught.verdict, caught.red) == ("caught", "tests/test_x.py::test_red")
    assert reds.judge(f["missed"], faults_file, ["tests/a.py"], run=run).verdict == "missed"
    stale = reds.judge(f["stale"], faults_file, ["tests/a.py"], run=run)
    assert stale.verdict == "stale" and [c[0] for c in run.calls] == ["caught", "missed"]   # stale: never run
    broken = reds.judge(f["caught"]._replace(id="broken"), faults_file, ["tests/a.py"], run=run)
    assert broken.verdict == "broken" and "pytest exit 3" in broken.detail
    cmd = run.calls[0][3]
    assert {"-x", "-p", "tests.tools.reds", "no:cacheprovider"} <= set(cmd) and run.calls[0][2] == "1"


def test_a_run_that_hangs_is_stopped_and_caught(faults_file):
    """Batch 6b: a fault that makes a test hang (the heartbeat task never cancelled) — the run is stopped at
    `--timeout` and the fault counts as caught, "a test hung"; a hang without a fault stops the set."""
    f = {x.id: x for x in reds.load(faults_file)}
    r = reds.judge(f["caught"], faults_file, ["tests/a.py"], run=FakeRun({"caught": "hang"}), timeout=7)
    assert (r.verdict, r.red, r.detail) == ("caught", "a test hung", "timed out after 7 s")
    lines = []
    assert reds.main([faults_file, "--files", "tests/a.py", "--timeout", "7"], run=FakeRun({"": "hang"}),
                     out=lines.append) == 2
    assert lines == ["(no fault): BROKEN without a fault — pytest exit 124: timed out after 7 s; nothing judged"]


def test_a_green_fault_is_run_once_on_the_full_list_before_it_counts_as_missed(faults_file):
    f = {x.id: x for x in reds.load(faults_file)}
    run = FakeRun({("missed", "tests/a.py"): 0, ("missed", "tests/ci_1.py"): 1})
    r = reds.judge(f["missed"], faults_file, ["tests/a.py"], full=["tests/ci_1.py", "tests/ci_2.py"], run=run)
    assert r.verdict == "caught" and [c[1] for c in run.calls] == [["tests/a.py"], ["tests/ci_1.py", "tests/ci_2.py"]]
    run2 = FakeRun({"caught": 1})
    reds.judge(f["caught"], faults_file, ["tests/a.py"], full=["tests/ci_1.py"], run=run2)
    assert len(run2.calls) == 1                                        # a red fault is never run again


def test_main_counts_and_exits(faults_file):
    lines = []
    code = reds.main([faults_file, "--files", "tests/a.py"], run=FakeRun({"caught": 1}), out=lines.append)
    assert code == 1 and lines[0].startswith("(no fault): green")
    assert lines[-1] == "caught 1 / 2 (50.0 %); stale 1, broken 0"
    assert "caught: CAUGHT — tests/test_x.py::test_red" in lines and any(ln.startswith("missed: MISSED") for ln in lines)
    lines = []
    assert reds.main([faults_file, "--files", "tests/a.py", "--only", "caught"], run=FakeRun({"caught": 1}),
                     out=lines.append) == 0
    assert lines[-1] == "caught 1 / 1 (100.0 %); stale 0, broken 0"
    # r1 B3: "exit 0 only when every fault is caught" — every judged fault caught but one stale → exit 1
    lines = []
    assert reds.main([faults_file, "--files", "tests/a.py", "--only", "caught,stale"], run=FakeRun({"caught": 1}),
                     out=lines.append) == 1
    assert lines[-1] == "caught 1 / 1 (100.0 %); stale 1, broken 0"


def test_main_refuses_a_red_tree_and_an_unknown_id(faults_file):
    lines = []
    run = FakeRun({"": 1})
    assert reds.main([faults_file, "--files", "tests/a.py"], run=run, out=lines.append) == 2
    assert lines == ["(no fault): RED without a fault — tests/test_x.py::test_red; nothing judged"]
    assert [c[0] for c in run.calls] == [""]                           # no fault judged on a red tree
    lines = []
    assert reds.main([faults_file, "--files", "tests/a.py"], run=FakeRun({"": 3}), out=lines.append) == 2
    assert lines == ["(no fault): BROKEN without a fault — pytest exit 3: 4 passed; nothing judged"]
    assert not [n for n in vars(reds) if n.startswith("pytest_") and n != "pytest_configure"]   # no stray hook name
    lines = []
    assert reds.main([faults_file, "--files", "tests/a.py", "--only", "nope"], run=FakeRun({}), out=lines.append) == 2
    assert lines == ["unknown fault ids: ['nope']"]
