//! Leader guard for the ai-dev-team plugin (PreToolUse).
//!
//! During a dev-team run the main session is the leader: it plans, briefs and talks to the user, while agents
//! change the project's files. This hook denies a leader tool call that would change a project file (or a file in
//! another git repository) outside `.ai-dev-team/` and `.claude/`, or stage a whole folder, or `cd` outside a
//! subshell. Agent calls (the input carries `agent_id`) may edit files, but commands that discard or move other
//! people's work on the shared tree, kill processes by name or detach a process from the harness are denied for
//! everyone, a leader spawn of a team agent without an explicit `model` is denied, as are shell writes into the team
//! files that still expand a backtick. Agents may not write project files through inline node / python scripts or
//! run `sed -i` over several files (COST-8). A qc agent may not write project files while a reviewer or developer of
//! the session runs (BASE-50). An edit that adds to a code file a comment telling history (what changed, or which task
//! or round did it), a block over 3 lines or one opening with the name it documents is denied (BASE-6), as is one
//! that adds a fixed wait, focused test or forced action to an e2e spec (E2E-7). A leader note line in the board or
//! decisions whose leading time is ahead of the clock is denied (note times come from `date`).
//! Agents may not add a third browser script to a task's `qa-artifacts/` folder within 90 minutes, nor write a script
//! outside the project's own files, or run one inline with node, that opens a tab in the team Chrome's profile
//! without openTab (COST-5). A developer spawn for a task whose notes file exists must name it, so the task resumes
//! where it stopped. A team agent whose context passed ~250k tokens has its next call refused once, so it writes its
//! notes and hands over, or in a Workflow run returns what it has (COST-16); a leader past ~250k with no agent and no
//! Workflow run left has one turn end sent back, to hand off, and past ~320k spawns no new agent so the running ones
//! drain (dev-team Phase 0 step 7); under the launcher it starts no new Workflow run and no developer for a board
//! task without notes from ~250k on, until that reminder. In a launcher session its `🔄` message makes the guard ask
//! the launcher for a fresh session, and the hang-up state moves along. Its Stop check refuses the end of a leader
//! turn while agents run with no checkpoint armed, once per task one while a developer builds a board task no qc was
//! spawned for (Phase 4 step 1, COST-19), a final report (`🏁`) sent without the end-of-run `rule-checks.sh end-clean
//! --fix` since the previous one (COST-22), one sent with every board row finished and `memory/history.md` not
//! written since the previous one, with rows left whose status does not read as finished or open, or with a second
//! board left that it does not name (COST-22), and a final report (`🏁`) while this project's team Chrome still runs
//! (COST-5); each of these checks sends a report back at most three times, whatever its wording, and one sent back
//! for the hand-off is not asked for its clean-up and digest again unless team work follows. A leader spawns no team
//! agent and starts no new Workflow run while an archive stands that no `prune-archives` or `end-clean --fix` run of
//! the session on this project followed, or while an unfinished close or a second board nothing else uses is left,
//! and nobody creates a second board file beside `02_tasks.md` or sets a test switch of the clean-up (COST-22). An
//! `rm` whose path is not known before the command runs, which Claude Code can stop with a prompt, is denied
//! (BASE-13). Any error lets the call through.
//!
//! Team sessions only, but for the accounts, memory and hang-up rules below: repositories without a team workspace,
//! and every session that is not a team session, are left alone - nothing is denied and no note is added. A team
//! session is the leader that loaded the dev-team skill (a Skill call, not the skill listing) or the agents it spawned
//! (same session).
//!
//! Team switch (UserPromptSubmit): a typed `/ai-dev-team:on` makes the session a team session, a typed
//! `/ai-dev-team:off` ends that until the next `on`: while off the leader rules, the watchdog check and the hotfix
//! marker no longer apply, and the dev-team skill and team agents are refused. Until the user types either, the
//! switch follows how the session was started: the `ai-dev-team` launcher (`AI_DEV_TEAM_LAUNCHER=1`) turns it on at
//! the first prompt, as if `on` were typed; a plain `claude` session counts as off. Accounts: no tool call of any
//! session may touch the launcher's account folder (`~/.local/state/ai-dev-team/accounts`, logins included); only
//! `scripts/ai-dev-team` and `hooks/accounts.tsx` do. An account's `plugins` and `projects` entries are links to the
//! shared Claude folder (plugin scripts, memory) and stay open, in a call with no `..` and no `dirname`.
//!
//! Memory (every session, a plain `claude` one and hang-up mode included): it is kept in the project's
//! `.ai-dev-team/memory/`. A write to a memory folder outside the project (`<Claude folder>/projects/<slug>/memory`)
//! or to `.claude/memory/` is denied with the path to use instead, and an edit of a Markdown file in the right folder
//! is allowed without a prompt. Reading and moving out stay open. An inline script that writes files and names a wrong
//! memory path, or runs in one, counts as a write; a path a script computes, and a subagent's own `agent-memory`
//! folder, are not seen. `leader_guard: off` lifts the rule.
//!
//! Hotfix (UserPromptSubmit): a user prompt naming a hotfix writes a per-session marker; while it stands the leader
//! may change project files directly and the Stop watchdog check is skipped. Only the user's prompt sets it (no tool
//! call may touch the marker); `hotfix off` / `hotfix done` / `end hotfix`, a typed `/ai-dev-team:on`, or 6 hours
//! without a hotfix prompt end it.
//!
//! Hang-up mode (UserPromptSubmit, Stop, PermissionRequest, PreToolUse): the user's typed `/hangs-up` starts a
//! hand-off for the session, the leader's message opening with `✅` turns the mode on, and only a typed `/iam-back`
//! ends it. While on, it applies to the session whether or not a run is open: AskUserQuestion and plan-mode dialogs
//! are denied, a turn that ends with a question or idle is sent back once, a `🏁` report that leaves in-project work
//! for the user to pick is sent back up to three times, and permission prompts are answered — project scope allowed,
//! outward steps refused with a hold note. No tool call may touch the state file. The user sees the state as a label
//! at the right of the prompt footer, drawn by the hooks module (`register.tsx` → `hang-up-mode.tsx`) from the same
//! state file.
//!
//! Turned off for one machine by the user with `leader_guard: off` in `.ai-dev-team/local.md`.
//!
//! Outputs, state files and the cases where a malformed input lets the call through follow Python's string, path,
//! `re` and `json` rules, which the hooks module and the launcher rely on too; `py` and `pyre` provide them.

