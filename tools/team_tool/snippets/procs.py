"""`end-clean-procs <repo> <fix 0|1> <CLAUDE_PID> <ssh agents 0|1>` (COST-39): orphaned processes with no terminal,
started from this Claude Code session or one that has ended, that point into the repository; with fix 1 they are
stopped. Linux only (`/proc`).
"""
import os
import signal
import sys
import time

from . import arg
from .. import mask
from .board import SPACE

USAGE = "end-clean-procs <repo> <fix 0|1> <CLAUDE_PID> <ssh agents 0|1>"

# Places in /proc/<pid>/stat, counted after the name in parentheses.
PARENT, TERMINAL, STARTED = 1, 4, 19


def lossy(raw):
    return raw.decode("utf-8", "replace")


def read(pid, name):
    with open(f"/proc/{pid}/{name}", "rb") as file:
        return file.read()


def read_text(pid, name):
    """None when it cannot be read or is no UTF-8: such a process is never judged."""
    try:
        return read(pid, name).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def stat(pid):
    """The numbers after the name, or None; the name itself may hold spaces and parentheses."""
    _, closed, after = (read_text(pid, "stat") or "").rpartition(")")
    return after.split() if closed else None


def field(fields, i):
    try:
        return int(fields[i])
    except (IndexError, TypeError, ValueError):
        return None


def owner(pid):
    """A process that hides itself (ssh-agent) has a root-owned /proc folder; its real uid is in status."""
    text = read_text(pid, "status")
    if text is None:
        return None
    for line in text.split("\n"):
        if line.startswith("Uid:"):
            return field(line.split(), 1)
    return -1


def comm(pid):
    text = read_text(pid, "comm")
    return None if text is None else text.strip(SPACE)


def is_number(text):
    return text.isascii() and text.isdigit()


def pids():
    try:
        return [int(name) for name in os.listdir("/proc") if is_number(name)]
    except OSError:
        return []


def send(pid, sig):
    """Whether the signal reached the process; signal 0 only asks."""
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def ancestors():
    """This process and the ones above it."""
    found = set()
    pid = os.getpid()
    while pid is not None and pid > 1:
        found.add(pid)
        pid = field(stat(pid), PARENT)
    return found


def agent_sockets(launcher, uid):
    """The `/tmp/ssh-*/agent.<launcher>` sockets of this user."""
    try:
        folders = sorted(lossy(name) for name in os.listdir(b"/tmp") if name.startswith(b"ssh-"))
    except OSError:
        return []
    found = []
    for folder in folders:
        path = f"/tmp/{folder}/agent.{launcher}"
        try:
            if os.stat(path).st_uid == uid:
                found.append(path)
        except OSError:
            pass
    return found


class Scan:
    def __init__(self, repo, session, uid):
        self.repo = repo
        self.session = session
        self.uid = uid
        # An orphan is taken over by init or by the user's systemd.
        self.roots = {1} | {pid for pid in pids() if owner(pid) == uid and comm(pid) == "systemd"}
        self.leaked = []
        self.sockets = set()
        self.ssh_agents = []

    def in_repo(self, text):
        return text == self.repo or f"{self.repo}/" in text or text.endswith(self.repo)

    def look(self, pid):
        if owner(pid) != self.uid:
            return
        fields = stat(pid)
        terminal, parent = field(fields, TERMINAL), field(fields, PARENT)
        if terminal is None or parent is None:
            return
        orphan = terminal == 0 and parent in self.roots
        try:
            env = read(pid, "environ").split(b"\0")
        except PermissionError:
            if orphan and comm(pid) == "ssh-agent":
                self.ssh_agents.append(pid)
            return
        except OSError:
            return
        self.sockets.update(lossy(entry[14:]) for entry in env if entry.startswith(b"SSH_AUTH_SOCK="))
        try:
            command = lossy(read(pid, "cmdline").replace(b"\0", b" ")).strip(SPACE)
            folder = lossy(os.readlink(b"/proc/%d/cwd" % pid))
        except OSError:
            return
        if not orphan or b"CLAUDECODE=1" not in env or b"AI_DEV_TEAM_KEEP_CHILDREN=1" in env:
            return
        started_by = next((lossy(entry[11:]) for entry in env if entry.startswith(b"CLAUDE_PID=")), "")
        if started_by and started_by != self.session and os.path.exists(f"/proc/{started_by}"):
            return
        values = [lossy(entry).partition("=")[2] for entry in env]
        if any(map(self.in_repo, [folder, command] + values)):
            self.leaked.append((pid, mask.text(command)[:120] or "?"))

    def look_at_ssh_agent(self, pid, session_start):
        """`ssh-agent -s` names its socket after the process that ran it and forks once, so that process is the
        agent's pid minus one. Unreachable: started in this session, the launcher gone, the socket held by no process.
        """
        started = field(stat(pid), STARTED)
        if started is None or started < session_start:
            return
        sockets = agent_sockets(pid - 1, self.uid)
        if sockets and not os.path.exists(f"/proc/{pid - 1}") and self.sockets.isdisjoint(sockets):
            self.leaked.append((pid, f"ssh-agent -s (socket {sockets[0]}, launcher gone, unused)"))


def stop(leaked):
    """Ends the processes; the number still there afterwards."""
    for pid, _ in leaked:
        send(pid, signal.SIGTERM)
    time.sleep(3)
    left = 0
    for pid, _ in leaked:
        if send(pid, signal.SIGKILL):
            time.sleep(0.2)
            left += send(pid, 0)
    return left


def end_clean_procs(args):
    repo = arg(args, 0, USAGE)
    fix = arg(args, 1, USAGE) == "1"
    session = args[2] if len(args) > 2 else ""
    ssh_agents = len(args) < 4 or args[3] != "0"
    if not os.path.isdir("/proc/self"):
        print("COST-39 end-clean: no /proc here; leaked processes are not checked")
        return 0
    scan = Scan(lossy(os.fsencode(os.path.realpath(os.path.abspath(repo)))), session, os.getuid())
    session_start = field(stat(session), STARTED) if is_number(session) else None
    mine = ancestors()
    for pid in pids():
        if pid not in mine:
            scan.look(pid)
    if ssh_agents and session_start is not None:
        for pid in scan.ssh_agents:
            scan.look_at_ssh_agent(pid, session_start)
    leaked = scan.leaked
    for pid, command in leaked:
        print(f"COST-39 leaked process {pid}: {command}{'' if fix else ' — stop it (end-clean --fix)'}")
    if not fix or not leaked:
        return int(bool(leaked))
    sys.stdout.flush()
    left = stop(leaked)
    still = f", {left} still running" if left else ""
    print(f"COST-39 end-clean: stopped {len(leaked) - left} leaked process(es){still}")
    return int(left > 0)
