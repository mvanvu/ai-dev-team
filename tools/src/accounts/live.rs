//! Who runs on an account now: Claude Code processes and the launchers that restart them. What cannot be told counts
//! as possibly using any account, so a login is never moved away from under a session.

use super::{py, sys, write_json, Accounts};
use serde_json::Value;
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

pub struct User {
    /// None when the account cannot be told
    pub account: Option<String>,
    pid: i64,
    what: String,
}

impl User {
    pub fn text(&self) -> String {
        format!("{} (process {})", self.what, self.pid)
    }
}

struct Proc {
    pid: i64,
    parent: i64,
    args: String,
}

/// the process is up and its command line has the word; where the table cannot be read, any live one counts
fn runs(procs: &[Proc], pid: i64, word: &str) -> bool {
    match procs.iter().find(|p| p.pid == pid) {
        Some(p) => p.args.is_empty() || p.args.to_lowercase().contains(word),
        None => procs.is_empty() && sys::alive(pid),
    }
}

#[cfg(target_os = "linux")]
fn table() -> Vec<Proc> {
    use std::os::unix::fs::MetadataExt;
    let Ok(dir) = fs::read_dir("/proc") else {
        return Vec::new();
    };
    // another user's sessions cannot use these folders, and their environment is not readable
    let owner = |pid: &str| fs::metadata(format!("/proc/{pid}")).map(|m| m.uid()).ok();
    let own = owner("self");
    dir.filter_map(|e| e.ok()?.file_name().to_str()?.parse::<i64>().ok())
        .filter(|pid| owner(&pid.to_string()) == own)
        .filter_map(|pid| {
            let args = fs::read(format!("/proc/{pid}/cmdline")).ok()?;
            // a process that ended and was not reaped yet has none
            if args.is_empty() {
                return None;
            }
            let stat = fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
            // the name in brackets may hold spaces and brackets itself
            let parent = stat.rsplit_once(')')?.1.split_whitespace().nth(1)?;
            Some(Proc {
                pid,
                parent: parent.parse().ok()?,
                args: String::from_utf8_lossy(&args)
                    .replace('\0', " ")
                    .trim_end()
                    .to_string(),
            })
        })
        .collect()
}

#[cfg(not(target_os = "linux"))]
fn table() -> Vec<Proc> {
    #[cfg(windows)]
    let out = std::process::Command::new("powershell.exe")
        .args([
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId) $($_.CommandLine)\" }",
        ])
        .output();
    #[cfg(not(windows))]
    let out = std::process::Command::new("ps")
        .args(["-xww", "-o", "pid=,ppid=,command="])
        .output();
    out.map(|o| rows(&String::from_utf8_lossy(&o.stdout)))
        .unwrap_or_default()
}

/// "<pid> <parent pid> <command line>" per line
#[cfg(any(test, not(target_os = "linux")))]
fn rows(text: &str) -> Vec<Proc> {
    text.lines()
        .filter_map(|line| {
            let (pid, rest) = line.trim().split_once(' ')?;
            let (parent, args) = rest.trim_start().split_once(' ').unwrap_or((rest, ""));
            Some(Proc {
                pid: pid.parse().ok()?,
                parent: parent.trim().parse().ok()?,
                args: args.trim().to_string(),
            })
        })
        .collect()
}

/// the Claude folder a process was started with; None when its environment cannot be read. Nothing else of the
/// environment, which may hold tokens, leaves this function.
#[cfg(target_os = "linux")]
fn claude_folder(pid: i64) -> Option<PathBuf> {
    let env = fs::read(format!("/proc/{pid}/environ")).ok()?;
    let value = |name: &str| {
        env.split(|b| *b == 0)
            .find_map(|v| v.strip_prefix(name.as_bytes()))
            .filter(|v| !v.is_empty())
            .map(|v| String::from_utf8_lossy(v).into_owned())
    };
    folder_from(value)
}

#[cfg(all(unix, not(target_os = "linux")))]
fn claude_folder(pid: i64) -> Option<PathBuf> {
    let out = std::process::Command::new("ps")
        .args(["-Eww", "-o", "command=", "-p", &pid.to_string()])
        .output()
        .ok()?;
    let text = String::from_utf8_lossy(&out.stdout).into_owned();
    folder_from(|name| shown_variable(&text, name))
}

#[cfg(windows)]
fn claude_folder(_pid: i64) -> Option<PathBuf> {
    None
}

/// the letter the system gives for the state of a process
#[cfg(target_os = "linux")]
fn state(pid: i64) -> Option<char> {
    let stat = fs::read(format!("/proc/{pid}/stat")).ok()?;
    let stat = String::from_utf8_lossy(&stat).into_owned();
    stat.rsplit_once(')')?.1.trim_start().chars().next()
}

