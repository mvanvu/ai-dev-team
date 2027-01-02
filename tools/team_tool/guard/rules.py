"""The guard's checks, their reason texts, and the flow per hook event (`handle`).

A check raises on malformed input or a file it cannot read; that ends the hook call and lets the tool call through.
Paths are in the `/` form on every system.
"""
import os
import re
import shutil
from collections import namedtuple
from posixpath import basename, dirname

from . import compact, rt, shell
from ..programs import program
from .rt import Fail, Re, str_or
from .session import (
    ARCHIVE_STAMP, CONTEXT_PREFIX, DEVELOPER, LOAD_SKILLS,
    DRAIN_REASON, HANGUP_PREFIX, HOTFIX_PREFIX, RECENT, RESUME_AGENTS, TEAM_NOTE_OFF, TEAM_PREFIX,
    agent_log, agent_past_limit, agent_start, archive_settle, checkpoint_armed, dev_team_prompt,
    drain_denied, end_clean_ran, final_text, handoff_nudge, hangup_carry, hangup_prompt, hangup_state,
    hotfix_active, in_workflow_run, join_names, last_turn, launcher_handoff, launcher_prompt, leader_transcript,
    leading_run, past_limit, prompt_check, read_optional, report_events, running_agents, running_work, session,
    session_began, since_final, spawned_agents, start_of_run, team_off_denied, team_prompt, team_session, team_switch,
    unpruned, user_messages, workflow_runs, wake_up_note, write_hangup)
from .shell import NODE_EVAL, PY_INLINE

ALLOWED_DIRS = (".ai-dev-team", ".claude")
EDITS = ("Edit", "Write", "MultiEdit")
DIALOGS = ("AskUserQuestion", "EnterPlanMode", "ExitPlanMode")

IN_PLACE = Re(r"\bsed\s+(-[a-zA-Z]*\s+)*-i|\bperl\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*i")
GIT_WRITES = Re(
    r"\bgit\s+(checkout\s+--|restore\s+(?!--staged)|stash\b(?!\s+(list|show)\b)|apply\b(?!\s+--(check|stat|numstat"
    r"|summary)\b))")
PY_HEREDOC = Re(r"\bpython3?\s+(-[A-Za-z]+\s+)*-\s*<<")
PY_WRITES = Re(r'''\.write\(|open\([^)]*['\"][wa]\+?['\"]''')
PY_RETYPE = Re(r"\.replace\(|\bre\.sub\(")
RETYPE_REASON = (
    "ai-dev-team guard (COST-8): a `python3 -` heredoc that re-types old and new text into files is not allowed. Use "
    "the Edit tool (all changes to one file in one pass), `perl -pi -e` for one substitution across many files, or "
    "`git apply` with a unified diff; a python script only for real logic, saved as a file under $TEAM_WS.")
SHARED_TREE = Re(
    r"(?P<BASE_11>\bgit\s+(checkout\s+(--|-p\b|\S+\s+--|[^-\s]\S*[./])|restore\s+(?!--staged)"
    r"|stash\b(?!\s+(list|show)\b)|clean\b|reset\s+--(hard|keep|merge)\b)"
    r"|\bgit\s+(rebase|pull|merge)\b[^;&|\n]*--autostash)"
    r"|(?P<BASE_15>\bpkill\b|\bkillall\b)"
    r"|(?P<BASE_14>\bnohup\b|(^|[^&|>])&\s*($|;|\n|\))|\bsetsid\b|\bdisown\b)")
SHARED_RULES = ("BASE_11", "BASE_15", "BASE_14")
SHARED_ADVICE = {
    "BASE-11": (
        "it can discard or hide other people's work on the shared tree. Copy a file to $TEAM_WS/ and back instead of "
        "checkout/restore/stash (a branch switch is `git switch`; `git stash list` / `show` are allowed)."),
    "BASE-14": (
        "it detaches a process from the harness or runs jobs beside the heavy queue. Start the runs one after another, "
        "each through run-heavy.sh, or use the runner's own worker option; run a long command with run_in_background "
        "(through run-heavy.sh) and end your turn. Never nohup, setsid, disown, `&`, or `xargs -P` / `parallel` over "
        "scripts, also inside `bash -c`; quote a URL that holds `&`."),
    "BASE-15": "it stops processes by name or pattern. Stop only your own background task with TaskStop <id>.",
    "BASE-24": (
        "only the leader stages and commits, at commit time. After resolving a conflict, report `DONE merge: <files>` "
        "and the leader stages them."),
}
LOOP_WORD = Re(r"\b(?:while|until|for)\b")
LOOP_STEP = Re(r"do\b|\bdone\b|\bsleep\b")
# only the last newline of a run starts a match: from every one the time grows with the square of the run
WAIT_SLEEP = Re(
    r"(?:(?:^|[;&|(]|\bthen\b|\bdo\b)\s*|\n[^\S\n]*)sleep\s+(?:0*(?:[3-9]\d|[1-9]\d{2,})(?:\.\d+)?s?"
    r"|\d+(?:\.\d+)?[mhd](?:\d+(?:\.\d+)?[smhd])*|inf(?:inity)?)(?=$|[\s;&|)])", 'S')
WAIT_REASON = (
    "ai-dev-team guard (BASE-14, COST-3): a loop with `sleep`, or a `sleep` of 30 s or more, that waits on another "
    "process or a file is not allowed: each poll re-reads the whole context, and a `pgrep -f` loop can match its own "
    "command line and never end. A script that needs a long sleep is written with the Write tool. Run the command "
    "itself through $TEAM_BIN/run-heavy.sh (it applies a timeout) in the foreground, or with run_in_background and "
    "end your turn: you are resumed when it finishes; a shorter sleep repeated call after call is the same poll. "
    "Send no hand-back or report while it runs. The leader waits with one ScheduleWakeup checkpoint.")
AGENT_GIT = Re(
    r"\bgit\s+(switch|checkout\b|branch\s+-[dD]|commit|add|rm\b|mv\b|reset\b|restore\b"
    r"|update-index\b|read-tree\b|write-tree\b|commit-tree\b|update-ref\b)")
# an agent's file move / delete / add: point to plain mv / rm
FILE_GIT = Re(r"git\s+(add|rm|mv)\b")
SHARED_REASON = (
    "ai-dev-team guard ({rule}): denied at `{fragment}` - {advice} Words only searched, listed or stored (a grep "
    "pattern, `command -v` / `which` names, a `for` list, a note heredoc, a python string) are not matched. After "
    "this denial stop that step and report it; never reach the same effect with another command such as `git "
    "update-index` (BASE-34).")
TEAM_WRITE = Re(
    r"(?:>|\btee\b)[^;&|\n>]*(?:\.ai-dev-team|TEAM_WS|TEAM_STATE)"
    r"|\.ai-dev-team[^;&|\n]*&&[^;|\n]*(?:>|\btee\b)")
QUOTED_HEREDOC = Re(r'''<<-?\s*(['\"])(\w+)\1.*?\n\2[ \t]*(\n|$)''', 'S')
SINGLE_QUOTED = Re(r"'[^']*'")
SUBST_REASON = (
    "ai-dev-team guard: this command writes into the team files while the shell still expands a backtick in it, so "
    "`...` runs as a command and its output (a whole git diff, for example) lands in the board. Write board, notes "
    "and decisions with the Edit tool, or a heredoc with a quoted delimiter (<<'EOF'); put a time from `date` in a "
    'variable first: t=$(date +%H:%M); then use "$t" outside the quoted text.')
SCRIPT_TARGET = Re(r"(?:>\s*|\btee\s+(?:-a\s+)?)([^\s;&|<>]+\.(?:mjs|cjs|js|ts|py))\b")
BROWSER_SCRIPT = Re(r"playwright|chromium\.launch|webkit\.launch")
SCRIPT_REASON = (
    "ai-dev-team guard (COST-13, qa-verification browser-testing P.1): this task folder already has browser scripts "
    "written in the last 90 minutes. Extend one of them to take a list of flows or states (one browser launch, one "
    "result line per flow) and run it with arguments, instead of writing a new script and launching a browser per "
    "check.")
STAGE_ALL = Re(
    r"\bgit\s+add\b[^;&|\n]*?\s(-[a-zA-Z]*[Au][a-zA-Z]*\b|--all\b|--update\b|\.(?=\s|$)"
    r'''|['\"]?:(?:/|\(top\))['\"]?(?=\s|$))''')
COMMIT_ALL = Re(r"\bgit\s+commit\b[^;&|\n]*?\s(-[a-zA-Z]*a[a-zA-Z]*\b|--all\b)")
QUOTE = Re(r"['\"]")
IN_DOUBLE_QUOTES = Re(r'(?:[^"\\]|\\.)*')
STAGE_LIST = Re(r"\bgit\s+add\b[^;&|\n]*--pathspec-from-file|\bxargs\b[^|;&\n]*\bgit\s+add\b")
GIT_GLOBAL = Re(
    r"\bgit((?:\s+(?:-C\s+\S+|-c\s+\S+|--git-dir(?:=|\s+)\S+|--work-tree(?:=|\s+)\S+|--no-pager|-P"
    r"|--literal-pathspecs))+)(?=\s)")
GIT_C_DIR = Re(r"-C\s+(\S+)")
STAGE_STATUS = Re(
    r"\bgit\s+(status|diff\s+--name-only|ls-files)\b.*(\bgit\s+add\s+[^\n]*--pathspec-from-file"
    r"|\|\s*(xargs\s+)?git\s+add\b)", 'S')
GIT_ADD_ARGS = Re(r"\bgit\s+add\s+([^;&|\n]+)")
GLOB_ARG = Re(r"[*?]")


def plugin_root():
    path = rt.abspath(rt.to_slashes(__file__))
    for _ in range(4):
        path = dirname(path)
    return path


def team_bin():
    return plugin_root() + "/skills/project-profiling/references"


def reason():
    return (
        "ai-dev-team leader guard: during a dev-team run the leader does not change project files (dev-team SKILL, "
        "first paragraph). Make it a board task for a developer, or a one-line text fix with Edit on a .md file. "
        "Files under .ai-dev-team/ and .claude/ stay writable. Only the user turns this off (`leader_guard: off` in "
        ".ai-dev-team/local.md), or allows direct edits for this session by asking for a hotfix (a prompt with the "
        "word `hotfix`; `hotfix off` ends it) - tell the user, never write the marker yourself. Installed plugin: "
        "TEAM_BIN={} - use it in every brief; if the board notes hold another TEAM_BIN, load the dev-team skill again "
        "(Phase 0 step 4) instead of searching the disk.").format(team_bin())


# ---------------------------------------------------------------------------------------------------------------
# input access


def tool_input(data):
    return data.get("tool_input") or {}


def command_of(data):
    return str_or(tool_input(data).get("command"), "")


def edited_path(data):
    ti = tool_input(data)
    return ti.get("file_path") or ti.get("notebook_path")


def cwd_or(data, default=""):
    return str_or(data.get("cwd"), default)


# ---------------------------------------------------------------------------------------------------------------
# the run root and project files


def find_root(start):
    path = rt.abspath(start)
    while not os.path.isfile(rt.join(path, ".ai-dev-team/workspace/02_tasks.md")):
        parent = dirname(path)
        if parent == path:
            return None
        path = parent
    return path


ABS_PATH = Re(r'''(?<![\w.])(/[^\s'\"`;&|()<>]+)''')


def find_run_root(data):
    """The run's root from the session directory, else from the paths the call names.

    A session whose start directory was renamed or moved keeps the old path as its directory,
    so the paths in the call are the only link to the workspace.
    """
    root = find_root(cwd_or(data))
    if root:
        return root
    ti = tool_input(data)
    for path in [str_or(ti.get("file_path"), "")] + ABS_PATH.findall(str_or(ti.get("command"), "")):
        if rt.isabs(path):
            while path and not os.path.isdir(path):
                # its own parent: a drive that is not there, or slashes past the longest path
                path = dirname(path) if dirname(path) != path else ""
            root = find_root(path) if path else None
            if root:
                return root
    return None


GUARD_OFF = Re(r"^leader_guard:\s*off\b", 'M')


def guard_off(root):
    """The user's `leader_guard: off` switch in local.md."""
    return bool(GUARD_OFF.search(read_optional(rt.join(root, ".ai-dev-team/local.md")) or ""))


def inside(path, root):
    path = rt.abspath(path)
    return path == root or path.startswith(root + "/")


def git_toplevel(path):
    """The working tree that holds `path` (a `.git` directory or worktree file above it), else None."""
    start = dirname(path)
    while not (os.path.isdir(start) and os.path.exists(rt.join(start, ".git"))):
        parent = dirname(start)
        if parent == start:
            return None
        start = parent
    return start


GITDIR_LINE = Re(r"gitdir:\s*(.+)")


def git_common(tree):
    """The git common directory of a working tree (the main repository's for a linked worktree), else None."""
    dot = rt.join(tree, ".git")
    if os.path.isdir(dot):
        return rt.abspath(dot)
    found = GITDIR_LINE.match((read_optional(dot) or "").strip())
    if not found:
        return None
    gitdir = rt.abspath(rt.join(tree, found[1]))
    common = read_optional(rt.join(gitdir, "commondir"))
    return None if common is None else rt.abspath(rt.join(gitdir, common.strip()))


def run_worktree(tree, root):
    """True for a linked worktree of the run's own repository (its `.git` file points into the root's git dir)."""
    if not tree or tree == root or not os.path.isfile(rt.join(tree, ".git")):
        return False
    common = git_common(root)
    return common is not None and git_common(tree) == common


def project_file(target, root, worktrees_ok=False):
    """True for an absolute path the leader may not change.

    That is one under the run's root, or in a sibling git repository (a run's tasks may change one; its files are
    agent work too), outside `.ai-dev-team/` and `.claude/`. With `worktrees_ok`, a linked worktree of the run's
    repository is open (worktrees.md: the leader prepares it, links a checkout into it and resets its team files).
    """
    if worktrees_ok and run_worktree(git_toplevel(target), root):
        return False
    base = root
    if not inside(target, root):
        base = git_toplevel(target)
        if base is None or inside(target, rt.expanduser("~/.claude")):
            return False
    return not in_team_dirs(target, base)


def in_team_dirs(target, root):
    return rt.relpath(target, root).split("/")[0] in ALLOWED_DIRS


def edit_denied(data, root):
    if data.get("tool_name") not in EDITS + ("NotebookEdit",):
        return False
    target = edited_path(data)
    if not target:
        return False
    target = rt.abspath(rt.join(cwd_or(data, root), str_or(target, "")))
    if not project_file(target, root):
        return False
    if data.get("tool_name") == "Edit" and target.endswith(".md"):
        ti = tool_input(data)
        return len(ti.get("old_string", "")) + len(ti.get("new_string", "")) > 400
    return True


def tool_target(data):
    target = edited_path(data)
    return rt.abspath(rt.join(cwd_or(data), str(target))) if target else None


# ---------------------------------------------------------------------------------------------------------------
# accounts and state files

ACCOUNTS_PATH = Re(r"ai-dev-team[\\/]+accounts(?![\w-])")
# the launcher's variables read as values (a bare name, such as a grep pattern over its scripts, is no read)
ACCOUNTS_ENV = Re(
    r'''(?:\$\{?|\bprintenv\s+|\benviron\b[^\n]{0,8}?[\'"]|\bgetenv\s*\(\s*[\'"]|\benv\.)AI_DEV_TEAM_(?:SWITCH|ROOT'''
    r"|STATE)\b")
# an account's links to the shared Claude folder: plugin scripts (a skill's base directory) and the session's memory
ACCOUNTS_SHARED = Re(r"[\\/]+[A-Za-z0-9][A-Za-z0-9_.-]{0,31}[\\/]+(?:plugins|projects)(?:[\\/]|$)")
# what climbs from a shared link back into the account folder: a `..` path step (a `./...` package pattern is none)
ACCOUNTS_CLIMB = Re(r'''(?:^|(?<=[\s/\\\'"=:;(]))\.\.(?=$|[\s/\\\'";)&|])|\bdirname\b''')
STATE_DIRS = Re(r"\.local[\\/]+state[\\/]+ai-dev-team[\\/]+(?:team|hang-up)(?![\w.-])")

STATE_REASON = (
    "ai-dev-team guard: the session's team switch and hang-up marker are set only by the user's own /ai-dev-team:on, "
    "/ai-dev-team:off, /hangs-up and /iam-back; no tool call may create, change or remove them.")
ACCOUNTS_REASON = (
    "ai-dev-team guard: the account folders (~/.local/state/ai-dev-team/accounts) hold the logins of the user's "
    "Claude accounts; no tool call reads, lists, changes or removes anything there. Accounts are the user's: "
    "/ai-dev-team:account in the session, `ai-dev-team login|list|remove` in a terminal.")
TEAM_OFF_REASON = (
    "ai-dev-team guard: the user turned the team off in this session with /ai-dev-team:off, so the dev-team skill "
    "and the team agents (ai-dev-team:developer, verifier) are not used. Do the work directly, or tell the user "
    "that /ai-dev-team:on brings the team back.")
TEAM_DEFAULT_OFF_REASON = (
    "ai-dev-team guard: the team is off in a session started with plain `claude`, so the dev-team skill and the team "
    "agents (ai-dev-team:developer, verifier) are not used. Do the work directly, or tell the user that "
    "/ai-dev-team:on (or starting the session with the `ai-dev-team` launcher) turns the team on.")
MARKER_REASON = (
    "ai-dev-team guard: the hotfix marker is set only by the user's own prompt (the word `hotfix`); no tool call may "
    "create, change or remove it. Ask the user if a direct edit is needed.")
HOTFIX_NOTE_ON = (
    "ai-dev-team: the user asked for a hotfix. Until the user says `hotfix off` (or types /ai-dev-team:on), the "
    "leader guard lets this session change project files directly, with no board task, agents or watchdog required. "
    "Normal care still applies: keep the change small, run the related tests and verify the fix; when a run is open, "
    "add one line to decisions.md naming the hotfix and its files.")
HOTFIX_NOTE_OFF = "ai-dev-team: hotfix ended; the leader guard applies again for this session."


def joined_fields(ti, *keys):
    return " ".join(str(ti.get(key) or "") for key in keys)


def accounts_touched(data):
    ti = data.get("tool_input")
    if not isinstance(ti, dict):
        return False
    text = joined_fields(ti, "command", "file_path", "notebook_path", "path", "pattern")
    if ACCOUNTS_ENV.search(text):
        return True
    found = list(ACCOUNTS_PATH.finditer(text))
    return bool(found) and (
        bool(ACCOUNTS_CLIMB.search(text)) or not all(ACCOUNTS_SHARED.match(text[m.end():]) for m in found))


# ---------------------------------------------------------------------------------------------------------------
# memory: kept in the project, so a clone on another machine carries it

MISPLACED_MEMORY = Re(r"(?:/\.claude|/ai-dev-team/accounts/[^/]+)/projects/[^/]+/memory(?:/|$)|/\.claude/memory(?:/|$)")
MEMORY_REASON = (
    "ai-dev-team guard: memory is kept in the project's .ai-dev-team/memory/, so the work continues on another "
    "machine from a clone; no other memory folder (outside the project, or .claude/memory/) is written, whatever the "
    "session's own memory instructions say. Write it now, in plain English and with nobody's words quoted, with the "
    "Write or Edit tool to `{path}` (index: `{dir}/MEMORY.md`); no prompt appears there. Do not ask the user for the "
    "other path and do not try it another way, a script included. Committing these files is approved: commit them by "
    "name in the checkout that holds them, on their own when no other commit is due (a team agent leaves that to the "
    "leader and names the file in its report), with no passwords, tokens or other secrets in them. To move old "
    "notes, write them there, point the `@` line of CLAUDE.md at the new index and remove the old copy only inside "
    "the project. Then, with the Read tool only (no command, which would prompt), look at the project's CLAUDE.md, "
    ".gitignore files and .git/info/exclude, and tell the user in one line when the folder is ignored (another "
    "machine will not get it) or no `@` line imports the index (sessions will not load it).")


def memory_dir(data):
    """The memory folder of the session's project and the checkout that holds it (the main one's for a worktree).

    None in the home folder, which is no project. `CLAUDE_PROJECT_DIR` stays put when the session changes folder.
    """
    start = rt.env_path("CLAUDE_PROJECT_DIR")
    start = rt.abspath(start) if start else project_cwd(data)
    root = git_toplevel(rt.join(start, ".")) or start
    common = git_common(root)
    if common and basename(common) == ".git":
        root = dirname(common)
    if root == rt.abspath(rt.expanduser("~")):
        return None
    shown = "<project>" if misplaced_memory(root) else root
    return rt.join(shown, ".ai-dev-team/memory"), root


def real_path(path):
    """`path` with every symlink followed; the part that does not exist yet stays as written. None for a broken link."""
    found = path
    while not os.path.lexists(found):
        parent = dirname(found)
        if parent == found:
            return None
        found = parent
    if not os.path.exists(found):
        return None
    real = rt.to_slashes(os.path.realpath(found))
    rest = path[len(found):].strip("/")
    return rt.join(real, rest) if rest else real


