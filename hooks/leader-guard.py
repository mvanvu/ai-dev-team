"""Leader guard for the ai-dev-team plugin (PreToolUse).

During a dev-team run the main session is the leader: it plans, briefs and talks to the user, while agents
change the project's files. This hook denies a leader tool call that would change a project file (or a file in another git repository) outside
`.ai-dev-team/` and `.claude/`, or stage a whole folder, or `cd` outside a subshell. Agent calls (the input carries `agent_id`) may edit
files, but commands that discard or move other people's work on the shared tree, kill processes by name or
detach a process from the harness are denied for everyone, a leader spawn of a team agent without an explicit `model` is denied, as are shell writes into the team files that still
expand a backtick. Agents may not write project files through inline node / python scripts or run `sed -i` over
several files (COST-8). A qc agent may not write project files while a reviewer or developer of the session runs (BASE-50). An edit that adds a
comment line telling history (previously, fixed, now uses, task or round IDs) to a code file is denied (BASE-6), as is one that adds a fixed
wait, focused test or forced action to an e2e spec (E2E-7). A leader note line in the board or decisions whose
leading time is ahead of the clock is denied (note times come from `date`). Agents may not add a third browser script to a task's `qa-artifacts/` folder within 90 minutes.
A developer spawn for a task whose notes file exists must name it, so the task resumes where it stopped.
A team agent whose context passed ~250k tokens has its next call refused once, so it writes its notes and hands over (COST-16);
a leader past ~250k with no agent running has one turn end sent back, to hand off, and past ~320k spawns no new agent
so the running ones drain (dev-team Phase 0 step 7): in a
launcher session its `🔄` message makes the guard ask the launcher for a fresh session, and the hang-up state moves along.
Its Stop check refuses the end of a leader turn while agents run with no checkpoint armed, a final report (`🏁`) sent
without the end-of-run `rule-checks.sh end-clean --fix` since the previous one (COST-22), and a final report (`🏁`)
while this project's team Chrome still runs (COST-5). Any error lets the call through.

Team sessions only: repositories without a team workspace, and every session that is not a team session, are left
alone - nothing is denied and no note is added. A team session is the leader that loaded the dev-team skill (a Skill
call, not the skill listing) or the agents it spawned (same session).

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
with a question or idle is sent back once, a `🏁` report that leaves in-project work for the user to pick is sent
back up to three times, and permission prompts are answered — project scope allowed, outward steps refused with a
hold note. No tool call may touch the state file. The user sees the state as a label at the right
of the prompt footer, drawn by the hooks module (`register.tsx` → `hang-up-mode.tsx`) from the same state file.

Turned off for one machine by the user with `leader_guard: off` in `.ai-dev-team/local.md`.
"""
import calendar
import hashlib
import json
import mmap
import os
import re
import shlex
import sys
import tempfile
import time

ALLOWED_DIRS = ('.ai-dev-team', '.claude')
IN_PLACE = re.compile(r"\bsed\s+(-[a-zA-Z]*\s+)*-i|\bperl\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*i")
GIT_WRITES = re.compile(
    r"\bgit\s+(checkout\s+--|restore\s+(?!--staged)|stash\b(?!\s+(list|show)\b)|apply\b(?!\s+--(check|stat|numstat|summary)\b))")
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
STAGE_ALL = re.compile(r"\bgit\s+add\b[^;&|\n]*?\s(-[a-zA-Z]*[Au][a-zA-Z]*\b|--all\b|--update\b|\.(?=\s|$)"
                       r"|['\"]?:(?:/|\(top\))['\"]?(?=\s|$))")
