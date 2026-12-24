//! The limit watcher the launcher runs beside Claude Code: when a turn of the session ends on a usage limit or a
//! failed sign-in, it picks another account and writes the switch request the launcher acts on.

use super::{clock, near_limit, pick, py, sys, write_json, Accounts};
use serde_json::Value;
use std::fs;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime};

/// how long a session stays silent after an API error before that error counts as the limit
const STALL_S: f64 = 120.0;
const POLL_S: f64 = 2.0;
/// how long a session at its limit waits before the accounts are weighed again
const RETRY_S: f64 = 60.0;
/// API errors that end every turn of the account until someone signs in again: the account cannot go on
const SIGN_IN_ERRORS: [&str; 5] = [
    "authentication_failed",
    "oauth_org_not_allowed",
    "account_on_hold",
    "verification_required",
    "billing_error",
];
const STOPPED: &str = "Every agent and background task of the previous process was stopped. If any was running, first \
record where it stood (in an open dev-team run: one line in decisions.md and the board rows of the interrupted tasks), \
then start it again.";

pub struct Watch<'a> {
    pub account: &'a str,
    pub switch: &'a str,
    pub cwd: &'a str,
    pub shared: &'a str,
    pub since: f64,
    pub launcher: Option<i64>,
}

/// when the launcher's Claude Code process started, and the conversation it runs: the session note of the first
/// process started in cwd since the launch (Claude Code keeps one per process under sessions/, and updates its id on
/// /clear)
fn own_session(shared: &str, cwd: &str, since: f64) -> Option<(f64, String)> {
    let mut found: Option<(f64, String)> = None;
    for path in visible_entries(&Path::new(shared).join("sessions")) {
        if !path
            .file_name()
            .is_some_and(|n| n.to_string_lossy().ends_with(".json"))
        {
            continue;
        }
        let note = py::load_obj(&path);
        let Some(started) = py::number(note.get("startedAt")) else {
            continue;
        };
        if started < since || !py::truthy(note.get("sessionId")) {
            continue;
        }
        let dir = if py::truthy(note.get("cwd")) {
            py::py_str(note.get("cwd"))
        } else {
            String::new()
        };
        if sys::realpath(&dir) != cwd {
            continue;
        }
        if found.as_ref().is_none_or(|(at, _)| started < *at) {
            found = Some((started, py::py_str(note.get("sessionId"))));
        }
    }
    found
}

/// a folder's entries as a shell glob lists them: hidden ones left out
fn visible_entries(dir: &Path) -> Vec<PathBuf> {
    let Ok(list) = fs::read_dir(dir) else {
        return Vec::new();
    };
    list.filter_map(Result::ok)
        .filter(|e| !e.file_name().to_string_lossy().starts_with('.'))
        .map(|e| e.path())
        .collect()
}

fn transcript_of(shared: &str, session: &str) -> Option<PathBuf> {
    visible_entries(&Path::new(shared).join("projects"))
        .into_iter()
        .filter(|d| d.is_dir())
        .map(|d| d.join(format!("{session}.jsonl")))
        .find(|p| sys::lexists(p))
}

/// `re.search('limit', text, re.I)`
fn says_limit(text: &str) -> bool {
    let folded: String = text
        .chars()
        .map(|c| match c {
            'İ' | 'ı' => 'i',
            c => {
                let mut lower = c.to_lowercase();
                match (lower.next(), lower.next()) {
                    (Some(l), None) => l,
                    _ => c,
                }
            }
        })
        .collect();
    folded.contains("limit")
}

/// Claude Code's line about a usage limit. "Usage limit reached" alone is not enough: while the turn still wraps up,
/// the line starts the same.
fn notice(text: &str) -> &'static str {
    if text.starts_with("Usage limit reached") && text.contains("set to continue automatically") {
        "limit"
    } else if text.starts_with("Usage limit reset")
        || text.starts_with("Usage limit available again")
    {
        "reset"
    } else {
        ""
    }
}