pub mod notes;
pub mod py;
pub mod pyre;
pub mod rules;
pub mod session;
pub mod shell;
pub mod shlex;
pub mod tabs;

use py::{Fail, R};
use serde_json::Value;
use std::io::{Read, Write};

pub use rules::*;
pub use session::*;

/// What the hook prints: each entry is one `print(json.dumps(...))` line.
#[derive(Default, Debug)]
pub struct Out {
    pub lines: Vec<String>,
    /// Print each line to stdout as it is emitted (the hook run), not only keep it.
    pub live: bool,
}

impl Out {
    pub fn emit(&mut self, value: &Value) {
        let line = py::dumps(value);
        if self.live {
            let mut stdout = std::io::stdout().lock();
            let _ = writeln!(stdout, "{line}");
            let _ = stdout.flush();
        }
        self.lines.push(line);
    }

    pub fn block(&mut self, reason: &str) {
        self.emit(&py::obj(vec![
            ("decision", "block".into()),
            ("reason", reason.into()),
        ]));
    }

    pub fn deny(&mut self, reason: &str) {
        self.emit(&py::obj(vec![(
            "hookSpecificOutput",
            py::obj(vec![
                ("hookEventName", "PreToolUse".into()),
                ("permissionDecision", "deny".into()),
                ("permissionDecisionReason", reason.into()),
            ]),
        )]));
    }

    pub fn text(&self) -> String {
        self.lines.iter().map(|l| format!("{l}\n")).collect()
    }
}

/// The hook entry point: reads the event from stdin and prints the decision, if any. Exit code 0 always; any
/// internal error lets the call through. Release builds abort on a panic, so nothing can catch one: each decision is
/// printed as soon as it is made, and the panic hook (which still runs before the abort) exits 0.
pub fn run(_args: &[String]) -> i32 {
    std::panic::set_hook(Box::new(|_| std::process::exit(0)));
    let mut input = Vec::new();
    if std::io::stdin().read_to_end(&mut input).is_err() {
        return 0;
    }
    let mut out = Out {
        live: true,
        ..Out::default()
    };
    let _ = handle_bytes(&input, &mut out);
    0
}

