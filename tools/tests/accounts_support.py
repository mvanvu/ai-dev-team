"""Shared helpers of the account tests: temporary homes, fake tokens, and one run at a time on this machine.

The tool under test is the program named by TOOL_UNDER_TEST, else `python3 -I -S tools/tool.py`.
"""
import atexit
import contextlib
import json
import math
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LAUNCHER = os.path.join(ROOT, "scripts", "ai-dev-team")
STAR = "\u2b50"
BAR = " \u2502 "
FAR = "2999-01-01T00:00:00Z"
TIMEOUT = 180


def _take_lock():
    """These tests see every Claude process of the machine, so a second run waits for the first to end."""
    if os.name == "nt":
        raise unittest.SkipTest("the account tests need a Unix system")
    import fcntl

    path = "/tmp/adt-account-tests.lock"
    handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.stderr.write("waiting for another account test run to end\n")
        sys.stderr.flush()
        fcntl.flock(handle, fcntl.LOCK_EX)
    return handle


_LOCK = _take_lock()

# a background job starts with these ignored, which every child would inherit and bash could not trap
for _number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    if signal.getsignal(_number) == signal.SIG_IGN:
        signal.signal(_number, signal.default_int_handler)

_made = []


def _remove(folder):
    for base, dirs, _files in os.walk(folder):
        for name in dirs:
            path = os.path.join(base, name)
            if not os.path.islink(path):
                with contextlib.suppress(OSError):
                    os.chmod(path, os.stat(path).st_mode | 0o700)
    shutil.rmtree(folder, ignore_errors=True)


def cleanup():
    while _made:
        _remove(_made.pop())


atexit.register(cleanup)


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def tmp():
    """A new temporary folder, removed after the test."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="adt-accounts-"))
    _made.append(folder)
    return folder


def _tool():
    named = os.environ.get("TOOL_UNDER_TEST")
    if named:
        return os.path.abspath(named)
    folder = os.path.realpath(tempfile.mkdtemp(prefix="adt-tool-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    path = os.path.join(folder, "tool")
    with open(path, "w", encoding="utf-8") as out:
        out.write(
            '#!/bin/sh\nexec %s -I -S %s "$@"\n'
            % (shlex.quote(sys.executable), shlex.quote(os.path.join(ROOT, "tools", "tool.py")))
        )
    os.chmod(path, 0o755)
    return path


TOOL = _tool()
# whether the tool under test is a single program file that a copy of can replace
TOOL_IS_BINARY = bool(os.environ.get("TOOL_UNDER_TEST"))


def copy_tool_folder(destination):
    """A copy of the Python tool a test may swap for a new version; the path of its entry file."""
    shutil.copytree(
        os.path.join(ROOT, "tools"),
        destination,
        ignore=shutil.ignore_patterns("__pycache__", "tests"),
    )
    return os.path.join(destination, "tool.py")


class AccountTest(unittest.TestCase):
    maxDiff = None

    def tearDown(self):
        cleanup()


def join(*parts):
    return os.path.join(*parts)


def place_launcher(plugin_root):
    """A copy of the launcher in a plugin folder of its own, with the shim that runs the tool."""
    launcher = join(plugin_root, "scripts", "ai-dev-team")
    os.makedirs(os.path.dirname(launcher), exist_ok=True)
    os.makedirs(join(plugin_root, "bin"), exist_ok=True)
    shutil.copy(LAUNCHER, launcher)
    shutil.copy(join(ROOT, "bin", "run"), join(plugin_root, "bin", "run"))
    return launcher


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as out:
        out.write(text)


def dumps(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def write_json(path, value):
    write(path, dumps(value))


def read(path):
    with open(path, encoding="utf-8", newline="") as source:
        return source.read()


def read_or_empty(path):
    try:
        return read(path)
    except OSError:
        return ""


def read_json(path):
    try:
        return json.loads(read(path))
    except (OSError, ValueError):
        return None


def script(path, body):
    write(path, body)
    os.chmod(path, 0o755)


def append(path, text):
    with open(path, "a", encoding="utf-8", newline="") as out:
        out.write(text)


def now_ms():
    return time.time() * 1000.0


def iso(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(math.floor(ms / 1000.0)))


def now_stamp():
    return iso(now_ms())


def base_env(home):
    dropped = ("CLAUDE_CONFIG_DIR", "AI_DEV_TEAM", "XDG_STATE", "ANTHROPIC_")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(dropped) and key != "CLAUDE_CODE_OAUTH_TOKEN"
    }
    env["HOME"] = str(home)
    env["AI_DEV_TEAM_TOOL"] = TOOL
    return env


def with_env(env, pairs):
    """env with these (name, value) pairs, or a mapping of them, set."""
    out = dict(env)
    out.update({key: str(value) for key, value in dict(pairs).items()})
    return out


class Out:
    def __init__(self, code, stdout, stderr):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr

    def __repr__(self):
        return "Out(code=%r, stdout=%r, stderr=%r)" % (self.code, self.stdout, self.stderr)


def execute(command, env, stdin=subprocess.DEVNULL):
    done = subprocess.run(
        command, env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT
    )
    return Out(
        done.returncode if done.returncode >= 0 else -1,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"),
    )


def bash(path, args, env):
    return execute(["bash", path] + list(args), env)


def tool(state, shared_global, args, env):
    return execute([TOOL, "accounts", state, shared_global] + list(args), env)


def pty():
    """The two ends of a new terminal, as file descriptors."""
    return os.openpty()


def tty(typed, args, env):
    """The launcher on a terminal: `typed` waits in the terminal's input before it starts."""
    master, slave = pty()
    try:
        os.write(master, typed.encode("utf-8"))
        return execute(["bash", LAUNCHER] + list(args), env, slave)
    finally:
        os.close(slave)
        os.close(master)