def in_project_memory(target, root):
    """True when `target` really lies in the project's memory folder, with no symlink leading out of the project."""
    if misplaced_memory(root):
        return False
    target, root = real_path(target), real_path(root)
    return target is not None and root is not None and inside(target, rt.join(root, ".ai-dev-team/memory"))


def misplaced_memory(target):
    if MISPLACED_MEMORY.search(target):
        return True
    config = rt.env_path("CLAUDE_CONFIG_DIR")
    if config is None:
        return False
    projects = rt.join(rt.abspath(config), "projects")
    return inside(target, projects) and rt.relpath(target, projects).split("/")[1:2] == ["memory"]


def inline_code_writes(command):
    return bool(
        (PY_INLINE.search(command) or NODE_EVAL.search(command) or PERL_EVAL.search(command))
        and CODE_CHANGES.search(command))


def command_writes(command, cwd, assigned):
    """The files a Bash command writes, each under the `cd`s in force and with the variables of `assigned` filled in."""
    out = []
    for folders, raw in shell.placed_write_targets(command, [], 0):
        if raw:
            at = cwd
            for step in [*folders, raw]:
                at = rt.join(at, rt.expanduser(fill_vars(step, assigned)))
            out.append(rt.abspath(at) if cwd else at)
    return out


def memory_denied(data):
    """The deny text for a call that writes memory anywhere but the project's memory folder, else None."""
    cwd = project_cwd(data)
    targets = []
    tool = data.get("tool_name")
    if tool == "Bash":
        command = command_of(data)
        assigned = assignments(command)
        code_writes = inline_code_writes(command)
        for folders, raw in shell.placed_write_targets(command, [], 0):
            if raw or code_writes:
                at = cwd
                for step in [*folders, raw]:
                    at = rt.join(at, rt.expand(fill_vars(step, assigned)))
                targets.append(rt.abspath(at))
        if code_writes:
            targets += [rt.abspath(rt.expand(path)) for path in CODE_PATH.findall(command)]
    elif tool in EDITS + ("NotebookEdit",):
        targets = [target for target in [tool_target(data)] if target]
    for target in targets:
        if not misplaced_memory(target):
            continue
        place = memory_dir(data)
        if place is None or guard_off(place[1]):
            return None
        folder, root = place
        if in_project_memory(target, root):
            continue
        name = basename(target)
        path = rt.join(folder, name if name.endswith(".md") else "<name>.md")
        return MEMORY_REASON.format(path=path, dir=folder)
    return None


def memory_allowed(data):
    """True for an edit of a Markdown file in the project's memory folder, which needs no permission prompt."""
    if data.get("tool_name") not in EDITS:
        return False
    target, place = tool_target(data), memory_dir(data)
    if target is None or place is None:
        return False
    return target.endswith(".md") and not guard_off(place[1]) and in_project_memory(target, place[1])


def marker_touched(data):
    """A tool call that names the hotfix marker: only the user's prompt may set or clear it."""
    return HOTFIX_PREFIX in joined_fields(tool_input(data), "command", "file_path", "notebook_path")


def hangup_marker_touched(data):
    # malformed input is judged by the rules below
    ti = data.get("tool_input")
    if not isinstance(ti, dict):
        return False
    text = joined_fields(ti, "command", "file_path", "notebook_path")
    return HANGUP_PREFIX in text or TEAM_PREFIX in text or bool(STATE_DIRS.search(text))


# ---------------------------------------------------------------------------------------------------------------
# COST-16: an agent past its context limit

CONTEXT_REASON = (
    "ai-dev-team guard (COST-16): your context is {k}k tokens, past ~{limit}k, and the session soon is compacted into "
    "a summary, or stops where automatic compaction is off. Start no new command or step: finish only an edit "
    "you are in the middle of and write your notes or report file in full now (done, left with the next step first, "
    "failing; in task notes as the `## Hand-over` section, replaced, its "
    "time and round first; and `unverified: tree not compiled since <step>` when it applies). Background commands that "
    "end by themselves (tests, builds, queued ones too) run to their end: do not stop them. End the turn "
    "while they run (each end is announced), read each result once from its summary lines and add it to the notes. "
    "When none of these is left, stop your servers, watchers and emulators (COST-5) and end with "
    "`HANDOVER T<id>` and the notes path as your final message; the leader briefs a fresh agent from the notes. A "
    "developer outside a fix round whose finished part is proven and leaves the tree green returns `SPLIT T<id>` "
    "instead, with each part left and its files. Only this call was refused; the next ones go through, also after a "
    "compaction; a `TaskStop` is refused once per task, then passes.")
CONTEXT_WORKFLOW_REASON = (
    "ai-dev-team guard (COST-16): your context is {k}k tokens, past ~{limit}k, and the session soon is compacted into "
    "a summary, or stops where automatic compaction is off. Read nothing more and stop no test run or build of "
    "yours that still runs, only servers, watchers and emulators (COST-5): return your structured answer now, with "
    "what you verified so far. Name what you were asked to review and did not get to (files, a part of the dimension, "
    "a result that is still missing) in its "
    "`notReviewed` field, or in the answer's text when it has none; a verdict you could not reach is `uncertain`. "
    "Another agent takes the rest from that answer, so write no notes file and no hand-over message. "
    "Only this call was refused; the next ones go through; a `TaskStop` is refused once per task, then passes.")


