"""Shared helpers and fixtures of the guard tests (test_guard_*.py).

Importing it points HOME and the temp folder at one scratch folder, so no real state is touched. Guard functions are
called in-process. With TOOL_UNDER_TEST set to a program, hook events go to that program instead.
"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)

from team_tool import guard  # noqa: E402
from team_tool.guard import rt  # noqa: E402
from team_tool.snippets.board import is_second_board, row_counts, row_states  # noqa: E402,F401
from team_tool.snippets.close import Refused, close, close_with  # noqa: E402,F401

ENV_KEYS = (
    "AI_DEV_TEAM_LAUNCHER", "AI_DEV_TEAM_SWITCH", "AI_DEV_TEAM_FROM_SESSION", "AI_DEV_TEAM_ACCOUNT",
    "CLAUDE_PROJECT_DIR", "CLAUDE_CONFIG_DIR", "AI_DEV_TEAM_ARCHIVE_SETTLE_MIN",
    "CLAUDE_CODE_AUTO_COMPACT_WINDOW", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "DISABLE_AUTO_COMPACT", "DISABLE_COMPACT",
    "CLAUDE_CODE_DISABLE_1M_CONTEXT",
)
MODEL = "claude-opus-5-6"

_REAL_TMP = tempfile.gettempdir()
BASE = tempfile.mkdtemp(prefix="ai-dev-team-guard-test-", dir=_REAL_TMP)
atexit.register(shutil.rmtree, BASE, ignore_errors=True)
for _name in ("home", "tmp"):
    os.makedirs(os.path.join(BASE, _name))
os.environ["HOME"] = os.path.join(BASE, "home")
os.environ["TMPDIR"] = os.path.join(BASE, "tmp")
tempfile.tempdir = None
rt._TEMPDIR.clear()

# The program the team scripts and the program-level tests run.
_GIVEN = os.environ.get("TOOL_UNDER_TEST")
_ENTRY = os.path.abspath(_GIVEN) if _GIVEN else os.path.join(TOOLS, "tool.py")
if _ENTRY.endswith(".py"):
    TOOL = [sys.executable, "-I", "-S", _ENTRY]
    TOOL_PROGRAM = os.path.join(BASE, "tool")
    with open(TOOL_PROGRAM, "w", encoding="utf-8", newline="\n") as _file:
        _file.write('#!/bin/sh\nexec "%s" -I -S "%s" "$@"\n' % (sys.executable, _ENTRY))
    os.chmod(TOOL_PROGRAM, 0o755)
else:
    TOOL = [_ENTRY]
    TOOL_PROGRAM = _ENTRY


class GuardCase(unittest.TestCase):
    """The base of every guard test class: a clean environment before each test, restored after it."""

    def setUp(self):
        saved = dict(os.environ)
        self.addCleanup(self._restore, saved)
        for key in ENV_KEYS:
            os.environ.pop(key, None)

    @staticmethod
    def _restore(saved):
        os.environ.clear()
        os.environ.update(saved)


# ---------------------------------------------------------------------------------------------------------------------
# files and events

_SCRATCH = [0]


def scratch():
    """A new folder under the test temp folder."""
    path = os.path.join(rt.gettempdir(), "case-%d" % _SCRATCH[0])
    _SCRATCH[0] += 1
    os.makedirs(path, exist_ok=True)
    return path


def d(value):
    if not isinstance(value, dict):
        raise AssertionError("not an object: %r" % (value,))
    return dict(value)


def with_(base, extra):
    """`base` with the keys of `extra` laid over it."""
    return {**(base if isinstance(base, dict) else {}), **(extra if isinstance(extra, dict) else {})}


def write(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.write(text)


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as file:
        return file.read()


def s(path):
    return os.fspath(path)


def jdump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def jline(value):
    return jdump(value) + "\n"


def cmd(command):
    return {"tool_input": {"command": command}}


def skill_load():
    return jline({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Skill", "input": {"skill": "ai-dev-team:dev-team"}}]}})


def usage(k, model=MODEL, **extra):
    return jline({"type": "assistant", **extra, "message": {"role": "assistant", "model": model, "usage": {
        "input_tokens": 5, "cache_read_input_tokens": k * 1000, "cache_creation_input_tokens": 0}}})


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(int(t)))


def local_time(year, mon, day, hour, minute):
    return time.mktime((year, mon, day, hour, minute, 0, 0, 0, -1))


def clock(minutes):
    """HH:MM of the local time `minutes` ago."""
    return time.strftime("%H:%M", time.localtime(time.time() - 60.0 * minutes))


def tool_line(name, value):
    return jline({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": value}]}})


def text_line(text):
    return jline({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})


def bash_line(command, at):
    """A Bash tool call of the leader with the time it was made."""
    return jline({"type": "assistant", "timestamp": iso(at), "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}})


def user_line(text):
    """A transcript line with a prompt the user typed."""
    return jline({"type": "user", "message": {"role": "user", "content": text}})


def first_prompt(minutes):
    """A prompt the user typed that long ago."""
    return jline({"type": "user", "timestamp": iso(time.time() - minutes * 60),
                  "message": {"role": "user", "content": "go on"}})


def call_lines(id_, command, result):
    """A Bash call with an id and, when it is over (`result` is not None), the result the transcript holds for it."""
    lines = jline({"type": "assistant", "timestamp": iso(time.time()), "message": {"content": [
        {"type": "tool_use", "id": id_, "name": "Bash", "input": {"command": command}}]}})
    if result is not None:
        lines += jline({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": id_, "content": result,
             "is_error": result.startswith("Exit code")}]}})
    return lines


# ---------------------------------------------------------------------------------------------------------------------
# the hook

def spawn_hook(event_text):
    """Runs the hook as a program on one raw event; fails unless it exits 0 with nothing on stderr."""
    env = dict(os.environ)
    env.pop("AI_DEV_TEAM_LAUNCHER", None)
    done = subprocess.run(
        TOOL + ["guard"], input=event_text.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env, timeout=60)
    if done.returncode != 0 or done.stderr:
        raise AssertionError("exit %d: %s" % (done.returncode, done.stderr.decode("utf-8", "replace")))
    return done.stdout.decode("utf-8").strip()


def hook_out(event):
    """What the hook prints on `event`, with the program's defaults for the event name and the session. In-process an
    error of the guard fails the test, where the program would let the call through."""
    event = dict(event)
    event.setdefault("hook_event_name", "PreToolUse")
    event.setdefault("session_id", "test-hook")
    if _GIVEN:
        return spawn_hook(jdump(event))
    launcher = os.environ.pop("AI_DEV_TEAM_LAUNCHER", None)
    try:
        out = guard.Out()
        guard.handle_bytes(jdump(event).encode("utf-8"), out)
        return out.text().strip()
    finally:
        if launcher is not None:
            os.environ["AI_DEV_TEAM_LAUNCHER"] = launcher


def hook_reason(event):
    out = hook_out(event)
    if not out:
        return ""
    reason = json.loads(out).get("hookSpecificOutput", {}).get("permissionDecisionReason")
    return reason if isinstance(reason, str) else ""


def expect_hook(event, denied, label):
    reason = hook_reason(event)
    if bool(reason) != denied:
        raise AssertionError("%s: %s" % (label, reason[:70]))


def in_process(event):
    """What `guard.handle` puts out for the event; an error fails the test."""
    out = guard.Out()
    guard.handle(d(event), out)
    return out.text()


def team_on(sid):
    guard.team_prompt({"session_id": sid, "prompt": "/ai-dev-team:on"})


def bash(who, command):
    return with_(who, {"tool_name": "Bash", "tool_input": {"command": command}})


def write_call(path):
    return {"tool_name": "Write", "tool_input": {"file_path": path, "content": "{}"}}


def hang_stop(hang, text, extra):
    tr = os.path.join(scratch(), "t.jsonl")
    write(tr, text_line(text))
    out = guard.Out()
    guard.hangup_stop(with_(with_(hang, {"transcript_path": tr}), extra), out)
    return out.text()


def hang_perm(hang, tool, value):
    found = guard.hangup_permission(with_(hang, {"tool_name": tool, "tool_input": value}))
    return found[0] if found else None


def handoff_out(lead, size):
    tr = os.path.join(scratch(), "t.jsonl")
    write(tr, usage(size))
    out = guard.Out()
    guard.handoff_nudge(d(lead), tr, out)
    return json.loads(out.lines[0])["reason"] if out.lines else ""


def drain(lead, size):
    tr = os.path.join(scratch(), "t.jsonl")
    write(tr, usage(size))
    return guard.drain_denied(with_(lead, {"tool_name": "Agent", "transcript_path": tr}))


def end_clean(items):
    """`items` are (kind, value) pairs: a "text" block, else a Bash command."""
    tr = os.path.join(scratch(), "t.jsonl")
    rows = []
    for kind, value in items:
        if kind == "text":
            rows.append(text_line(value))
        else:
            rows.append(tool_line("Bash", {"command": value}))
    write(tr, "".join(rows) or "\n")
    return guard.end_clean_ran(tr, "/r")


# ---------------------------------------------------------------------------------------------------------------------
# runs, boards and the team scripts

BOARD = "# Board\n\n| ID | Task | Status | Rounds |\n|---|---|---|---|\n"


def _lead_run(sid, tmp, rows):
    root = os.path.join(tmp, "my repo")
    write(os.path.join(root, ".ai-dev-team/workspace/02_tasks.md"), BOARD + rows)
    tr = os.path.join(tmp, "lead.jsonl")
    write(tr, skill_load())
    team_on(sid)
    return root, tr, {"session_id": sid, "cwd": root, "transcript_path": tr}


def batch_run(sid, rows):
    """A leader session on a run whose board has `rows`; returns the root, its transcript path and the event base. An
    archive made by the test counts at once.
    """
    tmp = scratch()
    os.environ["AI_DEV_TEAM_ARCHIVE_SETTLE_MIN"] = "0"
    return _lead_run(sid, tmp, rows)


def open_run(sid):
    return _lead_run(sid, scratch(), "| T1 | a | todo | 0 |\n")


def sized_run(sid, size):
    tmp = scratch()
    root = os.path.join(tmp, "repo")
    write(os.path.join(root, ".ai-dev-team/workspace/02_tasks.md"),
          "Planned: T3, T7, POLISH-ui\n\n"
          "| ID | Task | Owner |\n|---|---|---|\n| T3 | Orders list | fe |\n| **T7** | Export | be |\n"
          "| POLISH-ui | x | fe |\n\n## Sides\n| Side | Rows |\n|---|---|\n| server | 1 |\n")
    write(os.path.join(root, ".ai-dev-team/workspace/04_dev_T3.md"), "## Steps\n- built\n")
    os.makedirs(os.path.join(root, ".git"), exist_ok=True)
    tr = os.path.join(tmp, "lead.jsonl")
    write(tr, skill_load() + usage(size))
    team_on(sid)
    return tmp, {"session_id": sid, "cwd": root, "transcript_path": tr}


def sh(command):
    """Runs a command as the leader's Bash tool would, the team scripts with the tool under test and archives kept
    5 minutes.
    """
    env = dict(os.environ)
    env.update(AI_DEV_TEAM_TOOL=TOOL_PROGRAM, AI_DEV_TEAM_LOCK=os.path.join(scratch(), "heavy.lock"),
               AI_DEV_TEAM_PROC_SCAN="0", AI_DEV_TEAM_ARCHIVE_SETTLE_MIN="5")
    done = subprocess.run(["bash", "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env, timeout=120)
    text = done.stdout.decode("utf-8", "replace") + done.stderr.decode("utf-8", "replace")
    return done.returncode, text


RULE_CHECKS = os.path.realpath(os.path.join(REPO, "skills/project-profiling/references/rule-checks.sh"))


def rule_checks(args):
    return '"%s" %s' % (RULE_CHECKS, args)


def ago(path, minutes):
    at = time.time() - minutes * 60
    os.utime(path, (at, at))


def tree(folder):
    """Every file under `folder` with its text, by its path with forward slashes."""
    out = {}
    for at, _, files in os.walk(folder, followlinks=True):
        for name in files:
            path = os.path.join(at, name)
            out[os.path.relpath(path, folder).replace(os.sep, "/")] = read(path)
    return dict(sorted(out.items()))


def archived(state):
    """The files of every archive, without the copy of the running board an archive may hold."""
    out = {}
    for path, text in tree(state).items():
        if not path.startswith("workspace_"):
            continue
        _, found, rest = path[len("workspace_"):].partition("/")
        if found and not rest.startswith("running."):
            out[rest] = text
    return dict(sorted(out.items()))


class Batches:
    def __init__(self, boards, old, stay, open_, which):
        # (name, rows, notes, minutes since its last change)
        self.boards = boards
        # the files of the finished tasks that close
        self.old = old
        self.stay = stay
        # the task text of every row that goes on
        self.open = open_
        # the last argument of the first close
        self.which = which

    def lay(self, ws):
        for file in list(self.old) + list(self.stay):
            write(os.path.join(ws, file), "text of " + file)
            ago(os.path.join(ws, file), 60)
        for name, rows, notes, minutes in self.boards:
            write(os.path.join(ws, name), "%s%s\n## Notes\n%s" % (BOARD, rows, notes))
            ago(os.path.join(ws, name), minutes)


# The running batch is on a suffixed board, 02_tasks.md is an old finished one with a held row that names a finished one.
MANY = Batches(
    boards=(
        ("02_tasks.md",
         "| T1 | login | done | 0 |\n| T2 | export | done | 0 |\n| T3 | import after T4 | blocked: needs user | 0 |\n"
         "| T4 | audit | done | 0 |\n| T5 | mail | todo | 0 |\n",
         "- held for user: push\n- eta: ~10:00\n- 09:10 T3 waits for the user's file\n  a sample row is enough\n"
         "- 09:12 T1 done\n",
         120),
        ("02_tasks-polish.md", "| P1 | icons | done | 0 |\n| P2 | colours | todo | 0 |\n", "", 100),
        ("02_tasks-fix.md", "| F1 | crash | done | 0 |\n", "", 90),
        ("02_tasks-run.md",
         "| T2 | sync | in progress | 1 |\n| T5 | search | done | 0 |\n| T10 | list | done | 0 |\n"
         "| T12 | print | review | 0 |\n",
         "- 11:00 T12 goes to review\n",
         60),
    ),
    old=("04_dev_T1.md", "04_review_T1.md", "04_dev_T1-r2.md", "04_dev_P1.md", ".task-base/T1", "qa-artifacts/T1/a",
         "qa-artifacts/T1-r2/a", "qa-artifacts/T1-r2-qc/a", "qa-artifacts/T1-qc/a", "qa-artifacts/F1/a"),
    stay=("04_dev_T2.md", "04_dev_T3.md", "04_dev_T4.md", "04_dev_T5.md", "04_dev_T10.md", "04_dev_T12.md",
          "04_dev_P2.md", "02_plan-polish.md", "02_plan-fix.md", "01_spec-fix.md", "01_spec.md", "05_qc_report.md",
          "decisions.md", "02_tasks-log.md", ".task-base/T10", "qa-artifacts/T10/a", "qa-artifacts/T12/a",
          "qa-artifacts/T12-qc/a", "qa-artifacts/T2/a", "qa-artifacts/T1-3/a", "qa-artifacts/T1x/a"),
    open_=("| sync |", "| print |", "| import after T4 |", "| mail |", "| colours |"),
    which="02_tasks-run.md",
)

# One board whose batch closes while a row waits for the user.
HELD = Batches(
    boards=(("02_tasks.md",
             "| T1 | login | done | 0 |\n| T10 | list | done | 0 |\n| T2 | mail | blocked: needs user | 0 |\n", "", 60),),
    old=("04_dev_T1.md", "04_dev_T10.md", "qa-artifacts/T1/a", "qa-artifacts/T10/a", ".task-base/T10"),
    stay=("04_dev_T2.md", "qa-artifacts/T2/a", "01_spec.md", "05_qc_report.md", "02_tasks-log.md"),
    open_=("| mail |",),
    which="all",
)

# One board whose batch closes with every row finished.
DONE = Batches(
    boards=(("02_tasks.md", "| T1 | login | done | 0 |\n| T2 | mail | cancelled | 0 |\n", "", 60),),
    old=("04_dev_T1.md", "01_spec.md", "05_qc_report.md", "02_tasks-log.md", "qa-artifacts/T1/a",
         "qa-artifacts/sheets/a", ".task-base/T1"),
    stay=(),
    open_=(),
    which="all",
)


def review_spawn(lead):
    return with_(lead, {"tool_name": "Agent", "tool_input": {
        "subagent_type": "ai-dev-team:reviewer", "model": "sonnet", "description": "Review N1", "prompt": "x"}})


def given_command(reason):
    """The command a deny text gives between backticks, with its script taken from this checkout."""
    command = next((part for part in reason.split("`") if "--close" in part), None)
    if command is None:
        raise AssertionError("no command: " + reason)
    _, found, args = command.partition('rule-checks.sh" ')
    if not found:
        raise AssertionError("no rule-checks.sh in the command: " + command)
    return rule_checks(args)


def task_files(id_):
    """The notes, verdicts, test output and base a task leaves in a workspace."""
    return [f.replace("ID", id_) for f in (
        "04_dev_ID.md", "05_verify_ID.md", "05_review_ID.md", "05_qc_ID-r2.md", "qa-artifacts/ID/test.log", "qa-artifacts/ID-qc/shot.txt",
        ".task-base/ID")]


def real_ws(sid, boards, ids, files):
    """A workspace as real runs leave it: the hand-written boards of several batches, each as (name, text, minutes since
    its last change), the files of the tasks `ids` and the batches' own `files`. Returns the state folder, the workspace
    and the leader's event base.
    """
    root, _, lead = batch_run(sid, "")
    state = os.path.join(root, ".ai-dev-team")
    ws = os.path.join(state, "workspace")
    os.remove(os.path.join(ws, "02_tasks.md"))
    for file in [f for id_ in ids for f in task_files(id_)] + list(files):
        write(os.path.join(ws, file), "text of " + file)
        ago(os.path.join(ws, file), 90)
    for name, text, minutes in boards:
        write(os.path.join(ws, name), text)
        ago(os.path.join(ws, name), minutes)
    return state, ws, lead


def close_cmd(state, which):
    return sh(rule_checks('prune-archives "%s" --close %s' % (state, which)))


def stays(state, id_):
    """Whether the files of the task `id_` are in the workspace; they are all there or all in an archive."""
    ws, old = tree(os.path.join(state, "workspace")), archived(state)
    files = task_files(id_)
    here = sum(f in ws for f in files)
    there = sum(f in old for f in files)
    if (here, there) not in ((len(files), 0), (0, len(files))):
        raise AssertionError("%s: %d stay, %d archived" % (id_, here, there))
    return here > 0


RUN = ("# Board\n\n| ID | Task | Status |\n|---|---|---|\n| R1 | sync | in progress |\n\n"
       "## Notes\n- 11:00 R1 started\n")
FIX = ("# Fix batch\n\n| ID | Task | Owner | Status | Rounds |\n|---|---|---|---|---|\n"
       "| F1 | crash on save | be | done | 2 |\n| F2 | typo | fe | cancelled | 0 |\n\n## Notes\n- 08:00 F1 done\n")
CARRIED = "| F2 | typo | fe | todo | 0 |"
LATE = "| R2 | added by an agent | todo |"


def rename_over(board, text):
    new = os.path.splitext(board)[0] + ".md.sed"
    write(new, text)
    os.replace(new, board)


def paste_sections(board, said):
    """What a leader does with the rows a refusal prints: puts its sections on the board, above the notes."""
    start = said.find("\n## Carried over from ")
    if start < 0:
        raise AssertionError("no rows to paste: " + said)
    block = []
    for line in said[start:].split("\n"):
        if line.startswith("COST-22"):
            break
        block.append(line)
    else:
        if block[-1] == "" and said.endswith("\n"):
            block.pop()
    block = "".join(line + "\n" for line in block)
    text = read(board)
    at = text.find("\n## Notes")
    at = len(text) if at < 0 else at
    write(board, text[:at] + block + text[at:])


def second_boards(ws):
    return [name for name in tree(ws) if is_second_board(name)]


def noted_board(notes):
    table = "| ID | Task | Owner | Status | Rounds |\n|---|---|---|---|---|\n| T1 | parser | be | done | 0 |\n"
    return "# Old\n\n%s\n## Notes\n- 10:00 T1 done\n%s" % (table, notes)


def plain_rows(text):
    """(ID, Status, line) of every table row, read in the plainest way."""
    def split(line):
        return [c.strip() for c in line.replace("\\|", "/").strip().strip("|").split("|")]

    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    def ruled(n):
        return n + 1 < len(lines) and lines[n + 1].startswith("|---")

    def carried(n):
        above = next((x for x in reversed(lines[:n]) if x.startswith("## ")), None)
        return above is not None and above.startswith("## Carried over from ")

    heads = [(n, carried(n), split(x)) for n, x in enumerate(lines) if x.startswith("|") and ruled(n)]
    rows, current = [], None
    for n, line in enumerate(lines):
        if not line.startswith("|"):
            current = None
            continue
        if line.startswith("|---"):
            continue
        cells = split(line)
        if ruled(n):
            current = cells
            continue

        def fits(head):
            return head[1] == carried(n) and len(head[2]) == len(cells)

        head = current
        if head is None:
            found = next((h for h in reversed(heads) if h[0] < n and fits(h)), None)
            found = found or next((h for h in heads if fits(h)), None)
            head = found[2] if found else None
        if head is None or len(head) != len(cells):
            continue
        if "ID" in head and "Status" in head:
            rows.append((cells[head.index("ID")], cells[head.index("Status")], line))
    return rows


class Sequence:
    """A fixed sequence of numbers for the random runs."""

    def __init__(self, seed):
        self.seed = seed

    def below(self, limit):
        self.seed = (self.seed * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        return (self.seed >> 33) % limit


def random_board(random, words, shapes):
    """A random board: its text, the word that marks each open task, and the lines no table holds with the word of
    each. `words` is a one-item list holding the count of words used so far.
    """
    ids = ["T", "FIX-", "", "docs", "FU-PIPE", "ui_kit"]
    columns = ["Owner", "Size", "Rounds", "Goal"]
    open_status = ["todo", "in progress", "review", "blocked: needs user", "done, push held", "split → T9a", "✅"]
    open_, loose = [], []

    def row(head):
        words[0] += 1
        word = "word%dx" % words[0]
        id_ = ids[random.below(6)]
        if not (id_[-1:].islower() or id_ == "FU-PIPE"):
            id_ = "%s%d" % (id_, random.below(9) + 1)
        status = "done" if random.below(2) == 0 else open_status[random.below(7)]
        if status != "done":
            open_.append(word)
        cells = {"ID": id_, "Task": word + " of the plan", "Status": status}
        return "| %s |\n" % " | ".join(cells.get(c, "x") for c in head)

    tables, last = "", []
    for t in range(1 + random.below(3)):
        head = ["ID", "Task", "Status"]
        head += columns[:random.below(4)]
        for i in range(len(head) - 1, 0, -1):
            j = random.below(i + 1)
            head[i], head[j] = head[j], head[i]
        if random.below(2) == 0:
            tables += "## Wave %d\n\n" % t
        tables += "| %s |\n|%s\n" % (" | ".join(head), "---|" * len(head))
        for _ in range(max(random.below(4), int(t == 0))):
            tables += row(head)
        tables += "\n"
        last = head
    notes = "## Notes\n- 10:00 the batch began\n"
    if random.below(4) == 0:
        notes += row(last)
    for _ in range(random.below(3) if shapes else 0):
        words[0] += 1
        word = "word%dx" % words[0]
        form = (
            "T70 {w} | todo", "| #70 | {w} | todo |", "| 🔧 T70 | {w} | todo |", "- [ ] T70 {w}",
            "### T70 | {w} | todo", "<!-- | T70 | {w} | todo | -->", "｜ T70 ｜ {w} ｜ todo ｜",
            "\n| Part | Work | State |\n|---|---|---|\n| kit | {w} | todo |\n", "kit | {w} | todo |",
            "> | T70 | {w} | todo |", "| T70: {w} | be | todo |", "T70 | {w} | be | todo",
            "| T70 | {w} a|b | c|d | e|f | g | todo |",
        )[random.below(13)]
        line = form.replace("{w}", word)
        notes += "- 10:05 a remark\n%s\n" % line
        loose.append((line, word))
    shape = random.below(3)
    if shape == 0:
        text = "# Board\n\n%s\n## Tasks\n\n%s" % (notes, tables)
    elif shape == 1:
        text = "# Board\n\n%s%s" % (tables, notes)
    else:
        text = "# Board\n\nOur rows:\n\n%s%s\n## Log\nnothing yet\n" % (tables, notes)
    return text, open_, loose


def pause(micros):
    time.sleep(micros / 1e6)


def race_ws():
    """The running board, an old board with a finished and an open row, and the files of their tasks."""
    state = os.path.join(scratch(), ".ai-dev-team")
    ws = os.path.join(state, "workspace")
    for name, text, minutes in (("02_tasks.md", RUN, 5),
                                ("02_tasks-fix.md", FIX.replace("| cancelled |", "| todo |"), 600)):
        write(os.path.join(ws, name), text)
        ago(os.path.join(ws, name), minutes)
    for file in ("04_dev_F1.md", "04_dev_R1.md", "qa-artifacts/F1/test.log"):
        write(os.path.join(ws, file), "x")
        ago(os.path.join(ws, file), 90)
    return state, ws


def try_close(state, which, steps=None):
    """`close` with its refusal returned instead of raised: the list of lines, or the Refused (`.code`, `.why`)."""
    try:
        return close(state, which, steps)
    except Refused as refused:
        return refused


def lead_on(state, ws, got, rows, at):
    """Goes on as an unattended leader does after a close (`got` as from `try_close`): the same command again while it
    refuses or a board the close kept stands, and the rows a refusal prints pasted on the board. Returns the reruns and
    the pastes; every row of `rows` is on the board in the end.
    """
    board = os.path.join(ws, "02_tasks.md")
    reruns = pastes = 0
    for _ in range(6):
        if isinstance(got, Refused):
            if "\n## Carried over from " in got.why:
                paste_sections(board, got.why)
                pastes += 1
        elif not second_boards(ws):
            break
        reruns += 1
        got = try_close(state, "02_tasks.md")
    if isinstance(got, Refused) or second_boards(ws) or os.path.exists(os.path.join(state, "closing")):
        raise AssertionError("%s: %s" % (at, getattr(got, "why", got)))
    if not all(row in read(board) for row in rows):
        for name in os.listdir(state):
            if "workspace_" not in name:
                continue
            code, out = sh('"$AI_DEV_TEAM_TOOL" snippet lost-rows "%s" "%s"' % (os.path.join(state, name), state))
            if code == 1:
                paste_sections(board, out)
                pastes += 1
    text = read(board)
    for row in rows:
        if row not in text:
            raise AssertionError("%s: %s is lost: %s\n%s" % (at, row, got, text))
    return reruns, pastes


class Figures:
    """How the closes of a random run ended, before the leader went on."""

    def __init__(self):
        self.closed = self.refused = self.kept_a_board = self.reruns = self.pastes = 0

    def add(self, got, went):
        if isinstance(got, Refused):
            self.refused += 1
        elif any("02_tasks-before-close_" in line for line in got):
            self.kept_a_board += 1
        else:
            self.closed += 1
        self.reruns += went[0]
        self.pastes += went[1]

    def __str__(self):
        return ("400 closes, %d closed at once, %d refused, %d kept the written board as a second board; %d reruns and "
                "%d pastes later, 0 rows lost" % (self.closed, self.refused, self.kept_a_board, self.reruns,
                                                  self.pastes))


def close_times():
    """Microseconds from the start of a close of `race_ws` to its turn and to its end, the middle of 9 runs."""
    times = []
    for _ in range(9):
        state, ws = race_ws()
        board = os.path.join(ws, "02_tasks.md")
        start, turn = time.perf_counter(), [0]

        def before(path):
            if path == board:
                turn[0] = int((time.perf_counter() - start) * 1e6)
            return True

        close_with(state, "02_tasks.md", before)
        times.append((turn[0], int((time.perf_counter() - start) * 1e6)))
    times.sort()
    return times[4]


def wait_near(random, run, turn, end):
    """When a writer of a random run acts: in every second run within 150 µs of the turn, else anywhere up to a while
    after the end.
    """
    if run % 2 == 0:
        return max(0, turn - 150) + random.below(300)
    return random.below(end + end // 2)


# ---------------------------------------------------------------------------------------------------------------------
# turn ends and workflows

DEV = "ai-dev-team:developer"
QC = "ai-dev-team:qc"
VERIFIER = "ai-dev-team:verifier"
BUILT = "| T1 | list | in progress | 0 |\n| T2 | form | todo | 0 |\n| T1-b | x | todo | 0 |\n"


def agent_log(began, brief, prompted=360):
    """The first lines of the transcript of an agent that began that many minutes ago: a prompt of the leader's
    session, with the time it was sent, stands before the brief."""
    def line(kind, minutes, **rest):
        return jline({"isSidechain": True, "type": kind, "timestamp": iso(time.time() - minutes * 60), **rest})

    return line("attachment", prompted, renderedRole="user", attachment={"type": "queued_command", "prompt": "go on"}
                ) + line("user", began, message={"role": "user", "content": brief})


def turn_end(sid, rows, notes, agents, extra):
    """`agents` are (kind, description, brief, running) and, when they are not now, the minutes since its
    last sign of work and since its spawn;
    `began` in `extra` is how many minutes ago the session began."""
    root, tr, lead = batch_run(sid, "%s\n## Notes\n%s\n" % (rows, notes))
    write(os.path.join(root, ".ai-dev-team/local.md"), "max_agents: 5\nmax_verifiers: 4\n")
    armed = jline({"type": "assistant", "timestamp": iso(time.time()), "message": {"content": [
        {"type": "tool_use", "name": "ScheduleWakeup", "input": {"delaySeconds": 300, "prompt": "watchdog"}}]}})
    size = extra.get("size")
    size = size if isinstance(size, int) else 40
    write(tr, first_prompt(extra.get("began", 360)) + skill_load() + armed + usage(size))
    for i, (kind, description, brief, running, *ages) in enumerate(agents):
        file = os.path.join(os.path.dirname(tr), "lead/subagents/agent-a%d" % i)
        meta = {"agentType": kind, "description": description, "requestShape": "background"}
        if not running:
            meta["finished"] = True
        write(file + ".meta.json", jdump(meta))
        write(file + ".jsonl", agent_log(ages[-1] if ages else 0, brief, extra.get("began", 360)))
        if ages:
            os.utime(file + ".jsonl", (time.time() - ages[0] * 60,) * 2)
    stop = {"hook_event_name": "Stop", "last_assistant_message": "T1 builds."}
    try:
        os.remove(os.path.join(tempfile.gettempdir(), "ai-dev-team-final-" + sid))
    except OSError:
        pass
    return in_process(with_(with_(lead, stop), extra))


def launch_line(run, task):
    text = ("Workflow launched in background. Task ID: %s\nSummary: final review\nTranscript dir: "
            "/p/lead/subagents/workflows/%s\nRun ID: %s\n\nYou will be notified when it completes." % (task, run, run))
    return jline({"type": "user", "timestamp": iso(time.time() - 120.0), "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": [{"type": "text", "text": text}]}]}})


def notice_line(task, status):
    return user_line(
        "<task-notification>\n<task-id>%s</task-id>\n<tool-use-id>toolu_1</tool-use-id>\n<status>%s</status>\n"
        "<summary>final review</summary>\n</task-notification>" % (task, status))


def starts(who):
    """What the guard says of a verifier spawn, a new Workflow run and a resumed one of `who`."""
    def workflow(run):
        return {"tool_name": "Workflow", "tool_input": {"script": "x", "resumeFromRunId": run}}

    spawn = {"tool_name": "Agent", "tool_input": {
        "subagent_type": "ai-dev-team:verifier", "model": "sonnet", "description": "Verify T9", "prompt": "x"}}
    return [hook_reason(with_(who, tool)) for tool in (spawn, workflow(""), workflow("wf_1"))]
