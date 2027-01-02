"""Who the session is and what it runs: the team switch, the leader cache, the hotfix and hang-up markers, the
transcripts (skill load, context size, last message, checkpoints) and the background agents.
"""

import json
import os
import time

from . import rt
from .compact import hand_over_at
from .rt import Fail, Re, exists, get, iter_items, join, or_dict, str_of_or_empty, str_or


def session(data):
    """The session id with everything but ASCII letters, digits, `_` and `-` removed."""
    raw = str(data.get("session_id", ""))
    return "".join(c for c in raw if c.isascii() and (c.isalnum() or c in "_-"))


def team_dir():
    return join(rt.expanduser("~"), ".local", "state", "ai-dev-team", "team")


def hangup_dir():
    return join(rt.expanduser("~"), ".local", "state", "ai-dev-team", "hang-up")


TEAM_PREFIX = "ai-dev-team-team-"
HANGUP_PREFIX = "ai-dev-team-hang-up-"
HOTFIX_PREFIX = "ai-dev-team-hotfix-"
CONTEXT_PREFIX = "ai-dev-team-context-"
LEADER_PREFIX = "ai-dev-team-leader-v2-"
HOTFIX_TTL = 6 * 3600
DEVELOPER = "ai-dev-team:developer"


def _json_state(path):
    """The dict a state file holds, or None."""
    try:
        value = rt.loads(rt.read_text(path)) if path else None
    except Fail:
        return None
    return value if isinstance(value, dict) else None


def _state_field(path, allowed):
    state = (_json_state(path) or {}).get("state")
    return state if isinstance(state, str) and state in allowed else None


def _write_json(path, value):
    rt.write_text(path, rt.dumps(value))


def _now_int():
    return int(rt.now())


def _forget(path):
    try:
        rt.remove(path)
    except Fail:
        pass


def _field(value, key):
    return value.get(key) if isinstance(value, dict) else None


_TYPED = r"^\s*(?:<command-message>[^<]*</command-message>\s*)?"
TEAM_ON = Re(_TYPED + r"(?:<command-name>)?/(?:(?:ai-dev-team:)?on|ai-dev-team:(continue))(?![\w:-])")
TEAM_OFF = Re(_TYPED + r"(?:<command-name>)?/(?:ai-dev-team:)?off(?![\w:-])")

_HABITS = (
    " Leader habits the guard enforces: absolute paths and `git -C`, never `cd`; agents change project files, "
    "never the leader."
)
TEAM_NOTE_ON = (
    "ai-dev-team: the user typed /ai-dev-team:on, so this session is a dev-team session from now on: follow the "
    "`ai-dev-team:on` skill (load `ai-dev-team:dev-team` with the Skill tool and lead the team)."
) + _HABITS
TEAM_NOTE_CONTINUE = (
    "ai-dev-team: the user typed /ai-dev-team:continue, so this session is a dev-team session from now on: follow the "
    "`ai-dev-team:continue` skill (load `ai-dev-team:dev-team` and go on where the pause stopped)."
) + _HABITS
TEAM_NOTE_AUTO = (
    "ai-dev-team: this session was started with the `ai-dev-team` launcher, so the team is on, as if the user had "
    "typed /ai-dev-team:on with this prompt: follow the `ai-dev-team:on` skill (load `ai-dev-team:dev-team` with the "
    "Skill tool and lead the team; this prompt is the work request). /ai-dev-team:off turns the team off."
) + _HABITS
TEAM_NOTE_OFF = (
    "ai-dev-team: the user typed /ai-dev-team:off. This session no longer works as the dev-team leader until "
    "/ai-dev-team:on: follow the `ai-dev-team:off` skill; the dev-team skill and team agents are refused meanwhile."
)


def team_marker(data):
    s = session(data)
    return join(team_dir(), TEAM_PREFIX + s) if s else None


def team_switch(data):
    """'on' or 'off' when the user typed /ai-dev-team:on or /ai-dev-team:off in this session, else None."""
    return _state_field(team_marker(data), ("on", "off"))


def default_switch():
    """The switch before the user types /ai-dev-team:on or /ai-dev-team:off: on in a launcher session, else off."""
    return "on" if rt.env("AI_DEV_TEAM_LAUNCHER") == "1" else "off"


_REMINDERS = Re(r"\s*(?:<system-reminder\b[^>]*>.*?</system-reminder>\s*)*", "S")
_MACHINE = Re(
    r"<(?:agent-message|cross-session-message|teammate-message|task-notification|system-reminder"
    r"|bash-stdout|bash-stderr|local-command-stdout|local-command-stderr)(?![\w-])"
    r"|(?:Another Claude session|A peer session|The coordinator|The [\w.-]+ plugin) sent a message\b"
    r"|Activity was observed in the bound conversation\b|watchdog checkpoint\b|# Autonomous loop\b",
    "I",
)
_MACHINE_ORIGINS = ("peer", "task-notification", "plugin", "auto-continuation")
_QUOTED_TAGS = ("agent-message", "cross-session-message", "teammate-message", "task-notification")
_COMMAND = Re(
    r"\s*<command-message>[^<]*</command-message>\s*<command-name>([^<]*)</command-name>"
    r"(?:\s*<command-args>(.*?)</command-args>)?",
    "S",
)


def _without_quoted(text):
    """`text` without the messages it quotes. Each cut runs to the last closing tag: a message that holds its own
    closing tag must not leave its rest behind as the user's words."""
    for tag in _QUOTED_TAGS:
        start, end = text.find("<%s" % tag), text.rfind("</%s>" % tag)
        if 0 <= start < end:
            text = text[:start] + text[end + len(tag) + 3:]
    return text


def _typed_text(text):
    """`text` without the reminders before it; "" when a machine wrote it (an agent, another session, a background
    task, a plugin, a wake-up, a command's output), which is told by how it opens: a tag the user names later in a
    prompt is theirs."""
    text = text[_REMINDERS.match(text).end():]
    return "" if _MACHINE.match(text) else text


def _plain_prompt(text):
    """The words of a prompt, the same for a slash command and for what Claude Code makes of it."""
    text = _typed_text(text)
    command = _COMMAND.match(text)
    if command:
        text = " ".join((command.group(1), command.group(2) or "", text[command.end():]))
    return " ".join(text.split()).replace("/ai-dev-team:", "/", 1)


