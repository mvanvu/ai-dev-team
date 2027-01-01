"""Shared helpers of the script tests (test_scripts_*.py): the team scripts run as the skills run them.

`TOOL_UNDER_TEST` (a program path) sets `AI_DEV_TEAM_TOOL` for the scripts; unset, `bin/run` starts `tools/tool.py`.
"""
import atexit
import fcntl
import itertools
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import weakref
import zlib
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOL = os.path.abspath(os.environ["TOOL_UNDER_TEST"]) if os.environ.get("TOOL_UNDER_TEST") else None


def refs():
    return TESTS.parent.parent / "skills/project-profiling/references"


class Tmp:
    """A temporary folder, removed when the object is dropped or the run ends."""

    _numbers = itertools.count()

    def __init__(self):
        folder = os.path.join(tempfile.gettempdir(), "ai-dev-team-scripts-%d-%d" % (os.getpid(), next(Tmp._numbers)))
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        self._path = Path(folder).resolve()
        weakref.finalize(self, shutil.rmtree, str(self._path), True)

    def path(self):
        return self._path


# Scripts that derive a state folder from HOME must not reach the real one.
_home = tempfile.mkdtemp(prefix="ai-dev-team-scripts-home-")
atexit.register(shutil.rmtree, _home, True)


class Command:
    """A process being set up: every method but `output` and `spawn` returns the command, so calls chain.

    `output()` gives a CompletedProcess (`returncode`, `stdout` and `stderr` as bytes) with stdin closed unless set;
    `spawn()` gives a Popen whose streams are inherited unless set.
    """

    def __init__(self, program):
        self.program = str(program)
        self.argv = []
        self.envs = {}
        self.removed = set()
        self.cleared = False
        self.cwd = None
        self.streams = {}

    def arg(self, value):
        self.argv.append(str(value))
        return self

    def args(self, values):
        for value in values:
            self.arg(value)
        return self

    def env(self, key, value):
        self.envs[key] = str(value)
        self.removed.discard(key)
        return self

    def env_remove(self, key):
        self.envs.pop(key, None)
        self.removed.add(key)
        return self

    def env_clear(self):
        self.envs.clear()
        self.cleared = True
        return self

    def current_dir(self, folder):
        self.cwd = str(folder)
        return self

    def stdin(self, stream):
        self.streams["stdin"] = stream
        return self

    def stdout(self, stream):
        self.streams["stdout"] = stream
        return self

    def stderr(self, stream):
        self.streams["stderr"] = stream
        return self

    def get_args(self):
        return list(self.argv)

    def get_envs(self):
        return dict(self.envs)

    def environment(self):
        env = {} if self.cleared else {k: v for k, v in os.environ.items() if k not in self.removed}
        env.update(self.envs)
        return env

    def spawn(self, **kwargs):
        options = dict(self.streams)
        options.update(kwargs)
        return subprocess.Popen([self.program] + self.argv, cwd=self.cwd, env=self.environment(), **options)

    def output(self, input=None, timeout=600):
        options = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
        if input is None:
            options["stdin"] = subprocess.DEVNULL
        options.update(self.streams)
        return subprocess.run(
            [self.program] + self.argv,
            cwd=self.cwd,
            env=self.environment(),
            input=input,
            timeout=timeout,
            **options
        )


def cmd(program):
    c = Command(program)
    for key in os.environ:
        if key.startswith("GIT_") or key in (
            "CLAUDE_CONFIG_DIR",
            "AI_DEV_TEAM_TOOL",
            "TEAM_BIN",
            "TEAM_STATE",
            "TEAM_WS",
            "TEAM_TOOLS",
            "XDG_STATE_HOME",
        ):
            c.env_remove(key)
    if TOOL:
        c.env("AI_DEV_TEAM_TOOL", TOOL)
    c.env("HOME", _home)
    for who in ("AUTHOR", "COMMITTER"):
        c.env("GIT_%s_NAME" % who, "t").env("GIT_%s_EMAIL" % who, "t@e")
    return c.env("GIT_CONFIG_GLOBAL", "/dev/null").env("GIT_CONFIG_NOSYSTEM", "1")


def script(name):
    return cmd("bash").arg(refs() / name)


