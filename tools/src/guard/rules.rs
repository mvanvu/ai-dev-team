//! The checks themselves and the hook's flow per event.

use super::notes;
use super::py::{self, Fail, R};
use super::pyre::{self, group};
use super::session::*;
use crate::snippets::is_second_board;
use super::shell::{self, NODE_EVAL, PY_INLINE};
use super::tabs;
use super::Out;
use crate::py_re;
use serde_json::Value;

pub const ALLOWED_DIRS: &[&str] = &[".ai-dev-team", ".claude"];

py_re!(
    IN_PLACE,
    r"\bsed\s+(-[a-zA-Z]*\s+)*-i|\bperl\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*i"
);
py_re!(
    GIT_WRITES,
    r"\bgit\s+(checkout\s+--|restore\s+(?!--staged)|stash\b(?!\s+(list|show)\b)|apply\b(?!\s+--(check|stat|numstat|summary)\b))"
);
py_re!(PY_HEREDOC, r"\bpython3?\s+(-[A-Za-z]+\s+)*-\s*<<");
py_re!(PY_WRITES, r#"\.write\(|open\([^)]*['\"][wa]\+?['\"]"#);
py_re!(PY_RETYPE, r"\.replace\(|\bre\.sub\(");
pub const RETYPE_REASON: &str = concat!(
    "ai-dev-team guard (COST-8): a `python3 -` heredoc that re-types old and new text into files is not allowed. ",
    "Use the Edit tool (all changes to one file in one pass), `perl -pi -e` for one substitution across many files, ",
    "or `git apply` with a unified diff; a python script only for real logic, saved as a file under $TEAM_WS."
);
py_re!(
    SHARED_TREE,
    concat!(
        r"(?P<BASE_11>\bgit\s+(checkout\s+(--|-p\b|\S+\s+--|[^-\s]\S*[./])|restore\s+(?!--staged)",
        r"|stash\b(?!\s+(list|show)\b)|clean\b|reset\s+--(hard|keep|merge)\b)",
        r"|\bgit\s+(rebase|pull|merge)\b[^;&|\n]*--autostash)",
        r"|(?P<BASE_15>\bpkill\b|\bkillall\b)",
        r"|(?P<BASE_14>\bnohup\b|(^|[^&|>])&\s*($|;|\n|\))|\bsetsid\b|\bdisown\b)"
    )
);
const SHARED_RULES: &[&str] = &["BASE_11", "BASE_15", "BASE_14"];

fn shared_advice(rule: &str) -> &'static str {
    match rule {
        "BASE-11" => concat!(
            "it can discard or hide other people's work on the shared tree. Copy a file to $TEAM_WS/ and back ",
            "instead of checkout/restore/stash (a branch switch is `git switch`; `git stash list` / `show` are allowed)."
        ),
        "BASE-14" => concat!(
            "it detaches a process from the harness. Run a long command with run_in_background (through ",
            "run-heavy.sh) and end your turn; never nohup, setsid, disown or a trailing &."
        ),
        "BASE-15" => "it stops processes by name or pattern. Stop only your own background task with TaskStop <id>.",
        _ => concat!(
            "only the leader stages and commits, at commit time. After resolving a conflict, report ",
            "`DONE merge: <files>` and the leader stages them."
        ),
    }
}

py_re!(
    WAIT_LOOP,
    r"\b(while|until|for)\b[^;\n]*[;\n]?\s*do\b(?:(?!\bdone\b).)*?\bsleep\b",
    "S"
);
py_re!(
    WAIT_SLEEP,
    concat!(
        r"(?:^|[;&|(\n]|\bthen\b|\bdo\b)\s*sleep\s+(?:0*(?:[3-9]\d|[1-9]\d{2,})(?:\.\d+)?s?",
        r"|\d+(?:\.\d+)?[mhd](?:\d+(?:\.\d+)?[smhd])*|inf(?:inity)?)(?=$|[\s;&|)])"
    ),
    "S"
);
pub const WAIT_REASON: &str = concat!(
    "ai-dev-team guard (BASE-14, COST-3): a loop with `sleep`, or a `sleep` of 30 s or more, that waits on another ",
    "process or a file is not allowed: each poll re-reads the whole context, and a `pgrep -f` loop can match its ",
    "own command line and never end. A script that needs a long sleep is written with the Write tool. ",
    "Run the command itself through ",
    "$TEAM_BIN/run-heavy.sh (it applies a timeout) in the foreground, or with run_in_background and end your turn: ",
    "you are resumed when it finishes; a shorter sleep repeated call after call is the same poll. Send no hand-back ",
    "or report while it runs. The leader waits with one ScheduleWakeup checkpoint."
);
py_re!(
    AGENT_GIT,
    concat!(
        r"\bgit\s+(switch|checkout\b|branch\s+-[dD]|commit|add|rm\b|mv\b|reset\b|restore\b",
        r"|update-index\b|read-tree\b|write-tree\b|commit-tree\b|update-ref\b)"
    )
);
// an agent's file move / delete / add: point to plain mv / rm
py_re!(FILE_GIT, r"git\s+(add|rm|mv)\b");
pub const SHARED_REASON: &str = concat!(
    "ai-dev-team guard ({rule}): denied at `{fragment}` - {advice} Words only searched, listed or stored (a grep ",
    "pattern, `command -v` / `which` names, a `for` list, a note heredoc, a python string) are not matched. After ",
    "this denial stop that step and report it; never reach the same effect with another command such as ",
    "`git update-index` (BASE-34)."
);
py_re!(
    TEAM_WRITE,
    r"(>>?|\btee\b)[^;&|\n]*(\.ai-dev-team|TEAM_WS|TEAM_STATE)|\.ai-dev-team[^;&|\n]*&&[^;|\n]*(>>?|\btee\b)"
);
py_re!(
    QUOTED_HEREDOC,
    r#"<<-?\s*(['\"])(\w+)\1.*?\n\2[ \t]*(\n|$)"#,
    "S"
);
py_re!(SINGLE_QUOTED, r"'[^']*'");
pub const SUBST_REASON: &str = concat!(
    "ai-dev-team guard: this command writes into the team files while the shell still expands a backtick in it, ",
    "so `...` runs as a command and its output (a whole git diff, for example) lands in the board. ",
    "Write board, notes and decisions with the Edit tool, or a heredoc with a quoted delimiter (<<'EOF'); ",
    "put a time from `date` in a variable first: t=$(date +%H:%M); then use \"$t\" outside the quoted text."
);
py_re!(
    SCRIPT_TARGET,
    r"(?:>|\btee\s+(?:-a\s+)?)\s*([^\s;&|<>]+\.(?:mjs|cjs|js|ts|py))\b"
);
py_re!(
    BROWSER_SCRIPT,
    r"playwright|chromium\.launch|webkit\.launch"
);
pub const SCRIPT_REASON: &str = concat!(
    "ai-dev-team guard (COST-13, qa-verification browser-testing P.1): this task folder already has browser scripts ",
    "written in the last 90 minutes. Extend one of them to take a list of flows or states (one browser launch, one ",
    "result line per flow) and run it with arguments, instead of writing a new script and launching a browser per check."
);
py_re!(
    STAGE_ALL,
    concat!(
        r"\bgit\s+add\b[^;&|\n]*?\s(-[a-zA-Z]*[Au][a-zA-Z]*\b|--all\b|--update\b|\.(?=\s|$)",
        r#"|['\"]?:(?:/|\(top\))['\"]?(?=\s|$))"#
    )
);
py_re!(
    COMMIT_ALL,
    r"\bgit\s+commit\b[^;&|\n]*?\s(-[a-zA-Z]*a[a-zA-Z]*\b|--all\b)"
);
py_re!(QUOTED_TEXT, r#"'[^']*'|\"(?:\\.|[^\"\\])*\""#);
py_re!(
    STAGE_LIST,
    r"\bgit\s+add\b[^;&|\n]*--pathspec-from-file|\bxargs\b[^|;&\n]*\bgit\s+add\b"
);
py_re!(
    GIT_GLOBAL,
    r"\bgit((?:\s+(?:-C\s+\S+|-c\s+\S+|--git-dir(?:=|\s+)\S+|--work-tree(?:=|\s+)\S+|--no-pager|-P|--literal-pathspecs))+)(?=\s)"
);
py_re!(GIT_C_DIR, r"-C\s+(\S+)");
py_re!(
    STAGE_STATUS,
    r"\bgit\s+(status|diff\s+--name-only|ls-files)\b.*(\bgit\s+add\s+[^\n]*--pathspec-from-file|\|\s*(xargs\s+)?git\s+add\b)",
    "S"
);
py_re!(GIT_ADD_ARGS, r"\bgit\s+add\s+([^;&|\n]+)");
py_re!(GLOB_ARG, r"[*?]");

fn plugin_root() -> String {
    if let Some(argv0) = std::env::args().next() {
        if let Ok(exe) = py::abspath(&py::to_slashes(&argv0, py::STYLE)) {
            let bin = py::dirname(&py::dirname(&exe));
            if py::basename(&bin) == "bin" {
                return py::dirname(&bin);
            }
        }
    }
    if let Some(root) = py::env_path("CLAUDE_PLUGIN_ROOT") {
        if !root.is_empty() {
            if let Ok(root) = py::abspath(&root) {
                return root;
            }
        }
    }
    std::env::current_exe()
        .ok()
        .and_then(|p| {
            p.to_str().map(|s| {
                let s = py::to_slashes(s, py::STYLE);
                py::dirname(&py::dirname(&py::dirname(&s)))
            })
        })
        .unwrap_or_default()
}

pub fn team_bin() -> String {
    py::join_all(&[&plugin_root(), "skills", "project-profiling", "references"])
}

pub fn reason() -> String {
    format!(
        concat!(
            "ai-dev-team leader guard: during a dev-team run the leader does not change project files ",
            "(dev-team SKILL, first paragraph). Make it a board task for a developer, or a one-line text fix with Edit ",
            "on a .md file. Files under .ai-dev-team/ and .claude/ stay writable. Only the user turns this off ",
            "(`leader_guard: off` in .ai-dev-team/local.md), or allows direct edits for this session by asking for a ",
            "hotfix (a prompt with the word `hotfix`; `hotfix off` ends it) - tell the user, never write the marker yourself. ",
            "Installed plugin: TEAM_BIN={} - use it in every brief; if the board notes hold another TEAM_BIN, ",
            "load the dev-team skill again (Phase 0 step 4) instead of searching the disk."
        ),
        team_bin()
    )
}

/// `template.format(**values)` for the `{name}` and `{name!r}` fields of the reason texts.
fn fill(template: &str, values: &[(&str, &str)]) -> String {
    let mut out = String::new();
    let mut rest = template;
    while let Some(open) = rest.find('{') {
        out.push_str(&rest[..open]);
        let after = &rest[open + 1..];
        let Some(close) = after.find('}') else {
            out.push_str(&rest[open..]);
            return out;
        };
        let field = &after[..close];
        let (name, repr) = match field.strip_suffix("!r") {
            Some(n) => (n, true),
            None => (field, false),
        };
        match values.iter().find(|(k, _)| *k == name) {
            Some((_, v)) if repr => out.push_str(&py::py_repr_str(v)),
            Some((_, v)) => out.push_str(v),
            None => out.push_str(&rest[open..open + close + 2]),
        }
        rest = &after[close + 1..];
    }
    out.push_str(rest);
    out
}

// ---------------------------------------------------------------------------------------------------------------
// input access

fn tool_input(data: &Data) -> &Value {
    py::or_dict(data.get("tool_input"))
}

fn tool_is(data: &Data, name: &str) -> bool {
    py::is_str(data.get("tool_name"), name)
}

fn tool_in(data: &Data, names: &[&str]) -> bool {
    names.iter().any(|n| tool_is(data, n))
}

/// `(data.get('tool_input') or {}).get('command') or ''`
fn command_of(data: &Data) -> R<&str> {
    py::str_or(py::get(tool_input(data), "command")?, "")
}

/// `value_a or value_b` of two keys of a dict.
fn either<'a>(obj: &'a Value, a: &str, b: &str) -> R<Option<&'a Value>> {
    let first = py::get(obj, a)?;
    if py::truthy(first) {
        return Ok(first);
    }
    let second = py::get(obj, b)?;
    Ok(if py::truthy(second) { second } else { None })
}

fn cwd_or<'a>(data: &'a Data, default: &'a str) -> R<&'a str> {
    py::str_or(data.get("cwd"), default)
}

// ---------------------------------------------------------------------------------------------------------------
// the run root and project files

fn find_root(start: &str) -> R<Option<String>> {
    let start = if start.is_empty() {
        py::getcwd()?
    } else {
        start.to_string()
    };
    let mut path = py::abspath(&start)?;
    loop {
        if py::isfile(&py::join_all(&[
            &path,
            ".ai-dev-team",
            "workspace",
            "02_tasks.md",
        ])) {
            return Ok(Some(path));
        }
        let parent = py::dirname(&path);
        if parent == path {
            return Ok(None);
        }
        path = parent;
    }
}

