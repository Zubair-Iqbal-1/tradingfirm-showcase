# PocketTrading (spec docs/specs/pocket-trading.md §2). Four stages, market-regime's shape:
#   base    — runtime Python deps from requirements.lock (every hash checked), a non-root user; no application code
#   dev     — base + the dev lock (pytest, pip-audit). No `COPY . .`: compose mounts the source over /app (pocket-dev)
#   pgcheck — dev + Postgres 16, for tests/pg with no network (T2; built by hand, the owner's click)
#   prod    — base + the application code, owned by root and read-only to the service's user. Last stage.
# The base image is pinned by tag and digest (S34; its renewal line is in docs/runbook.md).
FROM python:3.12-slim@sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea AS base

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock \
    && useradd --create-home --uid 10001 pocket


FROM base AS dev

COPY requirements-dev.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements-dev.lock

USER 10001
EXPOSE 8008 8009

HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8009/health', timeout=3)" || exit 1

# One process, two servers (public 8008, internal 8009): main.py starts both; one poller and one sender (S9).
CMD ["python", "main.py"]


# pgcheck (the 95 standards' T2 for pocket; market-regime's stage, copied): the dev stage + Postgres 16 from the
# PostgreSQL project's apt repository, run as a non-root user (initdb refuses root). Never deployed and never built by
# compose: scripts/pgcheck-pocket.sh runs tests/pg in it with no network and the tree read-only. Built by hand (an
# image build — the owner's click):
#   docker build --target pgcheck -t pgcheck-pocket:local services/pocket
FROM dev AS pgcheck

USER root
ARG PGDG_FINGERPRINT=B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && install -d /usr/share/postgresql-common/pgdg /etc/postgresql-common \
    && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
       https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && listing=$(GNUPGHOME="$(mktemp -d)" gpg --batch --show-keys --with-colons \
       /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc) \
    && pubs=$(printf '%s\n' "$listing" | awk -F: '$1 == "pub" {n++} END {print n + 0}') \
    && got=$(printf '%s\n' "$listing" | awk -F: '$1 == "pub" {p = 1; next} p && $1 == "fpr" {print $10; exit}') \
    && echo "PostgreSQL apt key file: ${pubs} primary key(s), fingerprint ${got:-none}" \
    && if [ "$pubs" != 1 ] || [ "$got" != "$PGDG_FINGERPRINT" ]; then \
         echo "not exactly the pinned ${PGDG_FINGERPRINT}: the key file is not trusted, the build stops" >&2; exit 1; fi \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-16 \
    && apt-get purge -y curl gnupg && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

ENV PATH=/usr/lib/postgresql/16/bin:$PATH
USER 10001
HEALTHCHECK NONE
CMD ["bash", "/app/tests/pg/pgcheck_inner.sh"]


FROM base AS prod

COPY . .
USER 10001
EXPOSE 8008 8009

HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8009/health', timeout=3)" || exit 1

CMD ["python", "main.py"]
