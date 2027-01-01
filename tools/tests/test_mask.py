"""BASE-21: the mask over tool output, the filter, the calls that would print a secret and masked values written back.

Every token here is put together at run time, so that no scanner takes one for real.
"""
import base64
import contextlib
import json
import os
import random
import string
import subprocess
import time
import unittest
import unittest.mock

import guard_support as gs
from guard_support import guard, rt
from team_tool import mask
from team_tool.guard import leaks

BIN = os.path.join(gs.REPO, "skills/project-profiling/references")


def chars(n, seed=1, letters=string.ascii_letters + string.digits):
    return "".join(random.Random(seed).choice(letters) for _ in range(n - 2)) + "a7"


UPPER = string.ascii_uppercase + string.digits
TOKENS = [
    ("github", "gh" + "p_" + chars(36)), ("github", "gh" + "s_" + chars(36)),
    ("github", "gh" + "s_123456_ey" + "J" + chars(60) + "." + chars(80)),
    ("github", "github" + "_pat_" + chars(22) + "_" + chars(59)),
    ("gitlab", "gl" + "pat-" + chars(20)), ("anthropic", "sk-" + "ant-api03-" + chars(90) + "-_x"),
    ("openai", "sk-" + "proj-" + chars(60) + "_-" + chars(9)), ("openai", "sk-" + chars(48)),
    ("slack", "xox" + "b-123456789012-" + chars(24)), ("aws", "AK" + "IA" + "Q7" * 8), ("aws", "AS" + "IA" + "Q7" * 8),
    ("google", "AI" + "za" + chars(35)), ("linear", "lin" + "_api_" + chars(40)),
    ("stripe", "sk" + "_live_" + chars(24)), ("stripe", "rk" + "_live_" + chars(24)), ("npm", "npm" + "_" + chars(36)),
    ("stripe", "sk" + "_test_" + chars(24)), ("gitlab", "gl" + "rt-" + chars(20)), ("huggingface", "hf" + "_" + chars(34)),
    ("slack", "xa" + "pp-1-A0" + chars(9) + "-123456789-" + chars(40)), ("pypi", "py" + "pi-" + chars(80)),
    ("sendgrid", "S" + "G." + chars(22) + "." + chars(43)),
    ("jwt", "ey" + "J" + chars(33) + ".ey" + "J" + chars(70) + "." + chars(43)),
]
TOKEN = TOKENS[0][1]


def key_lines(n=5):
    return [chars(64, seed) for seed in range(n)] + [chars(22, 99) + "=="]


def pem(lines, kind="RSA PRIVATE KEY", joint="\n", closed=True):
    dashes = "-" * 5
    end = [dashes + "END " + kind + dashes] if closed else []
    return joint.join([dashes + "BEGIN " + kind + dashes, *lines, *end])