py_re!(ABS_PATH, r#"(?<![\w.])(/[^\s'\"`;&|()<>]+)"#);

/// The run's root from the session directory, else from the paths the call names.
///
/// A session whose start directory was renamed or moved keeps the old path as its directory,
/// so the paths in the call are the only link to the workspace.
pub fn find_run_root(data: &Data) -> R<Option<String>> {
    if let Some(root) = find_root(cwd_or(data, "")?)? {
        return Ok(Some(root));
    }
    let ti = tool_input(data);
    let mut candidates = vec![py::str_or(py::get(ti, "file_path")?, "")?.to_string()];
    candidates.extend(ABS_PATH.findall1(py::str_or(py::get(ti, "command")?, "")?)?);
    for path in candidates {
        if py::isabs(&path) {
            let mut start = path.clone();
            while !start.is_empty() && !py::isdir(&start) {
                start = py::dirname(&start);
            }
            if !start.is_empty() {
                if let Some(root) = find_root(&start)? {
                    return Ok(Some(root));
                }
            }
        }
    }
    Ok(None)
}

py_re!(GUARD_OFF, r"^leader_guard:\s*off\b", "M");

/// The user's `leader_guard: off` switch in local.md.
pub fn guard_off(root: &str) -> R<bool> {
    match read_optional(&py::join_all(&[root, ".ai-dev-team", "local.md"]))? {
        Some(text) => GUARD_OFF.is_match(&text),
        None => Ok(false),
    }
}

pub fn inside(path: &str, root: &str) -> R<bool> {
    let path = py::abspath(path)?;
    Ok(path == root || path.starts_with(&format!("{root}/")))
}

/// The working tree that holds `path` (a `.git` directory or worktree file above it), else None.
pub fn git_toplevel(path: &str) -> Option<String> {
    let mut start = py::dirname(path);
    while !py::isdir(&start) {
        let parent = py::dirname(&start);
        if parent == start {
            return None;
        }
        start = parent;
    }
    loop {
        if py::exists(&py::join(&start, ".git")) {
            return Some(start);
        }
        let parent = py::dirname(&start);
        if parent == start {
            return None;
        }
        start = parent;
    }
}

py_re!(GITDIR_LINE, r"gitdir:\s*(.+)");

/// The git common directory of a working tree (its `.git` folder, or the main repository's for a linked
/// worktree), else None.
fn git_common(tree: &str) -> R<Option<String>> {
    let dot = py::join(tree, ".git");
    if py::isdir(&dot) {
        return Ok(Some(py::abspath(&dot)?));
    }
    let Some(text) = read_optional(&dot)? else {
        return Ok(None);
    };
    let Some(caps) = GITDIR_LINE.match_start(py::py_strip(&text))? else {
        return Ok(None);
    };
    let gitdir = py::abspath(&py::join(tree, &first_group(&caps)))?;
    let Some(common) = read_optional(&py::join(&gitdir, "commondir"))? else {
        return Ok(None);
    };
    Ok(Some(py::abspath(&py::join(
        &gitdir,
        py::py_strip(&common),
    ))?))
}

/// True for a linked worktree of the run's own repository (its `.git` file points into the root's git dir).
fn run_worktree(tree: Option<&str>, root: &str) -> R<bool> {
    let Some(tree) = tree.filter(|t| !t.is_empty()) else {
        return Ok(false);
    };
    if tree == root || !py::isfile(&py::join(tree, ".git")) {
        return Ok(false);
    }
    let Some(common) = git_common(root)? else {
        return Ok(false);
    };
    Ok(git_common(tree)? == Some(common))
}

/// True for an absolute path the leader may not change: under the run's root, or in a sibling git repository (a
/// run's tasks may change one; its files are agent work too), outside `.ai-dev-team/` and `.claude/`. With
/// `worktrees_ok`, a linked worktree of the run's repository is open (worktrees.md: the leader prepares it, links a
/// checkout into it and resets its team files).
pub fn project_file(target: &str, root: &str, worktrees_ok: bool) -> R<bool> {
    if worktrees_ok && run_worktree(git_toplevel(target).as_deref(), root)? {
        return Ok(false);
    }
    let mut base = root.to_string();
    if !inside(target, root)? {
        match git_toplevel(target) {
            Some(top) if !inside(target, &py::expanduser("~/.claude"))? => base = top,
            _ => return Ok(false),
        }
    }
    Ok(!ALLOWED_DIRS.contains(&py::first_part(&py::relpath(target, &base)?)))
}

fn in_team_dirs(target: &str, root: &str) -> R<bool> {
    Ok(ALLOWED_DIRS.contains(&py::first_part(&py::relpath(target, root)?)))
}

pub fn edit_denied(data: &Data, root: &str) -> R<bool> {
    let ti = tool_input(data);
    let Some(target) = either(ti, "file_path", "notebook_path")? else {
        return Ok(false);
    };
    let target = py::str_or(Some(target), "")?;
    let target = py::abspath(&py::join(cwd_or(data, root)?, target))?;
    if !project_file(&target, root, false)? {
        return Ok(false);
    }
    if tool_is(data, "Edit") && target.ends_with(".md") {
        let size =
            py::py_len(py::get(ti, "old_string")?)? + py::py_len(py::get(ti, "new_string")?)?;
        if size <= 400 {
            return Ok(false);
        }
    }
    Ok(true)
}

fn tool_target(data: &Data) -> R<Option<String>> {
    let Some(target) = either(tool_input(data), "file_path", "notebook_path")? else {
        return Ok(None);
    };
    let cwd = match data.get("cwd") {
        Some(v) if py::truthy(Some(v)) => py::str_or(Some(v), "")?.to_string(),
        _ => py::getcwd()?,
    };
    Ok(Some(py::abspath(&py::join(&cwd, &py::py_str(target)))?))
}

// ---------------------------------------------------------------------------------------------------------------
// accounts and state files

py_re!(ACCOUNTS_PATH, r"ai-dev-team[\\/]+accounts(?![\w-])");
// the launcher's variables read as values (a bare name, such as a grep pattern over its scripts, is no read)
py_re!(
    ACCOUNTS_ENV,
    r#"(?:\$\{?|\bprintenv\s+|\benviron\b[^\n]{0,8}?[\'"]|\bgetenv\s*\(\s*[\'"]|\benv\.)AI_DEV_TEAM_(?:SWITCH|ROOT|STATE)\b"#
);
// an account's links to the shared Claude folder: plugin scripts (a skill's base directory) and the session's memory
py_re!(
    ACCOUNTS_SHARED,
    r"[\\/]+[A-Za-z0-9][A-Za-z0-9_.-]{0,31}[\\/]+(?:plugins|projects)(?:[\\/]|$)"
);
// what climbs from a shared link back into the account folder: a `..` path step (a `./...` package pattern is none)
py_re!(
    ACCOUNTS_CLIMB,
    r#"(?:^|(?<=[\s/\\\'"=:;(]))\.\.(?=$|[\s/\\\'";)&|])|\bdirname\b"#
);
py_re!(
    STATE_DIRS,
    r"\.local[\\/]+state[\\/]+ai-dev-team[\\/]+(?:team|hang-up)(?![\w.-])"
);

pub const STATE_REASON: &str = concat!(
    "ai-dev-team guard: the session's team switch and hang-up marker are set only by the user's own /ai-dev-team:on, ",
    "/ai-dev-team:off, /hangs-up and /iam-back; no tool call may create, change or remove them."
);
pub const ACCOUNTS_REASON: &str = concat!(
    "ai-dev-team guard: the account folders (~/.local/state/ai-dev-team/accounts) hold the logins of the user's Claude ",
    "accounts; no tool call reads, lists, changes or removes anything there. Accounts are the user's: /ai-dev-team:account in the ",
    "session, `ai-dev-team login|list|remove` in a terminal."
);
pub const TEAM_OFF_REASON: &str = concat!(
    "ai-dev-team guard: the user turned the team off in this session with /ai-dev-team:off, so the dev-team skill and ",
    "the team agents (ai-dev-team:developer, reviewer, qc) are not used. Do the work directly, or tell the user that ",
    "/ai-dev-team:on brings the team back."
);
pub const TEAM_DEFAULT_OFF_REASON: &str = concat!(
    "ai-dev-team guard: the team is off in a session started with plain `claude`, so the dev-team skill and the team ",
    "agents (ai-dev-team:developer, reviewer, qc) are not used. Do the work directly, or tell the user that ",
    "/ai-dev-team:on (or starting the session with the `ai-dev-team` launcher) turns the team on."
);
pub const MARKER_REASON: &str = concat!(
    "ai-dev-team guard: the hotfix marker is set only by the user's own prompt (the word `hotfix`); no tool call may ",
    "create, change or remove it. Ask the user if a direct edit is needed."
);
pub const HOTFIX_NOTE_ON: &str = concat!(
    "ai-dev-team: the user asked for a hotfix. Until the user says `hotfix off` (or types /ai-dev-team:on), the ",
    "leader guard lets this session change project files directly, with no board task, agents or watchdog required. ",
    "Normal care still applies: keep the change small, run the related tests and verify the fix; when a run is open, ",
    "add one line to decisions.md naming the hotfix and its files."
);
pub const HOTFIX_NOTE_OFF: &str =
    "ai-dev-team: hotfix ended; the leader guard applies again for this session.";

fn joined_fields(ti: &Value, keys: &[&str]) -> R<String> {
    let mut parts = Vec::new();
    for k in keys {
        parts.push(py::str_of_or_empty(py::get(ti, k)?));
    }
    Ok(parts.join(" "))
}

pub fn accounts_touched(data: &Data) -> R<bool> {
    let Some(ti @ Value::Object(_)) = data.get("tool_input") else {
        return Ok(false);
    };
    let text = joined_fields(
        ti,
        &["command", "file_path", "notebook_path", "path", "pattern"],
    )?;
    if ACCOUNTS_ENV.is_match(&text)? {
        return Ok(true);
    }
    let found = ACCOUNTS_PATH.finditer(&text)?;
    if found.is_empty() {
        return Ok(false);
    }
    if ACCOUNTS_CLIMB.is_match(&text)? {
        return Ok(true);
    }
    for m in &found {
        let end = m.get(0).map(|x| x.end()).unwrap_or(0);
        if ACCOUNTS_SHARED.match_start(&text[end..])?.is_none() {
            return Ok(true);
        }
    }
    Ok(false)
}

// ---------------------------------------------------------------------------------------------------------------
// memory: kept in the project, so a clone on another machine carries it

py_re!(
    MISPLACED_MEMORY,
    r"(?:/\.claude|/ai-dev-team/accounts/[^/]+)/projects/[^/]+/memory(?:/|$)|/\.claude/memory(?:/|$)"
);
pub const MEMORY_REASON: &str = concat!(
    "ai-dev-team guard: memory is kept in the project's .ai-dev-team/memory/, so the work continues on another ",
    "machine from a clone; no other memory folder (outside the project, or .claude/memory/) is written, whatever the ",
    "session's own memory instructions say. Write it now, in plain English and with nobody's words quoted, with the ",
    "Write or Edit tool to `{path}` (index: `{dir}/MEMORY.md`); no prompt appears there. Do not ask the user for the ",
    "other path and do not try it another way, a script included. Committing these files is approved: commit them by ",
    "name in the checkout that holds them, on their own when no other commit is due (a team agent leaves that to the ",
    "leader and names the file in its report), with no passwords, tokens or other secrets in them. To move old notes, ",
    "write them there, point the `@` line of CLAUDE.md at the new index and remove the old copy only inside the ",
    "project. Then, with the Read tool only (no command, which would prompt), look at the project's CLAUDE.md, ",
    ".gitignore files and .git/info/exclude, and tell the user in one line when the folder is ignored (another ",
    "machine will not get it) or no `@` line imports the index (sessions will not load it)."
);

/// The memory folder of the session's project (the main checkout's for a linked worktree) and the checkout that
/// holds it; None in the home folder, which is no project. `CLAUDE_PROJECT_DIR` stays put when
/// the session changes folder.
fn memory_dir(data: &Data) -> R<Option<(String, String)>> {
    let start = match py::env_path("CLAUDE_PROJECT_DIR") {
        Some(dir) if !dir.is_empty() => py::abspath(&dir)?,
        _ => project_cwd(data)?,
    };
    let mut root = git_toplevel(&py::join(&start, ".")).unwrap_or(start);
    if let Some(common) = git_common(&root)? {
        if py::basename(&common) == ".git" {
            root = py::dirname(&common);
        }
    }
    if root == py::abspath(&py::expanduser("~"))? {
        return Ok(None);
    }
    let shown = if misplaced_memory(&root)? {
        "<project>"
    } else {
        &root
    };
    Ok(Some((py::join_all(&[shown, ".ai-dev-team", "memory"]), root)))
}

/// `path` with every symlink followed; the part that does not exist yet stays as written. None for a broken link.
fn real_path(path: &str) -> Option<std::path::PathBuf> {
    let full = std::path::Path::new(path);
    let found = full.ancestors().find(|p| p.symlink_metadata().is_ok())?;
    let rest = full.strip_prefix(found).ok()?;
    let real = found.canonicalize().ok()?;
    Some(if rest.as_os_str().is_empty() {
        real
    } else {
        real.join(rest)
    })
}

/// True when `target` really lies in the project's memory folder, with no symlink leading out of the project.
fn in_project_memory(target: &str, root: &str) -> bool {
    if misplaced_memory(root).unwrap_or(true) {
        return false;
    }
    match (real_path(target), real_path(root)) {
        (Some(target), Some(root)) => target.starts_with(root.join(".ai-dev-team").join("memory")),
        _ => false,
    }
}

fn misplaced_memory(target: &str) -> R<bool> {
    if MISPLACED_MEMORY.is_match(target)? {
        return Ok(true);
    }
    let Some(config) = py::env_path("CLAUDE_CONFIG_DIR") else {
        return Ok(false);
    };
    let projects = py::join(&py::abspath(&config)?, "projects");
    if !inside(target, &projects)? {
        return Ok(false);
    }
    let rest = py::relpath(target, &projects)?;
    Ok(rest.split('/').nth(1) == Some("memory"))
}

fn inline_code_writes(command: &str) -> R<bool> {
    Ok((PY_INLINE.is_match(command)? || NODE_EVAL.is_match(command)? || PERL_EVAL.is_match(command)?)
        && CODE_CHANGES.is_match(command)?)
}

/// The files a Bash command writes, each under the `cd`s in force and with the variables of `assigned` filled in.
fn command_writes(
    command: &str,
    cwd: &str,
    assigned: &std::collections::HashMap<String, String>,
) -> R<Vec<String>> {
    let mut out = Vec::new();
    for (folders, raw) in shell::placed_write_targets(command, &[], 0)? {
        if raw.is_empty() {
            continue;
        }
        let mut at = cwd.to_string();
        for step in folders.iter().chain([&raw]) {
            at = py::join(&at, &py::expanduser(&fill_vars(step, assigned)?));
        }
        out.push(if cwd.is_empty() { at } else { py::abspath(&at)? });
    }
    Ok(out)
}

/// The deny text for a call that writes memory anywhere but the project's memory folder, else None.
pub fn memory_denied(data: &Data) -> R<Option<String>> {
    let cwd = project_cwd(data)?;
    let mut targets = Vec::new();
    if tool_is(data, "Bash") {
        let command = command_of(data)?;
        let assigned = assignments(command)?;
        let code_writes = inline_code_writes(command)?;
        for (folders, raw) in shell::placed_write_targets(command, &[], 0)? {
            if raw.is_empty() && !code_writes {
                continue;
            }
            let mut at = cwd.clone();
            for step in folders.iter().chain([&raw]) {
                at = py::join(&at, &py::expand(&fill_vars(step, &assigned)?));
            }
            targets.push(py::abspath(&at)?);
        }
        if code_writes {
            for path in CODE_PATH.findall1(command)? {
                targets.push(py::abspath(&py::expand(&path))?);
            }
        }
    } else if tool_in(data, &["Edit", "Write", "MultiEdit", "NotebookEdit"]) {
        targets.extend(tool_target(data)?);
    }
    for target in targets {
        if !misplaced_memory(&target)? {
            continue;
        }
        let Some((dir, root)) = memory_dir(data)? else {
            return Ok(None);
        };
        if guard_off(&root)? {
            return Ok(None);
        }
        if in_project_memory(&target, &root) {
            continue;
        }
        let name = match py::basename(&target) {
            name if name.ends_with(".md") => name,
            _ => "<name>.md",
        };
        let path = py::join(&dir, name);
        return Ok(Some(fill(MEMORY_REASON, &[("path", &path), ("dir", &dir)])));
    }
    Ok(None)
}

/// True for an edit of a Markdown file in the project's memory folder, which needs no permission prompt.
pub fn memory_allowed(data: &Data) -> R<bool> {
    if !tool_in(data, &["Edit", "Write", "MultiEdit"]) {
        return Ok(false);
    }
    let (Some(target), Some((_, root))) = (tool_target(data)?, memory_dir(data)?) else {
        return Ok(false);
    };
    Ok(target.ends_with(".md") && !guard_off(&root)? && in_project_memory(&target, &root))
}

/// A tool call that names the hotfix marker: only the user's prompt may set or clear it.
pub fn marker_touched(data: &Data) -> R<bool> {
    let text = joined_fields(tool_input(data), &["command", "file_path", "notebook_path"])?;
    Ok(text.contains(HOTFIX_PREFIX))
}

pub fn hangup_marker_touched(data: &Data) -> R<bool> {
    // malformed input is judged by the rules below
    let Some(ti @ Value::Object(_)) = data.get("tool_input") else {
        return Ok(false);
    };
    let text = joined_fields(ti, &["command", "file_path", "notebook_path"])?;
    Ok(text.contains(HANGUP_PREFIX) || text.contains(TEAM_PREFIX) || STATE_DIRS.is_match(&text)?)
}

// ---------------------------------------------------------------------------------------------------------------
// COST-16: an agent past ~250k tokens

pub const CONTEXT_REASON: &str = concat!(
    "ai-dev-team guard (COST-16): your context is {k}k tokens, past ~250k, and every further turn re-reads all of it. ",
    "Start no new step: finish only an edit you are in the middle of, write your notes or report file in full now ",
    "(done, left, failing, the next step, and `unverified: tree not compiled since <step>` when it applies), then end ",
    "with `HANDOVER T<id>` and the notes path as your final message; the leader briefs a fresh agent from the notes. ",
    "Only this call was refused; the next ones go through."
);
pub const CONTEXT_WORKFLOW_REASON: &str = concat!(
    "ai-dev-team guard (COST-16): your context is {k}k tokens, past ~250k, and every further turn re-reads all of it. ",
    "Read nothing more: return your structured answer now, with what you verified so far. Name what you were asked ",
    "to review and did not get to (files, or a part of the dimension) in its `notReviewed` field, or in the answer's text when it has none; a ",
    "verdict you could not reach is `uncertain`. Another agent takes the rest from that answer, so write no notes file ",
    "and no hand-over message. Only this call was refused; the next ones go through."
);

/// COST-16: the first call of a team agent past CONTEXT_LIMIT is refused once, so it writes its notes and hands
/// over (an agent of a Workflow run returns what it has); a write into the team files (the notes themselves)
/// passes. Returns the deny text, or None.
pub fn context_nudge(data: &Data) -> R<Option<String>> {
    let ti = py::dict_or_empty(data.get("tool_input"));
    if tool_in(data, &["Edit", "Write", "MultiEdit"])
        && py::str_of_or_empty(py::get(ti, "file_path")?).contains("/.ai-dev-team/")
    {
        return Ok(None);
    }
    let agent = data
        .get("agent_id")
        .map(py::py_str)
        .unwrap_or_else(|| "None".into());
    let marker = py::join(
        &py::gettempdir()?,
        &format!("{CONTEXT_PREFIX}{}-{agent}", session(data)),
    );
    if py::exists(&marker) {
        return Ok(None);
    }
    let (size, in_workflow) = agent_context(data)?;
    if size < CONTEXT_LIMIT {
        return Ok(None);
    }
    if py::write_text(&marker, "").is_err() {
        return Ok(None);
    }
    let reason = if in_workflow {
        CONTEXT_WORKFLOW_REASON
    } else {
        CONTEXT_REASON
    };
    Ok(Some(reason.replace("{k}", &size.div_euclid(1000).to_string())))
}

// ---------------------------------------------------------------------------------------------------------------
// shared tree

/// `git -C dir add …` must match the same rules as `git add …`; returns the command and the last -C dir.
pub fn strip_git_globals(command: &str) -> R<(String, Option<String>)> {
    let mut cdir = None;
    for m in GIT_GLOBAL.finditer(command)? {
        if let Some(last) = GIT_C_DIR.findall1(group(&m, 1))?.pop() {
            cdir = Some(last.trim_matches(['\'', '"']).to_string());
        }
    }
    Ok((GIT_GLOBAL.sub_str(command, "git")?, cdir))
}

/// (rule, fragment) of the first shared-tree pattern the command matches once its data text is dropped.
pub fn shared_tree_match(data: &Data, agent: bool) -> R<Option<(String, String)>> {
    let (command, _) = strip_git_globals(command_of(data)?)?;
    let command = shell::strip_data(&command)?;
    if let Some(m) = SHARED_TREE.search(&command)? {
        let rule = SHARED_RULES
            .iter()
            .find(|name| m.name(name).is_some())
            .copied()
            .unwrap_or("BASE_11")
            .replace('_', "-");
        let whole = m.get(0).ok_or(Fail)?;
        let raw = whole.as_str();
        if raw
            .trim_end_matches([' ', '\t', '\n', ';', ')'])
            .ends_with('&')
        {
            let amp = raw.rfind('&').ok_or(Fail)?;
            let line = &command[..whole.start() + amp + 1];
            let line = &line[line.rfind('\n').map(|i| i + 1).unwrap_or(0)..];
            return Ok(Some((
                rule,
                py::py_strip(py::tail_chars(line, 60)).to_string(),
            )));
        }
        let mut end = whole.end();
        let bytes = command.as_bytes();
        while end < bytes.len() && !b" \t\n;&|)".contains(&bytes[end]) {
            end += 1;
        }
        let fragment = command[whole.start()..end].trim_matches([' ', '\t', '\n', ';', ')']);
        return Ok(Some((rule, fragment.to_string())));
    }
    if agent {
        if let Some(m) = AGENT_GIT.search(&command)? {
            return Ok(Some(("BASE-24".into(), group(&m, 0).to_string())));
        }
    }
    Ok(None)
}

pub fn shared_tree_denied(data: &Data, agent: bool) -> R<bool> {
    Ok(shared_tree_match(data, agent)?.is_some())
}

pub fn shared_reason(found: &(String, String)) -> R<String> {
    let (rule, fragment) = found;
    let mut advice = shared_advice(rule).to_string();
    if rule == "BASE-24" && FILE_GIT.match_start(fragment)?.is_some() {
        advice.push_str(
            " To move, delete or add files, use plain mv/rm with an explicit file list (BASE-11).",
        );
    }
    Ok(fill(
        SHARED_REASON,
        &[
            ("rule", rule),
            ("fragment", &fragment.replace('`', "'")),
            ("advice", &advice),
        ],
    ))
}

/// Leader `git add` of everything or of a folder: only a task's own files are staged (BASE-7).
pub fn stage_denied(data: &Data, root: &str) -> R<bool> {
    let (command, cdir) = strip_git_globals(command_of(data)?)?;
    if STAGE_ALL.is_match(&command)?
        || STAGE_STATUS.is_match(&command)?
        || STAGE_LIST.is_match(&command)?
    {
        return Ok(true);
    }
    if COMMIT_ALL.is_match(&QUOTED_TEXT.sub_str(&command, "''")?)? {
        // `git commit -a` / `-am` stages every tracked change
        return Ok(true);
    }
    let cwd = cwd_or(data, root)?;
    let base = match &cdir {
        Some(dir) => py::join(cwd, dir),
        None => cwd.to_string(),
    };
    for m in GIT_ADD_ARGS.finditer(&command)? {
        for arg in py::py_split_ws(group(&m, 1)) {
            if arg.starts_with('-') || arg.starts_with("$(") {
                continue;
            }
            let literal = py::join(&base, arg.trim_matches(['\'', '"']));
            if GLOB_ARG.is_match(arg)? || (arg.contains('[') && !py::exists(&literal)) {
                // a glob (shell or git pathspec) picks up other tasks' files; `app/[id]/x` is a path
                return Ok(true);
            }
            let path = py::join(&base, arg);
            let rel = py::relpath(&py::abspath(&path)?, root)?;
            if py::isdir(&path)
                && (rel.starts_with("..") || !ALLOWED_DIRS.contains(&py::first_part(&rel)))
            {
                return Ok(true);
            }
        }
    }
    Ok(false)
}

pub const STAGE_REASON: &str = concat!(
    "ai-dev-team leader guard: stage only the task's own files by name (BASE-7), never `git add -A`, ",
    "`git add .`, `-u` / `--update`, `:/`, a glob, `git commit -a` / `-am`, a whole folder, the whole `git status` ",
    "list, a `--pathspec-from-file` list or `xargs git add` ",
    "(also through `git -C <dir>` or a list built in an earlier call); other tasks' unreviewed changes would ",
    "ride along. Stage named files, or `git add -- $($TEAM_BIN/rule-checks.sh task-diff <id> --name-only)`. ",
    "Reaching a denied effect another way counts as resending the denied call (BASE-34)."
);

py_re!(
    MERGE_STEP,
    r"\bgit\s+merge(?![-\w])(?!\s+--(?:abort|quit|continue)\b)"
);
pub const CHAINED_MERGE_REASON: &str = concat!(
    "ai-dev-team leader guard: one `git merge` per command (verdict gate item 32). Merge the main branch into ",
    "the worktree first, check it exited clean (`git -C <worktree> diff --name-only --diff-filter=U` empty, ",
    "merge check green), and only then merge the branch into the main branch in a separate call; a conflict in ",
    "the worktree goes to a developer who removes the markers."
);

/// Two merges in one leader command: the merge into the main branch would run before the worktree merge was checked.
pub fn chained_merge_denied(data: &Data) -> R<bool> {
    let (command, _) = strip_git_globals(command_of(data)?)?;
    Ok(MERGE_STEP.count(&shell::strip_data(&command)?)? > 1)
}

py_re!(
    LEADER_CD,
    r"(?:^|&&|\|\||;|\n|\{|\b(?:then|else|do)\b)\s*cd(?:\s|$)"
);
py_re!(SUBSHELL, r"\([^()]*\)");
pub const CD_REASON: &str = concat!(
    "ai-dev-team leader guard: the leader never `cd`s — its shell keeps the directory between calls and the ",
    "user's `!` commands run in it. Use absolute paths, `git -C <dir>`, a tool's own directory flag, or a ",
    "subshell `( cd <dir> && … )`."
);

/// A leader `cd` outside a subshell changes the directory the user's commands run in.
pub fn cd_denied(data: &Data) -> R<bool> {
    // a heredoc body, quoted text and a `( … )` / `$( … )` body run in another shell or never run: dropped first
    let mut command =
        QUOTED_TEXT.sub_str(&shell::ANY_HEREDOC.sub_str(command_of(data)?, "")?, "''")?;
    loop {
        let dropped = SUBSHELL.sub_str(&command, " ")?;
        if dropped == command {
            break;
        }
        command = dropped;
    }
    LEADER_CD.is_match(&command)
}

/// A leader shell command that changes a project file: each write target is judged on its own (a redirect, tee,
/// cp / mv / install, dd, truncate, an in-place sed / perl), plus `git apply` / restore and an inline python write.
/// A target the shell computes (`$(…)`) counts as a project file; one behind an unknown variable is left alone.
pub fn bash_denied(data: &Data, root: &str) -> R<String> {
    let command = command_of(data)?;
    let (plain, _) = strip_git_globals(command)?;
    if let Some(m) = GIT_WRITES.search(&shell::strip_data(&plain)?)? {
        return Ok(group(&m, 0).to_string());
    }
    if shell::py_write_denied(command)? {
        return Ok("an inline python write".into());
    }
    let (targets, unread) = shell::bash_write_targets(command, 0, false)?;
    if unread {
        if let Some(m) = IN_PLACE.search(command)? {
            return Ok(group(&m, 0).to_string());
        }
    }
    let cwd = cwd_or(data, root)?;
    for raw in targets {
        let target = py::expand(&raw);
        if target.contains("__SUBST__") {
            return Ok("a write to a path built by $(…)".into());
        }
        if target.contains('$') || target.is_empty() {
            continue;
        }
        if project_file(&py::abspath(&py::join(cwd, &target))?, root, true)? {
            return Ok(format!("a write to {raw}"));
        }
    }
    Ok(String::new())
}

/// Agent edits that re-type text through a python heredoc (COST-8).
pub fn retype_denied(data: &Data) -> R<bool> {
    let command = command_of(data)?;
    Ok(PY_HEREDOC.is_match(command)?
        && PY_WRITES.is_match(command)?
        && PY_RETYPE.is_match(command)?)
}

pub const WRITE_REASON: &str = concat!(
    "ai-dev-team guard (COST-8): an inline node or python script that writes project files, or `sed -i` over several ",
    "files, is not allowed. Use the Edit tool (all changes to one file in one pass), `perl -pi -e` for one substitution ",
    "across many files, or `git apply` with a unified diff; `sed -i` on one file stays allowed; a script only for real ",
    "logic, saved as a file under $TEAM_WS. Inline scripts may write only under .ai-dev-team/, $TEAM_WS, $TEAM_STATE ",
    "or /tmp/."
);

/// Agent edits through inline node / python scripts or a fanned-out `sed -i` (COST-8).
pub fn inline_write_denied(data: &Data) -> R<bool> {
    let command = command_of(data)?;
    if NODE_EVAL.is_match(command)? && shell::NODE_WRITES.is_match(command)? {
        return Ok(true);
    }
    Ok(shell::py_write_denied(command)? || shell::sed_fanout_denied(command)?)
}

/// A shell write into the team files that still expands a backtick (board pasted with command output).
pub fn substitution_denied(data: &Data) -> R<bool> {
    let command = command_of(data)?;
    if !command.contains('`') || !TEAM_WRITE.is_match(command)? {
        return Ok(false);
    }
    let live = SINGLE_QUOTED.sub_str(&QUOTED_HEREDOC.sub_str(command, "")?, "")?;
    Ok(live.contains('`'))
}

py_re!(LEAD_CD, r"\s*cd\s+([^\s;&|]+)\s*(&&|;)");
const SCRIPT_EXTS: &[&str] = &[".mjs", ".cjs", ".js", ".ts", ".py"];

/// An agent writing yet another browser script into a task's qa-artifacts folder.
pub fn extra_script_denied(data: &Data) -> R<bool> {
    let ti = tool_input(data);
    let mut cwd = match data.get("cwd") {
        Some(v) if py::truthy(Some(v)) => py::str_or(Some(v), "")?.to_string(),
        _ => py::getcwd()?,
    };
    let (target, body) = if tool_is(data, "Write") {
        (
            py::str_or(py::get(ti, "file_path")?, "")?.to_string(),
            py::str_or(py::get(ti, "content")?, "")?.to_string(),
        )
    } else {
        let command = command_of(data)?;
        let Some(m) = SCRIPT_TARGET.search(command)? else {
            return Ok(false);
        };
        let target = group(&m, 1).to_string();
        if let Some(lead) = LEAD_CD.match_start(command)? {
            cwd = py::join(&cwd, &py::expanduser(group(&lead, 1)));
        }
        (target, command.to_string())
    };
    if !SCRIPT_EXTS.iter().any(|e| target.ends_with(e)) || !BROWSER_SCRIPT.is_match(&body)? {
        return Ok(false);
    }
    let target = py::abspath(&py::join(&cwd, &py::expanduser(&target)))?;
    let folder = py::dirname(&target);
    if !folder.split('/').any(|p| p == "qa-artifacts") || py::exists(&target) {
        return Ok(false);
    }
    let mut recent = 0;
    let now = py::now();
    for name in py::listdir(&folder)? {
        let path = py::join(&folder, &name);
        if !SCRIPT_EXTS.iter().any(|e| name.ends_with(e)) || now - py::getmtime(&path)? > 5400.0 {
            continue;
        }
        let text = py::read_text_ignore(&path)?;
        if BROWSER_SCRIPT.is_match(py::head_chars(&text, 20000))? {
            recent += 1;
        }
    }
    Ok(recent >= 2)
}

pub const RAW_TAB_REASON: &str = concat!(
    "ai-dev-team guard (COST-5, qa-verification browser-testing A.3): `{call}` opens a tab in the team Chrome's own ",
    "profile, which stays open when the script dies. Open it with openTab from $TEAM_BIN/team-tab.mjs ",
    "(`const tab = await openTab(browser, size)`, then tab.page and tab.resize: one tab for all flows and ",
    "sizes); for another role, seeded storage or offline checks use a context of the script's own ",
    "(browser.newContext(), or openCopy with the sign-in), under a name no line gives to contexts()[0]."
);
py_re!(
    CD_INTO,
    r#"(?:^|[;&|(\n])\s*cd\s+("[^"]*"|'[^']*'|[^\s;&|)]+)"#
);
py_re!(TEAM_VAR, r"\$\{?TEAM_(WS|STATE)\b[^}/]*\}?");

py_re!(NODE_WORD, r"(?<![\w./-])node(?![\w./-])");
py_re!(
    NODE_TEXT,
    r#"(?<![\w./-])node\s[^\n;&|]{0,300}?-(?:e|p|pe|-eval|-print)[\s=]+('[^']*'|"(?:\\.|[^"\\])*")"#
);

/// The first tab a script would newly open in the team Chrome's profile without openTab: a script file outside the
/// project's own files, or code node gets inline.
pub fn raw_tab(data: &Data, root: &str) -> R<Option<String>> {
    // the script's file (none for inline code), its text now and the text after the call
    let mut written: Vec<(Option<String>, String, String)> = Vec::new();
    if tool_is(data, "Bash") {
        let command = command_of(data)?;
        if !command.contains("newPage") {
            return Ok(None);
        }
        for m in NODE_TEXT.finditer(command)? {
            let text = group(&m, 1);
            let text = if text.starts_with('"') { text.replace("\\\"", "\"") } else { text.to_string() };
            written.push((None, String::new(), text[1..text.len() - 1].to_string()));
        }
        let assigned = assignments(&shell::code_heredocs(command)?)?;
        let path = |raw: &str, base: &str| -> R<String> {
            let filled = fill_vars(raw.trim_matches(['"', '\'']), &assigned)?;
            let team = TEAM_VAR.sub(&filled, |m| {
                let folder = if group(m, 1) == "WS" { "/workspace" } else { "" };
                Ok(format!("{root}/.ai-dev-team{folder}"))
            })?;
            let full = py::expand(&team);
            // a folder only the shell knows stays as written
            if full.starts_with('$') { Ok(full) } else { py::abspath(&py::join(base, &full)) }
        };
        for m in shell::SUBST_HEREDOC.finditer(command)? {
            let start = m.get(0).map(|x| x.start()).unwrap_or(0);
            let line = command[..start].rfind('\n').map(|i| i + 1).unwrap_or(0);
            let head = format!("{} {}", &command[line..start], group(&m, 4));
            let body = group(&m, 5).to_string();
            let Some(script) = SCRIPT_TARGET.search(&head)? else {
                if NODE_WORD.is_match(&head)? {
                    written.push((None, String::new(), body));
                }
                continue;
            };
            let mut base = cwd_or(data, root)?.to_string();
            if let Some(cd) = CD_INTO.finditer(&shell::code_heredocs(&command[..start])?)?.last() {
                base = path(group(cd, 1), &base)?;
            }
            let target = path(group(&script, 1), &base)?;
            let current = current_text(&target);
            let adds = head.contains(">>") || head.contains(" -a ");
            let text = if adds { format!("{current}\n{body}") } else { body };
            written.push((Some(target), current, text));
        }
    } else if let Some(target) = tool_target(data)? {
        let current = current_text(&target);
        let text = edited_text(data, &current)?;
        written.push((Some(target), current, text));
    }
    for (target, current, text) in written {
        if let Some(target) = target {
            if !SCRIPT_EXTS.iter().any(|e| target.ends_with(e))
                || (!target.starts_with('$') && project_file(&target, root, false)?)
            {
                continue;
            }
        }
        let new = tabs::raw_tabs(&text)?;
        if new.is_empty() {
            continue;
        }
        let old = tabs::raw_tabs(&current)?;
        if new.len() > old.len() {
            return Ok(new.iter().find(|t| !old.contains(t)).or(new.last()).cloned());
        }
    }
    Ok(None)
}

pub const QC_WRITE_REASON: &str = concat!(
    "ai-dev-team guard (BASE-50): a verifier adds, edits or removes no project file while another team agent works ",
    "on the tree ({others}). Put the harness under $TEAM_WS/qa-artifacts/<task>/, run a check that needs code inside ",
    "the project after the review verdict or in your own copy of the tree, and hand a test worth keeping to the ",
    "leader as a proposed file in your report."
);

pub const SUBAGENT_REASON: &str = concat!(
    "ai-dev-team guard (BASE-18): a team agent starts no agents of its own (Agent, Workflow): only the leader spawns, ",
    "so heavy slots, context and hand-backs stay counted. Do the work yourself one part after another, or report to ",
    "the leader which parts could run in parallel and stop there."
);

/// A qc agent editing a project file outside the team folders while a reviewer or developer of the session runs.
///
/// Returns the other agents' types, else None.
pub fn qc_write_denied(data: &Data, root: &str) -> R<Option<String>> {
    let kind = py::str_of_or_empty(data.get("agent_type"));
    if kind.rsplit(':').next().unwrap_or("") != "qc" {
        return Ok(None);
    }
    let Some(target) = either(tool_input(data), "file_path", "notebook_path")? else {
        return Ok(None);
    };
    let target = py::abspath(&py::join(
        cwd_or(data, root)?,
        py::str_or(Some(target), "")?,
    ))?;
    if !inside(&target, root)? || in_team_dirs(&target, root)? {
        return Ok(None);
    }
    // An agent's hook input may carry the leader's transcript or the agent's own one under `<leader>/subagents/`.
    let raw = py::str_of_or_empty(data.get("transcript_path"));
    let mut transcript = raw.split("/subagents/").next().unwrap_or("").to_string();
    if !transcript.ends_with(".jsonl") {
        transcript.push_str(".jsonl");
    }
    let mut others: Vec<String> = Vec::new();
    for agent in running_agents(&transcript)? {
        let kind = py::str_of_or_empty(agent.meta.get("agentType"));
        if kind == "ai-dev-team:reviewer" || kind == "ai-dev-team:developer" {
            let name = agent
                .meta
                .get("agentType")
                .map(py::py_str)
                .unwrap_or_else(|| "None".into());
            if !others.contains(&name) {
                others.push(name);
            }
        }
    }
    others.sort();
    let joined = others.join(", ");
    Ok(if joined.is_empty() {
        None
    } else {
        Some(joined)
    })
}

// ---------------------------------------------------------------------------------------------------------------
// BASE-6 and E2E-7: what an edit adds

// BASE-6: a new comment line in a code file may not tell history (what the code was, which task or round changed it).
py_re!(HISTORY_COMMENT, crate::snippets::HISTORY_COMMENT);
py_re!(
    COMMENT_LINE,
    concat!(
        r"^\s*(//|#(?![!\[{]|include\b|define\b|if|endif|else|pragma\b)|/\*|\*\s|--|<!--)",
        r"|\s(//|#|--)\s"
    )
);
const PROSE_EXT: &[&str] = &[
    ".md", ".mdx", ".txt", ".rst", ".json", ".lock", ".csv", ".svg", ".snap", ".golden", ".log",
    ".patch", ".diff",
];
pub const HISTORY_REASON: &str = concat!(
    "ai-dev-team guard (BASE-6): this edit adds a comment that tells history: {line!r}. A comment describes only ",
    "what the code does now, and only where it hides a trap (a non-obvious invariant, a required order, an outside ",
    "quirk). Drop the comment, or rewrite it about the current behaviour without previously / now uses / fixed / ",
    "task or round IDs; if the word is not history (a `T1` type name), rephrase the comment."
);

/// The edits of an Edit / MultiEdit call (`tool_input` itself for Edit), as the dicts among them.
fn edits_of(data: &Data) -> R<Vec<&Value>> {
    let ti = tool_input(data);
    let list: Vec<&Value> = if tool_is(data, "MultiEdit") {
        py::iter_items(py::get(ti, "edits")?)?
    } else if py::truthy(Some(ti)) {
        vec![ti]
    } else {
        Vec::new()
    };
    Ok(list.into_iter().filter(|e| e.is_object()).collect())
}

/// The file text an Edit / Write / MultiEdit call would leave, from the current text.
fn edited_text(data: &Data, current: &str) -> R<String> {
    let ti = tool_input(data);
    if tool_is(data, "Write") {
        return Ok(py::str_of_or_empty(py::get(ti, "content")?));
    }
    let mut text = current.to_string();
    for edit in edits_of(data)? {
        let old = py::str_of_or_empty(py::get(edit, "old_string")?);
        let new = py::str_of_or_empty(py::get(edit, "new_string")?);
        text = if py::truthy(py::get(edit, "replace_all")?) {
            text.replace(&old, &new)
        } else {
            text.replacen(&old, &new, 1)
        };
    }
    Ok(text)
}

fn old_lines(data: &Data, current: &str) -> R<std::collections::HashSet<String>> {
    let mut old: std::collections::HashSet<String> = py::py_splitlines(current)
        .into_iter()
        .map(String::from)
        .collect();
    for edit in edits_of(data)? {
        let text = py::str_of_or_empty(py::get(edit, "old_string")?);
        old.extend(py::py_splitlines(&text).into_iter().map(String::from));
    }
    Ok(old)
}

fn current_text(target: &str) -> String {
    py::read_text_ignore(target).unwrap_or_default()
}

pub const USER_WORDS_REASON: &str = concat!(
    "ai-dev-team guard (BASE-52; BASE-6: notes in English): this team note is not in plain English ({why}), ",
    "{lines}. ",
    "When the meaning is clear (a memory note being moved), only rewrite the line in English. ",
    "Otherwise what the user means is never guessed and never kept in their own words: ask them now with AskUserQuestion, one question per unclear ",
    "point with the readings you see as options (a team agent reports the point to the leader instead), then write ",
    "the line in plain English. Literals stay quoted after the word naming them (on-screen text \"…\", error ",
    "message \"…\") or in backticks; captured output goes between a ```output line and a ``` line of a developer, ",
    "review or QC note, unless the user typed it in this session or the note says the user said it; a text of the ",
    "product passes in quotes as the project's language files hold it (a file under a `locales`, `lang`, `i18n` or `l10n` folder, or named so). While the user is away, that part waits as `blocked: needs user` on the board ",
    "and other work goes on."
);
py_re!(USER_ENTRY, r"^[\s\-*|>#]*(?:\d+\.\s+)?(?:\d\d:\d\d\s+)?(?:REQ|USER)-\d+");
// a source tag right after the entry ID, `(user)` or `(user, 15:40)`
py_re!(SOURCE_TAG, r"^\s*(?:\([^)]*\))?\s*:?");
py_re!(
    GUESSED_READING,
    concat!(
        r"\breading\s*:|\binterpreted as\b|\bprobably (?:means|wants)\b|\bmost likely\b|\bmy guess\b",
        r"|\bhiểu là\b|\bcó lẽ\b|\bchắc là\b|\bđoán\b"
    ),
    "I"
);
py_re!(QUOTED_SPAN, r#"`([^`\n]*)`|["“«]([^"”»\n]*)["”»]"#);
py_re!(
    LITERAL_KIND,
    r"\b(?:text|label|message|error|title|button|toast|string|placeholder|heading|caption|banner|copy|value|name)\s*:?\s*$",
    "I"
);

fn unquoted(text: &str) -> R<String> {
    QUOTED_SPAN.sub(text, |_| Ok(" ".to_string()))
}

fn foreign_words(text: &str) -> usize {
    text.split_whitespace()
        .filter(|w| {
            w.chars().filter(|c| c.is_alphabetic()).count() >= 2
                && w.chars().any(|c| c.is_alphabetic() && !c.is_ascii())
        })
        .count()
}

/// The text a shell command writes into a team note: heredoc bodies and `echo` / `printf` arguments whose target is
/// a Markdown file under the team folders, marked as by `marked_lines`.
fn note_text_of_command(command: &str) -> R<Vec<(String, Option<String>)>> {
    let lines = py::py_splitlines(command);
    let mut out = Vec::new();
    let mut i = 0;
    while i < lines.len() {
        let line = lines[i];
        i += 1;
        if !TEAM_NOTE_TARGET.is_match(line)? && !SED_INPLACE.is_match(line)? {
            continue;
        }
        if let Some(caps) = HEREDOC_START.search(line)? {
            let end = caps.get(1).map(|m| m.as_str()).unwrap_or("");
            let start = i;
            while i < lines.len() && py::py_strip(lines[i]) != end {
                i += 1;
            }
            let file = TEAM_NOTE_TARGET.search(line)?.map_or(String::new(), |m| group(&m, 0).to_string());
            out.extend(marked_lines(&lines[start..i], &file)?);
            continue;
        }
        let edits = SED_INPLACE.finditer(line)?;
        if !edits.is_empty() {
            for edit in &edits {
                let new = SED_REPLACEMENT.findall1(edit.get(0).map(|m| m.as_str()).unwrap_or(""))?;
                out.extend(new.into_iter().map(|text| (text, None)));
            }
            continue;
        }
        for caps in ECHO_ARG.finditer(line)? {
            let arg = py::py_strip(caps.get(1).map(|m| m.as_str()).unwrap_or(""));
            let inner = match (arg.chars().next(), arg.chars().last()) {
                (Some(a), Some(b)) if arg.len() >= 2 && a == b && (a == '\'' || a == '"') => &arg[1..arg.len() - 1],
                _ => arg,
            };
            out.push((inner.replace("\\\"", "\"").replace("\\'", "'"), None));
        }
    }
    Ok(out)
}

/// The lines of a note at `path`; one of captured output the note may hold comes with the line above its block.
fn marked_lines(lines: &[&str], path: &str) -> R<Vec<(String, Option<String>)>> {
    let marks = if notes::is_role_note(path)? {
        notes::output_lines(lines)
    } else {
        vec![None; lines.len()]
    };
    Ok(lines.iter().map(|l| l.to_string()).zip(marks).collect())
}

/// The new lines of a team note, each with why it is refused: not in English outside literals, the user's words or a
/// long unnamed non-English sentence quoted, or a `REQ-n` / `USER-n` entry opened with a guessed reading. A quote found
/// in the project's language files and captured output that is not the user's words pass.
pub fn user_words_lines(data: &Data, root: &str) -> R<Vec<(String, &'static str)>> {
    let lines: Vec<(String, Option<String>)> = if tool_is(data, "Bash") {
        let command = command_of(data)?;
        if !command.contains(".ai-dev-team") && !command.contains("TEAM_") {
            return Ok(Vec::new());
        }
        note_text_of_command(command)?
    } else {
        let Some(target) = tool_target(data)? else {
            return Ok(Vec::new());
        };
        if !inside(&target, root)? || !in_team_dirs(&target, root)? || !target.ends_with(".md") {
            return Ok(Vec::new());
        }
        let current = current_text(&target);
        let old = old_lines(data, &current)?;
        marked_lines(&py::py_splitlines(&edited_text(data, &current)?), &target)?
            .into_iter()
            .filter(|(l, _)| !old.contains(l))
            .collect()
    };
    let (texts, typed) = (std::cell::OnceCell::new(), std::cell::OnceCell::new());
    let translated = |span: &str| {
        let texts = texts.get_or_init(|| {
            // a task branch in a worktree can hold a text the main checkout does not have yet
            let tree = project_root(data).ok().filter(|tree| run_worktree(Some(tree), root).unwrap_or(false));
            notes::language_texts(std::iter::once(root.to_string()).chain(tree))
        });
        texts.iter().any(|t| t.contains(py::py_strip(span)))
    };
    let mut found = Vec::new();
    for (line, above) in &lines {
        let mut the_users = None;
        if let Some(above) = above.as_ref().filter(|_| foreign_words(line) > 0) {
            let typed = typed.get_or_init(|| user_messages(&leader_transcript(data)));
            the_users = notes::users_words(line, above, typed.as_deref())?;
            if the_users.is_none() {
                continue;
            }
        }
        let shown = py::head_chars(py::py_strip(line), 160).to_string();
        let entry = USER_ENTRY.match_start(line)?;
        let mut body: &str = line;
        if let Some(entry) = &entry {
            body = &line[entry.get(0).map(|m| m.end()).unwrap_or(0)..];
            if let Some(tag) = SOURCE_TAG.match_start(body)? {
                if USER_TAG.is_match(tag.get(0).map(|m| m.as_str()).unwrap_or(""))? {
                    body = &body[tag.get(0).map(|m| m.end()).unwrap_or(0)..];
                }
            }
        }
        let mut quoted: Option<&'static str> = None;
        let mut outside = unquoted(body)?;
        for caps in QUOTED_SPAN.finditer(body)? {
            let Some(whole) = caps.get(0) else { continue };
            let before = &body[..whole.start()];
            let named = LITERAL_KIND.is_match(before)?;
            let (span, backtick) = match (caps.get(1), caps.get(2)) {
                (Some(s), _) => (s.as_str(), true),
                (None, Some(s)) => (s.as_str(), false),
                _ => continue,
            };
            let words = foreign_words(span);
            if words >= 2 && USER_QUOTE.is_match(before)? {
                quoted = Some("the user's words quoted");
            } else if named {
                continue;
            } else if backtick {
                // a long backtick span with no code characters is the writer's own prose, held to the English rule
                if span.split_whitespace().count() >= 8
                    && !span.contains(['(', '=', '/', '{'])
                    && !(words >= 1 && entry.is_none() && translated(span))
                {
                    outside.push(' ');
                    outside.push_str(span);
                }
            } else if words >= 1
                && span.split_whitespace().count() >= 8
                && (entry.is_some() || !translated(span))
            {
                quoted = Some("the user's message quoted");
            }
        }
        if entry.is_some() && GUESSED_READING.is_match(&outside)? {
            found.push((shown, "a guessed reading"));
        } else if foreign_words(&outside) >= 3 {
            found.push((shown, the_users.unwrap_or("not in English")));
        } else if let Some(why) = quoted {
            found.push((shown, the_users.unwrap_or(why)));
        }
    }
    Ok(found)
}

// a line that writes a Markdown file under the team folders
py_re!(
    TEAM_NOTE_TARGET,
    r#"(?:>>?|\btee\s+(?:-a\s+)?)\s*["']?(?:\S*\.ai-dev-team/|\$\{?TEAM_(?:WS|STATE)\}?/)\S*\.md\b"#
);
py_re!(HEREDOC_START, r#"(?<!<)<<(?!<)-?\s*["']?(\w+)["']?"#);
// an in-place edit of a team note: its whole line is judged, the replacement text included
py_re!(
    SED_INPLACE,
    concat!(
        r"\b(?:sed|perl)\s+(?:-[a-zA-Z]+\s+)*(?:-[a-zA-Z]*i\b|--in-place)",
        r"[^;&|]*?(?:\.ai-dev-team/|\$\{?TEAM_(?:WS|STATE)\}?/)[^\s;&|]*\.md\b"
    )
);
// the replacement of an `s/old/new/` expression: only the new text lands in the note
py_re!(SED_REPLACEMENT, r"\bs/(?:[^/\\]|\\.)*/((?:[^/\\]|\\.)*)/");
py_re!(
    ECHO_ARG,
    r#"\b(?:echo|printf)\s+(?:-[a-zA-Z]+\s+)*(.*?)\s*>>?\s*["']?(?:\S*\.ai-dev-team/|\$\{?TEAM_(?:WS|STATE)\}?/)\S*\.md"#
);
// a source tag that names the user, `(user)` or `(user, 15:40)`
py_re!(USER_TAG, r"\buser\b", "I");
// the text right before a quote that attributes it to the user: `user: "`, `(user, verbatim): "`, `the user said "`
py_re!(
    USER_QUOTE,
    concat!(
        r"(?:\buser\b|\bngười dùng\b)(?:\s*\([^)]*\))?\s*[:,]?\s*$|\([^)]*\buser\b[^)]*\)\s*:?\s*$",
        r"|\b(?:said|asked|wrote|verbatim|relayed)\s*[:,]?\s*$",
        r"|\buser(?:'s)?\s+(?:request|prompt|message|words)\s*[:,]?\s*$|(?:\bnói|\byêu cầu)\s*[:,]?\s*$"
    ),
    "I"
);

/// The first added comment line of an Edit / Write / MultiEdit on a code file that tells history, else None.
pub fn history_comment(data: &Data, root: &str) -> R<Option<String>> {
    let Some(target) = tool_target(data)? else {
        return Ok(None);
    };
    let lower = target.to_lowercase();
    if PROSE_EXT.iter().any(|e| lower.ends_with(e)) {
        return Ok(None);
    }
    let within = inside(&target, root)?;
    if within && in_team_dirs(&target, root)? {
        return Ok(None);
    }
    if !within && git_toplevel(&target).is_none() {
        return Ok(None);
    }
    let current = current_text(&target);
    let old = old_lines(data, &current)?;
    for line in py::py_splitlines(&edited_text(data, &current)?) {
        if old.contains(line) {
            continue;
        }
        if let Some(mark) = COMMENT_LINE.search(line)? {
            let start = mark.get(0).map(|m| m.start()).unwrap_or(0);
            if HISTORY_COMMENT.is_match(&line[start..])? {
                return Ok(Some(py::head_chars(py::py_strip(line), 160).to_string()));
            }
        }
    }
    Ok(None)
}

pub const RESTATE_REASON: &str = concat!(
    "ai-dev-team guard (BASE-6): this edit adds a comment that breaks the comment rule ({tag}: {why}): ",
    "{line!r}. A comment is written only where the ",
    "code hides a trap (a non-obvious invariant, a required order, an outside quirk), in at most 3 lines, and never ",
    "opens with the name of what it documents. Drop it, or keep only the trap sentence."
);

pub fn restating_comment(data: &Data, root: &str) -> R<Option<(String, String)>> {
    let Some(target) = tool_target(data)? else {
        return Ok(None);
    };
    let within = inside(&target, root)?;
    if within && in_team_dirs(&target, root)? {
        return Ok(None);
    }
    if !within && git_toplevel(&target).is_none() {
        return Ok(None);
    }
    let current = current_text(&target);
    let old: std::collections::HashSet<String> =
        old_lines(data, &current)?.iter().map(|l| l.trim().to_string()).collect();
    let text = edited_text(data, &current)?;
    let lines = crate::snippets::lines_of(&text);
    let hits = crate::snippets::restating(&target, &text, |n| {
        lines.get(n).is_some_and(|l| !old.contains(l.trim()))
    });
    Ok(hits.into_iter().next().map(|h| (h.tag.to_string(), h.text)))
}

// E2E-7: new lines of an e2e spec file may not add a fixed wait, a focused test or a forced action.
// Keep in step with BAD in snippets/lint.rs (its patterns up to `force`).
// Drafts under .ai-dev-team/**/qa-artifacts/ count as specs too; the path is matched relative to the repository.
py_re!(
    E2E_SPEC,
    r"(^|/)(e2e|playwright|cypress|integration_test)(/|$)|[._-](spec|test|e2e|cy)\.[cm]?[jt]sx?$|_test\.dart$"
);
py_re!(
    E2E_LINT,
    concat!(
        r"\bwaitForTimeout\s*\(|\bpage\.waitFor\s*\(\s*\d|\bcy\.wait\s*\(\s*\d",
        r"|\b(test|it|describe|context|suite)\.only\s*\(|(^|[^\w.])f(it|describe)\s*\(|\bsolo\s*:\s*true",
        r"|\.(click|dblclick|check|uncheck|fill|tap|hover|selectOption|press)\s*\([^)\n]*\bforce\s*:\s*true"
    )
);
py_re!(SPEC_COMMENT, r"\s*(//|\*|/\*|#)");
py_re!(CLEAN_SWITCH, r"\bAI_DEV_TEAM_(?:ARCHIVE_SETTLE_MIN|PROC_DIR)=");
pub const CLEAN_SWITCH_REASON: &str = concat!(
    "ai-dev-team guard (COST-22): AI_DEV_TEAM_ARCHIVE_SETTLE_MIN and AI_DEV_TEAM_PROC_DIR are for the plugin's own tests; ",
    "they switch off what keeps files changed minutes ago and a Claude config in use. Run the command without them."
);
pub const RM_REASON: &str = concat!(
    "ai-dev-team guard (BASE-13): this `rm` removes `{target}`, whose path is not known before the command runs. ",
    "Claude Code can stop such an `rm` with a permission prompt, which fails the command in an unattended session. ",
    "Write {fix}. A variable passes too when the same command set it once to a literal absolute path in a plain ",
    "statement of its own (`D=/tmp/x; rm …`), ahead of any loop, branch, group or function."
);
pub const E2E_REASON: &str = concat!(
    "ai-dev-team guard (E2E-7, qa-verification e2e-quality.md): this edit adds {line!r} to an e2e spec. Specs wait ",
    "for a visible condition or a response (expect(...).toBeVisible(), waitForResponse, pumpAndSettle), never a fixed ",
    "time; a focused test (.only, fit, fdescribe, solo: true) skips the rest of the suite; a forced action hides a real ",
    "overlap or disabled state. Rewrite the line that way."
);

/// The first added line of an Edit / Write / MultiEdit on an e2e spec file that E2E_LINT matches, else None.
pub fn e2e_lint_line(data: &Data, root: &str) -> R<Option<String>> {
    let Some(target) = tool_target(data)? else {
        return Ok(None);
    };
    let rel = if inside(&target, root)? {
        py::relpath(&target, root)?
    } else {
        target.clone()
    };
    if !E2E_SPEC.is_match(&rel)? {
        return Ok(None);
    }
    if ALLOWED_DIRS.contains(&py::first_part(&rel)) && !rel.contains("/qa-artifacts/") {
        return Ok(None);
    }
    let current = current_text(&target);
    let old = old_lines(data, &current)?;
    for line in py::py_splitlines(&edited_text(data, &current)?) {
        if old.contains(line) || SPEC_COMMENT.match_start(line)?.is_some() {
            continue;
        }
        if E2E_LINT.is_match(line)? {
            return Ok(Some(py::head_chars(py::py_strip(line), 160).to_string()));
        }
    }
    Ok(None)
}

// ---------------------------------------------------------------------------------------------------------------
// note times, spawns, the team Chrome

const NOTE_FILES: &[&str] = &["02_tasks.md", "decisions.md"];
py_re!(
    NOTE_TIME,
    r#"(?:^|\n|\\n|[/^|'\x22])[ \t]*-[ \t]+([01]\d|2[0-3]):([0-5]\d)\b"#
);
py_re!(
    NOTE_WRITE,
    r">>?|\btee\b|\b(?:perl|sed)\b[^\n]*\s-[A-Za-z]*i"
);
// minutes a literal note time may run ahead of the clock
const NOTE_SLACK: i64 = 2;
pub const TIME_REASON: &str = concat!(
    "ai-dev-team leader guard (dev-team SKILL, Progress to the user): a board note or decision line starts with a ",
    "time later than the clock now ({now}). Note times come from `date +%H:%M` run at that moment, never estimated: ",
    "write `- $(date +%H:%M) …` in an unquoted heredoc or echo, or run `date +%H:%M` first and use what it prints."
);

fn two_digits(text: &str) -> i64 {
    text.chars().fold(0, |acc, c| {
        acc * 10 + i64::from(c.to_digit(10).unwrap_or(0))
    })
}

/// A leader write to the board or decisions that adds a note line whose leading `HH:MM` is ahead of the clock.
///
/// Only times not already at the start of a line in the target file count, so moving or correcting an existing
/// line passes; earlier times (a verdict or user message recorded late) always pass. Returns the clock or None.
pub fn future_note_time(data: &Data, now: Option<f64>) -> R<Option<String>> {
    let ti = tool_input(data);
    let (text, targets) = if tool_is(data, "Bash") {
        let text = py::str_or(py::get(ti, "command")?, "")?.to_string();
        let names: Vec<&str> = NOTE_FILES
            .iter()
            .copied()
            .filter(|n| text.contains(n))
            .collect();
        if names.is_empty() || !NOTE_WRITE.is_match(&text)? {
            return Ok(None);
        }
        let targets: Vec<String> = ABS_PATH
            .findall1(&text)?
            .into_iter()
            .filter(|p| names.contains(&py::basename(p)))
            .collect();
        (text, targets)
    } else {
        let target = py::str_or(py::get(ti, "file_path")?, "")?.to_string();
        if !NOTE_FILES.contains(&py::basename(&target)) {
            return Ok(None);
        }
        let new = py::str_or(either(ti, "new_string", "content")?, "")?;
        let old = py::str_or(py::get(ti, "old_string")?, "")?;
        let text = new
            .split('\n')
            .filter(|line| !old.contains(line))
            .collect::<Vec<_>>()
            .join("\n");
        (text, vec![target])
    };
    let mut existing = String::new();
    for path in &targets {
        if let Ok(t) = py::read_text_ignore(path) {
            existing.push_str(&t);
        }
    }
    let clock = py::localtime(now.unwrap_or_else(py::now));
    let minute = i64::from(clock.hour * 60 + clock.min);
    for m in NOTE_TIME.finditer(&text)? {
        let (hour, mins) = (group(&m, 1), group(&m, 2));
        let ahead = (two_digits(hour) * 60 + two_digits(mins) - minute).rem_euclid(1440);
        if NOTE_SLACK < ahead && ahead < 720 {
            let line = pyre::dynamic(&format!(r"(?m)^[ \t]*-[ \t]+{hour}:{mins}\b"), "")?;
            if !line.is_match(&existing).map_err(|_| Fail)? {
                return Ok(Some(format!("{:02}:{:02}", clock.hour, clock.min)));
            }
        }
    }
    Ok(None)
}

pub const MODEL_REASON: &str = concat!(
    "ai-dev-team leader guard: every spawn of a team agent passes `model` explicitly, taken from the Model per role ",
    "table (dev-team SKILL); an omitted model inherits the session's model instead of the task's."
);
pub const RESUME_REASON: &str = concat!(
    "ai-dev-team leader guard (dev-team Phase 4, COST-16): task {task} already has developer notes at {notes}, so this ",
    "developer continues where the last one stopped, never from the start. Put the notes path in the brief with the ",
    "step to resume from (the notes' last done step, the `resume:` note of the board), then spawn again. Notes of an ",
    "older task that had the same ID mean the new task takes a new ID (technical-design board rules)."
);
py_re!(TASK_WORD, r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*");

/// A developer spawn whose description names a task with non-empty notes in the run's workspace and whose prompt
/// does not name that notes file. Returns (task, notes path) or None.
pub fn resume_denied(data: &Data, root: Option<&str>) -> R<Option<(String, String)>> {
    let ti = tool_input(data);
    let kind = py::str_of_or_empty(py::get(ti, "subagent_type")?);
    let Some(root) = root.filter(|r| !r.is_empty() && kind == "ai-dev-team:developer") else {
        return Ok(None);
    };
    let ws = py::join_all(&[root, ".ai-dev-team", "workspace"]);
    let prompt = py::str_of_or_empty(py::get(ti, "prompt")?);
    let description = py::str_of_or_empty(py::get(ti, "description")?);
    for m in TASK_WORD.finditer(&description)? {
        let parts: Vec<&str> = group(&m, 0).split('-').collect();
        // the longest leading part that has a notes file names the task; a suffix such as `-resume` is not part of it
        for n in (1..=parts.len()).rev() {
            let task = parts[..n].join("-");
            let notes = py::join(&ws, &format!("04_dev_{task}.md"));
            let Ok(size) = py::getsize(&notes) else {
                continue;
            };
            if size > 0 && !prompt.contains(&format!("04_dev_{task}.md")) {
                return Ok(Some((task, notes)));
            }
            break;
        }
    }
    Ok(None)
}

pub const NEW_WORK_REASON: &str = concat!(
    "ai-dev-team leader guard (dev-team Phase 0 step 7): your context is {k}k tokens, past ~250k, so this session starts ",
    "nothing new, and {what} is new. First, a task that is built or in review goes on now where an agent for it exists: ",
    "{resume} Without such an agent its review, qc or fix round may still be spawned. The rest stays on the board, ",
    "and the next session starts it. Once no agent runs, write the board's `resume:` note (dev-team ",
    "`references/hand-off.md` §1) and end the turn with a message that opens with `🔄`."
);

/// A row of a board table whose first column is `ID`. `open` is None when the table or the row does not tell the
/// status and the counts of fix rounds and quick passes for sure, else whether the task is in its first build.
struct BoardRow {
    id: String,
    open: Option<bool>,
    line: String,
}

fn first_build(header: &[&str], cells: &[&str]) -> Option<bool> {
    let cell = |name: &str| {
        let at = header.iter().position(|h| h.eq_ignore_ascii_case(name))?;
        cells.get(at).copied()
    };
    if header.len() != cells.len() {
        return None;
    }
    let status = cell("Status")?.to_lowercase();
    let fresh = ["todo", "in progress", "in-progress", "in_progress", "building"].iter().any(|s| status.starts_with(s));
    Some(fresh && ["Rounds", "QP"].iter().all(|n| cell(n).is_none_or(|c| ["", "0", "-"].contains(&c))))
}

/// The task rows of the board and its lines outside every table.
fn read_board(root: &str) -> (Vec<BoardRow>, Vec<String>) {
    let board = py::join_all(&[root, ".ai-dev-team", "workspace", "02_tasks.md"]);
    let text = py::read_text_ignore(&board).unwrap_or_default();
    let (mut rows, mut notes) = (Vec::new(), Vec::new());
    let mut header: Option<Vec<&str>> = None;
    for line in text.lines() {
        let Some(row) = line.trim_start().strip_prefix('|') else {
            header = None;
            notes.push(line.to_string());
            continue;
        };
        let row = row.trim_end();
        let cells = row.strip_suffix('|').unwrap_or(row).split('|');
        let cells: Vec<&str> = cells.map(|c| c.trim_matches([' ', '*', '`', '~'])).collect();
        match &header {
            None => header = Some(cells),
            Some(names) if names[0] == "ID" => rows.push(BoardRow {
                id: cells[0].to_string(),
                open: first_build(names, &cells),
                line: line.to_string(),
            }),
            Some(_) => {}
        }
    }
    (rows, notes)
}

/// The board tasks `text` names, in its order: the longest leading part of a word that is an ID of the board, so a
/// suffix such as `-resume` is not part of it.
fn named_tasks(text: &str, rows: &[BoardRow]) -> R<Vec<String>> {
    let mut found = Vec::new();
    for m in TASK_WORD.finditer(text)? {
        let parts: Vec<&str> = group(&m, 0).split('-').collect();
        let task = (1..=parts.len()).rev().map(|n| parts[..n].join("-")).find(|t| rows.iter().any(|r| r.id == *t));
        found.extend(task.filter(|t| !found.contains(t)));
    }
    Ok(found)
}

/// The first board task a developer spawn's description names, when that task has no developer notes yet.
fn new_task(data: &Data, root: &str) -> R<Option<String>> {
    let ti = tool_input(data);
    if py::str_of_or_empty(py::get(ti, "subagent_type")?) != "ai-dev-team:developer" {
        return Ok(None);
    }
    let description = py::str_of_or_empty(py::get(ti, "description")?);
    let Some(task) = named_tasks(&description, &read_board(root).0)?.into_iter().next() else {
        return Ok(None);
    };
    let file = format!("04_dev_{task}.md");
    let notes = py::join_all(&[root, ".ai-dev-team", "workspace", &file]);
    let started = py::getsize(&notes).is_ok_and(|size| size > 0);
    Ok((!started).then_some(task))
}

pub const PREPARE_QC_REASON: &str = concat!(
    "ai-dev-team leader guard (dev-team Phase 4 step 1, COST-19): {built} no qc spawned, so the check set would only be ",
    "written once the code is done. In this turn, for {each}: spawn the qc in prepare mode (description `Prepare QC ",
    "{first}`), or write why not as a board note: `- HH:MM {first} single-verifier: <reason>`, `- HH:MM {first} no qc ",
    "slot: <reason>` or, for a qc of an earlier session, `- HH:MM {first} qc already prepared`. Asked once per task."
);
py_re!(
    OTHER_MODE,
    concat!(
        r"\b(fix\w*|quick[ -]?pass|escalat\w*|rounds?|finish\w*|env|environment|docs?|documentation|design|wireframes?",
        r"|merg\w*|conflicts?|re-?baseline|bug|hotfix|rework)\b"
    ),
    "I"
);
py_re!(
    OTHER_MODE_BRIEF,
    concat!(
        r"\bmode\b\W{0,6}(fix|quick[ -]?pass|escalation|finish|env|ui design|bug|environment|docs?)\b",
        r"|\b(fix|quick[ -]?pass|escalation|finish|env|ui design|bug|environment|docs?)\W{1,4}(mode\b|task\b|T-?\d)"
    ),
    "I"
);
py_re!(SINGLE_VERIFIER, r"(?<!not )(?<!no )(?<!not a )\bsingle[- ]verifier\b", "I");
py_re!(NO_QC_SLOT, r"\bno qc slot\b", "I");
py_re!(LIGHT_ROUTE, r"\broute\W*:\W*((small change|layout complaint)\W+)?light\b", "I");
py_re!(TASK_SHAPED, r"\b[A-Z]{1,8}-?\d");
py_re!(NOT_YET, r"\b(not|never|to be|will be)\s+(yet\s+|be\s+)?(prepar|spawn|start|resum|runn)\w*", "I");
py_re!(QC_PREPARED, r"\b(PREPARED|PLAN_READY)\b");
py_re!(QC_WORD, r"\bqc\b", "I");
py_re!(QC_SURE, r"\b(prepar\w*|verify\w*|(spawned|started|resumed) at \d\d?:\d\d)\b", "I");
py_re!(QC_AT_WORK, r"\b(spawn\w*|resum\w*|start\w*|running|runs)\b", "I");
py_re!(QC_LATER, r"\b(not|no|never|later|after|waits?|until|once|queued|pending|at|when|gets)\b", "I");
py_re!(SPAWNED, r"\bspawned\b", "I");
py_re!(SIGN_OFF, r"\bsign[- ]?off\b", "I");
py_re!(MAX_VERIFIERS, r"^max_verifiers:\s*(\d+)", "M");

/// Whether the run's files say that `task` has its qc or gets none beside the developer: the check set in its folder
/// (a brief there is the leader's), its row, the route note of a light-tier run, or a note that names it.
fn qc_accounted(root: &str, task: &str, rows: &[BoardRow], notes: &[String]) -> R<bool> {
    let folder = py::join_all(&[root, ".ai-dev-team", "workspace", "qa-artifacts", task]);
    if py::listdir(&folder).unwrap_or_default().iter().any(|name| !name.starts_with("brief-")) {
        return Ok(true);
    }
    for row in rows.iter().filter(|r| r.id == task) {
        if SINGLE_VERIFIER.is_match(&row.line)? {
            return Ok(true);
        }
    }
    for note in notes {
        let named = named_tasks(note, rows)?;
        if named.is_empty() && LIGHT_ROUTE.is_match(note)? && !TASK_SHAPED.is_match(note)? {
            return Ok(true);
        }
        if !named.iter().any(|t| t == task) {
            continue;
        }
        if SINGLE_VERIFIER.is_match(note)? || NO_QC_SLOT.is_match(note)? {
            return Ok(true);
        }
        let note = NOT_YET.sub_str(note, "")?;
        if QC_PREPARED.is_match(&note)? {
            return Ok(true);
        }
        let spawned = SPAWNED.is_match(&note)?;
        for clause in note.split(['.', ';', ',', '|', '\u{2014}']) {
            let works = spawned || QC_AT_WORK.is_match(clause)?;
            if QC_WORD.is_match(clause)? && (QC_SURE.is_match(clause)? || (works && !QC_LATER.is_match(clause)?)) {
                return Ok(true);
            }
        }
    }
    Ok(false)
}

/// How many more verifiers may run. A machine without a recorded cap counts with the lowest one Phase 0 sets.
fn free_verifiers(root: &str, running: &[Running]) -> R<usize> {
    let local = read_optional(&py::join_all(&[root, ".ai-dev-team", "local.md"]))?.unwrap_or_default();
    let cap: usize = match MAX_VERIFIERS.search(&local)? {
        Some(m) => group(&m, 1).parse().unwrap_or(3),
        None => 3,
    };
    let busy = running.iter().filter(|a| !py::is_str(a.meta.get("agentType"), "ai-dev-team:developer")).count();
    Ok(cap.saturating_sub(busy))
}

/// The tasks a running developer builds for the first time while no qc was spawned for them, at most as many as
/// verifiers may still start. Whatever does not tell its task or mode for sure counts as fine, as does a turn that
/// hands off, reports, or could not spawn.
fn tasks_without_qc(data: &Data, root: &str, transcript: &str, running: &[Running]) -> R<Vec<String>> {
    let text = final_text(data, transcript)?;
    if py::py_lstrip(&text).starts_with(['🏁', '🔄', '✅', '⏳'])
        || hangup_state(data).as_deref() == Some("handoff")
        || running.iter().any(|a| py::is_str(a.meta.get("type"), "workflow"))
        || drain_denied(data)?.is_some()
    {
        return Ok(Vec::new());
    }
    let asked = py::read_text(&blocks_file(data)?).unwrap_or_default();
    let (rows, notes) = read_board(root);
    let mut tasks: Vec<String> = Vec::new();
    for agent in running.iter().filter(|a| py::is_str(a.meta.get("agentType"), "ai-dev-team:developer")) {
        let description = py::str_of_or_empty(agent.meta.get("description"));
        let mut named = named_tasks(&description, &rows)?;
        if named.len() != 1
            || asked.split_whitespace().any(|w| w.strip_prefix("qc:") == Some(&named[0]))
            || OTHER_MODE.is_match(&description)?
            || OTHER_MODE_BRIEF.is_match(py::head_chars(&agent_brief(&agent.log), 600))?
        {
            continue;
        }
        let task = named.remove(0);
        if rows.iter().filter(|r| r.id == task).all(|r| r.open == Some(true))
            && !tasks.contains(&task)
            && !qc_accounted(root, &task, &rows, &notes)?
        {
            tasks.push(task);
        }
    }
    if tasks.is_empty() {
        return Ok(tasks);
    }
    for (description, log) in spawned_agents(transcript, "ai-dev-team:qc")? {
        let mut named = named_tasks(&description, &rows)?;
        if named.is_empty() {
            named = named_tasks(&agent_brief(&log), &rows)?;
        }
        if named.is_empty() && !SIGN_OFF.is_match(&description)? {
            return Ok(Vec::new());
        }
        tasks.retain(|t| !named.contains(t));
    }
    tasks.sort_by_key(|t| rows.iter().position(|r| r.id == *t));
    tasks.truncate(free_verifiers(root, running)?);
    Ok(tasks)
}

/// The send-back for those tasks, once per task, or None.
fn prepare_qc_missing(data: &Data, root: &str, transcript: &str, running: &[Running]) -> R<Option<String>> {
    let mut asked = Vec::new();
    for task in tasks_without_qc(data, root, transcript, running)? {
        if may_block(data, &format!("qc:{task}"), 1)? {
            asked.push(task);
        }
    }
    Ok(asked.first().map(|first| {
        let (built, each) = match asked.len() {
            1 => (format!("{first} is being built and has"), "it"),
            _ => (format!("{} are being built and have", asked.join(", ")), "each of these tasks"),
        };
        fill(PREPARE_QC_REASON, &[("built", &built), ("each", each), ("first", first)])
    }))
}

/// A Workflow call that goes on with an earlier run: only the session that started the run can resume it.
fn resumes_workflow(data: &Data) -> R<bool> {
    Ok(tool_is(data, "Workflow") && py::truthy(py::get(tool_input(data), "resumeFromRunId")?))
}

fn resume_agents(root: &str) -> String {
    fill(RESUME_AGENTS, &[("bin", &team_bin()), ("root", root)])
}

/// A leader past CONTEXT_LIMIT starts no Workflow run and no developer for a task without notes, so the running
/// agents drain. Only where the launcher can restart the session and the Stop reminder, which lifts this, is still
/// to come (stop_check sends none while hotfix_active). Returns the deny text, or None.
pub fn new_work_denied(data: &Data, root: &str) -> R<Option<String>> {
    if launcher_switch().is_none() || hotfix_active(data, None) || handoff_reminded(data)? {
        return Ok(None);
    }
    let what = if tool_is(data, "Workflow") {
        "a Workflow run".to_string()
    } else {
        match new_task(data, root)? {
            Some(task) => format!("{task} (a task with no developer notes yet)"),
            None => return Ok(None),
        }
    };
    let size = transcript_context(&py::str_of_or_empty(data.get("transcript_path")))?;
    if size < CONTEXT_LIMIT {
        return Ok(None);
    }
    let k = size.div_euclid(1000).to_string();
    Ok(Some(fill(NEW_WORK_REASON, &[("k", &k), ("what", &what), ("resume", &resume_agents(root))])))
}

/// A leader Agent call for an ai-dev-team agent without an explicit model.
pub fn spawn_denied(data: &Data) -> R<bool> {
    let ti = tool_input(data);
    let kind = py::str_of_or_empty(py::get(ti, "subagent_type")?);
    Ok(kind.starts_with("ai-dev-team:") && !py::truthy(py::get(ti, "model")?))
}

pub const TEAM_CHROME_REASON: &str = concat!(
    "ai-dev-team leader guard (COST-5, dev-team final report): this project's team Chrome still runs at the final ",
    "report. Close it first: `$TEAM_BIN/team-browser.sh stop` (with TEAM_STATE exported; the profile keeps its ",
    "sign-ins and the next check starts it again), then send the report."
);

fn process_lines() -> R<String> {
    use std::process::{Command, Stdio};
    let mut child = Command::new("ps")
        .args(["-ww", "-eo", "args="])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|_| Fail)?;
    let mut stdout = child.stdout.take().ok_or(Fail)?;
    let reader = std::thread::spawn(move || {
        let mut buf = Vec::new();
        let _ = std::io::Read::read_to_end(&mut stdout, &mut buf);
        buf
    });
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) if std::time::Instant::now() < deadline => {
                std::thread::sleep(std::time::Duration::from_millis(10))
            }
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(Fail);
            }
        }
    }
    let bytes = reader.join().map_err(|_| Fail)?;
    let text = String::from_utf8(bytes).map_err(|_| Fail)?;
    Ok(if text.contains('\r') {
        text.replace("\r\n", "\n").replace('\r', "\n")
    } else {
        text
    })
}