/// Runs the hook on one raw event; the output is in `out` even when a later step failed.
pub fn handle_bytes(input: &[u8], out: &mut Out) -> R<()> {
    let text = std::str::from_utf8(input).map_err(|_| Fail)?;
    let text = if text.contains('\r') {
        text.replace("\r\n", "\n").replace('\r', "\n")
    } else {
        text.to_string()
    };
    let data: Value = serde_json::from_str(&text).map_err(|_| Fail)?;
    let Value::Object(mut data) = data else {
        return Ok(());
    };
    to_slashes(&mut data, py::STYLE);
    handle(&data, out)
}

/// Turns the event's path fields to forward slashes in the Windows style, so the guard's path rules see one form.
pub fn to_slashes(data: &mut serde_json::Map<String, Value>, style: py::Style) {
    if style == py::Style::Posix {
        return;
    }
    let fix = |v: &mut Value| {
        if let Value::String(s) = v {
            *s = py::to_slashes(s, style);
        }
    };
    for key in ["cwd", "transcript_path", "agent_transcript_path"] {
        if let Some(v) = data.get_mut(key) {
            fix(v);
        }
    }
    if let Some(Value::Object(ti)) = data.get_mut("tool_input") {
        for key in ["file_path", "notebook_path", "path"] {
            if let Some(v) = ti.get_mut(key) {
                fix(v);
            }
        }
    }
}

/// Runs the hook on one event as a string, returning what it prints (for the tests).
pub fn hook_output(event: &str) -> String {
    let mut out = Out::default();
    let _ = handle_bytes(event.as_bytes(), &mut out);
    out.text()
}