def _wake_up(data, prompt):
    """True when this very prompt is that of the transcript's newest ScheduleWakeup call (a later one replaces or
    stops it) or of any CronCreate call: the model words those itself, and one that comes due looks like a typed
    prompt. Limit: one armed before a `/clear`, by a cron of another session or by a subagent stands in another
    transcript and is not seen."""
    try:
        raw = rt.read_bytes(str_of_or_empty(data.get("transcript_path")))
    except Fail:
        return False
    wanted = _plain_prompt(prompt)
    for tool in ("ScheduleWakeup", "CronCreate"):
        found = False
        for line in _lines_with(raw, b'"%s"' % tool.encode()):
            try:
                entry = rt.loads(line.decode("utf-8", "replace"))
            except Fail:
                continue
            # request copies (`api-request-blob`) repeat earlier calls after newer ones
            if _field(entry, "type") != "assistant":
                continue
            content = _field(_field(entry, "message"), "content")
            for block in content if isinstance(content, list) else ():
                if _field(block, "type") == "tool_use" and block.get("name") == tool:
                    armed = _field(block.get("input"), "prompt")
                    same = isinstance(armed, str) and _plain_prompt(armed) == wanted
                    found = same or (found and tool == "CronCreate")
        if found:
            return True
    return False


WAKE_UP_NOTE = (
    "ai-dev-team: this text equals a wake-up scheduled in this session, so it changed no mode (team, hang-up, hotfix). "
    "If the user typed it: send it again with any word added, for example `now`."
)


def _prompt_of(data):
    """The prompt as the user typed it, "" for one a machine sent: Claude Code fires UserPromptSubmit for both. The
    transcript is read only for a prompt that would change a mode."""
    prompt = _typed_text(str_of_or_empty(data.get("prompt")))
    modes = _COMMANDS + (HOTFIX_ON, HOTFIX_OFF, DEV_TEAM_PROMPT)
    return "" if any(mode.search(prompt) for mode in modes) and _wake_up(data, prompt) else prompt


def wake_up_note(data, leads):
    """UserPromptSubmit: the note for a prompt left without effect because it equals a wake-up, so a user who typed
    it knows the way out. One that only names a hotfix gets it in a team session (`leads`) alone."""
    prompt = _typed_text(str_of_or_empty(data.get("prompt")))
    if not prompt or not (leads or any(command.search(prompt) for command in _COMMANDS)):
        return None
    return None if _prompt_of(data) else WAKE_UP_NOTE


def launcher_prompt(data):
    """UserPromptSubmit: the first prompt of a launcher session with no switch record turns the team on, unless the
    prompt itself is /ai-dev-team:on or /ai-dev-team:off. Returns the note to add, or None."""
    marker = team_marker(data)
    prompt = _prompt_of(data)
    if not marker or not prompt or default_switch() != "on" or exists(marker):
        return None
    if TEAM_ON.search(prompt) or TEAM_OFF.search(prompt):
        return None
    rt.makedirs(team_dir())
    _write_json(marker, {"state": "on", "since": _now_int(), "by": "launcher"})
    return TEAM_NOTE_AUTO


def team_prompt(data):
    """UserPromptSubmit: a typed /ai-dev-team:on or /ai-dev-team:off sets this session's team switch; off also ends a
    hotfix. Returns the note to add, or None."""
    marker = team_marker(data)
    prompt = _prompt_of(data)
    typed_on = TEAM_ON.search(prompt)
    if not marker or not (typed_on or TEAM_OFF.search(prompt)):
        return None
    rt.makedirs(team_dir())
    _write_json(marker, {"state": "on" if typed_on else "off", "since": _now_int()})
    if typed_on:
        return TEAM_NOTE_CONTINUE if typed_on.group(1) else TEAM_NOTE_ON
    hotfix = hotfix_marker(data)
    if hotfix:
        _forget(hotfix)
    _forget(join(rt.gettempdir(), LEADER_PREFIX + session(data)))
    return TEAM_NOTE_OFF


LOAD_SKILLS = ("ai-dev-team:dev-team", "dev-team")


def team_off_denied(data):
    """While the team is off (typed, or by default in a plain session): a Skill call loading dev-team or a spawn of a
    team agent."""
    if (team_switch(data) or default_switch()) != "off":
        return False
    tool, tool_input = data.get("tool_name"), data.get("tool_input")
    if tool == "Skill":
        return str_of_or_empty(_field(tool_input, "skill")) in LOAD_SKILLS
    return tool == "Agent" and str_of_or_empty(_field(tool_input, "subagent_type")).startswith("ai-dev-team:")


LOAD_COMMAND = Re(_TYPED + r"<command-name>/(?:ai-dev-team:)?dev-team</command-name>")


def _is_skill_load(entry):
    """A transcript entry that really loads the dev-team skill: the leader's Skill call, or the user typing the
    command. The skill listing, deny texts, tool results and quoted briefs that merely name the skill do not count."""
    content = get(or_dict(entry.get("message")), "content")
    kind = entry.get("type")
    if kind == "assistant":
        for block in iter_items(content):
            if _field(block, "type") == "tool_use" and block.get("name") == "Skill":
                skill = get(or_dict(block.get("input")), "skill")
                if isinstance(skill, str) and skill in LOAD_SKILLS:
                    return True
        return False
    if kind != "user" or entry.get("isMeta"):
        return False
    if isinstance(content, str):
        return bool(LOAD_COMMAND.match(content))
    return any(
        _field(block, "type") == "text" and LOAD_COMMAND.match(str_or(block.get("text"), ""))
        for block in iter_items(content)
    )


_LOAD_HINT = Re(rb'<command-name>/(?:ai-dev-team:)?dev-team</command-name>|"skill":\s*"(?:ai-dev-team:)?dev-team"')


def _lines_with(raw, needle):
    """The lines of `raw` that hold `needle`; a plain search, as a transcript can be large."""
    at = raw.find(needle)
    while at >= 0:
        end = raw.find(b"\n", at)
        if end < 0:
            end = len(raw)
        yield raw[raw.rfind(b"\n", 0, at) + 1:end]
        at = raw.find(needle, end)