def lines(path):
    parts = read_or_empty(path).split("\n")
    if parts[-1] == "":
        parts.pop()
    return [part[:-1] if part.endswith("\r") else part for part in parts]


def heads(text):
    out = text.split("\n")
    if out[-1] == "":
        out.pop()
    return [line.split(BAR)[0] for line in out]


def mode(path):
    return os.stat(path).st_mode & 0o777


def signed(folder):
    write(join(folder, ".team-signed-in"), "")


def is_link(path):
    return os.path.islink(path)


FAKE_CLAUDE = r"""#!/usr/bin/env bash
if [ "$1 $2" = "auth login" ]; then
  echo '{"claudeAiOauth": {"t": 1}}' > "$CLAUDE_CONFIG_DIR/.credentials.json"
  printf '{"projects": {}, "oauthAccount": {"emailAddress": "%s"}}' "$LOGIN_EMAIL" > "$CLAUDE_CONFIG_DIR/.claude.json"
  exit 0
fi
if [ "$1" = auth ]; then
  [ -f "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/.credentials.json" ] && echo '{"loggedIn": true}' || echo '{"loggedIn": false}'
  exit 0
fi
echo "$AI_DEV_TEAM_ACCOUNT|${CLAUDE_CONFIG_DIR:-shared}|$*" >> "$LOG"
[ -n "${NO_SWITCH:-}" ] && exit 0
case $(wc -l < "$LOG") in
  1) echo '{"account":"work.person","session":"abcd1234-aaaa","prompt":""}' > "$AI_DEV_TEAM_SWITCH" ;;
  2) echo '{"account":"default","session":"abcd1234-aaaa","prompt":"go on"}' > "$AI_DEV_TEAM_SWITCH" ;;
  3) echo '{"account":"../x","session":"abcd1234-aaaa"}' > "$AI_DEV_TEAM_SWITCH" ;;
esac
"""