#[cfg(all(unix, not(target_os = "linux")))]
fn state(pid: i64) -> Option<char> {
    let out = std::process::Command::new("ps")
        .args(["-o", "state=", "-p", &pid.to_string()])
        .output()
        .ok()?;
    String::from_utf8_lossy(&out.stdout).trim().chars().next()
}

#[cfg(windows)]
fn state(_pid: i64) -> Option<char> {
    None
}

/// gone, or ended and not reaped by its parent yet. An environment that reads empty does not tell: one in the middle
/// of an exec has none either
fn ended(pid: i64) -> bool {
    state(pid).map_or(!sys::alive(pid), |s| matches!(s, 'Z' | 'X'))
}

#[cfg(unix)]
fn folder_from(value: impl Fn(&str) -> Option<String>) -> Option<PathBuf> {
    match value("CLAUDE_CONFIG_DIR=") {
        Some(dir) => Some(PathBuf::from(dir)),
        None => value("HOME=").map(|home| Path::new(&home).join(".claude")),
    }
}

/// a variable in `ps -E` output, where the environment follows the arguments, separated by spaces: the value ends
/// before the next ` NAME=`
#[cfg(any(test, all(unix, not(target_os = "linux"))))]
fn shown_variable(text: &str, name: &str) -> Option<String> {
    let start = text.rfind(&format!(" {name}"))? + 1 + name.len();
    let rest = text[start..].trim_end_matches('\n');
    let is_name = |word: &str| {
        word.split_once('=').is_some_and(|(n, _)| {
            !n.is_empty() && n.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
        })
    };
    let end = rest
        .match_indices(' ')
        .find(|(i, _)| is_name(rest[i + 1..].split(' ').next().unwrap_or_default()))
        .map_or(rest.len(), |(i, _)| i);
    Some(rest[..end].to_string()).filter(|v| !v.is_empty())
}

impl Accounts {
    fn run_note(&self, launcher: i64) -> PathBuf {
        self.at(".switch").join(format!("{launcher}.run.json"))
    }

    /// a launcher runs the account from now on, also while no Claude Code process of it is up (the wait of a restart)
    pub fn note_run(&self, account: &str, launcher: i64) -> std::io::Result<()> {
        let mut note = py::Obj::new();
        note.insert("account".into(), Value::String(account.into()));
        fs::create_dir_all(self.at(".switch"))?;
        write_json(&self.run_note(launcher), &Value::Object(note))
    }

    pub fn drop_run(&self, launcher: i64) {
        let _ = fs::remove_file(self.run_note(launcher));
    }

    /// the account whose folder this is, by its real path
    fn account_at(&self, folder: &Path) -> Option<String> {
        let real = |p: &Path| sys::realpath(&p.to_string_lossy());
        let wanted = real(folder);
        self.ids()
            .into_iter()
            .find(|a| real(&self.credential_dir(a)) == wanted)
    }

    /// (launcher, account) of the launchers that run: the notes they keep and the restarts asked of them
    fn launchers(&self, procs: &[Proc]) -> Vec<(i64, String)> {
        let mut found = Vec::new();
        let notes = fs::read_dir(self.at(".switch"))
            .map(|d| d.filter_map(Result::ok).collect::<Vec<_>>())
            .unwrap_or_default();
        for entry in notes {
            let name = entry.file_name().to_string_lossy().into_owned();
            let pid = name.split('.').next().and_then(|p| p.parse::<i64>().ok());
            let Some(pid) = pid.filter(|_| name.ends_with(".json")) else {
                continue;
            };
            if !sys::alive(pid) {
                self.drop_run(pid);
                continue;
            }
            // the process id of a killed launcher may belong to another program by now: a launcher is a shell
            if !runs(procs, pid, "sh") {
                continue;
            }
            if let Some(account) = py::text(py::load_obj(entry.path()).get("account")) {
                found.push((pid, account.to_string()));
            }
        }
        found
    }

    /// every live session and launcher of the accounts
    pub fn users(&self) -> Vec<User> {
        self.among(table())
    }

