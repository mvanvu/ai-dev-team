//! Who the session is and what it runs: the team switch, the leader cache, the hotfix and hang-up markers, the
//! transcripts (skill load, context size, last message, checkpoints) and the background agents.

use super::py::{self, Fail, ReadError, R};
use super::pyre::group;
use super::Out;
use crate::py_re;
use serde_json::{Map, Value};

pub type Data = Map<String, Value>;

// ---------------------------------------------------------------------------------------------------------------
// session id and state folders

/// The session id with everything but ASCII letters, digits, `_` and `-` removed.
pub fn session(data: &Data) -> String {
    let raw = match data.get("session_id") {
        Some(v) => py::py_str(v),
        None => String::new(),
    };
    raw.chars()
        .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
        .collect()
}

fn home() -> String {
    py::expanduser("~")
}

pub fn team_dir() -> String {
    py::join_all(&[&home(), ".local", "state", "ai-dev-team", "team"])
}

pub fn hangup_dir() -> String {
    py::join_all(&[&home(), ".local", "state", "ai-dev-team", "hang-up"])
}

pub const TEAM_PREFIX: &str = "ai-dev-team-team-";
pub const HANGUP_PREFIX: &str = "ai-dev-team-hang-up-";
pub const HOTFIX_PREFIX: &str = "ai-dev-team-hotfix-";
pub const CONTEXT_PREFIX: &str = "ai-dev-team-context-";
const HOTFIX_TTL: f64 = 6.0 * 3600.0;
pub const CONTEXT_LIMIT: i128 = 250_000;
// past CONTEXT_LIMIT the leader starts no new task and hands off at the first turn end with no agent running; past
// DRAIN_LIMIT every spawn stops so the running agents drain before the automatic summary near ~365k
pub const DRAIN_LIMIT: i128 = 320_000;

fn json_state(path: Option<&str>) -> Option<Value> {
    let path = path?;
    let text = py::read_text(path).ok()?;
    serde_json::from_str(&text).ok()
}

/// `json.load(...).get('state')` read where every error means "no state".
fn state_field(path: Option<&str>, allowed: &[&str]) -> Option<String> {
    match json_state(path)? {
        Value::Object(map) => match map.get("state") {
            Some(Value::String(s)) if allowed.contains(&s.as_str()) => Some(s.clone()),
            _ => None,
        },
        _ => None,
    }
}

fn write_json(path: &str, value: &Value) -> R<()> {
    py::write_text(path, &py::dumps(value))
}

fn now_int() -> i64 {
    py::now().floor() as i64
}

// ---------------------------------------------------------------------------------------------------------------
// team switch

py_re!(
    TEAM_ON,
    r"^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:(?:ai-dev-team:)?on|ai-dev-team:(continue))(?![\w:-])"
);
py_re!(
    TEAM_OFF,
    r"^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:ai-dev-team:)?off(?![\w:-])"
);

pub const TEAM_NOTE_ON: &str = concat!(
    "ai-dev-team: the user typed /ai-dev-team:on, so this session is a dev-team session from now on: follow the ",
    "`ai-dev-team:on` skill (load `ai-dev-team:dev-team` with the Skill tool and lead the team).",
    " Leader habits the guard enforces: absolute paths and `git -C`, never `cd`; agents change project files, never the leader."
);
pub const TEAM_NOTE_CONTINUE: &str = concat!(
    "ai-dev-team: the user typed /ai-dev-team:continue, so this session is a dev-team session from now on: follow the ",
    "`ai-dev-team:continue` skill (load `ai-dev-team:dev-team` and go on where the pause stopped).",
    " Leader habits the guard enforces: absolute paths and `git -C`, never `cd`; agents change project files, never the leader."
);
pub const TEAM_NOTE_AUTO: &str = concat!(
    "ai-dev-team: this session was started with the `ai-dev-team` launcher, so the team is on, as if the user had typed ",
    "/ai-dev-team:on with this prompt: follow the `ai-dev-team:on` skill (load `ai-dev-team:dev-team` with the Skill ",
    "tool and lead the team; this prompt is the work request). /ai-dev-team:off turns the team off.",
    " Leader habits the guard enforces: absolute paths and `git -C`, never `cd`; agents change project files, never the leader."
);
pub const TEAM_NOTE_OFF: &str = concat!(
    "ai-dev-team: the user typed /ai-dev-team:off. This session no longer works as the dev-team leader until ",
    "/ai-dev-team:on: follow the `ai-dev-team:off` skill; the dev-team skill and team agents are refused meanwhile."
);

pub fn team_marker(data: &Data) -> Option<String> {
    let s = session(data);
    if s.is_empty() {
        None
    } else {
        Some(py::join(&team_dir(), &format!("{TEAM_PREFIX}{s}")))
    }
}

/// 'on' or 'off' when the user typed /ai-dev-team:on or /ai-dev-team:off in this session, else None.
pub fn team_switch(data: &Data) -> Option<String> {
    state_field(team_marker(data).as_deref(), &["on", "off"])
}

/// The switch before the user types /ai-dev-team:on or /ai-dev-team:off: on in a launcher session, else off.
pub fn default_switch() -> &'static str {
    if std::env::var("AI_DEV_TEAM_LAUNCHER").as_deref() == Ok("1") {
        "on"
    } else {
        "off"
    }
}

fn prompt_of(data: &Data) -> String {
    py::str_of_or_empty(data.get("prompt"))
}

/// UserPromptSubmit: the first prompt of a launcher session with no switch record turns the team on, unless the
/// prompt itself is /ai-dev-team:on or /ai-dev-team:off. Returns the note to add, or None.
pub fn launcher_prompt(data: &Data) -> R<Option<&'static str>> {
    let marker = team_marker(data);
    let prompt = prompt_of(data);
    let Some(marker) = marker.filter(|_| default_switch() == "on") else {
        return Ok(None);
    };
    if py::exists(&marker) || TEAM_ON.is_match(&prompt)? || TEAM_OFF.is_match(&prompt)? {
        return Ok(None);
    }
    py::makedirs(&team_dir())?;
    let record = py::obj(vec![
        ("state", "on".into()),
        ("since", now_int().into()),
        ("by", "launcher".into()),
    ]);
    write_json(&marker, &record)?;
    Ok(Some(TEAM_NOTE_AUTO))
}

/// UserPromptSubmit: a typed /ai-dev-team:on or /ai-dev-team:off sets this session's team switch; off also ends a
/// hotfix. Returns the note to add, or None.
pub fn team_prompt(data: &Data) -> R<Option<&'static str>> {
    let marker = team_marker(data);
    let prompt = prompt_of(data);
    let typed_on = TEAM_ON.search(&prompt)?;
    let state = if typed_on.is_some() {
        "on"
    } else if TEAM_OFF.is_match(&prompt)? {
        "off"
    } else {
        return Ok(None);
    };
    let Some(marker) = marker else {
        return Ok(None);
    };
    py::makedirs(&team_dir())?;
    write_json(
        &marker,
        &py::obj(vec![("state", state.into()), ("since", now_int().into())]),
    )?;
    if state == "off" {
        if let Some(path) = hotfix_marker(data) {
            let _ = py::remove(&path);
        }
        let _ = py::remove(&py::join(
            &py::gettempdir()?,
            &format!("ai-dev-team-leader-v2-{}", session(data)),
        ));
        return Ok(Some(TEAM_NOTE_OFF));
    }
    let continued = typed_on.as_ref().and_then(|c| c.get(1)).is_some();
    Ok(Some(if continued {
        TEAM_NOTE_CONTINUE
    } else {
        TEAM_NOTE_ON
    }))
}

pub const LOAD_SKILLS: &[&str] = &["ai-dev-team:dev-team", "dev-team"];