/// True when the team Chrome whose profile the run's state names (written by team-browser.sh start) runs: its main
/// process is matched by the profile path, never by a pid file, so a reused pid is never taken for it.
pub fn team_chrome_running(root: &str) -> R<bool> {
    let Some(text) = read_optional(&py::join_all(&[root, ".ai-dev-team", "team-chrome"]))? else {
        return Ok(false);
    };
    let profile = py::py_strip(&text);
    if profile.is_empty() {
        return Ok(false);
    }
    let out = process_lines()?;
    let flag = format!("--user-data-dir={profile} ");
    Ok(py::py_splitlines(&out)
        .iter()
        .any(|line| format!("{line} ").contains(&flag) && !line.contains("--type=")))
}

pub const CHECKPOINT_REASON: &str = concat!(
    "ai-dev-team leader guard (dev-team SKILL, Unattended runs, Watchdog): agents of this session are still ",
    "running and no checkpoint is armed, so nothing wakes you if one hangs. Before ending the turn arm one ",
    "checkpoint: ScheduleWakeup (delaySeconds ~300, prompt `watchdog checkpoint: check running agents, post the ",
    "board line`). At each checkpoint an agent with no new output for ~20 minutes, or a test or ",
    "build older than its timeout, is stuck — stop it and brief a fresh agent from its notes."
);
pub const END_CLEAN_REASON: &str = concat!(
    "ai-dev-team leader guard (COST-22, COST-39, dev-team Phase 6): the final report goes out without the end-of-run ",
    "cleanup, or that call failed or cleaned another folder. Run `\"{bin}/rule-checks.sh\" end-clean \"{root}\" --fix` ",
    "now, its last output line kept (the run's build output and leaked processes go, however much disk is free); what ",
    "it could not remove goes through `disk --fix` or `clean-task`, never a hand-written `rm` or a step for the user. ",
    "Then send the 🏁 report with the space it freed."
);

