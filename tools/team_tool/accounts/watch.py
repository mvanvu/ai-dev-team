"""The limit watcher the launcher runs beside Claude Code: when a turn of the session ends on a usage limit or a failed
sign-in, it picks another account and writes the switch request the launcher acts on.
"""
import os
import re
import signal
import subprocess
import sys
import time

from team_tool import accounts

from . import clock, sys_
from .rt import load_obj, number, obj, parse, parse_float, text, warn, why

# how long a session stays silent after an API error before that error counts as the limit
STALL_S = 120.0
POLL_S = 2.0
# how long a session at its limit waits before the accounts are weighed again
RETRY_S = 60.0
# API errors that end every turn of the account until someone signs in again: the account cannot go on
SIGN_IN_ERRORS = (
    "authentication_failed",
    "oauth_org_not_allowed",
    "account_on_hold",
    "verification_required",
    "billing_error",
)
STOPPED = (
    "Every agent and background task of the previous process was stopped. If any was running, first record where it "
    "stood (in an open dev-team run: one line in decisions.md and the board rows of the interrupted tasks), then start "
    "it again."
)
LIMIT = re.compile("limit", re.IGNORECASE)
FOLDER = os.path.dirname(os.path.realpath(__file__))
TOOL = os.path.join(os.path.dirname(os.path.dirname(FOLDER)), "tool.py")
# how long changed code may take to load before it counts as broken
LOADS_S = 30.0
LOADS = (
    # a stopped watcher leaves its trial running, which then has to end by itself
    "import signal, sys; hasattr(signal, 'alarm') and signal.alarm(30); "
    "sys.path.insert(0, sys.argv[1]); compile(open(sys.argv[2], 'rb').read(), 'tool.py', 'exec'); "
    "from team_tool import accounts"
)


class Watch:
    def __init__(self, account, switch, cwd, shared, since, launcher):
        self.account = account
        self.switch = switch
        self.cwd = cwd
        self.shared = shared
        self.since = since
        self.launcher = launcher


def _visible_entries(folder):
    """A folder's entries as a shell glob lists them: hidden ones left out."""
    try:
        return [os.path.join(folder, name) for name in os.listdir(folder) if not name.startswith(".")]
    except OSError:
        return []


def own_session(shared, cwd, since):
    """When the launcher's Claude Code process started, and the conversation it runs: the session note of the first
    process started in cwd since the launch (Claude Code keeps one per process under sessions/, and updates its id on
    /clear).
    """
    found = None
    for path in _visible_entries(os.path.join(shared, "sessions")):
        if not path.endswith(".json"):
            continue
        note = load_obj(path)
        started, session = number(note.get("startedAt")), note.get("sessionId")
        if started is None or started < since or not session:
            continue
        if sys_.realpath(str(note.get("cwd") or "")) == cwd and (found is None or started < found[0]):
            found = (started, str(session))
    return found


def transcript_of(shared, session):
    for folder in _visible_entries(os.path.join(shared, "projects")):
        path = os.path.join(folder, f"{session}.jsonl")
        if os.path.isdir(folder) and os.path.lexists(path):
            return path
    return None


def notice(line):
    """Claude Code's line about a usage limit. "Usage limit reached" alone is not enough: while the turn still wraps
    up, the line starts the same.
    """
    if line.startswith("Usage limit reached") and "set to continue automatically" in line:
        return "limit"
    if line.startswith(("Usage limit reset", "Usage limit available again")):
        return "reset"
    return ""