def transcript_loads_skill(path):
    """True when the transcript holds a real dev-team skill load (see _is_skill_load)."""
    try:
        raw = rt.read_bytes(path)
    except Fail:
        return False
    for needle in (b'dev-team"', b"dev-team</command-name>"):
        for line in _lines_with(raw, needle):
            if not _LOAD_HINT.search(line):
                continue
            try:
                entry = rt.loads_bytes(line)
            except Fail:
                continue
            if isinstance(entry, dict) and _is_skill_load(entry):
                return True
    return False


def leading_run(data, honour_switch=True):
    """True when this session loaded the dev-team skill; a positive is cached per session. The user's team switch
    (/ai-dev-team:on, /ai-dev-team:off) decides first unless `honour_switch` is false.

    The cache name carries a version: files written by the older rule (any mention of the skill) are ignored.
    """
    if honour_switch:
        switch = team_switch(data)
        if switch:
            return switch == "on"
        if default_switch() == "off":
            # a plain session with no switch record counts as off, even after a typed /dev-team
            return False
    s = session(data)
    cache = join(rt.gettempdir(), LEADER_PREFIX + s)
    if s and exists(cache):
        return True
    found = transcript_loads_skill(str_or(data.get("transcript_path"), ""))
    if found and s:
        rt.write_text(cache, "")
    return found


def leader_transcript(data):
    """The leader's transcript: an agent's hook input may carry its own one under `<leader>/subagents/`."""
    transcript = str_of_or_empty(data.get("transcript_path")).partition("/subagents/")[0]
    return transcript + ".jsonl" if transcript and not transcript.endswith(".jsonl") else transcript


def team_session(data):
    """True for a session the guard judges: the leader that loaded the dev-team skill, or an agent of that leader.
    Any other session (a plain Claude session in the same repo) is never denied, blocked or given a note."""
    if leading_run(data):
        return True
    if not data.get("agent_id"):
        return False
    leader = leader_transcript(data)
    if not leader or data.get("transcript_path") == leader:
        return False
    of_leader = {**data, "transcript_path": leader}
    # an agent the team started before /ai-dev-team:off keeps every agent rule until it finishes
    return leading_run(of_leader) or (_started_before_off(data) and leading_run(of_leader, False))


def _started_before_off(data):
    """True for an agent whose transcript began before the team was switched off (unknown start counts as before)."""
    record = _json_state(team_marker(data))
    if not record or record.get("state") != "off":
        return False
    try:
        off_at = rt.py_int(record.get("since") or 0)
    except Fail:
        return False
    started = _first_line_time(data)
    return started is None or started < off_at


def _first_line_time(data):
    path = data.get("transcript_path")
    if not isinstance(path, str):
        return None
    try:
        entry = rt.loads(rt.read_text(path).partition("\n")[0] or "{}")
    except Fail:
        return None
    return rt.ts(str_of_or_empty(entry.get("timestamp"))) if isinstance(entry, dict) else None


HOTFIX_ON = Re(r"\bhot[- ]?fix(es|ing)?\b", "I")
HOTFIX_OFF = Re(
    r"\bhot[- ]?fix\s+(off|done|over|ended|end)\b"
    r"|\b(end|stop|finish|no|not|without|don't)\s+(the\s+|a\s+)?hot[- ]?fix\b",
    "I",
)
DEV_TEAM_PROMPT = Re(r"(^|\s)/((ai-dev-team:)?on|ai-dev-team:continue)(?![\w:-])")


def hotfix_marker(data):
    s = session(data)
    try:
        return join(rt.gettempdir(), HOTFIX_PREFIX + s) if s else None
    except Fail:
        return None


def hotfix_active(data, now=None):
    """True while the user's hotfix marker for this session stands and is younger than HOTFIX_TTL."""
    marker = hotfix_marker(data)
    if not marker:
        return False
    try:
        return (now or rt.now()) - rt.getmtime(marker) < HOTFIX_TTL
    except Fail:
        return False


def prompt_check(data):
    """UserPromptSubmit: a prompt naming a hotfix sets (or refreshes) the session's marker; ending words or a typed
    /ai-dev-team:on clear it. Returns 'on', 'off' or None."""
    s = session(data)
    if not s:
        return None
    marker = join(rt.gettempdir(), HOTFIX_PREFIX + s)
    prompt = _prompt_of(data)
    if HOTFIX_OFF.search(prompt) or DEV_TEAM_PROMPT.search(prompt):
        if not exists(marker):
            return None
        rt.remove(marker)
        return "off"
    if HOTFIX_ON.search(_without_quoted(prompt)):
        rt.write_text(marker, str(_now_int()))
        return "on"
    return None


def dev_team_prompt(data):
    return bool(DEV_TEAM_PROMPT.search(_prompt_of(data)))


HANGUP_ON = Re(_TYPED + r"(?:<command-name>)?/(?:ai-dev-team:)?hangs-up\b")
HANGUP_OFF = Re(_TYPED + r"(?:<command-name>)?/(?:ai-dev-team:)?iam-back\b")
_COMMANDS = (TEAM_ON, TEAM_OFF, HANGUP_ON, HANGUP_OFF)
HANGUP_NOTE_HANDOFF = (
    "ai-dev-team: the user typed /hangs-up. Follow the `ai-dev-team:hangs-up` skill now: ask every open requirement, "
    "in the language of the user's own messages (not English unless they write English), in one round "
    "(AskUserQuestion is still allowed during this hand-off), settle approvals and designs, then send the "
    "ready message, which opens with `✅`. That message switches hang-up mode on: from then on no question, dialog or "
    "permission prompt reaches the user until they type /iam-back."
)
HANGUP_NOTE_STILL = (
    "ai-dev-team: hang-up mode is ON and stays on — this message does not end it; only /iam-back does. Treat the "
    "message as a request relayed while the user is away: act on it with the Recommended reading, log the choice in "
    "decisions.md, and never answer with a question or a wait for the user."
)
HANGUP_NOTE_ON = "ai-dev-team: hang-up mode is still ON; only the user's own /iam-back ends it."
HANGUP_NOTE_OFF = (
    "ai-dev-team: the user typed /iam-back — hang-up mode is OFF. Follow the `ai-dev-team:iam-back` skill: the "
    "return message in the user's language (board line, decisions taken while away, held items) before anything else. "
    "Ask only the held items (`held for user:` and `blocked: needs user`); never ask whether to continue: unfinished "
    "work of the request goes on, and what the report lists as known and not built stays a list until the user asks."
)
HANGUP_NOTE_HANDOFF_OPEN = (
    "ai-dev-team: the /hangs-up hand-off is still open — hang-up mode is not on yet. Handle this message, then close "
    "the hand-off in this turn: once nothing needs the user, send the ready message that opens with `✅` (it switches "
    "the mode on and tells the user they can leave); while an answer is still missing, end with that question."
)


