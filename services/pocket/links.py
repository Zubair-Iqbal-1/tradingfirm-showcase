"""
TradingFirm — make, list and switch off the private links, on the Mac only (spec docs/specs/pocket-trading.md §5, R4).

Run by the owner in their own Terminal, never through a chat (the token would enter its transcript):
    docker exec -it tf-pocket python -m links make "Alpha"
    docker exec -it tf-pocket python -m links list
    docker exec -it tf-pocket python -m links off "Alpha"
    docker exec -it tf-pocket python -m links on "Alpha"
`make` prints the link once, to that terminal only — never a log, a file or a mail (G14). `off` switches the link off
and deletes its subscriptions in one transaction, so its notifications stop at once; the service drops it from its
token set within 5 seconds. Every change bumps `pocket.links_version` in the same transaction.
"""

import asyncio
import re
import sys

import asyncpg

import db
import tokens
from config import settings

NAME_RE = re.compile(r"[^\x00-\x1f\x7f]{1,40}")

MAKE_SQL = "INSERT INTO pocket.links (name, token_sha256) VALUES ($1, $2) RETURNING id"
BUMP_SQL = "UPDATE pocket.links_version SET n = n + 1 WHERE one"
OFF_SQL = "UPDATE pocket.links SET state = 'off', off_at = now() WHERE name = $1 AND state = 'on' RETURNING id"
OFF_SUBSCRIPTIONS_SQL = "DELETE FROM pocket.subscriptions WHERE link_id = $1"
ON_SQL = "UPDATE pocket.links SET state = 'on', off_at = NULL WHERE name = $1 AND state = 'off' RETURNING id"
LIST_SQL = "SELECT name, made_at, last_seen_at, state FROM pocket.links ORDER BY made_at, id"


class LinkError(Exception):
    """A refused command, with its words."""


def check_name(name) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name.strip()):
        raise LinkError("a link's name is 1 to 40 printable characters, e.g. \"Alpha\"")
    return name.strip()


def link_url(public_url: str, token: str) -> str:
    base = (public_url or "").rstrip("/")
    if not base.startswith("https://"):
        raise LinkError("POCKET_PUBLIC_URL is not set to an https address: no link can be made")
    return f"{base}/k/{token}/"


async def make(conn, name: str, public_url: str, new_token=None) -> str:
    """One new link: its hash stored, the version bumped, its URL returned (and printed once by `run`)."""
    name = check_name(name)
    token = (new_token or tokens.new_token)()
    url = link_url(public_url, token)                          # refused before anything is written
    async with conn.transaction():
        try:
            await conn.fetchval(MAKE_SQL, name, tokens.token_hash(token))
        except asyncpg.UniqueViolationError:
            raise LinkError(f"a link named {name!r} already exists") from None
        await conn.execute(BUMP_SQL)
    return url


async def off(conn, name: str) -> int:
    """Off, and its subscriptions deleted, in one transaction. Returns how many subscriptions went."""
    name = check_name(name)
    async with conn.transaction():
        link_id = await conn.fetchval(OFF_SQL, name)
        if link_id is None:
            raise LinkError(f"no link named {name!r} is on")
        status = await conn.execute(OFF_SUBSCRIPTIONS_SQL, link_id)
        await conn.execute(BUMP_SQL)
    return int(status.split()[-1])


async def on(conn, name: str) -> None:
    name = check_name(name)
    async with conn.transaction():
        if await conn.fetchval(ON_SQL, name) is None:
            raise LinkError(f"no link named {name!r} is off")
        await conn.execute(BUMP_SQL)


async def listing(conn) -> list[str]:
    """Name, made-at, last-seen, on / off — never a token or a hash."""
    rows = await conn.fetch(LIST_SQL)

    def at(v):
        return v.strftime("%d.%m.%Y %H:%M UTC") if v else "never"
    return [f"{r['name']:<40}  made {at(r['made_at'])}  last seen {at(r['last_seen_at'])}  {r['state']}" for r in rows]


async def run(argv, out=print, connect=None) -> int:
    if len(argv) < 1 or argv[0] not in ("make", "list", "off", "on") or (argv[0] != "list" and len(argv) != 2):
        out('usage: python -m links make "Alpha" | list | off "Alpha" | on "Alpha"')
        return 2
    connect = connect or (lambda: asyncpg.connect(db.dsn(settings.pocket_database_url.get_secret_value()),
                                                  timeout=db.CONNECT_TIMEOUT_S))
    conn = await connect()
    try:
        if argv[0] == "make":
            url = await make(conn, argv[1], settings.pocket_public_url)
            out(f"Link for {check_name(argv[1])} — shown once, copy it now:")
            out(url)
        elif argv[0] == "off":
            gone = await off(conn, argv[1])
            out(f"{check_name(argv[1])} is off; {gone} subscription(s) removed; its page stops within 5 seconds")
        elif argv[0] == "on":
            await on(conn, argv[1])
            out(f"{check_name(argv[1])} is on again; its phone sends its subscription again when it next opens the app")
        else:
            for line in await listing(conn) or ["no links yet"]:
                out(line)
        return 0
    except LinkError as e:
        out(str(e))
        return 1
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(run(sys.argv[1:])))
