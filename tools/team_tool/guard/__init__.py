"""Leader guard: the plugin's hook on PreToolUse, PermissionRequest, UserPromptSubmit, Stop and SubagentStop.

During a dev-team run the main session is the leader: it plans and briefs while agents change the project's files.
The hook reads one event from stdin and prints at most one decision; `rules.handle` holds the flow per event.

It holds a team session (the leader that loaded the dev-team skill, and its agents) to the rules a script can check:
the leader's project-file writes, staging and spawns; the shared tree, detached commands and waits; what an edit adds
to code, specs and team notes; heavy work held for a quiet machine; the end-of-run steps before a final
report. Each reason text names the rule, and the rules themselves live in the plugin's skills.

It judges every session in four things only: the account folders and the guard's own state files stay untouched,
memory is written to the project's `.ai-dev-team/memory/`, the dev-team skill and team agents wait for a switched-on
team, and hang-up mode, which the user opts into, answers questions, idle turns and permission prompts.

The call goes through when there is no team run or no team session, when `leader_guard: off` stands in
`.ai-dev-team/local.md`, while a hotfix the user asked for lasts (project-file and end-of-turn rules), and on any
error: the hook exits 0 with nothing on stderr whatever happens.
"""
import os
import sys

from . import (  # `session` is a function of `sessions`, see below
    compact, drivers, holds, leaks, notes, rt, rules, session as sessions, shell, tabs)
from .rules import *  # noqa: F401,F403
from .session import *  # noqa: F401,F403
from .. import mask

# Claude Code ends the hook after 10 s; past this many seconds the call goes through.
TIME_LIMIT = 8


class Out:
    """What the hook prints, one JSON line per decision; `live` also writes each line to stdout as it is made."""

    def __init__(self, live=False):
        self.lines = []
        self.live = live

    def emit(self, value):
        line = rt.dumps(value)
        self.lines.append(line)
        if self.live and sys.stdout is not None:
            data = (line + "\n").encode("ascii")
            try:
                while data:
                    data = data[os.write(1, data):]
            except OSError:
                pass

    def block(self, reason):
        self.emit({"decision": "block", "reason": mask.text(reason)})

    def deny(self, reason):
        self.emit({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": mask.text(reason)}})

    def text(self):
        return "".join(line + "\n" for line in self.lines)


class OutOfTime(BaseException):
    """Not an Exception, so that no check that goes on after an error swallows it."""


def limit_time(seconds=TIME_LIMIT):
    """Ends the call after `seconds` (0: no longer), in the middle of a pattern search too, where the system has a timer
    signal."""
    import signal
    if not hasattr(signal, "setitimer"):
        return

    def stop(_signal, _frame):
        raise OutOfTime

    signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)


def run(_args):
    """The hook entry point: reads the event from stdin and prints the decision, if any."""
    try:
        limit_time()
        handle_bytes(sys.stdin.buffer.read(), Out(live=True))
    except BaseException:
        pass
    finally:
        # one that rang after this point would end in a traceback
        limit_time(0)
    return 0


def handle_bytes(raw, out):
    """Runs the hook on one raw event; the output is in `out` even when a later step failed."""
    data = rt.loads(raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"))
    if isinstance(data, dict):
        to_slashes(data, rt.STYLE)
        rules.handle(data, out)


def to_slashes(data, style):
    """Turns the event's path fields to forward slashes in the Windows style, so the path rules see one form."""
    for fields, keys in (
            (data, ("cwd", "transcript_path", "agent_transcript_path")),
            (data.get("tool_input"), ("file_path", "notebook_path", "path"))):
        for key in keys if isinstance(fields, dict) else ():
            if isinstance(fields.get(key), str):
                fields[key] = rt.to_slashes(fields[key], style)


def hook_output(event):
    """What the hook prints on one event given as a string (for the tests)."""
    out = Out()
    try:
        handle_bytes(event.encode("utf-8"), out)
    except Exception:
        pass
    return out.text()


def patterns():
    """(name, pattern) of every fixed pattern of the guard, for the test that all of them compile."""
    from ..snippets import HISTORY_COMMENT
    found = {"HISTORY_COMMENT": rt.Re(HISTORY_COMMENT)}
    for module in (rt, compact, shell, sessions, notes, tabs, drivers, holds, leaks, rules):
        found.update((name, value) for name, value in vars(module).items() if isinstance(value, rt.Re))
    return list(found.items())
