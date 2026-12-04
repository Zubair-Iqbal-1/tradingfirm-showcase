-- TradingFirm — PocketTrading's own schema (part pocket-trading, spec docs/specs/pocket-trading.md §9).
--
-- Re-runnable (CLAUDE.md "Migrations must be re-runnable"): IF NOT EXISTS everywhere, the roles and the one seed row
-- guarded, the grants idempotent. Applied to prod only by the part's deploy step (G15), to tradingfirm_dev by
-- scripts/dev-db.sh.
--
-- The two roles (spec §9.4): `pocket_app` (prod) and `pocket_dev` (the twin), NOLOGIN here — scripts/pocket_secrets.sh
-- gives one its LOGIN password on the owner's click, through psql's stdin, never in this file. Roles are cluster-wide, so
-- both are created wherever this runs; the grants are per database: a database whose name ends in `_dev` grants
-- `pocket_dev`, any other grants `pocket_app` — only USAGE on schema `pocket` and the table rights below, nothing on
-- any other schema, no CREATE anywhere.

CREATE SCHEMA IF NOT EXISTS pocket;
REVOKE ALL ON SCHEMA pocket FROM PUBLIC;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pocket_app') THEN
        CREATE ROLE pocket_app NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pocket_dev') THEN
        CREATE ROLE pocket_dev NOLOGIN;
    END IF;
END
$$;

-- One row per private link. Only the token's SHA-256 is stored (R4); the token itself is printed once by the links
-- script and never kept.
CREATE TABLE IF NOT EXISTS pocket.links (
    id            BIGSERIAL   PRIMARY KEY,
    name          TEXT        NOT NULL CHECK (length(name) BETWEEN 1 AND 40),
    token_sha256  BYTEA       NOT NULL CHECK (length(token_sha256) = 32),
    state         TEXT        NOT NULL DEFAULT 'on' CHECK (state IN ('on', 'off')),
    made_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at  TIMESTAMPTZ,
    off_at        TIMESTAMPTZ,
    UNIQUE (token_sha256),
    UNIQUE (name)
);

-- One row, bumped by the links script in the same transaction as every make / on / off: the service re-reads its
-- in-memory token set when `n` changes (spec §5: no database read per request).
CREATE TABLE IF NOT EXISTS pocket.links_version (
    one  BOOLEAN PRIMARY KEY DEFAULT true CHECK (one),
    n    BIGINT  NOT NULL DEFAULT 0
);
INSERT INTO pocket.links_version (one, n) VALUES (true, 0) ON CONFLICT (one) DO NOTHING;

-- A phone's push subscription (the bell). Its endpoint is accepted only on the three push services' hosts
-- (pocket/push_hosts.py); at most 5 a link (the service keeps the newest 5).
CREATE TABLE IF NOT EXISTS pocket.subscriptions (
    id               BIGSERIAL   PRIMARY KEY,
    link_id          BIGINT      NOT NULL REFERENCES pocket.links (id) ON DELETE CASCADE,
    endpoint         TEXT        NOT NULL CHECK (length(endpoint) BETWEEN 1 AND 1024),
    endpoint_sha256  BYTEA       NOT NULL CHECK (length(endpoint_sha256) = 32),
    p256dh           BYTEA       NOT NULL CHECK (length(p256dh) = 65),
    auth             BYTEA       NOT NULL CHECK (length(auth) = 16),
    made_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_ok_at       TIMESTAMPTZ,
    UNIQUE (endpoint_sha256)
);
CREATE INDEX IF NOT EXISTS subscriptions_link_idx ON pocket.subscriptions (link_id);

-- One row per decided event (spec §8.3); its key is events.key's one function.
CREATE TABLE IF NOT EXISTS pocket.events (
    key          TEXT        PRIMARY KEY CHECK (length(key) BETWEEN 1 AND 200),
    session      DATE        NOT NULL,
    kind         TEXT        NOT NULL CHECK (kind IN ('state', 'winners', 'winner', 'fall')),
    at           TIMESTAMPTZ NOT NULL,
    noticed_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    late         BOOLEAN     NOT NULL DEFAULT false,
    body         JSONB       NOT NULL
);
CREATE INDEX IF NOT EXISTS events_session_idx ON pocket.events (session);

-- One row per event × subscription (spec §8.4): claimed before the send, at most once.
CREATE TABLE IF NOT EXISTS pocket.sends (
    event_key        TEXT        NOT NULL REFERENCES pocket.events (key) ON DELETE CASCADE,
    subscription_id  BIGINT      NOT NULL REFERENCES pocket.subscriptions (id) ON DELETE CASCADE,
    state            TEXT        NOT NULL DEFAULT 'queued'
                                 CHECK (state IN ('queued', 'sending', 'sent', 'failed', 'gone')),
    attempts         SMALLINT    NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 4),
    next_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    claimed_at       TIMESTAMPTZ,
    last_words       TEXT        CHECK (last_words IS NULL OR length(last_words) <= 300),
    sent_at          TIMESTAMPTZ,
    PRIMARY KEY (event_key, subscription_id)
);
CREATE INDEX IF NOT EXISTS sends_queued_idx ON pocket.sends (next_at) WHERE state = 'queued';
CREATE INDEX IF NOT EXISTS sends_sending_idx ON pocket.sends (claimed_at) WHERE state = 'sending';

-- The grants, in this database only (spec §9.4).
DO $$
DECLARE
    who TEXT := CASE WHEN current_database() LIKE '%\_dev' ESCAPE '\' THEN 'pocket_dev' ELSE 'pocket_app' END;
BEGIN
    EXECUTE format('GRANT USAGE ON SCHEMA pocket TO %I', who);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA pocket TO %I', who);
    EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA pocket TO %I', who);
END
$$;