class Home:
    def __init__(self):
        self.base = tmp()
        self.home = join(self.base, "home")
        os.makedirs(join(self.home, ".claude", "projects"))
        write(join(self.home, ".claude", "settings.json"), "{}")
        write(join(self.home, ".claude", ".credentials.json"), '{"shared": 1}')
        self.global_ = join(self.home, ".claude.json")
        write(self.global_, '{"oauthAccount": {"emailAddress": "x"}, "projects": {}}')
        fake = join(self.base, "fake-claude")
        script(fake, FAKE_CLAUDE)
        self.env = base_env(self.home)
        self.env["LOG"] = join(self.base, "log")
        self.env["AI_DEV_TEAM_BIN"] = fake
        self.env["LOGIN_EMAIL"] = "work.person@example.com"
        self.state = join(self.home, ".local", "state", "ai-dev-team", "accounts")

    def run(self, args):
        return bash(LAUNCHER, args, self.env)

    def names(self, args):
        return tool(self.state, self.global_, args, self.env)

    def log(self):
        return lines(join(self.base, "log"))


# the watcher of the usage limit

SINCE = "1000000"


def hit(extra):
    value = {"type": "assistant", "error": "rate_limit", "isApiErrorMessage": True}
    value.update(extra)
    value["message"] = {"content": [{"type": "text", "text": "You've hit your 5-hour limit"}]}
    return dumps(value) + "\n"


class Limit:
    def __init__(self):
        top = tmp()
        self.lw = join(top, "limit")
        self.state = join(self.lw, "accounts")
        self.shared = join(self.lw, "claude")
        self.cwd = join(self.lw, "project")
        for folder in (
            join(self.state, ".quota"),
            join(self.shared, "sessions"),
            join(self.shared, "projects", "-p"),
            self.cwd,
        ):
            os.makedirs(folder, exist_ok=True)
        for account, pct, is_signed in (
            ("cur", 10, True),
            ("spent", 99, True),
            ("fresh", 40, True),
            ("calm", 5, False),
            ("twin", 1, True),
            ("idle", 0, True),
        ):
            os.makedirs(join(self.state, account), exist_ok=True)
            if is_signed:
                signed(join(self.state, account))
            # twin: another folder of cur's Claude account; idle: a note no session refreshed, so its low figure is
            # a guess and ranks after fresh's current one
            note = {
                "email": "%s@example.com" % ("cur" if account == "twin" else account),
                "windows": [{"kind": "five_hour", "pct": pct, "resetsAt": FAR}],
            }
            if account == "fresh":
                note["at"] = now_ms()
            write_json(join(self.state, ".quota", account + ".json"), note)
        write_json(
            join(self.state, ".quota", "default.json"),
            {"email": "", "windows": [{"kind": "seven_day", "pct": 97, "resetsAt": FAR}]},
        )
        write_json(
            join(self.shared, "sessions", "11.json"),
            {"pid": 11, "sessionId": "sess-limit-1", "cwd": self.cwd, "startedAt": 1000005},
        )
        write_json(
            join(self.shared, "sessions", "12.json"),
            {"pid": 12, "sessionId": "sess-other-2", "cwd": self.cwd, "startedAt": 999995},
        )
        self.log = join(self.shared, "projects", "-p", "sess-limit-1.jsonl")
        # a limit of the resumed conversation's past
        write(self.log, hit({"timestamp": "1970-01-01T00:00:00Z"}))
        write(join(self.shared, "projects", "-p", "sess-other-2.jsonl"), "")
        self.env = base_env(top)
        self.sw = join(self.lw, "switch.json")
        self.children = []

    def command(self, exe, cwd, launcher):
        args = [exe, "accounts", self.state, join(self.lw, "global.json"), "watch-limit", "cur", self.sw]
        args += [cwd, self.shared, SINCE]
        if launcher is not None:
            args.append(str(launcher))
        return args

    def popen(self, command, extra=()):
        env = with_env(self.env, {"AI_DEV_TEAM_LIMIT_POLL": "0.02"})
        child = subprocess.Popen(command, env=with_env(env, extra), stdin=subprocess.DEVNULL)
        self.children.append(child)
        return child

    def spawn(self, cwd, rounds, stall, launcher):
        extra = {"AI_DEV_TEAM_LIMIT_ROUNDS": rounds, "AI_DEV_TEAM_LIMIT_STALL": stall}
        return self.popen(self.command(TOOL, cwd, launcher), extra)

    def stop(self):
        """Ends every watcher a test left running."""
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait()

    def watch(self, appended, rounds, stall):
        """Run the watcher while the lines are appended to the transcript after it started; the request it wrote."""
        child = self.spawn(self.cwd, rounds, stall, None)
        time.sleep(0.15)
        append(self.log, "".join(appended))
        child.wait(TIMEOUT)
        return self.request()

    def request(self):
        """The switch request, None without one; a file that does not parse counts as one."""
        if not os.path.exists(self.sw):
            return None
        found = read_json(self.sw)
        return {} if found is None else found

    def auto(self, value):
        write_json(join(self.state, ".auto.json"), value)

    def cur_quota(self, pct):
        write_json(
            join(self.state, ".quota", "cur.json"),
            {"email": "cur@example.com", "windows": [{"kind": "five_hour", "pct": pct, "resetsAt": FAR}]},
        )
        self.auto({"enabled": True})

    def take(self):
        with contextlib.suppress(OSError):
            os.remove(self.sw)