def text(output):
    return output.stdout.decode("utf-8", "replace")


def err(output):
    return output.stderr.decode("utf-8", "replace")


def git(folder, args):
    done = cmd("git").arg("-C").arg(folder).args(args).output()
    if done.returncode != 0:
        raise AssertionError("git %r: %s" % (args, err(done)))


def read(path):
    return Path(path).read_text(encoding="utf-8")


def write(path, body):
    """Text or bytes; the folder must exist."""
    Path(path).write_bytes(body if isinstance(body, (bytes, bytearray)) else body.encode("utf-8"))


def crc32(data):
    return zlib.crc32(data)


def png(rows, width, depth, ctype):
    def chunk(kind, body):
        data = kind + body
        return struct.pack(">I", len(body)) + data + struct.pack(">I", crc32(data))

    raw = b"".join(b"\0" + bytes(row) for row in rows)
    header = struct.pack(">II", width, len(rows)) + bytes([depth, ctype, 0, 0, 0])
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
    if ctype == 3:
        out += chunk(b"PLTE", bytes([0, 0, 0, 255, 255, 255]))
    return out + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def rgba(px, w, h):
    """Rows of one colour; each row is a bytearray a test may change."""
    return [bytearray(bytes(px) * w) for _ in range(h)]


def board_open(ws):
    out = script("rule-checks.sh").arg("board-open").arg(ws).output()
    if out.returncode != 0:
        raise AssertionError(err(out))
    return text(out)


def board_open_of(board):
    t = Tmp()
    write(t.path() / "02_tasks.md", board)
    return board_open(t.path())


def assert_shows(out, wanted, gone):
    for want in wanted:
        if want not in out:
            raise AssertionError("%r missing in\n%s" % (want, out))
    for unwanted in gone:
        if unwanted in out:
            raise AssertionError("%r in\n%s" % (unwanted, out))


TWO_TASKS = "| ID | Task | Status |\n|---|---|---|\n| T1 | one | todo |\n| T2 | two | done |\n\n## Notes\n"


def fake_plugin(t):
    """A plugin folder registered as a directory marketplace; returns (its references, a home, a bin with `claude`)."""
    folder = t.path() / "src"
    refs_copy = folder / "skills/project-profiling/references"
    refs_copy.mkdir(parents=True)
    for name in ("plugin-update.sh", "tool"):
        shutil.copy(str(refs() / name), str(refs_copy / name))
    (folder / "bin").mkdir()
    shutil.copy(str(refs() / "../../../bin/run"), str(folder / "bin/run"))
    if not TOOL:
        source = TESTS.parent
        (folder / "tools").mkdir()
        shutil.copy(str(source / "tool.py"), str(folder / "tools/tool.py"))
        shutil.copytree(
            str(source / "team_tool"), str(folder / "tools/team_tool"), ignore=shutil.ignore_patterns("__pycache__")
        )
    put(folder / ".claude-plugin/plugin.json", '{"version": "1.0.1"}')
    home = t.path() / "home"
    plugins = home / ".claude/plugins"
    plugins.mkdir(parents=True)
    source = {"source": {"source": "directory", "path": str(folder)}, "installLocation": str(folder)}
    write(plugins / "known_marketplaces.json", json.dumps({"mvanvu": source}))
    write(plugins / "installed_plugins.json", '{"plugins": {"ai-dev-team@mvanvu": [{"version": "1.0.2"}]}}')
    bin_dir = t.path() / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "claude"
    write(fake, '#!/usr/bin/env bash\necho "$*" >> "$LOG"\n')
    fake.chmod(0o755)
    return refs_copy, home, bin_dir


def put(path, body):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    write(path, body)


def archive_repo(t):
    """A repository under a path with a space, its team folder and the ignore lines the resolve snippet writes."""
    repo = t.path() / "my repo"
    state = repo / ".ai-dev-team"
    put(state / ".gitignore", "**/qa-artifacts/\n**/*.png\n**/.task-base/\n")
    git(t.path(), ["init", "-q", "my repo"])
    git(repo, ["add", "."])
    git(repo, ["commit", "-qm", "init"])
    return repo, state