/// While the team is off (typed, or by default in a plain session): a Skill call loading dev-team or a spawn of a
/// team agent.
pub fn team_off_denied(data: &Data) -> bool {
    let switch = team_switch(data).unwrap_or_else(|| default_switch().to_string());
    if switch != "off" {
        return false;
    }
    let tool_input = py::dict_or_empty(data.get("tool_input"));
    let field = |k: &str| py::str_of_or_empty(py::get(tool_input, k).ok().flatten());
    match data.get("tool_name") {
        Some(Value::String(t)) if t == "Skill" => LOAD_SKILLS.contains(&field("skill").as_str()),
        Some(Value::String(t)) if t == "Agent" => {
            field("subagent_type").starts_with("ai-dev-team:")
        }
        _ => false,
    }
}

// ---------------------------------------------------------------------------------------------------------------
// leader detection

py_re!(
    LOAD_COMMAND,
    r"^\s*(?:<command-message>[^<]*</command-message>\s*)?<command-name>/(?:ai-dev-team:)?dev-team</command-name>"
);

/// A transcript entry that really loads the dev-team skill: the leader's Skill call, or the user typing the command.
///
/// The skill listing, deny texts, tool results and quoted briefs that merely name the skill do not count.
fn is_skill_load(entry: &Value) -> R<bool> {
    let message = py::or_dict(py::get(entry, "message")?);
    let content = py::get(message, "content")?;
    let kind = py::get(entry, "type")?;
    if py::is_str(kind, "assistant") {
        for block in py::iter_items(content)? {
            if let Value::Object(b) = block {
                if py::is_str(b.get("type"), "tool_use") && py::is_str(b.get("name"), "Skill") {
                    let input = py::or_dict(b.get("input"));
                    if let Some(Value::String(skill)) = py::get(input, "skill")? {
                        if LOAD_SKILLS.contains(&skill.as_str()) {
                            return Ok(true);
                        }
                    }
                }
            }
        }
        return Ok(false);
    }
    if !py::is_str(kind, "user") || py::truthy(py::get(entry, "isMeta")?) {
        return Ok(false);
    }
    if let Some(Value::String(text)) = content {
        return Ok(LOAD_COMMAND.match_start(text)?.is_some());
    }
    for block in py::iter_items(content)? {
        if let Value::Object(b) = block {
            if py::is_str(b.get("type"), "text") {
                let text = py::str_or(b.get("text"), "")?;
                if LOAD_COMMAND.match_start(text)?.is_some() {
                    return Ok(true);
                }
            }
        }
    }
    Ok(false)
}

fn has_load_hint(line: &[u8]) -> bool {
    const COMMANDS: [&[u8]; 2] = [
        b"<command-name>/dev-team</command-name>",
        b"<command-name>/ai-dev-team:dev-team</command-name>",
    ];
    if COMMANDS.iter().any(|c| contains(line, c)) {
        return true;
    }
    let key = b"\"skill\":";
    let mut from = 0;
    while let Some(at) = find(line, key, from) {
        let mut j = at + key.len();
        while j < line.len() && b" \t\n\r\x0b\x0c".contains(&line[j]) {
            j += 1;
        }
        let rest = &line[j..];
        if rest.starts_with(b"\"dev-team\"") || rest.starts_with(b"\"ai-dev-team:dev-team\"") {
            return true;
        }
        from = at + 1;
    }
    false
}

pub fn find(hay: &[u8], needle: &[u8], from: usize) -> Option<usize> {
    if needle.is_empty() || from > hay.len() {
        return None;
    }
    hay[from..]
        .windows(needle.len())
        .position(|w| w == needle)
        .map(|i| i + from)
}

pub fn rfind(hay: &[u8], needle: &[u8], end: usize) -> Option<usize> {
    let end = end.min(hay.len());
    if needle.len() > end {
        return None;
    }
    hay[..end].windows(needle.len()).rposition(|w| w == needle)
}

pub fn contains(hay: &[u8], needle: &[u8]) -> bool {
    find(hay, needle, 0).is_some()
}

/// True when the transcript holds a real dev-team skill load (see is_skill_load).
pub fn transcript_loads_skill(path: &str) -> R<bool> {
    let Ok(bytes) = py::read_bytes(path) else {
        return Ok(false);
    };
    for line in bytes.split(|b| *b == b'\n') {
        if !has_load_hint(line) {
            continue;
        }
        let Some(entry) = py::loads_bytes(line) else {
            continue;
        };
        if entry.is_object() && is_skill_load(&entry)? {
            return Ok(true);
        }
    }
    Ok(false)
}

/// The transcript path as a string where Python would raise on another type.
fn transcript_arg(data: &Data) -> R<&str> {
    py::str_or(data.get("transcript_path"), "")
}

/// True when this session loaded the dev-team skill; a positive is cached per session. The user's team switch
/// (/ai-dev-team:on, /ai-dev-team:off) decides first unless `honour_switch` is false.
///
/// The cache name carries a version: files written by the older rule (any mention of the skill) are ignored.
pub fn leading_run(data: &Data, honour_switch: bool) -> R<bool> {
    if honour_switch {
        if let Some(switch) = team_switch(data) {
            return Ok(switch == "on");
        }
        if default_switch() == "off" {
            // a plain session with no switch record counts as off, even after a typed /dev-team
            return Ok(false);
        }
    }
    let s = session(data);
    let cache = py::join(&py::gettempdir()?, &format!("ai-dev-team-leader-v2-{s}"));
    if !s.is_empty() && py::exists(&cache) {
        return Ok(true);
    }
    let found = transcript_loads_skill(transcript_arg(data)?)?;
    if found && !s.is_empty() {
        py::write_text(&cache, "")?;
    }
    Ok(found)
}

/// The leader's transcript: an agent's hook input may carry its own one under `<leader>/subagents/`.
pub fn leader_transcript(data: &Data) -> String {
    let raw = py::str_of_or_empty(data.get("transcript_path"));
    let mut transcript = raw.split("/subagents/").next().unwrap_or("").to_string();
    if !transcript.is_empty() && !transcript.ends_with(".jsonl") {
        transcript.push_str(".jsonl");
    }
    transcript
}

fn with_transcript(data: &Data, transcript: &str) -> Data {
    let mut copy = data.clone();
    copy.insert(
        "transcript_path".into(),
        Value::String(transcript.to_string()),
    );
    copy
}

/// True for a session the guard judges: the leader that loaded the dev-team skill, or an agent of that leader.
/// Any other session (a plain Claude session in the same repo) is never denied, blocked or given a note (AC-T10).
pub fn team_session(data: &Data) -> R<bool> {
    if leading_run(data, true)? {
        return Ok(true);
    }
    if py::truthy(data.get("agent_id")) {
        let leader = leader_transcript(data);
        if leader.is_empty() || py::is_str(data.get("transcript_path"), &leader) {
            return Ok(false);
        }
        if leading_run(&with_transcript(data, &leader), true)? {
            return Ok(true);
        }
        // an agent the team started before /ai-dev-team:off keeps every agent rule until it finishes
        return Ok(
            started_before_off(data)? && leading_run(&with_transcript(data, &leader), false)?
        );
    }
    Ok(false)
}

/// True for an agent whose transcript began before the team was switched off (unknown start counts as before).
fn started_before_off(data: &Data) -> R<bool> {
    let off_at = match json_state(team_marker(data).as_deref()) {
        Some(Value::Object(record)) => {
            if !py::is_str(record.get("state"), "off") {
                return Ok(false);
            }
            let since = record.get("since").filter(|v| py::truthy(Some(v)));
            match since {
                Some(v) => match py::py_int(v) {
                    Ok(n) => n,
                    Err(_) => return Ok(false),
                },
                None => 0,
            }
        }
        _ => return Ok(false),
    };
    let started = first_line_timestamp(data);
    Ok(match started {
        None => true,
        Some(t) => i128::from(t) < off_at,
    })
}

