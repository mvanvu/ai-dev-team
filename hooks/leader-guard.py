"""Leader guard for the ai-dev-team plugin (PreToolUse).

During a dev-team run the main session is the leader: it plans, briefs and talks to the user, while agents
change the project's files. This hook denies a leader tool call that would change a project file (or a file in another git repository) outside
`.ai-dev-team/` and `.claude/`, or stage a whole folder, or `cd` outside a subshell. Agent calls (the input carries `agent_id`) may edit
files, but commands that discard or move other people's work on the shared tree, kill processes by name or
detach a process from the harness are denied for everyone, a leader spawn of a team agent without an explicit `model` is denied, as are shell writes into the team files that still
expand a backtick. Agents may not write project files through inline node / python scripts or run `sed -i` over
several files (COST-8). A qc agent may not write project files while a reviewer or developer of the session runs (BASE-50). An edit that adds a
comment line telling history (previously, fixed, now uses, task or round IDs) to a code file is denied (BASE-6). A leader note line in the board or decisions whose
leading time is ahead of the clock is denied (note times come from `date`). Agents may not add a third browser script to a task's `qa-artifacts/` folder within 90 minutes.
A team agent whose context passed ~250k tokens has its next call refused once, so it writes its notes and hands over (COST-16);
a leader past ~250k with no agent running has one turn end sent back, to hand off (dev-team Phase 0 step 7): in a
launcher session its `🔄` message makes the guard ask the launcher for a fresh session, and the hang-up state moves along.
Its Stop check refuses the end of a leader turn while agents run with no checkpoint armed. Any error lets the call through, except inside the native-mode rules.

Team sessions only: repositories without a team workspace, and every session that is not a team session, are left
alone - nothing is denied and no note is added. A team session is the leader that loaded the dev-team skill (a Skill
call, not the skill listing), the agents it spawned (same session), or a session vr-ide started for its team
(`AI_DEV_TEAM_NATIVE=1` for its leader, `AI_DEV_TEAM_WORKER` for its headless workers).

Team switch (UserPromptSubmit): a typed `/ai-dev-team:on` makes the session a team session, a typed `/ai-dev-team:off`
ends that until the next `on`: while off the leader rules, the watchdog check and the hotfix marker no longer apply, and
the dev-team skill and team agents are refused. Until the user types either, the switch follows how the session was
started: the `ai-dev-team` launcher (`AI_DEV_TEAM_LAUNCHER=1`) turns it on at the first prompt, as if `on` were typed;
a plain `claude` session counts as off. Accounts: no tool call of any session may touch the launcher's account
folder (`~/.local/state/ai-dev-team/accounts`, logins included); only `scripts/ai-dev-team` and `hooks/accounts.tsx` do.
An account's `plugins` and `projects` entries are links to the shared Claude folder (plugin scripts, memory) and stay open,
in a call with no `..` and no `dirname`.

Hotfix (UserPromptSubmit): a user prompt naming a hotfix writes a per-session marker; while it stands the leader may change
project files directly and the Stop watchdog check is skipped. Only the user's prompt sets it (no tool call may touch the
marker); `hotfix off` / `hotfix done` / `end hotfix`, a typed `/ai-dev-team:on`, or 6 hours without a hotfix prompt end it.

Hang-up mode (UserPromptSubmit, Stop, PermissionRequest, PreToolUse): the user's typed `/hangs-up` starts a hand-off for
the session, the leader's message opening with `✅` turns the mode on, and only a typed `/iam-back` ends it. While on, it
applies to the session whether or not a run is open: AskUserQuestion and plan-mode dialogs are denied, a turn that ends
with a question or idle is sent back once, and permission prompts are answered — project scope allowed, outward steps
refused with a hold note. No tool call may touch the state file. The user sees the state as a label at the right
of the prompt footer, drawn by the hooks module (`register.tsx` → `hang-up-mode.tsx`) from the same state file.

Native mode (`AI_DEV_TEAM_NATIVE=1`, which vr-ide sets for its team leader session only, or `AI_DEV_TEAM_WORKER` in a
vr-ide headless worker): an Edit / Write, or a Bash write or removal of a known form, of a rendered board file
(`.ai-dev-team/workspace/02_tasks*.md`, `board-*.json`) is denied, before the run-root return and whatever
`leader_guard` says, for the leader and the agents of its process (they share its env); the leader alone may Write /
Edit a board markdown vr-ide does not own yet (no `board-<feature>.json` beside it, no link in the path: the first
board, or one whose first import failed), and `notes-<feature>.md` is never judged. Writes to Claude settings and hooks
files, and any Bash command naming a `.claude` folder (other than `.claude/worktrees/<id>`), a settings file or the
config folder, are denied too, as is any tool call that adds or changes a `leader_guard` line of local.md or
changes local.md through Bash (only the user switches the guard off), and an interpreter run that names a board
file. A worker is judged as an agent, never as the leader, and gets no Stop or prompt check.
Names are compared case folded; an error inside these rules denies. Without either env nothing of it applies, and the
prose path is unchanged.

Turned off for one machine by the user with `leader_guard: off` in `.ai-dev-team/local.md` (not the native-mode rules).
A native session ignores that line entirely: vr-ide decides whether the guard runs there, so no write to local.md can
switch it off.
"""
import calendar
import fnmatch
import glob
import json
import mmap
import os
import re
import shlex
import sys
import tempfile
import time

ALLOWED_DIRS = ('.ai-dev-team', '.claude')
BASH_WRITES = re.compile(
    r"\bsed\s+(-[a-zA-Z]*\s+)*-i|\bperl\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*i|\bgit\s+(checkout\s+--|restore\s+(?!--staged)|stash\b|apply\b)"
)
PY_HEREDOC = re.compile(r"\bpython3?\s+(-[A-Za-z]+\s+)*-\s*<<")
PY_WRITES = re.compile(r"\.write\(|open\([^)]*['\"][wa]\+?['\"]")
PY_RETYPE = re.compile(r"\.replace\(|\bre\.sub\(")
RETYPE_REASON = (
    "ai-dev-team guard (COST-8): a `python3 -` heredoc that re-types old and new text into files is not allowed. "
    "Use the Edit tool (all changes to one file in one pass), `perl -pi -e` for one substitution across many files, "
    "or `git apply` with a unified diff; a python script only for real logic, saved as a file under $TEAM_WS.")
SHARED_TREE = re.compile(
    r"(?P<BASE_11>\bgit\s+(checkout\s+(--|-p\b|\S+\s+--|[^-\s]\S*[./])|restore\s+(?!--staged)"
    r"|stash\b(?!\s+(list|show)\b)|clean\b|reset\s+--(hard|keep|merge)\b)"
    r"|\bgit\s+(rebase|pull|merge)\b[^;&|\n]*--autostash)"
    r"|(?P<BASE_15>\bpkill\b|\bkillall\b)"
    r"|(?P<BASE_14>\bnohup\b|(^|[^&|>])&\s*($|;|\n|\))|\bsetsid\b|\bdisown\b)"
)
SHARED_ADVICE = {
    'BASE-11': "it can discard or hide other people's work on the shared tree. Copy a file to $TEAM_WS/ and back "
               "instead of checkout/restore/stash (a branch switch is `git switch`; `git stash list` / `show` are allowed).",
    'BASE-14': "it detaches a process from the harness. Run a long command with run_in_background (through "
               "run-heavy.sh) and end your turn; never nohup, setsid, disown or a trailing &.",
    'BASE-15': "it stops processes by name or pattern. Stop only your own background task with TaskStop <id>.",
    'BASE-24': "only the leader stages and commits, at commit time. After resolving a conflict, report "
               "`DONE merge: <files>` and the leader stages them.",
}
WAIT_LOOP = re.compile(r"\b(while|until|for)\b[^;\n]*[;\n]?\s*do\b(?:(?!\bdone\b).)*?\bsleep\b", re.S)
WAIT_REASON = (
    "ai-dev-team guard (BASE-14, COST-3): a loop with `sleep` that waits on another process or a file is not allowed "
    "(a `pgrep -f` loop can match its own command line and never end). Run the command itself through "
    "$TEAM_BIN/run-heavy.sh (it applies a timeout) in the foreground, or with run_in_background and end your turn: "
    "you are resumed when it finishes. The leader waits with one ScheduleWakeup checkpoint.")
AGENT_GIT = re.compile(r"\bgit\s+(switch|checkout\b|branch\s+-[dD]|commit|add|rm\b|mv\b|reset\b|restore\b"
                       r"|update-index\b|read-tree\b|write-tree\b|commit-tree\b|update-ref\b)")
FILE_GIT = re.compile(r"git\s+(add|rm|mv)\b")  # an agent's file move / delete / add: point to plain mv / rm
SHARED_REASON = (
    "ai-dev-team guard ({rule}): denied at `{fragment}` - {advice} Words only searched, listed or stored (a grep "
    "pattern, `command -v` / `which` names, a `for` list, a note heredoc, a python string) are not matched. After "
    "this denial stop that step and report it; never reach the same effect with another command such as "
    "`git update-index` (BASE-34)."
)
TEAM_WRITE = re.compile(r"(>>?|\btee\b)[^;&|\n]*(\.ai-dev-team|TEAM_WS|TEAM_STATE)|\.ai-dev-team[^;&|\n]*&&[^;|\n]*(>>?|\btee\b)")
QUOTED_HEREDOC = re.compile(r"<<-?\s*(['\"])(\w+)\1.*?\n\2[ \t]*(\n|$)", re.S)
SINGLE_QUOTED = re.compile(r"'[^']*'")
SUBST_REASON = (
    "ai-dev-team guard: this command writes into the team files while the shell still expands a backtick in it, "
    "so `...` runs as a command and its output (a whole git diff, for example) lands in the board. "
    "Write board, notes and decisions with the Edit tool, or a heredoc with a quoted delimiter (<<'EOF'); "
    "put a time from `date` in a variable first: t=$(date +%H:%M); then use \"$t\" outside the quoted text.")
SCRIPT_TARGET = re.compile(r"(?:>|\btee\s+(?:-a\s+)?)\s*([^\s;&|<>]+\.(?:mjs|cjs|js|ts|py))\b")
BROWSER_SCRIPT = re.compile(r"playwright|chromium\.launch|webkit\.launch")
SCRIPT_REASON = (
    "ai-dev-team guard (COST-13, qa-verification browser-testing P.1): this task folder already has browser scripts "
    "written in the last 90 minutes. Extend one of them to take a list of flows or states (one browser launch, one "
    "result line per flow) and run it with arguments, instead of writing a new script and launching a browser per check.")
STAGE_ALL = re.compile(r"\bgit\s+add\s+(-A\b|--all\b|\.(\s|$)|-u\b)")
STAGE_LIST = re.compile(r"\bgit\s+add\b[^;&|\n]*--pathspec-from-file|\bxargs\b[^|;&\n]*\bgit\s+add\b")
GIT_GLOBAL = re.compile(r"\bgit((?:\s+(?:-C\s+\S+|-c\s+\S+|--git-dir(?:=|\s+)\S+|--work-tree(?:=|\s+)\S+|--no-pager|-P|--literal-pathspecs))+)(?=\s)")


def strip_git_globals(command):
    """`git -C dir add …` must match the same rules as `git add …`; returns the command and the last -C dir."""
    cdir = None
    for match in GIT_GLOBAL.finditer(command):
        found = re.findall(r"-C\s+(\S+)", match.group(1))
        if found:
            cdir = found[-1].strip("'\"")
    return GIT_GLOBAL.sub("git", command), cdir


STAGE_STATUS = re.compile(r"\bgit\s+(status|diff\s+--name-only|ls-files)\b.*(\bgit\s+add\s+[^\n]*--pathspec-from-file|\|\s*(xargs\s+)?git\s+add\b)", re.S)
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEAM_BIN = os.path.join(PLUGIN_ROOT, 'skills', 'project-profiling', 'references')
REASON = (
    "ai-dev-team leader guard: during a dev-team run the leader does not change project files "
    "(dev-team SKILL, first paragraph). Make it a board task for a developer, or a one-line text fix with Edit "
    "on a .md file. Files under .ai-dev-team/ and .claude/ stay writable. Only the user turns this off "
    "(`leader_guard: off` in .ai-dev-team/local.md), or allows direct edits for this session by asking for a "
    "hotfix (a prompt with the word `hotfix`; `hotfix off` ends it) - tell the user, never write the marker yourself. "
    f"Installed plugin: TEAM_BIN={TEAM_BIN} - use it in every brief; if the board notes hold another TEAM_BIN, "
    "load the dev-team skill again (Phase 0 step 4) instead of searching the disk."
)


def find_root(start):
    path = os.path.abspath(start or os.getcwd())
    native = native_session()
    while True:
        ws = os.path.join(path, '.ai-dev-team', 'workspace')
        # a native run may have only a feature board `02_tasks-<feature>.md`; the prose path knows `02_tasks.md` only
        if os.path.isfile(os.path.join(ws, '02_tasks.md')) or (
                native and glob.glob(os.path.join(glob.escape(ws), '02_tasks-*.md'))):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


ABS_PATH = re.compile(r"(?<![\w.])(/[^\s'\"`;&|()<>]+)")


def find_run_root(data):
    """The run's root from the session directory, else from the paths the call names.

    A session whose start directory was renamed or moved keeps the old path as its directory,
    so the paths in the call are the only link to the workspace."""
    root = find_root(data.get('cwd'))
    if root:
        return root
    tool_input = data.get('tool_input') or {}
    candidates = [tool_input.get('file_path') or '']
    candidates += ABS_PATH.findall(tool_input.get('command') or '')
    for path in candidates:
        if path.startswith('/'):
            start = path
            while start and not os.path.isdir(start):
                start = os.path.dirname(start)
            root = find_root(start) if start else None
            if root:
                return root
    return None


def guard_off(root):
    """The user's `leader_guard: off` switch in local.md. A native session ignores it (D123): vr-ide decides whether
    the guard runs there, so no write to local.md, however an interpreter builds it, can switch the guard off."""
    if native_session():
        return False
    try:
        with open(os.path.join(root, '.ai-dev-team', 'local.md'), encoding='utf-8') as fh:
            return re.search(r'^leader_guard:\s*off\b', fh.read(), re.M) is not None
    except OSError:
        return False


LOAD_HINT = re.compile(
    rb'"skill":\s*"(?:ai-dev-team:)?dev-team"|<command-name>/(?:ai-dev-team:)?dev-team</command-name>')
