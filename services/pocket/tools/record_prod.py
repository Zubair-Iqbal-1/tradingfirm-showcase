"""
TradingFirm — PocketTrading's one recording run (spec docs/specs/pocket-trading.md §15.1; Q1, mail 006): the GET answers
pocket reads, for two real sessions, saved for the replay container of the hand tests. Read-only: GETs only, to the
scanner, the scorer and market-regime on the compose network; no vendor, no write, no AI call, no event written.

The owner's click (it needs the compose network). Not 12:40–14:45 Berlin (the scanner's morning chain) and not from
23:00 Berlin until 08:00 (the scorer's night): the script refuses then. Run once:
    docker run --rm --memory 256m --memory-swap 256m --network tradingfirm_default \
      -v "$PWD/services/pocket/tools/record_prod.py:/record_prod.py:ro" -v "$PWD/data/pocket-recorded:/out" \
      python:3.12-slim python /record_prod.py /out
Each answer is saved as <quote(path?query)>.json in /out (git-ignored data/pocket-recorded/), plus index.json with
every URL, its HTTP status and its size; a non-200 is saved too (its body and status), never skipped silently.
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

SCANNER, SCORER, REGIME = "http://scanner:8005", "http://scorer:8007", "http://market-regime:8006"
SESSIONS = {"2026-11-05": "2026-11-04", "2026-11-24": "2026-11-23"}        # D → its previous session
TIMEOUT_S = 20
PAUSE_S = 0.5
BERLIN = ZoneInfo("Europe/Berlin")


def refused_now(now: datetime) -> str | None:
    hm = now.astimezone(BERLIN).strftime("%H:%M")
    if "12:40" <= hm < "14:45":
        return "the scanner's morning chain runs 12:40–14:45 Berlin"
    if hm >= "23:00" or hm < "08:00":
        return "the scorer's night runs from 23:00 Berlin"
    return None


def get(base: str, path: str, out: str, index: list) -> object:
    url = base + path
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    name = urllib.parse.quote(path, safe="") + ".json"
    with open(f"{out}/{name}", "wb") as fh:
        fh.write(body)
    index.append({"url": path, "base": base.split("//")[1].split(":")[0], "status": status, "bytes": len(body),
                  "file": name})
    print(f"{status} {len(body):>9} B  {path}")
    import time
    time.sleep(PAUSE_S)
    try:
        return json.loads(body) if status == 200 else None
    except ValueError:
        return None


def main(out: str) -> int:
    why = refused_now(datetime.now(BERLIN))
    if why:
        print(f"refused: {why}")
        return 2
    index: list = []
    for day, before in SESSIONS.items():
        for d in (day, before):
            get(REGIME, f"/regime/day?session={d}", out, index)
        runs = get(SCANNER, f"/runs?date={day}", out, index) or {"runs": []}
        tickers = set()
        for run in runs.get("runs", []):
            asks = get(SCANNER, f"/asks?runId={run['id']}", out, index) or {"asks": []}
            tickers |= {a["ticker"] for a in asks.get("asks", []) if a.get("verdict") == "go"}
        get(SCANNER, f"/chain?date={day}", out, index)
        get(SCANNER, f"/fd1/day?date={day}", out, index)
        for t in sorted(tickers):
            get(SCORER, f"/scorer/rows?from={day}&to={day}&ticker={t}&limit=50", out, index)
    today = datetime.now(BERLIN).date()
    get(REGIME, f"/regime/days?from={today - timedelta(days=364)}&to={today}", out, index)
    get(SCANNER, "/runs", out, index)
    get(SCORER, "/scorer/nights?limit=5", out, index)
    with open(f"{out}/index.json", "w") as fh:
        json.dump(index, fh, indent=1)
    bad = [i for i in index if i["status"] != 200]
    print(f"{len(index)} answers saved, {len(bad)} not 200" + (f": {[i['url'] for i in bad]}" if bad else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/out"))
