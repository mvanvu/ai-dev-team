"""Who runs on an account now: Claude Code processes and the launchers that restart them. What cannot be told counts
as possibly using any account, so a login is never moved away from under a session.
"""
import os
import re
import subprocess
import sys

from team_tool import accounts
from team_tool.programs import program

from . import sys_
from .rt import load_obj, number, text


class User:
    """A session or launcher; `account` is None when it cannot be told."""

    def __init__(self, account, pid, what):
        self.account = account
        self.pid = pid
        self.what = what

    def text(self):
        return f"{self.what} (process {self.pid})"


class Proc:
    def __init__(self, pid, parent, args):
        self.pid = pid
        self.parent = parent
        self.args = args


def _whole(digits):
    """A 64-bit integer in ASCII digits, else None."""
    value = int(digits) if re.fullmatch(r"[+-]?[0-9]{1,20}", digits) else None
    return value if value is not None and -(2 ** 63) <= value < 2 ** 63 else None


def runs(procs, pid, word):
    """The process is up and its command line has the word; where the table cannot be read, any live one counts."""
    for proc in procs:
        if proc.pid == pid:
            return not proc.args or word in proc.args.lower()
    return not procs and sys_.alive(pid)


def _output(name, *args):
    """What the program prints, None when it cannot be started."""
    try:
        done = subprocess.run(
            [program(name), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
    except OSError:
        return None
    return done.stdout.decode("utf-8", "replace")


def _read(pid, name):
    try:
        with open(f"/proc/{pid}/{name}", "rb") as file:
            return file.read()
    except OSError:
        return None


def _owner(pid):
    try:
        return os.stat(f"/proc/{pid}").st_uid
    except OSError:
        return None


def _proc(pid):
    args = _read(pid, "cmdline")
    # a process that ended and was not reaped yet has none
    if not args:
        return None
    try:
        stat = (_read(pid, "stat") or b"").decode("utf-8")
    except UnicodeDecodeError:
        return None
    # the name in brackets may hold spaces and brackets itself
    _, closed, rest = stat.rpartition(")")
    fields = rest.split()
    parent = _whole(fields[1]) if closed and len(fields) > 1 else None
    if parent is None:
        return None
    return Proc(pid, parent, args.decode("utf-8", "replace").replace("\0", " ").rstrip())


def _table_of_proc():
    try:
        names = os.listdir("/proc")
    except OSError:
        return []
    # another user's sessions cannot use these folders, and their environment is not readable
    own = _owner("self")
    pids = [pid for pid in map(_whole, names) if pid is not None and _owner(pid) == own]
    return [proc for proc in map(_proc, pids) if proc is not None]


def table():
    if sys.platform.startswith("linux"):
        return _table_of_proc()
    if os.name == "nt":
        listed = _output(
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_Process | "
            'ForEach-Object { "$($_.ProcessId) $($_.ParentProcessId) $($_.CommandLine)" }',
        )
    else:
        listed = _output("ps", "-xww", "-o", "pid=,ppid=,command=")
    return rows(listed or "")


def rows(listed):
    """The processes of "<pid> <parent pid> <command line>" lines."""
    found = []
    for line in listed.split("\n"):
        pid, _, rest = line.strip().partition(" ")
        parent, _, args = rest.lstrip().partition(" ")
        pid, parent = _whole(pid), _whole(parent)
        if pid is not None and parent is not None:
            found.append(Proc(pid, parent, args.strip()))
    return found


def claude_folder(pid):
    """The Claude folder a process was started with; None when its environment cannot be read. Nothing else of the
    environment, which may hold tokens, leaves this function.
    """
    if os.name == "nt":
        return None
    if not sys.platform.startswith("linux"):
        shown = _output("ps", "-Eww", "-o", "command=", "-p", str(pid))
        return None if shown is None else _folder_from(lambda name: shown_variable(shown, name))
    entries = (_read(pid, "environ") or b"").split(b"\0")

    def value(name):
        start = name.encode()
        found = next((entry[len(start):] for entry in entries if entry.startswith(start)), b"")
        return found.decode("utf-8", "replace") or None

    return _folder_from(value)


def _folder_from(value):
    folder = value("CLAUDE_CONFIG_DIR=")
    if folder is not None:
        return folder
    home = value("HOME=")
    return None if home is None else os.path.join(home, ".claude")


def shown_variable(shown, name):
    """A variable in `ps -E` output, where the environment follows the arguments, separated by spaces: the value ends
    before the next ` NAME=`.
    """
    _, found, rest = shown.rpartition(f" {name}")
    if not found:
        return None
    return re.split(r" [A-Za-z0-9_]+=", rest.rstrip("\n"), maxsplit=1)[0] or None


def state(pid):
    """The letter the system gives for the state of a process."""
    if os.name == "nt":
        return None
    if sys.platform.startswith("linux"):
        _, closed, rest = (_read(pid, "stat") or b"").decode("utf-8", "replace").rpartition(")")
        return rest.lstrip()[:1] or None if closed else None
    return (_output("ps", "-o", "state=", "-p", str(pid)) or "").strip()[:1] or None


def ended(pid):
    """Gone, or ended and not reaped by its parent yet. An environment that reads empty does not tell: one in the
    middle of an exec has none either.
    """
    letter = state(pid)
    return not sys_.alive(pid) if letter is None else letter in "ZX"


def _entries(folder):
    try:
        return [os.path.join(folder, name) for name in os.listdir(folder)]
    except OSError:
        return []


class Live:
    """The part of `Accounts` that looks at processes."""

    def run_note(self, launcher):
        return os.path.join(self.at(".switch"), f"{launcher}.run.json")

    def note_run(self, account, launcher):
        """A launcher runs the account from now on, also while no Claude Code process of it is up (the wait of a
        restart).
        """
        os.makedirs(self.at(".switch"), exist_ok=True)
        accounts.write_json(self.run_note(launcher), {"account": account})

    def drop_run(self, launcher):
        try:
            os.remove(self.run_note(launcher))
        except OSError:
            pass

    def account_at(self, folder):
        """The account whose folder this is, by its real path."""
        wanted = sys_.realpath(folder)
        return next((a for a in self.ids() if sys_.realpath(self.credential_dir(a)) == wanted), None)

    def launchers(self, procs):
        """(launcher, account) of the launchers that run: the notes they keep and the restarts asked of them."""
        found = []
        for entry in _entries(self.at(".switch")):
            name = os.path.basename(entry)
            pid = _whole(name.split(".")[0])
            if pid is None or not name.endswith(".json"):
                continue
            if not sys_.alive(pid):
                self.drop_run(pid)
                continue
            # the process id of a killed launcher may belong to another program by now: a launcher is a shell
            if not runs(procs, pid, "sh"):
                continue
            account = text(load_obj(entry).get("account"))
            if account is not None:
                found.append((pid, account))
        return found

    def users(self):
        """Every live session and launcher of the accounts."""
        return self.among(table())

    def sessions(self, procs):
        """(process, what it is) of the Claude Code processes that run."""
        found = {}
        for account in self.ids():
            for entry in _entries(os.path.join(self.credential_dir(account), "sessions")):
                note = load_obj(entry)
                pid = number(note.get("pid"))
                if pid is None or int(pid) in found or not runs(procs, int(pid), "claude"):
                    continue
                found[int(pid)] = f"Claude Code in {text(note.get('cwd')) or 'an unknown folder'}"
        # a run that keeps no session note; on Windows the desktop app has the same name and its folder is unreadable
        if os.name != "nt":
            for proc in procs:
                if proc.args.split(" ")[0].split("/")[-1] == "claude":
                    found.setdefault(proc.pid, "Claude Code")
        return found.items()

    def among(self, procs):
        launchers = self.launchers(procs)
        parents = {}
        for proc in procs:
            parents.setdefault(proc.pid, proc.parent)

        def above(pid):
            chain = []
            while pid in parents and parents[pid] not in chain and len(chain) <= 64:
                pid = parents[pid]
                chain.append(pid)
            return chain

        found, covered = [], set()
        for pid, what in self.sessions(procs):
            chain = above(pid)
            launcher = next((entry for entry in launchers if entry[0] in chain), None)
            folder = claude_folder(pid)
            if folder is not None:
                account = self.account_at(folder)
                if account is None:
                    continue
            elif ended(pid):
                continue
            else:
                account = launcher and launcher[1]
            if launcher and launcher[1] == account:
                covered.add(launcher)
            found.append(User(account, pid, what))
        for launcher in launchers:
            if launcher not in covered:
                covered.add(launcher)
                found.append(User(launcher[1], launcher[0], "the ai-dev-team launcher"))
        return found