fn first_line_timestamp(data: &Data) -> Option<i64> {
    let path = match data.get("transcript_path") {
        Some(Value::String(s)) if !s.is_empty() => s.clone(),
        _ => return None,
    };
    let text = py::read_text(&path).ok()?;
    let line = match text.find('\n') {
        Some(i) => &text[..=i],
        None => &text[..],
    };
    let line = if line.is_empty() { "{}" } else { line };
    let entry: Value = serde_json::from_str(line).ok()?;
    let Value::Object(map) = entry else {
        return None;
    };
    py::ts(&py::str_of_or_empty(map.get("timestamp")))
}

// ---------------------------------------------------------------------------------------------------------------
// hotfix

py_re!(HOTFIX_ON, r"\bhot[- ]?fix(es|ing)?\b", "I");
py_re!(
    HOTFIX_OFF,
    r"\bhot[- ]?fix\s+(off|done|over|ended|end)\b|\b(end|stop|finish|no|not|without|don't)\s+(the\s+|a\s+)?hot[- ]?fix\b",
    "I"
);
py_re!(
    DEV_TEAM_PROMPT,
    r"(^|\s)/((ai-dev-team:)?on|ai-dev-team:continue)(?![\w:-])"
);

pub fn hotfix_marker(data: &Data) -> Option<String> {
    let s = session(data);
    if s.is_empty() {
        return None;
    }
    py::gettempdir()
        .ok()
        .map(|dir| py::join(&dir, &format!("{HOTFIX_PREFIX}{s}")))
}

/// True while the user's hotfix marker for this session stands and is younger than HOTFIX_TTL.
pub fn hotfix_active(data: &Data, now: Option<f64>) -> bool {
    let Some(marker) = hotfix_marker(data) else {
        return false;
    };
    match py::getmtime(&marker) {
        Ok(mtime) => now.filter(|t| *t != 0.0).unwrap_or_else(py::now) - mtime < HOTFIX_TTL,
        Err(_) => false,
    }
}

/// UserPromptSubmit: a prompt naming a hotfix sets (or refreshes) the session's marker; ending words or a typed
/// /ai-dev-team:on clear it. Returns 'on', 'off' or None.
pub fn prompt_check(data: &Data) -> R<Option<&'static str>> {
    let s = session(data);
    if s.is_empty() {
        return Ok(None);
    }
    let marker = py::join(&py::gettempdir()?, &format!("{HOTFIX_PREFIX}{s}"));
    let prompt = prompt_of(data);
    if HOTFIX_OFF.is_match(&prompt)? || DEV_TEAM_PROMPT.is_match(&prompt)? {
        if py::exists(&marker) {
            py::remove(&marker)?;
            return Ok(Some("off"));
        }
        return Ok(None);
    }
    if HOTFIX_ON.is_match(&prompt)? {
        py::write_text(&marker, &now_int().to_string())?;
        return Ok(Some("on"));
    }
    Ok(None)
}

pub fn dev_team_prompt(data: &Data) -> R<bool> {
    DEV_TEAM_PROMPT.is_match(&prompt_of(data))
}

// ---------------------------------------------------------------------------------------------------------------
// hang-up mode

py_re!(
    HANGUP_ON,
    r"^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:ai-dev-team:)?hangs-up\b"
);
py_re!(
    HANGUP_OFF,
    r"^\s*(?:<command-message>[^<]*</command-message>\s*)?(?:<command-name>)?/(?:ai-dev-team:)?iam-back\b"
);
pub const HANGUP_NOTE_HANDOFF: &str = concat!(
    "ai-dev-team: the user typed /hangs-up. Follow the `ai-dev-team:hangs-up` skill now: ask every open requirement, ",
    "in the language of the user's own messages (not English unless they write English), in one round (AskUserQuestion is still allowed during this hand-off), settle approvals and designs, then send the ",
    "ready message, which opens with `✅`. That message switches hang-up mode on: from then on no question, dialog or ",
    "permission prompt reaches the user until they type /iam-back."
);
pub const HANGUP_NOTE_STILL: &str = concat!(
    "ai-dev-team: hang-up mode is ON and stays on — this message does not end it; only /iam-back does. Treat the ",
    "message as a request relayed while the user is away: act on it with the Recommended reading, log the choice in ",
    "decisions.md, and never answer with a question or a wait for the user."
);
pub const HANGUP_NOTE_OFF: &str = concat!(
    "ai-dev-team: the user typed /iam-back — hang-up mode is OFF. Follow the `ai-dev-team:iam-back` skill: the ",
    "return message in the user's language (board line, decisions taken while away, held items) before anything else. ",
    "Ask only the held items (`held for user:` and `blocked: needs user`); never ask whether to continue or which ",
    "follow-up to do — run it."
);
pub const HANGUP_NOTE_HANDOFF_OPEN: &str = concat!(
    "ai-dev-team: the /hangs-up hand-off is still open — hang-up mode is not on yet. Handle this message, then close ",
    "the hand-off in this turn: once nothing needs the user, send the ready message that opens with `✅` (it switches ",
    "the mode on and tells the user they can leave); while an answer is still missing, end with that question."
);

pub fn hangup_marker(data: &Data) -> Option<String> {
    let s = session(data);
    if s.is_empty() {
        None
    } else {
        Some(py::join(&hangup_dir(), &format!("{HANGUP_PREFIX}{s}")))
    }
}

/// 'handoff' between /hangs-up and the ready message, 'active' after it, else None. No expiry: only /iam-back ends it.
pub fn hangup_state(data: &Data) -> Option<String> {
    state_field(hangup_marker(data).as_deref(), &["handoff", "active"])
}

pub fn write_hangup(data: &Data, state: &str) -> R<()> {
    py::makedirs(&hangup_dir())?;
    let marker = hangup_marker(data).ok_or(Fail)?;
    let cwd = match data.get("cwd") {
        Some(v) if py::truthy(Some(v)) => v.clone(),
        _ => Value::String(String::new()),
    };
    write_json(
        &marker,
        &py::obj(vec![
            ("state", state.into()),
            ("since", now_int().into()),
            ("cwd", cwd),
        ]),
    )
}

/// UserPromptSubmit: a typed /hangs-up starts the hand-off, a typed /iam-back ends hang-up mode; any other prompt
/// leaves an active hang-up on. Returns the note to add, or None.
pub fn hangup_prompt(data: &Data) -> R<Option<&'static str>> {
    let Some(marker) = hangup_marker(data) else {
        return Ok(None);
    };
    let prompt = prompt_of(data);
    if HANGUP_OFF.is_match(&prompt)? {
        let _ = py::remove(&marker);
        return Ok(Some(HANGUP_NOTE_OFF));
    }
    if HANGUP_ON.is_match(&prompt)? {
        if hangup_state(data).as_deref() != Some("active") {
            write_hangup(data, "handoff")?;
            return Ok(Some(HANGUP_NOTE_HANDOFF));
        }
        return Ok(Some(HANGUP_NOTE_STILL));
    }
    Ok(match hangup_state(data).as_deref() {
        Some("active") => Some(HANGUP_NOTE_STILL),
        Some("handoff") => Some(HANGUP_NOTE_HANDOFF_OPEN),
        _ => None,
    })
}

py_re!(SESSION_ID, r"[A-Za-z0-9][A-Za-z0-9-]{7,63}");

pub fn valid_session_id(text: &str) -> R<bool> {
    SESSION_ID.fullmatch(text)
}