def hangup_marker(data):
    s = session(data)
    return join(hangup_dir(), HANGUP_PREFIX + s) if s else None


def hangup_state(data):
    """'handoff' between /hangs-up and the ready message, 'active' after it, else None. No expiry: only /iam-back
    ends it."""
    return _state_field(hangup_marker(data), ("handoff", "active"))


def write_hangup(data, state):
    rt.makedirs(hangup_dir())
    marker = hangup_marker(data)
    if not marker:
        raise Fail
    _write_json(marker, {"state": state, "since": _now_int(), "cwd": data.get("cwd") or ""})


def hangup_prompt(data):
    """UserPromptSubmit: a typed /hangs-up starts the hand-off, a typed /iam-back ends hang-up mode; any other prompt
    leaves an active hang-up on. Returns the note to add, or None."""
    marker = hangup_marker(data)
    if not marker:
        return None
    prompt = _prompt_of(data)
    if HANGUP_OFF.search(prompt):
        _forget(marker)
        return HANGUP_NOTE_OFF
    state = hangup_state(data)
    if state == "active":
        return HANGUP_NOTE_STILL if prompt else HANGUP_NOTE_ON
    if HANGUP_ON.search(prompt):
        write_hangup(data, "handoff")
        return HANGUP_NOTE_HANDOFF
    return HANGUP_NOTE_HANDOFF_OPEN if state else None


SESSION_ID = Re(r"[A-Za-z0-9][A-Za-z0-9-]{7,63}")


def valid_session_id(text):
    return bool(SESSION_ID.fullmatch(text))


def hangup_carry(data):
    """UserPromptSubmit in a session the launcher started fresh after a hand-off: the hang-up state of the session it
    replaced moves over, so an away user's run goes on unattended."""
    old = rt.env("AI_DEV_TEAM_FROM_SESSION") or ""
    new = hangup_marker(data)
    if new and valid_session_id(old) and old != session(data) and not exists(new):
        try:
            os.replace(join(hangup_dir(), HANGUP_PREFIX + old), new)
        except OSError:
            pass


def launcher_switch():
    """The switch-request file of a session the ai-dev-team launcher started, or None."""
    path = rt.env("AI_DEV_TEAM_SWITCH") or ""
    return path if rt.env("AI_DEV_TEAM_LAUNCHER") == "1" and path.endswith(".json") else None


def _context_size(usage):
    keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return sum(rt.py_int(get(usage, key) or 0) for key in keys) if usage else 0


def last_turn(path):
    """The context size (input + cache tokens) after the last turn in a transcript, read from its end, and the model of
    that turn. A compaction since then leaves what its record says."""
    try:
        tail = rt.read_tail(path, 262_144)
    except Fail:
        return 0, ""
    compacted = None
    for raw in reversed(tail.splitlines()):
        if b'"usage"' not in raw and b'"compactMetadata"' not in raw:
            continue
        try:
            entry = rt.loads_bytes(raw)
        except Fail:
            continue
        told = _field(entry, "compactMetadata")
        if isinstance(told, dict) and compacted is None:
            compacted = rt.py_int(told.get("postTokens") or 0)
            continue
        message = _field(entry, "message")
        usage = _field(message, "usage")
        if usage:
            size = _context_size(usage)
            return size if compacted is None else compacted, str_of_or_empty(message.get("model"))
    return compacted or 0, ""


def past_limit(data, log):
    """(context size, hand-over point) of the conversation in `log` once it is past that point, else None."""
    size, model = last_turn(log)
    if not size:
        return None
    told, window = data.get("model"), _field(data.get("context_window"), "context_window_size")
    at = hand_over_at(
        told if told and isinstance(told, str) else model, window,
        rt.env_path("CLAUDE_PROJECT_DIR") or str_of_or_empty(data.get("cwd")), leader_transcript(data), log)
    return (size, at) if at and size >= at else None


_WORKFLOW_LOGS = "/subagents/workflows/"


def agent_log(data):
    """The calling agent's transcript. The hook input names only the leader's one; an agent of a Workflow run writes
    `subagents/workflows/<run>/agent-<id>.jsonl`, any other `subagents/agent-<id>.jsonl`."""
    path = str_of_or_empty(data.get("transcript_path"))
    if "/subagents/" in path:
        return path
    leader = leader_transcript(data)
    if not leader:
        return ""
    base = leader[:-6]
    file = f"agent-{data.get('agent_id')}.jsonl"
    own = join(base, "subagents", file)
    runs = base + _WORKFLOW_LOGS
    if not exists(own) and rt.isdir(runs):
        for run in rt.listdir(runs):
            log = f"{runs}{run}/{file}"
            if exists(log):
                return log
    return own


def in_workflow_run(data):
    return _WORKFLOW_LOGS in agent_log(data)


def agent_past_limit(data):
    """`past_limit` of the calling agent."""
    return past_limit(data, agent_log(data))


def last_assistant_text(transcript):
    """The text of the last assistant message of the main session in the transcript, or ''."""
    try:
        text = rt.read_text_ignore(transcript)
    except Fail:
        return ""
    for line in reversed(text.split("\n")):
        if '"assistant"' not in line or '"text"' not in line:
            continue
        try:
            entry = rt.loads(line)
        except Fail:
            continue
        if get(entry, "type") != "assistant" or entry.get("isSidechain"):
            continue
        parts = [
            str_or(block.get("text"), "")
            for block in iter_items(get(or_dict(entry.get("message")), "content"))
            if _field(block, "type") == "text"
        ]
        if any(part.strip() for part in parts):
            return "\n".join(parts)
    return ""


def final_text(data, transcript):
    """The final message of the turn: the hook's own field, else the transcript's last assistant text."""
    return str_of_or_empty(data.get("last_assistant_message")) or last_assistant_text(transcript)