def generated(archive):
    put(archive / "qa-artifacts/T1/big one.bin", "x")
    put(archive / ".task-base/T1", "x")
    put(archive / "shots/a b.png", "x")


def prune(t, args):
    return (
        script("rule-checks.sh")
        .args(args)
        .env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock")
        .env("AI_DEV_TEAM_SLOTS", "1")
        .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0")
        .env("AI_DEV_TEAM_PROC_SCAN", "0")
        .output()
    )


ROWS = "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n| T2 | b | todo |\n"


def serve(answer_of):
    """A local server; returns its port and the list of requests it got, headers included."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    port = listener.getsockname()[1]
    seen = []

    def handle(conn):
        with conn:
            try:
                request = conn.recv(8192).decode("utf-8", "replace")
                seen.append(request)
                conn.sendall(answer_of(request).encode("utf-8"))
            except OSError:
                pass

    def accept():
        while True:
            conn, _ = listener.accept()
            threading.Thread(target=handle, args=(conn,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return port, seen


def answer(head, body):
    """`head`: the status, then header lines."""
    return "HTTP/1.0 %s\r\nContent-Length: %d\r\n\r\n%s" % (head, len(body.encode("utf-8")), body)


def web_server(header, body):
    """A server that gives every request the same answer."""
    return serve(lambda _: answer("200 OK\r\n" + header, body))


# waits until it is killed, in one process: a shell's `sleep` would outlive the shell
IDLE = (sys.executable, "-c", "import signal; signal.pause()")


def fake_browser(tools, key, answering):
    """A stand-in browser: an idle process whose arguments carry the profile flag as Chrome's do, and, when it answers,
    a DevTools endpoint served by this test. The caller kills and reaps it."""
    profile = Path(tools) / "chrome-profiles" / key
    profile.mkdir(parents=True, exist_ok=True)
    if answering:
        port, _ = web_server("Content-Type: application/json", "[]")
        write(profile / "DevToolsActivePort", "%d\n/devtools/browser/x\n" % port)
    return subprocess.Popen([*IDLE, "fake-chrome", "--user-data-dir=%s" % profile, "x"])


class StopBrowser:
    """`with StopBrowser(run, tools):` calls `run(tools, ["stop"], None)` on the way out."""

    def __init__(self, run, tools):
        self.run, self.tools = run, tools

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.run(self.tools, ["stop"], None)


def launchable_browser(folder, port):
    """A browser binary for `AI_DEV_TEAM_CHROME` that shows nothing: it writes `port` to its profile as Chrome does and
    adds its arguments as a line to the second file returned."""
    chrome, launches = Path(folder) / "fake-chrome", Path(folder) / "launches"
    write(
        chrome,
        "#!/bin/sh\necho \"$@\" >>'%s'\nfor a; do case $a in --user-data-dir=*) p=${a#*=};; esac; done\n"
        "printf '%d\\n/devtools/browser/x\\n' >\"$p/DevToolsActivePort\"\nexec '%s' %s '%s' fake-chrome \"$@\"\n"
        % (launches, port, *IDLE),
    )
    chrome.chmod(0o755)
    return chrome, launches


def real_chrome(tools, args):
    return (
        script("team-browser.sh")
        .args(args)
        .current_dir(tools)
        .env("TEAM_TOOLS", tools)
        .env("AI_DEV_TEAM_BROWSER_KEY", "real")
        # no keyring of the desktop is asked for a key
        .env("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent")
        .env_remove("AI_DEV_TEAM_CHROME")
        .env_remove("AI_DEV_TEAM_CDP_PORT")
        .env_remove("TEAM_STATE")
        .output()
    )


ONLINE_CAT = """case "$*" in /sys/devices/system/cpu/online) [ -n "$ONLINE" ] && echo "$ONLINE"; exit ;; esac
PATH="$REAL_PATH" exec cat "$@\""""