pub const DIGEST_REASON: &str = concat!(
    "ai-dev-team leader guard (COST-22, dev-team Phase 6): every row of {board} is finished, but the batch's digest ",
    "entry was not written since the last 🏁 report. Write or update this batch's entry in {history} with the Edit or ",
    "Write tool (format: dev-team `references/team-paths.md` §6), then send the report."
);

pub const DOUBT_REASON: &str = concat!(
    "ai-dev-team leader guard (COST-22, dev-team Phase 6): no row of the boards is plainly open, but these rows do not ",
    "read as finished, so the batch's digest entry is not asked for and nothing of it is cleaned: {rows}. On the board, ",
    "{fix}. Then send the report."
);

/// Whether every task row of the workspace's boards is finished, with at least one, and the rows that alone stand
/// against that: no row is plainly open, but the status of these does not read as finished.
fn batch_finished(root: &str) -> R<(bool, Vec<String>)> {
    let ws = py::join_all(&[root, ".ai-dev-team", "workspace"]);
    let (mut finished, mut doubts) = (0, Vec::new());
    for name in py::listdir(&ws)? {
        if name == "02_tasks.md" || is_second_board(&name) {
            let text = py::read_text_ignore(&py::join(&ws, &name)).map_err(|_| Fail)?;
            let (done, open, doubt) = crate::snippets::row_states(&text);
            if open > 0 {
                return Ok((false, Vec::new()));
            }
            finished += done;
            doubts.extend(doubt);
        }
    }
    Ok((finished > 0 && doubts.is_empty(), doubts))
}

