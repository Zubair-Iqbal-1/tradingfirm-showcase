#!/usr/bin/env python3
"""
The secret guard's patterns (N112): every blocked form on a dummy name, and the normal commands it must let through. Standard library
only and it runs no command under test: `python3 .claude/hooks/test_block_secrets.py` (the workflow's `hooks` job).
"""

import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)   # showcase: hooks/ sits one level under the repo root
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True

import block_secrets  # noqa: E402

REFUSED = [
    # the owner's list, form by form
    "printenv", "printenv FAKE_TOKEN", "/usr/bin/printenv",
    "env", "env | grep FAKE", "env -0", "env -u FAKE_VAR", "FOO=1 env", "env FOO=1",
    "set", "set | grep FAKE", "export", "export -p",
    "docker inspect fake-container", "docker container inspect fake-container",
    "docker exec fake-container env", "docker exec -i -w /app fake-container printenv", "docker exec fake-container env | grep FAKE",
    "docker exec fake-container cat /app/.env", "docker exec -e A=1 fake-container cat .env.test", "docker exec fake-container sh -c 'env'",
    "docker compose exec fake-service env", "docker compose -f a.yml --profile dev exec -T fake-service printenv",
    "docker compose exec fake-service cat .env", "docker-compose exec fake-service env",
    "docker compose config", "docker compose -f a.yml -f b.yml config", "docker compose --profile dev config --services", "docker-compose config",
    "cat .env", "cat .env.test", "cat ./.env.test", "cat services/x/.env", "cat /a/b/.env.local", "less .env.test", "head -n 3 .env.test",
    "tail .env.test", "grep FAKE .env.test", "grep -n FAKE_TOKEN .env", "sed -n 1,3p .env.test", "awk '{print $1}' .env.test",
    "strings .env.test", "bat .env.test", 'cat ".env.test"', "cat .e\\nv", "cat .env*", "cat .e*", "grep FAKE .env*", "grep -r --include=.env* FAKE d",
    "cat < .env.test", "while read l; do true; done < .env.test",
    "echo $FAKE_TOKEN", 'echo "$FAKE_TOKEN"', "echo ${FAKE_TOKEN}", "echo $FAKE_URL", "echo $FAKE_KEY", "echo $FAKE_PASSWORD", "echo $FAKE_SECRET",
    "echo $FAKE_DSN", "echo $fake_token", "/bin/echo $FAKE_TOKEN", "command echo $FAKE_TOKEN", 'printf "%s" "$FAKE_TOKEN"', "printf %s ${FAKE_KEY:-none}",
    "echo pre${FAKE_TOKEN}post", "echo ${!FAKE_NAME}",
    "python -c 'import os; print(os.environ)'", 'python3 -c "import os; print(os.environ[\'FAKE\'])"', "python3.12 -c 'import os; print(os.getenv(\"FAKE\"))'",
    "node -e 'console.log(process.env)'", "node -p process.env.FAKE_TOKEN",
    "docker exec fake-container python -c 'import os; print(os.environ)'",
    # the same forms where the shell reaches them another way
    "true && printenv", "true; env", "true || env", "(printenv)", "{ printenv; }", "if true; then printenv; fi", "true\nprintenv\ntrue",
    "echo $(printenv)", 'echo "$(printenv)"', "echo `printenv`", 'echo "`env`"', "x=$(env)", "diff <(printenv) f",
    "sh -c printenv", "bash -c 'env | grep FAKE'", "bash -lc 'cat .env.test'", "zsh -c 'echo $FAKE_TOKEN'", "eval printenv", "eval 'cat .env.test'",
    "env printenv", "env FOO=1 cat .env.test", "timeout 5 printenv", "echo x | xargs printenv", "sudo printenv",
    "bash <<EOF\nprintenv\nEOF", "python3 - <<'EOF'\nimport os\nprint(os.environ)\nEOF", "docker exec -i fake-container python - <<EOF\nimport os; print(os.environ)\nEOF",
    # beyond the owner's list, the same leak
    "cat /proc/1/environ", "tr '\\0' '\\n' < /proc/self/environ", "docker exec fake-container cat /proc/1/environ",
    "docker run --rm fake-image env", "docker compose run fake-service printenv", "declare -p", "declare -x", "typeset", "cat <<< $FAKE_TOKEN",
    "xxd .env.test", "base64 .env.test", "perl -e 'print $ENV{FAKE}'", "ruby -e 'puts ENV[\"FAKE\"]'", "python3 -c \"print(open('.env.test').read())\"",
    "docker exec fake-container python -c 'from config import settings; print(settings.database_url)'",
]