def isolated_heavy(folder):
    c = script("run-heavy.sh").current_dir(folder).env("AI_DEV_TEAM_LOCK", Path(folder) / "heavy.lock")
    for key, value in (
        ("AI_DEV_TEAM_SLOTS", "1"),
        ("AI_DEV_TEAM_LOCK_WAIT", "0"),
        ("AI_DEV_TEAM_KEEP_CHILDREN", "1"),
        ("AI_DEV_TEAM_MIN_DISK_GB", "0"),
        ("AI_DEV_TEAM_IO_MAX", "100"),
        ("AI_DEV_TEAM_PROC_DIR", fake_proc(Path(folder) / "proc")),
        ("AI_DEV_TEAM_START_GAP", "0"),
        ("HOME", folder),
    ):
        c.env(key, value)
    for key in ("PYTEST_ADDOPTS", "DART_TEST_CONFIG", "AI_DEV_TEAM_HEAVY_HELD"):
        c.env_remove(key)
    return c


def fake_proc(folder, total=64, used=4, busy=0, ticks=0):
    """The files run-heavy.sh reads in place of /proc: RAM in GB, `busy` of `ticks` CPU ticks. Unless the ticks grow
    between two readings the CPU counts as idle. Returns the folder's path."""
    kb = 1024 * 1024
    for name, body in [
        ("meminfo", "MemTotal: %d kB\nMemFree: 0 kB\nMemAvailable: %d kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n"
         % (total * kb, (total - used) * kb)),
        ("stat", "cpu  0 %d 0 %d %d 0 0 0 0 0\n" % (busy, (ticks - busy) // 2, ticks - busy - (ticks - busy) // 2)),
    ]:
        put(Path(folder) / (name + ".new"), body)
        os.replace(str(Path(folder) / (name + ".new")), str(Path(folder) / name))
    return str(folder)


def clean_heavy(folder):
    """`isolated_heavy` with no variable of the caller's session."""
    heavy = isolated_heavy(folder)
    c = Command("bash").args(heavy.get_args()).current_dir(folder).env_clear()
    for key, value in heavy.get_envs().items():
        c.env(key, value)
    return c


def hold_slot(folder):
    """The lock file, held until the returned file is closed."""
    holder = open(str(Path(folder) / "heavy.lock"), "w")
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX)
    return holder


def epoch():
    return int(time.time())


def wait_until(what, ready):
    start = time.monotonic()
    while not ready():
        if time.monotonic() - start >= 30:
            raise AssertionError("timed out: %s" % what)
        time.sleep(0.05)


def term(child):
    os.kill(child.pid, signal.SIGTERM)


def log_codes(folder):
    try:
        lines = read(Path(folder) / "heavy.lock.log").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    return [line.split("\t")[3] for line in lines if len(line.split("\t")) > 3]


def third_done(folder):
    return "75" in log_codes(folder)


_HARNESS = r"""
const fs = require('fs')
const [file, args, answer] = process.argv.slice(1)
const AsyncFunction = (async () => {}).constructor
const src = fs.readFileSync(file, 'utf8').replace(/^export const meta/m, 'const meta')
const reply = new Function('label', 'prompt', answer)
const calls = [], logs = []
let live = 0, peak = 0
const agent = async (prompt, o) => {
  calls.push({ label: o.label, prompt, schema: o.schema }); live++; peak = Math.max(peak, live)
  await new Promise(r => setTimeout(r, 2)); live--
  return reply(o.label, prompt)
}
const parallel = fs => Promise.all(fs.map(f => f().catch(() => null)))
const pipeline = (items, ...stages) => Promise.all(items.map(async (item, i) => {
  try { let v = item; for (const s of stages) v = await s(v, item, i); return v } catch { return null }
}))
new AsyncFunction('args', 'agent', 'pipeline', 'parallel', 'log', src)(JSON.parse(args), agent, pipeline, parallel, m => logs.push(m))
  .then(result => console.log(JSON.stringify({ result, calls, logs, peak })))
"""


def final_review(args, answer_js):
    """Runs the final-review workflow with stand-in agents; None without node."""
    file = refs() / "../../dev-team/references/final-review.workflow.js"
    try:
        out = subprocess.run(
            ["node", "-e", _HARNESS, str(file), args, answer_js], capture_output=True, stdin=subprocess.DEVNULL, timeout=120
        )
    except OSError:
        return None
    if out.returncode != 0:
        raise AssertionError(err(out))
    return json.loads(out.stdout)