/// UserPromptSubmit in a session the launcher started fresh after a hand-off: the hang-up state of the session it
/// replaced moves over, so an away user's run goes on unattended.
pub fn hangup_carry(data: &Data) -> R<()> {
    let old = std::env::var("AI_DEV_TEAM_FROM_SESSION").unwrap_or_default();
    let Some(new) = hangup_marker(data) else {
        return Ok(());
    };
    if !valid_session_id(&old)? || old == session(data) || py::exists(&new) {
        return Ok(());
    }
    let _ = std::fs::rename(
        py::join(&hangup_dir(), &format!("{HANGUP_PREFIX}{old}")),
        &new,
    );
    Ok(())
}

/// The switch-request file of a session the ai-dev-team launcher started, or None.
pub fn launcher_switch() -> Option<String> {
    let path = std::env::var("AI_DEV_TEAM_SWITCH").unwrap_or_default();
    if std::env::var("AI_DEV_TEAM_LAUNCHER").as_deref() == Ok("1") && path.ends_with(".json") {
        Some(path)
    } else {
        None
    }
}

// ---------------------------------------------------------------------------------------------------------------
// transcripts

/// The context size (input + cache tokens) of the last turn in a transcript, read from its end.
pub fn transcript_context(path: &str) -> R<i128> {
    let Ok(tail) = py::read_tail(path, 262_144) else {
        return Ok(0);
    };
    for raw in py::bytes_splitlines(&tail).into_iter().rev() {
        if !contains(raw, b"\"usage\"") {
            continue;
        }
        let Some(entry) = py::loads_bytes(raw) else {
            continue;
        };
        let Value::Object(entry) = entry else {
            continue;
        };
        let message = match entry.get("message") {
            Some(m) if py::truthy(Some(m)) => m,
            _ => py::empty_dict(),
        };
        let Value::Object(message) = message else {
            continue;
        };
        let usage = match message.get("usage") {
            Some(u) if py::truthy(Some(u)) => u,
            _ => continue,
        };
        let mut sum = 0;
        for k in [
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        ] {
            let v = py::get(usage, k)?;
            if py::truthy(v) {
                sum += py::py_int(v.ok_or(Fail)?)?;
            }
        }
        return Ok(sum);
    }
    Ok(0)
}

const WORKFLOW_LOGS: &str = "/subagents/workflows/";

/// The calling agent's transcript. The hook input names only the leader's one; an agent of a Workflow run writes
/// `subagents/workflows/<run>/agent-<id>.jsonl`, any other `subagents/agent-<id>.jsonl`.
fn agent_log(data: &Data) -> R<String> {
    let path = py::str_of_or_empty(data.get("transcript_path"));
    if path.contains("/subagents/") {
        return Ok(path);
    }
    let leader = leader_transcript(data);
    if leader.is_empty() {
        return Ok(String::new());
    }
    let agent = data
        .get("agent_id")
        .map(py::py_str)
        .unwrap_or_else(|| "None".into());
    let file = format!("agent-{agent}.jsonl");
    let base = py::drop_tail_chars(&leader, 6);
    let own = py::join_all(&[base, "subagents", &file]);
    let runs = format!("{base}{WORKFLOW_LOGS}");
    if !py::exists(&own) && py::isdir(&runs) {
        for run in py::listdir(&runs)? {
            let log = format!("{runs}{run}/{file}");
            if py::exists(&log) {
                return Ok(log);
            }
        }
    }
    Ok(own)
}

/// The context size (input + cache tokens) of the agent's last turn, read from the end of its transcript, and
/// whether the agent belongs to a Workflow run.
pub fn agent_context(data: &Data) -> R<(i128, bool)> {
    let log = agent_log(data)?;
    Ok((transcript_context(&log)?, log.contains(WORKFLOW_LOGS)))
}

/// The text of the last assistant message of the main session in the transcript, or ''.
pub fn last_assistant_text(transcript: &str) -> R<String> {
    let Ok(text) = py::read_text_ignore(transcript) else {
        return Ok(String::new());
    };
    let mut last = String::new();
    for line in text.split_inclusive('\n') {
        if !line.contains("\"assistant\"") || !line.contains("\"text\"") {
            continue;
        }
        let Ok(entry) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        if !py::is_str(py::get(&entry, "type")?, "assistant")
            || py::truthy(py::get(&entry, "isSidechain")?)
        {
            continue;
        }
        let message = py::or_dict(py::get(&entry, "message")?);
        let mut parts: Vec<String> = Vec::new();
        for block in py::iter_items(py::get(message, "content")?)? {
            if let Value::Object(b) = block {
                if py::is_str(b.get("type"), "text") {
                    parts.push(py::str_or(b.get("text"), "")?.to_string());
                }
            }
        }
        if parts.iter().any(|p| !py::py_strip(p).is_empty()) {
            last = parts.join("\n");
        }
    }
    Ok(last)
}

/// The final message of the turn: the hook's own field, else the transcript's last assistant text.
pub fn final_text(data: &Data, transcript: &str) -> R<String> {
    let given = py::str_of_or_empty(data.get("last_assistant_message"));
    if !given.is_empty() {
        return Ok(given);
    }
    last_assistant_text(transcript)
}

// ---------------------------------------------------------------------------------------------------------------
// background agents

const RESTARTED: &[u8] = b"background task of the previous process was stopped";

/// The value of the first `"timestamp": "<value>"` in `line`.
fn timestamp_value(line: &[u8]) -> Option<&[u8]> {
    let key = b"\"timestamp\":";
    let mut from = 0;
    while let Some(at) = find(line, key, from) {
        let mut j = at + key.len();
        while j < line.len() && b" \t\n\r\x0b\x0c".contains(&line[j]) {
            j += 1;
        }
        if line.get(j) == Some(&b'"') {
            let start = j + 1;
            let len = line[start..].iter().take_while(|b| **b != b'"').count();
            if len > 0 && start + len < line.len() {
                return Some(&line[start..start + len]);
            }
        }
        from = at + 1;
    }
    None
}

fn decode_ts(raw: &[u8]) -> R<Option<i64>> {
    let text = std::str::from_utf8(raw).map_err(|_| Fail)?;
    Ok(py::ts(text))
}

/// When the session last came back in a new process (an account switch, a restart after a crash): every agent
/// of the old process died then, and its meta file still reads as running. 0 when it never did.
fn restart_time(transcript: &str) -> R<i64> {
    let Ok(data) = py::read_bytes(transcript) else {
        return Ok(0);
    };
    let mut end = data.len();
    // the prompt itself carries the time; a metadata line that repeats it (the last prompt) does not
    loop {
        let Some(at) = rfind(&data, RESTARTED, end) else {
            return Ok(0);
        };
        let start = rfind(&data, b"\n", at).map(|i| i + 1).unwrap_or(0);
        let stop = find(&data, b"\n", at).unwrap_or(data.len());
        if let Some(raw) = timestamp_value(&data[start..stop]) {
            return Ok(decode_ts(raw)?.unwrap_or(0));
        }
        end = start;
    }
}

fn rstrip_ascii(s: &[u8]) -> &[u8] {
    let mut end = s.len();
    while end > 0 && b" \t\n\r\x0b\x0c".contains(&s[end - 1]) {
        end -= 1;
    }
    &s[..end]
}

