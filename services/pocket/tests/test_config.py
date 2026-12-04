"""Settings, compose and the twin's locks (spec §2; S24; mail 003 point 2; R14).

`docker-compose.yml` is read from /compose (mounted read-only on the twin and in CI, as every service's suite has it).
"""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from config import Settings

COMPOSE = Path("/compose/docker-compose.yml")
APP = Path(__file__).resolve().parent.parent
TWIN = "pocket-dev"
FORBIDDEN = re.compile(r"redis|token|api_key|secret_key|db_password|openrouter|anthropic|alpaca|finnhub|fred|edgar",
                       re.I)


def block(name: str) -> str:
    """One service block of docker-compose.yml as text: from `  <name>:` to the next service at that indent."""
    text = COMPOSE.read_text()
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [a-z][a-z0-9-]*:\n|^[a-z]|\Z)", text, re.S | re.M)
    assert m, f"no `{name}:` block in docker-compose.yml"
    return m.group(1)


def env_names(text: str) -> set:
    env = re.search(r"^    environment:\n((?:^      .*\n)+)", text, re.M)
    assert env, "no environment block"
    return set(re.findall(r"^      ([A-Z][A-Z0-9_]*):", env.group(1), re.M))


def test_code_defaults(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    s = Settings()
    assert (s.service_name, s.pocket_public_port, s.pocket_internal_port, s.pocket_events_enabled) == \
        ("pocket", 8008, 8009, False)
    assert s.pocket_public_url == "" and s.pocket_database_url.get_secret_value() == ""


def test_settings_hold_no_redis_token_or_vendor_key():
    names = list(Settings.model_fields)
    assert not [n for n in names if FORBIDDEN.search(n)]


@pytest.mark.parametrize("service", ["pocket", "pocket-dev"])
def test_every_setting_is_a_compose_line_and_nothing_else(service):
    names = env_names(block(service))
    assert names == {n.upper() for n in Settings.model_fields}          # S24 both ways
    assert not [n for n in names if FORBIDDEN.search(n)]
    text = block(service)
    assert "REDIS_URL" not in text and "DB_PASSWORD" not in text and "docker.sock" not in text
    assert "_TOKEN" not in text


@pytest.mark.parametrize("service,ports", [("pocket", ("8008", "8009")), ("pocket-dev", ("8018", "8019"))])
def test_compose_shape(service, ports):
    text = block(service)
    listed = re.search(r"^    ports:\n((?:^      - .*\n)+)", text, re.M)
    assert listed, "no ports block"
    published = re.findall(r'^      - "([^"]+)"', listed.group(1), re.M)
    assert published == [f"127.0.0.1:{ports[0]}:8008", f"127.0.0.1:{ports[1]}:8009"]
    mem = re.search(r"^    mem_limit: (\S+)", text, re.M).group(1)
    assert re.search(rf"^    memswap_limit: {re.escape(mem)}\b", text, re.M)
    for line in ("read_only: true", "cap_drop: [ALL]", "no-new-privileges:true", "max-size:", "healthcheck:"):
        assert line in text, (service, line)
    assert re.search(r"^    profiles: \[\"" + ("pocket" if service == "pocket" else "dev") + r"\"\]", text, re.M)


def test_every_twin_volume_is_read_only():
    """Review mail 014: Funnel may put the twin on the internet in a test; it must never write the repo's code."""
    listed = re.search(r"^    volumes:\n((?:^      - .*\n)+)", block("pocket-dev"), re.M)
    assert listed, "no volumes block"
    mounts = re.findall(r"^      - (\S+)", listed.group(1), re.M)
    assert mounts and all(m.endswith(":ro") for m in mounts), [m for m in mounts if not m.endswith(":ro")]
    assert "./services/pocket:/app:ro" in mounts
    assert "volumes:" not in block("pocket")                  # the prod block mounts nothing


def test_pytest_and_coverage_write_nothing_into_the_source():
    ini = (APP / "pytest.ini").read_text()
    assert "-p no:cacheprovider" in ini
    assert re.search(r"^data_file = /tmp/\.coverage$", (APP / ".coveragerc").read_text(), re.M)


def test_twin_locks_in_compose():
    text = block("pocket-dev")
    for line in ('POCKET_EVENTS_ENABLED: "false"', "SCANNER_URL: http://scanner-dev:8005",
                 "SCORER_URL: http://scorer-dev:8007", "REGIME_URL: http://market-regime-dev:8006",
                 "SERVICE_NAME: pocket-dev"):
        assert line in text, line
    # reviewer M3: the twin's secrets are read only from the POCKET_DEV_* lines (its own role on tradingfirm_dev),
    # prod's only from POCKET_* — asserted on the lines themselves, never on a comment
    for name in ("PUBLIC_URL", "DATABASE_URL", "VAPID_PRIVATE_KEY", "VAPID_PUBLIC_KEY", "VAPID_SUBJECT"):
        assert re.search(rf"^      POCKET_{name}: \$\{{POCKET_DEV_{name}:-\}}", text, re.M), name
        assert re.search(rf"^      POCKET_{name}: \$\{{POCKET_{name}:-\}}", block("pocket"), re.M), name


def test_twin_locks_in_its_own_environment():
    """The suite runs with the twin's environment (the twin itself, CI's job and the isolated runs pass it) — never
    skipped: a run without it fails here, so a lock dropped from compose or CI is seen."""
    assert os.environ.get("SERVICE_NAME") == TWIN, "run the suite with the twin's environment, as CI does"
    s = Settings()
    assert s.pocket_events_enabled is False
    assert (s.scanner_url, s.scorer_url, s.regime_url) == (
        "http://scanner-dev:8005", "http://scorer-dev:8007", "http://market-regime-dev:8006")
    db_url = s.pocket_database_url.get_secret_value()
    if db_url:                                   # set on the twin (C4); CI passes none
        parts = urlsplit(db_url)
        assert (parts.username, parts.path) == ("pocket_dev", "/tradingfirm_dev")


def test_no_host_or_mac_path_in_code():
    """R14: on a VPS only POCKET_PUBLIC_URL changes."""
    found = []
    for path in [*APP.glob("*.py"), *APP.glob("static/*")]:
        if path.suffix == ".png":
            continue
        text = path.read_text()
        for bad in (r"\bts\.net\b", r"/Users/", r"\blocalhost\b", r"\btradingfirm"):
            if re.search(bad, text):
                found.append(f"{path.name}: {bad}")
    assert found == []