LOAD_SKILLS = ('ai-dev-team:dev-team', 'dev-team')
LOAD_COMMAND = re.compile(
    r'^\s*(?:<command-message>[^<]*</command-message>\s*)?<command-name>/(?:ai-dev-team:)?dev-team</command-name>')


def _session(data):
    return re.sub(r'[^A-Za-z0-9_-]', '', str(data.get('session_id', '')))


def is_skill_load(entry):
    """A transcript entry that really loads the dev-team skill: the leader's Skill call, or the user typing the command.

    The skill listing, deny texts, tool results and quoted briefs that merely name the skill do not count."""
    content = (entry.get('message') or {}).get('content')
    if entry.get('type') == 'assistant':
        return any(isinstance(b, dict) and b.get('type') == 'tool_use' and b.get('name') == 'Skill'
                   and (b.get('input') or {}).get('skill') in LOAD_SKILLS for b in content or [])
    if entry.get('type') != 'user' or entry.get('isMeta'):
        return False
    if isinstance(content, str):
        return bool(LOAD_COMMAND.match(content))
    return any(isinstance(b, dict) and b.get('type') == 'text' and LOAD_COMMAND.match(b.get('text') or '')
               for b in content or [])


def transcript_loads_skill(path):
    """True when the transcript holds a real dev-team skill load (see is_skill_load)."""
    try:
        with open(path, 'rb') as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            for match in LOAD_HINT.finditer(mm):
                start = mm.rfind(b'\n', 0, match.start()) + 1
                end = mm.find(b'\n', match.end())
                try:
                    entry = json.loads(mm[start:end if end != -1 else len(mm)])
                except ValueError:
                    continue
                if isinstance(entry, dict) and is_skill_load(entry):
                    return True
    except (OSError, ValueError):
        return False
    return False


def leading_run(data, honour_switch=True):
    """True when this session loaded the dev-team skill; a positive is cached per session. The user's team switch
    (/ai-dev-team:on, /ai-dev-team:off) decides first unless `honour_switch` is false.

    The cache name carries a version: files written by the older rule (any mention of the skill) are ignored."""
    switch = team_switch(data) if honour_switch else None
    if switch:
        return switch == 'on'
    session = _session(data)
    cache = os.path.join(tempfile.gettempdir(), f'ai-dev-team-leader-v2-{session}')
    if session and os.path.exists(cache):
        return True
    found = transcript_loads_skill(data.get('transcript_path') or '')
    if found and session:
        open(cache, 'w').close()
    return found


STATE_ROOT = os.path.join(os.path.expanduser('~'), '.local', 'state', 'ai-dev-team')
TEAM_DIR = os.path.join(STATE_ROOT, 'team')
TEAM_PREFIX = 'ai-dev-team-team-'
TEAM_ON = re.compile(r'^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:(?:ai-dev-team:)?on|ai-dev-team:(continue))(?![\w:-])')
TEAM_OFF = re.compile(r'^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:ai-dev-team:)?off(?![\w:-])')
LEADER_HABITS = " Leader habits the guard enforces: absolute paths and `git -C`, never `cd`; agents change project files, never the leader."
TEAM_NOTE_ON = (
    "ai-dev-team: the user typed /ai-dev-team:on, so this session is a dev-team session from now on: follow the "
    "`ai-dev-team:on` skill (load `ai-dev-team:dev-team` with the Skill tool and lead the team)." + LEADER_HABITS)
TEAM_NOTE_CONTINUE = (
    "ai-dev-team: the user typed /ai-dev-team:continue, so this session is a dev-team session from now on: follow the "
    "`ai-dev-team:continue` skill (restore the paused work, then load `ai-dev-team:dev-team` and lead the team)."
    + LEADER_HABITS)
TEAM_NOTE_AUTO = (
    "ai-dev-team: this session was started with the `ai-dev-team` launcher, so the team is on, as if the user had typed "
    "/ai-dev-team:on with this prompt: follow the `ai-dev-team:on` skill (load `ai-dev-team:dev-team` with the Skill "
    "tool and lead the team; this prompt is the work request). /ai-dev-team:off turns the team off." + LEADER_HABITS)
TEAM_NOTE_OFF = (
    "ai-dev-team: the user typed /ai-dev-team:off. This session no longer works as the dev-team leader until "
    "/ai-dev-team:on: follow the `ai-dev-team:off` skill; the dev-team skill and team agents are refused meanwhile.")
TEAM_OFF_REASON = (
    "ai-dev-team guard: the user turned the team off in this session with /ai-dev-team:off, so the dev-team skill and "
    "the team agents (ai-dev-team:developer, reviewer, qc) are not used. Do the work directly, or tell the user that "
    "/ai-dev-team:on brings the team back.")
TEAM_DEFAULT_OFF_REASON = (
    "ai-dev-team guard: the team is off in a session started with plain `claude`, so the dev-team skill and the team "
    "agents (ai-dev-team:developer, reviewer, qc) are not used. Do the work directly, or tell the user that "
    "/ai-dev-team:on (or starting the session with the `ai-dev-team` launcher) turns the team on.")
STATE_REASON = (
    "ai-dev-team guard: the session's team switch and hang-up marker are set only by the user's own /ai-dev-team:on, "
    "/ai-dev-team:off, /hangs-up and /iam-back; no tool call may create, change or remove them.")
ACCOUNTS_REASON = (
    "ai-dev-team guard: the account folders (~/.local/state/ai-dev-team/accounts) hold the logins of the user's Claude "
    "accounts; no tool call reads, lists, changes or removes anything there. Accounts are the user's: /ai-dev-team:account in the "
    "session, `ai-dev-team login|list|remove` in a terminal.")


def team_marker(data):
    session = _session(data)
    return os.path.join(TEAM_DIR, TEAM_PREFIX + session) if session else None


def team_switch(data):
    """'on' or 'off' when the user typed /ai-dev-team:on or /ai-dev-team:off in this session, else None."""
    marker = team_marker(data)
    try:
        with open(marker, encoding='utf-8') as fh:
            state = json.load(fh).get('state')
        return state if state in ('on', 'off') else None
    except (OSError, TypeError, ValueError, AttributeError):
        return None


def default_switch():
    """The switch before the user types /ai-dev-team:on or /ai-dev-team:off: on in a launcher session, else off."""
    return 'on' if os.environ.get('AI_DEV_TEAM_LAUNCHER') == '1' else 'off'


def launcher_prompt(data):
    """UserPromptSubmit: the first prompt of a launcher session with no switch record turns the team on, unless the
    prompt itself is /ai-dev-team:on or /ai-dev-team:off. Returns the note to add, or None."""
    marker = team_marker(data)
    prompt = str(data.get('prompt') or '')
    if (native_session() or default_switch() != 'on' or not marker or os.path.exists(marker)
            or TEAM_ON.search(prompt) or TEAM_OFF.search(prompt)):
        return None
    os.makedirs(TEAM_DIR, exist_ok=True)
    with open(marker, 'w', encoding='utf-8') as fh:
        json.dump({'state': 'on', 'since': int(time.time()), 'by': 'launcher'}, fh)
    return TEAM_NOTE_AUTO


def team_prompt(data):
    """UserPromptSubmit: a typed /ai-dev-team:on or /ai-dev-team:off sets this session's team switch; off also ends a
    hotfix. Returns the note to add, or None."""
    marker = team_marker(data)
    prompt = str(data.get('prompt') or '')
    typed_on = TEAM_ON.search(prompt)
    state = 'on' if typed_on else 'off' if TEAM_OFF.search(prompt) else None
    if not marker or not state:
        return None
    os.makedirs(TEAM_DIR, exist_ok=True)
    with open(marker, 'w', encoding='utf-8') as fh:
        json.dump({'state': state, 'since': int(time.time())}, fh)
    if state == 'off':
        stale = (hotfix_marker(data), os.path.join(tempfile.gettempdir(), f'ai-dev-team-leader-v2-{_session(data)}'))
        for path in stale:
            try:
                os.remove(path)
            except (OSError, TypeError):
                pass
    if state == 'off':
        return TEAM_NOTE_OFF
    return TEAM_NOTE_CONTINUE if typed_on.group(1) else TEAM_NOTE_ON


def team_off_denied(data):
    """While the team is off (typed, or by default in a plain session): a Skill call loading dev-team or a spawn of a
    team agent."""
    if native_session() or (team_switch(data) or default_switch()) != 'off':
        return False
    tool_input = data.get('tool_input') if isinstance(data.get('tool_input'), dict) else {}
    tool = data.get('tool_name')
    if tool == 'Skill':
        return str(tool_input.get('skill') or '') in LOAD_SKILLS
    if tool == 'Agent':
        return str(tool_input.get('subagent_type') or '').startswith('ai-dev-team:')
    return False


ACCOUNTS_PATH = re.compile(r'ai-dev-team[\\/]+accounts(?![\w-])')
ACCOUNTS_ENV = re.compile(r'AI_DEV_TEAM_(?:SWITCH|ROOT|STATE)\b')
# an account's links to the shared Claude folder: plugin scripts (a skill's base directory) and the session's memory
ACCOUNTS_SHARED = re.compile(r'[\\/]+[A-Za-z0-9][A-Za-z0-9_.-]{0,31}[\\/]+(?:plugins|projects)(?:[\\/]|$)')
# what climbs from a shared link back into the account folder: a `..` path step (a `./...` package pattern is none)
ACCOUNTS_CLIMB = re.compile(r'(?:^|(?<=[\s/\\\'"=:;(]))\.\.(?=$|[\s/\\\'";)&|])|\bdirname\b')


def accounts_touched(data):
    tool_input = data.get('tool_input')
    if not isinstance(tool_input, dict):
        return False
    text = ' '.join(str(tool_input.get(k) or '') for k in ('command', 'file_path', 'notebook_path', 'path', 'pattern'))
    if ACCOUNTS_ENV.search(text):
        return True
    found = list(ACCOUNTS_PATH.finditer(text))
    if not found:
        return False
    if ACCOUNTS_CLIMB.search(text):
        return True
    return any(not ACCOUNTS_SHARED.match(text, m.end()) for m in found)


HOTFIX_PREFIX = 'ai-dev-team-hotfix-'
HOTFIX_TTL = 6 * 3600
HOTFIX_ON = re.compile(r'\bhot[- ]?fix(es|ing)?\b', re.I)
HOTFIX_OFF = re.compile(
    r"\bhot[- ]?fix\s+(off|done|over|ended|end)\b|\b(end|stop|finish|no|not|without|don't)\s+(the\s+|a\s+)?hot[- ]?fix\b",
    re.I)
DEV_TEAM_PROMPT = re.compile(r'(^|\s)/((ai-dev-team:)?on|ai-dev-team:continue)(?![\w:-])')
HOTFIX_NOTE_ON = (
    "ai-dev-team: the user asked for a hotfix. Until the user says `hotfix off` (or types /ai-dev-team:on), the "
    "leader guard lets this session change project files directly, with no board task, agents or watchdog required. "
    "Normal care still applies: keep the change small, run the related tests and verify the fix; when a run is open, "
    "add one line to decisions.md naming the hotfix and its files.")
HOTFIX_NOTE_OFF = "ai-dev-team: hotfix ended; the leader guard applies again for this session."
MARKER_REASON = (
    "ai-dev-team guard: the hotfix marker is set only by the user's own prompt (the word `hotfix`); no tool call may "
    "create, change or remove it. Ask the user if a direct edit is needed.")


def hotfix_marker(data):
    session = _session(data)
    return os.path.join(tempfile.gettempdir(), HOTFIX_PREFIX + session) if session else None


def hotfix_active(data, now=None):
    """True while the user's hotfix marker for this session stands and is younger than HOTFIX_TTL."""
    marker = hotfix_marker(data)
    try:
        return bool(marker) and (now or time.time()) - os.path.getmtime(marker) < HOTFIX_TTL
    except OSError:
        return False


def prompt_check(data):
    """UserPromptSubmit: a prompt naming a hotfix sets (or refreshes) the session's marker; ending words or a typed
    /ai-dev-team:on clear it. Returns 'on', 'off' or None."""
    marker = hotfix_marker(data)
    prompt = str(data.get('prompt') or '')
    if not marker:
        return None
    if HOTFIX_OFF.search(prompt) or DEV_TEAM_PROMPT.search(prompt):
        if os.path.exists(marker):
            os.remove(marker)
            return 'off'
        return None
    if HOTFIX_ON.search(prompt):
        with open(marker, 'w') as fh:
            fh.write(str(int(time.time())))
        return 'on'
    return None


def marker_touched(data):
    """A tool call that names the hotfix marker: only the user's prompt may set or clear it."""
    tool_input = data.get('tool_input') or {}
    text = ' '.join(str(tool_input.get(k) or '') for k in ('command', 'file_path', 'notebook_path'))
    return HOTFIX_PREFIX in text


def inside(path, root):
    path = os.path.abspath(path)
    return path == root or path.startswith(root + os.sep)


def git_toplevel(path):
    """The working tree that holds `path` (a `.git` directory or worktree file above it), else None."""
    start = os.path.dirname(path)
    while not os.path.isdir(start):
        parent = os.path.dirname(start)
        if parent == start:
            return None
        start = parent
    while True:
        if os.path.exists(os.path.join(start, '.git')):
            return start
        parent = os.path.dirname(start)
        if parent == start:
            return None
        start = parent


def edit_denied(data, root):
    tool_input = data.get('tool_input') or {}
    target = tool_input.get('file_path') or tool_input.get('notebook_path')
    if not target:
        return False
    target = os.path.abspath(os.path.join(data.get('cwd') or root, target))
    if not inside(target, root):
        # A run's tasks may change a sibling repository; its files are agent work too.
        root = git_toplevel(target)
        if not root or inside(target, os.path.expanduser('~/.claude')):
            return False
    rel = os.path.relpath(target, root)
    if rel.split(os.sep, 1)[0] in ALLOWED_DIRS:
        return False
    if data.get('tool_name') == 'Edit' and target.endswith('.md'):
        size = len(tool_input.get('old_string', '')) + len(tool_input.get('new_string', ''))
        if size <= 400:
            return False
    return True


# Native mode: vr-ide runs the team (dev-team references/native-mode.md). Nothing below applies without its env.
EDIT_TOOLS = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')


def _tool_target(data):
    tool_input = data.get('tool_input') or {}
    target = tool_input.get('file_path') or tool_input.get('notebook_path')
    if not target:
        return None
    return os.path.abspath(os.path.join(data.get('cwd') or os.getcwd(), str(target)))