/// An agent whose run ended without its meta saying so: started before the last restart and silent since it (a
/// `SendMessage` resume keeps writing the same log), or interrupted.
fn agent_stopped(log: &str, restarted: i64) -> R<bool> {
    let Ok(bytes) = py::read_bytes(log) else {
        return Ok(false);
    };
    let first = match find(&bytes, b"\n", 0) {
        Some(i) => &bytes[..=i],
        None => &bytes[..],
    };
    let tail_start = bytes.len().saturating_sub(4096);
    let tail = rstrip_ascii(&bytes[tail_start..]);
    let last = match rfind(tail, b"\n", tail.len()) {
        Some(i) => &tail[i + 1..],
        None => tail,
    };
    let started = match timestamp_value(first) {
        Some(raw) => decode_ts(raw)?,
        None => None,
    };
    if restarted != 0 {
        if let Some(started) = started {
            if started < restarted {
                let mut latest = None;
                for line in tail.split(|b| *b == b'\n').rev() {
                    if let Some(raw) = timestamp_value(line) {
                        latest = decode_ts(raw)?;
                        break;
                    }
                }
                if latest.map_or(true, |t| t < restarted) {
                    return Ok(true);
                }
            }
        }
    }
    Ok(contains(last, b"[Request interrupted"))
}

/// A running agent: its description (a value that is not text makes Python's join raise), its meta and its own
/// transcript ('' for a Workflow run).
pub struct Running {
    pub name: Value,
    pub meta: Value,
    pub log: String,
}

/// The description and the transcript of every agent of type `kind` this session spawned, finished ones included.
pub fn spawned_agents(transcript: &str, kind: &str) -> R<Vec<(String, String)>> {
    let folder = py::join(py::drop_tail_chars(transcript, 6), "subagents");
    let mut out = Vec::new();
    for name in py::listdir(&folder)? {
        let Some(id) = name.strip_suffix(".meta.json") else {
            continue;
        };
        let text = py::read_text(&py::join(&folder, &name)).map_err(|_| Fail)?;
        let meta: Value = serde_json::from_str(&text).map_err(|_| Fail)?;
        if py::is_str(meta.get("agentType"), kind) {
            let log = py::join(&folder, &format!("{id}.jsonl"));
            out.push((py::str_of_or_empty(meta.get("description")), log));
        }
    }
    Ok(out)
}

/// The brief an agent was spawned with: the first message of its transcript, or ''.
pub fn agent_brief(log: &str) -> String {
    let mut line = Vec::new();
    if let Ok(file) = std::fs::File::open(log) {
        let _ = std::io::BufRead::read_until(&mut std::io::BufReader::new(file), b'\n', &mut line);
    }
    let entry: Value = serde_json::from_slice(&line).unwrap_or_default();
    match entry.pointer("/message/content") {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Array(parts)) => {
            let texts = parts.iter().filter_map(|p| p.get("text").and_then(Value::as_str));
            texts.collect::<Vec<_>>().join("\n")
        }
        _ => String::new(),
    }
}

/// Background agents of this session whose run has not finished (from the subagents' meta files; an agent the
/// last restart or an interruption ended counts as finished).
pub fn running_agents(transcript: &str) -> R<Vec<Running>> {
    let folder = py::join(py::drop_tail_chars(transcript, 6), "subagents");
    let mut out = Vec::new();
    if !py::isdir(&folder) {
        return Ok(out);
    }
    let now = py::now();
    let restarted = restart_time(transcript)?;
    for name in py::listdir(&folder)? {
        if !name.ends_with(".meta.json") {
            continue;
        }
        let path = py::join(&folder, &name);
        let log = format!("{}.jsonl", &path[..path.len() - ".meta.json".len()]);
        let probe = if py::exists(&log) { &log } else { &path };
        if now - py::getmtime(probe)? > 86400.0 {
            continue;
        }
        let text = py::read_text(&path).map_err(|_| Fail)?;
        let meta: Value = serde_json::from_str(&text).map_err(|_| Fail)?;
        if !meta.is_object() {
            return Err(Fail);
        }
        let field = |k: &str| meta.get(k);
        if py::is_str(field("requestShape"), "background")
            && !py::truthy(field("finished"))
            && !py::truthy(field("stoppedByUser"))
            && !agent_stopped(&log, restarted)?
        {
            let name = match field("description") {
                Some(d) if py::truthy(Some(d)) => d.clone(),
                _ => Value::String(name.clone()),
            };
            out.push(Running {
                name,
                meta: meta.clone(),
                log,
            });
        }
    }
    Ok(out)
}

/// What still runs when a turn ends: the background agents and the Workflow runs. Only a Stop event lists the
/// latter (`background_tasks`); their agents' meta files read as foreground ones that never finish.
pub fn running_work(data: &Data, transcript: &str) -> R<Vec<Running>> {
    let mut out = running_agents(transcript)?;
    let Some(Value::Array(tasks)) = data.get("background_tasks") else {
        return Ok(out);
    };
    for task in tasks {
        let status = task.get("status");
        let live = py::is_str(status, "running") || py::is_str(status, "pending");
        if live && py::is_str(task.get("type"), "workflow") {
            let name = py::str_of_or_empty(task.get("name"));
            out.push(Running {
                name: Value::String(format!("workflow {name}")),
                meta: task.clone(),
                log: String::new(),
            });
        }
    }
    Ok(out)
}

/// Background work whose log was not written for this long is over, whatever the transcripts say of it.
pub const RECENT: f64 = 1800.0;

/// Whether a file directly in `folder` was written in the last RECENT seconds.
fn written_lately(folder: &str) -> R<bool> {
    let newest = py::listdir(folder)?
        .iter()
        .filter_map(|name| py::getmtime(&py::join(folder, name)).ok())
        .fold(0.0, f64::max);
    Ok(py::now() - newest < RECENT)
}

/// The ID that follows `mark` in `text`.
fn word_after<'a>(text: &'a str, mark: &str) -> Option<&'a str> {
    let rest = text.split_once(mark)?.1;
    let end = rest.find(|c: char| !(c.is_ascii_alphanumeric() || c == '-' || c == '_'));
    Some(&rest[..end.unwrap_or(rest.len())])
}

/// Whether a Workflow run of the session `transcript` belongs to goes on, for the hooks that are not told
/// (`running_work`): its logs are written, and no line after its last launch reports its end. A resumed run is
/// launched again under its run ID, as a new task.
pub fn workflow_runs(transcript: &str) -> R<bool> {
    let folder = format!("{}{WORKFLOW_LOGS}", py::drop_tail_chars(transcript, 6));
    let mut live = Vec::new();
    for run in py::listdir(&folder).unwrap_or_default() {
        if written_lately(&py::join(&folder, &run)).unwrap_or(false) {
            live.push((run, None::<String>));
        }
    }
    if live.is_empty() {
        return Ok(false);
    }
    let restarted = restart_time(transcript)?;
    let mut over = std::collections::HashSet::new();
    for line in py::read_text_ignore(transcript).unwrap_or_default().lines() {
        if line.contains("\"tool_result\"") && line.contains("Workflow launched") {
            let before_restart = match timestamp_value(line.as_bytes()) {
                Some(raw) => decode_ts(raw)?.is_some_and(|at| at < restarted),
                None => false,
            };
            for (run, task) in live.iter_mut().filter(|(run, _)| word_after(line, "Run ID: ") == Some(run.as_str())) {
                *task = word_after(line, "Task ID: ").map(str::to_string);
                over.remove(run);
                if before_restart {
                    over.insert(run.clone());
                }
            }
            continue;
        }
        // one prompt can carry several notices
        for notice in line.split("<task-notification>") {
            let ended = match word_after(notice, "<status>") {
                Some("running" | "pending") => None,
                Some(_) => word_after(notice, "<task-id>"),
                None => word_after(notice, "Successfully stopped task: "),
            };
            if ended.is_some() {
                over.extend(live.iter().filter(|(_, task)| task.as_deref() == ended).map(|(run, _)| run.clone()));
            }
        }
    }
    Ok(live.iter().any(|(run, _)| !over.contains(run)))
}

/// `', '.join(names)`: a name that is not text raises.
pub fn join_names(agents: &[Running], limit: usize) -> R<String> {
    let mut names = Vec::new();
    for agent in agents.iter().take(limit) {
        match &agent.name {
            Value::String(s) => names.push(s.clone()),
            _ => return Err(Fail),
        }
    }
    Ok(names.join(", "))
}