def classify(line, since, unstamped):
    """What a main-loop line says: "limit", "signin" or "error" for how a turn failed, "wrap", "prompt", "end" or
    "reset" for the course of a turn, "answer" when the account works, "ok" for the rest, "" for a line that does not
    count (a subagent's, an unreadable one, one stamped before `since`, one with no stamp unless `unstamped`).
    """
    entry = obj(parse(line))
    if entry is None:
        return ""
    kind = entry.get("type")
    if entry.get("isSidechain") or kind not in ("assistant", "user", "system"):
        return ""
    if since is not None:
        stamp = clock.parse_ms(str(entry.get("timestamp")))
        early = not unstamped if stamp is None else stamp < since
        if early:
            return ""
    if kind == "system":
        if entry.get("subtype") == "turn_duration":
            return "end"
        return notice(text(entry.get("content")) or "") if entry.get("subtype") == "informational" else ""
    message = obj(entry.get("message")) or {}
    content = message.get("content")
    parts = [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []
    error = entry.get("error")
    if not (error or entry.get("isApiErrorMessage")):
        if entry.get("usageLimitNote") == "wrap_up":
            return "wrap"
        if kind == "user" and not entry.get("isMeta") and not any(p.get("type") == "tool_result" for p in parts):
            return "prompt"
        # Claude Code itself writes a placeholder answer where the model gave none
        return "answer" if kind == "assistant" and message.get("model") != "<synthetic>" else "ok"
    if error in SIGN_IN_ERRORS:
        return "signin"
    said = " ".join(str(p.get("text", "")) for p in parts) if isinstance(content, list) else str(content or "")
    return "limit" if error == "rate_limit" and LIMIT.search(said) else "error"


def _seconds_from_env(name, fallback):
    value = parse_float(os.environ.get(name, ""))
    return value if value is not None and value >= 0.0 else fallback


def _rounds_from_env():
    rounds = os.environ.get("AI_DEV_TEAM_LIMIT_ROUNDS", "")
    return int(rounds) if rounds.isascii() and rounds.isdigit() else None


def _version():
    """The write times of the code this process runs, None while a part of it is missing."""
    try:
        files = [TOOL]
        for folder in (os.path.dirname(FOLDER), FOLDER):
            files += sorted(os.path.join(folder, name) for name in os.listdir(folder) if name.endswith(".py"))
        return [(file, os.stat(file).st_mtime_ns) for file in files]
    except OSError:
        return None


def _loads():
    """Whether the code on disk starts: an update that paused halfway leaves files that do not fit each other."""
    command = [sys.executable, "-I", "-S", "-X", "utf8", "-c", LOADS, os.path.dirname(TOOL), TOOL]
    quiet = subprocess.DEVNULL
    try:
        return subprocess.run(command, stdin=quiet, stdout=quiet, stderr=quiet, timeout=LOADS_S).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def rerun(team, w, cwd):
    """A plugin update brought new code: run it with the same arguments (same launch time), so a session the old code
    left stuck is read again from its launch and switched without the launcher restarting; on POSIX in this process,
    on Windows (where exec starts a process the launcher does not track) as a child this one waits for: the launcher
    stops this one's tree, and the child sees its parent gone. None when it could not be started.
    """
    command = [sys.executable, "-I", "-S", "-X", "utf8", TOOL, "accounts", str(team.state), str(team.shared_global)]
    command += ["watch-limit", w.account, w.switch, cwd, w.shared, repr(w.since)]
    if w.launcher is not None:
        command.append(str(w.launcher))
    try:
        if os.name == "nt":
            return subprocess.call(command)
        os.execv(sys.executable, command)
    except OSError as error:
        warn(why(error))
    return None


class Last:
    """The last line that tells how the turn stands, and whether the silence after it was weighed."""

    def __init__(self, kind):
        self.kind = kind
        self.judged = False


class Session:
    """The conversation the launcher runs, read from its transcript as it grows."""

    def __init__(self, shared, name, started):
        self.shared = shared
        self.name = name
        self.started = started
        self.transcript = None
        self.offset = 0
        self.partial = b""
        # the turn under way runs on the grace allowance of a spent account
        self.wrapping = False
        # why the account cannot go on, kept until it answers again, and when accounts were last weighed for it
        self.spent = None
        self.weighed = None

    def lines(self):
        """The whole lines written since the last call; half a line waits for its rest."""
        try:
            with open(self.transcript, "rb") as file:
                file.seek(self.offset)
                for data in file:
                    self.offset += len(data)
                    self.partial += data
                    if data.endswith(b"\n"):
                        line, self.partial = self.partial, b""
                        if line.strip():
                            yield line[:-1].decode("utf-8", "replace")
        except OSError:
            pass

    def read(self, last):
        """Follows the turns in the new lines; gives the last line that tells one, `last` when none does."""
        if self.transcript is None:
            self.transcript = transcript_of(self.shared, self.name)
        if self.transcript is None:
            return last
        # a line with no stamp counts only once it is written while the watcher reads
        unstamped = self.offset > 0
        # only lines stamped since the process started count, however late the transcript is found: a resumed
        # conversation keeps its old limits, and a turn that failed before the session was found still counts
        for line in self.lines():
            kind = classify(line, self.started, unstamped)
            if kind == "wrap":
                self.wrapping = True
            elif kind in ("limit", "signin", "prompt"):
                self.wrapping = False
            elif kind == "reset":
                self.wrapping, self.spent, self.weighed = False, None, None
            elif kind == "answer" and not self.wrapping:
                self.spent, self.weighed = None, None
            elif kind == "end" and self.wrapping:
                self.wrapping, kind = False, "limit"
            if kind in ("limit", "signin"):
                self.spent = self.spent or kind
            # the lines after a turn do not hide that an API error ended it
            if kind not in ("", "end", "reset"):
                last = Last(kind)
        return last

    def silent(self):
        """Seconds since the transcript was written."""
        try:
            return time.time() - os.stat(self.transcript).st_mtime
        except OSError:
            return 0.0


def _request(team, w, session, target):
    if session.spent == "signin":
        said = (
            f"The account was switched because its sign-in failed. {STOPPED} Then continue the work where it stopped, "
            "and tell the user in one line that the left account needs /login."
        )
    else:
        said = f"The account was switched after a usage limit. {STOPPED} Then continue the work where it stopped."
    prompt = f"{said} ({team.name(w.account)} \u2192 {team.name(target)})"
    return {"account": target, "session": session.name, "prompt": prompt}


def watch_limit(team, w):
    if os.name != "nt":
        # bash starts a background job with SIGINT ignored
        signal.signal(signal.SIGINT, lambda *_: os._exit(0))
    poll = _seconds_from_env("AI_DEV_TEAM_LIMIT_POLL", POLL_S)
    stall = _seconds_from_env("AI_DEV_TEAM_LIMIT_STALL", STALL_S)
    retry = _seconds_from_env("AI_DEV_TEAM_LIMIT_RETRY", RETRY_S)
    rounds = _rounds_from_env()
    cwd = sys_.realpath(w.cwd)
    session = Session(w.shared, "", w.since)
    last = Last("")
    parent = sys_.parent_pid()
    # changed code is run only once it held for a poll and loads, else tried again: an update may still be writing it,
    # and nobody starts a watcher that ended on broken code again
    code, changed = _version(), None
    while rounds is None or rounds > 0:
        # the launcher is gone (its watcher outlives a killed launcher otherwise; Windows keeps no parent link, so the
        # launcher's pid is checked there), or a switch is already asked
        if (
            sys_.parent_pid() != parent
            or (w.launcher is not None and not sys_.alive(w.launcher))
            or os.path.exists(w.switch)
        ):
            return 0
        now = _version() if code is not None else None
        if now is None or now == code:
            changed = None
        elif now == changed:
            if _loads() and _version() == now:
                status = rerun(team, w, cwd)
                if status is not None:
                    return status
                code = now
            changed = None
        else:
            changed = now
        current = own_session(w.shared, cwd, w.since)
        if current is not None and current[1] != session.name:
            session = Session(w.shared, current[1], current[0])
        if session.name:
            last = session.read(last)
        # an error Claude Code did not name a usage limit: the quota line near full and the session silent since
        if session.transcript is not None and (session.wrapping or session.spent is None):
            if last.kind == "error" and not last.judged and session.silent() >= stall:
                last.judged = True
                if session.wrapping or accounts.near_limit(team, w.account, clock.now_ms()):
                    session.spent = session.spent or "limit"
                session.wrapping = False
        # a turn on the grace allowance still saves its state
        waited = session.weighed is None or time.monotonic() - session.weighed >= retry
        if session.spent and not session.wrapping and waited and not os.path.exists(w.switch):
            first, session.weighed = session.weighed is None, time.monotonic()
            target = accounts.pick(team, w.account, clock.now_ms(), first)
            if target is not None:
                try:
                    accounts.write_json(w.switch, _request(team, w, session, target))
                except OSError:
                    pass
                return 0
        if rounds is not None:
            rounds -= 1
        if rounds is None or rounds > 0:
            time.sleep(poll)
    return 0