/// Every fixed pattern of the guard, by name, for the test that all of them compile.
pub fn patterns() -> Vec<(&'static str, &'static pyre::Re)> {
    vec![
        ("DATA_HEREDOC", &shell::DATA_HEREDOC),
        ("PLAIN_HEREDOC", &shell::PLAIN_HEREDOC),
        ("ANY_HEREDOC", &shell::ANY_HEREDOC),
        ("SUBST_HEREDOC", &shell::SUBST_HEREDOC),
        ("LOOKUP_ARGS", &shell::LOOKUP_ARGS),
        ("FOR_LIST", &shell::FOR_LIST),
        ("PY_RUNS", &shell::PY_RUNS),
        ("PY_STRING", &shell::PY_STRING),
        ("RUNS_TEXT", &shell::RUNS_TEXT),
        ("COMMAND_SPLIT", &shell::COMMAND_SPLIT),
        ("ASSIGN_WORD", &shell::ASSIGN_WORD),
        ("SHELL_WORD", &shell::SHELL_WORD),
        ("LINE_CONT", &shell::LINE_CONT),
        ("DESCRIPTOR", &shell::DESCRIPTOR),
        ("REMOTE", &shell::REMOTE),
        ("HAS_SPACE", &shell::HAS_SPACE),
        ("ENV_ASSIGN", &shell::ENV_ASSIGN),
        ("NODE_EVAL", &shell::NODE_EVAL),
        ("NODE_WRITES", &shell::NODE_WRITES),
        ("PY_INLINE", &shell::PY_INLINE),
        ("PY_OPEN_WRITE", &shell::PY_OPEN_WRITE),
        ("PY_METHOD_WRITE", &shell::PY_METHOD_WRITE),
        ("PY_METHOD_OPEN", &shell::PY_METHOD_OPEN),
        ("PY_ANY_METHOD_WRITE", &shell::PY_ANY_METHOD_WRITE),
        ("SCRATCH_PATH", &shell::SCRATCH_PATH),
        ("SED_FANOUT", &shell::SED_FANOUT),
        ("IDENT", &shell::IDENT),
        ("SED_WORD", &shell::SED_WORD),
        ("SIMPLE_SUBST", &shell::SIMPLE_SUBST),
        ("GLOB_CHARS", &shell::GLOB_CHARS),
        ("TEAM_ON", &session::TEAM_ON),
        ("TEAM_OFF", &session::TEAM_OFF),
        ("LOAD_COMMAND", &session::LOAD_COMMAND),
        ("HOTFIX_ON", &session::HOTFIX_ON),
        ("HOTFIX_OFF", &session::HOTFIX_OFF),
        ("DEV_TEAM_PROMPT", &session::DEV_TEAM_PROMPT),
        ("HANGUP_ON", &session::HANGUP_ON),
        ("HANGUP_OFF", &session::HANGUP_OFF),
        ("SESSION_ID", &session::SESSION_ID),
        ("END_CLEAN_CALL", &session::END_CLEAN_CALL),
        ("PRUNE_CALL", &session::PRUNE_CALL),
        ("ARCHIVE_STAMP", &session::ARCHIVE_STAMP),
        ("CLEAN_SWITCH", &rules::CLEAN_SWITCH),
        ("ROLE_NOTE", &notes::ROLE_NOTE),
        ("SAID_BY_USER", &notes::SAID_BY_USER),
        ("USER_HEADING", &notes::USER_HEADING),
        ("GUARDED_VAR", &shell::GUARDED_VAR),
        ("ANY_VAR", &shell::ANY_VAR),
        ("NAMED_VAR", &shell::NAMED_VAR),
        ("OTHER_MODE", &rules::OTHER_MODE),
        ("OTHER_MODE_BRIEF", &rules::OTHER_MODE_BRIEF),
        ("SINGLE_VERIFIER", &rules::SINGLE_VERIFIER),
        ("NO_QC_SLOT", &rules::NO_QC_SLOT),
        ("LIGHT_ROUTE", &rules::LIGHT_ROUTE),
        ("NOT_YET", &rules::NOT_YET),
        ("TASK_SHAPED", &rules::TASK_SHAPED),
        ("QC_SURE", &rules::QC_SURE),
        ("QC_PREPARED", &rules::QC_PREPARED),
        ("SPAWNED", &rules::SPAWNED),
        ("QC_WORD", &rules::QC_WORD),
        ("QC_AT_WORK", &rules::QC_AT_WORK),
        ("QC_LATER", &rules::QC_LATER),
        ("SIGN_OFF", &rules::SIGN_OFF),
        ("MAX_VERIFIERS", &rules::MAX_VERIFIERS),
        ("IN_PLACE", &rules::IN_PLACE),
        ("GIT_WRITES", &rules::GIT_WRITES),
        ("PY_HEREDOC", &rules::PY_HEREDOC),
        ("PY_WRITES", &rules::PY_WRITES),
        ("PY_RETYPE", &rules::PY_RETYPE),
        ("SHARED_TREE", &rules::SHARED_TREE),
        ("WAIT_LOOP", &rules::WAIT_LOOP),
        ("WAIT_SLEEP", &rules::WAIT_SLEEP),
        ("AGENT_GIT", &rules::AGENT_GIT),
        ("FILE_GIT", &rules::FILE_GIT),
        ("TEAM_WRITE", &rules::TEAM_WRITE),
        ("QUOTED_HEREDOC", &rules::QUOTED_HEREDOC),
        ("SINGLE_QUOTED", &rules::SINGLE_QUOTED),
        ("SCRIPT_TARGET", &rules::SCRIPT_TARGET),
        ("CD_INTO", &rules::CD_INTO),
        ("NODE_WORD", &rules::NODE_WORD),
        ("NODE_TEXT", &rules::NODE_TEXT),
        ("SKIPPED", &tabs::SKIPPED),
        ("CONNECTS", &tabs::CONNECTS),
        ("LAUNCHES", &tabs::LAUNCHES),
        ("LIGHTPANDA", &tabs::LIGHTPANDA),
        ("HOLDS", &tabs::HOLDS),
        ("TAKES_FIRST", &tabs::TAKES_FIRST),
        ("ALIAS", &tabs::ALIAS),
        ("ON_NAME", &tabs::ON_NAME),
        ("DIRECT", &tabs::DIRECT),
        ("TEAM_VAR", &rules::TEAM_VAR),
        ("BROWSER_SCRIPT", &rules::BROWSER_SCRIPT),
        ("STAGE_ALL", &rules::STAGE_ALL),
        ("COMMIT_ALL", &rules::COMMIT_ALL),
        ("QUOTED_TEXT", &rules::QUOTED_TEXT),
        ("STAGE_LIST", &rules::STAGE_LIST),
        ("GIT_GLOBAL", &rules::GIT_GLOBAL),
        ("GIT_C_DIR", &rules::GIT_C_DIR),
        ("STAGE_STATUS", &rules::STAGE_STATUS),
        ("GIT_ADD_ARGS", &rules::GIT_ADD_ARGS),
        ("GLOB_ARG", &rules::GLOB_ARG),
        ("ABS_PATH", &rules::ABS_PATH),
        ("GUARD_OFF", &rules::GUARD_OFF),
        ("GITDIR_LINE", &rules::GITDIR_LINE),
        ("ACCOUNTS_PATH", &rules::ACCOUNTS_PATH),
        ("ACCOUNTS_ENV", &rules::ACCOUNTS_ENV),
        ("ACCOUNTS_SHARED", &rules::ACCOUNTS_SHARED),
        ("ACCOUNTS_CLIMB", &rules::ACCOUNTS_CLIMB),
        ("STATE_DIRS", &rules::STATE_DIRS),
        ("MISPLACED_MEMORY", &rules::MISPLACED_MEMORY),
        ("MERGE_STEP", &rules::MERGE_STEP),
        ("LEADER_CD", &rules::LEADER_CD),
        ("SUBSHELL", &rules::SUBSHELL),
        ("LEAD_CD", &rules::LEAD_CD),
        ("HISTORY_COMMENT", &rules::HISTORY_COMMENT),
        ("COMMENT_LINE", &rules::COMMENT_LINE),
        ("E2E_SPEC", &rules::E2E_SPEC),
        ("E2E_LINT", &rules::E2E_LINT),
        ("SPEC_COMMENT", &rules::SPEC_COMMENT),
        ("NOTE_TIME", &rules::NOTE_TIME),
        ("NOTE_WRITE", &rules::NOTE_WRITE),
        ("TASK_WORD", &rules::TASK_WORD),
        ("ASKS_USER", &rules::ASKS_USER),
        ("WAITS_ON_USER", &rules::WAITS_ON_USER),
        ("NEGATED_BEFORE", &rules::NEGATED_BEFORE),
        ("USER_ENTRY", &rules::USER_ENTRY),
        ("SOURCE_TAG", &rules::SOURCE_TAG),
        ("TEAM_NOTE_TARGET", &rules::TEAM_NOTE_TARGET),
        ("HEREDOC_START", &rules::HEREDOC_START),
        ("ECHO_ARG", &rules::ECHO_ARG),
        ("SED_INPLACE", &rules::SED_INPLACE),
        ("SED_REPLACEMENT", &rules::SED_REPLACEMENT),
        ("USER_TAG", &rules::USER_TAG),
        ("USER_QUOTE", &rules::USER_QUOTE),
        ("GUESSED_READING", &rules::GUESSED_READING),
        ("QUOTED_SPAN", &rules::QUOTED_SPAN),
        ("LITERAL_KIND", &rules::LITERAL_KIND),
        ("LEFT_HEADING", &rules::LEFT_HEADING),
        ("LEFT_PHRASE", &rules::LEFT_PHRASE),
        ("LEFT_EXEMPT", &rules::LEFT_EXEMPT),
        ("CLOSING_QUESTION", &rules::CLOSING_QUESTION),
        ("OUTWARD_BASH", &rules::OUTWARD_BASH),
        ("MCP_READ", &rules::MCP_READ),
        ("PERL_EVAL", &rules::PERL_EVAL),
        ("CODE_CHANGES", &rules::CODE_CHANGES),
        ("CODE_HOME", &rules::CODE_HOME),
        ("GIT_DIR_OPTION", &rules::GIT_DIR_OPTION),
        ("FIRST_WORD", &rules::FIRST_WORD),
        ("CODE_PATH", &rules::CODE_PATH),
        ("ASSIGNMENT", &rules::ASSIGNMENT),
        ("MOUNT_SOURCE", &rules::MOUNT_SOURCE),
        ("VAR_REF", &rules::VAR_REF),
    ]
}