def account_of(value):
    found = value.get("account") if value else None
    return found if isinstance(found, str) else None


@contextlib.contextmanager
def beside():
    """Tests run one after another here, so none needs to keep the others out."""
    yield


alone = beside


# logins that move between account folders

def login(user, org, token):
    return {
        "claudeAiOauth": {
            "accessToken": "secret-%s" % token,
            "refreshToken": "secret-r-%s" % token,
            "accountUuid": user,
            "organizationUuid": org,
        }
    }


def account_keys(user, org):
    return {"accountUuid": user, "organizationUuid": org, "emailAddress": "%s@example.com" % user}


SIGN_IN_CLAUDE = r"""#!/usr/bin/env bash
dir=${CLAUDE_CONFIG_DIR:-$HOME/.claude}
config=$HOME/.claude.json
[ -z "${CLAUDE_CONFIG_DIR:-}" ] || config=$dir/.claude.json
[ -z "${MASKS:-}" ] || grep SigIgn /proc/$$/status >> "$MASKS"
case "$1 ${2-}" in
  "auth login")
    echo "login ${CLAUDE_CONFIG_DIR:-shared}" >> "$LOG"
    [ -z "${STUCK:-}" ] || { mkdir "$dir/stuck"; : > "$dir/stuck/file"; chmod 500 "$dir/stuck"; }
    [ "$AS" != refused ] || exit 1
    [ "$AS" != cancelled ] || { kill -INT "$PPID"; kill -INT $$; }
    read -r user org token <<<"$AS"
    if [ -n "${KEYS:-}" ]; then
      echo "$dir" >> "$KEYS"
    else
      printf '{"claudeAiOauth": {"accessToken": "secret-%s", "accountUuid": "%s", "organizationUuid": "%s"}}' \
        "$token" "$user" "$org" > "$dir/.credentials.json"
    fi
    printf '{"oauthAccount": {"accountUuid": "%s", "organizationUuid": "%s", "emailAddress": "%s@example.com"}}' \
      "$user" "$org" "$user" > "$config" ;;
  "auth status")
    if [ -n "${KEYCHAIN:-}${ANTHROPIC_API_KEY:-}" ] || grep -qs claudeAiOauth "$dir/.credentials.json" ||
      grep -qsxF "$dir" "${KEYS:-/dev/null}"; then
      echo '{"loggedIn": true}'
    else
      echo '{"loggedIn": false}'
    fi ;;
  *)
    echo "$AI_DEV_TEAM_ACCOUNT|${CLAUDE_CONFIG_DIR:-shared}|$*" >> "$LOG"
    cp "${AI_DEV_TEAM_SWITCH%.json}.run.json" "$LOG.note" 2>/dev/null
    [ -z "${SWITCH_ONCE:-}" ] || [ "$(wc -l < "$LOG")" = 1 ] || exit 0
    [ -z "${SWITCH_TO:-}" ] ||
      printf '{"account": "%s", "session": "abcd1234-aaaa", "prompt": ""}' "$SWITCH_TO" > "$AI_DEV_TEAM_SWITCH" ;;
esac
exit 0
"""