const DIGEST: &str = "memory/history.md";

/// Whether a tool call in the transcript writes the digest.
fn writes_digest(block: &Data) -> R<bool> {
    let input = py::or_dict(block.get("input"));
    if ["Write", "Edit", "MultiEdit"].iter().any(|n| py::is_str(block.get("name"), n)) {
        return Ok(py::str_of_or_empty(py::get(input, "file_path")?).ends_with(DIGEST));
    }
    if !py::is_str(block.get("name"), "Bash") {
        return Ok(false);
    }
    let command = py::str_of_or_empty(py::get(input, "command")?);
    let assigned = assignments(&command)?;
    Ok(command_writes(&command, "", &assigned)?.iter().any(|t| t.ends_with(DIGEST))
        || (inline_code_writes(&command)? && command.contains(DIGEST)))
}

/// The digest exists and was written after the previous 🏁 report.
fn digest_written(root: &str, transcript: &str) -> R<bool> {
    let events = report_events(transcript, &["history.md"], |b, _| Ok(writes_digest(b).unwrap_or(false)))?;
    Ok(since_final(events) && py::isfile(&py::join_all(&[root, ".ai-dev-team", DIGEST])))
}

pub const PRUNE_REASON: &str = concat!(
    "ai-dev-team leader guard (COST-22): the archive folder {left} is still on disk and no prune of this session ran on ",
    "{state} since it was archived, or since the 5 minutes after its last change, in which a prune leaves it alone. Run ",
    "`\"{bin}/rule-checks.sh\" prune-archives \"{state}\"` once, in the foreground with its last output line kept, then ",
    "repeat this call: it deletes every archive whole, committed or not, so first move out what an open row still needs. ",
    "What it keeps and names blocks nothing after that."
);

