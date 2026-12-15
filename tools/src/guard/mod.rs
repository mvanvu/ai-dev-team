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
//! the session runs (BASE-50). An edit that adds a comment line telling history (previously, fixed, now uses, task or
//! round IDs) to a code file is denied (BASE-6), as is one that adds a fixed wait, focused test or forced action to
//! an e2e spec (E2E-7). A leader note line in the board or decisions whose leading time is ahead of the clock is
//! denied (note times come from `date`). Agents may not add a third browser script to a task's `qa-artifacts/`
//! folder within 90 minutes. A developer spawn for a task whose notes file exists must name it, so the task resumes
//! where it stopped. A team agent whose context passed ~250k tokens has its next call refused once, so it writes its
//! notes and hands over (COST-16); a leader past ~250k with no agent running has one turn end sent back, to hand
//! off, and past ~320k spawns no new agent so the running ones drain (dev-team Phase 0 step 7): in a launcher
//! session its `🔄` message makes the guard ask the launcher for a fresh session, and the hang-up state moves along.
//! Its Stop check refuses the end of a leader turn while agents run with no checkpoint armed, a final report (`🏁`)
//! sent without the end-of-run `rule-checks.sh end-clean --fix` since the previous one (COST-22), and a final report
//! (`🏁`) while this project's team Chrome still runs (COST-5). Any error lets the call through.
//!
//! Team sessions only: repositories without a team workspace, and every session that is not a team session, are
//! left alone - nothing is denied and no note is added. A team session is the leader that loaded the dev-team skill
//! (a Skill call, not the skill listing) or the agents it spawned (same session).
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

pub mod py;
pub mod pyre;
pub mod rules;
pub mod session;
pub mod shell;
pub mod shlex;

use py::{Fail, R};
use serde_json::Value;
use std::io::Read;

pub use rules::*;
pub use session::*;

/// What the hook prints: each entry is one `print(json.dumps(...))` line.
#[derive(Default, Debug)]
pub struct Out {
    pub lines: Vec<String>,
}

impl Out {
    pub fn emit(&mut self, value: &Value) {
        self.lines.push(py::dumps(value));
    }

    pub fn block(&mut self, reason: &str) {
        self.emit(&py::obj(vec![("decision", "block".into()), ("reason", reason.into())]));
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
/// internal error lets the call through.
pub fn run(_args: &[String]) -> i32 {
    let mut input = Vec::new();
    if std::io::stdin().read_to_end(&mut input).is_err() {
        return 0;
    }
    let mut out = Out::default();
    let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let _ = handle_bytes(&input, &mut out);
    }));
    print!("{}", out.text());
    0
}

/// Runs the hook on one raw event; the output is in `out` even when a later step failed.
pub fn handle_bytes(input: &[u8], out: &mut Out) -> R<()> {
    let text = std::str::from_utf8(input).map_err(|_| Fail)?;
    let text = if text.contains('\r') { text.replace("\r\n", "\n").replace('\r', "\n") } else { text.to_string() };
    let data: Value = serde_json::from_str(&text).map_err(|_| Fail)?;
    let Value::Object(data) = data else { return Ok(()) };
    handle(&data, out)
}

/// Runs the hook on one event as a string, returning what it prints (for the tests).
pub fn hook_output(event: &str) -> String {
    let mut out = Out::default();
    let _ = handle_bytes(event.as_bytes(), &mut out);
    out.text()
}