PASSED = [
    "git status", "git status --short && git log --oneline -3", "ls", "ls -la", "ls -a .env*", "pwd", "true",
    "pytest -q tests/test_x.py", "docker exec tf-scanner-dev pytest tests/test_fd1_steps.py -q", "docker exec -i tf-scanner-dev python - < walk.py",
    "docker compose --profile dev up -d --build risk-shield-dev", "docker compose -f a.yml -f b.yml up", "docker compose ps", "docker ps --format '{{.Names}}'", "docker images",
    "docker logs fake-container", "docker exec fake-container env python -m x", "docker exec -e A=1 -w /app fake-container cat /app/README.md",
    "env FOO=1 python -m x", "env -i bash ./run.sh", "FOO=1 pytest",
    "set -euo pipefail", "set -x", "set -- a b", "export FOO=1", "declare -A FAKE_MAP", "declare FOO=1",
    "cat README.md", "cat docs/env.md", "cat environment.yml", "head -5 CLAUDE.md", "sed -n 1,5p CLAUDE.md", "awk '{print $1}' x.txt", "grep -n FOO x.py",
    "cat <<EOF\nplain\nEOF", "cat > f.txt <<'EOF'\nprintenv\ndocker compose config\ncat .env\nEOF", "tee f.txt <<EOF\nenv\nEOF",
    # text that names the words is no command
    'git commit -m "printenv, env, docker inspect and cat .env are refused"', "git commit -m 'echo $FAKE_TOKEN is refused'",
    "git commit -q -m \"$(cat <<'EOF'\nThe owner's fix: printenv and env refused\nEOF\n)\"",
    'grep -n "printenv" docs/x.md', 'grep -n "docker inspect" docs/x.md', 'grep -n ".env" docs/x.md', "grep -rn 'os.environ' services", "sed -n '/.env/p' x.md",
    'echo "printenv refused"', "echo done", "echo $HOME $PWD $PATH", 'echo "$?"', "echo $1", 'printf "%s\\n" "$HOME"', "echo '$FAKE_TOKEN'",
    "which env", "man printenv", "command -v printenv",
    # the owner's way to check a secret
    '[ -n "$FAKE_TOKEN" ] && echo set', 'test -n "$FAKE_TOKEN" && echo set', "echo ${#FAKE_TOKEN}", "echo ${FAKE_TOKEN:+set}", "[ -f .env ] && echo there", "wc -c .env",
    "cp .env.example .env.test", "rm -f .env.test",
    # an interpreter or a shell doing something else
    "python3 script.py", "python3 -c 'print(1)'", "python3 -m pytest", "node build.js", "node -e 'console.log(1)'", "bash scripts/dev-db.sh", "sh -c 'ls'", "bash -c 'git status'",
    "python3 - <<'EOF'\nprint(1)\nEOF", "# printenv in a comment\nls", "ls # env", "ls 2>&1", "ls > out.txt 2>&1", "ls 2>/dev/null",
]


RUNBOOK_LINE = """docker port tf-postgres; docker port tf-redis; docker exec tf-redis redis-cli config get appendonly; docker inspect tf-redis --format '{{range .Mounts}}{{.Type}} {{.Name}} -> {{.Destination}}{{"\\n"}}{{end}}'"""

SAFE_TEMPLATES = [
    '{{range .Mounts}}{{.Type}} {{.Name}} -> {{.Destination}}{{"\\n"}}{{end}}', "{{.Image}}", "{{.Id}}", "{{.Name}}", "{{.Created}}", "{{ .Image }}",
    "{{.Mounts}}", "{{.State}}", "{{.State.Status}}", "{{.State.Health.Status}}", "{{.NetworkSettings.Ports}}", "{{.HostConfig.PortBindings}}",
    "{{.Name}} {{.State.Status}} since {{.Created}}", '{{println .Name}}', '{{println .Name "up" .State.Running}}', '{{"plain"}}{{.Image}}', '{{"a}}b"}}',
    "{{if .State.Running}}up{{else}}down{{end}}", "{{if .State.Running}}up{{else if .State.Paused}}paused{{else}}down{{end}}",
    "{{with .State}}{{.Status}} {{.ExitCode}}{{end}}", "{{with .State.Health}}{{.Status}}{{else}}{{.Image}}{{end}}",
    "{{range .Mounts}}{{if .RW}}{{.Source}}{{end}}{{end}}", "{{range .Mounts}}{{with .Driver}}{{.Foo}}{{end}}{{end}}",
]

