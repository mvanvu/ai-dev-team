//! `end-clean-procs <repo> <fix 0|1> <CLAUDE_PID> <ssh agents 0|1>` (COST-39): orphaned processes with no terminal,
//! started from this Claude Code session or one that has ended, that point into the repository; with fix 1 they are
//! stopped. Linux only (`/proc`).

use super::arg;

#[cfg(unix)]
mod scan {
    use super::super::py;
    use std::collections::HashSet;
    use std::fs;
    use std::io::ErrorKind;

    fn stat(pid: &str) -> Option<Vec<String>> {
        let text = fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
        let (_, after) = text.rsplit_once(')')?;
        Some(after.split_whitespace().map(str::to_string).collect())
    }

    fn field(fields: &[String], i: usize) -> Option<i64> {
        fields.get(i)?.parse().ok()
    }

    /// A process that hides itself (ssh-agent) has a root-owned /proc folder; its real uid is in status.
    fn owner(pid: &str) -> Option<i64> {
        let text = fs::read_to_string(format!("/proc/{pid}/status")).ok()?;
        for line in text.lines() {
            if line.starts_with("Uid:") {
                return line.split_whitespace().nth(1)?.parse().ok();
            }
        }
        Some(-1)
    }

    fn comm(pid: &str) -> Option<String> {
        fs::read_to_string(format!("/proc/{pid}/comm"))
            .ok()
            .map(|s| s.trim().to_string())
    }

    fn started(pid: &str) -> Option<i64> {
        field(&stat(pid)?, 19)
    }