/// When the folder itself last changed; a rename counts, where the system records it.
fn folder_changed(meta: &std::fs::Metadata) -> f64 {
    #[cfg(unix)]
    return std::os::unix::fs::MetadataExt::ctime(meta) as f64;
    #[cfg(not(unix))]
    meta.modified()
        .ok()
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map_or(0.0, |d| d.as_secs_f64())
}

/// A call that starts agents of the team: a spawn of one, or a Workflow run.
fn starts_team_work(data: &Data) -> R<bool> {
    let kind = py::str_of_or_empty(py::get(tool_input(data), "subagent_type")?);
    Ok(tool_is(data, "Workflow") || kind.starts_with("ai-dev-team:"))
}

/// An archive that waits for a prune of the session, for a call that starts team agents.
pub fn unpruned_archive(data: &Data, root: &str) -> R<Option<String>> {
    if !starts_team_work(data)? {
        return Ok(None);
    }
    let state = py::join(root, ".ai-dev-team");
    let mut archives: Vec<(String, f64)> = Vec::new();
    for name in py::listdir(&state)? {
        if ARCHIVE_STAMP.fullmatch(&name)? {
            if let Ok(meta) = std::fs::symlink_metadata(py::join(&state, &name)) {
                if meta.is_dir() {
                    archives.push((name, folder_changed(&meta)));
                }
            }
        }
    }
    if archives.is_empty() {
        return Ok(None);
    }
    archives.sort_by(|a, b| a.0.cmp(&b.0));
    let transcript = py::str_of_or_empty(data.get("transcript_path"));
    Ok(unpruned(&transcript, root, &archives, archive_settle())?.map(|n| py::join(&state, n)))
}

pub const LEFTOVER_REASON: &str = concat!(
    "ai-dev-team leader guard (COST-22, dev-team `references/team-paths.md` §6): {left} is left of an old batch. Run ",
    "`\"{bin}/rule-checks.sh\" prune-archives \"{state}\" --close`, then go on: it finishes an interrupted close and makes ",
    "a lone board 02_tasks.md. With several boards (here: {boards}) add the one this session works from as the last ",
    "argument, or `all` when none of them runs: the others close once their open rows are on 02_tasks.md. It moves nothing ",
    "it cannot read for sure and names the lines to fix. While another session still works from a board, add the note `- in ",
    "use: <session>, <HH:MM>` to it instead: spawns go on for 30 minutes, and a 🏁 report names each board that stays."
);

fn left_boards(root: &str) -> R<Vec<String>> {
    let ws = py::join_all(&[root, ".ai-dev-team", "workspace"]);
    Ok(py::listdir(&ws)?.iter().filter(|n| is_second_board(n)).map(|n| py::join(&ws, n)).collect())
}

fn leftover_reason(root: &str, left: &str) -> String {
    let state = py::join(root, ".ai-dev-team");
    let mut boards = py::listdir(&py::join(&state, "workspace")).unwrap_or_default();
    boards.retain(|n| n == "02_tasks.md" || is_second_board(n));
    boards.sort();
    fill(LEFTOVER_REASON, &[("left", left), ("state", &state), ("bin", &team_bin()), ("boards", &boards.join(", "))])
}

/// The folder of a close that did not end.
fn unfinished_close(root: &str) -> Option<String> {
    Some(py::join_all(&[root, ".ai-dev-team", "closing"])).filter(|p| py::isdir(p))
}

/// What a close still has to end, for a call that starts team agents. A second board waits while something can be using
/// it: an agent of this session or a Workflow run of any goes on, another session or its agent wrote its transcript
/// lately, a board says it is in use, or the notes of a task only that board lists changed lately.
pub fn leftover_board(data: &Data, root: &str) -> R<Option<String>> {
    if !starts_team_work(data)? {
        return Ok(None);
    }
    if let Some(closing) = unfinished_close(root) {
        return Ok(Some(closing));
    }
    let ws = py::join_all(&[root, ".ai-dev-team", "workspace"]);
    let boards = left_boards(root)?;
    let transcript = py::str_of_or_empty(data.get("transcript_path"));
    let main = py::join(&ws, "02_tasks.md");
    if boards.is_empty()
        || boards.iter().chain([&main]).any(|b| crate::snippets::in_use(b))
        || !running_agents(&transcript)?.is_empty()
        || workflow_runs(&transcript)?
    {
        return Ok(None);
    }
    let recent = |path: &str| -> R<bool> { Ok(py::now() - py::getmtime(path)? < RECENT) };
    let sessions = py::dirname(&transcript).to_string();
    let own = py::basename(&transcript).trim_end_matches(".jsonl");
    for name in py::listdir(&sessions)? {
        if name.trim_end_matches(".jsonl") == own {
            continue;
        }
        let path = py::join(&sessions, &name);
        let agents = py::join(&path, "subagents");
        let files = if name.ends_with(".jsonl") {
            vec![path]
        } else {
            py::listdir(&agents).unwrap_or_default().iter().filter(|n| n.ends_with(".jsonl")).map(|n| py::join(&agents, n)).collect()
        };
        for file in files {
            if recent(&file)? {
                return Ok(None);
            }
        }
        if !name.ends_with(".jsonl") && workflow_runs(&format!("{}.jsonl", py::join(&sessions, &name)))? {
            return Ok(None);
        }
    }
    let rows = |path: &str| py::read_text_ignore(path).unwrap_or_default();
    let current = rows(&main);
    let old: String = boards.iter().map(|b| rows(b)).collect();
    for name in &py::listdir(&ws)? {
        let Some(id) = name.strip_prefix("04_dev_").and_then(|n| n.strip_suffix(".md")) else {
            continue;
        };
        let cell = format!("| {id} |");
        if old.contains(&cell) && !current.contains(&cell) && recent(&py::join(&ws, name))? {
            return Ok(None);
        }
    }
    Ok(boards.into_iter().next())
}

pub const BOARD_REASON: &str = concat!(
    "ai-dev-team guard (COST-22, technical-design board rules): {file} would be a second board, which keeps the batch ",
    "from ever closing. Add the rows to {board} with the Edit tool (new IDs; `02_tasks-log.md` holds old notes); a new, ",
    "unrelated request closes the batch instead (dev-team Phase 0 step 3)."
);

/// The second board file a Write, Edit or shell write would create in a workspace; an existing one stays editable.
pub fn second_board(data: &Data, root: &str) -> R<Option<String>> {
    let targets = if tool_is(data, "Bash") {
        let command = command_of(data)?;
        if !command.contains("02_tasks") {
            return Ok(None);
        }
        // `touch` creates its files too, and only here does that count as a write
        let command = &command.replace("touch ", "truncate ");
        let state = py::join(root, ".ai-dev-team");
        let mut assigned = assignments(command)?;
        for (name, value) in [("TEAM_WS", py::join(&state, "workspace")), ("TEAM_STATE", state)] {
            if assigned.get(name).map_or(true, |v| v.contains('$')) {
                assigned.insert(name.into(), value);
            }
        }
        command_writes(command, &project_cwd(data)?, &assigned)?
    } else {
        tool_target(data)?.into_iter().collect()
    };
    Ok(targets.into_iter().find(|t| {
        py::dirname(t).ends_with("/.ai-dev-team/workspace")
            && is_second_board(py::basename(t))
            && !t.contains(['$', '*'])
            && !py::exists(t)
    }))
}

/// How often one check sends back a 🏁 report, whatever its wording, until one goes out.
const FINAL_MAX_BLOCKS: usize = 3;

fn blocks_file(data: &Data) -> R<String> {
    Ok(py::join(&py::gettempdir()?, &format!("ai-dev-team-final-{}", session(data))))
}

/// Counts one more send-back of a 🏁 report by `check`; False when it has had `max` of them already.
fn may_block(data: &Data, check: &str, max: usize) -> R<bool> {
    let path = blocks_file(data)?;
    let stored = py::read_text(&path).unwrap_or_default();
    let more = stored.split_whitespace().filter(|w| *w == check).count() < max;
    Ok(more && py::write_text(&path, &format!("{stored}{check}\n")).is_ok())
}

/// The lines of a blocks file but those that open with `mark`.
fn without(kept: &str, mark: &str) -> String {
    kept.split_inclusive('\n').filter(|line| !line.starts_with(mark)).collect()
}

/// Whether the clean-up ran and the digest was written for the report that goes out now.
fn steps_done(kept: &str, root: &str, transcript: &str) -> R<(bool, bool)> {
    Ok((
        kept.contains("ok:clean\n") || end_clean_ran(transcript, root)?,
        kept.contains("ok:digest\n") || digest_written(root, transcript)?,
    ))
}

/// Whether the leader started or resumed an agent after its previous 🏁 report.
fn team_work_since_report(transcript: &str) -> R<bool> {
    let tools = ["Agent", "Workflow", "SendMessage"];
    let hints = tools.map(|t| format!("\"{t}\""));
    let hints: Vec<&str> = hints.iter().map(String::as_str).collect();
    Ok(since_final(report_events(transcript, &hints, |b, _| {
        Ok(tools.iter().any(|t| py::is_str(b.get("name"), t)))
    })?))
}

/// A 🏁 report that passed its checks and is sent back for the hand-off: its steps count for the next report too,
/// unless team work comes between the two.
fn keep_steps_for_hand_off(data: &Data, root: &str, transcript: &str) -> R<()> {
    if !py::py_lstrip(&final_text(data, transcript)?).starts_with('🏁') {
        return Ok(());
    }
    let counted = blocks_file(data)?;
    let kept = py::read_text(&counted).unwrap_or_default();
    let (cleaned, written) = steps_done(&kept, root, transcript)?;
    let mut steps = without(&kept, "ok:");
    for (step, done) in [("handed:clean\n", cleaned), ("handed:digest\n", written)] {
        if done {
            steps.push_str(step);
        }
    }
    py::write_text(&counted, &steps)
}