UNSAFE_TEMPLATES = [
    # the owner's list
    "{{json .}}", "{{.Config.Env}}", "{{json .Config}}", "{{.}}",
    "{{.Config}}", "{{.Config.Cmd}}", "{{.Config.Labels}}", "{{.Config.Volumes}}", "{{.Args}}", "{{.State.Env}}", "{{.Mounts.Labels}}", "{{.HostConfig.Env}}",
    "{{.Path}}", "{{.HostConfig}}", "{{.HostConfig.Binds}}", "{{.NetworkSettings}}", "{{.NetworkSettings.Networks}}", "{{.Image.Foo}}", "{{.Imagery}}", "{{.Statement}}",
    "{{json .State}}", "{{json .Mounts}}", "{{range .Mounts}}{{.}}{{end}}", "{{range .Mounts}}{{json .}}{{end}}", "{{with .State}}{{.}}{{end}}",
    # naming them anywhere, in any case and in the text
    "Env {{.Image}}", '{{"Config"}}', '{{.Image}} {{"Env"}}', "{{.CONFIG}}", "{{.Image}} labels",
    # another way to the same fields
    "json", "table", "", "plain text", "{{.Image}}{{.Path}}", '{{"a"}}{{.Path}}', "{{with .State}}{{else}}{{.Path}}{{end}}", "{{with .State}}{{else with .Path}}{{end}}",
    "{{range .Path}}{{end}}", "{{if .Path}}{{end}}", "{{println .Path}}", "{{println .Image .Path}}", "{{.Image .Id}}", "{{range}}{{end}}", "{{with}}{{end}}",
    "{{.Image | printf \"%s\"}}", "{{printf \"%s\" .Image}}", "{{index .State \"Status\"}}", "{{len .Mounts}}", "{{$.Image}}", "{{$x := .Image}}", "{{range $k, $v := .State}}{{end}}",
    "{{/* c */}}", "{{- .Image}}", "{{'a'}}", "{{`a`}}", "{{}}", "{{.Image", "{{end}}", "{{else}}", "{{range .Mounts}}{{.Source}}", "{{.Image}}{{end}}",
]


class DockerInspect(unittest.TestCase):
    """The owner, 2026-10-31: --format or -f with safe fields only; the container and image spellings are judged the same way."""

    SPELLINGS = ("docker inspect", "docker container inspect", "docker image inspect", "docker --context x inspect", "docker exec fake docker inspect")

    def forms(self, template):
        quoted = "'" + template + "'"
        for spelling in self.SPELLINGS:
            yield f"{spelling} fake --format {quoted}"
            yield f"{spelling} --format {quoted} fake"
            yield f"{spelling} --format={quoted} fake"
            yield f"{spelling} -f {quoted} fake"

    def test_runbook_line_passes_as_it_stands_in_the_runbook(self):
        # showcase: the project's docs/runbook.md is not published here, so only the line itself is judged
        self.assertIsNone(block_secrets.reason(RUNBOOK_LINE))

    def test_safe_templates_pass_in_every_spelling(self):
        for template in SAFE_TEMPLATES:
            for form in self.forms(template):
                with self.subTest(form=form):
                    self.assertIsNone(block_secrets.reason(form))

    def test_unsafe_templates_are_refused_in_every_spelling(self):
        for template in UNSAFE_TEMPLATES:
            for form in self.forms(template):
                with self.subTest(form=form):
                    self.assertIsNotNone(block_secrets.reason(form))

    def test_no_format_is_refused(self):
        for spelling in self.SPELLINGS:
            for form in (f"{spelling} fake", f"{spelling} --size fake", f"{spelling} fake --format", f"{spelling} fake -f"):
                with self.subTest(form=form):
                    self.assertIsNotNone(block_secrets.reason(form))

    def test_every_format_it_carries_is_judged(self):
        for form in ("docker inspect -f '{{.Image}}' -f '{{json .}}' fake", "docker inspect --format '{{json .}}' --format '{{.Image}}' fake"):
            with self.subTest(form=form):
                self.assertIsNotNone(block_secrets.reason(form))
        self.assertIsNone(block_secrets.reason("docker inspect --type container --size -f '{{.Image}}' -f '{{.Id}}' fake"))

    def test_the_shell_cannot_hide_a_template(self):
        for form in ('docker inspect --format "$FMT" fake', 'docker inspect --format "{{.Image}}$FMT" fake', "docker inspect --format $FMT fake",
                     'docker inspect --format "$(cat fmt)" fake', 'docker inspect --format "`cat fmt`" fake'):
            with self.subTest(form=form):
                self.assertIsNotNone(block_secrets.reason(form))

    def test_it_is_judged_where_the_shell_reaches_it(self):
        for form in ("true && docker inspect fake", "sh -c 'docker inspect fake'", "echo $(docker inspect fake)", "docker inspect -f '{{.Image}}' fake; printenv"):
            with self.subTest(form=form):
                self.assertIsNotNone(block_secrets.reason(form))
        self.assertIsNone(block_secrets.reason("sh -c \"docker inspect -f '{{.Image}}' fake\""))