/// what a main-loop line says: "limit", "signin" or "error" for how a turn failed, "wrap", "prompt", "end" or "reset"
/// for the course of a turn, "answer" when the account works, "ok" for the rest, "" for a line that does not count (a
/// subagent's, an unreadable one, one stamped before `since`, one with no stamp unless `unstamped`)
pub fn classify(line: &str, since: Option<f64>, unstamped: bool) -> &'static str {
    let Ok(Value::Object(entry)) = serde_json::from_str::<Value>(line) else {
        return "";
    };
    let kind = entry.get("type").and_then(Value::as_str);
    if py::truthy(entry.get("isSidechain"))
        || !matches!(kind, Some("assistant" | "user" | "system"))
    {
        return "";
    }
    if let Some(since) = since {
        let stamp = clock::parse_ms(&py::py_str(entry.get("timestamp")));
        let early = match stamp {
            Some(stamp) => stamp < since,
            None => !unstamped,
        };
        if early {
            return "";
        }
    }
    if kind == Some("system") {
        return match entry.get("subtype").and_then(Value::as_str) {
            Some("turn_duration") => "end",
            Some("informational") => notice(py::text(entry.get("content")).unwrap_or_default()),
            _ => "",
        };
    }
    let content = py::obj(entry.get("message")).and_then(|m| m.get("content"));
    if !(py::truthy(entry.get("error")) || py::truthy(entry.get("isApiErrorMessage"))) {
        let answers_a_tool = content.and_then(Value::as_array).is_some_and(|parts| {
            parts
                .iter()
                .any(|p| p.get("type").and_then(Value::as_str) == Some("tool_result"))
        });
        // Claude Code itself writes a placeholder answer where the model gave none
        let model = py::obj(entry.get("message")).and_then(|m| m.get("model"));
        return if entry.get("usageLimitNote").and_then(Value::as_str) == Some("wrap_up") {
            "wrap"
        } else if kind == Some("user") && !py::truthy(entry.get("isMeta")) && !answers_a_tool {
            "prompt"
        } else if kind == Some("assistant") && model.and_then(Value::as_str) != Some("<synthetic>")
        {
            "answer"
        } else {
            "ok"
        };
    }
    let error = entry.get("error").and_then(Value::as_str);
    if error.is_some_and(|e| SIGN_IN_ERRORS.contains(&e)) {
        return "signin";
    }
    let text = match content {
        Some(Value::Array(parts)) => parts
            .iter()
            .filter_map(Value::as_object)
            .map(|c| match c.get("text") {
                None => String::new(),
                Some(Value::String(s)) => s.clone(),
                other => py::py_str(other),
            })
            .collect::<Vec<_>>()
            .join(" "),
        other if py::truthy(other) => py::py_str(other),
        _ => String::new(),
    };
    if error == Some("rate_limit") && says_limit(&text) {
        "limit"
    } else {
        "error"
    }
}

fn seconds_from_env(name: &str, fallback: f64) -> f64 {
    std::env::var(name)
        .ok()
        .and_then(|v| v.parse::<f64>().ok())
        .filter(|v| *v >= 0.0)
        .unwrap_or(fallback)
}

fn mtime(path: &Path) -> Option<SystemTime> {
    fs::metadata(path).and_then(|m| m.modified()).ok()
}

/// a plugin update brought a new binary: run it with the same arguments (same launch time), so a session the old code
/// left stuck is read again from its launch and switched without the launcher restarting; on POSIX in this process,
/// on Windows (where exec starts a process the launcher does not track) as a child this one waits for: the launcher
/// stops this one's tree, and the child sees its parent gone. None when it could not be started.
fn rerun(exe: &Path, accounts: &Accounts, w: &Watch, cwd: &str) -> Option<i32> {
    let mut args: Vec<String> = vec![
        "accounts".into(),
        accounts.state.clone(),
        accounts.shared_global.clone(),
        "watch-limit".into(),
        w.account.into(),
        w.switch.into(),
        cwd.into(),
        w.shared.into(),
        py::float_repr(w.since),
    ];
    if let Some(pid) = w.launcher {
        args.push(pid.to_string());
    }
    let mut command = std::process::Command::new(exe);
    command.args(&args);
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        let error = command.exec();
        eprintln!("ai-dev-team: {error}");
        None
    }
    #[cfg(not(unix))]
    {
        match command.status() {
            Ok(status) => Some(status.code().unwrap_or(1)),
            Err(error) => {
                eprintln!("ai-dev-team: {error}");
                None
            }
        }
    }
}

#[cfg(unix)]
extern "C" fn quit_on_interrupt(_: libc::c_int) {
    // SAFETY: _exit is async-signal-safe
    unsafe { libc::_exit(0) }
}