def context_nudge(data):
    """COST-16: the first call of a team agent past its hand-over point is refused once, so it writes its notes and
    hands over; one that Claude Code compacts after that works on.

    An agent of a Workflow run returns what it has. A write into the team files (the notes themselves) passes.
    Returns the deny text, or None.
    """
    ti = data.get("tool_input")
    path = ti.get("file_path") if isinstance(ti, dict) else None
    if data.get("tool_name") in EDITS and "/.ai-dev-team/" in str(path or ""):
        return None
    marker = rt.join(rt.gettempdir(), "%s%s-%s" % (CONTEXT_PREFIX, session(data), data.get("agent_id")))
    if os.path.exists(marker):
        return None
    past = agent_past_limit(data)
    if past is None:
        return None
    try:
        rt.write_text(marker, "")
    except Fail:
        return None
    reason = CONTEXT_WORKFLOW_REASON if in_workflow_run(data) else CONTEXT_REASON
    return reason.format(k=past[0] // 1000, limit=past[1] // 1000)


STOP_REASON = (
    "ai-dev-team guard (COST-16): this stops a background command of yours that may still run or wait in the queue: "
    "`{command}`. Past the hand-over point you start nothing new, but what you started runs to its end: stopped, its "
    "work is lost and the next agent runs it again. {then} Stop it only when it does not end "
    "by itself (a server, watcher, emulator or browser: COST-5), hangs, its result no longer counts because the code "
    "has changed, or the leader or user told you to stop: make the same call again then, it passes. "
    "Refused once per task.")
STOP_THEN = (
    "Write your notes, end the turn (its end is announced), read its result once, then hand over.",
    "Return your answer now and name the missing result in `notReviewed`.")


def background_command(log, task):
    """The Bash command an agent started as the background task `task`, or None."""
    call, key = None, task.encode("utf-8")
    for raw in reversed(rt.read_bytes(log).splitlines()):
        if call is None:
            if b'"backgroundTaskId"' not in raw or key not in raw:
                continue
            entry = rt.loads_bytes(raw)
            if rt.or_dict(entry.get("toolUseResult")).get("backgroundTaskId") == task:
                call = entry["message"]["content"][0]["tool_use_id"]
        elif b'"tool_use"' in raw and call.encode("utf-8") in raw:
            for block in rt.loads_bytes(raw)["message"]["content"]:
                if block.get("id") == call:
                    return block["input"]["command"] if block.get("name") == "Bash" else None
    return None


def stop_denial(data):
    """COST-16: past its hand-over point an agent's stop of a background command is refused once per task."""
    given = tool_input(data)
    task = given.get("task_id") or given.get("shell_id")
    if not task or agent_past_limit(data) is None:
        return None
    command = background_command(agent_log(data), task)
    if not command:
        return None
    name = "".join(c for c in task if c.isalnum())
    marker = rt.join(rt.gettempdir(), "%s%s-%s-stop-%s" % (CONTEXT_PREFIX, session(data), data.get("agent_id"), name))
    if os.path.exists(marker):
        return None
    rt.write_text(marker, "")  # raises where it cannot: a refusal without a record would come back for good
    command = " ".join(command.split()).replace("`", "'")[:160]
    return STOP_REASON.format(command=command, then=STOP_THEN[in_workflow_run(data)])


START_REASON = (
    "ai-dev-team leader guard (COST-16, dev-team `references/hand-off.md` §2): your context grew {k}k tokens since the "
    "dev-team skill loaded, past ~{limit}k, and this session has briefed no agent yet. Denied at: `{call}`. Brief the "
    "next row now from what you have: the brief names the file and heading of whatever is still unread, and the agent "
    "reads it. Without the next row at hand: `\"{bin}/rule-checks.sh\" light-start \"{root}\"`. When the work is "
    "planning, profiling or research, go on. Only this call was refused, once per session; the next ones go through.")
# what a message that only asks to go on with the run is made of, a typed command with its tags included
GO_ON = frozenset(
    "command message name args ai dev team on continue resume go keep going hangs up please the run work next "
    "tiếp tục làm đi chạy nhé".split())
OWN_ROUTE_FILE = Re(
    r"(?:plan-phases|request-research)\.md|(?:spec-writing|technical-design)/|project-profiling/SKILL\.md")
OWN_ROUTE_WRITE = Re(r"(?:^|/)(?:0[12]_(?!tasks)[\w.-]+|project-profile)\.md$")
OWN_ROUTE_SHELL = Re(r">\s*[\"']?[^\s\"']*(?:0[12]_(?!tasks)[\w.-]+|project-profile)\.md")
# the items of a `resume:` note (hand-off.md §1): only the first two kinds tell the next step
NOTE_ITEM = Re(
    r"(?:-\s+)?(?:\d\d:\d\d\s+)?\W*(?:(resume|run)|each open task|only in this context|where to look)\b[^:\n]{0,40}:", "I")
SENTENCE = Re(r"[.;](?=\s|$)|\n")
# what a sentence tells to do stands at the start of a part of it, these words before it aside
PART = Re(
    r"(?:^|,|:\s|\s[-\u2013\u2014]+\s|\bthen\b)[\W_]*(?:(?:please|now|next|first|and|so|start|continue|resume|go|on"
    r"|with|to|you|can|may|should|do)\b[\W_]*)*", "I")
NOT_NEXT = r"(?![^,]*\b(?:is|are|was|done|finished|passed|approved|over|ended|closed|complete|waits?|stays?|later|after)\b)"
NOT_ITS_PART = r"(?!\s+(?:review|gate|row|check))"
PLANS = Re(
    rf"(?:phase [1-3]|(?:finish )?planning|profile (?:the|this|its)|(?:the )?technical design(?: of| for|$))\b{NOT_NEXT}"
    rf"|plan (?:the|a|an|its|this|that|next)\b|plan t\d+\w*\b{NOT_ITS_PART}{NOT_NEXT}"
    rf"|research\b{NOT_NEXT}\s+(?!(?:agents?|notes?|reports?|results?|findings?|files?|tasks?|rows?)\b)\w"
    rf"|update (?:the|its|this|that) (?:plan|spec)\b(?!'){NOT_ITS_PART}"
    r"|(?:write|finish|revise|draft|redo) (?:(?:the|a|an|its|this|that|new|next) )*(?!test |check |e2e )(?:[\w'-]+ )?"
    rf"(?:plan|spec)\b{NOT_ITS_PART}", "I")
OWN_ROUTE_TOOLS = ("WebSearch", "WebFetch", "AskUserQuestion", "EnterPlanMode",
                   "Agent", "Task", "Workflow", "SendMessage")


def told_to(pattern, sentence):
    """Whether a sentence tells its reader to do what the pattern names; one that only mentions it does not."""
    return any(pattern.match(sentence, part.end()) for part in PART.finditer(sentence))


def leaves_light_start(name, given):
    """Whether a leader's call starts an agent or belongs to a route on which the leader reads a lot itself: planning,
    profiling, research."""
    given = rt.or_dict(given)
    path, command = str(given.get("file_path") or given.get("path") or ""), str(given.get("command") or "")
    if name == "Skill":
        return str(given.get("skill") or "") not in LOAD_SKILLS
    return bool(
        name in OWN_ROUTE_TOOLS or OWN_ROUTE_FILE.search(path) or OWN_ROUTE_FILE.search(command)
        or name in EDITS and OWN_ROUTE_WRITE.search(path) or OWN_ROUTE_SHELL.search(command))


def row_to_brief(root):
    """Whether the board has a plainly open row that waits for nobody."""
    from ..snippets.board import HOLD, board_rows, text_lines
    lines = text_lines(read_optional(rt.join(root, BOARD)) or "")
    return any(
        row.status is not None and row.doubt() is None and not row.finished()
        and not HOLD.search(lines[row.line]) and not HELD.search(lines[row.line]) for row in board_rows(lines).rows)


def plans_next(root):
    """Whether the newest `resume:` note hands over planning, which no call of this session shows yet."""
    from ..snippets.start import read_board as read_start
    found = read_start(rt.join(root, BOARD))
    step, told = False, []
    for line in found.resume if found else ():
        item = NOTE_ITEM.match(line)
        step = bool(item[1]) if item else step
        told += SENTENCE.split(line) if step else []
    return any(told_to(PLANS, sentence) for sentence in told)


def writes_file(command):
    """Whether a command writes a file, or cannot be read."""
    targets, unread = shell.bash_write_targets(command, 0, True)
    return unread or any(target != "/dev/null" for target in targets)


def start_nudge(data, root):
    """COST-16: a leader that goes on with a run and has read past `compact.START_ROOM` since the skill loaded without
    briefing an agent is refused one reading call, once per session. Returns the deny text, or None."""
    tool, given = data.get("tool_name"), tool_input(data)
    command = command_of(data) if tool == "Bash" else ""
    marker = rt.join(rt.gettempdir(), "%s%s-start" % (CONTEXT_PREFIX, session(data)))
    if tool not in ("Read", "Grep", "Glob", "Bash") or os.path.exists(marker):
        return None
    if tool == "Bash" and (not shell.reads_only(command) or writes_file(command)) or not row_to_brief(root):
        return None
    transcript = str_or(data.get("transcript_path"), "")
    before, calls = start_of_run(transcript)
    size = last_turn(transcript)[0]
    if before is None or size - before < compact.START_ROOM or past_limit(data, transcript):
        return None
    try:
        # made by one call only: those of one message run side by side, and what this session did so far stays done
        with open(marker, "x", encoding="utf-8"):
            pass
    except OSError:
        return None
    asked = user_messages(transcript)
    try:
        refused = b"briefed no agent yet" in rt.read_bytes(transcript)  # a marker can be lost with the temp folder
    except Fail:
        return None
    if (leaves_light_start(tool, given)
            or any(leaves_light_start(call.get("name"), call.get("input")) for call in calls)
            or refused or plans_next(root) or asked is None or not GO_ON.issuperset(asked.split())):
        return None
    shown = command or str(given.get("file_path") or given.get("path") or given.get("pattern") or tool)
    return START_REASON.format(
        k=(size - before) // 1000, limit=compact.START_ROOM // 1000, bin=team_bin(), root=root,
        call=" ".join(shown.replace("`", "'").split())[:120])


# ---------------------------------------------------------------------------------------------------------------
# shared tree


def strip_git_globals(command):
    """`git -C dir add …` must match the same rules as `git add …`; returns the command and the last -C dir."""
    cdir = None
    for found in GIT_GLOBAL.finditer(command):
        dirs = GIT_C_DIR.findall(found[1])
        if dirs:
            cdir = dirs[-1].strip("'\"")
    return GIT_GLOBAL.sub("git", command), cdir


def shared_tree_match(data, agent):
    """(rule, fragment) of the first shared-tree pattern the command matches once its data text is dropped."""
    command = shell.strip_data(strip_git_globals(command_of(data))[0])
    found = SHARED_TREE.search(command)
    if found:
        rule = next((name for name in SHARED_RULES if found[name] is not None), "BASE_11").replace("_", "-")
        if found[0].rstrip(" \t\n;)").endswith("&"):
            line = command[:found.start() + found[0].rindex("&") + 1].rpartition("\n")[2]
            return rule, line[-60:].strip()
        end = found.end()
        while end < len(command) and command[end] not in " \t\n;&|)":
            end += 1
        return rule, command[found.start():end].strip(" \t\n;)")
    try:
        jobs = shell.side_by_side(shell.code_heredocs(command))
    except Fail:
        jobs = None
    if jobs:
        return "BASE-14", jobs
    found = AGENT_GIT.search(command) if agent else None
    return ("BASE-24", found[0]) if found else None


def waits_in_loop(command):
    """Whether a `while`, `until` or `for` loop holds a `sleep` between its `do` and the next `done`."""
    looping = False
    read = 0  # before it no loop word of the current command stands
    split = 0  # before it every `;` and newline is taken into account
    for step in LOOP_STEP.finditer(command):
        if step[0] == "sleep":
            if looping:
                return True
        elif step[0] == "done":
            looping = False
        elif not looping:
            end = step.start()
            while end > read and command[end - 1].isspace():
                end -= 1
            if end > read and command[end - 1] == ";":
                end -= 1
            read = max(read, command.rfind(";", split, end) + 1, command.rfind("\n", split, end) + 1)
            split = end
            word = LOOP_WORD.search(command, read, end)
            looping = bool(word) and word.end() < step.start()  # `fordo` is a word of its own
            read = word.start() if looping else end
    return False


def empty_quotes(command):
    """`command` with every quoted text emptied; a quote that never closes stays."""
    out = []
    kept = at = unclosed = 0
    while True:
        quote = QUOTE.search(command, at)
        if not quote:
            return "".join(out) + command[kept:]
        start = quote.start()
        end = -1
        if quote[0] == "'":
            end = command.find("'", start + 1)
        elif start >= unclosed:
            end = IN_DOUBLE_QUOTES.match(command, start + 1).end()
            if command[end:end + 1] != '"':
                # nor does any `"` up to there close: it is an escaped one of this text
                unclosed, end = end, -1
        at = start + 1
        if end >= 0:
            out += command[kept:start], "''"
            kept = at = end + 1


def shared_tree_denied(data, agent):
    return shared_tree_match(data, agent) is not None


def shared_reason(found):
    rule, fragment = found
    advice = SHARED_ADVICE[rule]
    if rule == "BASE-24" and FILE_GIT.match(fragment):
        advice += " To move, delete or add files, use plain mv/rm with an explicit file list (BASE-11)."
    return SHARED_REASON.format(rule=rule, fragment=fragment.replace("`", "'"), advice=advice)


def stage_denied(data, root):
    """Leader `git add` of everything or of a folder: only a task's own files are staged (BASE-7)."""
    command, cdir = strip_git_globals(command_of(data))
    if STAGE_ALL.search(command) or STAGE_STATUS.search(command) or STAGE_LIST.search(command):
        return True
    if COMMIT_ALL.search(empty_quotes(command)):
        return True  # `git commit -a` / `-am` stages every tracked change
    base = cwd_or(data, root)
    if cdir is not None:
        base = rt.join(base, cdir)
    for args in GIT_ADD_ARGS.findall(command):
        for arg in args.split():
            if arg.startswith(("-", "$(")):
                continue
            literal = rt.join(base, arg.strip("'\""))
            if GLOB_ARG.search(arg) or ("[" in arg and not os.path.exists(literal)):
                return True  # a glob (shell or git pathspec) picks up other tasks' files; `app/[id]/x` is a path
            path = rt.join(base, arg)
            rel = rt.relpath(rt.abspath(path), root)
            if os.path.isdir(path) and (rel.startswith("..") or rel.split("/")[0] not in ALLOWED_DIRS):
                return True
    return False


STAGE_REASON = (
    "ai-dev-team leader guard: stage only the task's own files by name (BASE-7), never `git add -A`, `git add .`, "
    "`-u` / `--update`, `:/`, a glob, `git commit -a` / `-am`, a whole folder, the whole `git status` list, a "
    "`--pathspec-from-file` list or `xargs git add` (also through `git -C <dir>` or a list built in an earlier "
    "call); other tasks' unreviewed changes would ride along. Stage named files, or `git add -- "
    "$($TEAM_BIN/rule-checks.sh task-diff <id> --name-only)`. Reaching a denied effect another way counts as "
    "resending the denied call (BASE-34).")

MERGE_STEP = Re(r"\bgit\s+merge(?![-\w])(?!\s+--(?:abort|quit|continue)\b)")
CHAINED_MERGE_REASON = (
    "ai-dev-team leader guard: one `git merge` per command (verdict gate item 32). Merge the main branch into the "
    "worktree first, check it exited clean (`git -C <worktree> diff --name-only --diff-filter=U` empty, merge check "
    "green), and only then merge the branch into the main branch in a separate call; a conflict in the worktree goes "
    "to a developer who removes the markers.")


def chained_merge_denied(data):
    """Two merges in one leader command: the merge into the main branch would run before the worktree
    merge was checked."""
    return len(MERGE_STEP.findall(shell.strip_data(strip_git_globals(command_of(data))[0]))) > 1


LEADER_CD = Re(r"(?:^|&&|\|\||;|\n|\{|\b(?:then|else|do)\b)[^\S\n]*cd(?:\s|$)")
SUBSHELL = Re(r"\([^()]*\)")
CD_REASON = (
    "ai-dev-team leader guard: the leader never `cd`s — its shell keeps the directory between calls and the user's "
    "`!` commands run in it. Use absolute paths, `git -C <dir>`, a tool's own directory flag, or a subshell `( cd "
    "<dir> && … )`.")


def cd_denied(data):
    """A leader `cd` outside a subshell changes the directory the user's commands run in."""
    # a heredoc body, quoted text and a `( … )` / `$( … )` body run in another shell or never run: dropped first
    command = empty_quotes(shell.ANY_HEREDOC.sub("", command_of(data)))
    dropped = None
    while dropped != command:
        dropped, command = command, SUBSHELL.sub(" ", command)
    return bool(LEADER_CD.search(command))


def bash_denied(data, root):
    """What in a leader shell command changes a project file, or ''.

    Each write target is judged on its own (a redirect, tee, cp / mv / install, dd, truncate, an in-place sed / perl),
    plus `git apply` / restore and an inline python write. A target the shell computes (`$(…)`) counts as a project
    file; one behind an unknown variable is left alone.
    """
    command = command_of(data)
    found = GIT_WRITES.search(shell.strip_data(strip_git_globals(command)[0]))
    if found:
        return found[0]
    if shell.py_write_denied(command):
        return "an inline python write"
    targets, unread = shell.bash_write_targets(command, 0, False)
    found = IN_PLACE.search(command) if unread else None
    if found:
        return found[0]
    cwd = cwd_or(data, root)
    for raw in targets:
        target = rt.expand(raw)
        if "__SUBST__" in target:
            return "a write to a path built by $(…)"
        if target and "$" not in target and project_file(rt.abspath(rt.join(cwd, target)), root, True):
            return "a write to " + raw
    return ""


def retype_denied(data):
    """Agent edits that re-type text through a python heredoc (COST-8)."""
    command = command_of(data)
    return bool(PY_HEREDOC.search(command) and PY_WRITES.search(command) and PY_RETYPE.search(command))


WRITE_REASON = (
    "ai-dev-team guard (COST-8): an inline node or python script that writes project files, or `sed -i` over several "
    "files, is not allowed. Use the Edit tool (all changes to one file in one pass), `perl -pi -e` for one "
    "substitution across many files, or `git apply` with a unified diff; `sed -i` on one file stays allowed; a "
    "script only for real logic, saved as a file under $TEAM_WS. Inline scripts may write only under .ai-dev-team/, "
    "$TEAM_WS, $TEAM_STATE or /tmp/.")


def inline_write_denied(data):
    """Agent edits through inline node / python scripts or a fanned-out `sed -i` (COST-8)."""
    command = command_of(data)
    if NODE_EVAL.search(command) and shell.NODE_WRITES.search(command):
        return True
    return shell.py_write_denied(command) or shell.sed_fanout_denied(command)


def substitution_denied(data):
    """A shell write into the team files that still expands a backtick (board pasted with command output)."""
    command = command_of(data)
    if "`" not in command or not TEAM_WRITE.search(command):
        return False
    return "`" in SINGLE_QUOTED.sub("", QUOTED_HEREDOC.sub("", command))


LEAD_CD = Re(r"\s*cd\s+([^\s;&|]+)\s*(&&|;)")
SCRIPT_EXTS = (".mjs", ".cjs", ".js", ".ts", ".py")


def extra_script_denied(data):
    """An agent writing yet another browser script into a task's qa-artifacts folder."""
    cwd = cwd_or(data)
    if data.get("tool_name") == "Write":
        ti = tool_input(data)
        target, body = str_or(ti.get("file_path"), ""), str_or(ti.get("content"), "")
    else:
        body = command_of(data)
        found = SCRIPT_TARGET.search(body)
        if not found:
            return False
        target = found[1]
        lead = LEAD_CD.match(body)
        if lead:
            cwd = rt.join(cwd, rt.expanduser(lead[1]))
    if not target.endswith(SCRIPT_EXTS) or not BROWSER_SCRIPT.search(body):
        return False
    target = rt.abspath(rt.join(cwd, rt.expanduser(target)))
    folder = dirname(target)
    if "qa-artifacts" not in folder.split("/") or os.path.exists(target):
        return False
    recent = 0
    now = rt.now()
    for name in rt.listdir(folder):
        path = rt.join(folder, name)
        if name.endswith(SCRIPT_EXTS) and now - rt.getmtime(path) <= 5400:
            recent += bool(BROWSER_SCRIPT.search(rt.read_text_ignore(path)[:20000]))
    return recent >= 2


RAW_TAB_REASON = (
    "ai-dev-team guard (COST-5, qa-verification browser-testing A.3): `{call}` opens a tab in the team Chrome's own "
    "profile, which stays open when the script dies. Open it with openTab from $TEAM_BIN/team-tab.mjs (`const tab = "
    "await openTab(browser, size)`, then tab.page and tab.resize: one tab for all flows and sizes); for another "
    "role, seeded storage or offline checks use a context of the script's own (browser.newContext(), or openCopy "
    "with the sign-in), under a name no line gives to contexts()[0].")
CD_INTO = Re(r'''(?:^|[;&|(\n])[^\S\n]*cd\s+("[^"]*"|'[^']*'|[^\s;&|)]+)''')
TEAM_VAR = Re(r"\$\{?TEAM_(WS|STATE)\b[^}/]*\}?")

USER_CHROME_REASON = (
    "ai-dev-team guard (BASE-29, qa-verification browser-testing §1 U): `{start}` {why}, so the user's own Chrome "
    "gets a new tab, and they lose the focus, on every run. Start one server for the whole task, directly as your "
    "background task (run_in_background): `playwright-mcp --extension --browser extension://chrome/Default "
    "--session-name \"<task>\" --port <free port> --shared-browser-context`. Each script is then only a client of "
    "http://localhost:<port>/mcp and goes on in the same tab; at the end close that tab and stop the server with "
    "TaskStop.")
WRITTEN_SCRIPT = Re(r"(?:>\s*|\btee\s+(?:-a\s+)?)([^\s;&|<>]+\.(?:mjs|cjs|js|ts|py|sh|bash))\b")

INLINE_JS, INLINE_PY = "-.js", "-.py"
JS_WORD = Re(r"(?<![\w.-])(?:node|bun|deno|tsx|ts-node)(?![\w./-])")
PY_WORD = Re(r"(?<![\w.-])python[\d.]*(?![\w./-])")
JS_CODE = Re(
    r'''(?<![\w.-])(?:(?:node|bun|tsx|ts-node)\s[^\n;&|]{0,300}?-(?:e|p|pe|-eval|-print)[\s=]+|deno\s+eval\s+)'''
    r'''('[^']*'|"(?:\\.|[^"\\])*")''')
PY_CODE = Re(r'''(?<![\w.-])python[\d.]*\s[^\n;&|]{0,300}?-[A-Za-z]*c\s*('[^']*'|"(?:\\.|[^"\\])*")''')


def heredoc_scripts(data, root, command):
    """(file, text now, text after the call) of each script a heredoc of the command writes or feeds to an
    interpreter; the file is INLINE_JS or INLINE_PY for one it feeds."""
    assigned = assignments(shell.code_heredocs(command))

    def path(raw, base):
        filled = fill_vars(raw.strip("\"'"), assigned)
        team = TEAM_VAR.sub(lambda m: root + "/.ai-dev-team" + ("/workspace" if m[1] == "WS" else ""), filled)
        full = rt.expand(team)
        # a folder only the shell knows stays as written
        return full if full.startswith("$") else rt.abspath(rt.join(base, full))

    for m in shell.SUBST_HEREDOC.finditer(command):
        before = command[:m.start()]
        head = before.rpartition("\n")[2] + " " + (m[4] or "")
        body = m[5] or ""
        script = WRITTEN_SCRIPT.search(head)
        if not script:
            if JS_WORD.search(head):
                yield INLINE_JS, "", body
            elif PY_WORD.search(head):
                yield INLINE_PY, "", body
            continue
        base = cwd_or(data, root)
        folders = CD_INTO.findall(shell.code_heredocs(before))
        if folders:
            base = path(folders[-1], base)
        target = path(script[1], base)
        current = current_text(target)
        adds = ">>" in head or " -a " in head
        yield target, current, current + "\n" + body if adds else body


def new_scripts(data, root, exts):
    """(file, text now, text after the call) of each script the call writes outside the project's own files or hands
    an interpreter inline (INLINE_JS, INLINE_PY)."""
    written = []
    if data.get("tool_name") == "Bash":
        command = command_of(data)
        for name, codes in ((INLINE_JS, JS_CODE), (INLINE_PY, PY_CODE)):
            for text in codes.findall(command):
                if text.startswith('"'):
                    text = text.replace('\\"', '"')
                written.append((name, "", text[1:-1]))
        written += heredoc_scripts(data, root, command)
    else:
        target = tool_target(data)
        if target:
            current = current_text(target)
            written.append((target, current, edited_text(data, current)))
    for target, current, text in written:
        if target in (INLINE_JS, INLINE_PY) or (
                target.endswith(exts) and (target.startswith("$") or not project_file(target, root))):
            yield target, current, text


def newly_found(read, current, text):
    """What `read` finds in `text` beyond the number it finds in `current`: one that is new, or None."""
    new = read(text)
    old = read(current) if new else []
    return next((found for found in new if found not in old), new[-1]) if len(new) > len(old) else None


def raw_tab(data, root):
    """The first tab a script would newly open in the team Chrome's profile without openTab, else None."""
    from . import tabs
    if data.get("tool_name") == "Bash" and "newPage" not in command_of(data):
        return None
    for target, current, text in new_scripts(data, root, SCRIPT_EXTS):
        found = newly_found(tabs.raw_tabs, current, text) if target != INLINE_PY else None
        if found:
            return found
    return None


def user_chrome_start(data, root):
    """(start, what is wrong with it) of a server on the user's own Chrome that a script or call would have for
    itself, else None."""
    from . import drivers
    if data.get("tool_name") == "Bash":
        command = command_of(data)
        if not drivers.SERVER_NAME.search(command):
            return None
        for start, shared in drivers.shell_starts(command):
            if not shared:
                return start, "runs without `--port` and `--shared-browser-context`"
    for target, current, text in new_scripts(data, root, SCRIPT_EXTS + (".sh", ".bash")):
        found = newly_found(lambda code: drivers.starts_in(target, code), current, text)
        if found:
            return found, "is started by a script"
    return None


VERIFIER_WRITE_REASON = (
    "ai-dev-team guard (BASE-50): a verifier adds, edits or removes no project file while a developer, or a "
    "reviewer of an older run, works on the tree ({others}). Put the harness under $TEAM_WS/qa-artifacts/<task>/, run "
    "a check that needs code inside the project after the review verdict or in your own copy of the tree, and hand a "
    "test worth keeping to the leader as a proposed file in your report.")

SUBAGENT_REASON = (
    "ai-dev-team guard (BASE-18): a team agent starts no agents of its own (Agent, Workflow): only the leader "
    "spawns, so heavy slots, context and hand-backs stay counted. Do the work yourself one part after another, or "
    "report to the leader which parts could run in parallel and stop there.")


def verifier_write_denied(data, root):
    """The other agents' types when a verifier edits a project file while a developer, or a reviewer of an older run,
    runs."""
    if role(data.get("agent_type")) not in ("verifier", "qc"):
        return None
    target = edited_path(data)
    if not target:
        return None
    target = rt.abspath(rt.join(cwd_or(data, root), str_or(target, "")))
    if not inside(target, root) or in_team_dirs(target, root):
        return None
    # An agent's hook input may carry the leader's transcript or the agent's own one under `<leader>/subagents/`.
    transcript = str(data.get("transcript_path") or "").split("/subagents/")[0]
    if not transcript.endswith(".jsonl"):
        transcript += ".jsonl"
    kinds = {str(agent.meta.get("agentType") or "") for agent in running_agents(transcript)}
    return ", ".join(sorted(kind for kind in kinds if role(kind) in ("developer", "reviewer"))) or None


# ---------------------------------------------------------------------------------------------------------------
# BASE-6 and E2E-7: what an edit adds

COMMENT_LINE = Re(
    r"^\s*(//|#(?![!\[{]|include\b|define\b|if|endif|else|pragma\b)|/\*|\*\s|--|<!--)"
    r"|\s(//|#|--)\s")
PROSE_EXT = (
    ".md", ".mdx", ".txt", ".rst", ".json", ".lock", ".csv", ".svg", ".snap", ".golden", ".log", ".patch", ".diff")
HISTORY_REASON = (
    "ai-dev-team guard (BASE-6): this edit adds a comment that tells history: {line!r}. A comment describes only "
    "what the code does now, and only where it hides a trap (a non-obvious invariant, a required order, an outside "
    "quirk). Drop the comment, or rewrite it about the current behaviour without previously / now uses / fixed / "
    "task or round IDs; if the word is not history (a `T1` type name), rephrase the comment.")


def edits_of(data):
    """The edits of an Edit / MultiEdit call (`tool_input` itself for Edit), as the dicts among them."""
    ti = tool_input(data)
    edits = (ti.get("edits") or []) if data.get("tool_name") == "MultiEdit" else [ti]
    return [edit for edit in edits if isinstance(edit, dict)]


def edited_text(data, current):
    """The file text an Edit / Write / MultiEdit call would leave, from the current text."""
    if data.get("tool_name") == "Write":
        return str(tool_input(data).get("content") or "")
    text = current
    for edit in edits_of(data):
        old, new = str(edit.get("old_string") or ""), str(edit.get("new_string") or "")
        text = text.replace(old, new, -1 if edit.get("replace_all") else 1)
    return text


def old_lines(data, current):
    old = set(current.splitlines())
    for edit in edits_of(data):
        old.update(str(edit.get("old_string") or "").splitlines())
    return old


def current_text(target):
    try:
        return rt.read_text_ignore(target)
    except Fail:
        return ""


USER_WORDS_REASON = (
    "ai-dev-team guard (BASE-52; BASE-6: notes in English): this team note is not in plain English ({why}), {lines}. "
    "When the meaning is clear (a memory note being moved), only rewrite the line in English. Otherwise what the "
    "user means is never guessed and never kept in their own words: ask them now with AskUserQuestion, one question "
    "per unclear point with the readings you see as options (a team agent reports the point to the leader instead), "
    'then write the line in plain English. Literals stay quoted after the word naming them (on-screen text "…", '
    'error message "…") or in backticks; captured output goes between a ```output line and a ``` line of a '
    "developer or verifier note, unless the user typed it in this session or the note says the user said it; a "
    "text of the product passes in quotes as the project's language files hold it (a file under a `locales`, `lang`, "
    "`i18n` or `l10n` folder, or named so). While the user is away, that part waits as `blocked: needs user` on the "
    "board and other work goes on.")
USER_ENTRY = Re(r"^[\s\-*|>#]*(?:\d+\.\s+)?(?:\d\d:\d\d\s+)?(?:REQ|USER)-\d+")
# a source tag right after the entry ID, `(user)` or `(user, 15:40)`
SOURCE_TAG = Re(r"^\s*(?:\([^)]*\))?\s*:?")
GUESSED_READING = Re(
    r"\breading\s*:|\binterpreted as\b|\bprobably (?:means|wants)\b|\bmost likely\b|\bmy guess\b"
    r"|\bhiểu là\b|\bcó lẽ\b|\bchắc là\b|\bđoán\b", 'I')
QUOTED_SPAN = Re(r'`([^`\n]*)`|["“«]([^"”»\n]*)["”»]')
LITERAL_KIND = Re(
    r"\b(?:text|label|message|error|title|button|toast|string|placeholder|heading|caption|banner|copy|value"
    r"|name)\s*:?\s*$", 'I')


def foreign_words(text):
    count = 0
    for word in text.split():
        letters = [c for c in word if c.isalpha()]
        count += len(letters) >= 2 and not "".join(letters).isascii()
    return count


def note_text_of_command(command):
    """The text a shell command writes into a team note, as `marked_lines` gives it.

    Heredoc bodies and `echo` / `printf` arguments whose target is a Markdown file under the team folders.
    """
    lines = command.splitlines()
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        target = TEAM_NOTE_TARGET.search(line)
        edits = list(SED_INPLACE.finditer(line))
        if not target and not edits:
            continue
        heredoc = HEREDOC_START.search(line)
        if heredoc:
            start = i
            while i < len(lines) and lines[i].strip() != heredoc[1]:
                i += 1
            out += marked_lines(lines[start:i], target[0] if target else "")
        elif edits:
            out += [(text, None) for edit in edits for text in SED_REPLACEMENT.findall(edit[0])]
        else:
            for arg in ECHO_ARG.findall(line):
                arg = arg.strip()
                if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in "'\"":
                    arg = arg[1:-1]
                out.append((arg.replace('\\"', '"').replace("\\'", "'"), None))
    return out


def marked_lines(lines, path):
    """The lines of a note at `path`; one of captured output the note may hold comes with the line above its block."""
    from . import notes
    marks = notes.output_lines(lines) if notes.is_role_note(path) else [None] * len(lines)
    return list(zip(lines, marks))


def new_note_lines(data, root):
    """The lines the call adds to team notes, as `marked_lines` gives them."""
    if data.get("tool_name") == "Bash":
        command = command_of(data)
        return note_text_of_command(command) if ".ai-dev-team" in command or "TEAM_" in command else []
    target = tool_target(data)
    if not target or not inside(target, root) or not in_team_dirs(target, root) or not target.endswith(".md"):
        return []
    current = current_text(target)
    old = old_lines(data, current)
    lines = marked_lines(edited_text(data, current).splitlines(), target)
    return [(line, above) for line, above in lines if line not in old]


def user_words_lines(data, root):
    """The new lines of a team note, each with why it is refused.

    Refused are lines not in English outside literals, the user's words or a long unnamed non-English sentence quoted,
    and a `REQ-n` / `USER-n` entry opened with a guessed reading. A quote found in the project's language files and
    captured output that is not the user's words pass.
    """
    from . import notes
    texts = typed = None

    def translated(span):
        nonlocal texts
        if texts is None:
            roots = [root]
            try:
                # a task branch in a worktree can hold a text the main checkout does not have yet
                tree = project_root(data)
                if run_worktree(tree, root):
                    roots.append(tree)
            except Exception:
                pass
            texts = notes.language_texts(roots)
        return any(span.strip() in text for text in texts)

    found = []
    for line, above in new_note_lines(data, root):
        the_users = None
        if above is not None and foreign_words(line):
            if typed is None:
                typed = (user_messages(leader_transcript(data)),)
            the_users = notes.users_words(line, above, typed[0])
            if the_users is None:
                continue
        entry = USER_ENTRY.match(line)
        body = line
        if entry:
            body = line[entry.end():]
            tag = SOURCE_TAG.match(body)
            if tag and USER_TAG.search(tag[0]):
                body = body[tag.end():]
        quoted = None
        outside = QUOTED_SPAN.sub(" ", body)
        for span in QUOTED_SPAN.finditer(body):
            before = body[:span.start()]
            backtick = span[1] is not None
            text = span[1] if backtick else span[2]
            words = foreign_words(text)
            if words >= 2 and USER_QUOTE.search(before):
                quoted = "the user's words quoted"
            elif LITERAL_KIND.search(before) or len(text.split()) < 8:
                continue
            elif backtick:
                # a long backtick span with no code characters is the writer's own prose, held to the English rule
                if not any(c in text for c in "(=/{") and not (words and not entry and translated(text)):
                    outside += " " + text
            elif words and (entry or not translated(text)):
                quoted = "the user's message quoted"
        shown = line.strip()[:160]
        if entry and GUESSED_READING.search(outside):
            found.append((shown, "a guessed reading"))
        elif foreign_words(outside) >= 3:
            found.append((shown, the_users or "not in English"))
        elif quoted:
            found.append((shown, the_users or quoted))
    return found


# a line that writes a Markdown file under the team folders
TEAM_NOTE_TARGET = Re(
    r'''(?:>>?\s*|\btee\s+(?:-a\s+)?)["']?(?:\S*\.ai-dev-team/|\$\{?TEAM_(?:WS|STATE)\}?/)\S*\.md\b''')
HEREDOC_START = Re(r'''(?<!<)<<(?!<)-?\s*["']?(\w+)["']?''')
# an in-place edit of a team note: its whole line is judged, the replacement text included
SED_INPLACE = Re(
    r"\b(?:sed|perl)\s+(?:-[a-zA-Z]+\s+)*(?:-[a-zA-Z]*i\b|--in-place)"
    r"[^;&|]*?(?:\.ai-dev-team/|\$\{?TEAM_(?:WS|STATE)\}?/)[^\s;&|]*\.md\b")
# the replacement of an `s/old/new/` expression: only the new text lands in the note
SED_REPLACEMENT = Re(r"\bs/(?:[^/\\]|\\.)*/((?:[^/\\]|\\.)*)/")
ECHO_ARG = Re(
    r'''\b(?:echo|printf)\s+(?!\s)(?:-[a-zA-Z]+\s+)*(.*?)>>?\s*["']?'''
    r"(?:\S*\.ai-dev-team/|\$\{?TEAM_(?:WS|STATE)\}?/)\S*\.md")
# a source tag that names the user, `(user)` or `(user, 15:40)`
USER_TAG = Re(r"\buser\b", 'I')
# the text right before a quote that attributes it to the user: `user: "`, `(user, verbatim): "`, `the user said "`
USER_QUOTE = Re(
    r"(?:\buser\b|\bngười dùng\b)(?:\s*\([^)]*\))?\s*(?:[:,]\s*)?$|\((?=[^)]*\buser\b)[^)]*\)\s*(?::\s*)?$"
    r"|\b(?:said|asked|wrote|verbatim|relayed)\s*(?:[:,]\s*)?$"
    r"|\buser(?:'s)?\s+(?:request|prompt|message|words)\s*(?:[:,]\s*)?$|(?:\bnói|\byêu cầu)\s*(?:[:,]\s*)?$", "I")


def shown_line(text):
    """`text` in double quotes, with quotes, backslashes and characters a terminal would not show escaped."""
    from unicodedata import category
    named = {'"': '\\"', "\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\0": "\\0"}
    return '"%s"' % "".join(
        named.get(c) or (c if c.isprintable() and category(c) not in ("Mn", "Me") else "\\u{%x}" % ord(c))
        for c in text)


def judged_code(target, root):
    """Whether the comment rules hold for a file: any in the project or another repository but a team file."""
    if inside(target, root):
        return not in_team_dirs(target, root)
    return git_toplevel(target) is not None


def added_lines(data, target):
    current = current_text(target)
    old = old_lines(data, current)
    return [line for line in edited_text(data, current).splitlines() if line not in old]


def history_comment(data, root):
    """The first added comment line of an Edit / Write / MultiEdit on a code file that tells history, else None."""
    from ..snippets import HISTORY_COMMENT
    from ..snippets.lint import as_words
    target = tool_target(data)
    if not target or target.lower().endswith(PROSE_EXT) or not judged_code(target, root):
        return None
    history = Re(HISTORY_COMMENT)
    for line in added_lines(data, target):
        mark = COMMENT_LINE.search(line)
        if mark and history.search(as_words(line[mark.start():])):
            return line.strip()[:160]
    return None


RESTATE_REASON = (
    "ai-dev-team guard (BASE-6): this edit adds a comment that breaks the comment rule ({tag}: {why}): {line!r}. A "
    "comment is written only where the code hides a trap (a non-obvious invariant, a required order, an outside "
    "quirk), in at most 3 lines, and never opens with the name of what it documents. Drop it, or keep only the trap "
    "sentence.")


def restating_comment(data, root):
    """(tag, line) of the first added comment that opens with the name it documents or runs long, else None."""
    from ..snippets import lines_of, restating
    target = tool_target(data)
    if not target or not judged_code(target, root):
        return None
    current = current_text(target)
    old = {line.strip() for line in old_lines(data, current)}
    text = edited_text(data, current)
    lines = lines_of(text)
    hits = restating(target, text, lambda n: n < len(lines) and lines[n].strip() not in old)
    return (hits[0].tag, hits[0].text) if hits else None


# E2E-7: new lines of an e2e spec file may not add a fixed wait, a focused test or a forced action.
# Keep in step with BAD in snippets/lint.py (its patterns up to `force`).
# Drafts under .ai-dev-team/**/qa-artifacts/ count as specs too; the path is matched relative to the repository.
E2E_SPEC = Re(
    r"(^|/)(e2e|playwright|cypress|integration_test)(/|$)|[._-](spec|test|e2e|cy)\.[cm]?[jt]sx?$|_test\.dart$")
E2E_ACTION = r"\.(click|dblclick|check|uncheck|fill|tap|hover|selectOption|press)\s*\("
E2E_LINT = Re(
    r"\bwaitForTimeout\s*\(|\bpage\.waitFor\s*\(\s*\d|\bcy\.wait\s*\(\s*\d"
    r"|\b(test|it|describe|context|suite)\.only\s*\(|(^|[^\w.])f(it|describe)\s*\(|\bsolo\s*:\s*true"
    rf"|{E2E_ACTION}(?:(?!{E2E_ACTION})[^)\n])*\bforce\s*:\s*true")
SPEC_COMMENT = Re(r"\s*(//|\*|/\*|#)")
CLEAN_SWITCH = Re(r"\bAI_DEV_TEAM_(?:ARCHIVE_SETTLE_MIN|PROC_DIR|CGROUP_DIR)=")
CLEAN_SWITCH_REASON = (
    "ai-dev-team guard (COST-22): AI_DEV_TEAM_ARCHIVE_SETTLE_MIN, AI_DEV_TEAM_PROC_DIR and AI_DEV_TEAM_CGROUP_DIR are "
    "for the plugin's own tests; they switch off what keeps files changed minutes ago and a Claude config in use, and "
    "give run-heavy.sh a false load of the machine. Run the command without them.")
RM_REASON = (
    "ai-dev-team guard (BASE-13): this `rm` removes `{target}`, whose path is not known before the command runs. "
    "Claude Code can stop such an `rm` with a permission prompt, which fails the command in an unattended session. "
    "Write {fix}. A variable passes too when the same command set it once to a literal absolute path in a plain "
    "statement of its own (`D=/tmp/x; rm …`), ahead of any loop, branch, group or function.")
E2E_REASON = (
    "ai-dev-team guard (E2E-7, qa-verification e2e-quality.md): this edit adds {line!r} to an e2e spec. Specs wait "
    "for a visible condition or a response (expect(...).toBeVisible(), waitForResponse, pumpAndSettle), never a "
    "fixed time; a focused test (.only, fit, fdescribe, solo: true) skips the rest of the suite; a forced action "
    "hides a real overlap or disabled state. Rewrite the line that way.")


def e2e_lint_line(data, root):
    """The first added line of an Edit / Write / MultiEdit on an e2e spec file that E2E_LINT matches, else None."""
    target = tool_target(data)
    if not target:
        return None
    rel = rt.relpath(target, root) if inside(target, root) else target
    if not E2E_SPEC.search(rel) or (rel.split("/")[0] in ALLOWED_DIRS and "/qa-artifacts/" not in rel):
        return None
    for line in added_lines(data, target):
        if not SPEC_COMMENT.match(line) and E2E_LINT.search(line):
            return line.strip()[:160]
    return None


# ---------------------------------------------------------------------------------------------------------------
# COST-36: heavy work held for a quiet machine

MESSAGES = ("SendMessage", "ScheduleWakeup", "CronCreate")
REPORT = "SubagentHandback"
REPORT_MARKS = "-reports"
PROSE_NOTE = (".md", ".txt")
# Claude Code's folder for a session's temporary files: briefs and notes are written there too
SCRATCHPAD = Re(r"(?:^|/)claude-[^/]+/(?:[^/]+/)+scratchpad/")
PROSE_PATH = Re(
    r'''(?<=")[^"\n]+\.(?:md|txt)(?=")|(?<=')[^'\n]+\.(?:md|txt)(?=')'''
    r'''|(?<![^\s'"=<>;|&()])[^\s'"=<>;|&()]+\.(?:md|txt)\b''')
APPENDS = Re(r'''>>|\btee\s+(?:-\w+\s+)*(?:-a|--append)\b|\bopen\([^)\n]*['"]a''')
PRINTED = Re(r'''\b(?:echo|printf)\s+(?:-[a-zA-Z]+\s+)*(?:'[^'\n]*'\s+)?(['"])((?:\\.|(?!\1).)*)\1''', 'S')
HOLD_FIX = (
    "The 90 % CPU/RAM gate of run-heavy.sh is the only reason to hold heavy work for the machine's sake: nobody "
    "reserves the machine, declares a quiet period, asks another session to pause or waits for its measuring. Send "
    "the command through $TEAM_BIN/run-heavy.sh now; it waits by itself when the machine is full. To measure, run "
    "old and new alternately, several runs each, note the load beside the numbers and judge the comparison.")
HOLD_REASON = (
    "ai-dev-team guard (COST-36): this text reserves the machine or holds work until it is free: {words}. " + HOLD_FIX
    + " Take the hold out and repeat the call. A real hold passes when its sentence names the reason: the gate (CPU or "
    "RAM at 90 % or more, the `queue:` line, ALARM, swap pressure, a desktop the user calls slow), the one database or "
    "stack both runs share, or the user's own order (`the user ordered it`, only when true).")
HOLD_STOP_REASON = (
    "ai-dev-team leader guard (COST-36): your message says heavy work is held for a quiet or free machine or for "
    "another session's measuring: {words}. " + HOLD_FIX + " Queue the held work through run-heavy.sh now, tell the "
    "agents or the session you asked to wait to go on, then end the turn. If the message only tells of the past or "
    "nothing is held, end the turn again: the same words are sent back once.")
HOLD_REPORT_REASON = (
    "ai-dev-team guard (COST-36): your report says heavy work was held for a quiet or free machine or for another "
    "session's measuring: {words}. " + HOLD_FIX + " Run the held work that way now, then send the whole report again "
    "with its results. When nothing was held, or you cannot run it any more, send the same whole report again: it is "
    "refused once.")
HOLD_AGAIN = 3  # send-backs on stops the hook already sent back, until a 🏁 report goes out


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from strings_in(item)


def judged_note(path):
    return path.endswith(PROSE_NOTE) and (
        "$TEAM_WS" in path or "${TEAM_WS" in path or "/.ai-dev-team/workspace/" in "/" + path
        or bool(SCRATCHPAD.search(path)))


def holds_added(found, present):
    """The holds of `found` without those the files had, each counted once per occurrence."""
    left = list(found)
    for hit in present if left else ():
        if hit in left:
            left.remove(hit)
    return left


def written_holds(command, data):
    """The holds a shell command adds to the prose files of the workspace and the scratchpad."""
    from .holds import holds
    root = find_run_root(data)
    assigned = dict({"TEAM_WS": rt.join(root, ".ai-dev-team/workspace")} if root else {}, **assignments(command))
    into = [path for path in command_writes(command, cwd_or(data), assigned) if judged_note(path)]
    named = [rt.join(cwd_or(data), fill_vars(path, assigned)) for path in PROSE_PATH.findall(command)]
    coded = not into and inline_code_writes(command) and any(judged_note(path) for path in named)
    lines, texts, shell_lines, i = command.splitlines(), [], [], 0
    while i < len(lines):
        heredoc = HEREDOC_START.search(lines[i])
        shell_lines.append(lines[i])
        i += 1
        if heredoc:
            start = i
            while i < len(lines) and lines[i].strip() != heredoc[1]:
                i += 1
            texts.append(("\n".join(lines[start:i]), coded))
    if coded:
        texts = texts or [(command, True)]
    elif into:
        texts += [(m[2], False) for m in PRINTED.finditer(command)]
        if IN_PLACE.search(command):
            texts += [(text, False) for text in SED_REPLACEMENT.findall(command)]
    else:
        texts = [(text, False) for text, _ in note_text_of_command(command)]
    found = [hit for text, code in texts for hit in holds(text, code=code)]
    if not found or APPENDS.search(command if coded else "\n".join(shell_lines)):
        return found
    files = dict.fromkeys(into or [path for path in named if judged_note(path)])
    return holds_added(found, [hit for path in files for hit in holds(note_prose(current_text(path), path))])


def note_prose(text, path):
    return "\n".join(line for line, above in marked_lines(text.splitlines(), path) if above is None)


def held_words(data):
    """COST-36: the words with which a call holds heavy work for a quiet machine. A file edit counts only the holds it
    adds to those the file has."""
    from .holds import holds
    ti, tool = tool_input(data), data.get("tool_name")
    if tool == "Workflow":
        found = [hit for text in strings_in(ti.get("args")) for hit in holds(text)]
        if not resumes_workflow(data):
            script, path = str_or(ti.get("script"), ""), str_or(ti.get("scriptPath"), "")
            if path:
                script += "\n" + current_text(rt.abspath(rt.join(cwd_or(data), path)))
            found += holds(script, code=True)
        return found
    if tool == "Agent" or tool in MESSAGES:
        keys = ("prompt", "message", "description", "summary", "reason")
        return [hit for key in keys for text in strings_in(ti.get(key)) for hit in holds(text)]
    if tool == "Bash":
        command = command_of(data)
        if not any(word in command + cwd_or(data) for word in (".ai-dev-team", "TEAM_WS", "scratchpad")):
            return []
        return written_holds(command, data)
    target = tool_target(data)
    if tool not in EDITS or not target or not judged_note(target):
        return []
    current = current_text(target)
    found = holds(note_prose(edited_text(data, current), target))
    return holds_added(found, holds(note_prose(current, target)) if found else [])


def hold_denial(data):
    try:
        found = held_words(data)
    except Exception:
        return None  # what this rule cannot read must not end the checks after it
    return HOLD_REASON.format(words="; ".join(shown_line(hit[:120]) for hit in found[:3])) if found else None


def hold_sent_back(data, transcript):
    """The Stop reason for a leader's message that holds heavy work, once per hold: a status line repeats its hold
    with another clock time. Else None."""
    from zlib import crc32
    from .holds import holds
    marks = {"hold:%08x" % crc32("".join(c for c in hit if not c.isdigit()).encode("utf-8")): hit
             for hit in holds(final_text(data, transcript), to_user=True)}
    seen = read_blocks(data).split()
    new = [mark for mark in marks if mark not in seen]
    if not new or data.get("stop_hook_active") and not may_block(data, "hold-again", HOLD_AGAIN):
        return None
    if not all([may_block(data, mark, 1) for mark in new]):
        return None
    return HOLD_STOP_REASON.format(words="; ".join(shown_line(marks[mark][:120]) for mark in new[:3]))


def first_refusal(data):
    """Whether this agent's report was not refused before. Agents end at the same moment, so each has a mark of its own
    that only one call can make; without a mark the report goes out."""
    folder = blocks_file(data) + REPORT_MARKS
    try:
        rt.makedirs(folder)
        os.close(os.open(rt.join(folder, basename(data["agent_id"])), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except (Fail, OSError, ValueError):
        return False
    return True


def report_denial(data, text):
    """COST-36: the reason to refuse the final report of a team agent, once per agent, so that no report is lost."""
    from .holds import holds
    try:
        root = find_run_root(data)
        if not data.get("agent_id") or not root or guard_off(root) or not team_session(data):
            return None
        found = holds(str_or(text, ""), report=True)
        if not found or not first_refusal(data):
            return None
    except Exception:
        return None
    return HOLD_REPORT_REASON.format(words="; ".join(shown_line(hit[:120]) for hit in found[:3]))


def subagent_stop(data, out):
    """The end of an agent without the hand-back tool: its last message is the report. What a Workflow run does with
    an agent sent back is not known, so its agents are left alone."""
    if data.get("stop_hook_active") or in_workflow_run(data):
        return
    held = report_denial(data, data.get("last_assistant_message"))
    if held:
        out.block(held)


# ---------------------------------------------------------------------------------------------------------------
# note times, spawns, the team Chrome

NOTE_FILES = ("02_tasks.md", "decisions.md")
NOTE_TIME = Re(r"(?:^|\n|\\n|[/^|'\x22])[ \t]*-[ \t]+([01]\d|2[0-3]):([0-5]\d)\b")
NOTE_WRITE = Re(r">>?|\btee\b|\b(?:perl|sed)\b[^\n]*\s-[A-Za-z]*i")
NOTE_SLACK = 2  # minutes a literal note time may run ahead of the clock
TIME_REASON = (
    "ai-dev-team leader guard (dev-team SKILL, Progress to the user): a board note or decision line starts with a "
    "time later than the clock now ({now}). Note times come from `date +%H:%M` run at that moment, never estimated: "
    "write `- $(date +%H:%M) …` in an unquoted heredoc or echo, or run `date +%H:%M` first and use what it prints.")


def future_note_time(data, now=None):
    """The clock when a leader write to the board or decisions adds a note line whose `HH:MM` is ahead of it, else None.

    Only times not already at the start of a line in the target file count, so moving or correcting an existing
    line passes; earlier times (a verdict or user message recorded late) always pass.
    """
    ti = tool_input(data)
    if data.get("tool_name") == "Bash":
        text = str_or(ti.get("command"), "")
        names = [name for name in NOTE_FILES if name in text]
        if not names or not NOTE_WRITE.search(text):
            return None
        targets = [path for path in ABS_PATH.findall(text) if basename(path) in names]
    else:
        target = str_or(ti.get("file_path"), "")
        if basename(target) not in NOTE_FILES:
            return None
        new, old = str_or(ti.get("new_string") or ti.get("content"), ""), str_or(ti.get("old_string"), "")
        text = "\n".join(line for line in new.split("\n") if line not in old)
        targets = [target]
    existing = "".join(current_text(path) for path in targets)
    clock = rt.localtime(rt.now() if now is None else now)
    for hour, minute in NOTE_TIME.findall(text):
        ahead = (int(hour) * 60 + int(minute) - clock.hour * 60 - clock.min) % 1440
        if NOTE_SLACK < ahead < 720 and not re.search(r"^[ \t]*-[ \t]+%s:%s\b" % (hour, minute), existing, re.M):
            return "%02d:%02d" % (clock.hour, clock.min)
    return None


MODEL_REASON = (
    "ai-dev-team leader guard: every spawn of a team agent passes `model` explicitly, taken from the Model per role "
    "table (dev-team SKILL); an omitted model inherits the session's model instead of the task's.")
RESUME_REASON = (
    "ai-dev-team leader guard (dev-team Phase 4, COST-16): task {task} already has developer notes at {notes}, so "
    "this developer continues where the last one stopped, never from the start. Put the notes path in the brief with "
    "the step to resume from (the notes' last done step, the `resume:` note of the board), then spawn again. Notes "
    "of an older task that had the same ID mean the new task takes a new ID (technical-design board rules).")
TASK_WORD = Re(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*")


def has_text(path):
    try:
        return rt.getsize(path) > 0
    except Fail:
        return False


def leading_parts(word):
    """`T1-api-resume` as T1-api-resume, T1-api, T1: a suffix such as `-resume` is not part of a task's ID."""
    parts = word.split("-")
    return ["-".join(parts[:n]) for n in range(len(parts), 0, -1)]


def resume_denied(data, root):
    """(task, notes path) of a developer spawn for a task with notes that the prompt does not name, or None."""
    ti = tool_input(data)
    if not root or ti.get("subagent_type") != "ai-dev-team:developer":
        return None
    prompt = str(ti.get("prompt") or "")
    for word in TASK_WORD.findall(str(ti.get("description") or "")):
        for task in leading_parts(word):
            name = "04_dev_%s.md" % task
            notes = rt.join(root, ".ai-dev-team/workspace/" + name)
            if os.path.exists(notes):
                if has_text(notes) and name not in prompt:
                    return task, notes
                break
    return None


class BoardRow:
    """A row of a board table whose first column is `ID`.

    `open` is None when the table or the row does not tell the status and the counts of fix rounds and quick passes
    for sure, else whether the task is in its first build. `task` is False in a table without statuses, such as one of
    requirements. `cells` maps the lower-case column names to the row's cells, empty when the two do not fit.
    """

    def __init__(self, id, cells, line, task):
        self.id = id
        self.cells = cells
        self.open = first_build(cells)
        self.line = line
        self.task = task


def first_build(row):
    if "status" not in row:
        return None
    fresh = row["status"].lower().startswith(("todo", "in progress", "in-progress", "in_progress", "building"))
    return fresh and all(row.get(name, "") in ("", "0", "-") for name in ("rounds", "qp"))


BOARD = ".ai-dev-team/workspace/02_tasks.md"
TABLE_RULE = Re(r"[ \t]*\|[ \t:|-]*-[ \t:|-]*")
ID_WITH_REMARK = Re(r"([A-Za-z][\w-]*)[*`~]*[ \t]*[(\[]")


def read_board(root):
    """The task rows of the board and its lines outside every table."""
    rows, notes = [], []
    lines = current_text(rt.join(root, BOARD)).split("\n")
    header, headers = None, {}
    for line, below in zip(lines, lines[1:] + [""]):
        row = line.strip()
        if not row.startswith("|"):
            header = None
            notes.append(line)
            continue
        if TABLE_RULE.fullmatch(row):
            continue
        row = row[1:]
        if row.endswith("|"):
            row = row[:-1]
        cells = [cell.strip(" *`~") for cell in row.split("|")]
        if header is None and (cells[0] == "ID" or TABLE_RULE.fullmatch(below.strip())):
            header = headers[len(cells)] = cells
            continue
        # a row under a note or a blank line has no header of its own: it goes on with the table of its width
        header = header or headers.get(len(cells))
        if header and header[0] == "ID":
            remark = ID_WITH_REMARK.match(cells[0])
            named = {}
            for name, cell in zip(header, cells) if len(header) == len(cells) else ():
                named.setdefault(name.lower(), cell)
            rows.append(BoardRow(remark[1] if remark else cells[0], named, line, "status" in map(str.lower, header)))
    return rows, notes


def task_words(text, rows):
    """(task, start, end) of each word of `text` whose longest leading part that is an ID of the board is that task."""
    ids = {row.id for row in rows}
    for word in TASK_WORD.finditer(text):
        task = next((task for task in leading_parts(word[0]) if task in ids), None)
        if task is not None:
            yield task, word.start(), word.end()


def named_tasks(text, rows):
    """The board tasks `text` names, in its order."""
    return list(dict.fromkeys(task for task, _, _ in task_words(text, rows)))


MENTION = Re(
    r"\b(?:after|before|until|once|since|not|except|without|like|unlike|as in|than|from|beside|needs|follows"
    r"|(?:depends|based|builds) on|waits for|waiting for|blocked by)[ \t]+(?:the[ \t]+)?(?:task[ \t]+)?[*`]*$", 'I')
ID_JOIN = Re(r"[ \t*`]*(?:[,/&+]|\b(?:and|or)\b)[ \t*`]*", 'I')


def built_tasks(text, rows):
    """The tasks a spawn's description gives to its agent: those it names outside a mention such as `after T7`."""
    built, mention, end = [], False, 0
    for task, start, stop in task_words(text, rows):
        mention = bool(MENTION.search(text[:start]) or mention and ID_JOIN.fullmatch(text[end:start]))
        end = stop
        if not mention:
            built.append(task)
    return list(dict.fromkeys(built)) or named_tasks(text, rows)


def own_tasks(text, rows):
    """The first task `text` names outside a mention, with those joined to it: what it is about."""
    found, end = [], 0
    for task, start, stop in task_words(text, rows):
        if found and not ID_JOIN.fullmatch(text[end:start]):
            break
        if found or not MENTION.search(text[:start]):
            found.append(task)
            end = stop
    return found


LATE_ROW_REASON = (
    "ai-dev-team leader guard (COST-30): row {task} is not among the rows planned before the build started, and the "
    "board gives no reason for a row of its own. A finding is fixed in the round of the task it came from, by that "
    "task's developer (SendMessage), or joins the leftover batch (dev-team `references/gates.md` item 11): do that "
    "and drop the row. A row of its own needs the board note `- HH:MM {task} own row: <blocker|security|data|money|"
    "other side|split|leftover|user> — <short reason>`; a rule to fix or add whatever is found is no reason. "
    "{line}")
NO_PLANNED_LINE = (
    "This board has no line of its planned rows yet: write `Planned: <ID>, <ID>, …` above its table once, ID by ID, on "
    "one line, with every row that was planned before the first build and no other.")
PLANNED_LINE = (
    "The board's `Planned:` line names the rows of the first plan, ID by ID, on one line, and is never extended for a "
    "finding.")
PLANNED = Re(r"^[ \t>#*_-]*planned(?:[ \t]*\([^()]*\))?[*_]*:(.*)", 'I')
BULLET = Re(r"[ \t]*(?:[-*+]|\d+[.)])[ \t]")
OTHER_LINE = Re(r"[ \t]*(?:[|#]|[-*+][ \t]+\d\d?:\d\d\b|[*_]*[A-Za-z][A-Za-z ]*[*_]*:)")
RANGE_SIGN = (
    r"(?:[ \t]*(?:[-\u2013\u2014~]|->|\u2192)[ \t]*|[ \t,]*(?:\.{2,}|\u2026)[ \t,]*|[ \t]+(?:to|through|thru)[ \t]+)")
ID_RANGE = Re(
    r"(?<![\w-])(?P<head>[A-Za-z](?:[\w-]*[A-Za-z-])?)(?P<low>\d+)[a-z]?" + RANGE_SIGN +
    r"(?:(?P=head)|(?<![-\u2013\u2014~>\u2192][ \t]))(?P<high>\d+)[a-z]?(?![\w-])")
NUMBERED = Re(r"(?<!\w)(?P<head>[A-Za-z](?:[\w-]*[A-Za-z-])?)?\d+[a-z]?(?!\w)")
NUMBER_JOIN = Re(r"[\s*`]*(?:[,/&+\u00b7]|\band\b)[\s*`]*|" + RANGE_SIGN)
NUMBER_END = Re(r"[ \t*`]*(?:[,/&+\u00b7;.()\n]|and\b|$|%s[A-Za-z-]*\d)" % RANGE_SIGN)
OWN_ROW = (
    r"(?<![\w-])%s(?![\w-])(?:[ \t*`_]*(?:[,/&+]|\band\b)[ \t*`_]*(?=[\w-]*[\d-])[A-Za-z][\w-]*){0,40}[*`_]*"
    r"(?:[ \t]*\([^()\n]*\)[*`_]*)?(?::[*`_]*)?[ \t]+own row:[ \t*`_<]*(?:(?:high|critical) )?(?:%s)(?![\w-])")
OWN_ROW_REASONS = "blocker|security|data|money|other[ -]side|split|leftover|user(?! (?:visible|facing))"


def planned_text(lines):
    """What the `Planned:` lines of the board say, or None without one.

    A line may wrap; bullets below it belong to it when it names nothing itself, also past a blank line.
    """
    said = []
    for at, line in enumerate(lines):
        found = PLANNED.search(line)
        if not found:
            continue
        said.append(found[1])
        listed = not re.search(r"\w", found[1])
        gap = False
        for more in lines[at + 1:]:
            if not more.strip():
                if not listed or said[-1].strip(" *_\r"):
                    break
                gap = True
            elif OTHER_LINE.match(more) or PLANNED.search(more) or (not listed if BULLET.match(more) else gap):
                break
            else:
                said.append(more)
                gap = False
    return "\n".join(said) if said else None


def whole_ids(text, ids):
    """`T1, 3, 10` as `T1, T3, T10`: a number that follows an ID in a list takes the letters of that ID."""
    parts, last, head = [], 0, ""
    for found in NUMBERED.finditer(text):
        gap, letters = text[last:found.start()], ""
        if found["head"]:
            head = found["head"]
            # letters with a number among them begin a range, unless the board has such IDs
            if not any(task.startswith(head) for task in ids):
                head = re.match(r"[A-Za-z]+", head)[0]
        else:
            if not (NUMBER_JOIN.fullmatch(gap) and NUMBER_END.match(text, found.end())):
                head = ""
            letters = head
        parts += [gap, letters, found[0]]
        last = found.end()
    return "".join(parts) + text[last:]


def planned_tasks(text, rows):
    """The board tasks `text` names, by ID, by its number in a list, or in a range such as `T1 to T9`."""
    ids = {row.id for row in rows}
    text = whole_ids(text, ids)
    planned = set(named_tasks(text, rows))
    for found in ID_RANGE.finditer(text):
        if found[0] in ids:
            continue
        number = re.compile(re.escape(found["head"]) + r"(\d+)[a-z]?")
        low, high = int(found["low"]), int(found["high"])
        planned.update(task for task in ids if (m := number.fullmatch(task)) and low <= int(m[1]) <= high)
    return planned


def own_row(task, notes, reasons=OWN_ROW_REASONS):
    """Whether a board note gives `task` one of the `reasons` for a row of its own."""
    found = re.compile(OWN_ROW % (re.escape(task), reasons), re.I)
    return any(map(found.search, notes))


def late_row(data, root):
    """(row, whether the board has a `Planned:` line) of a developer spawn for a row added after the build started that
    has no `own row:` note, or None.
    """
    ti = tool_input(data)
    if not root or ti.get("subagent_type") != "ai-dev-team:developer":
        return None
    ws = rt.join(root, ".ai-dev-team/workspace")
    rows, notes = read_board(root)
    rows = [row for row in rows if row.task]
    named = [task for task in built_tasks(str(ti.get("description") or ""), rows)
             if not has_text(rt.join(ws, "04_dev_%s.md" % task))]
    if not named:
        return None
    try:
        built = any(re.fullmatch(r"04_dev_.+\.md", name) and has_text(rt.join(ws, name)) for name in rt.listdir(ws))
    except Fail:
        return None
    if not built:
        return None
    text = planned_text(current_text(rt.join(root, BOARD)).split("\n"))
    planned = planned_tasks(text or "", rows)
    for task in named:
        if task not in planned and not own_row(task, notes):
            return task, text is not None
    return None


PREPARE_REASON = (
    "ai-dev-team leader guard (dev-team Phase 4 step 1, COST-19): {built} no verifier spawned, so the check set would "
    "only be written once the code is done. In this turn, for {each}: spawn the verifier in Prepare mode (description "
    "and first words of the brief `Prepare {first}`), or write why not as a board note: `- HH:MM {first} no prepare: "
    "<reason>`, for one of an earlier session `- HH:MM {first} verifier already prepared`. Asked once per task.")
OTHER_MODE = Re(
    r"\b(fix\w*|quick[ -]?pass|escalat\w*|rounds?|finish\w*|env|environment|docs?|documentation|design|wireframes?"
    r"|merg\w*|conflicts?|re-?baseline|bug|hotfix|rework)\b", 'I')
OTHER_MODE_BRIEF = Re(
    r"\bmode\b\W{0,6}(fix|quick[ -]?pass|escalation|finish|env|ui design|bug|environment|docs?)\b"
    r"|\b(fix|quick[ -]?pass|escalation|finish|env|ui design|bug|environment|docs?)\W{1,4}(mode\b|task\b|T-?\d)", 'I')
SINGLE_VERIFIER = Re(r"(?<!not )(?<!no )(?<!not a )\bsingle[- ]verifier\b", 'I')
NO_PREPARE = Re(r"\bno qc slot\b|\bno prepare\s*:\s*\w", 'I')
LIGHT_ROUTE = Re(r"\broute(?=\W*:)\W+((small change|layout complaint)\W+)?light\b", "I")
TASK_SHAPED = Re(r"\b[A-Z]{1,8}-?\d")
NOT_YET = Re(r"\b(not|never|to be|will be)\s+(yet\s+|be\s+)?(prepar|spawn|start|resum|runn)\w*", 'I')
CHECK_PREPARED = Re(r"\b(PREPARED|PLAN_READY)\b")
VERIFIER_WORD = Re(r"\b(?:verifier|qc)\b", 'I')
CHECK_SURE = Re(r"\b(prepar\w*|verify\w*|(spawned|started|resumed) at \d\d?:\d\d)\b", 'I')
CHECK_AT_WORK = Re(r"\b(spawn\w*|resum\w*|start\w*|running|runs)\b", 'I')
CHECK_LATER = Re(r"\b(not|no|never|later|after|waits?|until|once|queued|pending|at|when|gets)\b", 'I')
SPAWNED = Re(r"\bspawned\b", 'I')
MAX_VERIFIERS = Re(r"^max_verifiers:\s*(\d+)", 'M')


def light_route(note, rows):
    """Whether the note puts the whole run, not one task, on the light tier."""
    return bool(LIGHT_ROUTE.search(note)) and not named_tasks(note, rows) and not TASK_SHAPED.search(note)


def prepare_accounted(root, task, rows, notes):
    """Whether the run's files say that `task` has its verifier or gets none beside the developer.

    They say it by the check set in its folder (a brief there is the leader's), its row, the route note of a light-tier
    run, or a note that names it. A row of the leftover batch gets none.
    """
    if task.startswith("POLISH-") or own_row(task, notes, "leftover"):
        return True
    try:
        made = rt.listdir(rt.join(root, ".ai-dev-team/workspace/qa-artifacts/" + task))
    except Fail:
        made = []
    if any(not name.startswith("brief-") for name in made):
        return True
    if any(row.id == task and SINGLE_VERIFIER.search(row.line) for row in rows):
        return True
    for note in notes:
        if light_route(note, rows):
            return True
        if task not in named_tasks(note, rows):
            continue
        if SINGLE_VERIFIER.search(note) or NO_PREPARE.search(note):
            return True
        note = NOT_YET.sub("", note)
        if CHECK_PREPARED.search(note):
            return True
        spawned = SPAWNED.search(note)
        for clause in re.split(r"[.;,|\u2014]", note):
            if VERIFIER_WORD.search(clause) and (
                    CHECK_SURE.search(clause)
                    or ((spawned or CHECK_AT_WORK.search(clause)) and not CHECK_LATER.search(clause))):
                return True
    return False


def free_verifiers(root, running):
    """How many more verifiers may run. A machine without a recorded cap counts with the lowest one Phase 0 sets."""
    cap = MAX_VERIFIERS.search(read_optional(rt.join(root, ".ai-dev-team/local.md")) or "")
    busy = sum(agent.meta.get("agentType") != "ai-dev-team:developer" for agent in running)
    return max(0, (int(cap[1]) if cap else 3) - busy)


def hands_over(data, transcript):
    """Whether the turn hands off or reports, by what its message opens with."""
    return (final_text(data, transcript).lstrip().startswith(("🏁", "🔄", "✅", "⏳"))
            or hangup_state(data) == "handoff")


def may_spawn(data, running):
    """Whether the leader could start an agent now; a Workflow run starts its own."""
    return not any(agent.meta.get("type") == "workflow" for agent in running) and drain_denied(data) is None


def tasks_without_prepare(data, root, transcript, running):
    """The tasks a running developer builds for the first time while no verifier was spawned for them.

    At most as many as verifiers may still start. Whatever does not tell its task or mode for sure counts as fine, as
    does a turn that hands off, reports, or could not spawn.
    """
    if hands_over(data, transcript) or not may_spawn(data, running):
        return []
    asked = read_blocks(data).split()
    rows, notes = read_board(root)
    tasks = []
    for agent in running:
        if agent.meta.get("agentType") != "ai-dev-team:developer":
            continue
        description = str(agent.meta.get("description") or "")
        named = named_tasks(description, rows)
        if (len(named) != 1 or "qc:" + named[0] in asked or OTHER_MODE.search(description)
                or OTHER_MODE_BRIEF.search(opening(agent_start(agent.log)[1]))):
            continue
        task = named[0]
        if (all(row.open for row in rows if row.id == task) and task not in tasks
                and not prepare_accounted(root, task, rows, notes)):
            tasks.append(task)
    if not tasks:
        return []
    for agent in agents_by_task(transcript, rows):
        if role(agent.kind) not in ("verifier", "qc"):
            continue
        for turn in agent.turns:
            if turn.mode not in NO_CHECK_SET:
                if not turn.tasks:
                    return []
                tasks = [task for task in tasks if task not in turn.tasks]
    order = [row.id for row in rows]
    return sorted(tasks, key=order.index)[:free_verifiers(root, running)]


def prepare_missing(data, root, transcript, running):
    """The send-back for those tasks, once per task, or None."""
    asked = [task for task in tasks_without_prepare(data, root, transcript, running)
             if may_block(data, "qc:" + task, 1)]
    if not asked:
        return None
    if len(asked) == 1:
        built, each = asked[0] + " is being built and has", "it"
    else:
        built, each = ", ".join(asked) + " are being built and have", "each of these tasks"
    return PREPARE_REASON.format(built=built, each=each, first=asked[0])


REVIEW_REASON = (
    "ai-dev-team leader guard (dev-team Phase 4 step 2): {tasks} passed the DONE gate and no verifier was started or "
    "resumed for this round, with a verifier slot free. Now, in this turn, for {tasks}: send its verifier `Verify "
    "{first}`, after a fix `Re-check {first}`, or spawn one. A finished row is "
    "not held for a sibling row or the other half of its job. When it does have to wait, write why as a board note: "
    "`- HH:MM {first} review waits: <reason>`. Asked once per task and round.")
GATE = Re(r"\bDONE gate\b([^.;|]{0,60}?)(?:\b(?:ok|passed|accepted)\b|[\u2713\u2714\u2705])", 'I')
GATE_ROUND = Re(r"fix|round|and|[\w-]*\d[\w-]*", 'I')
SENTENCE_END = Re(r"[.;](?:\s|$)|\|")
BUILT_STATUS = Re(r"(?:todo|in[ _-]?progress|building|fix\w*|(?:in )?review)\b", 'I')
REVIEW_OVER = Re(
    r"(?:in )?review\W*(?:r?\d+(?:/\d+)?\W*)?(?:(?:passed|ok|done|approved|complete)\b|[\u2713\u2714\u2705])", 'I')
HELD = Re(r"(?<!longer )(?<!not )\bblocked\b|\bon hold\b|\bpaused\b|^(?!.*\bafter\b).*\bsent back\b", 'I')
OUTWARD = Re(r"\b(?:push|commit|merge|deploy|install|release)\w* (?:of\b|(?:is )?held\b|[a-z]+-?\d)", 'I')
REVIEW_WORD = Re(r"\b(?:review\w*|re-?check\w*)\b", 'I')
VERIFY = Re(r"\bverify\b", 'I')
# the modes a brief or a message opens with; the first word tells it, as in `Prepare verifier T<id>`
MODE = Re(r"\b(?:(prepar|plan[ _-](?:review|pass|fail)|threat[ -]model|final[ -]review|full[ -]audit|sign[ -]?off)\w*"
          r"|(?:verify|re-?check|review|qc)\b)", 'I')
OPENING = Re(r"[\W_]*(?:mode\W+)?(.*)", "IS")
# a message that tells to check the code of a task, not its plan or drafts, and not at a later time
CHECKS_CODE = Re(
    r"(?:(?:re-?)?verify|verifying(?![^,:]*\b(?:starts|begins|waits|is)\b)|re-?check|review|qc)\b"
    r"(?!\W+(?:[^\s:]*\d[^\s:]*\s+)?(?:(?:the|its|a|this|that)\s+)*(?:\w+\s+)?"
    r"(?:plans?|drafts?|them|these|those|spec|threat model|check set)\b)", "I")
AT_A_LATER_TIME = Re(r"[\W_]*(?:when|once|if|until|after|as soon as)\b", "I")
# lines of variables a brief may open with, each of any length
EXPORTS = Re(r"(?:[\s`]*(?:export[ \t][^\n]*|```\w*[ \t]*)(?:\n|\Z))*")
# the modes that neither write a task's check set nor verify its code
NO_CHECK_SET = ("plan", "threat", "final", "full", "sign")
DOCS_ONLY = Re(r"\bdocs?[ -]only\b", 'I')
# in a row: not negated, and not one part of the task
ROW_DOCS_ONLY = Re(
    r"^(?!.*(?:\b(?:not|never|no|cannot|hardly|partly|mostly)|n't)(?:\s+[\w'-]+){0,3}\s+docs?[ -]only\b)"
    r".*\bdocs?[ -]only\b(?! (?:parts?|half|findings?|items?)\b)", 'I')
# a note says it in the plain form alone, with nothing before or after: any other wording may deny or limit it
DOCS_ONLY_IS = Re(r"[\s*`]*(?::|,|\b(?:is|are)\b|,?\s*DONE(?: gate (?:ok|[\u2713\u2714\u2705]))?[,:]?)?[\s*`]*", 'I')
DOCS_ONLY_OPENS = Re(r"[\s*`]*:[\s*`]*")
DOCS_ONLY_ENDS = Re(
    r"[\s*`]*(?:\((?:no code(?: changed?)?|[\w./-]+\.md(?:(?:,| and) [\w./-]+\.md)*)\)|,? no (?:code|review)(?: needed)?)?"
    r"[\s*`.\u2713\u2714\u2705]*", 'I')
BLANK = Re(r"[\s*`-]*")
DOCS = Re(r"\bdocs?\b", 'I')
REVIEW_WAITS = Re(r"[*`]* review waits:\s*\w", 'I')
CLOSED_BRACKET = Re(r"\([^()]*\)")
# what may stand between a task and its gate without naming another one's state
TO_GATE = Re(r"[\s*`,:;\u2013\u2014-]*(?:DONE\b)?[\s*`,:;\u2013\u2014-]*", 'I')
BATCH_BUILD = Re(r"^\W*build_mode\W+batch\b", 'M')
STAMP = Re(r"[\s*-]*((?:\d{4}-)?\d\d-\d\d )?([01]\d|2[0-3]):([0-5]\d)\b")
DAY = 1440


def minutes_since(hour, minute):
    """Minutes from the last HH:MM on the clock until now; one up to 2 minutes ahead is another clock, not yesterday's."""
    clock = rt.localtime(rt.now())
    gone = (clock.hour * 60 + clock.min - int(hour) * 60 - int(minute)) % DAY
    return 0 if gone >= DAY - NOTE_SLACK else gone


def passed_gates(note, rows, unbuilt=()):
    """The tasks whose DONE gate the note records as passed: those named in the gate's own words, right before it or in
    brackets right after it; none when more stands between the gate and its mark, or the task is not sure. One of the
    `unbuilt` tasks, or one in a closed bracket before the gate, is only mentioned when another is named."""
    passed = []
    for found in GATE.finditer(note):
        if not all(GATE_ROUND.fullmatch(word) or named_tasks(word, rows) for word in re.findall(r"[\w-]+", found[1])):
            continue
        before = note[:found.start()]
        if len(named_tasks(before, rows)) > 1:
            before = SENTENCE_END.split(before)[-1]
        after = re.match(r"\s*\(([\w\s,&+-]*)\)", note[found.end():])
        alone = after and all(named_tasks(word, rows) for word in re.findall(r"[\w-]+", after[1]))
        outside = CLOSED_BRACKET.sub(" () ", before)
        if not named_tasks(outside, rows):
            outside = before
        passed += (named_tasks(found[1], rows) or nearest_tasks(outside, rows, unbuilt)
                   or named_tasks(after[1] if alone else "", rows))
    return passed


def last_tasks(text, rows, unbuilt=()):
    """The last task `text` names and those joined to it, with the text before them and after them. An `unbuilt` task
    is passed over for one named before it, unless it stands right before the end."""
    words = list(task_words(text, rows))
    built = len(words)
    while built and words[built - 1][0] in unbuilt and not TO_GATE.fullmatch(text[words[built - 1][2]:]):
        built -= 1
    run, start = [], len(text)
    words = words[:built or None]
    for task, first, end in reversed(words):
        if run and not (ID_JOIN.fullmatch(text[end:start]) or text[end:start].isspace()):
            break
        run.insert(0, task)
        start = first
    return run, text[:start], text[words[-1][2]:] if words else ""


def nearest_tasks(text, rows, unbuilt=()):
    """The last task `text` names and those joined to it, or none when it is only mentioned (`after T7`)."""
    run, before, _ = last_tasks(text, rows, unbuilt)
    return [] if MENTION.search(before) else run


def review_waits(task, note, rows):
    """Whether the note gives `task`, alone or joined with others, a reason for its review to wait."""
    return any(task in run and not after for found in REVIEW_WAITS.finditer(note)
               for run, _, after in [last_tasks(note[:found.start()], rows)])


def says_docs_only(task, notes, rows):
    """Whether the newest sentence of `notes` on `task` that has the word calls it docs-only in so many words."""
    for note in reversed(notes):
        stamp = STAMP.match(note)
        for said in reversed(SENTENCE_END.split(note[stamp.end():] if stamp else note)):
            found = DOCS_ONLY.search(said)
            if found and task in named_tasks(said, rows):
                before, after = said[:found.start()], said[found.end():]
                run, first, link = last_tasks(before, rows)
                if run:
                    plain = DOCS_ONLY_IS.fullmatch(link)
                else:
                    opens = DOCS_ONLY_OPENS.match(after)
                    run, first, after = last_tasks(after[opens.end():], rows) if opens else ([], before, after)
                    plain = BLANK.fullmatch(before)
                return bool(task in run and plain and BLANK.fullmatch(first) and DOCS_ONLY_ENDS.fullmatch(after)
                            and not re.search(r"\bor\b", said, re.IGNORECASE))
    return False


def notes_on(task, notes, rows):
    """The indexes of the notes that name `task`, the board's keyed lines (`eta:`, `running:`) aside."""
    from ..snippets.board import KEYED
    return [at for at, note in enumerate(notes)
            if task in note and not KEYED.match(note.strip()) and task in named_tasks(note, rows)]


def on_hold(task, rows, notes, on_it):
    """Whether its row, or a sentence about it in the newest note on it, says that the task itself waits or is blocked;
    a held push or commit does not."""
    from ..snippets.board import HOLD
    return any(HOLD.search(row.line) for row in rows if row.id == task) or any(
        task in own_tasks(said, rows) and not OUTWARD.search(said) and (HOLD.search(said) or HELD.search(said))
        for said in SENTENCE_END.split(notes[on_it[-1]] if on_it else ""))


def gate_time(notes, at, began):
    """When the note at `at` was written, or None unless that is sure to be since `began`: a time of day alone can be an
    earlier day's, which a later note shows that then reads as older."""
    def written(note):
        stamp = STAMP.match(note)
        return stamp and not stamp[1] and (rt.now() // 60 - minutes_since(stamp[2], stamp[3])) * 60

    time = written(notes[at])
    if not time or began is None or time + 60 <= began:
        return None
    return None if any((written(note) or time) < time - 600 for note in notes[at + 1:]) else time


TEAM = "ai-dev-team:"


def role(kind):
    """`verifier` for `ai-dev-team:verifier` and a plain `verifier`; an agent of another plugin keeps its full name."""
    kind = str(kind or "")
    return kind[len(TEAM):] if kind.startswith(TEAM) else kind


def opening(text):
    """The part of a brief or message that tells its mode and task, without the variables before it."""
    return text[EXPORTS.match(text).end():][:600]


def mode_of(text, description=""):
    """`prepar` or one of NO_CHECK_SET for an agent that verifies no code yet, else '': by the first words of its brief
    or message, or by the description of its spawn."""
    found = MODE.match(OPENING.match(text)[1]) or MODE.search(description)
    return re.match("[a-z]*", (found[1] or "").lower())[0] if found else ""


# one stretch of an agent's work, from its spawn or a message of the leader to its next end
Turn = namedtuple("Turn", "at mode tasks")
# `seen` is the last sign of work: its last line, or a message about its work the leader sent it since
Agent = namedtuple("Agent", "kind description log seen tasks turns")
PLAN_VERDICT = Re(r"\bplan[ _-](?:pass|fail)", 'I')
# what may stand between the mode a message opens with and the task it is for
ADDRESS = Re(r"(?:[\s*`_:-]|\b(?:the|tasks?|fix(?:es)?|parts?|commit|code|batch|of|for|in|qc|review|verifier"
             r"|round \d+)\b)*", 'I')
# after a task: a sentence about that task, not an address
TOLD_OF = Re(r"[\s*`]*\b(?:is|are|was|were|has|have|will|waits?|stays?|goes|comes)\b", 'I')


def addressed_tasks(text, rows):
    """The tasks a message that opens with a mode is for: those named right after it, else none."""
    text = CLOSED_BRACKET.sub(" ", OPENING.match(text)[1])
    mode, words = MODE.match(text), list(task_words(text, rows))
    if not mode or not words or not ADDRESS.fullmatch(text[mode.end():words[0][1]]):
        return []
    tasks = own_tasks(text[mode.end():], rows)
    if TOLD_OF.match(text, words[len(tasks) - 1][2]):
        return tasks[:1] if len(tasks) > 1 else []
    return tasks


def message_turn(at, text, tasks, rows, before=""):
    """The turn a message starts in an agent that has `tasks` and worked in the mode `before`, or None when it
    changes nothing in its work: a verdict on its test plan, or word of other tasks only. An agent that verifies no code
    yet still does none until a sentence tells it to."""
    opens = MODE.match(OPENING.match(text)[1])
    if PLAN_VERDICT.match(opens[0]) if opens else PLAN_VERDICT.search(text):
        return None
    named = named_tasks(text, rows)
    if not opens and named and tasks and not set(named) & set(tasks):
        return None
    keeps = before in NO_CHECK_SET and not any(
        told_to(CHECKS_CODE, said) and not AT_A_LATER_TIME.match(said) for said in SENTENCE.split(text))
    return Turn(at, mode_of(text) or (before if keeps else ""), addressed_tasks(text, rows) or tasks)


def agents_by_task(transcript, rows):
    """Every developer, verifier and general agent of this session, with the tasks its spawn names."""
    if not rt.isdir(rt.join(transcript[:-6], "subagents")):
        return []
    sent, names = {}, {}

    def message(block, at):
        told = rt.or_dict(block.get("input"))
        if block.get("name") == "SendMessage":
            sent.setdefault(str(told.get("to")), []).append((at or 0, opening(str(told.get("message") or ""))))
        elif block.get("name") == "Agent" and told.get("name"):
            names[block.get("id")] = str(told["name"])
        return False

    report_events(transcript, ['"SendMessage"', '"Agent"'], message)
    found = []
    for kind, description, log, spawn in spawned_agents(transcript):
        if role(kind) not in ("developer", "verifier", "reviewer", "qc", "general-purpose"):
            continue
        began, brief = agent_start(log)
        brief = opening(brief)
        tasks = ((own_tasks if kind == DEVELOPER else built_tasks)(description, rows)
                 or addressed_tasks(brief, rows) or named_tasks(brief, rows))
        told = sent.get(basename(log)[len("agent-"):-len(".jsonl")], []) + sent.get(names.get(spawn, spawn), [])
        turns = [Turn(began, mode_of(brief, description), tasks)]
        for at, text in sorted(told):
            turn = message_turn(at, text, tasks, rows, turns[-1].mode)
            if turn:
                turns.append(turn)
        seen = max([rt.getmtime(log) if os.path.exists(log) else 0, *(turn.at for turn in turns[1:])])
        if began is None:
            turns[0] = turns[0]._replace(at=seen)
        found.append(Agent(kind, description, log, seen, tasks, turns))
    return found


def tasks_without_review(data, root, transcript, running):
    """(task, round) of the rows whose DONE gate this session passed and that none of its agents verifies in this round;
    at most as many as verifiers may still start. Whatever is not sure counts as verified."""
    slots = free_verifiers(root, running)
    if not slots or hands_over(data, transcript) or not may_spawn(data, running):
        return []
    if BATCH_BUILD.search(read_optional(rt.join(root, ".ai-dev-team/project-profile.md")) or ""):
        return []
    asked = read_blocks(data).split()
    rows, notes = read_board(root)
    rows = [row for row in rows if row.task and TASK_WORD.fullmatch(row.id)]
    unbuilt = {row.id for row in rows if row.cells.get("status", "").lower().startswith("todo")
               and not has_text(rt.join(root, ".ai-dev-team/workspace/04_dev_%s.md" % row.id))}
    gates = [(at, passed_gates(note, rows, unbuilt)) for at, note in enumerate(notes) if GATE.search(note)]
    began = session_began(transcript) if gates else None
    agents, missing = None, []
    for row in rows:
        task, passed = row.id, [at for at, tasks in gates if row.id in tasks]
        status, turn = row.cells.get("status", ""), len(passed)
        start = gate_time(notes, passed[-1], began) if passed else None
        if (start is None or not BUILT_STATUS.match(status) or REVIEW_OVER.match(status)
                or sum(other.id == task for other in rows) > 1 or "review:%s:%d" % (task, turn) in asked
                or task.startswith("POLISH-") or own_row(task, notes, "leftover") or ROW_DOCS_ONLY.search(row.line)
                or DOCS.search(row.cells.get("tags", "") + " " + row.cells.get("owner", ""))):
            continue
        on_it = notes_on(task, notes, rows)
        if (on_hold(task, rows, notes, on_it)
                or any(review_waits(task, note, rows) for note in notes[passed[-1] if turn > 1 else 0:])
                or says_docs_only(task, [notes[at] for at in on_it], rows)):
            continue
        if agents is None:
            agents = agents_by_task(transcript, rows)
        if not reviewed(task, start, agents, [agent.log for agent in running]):
            missing.append((task, turn))
    return missing[:slots]


def verifies(kind, mode):
    """Whether the work of an agent in this mode counts as a check of the code. Of the agents of a run that began before
    the verifier all but a qc that prepares count, whose modes their briefs did not fix."""
    return not mode if kind == "verifier" else kind != "qc" or mode != "prepar"


def reviewed(task, start, agents, running):
    """Whether an agent of this session verifies `task`, or did since `start`, or a developer works on it.

    The round starts with the developer's last sign of work when that is before the gate note, which may come late or
    say the gate again. A verifier that runs is at work on what it was last told of the task, whatever list it sent
    meanwhile; one that ended counts when its spawn or a message to it came in this round, so that the end of its run
    on the parts before a fix is no verdict on the fix."""
    start = min(start, max((agent.seen for agent in agents if agent.kind == DEVELOPER and task in agent.tasks),
                           default=start))
    for agent in agents:
        kind, at_work = role(agent.kind), agent.log in running
        if kind == "developer":
            if at_work and task in agent.tasks:
                return True
            continue
        if kind == "general-purpose" and not (VERIFY.search(agent.description) or REVIEW_WORD.search(agent.description)):
            continue
        late = kind != "verifier" and agent.seen >= start
        on_it = [turn for turn in agent.turns if not turn.tasks or task in turn.tasks]
        turns = [turn for turn in on_it if turn.at >= start or late and turn is agent.turns[-1]]
        if any(verifies(kind, turn.mode) for turn in turns + on_it[-1:] * at_work):
            return True
    return False


def review_missing(data, root, transcript, running):
    """The send-back for those tasks, once per task and round, or None."""
    asked = [task for task, turn in tasks_without_review(data, root, transcript, running)
             if may_block(data, "review:%s:%d" % (task, turn), 1)]
    return REVIEW_REASON.format(tasks=", ".join(asked), first=asked[0]) if asked else None


LATE_REASON = (
    "ai-dev-team leader guard (COST-34, COST-35): past the time the board's `eta:` line gives: {tasks}. In this turn "
    "rewrite that line with new times and tell the user, in one line, what the time goes to, the speed-up you apply "
    "now and the new finish. Asked once per task and time.")
LATE_AFTER = 5
# further back than this, a time of day reads as one still to come
LATE_MAX = 360
ETA = Re(r"\beta[*_]*:[\s*_]*~?\d\d?:\d\d\b(?:\W*\(((?:[^()]|\([^()]*\))*))?", 'I')
ETA_OWN = Re(r"[\s>*_-]*eta[*_]*:", 'I')
ETA_BASIS = Re(r"\bbasis:", 'I')
DUE = Re(r"[*_`]*[ \t]+~?([01]\d|2[0-3]):([0-5]\d)\b")
NOT_RUNNING = Re(
    r"\W*(?:(?:done|dropped|merged|cancel\w*|blocked|held|on hold|paused|deferred|superseded|finished|completed?"
    r"|committed|approved|closed)\b|[\u2713\u2714\u2705])", 'I')


def due_times(line, rows):
    """{task: (hour, minute)} of an `eta:` line, by its bracket up to the basis."""
    bracket = ETA_BASIS.split(ETA.search(line)[1] or "")[0]
    times = {}
    for task, _, end in task_words(bracket, rows):
        due = DUE.match(bracket, end)
        if due:
            times[task] = due.groups()
    return times


def overdue_tasks(data, root, transcript):
    """(task, `HH:MM`) of the open rows past the time the newest `eta:` line gives them.

    The line edited in place stands anywhere among the notes, so a dated note that gives an ETA counts as newer when
    it was written after that time or gives the task one that is not past.
    """
    if hands_over(data, transcript):
        return []
    rows, notes = read_board(root)
    lines = [note for note in notes if ETA.search(note)]
    if not lines:
        return []
    line = ([note for note in lines if ETA_OWN.match(note)] or lines)[-1]
    dated = next((note for note in reversed(lines) if STAMP.match(note)), None)
    written = minutes_since(*STAMP.match(dated).groups()[1:]) if dated else DAY
    newer = due_times(dated, rows) if dated else {}

    def late(due):
        return LATE_AFTER < minutes_since(*due) <= LATE_MAX

    found = []
    for task, due in due_times(line, rows).items():
        status = [row.cells.get("status", "") for row in rows if row.id == task and row.task]
        if (late(due) and written > minutes_since(*due) and late(newer.get(task, due))
                and all(text and not NOT_RUNNING.match(text) for text in status)):
            found.append((task, ":".join(due)))
    return [pair for pair in found if not on_hold(pair[0], rows, notes, notes_on(pair[0], notes, rows))]


def overdue(data, root, transcript):
    """The send-back for those tasks, once per task and time, or None."""
    asked = [pair for pair in overdue_tasks(data, root, transcript) if may_block(data, "late:%s@%s" % pair, 1)]
    return LATE_REASON.format(tasks=", ".join("%s %s" % pair for pair in asked)) if asked else None


def resumes_workflow(data):
    """A Workflow call that goes on with an earlier run: only the session that started the run can resume it."""
    return data.get("tool_name") == "Workflow" and bool(tool_input(data).get("resumeFromRunId"))


def resume_agents(root):
    return RESUME_AGENTS.format(bin=team_bin(), root=root)


def spawn_denied(data):
    """A leader Agent call for an ai-dev-team agent without an explicit model."""
    ti = tool_input(data)
    return str(ti.get("subagent_type") or "").startswith("ai-dev-team:") and not ti.get("model")


TEAM_CHROME_REASON = (
    "ai-dev-team leader guard (COST-5, dev-team final report): this project's team Chrome still runs at the final "
    "report. Close it first: `$TEAM_BIN/team-browser.sh stop` (with TEAM_STATE exported; the profile keeps its "
    "sign-ins and the next check starts it again), then send the report.")


def process_lines():
    import subprocess
    done = subprocess.run(
        [program("ps"), "-ww", "-eo", "args="], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=5)
    return done.stdout.decode("utf-8").splitlines()


def team_chrome_running(root):
    """True when the team Chrome whose profile the run's state names (written by team-browser.sh start) runs.

    Its main process is matched by the profile path, never by a pid file, so a reused pid is never taken for it.
    """
    profile = (read_optional(rt.join(root, ".ai-dev-team/team-chrome")) or "").strip()
    if not profile:
        return False
    flag = "--user-data-dir=%s " % profile
    return any(flag in line + " " and "--type=" not in line for line in process_lines())


CHECKPOINT_REASON = (
    "ai-dev-team leader guard (dev-team SKILL, Unattended runs, Watchdog): agents of this session are still running "
    "and no checkpoint is armed, so nothing wakes you if one hangs. Before ending the turn arm one checkpoint: "
    "ScheduleWakeup (delaySeconds ~300, prompt `watchdog checkpoint: check running agents, post the board line`). At "
    "each checkpoint an agent with no new output for ~20 minutes, or a test or build older than its timeout, is "
    "stuck — stop it and brief a fresh agent from its notes.")
END_CLEAN_REASON = (
    "ai-dev-team leader guard (COST-22, COST-39, dev-team Phase 6): the final report goes out without the end-of-run "
    'cleanup, or that call failed or cleaned another folder. Run `"{bin}/rule-checks.sh" end-clean "{root}" --fix` '
    "now, its last output line kept (the run's build output and leaked processes go, however much disk is free); "
    "what it could not remove goes through `disk --fix` or `clean-task`, never a hand-written `rm` or a step for the "
    "user. Then send the 🏁 report with the space it freed.")

DIGEST_REASON = (
    "ai-dev-team leader guard (COST-22, dev-team Phase 6): every row of {board} is finished, but the batch's digest "
    "entry was not written since the last 🏁 report. Write or update this batch's entry in {history} with the Edit or "
    "Write tool (format: dev-team `references/team-paths.md` §6), then send the report.")

DOUBT_REASON = (
    "ai-dev-team leader guard (COST-22, dev-team Phase 6): no row of the boards is plainly open, but these rows do "
    "not read as finished, so the batch's digest entry is not asked for and nothing of it is cleaned: {rows}. On the "
    "board, {fix}. Then send the report.")


def batch_finished(root):
    """Whether every task row of the workspace's boards is finished, with at least one, and the rows in doubt.

    Those alone stand against it: no row is plainly open, but their status does not read as finished.
    """
    from ..snippets import row_states
    finished, doubts = 0, []
    for board in boards_of(root):
        done, still_open, doubt = row_states(rt.read_text_ignore(board))
        if still_open:
            return False, []
        finished += done
        doubts += doubt
    return finished > 0 and not doubts, doubts


DIGEST = "memory/history.md"


def writes_digest(block, _at=None):
    """Whether a tool call in the transcript writes the digest."""
    call = block.get("input") or {}
    if block.get("name") in EDITS:
        return str(call.get("file_path") or "").endswith(DIGEST)
    if block.get("name") != "Bash":
        return False
    command = str(call.get("command") or "")
    return any(path.endswith(DIGEST) for path in command_writes(command, "", assignments(command))) or (
        inline_code_writes(command) and DIGEST in command)


def digest_written(root, transcript):
    """The digest exists and was written after the previous 🏁 report."""
    def hit(block, at):
        try:
            return writes_digest(block)
        except Exception:
            return False

    return since_final(report_events(transcript, ["history.md"], hit)) and os.path.isfile(
        rt.join(root, ".ai-dev-team/" + DIGEST))


PRUNE_REASON = (
    "ai-dev-team leader guard (COST-22): the archive folder {left} is still on disk and no prune of this session ran "
    "on {state} since it was archived, or since the 5 minutes after its last change, in which a prune leaves it "
    'alone. Run `"{bin}/rule-checks.sh" prune-archives "{state}"` once, in the foreground with its last output line '
    "kept, then repeat this call: it deletes every archive whole, committed or not, so first move out what an open "
    "row still needs. What it keeps and names blocks nothing after that.")


def folder_changed(info):
    """When the folder itself last changed; a rename counts, where the system records it."""
    return info.st_mtime if os.name == "nt" else float(info.st_ctime_ns // 10 ** 9)


def starts_team_work(data):
    """A call that starts agents of the team: a spawn of one, or a Workflow run."""
    kind = str(tool_input(data).get("subagent_type") or "")
    return data.get("tool_name") == "Workflow" or kind.startswith("ai-dev-team:")


def unpruned_archive(data, root):
    """An archive that waits for a prune of the session, for a call that starts team agents."""
    if not starts_team_work(data):
        return None
    state = rt.join(root, ".ai-dev-team")
    archives = [
        (name, folder_changed(os.lstat(rt.join(state, name))))
        for name in sorted(rt.listdir(state))
        if ARCHIVE_STAMP.fullmatch(name) and is_real_dir(rt.join(state, name))]
    if not archives:
        return None
    left = unpruned(str(data.get("transcript_path") or ""), root, archives, archive_settle())
    return rt.join(state, left) if left else None


def is_real_dir(path):
    return os.path.isdir(path) and not os.path.islink(path)


LEFTOVER_REASON = (
    "ai-dev-team leader guard (COST-22, dev-team `references/team-paths.md` §6): {left} is left of an old batch. Run "
    '`"{bin}/rule-checks.sh" prune-archives "{state}" --close`, then go on: it finishes an interrupted close and '
    "makes a lone board 02_tasks.md. With several boards (here: {boards}) add the one this session works from as the "
    "last argument, or `all` when none of them runs: the others close once their open rows are on 02_tasks.md. It "
    "moves nothing it cannot read for sure and names the lines to fix. While another session still works from a "
    "board, add the note `- in use: <session>, <HH:MM>` to it instead: spawns go on for 30 minutes, and a 🏁 report "
    "names each board that stays.")


def boards_of(root):
    """The boards of the workspace, 02_tasks.md among them."""
    from ..snippets import is_second_board
    ws = rt.join(root, ".ai-dev-team/workspace")
    return [rt.join(ws, name) for name in rt.listdir(ws) if name == "02_tasks.md" or is_second_board(name)]


def left_boards(root):
    return [path for path in boards_of(root) if basename(path) != "02_tasks.md"]


def leftover_reason(root, left):
    try:
        boards = ", ".join(sorted(basename(path) for path in boards_of(root)))
    except Fail:
        boards = ""
    return LEFTOVER_REASON.format(left=left, state=rt.join(root, ".ai-dev-team"), bin=team_bin(), boards=boards)


def unfinished_close(root):
    """The folder of a close that did not end, or None."""
    closing = rt.join(root, ".ai-dev-team/closing")
    return closing if os.path.isdir(closing) else None


def leftover_board(data, root):
    """What a close still has to end, for a call that starts team agents, or None.

    A second board waits while something can be using it: an agent of this session or a Workflow run of any goes on,
    another session or its agent wrote its transcript lately, a board says it is in use, or the notes of a task only
    that board lists changed lately.
    """
    from ..snippets import in_use
    if not starts_team_work(data):
        return None
    closing = unfinished_close(root)
    if closing:
        return closing
    ws = rt.join(root, ".ai-dev-team/workspace")
    main = rt.join(ws, "02_tasks.md")
    boards = left_boards(root)
    transcript = str(data.get("transcript_path") or "")
    if (not boards or any(in_use(board) for board in boards + [main]) or running_agents(transcript)
            or workflow_runs(transcript) or other_session_active(transcript)):
        return None
    current = current_text(main)
    old = "".join(current_text(board) for board in boards)
    for name in rt.listdir(ws):
        if name.startswith("04_dev_") and name.endswith(".md"):
            cell = "| %s |" % name[len("04_dev_"):-len(".md")]
            if cell in old and cell not in current and changed_lately(rt.join(ws, name)):
                return None
    return boards[0]


def changed_lately(path):
    return rt.now() - rt.getmtime(path) < RECENT


def other_session_active(transcript):
    """Whether another session of the project, one of its agents or its Workflow run wrote a transcript lately."""
    sessions, own = dirname(transcript), basename(transcript).replace(".jsonl", "")
    for name in rt.listdir(sessions):
        path = rt.join(sessions, name)
        if name.replace(".jsonl", "") == own:
            continue
        if name.endswith(".jsonl"):
            if changed_lately(path):
                return True
            continue
        agents = rt.join(path, "subagents")
        try:
            logs = [rt.join(agents, log) for log in rt.listdir(agents) if log.endswith(".jsonl")]
        except Fail:
            logs = []
        if any(changed_lately(log) for log in logs) or workflow_runs(path + ".jsonl"):
            return True
    return False


BOARD_REASON = (
    "ai-dev-team guard (COST-22, technical-design board rules): {file} would be a second board, which keeps the "
    "batch from ever closing. Add the rows to {board} with the Edit tool (new IDs; `02_tasks-log.md` holds old "
    "notes); a new, unrelated request closes the batch instead (dev-team Phase 0 step 3).")


def second_board(data, root):
    """The second board file a Write, Edit or shell write would create in a workspace; an existing one stays
    editable."""
    from ..snippets import is_second_board
    if data.get("tool_name") == "Bash":
        command = command_of(data)
        if "02_tasks" not in command:
            return None
        # `touch` creates its files too, and only here does that count as a write
        command = command.replace("touch ", "truncate ")
        state = rt.join(root, ".ai-dev-team")
        assigned = assignments(command)
        for name, value in (("TEAM_WS", rt.join(state, "workspace")), ("TEAM_STATE", state)):
            if "$" in assigned.get(name, "$"):
                assigned[name] = value
        targets = command_writes(command, project_cwd(data), assigned)
    else:
        targets = [target for target in [tool_target(data)] if target]
    for target in targets:
        if (dirname(target).endswith("/.ai-dev-team/workspace") and is_second_board(basename(target))
                and "$" not in target and "*" not in target and not os.path.exists(target)):
            return target
    return None


FINAL_MAX_BLOCKS = 3  # how often one check sends back a 🏁 report, whatever its wording, until one goes out


def blocks_file(data):
    return rt.join(rt.gettempdir(), "ai-dev-team-final-" + session(data))


def read_blocks(data):
    try:
        return rt.read_text(blocks_file(data))
    except Fail:
        return ""


def may_block(data, check, most):
    """Counts one more send-back of a turn's end by `check`; False when it has had `most` since the last 🏁 report."""
    stored = read_blocks(data)
    if stored.split().count(check) >= most:
        return False
    try:
        rt.write_text(blocks_file(data), stored + check + "\n")
    except Fail:
        return False
    return True


def without(kept, mark):
    """The lines of a blocks file but those that open with `mark`."""
    return "".join(line for line in kept.splitlines(True) if not line.startswith(mark))


def steps_done(kept, root, transcript):
    """Whether the clean-up ran and the digest was written for the report that goes out now."""
    return (
        "ok:clean\n" in kept or end_clean_ran(transcript, root),
        "ok:digest\n" in kept or digest_written(root, transcript))


def team_work_since_report(transcript):
    """Whether the leader started or resumed an agent after its previous 🏁 report."""
    tools = ("Agent", "Workflow", "SendMessage")
    return since_final(report_events(
        transcript, ['"%s"' % tool for tool in tools], lambda block, at: block.get("name") in tools))


def keep_steps_for_hand_off(data, root, transcript):
    """A 🏁 report that passed its checks and is sent back for the hand-off: its steps count for the next report too,
    unless team work comes between the two."""
    if not final_text(data, transcript).lstrip().startswith("🏁"):
        return
    kept = read_blocks(data)
    cleaned, written = steps_done(kept, root, transcript)
    steps = without(kept, "ok:") + "handed:clean\n" * cleaned + "handed:digest\n" * written
    rt.write_text(blocks_file(data), steps)


def final_checks(data, root, transcript, out):
    """The 🏁 report checks: team Chrome closed, end-clean run, digest of a finished batch written, a board that stays
    named. Returns True when sent back.

    They also run on a stop the hook already sent back, since a hang-up send-back keeps stop_hook_active on for the
    rest of the work.
    """
    text = final_text(data, transcript)
    if not text.lstrip().startswith("🏁"):
        return False
    state = rt.join(root, ".ai-dev-team")
    unnamed = [path for path in left_boards(root) if basename(path) not in text]
    left = unfinished_close(root) or (unnamed[0] if unnamed else None)
    # a report sent back is the next one's "previous report" in the transcript, so a step seen done is kept here
    kept = read_blocks(data)
    if "handed:" in kept:
        kept = without(kept, "handed:") if team_work_since_report(transcript) else kept.replace("handed:", "ok:")
        rt.write_text(blocks_file(data), kept)
    cleaned, written = steps_done(kept, root, transcript)
    finished, doubts = (False, []) if written else batch_finished(root)

    def sent_back(check):
        return may_block(data, check, FINAL_MAX_BLOCKS)

    if team_chrome_running(root) and sent_back("chrome"):
        why = TEAM_CHROME_REASON
    elif not cleaned and sent_back("clean"):
        why = END_CLEAN_REASON.format(bin=team_bin(), root=root)
    elif left and sent_back("board"):
        why = leftover_reason(root, left)
    elif doubts and sent_back("doubt"):
        from ..snippets import DOUBT_FIX
        why = DOUBT_REASON.format(rows=", ".join(doubts), fix=DOUBT_FIX)
    elif finished and sent_back("digest"):
        why = DIGEST_REASON.format(board=rt.join(state, "workspace/02_tasks.md"), history=rt.join(state, DIGEST))
    else:
        return False
    steps = read_blocks(data)
    for step, done in (("ok:clean\n", cleaned), ("ok:digest\n", written)):
        if done and step not in steps:
            steps += step
    try:
        rt.write_text(blocks_file(data), steps)
    except Fail:
        pass
    out.block(why)
    return True


def stop_check(data, out):
    """Stop hook: the leader may not end a turn with agents running and no checkpoint armed, with a task in build
    without a verifier that prepares its checks, or with heavy work held for a quiet machine; with or without agents,
    not with a built task that gets no review or one past its time."""
    transcript = str_or(data.get("transcript_path"), "")
    if not transcript.endswith(".jsonl") or not leading_run(data, True):
        return
    # the same lookup as PreToolUse
    root = find_run_root(data)
    if not root or guard_off(root) or hotfix_active(data):
        return
    agents = running_work(data, transcript)
    try:
        held = hold_sent_back(data, transcript)
    except Exception:
        held = None
    again = bool(data.get("stop_hook_active"))
    if not agents and not held:
        if final_checks(data, root, transcript, out):
            return
        if not again and handoff_nudge(data, transcript, out):
            keep_steps_for_hand_off(data, root, transcript)
            return
    reasons = [held] if held else []
    if agents and not again and not checkpoint_armed(transcript):
        reasons.append("%s Running: %s." % (CHECKPOINT_REASON, join_names(agents, 6)))
    # these two have a cap per task, so a stop already sent back cannot loop on them
    checks = [lambda: review_missing(data, root, transcript, agents), lambda: overdue(data, root, transcript)]
    if not again:
        checks.insert(1, lambda: prepare_missing(data, root, transcript, agents))
    for check in checks:
        try:
            missing = check()
        except Exception:
            continue  # an unreadable agent file never lifts the checkpoint rule
        if missing:
            reasons.append(missing)
    if reasons:
        out.block("\n\n".join(reasons))


# ---------------------------------------------------------------------------------------------------------------
# hang-up mode: the Stop check and the permission answers

ASKS_USER = Re(
    r"\?\s*(?:\*+|`+|\)+)?\s*$|^\s*(?:\*\*)?(?:needs your decision|cần (?:anh|bạn|chị|em) (?:quyết|chọn|xác nhận"
    r"|trả lời))", 'IM')
# a mid-run message that parks work on the away user, wherever it stands in the message
WAITS_ON_USER = Re(
    r"\b(?:chờ|đợi) (?:anh|bạn|chị|em|user|người dùng) (?:quyết|chọn|xác nhận|duyệt|trả lời)"
    r"|\bwaiting (?:for|on) (?:your|the user'?s?) (?:decision|answer|approval|confirmation|reply)"
    r"|\byou (?:need|have) to (?:decide|choose|confirm|approve)\b", 'I')
NEGATED_BEFORE = Re(
    r"\b(?:no|nothing|none|không(?: còn| có)?(?: gì| mục nào| việc nào)?)\s+(?:[^\s,.;:!?]+\s+){0,3}$", 'I')


def says(pattern, text):
    """Whether `text` holds the phrase, a negated one ("nothing is waiting for your decision") aside."""
    return any(not NEGATED_BEFORE.search(text[:m.start()]) for m in pattern.finditer(text))


def waits_on_user(text):
    """Whether the message parks work on the user."""
    return says(WAITS_ON_USER, text)


# `(?=(…))\1` never gives back what it took: "remaining items: none" must not match as "remaining"
LEFT_HEADING = Re(
    r"^[\s#>*\-\d.]*(?:\*\*)?(?:next steps?"
    r"|follow-?ups?|remaining(?=((?: items| work)?))\1|open items?|deferred|not done"
    r"|(?:việc )?còn lại|(?:việc |các mục )?chưa làm)\b(?![\s\d]*(?:applied|done|run|đã)\b)"
    r"(?![\s*:—-]*[(_]?(?:none|nothing|n/a|0|không có|không còn)(?![^\W_]))", "I")
LEFT_COUNT = Re(r"\b[1-9]\d* (?:mục|việc) chưa làm", 'I')
LEFT_KNOWN = Re(r"\bknown\b|\bđã biết\b", 'I')
HEAD_END = Re(r":(?=[\s*_]|$)")
LEFT_PHRASE = Re(
    r"\bwhen you(?:\'re| are)? back,? (?:please )?(?:decide|choose|pick)\b|\bquay lại,? (?:hãy )?chọn\b"
    r"|\b(?:want me to|shall (?:i|we)|should (?:i|we)|do you want|would you like|if you(?:\'d| would)? (?:like"
    r"|want),? i can"
    r"|let me know if)\b"
    r"|\b(?:(?:anh|bạn|chị|em) có muốn|muốn tôi|có cần tôi|nếu (?:anh|bạn|chị|em) muốn)\b"
    r"|^[\s>*-]*có muốn\b|\blàm tiếp\b[^\n]*\?", 'I')
# each needs its place or its next word: "fix: pick any free port" and "bộ lọc đơn chờ duyệt" are work, not offers
LEFT_OFFER = Re(
    r"\b(?:for you to|you (?:need|have) to) decide\b|\bleft for you to\b"
    r"|\bwaiting (?:for|on) (?:your (?:decision|answer|approval|confirmation|reply)|the user'?s? decision)"
    r"|\b(?:chờ|đợi) (?:anh|bạn|chị|em) (?:quyết|chọn|xác nhận|duyệt|trả lời)"
    r"|\b(?:để|chờ|đợi) (?:anh|bạn|chị|em|user|người dùng) quyết"
    r"|(?:^[\s>#*-]*|[.!;\u00b7]\s+)(?:waiting (?:for|on) the user|(?:chờ|đợi) (?:user|người dùng)\b)"
    r"|\b(?:pick|choose|select) (?:any|one|some|which(?: ones?)?|what)(?=[ \t]*(?:[)*:.,;!?]|$|of (?:these|them)\b"
    r"|you\b|to (?:build|do|fix|run|start|take)\b))"
    r"|\btell me (?:if|what|when|whether|which)\b|\blet me know\b|\bsay (?:the word|which)\b|\bup to you\b"
    r"|\byour (?:call|choice|pick)(?=\s*(?:[)*:.,;!?]|$))"
    r"|\b(?:awaiting|awaits|pending|needs) your (?:answer|approval|choice|confirmation|decision|go|input|ok|reply)\b"
    r"|\bfor your (?:approval|decision|choice)\b"
    r"|\b(?:đề xuất|gợi ý|khuyến nghị|kiến nghị)\b[^\n.;:]{0,20}\bchờ (?:phê )?(?:duyệt|quyết|chọn|xác nhận)"
    r"|(?:^|[(:\u2013\u2014-])[\s*_]*(?:mời |nhờ |xin )?(?:anh|bạn|chị|em) (?:hãy )?(?:chọn|quyết|duyệt)"
    r"(?=\s*(?:[)*:.,;!?]|$|một\b|mục\b|nào\b|giúp\b))"
    r"|\b(?:mời|nhờ|xin) (?:anh|bạn|chị) (?:chọn|quyết|duyệt)\b|\bcho (?:tôi|mình|em) biết\b", 'I')
# these also describe the product ("orders waiting for the user's confirmation"): they count in a heading or beside
# a word of the run
LEFT_MAYBE = Re(
    r"\bwaiting (?:for|on) the user'?s? (?:answer|approval|confirmation|reply)|\bfor you to (?:choose|pick)\b"
    r"|\byou (?:need|have) to (?:choose|confirm|approve)\b"
    r"|\b(?:chờ|đợi) (?:user|người dùng) (?:chọn|xác nhận|duyệt|trả lời)|\bđể (?:anh|bạn|chị|em) chọn", 'I')
RUN_WORD = Re(
    r"\b(?:proposals?|suggestions?|recommendations?|options?|follow-?ups?|push|release|merge|deploy(?:ment)?|scope)\b"
    r"|\b(?:đề xuất|gợi ý|khuyến nghị|kiến nghị|phương án|phát hành)\b", 'I')
# in a heading these name a part of the report or the product ("Commits:", "Delete account:"), so only their own line
# counts; a commit with its hash (in backticks: `""` after QUOTED) names finished work
LINE_WORD = Re(
    r"\b(?:migrations?|delet(?:e|ing|ion)|remov(?:ing|al)|dropping|xoá|xóa)\b"
    r"|\bcommits?\b(?!\s*(?:[0-9a-f]{7,40}\b|\"\"))", 'I')
REPORT_HEADING = Re(
    r"\s*#+[ \t].*|\s*\*\*[^*]*(?:\*\*[\s:]*|:\*\*.*|\*\*:.*)|(?!\s*[-*+]\s)[^:]*:[\s*_]*")
# a label of the product is quoted; a line that is all code is the leader's status line
QUOTED = Re(r"\"[^\"\n]*\"|\u201c[^\u201d\n]*\u201d|(?<=\w )`[^`\n]*`")
LEFT_EXEMPT = Re(r"\b(?:held|blocked|needs user)\b|giữ (?:lại|chờ)|bị chặn|đã (?:làm|chạy|xong|sửa)", 'I')
CLOSING_QUESTION = Re(r"\?[\s*`)]*$")
LEFT_MAX_BLOCKS = 10  # more than FINAL_MAX_BLOCKS: each round may be real work the last report left

HANGUP_ASK_REASON = (
    "ai-dev-team hang-up: the user is away and no question may reach them until /iam-back. Take the Recommended "
    "option yourself, log it in decisions.md (`confirm-on-return` when it narrows access or is hard to undo) and go "
    "on; an outward or irreversible step is added to `held for user:` on the board instead. What the user meant by "
    "their words is never guessed (BASE-52): that part waits as `blocked: needs user` on the board and other work "
    "goes on.")
HANGUP_STOP_QUESTION = (
    "ai-dev-team hang-up: this turn asks the user or lists work waiting on them, but they are away until /iam-back. "
    "Do not ask: take the Recommended option for each reversible in-project choice, log it in decisions.md and go on "
    "in this turn. Decisions already logged are not waiting; an outward or irreversible step stays only on the "
    "board's `held for user:` line and a point whose meaning only the user knows (BASE-52) only as `blocked: needs "
    "user`, never in a progress message.")
HANGUP_STOP_HANDOFF = (
    "ai-dev-team hang-up: the /hangs-up hand-off is still open and this turn ends without the ready message, so "
    "hang-up mode never switches on and the user is not told. If nothing needs the user any more, end with the ready "
    "message now, opening with `✅`, in the user's language; if an answer is still missing, end with that question "
    "instead.")
HANGUP_STOP_IDLE = (
    "ai-dev-team hang-up: the turn ends with nothing running and no checkpoint armed. Start the next ready task, or "
    "arm a checkpoint (ScheduleWakeup) while agents work; end idle only with the final report, which opens with `🏁`.")
HANGUP_STOP_LEFTOVERS = (
    "ai-dev-team hang-up (`ai-dev-team:hangs-up` → Keep working): this 🏁 report leaves work of the request unfinished "
    "or asks the user about more work, but they are away until /iam-back and the session would sit idle. Finish what "
    "the request needs with the Recommended option, logged in `decisions.md`; a confirmed defect is fixed in its "
    "task's round or the leftover batch (COST-30), and a blocker or a confirmed major the run caused is never only "
    "listed. Proposals nobody asked for, minors of the final review and older defects found after that batch are "
    "listed as known and not built, never as a question. Only steps that `references/hang-up.md` item 5 never decides "
    "while away stay open, on lines that say `held for user` or `blocked: needs user` (what the user meant by their "
    "words, BASE-52, included). The next 🏁 report is checked the same way.")
HANGUP_HOLD = (
    "ai-dev-team hang-up: an outward or out-of-project step is never approved for the user while they are away. Add "
    "it once to `held for user:` on the board and continue with other work.")


def offers_work(line, section):
    """Whether a line of a final report under the heading `section` offers the user work or waits for them, and does not
    describe the product.
    """
    line = QUOTED.sub('""', line)
    if LEFT_PHRASE.search(line) or says(LEFT_OFFER, line):
        return True
    if RUN_WORD.search(line) or LINE_WORD.search(line) or RUN_WORD.search(section):
        return says(LEFT_MAYBE, line)
    return bool(REPORT_HEADING.fullmatch(line)) and says(LEFT_MAYBE, HEAD_END.split(line, 1)[0])


def left_for_user(text):
    """The first line of a 🏁 report that leaves work unfinished or offers the away user more of it (a closing
    question included), or ''."""
    lines = [line for line in text.splitlines() if line.strip()]
    section = ""
    for line in lines:
        if REPORT_HEADING.fullmatch(line):
            section = HEAD_END.split(line, 1)[0]
        if LEFT_EXEMPT.search(line):
            continue
        unfinished = ((LEFT_HEADING.match(line) or LEFT_COUNT.search(line))
                      and not LEFT_KNOWN.search(HEAD_END.split(line, 1)[0]))
        if unfinished or offers_work(line, section):
            return line.strip()[:160]
    if len(lines) > 1 and CLOSING_QUESTION.search(lines[-1]) and not LEFT_EXEMPT.search(lines[-1]):
        return lines[-1].strip()[:160]
    return ""


def hangup_stop(data, out):
    """Hang-up mode's own end-of-turn check. Returns True when sent back.

    Hand-off: a message opening with ✅ switches the mode on; one that neither does that nor waits on the user is sent
    back once. Active: so is a turn that ends with a question or idle; a 🏁 report that leaves work for the user to pick
    up to LEFT_MAX_BLOCKS times, also on a stop the hook already sent back.
    """
    state = hangup_state(data)
    if state is None:
        return False
    transcript = str_or(data.get("transcript_path"), "")
    if not transcript.endswith(".jsonl"):
        return False
    text = final_text(data, transcript)
    opened = text.lstrip()
    asks = ASKS_USER.search(text.strip()[-600:])
    if state == "handoff":
        if opened.startswith("✅"):
            write_hangup(data, "active")
            return False
        if data.get("stop_hook_active") or opened.startswith("⏳") or asks:
            return False
        out.block(HANGUP_STOP_HANDOFF)
        return True
    left = left_for_user(text) if opened.startswith("🏁") else ""
    # before the stop_hook_active test, so a report sent back once is checked again; the count ends a loop
    if left and may_block(data, "left", LEFT_MAX_BLOCKS):
        out.block('%s Matched line: "%s"' % (HANGUP_STOP_LEFTOVERS, left))
        return True
    if data.get("stop_hook_active"):
        return False
    if not opened.startswith("🏁") and (asks or waits_on_user(text)):
        out.block(HANGUP_STOP_QUESTION)
        return True
    if opened.startswith(("🏁", "🔄")) or running_work(data, transcript) or checkpoint_armed(transcript):
        return False
    if not (leading_run(data, True) and handoff_nudge(data, transcript, out)):
        out.block(HANGUP_STOP_IDLE)
    return True


def project_cwd(data):
    return rt.abspath(cwd_or(data))


def project_root(data):
    cwd = project_cwd(data)
    return git_toplevel(rt.join(cwd, ".")) or cwd


# the last lines are network writes and remote copies: an upload or a write method, a copy to `host:`, a remote command
OUTWARD_BASH = Re(
    r"\bgit\s+push\b|\bgh\s+(?:pr\s+(?:create|merge|close|comment|edit|review)|release|repo\s+(?:create|delete)"
    r"|issue\s+(?:create|close|comment|edit)|api\s+graphql\b[^|;&\n]*(?:\bmutation\b|--input\b)"
    r"|api\s+(?!graphql\b)[^|;&\n]*\s(?:-X\s*(?:POST|PUT|PATCH|DELETE)|-[fF]\b|--field\b|--raw-field\b|--input\b))"
    r"|\bsudo\b|\b(?:npm|pnpm|yarn)\s+publish\b"
    r"|\bcargo\s+publish\b|\bkubectl\s+(?:apply|delete|edit|patch|scale|rollout)\b|\bhelm\s+(?:install|upgrade"
    r"|uninstall)\b"
    r"|\bterraform\s+(?:apply|destroy)\b|\bdocker\s+push\b|\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*\s+(?:-\S+\s+)*(?:/|~"
    r"|\$HOME)\s*(?:$|[;&|])"
    r'''|\bcurl\b[^|;&\n]*\s(?:-[a-zA-Z]*X\s*[\'"]?(?:POST|PUT|PATCH|DELETE)|--request[=\s]+[\'"]?(?:POST|PUT|PATCH'''
    r"|DELETE)"
    r'''|-[a-zA-Z]*[dFT](?=[\s@\'"=]|$)|--data|--form|--upload-file|--json\b)'''
    r'''|\bwget\b[^|;&\n]*\s--(?:post-data|post-file|body-data|body-file|method[=\s]+[\'"]?(?:POST|PUT|PATCH'''
    r"|DELETE))"
    r"|\bhttp\s+(?:-\S+\s+)*(?:POST|PUT|PATCH|DELETE)\b|\b(?:scp|sftp|ftp|lftp|rclone|nc|ncat|socat|telnet)\s"
    r"|\bgit\s+config\s+(?:--global|--system)\b|\bcrontab\b(?!\s+-l\b)"
    r"|\bsystemctl\b(?!\s+(?:--user\s+)?(?:status|is-active|is-enabled|list-\S+|show|cat)\b)"
    r'''|\bssh\s+\S|\brsync\b[^|;&\n]*\s[\'"]?(?:[\w.-]+@)?[\w.-]+:''')
# a read-only MCP tool: its own name (after the server part) starts with a read verb
MCP_READ = Re(
    r"^(?:get|list|search|read|query|find|fetch|whoami|view|describe|extract|browser_snapshot"
    r"|browser_take_screenshot)", 'I')
GIT_READS = ("status", "log", "diff", "show", "rev-parse", "ls-files", "blame", "describe", "shortlog", "grep")
PERL_EVAL = Re(r"\bperl\s+(?:-[A-Za-z]+\s+)*-[A-Za-z]*[eE]\b")
# inline code that removes or writes files, and code that reaches the home folder or climbs out of the project
CODE_CHANGES = Re(
    r"rmtree|\bos\.(?:remove|unlink|rmdir|removedirs|rename|replace)\b|\.unlink\(|\.rmdir\(|\.rename\(|write_text"
    r'''|write_bytes|open\([^)]*['"][wax]\+?b?['"]'''
    r"|\b(?:rm|rmdir|unlink|writeFile|appendFile|rename|copyFile)(?:Sync)?\(|\bfs\.(?:rm|unlink)|\bunlink\b"
    r'''|\bopen\s*(?:\(\s*)?(?:[\w$]+\s*)?(?:,\s*)?['"]\+?>''')
CODE_HOME = Re(
    r'''expanduser|\bhome\(\)|homedir\(\)|\benviron\b|\bgetenv\b|process\.env|\$ENV\{|\.\./|['\"]\.\.['\"]''')
GIT_DIR_OPTION = Re(r"(?:-C\s+|--git-dir[=\s]+|--work-tree[=\s]+)(\S+)")
FIRST_WORD = Re(r"\s*(\S+)")
CODE_PATH = Re(r'''['\"]([~/][^'\"\s]*)['\"]''')
ASSIGNMENT = Re(r'''(?:^|[\s;&|(])(?:export\s+)?([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s;&|)]*)''')
MOUNT_SOURCE = Re(r"(?:^|,)(?:source|src)=([^,]+)")
VAR_REF = Re(r"\$\{?([A-Za-z_]\w*)\}?")


def assignments(command):
    """`NAME=value` set in the command itself (a leading `export` included), to stand in for `$NAME`."""
    return {name: value.strip("'\"") for name, value in ASSIGNMENT.findall(command)}


def fill_vars(raw, assigned):
    return VAR_REF.sub(lambda m: assigned.get(m[1], m[0]), raw)


def segment_places(seg):
    """(folders a command changes to, host folders it mounts into a container)."""
    at = shell.command_at(seg)
    places, mounts = [], []
    if basename(seg[0]) == "env":
        # `env -C <dir>` runs the command there, like cd
        places += shell.option_values(seg[1:at] if at > 0 else seg[1:], "C", ["--chdir"])
    if not 0 <= at < len(seg):
        return places, mounts
    args = seg[at + 1:]
    if basename(seg[at]) in ("docker", "podman") and ("run" in args or "create" in args):
        for value in shell.option_values(args, "v", ["--volume", "--mount"]):
            found = MOUNT_SOURCE.search(value)
            source = found[1] if found else value.split(":")[0]
            if source.startswith(("/", "~", "$", ".")) or (found and "/" in source):
                mounts.append(source)
    if seg[at] in ("cd", "pushd"):
        places.append(args[0] if args and args[0] != "--" else "~")
    return places, mounts


def hangup_bash_held(command, cwd, root):
    """What makes a Bash command an outward or out-of-project step in hang-up mode, or '' when it stays inside.

    That is an outward command, a line the parser cannot read, a `cd` out of the project, or a write / removal whose
    target (after `~` and `$VAR`) lies outside the project and the temp folder, or is built by `$(…)`.
    """
    found = OUTWARD_BASH.search(shell.strip_data(strip_git_globals(command)[0]))
    if found:
        return found[0].strip()
    tmp = rt.gettempdir()

    def clear(path):
        return inside(path, root) or inside(path, tmp) or path.startswith("/dev/")

    # git run on another tree: only a read-only subcommand stays in scope
    for m in GIT_GLOBAL.finditer(command):
        sub = FIRST_WORD.match(command[m.end():])
        if sub and sub[1] in GIT_READS:
            continue
        for folder in GIT_DIR_OPTION.findall(m[1]):
            path = rt.expand(folder.strip("'\""))
            if "$" in path or not clear(rt.abspath(rt.join(cwd, path))):
                return "git on " + folder
    # inline python / perl / node code that removes or writes files, unless every path it names is in scope
    if inline_code_writes(command):
        if CODE_HOME.search(command):
            return "an inline script that writes or removes files outside the project"
        for path in CODE_PATH.findall(command):
            if not clear(rt.abspath(rt.expand(path))):
                return "an inline script that writes or removes " + path
    command = shell.code_heredocs(command)
    targets, unread = shell.bash_write_targets(command, 0, True)
    if unread:
        return "a command the guard cannot read"
    assigned = assignments(command)
    places, mounts = [], []
    for line in shell.LINE_CONT.sub("", shell.split_substitutions(command)[0]).split("\n"):
        for seg in shell.segments(shell.line_tokens(line) or []):
            folders, sources = segment_places(seg)
            places += folders
            mounts += sources
    for raw in places + mounts + targets:
        target = rt.expand(fill_vars(raw, assigned))
        if "__SUBST__" in target:
            return "a path the shell computes ($(…), xargs)"
        # a place behind a variable is unknown
        if target in ("-", "~-") or "$" in target or not clear(rt.abspath(rt.join(cwd, target))):
            return ("cd " if raw in places else "a write to ") + raw
    return ""


def hangup_permission(data):
    """PermissionRequest in active hang-up mode: (behavior, message or None), or None outside that mode.

    Allowed is what stays inside the project (any Bash command but outward or destructive ones, edits under the project
    or the temp folder, read-only MCP calls); the rest is denied with a hold note, so no prompt waits for the away user.
    """
    if hangup_state(data) != "active":
        return None
    tool = str(data.get("tool_name") or "")
    ti = data.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}
    root = project_root(data)
    if tool in DIALOGS:
        return "deny", HANGUP_ASK_REASON
    held = None
    if tool == "Bash":
        step = hangup_bash_held(str(ti.get("command") or ""), rt.abspath(cwd_or(data, root)), root)
        held = step and "`%s`" % step.replace("`", "'")[:120]
    elif tool in EDITS + ("NotebookEdit",):
        target = rt.expand(str(ti.get("file_path") or ti.get("notebook_path") or ""))
        if not target or not (inside(target, root) or inside(target, rt.gettempdir())):
            held = "a write to `%s`" % target
    elif tool.startswith("mcp__") and not MCP_READ.search(tool.rpartition("__")[2]):
        held = "`%s`" % tool
    return ("deny", "%s Held: %s." % (HANGUP_HOLD, held)) if held else ("allow", None)


# ---------------------------------------------------------------------------------------------------------------
# the hook, per event


def permission_request(data, out):
    try:
        allowed = memory_allowed(data)
    except Exception:
        allowed = False
    decided = ("allow", None) if allowed else hangup_permission(data)
    if decided:
        behavior, message = decided
        decision = {"behavior": behavior}
        if message is not None:
            decision["message"] = message
        out.emit({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}})


def user_prompt(data, out):
    hangup_carry(data)
    notes = [launcher_prompt(data)]
    team = team_prompt(data)
    notes.append(team)
    # after on or continue too: a fresh leader learns the mode only from this note
    if team != TEAM_NOTE_OFF:
        notes.append(hangup_prompt(data))
    # called on every prompt, a hang-up or team command too; its note goes only to a team session, or to one the
    # prompt itself makes a leader
    state = prompt_check(data)
    if state and find_run_root(data) and (team_session(data) or dev_team_prompt(data)):
        notes.append(HOTFIX_NOTE_ON if state == "on" else HOTFIX_NOTE_OFF)
    woken = wake_up_note(data, bool(find_run_root(data) and team_session(data)))
    notes.append(woken)
    text = "\n\n".join(note for note in notes if note is not None)
    if text:
        said = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}
        if woken:
            said["systemMessage"] = woken
        out.emit(said)


def denial(data):
    """The deny text for a tool call, or None: the rules of every session first, then those of a team session."""
    from . import leaks
    if data.get("tool_name") == REPORT:
        return report_denial(data, tool_input(data).get("message"))  # any other rule could refuse it for good
    # Hang-up mode: the user opted in with /hangs-up, so it applies to this session whether or not a run is open.
    if hangup_marker_touched(data):
        return STATE_REASON
    if accounts_touched(data):
        return ACCOUNTS_REASON
    try:
        misplaced = memory_denied(data)
    except Exception:
        misplaced = None  # what this rule cannot read must not end the checks after it
    if misplaced:
        return misplaced
    # the mask runs in every session, so any of them could write its marker over a real value
    unmasked = checked(leaks.masked_write_denied, data) if data.get("tool_name") in (
        "Bash", "NotebookEdit", *EDITS) else None
    if unmasked:
        return unmasked
    if team_off_denied(data):
        return TEAM_OFF_REASON if team_switch(data) == "off" else TEAM_DEFAULT_OFF_REASON
    if hangup_state(data) == "active" and data.get("tool_name") in DIALOGS:
        return HANGUP_ASK_REASON
    root = find_run_root(data)
    # a session that is neither a team leader nor an agent of one is left alone.
    if not root or guard_off(root) or not team_session(data):
        return None
    if marker_touched(data):
        return MARKER_REASON
    if data.get("tool_name") in MESSAGES:
        judged = data.get("agent_id") or leading_run(data, True)
        return hold_denial(data) if judged else None
    if data.get("agent_id"):
        return agent_denial(data, root)
    leads = leading_run(data, True)
    return common_denial(data, root, False, leads) or (leader_denial(data, root) if leads else None)


def checked(check, *args):
    """The deny text of a check, or None where it cannot read the call: that must not end the checks after it."""
    try:
        return check(*args)
    except Exception:
        return None


def common_denial(data, root, agent, judged):
    """The rules of the leader and its agents; `judged` turns on those about notes and code comments."""
    from . import leaks
    tool = data.get("tool_name")
    if tool == "Bash":
        shared = shared_tree_match(data, agent)
        if shared:
            return shared_reason(shared)
        command = command_of(data)
        if waits_in_loop(command) or WAIT_SLEEP.search(command):
            return WAIT_REASON
        if substitution_denied(data):
            return SUBST_REASON
        if CLEAN_SWITCH.search(command):
            return CLEAN_SWITCH_REASON
        removed = shell.unguarded_rm(command, 0)
        if removed:
            return RM_REASON.format(target=removed[0], fix=removed[1])
    leak = checked(leaks.leak_denied, data, team_bin()) if tool in ("Bash", "Read", "Grep") else None
    if leak:
        return leak
    if judged and (tool == "Bash" or tool in EDITS):
        found = user_words_lines(data, root)
        if found:
            shown = [shown_line(line) for line, _ in found[:3]]
            if len(found) > 3:
                shown.append("and %d more" % (len(found) - 3))
            return USER_WORDS_REASON.format(
                why=found[0][1], lines="%d line(s): %s" % (len(found), "; ".join(shown)))
        board = second_board(data, root)
        if board:
            return BOARD_REASON.format(file=board, board=rt.join(dirname(board), "02_tasks.md"))
        held = hold_denial(data)
        if held:
            return held
    if agent:
        if tool == "Bash" and retype_denied(data):
            return RETYPE_REASON
        if tool == "Bash" and inline_write_denied(data):
            return WRITE_REASON
        others = verifier_write_denied(data, root) if tool in EDITS + ("NotebookEdit",) else None
        if others:
            return VERIFIER_WRITE_REASON.format(others=others)
    if judged and (tool == "Bash" or tool in EDITS):
        try:
            started = user_chrome_start(data, root)
        except Exception:
            started = None  # a script it cannot read must not end the checks after this one
        if started:
            return USER_CHROME_REASON.format(start=started[0].replace("`", "'")[:120], why=started[1])
    if judged and tool in EDITS:
        line = history_comment(data, root)
        if line is not None:
            return HISTORY_REASON.format(line=line)
        restated = restating_comment(data, root)
        if restated:
            tag, line = restated
            why = ("it opens with the name the next line defines" if tag == "names-next-line"
                   else "a block over 3 lines of text")
            return RESTATE_REASON.format(tag=tag, why=why, line=line)
        line = e2e_lint_line(data, root)
        if line is not None:
            return E2E_REASON.format(line=line)
    return None


def agent_denial(data, root):
    tool = data.get("tool_name")
    if tool in ("Agent", "Workflow"):
        return SUBAGENT_REASON
    if tool == "TaskStop":
        return checked(stop_denial, data)
    denied = context_nudge(data) or common_denial(data, root, True, True)
    if denied:
        return denied
    if tool == "Bash" or tool in EDITS:
        try:
            call = raw_tab(data, root)
        except Exception:
            call = None  # a script it cannot read must not end the checks after this one
        if call is not None:
            return RAW_TAB_REASON.format(call=call)
    if tool in ("Bash", "Write") and extra_script_denied(data):
        return SCRIPT_REASON
    return None


def leader_denial(data, root):
    tool = data.get("tool_name")
    if tool in ("Agent", "Workflow"):
        return hold_denial(data) or spawn_denial(data, root)
    if tool == "Bash":
        if cd_denied(data):
            return CD_REASON
        if chained_merge_denied(data):
            return CHAINED_MERGE_REASON
    if tool in ("Bash", "Edit", "Write"):
        clock = future_note_time(data)
        if clock:
            return TIME_REASON.format(now=clock)
    if tool == "Bash" and stage_denied(data, root):
        return STAGE_REASON
    if hotfix_active(data):
        return None  # the user lets the leader edit project files
    if tool == "Bash":
        denied = bash_denied(data, root)
        if denied:
            return "%s Denied at: `%s`." % (reason(), denied.replace("`", "'")[:120])
    elif edit_denied(data, root):
        return reason()
    return checked(start_nudge, data, root)


def spawn_denial(data, root):
    """The rules for a leader's Agent and Workflow calls."""
    if data.get("tool_name") == "Agent":
        if spawn_denied(data):
            return MODEL_REASON
        resumed = resume_denied(data, root)
        if resumed:
            return RESUME_REASON.format(task=resumed[0], notes=resumed[1])
    if resumes_workflow(data):
        return None
    past = drain_denied(data)
    if past is not None:
        return DRAIN_REASON.format(k=past[0] // 1000, limit=past[1] // 1000, resume=resume_agents(root))
    board = leftover_board(data, root)
    if board:
        return leftover_reason(root, board)
    left = unpruned_archive(data, root)
    if left:
        return PRUNE_REASON.format(left=left, state=rt.join(root, ".ai-dev-team"), bin=team_bin())
    late = late_row(data, root)
    if late:
        return LATE_ROW_REASON.format(task=late[0], line=PLANNED_LINE if late[1] else NO_PLANNED_LINE)
    return None


def handle(data, out):
    event = data.get("hook_event_name")
    if event == "PermissionRequest":
        permission_request(data, out)
    elif event == "Stop":
        # a hand-off the launcher takes restarts the session fresh
        if launcher_handoff(data, out) or hangup_stop(data, out):
            return
        stop_check(data, out)
        marks = blocks_file(data) + REPORT_MARKS
        if not out.lines and (os.path.exists(blocks_file(data)) or os.path.exists(marks)):
            if final_text(data, str_or(data.get("transcript_path"), "")).lstrip().startswith("🏁"):
                shutil.rmtree(marks, ignore_errors=True)
                if os.path.exists(blocks_file(data)):
                    rt.remove(blocks_file(data))
    elif event == "SubagentStop":
        subagent_stop(data, out)
    elif event == "UserPromptSubmit":
        user_prompt(data, out)
    else:
        denied = denial(data)
        if denied:
            out.deny(denied)