/// The 🏁 report checks: team Chrome closed, end-clean run, digest of a finished batch written, a board that stays
/// named. They also run on a stop the hook already sent back, since a hang-up send-back keeps stop_hook_active on for
/// the rest of the work. Returns True when sent back.
fn final_checks(data: &Data, root: &str, transcript: &str, out: &mut Out) -> R<bool> {
    let text = final_text(data, transcript)?;
    if !py::py_lstrip(&text).starts_with('🏁') {
        return Ok(false);
    }
    let state = py::join(root, ".ai-dev-team");
    let unnamed = left_boards(root)?.into_iter().find(|p| !text.contains(py::basename(p)));
    let left = unfinished_close(root).or(unnamed);
    // a report sent back is the next one's "previous report" in the transcript, so a step seen done is kept here
    let counted = blocks_file(data)?;
    let mut kept = py::read_text(&counted).unwrap_or_default();
    if kept.contains("handed:") {
        kept = if team_work_since_report(transcript)? {
            without(&kept, "handed:")
        } else {
            kept.replace("handed:", "ok:")
        };
        py::write_text(&counted, &kept)?;
    }
    let (cleaned, written) = steps_done(&kept, root, transcript)?;
    let (finished, doubts) = if written { (false, Vec::new()) } else { batch_finished(root)? };
    let reason = if team_chrome_running(root)? && may_block(data, "chrome", FINAL_MAX_BLOCKS)? {
        TEAM_CHROME_REASON.to_string()
    } else if !cleaned && may_block(data, "clean", FINAL_MAX_BLOCKS)? {
        fill(END_CLEAN_REASON, &[("bin", &team_bin()), ("root", root)])
    } else if left.is_some() && may_block(data, "board", FINAL_MAX_BLOCKS)? {
        leftover_reason(root, &left.unwrap_or_default())
    } else if !doubts.is_empty() && may_block(data, "doubt", FINAL_MAX_BLOCKS)? {
        fill(DOUBT_REASON, &[("rows", &doubts.join(", ")), ("fix", crate::snippets::DOUBT_FIX)])
    } else if finished && may_block(data, "digest", FINAL_MAX_BLOCKS)? {
        let board = py::join_all(&[&state, "workspace", "02_tasks.md"]);
        fill(DIGEST_REASON, &[("board", &board), ("history", &py::join(&state, DIGEST))])
    } else {
        return Ok(false);
    };
    let mut steps = py::read_text(&counted).unwrap_or_default();
    for (step, done) in [("ok:clean\n", cleaned), ("ok:digest\n", written)] {
        if done && !steps.contains(step) {
            steps.push_str(step);
        }
    }
    let _ = py::write_text(&counted, &steps);
    out.block(&reason);
    Ok(true)
}

/// Stop hook: the leader may not end a turn with agents running and no checkpoint armed, nor with a task in build
/// whose qc prepares nothing.
pub fn stop_check(data: &Data, out: &mut Out) -> R<()> {
    let transcript = py::str_or(data.get("transcript_path"), "")?;
    if !transcript.ends_with(".jsonl") || !leading_run(data, true)? {
        return Ok(());
    }
    if py::truthy(data.get("stop_hook_active")) {
        if let Some(root) = find_run_root(data)? {
            if !guard_off(&root)?
                && !hotfix_active(data, None)
                && running_work(data, transcript)?.is_empty()
            {
                final_checks(data, &root, transcript, out)?;
            }
        }
        return Ok(());
    }
    // the same lookup as PreToolUse
    let Some(root) = find_run_root(data)? else {
        return Ok(());
    };
    if guard_off(&root)? || hotfix_active(data, None) {
        return Ok(());
    }
    let agents = running_work(data, transcript)?;
    if agents.is_empty() {
        if final_checks(data, &root, transcript, out)? {
            return Ok(());
        }
        if handoff_nudge(data, transcript, out)? {
            keep_steps_for_hand_off(data, &root, transcript)?;
        }
        return Ok(());
    }
    let mut reasons = Vec::new();
    if !checkpoint_armed(transcript)? {
        reasons.push(format!("{CHECKPOINT_REASON} Running: {}.", join_names(&agents, 6)?));
    }
    // an unreadable agent file never lifts the checkpoint rule
    reasons.extend(prepare_qc_missing(data, &root, transcript, &agents).unwrap_or_default());
    if !reasons.is_empty() {
        out.block(&reasons.join("\n\n"));
    }
    Ok(())
}

// ---------------------------------------------------------------------------------------------------------------
// hang-up mode: the Stop check and the permission answers

py_re!(
    ASKS_USER,
    r"\?\s*(?:\*+|`+|\)+)?\s*$|^\s*(?:\*\*)?(?:needs your decision|cần (?:anh|bạn|chị|em) (?:quyết|chọn|xác nhận|trả lời))",
    "IM"
);
// a mid-run message that parks work on the away user, wherever it stands in the message
py_re!(
    WAITS_ON_USER,
    concat!(
        r"\b(?:chờ|đợi) (?:anh|bạn|chị|em|user|người dùng) (?:quyết|chọn|xác nhận|duyệt|trả lời)",
        r"|\bwaiting (?:for|on) (?:your|the user'?s?) (?:decision|answer|approval|confirmation|reply)",
        r"|\byou (?:need|have) to (?:decide|choose|confirm|approve)\b"
    ),
    "I"
);
py_re!(
    NEGATED_BEFORE,
    r"\b(?:no|nothing|none|không(?: còn| có)?(?: gì| mục nào| việc nào)?)\s+(?:[^\s,.;:!?]+\s+){0,3}$",
    "I"
);

/// Whether the message parks work on the user, a negated phrase ("nothing is waiting for your decision") aside.
fn waits_on_user(text: &str) -> R<bool> {
    for caps in WAITS_ON_USER.finditer(text)? {
        let Some(m) = caps.get(0) else { continue };
        if !NEGATED_BEFORE.is_match(&text[..m.start()])? {
            return Ok(true);
        }
    }
    Ok(false)
}
py_re!(
    LEFT_HEADING,
    concat!(
        r"^[\s#>*\-\d.]*(?:\*\*)?(?:(?:open |follow-up )?proposals?|suggestions?|recommendations?|next steps?|follow-?ups?",
        r"|remaining(?: items| work)?+|open items?|deferred|not done|đề xuất|gợi ý(?: tiếp theo)?|(?:việc )?còn lại",
        r"|(?:việc |các mục )?chưa làm)\b(?![\s\d]*(?:applied|done|run|đã)\b)(?![\s*:—-]*[(_]?(?:none|nothing|n/a|0|không có|không còn)(?![^\W_]))"
    ),
    "I"
);
py_re!(
    LEFT_PHRASE,
    concat!(
        r"\b\d+ (?:mục|việc) chưa làm|\b(?:left )?for you to (?:decide|choose|pick)\b",
        r"|\bwhen you(?:\'re| are)? back,? (?:please )?(?:decide|choose|pick)\b",
        r"|\b(?:để|chờ) (?:anh|bạn|chị|em) (?:quyết|chọn)|\bquay lại,? (?:hãy )?chọn\b",
        r"|\b(?:want me to|shall (?:i|we)|should (?:i|we)|do you want|would you like|if you(?:\'d| would)? (?:like|want),? i can",
        r"|let me know if)\b",
        r"|\b(?:có muốn|muốn tôi|có cần tôi|nếu (?:anh|bạn|chị|em) muốn)\b|\blàm tiếp\b[^\n]*\?"
    ),
    "I"
);
py_re!(
    LEFT_EXEMPT,
    r"\b(?:held|blocked|needs user)\b|giữ (?:lại|chờ)|bị chặn|đã (?:làm|chạy|xong|sửa)",
    "I"
);
py_re!(CLOSING_QUESTION, r"\?[\s*`)]*$");
/// More than FINAL_MAX_BLOCKS: each round may be real work the last report left.
pub const LEFT_MAX_BLOCKS: usize = 10;

pub const HANGUP_ASK_REASON: &str = concat!(
    "ai-dev-team hang-up: the user is away and no question may reach them until /iam-back. Take the Recommended ",
    "option yourself, log it in decisions.md (`confirm-on-return` when it narrows access or is hard to undo) and go on; ",
    "an outward or irreversible step is added to `held for user:` on the board instead. What the user meant by their ",
    "words is never guessed (BASE-52): that part waits as `blocked: needs user` on the board and other work goes on."
);
pub const HANGUP_STOP_QUESTION: &str = concat!(
    "ai-dev-team hang-up: this turn asks the user or lists work waiting on them, but they are away until /iam-back. ",
    "Do not ask: take the Recommended option for each reversible in-project choice, log it in decisions.md and go on ",
    "in this turn. Decisions already logged are not waiting; an outward or irreversible step stays only on the ",
    "board's `held for user:` line and a point whose meaning only the user knows (BASE-52) only as `blocked: needs ",
    "user`, never in a progress message."
);
pub const HANGUP_STOP_HANDOFF: &str = concat!(
    "ai-dev-team hang-up: the /hangs-up hand-off is still open and this turn ends without the ready message, so hang-up ",
    "mode never switches on and the user is not told. If nothing needs the user any more, end with the ready message ",
    "now, opening with `✅`, in the user's language; if an answer is still missing, end with that question instead."
);
pub const HANGUP_STOP_IDLE: &str = concat!(
    "ai-dev-team hang-up: the turn ends with nothing running and no checkpoint armed. Start the next ready task, or arm ",
    "a checkpoint (ScheduleWakeup) while agents work; end idle only with the final report, which opens with `🏁`."
);
pub const HANGUP_STOP_LEFTOVERS: &str = concat!(
    "ai-dev-team hang-up (`ai-dev-team:hangs-up` → Keep working): this 🏁 report leaves proposals, not-done work or an ",
    "offer of more work for the user to pick, but they are away until ",
    "/iam-back and the session would sit idle. Open every follow-up that stays inside the project and can be undone ",
    "(leftover findings, defects found, polish, test or guard fixes, cleanup of the run's build output and leftover ",
    "processes) as a task with the Recommended option, log it in `decisions.md` and run it; only steps that ",
    "`references/hang-up.md` item 5 never decides while away go under `held for user`. A new decision takes the ",
    "Recommended option, never waits for the user's return, except what the user meant by their words (BASE-52, ",
    "`blocked: needs user`). Held steps and blocked tasks go on lines that say ",
    "`held for user` or `blocked: needs user`. The next 🏁 report is checked the same way."
);
pub const HANGUP_HOLD: &str = concat!(
    "ai-dev-team hang-up: an outward or out-of-project step is never approved for the user while they are away. ",
    "Add it once to `held for user:` on the board and continue with other work."
);

/// The first line of a 🏁 report that leaves in-project work or an offer of more work for the away user (a closing
/// question included), or ''.
pub fn left_for_user(text: &str) -> R<String> {
    let lines: Vec<&str> = py::py_splitlines(text)
        .into_iter()
        .filter(|l| !py::py_strip(l).is_empty())
        .collect();
    for line in &lines {
        if LEFT_EXEMPT.is_match(line)? {
            continue;
        }
        if LEFT_HEADING.match_start(line)?.is_some() || LEFT_PHRASE.is_match(line)? {
            return Ok(py::head_chars(py::py_strip(line), 160).to_string());
        }
    }
    if let Some(last) = lines.last() {
        if lines.len() > 1 && CLOSING_QUESTION.is_match(last)? && !LEFT_EXEMPT.is_match(last)? {
            return Ok(py::head_chars(py::py_strip(last), 160).to_string());
        }
    }
    Ok(String::new())
}

/// Hang-up mode's own end-of-turn check. Hand-off: a message opening with ✅ switches the mode on; one that neither does
/// that nor waits on the user is sent back once. Active: so is a turn that ends with a question or idle; a 🏁 report
/// that leaves work for the user to pick up to LEFT_MAX_BLOCKS times, also on a stop the hook already sent back.
pub fn hangup_stop(data: &Data, out: &mut Out) -> R<bool> {
    let Some(state) = hangup_state(data) else {
        return Ok(false);
    };
    let transcript = py::str_or(data.get("transcript_path"), "")?;
    if !transcript.ends_with(".jsonl") {
        return Ok(false);
    }
    let text = final_text(data, transcript)?;
    let tail = py::tail_chars(py::py_strip(&text), 600).to_string();
    let opened = py::py_lstrip(&text);
    if state == "handoff" {
        if opened.starts_with('✅') {
            write_hangup(data, "active")?;
            return Ok(false);
        }
        if py::truthy(data.get("stop_hook_active"))
            || opened.starts_with('⏳')
            || (!tail.is_empty() && ASKS_USER.is_match(&tail)?)
        {
            return Ok(false);
        }
        out.block(HANGUP_STOP_HANDOFF);
        return Ok(true);
    }
    let left = if opened.starts_with('🏁') {
        left_for_user(&text)?
    } else {
        String::new()
    };
    // before the stop_hook_active test, so a report sent back once is checked again; the count ends a loop
    if !left.is_empty() && may_block(data, "left", LEFT_MAX_BLOCKS)? {
        out.block(&format!("{HANGUP_STOP_LEFTOVERS} Matched line: \"{left}\""));
        return Ok(true);
    }
    if py::truthy(data.get("stop_hook_active")) {
        return Ok(false);
    }
    if !opened.starts_with('🏁')
        && ((!tail.is_empty() && ASKS_USER.is_match(&tail)?) || waits_on_user(&text)?)
    {
        out.block(HANGUP_STOP_QUESTION);
        return Ok(true);
    }
    if opened.starts_with('🏁') || opened.starts_with('🔄') {
        return Ok(false);
    }
    if running_work(data, transcript)?.is_empty() && !checkpoint_armed(transcript)? {
        if leading_run(data, true)? && handoff_nudge(data, transcript, out)? {
            return Ok(true);
        }
        out.block(HANGUP_STOP_IDLE);
        return Ok(true);
    }
    Ok(false)
}

fn project_cwd(data: &Data) -> R<String> {
    let cwd = match data.get("cwd") {
        Some(v) if py::truthy(Some(v)) => py::str_or(Some(v), "")?.to_string(),
        _ => py::getcwd()?,
    };
    py::abspath(&cwd)
}

fn project_root(data: &Data) -> R<String> {
    let cwd = project_cwd(data)?;
    Ok(git_toplevel(&py::join(&cwd, ".")).unwrap_or(cwd))
}