// ---------------------------------------------------------------------------------------------------------------
// checkpoints

/// True when a ScheduleWakeup or cron armed by this session has not fired or expired yet.
pub fn checkpoint_armed(transcript: &str) -> R<bool> {
    let text = py::read_text_ignore(transcript)?;
    let now = py::now();
    let mut armed = false;
    for line in text.split_inclusive('\n') {
        if !line.contains("\"tool_use\"")
            || !["\"ScheduleWakeup\"", "\"CronCreate\"", "\"CronDelete\""]
                .iter()
                .any(|n| line.contains(n))
        {
            continue;
        }
        let Ok(entry) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        // Request copies (`api-request-blob`) repeat earlier tool calls without a timestamp.
        if !py::is_str(py::get(&entry, "type")?, "assistant") {
            continue;
        }
        let started = match py::get(&entry, "timestamp")? {
            Some(Value::String(s)) => py::ts(s),
            _ => None,
        };
        let message = py::or_dict(py::get(&entry, "message")?);
        for block in py::iter_items(py::get(message, "content")?)? {
            let Value::Object(b) = block else { continue };
            if !py::is_str(b.get("type"), "tool_use") {
                continue;
            }
            let args = py::or_dict(b.get("input"));
            if py::is_str(b.get("name"), "ScheduleWakeup") {
                armed = if py::truthy(py::get(args, "stop")?) {
                    false
                } else {
                    match started {
                        Some(t) if t != 0 => {
                            let delay = py::get(args, "delaySeconds")?;
                            let delay = if py::truthy(delay) {
                                py::py_float(delay.ok_or(Fail)?)?
                            } else {
                                0.0
                            };
                            t as f64 + delay + 60.0 > now
                        }
                        _ => false,
                    }
                };
            } else if py::is_str(b.get("name"), "CronCreate") {
                // a one-shot cron is armed until its first fire time; a recurring one until deleted
                let recurring_false =
                    matches!(py::get(args, "recurring")?, Some(Value::Bool(false)));
                armed = if !recurring_false {
                    true
                } else {
                    match started {
                        Some(t) if t != 0 => {
                            !cron_fired(&py::str_of_or_empty(py::get(args, "cron")?), t as f64, now)
                        }
                        _ => true,
                    }
                };
            } else if py::is_str(b.get("name"), "CronDelete") {
                armed = false;
            }
        }
    }
    Ok(armed)
}

const CRON_LIMITS: [(i128, i128); 5] = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)];

/// One cron field as the Python ranges `range(start, stop, step)` it is the union of.
struct Field(Vec<(i128, i128, i128)>);

fn range_len(start: i128, stop: i128, step: i128) -> i128 {
    if step > 0 && start < stop {
        (stop - start + step - 1) / step
    } else if step < 0 && start > stop {
        (start - stop - step - 1) / -step
    } else {
        0
    }
}

impl Field {
    fn has(&self, x: i128) -> bool {
        self.0.iter().any(|&(start, stop, step)| {
            let k = (x - start) / step;
            (x - start) % step == 0 && k >= 0 && k < range_len(start, stop, step)
        })
    }

    /// Whether some value `d` of the field has `d % 7 == x`.
    fn has_mod7(&self, x: i128) -> bool {
        self.0.iter().any(|&(start, stop, step)| {
            (0..range_len(start, stop, step).min(7)).any(|k| (start + k * step).rem_euclid(7) == x)
        })
    }
}

/// The values one cron field allows, or None when it cannot be read.
fn cron_field(text: &str, low: i128, high: i128) -> Option<Field> {
    let mut out = Vec::new();
    for part in text.split(',') {
        let (body, step) = match part.split_once('/') {
            Some((b, s)) => (b, Some(s)),
            None => (part, None),
        };
        let (start, end) = if body == "*" {
            (low, high)
        } else if let Some((a, b)) = body.split_once('-') {
            (py::parse_int(a)?, py::parse_int(b)?)
        } else {
            let v = py::parse_int(body)?;
            (v, v)
        };
        let step = match step {
            Some(s) if !s.is_empty() => py::parse_int(s)?,
            _ => 1,
        };
        if step == 0 {
            return None;
        }
        out.push((start, end + 1, step));
    }
    Some(Field(out))
}

/// True when the 5-field cron `expr` (local time) matched a minute after `started` and at least a minute before
/// `now`, or `now` is a week past `started` (the harness expires crons then); False when it cannot be read.
pub fn cron_fired(expr: &str, started: f64, now: f64) -> bool {
    let fields = py::py_split_ws(expr);
    if fields.len() != 5 {
        return false;
    }
    let mut parsed = Vec::new();
    for (f, (low, high)) in fields.iter().zip(CRON_LIMITS) {
        match cron_field(f, low, high) {
            Some(field) => parsed.push(field),
            None => return false,
        }
    }
    if now - started > 7.0 * 86400.0 {
        return true;
    }
    let (minute, hour, dom, month, dow) =
        (&parsed[0], &parsed[1], &parsed[2], &parsed[3], &parsed[4]);
    let either = fields[2] != "*" && fields[4] != "*";
    let mut t = ((started as i64).div_euclid(60) + 1) * 60;
    while (t + 60) as f64 <= now {
        let tm = py::localtime(t as f64);
        let in_dom = dom.has(i128::from(tm.mday));
        let in_dow = dow.has_mod7(i128::from((tm.wday + 1) % 7));
        let day_ok = if either {
            in_dom || in_dow
        } else {
            in_dom && in_dow
        };
        if minute.has(i128::from(tm.min))
            && hour.has(i128::from(tm.hour))
            && month.has(i128::from(tm.mon))
            && day_ok
        {
            return true;
        }
        t += 60;
    }
    false
}

// ---------------------------------------------------------------------------------------------------------------
// end-of-run cleanup

py_re!(
    END_CLEAN_CALL,
    r#"rule-checks\.sh["\']?\s+end-clean\b[^\n]*--fix"#
);

py_re!(
    PRUNE_CALL,
    r#"rule-checks\.sh["\']?\s+(?:prune-archives\s+(?![^\n;&|]*--dry-run)\S|end-clean\b[^\n]*--fix)"#
);

/// The leader's 🏁 reports (false) and the tool calls `hit` accepts (true), in transcript order; only lines holding
/// a hint are read for calls, each with its time. None when the transcript cannot be read.
pub fn report_events(
    transcript: &str,
    hints: &[&str],
    mut hit: impl FnMut(&Map<String, Value>, Option<i64>) -> R<bool>,
) -> R<Option<Vec<bool>>> {
    let Ok(text) = py::read_text_ignore(transcript) else {
        return Ok(None);
    };
    let mut events = Vec::new();
    for line in text.split_inclusive('\n') {
        if !line.contains("\"assistant\"")
            || !(hints.iter().any(|h| line.contains(h)) || line.contains('🏁') || line.contains("\\ud83c\\udfc1"))
        {
            continue;
        }
        let Ok(entry) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        if !py::is_str(py::get(&entry, "type")?, "assistant")
            || py::truthy(py::get(&entry, "isSidechain")?)
        {
            continue;
        }
        let at = py::ts(&py::str_of_or_empty(py::get(&entry, "timestamp")?));
        let message = py::or_dict(py::get(&entry, "message")?);
        for block in py::iter_items(py::get(message, "content")?)? {
            let Value::Object(b) = block else { continue };
            if py::is_str(b.get("type"), "text")
                && py::py_lstrip(&py::str_of_or_empty(b.get("text"))).starts_with('🏁')
            {
                events.push(false);
            } else if py::is_str(b.get("type"), "tool_use") && hit(b, at)? {
                events.push(true);
            }
        }
    }
    Ok(Some(events))
}