    fn among(&self, procs: Vec<Proc>) -> Vec<User> {
        let launchers = self.launchers(&procs);
        let above = |pid: i64| {
            let (mut chain, mut at) = (Vec::new(), pid);
            while let Some(p) = procs.iter().find(|p| p.pid == at) {
                if chain.contains(&p.parent) || chain.len() > 64 {
                    break;
                }
                at = p.parent;
                chain.push(at);
            }
            chain
        };
        let mut sessions: Vec<(i64, String)> = Vec::new();
        for folder in self.ids().iter().map(|a| self.credential_dir(a)) {
            let notes = fs::read_dir(folder.join("sessions"))
                .map(|d| d.filter_map(Result::ok).collect::<Vec<_>>())
                .unwrap_or_default();
            for entry in notes {
                let note = py::load_obj(entry.path());
                let Some(pid) = py::number(note.get("pid")).map(|n| n as i64) else {
                    continue;
                };
                if !runs(&procs, pid, "claude") || sessions.iter().any(|(p, _)| *p == pid) {
                    continue;
                }
                let place = py::text(note.get("cwd")).unwrap_or("an unknown folder");
                sessions.push((pid, format!("Claude Code in {place}")));
            }
        }
        // a run that keeps no session note; on Windows the desktop app has the same name and its folder is unreadable
        if cfg!(unix) {
            for p in &procs {
                let program = p.args.split(' ').next().unwrap_or_default();
                if program.rsplit('/').next() == Some("claude")
                    && !sessions.iter().any(|(pid, _)| *pid == p.pid)
                {
                    sessions.push((p.pid, "Claude Code".into()));
                }
            }
        }
        let mut found = Vec::new();
        let mut covered = BTreeSet::new();
        for (pid, what) in sessions {
            let chain = above(pid);
            let launcher = launchers.iter().find(|(l, _)| chain.contains(l));
            let account = match claude_folder(pid) {
                Some(folder) => match self.account_at(&folder) {
                    Some(account) => Some(account),
                    None => continue,
                },
                None if ended(pid) => continue,
                None => launcher.map(|(_, account)| account.clone()),
            };
            covered.extend(
                launcher
                    .filter(|(_, a)| Some(a) == account.as_ref())
                    .map(|(l, a)| (*l, a.clone())),
            );
            found.push(User { account, pid, what });
        }
        for (pid, account) in launchers {
            if covered.insert((pid, account.clone())) {
                found.push(User {
                    account: Some(account),
                    pid,
                    what: "the ai-dev-team launcher".into(),
                });
            }
        }
        found
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(unix)]
    #[test]
    fn only_a_process_that_runs_is_a_session() {
        use std::io::{Read, Write};
        use std::process::{Command, Stdio};
        let accounts = Accounts {
            state: "/nonexistent/state".into(),
            shared_global: "/nonexistent/.claude.json".into(),
            shared: "/nonexistent/.claude".into(),
        };
        // the list was read while the process ran, whatever became of it since
        let users = |pid: u32| {
            accounts.among(vec![Proc {
                pid: pid.into(),
                parent: 1,
                args: "claude".into(),
            }])
        };
        let mut child = Command::new("/bin/cat")
            .env_clear()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        // `spawn` may return before the kernel has set up what /proc shows of the new program
        child.stdin.as_mut().unwrap().write_all(b"x").unwrap();
        let mut echo = [0];
        child
            .stdout
            .as_mut()
            .unwrap()
            .read_exact(&mut echo)
            .unwrap();
        let found = users(child.id());
        assert!(found.len() == 1 && found[0].account.is_none());

        drop(child.stdin.take());
        // SAFETY: waits for the child started above and leaves it unreaped
        let waited = unsafe {
            let mut info = std::mem::zeroed();
            libc::waitid(
                libc::P_PID,
                child.id(),
                &mut info,
                libc::WEXITED | libc::WNOWAIT,
            )
        };
        assert_eq!(waited, 0);
        assert!(sys::alive(child.id().into()), "not reaped yet");
        assert!(users(child.id()).is_empty(), "ended, not reaped");
        child.wait().unwrap();
        assert!(users(child.id()).is_empty(), "gone");
    }

    #[test]
    fn process_lines_and_variables_are_read() {
        let list = rows("  12     1 /sbin/init\n 340 12 claude -p \"a b\"\n77 1\nnot a line\n");
        let read: Vec<_> = list
            .iter()
            .map(|p| (p.pid, p.parent, p.args.as_str()))
            .collect();
        assert_eq!(
            read,
            [
                (12, 1, "/sbin/init"),
                (340, 12, "claude -p \"a b\""),
                (77, 1, "")
            ]
        );
        let text =
            "claude -p HOME=x PATH=/bin CLAUDE_CONFIG_DIR=/Users/a b/state/work HOME=/Users/a b\n";
        assert_eq!(
            shown_variable(text, "CLAUDE_CONFIG_DIR=").as_deref(),
            Some("/Users/a b/state/work")
        );
        assert_eq!(shown_variable(text, "HOME=").as_deref(), Some("/Users/a b"));
        assert_eq!(shown_variable("claude -p hi", "HOME="), None);
    }
}