NATIVE_ENV = 'AI_DEV_TEAM_NATIVE'
# vr-ide's headless worker (`claude -p --agent ...`) has no `agent_id` on its main thread. It is told apart by
# AI_DEV_TEAM_WORKER in the `env` of the settings vr-ide writes for the worker; the guard then treats every call of
# the process as an agent's and never as the leader's.
WORKER_ENV = 'AI_DEV_TEAM_WORKER'


def worker_session():
    """AI_DEV_TEAM_WORKER=1, or the worker's role (`developer`, `reviewer`, `qc`), which also gives the hook input an
    `agent_type` the headless main thread does not carry."""
    return os.environ.get(WORKER_ENV, '') not in ('', '0')


def worker_role():
    value = os.environ.get(WORKER_ENV, '')
    return 'ai-dev-team:' + value if re.fullmatch(r"[a-z][a-z-]*", value) else None


def native_session():
    """A session vr-ide started for its team: the leader (AI_DEV_TEAM_NATIVE=1) or a headless worker."""
    return os.environ.get(NATIVE_ENV) == '1' or worker_session()


def _leader_transcript(data):
    """The leader's transcript: an agent's hook input may carry its own one under `<leader>/subagents/`."""
    transcript = str(data.get('transcript_path') or '').split(os.sep + 'subagents' + os.sep, 1)[0]
    if transcript and not transcript.endswith('.jsonl'):
        transcript += '.jsonl'
    return transcript


CONTEXT_LIMIT = 250_000
CONTEXT_PREFIX = 'ai-dev-team-context-'
CONTEXT_REASON = (
    "ai-dev-team guard (COST-16): your context is {k}k tokens, past ~250k, and every further turn re-reads all of it. "
    "Start no new step: finish only an edit you are in the middle of, write your notes or report file in full now "
    "(done, left, failing, the next step, and `unverified: tree not compiled since <step>` when it applies), then end "
    "with `HANDOVER T<id>` and the notes path as your final message; the leader briefs a fresh agent from the notes. "
    "Only this call was refused; the next ones go through.")


def agent_context(data):
    """The context size (input + cache tokens) of the agent's last turn, read from the end of its transcript."""
    path = str(data.get('transcript_path') or '')
    if os.sep + 'subagents' + os.sep not in path:
        leader = _leader_transcript(data)
        path = os.path.join(leader[:-6], 'subagents', f"agent-{data.get('agent_id')}.jsonl") if leader else ''
    return transcript_context(path)