COMMIT_ALL = re.compile(r"\bgit\s+commit\b[^;&|\n]*?\s(-[a-zA-Z]*a[a-zA-Z]*\b|--all\b)")
QUOTED_TEXT = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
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
    while True:
        if os.path.isfile(os.path.join(path, '.ai-dev-team', 'workspace', '02_tasks.md')):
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
    """The user's `leader_guard: off` switch in local.md."""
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
    if honour_switch and default_switch() == 'off':
        return False  # a plain session with no switch record counts as off, even after a typed /dev-team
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
    "`ai-dev-team:continue` skill (load `ai-dev-team:dev-team` and go on where the pause stopped)."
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
    if (default_switch() != 'on' or not marker or os.path.exists(marker)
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
    if (team_switch(data) or default_switch()) != 'off':
        return False
    tool_input = data.get('tool_input') if isinstance(data.get('tool_input'), dict) else {}
    tool = data.get('tool_name')
    if tool == 'Skill':
        return str(tool_input.get('skill') or '') in LOAD_SKILLS
    if tool == 'Agent':
        return str(tool_input.get('subagent_type') or '').startswith('ai-dev-team:')
    return False


ACCOUNTS_PATH = re.compile(r'ai-dev-team[\\/]+accounts(?![\w-])')
# the launcher's variables read as values (a bare name, such as a grep pattern over its scripts, is no read)
ACCOUNTS_ENV = re.compile(r'(?:\$\{?|\bprintenv\s+|\benviron\b[^\n]{0,8}?[\'"]|\bgetenv\s*\(\s*[\'"]|\benv\.)AI_DEV_TEAM_(?:SWITCH|ROOT|STATE)\b')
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


def _git_common(tree):
    """The git common directory of a working tree (its `.git` folder, or the main repository's for a linked
    worktree), else None."""
    dot = os.path.join(tree, '.git')
    if os.path.isdir(dot):
        return os.path.abspath(dot)
    try:
        with open(dot, encoding='utf-8') as fh:
            gitdir = re.match(r'gitdir:\s*(.+)', fh.read().strip()).group(1)
        gitdir = os.path.abspath(os.path.join(tree, gitdir))
        with open(os.path.join(gitdir, 'commondir'), encoding='utf-8') as fh:
            return os.path.abspath(os.path.join(gitdir, fh.read().strip()))
    except (OSError, AttributeError):
        return None


def run_worktree(tree, root):
    """True for a linked worktree of the run's own repository (its `.git` file points into the root's git dir)."""
    if not tree or tree == root or not os.path.isfile(os.path.join(tree, '.git')):
        return False
    common = _git_common(root)
    return bool(common) and _git_common(tree) == common


def project_file(target, root, worktrees_ok=False):
    """True for an absolute path the leader may not change: under the run's root, or in a sibling git repository (a
    run's tasks may change one; its files are agent work too), outside `.ai-dev-team/` and `.claude/`. With
    `worktrees_ok`, a linked worktree of the run's repository is open (worktrees.md: the leader prepares it, links a
    checkout into it and resets its team files)."""
    if worktrees_ok and run_worktree(git_toplevel(target), root):
        return False
    if not inside(target, root):
        root = git_toplevel(target)
        if not root or inside(target, os.path.expanduser('~/.claude')):
            return False
    return os.path.relpath(target, root).split(os.sep, 1)[0] not in ALLOWED_DIRS


def edit_denied(data, root):
    tool_input = data.get('tool_input') or {}
    target = tool_input.get('file_path') or tool_input.get('notebook_path')
    if not target:
        return False
    target = os.path.abspath(os.path.join(data.get('cwd') or root, target))
    if not project_file(target, root):
        return False
    if data.get('tool_name') == 'Edit' and target.endswith('.md'):
        size = len(tool_input.get('old_string', '')) + len(tool_input.get('new_string', ''))
        if size <= 400:
            return False
    return True


def _tool_target(data):
    tool_input = data.get('tool_input') or {}
    target = tool_input.get('file_path') or tool_input.get('notebook_path')
    if not target:
        return None
    return os.path.abspath(os.path.join(data.get('cwd') or os.getcwd(), str(target)))


def _leader_transcript(data):
    """The leader's transcript: an agent's hook input may carry its own one under `<leader>/subagents/`."""
    transcript = str(data.get('transcript_path') or '').split(os.sep + 'subagents' + os.sep, 1)[0]
    if transcript and not transcript.endswith('.jsonl'):
        transcript += '.jsonl'
    return transcript


CONTEXT_LIMIT = 250_000
# past CONTEXT_LIMIT the leader hands off at the first turn end with no agent running; only past DRAIN_LIMIT do spawns stop
# so the running agents drain before the automatic summary near ~365k
DRAIN_LIMIT = 320_000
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
    """True for a session the guard judges: the leader that loaded the dev-team skill, or an agent of that leader.
    Any other session (a plain Claude session in the same repo) is never denied, blocked or given a note (AC-T10)."""
    if leading_run(data):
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


REMOVE_PROGRAMS = ('rm', 'rmdir', 'unlink', 'shred')


def _line_write_targets(tokens, removes=False):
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
        elif removes and base in REMOVE_PROGRAMS:
            targets += plain
        elif removes and base == 'find' and any(
                a == '-delete' or (a in ('-exec', '-execdir', '-ok', '-okdir') and j + 1 < len(args)
                                   and os.path.basename(args[j + 1]) in REMOVE_PROGRAMS + ('mv', 'sh', 'bash'))
                for j, a in enumerate(args)):
            roots = []
            for a in args:
                if a.startswith('-') or a in ('(', '!'):
                    break
                roots.append(a)
            targets += roots or ['.']  # find removes or moves what it walks
        elif removes and base == 'xargs' and any(
                os.path.basename(a) in REMOVE_PROGRAMS + ('mv', 'sh', 'bash') for a in args):
            targets.append('__SUBST__')  # the files come from stdin: unknown
        elif base in COPY_PROGRAMS:
            if removes and base == 'mv':
                targets += plain[:-1]  # the sources leave their folder
            named = [args[j + 1] for j, a in enumerate(args[:-1]) if a in ('-t', '--target-directory')]
            named += [a.split('=', 1)[1] for a in args if a.startswith('--target-directory=')]
            targets += named or plain[-1:]
        elif base == 'dd':
            targets += [a[3:] for a in args if a.startswith('of=')]
        elif base == 'truncate' or (removes and base in ('mkdir', 'touch', 'chmod', 'chown', 'chgrp')):
            targets += plain
        elif base == 'git' and 'clone' in args:
            rest = [a for a in args[args.index('clone') + 1:] if not a.startswith('-')]
            if len(rest) >= 2 and not re.search(r"://|^[\w.-]+@|^[\w.-]+:", rest[-1]):
                targets.append(rest[-1])  # the folder git clone writes
        elif base in OUTPUT_OPTIONS:
            targets += _option_values(args, *OUTPUT_OPTIONS[base])
            mode = args[0].lstrip('-') if args and not args[0].startswith('--') else ''
            if base in ('tar', 'bsdtar') and set(mode) & set('cru') and mode.endswith('f') and len(args) > 1 \
                    and args[1] != '-':
                targets.append(args[1])  # the archive tar creates or appends to
        else:
            targets += _in_place_files(words)
    return targets


# Programs whose options name the file or folder they write: (short letters, long options) taking a value.
OUTPUT_OPTIONS = {
    'curl': ('o', ('--output', '--output-dir')),
    'wget': ('OPoa', ('--output-document', '--directory-prefix', '--output-file', '--append-output')),
    'tar': ('C', ('--directory',)), 'bsdtar': ('C', ('--directory',)), 'unzip': ('d', ()),
}


def _option_values(args, shorts, longs):
    """The values of the options of `args` named by short letters (a cluster ending in one) or long names."""
    out = []
    for j, a in enumerate(args):
        nxt = args[j + 1] if j + 1 < len(args) else None
        if a in longs and nxt is not None:
            out.append(nxt)
        elif any(a.startswith(name + '=') for name in longs):
            out.append(a.split('=', 1)[1])
        elif a.startswith('-') and not a.startswith('--') and len(a) > 1 and a[-1] in shorts and nxt is not None:
            out.append(nxt)
    return [v for v in out if v != '-']  # `-` is stdout / stdin, no file


def bash_write_targets(command, depth=0, removes=False):
    """(targets, unread): the files a Bash command writes by the forms above, also inside `$(...)`, backticks and
    code strings (`bash -c '…'`); `unread` is True when a line cannot be read. With `removes`, the files rm / rmdir /
    unlink / shred delete and the sources of mv count too."""
    if depth > 6:
        return [], True
    command = _code_heredocs(re.sub(r"\\\r?\n", '', command))
    flat, bodies = _split_substitutions(_drop_note_heredocs(command))
    targets, unread = [], False
    for body in bodies:
        more, bad = bash_write_targets(body, depth + 1, removes)
        targets += more
        unread = unread or bad
    # the whole command at once, a newline outside quotes being a separator (a quoted message may span lines);
    # line by line only when the whole cannot be read
    whole = _line_tokens(_newlines_as_separators(flat))
    for tokens in [whole] if whole is not None else [_line_tokens(line) for line in flat.split('\n') if line.strip()]:
        if tokens is None:
            unread = True
            continue
        targets += _line_write_targets(tokens, removes)
        for seg in _segments(tokens):
            shell = next((i for i, tok in enumerate(seg) if os.path.basename(tok) in CODE_SHELLS), None)
            for tok in seg[shell + 1:] if shell is not None else []:
                if re.search(r"\s", tok):  # code handed to a shell as one argument (`bash -c '…'`, `eval "…"`)
                    more, bad = bash_write_targets(tok, depth + 1, removes)
                    targets += more
                    unread = unread or bad
    return targets, unread


CODE_SHELLS = ('sh', 'bash', 'zsh', 'dash', 'ksh', 'eval', 'su', 'watch')


def _newlines_as_separators(text):
    """`text` with each newline outside quotes turned into `;`, or unchanged when its quotes do not close."""
    out, quote = [], None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote and not (quote == '"' and text[i - 1:i] == '\\'):
                quote = None
        elif ch in '\'"' and text[i - 1:i] != '\\':
            quote = ch
        elif ch == '\n':
            ch = ' ; '
        out.append(ch)
    return text if quote else ''.join(out)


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
        if _command_word(head) not in DATA_SINKS or runs:
            return match.group(0)
        # an unquoted note keeps only its `$(…)` / backtick parts (the shell runs them); its text is data
        kept = _substitutions(match.group(5), True) if live else ''
        return match.group(1) + match.group(4) + '\n' + (kept + '\n' if kept else '') + match.group(6)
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
    if COMMIT_ALL.search(QUOTED_TEXT.sub("''", command)):
        return True  # `git commit -a` / `-am` stages every tracked change
    base = os.path.join(data.get('cwd') or root, cdir) if cdir else (data.get('cwd') or root)
    for match in re.finditer(r"\bgit\s+add\s+([^;&|\n]+)", command):
        for arg in match.group(1).split():
            if arg.startswith('-') or arg.startswith('$('):
                continue
            literal = os.path.join(base, arg.strip('\'"'))
            if re.search(r"[*?]", arg) or ('[' in arg and not os.path.exists(literal)):
                return True  # a glob (shell or git pathspec) picks up other tasks' files; `app/[id]/x` is a path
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


LEADER_CD = re.compile(r'(?:^|&&|\|\||;|\n|\{|\b(?:then|else|do)\b)\s*cd(?:\s|$)')
SUBSHELL = re.compile(r'\([^()]*\)')
CD_REASON = (
    "ai-dev-team leader guard: the leader never `cd`s — its shell keeps the directory between calls and the "
    "user's `!` commands run in it. Use absolute paths, `git -C <dir>`, a tool's own directory flag, or a "
    "subshell `( cd <dir> && … )`.")


def cd_denied(data):
    """A leader `cd` outside a subshell changes the directory the user's commands run in."""
    command = (data.get('tool_input') or {}).get('command') or ''
    # a heredoc body, quoted text and a `( … )` / `$( … )` body run in another shell or never run: dropped first
    command = QUOTED_TEXT.sub("''", ANY_HEREDOC.sub('', command))
    while True:
        dropped = SUBSHELL.sub(' ', command)
        if dropped == command:
            break
        command = dropped
    return bool(LEADER_CD.search(command))


def _expand(target):
    return os.path.expandvars(os.path.expanduser(target))


def bash_denied(data, root):
    """A leader shell command that changes a project file: each write target is judged on its own (a redirect, tee,
    cp / mv / install, dd, truncate, an in-place sed / perl), plus `git apply` / restore and an inline python write.
    A target the shell computes (`$(…)`) counts as a project file; one behind an unknown variable is left alone."""
    command = (data.get('tool_input') or {}).get('command') or ''
    plain, _ = strip_git_globals(command)
    found = GIT_WRITES.search(strip_data(plain))
    if found:
        return found.group(0)
    if py_write_denied(command):
        return 'an inline python write'
    targets, unread = bash_write_targets(command)
    if unread and IN_PLACE.search(command):
        return IN_PLACE.search(command).group(0)
    cwd = data.get('cwd') or root
    for raw in targets:
        target = _expand(raw)
        if '__SUBST__' in target:
            return 'a write to a path built by $(…)'
        if '$' in target or not target:
            continue
        if project_file(os.path.abspath(os.path.join(cwd, target)), root, worktrees_ok=True):
            return 'a write to ' + raw
    return ''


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


# E2E-7: new lines of an e2e spec file may not add a fixed wait, a focused test or a forced action.
# Keep in step with check_e2e_lint in project-profiling/references/rule-checks.sh (its patterns up to `force`).
# Drafts under .ai-dev-team/**/qa-artifacts/ count as specs too; the path is matched relative to the repository.
E2E_SPEC = re.compile(r"(^|/)(e2e|playwright|cypress|integration_test)(/|$)|[._-](spec|test|e2e|cy)\.[cm]?[jt]sx?$|_test\.dart$")
E2E_LINT = re.compile(
    r"\bwaitForTimeout\s*\(|\bpage\.waitFor\s*\(\s*\d|\bcy\.wait\s*\(\s*\d"
    r"|\b(test|it|describe|context|suite)\.only\s*\(|(^|[^\w.])f(it|describe)\s*\(|\bsolo\s*:\s*true"
    r"|\.(click|dblclick|check|uncheck|fill|tap|hover|selectOption|press)\s*\([^)\n]*\bforce\s*:\s*true")
E2E_REASON = (
    "ai-dev-team guard (E2E-7, qa-verification e2e-quality.md): this edit adds {line!r} to an e2e spec. Specs wait "
    "for a visible condition or a response (expect(...).toBeVisible(), waitForResponse, pumpAndSettle), never a fixed "
    "time; a focused test (.only, fit, fdescribe, solo: true) skips the rest of the suite; a forced action hides a real "
    "overlap or disabled state. Rewrite the line that way.")


def e2e_lint_line(data, root):
    """The first added line of an Edit / Write / MultiEdit on an e2e spec file that E2E_LINT matches, else None."""
    target = _tool_target(data)
    if not target:
        return None
    rel = (os.path.relpath(target, root) if inside(target, root) else target).replace(os.sep, '/')
    if not E2E_SPEC.search(rel):
        return None
    if rel.split('/', 1)[0] in ALLOWED_DIRS and '/qa-artifacts/' not in rel:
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
        if line in old or re.match(r"\s*(//|\*|/\*|#)", line):
            continue
        if E2E_LINT.search(line):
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


RESUME_REASON = (
    "ai-dev-team leader guard (dev-team Phase 4, COST-16): task {task} already has developer notes at {notes}, so this "
    "developer continues where the last one stopped, never from the start. Put the notes path in the brief with the "
    "step to resume from (the notes' last done step, the `resume:` note of the board), then spawn again.")


def resume_denied(data, root):
    """A developer spawn whose description names a task with non-empty notes in the run's workspace and whose prompt
    does not name that notes file. Returns (task, notes path) or None."""
    tool_input = data.get('tool_input') or {}
    if str(tool_input.get('subagent_type') or '') != 'ai-dev-team:developer' or not root:
        return None
    ws = os.path.join(root, '.ai-dev-team', 'workspace')
    prompt = str(tool_input.get('prompt') or '')
    for word in re.findall(r'[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*', str(tool_input.get('description') or '')):
        parts = word.split('-')
        # the longest leading part that has a notes file names the task; a suffix such as `-resume` is not part of it
        for n in range(len(parts), 0, -1):
            task = '-'.join(parts[:n])
            notes = os.path.join(ws, f'04_dev_{task}.md')
            try:
                size = os.path.getsize(notes)
            except OSError:
                continue
            if size > 0 and f'04_dev_{task}.md' not in prompt:
                return task, notes
            break
    return None


def spawn_denied(data):
    """A leader Agent call for an ai-dev-team agent without an explicit model."""
    tool_input = data.get('tool_input') or {}
    kind = str(tool_input.get('subagent_type') or '')
    return kind.startswith('ai-dev-team:') and not tool_input.get('model')


TEAM_CHROME_REASON = (
    "ai-dev-team leader guard (COST-5, dev-team final report): this project's team Chrome still runs at the final "
    "report. Close it first: `$TEAM_BIN/team-browser.sh stop` (with TEAM_STATE exported; the profile keeps its "
    "sign-ins and the next check starts it again), then send the report.")


def team_chrome_running(root):
    """True when the team Chrome whose profile the run's state names (written by team-browser.sh start) runs: its main
    process is matched by the profile path, never by a pid file, so a reused pid is never taken for it."""
    try:
        with open(os.path.join(root, '.ai-dev-team', 'team-chrome'), encoding='utf-8') as fh:
            profile = fh.read().strip()
    except OSError:
        return False
    if not profile:
        return False
    import subprocess
    out = subprocess.run(['ps', '-ww', '-eo', 'args='], capture_output=True, text=True, timeout=5).stdout
    flag = f'--user-data-dir={profile} '
    return any(flag in line + ' ' and '--type=' not in line for line in out.splitlines())


CHECKPOINT_REASON = (
    "ai-dev-team leader guard (dev-team SKILL, Unattended runs, Watchdog): agents of this session are still "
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
    "return message in the user's language (board line, decisions taken while away, held items) before anything else. "
    "Ask only the held items (`held for user:` and `blocked: needs user`); never ask whether to continue or which "
    "follow-up to do — run it.")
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
HANGUP_STOP_LEFTOVERS = (
    "ai-dev-team hang-up (`ai-dev-team:hangs-up` → Keep working): this 🏁 report leaves proposals, not-done work or an "
    "offer of more work for the user to pick, but they are away until "
    "/iam-back and the session would sit idle. Open every follow-up that stays inside the project and can be undone "
    "(leftover findings, defects found, polish, test or guard fixes, cleanup of the run's build output and leftover "
    "processes) as a task with the Recommended option, log it in `decisions.md` and run it; only steps that "
    "`references/hang-up.md` item 5 never decides while away go under `held for user`. A new decision takes the "
    "Recommended option, never waits for the user's return. Held steps and blocked tasks go on lines that say "
    "`held for user` or `blocked: needs user`. This check repeats until the 🏁 report leaves nothing to pick.")
HANGUP_HOLD = (
    "ai-dev-team hang-up: an outward or out-of-project step is never approved for the user while they are away. "
    "Add it once to `held for user:` on the board and continue with other work.")
OUTWARD_BASH = re.compile(
    r'\bgit\s+push\b|\bgh\s+(?:pr\s+(?:create|merge|close|comment|edit|review)|release|repo\s+(?:create|delete)'
    r'|issue\s+(?:create|close|comment|edit)|api\s+graphql\b[^|;&\n]*(?:\bmutation\b|--input\b)'
    r'|api\s+(?!graphql\b)[^|;&\n]*\s(?:-X\s*(?:POST|PUT|PATCH|DELETE)|-[fF]\b|--field\b|--raw-field\b|--input\b))'
    r'|\bsudo\b|\b(?:npm|pnpm|yarn)\s+publish\b'
    r'|\bcargo\s+publish\b|\bkubectl\s+(?:apply|delete|edit|patch|scale|rollout)\b|\bhelm\s+(?:install|upgrade|uninstall)\b'
    r'|\bterraform\s+(?:apply|destroy)\b|\bdocker\s+push\b|\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*\s+(?:-\S+\s+)*(?:/|~|\$HOME)\s*(?:$|[;&|])'
    # network writes and remote copies: an upload or a write method, a copy to `host:`, a remote shell command
    r'|\bcurl\b[^|;&\n]*\s(?:-[a-zA-Z]*X\s*[\'"]?(?:POST|PUT|PATCH|DELETE)|--request[=\s]+[\'"]?(?:POST|PUT|PATCH|DELETE)'
    r'|-[a-zA-Z]*[dFT](?=[\s@\'"=]|$)|--data|--form|--upload-file|--json\b)'
    r'|\bwget\b[^|;&\n]*\s--(?:post-data|post-file|body-data|body-file|method[=\s]+[\'"]?(?:POST|PUT|PATCH|DELETE))'
    r'|\bhttp\s+(?:-\S+\s+)*(?:POST|PUT|PATCH|DELETE)\b|\b(?:scp|sftp|ftp|lftp|rclone|nc|ncat|socat|telnet)\s'
    r'|\bgit\s+config\s+(?:--global|--system)\b|\bcrontab\b(?!\s+-l\b)'
    r'|\bsystemctl\b(?!\s+(?:--user\s+)?(?:status|is-active|is-enabled|list-\S+|show|cat)\b)'
    r'|\bssh\s+\S|\brsync\b[^|;&\n]*\s[\'"]?(?:[\w.-]+@)?[\w.-]+:')
# a read-only MCP tool: its own name (after the server part) starts with a read verb
MCP_READ = re.compile(r'^(?:get|list|search|read|query|find|fetch|whoami|view|describe|extract|browser_snapshot|browser_take_screenshot)', re.I)
GIT_READS = ('status', 'log', 'diff', 'show', 'rev-parse', 'ls-files', 'blame', 'describe', 'shortlog', 'grep')
PERL_EVAL = re.compile(r"\bperl\s+(?:-[A-Za-z]+\s+)*-[A-Za-z]*[eE]\b")
# inline code that removes or writes files, and code that reaches the home folder or climbs out of the project
CODE_CHANGES = re.compile(
    r"rmtree|\bos\.(?:remove|unlink|rmdir|removedirs|rename|replace)\b|\.unlink\(|\.rmdir\(|\.rename\(|write_text|write_bytes"
    r"|open\([^)]*['\"][wax]\+?b?['\"]|\b(?:rm|rmdir|unlink|writeFile|appendFile|rename|copyFile)(?:Sync)?\(|\bfs\.(?:rm|unlink)"
    r"|\bunlink\b|\bopen\s*\(?\s*[\w$]*\s*,?\s*['\"]\+?>")
CODE_HOME = re.compile(r"expanduser|\bhome\(\)|homedir\(\)|\benviron\b|\bgetenv\b|process\.env|\$ENV\{|\.\./|['\"]\.\.['\"]")
# a heredoc body handed to a program that is not a shell is no shell code (an interpreter's own writes are not read)
SHELL_WORD = re.compile(r'(?:^|[\s/|;&(])(?:ba|z|da|k)?sh\b|\beval\b|\bsource\b')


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

LEFT_HEADING = re.compile(
    r'^[\s#>*\-\d.]*(?:\*\*)?(?:(?:open |follow-up )?proposals?|suggestions?|recommendations?|next steps?|follow-?ups?'
    r'|remaining(?: items| work)?+|open items?|deferred|not done|đề xuất|gợi ý(?: tiếp theo)?|(?:việc )?còn lại'
    r'|(?:việc |các mục )?chưa làm)\b(?![\s\d]*(?:applied|done|run|đã)\b)(?![\s*:—-]*[(_]?(?:none|nothing|n/a|0|không có|không còn)(?![^\W_]))', re.I)
LEFT_PHRASE = re.compile(
    r'\b\d+ (?:mục|việc) chưa làm|\b(?:left )?for you to (?:decide|choose|pick)\b'
    r'|\bwhen you(?:\'re| are)? back,? (?:please )?(?:decide|choose|pick)\b'
    r'|\b(?:để|chờ) (?:anh|bạn|chị|em) (?:quyết|chọn)|\bquay lại,? (?:hãy )?chọn\b'
    r'|\b(?:want me to|shall (?:i|we)|should (?:i|we)|do you want|would you like|if you(?:\'d| would)? (?:like|want),? i can'
    r'|let me know if)\b'
    r'|\b(?:có muốn|muốn tôi|có cần tôi|nếu (?:anh|bạn|chị|em) muốn)\b|\blàm tiếp\b[^\n]*\?', re.I)
LEFT_EXEMPT = re.compile(r'\b(?:held|blocked|needs user)\b|giữ (?:lại|chờ)|bị chặn|đã (?:làm|chạy|xong|sửa)', re.I)
LEFT_MAX_BLOCKS = 3


def left_for_user(text):
    """The first line of a 🏁 report that leaves in-project work or an offer of more work for the away user (a closing
    question included), or ''."""
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines:
        if LEFT_EXEMPT.search(line):
            continue
        if LEFT_HEADING.match(line) or LEFT_PHRASE.search(line):
            return line.strip()[:160]
    if len(lines) > 1 and re.search(r'\?[\s*`)]*$', lines[-1]) and not LEFT_EXEMPT.search(lines[-1]):
        return lines[-1].strip()[:160]
    return ''


def _left_block_count(data, text):
    """Counts the sends-back of this same 🏁 text in the hang-up state; a reworded report starts again at 1."""
    marker = hangup_marker(data)
    digest = hashlib.sha1(text.encode('utf-8', 'ignore')).hexdigest()[:16]
    try:
        with open(marker, encoding='utf-8') as fh:
            state = json.load(fh)
    except (OSError, TypeError, ValueError):
        return LEFT_MAX_BLOCKS + 1
    seen = state.get('left_blocks') if state.get('left_hash') == digest else 0
    state.update(left_hash=digest, left_blocks=(seen if isinstance(seen, int) else 0) + 1)
    with open(marker, 'w', encoding='utf-8') as fh:
        json.dump(state, fh)
    return state['left_blocks']


def hangup_stop(data):
    """Stop hook in hang-up mode. Hand-off: a final message opening with ✅ switches the mode on; one that neither does
    that nor waits on the user (a question, a ⏳ not-ready message) is sent back once. Active: a turn that ends with a
    question or idle with nothing running and no checkpoint is sent back once; a 🏁 report that leaves work for the user
    to pick is sent back up to LEFT_MAX_BLOCKS times for the same text, also on a stop the hook already sent back."""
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
    left = left_for_user(text) if text.lstrip().startswith('🏁') else ''
    # before the stop_hook_active test, so a report sent back once is checked again; the count per text ends a loop
    if left and _left_block_count(data, text) <= LEFT_MAX_BLOCKS:
        print(json.dumps({'decision': 'block', 'reason': HANGUP_STOP_LEFTOVERS + f' Matched line: "{left}"'}))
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
        held = hangup_bash_held(str(tool_input.get('command') or ''), os.path.abspath(data.get('cwd') or root), root)
        return ('deny', HANGUP_HOLD + ' Held: `%s`.' % held.replace('`', "'")[:120]) if held else ('allow', None)
    if tool in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
        target = _expand(str(tool_input.get('file_path') or tool_input.get('notebook_path') or ''))
        ok = target and (inside(target, root) or inside(target, tempfile.gettempdir()))
        return ('allow', None) if ok else ('deny', HANGUP_HOLD + ' Held: a write to `%s`.' % target)
    if tool.startswith('mcp__'):
        if MCP_READ.search(tool.rsplit('__', 1)[-1]):
            return ('allow', None)
        return ('deny', HANGUP_HOLD + ' Held: `%s`.' % tool)
    return ('allow', None)


def _code_heredocs(command):
    """`command` with the body of a heredoc fed to a program that is not a shell dropped: a quoted body whole, an
    unquoted one down to its `$(…)` / backtick parts, which the shell still runs (python writes stay judged by
    py_write_denied)."""
    def head(match):
        return command[command.rfind('\n', 0, match.start()) + 1:match.start()]

    def quoted(match):
        return match.group(0) if SHELL_WORD.search(head(match) + match.group(3)) else "<<'%s'%s\n%s" % (
            match.group(2), match.group(3), match.group(2))

    def plain(match):
        if SHELL_WORD.search(head(match) + match.group(2)):
            return match.group(0)
        return "<<%s%s\n%s\n%s" % (match.group(1), match.group(2), _substitutions(match.group(3), True), match.group(1))
    command = DATA_HEREDOC.sub(quoted, command)
    return PLAIN_HEREDOC.sub(plain, command)


def hangup_bash_held(command, cwd, root):
    """What makes a Bash command an outward or out-of-project step in hang-up mode, or '' when it stays inside: an
    outward command, a line the parser cannot read, a `cd` out of the project, or a write / removal whose target
    (after `~` and `$VAR`) lies outside the project and the temp folder, or is built by `$(…)`."""
    plain, _ = strip_git_globals(command)
    found = OUTWARD_BASH.search(strip_data(plain))
    if found:
        return found.group(0).strip()
    tmp = tempfile.gettempdir()
    clear = lambda p: (inside(p, root) or inside(p, tmp) or p.startswith('/dev/'))
    # git run on another tree: only a read-only subcommand stays in scope
    for match in GIT_GLOBAL.finditer(command):
        dirs = re.findall(r"(?:-C\s+|--git-dir[=\s]+|--work-tree[=\s]+)(\S+)", match.group(1))
        sub = re.match(r"\s*(\S+)", command[match.end():])
        if sub and sub.group(1) in GIT_READS:
            continue
        for d in dirs:
            path = _expand(d.strip('\'"'))
            if '$' in path or not clear(os.path.abspath(os.path.join(cwd, path))):
                return 'git on ' + d
    # inline python / perl / node code that removes or writes files, unless every path it names is in scope
    if (PY_INLINE.search(command) or NODE_EVAL.search(command) or PERL_EVAL.search(command)) \
            and CODE_CHANGES.search(command):
        if CODE_HOME.search(command):
            return 'an inline script that writes or removes files outside the project'
        for lit in re.findall(r"['\"]([~/][^'\"\s]*)['\"]", command):
            if not clear(os.path.abspath(_expand(lit))):
                return 'an inline script that writes or removes ' + lit
    command = _code_heredocs(command)
    targets, unread = bash_write_targets(command, removes=True)
    if unread:
        return 'a command the guard cannot read'
    # `NAME=value` set in the command itself stands in for `$NAME` (a leading `export` included)
    assigned = dict(re.findall(r"(?:^|[\s;&|(])(?:export\s+)?([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s;&|)]*)", command))
    assigned = {k: v.strip('\'"') for k, v in assigned.items()}
    places, mounts = [], []
    for line in re.sub(r"\\\r?\n", '', _split_substitutions(command)[0]).split('\n'):
        for seg in _segments(_line_tokens(line) or []):
            at = _command_at(seg)
            if seg and os.path.basename(seg[0]) == 'env':  # `env -C <dir>` runs the command there, like cd
                places += _option_values(seg[1:at] if at > 0 else seg[1:], 'C', ('--chdir',))
            if 0 <= at < len(seg) and os.path.basename(seg[at]) in ('docker', 'podman') \
                    and any(a in ('run', 'create') for a in seg[at + 1:]):
                for value in _option_values(seg[at + 1:], 'v', ('--volume', '--mount')):
                    found = re.search(r'(?:^|,)(?:source|src)=([^,]+)', value)
                    source = found.group(1) if found else value.split(':', 1)[0]
                    if source.startswith(('/', '~', '$', '.')) or (found and '/' in source):
                        mounts.append(source)  # a host folder the container may change
            if 0 <= at < len(seg) and seg[at] in ('cd', 'pushd'):
                places.append(seg[at + 1] if at + 1 < len(seg) and seg[at + 1] != '--' else '~')
    for raw in places + mounts + targets:
        target = re.sub(r"\$\{?([A-Za-z_]\w*)\}?", lambda m: assigned.get(m.group(1), m.group(0)), raw)
        target = _expand(target)
        if '__SUBST__' in target:
            return 'a path the shell computes ($(…), xargs)'
        if target in ('-', '~-') or '$' in target:
            return ('cd ' if raw in places else 'a write to ') + raw  # a place behind a variable is unknown
        if not clear(os.path.abspath(os.path.join(cwd, target))):
            return ('cd ' if raw in places else 'a write to ') + raw
    return ''


STATE_DIRS = re.compile(r'\.local[\\/]+state[\\/]+ai-dev-team[\\/]+(?:team|hang-up)(?![\w.-])')


def hangup_marker_touched(data):
    tool_input = data.get('tool_input')
    if not isinstance(tool_input, dict):
        return False  # malformed input is judged by the rules below
    text = ' '.join(str(tool_input.get(k) or '') for k in ('command', 'file_path', 'notebook_path'))
    return HANGUP_PREFIX in text or TEAM_PREFIX in text or bool(STATE_DIRS.search(text))



END_CLEAN_REASON = (
    "ai-dev-team leader guard (COST-22, COST-39, dev-team Phase 6): the final report goes out without the end-of-run "
    "cleanup. Run `$TEAM_BIN/rule-checks.sh end-clean <repo> --fix` now (the run's build output and leaked processes "
    "go, however much disk is free); what it could not remove goes through `disk --fix` or `clean-task`, never a "
    "hand-written `rm` or a step for the user. Then send the 🏁 report with the space it freed.")
END_CLEAN_CALL = re.compile(r'rule-checks\.sh["\']?\s+end-clean\b[^\n]*--fix')


def end_clean_ran(transcript):
    """True when a Bash call ran `rule-checks.sh end-clean … --fix` after the previous 🏁 report (the one being sent
    now is not counted as previous)."""
    events = []
    try:
        with open(transcript, encoding='utf-8', errors='ignore') as fh:
            for line in fh:
                if '"assistant"' not in line or not ('end-clean' in line or '🏁' in line or '\\ud83c\\udfc1' in line):
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get('type') != 'assistant' or entry.get('isSidechain'):
                    continue
                for block in (entry.get('message') or {}).get('content') or []:
                    if not isinstance(block, dict):
                        continue
                    if block.get('type') == 'text' and str(block.get('text') or '').lstrip().startswith('🏁'):
                        events.append('final')
                    elif block.get('type') == 'tool_use' and block.get('name') == 'Bash' \
                            and END_CLEAN_CALL.search(str((block.get('input') or {}).get('command') or '')):
                        events.append('clean')
    except OSError:
        return True
    if events and events[-1] == 'final':
        events.pop()
    return 'clean' in events[len(events) - events[::-1].index('final'):] if 'final' in events else 'clean' in events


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
                    # a one-shot cron is armed until its first fire time; a recurring one until deleted
                    armed = args.get('recurring') is not False or not started or not cron_fired(
                        str(args.get('cron') or ''), started, now)
                elif name == 'CronDelete':
                    armed = False
    return armed


CRON_LIMITS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def _cron_field(text, low, high):
    """The values one cron field allows, or None when it cannot be read."""
    values = set()
    for part in text.split(','):
        body, _, step = part.partition('/')
        if body == '*':
            start, end = low, high
        elif '-' in body:
            start, end = (int(v) for v in body.split('-', 1))
        else:
            start = end = int(body)
        values.update(range(start, end + 1, int(step) if step else 1))
    return values


def cron_fired(expr, started, now):
    """True when the 5-field cron `expr` (local time) matched a minute after `started` and at least a minute before
    `now`, or `now` is a week past `started` (the harness expires crons then); False when it cannot be read."""
    try:
        fields = expr.split()
        if len(fields) != 5:
            return False
        minute, hour, dom, month, dow = (_cron_field(f, *lim) for f, lim in zip(fields, CRON_LIMITS))
        dow = {d % 7 for d in dow}
    except ValueError:
        return False
    if now - started > 7 * 86400:
        return True
    t = (int(started) // 60 + 1) * 60
    while t + 60 <= now:
        tm = time.localtime(t)
        day_ok = ((tm.tm_mday in dom) or ((tm.tm_wday + 1) % 7 in dow)
                  if fields[2] != '*' and fields[4] != '*' else tm.tm_mday in dom and (tm.tm_wday + 1) % 7 in dow)
        if tm.tm_min in minute and tm.tm_hour in hour and tm.tm_mon in month and day_ok:
            return True
        t += 60
    return False


HANDOFF_REASON = (
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~250k, and no agent runs, "
    "so this is the point for a hand-off before the automatic summary near ~365k drops the rules. Update the board "
    "and write its `resume:` note (the next step, open questions, what is uncommitted), then ")
HANDOFF_PLAIN = (
    "end the turn telling the user, in their language, to type `/clear` and then `/ai-dev-team:on continue`. If the work cannot stop here, say why in one line and go "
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
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~320k, so the run drains "
    "for a hand-off: no new agent is spawned. Let the running agents finish (answer them with SendMessage, record "
    "their results on the board); once none runs, the turn end brings the hand-off. The task you meant to start "
    "goes on the board for the next session.")


def drain_denied(data):
    """A leader past DRAIN_LIMIT spawns no new agent, so the running ones drain and the hand-off can come. Not when
    no hand-off can follow (hang-up without the launcher), nor once the Stop reminder was
    given (the leader then said why the work goes on). Returns the size in k, or None."""
    if not launcher_switch() and hangup_state(data) in ('active', 'handoff'):
        return None
    if os.path.exists(os.path.join(tempfile.gettempdir(), f"{CONTEXT_PREFIX}{_session(data)}-leader")):
        return None
    size = transcript_context(str(data.get('transcript_path') or ''))
    return size // 1000 if size >= DRAIN_LIMIT else None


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


FINAL_MAX_BLOCKS = 3


def _final_block_count(data, text, check):
    """Counts the sends-back of this 🏁 text by `check` in a per-session temp file; a new text starts again at 1."""
    path = os.path.join(tempfile.gettempdir(), f"ai-dev-team-final-{_session(data)}-{check}")
    digest = hashlib.sha1(text.encode('utf-8', 'ignore')).hexdigest()[:16]
    try:
        with open(path, encoding='utf-8') as fh:
            seen, count = fh.read().split()
            count = int(count) if seen == digest else 0
    except (OSError, ValueError):
        count = 0
    try:
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(f'{digest} {count + 1}')
    except OSError:
        return FINAL_MAX_BLOCKS + 1
    return count + 1


def final_checks(data, root, transcript):
    """The 🏁 report checks (team Chrome closed, end-clean run). They also run on a stop the hook already sent back,
    since a hang-up send-back keeps stop_hook_active on for the rest of the work; each text is sent back at most
    FINAL_MAX_BLOCKS times per check. Returns True when sent back."""
    text = str(data.get('last_assistant_message') or '') or last_assistant_text(transcript)
    if not text.lstrip().startswith('🏁'):
        return False
    for check, failed, reason in (('chrome', lambda: team_chrome_running(root), TEAM_CHROME_REASON),
                                  ('clean', lambda: not end_clean_ran(transcript), END_CLEAN_REASON)):
        if failed() and _final_block_count(data, text, check) <= FINAL_MAX_BLOCKS:
            print(json.dumps({'decision': 'block', 'reason': reason}))
            return True
    return False


def stop_check(data):
    """Stop hook: the leader may not end a turn with agents running and no checkpoint armed."""
    transcript = data.get('transcript_path') or ''
    if not transcript.endswith('.jsonl') or not leading_run(data):
        return
    if data.get('stop_hook_active'):
        root = find_run_root(data)
        if root and not guard_off(root) and not hotfix_active(data) and not running_agents(transcript):
            final_checks(data, root, transcript)
        return
    root = find_run_root(data)  # the same lookup as PreToolUse
    if not root or guard_off(root) or hotfix_active(data):
        return
    metas = []
    agents = running_agents(transcript, metas)
    if not agents:
        if final_checks(data, root, transcript):
            return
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
        notes.append(team_prompt(data) or hangup_prompt(data))
        # the hotfix check runs on every prompt, so a typed /ai-dev-team:on ends a hotfix and hang-up notes never
        # block one; its note goes only to a team session, or to one the prompt itself makes a leader (AC-T10)
        state = prompt_check(data)
        if state and find_run_root(data) and (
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
    root = find_run_root(data)
    if not root or guard_off(root):
        return
    # AC-T10: a session that is neither a team leader nor an agent of one is left alone.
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
        line = e2e_lint_line(data, root)
        if line:
            deny(E2E_REASON.format(line=line))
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
        resumed = resume_denied(data, find_run_root(data))
        if resumed:
            deny(RESUME_REASON.format(task=resumed[0], notes=resumed[1]))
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
             "`git add .`, `-u` / `--update`, `:/`, a glob, `git commit -a` / `-am`, a whole folder, the whole `git status` "
             "list, a `--pathspec-from-file` list or `xargs git add` "
             "(also through `git -C <dir>` or a list built in an earlier call); other tasks' unreviewed changes would "
             "ride along. Stage named files, or `git add -- $($TEAM_BIN/rule-checks.sh task-diff <id> --name-only)`. "
             "Reaching a denied effect another way counts as resending the denied call (BASE-34).")
        return
    if hotfix_active(data):
        return  # the user asked for a hotfix: direct project edits are allowed
    denied = bash_denied(data, root) if tool == 'Bash' else edit_denied(data, root)
    if denied:
        deny(REASON + (" Denied at: `%s`." % denied.replace('`', "'")[:120] if isinstance(denied, str) else ''))


if __name__ == '__main__':
    try:
        main()
    except Exception:  # never block on a guard failure
        pass
