#!/usr/bin/env python3
"""Self-test for gate.py — run: python3 .claude/hooks/test_gate.py (no pytest needed)."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GATE = os.path.join(HERE, "gate.py")

CASES = [
    # command, expected decision (None = silent)
    ("git push origin main", "deny"),
    ("npm test && git push", "deny"),
    ("git commit -m 'docs: mention git push in the runbook'", None),
    ("git reset --hard origin/main", "deny"),
    ("git status && git --no-optional-locks diff --stat", None),
    ("cat '.claude/rules/agent-system.md'", None),
    ("grep -n approved 'ReviewChat docs/briefs/macro.md'", None),
    ("sed -i 's/a/b/' .claude/settings.json", "deny"),
    ("echo x > '.claude/settings.json'", "deny"),
    ("python3 - <<'EOF'\nopen('ReviewChat docs/x.md','w')\nEOF", "deny"),
    ("cp a.md 'ReviewChat docs/claude/handoff.md'", "deny"),
    ("docker compose --profile dev up -d --build risk-shield-dev", None),
    ("docker compose --profile dev up -d ai-agent-dev data-engine-dev", None),
    ("docker compose --profile dev up -d data-engine-dev 2>&1 | tail -5", None),   # review chat 16.11: a redirect is no service
    ("docker compose --profile dev up -d data-engine-dev > /tmp/up.log 2>&1", None),
    ("docker compose up -d data-engine-dev 2>&1 web", "ask"),
    ("docker compose up -d ai-agent 2>&1", "ask"),
    ("docker compose up -d ai-agent", "ask"),
    ("docker compose up -d", "ask"),
    ("docker compose --profile dev up -d", "ask"),
    ("docker compose build web", "ask"),
    ("docker compose up -d --no-deps web", "ask"),
    ("docker compose logs --tail 50 ai-agent", None),
    ("docker compose ps", None),
    # review chat 4.11: compose shapes added to COMPOSE_LIVE once `Bash(docker compose *)` was allowed
    ("docker compose exec postgres psql -U tf -d tradingfirm", "ask"),
    ("docker compose exec -T market-regime pytest tests/test_health.py", "ask"),
    ("docker compose exec market-regime-dev pytest tests/test_health.py -q", None),
    ("docker compose --profile dev run --rm market-regime-dev pytest tests/test_macro_keys.py", None),
    ("docker compose run --rm market-regime pytest tests/test_macro_keys.py", "ask"),
    ("docker compose cp scripts/x.py ai-agent:/app/x.py", "ask"),
    ("docker compose watch", "ask"),
    ("docker compose config --services", None),
    # review chat 4.11: the preflight checker takes a command as its argument and must itself be silent
    ("python3 .claude/hooks/preflight.py 'docker compose up -d ai-agent && git push'", None),
    ("python3 .claude/hooks/test_gate.py", None),
    ("python3 .claude/hooks/evil.py", "deny"),
    # review chat 4.11 03:35: option values are never service names
    ("docker compose up -d --pull never ai-agent-dev", None),
    ("docker compose up -d --wait --wait-timeout 60 ai-agent-dev", None),
    ("docker compose --profile dev up -d --no-build --no-deps ai-agent-dev", None),
    ("docker compose up -d --pull never ai-agent", "ask"),
    ("docker compose run --rm -p 8099:8004 ai-agent-dev pytest -q", None),
    ("docker compose logs -f --tail 20 market-regime-dev", None),
    ("docker build --target prod -t ai-agent:verify services/ai-agent", "ask"),
    ("docker tag tradingfirm-ai-agent:latest ai-contract-ai-agent-base", "ask"),
    ("docker exec tf-ai-agent-dev pytest tests/test_config.py -v", None),
    ("docker exec tf-ai-agent python scripts/seed.py", "ask"),
    ("docker exec -it tf-postgres psql -U tf -d tradingfirm", "ask"),
    ("docker cp scripts/x.py tf-ai-agent:/app/x.py", "ask"),
    ("docker cp scripts/x.py tf-ai-agent-dev:/app/x.py", None),
    ("docker images | head", None),
    ("docker system prune -f", "ask"),
    ("psql postgres://x@localhost/tradingfirm -c 'select 1'", "ask"),
    ("ls -la && pwd", None),
    # read-only carve-out (3.11.2026)
    ("docker exec -i tf-postgres bash -c 'PGUSER=\"$POSTGRES_USER\" PGPASSWORD=\"$POSTGRES_PASSWORD\" exec psql -X -q -f -' <<'SQL'\nSELECT id, created_at FROM scanner.headlines WHERE symbols && ARRAY['TSTA'] ORDER BY created_at;\nSQL", None),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c 'select count(*) from regime.checks'", None),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c 'delete from regime.checks'", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c 'select 1; update regime.sessions set wrap = null'", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c \"copy (select 1) to '/tmp/x'\"", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c '\\\\copy regime.checks to stdout'", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm", "ask"),
    ("docker exec tf-ai-agent psql -U tf -d tradingfirm -c 'select 1'", "ask"),
    ("docker exec tf-ai-agent curl -s http://127.0.0.1:8004/health", None),
    ("docker exec tf-market-regime curl -s 'http://localhost:8006/regime/options'", None),
    ("docker exec tf-ai-agent curl -s -X PUT http://127.0.0.1:8004/llm/options -d '{}'", "ask"),
    ("docker exec tf-ai-agent curl -s https://api.anthropic.com/v1/models", "ask"),
    # holes closed 3.11 (review chat)
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c '\\! id; select 1'", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c 'select pg_terminate_backend(123)'", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c 'select 1 \\gexec'", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c 'select setval(1,2)'", "ask"),
    # psql describe is a read (review chat 3.11, the owner: "aren't these read only")
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c '\\d scanner.result_plans'", None),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c '\\d+ scanner.daily_bars'", None),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c '\\dt scanner.*'", None),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c '\\d scanner.x; drop table scanner.x'", "ask"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c '\\d x \\gexec'", "ask"),
    ("docker exec tf-ai-agent psql -U tf -d tradingfirm -c '\\d ai.verdicts'", "ask"),
    # isolated docker run carve-out (review chat 3.11, ceiling-study)
    ("docker exec -i tf-postgres psql -U tf -d tradingfirm -At -c \"select ts, high, low, close from data_engine.ohlcv_bars where ticker='TSTB'\" | docker run -i --rm --network none --memory 2g --memory-swap 2g -v \"$HOME/Desktop/TradingFirm-research/claude/ceiling-study/code:/code:ro\" tradingfirm-data-engine:latest python /code/glob0.py", None),
    ("docker run --rm --network=none -m 2g -v /home/dev/Desktop/TradingFirm-research/claude/ceiling-study/out:/out tradingfirm-data-engine:latest python /out/x.py", None),
    ("docker run --rm --memory 2g tradingfirm-data-engine:latest python x.py", "deny"),
    # review chat 4.11: the twin test image on the CI shape needs no --memory cap; anything else still does
    ("docker run --rm --network none --memory 2g tradingfirm-data-engine:latest python x.py -p 8080 --privileged", None),
    ("docker run --rm --network none --memory 2g -p 8080:80 tradingfirm-data-engine:latest python x.py", "ask"),
    ("docker run --rm --network none --memory 2g tradingfirm-data-engine:latest sh -c \"ls /var/run/docker.sock\"", "ask"),
    ("docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 -e COVERAGE_FILE=/tmp/.coverage -v \"$PWD/services/market-regime:/app:ro\" -v \"$PWD/infra/supabase/migrations:/migrations:ro\" tf-market-regime-dev:ci pytest tests/test_macro_keys.py -q -p no:cacheprovider", None),
    ("docker run --rm --network none -v \"$PWD/services/market-regime:/app:ro\" tradingfirm-market-regime:latest pytest tests/test_health.py", "deny"),
    ("docker run --rm --network none -v \"$PWD/services/market-regime:/app\" tf-market-regime-dev:ci pytest tests/test_health.py", None),
    ("docker run --rm -v \"$PWD/services/market-regime:/app:ro\" tf-market-regime-dev:ci pytest tests/test_health.py", "deny"),
    ("docker run --rm --network none --env-file .env -v \"$PWD/services/market-regime:/app:ro\" tf-market-regime-dev:ci pytest tests/test_health.py", "ask"),
    ("docker run --rm --network none tradingfirm-data-engine:latest python x.py", "deny"),
    ("docker run --network none -m 2g tradingfirm-data-engine:latest python x.py", "deny"),
    ("docker run --rm --network tradingfirm_default -m 2g tradingfirm-data-engine:latest python x.py", "ask"),
    ("docker run --rm --network container:tf-postgres -m 2g tradingfirm-data-engine:latest sh", "ask"),
    ("docker run --rm --network none -m 2g --env-file .env tradingfirm-data-engine:latest python x.py", "ask"),
    ("docker run --rm --network none -m 2g -v /var/run/docker.sock:/var/run/docker.sock:ro docker:cli sh", "ask"),
    ("docker run --rm --network none -m 2g --cpus 2 --privileged tradingfirm-data-engine:latest sh", "ask"),
    ("docker run --rm --network none -m 2g -v /home/dev/Desktop/TradingFirm:/repo tradingfirm-data-engine:latest sh", "deny"),
    ("docker run --rm --network none -m 2g -v tradingfirm_pgdata:/data tradingfirm-data-engine:latest sh", "ask"),
    ("docker run --rm --network none -m 2g -v tradingfirm_pgdata:/data:ro tradingfirm-data-engine:latest sh", None),
    ("docker run --rm --network none -m 2g --name tf-data-engine tradingfirm-data-engine:latest sh", "ask"),
    ("docker run --rm --network none -m 2g --name cs-glob tradingfirm-data-engine:latest sh", None),
    ("docker run --rm --network none -m 2g -p 8001:8001 tradingfirm-data-engine:latest", "ask"),
    ("docker build -t x . && docker run --rm --network none -m 2g x", "ask"),
    # review chat 13.11 (2): the listed free downloads (keys + the adapter's pace counter) need no click; the AI never
    ("docker run --rm --memory 2g --memory-swap 2g --network tradingfirm_default --env-file .env -e REDIS_URL=redis://redis:6379 -e DATABASE_URL=postgresql://none.invalid/none -e MACRO_KNOB_BARS=yes-i-mean-it -e PYTHONPATH=/app -w /app -v \"$PWD/services/market-regime:/app:ro\" -v \"$HOME/Desktop/TradingFirm-research/knob/2026-11-days:/out\" tradingfirm-market-regime-dev python -m macro.tests.knob_bars_2025_live --out /out", None),
    ("docker run --rm --memory 2g --memory-swap 2g --network bridge -e MACRO_KNOB_BARS=yes-i-mean-it -v /home/dev/Desktop/TradingFirm/services/market-regime:/app:ro -v /home/dev/Desktop/TradingFirm-research/knob/2025-03:/out tradingfirm-market-regime-dev:latest python -m macro.tests.knob_night_futures_live --days 2025-03-05", None),
    ("docker run --rm --memory 2g --network tradingfirm_default --env-file .env -e DATABASE_URL=postgresql://tf:x@postgres:5432/tradingfirm tradingfirm-market-regime-dev python -m macro.tests.knob_bars_live", "ask"),
    ("docker run --rm --memory 2g --network tradingfirm_default --env-file .env tradingfirm-ai-agent python -m tests.macro_knob_live --item 21", "ask"),
    ("docker run --rm --memory 2g --network tradingfirm_default --env-file .env tradingfirm-market-regime-dev python -m macro.tests.knob_new_thing_live", "ask"),
    ("docker run --rm --memory 2g --network host --env-file .env tradingfirm-market-regime-dev python -m macro.tests.knob_bars_live", "ask"),
    # review chat 13.11 (mail 356): the repo .env by its absolute path is the same file; another .env still asks
    ("docker run --rm --memory 2g --memory-swap 2g --network tradingfirm_default --env-file " + os.path.join(os.path.dirname(HERE), ".env") + " -e DATABASE_URL=postgresql+asyncpg://none@postgres.invalid:5432/none -e MACRO_KNOB_BARS=yes-i-mean-it -e PYTHONPATH=/app -w /app -v \"$PWD/services/market-regime:/app:ro\" -v \"$HOME/Desktop/TradingFirm-research/knob/year-2026:/out\" tradingfirm-market-regime:latest python -m macro.tests.knob_year_bars_live --year 2026 --through 2026-11-09 --out-dir /out > /tmp/y.txt 2> /tmp/y.err; echo \"exit $?\"", None),
    ("docker run --rm --memory 2g --network tradingfirm_default --env-file /tmp/other/.env tradingfirm-market-regime-dev python -m macro.tests.knob_bars_live", "ask"),
    ("docker run --rm --memory 2g --network tradingfirm_default --env-file .env -v tradingfirm_pgdata:/d tradingfirm-market-regime-dev python -m macro.tests.knob_bars_live", "ask"),
    ("docker run --network tradingfirm_default --env-file .env tradingfirm-market-regime-dev python -m macro.tests.knob_bars_live", "deny"),
    ("grep -n \"INSERT INTO regime.macro_calls\" services/market-regime/macro/store.py && docker exec tf-postgres psql -U tf -d tradingfirm_dev -c \"select indexdef from pg_indexes where tablename='macro_calls'\"", None),
    ("grep -h DELETE infra/x.sql | docker exec -i tf-postgres psql -U tf -d tradingfirm -c \"select 1\"", "ask"),
    ("echo \"delete from regime.macro_calls\" | docker exec -i tf-postgres psql -U tf -d tradingfirm", "ask"),
    # review chat 13.11: multi-line commands joined before judging; free offline work denied with its fix, never asked
    ("docker run --rm \\\n  --network none --memory 2g --memory-swap 2g \\\n  -v /home/dev/Desktop/TradingFirm/services/market-regime:/app:ro \\\n  tradingfirm-market-regime-dev:latest python -m macro.tests.replay_variant", None),
    ("docker run --rm --network none --memory 2g \\\n  -v /home/dev/Desktop/TradingFirm:/app \\\n  tradingfirm-market-regime-dev:latest sh", "deny"),
    ("docker run --rm --network none --memory 2g \\\n  --env-file .env \\\n  tradingfirm-ai-agent:latest python x.py", "ask"),
    ("docker run --rm --network none -m 2g -v /home/dev/Desktop/TradingFirm/.claude:/c tradingfirm-data-engine:latest sh", "deny"),
    ("docker run --rm --network none -m 2g -v /tmp/out:/out tradingfirm-data-engine:latest sh", "deny"),
    ("docker run --rm --network none -m 2g -v /home/dev/Desktop/TradingFirm-research/knob/2025-03:/out tradingfirm-market-regime-dev:latest python x.py", None),
    ("docker run --rm --network none -m 2g -e ANTHROPIC_API_KEY=x tradingfirm-ai-agent:latest python x.py", "ask"),
    ("docker run --rm --network none -m 2g -e PYTHONPATH=/app tradingfirm-ai-agent:latest python x.py", None),
    # review chat (macro) 14.11 (the owner: "necessary or useless? fix" — three clicks in seven minutes for the CI test list):
    # a blanked key and a written-out database address on --network none carry nothing — silent; everything real still asks
    ("docker run --rm --network none -e SERVICE_NAME=market-regime-dev -e DATABASE_URL=postgresql+asyncpg://ci:ci@postgres:5432/tradingfirm_dev -e REDIS_URL=redis://redis:6379/1 -e ALPACA_API_KEY= -e ALPACA_SECRET_KEY= -e REGIME_OPTIONS_WRITE_TOKEN= -e FINNHUB_API_KEY= -e FRED_API_KEY= -v \"$HOME/Desktop/TradingFirm-research/knob/chat-20/round-2/market-regime:/app:ro\" tf-market-regime-dev:ci pytest tests/test_config.py tests/test_health.py -q -p no:cacheprovider", None),
    ("docker run --rm --network none -m 2g -e ANTHROPIC_API_KEY=\"\" --env=FINNHUB_API_KEY= tradingfirm-ai-agent:latest python x.py", None),
    ("docker run --rm --network none -m 2g -e ANTHROPIC_API_KEY tradingfirm-ai-agent:latest python x.py", "ask"),
    ("docker run --rm --network none -m 2g -e ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY tradingfirm-ai-agent:latest python x.py", "ask"),
    ("docker run --rm --network none -m 2g -eANTHROPIC_API_KEY=sk-ant-x tradingfirm-ai-agent:latest python x.py", "ask"),
    ("docker run --rm --network none -m 2g -e DATABASE_URL=$DATABASE_URL tradingfirm-market-regime-dev:latest python x.py", "ask"),
    ("docker run --rm --network none -m 2g -e DB_PASSWORD=ci tradingfirm-market-regime-dev:latest python x.py", "ask"),
    ("docker run --rm --network tradingfirm_default -m 2g -e DATABASE_URL=postgresql://ci:ci@postgres:5432/tradingfirm_dev -e ALPACA_API_KEY= tradingfirm-market-regime-dev:latest python x.py", "ask"),
    ("docker run --rm -m 2g -e DATABASE_URL=postgresql://ci:ci@postgres:5432/tradingfirm_dev tradingfirm-market-regime-dev:latest python x.py", "deny"),
    # review chat (macro) 14.11, mail 389: a paid run naming a withdrawn prompt or its snapshot is denied, never asked;
    # the same run on a new snapshot and sha asks as before; a dry run naming the old sha is not a paid run
    ("cd /home/dev/Desktop/TradingFirm && K=/home/dev/Desktop/TradingFirm-research/knob && C=$K/code-cc80d3e && P=$K/chat-20/pilot-v3b && docker run --rm --network none --memory 2g --memory-swap 2g -e PYTHONPATH=/app -v $C/tests:/app/tests:ro tradingfirm-ai-agent:verify python -m tests.macro_knob_live --item 24 --spent 42.333958 --inputs /research/in.json --dry-run > $P/item24/dry-before-paid.txt 2>&1 && grep -q \"sha 04c4670341d6e5f4\" $P/item24/dry-before-paid.txt && docker run --rm --memory 2g --memory-swap 2g --network tradingfirm_default --env-file /home/dev/Desktop/TradingFirm/.env -e PYTHONPATH=/app -v $C/tests:/app/tests:ro -v $P/item24:/out tradingfirm-ai-agent:verify python -m tests.macro_knob_live --item 24 --spent 42.333958 --confirm-paid --inputs /research/in.json --out /out/macro-knob-item24.md", "deny"),
    ("K=/home/dev/Desktop/TradingFirm-research/knob && C=$K/code-0000000 && docker run --rm --memory 2g --memory-swap 2g --network tradingfirm_default --env-file /home/dev/Desktop/TradingFirm/.env -e PYTHONPATH=/app -v $C/tests:/app/tests:ro tradingfirm-ai-agent:verify python -m tests.macro_knob_live --item 24 --spent 42.333958 --confirm-paid --inputs /research/in.json", "ask"),
    ("grep -c \"sha 04c4670341d6e5f4\" /home/dev/Desktop/TradingFirm-research/knob/chat-20/pilot-v3b/item24/dry-check.txt", None),
    ("docker run --rm --network none -m 2g -v pgdata:/d tradingfirm-data-engine:latest sh", "ask"),
    ("find . -name '*.tmp' -delete", "deny"),
    ("find services -name '*.py' -exec rm {} \\;", "deny"),
    ("find docs -name '*.md' -exec grep -l approved {} \\;", None),
    ("git add -A && git commit -m x", "deny"),
    ("git add . && git commit -m x", "deny"),
    ("git add -- 'ReviewChat docs/briefs/macro.md' docs/parts/macro/mail/011-coder-report.md && git commit -m 'docs(review): macro brief'", None),
    ("git commit -a -m x", "deny"),
    ("git commit -m 'docs(macro): chunk 2 log'", None),
    # review chat 3 of scanner-fix-2, 14.11 (the owner: "why each agent keep asking again and again"): SQL made by $(…) or
    # backticks is hidden from the gate — denied with the fix, never asked; written out it is judged as before
    ("docker exec tf-postgres psql -U tf_user -d tradingfirm -At -c \"$(python3 -I docs/parts/scanner-fix-2/tools/study_b_macro.py --query)\" | docker exec -i -w /app tf-market-regime-dev python /tmp/study_b_macro.py --all", "deny"),
    ("docker exec tf-postgres psql -U tf_user -d tradingfirm -At -c \"`cat q.sql`\" | docker exec -i -w /app tf-scanner-dev python /tmp/x.py", "deny"),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -c \"select 1 where now() > '$(date +%F)'\"", "deny"),
    ("echo \"$(cat infra/x.sql)\" | docker exec -i tf-postgres psql -U tf -d tradingfirm", "deny"),
    ("docker exec tf-postgres psql -U tf_user -d tradingfirm -At -c \"SELECT json_build_object('from', '2026-10-30', 'alpaca', (SELECT json_agg(h.id) FROM scanner.headlines h))\" | docker exec -i -w /app tf-market-regime-dev python /tmp/study_b_macro.py --all", None),
    ("docker exec tf-postgres psql -U tf -d tradingfirm -At -c \"select 1\" | docker exec -i -w /app tf-scanner-dev python /tmp/x.py --day \"$(date +%F)\"", None),
    ("docker exec -i tf-postgres psql -U tf_user -d tradingfirm < infra/supabase/migrations/021_scanner_fix_2.sql", "ask"),
    ("docker exec tf-scanner-dev sh -c \"echo $(date)\"", None),
]


def run(command):
    p = subprocess.run([sys.executable, GATE], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                       capture_output=True, text=True)
    if p.stdout.strip():
        return json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"]
    return None


def night_pass_cases():
    """The night pass (review chat, macro, 14.11.2026): one registered paid command passes once; everything else asks.
    Built in a temp folder; the real `.claude/hooks/night_pass.json` is never read here (TF_GATE_NIGHT_PASS)."""
    import hashlib
    import tempfile
    from datetime import datetime, timedelta, timezone
    out = []
    tmp = tempfile.mkdtemp(prefix="tf-gate-night-")
    snap = os.path.join(tmp, "code-abc1234")
    os.makedirs(os.path.join(snap, "tests", "fixtures"))
    prompt_path = os.path.join(snap, "tests", "fixtures", "macro_ask_v4.md")
    with open(prompt_path, "w") as f:
        f.write("prompt version 4\n")
    prompt_sha = hashlib.sha256(open(prompt_path, "rb").read()).hexdigest()[:16]

    def inputs(name, n):
        path = os.path.join(tmp, name)
        with open(path, "w") as f:
            json.dump({"days": [{"day": "2025-03-13", "rows": [{"minute": f"m{i}"} for i in range(n)]}]}, f)
        return path, hashlib.sha256(open(path, "rb").read()).hexdigest()

    ten, ten_sha = inputs("knob-inputs-v4-smoke.json", 10)
    eleven, eleven_sha = inputs("knob-inputs-v4-eleven.json", 11)

    def reg(name, **over):
        row = {"item": "27", "snapshot": "code-abc1234", "inputs_path": ten, "inputs_sha256": ten_sha, "rows": 10,
               "prompt_path": prompt_path, "prompt_sha": prompt_sha, "image": "tradingfirm-ai-agent:verify",
               "until": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()}
        row.update(over)
        path = os.path.join(tmp, name + ".json")
        with open(path, "w") as f:
            json.dump(row, f)
        return path

    def paid(item="27", snap_name="code-abc1234", file_name="knob-inputs-v4-smoke.json", sha=None, extra=""):
        sha = sha or prompt_sha
        return (f"cd /x && K=/r/knob && C=$K/{snap_name} && P=$K/smoke && docker run --rm --network none --memory 2g "
                f"--memory-swap 2g -v $C/tests:/app/tests:ro -v $P/{file_name}:/research/in.json:ro "
                f"tradingfirm-ai-agent:verify python -m tests.macro_knob_live --item {item} --inputs /research/in.json "
                f"--dry-run > $P/dry.txt 2>&1 && grep -q \"sha {sha}\" $P/dry.txt && docker run --rm --memory 2g "
                f"--memory-swap 2g --network tradingfirm_default --env-file /x/.env -v $C/tests:/app/tests:ro "
                f"-v $P/{file_name}:/research/in.json:ro -v $P:/out tradingfirm-ai-agent:verify python -m "
                f"tests.macro_knob_live --item {item} --confirm-paid --inputs /research/in.json --out /out/a.md{extra}")

    def gate(command, reg_path):
        env = dict(os.environ, TF_GATE_NIGHT_PASS=reg_path)
        p = subprocess.run([sys.executable, GATE], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                           capture_output=True, text=True, env=env)
        return json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] if p.stdout.strip() else None

    out.append(("no registration file: a paid run asks", gate(paid(), os.path.join(tmp, "none.json")), "ask"))
    out.append(("another item asks", gate(paid(item="28"), reg("r1")), "ask"))
    out.append(("another snapshot asks", gate(paid(snap_name="code-fff0000"), reg("r2")), "ask"))
    out.append(("another inputs file asks", gate(paid(file_name="knob-inputs-v4-eleven.json"), reg("r3")), "ask"))
    out.append(("another prompt sha asks", gate(paid(sha="0" * 16), reg("r4")), "ask"))
    out.append(("the inputs file changed on disk: asks", gate(paid(), reg("r5", inputs_sha256="0" * 64)), "ask"))
    out.append(("eleven rows registered: asks", gate(paid(file_name="knob-inputs-v4-eleven.json"),
                                                   reg("r6", inputs_path=eleven, inputs_sha256=eleven_sha, rows=11)), "ask"))
    out.append(("the prompt file is not the registered one: asks", gate(paid(sha="1" * 16), reg("r7", prompt_sha="1" * 16)), "ask"))
    out.append(("past its time: asks", gate(paid(), reg("r8", until=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())), "ask"))
    out.append(("two paid halves in one command: asks", gate(paid(extra=" && docker run --rm --env-file /x/.env "
                                                                         "tradingfirm-ai-agent:verify python -m tests.macro_knob_live "
                                                                         "--item 27 --confirm-paid"), reg("r9")), "ask"))
    out.append(("a withdrawn mark in it: denied", gate(paid() + " # code-cc80d3e", reg("r10")), "deny"))
    out.append(("a denied part in it: denied, and the pass is not spent", gate(paid() + " && git push", reg("r11")), "deny"))
    out.append(("… the pass after that deny still stands", gate(paid(), reg("r11")), "allow"))
    r = reg("r12")
    out.append(("the registered command passes", gate(paid(), r), "allow"))
    out.append(("… and only once", gate(paid(), r), "ask"))
    out.append(("the dry half alone is silent, pass or no pass", gate(paid().split(" && grep -q")[0], reg("r13")), None))
    r = reg("r14")
    env = dict(os.environ, TF_GATE_NIGHT_PASS=r)
    pre = subprocess.run([sys.executable, os.path.join(HERE, "preflight.py"), paid()], capture_output=True, text=True, env=env)
    out.append(("preflight says ALLOW for the registered command", "ALLOW" if "ALLOW   gate.py" in pre.stdout else pre.stdout[-200:], "ALLOW"))
    out.append(("… its verdict is SILENT", "SILENT" if "VERDICT SILENT" in pre.stdout else pre.stdout[-200:], "SILENT"))
    out.append(("… and it did not spend the pass", gate(paid(), r), "allow"))
    return out


def main():
    bad = 0
    for cmd, want in CASES:
        got = run(cmd)
        mark = "ok " if got == want else "BAD"
        if got != want:
            bad += 1
        print(f"{mark} {str(want):5} {str(got):5}  {cmd.splitlines()[0][:70]}")
    night = night_pass_cases()
    for name, got, want in night:
        mark = "ok " if got == want else "BAD"
        if got != want:
            bad += 1
        print(f"{mark} {str(want):5} {str(got):5}  night pass: {name}")
    total = len(CASES) + len(night)
    print(f"{total - bad}/{total} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