def transcript_context(path):
    """The context size (input + cache tokens) of the last turn in a transcript, read from its end."""
    try:
        with open(path, 'rb') as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 262144))
            lines = fh.read().splitlines()
    except (OSError, TypeError):
        return 0
    for raw in reversed(lines):
        if b'"usage"' not in raw:
            continue
        try:
            usage = (json.loads(raw).get('message') or {}).get('usage') or {}
        except (ValueError, AttributeError):
            continue
        if usage:
            return sum(int(usage.get(k) or 0) for k in
                       ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
    return 0


def context_nudge(data):
    """COST-16: the first call of a team agent past CONTEXT_LIMIT is refused once, so it writes its notes and hands
    over; a write into the team files (the notes themselves) passes. Returns the size in k, or None."""
    tool_input = data.get('tool_input') if isinstance(data.get('tool_input'), dict) else {}
    if data.get('tool_name') in ('Edit', 'Write', 'MultiEdit') and os.sep + '.ai-dev-team' + os.sep in str(tool_input.get('file_path') or ''):
        return None
    marker = os.path.join(tempfile.gettempdir(), f"{CONTEXT_PREFIX}{_session(data)}-{data.get('agent_id')}")
    if os.path.exists(marker):
        return None
    size = agent_context(data)
    if size < CONTEXT_LIMIT:
        return None
    try:
        open(marker, 'w').close()
    except OSError:
        return None
    return size // 1000


def team_session(data):
    """True for a session the guard judges: a vr-ide team session (native leader or worker), the leader that loaded
    the dev-team skill, or an agent of that leader. Any other session (a plain Claude session in the same repo, a
    vr-ide tab that is not a team) is never denied, blocked or given a note (AC-T10)."""
    if native_session() or leading_run(data):
        return True
    if data.get('agent_id'):
        leader = _leader_transcript(data)
        if not leader or leader == data.get('transcript_path'):
            return False
        if leading_run(dict(data, transcript_path=leader)):
            return True
        # an agent the team started before /ai-dev-team:off keeps every agent rule until it finishes
        return started_before_off(data) and leading_run(dict(data, transcript_path=leader), honour_switch=False)
    return False


def started_before_off(data):
    """True for an agent whose transcript began before the team was switched off (unknown start counts as before)."""
    try:
        with open(team_marker(data), encoding='utf-8') as fh:
            record = json.load(fh)
        if record.get('state') != 'off':
            return False
        off_at = int(record.get('since') or 0)
    except (OSError, TypeError, ValueError, AttributeError):
        return False
    try:
        with open(data.get('transcript_path') or '', encoding='utf-8') as fh:
            started = _ts(str(json.loads(fh.readline() or '{}').get('timestamp') or ''))
    except (OSError, TypeError, ValueError, AttributeError):
        started = None
    return started is None or started < off_at


SETTINGS_REASON = (
    "ai-dev-team guard: Claude settings files (`.claude/settings*.json`, `~/.claude/settings*`, the config folder's) "
    "carry hooks, permissions and env of the session, so no agent and no leader changes them - that is the user's job. "
    "Report the need in your result instead.")


ALLOWED_CLAUDE = re.compile(r"\.claude/worktrees/[\w.-]+(?:/[^\s'\"`;&|()<>$]*)?")
CLAUDE_SEGMENT = re.compile(r"(?<![\w.-])\.claude(?![\w.-])")
SETTINGS_NAME = re.compile(r"(?<![\w-])settings(?:\.local)?\.json(?![\w-])")


def _claude_dir(path):
    """A path that is, or is inside, a `.claude` folder or the config folder, other than `.claude/worktrees/<id>`."""
    for p in {path, os.path.realpath(path)}:
        if ALLOWED_CLAUDE.search(p + '/') and '..' not in p.split('/'):
            continue
        if '.claude' in p.split('/'):
            return True
        config = os.environ.get('CLAUDE_CONFIG_DIR')
        if config and inside(p, os.path.abspath(config)):
            return True
        if inside(p, os.path.join(os.path.expanduser('~'), '.claude')):
            return True
    return False


TEAM_VAR_WORD = re.compile(r"\$\{?TEAM_(?:WS|STATE|BIN|TOOLS)\}?(?:/[^\s$`*?\[\\]*)?")
WORD = re.compile(r"[^\s;&|()<>]+")
DEST_PROGRAMS = ('cd', 'cp', 'mv', 'rm', 'tee', 'ln', 'install', 'rsync', 'unlink', 'shred', 'rmdir')


def _claude_homes():
    """The folders whose settings and hooks stay protected: ~/.claude and the account config folder."""
    homes = [os.path.expanduser('~/.claude')]
    config = os.environ.get('CLAUDE_CONFIG_DIR')
    if config:
        homes.append(os.path.abspath(config))
    return homes


def _home_word(word):
    """`~/x`, `$HOME/x`, `${HOME}/x` expanded; other words as given."""
    home = os.path.expanduser('~')
    for lead in ('~', '$HOME', '${HOME}'):
        if word == lead or word.startswith(lead + '/'):
            return home + word[len(lead):]
    return word


TEAM_NAME = re.compile(r"(?:TEAM_\w+|CLAUDE_CONFIG_DIR)")
EXPORT_STMT = re.compile(r"(?<![\w$])export\s+((?:(?:TEAM_\w+|PATH)=[^\s;&|]*\s*)+)(?=$|[;&|\n])")


def _protected_literal(word):
    """A literal absolute path that is, holds or sits in a protected folder (resolved through links and `..`)."""
    word = _home_word(word.strip('"\''))
    if not os.path.isabs(word) or re.search(r"[$`\\*?\[()]", word):
        return True
    real = os.path.realpath(word)
    for home in _claude_homes():
        home = os.path.realpath(home)
        rel = os.path.relpath(real, home)
        if rel == '.' or inside(home, real) or (not rel.startswith('..') and (
                rel.split('/')[0] == 'hooks' or re.fullmatch(r"settings[^/]*\.json", os.path.basename(rel)))):
            return True
    return '.claude' in real.split('/') and not ALLOWED_CLAUDE.search(real + '/')


def _team_var_tampered(command):
    """Fail closed: TEAM_* and CLAUDE_CONFIG_DIR may appear only as a `$NAME` / `${NAME}` read, or in the literal
    brief line `export TEAM_BIN=<abs path> TEAM_WS=<abs path> PATH=...` whose paths are not in a protected folder.
    Any other form (assignment, printf -v, mapfile, read, unset, declare -n, eval ...) is denied."""
    allowed = []
    for m in EXPORT_STMT.finditer(command):
        for a in re.finditer(r"(TEAM_\w+|PATH)=([^\s;&|]*)", m.group(1)):
            if a.group(1).startswith('TEAM_') and not _protected_literal(a.group(2)):
                allowed.append((m.start(1) + a.start(1), m.start(1) + a.end(1)))
    for m in TEAM_NAME.finditer(command):
        before = command[:m.start()]
        if before.endswith('$') or (before.endswith('${') and command[m.end():m.end() + 1] == '}'):
            continue
        if before.endswith('AI_DEV_'):
            continue  # AI_DEV_TEAM_*: the team's own switches, not the brief variables
        if any(a <= m.start() < b for a, b in allowed):
            continue
        return True
    return False


def _bash_names_claude(command, cwd):
    """Fail closed: the command text names a repo `.claude` folder (other than `.claude/worktrees/<id>/...`), a
    settings file name, or runs from or writes into such a folder; under ~/.claude and the config folder only
    `settings*.json`, `hooks/` and the folder itself are protected (the plugin cache scripts run by path); a word
    that cannot be read (`$`, a backtick, an unquoted glob) and may build such a name, or is the destination of
    cd / cp / mv / rm / tee / ln / install / sed -i or a redirect, is denied (a documented residual beyond this)."""
    homes = _claude_homes()
    def keep(m):
        return ' ' if '..' not in m.group(0).split('/') else m.group(0)
    def home_word(m):
        word = _home_word(m.group(0))
        if not os.path.isabs(word) or re.search(r"[$`*?\[]", word):
            return m.group(0)
        word = os.path.realpath(word)
        for home in homes:
            home = os.path.realpath(home)
            if word == home or word.startswith(home + '/'):
                rel = os.path.relpath(word, home)
                if rel == '.' or rel.split('/')[0] == 'hooks' or re.fullmatch(r"settings[^/]*\.json", os.path.basename(rel)):
                    raise _Protected()
                return ' '
        return m.group(0)
    command = re.sub(r"\\(.)", r"\1", command, flags=re.S)  # backslash escapes: `.\claude` is `.claude`
    if _team_var_tampered(command):
        return True
    try:
        text = ALLOWED_CLAUDE.sub(keep, command)
        text = re.sub(r"[^\s'\"`;&|()<>]+", home_word, text)
    except _Protected:
        return True
    plain = text.replace('"', '').replace("'", "")
    if any(CLAUDE_SEGMENT.search(t) or SETTINGS_NAME.search(t) or 'CLAUDE_CONFIG_DIR' in t for t in (text, plain)):
        return True
    if _claude_dir(cwd):
        return True
    targets, _ = bash_write_targets(command)
    for t in targets:
        if not t.startswith('$') and _claude_dir(os.path.abspath(os.path.join(cwd, os.path.expanduser(t)))):
            return True
    # unreadable words
    def dynamic(word):
        quoted_out = re.sub(r"\"[^\"]*\"|'[^']*'", '', word)
        return '$' in word or '`' in word or bool(re.search(r"[*?\[]", quoted_out))
    def exempt(word):
        word = word.strip('"\'')
        return bool(TEAM_VAR_WORD.fullmatch(word)) and not SETTINGS_NAME.search(word) and 'hooks' not in word
    for w in WORD.findall(text):
        if dynamic(w) and not exempt(w) and re.search(r"cl|\.c|sett|CLAUDE", w.replace('"', '').replace("'", "").replace('.cargo/', '/')):
            return True
    dests = list(targets) + _removed_or_moved(command)
    for line in command.replace('\n', ';').split(';'):
        toks = _line_tokens(line) or line.split()
        for seg in _segments(toks):
            k = _command_at(seg)
            if 0 <= k < len(seg) and os.path.basename(seg[k]) in DEST_PROGRAMS:
                dests += [t for t in seg[k + 1:] if not t.startswith('-')]
    return any(dynamic(d) and not exempt(d) for d in dests)


class _Protected(Exception):
    pass


def _hooks_path(path):
    """`.claude/hooks/**` anywhere, `~/.claude/hooks/**` and the config folder's `hooks/**`, through links and `..`."""
    for p in {os.path.abspath(path), os.path.realpath(path)}:
        parts = p.split('/')
        if any(a == '.claude' and b == 'hooks' for a, b in zip(parts, parts[1:])):
            return True
        for home in _claude_homes():
            for h in {os.path.join(home, 'hooks'), os.path.join(os.path.realpath(home), 'hooks')}:
                if inside(p, h):
                    return True
    return False


def settings_write_denied(data):
    """Native mode only (the caller checks native_session): an Edit / Write onto a Claude settings or hooks file, and
    any Bash command that names a `.claude` folder, a settings file or the config folder, or runs from one (reads
    too: no agent needs them). A vr-ide worker runs with edits accepted and no permission prompt, so these files are
    the only way it could switch its own hooks or permissions off."""
    try:
        if data.get('tool_name') in EDIT_TOOLS:
            target = _tool_target(data)
            return bool(target) and (_settings_file(target) or _hooks_path(target) or (_claude_dir(target) and bool(
                re.fullmatch(r"settings[^/]*\.json", os.path.basename(target)))))
        if data.get('tool_name') == 'Bash':
            command = (data.get('tool_input') or {}).get('command') or ''
            return _bash_names_claude(command, data.get('cwd') or os.getcwd())
    except Exception:  # fail closed: any error inside a native rule denies
        return True
    return False


def _native_find_denied(command):
    """Native mode: `find` with -delete, -ok / -okdir, or -exec / -execdir of a removing program, whatever its path."""
    for seg in _segments(_line_tokens(command.replace('\n', ' ')) or command.split()):
        i = _command_at(seg)
        if i < 0 or i >= len(seg):
            continue
        rest = seg[i + 1:]
        if os.path.basename(seg[i]) == 'xargs':
            if any(os.path.basename(t) in ('rm', 'unlink', 'shred', 'mv', 'rmdir', 'sh', 'bash') for t in rest):
                return True
            continue
        if os.path.basename(seg[i]) != 'find':
            continue
        if any(t in ('-delete', '-ok', '-okdir') for t in rest):
            return True
        for k, t in enumerate(rest[:-1]):
            if t in ('-exec', '-execdir') and os.path.basename(rest[k + 1]) in ('rm', 'unlink', 'shred', 'mv', 'rmdir', 'sh', 'bash'):
                return True
    return False


NATIVE_BOARD_NAMES = ('02_tasks*.md', 'board-*.json')
NATIVE_BOARD_REASON = (
    "ai-dev-team guard (native mode, AI_DEV_TEAM_NATIVE=1): the task board belongs to vr-ide - `.ai-dev-team/workspace/"
    "board-*.json` is its store and `02_tasks*.md` its rendering, so neither is edited by hand (only the leader "
    "writes a board markdown vr-ide does not own yet, with no board-<feature>.json beside it; run-level note lines go "
    "in `notes-<feature>.md`). Change the board "
    "with the mcp__vr-ide-team__ tools (board_list, board_add_task, board_update_task, board_set_status; a row "
    "reaches done only through merge_task); a refused call is read again with board_list and redone.")


NATIVE_WS_VARS = ('$TEAM_WS', '${TEAM_WS}', '$TEAM_STATE/workspace', '${TEAM_STATE}/workspace')
LEADING_CD = re.compile(r"""^\s*cd\s+(?P<dir>"[^"]*"|'[^']*'|[^\s;&|'"]+)\s*(?:&&|;)""")


def _native_board_path(path):
    """True for a rendered board file: `<...>/.ai-dev-team/workspace/02_tasks*.md` or `board-*.json`, by the given
    path or the file it resolves to; `$TEAM_WS/<name>` / `$TEAM_STATE/workspace/<name>` count too (a shell target
    not yet expanded)."""
    for p in {path, os.path.realpath(path)} if os.path.isabs(path) else {path}:
        parent, name = os.path.split(p.rstrip('/'))
        # case folded: on a case-insensitive volume (macOS) `02_Tasks.md` is the board
        if not any(fnmatch.fnmatchcase(name.lower(), pat) for pat in NATIVE_BOARD_NAMES):
            continue
        if parent.endswith('.ai-dev-team/workspace') or parent in NATIVE_WS_VARS:
            return True
    return False


def _native_resolve(cwd, t):
    if t.startswith('$'):
        return t
    if cwd.startswith('$'):
        return t if os.path.isabs(t) else cwd.rstrip('/') + '/' + t
    return os.path.abspath(os.path.join(cwd, t))


SOURCE_PROGRAMS = ('rm', 'mv', 'unlink', 'shred', 'rmdir')
GLOB_CHARS = re.compile(r"[*?\[]")


def _removed_or_moved(command, depth=0):
    """The operands of rm / mv / unlink / shred / rmdir in a command (any option dropped): their source side."""
    if depth > 6:
        return []
    out = []
    flat, bodies = _split_substitutions(_drop_note_heredocs(re.sub(r"\\\r?\n", '', command)))
    for body in bodies:
        out += _removed_or_moved(body, depth + 1)
    for line in flat.split('\n'):
        tokens = _line_tokens(line) if line.strip() else []
        if tokens is None:
            tokens = line.split()  # unreadable: judge the words as they are
        for tok in tokens:
            if re.search(r"\s", tok):
                out += _removed_or_moved(tok, depth + 1)
        for seg in _segments(tokens):
            i = _command_at(seg)
            if i < 0 or i >= len(seg):
                continue
            prog, rest = os.path.basename(seg[i]), seg[i + 1:]
            if prog in SOURCE_PROGRAMS:
                out += [t for t in rest if t == '--' or not t.startswith('-')]
            elif prog == 'git' and 'clean' in rest:
                after = [t for t in rest[rest.index('clean') + 1:] if t != '--' and not t.startswith('-')]
                out += after or ['.']
            elif prog == 'find' and ('-delete' in rest or '-exec' in rest or '-execdir' in rest):
                start = []
                for t in rest:
                    if t.startswith(('-', '(', '!')):
                        break
                    start.append(t)
                out += start or ['.']
    return [t for t in out if t != '--']


def _native_board_source(path):
    """A removed / moved operand that is a board file, a glob in the workspace folder, or the workspace itself
    (or its `.ai-dev-team` parent)."""
    if _native_board_path(path):
        return True
    parent, name = os.path.split(path.rstrip('/'))
    in_ws = parent.endswith('.ai-dev-team/workspace') or parent in NATIVE_WS_VARS
    if in_ws and GLOB_CHARS.search(name):
        return True
    return path.rstrip('/').endswith(('.ai-dev-team/workspace', '.ai-dev-team')) or path.rstrip('/') in NATIVE_WS_VARS


def _native_board_unowned(data, target):
    """A leader Write / Edit of a board markdown vr-ide does not own yet: no `board-<feature>.json` beside it (the
    first board before its import, or one whose first import was refused as unparseable, so the leader can fix it;
    a fresh checkout too, the json is git-ignored). Never through a link anywhere in the path. Once the json exists
    the markdown is vr-ide's rendering and stays denied (a later refused re-import is the user's to clear)."""
    if data.get('agent_id') or data.get('tool_name') not in ('Write', 'Edit', 'MultiEdit'):
        return False
    parent, name = os.path.split(target)
    # no link from the run root down (a linked ancestor above the repo, e.g. a linked home or macOS /tmp, is fine)
    run_root = os.path.dirname(os.path.dirname(os.path.normpath(parent)))
    rel = os.path.relpath(os.path.normpath(target), run_root)
    if rel.startswith('..') or os.path.realpath(target) != os.path.join(os.path.realpath(run_root), rel):
        return False
    m = re.fullmatch(r"02_tasks(?:-([a-z0-9-]+))?\.md", name, flags=re.I)
    if not m:
        return False
    json_name = f"board-{m.group(1) or 'main'}.json".lower()
    try:
        entries = os.listdir(parent)
    except FileNotFoundError:
        entries = []
    # case folded, so a case-insensitive volume cannot hide the json behind another spelling
    return not any(e.lower() == json_name for e in entries)


def native_board_denied(data):
    """Native mode only (AI_DEV_TEAM_NATIVE=1, set by vr-ide for the team leader session): an Edit / Write (or a
    Bash write by a known form) of a rendered board file, by the leader or any agent of its process (they share its
    env). The leader alone may write a board markdown vr-ide does not own yet (`_native_board_unowned`). An
    interpreter run (python, node, perl, ruby, ...) whose command names a board file is denied too, since its writes
    cannot be read. Without the env nothing changes; any error inside denies (it runs ahead of the leader rules)."""
    if os.environ.get(NATIVE_ENV) != '1' and not worker_session():
        return False
    try:
        tool = data.get('tool_name')
        if tool in EDIT_TOOLS:
            target = _tool_target(data)
            if not target or not _native_board_path(target):
                return False
            return not _native_board_unowned(data, target)
        if tool == 'Bash':
            command = (data.get('tool_input') or {}).get('command') or ''
            cwd = data.get('cwd') or os.getcwd()
            cd = LEADING_CD.match(command)
            if cd:
                where = cd.group('dir')
                if where[:1] in '"\'' and where[-1:] == where[:1]:
                    where = where[1:-1]
                cwd = where if where.startswith('$') else os.path.abspath(os.path.join(cwd, os.path.expanduser(where)))
            if _native_find_denied(command):
                return True
            if INTERPRETER_WORD.search(command) and BOARD_NAME_WORD.search(command):
                return True
            targets, _ = bash_write_targets(command)
            for t in targets:
                if _native_board_path(_native_resolve(cwd, t)):
                    return True
            for t in _removed_or_moved(command):
                if _native_board_source(_native_resolve(cwd, t)):
                    return True
        return False
    except Exception:  # fail closed: any error inside a native rule denies
        return True


# A program that runs code given on its command line or stdin; its file writes cannot be read from the command.
INTERPRETER_WORD = re.compile(
    r"(?:^|[\s;&|(`])(?:[^\s;&|()<>`'\"]*/)?(?:python[\d.]*|pypy[\d.]*|node(?:js)?|perl|ruby|php|deno|bun|lua|tclsh|"
    r"osascript)(?=[\s;&|)<>`'\"]|$)")
BOARD_NAME_WORD = re.compile(r"(?<![\w-])(?:02_tasks[\w.-]*\.md|board-[\w.-]*\.json)(?![\w-])", re.I)

GUARD_LINE = re.compile(r'^[ \t]*leader_guard\b.*$', re.M)
GUARD_LINE_REASON = (
    "ai-dev-team guard (native mode): only the user turns the guard off - no tool call adds or changes a "
    "`leader_guard` line, and `.ai-dev-team/local.md` is changed only with Edit or Write (never a Bash redirect, tee, "
    "cp, mv, sed -i or a script), so the guard can read the change. Report the need to the leader instead.")


def _edited_text(data, current):
    """The file text an Edit / Write / MultiEdit call would leave, from the current text."""
    tool_input = data.get('tool_input') or {}
    tool = data.get('tool_name')
    if tool == 'Write':
        return str(tool_input.get('content') or '')
    edits = tool_input.get('edits') if tool == 'MultiEdit' else [tool_input]
    text = current
    for edit in edits or []:
        if not isinstance(edit, dict):
            continue
        old, new = str(edit.get('old_string') or ''), str(edit.get('new_string') or '')
        text = text.replace(old, new) if edit.get('replace_all') else text.replace(old, new, 1)
    return text


BRACE = re.compile(r"\{([^{}]*)\}")


def _brace_words(word, limit=64):
    """The words a shell brace expansion makes of `word` (`{a,b}` lists and single-character `{a..c}` ranges)."""
    for match in BRACE.finditer(word):
        body = match.group(1)
        if ',' in body:
            alts = body.split(',')
        elif re.fullmatch(r"(.)\.\.(.)", body) and ord(body[3]) - ord(body[0]) < limit:
            alts = [chr(c) for c in range(ord(body[0]), ord(body[3]) + 1)]
        else:
            continue
        out = []
        for alt in alts:
            out += _brace_words(word[:match.start()] + alt + word[match.end():], limit)
            if len(out) > limit:
                break
        return out[:limit + 1]
    return [word]


def _matches_name(target, name):
    base = target.rstrip('/').rsplit('/', 1)[-1]
    return any(fnmatch.fnmatchcase(name, w) for w in _brace_words(base)) if base else False


def guard_line_denied(data):
    """Native mode only (the caller checks native_session), ahead of the `leader_guard: off` switch: a tool call that
    would add or change a `leader_guard` line of local.md, or change local.md through Bash, where the result cannot be
    read. Only the user turns the guard off; a worker or agent never can. Any error inside denies."""
    try:
        tool = data.get('tool_name')
        if tool in EDIT_TOOLS:
            target = _tool_target(data)
            # resolved first, so a link elsewhere that points at local.md is judged as local.md
            target = os.path.realpath(target) if target else None
            if not target or os.path.basename(target) != 'local.md':
                return False
            if tool == 'NotebookEdit':
                return True
            try:
                with open(target, encoding='utf-8', errors='replace') as fh:
                    current = fh.read()
            except FileNotFoundError:
                current = ''
            before = set(GUARD_LINE.findall(current))
            return bool(set(GUARD_LINE.findall(_edited_text(data, current))) - before)
        if tool != 'Bash':
            return False
        command = (data.get('tool_input') or {}).get('command') or ''
        targets, unread = bash_write_targets(command)
        if any(_matches_name(t, 'local.md') for t in targets) or (unread and 'local.md' in command):
            return True
        if 'leader_guard' in command:
            writes = [t for t in targets if t not in ('/dev/null', '/dev/stdout', '/dev/stderr')]
            return bool(writes or unread or re.search(r"\b(python3?|perl|node|ruby|sh|bash|zsh|eval)\b", command))
        return False
    except Exception:  # fail closed
        return True


# Bash write targets: a redirect, tee, cp / mv / ln / install / rsync (destination), dd of=, truncate, and the
# files of an in-place sed / perl.
COPY_PROGRAMS = ('cp', 'mv', 'ln', 'install', 'rsync')


def _in_place_files(words):
    """Files an in-place `sed` / `perl` call rewrites (the script itself left out), else []."""
    base = os.path.basename(words[0])
    if base == 'sed':
        return _sed_files(words[1:]) or []
    if base != 'perl':
        return []
    in_place, script, files, i = False, False, [], 1
    while i < len(words):
        tok = words[i]
        if tok.startswith('-') and not tok.startswith('--') and len(tok) > 1:
            in_place = in_place or 'i' in tok[1:]
            if tok[-1] in 'eE':
                script, i = True, i + 1
        elif not tok.startswith('-'):
            files.append(tok)
        i += 1
    if not in_place:
        return []
    return files if script else files[1:]


def _line_write_targets(tokens):
    targets = []
    for i, tok in enumerate(tokens):
        if tok and set(tok) <= PUNCT and '>' in tok and i + 1 < len(tokens):
            nxt = tokens[i + 1]
            if (nxt and set(nxt) <= PUNCT) or (tok.endswith('&') and re.fullmatch(r"\d+-?|-", nxt)):
                continue  # `2>&1`, `>&-`: a descriptor, not a file
            targets.append(nxt)
    for seg in _segments(tokens):
        at = _command_at(seg)
        if at < 0 or at >= len(seg):
            continue
        words = seg[at:]
        base, args = os.path.basename(words[0]), words[1:]
        plain = [a for a in args if not a.startswith('-')]
        if base == 'tee':
            targets += plain
        elif base in COPY_PROGRAMS:
            named = [args[j + 1] for j, a in enumerate(args[:-1]) if a in ('-t', '--target-directory')]
            named += [a.split('=', 1)[1] for a in args if a.startswith('--target-directory=')]
            targets += named or plain[-1:]
        elif base == 'dd':
            targets += [a[3:] for a in args if a.startswith('of=')]
        elif base == 'truncate':
            targets += plain
        else:
            targets += _in_place_files(words)
    return targets


def bash_write_targets(command, depth=0):
    """(targets, unread): the files a Bash command writes by the forms above, also inside `$(...)`, backticks and
    code strings (`bash -c '…'`); `unread` is True when a line cannot be read."""
    if depth > 6:
        return [], True
    command = re.sub(r"\\\r?\n", '', command)
    flat, bodies = _split_substitutions(_drop_note_heredocs(command))
    targets, unread = [], False
    for body in bodies:
        more, bad = bash_write_targets(body, depth + 1)
        targets += more
        unread = unread or bad
    for line in flat.split('\n'):
        if not line.strip():
            continue
        tokens = _line_tokens(line)
        if tokens is None:
            unread = True
            continue
        targets += _line_write_targets(tokens)
        for tok in tokens:
            if re.search(r"\s", tok):  # code handed to a shell or interpreter as one argument
                more, bad = bash_write_targets(tok, depth + 1)
                targets += more
                unread = unread or bad
    return targets, unread


def _settings_file(path):
    """A Claude settings file (hooks, permissions, `disableAllHooks`): `settings*.json` in a `.claude` folder (the
    project's or ~/.claude) or in the account config folder."""
    if not re.fullmatch(r"settings[^/]*\.json", os.path.basename(path)):
        return False
    folders = {os.path.dirname(path), os.path.dirname(os.path.realpath(path))}
    config = os.environ.get('CLAUDE_CONFIG_DIR')
    return any(os.path.basename(d) == '.claude' for d in folders) or bool(
        config and any(inside(d, os.path.abspath(config)) for d in folders))


def _line_tokens(line):
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=';&|()<>')
        lexer.whitespace_split = True
        return list(lexer)
    except ValueError:
        return None


