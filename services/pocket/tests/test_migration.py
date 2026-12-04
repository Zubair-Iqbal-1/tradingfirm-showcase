"""Migration 038 as text (its SQL runs twice on Postgres in tests/pg): re-runnable, every state column with a CHECK,
no password, the grants only on schema `pocket` and by the database's name."""

import re
from pathlib import Path

SQL = Path("/migrations/038_pocket.sql").read_text()


def test_every_create_is_if_not_exists():
    creates = re.findall(r"CREATE (SCHEMA|TABLE|INDEX|UNIQUE INDEX)\s+(\S+)", SQL)
    assert creates and all(name.upper() == "IF" for _kind, name in creates)


def test_no_plain_insert_seed():
    for stmt in re.findall(r"INSERT INTO[^;]+;", SQL):
        assert "ON CONFLICT" in stmt


def test_roles_are_created_guarded_and_nologin_with_no_password():
    assert "CREATE ROLE pocket_app NOLOGIN" in SQL and "CREATE ROLE pocket_dev NOLOGIN" in SQL
    assert "IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pocket_app')" in SQL
    assert not re.search(r"PASSWORD\s+['\"$]", SQL, re.I) and not re.search(r"\bWITH\s+LOGIN\b", SQL, re.I)


def test_grants_only_schema_pocket_by_database_name():
    grants = re.findall(r"GRANT [^']+'", SQL)
    assert grants and all("SCHEMA pocket" in g for g in grants)
    assert "LIKE '%\\_dev' ESCAPE '\\'" in SQL
    assert "REVOKE ALL ON SCHEMA pocket FROM PUBLIC" in SQL
    assert not re.search(r"GRANT\s+CREATE", SQL) and "public." not in SQL


def test_every_state_column_has_its_check():
    assert "state IN ('on', 'off')" in SQL
    assert "state IN ('queued', 'sending', 'sent', 'failed', 'gone')" in SQL
    assert "kind IN ('state', 'winners', 'winner', 'fall')" in SQL
    assert "attempts BETWEEN 0 AND 4" in SQL
    assert "length(token_sha256) = 32" in SQL and "length(p256dh) = 65" in SQL and "length(auth) = 16" in SQL


def test_the_sender_reads_use_partial_indexes():
    assert "ON pocket.sends (next_at) WHERE state = 'queued'" in SQL
    assert "ON pocket.sends (claimed_at) WHERE state = 'sending'" in SQL