/// Whether a call was made after the previous 🏁 report (the one being sent now is not counted as previous).
pub fn since_final(events: Option<Vec<bool>>) -> bool {
    let Some(mut events) = events else {
        return true;
    };
    if events.last() == Some(&false) {
        events.pop();
    }
    let from = events.iter().rposition(|e| !e).map_or(0, |i| i + 1);
    events[from..].contains(&true)
}

/// `path` as both sides of a comparison write it: Git Bash prints `/c/x` or `C:/x` for Windows' `C:\x`.
fn plain_path(path: &str) -> String {
    if !cfg!(windows) {
        return path.to_string();
    }
    let p = path.replace('\\', "/").to_lowercase();
    let p = p.strip_prefix("//?/").unwrap_or(&p);
    match p.as_bytes() {
        [b'/', drive, b'/', ..] => format!("{}:{}", *drive as char, &p[2..]),
        _ => p.to_string(),
    }
}

/// Whether a printed line names `folder` right after `marker`.
fn names_after(text: &str, marker: &str, folder: &str) -> bool {
    let real = std::fs::canonicalize(folder).ok().and_then(|p| p.to_str().map(str::to_string));
    let folders = [Some(folder.to_string()), real];
    text.lines().filter_map(|l| l.split_once(marker)).any(|(_, rest)| {
        let rest = plain_path(rest.trim_end());
        folders.iter().flatten().any(|f| {
            rest.strip_prefix(&plain_path(f)).is_some_and(|more| more.is_empty() || more.starts_with(": "))
        })
    })
}

/// What a tool result says, with the output file it names in place of the output (a long one, a background run).
fn result_text(block: &Value) -> String {
    let mut text = match block.get("content") {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Array(parts)) => parts
            .iter()
            .filter_map(|p| p.get("text").and_then(Value::as_str))
            .collect::<Vec<_>>()
            .join("\n"),
        _ => String::new(),
    };
    let named = ["output saved to: ", "being written to: "]
        .iter()
        .find_map(|m| text.split_once(m))
        .map(|(_, rest)| rest.lines().next().unwrap_or(""));
    if let Some(named) = named {
        let file = named.find(".output").map_or(named, |at| &named[..at + 7]);
        let output = py::read_text_ignore(file.trim()).unwrap_or_default();
        text.push('\n');
        text.push_str(&output);
    }
    text
}

/// Those of the calls `ids` that are over without a result `ran` accepts. A call whose result the transcript does not
/// hold yet is not among them.
fn failed_calls(transcript: &str, ids: &[String], ran: impl Fn(&str) -> bool) -> std::collections::HashSet<String> {
    let mut failed = std::collections::HashSet::new();
    let text = if ids.is_empty() { String::new() } else { py::read_text_ignore(transcript).unwrap_or_default() };
    for line in text.lines().filter(|l| l.contains("\"tool_result\"")) {
        if !ids.iter().any(|id| !id.is_empty() && line.contains(id.as_str())) {
            continue;
        }
        let entry: Value = serde_json::from_str(line).unwrap_or_default();
        let blocks = entry.pointer("/message/content").and_then(Value::as_array);
        for block in blocks.into_iter().flatten() {
            let id = py::str_of_or_empty(block.get("tool_use_id"));
            if ids.contains(&id) && !ran(&result_text(block)) {
                failed.insert(id);
            }
        }
    }
    failed
}

const END_CLEAN_RAN: &str = "COST-22 end-clean --fix ran for ";
const PRUNE_RAN: &str = "COST-22 prune-archives: ";

/// True when `rule-checks.sh end-clean … --fix` ran on the project `root` after the previous 🏁 report.
pub fn end_clean_ran(transcript: &str, root: &str) -> R<bool> {
    let mut ids = Vec::new();
    let events = report_events(transcript, &["end-clean"], |b, _| {
        let input = py::or_dict(b.get("input"));
        let hit = py::is_str(b.get("name"), "Bash")
            && END_CLEAN_CALL.is_match(&py::str_of_or_empty(py::get(input, "command")?))?;
        if hit {
            ids.push(py::str_of_or_empty(b.get("id")));
        }
        Ok(hit)
    })?;
    let failed = failed_calls(transcript, &ids, |text| names_after(text, END_CLEAN_RAN, root));
    let mut ids = ids.into_iter();
    let ran = |call: &bool| !call || !failed.contains(&ids.next().unwrap_or_default());
    Ok(since_final(events.map(|e| e.into_iter().filter(ran).collect())))
}

py_re!(ARCHIVE_STAMP, r"workspace_([0-9]{8}-[0-9]{4})");

/// Local time in the form an archive's name carries.
pub fn stamp(t: f64) -> String {
    let tm = py::localtime(t);
    format!("{:04}{:02}{:02}-{:02}{:02}", tm.year, tm.mon, tm.mday, tm.hour, tm.min)
}

/// Seconds after its last change in which prune-archives leaves an archive alone (rule-checks.sh reads the same name).
pub fn archive_settle() -> f64 {
    let minutes = std::env::var("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN").ok().and_then(|v| v.parse::<u32>().ok());
    f64::from(minutes.unwrap_or(5)) * 60.0
}

/// The first of `archives` (ARCHIVE_STAMP names, each with the time the folder itself last changed) that waits for a
/// `prune-archives` or `end-clean --fix` run on the project `root`. A run while it settles left it alone, so one after
/// that counts, and none made before the time in its name, unless that is still ahead of the clock.
pub fn unpruned<'a>(
    transcript: &str,
    root: &str,
    archives: &'a [(String, f64)],
    settle: f64,
) -> R<Option<&'a String>> {
    let mut calls: Vec<(String, Option<i64>)> = Vec::new();
    let read = report_events(transcript, &["rule-checks.sh"], |b, at| {
        let command = py::str_of_or_empty(py::get(py::or_dict(b.get("input")), "command")?);
        if py::is_str(b.get("name"), "Bash") && PRUNE_CALL.is_match(&command)? {
            calls.push((py::str_of_or_empty(b.get("id")), at));
        }
        Ok(false)
    })?;
    if read.is_none() {
        return Ok(None);
    }
    let ids: Vec<String> = calls.iter().map(|c| c.0.clone()).collect();
    let state = py::join(root, ".ai-dev-team");
    let failed = failed_calls(transcript, &ids, |text| {
        names_after(text, PRUNE_RAN, &state) || names_after(text, END_CLEAN_RAN, root)
    });
    let now = py::now();
    let waits = |(archive, changed): &&(String, f64)| {
        let made = archive.strip_prefix("workspace_").unwrap_or("");
        let after = |at: i64| {
            at as f64 + 1.0 >= changed + settle && (*made > *stamp(now) || *stamp(at as f64) >= *made)
        };
        now >= changed + settle && !calls.iter().any(|(id, at)| !failed.contains(id) && at.map_or(true, after))
    };
    Ok(archives.iter().find(waits).map(|a| &a.0))
}