_RESTARTED = b"background task of the previous process was stopped"
_TIMESTAMP = Re(rb'"timestamp":\s*"([^"]+)"')


def _line_time(line):
    """The time in the first `"timestamp": "<value>"` of `line`: (found, epoch seconds or None)."""
    m = _TIMESTAMP.search(line)
    if not m:
        return False, None
    try:
        return True, rt.ts(m.group(1).decode("utf-8"))
    except UnicodeDecodeError:
        raise Fail from None


def session_began(transcript):
    """When the first prompt of the session was sent, or None."""
    try:
        with open(transcript, "rb") as fh:
            return next((when for when in (_line_time(line)[1] for line in fh if b'"user"' in line) if when), None)
    except OSError:
        return None


def _restart_time(transcript):
    """When the session last came back in a new process (an account switch, a restart after a crash): every agent
    of the old process died then, and its meta file still reads as running. 0 when it never did."""
    try:
        raw = rt.read_bytes(transcript)
    except Fail:
        return 0
    end = len(raw)
    # the prompt itself carries the time; a metadata line that repeats it (the last prompt) does not
    while True:
        at = raw.rfind(_RESTARTED, 0, end)
        if at < 0:
            return 0
        start = raw.rfind(b"\n", 0, at) + 1
        stop = raw.find(b"\n", at)
        found, when = _line_time(raw[start:stop if stop >= 0 else len(raw)])
        if found:
            return when or 0
        end = start


def _agent_stopped(log, restarted):
    """An agent whose run ended without its meta saying so: started before the last restart and silent since it (a
    `SendMessage` resume keeps writing the same log), or interrupted."""
    try:
        tail = rt.read_tail(log, 4096).rstrip().split(b"\n")
    except (OSError, ValueError, Fail):
        return False
    started = agent_start(log)[0] if restarted else None
    if restarted and started is not None and started < restarted:
        latest = None
        for line in reversed(tail):
            found, latest = _line_time(line)
            if found:
                break
        if latest is None or latest < restarted:
            return True
    return b"[Request interrupted" in tail[-1]


class Running:
    """A running agent: its description, its meta and its own transcript ('' for a Workflow run)."""

    def __init__(self, name, meta, log):
        self.name = name
        self.meta = meta
        self.log = log


def spawned_agents(transcript):
    """The type, the description, the transcript and the ID of the spawning call of every agent this session spawned,
    finished ones included."""
    folder = join(transcript[:-6], "subagents")
    out = []
    for name in rt.listdir(folder):
        if name.endswith(".meta.json"):
            meta = rt.loads(rt.read_text(join(folder, name)))
            out.append((str_of_or_empty(_field(meta, "agentType")), str_of_or_empty(_field(meta, "description")),
                        join(folder, name[:-10] + ".jsonl"), str_of_or_empty(_field(meta, "toolUseId"))))
    return out


def _content_text(content):
    """The text of a message's content: itself, or its text blocks one per line."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts = (_field(part, "text") for part in content)
    return "\n".join(text for text in texts if isinstance(text, str))


def agent_start(log):
    """When an agent was spawned, or None, and its brief, or '': its transcript's first line of type `user`. The lines
    before it repeat prompts of the leader's session, each with the time it was sent."""
    try:
        with open(log, "rb") as fh:
            for line in fh:
                entry = rt.loads(line.decode("utf-8")) if b'"user"' in line else None
                if _field(entry, "type") == "user":
                    return (rt.ts(str_of_or_empty(_field(entry, "timestamp"))),
                            _content_text(_field(_field(entry, "message"), "content")))
    except (OSError, ValueError, Fail):
        pass
    return None, ""


def running_agents(transcript):
    """Background agents of this session whose run has not finished (from the subagents' meta files; an agent the
    last restart or an interruption ended counts as finished)."""
    folder = join(transcript[:-6], "subagents")
    if not rt.isdir(folder):
        return []
    out = []
    now = rt.now()
    restarted = _restart_time(transcript)
    for name in rt.listdir(folder):
        if not name.endswith(".meta.json"):
            continue
        path = join(folder, name)
        log = path[:-10] + ".jsonl"
        if now - rt.getmtime(log if exists(log) else path) > 86400:
            continue
        meta = rt.loads(rt.read_text(path))
        if (
            get(meta, "requestShape") == "background"
            and not meta.get("finished")
            and not meta.get("stoppedByUser")
            and not _agent_stopped(log, restarted)
        ):
            out.append(Running(meta.get("description") or name, meta, log))
    return out


def running_work(data, transcript):
    """What still runs when a turn ends: the background agents and the Workflow runs. Only a Stop event lists the
    latter (`background_tasks`); their agents' meta files read as foreground ones that never finish."""
    out = running_agents(transcript)
    tasks = data.get("background_tasks")
    for task in tasks if isinstance(tasks, list) else ():
        if _field(task, "status") in ("running", "pending") and task.get("type") == "workflow":
            out.append(Running("workflow " + str_of_or_empty(task.get("name")), task, ""))
    return out


# background work whose log was not written for this long is over, whatever the transcripts say of it
RECENT = 1800


def _written_lately(folder):
    """Whether a file directly in `folder` was written in the last RECENT seconds."""
    newest = 0
    try:
        for name in rt.listdir(folder):
            try:
                newest = max(newest, rt.getmtime(join(folder, name)))
            except Fail:
                continue
    except Fail:
        return False
    return rt.now() - newest < RECENT


_ID = Re(r"[A-Za-z0-9_-]*")


def _word_after(text, mark):
    """The ID that follows `mark` in `text`, or None without the mark."""
    at = text.find(mark)
    return _ID.match(text, at + len(mark)).group() if at >= 0 else None