PUNCT = set(';&|()<>')
SHELL_LEAD = ('do', 'then', 'else', 'elif', 'if', 'while', 'until', '!', '{', 'time', 'nohup')
# Programs that run the next word as the command, with their options that take a value.
WRAPPERS = {'env': ('-u', '-C', '--unset', '--chdir'), 'command': (), 'exec': ('-a',), 'busybox': (), 'setsid': (),
            'sudo': ('-u', '-g', '-C', '-D', '-h', '-p', '-r', '-t', '-U', '--user', '--group'), 'doas': ('-u', '-C'),
            'nice': ('-n', '--adjustment'), 'timeout': ('-s', '-k', '--signal', '--kill-after'),
            'ionice': ('-c', '-n', '-p'), 'stdbuf': ('-i', '-o', '-e')}


def _command_at(tokens):
    """Index of the program word of one simple command, past `VAR=x`, shell keywords and wrappers such as `env`,
    `sudo`, `nice`, `timeout <time>` (any path) with their options; -1 when it cannot be read (`env -S`, whose
    program sits inside one string)."""
    i = 0
    while i < len(tokens):
        tok, base = tokens[i], os.path.basename(tokens[i])
        if tok in SHELL_LEAD or re.fullmatch(r"[A-Za-z_]\w*=\S*", tok):
            i += 1
        elif base in WRAPPERS:
            i += 1
            while i < len(tokens) and tokens[i].startswith('-') and tokens[i] != '-':
                if base == 'env' and (tokens[i] in ('-S', '--split-string') or tokens[i].startswith(('-S', '--split-string='))):
                    return -1
                i += 2 if tokens[i] in WRAPPERS[base] else 1
            if base == 'timeout' and i < len(tokens):
                i += 1  # the duration
        else:
            return i
    return i


def _segments(tokens):
    """The simple commands of a token list, split at every operator; a redirect's file descriptor is dropped."""
    out, seg = [], []
    for tok in tokens + [';']:
        if tok and set(tok) <= PUNCT:
            if seg and seg[-1].isdigit() and set(tok) & set('<>'):
                seg.pop()  # the file descriptor of a redirect such as 2>/dev/null
            if seg:
                out.append(seg)
            seg = []
        else:
            seg.append(tok)
    return out


SUBST_HEREDOC = re.compile(r"(?<!<)(<<-?[ \t]*(['\"]?)(\w+)\2)([^\n]*)\n(.*?)^([ \t]*\3[ \t]*)$", re.S | re.M)


def _split_substitutions(text):
    """`text` with each `$(...)` and backtick part replaced by __SUBST__, plus the bodies (the shell runs them).
    Single-quoted text holds no substitution; inside double quotes a `'` is a plain character."""
    bodies, out, j, n, in_dq = [], [], 0, len(text), False
    while j < n:
        ch = text[j]
        if ch == '\\':
            out.append(text[j:j + 2])
            j += 2
        elif ch == '"':
            in_dq = not in_dq
            out.append(ch)
            j += 1
        elif ch == "'" and not in_dq:
            end = text.find("'", j + 1)
            end = n - 1 if end < 0 else end
            out.append(text[j:end + 1])
            j = end + 1
        elif text.startswith('$(', j):
            end = _subst_end(text, j)
            bodies.append(text[j + 2:end])
            out.append(' __SUBST__ ')
            j = end + 1
        elif ch == '`':
            end = text.find('`', j + 1)
            end = n - 1 if end < 0 else end
            bodies.append(text[j + 1:end])
            out.append(' __SUBST__ ')
            j = end + 1
        else:
            out.append(ch)
            j += 1
    return ''.join(out), bodies


def _drop_note_heredocs(command):
    """Drop the body of a heredoc that only `cat` / `tee` store (a note appended to a file). A body the line runs
    (piped into a shell or interpreter) or an unquoted one holding a substitution stays and is checked."""
    def body(match):
        head = command[command.rfind('\n', 0, match.start()) + 1:match.start()]
        runs = RUNS_TEXT.search(head + match.group(4))
        live = not match.group(2) and ('$(' in match.group(5) or '`' in match.group(5))
        if _command_word(head) not in DATA_SINKS or runs or live:
            return match.group(0)
        return match.group(1) + match.group(4) + '\n' + match.group(6)
    return SUBST_HEREDOC.sub(body, command)