    fn pids() -> Vec<String> {
        fs::read_dir("/proc")
            .map(|rd| {
                rd.filter_map(|e| e.ok())
                    .map(|e| e.file_name().to_string_lossy().into_owned())
                    .filter(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
                    .collect()
            })
            .unwrap_or_default()
    }

    fn alive(pid: i64) -> bool {
        // SAFETY: signal 0 only checks that the process exists and may be signalled.
        unsafe { libc::kill(pid as libc::pid_t, 0) == 0 }
    }

    fn signal(pid: i64, sig: libc::c_int) -> bool {
        // SAFETY: plain kill(2) on a pid this scan found.
        unsafe { libc::kill(pid as libc::pid_t, sig) == 0 }
    }

    enum Seen {
        Skip,
        Agent,
        Proc {
            fields: Vec<String>,
            env: Vec<Vec<u8>>,
            cmd: String,
            cwd: String,
            socks: Vec<String>,
        },
        Socks(Vec<String>),
    }

    fn look(p: &str, uid: i64, roots: &HashSet<i64>) -> Seen {
        if owner(p) != Some(uid) {
            return Seen::Skip;
        }
        let Some(fields) = stat(p) else {
            return Seen::Skip;
        };
        let (Some(tty), Some(ppid)) = (field(&fields, 4), field(&fields, 1)) else {
            return Seen::Skip;
        };
        let env = match fs::read(format!("/proc/{p}/environ")) {
            Ok(raw) => raw
                .split(|&b| b == 0)
                .map(<[u8]>::to_vec)
                .collect::<Vec<_>>(),
            Err(e) if e.kind() == ErrorKind::PermissionDenied => {
                let agent =
                    tty == 0 && roots.contains(&ppid) && comm(p).as_deref() == Some("ssh-agent");
                return if agent { Seen::Agent } else { Seen::Skip };
            }
            Err(_) => return Seen::Skip,
        };
        let socks: Vec<String> = env
            .iter()
            .filter_map(|e| e.strip_prefix(b"SSH_AUTH_SOCK="))
            .map(|v| String::from_utf8_lossy(v).into_owned())
            .collect();
        let Ok(cmd) = fs::read(format!("/proc/{p}/cmdline")) else {
            return Seen::Socks(socks);
        };
        let cmd: Vec<u8> = cmd
            .into_iter()
            .map(|b| if b == 0 { b' ' } else { b })
            .collect();
        let cmd = String::from_utf8_lossy(&cmd).trim().to_string();
        let Ok(cwd) = fs::read_link(format!("/proc/{p}/cwd")) else {
            return Seen::Socks(socks);
        };
        Seen::Proc {
            fields,
            env,
            cmd,
            cwd: cwd.to_string_lossy().into_owned(),
            socks,
        }
    }

    pub fn run(repo: &str, fix: bool, session: &str, ssh_agents: bool) -> i32 {
        let repo = py::realpath(repo);
        if !std::path::Path::new("/proc/self").is_dir() {
            println!("COST-39 end-clean: no /proc here; leaked processes are not checked");
            return 0;
        }
        // SAFETY: getuid cannot fail.
        let uid = unsafe { libc::getuid() } as i64;
        let in_repo = |t: &str| t == repo || t.contains(&format!("{repo}/")) || t.ends_with(&repo);

        let mut mine = HashSet::new();
        let mut pid = std::process::id() as i64;
        while pid > 1 {
            mine.insert(pid);
            match stat(&pid.to_string()).and_then(|f| field(&f, 1)) {
                Some(parent) => pid = parent,
                None => break,
            }
        }
        let mut roots: HashSet<i64> = HashSet::from([1]);
        for p in pids() {
            if owner(&p) == Some(uid) && comm(&p).as_deref() == Some("systemd") {
                roots.insert(p.parse().unwrap_or(1));
            }
        }
        let session_start = if !session.is_empty() && session.bytes().all(|b| b.is_ascii_digit()) {
            started(session)
        } else {
            None
        };

        let mut leaked: Vec<(i64, String)> = Vec::new();
        let mut socks: HashSet<String> = HashSet::new();
        let mut agents: Vec<i64> = Vec::new();
        for p in pids() {
            let n: i64 = p.parse().unwrap_or(0);
            if mine.contains(&n) {
                continue;
            }
            let (fields, env, cmd, cwd) = match look(&p, uid, &roots) {
                Seen::Skip => continue,
                Seen::Agent => {
                    agents.push(n);
                    continue;
                }
                Seen::Socks(s) => {
                    socks.extend(s);
                    continue;
                }
                Seen::Proc {
                    fields,
                    env,
                    cmd,
                    cwd,
                    socks: s,
                } => {
                    socks.extend(s);
                    (fields, env, cmd, cwd)
                }
            };
            let has = |want: &[u8]| env.iter().any(|e| e.as_slice() == want);
            if field(&fields, 4) != Some(0)
                || !field(&fields, 1).is_some_and(|pp| roots.contains(&pp))
                || !has(b"CLAUDECODE=1")
                || has(b"AI_DEV_TEAM_KEEP_CHILDREN=1")
            {
                continue;
            }
            let owner_pid = env
                .iter()
                .find_map(|e| e.strip_prefix(b"CLAUDE_PID="))
                .map(|v| String::from_utf8_lossy(v).into_owned())
                .unwrap_or_default();
            if !owner_pid.is_empty()
                && owner_pid != session
                && std::path::Path::new(&format!("/proc/{owner_pid}")).exists()
            {
                continue;
            }
            let values = env.iter().map(|e| {
                let text = String::from_utf8_lossy(e).into_owned();
                text.split_once('=')
                    .map(|(_, v)| v.to_string())
                    .unwrap_or_default()
            });
            let mut texts = vec![cwd, cmd.clone()].into_iter().chain(values);
            if texts.any(|t| in_repo(&t)) {
                let shown: String = cmd.chars().take(120).collect();
                leaked.push((n, if shown.is_empty() { "?".into() } else { shown }));
            }
        }
        // `ssh-agent -s` names its socket after the process that ran it and forks once, so the agent's pid is that one
        // plus one; one started during this session whose launcher is gone and whose socket no process holds is
        // unreachable
        if let (true, Some(start)) = (ssh_agents, session_start) {
            for pid in agents {
                let Some(s) = started(&pid.to_string()) else {
                    continue;
                };
                if s < start {
                    continue;
                }
                let found = agent_sockets(pid - 1, uid);
                if !found.is_empty()
                    && !std::path::Path::new(&format!("/proc/{}", pid - 1)).exists()
                    && !found.iter().any(|f| socks.contains(f))
                {
                    leaked.push((
                        pid,
                        format!("ssh-agent -s (socket {}, launcher gone, unused)", found[0]),
                    ));
                }
            }
        }
        for (pid, cmd) in &leaked {
            println!(
                "COST-39 leaked process {pid}: {cmd}{}",
                if fix {
                    ""
                } else {
                    " — stop it (end-clean --fix)"
                }
            );
        }
        if !fix || leaked.is_empty() {
            return i32::from(!leaked.is_empty());
        }
        for (pid, _) in &leaked {
            signal(*pid, libc::SIGTERM);
        }
        std::thread::sleep(std::time::Duration::from_secs(3));
        let mut left = 0;
        for (pid, _) in &leaked {
            if signal(*pid, libc::SIGKILL) {
                std::thread::sleep(std::time::Duration::from_millis(200));
                if alive(*pid) {
                    left += 1;
                }
            }
        }
        let still = if left > 0 {
            format!(", {left} still running")
        } else {
            String::new()
        };
        println!(
            "COST-39 end-clean: stopped {} leaked process(es){still}",
            leaked.len() - left
        );
        i32::from(left > 0)
    }

    /// `/tmp/ssh-*/agent.<launcher>` sockets owned by this user.
    fn agent_sockets(launcher: i64, uid: i64) -> Vec<String> {
        use std::os::unix::fs::MetadataExt;
        let mut dirs: Vec<String> = fs::read_dir("/tmp")
            .map(|rd| {
                rd.filter_map(|e| e.ok())
                    .map(|e| e.file_name().to_string_lossy().into_owned())
                    .filter(|n| n.starts_with("ssh-"))
                    .collect()
            })
            .unwrap_or_default();
        dirs.sort();
        dirs.into_iter()
            .map(|d| format!("/tmp/{d}/agent.{launcher}"))
            .filter(|p| {
                fs::symlink_metadata(p).is_ok()
                    && fs::metadata(p).is_ok_and(|m| m.uid() as i64 == uid)
            })
            .collect()
    }
}

pub fn end_clean_procs(args: &[String]) -> i32 {
    let usage = "end-clean-procs <repo> <fix 0|1> <CLAUDE_PID> <ssh agents 0|1>";
    let (repo, fix) = match (arg(args, 0, usage), arg(args, 1, usage)) {
        (Ok(r), Ok(f)) => (r, f == "1"),
        (Err(c), _) | (_, Err(c)) => return c,
    };
    let session = args.get(2).map_or("", String::as_str);
    let ssh_agents = args.get(3).is_none_or(|v| v != "0");
    #[cfg(unix)]
    {
        scan::run(repo, fix, session, ssh_agents)
    }
    #[cfg(not(unix))]
    {
        let _ = (repo, fix, session, ssh_agents);
        println!("COST-39 end-clean: no /proc here; leaked processes are not checked");
        0
    }
}