class Logins:
    """A home whose shared login is `sue`, with the team account `work` signed in as `wim`."""

    def __init__(self):
        self.h = Home()
        write_json(join(self.h.home, ".claude", ".credentials.json"), login("sue", "org", "sue"))
        write_json(
            self.h.global_,
            {"theme": "dark", "projects": {"/x": {"n": 1}}, "oauthAccount": account_keys("sue", "org")},
        )
        self.account("work", "wim", "org")

    base = property(lambda self: self.h.base)
    home = property(lambda self: self.h.home)
    state = property(lambda self: self.h.state)
    global_ = property(lambda self: self.h.global_)
    env = property(lambda self: self.h.env)

    def account(self, name, user, org):
        """A signed-in account folder: its token is the user's name."""
        folder = join(self.state, name)
        write_json(join(folder, ".credentials.json"), login(user, org, user))
        write_json(join(folder, ".claude.json"), {"theme": "light", "oauthAccount": account_keys(user, org)})
        signed(folder)

    def run(self, args):
        """Run the tool; nothing it prints holds a token."""
        return self.run_in(args, self.env)

    def run_in(self, args, env):
        out = tool(self.state, self.global_, args, env)
        check("secret-" not in out.stdout and "secret-" not in out.stderr, "%r shows a token" % (args,))
        return out

    def said(self, args):
        out = self.run(args)
        check(out.code == 0, "%r %r" % (args, out))
        return out.stdout.rstrip()

    def refused(self, args, text):
        """Refused with this text, and no file changed."""
        self.refused_in(args, text, self.env)

    def refused_in(self, args, text, env):
        before = self.files()
        out = self.run_in(args, env)
        check(out.code == 1 and not out.stdout and text in out.stderr, "%r %r" % (args, out))
        after = self.files()
        check(before == after, "%r changed %r" % (args, sorted(set(before.items()) ^ set(after.items()))))

    def files(self):
        found, folders = {}, [self.home]
        while folders:
            folder = folders.pop()
            for name in os.listdir(folder):
                path = join(folder, name)
                if is_link(path):
                    found[path] = "-> " + os.readlink(path)
                elif os.path.isdir(path):
                    folders.append(path)
                else:
                    found[path] = read(path)
        return found

    def holders(self, user):
        """The account ids whose credential file holds the user's token."""
        token = '"secret-%s"' % user
        return sorted(
            os.path.basename(os.path.dirname(path)).replace(".claude", "default")
            for path, text in self.files().items()
            if token in text
        )

    def with_launcher(self):
        fake = join(self.base, "sign-in-claude")
        script(fake, SIGN_IN_CLAUDE)
        self.env["AI_DEV_TEAM_BIN"] = fake
        return self

    def signed_out(self):
        """The shared folder signed out."""
        os.remove(join(self.home, ".claude", ".credentials.json"))
        write_json(self.global_, {"theme": "dark"})
        return self

    def launch(self, typed, args, **extra):
        """Run the launcher, on a terminal with these keys typed or (None) without one; it prints no token."""
        env = with_env(self.env, extra)
        out = bash(LAUNCHER, args, env) if typed is None else tty(typed, args, env)
        check("secret-" not in out.stdout and "secret-" not in out.stderr, "%r shows a token" % (args,))
        return out

    def tool_stopped_again(self):
        """The tool, which sends the launcher's group named in the second file `$AGAIN` once more while `$AT` works."""
        path = join(self.base, "again-tool")
        script(
            path,
            '#!/bin/bash\nif [ "$4" = "$AT" ] && group=$(cat "$ARMED" 2>/dev/null); then\n  '
            'kill -s "$AGAIN" -- "-$group"\n  sleep 0.1\nfi\nexec \'%s\' "$@"\n' % TOOL,
        )
        return path, join(self.base, "armed")

    def changed_meanwhile(self, change):
        """The tool as it runs while a question is open: before the first removal another terminal ran `change`."""
        path = join(self.base, "meanwhile-tool")
        once = join(self.base, "changed")
        script(
            path,
            "#!/bin/sh\nif [ \"$4\" = remove ] && [ ! -e '{once}' ]; then\n  : >'{once}'\n  "
            "'{tool}' \"$1\" \"$2\" \"$3\" {change} >/dev/null || exit 9\nfi\nexec '{tool}' \"$@\"\n".format(
                once=once, tool=TOOL, change=change
            ),
        )
        return path

    def stop_at_the_question(self, number, armed, extra=()):
        """`login` stopped by this signal while its question waits: what it wrote to stderr. With `armed` the whole
        group is stopped, and that file names it to the tool."""
        master, slave = pty()
        child = None
        previous = signal.getsignal(signal.SIGALRM)
        try:
            child = subprocess.Popen(
                ["bash", LAUNCHER, "login"],
                env=with_env(self.env, extra),
                stdin=slave,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                preexec_fn=os.setpgrp,
            )
            # a launcher that never asks would keep the read below waiting for ever
            signal.signal(signal.SIGALRM, lambda *_: child.kill())
            signal.alarm(TIMEOUT)
            said = b""
            while not said.endswith(b"[y/N] "):
                byte = os.read(child.stdout.fileno(), 1)
                check(byte, "ended early: %r" % said)
                said += byte
            signal.alarm(0)
            group = child.pid
            if armed is not None:
                write(armed, str(group))
                os.killpg(group, number)
            else:
                os.kill(group, number)
            _stdout, told = child.communicate(timeout=TIMEOUT)
            check(child.returncode == -number, "ended with %r: %r" % (child.returncode, told))
            return told.decode("utf-8", "replace")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
            if child is not None:
                if child.poll() is None:
                    with contextlib.suppress(OSError):
                        os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
                child.stdout.close()
                child.stderr.close()
            os.close(slave)
            os.close(master)

    def sign_in(self, name, as_login):
        return self.launch(None, ["login"] + list(name), AS=as_login)

    def folders(self):
        return sorted(name for name in os.listdir(self.state) if not name.startswith("."))