DATA_HEREDOC = re.compile(r"<<-?[ \t]*(['\"])(\w+)\1([^\n]*)\n(.*?)^[ \t]*\2[ \t]*$", re.S | re.M)
PLAIN_HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(\w+)([^\n]*)\n(.*?)^[ \t]*\1[ \t]*$", re.S | re.M)
ANY_HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(['\"]?)(\w+)\1[^\n]*\n.*?^[ \t]*\2[ \t]*$", re.S | re.M)
# Names a lookup only prints (`command -v`, `which`, `type`, `whereis`) and the words of a `for` list are data.
LOOKUP_ARGS = re.compile(r"((?:^|[;&|(\n])\s*(?:(?:if|elif|while|until|do|then|else|!)\s+)*(?:command\s+-[vV]|which|type|whereis)\b)"
                         r"([^;&|\n)`]*)")
FOR_LIST = re.compile(r"((?:^|[;&|(\n])\s*for\s+\w+\s+in\b)([^;\n]*)")
PY_RUNS = re.compile(r"\b(subprocess|Popen|pty|pexpect|commands)\b|\bos\.(system|popen|exec|spawn|posix_spawn|fork)")
PY_STRING = re.compile(r"'''.*?'''|\"\"\".*?\"\"\"|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"", re.S)
DATA_SINKS = ('cat', 'tee')
DATA_COMMANDS = DATA_SINKS + ('grep', 'egrep', 'fgrep', 'rg', 'echo', 'printf')
RUNS_TEXT = re.compile(
    r"\|\s*(?:sudo\s+)?(?:\S*/)?(?:(?:ba|z|da|k)?sh|python3?|perl|node|ruby|xargs|ssh|eval|source)\b"
    r"|(?:^|[;&|(\n]|\$\()\s*(?:eval|source|\.)\s")


def _command_word(text):
    """First word of the last simple command in `text`, skipping `VAR=value` prefixes."""
    words = re.split(r"[;&|(`\n]|\$\(", text)[-1].split()
    while words and re.match(r"\w+=", words[0]):
        words.pop(0)
    return os.path.basename(words[0]) if words else ''


def _subst_end(text, i):
    """Index of the `)` closing the `$(` at text[i], or of the last character when it never closes."""
    depth, j, n = 0, i + 1, len(text)
    while j < n:
        ch = text[j]
        if ch == '\\':
            j += 2
            continue
        if ch == "'":
            end = text.find("'", j + 1)
            j = n if end < 0 else end + 1
            continue
        if ch == '"':
            j = _dquote_end(text, j) + 1
            continue
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return n - 1


def _dquote_end(text, i):
    """Index of the `"` closing the double quote at text[i] (a `$(...)` inside may hold its own quotes); -1 if none."""
    j, n = i + 1, len(text)
    while j < n:
        ch = text[j]
        if ch == '\\':
            j += 2
        elif ch == '"':
            return j
        elif text.startswith('$(', j):
            j = _subst_end(text, j) + 1
        elif ch == '`':
            end = text.find('`', j + 1)
            j = n if end < 0 else end + 1
        else:
            j += 1
    return -1


def _substitutions(text, strip):
    """Only the `$(...)` and backtick parts of double-quoted text: the shell runs them, the rest is plain data."""
    kept, j, n = [], 0, len(text)
    while j < n:
        if text[j] == '\\':
            j += 2
        elif text.startswith('$(', j):
            end = _subst_end(text, j)
            kept.append(_quoted_args(text[j:end + 1], strip))
            j = end + 1
        elif text[j] == '`':
            end = text.find('`', j + 1)
            end = n - 1 if end < 0 else end
            kept.append(text[j:end + 1])
            j = end + 1
        else:
            j += 1
    return ' '.join(kept)


def _quoted_args(command, strip):
    """`command` with quoted arguments of DATA_COMMANDS emptied (all of them when strip is None).

    A double-quoted argument keeps its `$(...)` and backtick substitutions, which the shell runs."""
    out, scan, i, n = [], [], 0, len(command)
    while i < n:
        ch = command[i]
        if ch == '\\':
            out.append(command[i:i + 2])
            scan.append('xx')
            i += 2
        elif ch == '"':
            j = _dquote_end(command, i)
            if j < 0:
                out.append(command[i:])
                break
            data = strip is None or _command_word(''.join(scan)) in DATA_COMMANDS
            out.append('"%s"' % _substitutions(command[i + 1:j], strip) if data else command[i:j + 1])
            scan.append('""')
            i = j + 1
        elif ch == "'":
            end = command.find("'", i + 1)
            if end < 0:
                out.append(command[i:])
                break
            data = strip is None or _command_word(''.join(scan)) in DATA_COMMANDS
            out.append("''" if data else command[i:end + 1])
            scan.append("''")
            i = end + 1
        else:
            out.append(ch)
            scan.append(ch)
            i += 1
    return ''.join(out)


def strip_data(command):
    """Drop text a command only stores or searches and never runs, so the shared-tree patterns do not match words
    inside it: the body of a heredoc fed to `cat` / `tee` (an unquoted one keeps its `$(...)` / backtick parts),
    the string literals of a `python3 -` heredoc that starts no process, quoted arguments of cat, tee, grep, rg,
    echo and printf (single- or double-quoted; a double-quoted one keeps its `$(...)` / backtick parts), the names
    after `command -v` / `which` / `type` / `whereis` and the words of a `for` list. Nothing is dropped when that
    text is piped into a shell or interpreter, or eval'd."""
    def head_of(match):
        return command[command.rfind('\n', 0, match.start()) + 1:match.start()]

    def heredoc(match):
        head = head_of(match)
        word = _command_word(head)
        if RUNS_TEXT.search(head + match.group(3)):
            return match.group(0)
        body = PY_STRING.sub("''", match.group(4))
        if word in ('python', 'python3') and not PY_RUNS.search(body):
            return "<<'%s'%s\n%s%s" % (match.group(2), match.group(3), body, match.group(2))
        if word not in DATA_SINKS:
            return match.group(0)
        return "<<'%s'%s\n%s" % (match.group(2), match.group(3), match.group(2))

    def plain_heredoc(match):
        head = head_of(match)
        if _command_word(head) not in DATA_SINKS or RUNS_TEXT.search(head + match.group(2)):
            return match.group(0)
        return "<<%s%s\n%s\n%s" % (match.group(1), match.group(2), _substitutions(match.group(3), True), match.group(1))

    command = DATA_HEREDOC.sub(heredoc, command)
    command = PLAIN_HEREDOC.sub(plain_heredoc, command)
    if RUNS_TEXT.search(_quoted_args(command, None)):
        return command
    return _strip_lists(_quoted_args(command, True))


def _strip_lists(command):
    """Empty the names of a lookup and the words of a `for` list outside heredoc bodies; substitutions stay."""
    def lists(text):
        keep = lambda m: m.group(1) + ' ' + _substitutions(m.group(2), True)
        return FOR_LIST.sub(keep, LOOKUP_ARGS.sub(keep, text))

    out, last = [], 0
    for match in ANY_HEREDOC.finditer(command):
        out.append(lists(command[last:match.start()]))
        out.append(match.group(0))
        last = match.end()
    out.append(lists(command[last:]))
    return ''.join(out)


def shared_tree_match(data, agent):
    """(rule, fragment) of the first shared-tree pattern the command matches once its data text is dropped."""
    command, _ = strip_git_globals((data.get('tool_input') or {}).get('command') or '')
    command = strip_data(command)
    match = SHARED_TREE.search(command)
    if match:
        rule = next(name for name, text in match.groupdict().items() if text is not None).replace('_', '-')
        raw = match.group(0)
        if raw.rstrip(' \t\n;)').endswith('&'):  # a trailing &: quote the end of its command line
            line = command[:match.start() + raw.rindex('&') + 1]
            return rule, line[line.rfind('\n') + 1:][-60:].strip()
        end = match.end()
        while end < len(command) and command[end] not in ' \t\n;&|)':
            end += 1  # finish the word the pattern stopped in
        return rule, command[match.start():end].strip(' \t\n;)')
    match = agent and AGENT_GIT.search(command)
    return ('BASE-24', match.group(0)) if match else None


def shared_tree_denied(data, agent):
    return bool(shared_tree_match(data, agent))


def shared_reason(found):
    rule, fragment = found
    advice = SHARED_ADVICE[rule]
    if rule == 'BASE-24' and FILE_GIT.match(fragment):
        advice += " To move, delete or add files, use plain mv/rm with an explicit file list (BASE-11)."
    return SHARED_REASON.format(rule=rule, fragment=fragment.replace('`', "'"), advice=advice)


def stage_denied(data, root):
    """Leader `git add` of everything or of a folder: only a task's own files are staged (BASE-7)."""
    command, cdir = strip_git_globals((data.get('tool_input') or {}).get('command') or '')
    if STAGE_ALL.search(command) or STAGE_STATUS.search(command) or STAGE_LIST.search(command):
        return True
    base = os.path.join(data.get('cwd') or root, cdir) if cdir else (data.get('cwd') or root)
    for match in re.finditer(r"\bgit\s+add\s+([^;&|\n]+)", command):
        for arg in match.group(1).split():
            if arg.startswith('-') or arg.startswith('$('):
                continue
            path = os.path.join(base, arg)
            rel = os.path.relpath(os.path.abspath(path), root)
            if os.path.isdir(path) and (rel.startswith('..') or rel.split(os.sep, 1)[0] not in ALLOWED_DIRS):
                return True
    return False


MERGE_STEP = re.compile(r"\bgit\s+merge(?![-\w])(?!\s+--(?:abort|quit|continue)\b)")
CHAINED_MERGE_REASON = (
    "ai-dev-team leader guard: one `git merge` per command (verdict gate item 32). Merge the main branch into "
    "the worktree first, check it exited clean (`git -C <worktree> diff --name-only --diff-filter=U` empty, "
    "merge check green), and only then merge the branch into the main branch in a separate call; a conflict in "
    "the worktree goes to a developer who removes the markers.")


def chained_merge_denied(data):
    """Two merges in one leader command: the merge into the main branch would run before the worktree merge was checked."""
    command, _ = strip_git_globals((data.get('tool_input') or {}).get('command') or '')
    return len(MERGE_STEP.findall(strip_data(command))) > 1


LEADER_CD = re.compile(r'(?:^|&&|\|\||;|\n)\s*cd(?:\s|$)')
CD_REASON = (
    "ai-dev-team leader guard: the leader never `cd`s — its shell keeps the directory between calls and the "
    "user's `!` commands run in it. Use absolute paths, `git -C <dir>`, a tool's own directory flag, or a "
    "subshell `( cd <dir> && … )`.")


def cd_denied(data):
    """A leader `cd` outside a subshell changes the directory the user's commands run in."""
    command = (data.get('tool_input') or {}).get('command') or ''
    if command.lstrip().startswith('('):
        return False
    return bool(LEADER_CD.search(command))


def bash_denied(data):
    command = (data.get('tool_input') or {}).get('command') or ''
    if '.ai-dev-team' in command:
        return False
    if BASH_WRITES.search(command):
        return True
    return bool(PY_HEREDOC.search(command) and PY_WRITES.search(command))


def retype_denied(data):
    """Agent edits that re-type text through a python heredoc (COST-8)."""
    command = (data.get('tool_input') or {}).get('command') or ''
    return bool(PY_HEREDOC.search(command) and PY_WRITES.search(command) and PY_RETYPE.search(command))


NODE_EVAL = re.compile(r"\bnode\s+(-[A-Za-z-]+\s+)*(-e\b|--eval\b|-p\b|--print\b|-\s*<<|<<)")
NODE_WRITES = re.compile(r"\b(writeFileSync|writeFile|appendFileSync|appendFile)\s*\(")
PY_INLINE = re.compile(r"\bpython3?\s+(-[A-Za-z]+\s+)*(-\s*<<|-c\b)")
PY_OPEN_WRITE = re.compile(
    r"(?<![\w.])open\(\s*(?P<path>[^,()]+(?:\([^()]*\))?[^,()]*?)\s*,\s*(?:mode\s*=\s*)?[rbf]?['\"](?P<mode>[rwaxbt+]+)['\"]")
PY_RECEIVER = r"((?:pathlib\.)?Path\([^()]*\)|[A-Za-z_][\w.]*)"
PY_METHOD_WRITE = re.compile(PY_RECEIVER + r"\.(?:write_text|write_bytes)\(")
PY_METHOD_OPEN = re.compile(PY_RECEIVER + r"\.open\(\s*(?:mode\s*=\s*)?['\"](?P<mode>[rwaxbt+]+)['\"]")
PY_ANY_METHOD_WRITE = re.compile(r"\.(write_text|write_bytes)\(")
SCRATCH_PATH = re.compile(r"\.ai-dev-team/|\.ai-dev-team['\"]|TEAM_WS|TEAM_STATE|['\"/]tmp/|^['\"]?/tmp/")
SED_FANOUT = re.compile(
    r"\bxargs\b[^|;&\n]*\bsed\s[^|;&\n]*(-[A-Za-z]*i|--in-place)"
    r"|-exec(dir)?\s+sed\s[^;\n]*(-[A-Za-z]*i|--in-place)"
    r"|\bfor\s+\w+\s+in\b[^\n]*?;?\s*do\b[^\n]*?\bsed\s[^|;&\n]*(-[A-Za-z]*i|--in-place)", re.S)
WRITE_REASON = (
    "ai-dev-team guard (COST-8): an inline node or python script that writes project files, or `sed -i` over several "
    "files, is not allowed. Use the Edit tool (all changes to one file in one pass), `perl -pi -e` for one substitution "
    "across many files, or `git apply` with a unified diff; `sed -i` on one file stays allowed; a script only for real "
    "logic, saved as a file under $TEAM_WS. Inline scripts may write only under .ai-dev-team/, $TEAM_WS, $TEAM_STATE "
    "or /tmp/.")


def _resolve(expr, script):
    """The text of a written path: the expression, plus the right side of a simple `name = ...` assignment."""
    expr = expr.strip()
    if re.fullmatch(r"[A-Za-z_]\w*", expr):
        match = re.search(r"(?m)(?:^|[;\s])" + re.escape(expr) + r"\s*=\s*([^\n;]+)", script)
        return match.group(1) if match else ''
    return expr


def py_write_denied(command):
    """A python heredoc or `python3 -c` that writes a file outside the team and scratch folders."""
    if not PY_INLINE.search(command):
        return False
    targets = []
    for match in PY_OPEN_WRITE.finditer(command):
        if set(match.group('mode')) & set('wax+'):
            targets.append(match.group('path'))
    for match in PY_METHOD_OPEN.finditer(command):
        if set(match.group('mode')) & set('wax+'):
            targets.append(match.group(1))
    receivers = [m.group(1) for m in PY_METHOD_WRITE.finditer(command)]
    if len(receivers) < len(PY_ANY_METHOD_WRITE.findall(command)):
        return True  # a write_text / write_bytes whose path cannot be read
    targets += receivers
    return any(not SCRATCH_PATH.search(_resolve(t, command)) for t in targets)


def _sed_files(tokens):
    """Files named by one `sed` call (tokens after `sed`), or None when it is not in-place."""
    in_place, script_given, rest, i = False, False, [], 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == '--':
            rest += tokens[i + 1:]
            break
        if tok.startswith('--'):
            if tok.startswith('--in-place'):
                in_place = True
            elif tok in ('--expression', '--file'):
                script_given, i = True, i + 1
            elif tok.startswith(('--expression=', '--file=')):
                script_given = True
        elif tok.startswith('-') and len(tok) > 1:
            flags = tok[1:]
            pos_i = flags.find('i')
            if pos_i != -1:
                in_place = True
                flags = flags[:pos_i]  # GNU sed: the rest of the cluster is the backup suffix
            if 'e' in flags or 'f' in flags:
                script_given = True
                if flags.endswith(('e', 'f')):
                    i += 1
        else:
            rest.append(tok)
        i += 1
    if not in_place:
        return None
    return rest if script_given else rest[1:]


def sed_fanout_denied(command):
    """`sed -i` over two or more files, a glob, a command substitution, xargs, find -exec or a loop."""
    if SED_FANOUT.search(command):
        return True
    for line in command.split('\n'):
        if not re.search(r"\bsed\b", line):
            continue
        line = re.sub(r"\$\([^()]*\)|`[^`]*`", ' __SUBST__ ', line)
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=';&|()<>')
            lexer.whitespace_split = True
            tokens = list(lexer)
        except ValueError:
            continue
        segment = []
        for tok in tokens + [';']:
            if tok and set(tok) <= set(';&|()<>'):
                if segment and segment[-1].isdigit() and set(tok) & set('<>'):
                    segment.pop()  # the file descriptor of a redirect such as 2>/dev/null
                if segment and os.path.basename(segment[0]) == 'sed':
                    files = _sed_files(segment[1:])
                    if files is not None and (len(files) >= 2 or any(
                            '__SUBST__' in f or re.search(r"[*?\[]", f) for f in files)):
                        return True
                segment = []
            else:
                segment.append(tok)
    return False


def inline_write_denied(data):
    """Agent edits through inline node / python scripts or a fanned-out `sed -i` (COST-8)."""
    command = (data.get('tool_input') or {}).get('command') or ''
    if NODE_EVAL.search(command) and NODE_WRITES.search(command):
        return True
    return py_write_denied(command) or sed_fanout_denied(command)


def substitution_denied(data):
    """A shell write into the team files that still expands a backtick (board pasted with command output)."""
    command = (data.get('tool_input') or {}).get('command') or ''
    if '`' not in command or not TEAM_WRITE.search(command):
        return False
    live = SINGLE_QUOTED.sub('', QUOTED_HEREDOC.sub('', command))
    return '`' in live


def extra_script_denied(data):
    """An agent writing yet another browser script into a task's qa-artifacts folder."""
    tool_input = data.get('tool_input') or {}
    cwd = data.get('cwd') or os.getcwd()
    if data.get('tool_name') == 'Write':
        target, body = tool_input.get('file_path') or '', tool_input.get('content') or ''
    else:
        command = tool_input.get('command') or ''
        match = SCRIPT_TARGET.search(command)
        if not match:
            return False
        target, body = match.group(1), command
        lead = re.match(r"\s*cd\s+([^\s;&|]+)\s*(&&|;)", command)
        if lead:
            cwd = os.path.join(cwd, os.path.expanduser(lead.group(1)))
    if not target.endswith(('.mjs', '.cjs', '.js', '.ts', '.py')) or not BROWSER_SCRIPT.search(body):
        return False
    target = os.path.abspath(os.path.join(cwd, os.path.expanduser(target)))
    folder = os.path.dirname(target)
    if 'qa-artifacts' not in folder.split(os.sep) or os.path.exists(target):
        return False
    recent = 0
    now = time.time()
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if not name.endswith(('.mjs', '.cjs', '.js', '.ts', '.py')) or now - os.path.getmtime(path) > 5400:
            continue
        with open(path, encoding='utf-8', errors='ignore') as fh:
            if BROWSER_SCRIPT.search(fh.read(20000)):
                recent += 1
    return recent >= 2


QC_WRITE_REASON = (
    "ai-dev-team guard (BASE-50): a verifier adds, edits or removes no project file while another team agent works "
    "on the tree ({others}). Put the harness under $TEAM_WS/qa-artifacts/<task>/, run a check that needs code inside "
    "the project after the review verdict or in your own copy of the tree, and hand a test worth keeping to the "
    "leader as a proposed file in your report.")


def qc_write_denied(data, root):
    """A qc agent editing a project file outside the team folders while a reviewer or developer of the session runs.

    Returns the other agents' types, else None."""
    if str(data.get('agent_type') or '').rsplit(':', 1)[-1] != 'qc':
        return None
    target = (data.get('tool_input') or {}).get('file_path') or (data.get('tool_input') or {}).get('notebook_path')
    if not target:
        return None
    target = os.path.abspath(os.path.join(data.get('cwd') or root, target))
    if not inside(target, root) or os.path.relpath(target, root).split(os.sep, 1)[0] in ALLOWED_DIRS:
        return None
    # An agent's hook input may carry the leader's transcript or the agent's own one under `<leader>/subagents/`.
    transcript = str(data.get('transcript_path') or '').split(os.sep + 'subagents' + os.sep, 1)[0]
    if not transcript.endswith('.jsonl'):
        transcript += '.jsonl'
    metas = []
    running_agents(transcript, metas)
    others = sorted({str(m.get('agentType')) for m in metas
                     if str(m.get('agentType') or '') in ('ai-dev-team:reviewer', 'ai-dev-team:developer')})
    return ', '.join(others) or None


# BASE-6: a new comment line in a code file may not tell history (what the code was, which task or round changed it).
# Keep in step with HISTORY_COMMENT in project-profiling/references/rule-checks.sh.
HISTORY_COMMENT = re.compile(
    r"\b(previously|used to|no longer|anymore|bug ?fix(es)?|hotfix|workaround for (the )?(old|previous)"
    r"|fixed (a |the |this )?(bug|issue|crash|regression)"
    r"|was (changed|renamed|moved|removed|replaced|broken|wrong)"
    r"|(changed|switched|migrated|renamed|moved) from"
    r"|now (uses|returns|calls|handles|checks|supports|reads|writes)"
    r"|(old|earlier|previous) (code|version|implementation|behaviou?r|logic)"
    r"|(fix |review |qc )?round \d+|quick pass|T\d{1,3})\b", re.I)
COMMENT_LINE = re.compile(r"^\s*(//|#(?![!\[{]|include\b|define\b|if|endif|else|pragma\b)|/\*|\*\s|--|<!--)"
                          r"|\s(//|#|--)\s")
PROSE_EXT = ('.md', '.mdx', '.txt', '.rst', '.json', '.lock', '.csv', '.svg', '.snap', '.golden', '.log', '.patch',
             '.diff')
HISTORY_REASON = (
    "ai-dev-team guard (BASE-6): this edit adds a comment that tells history: {line!r}. A comment describes only "
    "what the code does now, and only where it hides a trap (a non-obvious invariant, a required order, an outside "
    "quirk). Drop the comment, or rewrite it about the current behaviour without previously / now uses / fixed / "
    "task or round IDs; if the word is not history (a `T1` type name), rephrase the comment.")


def history_comment(data, root):
    """The first added comment line of an Edit / Write / MultiEdit on a code file that tells history, else None."""
    target = _tool_target(data)
    if not target or target.lower().endswith(PROSE_EXT):
        return None
    if inside(target, root) and os.path.relpath(target, root).split(os.sep, 1)[0] in ALLOWED_DIRS:
        return None
    if not inside(target, root) and not git_toplevel(target):
        return None
    try:
        with open(target, encoding='utf-8', errors='ignore') as fh:
            current = fh.read()
    except OSError:
        current = ''
    old = set(current.splitlines())
    tool_input = data.get('tool_input') or {}
    for edit in (tool_input.get('edits') if data.get('tool_name') == 'MultiEdit' else [tool_input]) or []:
        if isinstance(edit, dict):
            old.update(str(edit.get('old_string') or '').splitlines())
    for line in _edited_text(data, current).splitlines():
        mark = None if line in old else COMMENT_LINE.search(line)
        if mark and HISTORY_COMMENT.search(line[mark.start():]):
            return line.strip()[:160]
    return None


NOTE_FILES = ('02_tasks.md', 'decisions.md')
NOTE_TIME = re.compile(r"(?:^|\n|\\n|[/^|'\x22])[ \t]*-[ \t]+([01]\d|2[0-3]):([0-5]\d)\b")
NOTE_WRITE = re.compile(r">>?|\btee\b|\b(?:perl|sed)\b[^\n]*\s-[A-Za-z]*i")
NOTE_SLACK = 2  # minutes a literal note time may run ahead of the clock
TIME_REASON = (
    "ai-dev-team leader guard (dev-team SKILL, Progress to the user): a board note or decision line starts with a "
    "time later than the clock now ({now}). Note times come from `date +%H:%M` run at that moment, never estimated: "
    "write `- $(date +%H:%M) …` in an unquoted heredoc or echo, or run `date +%H:%M` first and use what it prints.")


def future_note_time(data, now=None):
    """A leader write to the board or decisions that adds a note line whose leading `HH:MM` is ahead of the clock.

    Only times not already at the start of a line in the target file count, so moving or correcting an existing
    line passes; earlier times (a verdict or user message recorded late) always pass. Returns the clock or None."""
    tool_input = data.get('tool_input') or {}
    if data.get('tool_name') == 'Bash':
        text = tool_input.get('command') or ''
        names = [n for n in NOTE_FILES if n in text]
        if not names or not NOTE_WRITE.search(text):
            return None
        targets = [p for p in ABS_PATH.findall(text) if os.path.basename(p) in names]
    else:
        target = tool_input.get('file_path') or ''
        if os.path.basename(target) not in NOTE_FILES:
            return None
        text = tool_input.get('new_string') or tool_input.get('content') or ''
        old = tool_input.get('old_string') or ''
        text = '\n'.join(line for line in text.split('\n') if line not in old)
        targets = [target]
    existing = ''
    for path in targets:
        try:
            with open(path, encoding='utf-8', errors='ignore') as fh:
                existing += fh.read()
        except OSError:
            pass
    clock = time.localtime(now)
    minute = clock.tm_hour * 60 + clock.tm_min
    for hour, mins in NOTE_TIME.findall(text):
        ahead = (int(hour) * 60 + int(mins) - minute) % 1440
        if NOTE_SLACK < ahead < 720 and not re.search(r"(?m)^[ \t]*-[ \t]+%s:%s\b" % (hour, mins), existing):
            return time.strftime('%H:%M', clock)
    return None


MODEL_REASON = (
    "ai-dev-team leader guard: every spawn of a team agent passes `model` explicitly, taken from the Model per role "
    "table (dev-team SKILL); an omitted model inherits the session's model instead of the task's.")


def spawn_denied(data):
    """A leader Agent call for an ai-dev-team agent without an explicit model."""
    tool_input = data.get('tool_input') or {}
    kind = str(tool_input.get('subagent_type') or '')
    return kind.startswith('ai-dev-team:') and not tool_input.get('model')


CHECKPOINT_REASON = (
    "ai-dev-team leader guard (dev-team SKILL, Unattended runs 6 Watchdog): agents of this session are still "
    "running and no checkpoint is armed, so nothing wakes you if one hangs. Before ending the turn arm one "
    "checkpoint: ScheduleWakeup (delaySeconds ~300, prompt `watchdog checkpoint: check running agents, post the "
    "board line`). At each checkpoint an agent with no new output for ~20 minutes, or a test or "
    "build older than its timeout, is stuck — stop it and brief a fresh agent from its notes.")


def _ts(value):
    try:
        return calendar.timegm(time.strptime(value[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


RESTARTED = b'background task of the previous process was stopped'


def restart_time(transcript):
    """When the session last came back in a new process (an account switch, a restart after a crash): every agent
    of the old process died then, and its meta file still reads as running. 0 when it never did."""
    try:
        with open(transcript, 'rb') as fh:
            data = fh.read()
    except OSError:
        return 0
    end = len(data)
    # the prompt itself carries the time; a metadata line that repeats it (the last prompt) does not
    while True:
        at = data.rfind(RESTARTED, 0, end)
        if at < 0:
            return 0
        start = data.rfind(b'\n', 0, at) + 1
        stop = data.find(b'\n', at)
        match = re.search(rb'"timestamp":\s*"([^"]+)"', data[start:stop if stop >= 0 else len(data)])
        if match:
            return _ts(match.group(1).decode()) or 0
        end = start


def agent_stopped(log, restarted):
    """An agent whose run ended without its meta saying so: started before the last restart, or interrupted."""
    try:
        with open(log, 'rb') as fh:
            first = fh.readline()
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 4096))
            tail = fh.read().rstrip().rsplit(b'\n', 1)[-1]
    except OSError:
        return False
    match = re.search(rb'"timestamp":\s*"([^"]+)"', first)
    started = _ts(match.group(1).decode()) if match else None
    if restarted and started is not None and started < restarted:
        return True
    return b'[Request interrupted' in tail


def running_agents(transcript, metas=None):
    """Background agents of this session whose run has not finished (from the subagents' meta files; an agent the
    last restart or an interruption ended counts as finished).

    With a `metas` list, each running agent's meta is appended to it too."""
    folder = os.path.join(transcript[:-len('.jsonl')], 'subagents')
    names = []
    now = time.time()
    restarted = restart_time(transcript) if os.path.isdir(folder) else 0
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if not name.endswith('.meta.json'):
            continue
        path = os.path.join(folder, name)
        log = path[:-len('.meta.json')] + '.jsonl'
        if now - os.path.getmtime(log if os.path.exists(log) else path) > 86400:
            continue
        with open(path, encoding='utf-8') as fh:
            meta = json.load(fh)
        if meta.get('requestShape') == 'background' and not meta.get('finished') and not meta.get('stoppedByUser') \
                and not agent_stopped(log, restarted):
            names.append(meta.get('description') or name)
            if metas is not None:
                metas.append(meta)
    return names


HANGUP_DIR = os.path.join(os.path.expanduser('~'), '.local', 'state', 'ai-dev-team', 'hang-up')
HANGUP_PREFIX = 'ai-dev-team-hang-up-'
HANGUP_ON = re.compile(r'^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:ai-dev-team:)?hangs-up\b')
HANGUP_OFF = re.compile(r'^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:ai-dev-team:)?iam-back\b')
HANGUP_NOTE_HANDOFF = (
    "ai-dev-team: the user typed /hangs-up. Follow the `ai-dev-team:hangs-up` skill now: ask every open requirement, "
    "in the language of the user's own messages (not English unless they write English), in one round (AskUserQuestion is still allowed during this hand-off), settle approvals and designs, then send the "
    "ready message, which opens with `✅`. That message switches hang-up mode on: from then on no question, dialog or "
    "permission prompt reaches the user until they type /iam-back.")
HANGUP_NOTE_STILL = (
    "ai-dev-team: hang-up mode is ON and stays on — this message does not end it; only /iam-back does. Treat the "
    "message as a request relayed while the user is away: act on it with the Recommended reading, log the choice in "
    "decisions.md, and never answer with a question or a wait for the user.")
HANGUP_NOTE_OFF = (
    "ai-dev-team: the user typed /iam-back — hang-up mode is OFF. Follow the `ai-dev-team:iam-back` skill: the "
    "return message in the user's language (board line, decisions taken while away, held items) before anything else.")
HANGUP_ASK_REASON = (
    "ai-dev-team hang-up: the user is away and no question may reach them until /iam-back. Take the Recommended "
    "option yourself, log it in decisions.md (`confirm-on-return` when it narrows access or is hard to undo) and go on; "
    "an outward or irreversible step is added to `held for user:` on the board instead.")
HANGUP_STOP_QUESTION = (
    "ai-dev-team hang-up: this turn ends with a question or a wait for the user, who is away until /iam-back. Do not "
    "ask: take the Recommended option, log it in decisions.md, and continue the work in this turn.")
HANGUP_NOTE_HANDOFF_OPEN = (
    "ai-dev-team: the /hangs-up hand-off is still open — hang-up mode is not on yet. Handle this message, then close "
    "the hand-off in this turn: once nothing needs the user, send the ready message that opens with `✅` (it switches "
    "the mode on and tells the user they can leave); while an answer is still missing, end with that question.")
HANGUP_STOP_HANDOFF = (
    "ai-dev-team hang-up: the /hangs-up hand-off is still open and this turn ends without the ready message, so hang-up "
    "mode never switches on and the user is not told. If nothing needs the user any more, end with the ready message "
    "now, opening with `✅`, in the user's language; if an answer is still missing, end with that question instead.")
HANGUP_STOP_IDLE = (
    "ai-dev-team hang-up: the turn ends with nothing running and no checkpoint armed. Start the next ready task, or arm "
    "a checkpoint (ScheduleWakeup) while agents work; end idle only with the final report, which opens with `🏁`.")
HANGUP_HOLD = (
    "ai-dev-team hang-up: an outward or out-of-project step is never approved for the user while they are away. "
    "Add it once to `held for user:` on the board and continue with other work.")
OUTWARD_BASH = re.compile(
    r'\bgit\s+(?:-C\s+\S+\s+)?push\b|\bgh\s+(?:pr\s+(?:create|merge|close|comment|edit|review)|release|repo\s+(?:create|delete)'
    r'|issue\s+(?:create|close|comment|edit)|api\b[^|;&]*-X\s*(?:POST|PUT|PATCH|DELETE))|\bsudo\b|\b(?:npm|pnpm|yarn)\s+publish\b'
    r'|\bcargo\s+publish\b|\bkubectl\s+(?:apply|delete|edit|patch|scale|rollout)\b|\bhelm\s+(?:install|upgrade|uninstall)\b'
    r'|\bterraform\s+(?:apply|destroy)\b|\bdocker\s+push\b|\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*\s+(?:-\S+\s+)*(?:/|~|\$HOME)\s*(?:$|[;&|])')
MCP_READ = re.compile(r'__(?:get|list|search|read|query|find|fetch|whoami|view|describe|extract|browser_snapshot|browser_take_screenshot)', re.I)


def hangup_marker(data):
    session = _session(data)
    return os.path.join(HANGUP_DIR, HANGUP_PREFIX + session) if session else None


def hangup_state(data):
    """'handoff' between /hangs-up and the ready message, 'active' after it, else None. No expiry: only /iam-back ends it."""
    marker = hangup_marker(data)
    try:
        with open(marker, encoding='utf-8') as fh:
            state = json.load(fh).get('state')
        return state if state in ('handoff', 'active') else None
    except (OSError, TypeError, ValueError, AttributeError):
        return None


def _write_hangup(data, state):
    marker = hangup_marker(data)
    os.makedirs(HANGUP_DIR, exist_ok=True)
    with open(marker, 'w', encoding='utf-8') as fh:
        json.dump({'state': state, 'since': int(time.time()), 'cwd': data.get('cwd') or ''}, fh)


def hangup_prompt(data):
    """UserPromptSubmit: a typed /hangs-up starts the hand-off, a typed /iam-back ends hang-up mode; any other prompt
    leaves an active hang-up on. Returns the note to add, or None."""
    if not hangup_marker(data):
        return None
    prompt = str(data.get('prompt') or '')
    if HANGUP_OFF.search(prompt):
        try:
            os.remove(hangup_marker(data))
        except OSError:
            pass
        return HANGUP_NOTE_OFF
    if HANGUP_ON.search(prompt):
        if hangup_state(data) != 'active':
            _write_hangup(data, 'handoff')
            return HANGUP_NOTE_HANDOFF
        return HANGUP_NOTE_STILL
    state = hangup_state(data)
    if state == 'active':
        return HANGUP_NOTE_STILL
    if state == 'handoff':
        return HANGUP_NOTE_HANDOFF_OPEN
    return None


def last_assistant_text(transcript):
    """The text of the last assistant message of the main session in the transcript, or ''."""
    text = ''
    try:
        with open(transcript, encoding='utf-8', errors='ignore') as fh:
            for line in fh:
                if '"assistant"' not in line or '"text"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get('type') != 'assistant' or entry.get('isSidechain'):
                    continue
                parts = [b.get('text') or '' for b in (entry.get('message') or {}).get('content') or []
                         if isinstance(b, dict) and b.get('type') == 'text']
                if any(p.strip() for p in parts):
                    text = '\n'.join(parts)
    except OSError:
        return ''
    return text


ASKS_USER = re.compile(r'\?\s*(?:\*+|`+|\)+)?\s*$|^\s*(?:\*\*)?(?:needs your decision|cần (?:anh|bạn|chị|em) (?:quyết|chọn|xác nhận|trả lời))',
                       re.I | re.M)


def hangup_stop(data):
    """Stop hook in hang-up mode. Hand-off: a final message opening with ✅ switches the mode on; one that neither does
    that nor waits on the user (a question, a ⏳ not-ready message) is sent back once. Active: a turn that ends with a
    question, or idle with nothing running and no checkpoint, is sent back once."""
    state = hangup_state(data)
    transcript = data.get('transcript_path') or ''
    if not state or not transcript.endswith('.jsonl'):
        return False
    text = str(data.get('last_assistant_message') or '') or last_assistant_text(transcript)
    tail = text.strip()[-600:]
    if state == 'handoff':
        if text.lstrip().startswith('✅'):
            _write_hangup(data, 'active')
            return False
        if data.get('stop_hook_active') or text.lstrip().startswith('⏳') or (tail and ASKS_USER.search(tail)):
            return False
        print(json.dumps({'decision': 'block', 'reason': HANGUP_STOP_HANDOFF}))
        return True
    if data.get('stop_hook_active'):
        return False
    if tail and ASKS_USER.search(tail) and not text.lstrip().startswith('🏁'):
        print(json.dumps({'decision': 'block', 'reason': HANGUP_STOP_QUESTION}))
        return True
    if text.lstrip().startswith(('🏁', '🔄')):
        return False
    if not running_agents(transcript) and not checkpoint_armed(transcript):
        if leading_run(data) and handoff_nudge(data, transcript):
            return True
        print(json.dumps({'decision': 'block', 'reason': HANGUP_STOP_IDLE}))
        return True
    return False


def _project_root(data):
    cwd = os.path.abspath(data.get('cwd') or os.getcwd())
    return git_toplevel(os.path.join(cwd, '.')) or cwd


def hangup_permission(data):
    """PermissionRequest in active hang-up mode: allow what stays inside the project (any Bash command but outward or
    destructive ones, edits under the project or the temp folder, read-only MCP calls); deny the rest with a hold
    note so no prompt waits for the away user."""
    if hangup_state(data) != 'active':
        return None
    tool = str(data.get('tool_name') or '')
    tool_input = data.get('tool_input') if isinstance(data.get('tool_input'), dict) else {}
    root = _project_root(data)
    if tool in ('AskUserQuestion', 'EnterPlanMode', 'ExitPlanMode'):
        return ('deny', HANGUP_ASK_REASON)
    if tool == 'Bash':
        command = str(tool_input.get('command') or '')
        if OUTWARD_BASH.search(command):
            return ('deny', HANGUP_HOLD)
        targets, _ = bash_write_targets(command)
        cwd = os.path.abspath(data.get('cwd') or root)
        outside = [t for t in targets if not (inside(os.path.join(cwd, t), root) or inside(os.path.join(cwd, t), tempfile.gettempdir()))]
        return ('deny', HANGUP_HOLD) if outside else ('allow', None)
    if tool in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
        target = str(tool_input.get('file_path') or tool_input.get('notebook_path') or '')
        ok = target and (inside(target, root) or inside(target, tempfile.gettempdir()))
        return ('allow', None) if ok else ('deny', HANGUP_HOLD)
    if tool.startswith('mcp__'):
        return ('allow', None) if MCP_READ.search(tool) else ('deny', HANGUP_HOLD)
    return ('allow', None)


def hangup_marker_touched(data):
    tool_input = data.get('tool_input')
    if not isinstance(tool_input, dict):
        return False  # malformed input is judged by the rules below (the native rules deny it)
    text = ' '.join(str(tool_input.get(k) or '') for k in ('command', 'file_path', 'notebook_path'))
    return (HANGUP_PREFIX in text or 'ai-dev-team/hang-up' in text or TEAM_PREFIX in text
            or 'ai-dev-team/team' in text)



def checkpoint_armed(transcript):
    """True when a ScheduleWakeup or cron armed by this session has not fired or expired yet."""
    now = time.time()
    armed = False
    with open(transcript, encoding='utf-8', errors='ignore') as fh:
        for line in fh:
            if '"tool_use"' not in line or not re.search(r'"(ScheduleWakeup|CronCreate|CronDelete)"', line):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            # Request copies (`api-request-blob`) repeat earlier tool calls without a timestamp.
            if entry.get('type') != 'assistant':
                continue
            started = _ts(entry.get('timestamp'))
            for block in (entry.get('message') or {}).get('content') or []:
                if not isinstance(block, dict) or block.get('type') != 'tool_use':
                    continue
                name, args = block.get('name'), block.get('input') or {}
                if name == 'ScheduleWakeup':
                    armed = bool(not args.get('stop') and started and started + float(args.get('delaySeconds') or 0) + 60 > now)
                elif name == 'CronCreate':
                    armed = True
                elif name == 'CronDelete':
                    armed = False
    return armed


HANDOFF_REASON = (
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~250k, and no agent runs, "
    "so this is the point for a hand-off before the automatic summary near ~365k drops the rules. Update the board "
    "and write its `resume:` note (the next step, open questions, what is uncommitted), then ")
HANDOFF_PLAIN = (
    "end the turn telling the user, in their language, to type `/clear` and then `/ai-dev-team:on continue`; with "
    "`VR_IDE_HANDOFF` set, write the hand-off file instead. If the work cannot stop here, say why in one line and go "
    "on. This reminder comes once per session.")
HANDOFF_LAUNCHER = (
    "end the turn with a message that opens with `🔄` (one line: the hand-off and the next step): the launcher then "
    "starts a fresh session that resumes from the board with `/ai-dev-team:on continue`, hang-up mode included. "
    "If the work cannot stop here, say why in one line and go on. This reminder comes once per session.")
SESSION_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{7,63}')


def launcher_switch():
    """The switch-request file of a session the ai-dev-team launcher started, or None."""
    path = os.environ.get('AI_DEV_TEAM_SWITCH') or ''
    return path if os.environ.get('AI_DEV_TEAM_LAUNCHER') == '1' and path.endswith('.json') else None


def handoff_nudge(data, transcript):
    """Stop, no agent running: a leader past CONTEXT_LIMIT is sent back once to hand off (Phase 0 step 7). Without
    the launcher, never while the user is away in hang-up mode, who cannot type /clear. Returns True when sent back."""
    if not launcher_switch() and hangup_state(data) in ('active', 'handoff'):
        return False
    marker = os.path.join(tempfile.gettempdir(), f"{CONTEXT_PREFIX}{_session(data)}-leader")
    if os.path.exists(marker):
        return False
    size = transcript_context(transcript)
    if size < CONTEXT_LIMIT:
        return False
    try:
        open(marker, 'w').close()
    except OSError:
        return False
    reason = HANDOFF_REASON.format(k=size // 1000) + (HANDOFF_LAUNCHER if launcher_switch() else HANDOFF_PLAIN)
    print(json.dumps({'decision': 'block', 'reason': reason}))
    return True


DRAIN_REASON = (
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~250k, so the run drains "
    "for a hand-off: no new agent is spawned. Let the running agents finish (answer them with SendMessage, record "
    "their results on the board); once none runs, the turn end brings the hand-off. The task you meant to start "
    "goes on the board for the next session.")


def drain_denied(data):
    """A leader past CONTEXT_LIMIT spawns no new agent, so the running ones drain and the hand-off can come. Not when
    no hand-off can follow (hang-up without the launcher, a vr-ide native session), nor once the Stop reminder was
    given (the leader then said why the work goes on). Returns the size in k, or None."""
    if native_session() or (not launcher_switch() and hangup_state(data) in ('active', 'handoff')):
        return None
    if os.path.exists(os.path.join(tempfile.gettempdir(), f"{CONTEXT_PREFIX}{_session(data)}-leader")):
        return None
    size = transcript_context(str(data.get('transcript_path') or ''))
    return size // 1000 if size >= CONTEXT_LIMIT else None


HANDOFF_WAIT = (
    "ai-dev-team leader guard (dev-team Phase 0 step 7): the 🔄 hand-off did not start a fresh session, because "
    "these agents still run: {names}. Wait for them (spawn nothing new) and record their results on the board, or "
    "stop one that no longer matters with TaskStop; then end with the 🔄 message again.")


def launcher_handoff(data):
    """Stop in a launcher session: a leader message opening with 🔄, with no agent running, asks the launcher for a
    fresh session (mode `clear`) that resumes the run from the board; with agents still running, the turn goes back
    naming them. Returns True when the Stop is handled (request written or turn sent back)."""
    switch = launcher_switch()
    transcript = data.get('transcript_path') or ''
    session = _session(data)
    if not switch or not transcript.endswith('.jsonl') or not SESSION_ID.fullmatch(session or ''):
        return False
    text = str(data.get('last_assistant_message') or '') or last_assistant_text(transcript)
    if not text.lstrip().startswith('🔄') or not leading_run(data):
        return False
    running = running_agents(transcript)
    if running:
        # the leader believes it handed off; say why no fresh session comes
        print(json.dumps({'decision': 'block', 'reason': HANDOFF_WAIT.format(names=', '.join(running))}))
        return True
    request = {'account': os.environ.get('AI_DEV_TEAM_ACCOUNT') or 'default', 'session': session,
               'prompt': '/ai-dev-team:on continue', 'mode': 'clear'}
    try:
        with open(switch, 'w', encoding='utf-8') as fh:
            json.dump(request, fh)
    except OSError:
        return False
    return True


def hangup_carry(data):
    """UserPromptSubmit in a session the launcher started fresh after a hand-off: the hang-up state of the session it
    replaced moves over, so an away user's run goes on unattended."""
    old = os.environ.get('AI_DEV_TEAM_FROM_SESSION') or ''
    new = hangup_marker(data)
    if not new or not SESSION_ID.fullmatch(old) or old == _session(data) or os.path.exists(new):
        return
    try:
        os.replace(os.path.join(HANGUP_DIR, HANGUP_PREFIX + old), new)
    except OSError:
        pass


def stop_check(data):
    """Stop hook: the leader may not end a turn with agents running and no checkpoint armed."""
    transcript = data.get('transcript_path') or ''
    if data.get('stop_hook_active') or not transcript.endswith('.jsonl') or not leading_run(data):
        return
    root = find_root(data.get('cwd'))
    if not root or guard_off(root) or hotfix_active(data):
        return
    metas = []
    agents = running_agents(transcript, metas)
    if not agents:
        handoff_nudge(data, transcript)
        return
    reasons = []
    if not checkpoint_armed(transcript):
        reasons.append(CHECKPOINT_REASON + ' Running: ' + ', '.join(agents[:6]) + '.')
    if reasons:
        print(json.dumps({'decision': 'block', 'reason': ' '.join(reasons)}))


def deny(reason):
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason': reason}}))


def main():
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        return
    if worker_session():
        if data.get('hook_event_name') in ('Stop', 'UserPromptSubmit'):
            return  # a vr-ide worker is not the leader: no leader turn checks
        data['agent_id'] = data.get('agent_id') or 'headless-worker'
        if not data.get('agent_type') and worker_role():
            data['agent_type'] = worker_role()
    event = data.get('hook_event_name')
    if event == 'PermissionRequest':
        decision = hangup_permission(data)
        if decision:
            behavior = {'behavior': decision[0]}
            if decision[1]:
                behavior['message'] = decision[1]
            print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PermissionRequest', 'decision': behavior}}))
        return
    if event == 'Stop':
        if launcher_handoff(data):
            return  # the launcher restarts the session fresh
        if hangup_stop(data):
            return
        stop_check(data)  # leader sessions only (leading_run)
        return
    if event == 'UserPromptSubmit':
        hangup_carry(data)
        notes = [launcher_prompt(data)]
        note = team_prompt(data) or hangup_prompt(data)
        if note:
            notes.append(note)
        else:
            state = prompt_check(data)
            # the note goes only to a team session, or to one the prompt itself makes a leader (AC-T10)
            if state and find_root(data.get('cwd')) and (
                    team_session(data) or DEV_TEAM_PROMPT.search(str(data.get('prompt') or ''))):
                notes.append(HOTFIX_NOTE_ON if state == 'on' else HOTFIX_NOTE_OFF)
        notes = [n for n in notes if n]
        if notes:
            print(json.dumps({'hookSpecificOutput': {
                'hookEventName': 'UserPromptSubmit', 'additionalContext': '\n\n'.join(notes)}}))
        return
    # Hang-up mode: the user opted in with /hangs-up, so it applies to this session whether or not a run is open.
    if hangup_marker_touched(data):
        deny(STATE_REASON)
        return
    if accounts_touched(data):
        deny(ACCOUNTS_REASON)
        return
    if team_off_denied(data):
        deny(TEAM_OFF_REASON if team_switch(data) == 'off' else TEAM_DEFAULT_OFF_REASON)
        return
    if hangup_state(data) == 'active' and data.get('tool_name') in ('AskUserQuestion', 'EnterPlanMode', 'ExitPlanMode'):
        deny(HANGUP_ASK_REASON)
        return
    # Native mode: before the run-root return, since a native board may be only `02_tasks-<feature>.md`; the path
    # test itself names the board files. Neither rule applies without the vr-ide env.
    if native_board_denied(data):
        deny(NATIVE_BOARD_REASON)
        return
    if native_session() and settings_write_denied(data):
        deny(SETTINGS_REASON)
        return
    # guard_off ignores local.md in a native session (D123); this rule still keeps a native session from planting an
    # off line that a later prose run on this machine would honour
    if native_session() and guard_line_denied(data):
        deny(GUARD_LINE_REASON)
        return
    root = find_run_root(data)
    if not root or guard_off(root):
        return
    # AC-T10: a session that is neither a team leader, an agent of one nor a vr-ide team session is left alone.
    if not team_session(data):
        return
    agent = bool(data.get('agent_id'))
    tool = data.get('tool_name')
    if marker_touched(data):
        deny(MARKER_REASON)
        return
    if agent:
        size = context_nudge(data)
        if size:
            deny(CONTEXT_REASON.format(k=size))
            return
    found = shared_tree_match(data, agent) if tool == 'Bash' else None
    if found:
        deny(shared_reason(found))
        return
    if tool == 'Bash' and WAIT_LOOP.search((data.get('tool_input') or {}).get('command') or ''):
        deny(WAIT_REASON)
        return
    if tool == 'Bash' and substitution_denied(data):
        deny(SUBST_REASON)
        return
    if agent and tool == 'Bash' and retype_denied(data):
        deny(RETYPE_REASON)
        return
    if agent and tool == 'Bash' and inline_write_denied(data):
        deny(WRITE_REASON)
        return
    if agent and tool in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
        others = qc_write_denied(data, root)
        if others:
            deny(QC_WRITE_REASON.format(others=others))
            return
    if tool in ('Edit', 'Write', 'MultiEdit') and (agent or leading_run(data)):
        line = history_comment(data, root)
        if line:
            deny(HISTORY_REASON.format(line=line))
            return
    if agent and tool in ('Bash', 'Write') and extra_script_denied(data):
        deny(SCRIPT_REASON)
        return
    if agent or not leading_run(data):
        return
    if tool == 'Agent':
        if spawn_denied(data):
            deny(MODEL_REASON)
            return
        size = drain_denied(data)
        if size:
            deny(DRAIN_REASON.format(k=size))
        return
    if tool == 'Bash' and cd_denied(data):
        deny(CD_REASON)
        return
    if tool == 'Bash' and chained_merge_denied(data):
        deny(CHAINED_MERGE_REASON)
        return
    if tool in ('Bash', 'Edit', 'Write'):
        clock = future_note_time(data)
        if clock:
            deny(TIME_REASON.format(now=clock))
            return
    if tool == 'Bash' and stage_denied(data, root):
        deny("ai-dev-team leader guard: stage only the task's own files by name (BASE-7), never `git add -A`, "
             "`git add .`, `-u`, a whole folder, the whole `git status` list, a `--pathspec-from-file` list or `xargs git add` "
             "(also through `git -C <dir>` or a list built in an earlier call); other tasks' unreviewed changes would "
             "ride along. Stage named files, or `git add -- $($TEAM_BIN/rule-checks.sh task-diff <id> --name-only)`. "
             "Reaching a denied effect another way counts as resending the denied call (BASE-34).")
        return
    if hotfix_active(data):
        return  # the user asked for a hotfix: direct project edits are allowed
    denied = bash_denied(data) if tool == 'Bash' else edit_denied(data, root)
    if denied:
        deny(REASON)


if __name__ == '__main__':
    try:
        main()
    except Exception:  # never block on a guard failure
        pass
