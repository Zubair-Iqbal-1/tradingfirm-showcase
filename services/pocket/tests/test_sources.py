"""The one door to the other services (spec §4.1; R2; mail 021 item 4): GET only, listed routes only, bounded answers,
numbers as Decimal, and every failure an `Unread` with words — never an empty answer. No network: MockTransport."""

import ast
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

import sources
from sources import NotServed, Sources, Unread
from tests.answers import MockServices, not_found, transport

APP = Path(__file__).resolve().parent.parent
BASES = {"regime": "http://regime.test", "scanner": "http://scanner.test"}


def make(services):
    return Sources(BASES, transport=transport(services))


async def test_sends_only_get_to_the_listed_route_with_its_query():
    services = MockServices({"/runs": {"runs": []}})
    got = await make(services).get("runs", date="2026-11-24")
    assert got == {"runs": []}
    assert services.requests == [("GET", "/runs", {"date": "2026-11-24"})]


def test_the_routes_are_these_and_no_scorer_route():
    """Mail 021: no scorer reads at all; the two-lane budget is gone with them."""
    assert {name: route[1] for name, route in sources.SOURCE_ROUTES.items()} == {
        "regime_day": "/regime/day", "narrative": "/narrative/reads", "runs": "/runs", "asks": "/asks",
        "chain": "/chain", "fall": "/fd1/day"}
    assert not hasattr(sources, "Budget")


async def test_a_query_name_not_listed_is_refused_before_any_request():
    services = MockServices()
    with pytest.raises(ValueError):
        await make(services).get("runs", ticker="TSTA")
    assert services.requests == []


def test_only_sources_opens_an_http_client():
    """R2: one module talks to the other services (push.py's pywebpush is the push door, not a service read)."""
    found = []
    for path in APP.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                if any(n and n.startswith(CLIENTS) for n in names):
                    found.append(path.name)
    assert sorted(set(found)) == ["push.py", "sources.py"]


CLIENTS = ("httpx", "requests", "aiohttp", "urllib.request", "http.client", "pywebpush")


async def test_numbers_come_back_as_decimal():
    services = MockServices({"/fd1/day": httpx.Response(200, content=b'{"trades": [{"entry": 230.09}]}')})
    got = await make(services).get("fall", date="2026-11-24")
    assert got["trades"][0]["entry"] == Decimal("230.09")


@pytest.mark.parametrize("answer,words,kind", [
    (httpx.Response(503, json={"detail": "busy"}), "answered 503", "wait"),
    (httpx.Response(422, json={"detail": "bad"}), "answered 422", "stop"),
    (httpx.Response(404, json={"detail": "2026-11-28 is not an XNYS session"}), "answered 404", "stop"),
    (httpx.Response(200, content=b"<html>"), "the answer is not JSON", "wait"),
    (httpx.Response(200, content=b"[1, 2]"), "the answer is not in the expected shape", "wait"),
    (httpx.Response(200, content=b"x" * (sources.BODY_MAX + 1)), "the answer is over 2 MB", "wait"),
    (httpx.ConnectError("refused"), "not reachable (ConnectError)", "wait"),
    (httpx.ReadTimeout("slow"), "no answer in time", "wait"),
])
async def test_every_failure_is_an_unread_with_words(answer, words, kind):
    src = make(MockServices({"/chain": answer}))
    with pytest.raises(Unread) as e:
        await src.get("chain", date="2026-11-24")
    assert (e.value.words, e.value.kind) == (words, kind)
    assert src.states["chain"].ok is False and src.states["chain"].failed_since is not None


async def test_n2_not_served_is_its_own_answer_and_any_other_route_404_is_a_failure():
    services = MockServices({"/narrative/reads": not_found(), "/runs": not_found()})
    src = make(services)
    with pytest.raises(NotServed):
        await src.get("narrative", session="2026-11-24")
    assert src.states["narrative"].failed_since is None          # not served yet is a wait on N2, not a failure
    with pytest.raises(Unread) as e:
        await src.get("runs", date="2026-11-24")
    assert not isinstance(e.value, NotServed) and e.value.words == "the route is not served (404)"
    assert src.states["runs"].failed_since is not None


async def test_an_unset_address_is_said_and_sends_nothing():
    services = MockServices()
    src = Sources({"regime": "", "scanner": "http://scanner.test"}, transport=transport(services))
    with pytest.raises(Unread, match="address is not set"):
        await src.get("regime_day", session="2026-11-24")
    assert services.requests == []


async def test_a_good_read_after_a_failure_clears_it_and_counts_each_get():
    services = MockServices({"/runs": httpx.ConnectError("refused")})
    src = make(services)
    with pytest.raises(Unread):
        await src.get("runs", date="2026-11-24")
    services.answers["/runs"] = {"runs": []}
    await src.get("runs", date="2026-11-24")
    st = src.states["runs"]
    assert (st.ok, st.failed_since, st.last_words) == (True, None, None) and st.last_good_at is not None
    assert src.sent["runs"] == 2