def workflow_runs(transcript):
    """Whether a Workflow run of the session `transcript` belongs to goes on, for the hooks that are not told
    (`running_work`): its logs are written, and no line after its last launch reports its end. A resumed run is
    launched again under its run ID, as a new task."""
    folder = transcript[:-6] + _WORKFLOW_LOGS
    try:
        tasks = {run: None for run in rt.listdir(folder) if _written_lately(join(folder, run))}
    except Fail:
        return False
    if not tasks:
        return False
    restarted = _restart_time(transcript)
    try:
        lines = rt.read_text_ignore(transcript).split("\n")
    except Fail:
        lines = []
    over = set()
    for line in lines:
        if '"tool_result"' in line and "Workflow launched" in line:
            _, launched = _line_time(line.encode("utf-8"))
            run = _word_after(line, "Run ID: ")
            if run in tasks:
                tasks[run] = _word_after(line, "Task ID: ")
                over.discard(run)
                if launched is not None and launched < restarted:
                    over.add(run)
            continue
        if "<status>" not in line and "Successfully stopped task: " not in line:
            continue
        # one prompt can carry several notices
        for notice in line.split("<task-notification>"):
            status = _word_after(notice, "<status>")
            if status in ("running", "pending"):
                continue
            ended = _word_after(notice, "Successfully stopped task: " if status is None else "<task-id>")
            if ended is not None:
                over.update(run for run, task in tasks.items() if task == ended)
    return any(run not in over for run in tasks)


def join_names(agents, limit=None):
    names = [agent.name for agent in agents[:limit]]
    if not all(isinstance(name, str) for name in names):
        raise Fail
    return ", ".join(names)


def checkpoint_armed(transcript):
    """True when a ScheduleWakeup or cron armed by this session has not fired or expired yet."""
    now = rt.now()
    armed = False
    for line in rt.read_text_ignore(transcript).split("\n"):
        if '"tool_use"' not in line or not any(
            name in line for name in ('"ScheduleWakeup"', '"CronCreate"', '"CronDelete"')
        ):
            continue
        try:
            entry = rt.loads(line)
        except Fail:
            continue
        # request copies (`api-request-blob`) repeat earlier tool calls without a timestamp
        if get(entry, "type") != "assistant":
            continue
        started = entry.get("timestamp")
        started = rt.ts(started) if isinstance(started, str) else None
        for block in iter_items(get(or_dict(entry.get("message")), "content")):
            if _field(block, "type") != "tool_use":
                continue
            args = or_dict(block.get("input"))
            name = block.get("name")
            if name == "ScheduleWakeup":
                armed = not get(args, "stop") and bool(started) and (
                    started + rt.py_float(args.get("delaySeconds") or 0) + 60 > now
                )
            elif name == "CronCreate":
                # a one-shot cron is armed until its first fire time; a recurring one until deleted
                armed = get(args, "recurring") is not False or not started or not (
                    cron_fired(str_of_or_empty(args.get("cron")), started, now)
                )
            elif name == "CronDelete":
                armed = False
    return armed


_CRON_LIMITS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def _cron_field(text, low, high):
    """The ranges of values one cron field allows; a ValueError when it cannot be read."""
    out = []
    for part in text.split(","):
        body, _, step = part.partition("/")
        start, dash, end = body.partition("-")
        if body == "*":
            start, end = low, high
        elif not dash:
            end = start
        out.append(range(int(start), int(end) + 1, int(step or 1)))
    return out