pub fn watch_limit(accounts: &Accounts, w: Watch) -> i32 {
    #[cfg(unix)]
    // SAFETY: the handler only calls _exit
    unsafe {
        libc::signal(
            libc::SIGINT,
            quit_on_interrupt as *const () as libc::sighandler_t,
        );
    }
    let poll = Duration::from_secs_f64(seconds_from_env("AI_DEV_TEAM_LIMIT_POLL", POLL_S));
    let stall = seconds_from_env("AI_DEV_TEAM_LIMIT_STALL", STALL_S);
    let retry = Duration::from_secs_f64(seconds_from_env("AI_DEV_TEAM_LIMIT_RETRY", RETRY_S));
    let mut rounds: Option<u64> = std::env::var("AI_DEV_TEAM_LIMIT_ROUNDS")
        .ok()
        .and_then(|v| v.parse().ok());
    let cwd = sys::realpath(w.cwd);
    let switch = Path::new(w.switch);
    let (mut session, mut transcript, mut offset, mut partial) =
        (String::new(), None::<PathBuf>, 0u64, Vec::<u8>::new());
    // the kind of the last main-loop line, and whether its stall was weighed
    let (mut last, mut judged) = ("", false);
    // the turn under way runs on the grace allowance of a spent account
    let mut wrapping = false;
    // why the account cannot go on, kept until it answers again, and when accounts were last weighed for it
    let (mut spent, mut weighed) = (None::<&str>, None::<Instant>);
    let mut process_start = w.since;
    let parent = sys::parent_pid();
    let exe = std::env::current_exe().ok();
    let mut code = exe.as_deref().and_then(mtime);
    // a changed binary is run only once its mtime held for a poll: an update may still be writing it
    let mut changed = None;
    while rounds.is_none_or(|r| r > 0) {
        if let Some(r) = rounds.as_mut() {
            *r -= 1;
        }
        // the launcher is gone (its watcher outlives a killed launcher otherwise; Windows keeps no parent link, so the
        // launcher's pid is checked there), or a switch is already asked
        if sys::parent_pid() != parent
            || w.launcher.is_some_and(|pid| !sys::alive(pid))
            || switch.exists()
        {
            return 0;
        }
        if let (Some(exe), Some(known)) = (exe.as_deref(), code) {
            match mtime(exe) {
                Some(now) if now != known && changed == Some(now) => {
                    if let Some(status) = rerun(exe, accounts, &w, &cwd) {
                        return status;
                    }
                    (code, changed) = (Some(now), None);
                }
                Some(now) if now != known => changed = Some(now),
                _ => changed = None,
            }
        }
        let current = own_session(w.shared, &cwd, w.since);
        if let Some((started, id)) = current.filter(|(_, id)| *id != session) {
            (process_start, session) = (started, id);
            (wrapping, spent, weighed) = (false, None, None);
            (transcript, offset, partial) = (transcript_of(w.shared, &session), 0, Vec::new());
        } else if !session.is_empty() && transcript.is_none() {
            (transcript, offset, partial) = (transcript_of(w.shared, &session), 0, Vec::new());
        }
        if let Some(path) = &transcript {
            // a line with no stamp counts only once it is written while the watcher reads
            let first = offset == 0;
            let mut data = Vec::new();
            if let Ok(mut fh) = fs::File::open(path) {
                if fh.seek(SeekFrom::Start(offset)).is_ok() && fh.read_to_end(&mut data).is_err() {
                    data.clear();
                }
            }
            offset += data.len() as u64;
            partial.extend_from_slice(&data);
            let mut lines: Vec<Vec<u8>> =
                partial.split(|b| *b == b'\n').map(<[u8]>::to_vec).collect();
            partial = lines.pop().unwrap_or_default();
            // only lines stamped since the process started count, however late the transcript is found: a resumed
            // conversation keeps its old limits (the one behind this restart can be newer than `since`, which is set
            // back 2 s), and a turn that failed before the session was found still counts
            for line in lines {
                if line
                    .iter()
                    .all(|b| matches!(b, b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c))
                {
                    continue;
                }
                let mut kind =
                    classify(&String::from_utf8_lossy(&line), Some(process_start), !first);
                match kind {
                    "wrap" => wrapping = true,
                    "limit" | "signin" | "prompt" => wrapping = false,
                    "reset" => (wrapping, spent, weighed) = (false, None, None),
                    "answer" if !wrapping => (spent, weighed) = (None, None),
                    "end" if std::mem::take(&mut wrapping) => kind = "limit",
                    _ => {}
                }
                if matches!(kind, "limit" | "signin") {
                    spent.get_or_insert(kind);
                }
                // the lines after a turn do not hide that an API error ended it
                if !matches!(kind, "" | "end" | "reset") {
                    (last, judged) = (kind, false);
                }
            }
            // an error Claude Code did not name a usage limit: the quota line near full and the session silent since
            if (wrapping || spent.is_none()) && last == "error" && !judged {
                let silent = mtime(path)
                    .and_then(|m| SystemTime::now().duration_since(m).ok())
                    .map_or(0.0, |d| d.as_secs_f64());
                if silent >= stall {
                    judged = true;
                    let now = clock::now_ms();
                    if std::mem::take(&mut wrapping) || near_limit(accounts, w.account, now) {
                        spent.get_or_insert("limit");
                    }
                }
            }
        }
        // a turn on the grace allowance still saves its state
        let reason = spent.filter(|_| !wrapping && weighed.is_none_or(|at| at.elapsed() >= retry));
        if let Some(reason) = reason.filter(|_| !switch.exists()) {
            let first = weighed.replace(Instant::now()).is_none();
            if let Some(target) = pick(accounts, w.account, clock::now_ms(), first) {
                let text = if reason == "signin" {
                    format!(
                        "The account was switched because its sign-in failed. {STOPPED} Then continue the work where \
                         it stopped, and tell the user in one line that the left account needs /login."
                    )
                } else {
                    format!("The account was switched after a usage limit. {STOPPED} Then continue the work where it stopped.")
                };
                let prompt = format!(
                    "{text} ({} \u{2192} {})",
                    accounts.name(w.account),
                    accounts.name(&target)
                );
                let mut request = py::Obj::new();
                request.insert("account".into(), Value::String(target));
                request.insert("session".into(), Value::String(session.clone()));
                request.insert("prompt".into(), Value::String(prompt));
                let _ = write_json(switch, &Value::Object(request));
                return 0;
            }
        }
        if rounds.is_none_or(|r| r > 0) {
            std::thread::sleep(poll);
        }
    }
    0
}