/// What the user typed in the session, prompts sent while agents ran and answers to questions included, lower-case
/// words only. None when the transcript cannot be read. Limit: words typed before a `/clear` or in another session stand in
/// another transcript and are not seen.
pub fn user_messages(transcript: &str) -> Option<String> {
    let text = py::read_text_ignore(transcript).ok()?;
    let mut out = String::new();
    let mut add = |s: &str| {
        // an agent's report arrives as a prompt too
        if !s.trim_start().starts_with("<task-notification") {
            out.push_str(&plain_words(s).join(" "));
            out.push_str(" \n ");
        }
    };
    for line in text.split_inclusive('\n') {
        if !line.contains("\"user\"") && !line.contains("queued_command") {
            continue;
        }
        let Ok(entry) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        let flag = |k: &str| py::truthy(entry.get(k));
        if flag("isMeta") || flag("isSidechain") {
            continue;
        }
        let queued = entry.get("attachment").filter(|a| py::is_str(a.get("type"), "queued_command"));
        let content = match queued {
            Some(a) => a.get("prompt"),
            None if py::is_str(entry.get("type"), "user") => entry.get("message").and_then(|m| m.get("content")),
            None => None,
        };
        match content {
            Some(Value::String(s)) => add(s),
            Some(Value::Array(blocks)) => {
                for b in blocks {
                    let answer = b.get("content").map(Value::to_string).unwrap_or_default();
                    if let Some(s) = b.get("text").and_then(Value::as_str) {
                        add(s);
                    } else if ["questions have been answered", "answered your questions"].iter().any(|s| answer.contains(s)) {
                        add(&answer);
                    }
                }
            }
            _ => {}
        }
    }
    Some(out)
}

pub fn plain_words(text: &str) -> Vec<String> {
    text.split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty())
        .map(str::to_lowercase)
        .collect()
}

// ---------------------------------------------------------------------------------------------------------------
// leader hand-off

pub const HANDOFF_REASON: &str = concat!(
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~250k, and no agent runs, ",
    "so this is the point for a hand-off before the automatic summary near ~365k drops the rules. Update the board ",
    "and write its `resume:` note (dev-team `references/hand-off.md` §1; built or in-review tasks that need a new agent ",
    "first), then "
);
pub const HANDOFF_PLAIN: &str = concat!(
    "end the turn telling the user, in their language, to type `/clear` and then `/ai-dev-team:on continue`. If the work cannot stop here, say why in one line and go ",
    "on. This reminder comes once per session."
);
pub const HANDOFF_LAUNCHER: &str = concat!(
    "end the turn with a message that opens with `🔄` (one line: the hand-off and the next step): the launcher then ",
    "starts a fresh session that resumes from the board with `/ai-dev-team:on continue`, hang-up mode included. ",
    "If the work cannot stop here, say why in one line and go on. This reminder comes once per session."
);

fn leader_context_marker(data: &Data) -> R<String> {
    Ok(py::join(
        &py::gettempdir()?,
        &format!("{CONTEXT_PREFIX}{}-leader", session(data)),
    ))
}

/// Whether the once-per-session Stop reminder to hand off was given.
pub fn handoff_reminded(data: &Data) -> R<bool> {
    Ok(py::exists(&leader_context_marker(data)?))
}

fn hangup_blocks_handoff(data: &Data) -> bool {
    launcher_switch().is_none() && hangup_state(data).is_some()
}

/// Stop, no agent running: a leader past CONTEXT_LIMIT is sent back once to hand off (Phase 0 step 7). Without
/// the launcher, never while the user is away in hang-up mode, who cannot type /clear. Returns True when sent back.
pub fn handoff_nudge(data: &Data, transcript: &str, out: &mut Out) -> R<bool> {
    if hangup_blocks_handoff(data) {
        return Ok(false);
    }
    let marker = leader_context_marker(data)?;
    if py::exists(&marker) {
        return Ok(false);
    }
    let size = transcript_context(transcript)?;
    if size < CONTEXT_LIMIT {
        return Ok(false);
    }
    if py::write_text(&marker, "").is_err() {
        return Ok(false);
    }
    let tail = if launcher_switch().is_some() {
        HANDOFF_LAUNCHER
    } else {
        HANDOFF_PLAIN
    };
    let reason = format!(
        "{}{}",
        HANDOFF_REASON.replace("{k}", &(size.div_euclid(1000)).to_string()),
        tail
    );
    out.block(&reason);
    Ok(true)
}

/// What a leader that may start nothing new does first.
pub const RESUME_AGENTS: &str = concat!(
    "SendMessage is not refused, so resume the agent it already has: its developer for the fix round, its reviewer or ",
    "qc for the verdict, its prepared qc for `QC T<id>`. Not one that is itself past ~250k tokens or returned ",
    "`HANDOVER` (COST-16; sizes: `\"{bin}/rule-checks.sh\" agent-context \"{root}\" 1440`)."
);
pub const DRAIN_REASON: &str = concat!(
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~320k, so the run drains ",
    "for a hand-off: no new agent is spawned. First, a task that is built or in review goes on now where an agent for ",
    "it exists: {resume} Work of such a task that truly needs a new agent goes first in the board's `resume:` ",
    "note (dev-team `references/hand-off.md` §1), a new task after it. Record the ",
    "running agents' results on the board; once none runs, the turn end brings the hand-off."
);

/// A leader past DRAIN_LIMIT spawns no new agent, so the running ones drain and the hand-off can come. Not when
/// no hand-off can follow (hang-up without the launcher), nor once the Stop reminder was
/// given (the leader then said why the work goes on). Returns the size in k, or None.
pub fn drain_denied(data: &Data) -> R<Option<i128>> {
    if hangup_blocks_handoff(data) {
        return Ok(None);
    }
    if handoff_reminded(data)? {
        return Ok(None);
    }
    let size = transcript_context(&py::str_of_or_empty(data.get("transcript_path")))?;
    Ok(if size >= DRAIN_LIMIT {
        Some(size.div_euclid(1000))
    } else {
        None
    })
}

pub const HANDOFF_WAIT: &str = concat!(
    "ai-dev-team leader guard (dev-team Phase 0 step 7): the 🔄 hand-off did not start a fresh session, because ",
    "these agents still run: {names}. Wait for them (spawn nothing new) and record their results on the board, or ",
    "stop one that no longer matters with TaskStop; then end with the 🔄 message again."
);

/// Stop in a launcher session: a leader message opening with 🔄, with no agent running, asks the launcher for a
/// fresh session (mode `clear`) that resumes the run from the board; with agents still running, the turn goes back
/// naming them. Returns True when the Stop is handled (request written or turn sent back).
pub fn launcher_handoff(data: &Data, out: &mut Out) -> R<bool> {
    let Some(switch) = launcher_switch() else {
        return Ok(false);
    };
    let transcript = py::str_or(data.get("transcript_path"), "")?;
    let s = session(data);
    if !transcript.ends_with(".jsonl") || !valid_session_id(&s)? {
        return Ok(false);
    }
    let text = final_text(data, transcript)?;
    if !py::py_lstrip(&text).starts_with('🔄') || !leading_run(data, true)? {
        return Ok(false);
    }
    let running = running_work(data, transcript)?;
    if !running.is_empty() {
        // the leader believes it handed off; say why no fresh session comes
        out.block(&HANDOFF_WAIT.replace("{names}", &join_names(&running, usize::MAX)?));
        return Ok(true);
    }
    let account = std::env::var("AI_DEV_TEAM_ACCOUNT")
        .ok()
        .filter(|a| !a.is_empty())
        .unwrap_or_else(|| "default".into());
    let request = py::obj(vec![
        ("account", account.into()),
        ("session", s.into()),
        ("prompt", "/ai-dev-team:on continue".into()),
        ("mode", "clear".into()),
    ]);
    Ok(py::write_text(&switch, &py::dumps(&request)).is_ok())
}

/// `open(path).read()` of a small text file where only an OSError counts as "no file".
pub fn read_optional(path: &str) -> R<Option<String>> {
    match py::read_text(path) {
        Ok(text) => Ok(Some(text)),
        Err(ReadError::Os) => Ok(None),
        Err(ReadError::Decode) => Err(Fail),
    }
}

/// Group 1 of `pattern.match(text)`, for the callers that only need it.
pub fn first_group(caps: &fancy_regex::Captures) -> String {
    group(caps, 1).to_string()
}