class MaskTest(unittest.TestCase):
    def test_known_shapes_are_masked_and_the_text_around_them_stays(self):
        for kind, token in TOKENS:
            for before, after in (("", ""), ("a ", " b"), ('"', '",'), ("x=", "\n"), ("https://u:", "@host/"),
                                  ('{\\"t\\":\\"', '\\"}'), ("line\\n", "\\n")):
                with self.subTest(kind=kind, before=before):
                    self.assertEqual(mask.text(before + token + after), f"{before}<masked:{kind}>{after}")

    def test_a_name_tells_a_secret_on_a_command_line(self):
        value = "Zq9" + "tr4vlmX2"
        weak = "hunter" + "secret"
        for text in (
                f"export GH_TOKEN={value}", f"1234 /bin/bash -c export DB_PASSWORD='{weak}' && run",
                f'declare -x API_KEY="{weak} two"', f"export SECRET=\\\"{weak}\\\"", f"node a.js --token={weak}",
                f"node a.js --db-password {value} --port 1", f"docker run -e APP_SECRET={value} img",
                f"PATH=/bin\0AWS_SECRET_ACCESS_KEY={value}\0HOME=/x", f'"Env": ["MY_API_KEY={value}",',
                f"JWT_PRIVATE_KEY={value}", f"curl -H PRIVATE-TOKEN: {value}", f"  GITHUB_TOKEN: {value}\n",
                f"GH_TOKEN={value}", f"cc -DAPI_TOKEN={value} a.c", f'{{"GH_TOKEN": "{value}", "A": 1}}',
                f"{{'DB_PASSWORD': '{value}'}}", f'{{\\"API_KEY\\":\\"{value}\\"}}', f'A=1\nGH_TOKEN="{value}"\n',
                f"[A=1, GH_TOKEN={value}, B=2]", f"aws_secret_access_key = {value}{chars(29)}\n",
                f'export DB_PASSWORD="{weak}\\"x"'):
            with self.subTest(text=text):
                found = mask.text(text)
                self.assertIn("<masked:secret>", found)
                self.assertNotIn(value, found)
                self.assertNotIn(weak, found)
                self.assertEqual(mask.text(found), found)

    def test_the_text_around_a_named_value_stays(self):
        value = "Zq9" + "tr4vlmX2"
        for before, after in (('export GH_TOKEN=\\"', '\\"'), ('export GH_TOKEN="', '"; ls'), ("[GH_TOKEN=", ", B=2]"),
                              ('{"GH_TOKEN": "', '"}'), ("GH_TOKEN='", "'\n")):
            self.assertEqual(mask.text(before + value + after), before + "<masked:secret>" + after)

    def test_credentials_of_requests(self):
        value, basic = chars(24), base64.b64encode(b"user:" + b"plainpass").decode()
        for before, secret, after in (
                ("Authorization: Bearer ", value, "\n"), ("> authorization: bearer ", value, "\r\n"),
                ("AUTHORIZATION: basic ", basic, ""), ("aUTHORIZATION: tOKEN ", value, " x"),
                ("http.https://h/.extraheader=AUTHORIZATION: basic ", basic, "\n"),
                ('{"Authorization": "Bearer ', value, '"}'), ('{\\"authorization\\":\\"Bearer ', value, '\\"}'),
                ("Proxy-Authorization: Basic ", basic, ""), ("curl -H 'Authorization: token ", value, "' https://h"),
                ("//registry.h/:_authToken=", value, "\n"), ("postgres://app:", value, "@db:5432/x"),
                ("https://", value, "@h/a.git"), ("https://x-access-token:", value, "@h/a.git (fetch)")):
            with self.subTest(before=before):
                self.assertEqual(mask.text(before + secret + after), before + "<masked:secret>" + after)

    def test_a_token_cut_by_colours_is_masked(self):
        for text in ("\x1b[01;31m\x1b[K" + TOKEN[:4] + "\x1b[m\x1b[K" + TOKEN[4:], "a\x1b[Kexport GH_TOKEN\x1b[m=" + TOKEN):
            self.assertRegex(mask.text(text), r"\A(?:aexport GH_TOKEN=)?<masked:github>\Z")
        text = "\x1b[31mred\x1b[m " + TOKEN
        self.assertEqual(mask.text(text), "red <masked:github>")
        self.assertEqual(mask.text("\x1b[31mred\x1b[m token"), "\x1b[31mred\x1b[m token")

    def test_encoded_files_stay(self):
        google = "AI" + "za" + chars(35)
        data = "ab+" + google + "/" + "AK" + "IA" + "Q7" * 8 + "+cd=="
        for value in (
                {"type": "image", "file": {"base64": data, "type": "image/png"}},
                [{"type": "image", "data": data, "mimeType": "image/png"}], {"type": "audio", "data": data},
                {"source": {"type": "base64", "media_type": "application/pdf", "data": data}},
                {"resource": {"blob": data, "uri": "a://b"}},
                {"stdout": "data:image/png;base64," + data + "\n", "stderr": "", "isImage": True},
                {"stdout": "<img src='data:image/png;base64," + data + "'>"}):
            with self.subTest(value=value):
                self.assertIs(mask.masked(value), value)
        for value in ({"data": google}, {"type": "text", "data": google}, {"base64": "a " + TOKEN},
                      {"stdout": "data:image/png;base64," + data + "\n" + TOKEN, "isImage": True}):
            with self.subTest(value=value):
                self.assertNotIn(google if "data" in value else TOKEN, json.dumps(mask.masked(value)))
        self.assertEqual(mask.text("x" + google), "x" + google)
        self.assertEqual(mask.text(google + "x"), google + "x")

    def test_code_and_prose_stay(self):
        for text in (
                'API_TOKEN = readToken("abc12345")', "const apiKey = process.env.API_KEY2;", "TOKEN=$(gh auth token)",
                "export GH_TOKEN=$(gh auth token)", 'export GH_TOKEN="$1"', "export GH_TOKEN=${GH_TOKEN:-none}",
                "export GH_TOKEN=<value>", "export API_KEY=YOUR_API_KEY", "export MAX_TOKEN=4096",
                "def f(token=default1, password=None):", "Client(API_KEY=settings1.API_KEY, x=1)",
                "SECRET=os.environ['SECRET1']", 'SECRET="abc12345"', "the token is 12345abcdef long",
                "--token is required", "--password <value>", "TOKEN: string1;", "token=abc12345", "x.API_TOKEN=abc12345x",
                "class sk-loading-indicator-container-small", "task-" + "1a2b" * 8, "sk-" + "a" * 30, "npm_config_registry_url",
                "ghp_xxx", "highlight_" + "a" * 40, "eyJhbGciOi.x.y",
                "--color-token: 12px1234", "--input-token: 0.5rem12a;", "docker build --secret id=npm1,src=x .",
                "--private-key ./keys/id_rsa1", "--private-key keys/deploy1.pem", "--password=/run/secrets/db1",
                "DB_PASSWORD=/run/secrets/db1", "--token=string", "--password=<password>", "ERROR_TOKEN: E1234567",
                "SECRET: sha256:abc1", "IMAGE_SECRET=sha256:abc12345", '"GH_TOKEN": "GH_TOKEN"', '"API_KEY": "test-key-1"',
                "postgres://postgres:postgres@db", "https://git@h/a", "http://h:8080/a1b2c3d4e5f6a7b8@x", "postgres://u:${DB_PASS1}@h",
                "Authorization: Bearer <token>", "Authorization: Bearer YOUR_TOKEN1", "Authorization: Basic authentication",
                "authorization: `Bearer ${token1}`", "Authorization: Bearer test-token-1", "_authToken=${NPM_TOKEN}",
                "aws_secret_access_key = os.environ[1]", "Authorization: token required", "MALAYSIA" + "Q7" * 8, "-" * 60, "<masked:github>",
                'if text.startswith("' + pem([], closed=False) + '"):\n    return load(path)\n' + "x = 1\n" * 40,
                pem([]), pem(["..."]), pem([chars(64)], "PUBLIC KEY"), pem([chars(64)], "CERTIFICATE")):
            with self.subTest(text=text):
                self.assertEqual(mask.text(text), text)

    def test_private_keys(self):
        lines = key_lines()
        for kind in ("RSA PRIVATE KEY", "PRIVATE KEY", "OPENSSH PRIVATE KEY", "EC PRIVATE KEY", "PGP PRIVATE KEY BLOCK"):
            self.assertEqual(mask.text("a\n" + pem(lines, kind) + "\nb"), "a\n<masked:private-key>\nb")
        intro = ["Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-256-CBC,00", ""]
        self.assertEqual(mask.text(pem(intro + lines) + "\nb"), "<masked:private-key>\nb")
        self.assertEqual(mask.text(pem(lines, joint="\\n")), "<masked:private-key>")
        numbered = "\n".join("f.pem:%d:%s" % (i, line) for i, line in enumerate(pem(lines).split("\n")))
        self.assertEqual(mask.text(numbered), "f.pem:0:<masked:private-key>")
        self.assertEqual(mask.text(pem(lines, closed=False) + "\nnext step\n"), "<masked:private-key>\nnext step\n")
        self.assertEqual(mask.text(pem(intro + lines[:3], closed=False)), "<masked:private-key>")
        self.assertEqual(mask.text(pem(lines) + "\n" + pem(lines)), "<masked:private-key>\n<masked:private-key>")

    def test_only_strings_change(self):
        value = {"stdout": f"a {TOKEN}", "n": 1.5, "ok": None, "list": [True, {"x": TOKEN}, "é\ud800"], "s": ""}
        found = mask.masked(value)
        self.assertEqual(found, {**value, "stdout": "a <masked:github>", "list": [True, {"x": "<masked:github>"}, "é\ud800"]})
        clean = {"a": ["b", {"token": "c"}]}
        self.assertIs(mask.masked(clean), clean)

    def test_long_text_takes_linear_time(self):
        for piece in ("eyJ", "-eyJa.", "sk-a", "TOKEN ", 'TOKEN="', "TOKEN", "export ", pem([], closed=False), "\n",
                      "A" * 50 + "\n", "A_", "xox", "://a:", "https://", "a7", "Authorization: Bearer ", "data:a;base64,A", "\\",
                      'TOKEN="\\', "TOKEN='\\\\", "\x1b[", "_authToken=a7", "SG.", 'TOKEN": "', "basic "):
            text = piece * (600_000 // len(piece))
            start = time.perf_counter()
            mask.text(text)
            self.assertLess(time.perf_counter() - start, 4, piece[:12])


class HookTest(unittest.TestCase):
    def run_tool(self, args, data):
        done = subprocess.run([*gs.TOOL, *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        return done.returncode, done.stdout, done.stderr

    def test_the_hook_answers_only_when_it_masks(self):
        def event(name, response):
            return json.dumps({"hook_event_name": "PostToolUse", "tool_name": name, "tool_response": response}).encode()
        for name, response, expected in (
                ("Bash", {"stdout": TOKEN, "stderr": "", "interrupted": False},
                 {"stdout": "<masked:github>", "stderr": "", "interrupted": False}),
                ("Read", {"type": "text", "file": {"content": f"x\n{TOKEN}", "numLines": 2}},
                 {"type": "text", "file": {"content": "x\n<masked:github>", "numLines": 2}}),
                ("mcp__a__b", [{"type": "text", "text": TOKEN}], [{"type": "text", "text": "<masked:github>"}])):
            code, out, err = self.run_tool(["guard", "mask"], event(name, response))
            self.assertEqual((code, err), (0, b""))
            self.assertEqual(json.loads(out)["hookSpecificOutput"],
                             {"hookEventName": "PostToolUse", "updatedToolOutput": expected})
        for data in (event("Bash", {"stdout": "a token"}), b"", b"{", TOKEN.encode(), b"\xff" + TOKEN.encode(),
                     json.dumps([TOKEN]).encode(), json.dumps({"tool_input": TOKEN}).encode(),
                     ("[" * 100_000 + TOKEN).encode()):
            self.assertEqual(self.run_tool(["guard", "mask"], data), (0, b"", b""), data[:20])

    def test_the_hook_is_registered_for_every_reading_tool(self):
        with open(os.path.join(gs.REPO, "hooks/hooks.json"), encoding="utf-8") as file:
            entry, = json.load(file)["hooks"]["PostToolUse"]
        for tool in ("Bash", "PowerShell", "Read", "Grep", "WebFetch", "mcp__server__tool"):
            self.assertRegex(tool, "^(?:%s)$" % entry["matcher"])
        self.assertIn("guard mask", entry["hooks"][0]["command"])

    def test_an_image_event_gets_no_answer(self):
        data = "ab+" + "AI" + "za" + chars(35) + "/cd=="
        event = {"tool_name": "Read", "tool_response": {"type": "image", "file": {"base64": data, "type": "image/png"}}}
        self.assertEqual(self.run_tool(["guard", "mask"], json.dumps(event).encode()), (0, b"", b""))

    def test_the_filter(self):
        script = os.path.join(BIN, "rule-checks.sh")
        env = {**os.environ, "AI_DEV_TEAM_TOOL": gs.TOOL_PROGRAM}
        for data, expected in ((f"1 a --x {TOKEN}\n2 b".encode(), b"1 a --x <masked:github>\n2 b"),
                               (b"\xff\r\n" + TOKEN.encode(), b"\xff\r\n<masked:github>"), (b"", b"")):
            done = subprocess.run(["bash", script, "mask"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=env, timeout=30)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, expected, b""))


DENIED = {
    "arguments": [
        "ps aux", "ps -ef", "ps -eF", "ps ax", "ps -ax", "ps -aux | grep node", "ps auxww | grep -v grep", "ps -fp 12",
        "ps -eo pid,args", "ps -eo pid,cmd --sort=pid", "ps -o command= -p 1", "ps --format pid,args", "ps -p 1 -o args=",
        "ps -o pid -o args", "ps -o 'pid args'", "ps axo pid,cmd:50", "ps 1234", "ps u -p 3", "/bin/ps -ef", "sudo ps -ef",
        "pgrep -a node", "pgrep -af node", "pgrep -fa node | head", "pgrep --list-full x",
        "cat /proc/12/cmdline", "tr '\\0' ' ' < /proc/$p/cmdline", "for p in 1 2; do cat /proc/$p/cmdline; done",
        "strings /proc/*/cmdline", "xargs -0 < /proc/1/cmdline", "cd /tmp && ps -ef", "ls; ps -ef 2>&1",
        "bash -c 'ps aux'", 'bash -lc "ps -ef | head"', "eval 'ps aux'", "x=$(ps -ef | grep vite)", 'echo "$(ps aux)"',
        "echo `ps aux`", "( ps aux )", "if true; then ps aux; fi", "pgrep node | xargs ps -o pid,args -p",
        "bash <<'EOF'\nps aux\nEOF", "a=1\nps aux\n", "ps aux > /tmp/list.txt", "run-heavy.sh ps aux", "ps aux |\n  sort",
        "timeout 5 ps -ef", "diff <(ps aux) b", "ps aux | tee x | sort", "F=/proc/1/cmdline; cat $F",
        "{ ps aux; } | sort", "ps aux | grep mask", "while read l; do echo $l; done < <(ps -ef)", "ps aux; cat < <(ls)",
        "watch ps aux", "watch -n 2 'ps aux'", 'ps -eo "%p %a"', "ps -ef | awk '{print $8}'", "ps aux | awk '{print}'",
        "ps -eo args,pid | awk '{print $2}'", "ps aux | awk '1;{print $2}'", "while read l; do echo $l; done < /proc/1/cmdline",
    ],
    "environment": [
        "env", "env | sort", "env | grep TOKEN", "printenv", "printenv | grep GH", "export -p", "export", "set",
        "set | grep TOKEN", "declare -x", "declare -p", "typeset -x", "cat /proc/self/environ", "sudo env", "env -0",
        "tr '\\0' '\\n' < /proc/12/environ", "ps e", "ps eww -p 12", "ps auxe", "A=1 env", "cat /proc/1/environ | rule-checks.sh mask",
        "env | rule-checks.sh mask", "bash -c env", "cd x; env", "echo \"$(env)\"", "/usr/bin/env",
        "sort < <(env)", "builtin set", "while read l; do echo $l; done < /proc/1/environ", "env | cut -d= -f2",
        "env | cut -d= -f1", "env | cut -d '=' -f 1 | sort", "env | sed 's/=.*//'", "env | awk -F= '{print $1}'",
        "printenv | sed 's/=.*//'", "set | grep -o '^[A-Z_]*='", "export -p | cut -d= -f1", "declare -x | sed 's/=.*//'",
        "env | sort | cut -d= -f1 | head", "{ env; } | cut -d= -f1", "ps eww | cut -d= -f1",
        "env | cut -d= -f1-", "env | sed 's/=.*/x&/'", "{ cat; } < /proc/1/environ",
    ],
    "variable": [
        "echo $GH_TOKEN", 'echo "token: ${GH_TOKEN}"', "printf '%s\\n' \"$DB_PASSWORD\"", "printenv GH_TOKEN",
        'echo "${API_KEY:0:4}"', "echo $GH_TOKEN | head -c 8", 'echo "$GH_TOKEN" | base64', "cat <<< $GH_TOKEN",
        "bash -c 'echo $GH_TOKEN'", "echo $GH_TOKEN >&2", "echo $GH_TOKEN > /dev/stderr", "declare -p GH_TOKEN",
        'token=$(curl -s u | jq -r .t); echo "$token"', "[ -n x ] && echo $CLIENT_SECRET", "{ echo $GH_TOKEN; }",
        "echo $GH_TOKEN | tee f", 'echo "x $(printenv GH_TOKEN)"', "echo $GH_TOKEN | tr a b | cat",
        "cat <<EOF\ntoken $GH_TOKEN\nEOF", "cat <<-EOF | sort\n${GH_TOKEN}\nEOF",
    ],
    "login": [
        "gh auth token", "gh auth token | head -c 9", 'echo "$(gh auth token)"', "gh auth token --hostname h",
        "gh auth status --show-token", "gh auth status -t", "printf %s `gh auth token`", "cd x && gh auth token 2>&1",
        "cat < <(gh auth token)",
    ],
    "session": [
        "cat ~/.claude/session-env/a/b.sh", "grep -r TOKEN ~/.claude/session-env", "head $HOME/.claude/session-env/*/x",
        "cat $CLAUDE_ENV_FILE", 'cat "${CLAUDE_ENV_FILE}"', "source ~/.claude/session-env/x", "cd ~/.claude/session-env",
        "cat < /home/u/.claude/session-env/x", "D=~/.claude/session-env; cat $D/a", "python3 -m json.tool ~/.claude/session-env/x",
        "cat $CLAUDE_CONFIG_DIR/session-env/x", "find ~/.claude/session-env -type f -exec cat {} +",
        "cat ~/.claude/*/a/b.sh", "cat ~/.claude/session-*/a", "cd ~/.claude && cat session-env/a/b", "cd ~/.claude; cat ./*/a/b",
        "cd ~/.claude && grep -rn x *", "cat $HOME/.claude/*/a", "cat $CLAUDE_CONFIG_DIR/*/a",
        "cat " + os.path.expanduser("~/.claude/*/a"), "cd /repo; cd ~/.claude && ls; cat */a/b", "cd ~ && cat .claude/*/a",
        "cd ~/.claude; bash -c 'cat */a/b'; cd /repo", "cd ~/.claude; echo \"$(cat */a/b)\"; cd /repo",
        "while read l; do echo $l; done < ~/.claude/session-env/a",
    ],
}
ALLOWED = [
    "ps", "ps -e", "ps -A", "ps -eo pid,etime,comm", "ps -o pid= -p 1", "ps -eo pid,ppid,etime,comm,stat,rss,%cpu",
    "ps axo pid,comm", "ps -C node -o pid,rss", "ps --help", "ps -u root", "ps -p 1 -o pid,comm=args",
    "pgrep node", "pgrep -f 'vite --port'", "pgrep -fl node", "pgrep -u a -f x",
    "ps aux | rule-checks.sh mask", 'ps -ef | grep node | "$TEAM_BIN/rule-checks.sh" mask', "pgrep -af x | bash /p/rule-checks.sh mask",
    "{ ps aux; ls; } | rule-checks.sh mask", "(ps aux) | rule-checks.sh mask | head",
    "for p in 1 2; do cat /proc/$p/cmdline; echo; done | rule-checks.sh mask", "bash -c 'ps aux' | rule-checks.sh mask",
    "ps aux |\n  rule-checks.sh mask", 'M="/x/rule-checks.sh mask"; ps aux | $M',
    "ps aux | wc -l", "if ps aux | grep -q '[v]ite'; then echo up; fi", "ps -ef > /dev/null",
    "grep -rn 'ps aux' src", "echo 'run ps aux or env'", 'git commit -m "Refuse ps aux and echo \\$GH_TOKEN"',
    "rg '/proc/[0-9]+/cmdline' tools", "grep -rn '/proc/1/environ' src", "echo /proc/1/environ", "ls /proc/1/environ",
    "cat > notes.md <<'EOF'\nps aux; env; echo $GH_TOKEN\ngh auth token\nEOF", "cat apps aux", "npm run ps -- aux",
    "git commit -F - <<'EOF'\nStop `ps aux`\n\nenv\nset\nEOF", "gh pr create --body \"$(cat <<'EOF'\nuse env\nps aux\nEOF\n)\"",
    "cat /proc/meminfo", "cat /proc/1/status", "# ps aux\nls", "ls # env", "command -v env", "which env ps", "type ps",
    "env FOO=1 node a.js", "env -u X node a.js", "env --version", "set -e; ls", "set -euo pipefail", "set -- a b",
    "export A=1", "export GH_TOKEN=$(gh auth token)", "declare -x A=1", "declare -A map", "printenv PATH", "compgen -e",
    "env | grep -c TOKEN", "env | grep -q ^GH_TOKEN=", "npm config set x y", "git config --get x",
    "echo $HOME", "echo '$GH_TOKEN'", 'echo "\\$GH_TOKEN"', '[ -n "$GH_TOKEN" ] && echo set', "echo ${#GH_TOKEN}",
    'echo "${GH_TOKEN:+set}"', "echo ${GH_TOKEN+set}", 'echo "$GH_TOKEN" | gh auth login --with-token', "echo $TOKENS_USED",
    'printf %s "$GH_TOKEN" | sha256sum | cut -c1-8', 'printf %s "$GH_TOKEN" | wc -c', "echo $GH_TOKEN > /dev/null",
    'curl -H "Authorization: Bearer $GH_TOKEN" https://h/x', "printf -v x '%s' \"$GH_TOKEN\"", "x=$(printenv GH_TOKEN)",
    "GH_TOKEN=$(gh auth token) gh pr list", "gh auth token | docker login ghcr.io -u x --password-stdin", "gh auth status",
    "t=$(gh auth token)", "gh auth token > /dev/null", "gh auth login --with-token <<< \"$(gh auth token)\"", "gh auth token --help",
    "gh auth token | wc -c", "curl -H \"Authorization: token $(gh auth token)\" https://h/x", "echo $((TOKEN + 1)) ok",
    "ls ~/.claude/session-env", "grep -rn '~/.claude/session-env' src", "grep -e ~/.claude/session-env -r src",
    'echo \'export GH_TOKEN=$(gh auth token)\' >> "$CLAUDE_ENV_FILE"', '[ -f "$CLAUDE_ENV_FILE" ]', "ls ~/.claude/projects",
    'git commit -m "no call reads ~/.claude/session-env files"', "echo 'unclosed", "case $x in a) ls;; esac",
    "for token in a b; do run \"$token\"; done", "", "f() { ls; }; f",
    "compgen -e | grep TOKEN", "env | cut -d= -f1 | wc -l", "env | cut -d= -f1 > /dev/null", "env A=b cut -d= -f1 f",
    "cut -d= -f1 .env.example", "awk -F= '{print $1}' names.txt",
    "ps aux | awk '{print $2}'", "ps aux | grep vite | awk '/node/ {print $2, $3}' | sort", "declare -a", "declare -A",
    "cat <<'EOF'\n$GH_TOKEN\nEOF", "cat > f <<EOF\n$GH_TOKEN\nEOF", "cat <<EOF\n${#GH_TOKEN} $HOME \\$GH_TOKEN\nEOF",
    "cat ~/.claude/*.json", "cat ~/.claude/plugins/*/a", "cd ~/.claude && cat settings.json", "cat session-env/a", "watch ls",
    "cat .claude/*/SKILL.md", "cd .claude && cat */x",
    "grep -rn foo /repo/.claude/*", "cat /repo/.claude/*/SKILL.md", "cd /repo/.claude && cat */x", "cat $REPO/.claude/*/x",
    "cd ~/.claude && ls; cd /repo && cat */x", "ps aux --sort=-%mem | awk '{print $2,$4}'",
    "diff <(ls a) <(ls b)", "cat < <(ls)", "while read l; do echo $l; done < <(ls)",
]


class LeakTest(gs.GuardCase):
    def test_calls_that_print_a_secret(self):
        for kind, commands in DENIED.items():
            for command in commands:
                with self.subTest(command=command):
                    found = leaks.shell_leak(command)
                    self.assertEqual(found and found[0], kind)

    def test_calls_that_print_none(self):
        for command in ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(leaks.shell_leak(command))

    def test_the_text_names_the_way_out_and_no_value(self):
        def text(command):
            return leaks.leak_reason(leaks.shell_leak(command), "/p")
        self.assertIn('`ps -ef | "/p/rule-checks.sh" mask`', text("ps -ef | grep x"))
        for command in (f"export GH_TOKEN={TOKEN}; pgrep -af {TOKEN}", f"T={TOKEN}; ps $T aux", f"GH_TOKEN={TOKEN}; echo $GH_TOKEN",
                        "PASSWORD=plainword; echo $PASSWORD", "P=plainword; pgrep -af $P"):
            self.assertNotIn(TOKEN, text(command))
            self.assertNotIn("plainword", text(command))
        names = text("env | cut -d= -f1")
        self.assertTrue("`compgen -e`" in names and "several lines" in names, names)
        for kind in leaks.KINDS:
            shown = leaks.leak_reason((kind, "x"), "/p")
            self.assertIn("BASE-21", shown)
            self.assertNotIn("{{", shown)

    def test_a_long_command_is_read_in_time(self):
        for piece in ("ps aux | ", "cat < <(", "cat <<EOF\n$TOKEN\n", "cat <<EOF\n$TOKEN\nEOF\n", "$(env) ", "{ set; ", "( ps ", "echo $TOKEN; ", "< ", "'a' ps ", "if env "):
            start = time.perf_counter()
            leaks.shell_leak(piece * (60_000 // len(piece)))
            self.assertLess(time.perf_counter() - start, 5, piece)


    def test_no_command_ends_in_an_error(self):
        pieces = ["<", ">", "<(", ">(", "(", ")", "|", "&", ";", "<<", "<<<", "()", "{", "}", "do", "done", "if", "fi", "for", "ps",
                  "aux", "env", "$TOKEN", "2", "'", '"', "`", "$(", "\n", "EOF", "cat", "cd", "watch", "builtin", "[", "function",
                  "case", "esac", "awk", "cut", "-d=", "~/.claude/*", "xargs", "-", "bash", "-c"]
        pick = random.Random(5)
        for _ in range(4000):
            command = " ".join(pick.choice(pieces) for _ in range(pick.randint(1, 12)))
            with self.subTest(command=command), contextlib.suppress(rt.Fail):  # a bracket left open, which no shell runs
                leaks.shell_leak(command + " env")


class SessionTest(gs.GuardCase):
    def setUp(self):
        super().setUp()
        tmp = gs.scratch()
        self.root = os.path.join(tmp, "repo")
        gs.write(f"{self.root}/.ai-dev-team/workspace/02_tasks.md", "# board\n")
        os.makedirs(f"{self.root}/.git", exist_ok=True)
        lead, plain = os.path.join(tmp, "lead.jsonl"), os.path.join(tmp, "plain.jsonl")
        gs.write(lead, gs.skill_load())
        gs.write(plain, "{}\n")
        gs.team_on("lead")
        event = {"cwd": self.root, "hook_event_name": "PreToolUse"}
        self.lead = {**event, "session_id": "lead", "transcript_path": lead}
        self.agent = {**self.lead, "agent_id": "a1", "agent_type": "ai-dev-team:developer"}
        self.plain = {**event, "session_id": "plain", "transcript_path": plain}

    def denied(self, by, tool, **tool_input):
        out = guard.hook_output(gs.jdump({**by, "tool_name": tool, "tool_input": tool_input}))
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""

    def test_team_sessions_are_refused_and_others_are_not(self):
        env_file = os.path.expanduser("~/.claude/session-env/s/hook.sh")
        for by in (self.lead, self.agent):
            self.assertIn("BASE-21", self.denied(by, "Bash", command="ps aux"))
            self.assertIn("BASE-21", self.denied(by, "Read", file_path=env_file))
            self.assertIn("BASE-21", self.denied(by, "Grep", pattern="x", path=os.path.dirname(env_file)))
            self.assertEqual(self.denied(by, "Bash", command="ps -eo pid,comm"), "")
            self.assertEqual(self.denied(by, "Read", file_path=f"{self.root}/a.py"), "")
            self.assertEqual(self.denied(by, "Grep", pattern="/.claude/session-env/", path=self.root), "")
        self.assertEqual(self.denied(self.plain, "Bash", command="ps aux"), "")
        self.assertEqual(self.denied(self.plain, "Read", file_path=env_file), "")

    def test_no_deny_text_carries_a_token(self):
        text = self.denied(self.agent, "Bash", command=f"nohup run {TOKEN} &")
        self.assertIn("BASE-14", text)
        for command in (f"git checkout -- {TOKEN}.txt", f"rm -rf $X/{TOKEN}", f"pkill -f {TOKEN}"):
            text = self.denied(self.agent, "Bash", command=command)
            self.assertTrue(text)
            self.assertNotIn(TOKEN, text)

    def test_a_masked_value_is_not_written_back(self):
        mark = "<masked:" + "github>"
        env = f"{self.root}/.env"
        by = self.agent
        for tool, given in (
                ("Write", {"file_path": env, "content": f"A=1\nGH={mark}\n"}),
                ("Edit", {"file_path": env, "old_string": "A=1", "new_string": f"A={mark}"}),
                ("MultiEdit", {"file_path": env, "edits": [
                    {"old_string": "a", "new_string": "b"}, {"old_string": "A=1", "new_string": f"A={mark}"}]}),
                ("Bash", {"command": f"echo 'GH={mark}' >> .env"}),
                ("Bash", {"command": f"cat > {env} <<'EOF'\nGH={mark}\nEOF"}),
                ("Bash", {"command": f"sed -i 's/x/{mark}/' .env"}),
                ("Bash", {"command": f"printf '{mark}' | tee .env"})):
            with self.subTest(tool=tool, given=given):
                text = self.denied(by, tool, **given)
                self.assertIn("BASE-21", text)
                self.assertIn(".env", text)
        gs.write(f"{self.root}/a.txt", f"x {mark}\n")
        for tool, given in (
                ("Write", {"file_path": f"{self.root}/README.md", "content": f"shows {mark}"}),
                ("Write", {"file_path": f"{self.root}/a.txt", "content": f"y {mark}\n"}),
                ("Write", {"file_path": f"{self.root}/tools/tests/test_mask.py", "content": f"X = '{mark}'\n"}),
                ("Write", {"file_path": f"{self.root}/x.py", "content": "'<masked:%s>' % kind\n"}),
                ("Write", {"file_path": f"{self.root}/x.py", "content": "SHOWN = '<masked:email>'\n"}),
                ("Edit", {"file_path": f"{self.root}/a.txt", "old_string": f"x {mark}", "new_string": f"y {mark}"}),
                ("Bash", {"command": f"grep -rn '{mark}' src 2>/dev/null"}),
                ("Bash", {"command": f"echo '- {mark}' >> notes.md"})):
            with self.subTest(tool=tool, given=given):
                self.assertNotIn("BASE-21", self.denied(by, tool, **given))

    def test_a_masked_value_is_refused_wherever_the_mask_runs(self):
        mark = "<masked:" + "github>"
        env = f"{self.root}/.env"
        off = {**self.lead, "session_id": "off"}
        gs.write(f"{self.root}/.ai-dev-team/local.md", "leader_guard: off\n")
        elsewhere = {**self.plain, "cwd": gs.scratch()}
        for by in (self.plain, self.lead, self.agent, off, elsewhere):
            self.assertIn("BASE-21", self.denied(by, "Write", file_path=env, content=mark))
            self.assertIn("BASE-21", self.denied(by, "Bash", command=f"echo '{mark}' >> {env}"))
            self.assertEqual(self.denied(by, "Bash", command="ps aux"), "")

    def test_one_failing_check_leaves_the_other(self):
        with unittest.mock.patch.object(leaks, "shell_leak", side_effect=AttributeError):
            self.assertIn("BASE-21", self.denied(self.lead, "Bash", command="echo '<masked:" + "github>' > .env"))
        with unittest.mock.patch.object(leaks, "masked_write_denied", side_effect=AttributeError):
            self.assertIn("BASE-21", self.denied(self.lead, "Bash", command="ps aux"))


if __name__ == "__main__":
    unittest.main()