class Session:
    """A process that looks like a running Claude Code, with these variables only."""

    def __init__(self, env):
        self.child = subprocess.Popen(
            ["claude", "-c", "read line"],
            executable="/bin/bash",
            env={key: str(value) for key, value in env},
            stdin=subprocess.PIPE,
        )
        atexit.register(self.stop)

    def pid(self):
        return str(self.child.pid)

    def stop(self):
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait()
        with contextlib.suppress(OSError):
            self.child.stdin.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop()


def stopped_halfway():
    logins = Logins()
    logins.account("sue", "sue", "org")
    os.remove(join(logins.home, ".claude", ".credentials.json"))
    write_json(
        join(logins.state, ".swap.json"),
        {"picked": "work", "parked": "sue", "login": "login:wim:org", "phase": "take", "fresh": True, "renew": False},
    )
    return logins


def holds(out, code, texts):
    everything = out.stdout + out.stderr
    missing = [text for text in texts if text not in everything]
    check(out.code == code and not missing, "missing %r in %r" % (missing, out))


def runs(pid):
    done = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], stdout=subprocess.PIPE, timeout=TIMEOUT)
    state = done.stdout.decode().strip()
    return bool(state) and state[0] != "Z"


def at_the_question():
    """A Logins with a launcher, a session on the shared login (stop it), and the tool that changes `work` meanwhile."""
    logins = Logins().with_launcher()
    shared = Session([("HOME", logins.home)])
    return logins, shared, logins.changed_meanwhile("adopt work")


def keeps_the_only_login(logins, said):
    check(logins.holders("sue") == ["account-1"], said)
    check(logins.holders("wim") == ["default"], said)
    check("account-1 was not removed" in said and "the folder account-1 stays" in said, said)
    check("was dropped" not in said and "keeps" not in said, said)
    shown = logins.said(["show"])
    check("sue@example.com" in shown, shown)