class Patterns(unittest.TestCase):
    def test_every_blocked_form_is_refused(self):
        for command in REFUSED:
            with self.subTest(command=command):
                self.assertIsNotNone(block_secrets.reason(command))

    def test_normal_commands_pass(self):
        for command in PASSED:
            with self.subTest(command=command):
                self.assertIsNone(block_secrets.reason(command))

    def test_depth_is_bounded_and_refused(self):
        self.assertIsNotNone(block_secrets.reason("sh -c true", depth=block_secrets.MAX_DEPTH))


class TheScript(unittest.TestCase):
    """The hook as Claude Code runs it: JSON on stdin, the exit code and stderr."""

    def run_hook(self, stdin: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, os.path.join(HERE, "block_secrets.py")], input=stdin, capture_output=True, text=True, timeout=30)

    def call(self, command) -> subprocess.CompletedProcess:
        return self.run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}))

    def test_refusal_is_exit_2_with_a_plain_reason_and_never_repeats_the_command(self):
        got = self.call("echo $FAKE_TOKEN_NAME_ONLY")
        self.assertEqual(got.returncode, 2)
        self.assertIn("Refused by .claude/hooks/block_secrets.py", got.stderr)
        self.assertIn('[ -n "$X" ] && echo set', got.stderr)
        self.assertNotIn("FAKE_TOKEN_NAME_ONLY", got.stderr + got.stdout)

    def test_a_normal_command_is_exit_0_and_silent(self):
        got = self.call("git status")
        self.assertEqual((got.returncode, got.stdout, got.stderr), (0, "", ""))

    def test_input_it_cannot_read_is_refused(self):
        for stdin in ("not json", "{}", '{"tool_input": {}}', '{"tool_input": {"command": 5}}'):
            with self.subTest(stdin=stdin):
                self.assertEqual(self.run_hook(stdin).returncode, 2)


class TheSettings(unittest.TestCase):
    """The committed settings run this script, fail closed, and deny Read on .env* files."""

    def setUp(self):
        with open(os.path.join(HERE, "settings.json"), encoding="utf-8") as f:   # showcase: the project's .claude/settings.json, kept beside the hooks
            self.settings = json.load(f)

    def test_the_hook_is_registered_on_bash_and_fails_closed(self):
        entries = [e for e in self.settings["hooks"]["PreToolUse"] if e["matcher"] == "Bash"]
        self.assertEqual(len(entries), 1)
        hook = entries[0]["hooks"][0]
        self.assertEqual(hook["type"], "command")
        self.assertIn(".claude/hooks/block_secrets.py", hook["command"])
        self.assertIn("$CLAUDE_PROJECT_DIR", hook["command"])
        self.assertEqual(hook["onFailure"], "block")

    def test_read_is_denied_on_env_files(self):
        deny = self.settings["permissions"]["deny"]
        for rule in ("Read(./.env*)", "Read(**/.env*)", "Read(//**/.env*)"):
            self.assertIn(rule, deny)

    def test_nothing_turns_hooks_off(self):
        self.assertNotIn("disableAllHooks", self.settings)


if __name__ == "__main__":
    unittest.main(verbosity=1)