py_re!(
    OUTWARD_BASH,
    concat!(
        r"\bgit\s+push\b|\bgh\s+(?:pr\s+(?:create|merge|close|comment|edit|review)|release|repo\s+(?:create|delete)",
        r"|issue\s+(?:create|close|comment|edit)|api\s+graphql\b[^|;&\n]*(?:\bmutation\b|--input\b)",
        r"|api\s+(?!graphql\b)[^|;&\n]*\s(?:-X\s*(?:POST|PUT|PATCH|DELETE)|-[fF]\b|--field\b|--raw-field\b|--input\b))",
        r"|\bsudo\b|\b(?:npm|pnpm|yarn)\s+publish\b",
        r"|\bcargo\s+publish\b|\bkubectl\s+(?:apply|delete|edit|patch|scale|rollout)\b|\bhelm\s+(?:install|upgrade|uninstall)\b",
        r"|\bterraform\s+(?:apply|destroy)\b|\bdocker\s+push\b|\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*\s+(?:-\S+\s+)*(?:/|~|\$HOME)\s*(?:$|[;&|])",
        // network writes and remote copies: an upload or a write method, a copy to `host:`, a remote shell command
        r#"|\bcurl\b[^|;&\n]*\s(?:-[a-zA-Z]*X\s*[\'"]?(?:POST|PUT|PATCH|DELETE)|--request[=\s]+[\'"]?(?:POST|PUT|PATCH|DELETE)"#,
        r#"|-[a-zA-Z]*[dFT](?=[\s@\'"=]|$)|--data|--form|--upload-file|--json\b)"#,
        r#"|\bwget\b[^|;&\n]*\s--(?:post-data|post-file|body-data|body-file|method[=\s]+[\'"]?(?:POST|PUT|PATCH|DELETE))"#,
        r"|\bhttp\s+(?:-\S+\s+)*(?:POST|PUT|PATCH|DELETE)\b|\b(?:scp|sftp|ftp|lftp|rclone|nc|ncat|socat|telnet)\s",
        r"|\bgit\s+config\s+(?:--global|--system)\b|\bcrontab\b(?!\s+-l\b)",
        r"|\bsystemctl\b(?!\s+(?:--user\s+)?(?:status|is-active|is-enabled|list-\S+|show|cat)\b)",
        r#"|\bssh\s+\S|\brsync\b[^|;&\n]*\s[\'"]?(?:[\w.-]+@)?[\w.-]+:"#
    )
);
// a read-only MCP tool: its own name (after the server part) starts with a read verb
py_re!(
    MCP_READ,
    r"^(?:get|list|search|read|query|find|fetch|whoami|view|describe|extract|browser_snapshot|browser_take_screenshot)",
    "I"
);
const GIT_READS: &[&str] = &[
    "status",
    "log",
    "diff",
    "show",
    "rev-parse",
    "ls-files",
    "blame",
    "describe",
    "shortlog",
    "grep",
];
py_re!(PERL_EVAL, r"\bperl\s+(?:-[A-Za-z]+\s+)*-[A-Za-z]*[eE]\b");
// inline code that removes or writes files, and code that reaches the home folder or climbs out of the project
py_re!(
    CODE_CHANGES,
    concat!(
        r"rmtree|\bos\.(?:remove|unlink|rmdir|removedirs|rename|replace)\b|\.unlink\(|\.rmdir\(|\.rename\(|write_text|write_bytes",
        r#"|open\([^)]*['\"][wax]\+?b?['\"]|\b(?:rm|rmdir|unlink|writeFile|appendFile|rename|copyFile)(?:Sync)?\(|\bfs\.(?:rm|unlink)"#,
        r#"|\bunlink\b|\bopen\s*\(?\s*[\w$]*\s*,?\s*['\"]\+?>"#
    )
);
py_re!(
    CODE_HOME,
    r#"expanduser|\bhome\(\)|homedir\(\)|\benviron\b|\bgetenv\b|process\.env|\$ENV\{|\.\./|['\"]\.\.['\"]"#
);
py_re!(
    GIT_DIR_OPTION,
    r"(?:-C\s+|--git-dir[=\s]+|--work-tree[=\s]+)(\S+)"
);
py_re!(FIRST_WORD, r"\s*(\S+)");
py_re!(CODE_PATH, r#"['\"]([~/][^'\"\s]*)['\"]"#);
py_re!(
    ASSIGNMENT,
    r#"(?:^|[\s;&|(])(?:export\s+)?([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s;&|)]*)"#
);
py_re!(MOUNT_SOURCE, r"(?:^|,)(?:source|src)=([^,]+)");
py_re!(VAR_REF, r"\$\{?([A-Za-z_]\w*)\}?");

/// `NAME=value` set in the command itself (a leading `export` included), to stand in for `$NAME`.
fn assignments(command: &str) -> R<std::collections::HashMap<String, String>> {
    let mut assigned = std::collections::HashMap::new();
    for m in ASSIGNMENT.finditer(command)? {
        assigned.insert(
            group(&m, 1).to_string(),
            group(&m, 2).trim_matches(['\'', '"']).to_string(),
        );
    }
    Ok(assigned)
}

fn fill_vars(raw: &str, assigned: &std::collections::HashMap<String, String>) -> R<String> {
    VAR_REF.sub(raw, |m| {
        Ok(assigned
            .get(group(m, 1))
            .cloned()
            .unwrap_or_else(|| group(m, 0).to_string()))
    })
}

/// What makes a Bash command an outward or out-of-project step in hang-up mode, or '' when it stays inside: an
/// outward command, a line the parser cannot read, a `cd` out of the project, or a write / removal whose target
/// (after `~` and `$VAR`) lies outside the project and the temp folder, or is built by `$(…)`.
pub fn hangup_bash_held(command: &str, cwd: &str, root: &str) -> R<String> {
    let (plain, _) = strip_git_globals(command)?;
    if let Some(m) = OUTWARD_BASH.search(&shell::strip_data(&plain)?)? {
        return Ok(py::py_strip(group(&m, 0)).to_string());
    }
    let tmp = py::gettempdir()?;
    let clear =
        |p: &str| -> R<bool> { Ok(inside(p, root)? || inside(p, &tmp)? || p.starts_with("/dev/")) };
    // git run on another tree: only a read-only subcommand stays in scope
    for m in GIT_GLOBAL.finditer(command)? {
        let dirs = GIT_DIR_OPTION.findall1(group(&m, 1))?;
        let end = m.get(0).map(|x| x.end()).unwrap_or(0);
        if let Some(sub) = FIRST_WORD.match_start(&command[end..])? {
            if GIT_READS.contains(&group(&sub, 1)) {
                continue;
            }
        }
        for d in dirs {
            let path = py::expand(d.trim_matches(['\'', '"']));
            if path.contains('$') || !clear(&py::abspath(&py::join(cwd, &path))?)? {
                return Ok(format!("git on {d}"));
            }
        }
    }
    // inline python / perl / node code that removes or writes files, unless every path it names is in scope
    if (PY_INLINE.is_match(command)?
        || NODE_EVAL.is_match(command)?
        || PERL_EVAL.is_match(command)?)
        && CODE_CHANGES.is_match(command)?
    {
        if CODE_HOME.is_match(command)? {
            return Ok("an inline script that writes or removes files outside the project".into());
        }
        for lit in CODE_PATH.findall1(command)? {
            if !clear(&py::abspath(&py::expand(&lit))?)? {
                return Ok(format!("an inline script that writes or removes {lit}"));
            }
        }
    }
    let command = shell::code_heredocs(command)?;
    let (targets, unread) = shell::bash_write_targets(&command, 0, true)?;
    if unread {
        return Ok("a command the guard cannot read".into());
    }
    let assigned = assignments(&command)?;
    let (mut places, mut mounts): (Vec<String>, Vec<String>) = (Vec::new(), Vec::new());
    let flat = shell::split_substitutions(&command)?.0;
    for line in super::shell::LINE_CONT.sub_str(&flat, "")?.split('\n') {
        for seg in shell::segments(&shell::line_tokens(line).unwrap_or_default()) {
            let at = shell::command_at(&seg)?;
            if py::basename(&seg[0]) == "env" {
                // `env -C <dir>` runs the command there, like cd
                let args = if at > 0 {
                    &seg[1..(at as usize).min(seg.len()).max(1)]
                } else {
                    &seg[1..]
                };
                places.extend(shell::option_values(args, "C", &["--chdir"]));
            }
            let at_ok = at >= 0 && (at as usize) < seg.len();
            if at_ok {
                let at = at as usize;
                let base = py::basename(&seg[at]);
                if (base == "docker" || base == "podman")
                    && seg[at + 1..].iter().any(|a| a == "run" || a == "create")
                {
                    for value in shell::option_values(&seg[at + 1..], "v", &["--volume", "--mount"])
                    {
                        let found = MOUNT_SOURCE.search(&value)?;
                        let source = match &found {
                            Some(c) => group(c, 1).to_string(),
                            None => value.split(':').next().unwrap_or("").to_string(),
                        };
                        if source.starts_with(['/', '~', '$', '.'])
                            || (found.is_some() && source.contains('/'))
                        {
                            // a host folder the container may change
                            mounts.push(source);
                        }
                    }
                }
                if seg[at] == "cd" || seg[at] == "pushd" {
                    places.push(match seg.get(at + 1) {
                        Some(next) if next != "--" => next.clone(),
                        _ => "~".into(),
                    });
                }
            }
        }
    }
    for raw in places.iter().chain(mounts.iter()).chain(targets.iter()) {
        let target = py::expand(&fill_vars(raw, &assigned)?);
        let label = if places.contains(raw) {
            "cd "
        } else {
            "a write to "
        };
        if target.contains("__SUBST__") {
            return Ok("a path the shell computes ($(…), xargs)".into());
        }
        if target == "-" || target == "~-" || target.contains('$') {
            // a place behind a variable is unknown
            return Ok(format!("{label}{raw}"));
        }
        if !clear(&py::abspath(&py::join(cwd, &target))?)? {
            return Ok(format!("{label}{raw}"));
        }
    }
    Ok(String::new())
}

/// PermissionRequest in active hang-up mode: allow what stays inside the project (any Bash command but outward or
/// destructive ones, edits under the project or the temp folder, read-only MCP calls); deny the rest with a hold
/// note so no prompt waits for the away user.
pub fn hangup_permission(data: &Data) -> R<Option<(&'static str, Option<String>)>> {
    if hangup_state(data).as_deref() != Some("active") {
        return Ok(None);
    }
    let tool = py::str_of_or_empty(data.get("tool_name"));
    let ti = py::dict_or_empty(data.get("tool_input"));
    let root = project_root(data)?;
    if ["AskUserQuestion", "EnterPlanMode", "ExitPlanMode"].contains(&tool.as_str()) {
        return Ok(Some(("deny", Some(HANGUP_ASK_REASON.to_string()))));
    }
    if tool == "Bash" {
        let cwd = py::abspath(cwd_or(data, &root)?)?;
        let held = hangup_bash_held(&py::str_of_or_empty(py::get(ti, "command")?), &cwd, &root)?;
        if held.is_empty() {
            return Ok(Some(("allow", None)));
        }
        let note = format!(
            "{HANGUP_HOLD} Held: `{}`.",
            py::head_chars(&held.replace('`', "'"), 120)
        );
        return Ok(Some(("deny", Some(note))));
    }
    if ["Edit", "Write", "MultiEdit", "NotebookEdit"].contains(&tool.as_str()) {
        let target = py::expand(&py::str_of_or_empty(either(
            ti,
            "file_path",
            "notebook_path",
        )?));
        let ok =
            !target.is_empty() && (inside(&target, &root)? || inside(&target, &py::gettempdir()?)?);
        if ok {
            return Ok(Some(("allow", None)));
        }
        return Ok(Some((
            "deny",
            Some(format!("{HANGUP_HOLD} Held: a write to `{target}`.")),
        )));
    }
    if tool.starts_with("mcp__") {
        let own = tool.rsplit("__").next().unwrap_or("");
        if MCP_READ.is_match(own)? {
            return Ok(Some(("allow", None)));
        }
        return Ok(Some((
            "deny",
            Some(format!("{HANGUP_HOLD} Held: `{tool}`.")),
        )));
    }
    Ok(Some(("allow", None)))
}

// ---------------------------------------------------------------------------------------------------------------
// the hook, per event

fn permission_request(data: &Data, out: &mut Out) -> R<()> {
    let decided = if memory_allowed(data).unwrap_or(false) {
        Some(("allow", None))
    } else {
        hangup_permission(data)?
    };
    if let Some((behavior, message)) = decided {
        let mut decision = vec![("behavior", Value::from(behavior))];
        if let Some(message) = message {
            decision.push(("message", Value::from(message)));
        }
        out.emit(&py::obj(vec![(
            "hookSpecificOutput",
            py::obj(vec![
                ("hookEventName", "PermissionRequest".into()),
                ("decision", py::obj(decision)),
            ]),
        )]));
    }
    Ok(())
}

fn user_prompt(data: &Data, out: &mut Out) -> R<()> {
    hangup_carry(data)?;
    let mut notes: Vec<&str> = Vec::new();
    notes.extend(launcher_prompt(data)?);
    let team = team_prompt(data)?;
    notes.extend(team);
    // after on or continue too: a fresh leader learns the mode only from this note
    if team != Some(TEAM_NOTE_OFF) {
        notes.extend(hangup_prompt(data)?);
    }
    // the hotfix check runs on every prompt, so a typed /ai-dev-team:on ends a hotfix and hang-up notes never
    // block one; its note goes only to a team session, or to one the prompt itself makes a leader (AC-T10)
    if let Some(state) = prompt_check(data)? {
        if find_run_root(data)?.is_some() && (team_session(data)? || dev_team_prompt(data)?) {
            notes.push(if state == "on" {
                HOTFIX_NOTE_ON
            } else {
                HOTFIX_NOTE_OFF
            });
        }
    }
    if !notes.is_empty() {
        out.emit(&py::obj(vec![(
            "hookSpecificOutput",
            py::obj(vec![
                ("hookEventName", "UserPromptSubmit".into()),
                ("additionalContext", notes.join("\n\n").into()),
            ]),
        )]));
    }
    Ok(())
}

fn pre_tool_use(data: &Data, out: &mut Out) -> R<()> {
    // Hang-up mode: the user opted in with /hangs-up, so it applies to this session whether or not a run is open.
    if hangup_marker_touched(data)? {
        out.deny(STATE_REASON);
        return Ok(());
    }
    if accounts_touched(data)? {
        out.deny(ACCOUNTS_REASON);
        return Ok(());
    }
    if let Ok(Some(reason)) = memory_denied(data) {
        out.deny(&reason);
        return Ok(());
    }
    if team_off_denied(data) {
        out.deny(if team_switch(data).as_deref() == Some("off") {
            TEAM_OFF_REASON
        } else {
            TEAM_DEFAULT_OFF_REASON
        });
        return Ok(());
    }
    if hangup_state(data).as_deref() == Some("active")
        && tool_in(data, &["AskUserQuestion", "EnterPlanMode", "ExitPlanMode"])
    {
        out.deny(HANGUP_ASK_REASON);
        return Ok(());
    }
    let Some(root) = find_run_root(data)? else {
        return Ok(());
    };
    if guard_off(&root)? {
        return Ok(());
    }
    // AC-T10: a session that is neither a team leader nor an agent of one is left alone.
    if !team_session(data)? {
        return Ok(());
    }
    let agent = py::truthy(data.get("agent_id"));
    let bash = tool_is(data, "Bash");
    if marker_touched(data)? {
        out.deny(MARKER_REASON);
        return Ok(());
    }
    if agent && tool_in(data, &["Agent", "Workflow"]) {
        out.deny(SUBAGENT_REASON);
        return Ok(());
    }
    if agent {
        if let Some(reason) = context_nudge(data)? {
            out.deny(&reason);
            return Ok(());
        }
    }
    if bash {
        if let Some(found) = shared_tree_match(data, agent)? {
            out.deny(&shared_reason(&found)?);
            return Ok(());
        }
        let command = command_of(data)?;
        if WAIT_LOOP.is_match(command)? || WAIT_SLEEP.is_match(command)? {
            out.deny(WAIT_REASON);
            return Ok(());
        }
        if substitution_denied(data)? {
            out.deny(SUBST_REASON);
            return Ok(());
        }
        if CLEAN_SWITCH.is_match(command)? {
            out.deny(CLEAN_SWITCH_REASON);
            return Ok(());
        }
        if let Some((target, fix)) = shell::unguarded_rm(command, 0)? {
            out.deny(&fill(RM_REASON, &[("target", &target), ("fix", &fix)]));
            return Ok(());
        }
    }
    if tool_in(data, &["Bash", "Edit", "Write", "MultiEdit"]) && (agent || leading_run(data, true)?) {
        let found = user_words_lines(data, &root)?;
        if let Some((_, why)) = found.first() {
            let mut shown: Vec<String> = found.iter().take(3).map(|(l, _)| format!("{l:?}")).collect();
            if found.len() > 3 {
                shown.push(format!("and {} more", found.len() - 3));
            }
            let lines = format!("{} line(s): {}", found.len(), shown.join("; "));
            out.deny(&fill(USER_WORDS_REASON, &[("why", why), ("lines", &lines)]));
            return Ok(());
        }
        if let Some(file) = second_board(data, &root)? {
            let board = py::join(&py::dirname(&file), "02_tasks.md");
            out.deny(&fill(BOARD_REASON, &[("file", &file), ("board", &board)]));
            return Ok(());
        }
    }
    if agent && bash && retype_denied(data)? {
        out.deny(RETYPE_REASON);
        return Ok(());
    }
    if agent && bash && inline_write_denied(data)? {
        out.deny(WRITE_REASON);
        return Ok(());
    }
    if agent && tool_in(data, &["Edit", "Write", "MultiEdit", "NotebookEdit"]) {
        if let Some(others) = qc_write_denied(data, &root)? {
            out.deny(&fill(QC_WRITE_REASON, &[("others", &others)]));
            return Ok(());
        }
    }
    if tool_in(data, &["Edit", "Write", "MultiEdit"]) && (agent || leading_run(data, true)?) {
        if let Some(line) = history_comment(data, &root)? {
            out.deny(&fill(HISTORY_REASON, &[("line", &line)]));
            return Ok(());
        }
        if let Some((tag, line)) = restating_comment(data, &root)? {
            let why = if tag == "names-next-line" {
                "it opens with the name the next line defines"
            } else {
                "a block over 3 lines of text"
            };
            out.deny(&fill(RESTATE_REASON, &[("tag", &tag), ("why", why), ("line", &line)]));
            return Ok(());
        }
        if let Some(line) = e2e_lint_line(data, &root)? {
            out.deny(&fill(E2E_REASON, &[("line", &line)]));
            return Ok(());
        }
    }
    if agent && tool_in(data, &["Bash", "Edit", "Write", "MultiEdit"]) {
        // a script it cannot read must not end the checks after this one
        if let Some(call) = raw_tab(data, &root).unwrap_or(None) {
            out.deny(&fill(RAW_TAB_REASON, &[("call", &call)]));
            return Ok(());
        }
    }
    if agent && tool_in(data, &["Bash", "Write"]) && extra_script_denied(data)? {
        out.deny(SCRIPT_REASON);
        return Ok(());
    }
    if agent || !leading_run(data, true)? {
        return Ok(());
    }
    if tool_is(data, "Agent") {
        if spawn_denied(data)? {
            out.deny(MODEL_REASON);
            return Ok(());
        }
        if let Some((task, notes)) = resume_denied(data, find_run_root(data)?.as_deref())? {
            out.deny(&fill(RESUME_REASON, &[("task", &task), ("notes", &notes)]));
            return Ok(());
        }
    }
    if tool_in(data, &["Agent", "Workflow"]) {
        if resumes_workflow(data)? {
            return Ok(());
        }
        if let Some(size) = drain_denied(data)? {
            out.deny(&fill(DRAIN_REASON, &[("k", &size.to_string()), ("resume", &resume_agents(&root))]));
            return Ok(());
        }
        if let Some(board) = leftover_board(data, &root)? {
            out.deny(&leftover_reason(&root, &board));
            return Ok(());
        }
        if let Some(left) = unpruned_archive(data, &root)? {
            let state = py::join(&root, ".ai-dev-team");
            out.deny(&fill(PRUNE_REASON, &[("left", &left), ("state", &state), ("bin", &team_bin())]));
            return Ok(());
        }
        if let Some(reason) = new_work_denied(data, &root)? {
            out.deny(&reason);
        }
        return Ok(());
    }
    if bash && cd_denied(data)? {
        out.deny(CD_REASON);
        return Ok(());
    }
    if bash && chained_merge_denied(data)? {
        out.deny(CHAINED_MERGE_REASON);
        return Ok(());
    }
    if tool_in(data, &["Bash", "Edit", "Write"]) {
        if let Some(clock) = future_note_time(data, None)? {
            out.deny(&fill(TIME_REASON, &[("now", &clock)]));
            return Ok(());
        }
    }
    if bash && stage_denied(data, &root)? {
        out.deny(STAGE_REASON);
        return Ok(());
    }
    if hotfix_active(data, None) {
        // the user asked for a hotfix: direct project edits are allowed
        return Ok(());
    }
    if bash {
        let denied = bash_denied(data, &root)?;
        if !denied.is_empty() {
            let at = py::head_chars(&denied.replace('`', "'"), 120).to_string();
            out.deny(&format!("{} Denied at: `{at}`.", reason()));
        }
    } else if edit_denied(data, &root)? {
        out.deny(&reason());
    }
    Ok(())
}

pub fn handle(data: &Data, out: &mut Out) -> R<()> {
    let event = data.get("hook_event_name");
    if py::is_str(event, "PermissionRequest") {
        return permission_request(data, out);
    }
    if py::is_str(event, "Stop") {
        if launcher_handoff(data, out)? {
            // the launcher restarts the session fresh
            return Ok(());
        }
        if hangup_stop(data, out)? {
            return Ok(());
        }
        // leader sessions only (leading_run)
        stop_check(data, out)?;
        let counted = blocks_file(data)?;
        if out.text().is_empty() && py::exists(&counted) {
            let text = final_text(data, py::str_or(data.get("transcript_path"), "")?)?;
            if py::py_lstrip(&text).starts_with('🏁') {
                py::remove(&counted)?;
            }
        }
        return Ok(());
    }
    if py::is_str(event, "UserPromptSubmit") {
        return user_prompt(data, out);
    }
    pre_tool_use(data, out)
}
