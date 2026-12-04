"""No token in any log line (spec §13 item 2; mail 008 note 1): the real uvicorn config the service starts with, a real
server on a loopback port, a full request cycle — a page, a write, a 404, a 429 and a raised error — and every record
of the root, `uvicorn`, `uvicorn.error`, `uvicorn.access` and `pocket` loggers captured."""

import asyncio
import logging

import httpx
import uvicorn

import db
import main
from config import Settings
from limits import Limits
from tests.conftest import TOKEN_ALPHA, StubRuntime
from tests.fakes import FakePool
from tests.keys import AUTH, P256DH

SUB = {"endpoint": "https://web.push.apple.com/QWxpY2U", "keys": {"p256dh": P256DH, "auth": AUTH}}
LOGGERS = ("", "uvicorn", "uvicorn.error", "uvicorn.access", "pocket", "pocket.guard", "pocket.public")


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        if record.name.startswith(("httpx", "httpcore")):
            return                          # the test's own client (it prints the URLs it asks); never the service
        text = record.getMessage()
        if record.exc_text:
            text += "\n" + record.exc_text
        if record.exc_info:
            text += "\n" + logging.Formatter().formatException(record.exc_info)
        self.lines.append(f"{record.name} {text}")


def test_redact_replaces_a_token_path_with_its_short_name():
    from logsafe import redact
    from tokens import short
    assert redact(f"GET /k/{TOKEN_ALPHA}/app.js 200") == f"GET /k/{short(TOKEN_ALPHA)}/app.js 200"
    assert redact("GET /k/short/ 404") == "GET /k/short/ 404"


def test_a_traceback_naming_a_token_is_redacted():
    """Reviewer V16: an exception whose words name /k/<token> is redacted in the handler's output, and the record's
    own traceback text every later handler prints is the redacted one."""
    import io
    from logsafe import RedactTokens
    from tokens import short
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.addFilter(RedactTokens())
    logger = logging.getLogger("pocket.test_redact")
    logger.addHandler(handler)
    logger.propagate = False
    try:
        try:
            raise ValueError(f"no route for /k/{TOKEN_ALPHA}/x")
        except ValueError:
            logger.exception("a request failed")
    finally:
        logger.removeHandler(handler)
    text = out.getvalue()
    assert TOKEN_ALPHA not in text and f"/k/{short(TOKEN_ALPHA)}/x" in text and "a request failed" in text


def test_log_config_drops_uvicorns_access_logger_and_redacts_every_handler():
    cfg = main.LOG_CONFIG
    assert cfg["loggers"]["uvicorn.access"]["filters"] == ["drop"] and cfg["loggers"]["uvicorn.access"]["handlers"] == []
    assert all("redact" in h.get("filters", []) for h in cfg["handlers"].values())
    assert cfg["filters"]["drop"]["()"] == "logsafe.DropAll"


def test_the_real_configs_switch_the_access_log_and_server_header_off():
    pub, internal_app = main.apps(StubRuntime(FakePool()), Limits(), Settings())
    for cfg in main.configs(pub, internal_app, Settings()):
        assert cfg.access_log is False and cfg.server_header is False and cfg.proxy_headers is False
        assert cfg.log_config is main.LOG_CONFIG and cfg.lifespan == "off"
    public_cfg = main.configs(pub, internal_app, Settings())[0]
    assert (public_cfg.limit_concurrency, public_cfg.timeout_keep_alive) == (64, 5)


async def test_token_never_in_logs(monkeypatch):
    pool = FakePool({db.COUNTS_SQL: {"links_on": 1, "links_off": 0, "subscriptions": 0}})
    runtime = StubRuntime(pool)
    s = Settings(pocket_public_port=0, pocket_internal_port=0, pocket_vapid_public_key="BKey")
    pub, internal_app = main.apps(runtime, Limits(), s)
    public_cfg, _ = main.configs(pub, internal_app, s)            # applies the service's own log config
    cap = Capture()
    for name in LOGGERS:
        logger = logging.getLogger(name)
        logger.addHandler(cap)
        monkeypatch.setattr(logger, "level", logging.DEBUG)       # anything uvicorn tried to log would be caught

    async def boom(*_a, **_k):
        raise RuntimeError("a raised error inside a route")
    monkeypatch.setattr(db, "save_subscription", boom)
    server = uvicorn.Server(public_cfg)
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=5) as c:
            assert (await c.get(f"/k/{TOKEN_ALPHA}/")).status_code == 200
            assert (await c.get(f"/k/{TOKEN_ALPHA}/nothing")).status_code == 404
            assert (await c.get(f"/k/{TOKEN_ALPHA[:-1]}x/")).status_code == 404          # a guessed token
            assert (await c.post(f"/k/{TOKEN_ALPHA}/subscription", json=SUB)).status_code == 500
            codes = [(await c.get(f"/k/{TOKEN_ALPHA}/app.css")).status_code for _ in range(45)]
            assert 429 in codes
    finally:
        server.should_exit = True
        await task
        for name in LOGGERS:
            logging.getLogger(name).removeHandler(cap)
    joined = "\n".join(cap.lines)
    assert "a raised error inside a route" in joined                 # the capture really saw the error path
    assert TOKEN_ALPHA not in joined and TOKEN_ALPHA[:-1] not in joined
    assert "/k/" not in joined
