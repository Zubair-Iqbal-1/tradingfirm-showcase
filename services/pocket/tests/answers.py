"""
Built answers in the shapes the services serve (read from the routes' code and the recordings of 5.11 and 24.11 in the
git-ignored `data/pocket-recorded/`; no recorded row is committed). Every number and name here is made up; the keys
and nesting are the services'. `MockServices` answers `sources.Sources` through `httpx.MockTransport` — no network.
"""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx

UTC = timezone.utc
#: Mon 23.11.2026 and Tue 24.11.2026: New York is on winter time (open 14:30 UTC, close 21:00 UTC).
MON, TUE, WED = date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25)


def at(day: date, hh: int, mm: int = 0) -> str:
    """An instant in UTC as the services write it."""
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=UTC).isoformat()


def check(id_, kind, slot, state, **extra):
    return {"id": id_, "kind": kind, "session": None, "slotAt": slot, "checkedAt": slot, "state": state,
            "score": 40, "reason": "made up", "optionsHash": "0" * 64, **extra}


def regime_day(session: date, checks=(), night=()):
    return {"session": session.isoformat(), "bounds": {}, "stored": bool(checks or night), "since": None, "span": {},
            "checks": list(checks), "night": list(night), "sessionRow": None, "optionSets": {}, "minutes": [],
            "newest": {}}


def plan(entry="48.20", stop="45.90", t1="51.65", t2="54.00", hold=5):
    targets = [{"r": 1.5, "basis": "made up", "price": Decimal(t1)}]
    if t2 is not None:
        targets.append({"r": 2.5, "basis": "made up", "price": Decimal(t2)})
    return {"stop": Decimal(stop), "entry": Decimal(entry), "targets": targets, "horizonDays": hold,
            "disasterLine": Decimal("40.00"), "overhead": [], "stopBasis": "made up", "waitFor": None,
            "extended": False}


def ask(run_id, ticker, started, *, kind="morning", verdict="go", the_plan=None, rejected=None, earnings=None,
        name=None, reentry=None, finished=None):
    return {"id": f"ask-{ticker}", "runId": run_id, "ticker": ticker, "kind": kind, "startedAt": started,
            "finishedAt": finished or started, "verdictId": f"v-{ticker}", "verdict": verdict, "confidence": 58,
            "costUsd": {"usd": 0.02}, "aiEarnings": earnings, "name": name or f"{ticker} Holdings Inc. Common Stock",
            "reentryPass": reentry, "scannerPlan": {"sizeShares": 120},
            "answer": {"verdict": {"plan": the_plan if the_plan is not None else plan(), "thesis": "made up"},
                       "planRejection": rejected, "model": "made-up-model", "askCostUsd": 0.02}}


def runs(*items):
    return {"runs": [{"id": i, "kind": k, "state": s, "sessionDate": None, "presets": [], "picks": 3}
                     for i, k, s in items]}


def step(state, *, finished=None, updated=None, next_at=None, run_id=None, reason=None):
    return {"step": "asks", "state": state, "attempts": 0, "next_at": next_at, "started_at": None,
            "finished_at": finished, "reason": reason, "regime": None, "run_id": run_id, "failed_checks": [],
            "detail": {}, "updated_at": updated or finished}


def chain(enabled=True, **steps):
    return {"date": None, "beat": None, "enabled": enabled, "lastWriteError": None, "lastError": None,
            "steps": dict(steps)}


def fd1(day_state=None, trades=(), read_at=None, reason=None):
    day = None if day_state is None else {"state": day_state, "reason": reason, "trigger": "qqq_premarket",
                                          "readAt": read_at, "options": {"fd1TopN": 20}}
    return {"date": None, "listA": [], "checks": [], "steps": {},
            "trades": [{"ticker": t, "entry": Decimal(b), "target": Decimal(tg), "stop": Decimal(st),
                        "atrUsd": 1.2, "exitState": "open"} for t, b, tg, st in trades],
            "day": day}


def not_found():
    return httpx.Response(404, json={"detail": "Not Found"})


class MockServices:
    """Answers by path + query: `answers[(path, frozenset(query items))]`, or `answers[path]` for any query. Every
    request is recorded; an exception value is raised (a transport failure), an `httpx.Response` returned as it is."""

    def __init__(self, answers=None):
        self.answers = dict(answers or {})
        self.requests: list = []

    def set(self, path, value, **query):
        self.answers[(path, frozenset((k, str(v)) for k, v in query.items()))] = value

    def __call__(self, request: httpx.Request):
        query = frozenset(request.url.params.multi_items())
        self.requests.append((request.method, request.url.path, dict(query)))
        value = self.answers.get((request.url.path, query), self.answers.get(request.url.path))
        if value is None:
            return httpx.Response(404, json={"detail": f"nothing set for {request.url.path}"})
        if isinstance(value, BaseException):
            raise value
        if isinstance(value, httpx.Response):
            return value
        # a Decimal goes out as a JSON number, as the services write their prices (pocket parses it back as Decimal)
        return httpx.Response(200, content=json.dumps(value, default=lambda o: float(o) if isinstance(o, Decimal)
                                                      else str(o)).encode())

    def count(self, path=None):
        return sum(1 for _m, p, _q in self.requests if path is None or p == path)


def transport(services: MockServices) -> httpx.MockTransport:
    return httpx.MockTransport(services)


def plus(iso: str, minutes: int) -> str:
    return (datetime.fromisoformat(iso) + timedelta(minutes=minutes)).isoformat()