def cron_fired(expr, started, now):
    """True when the 5-field cron `expr` (local time) matched a minute after `started` and at least a minute before
    `now`, or `now` is a week past `started` (the harness expires crons then); False when it cannot be read."""
    fields = expr.split()
    if len(fields) != 5:
        return False
    try:
        parsed = [_cron_field(field, *limits) for field, limits in zip(fields, _CRON_LIMITS)]
    except ValueError:
        return False
    if now - started > 7 * 86400:
        return True
    minute, hour, dom, month, dow = parsed
    # 0 and 7 are both Sunday; the first 7 values of a range hold every weekday it has
    weekdays = {day % 7 for days in dow for day in days[:7]}
    either = fields[2] != "*" and fields[4] != "*"

    def allows(field, value):
        return any(value in values for values in field)

    for t in range((int(started) // 60 + 1) * 60, int(now // 60) * 60, 60):
        tm = time.localtime(t)
        if not (allows(minute, tm.tm_min) and allows(hour, tm.tm_hour) and allows(month, tm.tm_mon)):
            continue
        in_dom, in_dow = allows(dom, tm.tm_mday), (tm.tm_wday + 1) % 7 in weekdays
        if (in_dom or in_dow) if either else (in_dom and in_dow):
            return True
    return False


_CLEAN_UP = Re(r"rule-checks\.sh[\"']?\s+(?:(end-clean)\b|prune-archives\s+(?=\S))")
_COMMAND_END = Re(r"[\n;&|]")


def _clean_up_call(command, prunes):
    """Whether a command runs `end-clean … --fix`, or with `prunes` also `prune-archives` without --dry-run."""
    read_to = -1
    for m in _CLEAN_UP.finditer(command):
        if m.group(1):
            if m.end() > read_to:
                read_to = command.find("\n", m.end())
                if read_to < 0:
                    read_to = len(command)
                if "--fix" in command[m.end():read_to]:
                    return True
        elif prunes:
            stop = _COMMAND_END.search(command, m.end())
            if "--dry-run" not in command[m.end():stop.start() if stop else len(command)]:
                return True
    return False


def report_events(transcript, hints, hit):
    """The leader's 🏁 reports (False) and the tool calls `hit` accepts (True), in transcript order; only lines
    holding a hint are read for calls, each with its time. None when the transcript cannot be read."""
    try:
        text = rt.read_text_ignore(transcript)
    except Fail:
        return None
    marks = (*hints, "🏁", "\\ud83c\\udfc1")
    events = []
    for line in text.split("\n"):
        if '"assistant"' not in line or not any(mark in line for mark in marks):
            continue
        try:
            entry = rt.loads(line)
        except Fail:
            continue
        if get(entry, "type") != "assistant" or entry.get("isSidechain"):
            continue
        at = rt.ts(str_of_or_empty(entry.get("timestamp")))
        for block in iter_items(get(or_dict(entry.get("message")), "content")):
            kind = _field(block, "type")
            if kind == "text" and str_of_or_empty(block.get("text")).lstrip().startswith("🏁"):
                events.append(False)
            elif kind == "tool_use" and hit(block, at):
                events.append(True)
    return events


def since_final(events):
    """Whether a call was made after the previous 🏁 report (the one being sent now is not counted as previous)."""
    if events is None:
        return True
    if events and not events[-1]:
        events = events[:-1]
    return bool(events) and events[-1]


def _plain_path(path):
    """`path` as both sides of a comparison write it: Git Bash prints `/c/x` or `C:/x` for Windows' `C:\\x`."""
    if rt.STYLE != rt.Style.Windows:
        return path
    path = path.replace("\\", "/").lower()
    if path.startswith("//?/"):
        path = path[4:]
    return f"{path[1]}:{path[2:]}" if len(path) > 2 and path[0] == path[2] == "/" else path


def _names_after(text, marker, folder):
    """Whether a printed line names `folder` right after `marker`."""
    folders = {_plain_path(folder)}
    if exists(folder):
        folders.add(_plain_path(os.path.realpath(folder)))
    for line in text.split("\n"):
        _, found, rest = line.partition(marker)
        if found:
            rest = _plain_path(rest.rstrip())
            if any(rest == f or rest.startswith(f + ": ") for f in folders):
                return True
    return False


def _result_text(block):
    """What a tool result says, with the output file it names in place of the output (a long one, a background
    run)."""
    text = _content_text(block.get("content"))
    for mark in ("output saved to: ", "being written to: "):
        _, found, rest = text.partition(mark)
        if found:
            file, dot, _ = rest.partition("\n")[0].partition(".output")
            try:
                return text + "\n" + rt.read_text_ignore((file + dot).strip())
            except Fail:
                return text + "\n"
    return text


def _failed_calls(transcript, ids, ran):
    """Those of the calls `ids` that are over without a result `ran` accepts. A call whose result the transcript does
    not hold yet is not among them."""
    failed = set()
    try:
        text = rt.read_text_ignore(transcript) if ids else ""
    except Fail:
        return failed
    for line in text.split("\n"):
        if '"tool_result"' not in line or not any(call and call in line for call in ids):
            continue
        try:
            blocks = _field(_field(rt.loads(line), "message"), "content")
        except Fail:
            continue
        for block in blocks if isinstance(blocks, list) else ():
            call = str_of_or_empty(_field(block, "tool_use_id"))
            if call in ids and not (isinstance(block, dict) and ran(_result_text(block))):
                failed.add(call)
    return failed


END_CLEAN_RAN = "COST-22 end-clean --fix ran for "
PRUNE_RAN = "COST-22 prune-archives: "


def _command_in(block):
    return str_of_or_empty(get(or_dict(block.get("input")), "command"))


def end_clean_ran(transcript, root):
    """True when `rule-checks.sh end-clean … --fix` ran on the project `root` after the previous 🏁 report."""
    ids = []

    def hit(block, _):
        if block.get("name") != "Bash" or not _clean_up_call(_command_in(block), False):
            return False
        ids.append(str_of_or_empty(block.get("id")))
        return True

    events = report_events(transcript, ("end-clean",), hit)
    if events is None:
        return True
    failed = _failed_calls(transcript, ids, lambda text: _names_after(text, END_CLEAN_RAN, root))
    calls = iter(ids)
    return since_final([event for event in events if not event or next(calls) not in failed])


ARCHIVE_STAMP = Re(r"workspace_([0-9]{8}-[0-9]{4})")


def stamp(t):
    """Local time in the form an archive's name carries."""
    tm = rt.localtime(t)
    return f"{tm.year:04}{tm.mon:02}{tm.mday:02}-{tm.hour:02}{tm.min:02}"


def archive_settle():
    """Seconds after its last change in which prune-archives leaves an archive alone (rule-checks.sh reads the same
    name)."""
    minutes = rt.env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN") or ""
    digits = minutes[1:] if minutes.startswith("+") else minutes
    valid = digits.isascii() and digits.isdigit() and int(digits) < 2 ** 32
    return (int(digits) if valid else 5) * 60


def unpruned(transcript, root, archives, settle):
    """The first of `archives` (ARCHIVE_STAMP names, each with the time the folder itself last changed) that waits
    for a `prune-archives` or `end-clean --fix` run on the project `root`. A run while it settles left it alone, so
    one after that counts, and none made before the time in its name, unless that is still ahead of the clock."""
    calls = []

    def note(block, at):
        command = _command_in(block)
        if block.get("name") == "Bash" and _clean_up_call(command, True):
            calls.append((str_of_or_empty(block.get("id")), at))
        return False

    if report_events(transcript, ("rule-checks.sh",), note) is None:
        return None
    state = join(root, ".ai-dev-team")
    failed = _failed_calls(
        transcript,
        [call for call, _ in calls],
        lambda text: _names_after(text, PRUNE_RAN, state) or _names_after(text, END_CLEAN_RAN, root),
    )
    times = [at for call, at in calls if call not in failed]
    now = rt.now()
    for archive, changed in archives:
        made = archive[len("workspace_"):]
        if now >= changed + settle and not any(
            at is None or (at + 1 >= changed + settle and (made > stamp(now) or stamp(at) >= made)) for at in times
        ):
            return archive
    return None


def start_of_run(transcript):
    """(context size right after the newest load of the dev-team skill, or None before a reply follows it; the tool
    calls of the main session, as their blocks)."""
    size, loaded, load_id, calls = None, False, None, []
    for line in rt.read_bytes(transcript).split(b"\n"):
        if b'"assistant"' not in line and b"dev-team</command-name>" not in line:
            continue
        try:
            entry = rt.loads_bytes(line)
        except Fail:
            continue
        message = _field(entry, "message")
        if not isinstance(message, dict) or entry.get("isSidechain"):
            continue
        if _LOAD_HINT.search(line) and _is_skill_load(entry):
            size, loaded, load_id = None, True, message.get("id")
        if entry.get("type") != "assistant":
            continue
        calls += [block for block in iter_items(message.get("content")) if _field(block, "type") == "tool_use"]
        # every block of the reply that loads the skill repeats the size from before the load
        if loaded and not size and (load_id is None or message.get("id") != load_id):
            size = _context_size(message.get("usage"))
    return size or None, calls


def user_messages(transcript):
    """What the user typed in the session, prompts sent while agents ran and answers to questions included,
    lower-case words only. None when the transcript cannot be read. Limit: words typed before a `/clear` or in another
    session stand in another transcript and are not seen."""
    try:
        text = rt.read_text_ignore(transcript)
    except Fail:
        return None
    out = []

    def add(said, human=False):
        said = said if human else _typed_text(said)
        if said:
            out.append(" ".join(plain_words(said)) + " \n ")

    for line in text.split("\n"):
        if '"user"' not in line and "queued_command" not in line:
            continue
        try:
            entry = rt.loads(line)
        except Fail:
            continue
        if not isinstance(entry, dict) or entry.get("isMeta") or entry.get("isSidechain"):
            continue
        if entry.get("isCompactSummary"):
            continue
        attachment = entry.get("attachment")
        origin = _field(entry.get("origin") or _field(attachment, "origin"), "kind")
        if origin in _MACHINE_ORIGINS:
            continue
        human = origin == "human"
        content = None
        if _field(attachment, "type") == "queued_command":
            content = attachment.get("prompt")
        elif entry.get("type") == "user":
            content = _field(entry.get("message"), "content")
        if isinstance(content, str):
            add(content, human)
        for block in content if isinstance(content, list) else ():
            said = _field(block, "text")
            if isinstance(said, str):
                add(said, human)
                continue
            answer = _field(block, "content")
            if answer:
                answer = json.dumps(answer, ensure_ascii=False, separators=(",", ":"))
                if "questions have been answered" in answer or "answered your questions" in answer:
                    add(answer)
    return "".join(out)


_WORDS = Re(r"[^\W_]+")


def plain_words(text):
    return [word.lower() for word in _WORDS.findall(text)]


HANDOFF_REASON = (
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~{limit}k, and no agent "
    "runs, so this is the point for a hand-off before Claude Code compacts the conversation and the rules drop out. A "
    "fix round still open is finished first (SendMessage to the agent it has). Then update the board and write its "
    "`resume:` note "
    "(dev-team `references/hand-off.md` §1; built or in-review tasks that need a new agent first), then "
)
HANDOFF_PLAIN = (
    "end the turn telling the user, in their language, to type `/clear` and then `/ai-dev-team:on "
    "continue`. If the work cannot stop here, say why in one line and go on. This reminder comes once per session."
)
HANDOFF_LAUNCHER = (
    "end the turn with a message that opens with `🔄` (one line: the hand-off and the next step): the launcher then "
    "starts a fresh session that resumes from the board with `/ai-dev-team:on continue`, hang-up mode included. "
    "If the work cannot stop here, say why in one line and go on. This reminder comes once per session."
)


def _leader_context_marker(data):
    return join(rt.gettempdir(), f"{CONTEXT_PREFIX}{session(data)}-leader")


def handoff_reminded(data):
    """Whether the once-per-session Stop reminder to hand off was given."""
    return exists(_leader_context_marker(data))


def _hangup_blocks_handoff(data):
    return launcher_switch() is None and hangup_state(data) is not None


def handoff_nudge(data, transcript, out):
    """Stop, no agent running: a leader past its hand-over point is sent back once to hand off (Phase 0 step 7).
    Without the launcher, never while the user is away in hang-up mode, who cannot type /clear. Returns True when sent
    back."""
    if _hangup_blocks_handoff(data) or handoff_reminded(data):
        return False
    past = past_limit(data, transcript)
    if past is None:
        return False
    try:
        rt.write_text(_leader_context_marker(data), "")
    except Fail:
        return False
    tail = HANDOFF_LAUNCHER if launcher_switch() else HANDOFF_PLAIN
    out.block(HANDOFF_REASON.format(k=past[0] // 1000, limit=past[1] // 1000) + tail)
    return True


# what a leader that may start nothing new does first
RESUME_AGENTS = (
    "SendMessage is not refused, so resume the agent it already has: its developer for the fix round, its verifier "
    "for `Verify T<id>` or `Re-check T<id>`. Not one that returned `HANDOVER` or is itself past its hand-over point "
    "(COST-16; flagged by "
    "`\"{bin}/rule-checks.sh\" agent-context \"{root}\" 1440`)."
)
DRAIN_REASON = (
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~{limit}k, so the run drains "
    "for a hand-off: no new agent is spawned. First, a task that is built or in review goes on now where an agent for "
    "it exists: {resume} Work of such a task that truly needs a new agent goes first in the board's `resume:` "
    "note (dev-team `references/hand-off.md` §1), a new task after it. Record the "
    "running agents' results on the board; once none runs, the turn end brings the hand-off."
)


def drain_denied(data):
    """A leader past its hand-over point spawns no new agent, so the running ones drain and the hand-off can come. Not
    when no hand-off can follow (hang-up without the launcher, a hotfix), nor once the Stop reminder was given (the
    leader then said why the work goes on). Returns its `past_limit`, or None."""
    if _hangup_blocks_handoff(data) or handoff_reminded(data) or hotfix_active(data):
        return None
    return past_limit(data, str_of_or_empty(data.get("transcript_path")))


HANDOFF_WAIT = (
    "ai-dev-team leader guard (dev-team Phase 0 step 7): the 🔄 hand-off did not start a fresh session, because "
    "these agents still run: {names}. Let them end (spawn nothing new) and record their results on the board; "
    "TaskStop is only for one whose result no longer counts, never to hand off sooner. Then end with the 🔄 "
    "message again."
)


def launcher_handoff(data, out):
    """Stop in a launcher session: a leader message opening with 🔄, with no agent running, asks the launcher for a
    fresh session (mode `clear`) that resumes the run from the board; with agents still running, the turn goes back
    naming them. Returns True when the Stop is handled (request written or turn sent back)."""
    switch = launcher_switch()
    if switch is None:
        return False
    transcript = str_or(data.get("transcript_path"), "")
    s = session(data)
    if not transcript.endswith(".jsonl") or not valid_session_id(s):
        return False
    if not final_text(data, transcript).lstrip().startswith("🔄") or not leading_run(data):
        return False
    running = running_work(data, transcript)
    if running:
        # the leader believes it handed off; say why no fresh session comes
        out.block(HANDOFF_WAIT.replace("{names}", join_names(running)))
        return True
    request = {
        "account": rt.env("AI_DEV_TEAM_ACCOUNT") or "default",
        "session": s,
        "prompt": "/ai-dev-team:on continue",
        "mode": "clear",
    }
    try:
        _write_json(switch, request)
    except Fail:
        return False
    return True


def read_optional(path):
    """The text of a small file, or None when it cannot be read; one that is no UTF-8 is a `Fail`."""
    try:
        return rt.read_text(path)
    except rt.ReadError:
        return None
