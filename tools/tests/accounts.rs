//! The account tool and the launcher and installer that call it, run on temporary homes only.
#![cfg(unix)]

use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::Write;
use std::os::unix::fs::{symlink, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Mutex, RwLock, RwLockReadGuard};
use std::thread::sleep;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const TOOL: &str = env!("CARGO_BIN_EXE_ai-dev-team-tool");
const STAR: &str = "\u{2b50}";
const BAR: &str = " \u{2502} ";
const FAR: &str = "2999-01-01T00:00:00Z";

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .to_path_buf()
}

fn launcher_path() -> PathBuf {
    root().join("scripts").join("ai-dev-team")
}

/// a copy of the launcher in a plugin folder of its own, with the shim that runs the tool
fn place_launcher(plugin_root: &Path) -> PathBuf {
    let launcher = plugin_root.join("scripts/ai-dev-team");
    fs::create_dir_all(launcher.parent().unwrap()).unwrap();
    fs::create_dir_all(plugin_root.join("bin")).unwrap();
    fs::copy(launcher_path(), &launcher).unwrap();
    fs::copy(root().join("bin/run"), plugin_root.join("bin/run")).unwrap();
    launcher
}

struct Tmp(PathBuf);

impl Drop for Tmp {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn tmp() -> Tmp {
    static N: AtomicUsize = AtomicUsize::new(0);
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!(
        "adt-accounts-{}-{}-{stamp}",
        std::process::id(),
        N.fetch_add(1, Ordering::SeqCst)
    ));
    fs::create_dir_all(&dir).unwrap();
    Tmp(fs::canonicalize(&dir).unwrap())
}

fn write(path: &Path, text: &str) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}

fn write_json(path: &Path, v: &Value) {
    write(path, &v.to_string());
}

fn read_json(path: &Path) -> Value {
    fs::read_to_string(path)
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or(Value::Null)
}

fn script(path: &Path, body: &str) {
    write(path, body);
    fs::set_permissions(path, fs::Permissions::from_mode(0o755)).unwrap();
}

fn append(path: &Path, text: &str) {
    fs::OpenOptions::new()
        .append(true)
        .create(true)
        .open(path)
        .unwrap()
        .write_all(text.as_bytes())
        .unwrap();
}

fn now_ms() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs_f64()
        * 1000.0
}

fn iso(ms: f64) -> String {
    let secs = (ms / 1000.0).floor() as i64;
    let (days, rest) = (secs.div_euclid(86_400), secs.rem_euclid(86_400));
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    format!(
        "{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z",
        rest / 3600,
        rest % 3600 / 60,
        rest % 60
    )
}

fn now_stamp() -> String {
    iso(now_ms())
}

type Env = BTreeMap<String, String>;

fn base_env(home: &Path) -> Env {
    let mut env: Env = std::env::vars()
        .filter(|(k, _)| {
            !k.starts_with("CLAUDE_CONFIG_DIR")
                && !k.starts_with("AI_DEV_TEAM")
                && !k.starts_with("XDG_STATE")
                && !k.starts_with("ANTHROPIC_")
                && k != "CLAUDE_CODE_OAUTH_TOKEN"
        })
        .collect();
    env.insert("HOME".into(), home.display().to_string());
    env.insert("AI_DEV_TEAM_TOOL".into(), TOOL.into());
    env
}

fn with(env: &Env, pairs: &[(&str, &str)]) -> Env {
    let mut out = env.clone();
    for (k, v) in pairs {
        out.insert((*k).into(), (*v).into());
    }
    out
}

fn shown(p: &Path) -> String {
    p.display().to_string()
}

#[derive(Debug)]
struct Out {
    code: i32,
    stdout: String,
    stderr: String,
}

fn exec(mut command: Command, env: &Env, stdin: Stdio) -> Out {
    command
        .env_clear()
        .envs(env)
        .stdin(stdin)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let out = command.output().unwrap();
    Out {
        code: out.status.code().unwrap_or(-1),
        stdout: String::from_utf8_lossy(&out.stdout).into_owned(),
        stderr: String::from_utf8_lossy(&out.stderr).into_owned(),
    }
}

fn bash(script: &Path, args: &[&str], env: &Env) -> Out {
    let mut c = Command::new("bash");
    c.arg(script).args(args);
    exec(c, env, Stdio::null())
}

fn tool(state: &Path, global: &Path, args: &[&str], env: &Env) -> Out {
    let mut c = Command::new(TOOL);
    c.arg("accounts").arg(state).arg(global).args(args);
    exec(c, env, Stdio::null())
}

/// the two ends of a new terminal
fn pty() -> (i32, fs::File) {
    static PTS: Mutex<()> = Mutex::new(());
    let _guard = PTS.lock().unwrap();
    // SAFETY: plain pty calls; ptsname's static buffer is read under the lock
    unsafe {
        let m = libc::posix_openpt(libc::O_RDWR | libc::O_NOCTTY);
        assert!(m >= 0);
        assert_eq!(libc::grantpt(m), 0);
        assert_eq!(libc::unlockpt(m), 0);
        let name = std::ffi::CStr::from_ptr(libc::ptsname(m))
            .to_string_lossy()
            .into_owned();
        let slave = fs::OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(libc::O_NOCTTY)
            .open(name)
            .unwrap();
        (m, slave)
    }
}

/// the launcher on a terminal: `typed` waits in the terminal's input before it starts
fn tty(typed: &str, args: &[&str], env: &Env) -> Out {
    let (master, slave) = pty();
    // SAFETY: writes to the master end opened above
    unsafe {
        libc::write(master, typed.as_ptr().cast(), typed.len());
    }
    let mut c = Command::new("bash");
    c.arg(launcher_path()).args(args);
    let out = exec(c, env, Stdio::from(slave));
    // SAFETY: closes the master end opened above
    unsafe {
        libc::close(master);
    }
    out
}

fn lines(path: &Path) -> Vec<String> {
    fs::read_to_string(path)
        .map(|t| t.lines().map(String::from).collect())
        .unwrap_or_default()
}

fn heads(text: &str) -> Vec<String> {
    text.lines()
        .map(|l| l.split(BAR).next().unwrap().to_string())
        .collect()
}

fn mode(path: &Path) -> u32 {
    fs::metadata(path).unwrap().permissions().mode() & 0o777
}

fn signed(dir: &Path) {
    write(&dir.join(".team-signed-in"), "");
}

fn is_link(p: &Path) -> bool {
    fs::symlink_metadata(p).is_ok_and(|m| m.file_type().is_symlink())
}

const FAKE_CLAUDE: &str = r#"#!/usr/bin/env bash
if [ "$1 $2" = "auth login" ]; then
  echo '{"claudeAiOauth": {"t": 1}}' > "$CLAUDE_CONFIG_DIR/.credentials.json"
  printf '{"projects": {}, "oauthAccount": {"emailAddress": "%s"}}' "$LOGIN_EMAIL" > "$CLAUDE_CONFIG_DIR/.claude.json"
  exit 0
fi
if [ "$1" = auth ]; then
  [ -f "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/.credentials.json" ] && echo '{"loggedIn": true}' || echo '{"loggedIn": false}'
  exit 0
fi
echo "$AI_DEV_TEAM_ACCOUNT|${CLAUDE_CONFIG_DIR:-shared}|$*" >> "$LOG"
[ -n "${NO_SWITCH:-}" ] && exit 0
case $(wc -l < "$LOG") in
  1) echo '{"account":"work.person","session":"abcd1234-aaaa","prompt":""}' > "$AI_DEV_TEAM_SWITCH" ;;
  2) echo '{"account":"default","session":"abcd1234-aaaa","prompt":"go on"}' > "$AI_DEV_TEAM_SWITCH" ;;
  3) echo '{"account":"../x","session":"abcd1234-aaaa"}' > "$AI_DEV_TEAM_SWITCH" ;;
esac
"#;

struct Home {
    _tmp: Tmp,
    base: PathBuf,
    home: PathBuf,
    state: PathBuf,
    global: PathBuf,
    env: Env,
}

impl Home {
    fn new() -> Home {
        let t = tmp();
        let base = t.0.clone();
        let home = base.join("home");
        fs::create_dir_all(home.join(".claude/projects")).unwrap();
        write(&home.join(".claude/settings.json"), "{}");
        write(&home.join(".claude/.credentials.json"), r#"{"shared": 1}"#);
        write(
            &home.join(".claude.json"),
            r#"{"oauthAccount": {"emailAddress": "x"}, "projects": {}}"#,
        );
        let fake = base.join("fake-claude");
        script(&fake, FAKE_CLAUDE);
        let mut env = base_env(&home);
        env.insert("LOG".into(), shown(&base.join("log")));
        env.insert("AI_DEV_TEAM_BIN".into(), shown(&fake));
        env.insert("LOGIN_EMAIL".into(), "work.person@example.com".into());
        let state = home.join(".local/state/ai-dev-team/accounts");
        Home {
            _tmp: t,
            global: home.join(".claude.json"),
            base,
            home,
            state,
            env,
        }
    }
    fn run(&self, args: &[&str]) -> Out {
        bash(&launcher_path(), args, &self.env)
    }
    fn names(&self, args: &[&str]) -> Out {
        tool(&self.state, &self.global, args, &self.env)
    }
    fn log(&self) -> Vec<String> {
        lines(&self.base.join("log"))
    }
}

#[test]
fn launcher_names_menus_restarts_and_moves() {
    let h = Home::new();
    let (state, home) = (&h.state, &h.home);
    let alone = tty("1\n", &["default"], &h.env);
    assert!(
        alone.code == 1
            && alone.stderr.contains("only signed-in account")
            && !state.join(".default").exists(),
        "{alone:?}"
    );
    assert!(
        h.run(&["--account", "work"]).code == 64 && !h.base.join("log").exists(),
        "an unknown account is refused first"
    );
    // a sign-in without a name takes its folder id from the Claude e-mail; the name shown is that e-mail
    let login = h.run(&["login"]);
    let work = state.join("work.person");
    assert!(
        login.code == 0
            && work.join(".team-signed-in").exists()
            && login.stdout.contains("work.person@example.com"),
        "{login:?}"
    );
    assert_eq!(
        h.run(&["rename", "work.person@example.com", "Work"]).code,
        0
    );
    assert_eq!(h.names(&["resolve", "work"]).stdout.trim(), "work.person");
    assert_eq!(
        heads(&h.run(&["list"]).stdout),
        [
            format!("x {STAR}, the shared login, the default"),
            "Work (work.person@example.com)".into()
        ]
    );
    // the picker is a menu of the signed-in accounts other than the default: arrows move (and stop at the ends),
    // Enter picks, q cancels, and it needs a terminal
    for spare in ["spare", "spare2"] {
        signed(&state.join(spare));
        write(&state.join(spare).join(".claude.json"), "{}");
    }
    let (down, up) = ("\x1b[B", "\x1b[A");
    let picked = tty(&format!("{down}{down}{down}{up}\n"), &["default"], &h.env);
    assert!(
        picked.code == 0
            && picked.stdout.contains("Default now: x")
            && picked.stderr.contains("\x1b[7m> spare2")
            && picked.stderr.contains("  Work (work.person@example.com)")
            && !picked.stderr.contains("shared login"),
        "{picked:?}"
    );
    assert_eq!(h.names(&["default"]).stdout.trim(), "spare2");
    assert_eq!(
        heads(&h.run(&["list"]).stdout),
        [
            format!("x {STAR}, the shared login"),
            "spare".into(),
            "spare2, the default".into(),
            "Work (work.person@example.com)".into()
        ]
    );
    let kept = tty("q", &["default"], &h.env);
    assert!(
        kept.code == 0
            && kept.stdout.contains("stays spare2")
            && kept
                .stderr
                .contains("  spare2, the default of ai-dev-team, not of plain claude")
            && kept
                .stderr
                .contains(&format!("  x {STAR}, the shared login")),
        "{kept:?}"
    );
    assert_eq!(h.names(&["default"]).stdout.trim(), "spare2");
    assert_eq!(h.run(&["default"]).code, 64, "no terminal: refused");
    let back = tty(&format!("{down}{down}{down}\n"), &["default"], &h.env);
    assert_eq!(back.code, 0, "{back:?}");
    assert!(
        !state.join(".default").exists(),
        "picking the shared login drops the saved default"
    );
    fs::remove_dir_all(state.join("spare")).unwrap();
    fs::remove_dir_all(state.join("spare2")).unwrap();
    assert_eq!(h.names(&["name", "default"]).stdout.trim(), "x");
    assert_eq!(
        h.run(&["rename", "default", "list"]).code,
        2,
        "a command word is no name"
    );

    h.run(&[
        "--model",
        "opus",
        "--dangerously-skip-permissions",
        "first prompt",
    ]);
    assert_eq!(
        h.log(),
        [
            "default|shared|--model opus --dangerously-skip-permissions first prompt".to_string(),
            format!("work.person|{}|--model opus --dangerously-skip-permissions --resume abcd1234-aaaa", work.display()),
            "default|shared|--model opus --dangerously-skip-permissions --resume abcd1234-aaaa go on".into(),
        ]
    );
    let linked: BTreeSet<String> = fs::read_dir(&work)
        .unwrap()
        .filter_map(Result::ok)
        .filter(|e| e.file_type().unwrap().is_symlink())
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    let want: BTreeSet<String> = [
        "projects",
        "settings.json",
        "sessions",
        "todos",
        "file-history",
        "plans",
        "shell-snapshots",
    ]
    .map(String::from)
    .into();
    let stored = read_json(&work.join(".claude.json"));
    assert_eq!((mode(state), mode(&work)), (0o700, 0o700));
    assert_eq!(linked, want);
    assert_eq!(
        stored["oauthAccount"],
        json!({"emailAddress": "work.person@example.com"})
    );
    assert!(stored.get("projects").is_some());
    assert_eq!(
        read_json(&work.join(".credentials.json")),
        json!({"claudeAiOauth": {"t": 1}})
    );
    assert_eq!(h.run(&["remove", "default"]).code, 64);
    let qa_dir = h.base.join("p/.ai-dev-team/workspace/qa-artifacts/c");
    let qa = bash(
        &launcher_path(),
        &[],
        &with(&h.env, &[("CLAUDE_CONFIG_DIR", &shown(&qa_dir))]),
    );
    assert!(
        qa.code == 64 && qa.stderr.contains(".ai-dev-team") && h.log().len() == 3,
        "{qa:?}"
    );

    // without --account the launcher starts the default account, then the account run last
    h.names(&["set-default", "work.person"]);
    h.run(&["hello"]);
    assert_eq!(
        h.log().last().unwrap(),
        &format!("work.person|{}|hello", work.display())
    );
    h.names(&["set-default", "default"]);
    h.run(&["--account", "work.person", "x"]);
    h.run(&["hi"]);
    assert_eq!(
        h.log().last().unwrap(),
        &format!("work.person|{}|hi", work.display())
    );

    // in a terminal, an account at 90% or more of its 5h or 7d quota offers a signed-in account with room (Enter
    // switches, Esc keeps), and a print run or --account never asks
    let quota = state.join(".quota");
    for (acc, mail, pct) in [
        ("default", "x", 10),
        ("work.person", "work.person@example.com", 95),
    ] {
        write_json(
            &quota.join(format!("{acc}.json")),
            &json!({"email": mail, "at": now_ms(), "windows": [
            {"kind": "five_hour", "pct": pct, "resetsAt": FAR}]}),
        );
    }
    signed(&state.join("roomy"));
    write_json(
        &quota.join("roomy.json"),
        &json!({"email": "roomy@example.com", "at": now_ms(), "windows": [
        {"kind": "five_hour", "pct": 50, "resetsAt": FAR}]}),
    );
    let switched = tty("\x1b[B\n", &["one"], &h.env);
    h.names(&["set-last", "work.person"]);
    let kept = tty("\x1b", &["two"], &h.env);
    let printed = tty("\n", &["-p", "three"], &h.env);
    h.names(&["set-last", "work.person"]);
    let kept_row = tty("\x1b[B\x1b[B\n", &["four"], &h.env);
    let w = work.display();
    let log = h.log();
    assert_eq!(
        log[log.len() - 4..],
        [
            "default|shared|one".to_string(),
            format!("work.person|{w}|two"),
            format!("work.person|{w}|-p three"),
            format!("work.person|{w}|four")
        ]
    );
    assert!(
        switched.stderr.contains("Work is at 90% or more")
            && kept.stderr.contains("90% or more")
            && !printed.stderr.contains("90% or more")
    );
    let s = &switched.stderr;
    assert!(
        s.contains(&format!("\x1b[7m> Switch to x {STAR}"))
            && s.contains("  Switch to roomy@example.com \u{2502} 5h 50%")
            && s.find("Switch to roomy") < s.find("Switch to x")
            && s.contains("Keep Work")
            && s.contains("5h 95%")
            && kept_row.stderr.contains("\x1b[7m> Keep Work"),
        "{s:?}"
    );
    fs::remove_dir_all(state.join("roomy")).unwrap();
    for acc in ["default", "work.person", "roomy"] {
        fs::remove_file(quota.join(format!("{acc}.json"))).unwrap();
    }
    h.names(&["set-last", "default"]);

    // every pair of signed-in logins is approved in the config of the account about to start and the folder trusted,
    // nothing else changes
    for (path, user, org) in [
        (h.global.clone(), "u0", "o0"),
        (work.join(".claude.json"), "u1", "o1"),
    ] {
        let mut data = read_json(&path);
        data["oauthAccount"]["accountUuid"] = json!(user);
        data["oauthAccount"]["organizationUuid"] = json!(org);
        write_json(&path, &data);
    }
    let before = read_json(&work.join(".claude.json"));
    let proj = shown(&h.base.join("proj"));
    h.names(&["approve-moves", "work.person", &proj]);
    let mut after = read_json(&work.join(".claude.json"));
    assert_eq!(
        after["projects"][&proj],
        json!({"hasTrustDialogAccepted": true})
    );
    let after_obj = after.as_object_mut().unwrap();
    after_obj.insert("projects".into(), before["projects"].clone());
    assert_eq!(
        after_obj.shift_remove("approvedAccountMoves"),
        Some(json!({"login:u0:o0>login:u1:o1": true, "login:u1:o1>login:u0:o0": true}))
    );
    assert_eq!(after, before);
    assert_eq!(mode(&work.join(".claude.json")), 0o600);
    assert!(read_json(&h.global).get("approvedAccountMoves").is_none());

    // an account is its credential's login: a .claude.json recording another login names nothing, the session's
    // note (the profile API's answer) names it, a note of another login is ignored, and moves are keyed by the
    // credential
    write_json(
        &home.join(".claude/.credentials.json"),
        &json!({"claudeAiOauth": {"accessToken": "a", "accountUuid": "u9", "organizationUuid": "o9"}}),
    );
    let note = quota.join("default.json");
    let stale = h.names(&["name", "default"]).stdout;
    write_json(
        &note,
        &json!({"email": "real@example.com", "uuid": "u9", "windows": []}),
    );
    let real = h.names(&["name", "default"]).stdout;
    write_json(
        &note,
        &json!({"email": "old@example.com", "uuid": "u0", "windows": []}),
    );
    let old = h.names(&["name", "default"]).stdout;
    h.names(&["approve-moves", "work.person"]);
    let moves = read_json(&work.join(".claude.json"))["approvedAccountMoves"].clone();
    assert_eq!(
        (stale.trim(), real.trim(), old.trim()),
        ("default", "real@example.com", "default")
    );
    assert!(moves.get("login:u9:o9>login:u1:o1").is_some(), "{moves}");
}

#[test]
fn approve_moves_always_trusts_the_started_folder() {
    let h = Home::new();
    let folder = |name: &str| {
        let path = h.base.join(name);
        fs::create_dir_all(&path).unwrap();
        shown(&path)
    };
    let (parent, repo) = (folder("ws"), folder("ws/repo"));
    let started = |config: &Value, args: &[&str]| {
        write_json(&h.global, config);
        h.names(&[&["approve-moves", "default"], args].concat());
        read_json(&h.global)
    };
    let trust = json!({"hasTrustDialogAccepted": true});

    // a trusted parent does not cover a repository under it, and the entry keeps its other fields
    let config =
        |entry: Value| json!({"theme": "dark", "projects": {&parent: trust, &repo: entry}});
    let kept = config(json!({"allowedTools": ["x"], "hasTrustDialogAccepted": true}));
    for entry in [
        json!({"allowedTools": ["x"]}),
        json!({"allowedTools": ["x"], "hasTrustDialogAccepted": false}),
    ] {
        assert_eq!(started(&config(entry), &[&repo]), kept);
    }
    // a launcher that started before an update still names the account it left
    assert_eq!(
        started(&json!({"theme": "dark"}), &[&repo, "work"]),
        json!({"theme": "dark", "projects": {&repo: trust}})
    );

    // Claude Code looks a linked folder up by its real path
    let link = h.base.join("link");
    symlink(&repo, &link).unwrap();
    assert_eq!(
        started(&json!({"projects": {}}), &[&shown(&link)]),
        json!({"projects": {&repo: trust}})
    );

    // an entry that is already there leaves the file as it is, byte for byte
    let text = format!("{{ \"projects\" : {} }}", json!({&repo: trust}));
    write(&h.global, &text);
    h.names(&["approve-moves", "default", &repo]);
    assert_eq!(fs::read_to_string(&h.global).unwrap(), text);

    // the home folder, a link to it included, gets no entry
    let home_link = h.base.join("home-link");
    symlink(&h.home, &home_link).unwrap();
    for path in [&h.home, &home_link] {
        let untouched = json!({"projects": {}});
        assert_eq!(started(&untouched, &[&shown(path)]), untouched);
    }

    // an empty config or none yet is a first start too; one that does not parse is left for Claude Code to restore
    let only = json!({"projects": {&repo: trust}});
    assert_eq!(started(&json!({}), &[&repo]), only);
    fs::remove_file(&h.global).unwrap();
    h.names(&["approve-moves", "default", &repo]);
    assert_eq!(read_json(&h.global), only);
    assert_eq!(mode(&h.global), 0o600);
    write(&h.global, "{\"projects\": ");
    h.names(&["approve-moves", "default", &repo]);
    assert_eq!(fs::read_to_string(&h.global).unwrap(), "{\"projects\": ");
}

#[test]
fn approve_moves_keeps_what_a_locked_writer_saves() {
    let h = Home::new();
    write_json(&h.global, &json!({"count": 0}));
    let lock = h.home.join(".claude.json.lock");
    let stop = AtomicUsize::new(0);
    let repos: Vec<String> = (0..60)
        .map(|i| shown(&h.base.join(format!("r{i}"))))
        .collect();
    let saved = std::thread::scope(|s| {
        let writer = s.spawn(|| {
            let mut saved = 0;
            while stop.load(Ordering::SeqCst) == 0 {
                if fs::create_dir(&lock).is_err() {
                    sleep(Duration::from_micros(200));
                    continue;
                }
                let mut data = read_json(&h.global);
                sleep(Duration::from_millis(3));
                saved += 1;
                data["count"] = json!(saved);
                data[format!("k{saved}")] = json!(1);
                let next = h.home.join("next.json");
                write_json(&next, &data);
                fs::rename(&next, &h.global).unwrap();
                fs::remove_dir(&lock).unwrap();
                sleep(Duration::from_millis(1));
            }
            saved
        });
        for repo in &repos {
            h.names(&["approve-moves", "default", repo]);
        }
        stop.store(1, Ordering::SeqCst);
        writer.join().unwrap()
    });
    let data = read_json(&h.global);
    let lost: Vec<_> = (1..=saved)
        .filter(|i| data.get(format!("k{i}")).is_none())
        .collect();
    let untrusted: Vec<_> = repos
        .iter()
        .filter(|r| data["projects"][*r]["hasTrustDialogAccepted"] != json!(true))
        .collect();
    assert!(saved > 20, "the writer hardly ran: {saved}");
    assert!(
        lost.is_empty() && untrusted.is_empty(),
        "of {saved} saves lost {lost:?}, untrusted {untrusted:?}"
    );
    assert!(!lock.exists());
}

#[test]
fn approve_moves_locks_as_claude_code_does() {
    let h = Home::new();
    let lock = h.home.join(".claude.json.lock");
    let repo = shown(&h.base.join("repo"));
    let trusted =
        || read_json(&h.global)["projects"][&repo]["hasTrustDialogAccepted"] == json!(true);
    let locked = |age: u64| {
        write_json(&h.global, &json!({}));
        fs::create_dir(&lock).unwrap();
        fs::File::open(&lock)
            .unwrap()
            .set_modified(SystemTime::now() - Duration::from_secs(age))
            .unwrap();
        let started = Instant::now();
        h.names(&["approve-moves", "default", &repo]);
        started.elapsed().as_secs_f64()
    };
    let took = locked(11);
    assert!(
        took < 1.0 && trusted() && !lock.exists(),
        "a lock a dead process left: {took}"
    );
    let took = locked(0);
    assert!(
        (1.0..5.0).contains(&took) && trusted() && lock.exists(),
        "a held lock is waited for, never taken: {took}"
    );
    // nothing to write: no wait
    let started = Instant::now();
    h.names(&["approve-moves", "default", &repo]);
    assert!(started.elapsed().as_secs_f64() < 1.0);
}

#[test]
fn approve_moves_writes_through_a_link_and_leaves_a_lost_config_to_its_backup() {
    let h = Home::new();
    let repo = shown(&h.base.join("repo"));
    let real = h.base.join("dotfiles/claude.json");
    write_json(&real, &json!({"theme": "dark"}));
    fs::remove_file(&h.global).unwrap();
    symlink(&real, &h.global).unwrap();
    h.names(&["approve-moves", "default", &repo]);
    assert!(is_link(&h.global));
    assert_eq!(
        read_json(&real),
        json!({"theme": "dark", "projects": {&repo: {"hasTrustDialogAccepted": true}}})
    );
    fs::remove_file(&h.global).unwrap();
    write(
        &h.home
            .join(".claude/backups/.claude.json.backup.1700000000000"),
        "{}",
    );
    h.names(&["approve-moves", "default", &repo]);
    assert!(
        !h.global.exists(),
        "Claude Code shows how to restore it only while it is missing"
    );
}

#[test]
fn launcher_trusts_its_folder_and_drops_an_older_launchers_variable() {
    let h = Home::new();
    let repo = h.base.join("repo");
    fs::create_dir_all(&repo).unwrap();
    let link = h.base.join("repo-link");
    symlink(&repo, &link).unwrap();
    let seen = h.base.join("seen");
    let fake = h.base.join("env-claude");
    script(
        &fake,
        &format!(
            "#!/bin/sh\nenv | grep RELAUNCH > '{}'\nexit 0\n",
            seen.display()
        ),
    );
    let mut c = Command::new("bash");
    c.arg("-c")
        .arg("cd \"$1\" && exec bash \"$2\" --account default")
        .arg("-")
        .arg(&link)
        .arg(launcher_path());
    let env = with(
        &h.env,
        &[
            ("AI_DEV_TEAM_BIN", &shown(&fake)),
            ("AI_DEV_TEAM_RELAUNCH_LEFT", "work"),
        ],
    );
    let out = exec(c, &env, Stdio::null());
    assert_eq!(out.code, 0, "{out:?}");
    assert_eq!(fs::read_to_string(&seen).unwrap(), "");
    assert_eq!(
        read_json(&h.global)["projects"],
        json!({shown(&repo): {"hasTrustDialogAccepted": true}})
    );
}

#[test]
fn shared_email_is_ambiguous() {
    let t = tmp();
    let shared = json!({"oauthAccount": {"emailAddress": "same@example.com"}});
    write_json(&t.0.join(".claude.json"), &shared);
    write_json(&t.0.join("state/dup/.claude.json"), &shared);
    signed(&t.0.join("state/dup"));
    let env = base_env(&t.0);
    let fits = tool(
        &t.0.join("state"),
        &t.0.join(".claude.json"),
        &["resolve", "same@example.com"],
        &env,
    );
    assert!(
        fits.code == 2 && fits.stderr.contains("default, dup"),
        "{fits:?}"
    );
    assert_eq!(
        tool(
            &t.0.join("state"),
            &t.0.join(".claude.json"),
            &["resolve", "dup"],
            &env
        )
        .stdout
        .trim(),
        "dup"
    );
}

#[test]
fn start_offer_and_last_account() {
    let t = tmp();
    let so = t.0.join("start");
    let g = so.join("global.json");
    let env = base_env(&t.0);
    // calm ranks before roomy (less used); roomy2 is another folder of roomy's Claude account, so only one shows
    for (acc, kind, pct) in [
        ("near", "five_hour", 93),
        ("roomy", "seven_day", 20),
        ("full", "seven_day", 91),
        ("fab", "fable", 99),
        ("calm", "seven_day", 10),
        ("roomy2", "seven_day", 30),
    ] {
        signed(&so.join(acc));
        write_json(
            &so.join(".quota").join(format!("{acc}.json")),
            &json!({
            "email": format!("{}@example.com", acc.trim_end_matches('2')), "at": now_ms(),
            "windows": [{"kind": kind, "pct": pct, "resetsAt": FAR}]}),
        );
    }
    let offer = |acc: &str| tool(&so, &g, &["start-offer", acc], &env).stdout;
    let near = offer("near");
    let rows: Vec<Vec<&str>> = near
        .lines()
        .skip(1)
        .map(|l| l.split('\x1f').collect())
        .collect();
    assert!(
        near.lines().next().unwrap_or("").contains("5h 93%"),
        "{near:?}"
    );
    assert_eq!(
        rows.iter().map(|r| r[0]).collect::<Vec<_>>(),
        ["calm", "roomy", "default"]
    );
    assert!(rows[0][2].contains("7d 10%"));
    assert_eq!(
        (offer("roomy"), offer("fab")),
        (String::new(), String::new())
    );
    write_json(
        &so.join(".quota/near.json"),
        &json!({"email": "near@example.com", "windows": [
        {"kind": "five_hour", "pct": 99, "resetsAt": "2000-01-01T00:00:00Z"}]}),
    );
    assert_eq!(offer("near"), "", "a window that reset weighs nothing");
    let last = || tool(&so, &g, &["last"], &env).stdout.trim().to_string();
    let mut lasts = vec![last()];
    tool(&so, &g, &["set-last", "near"], &env);
    lasts.push(last());
    fs::remove_file(so.join("near/.team-signed-in")).unwrap();
    lasts.push(last());
    tool(&so, &g, &["set-default", "roomy"], &env);
    lasts.push(last());
    assert_eq!(lasts, ["default", "near", "default", "roomy"]);
}

struct Limit {
    _tmp: Tmp,
    lw: PathBuf,
    state: PathBuf,
    shared: PathBuf,
    cwd: PathBuf,
    log: PathBuf,
    sw: PathBuf,
    env: Env,
}

const SINCE: &str = "1000000";

fn hit(extra: Value) -> String {
    let mut v = json!({"type": "assistant", "error": "rate_limit", "isApiErrorMessage": true});
    for (k, val) in extra.as_object().unwrap() {
        v[k] = val.clone();
    }
    v["message"] = json!({"content": [{"type": "text", "text": "You've hit your 5-hour limit"}]});
    format!("{v}\n")
}

impl Limit {
    fn new() -> Limit {
        let t = tmp();
        let lw = t.0.join("limit");
        let (state, shared, cwd) = (lw.join("accounts"), lw.join("claude"), lw.join("project"));
        for f in [
            state.join(".quota"),
            shared.join("sessions"),
            shared.join("projects/-p"),
            cwd.clone(),
        ] {
            fs::create_dir_all(f).unwrap();
        }
        for (acc, pct, is_signed) in [
            ("cur", 10, true),
            ("spent", 99, true),
            ("fresh", 40, true),
            ("calm", 5, false),
            ("twin", 1, true),
            ("idle", 0, true),
        ] {
            fs::create_dir_all(state.join(acc)).unwrap();
            if is_signed {
                signed(&state.join(acc));
            }
            // twin: another folder of cur's Claude account; idle: a note no session refreshed, so its low figure is
            // a guess and ranks after fresh's current one
            let mut note = json!({"email": format!("{}@example.com", if acc == "twin" { "cur" } else { acc }),
                                  "windows": [{"kind": "five_hour", "pct": pct, "resetsAt": FAR}]});
            if acc == "fresh" {
                note["at"] = json!(now_ms());
            }
            write_json(&state.join(".quota").join(format!("{acc}.json")), &note);
        }
        write_json(
            &state.join(".quota/default.json"),
            &json!({"email": "", "windows": [{"kind": "seven_day", "pct": 97, "resetsAt": FAR}]}),
        );
        write_json(
            &shared.join("sessions/11.json"),
            &json!({"pid": 11, "sessionId": "sess-limit-1", "cwd": cwd, "startedAt": 1_000_005}),
        );
        write_json(
            &shared.join("sessions/12.json"),
            &json!({"pid": 12, "sessionId": "sess-other-2", "cwd": cwd, "startedAt": 999_995}),
        );
        let log = shared.join("projects/-p/sess-limit-1.jsonl");
        // a limit of the resumed conversation's past
        write(&log, &hit(json!({"timestamp": "1970-01-01T00:00:00Z"})));
        write(&shared.join("projects/-p/sess-other-2.jsonl"), "");
        let env = base_env(&t.0);
        Limit {
            sw: lw.join("switch.json"),
            _tmp: t,
            lw,
            state,
            shared,
            cwd,
            log,
            env,
        }
    }

    fn command(&self, exe: &Path, cwd: &Path, launcher: Option<u32>) -> Command {
        let mut c = Command::new(exe);
        c.arg("accounts")
            .arg(&self.state)
            .arg(self.lw.join("global.json"))
            .arg("watch-limit")
            .arg("cur")
            .arg(&self.sw)
            .arg(cwd)
            .arg(&self.shared)
            .arg(SINCE);
        if let Some(pid) = launcher {
            c.arg(pid.to_string());
        }
        c.env_clear()
            .envs(&self.env)
            .env("AI_DEV_TEAM_LIMIT_POLL", "0.02")
            .stdin(Stdio::null());
        c
    }

    fn spawn(
        &self,
        cwd: &Path,
        rounds: u32,
        stall: f64,
        launcher: Option<u32>,
    ) -> std::process::Child {
        let mut c = self.command(Path::new(TOOL), cwd, launcher);
        c.env("AI_DEV_TEAM_LIMIT_ROUNDS", rounds.to_string())
            .env("AI_DEV_TEAM_LIMIT_STALL", stall.to_string());
        c.spawn().unwrap()
    }

    /// run the watcher while `lines` are appended to the transcript after it started; the switch request it wrote
    fn watch(&self, lines: &[String], rounds: u32, stall: f64) -> Option<Value> {
        let mut child = self.spawn(&self.cwd, rounds, stall, None);
        sleep(Duration::from_millis(150));
        append(&self.log, &lines.concat());
        child.wait().unwrap();
        self.sw.exists().then(|| read_json(&self.sw))
    }

    fn auto(&self, v: Value) {
        write_json(&self.state.join(".auto.json"), &v);
    }

    fn cur_quota(&self, pct: u32) {
        write_json(
            &self.state.join(".quota/cur.json"),
            &json!({"email": "cur@example.com", "windows": [
            {"kind": "five_hour", "pct": pct, "resetsAt": FAR}]}),
        );
        self.auto(json!({"enabled": true}));
    }

    fn take(&self) {
        let _ = fs::remove_file(&self.sw);
    }
}

fn account_of(v: Option<Value>) -> Option<String> {
    v.and_then(|v| v["account"].as_str().map(String::from))
}

#[test]
fn watch_limit_switches_on_limits_only() {
    let l = Limit::new();
    // only a main-loop usage limit written after the launch asks for a switch, to the signed-in account with the
    // most quota left; spent, unsigned and recently left accounts are passed over
    let quiet = l.watch(
        &[
            hit(json!({"isSidechain": true})),
            "{\"type\": \"assistant\", \"error\": \"server_error\"}\n".into(),
        ],
        30,
        120.0,
    );
    assert_eq!(quiet, None);
    let asked = l.watch(&[hit(json!({}))], 30, 120.0).expect("a switch");
    let auto = read_json(&l.state.join(".auto.json"));
    assert_eq!(
        (asked["account"].as_str(), asked["session"].as_str()),
        (Some("fresh"), Some("sess-limit-1"))
    );
    assert!(asked["prompt"].as_str().unwrap().contains("usage limit"));
    assert!(
        auto["tried"].get("cur").is_some() && auto["switches"].as_array().map(Vec::len) == Some(1),
        "{auto}"
    );
    l.take();
    l.auto(json!({"enabled": false}));
    assert_eq!(l.watch(&[hit(json!({}))], 30, 120.0), None, "auto off");
    l.auto(
        json!({"enabled": true, "tried": {"fresh": now_ms(), "idle": now_ms()}, "switches": []}),
    );
    assert_eq!(
        l.watch(&[hit(json!({}))], 30, 120.0),
        None,
        "an account left within the hour is not picked"
    );
    // an API error Claude Code did not name a usage limit counts as one only with the quota line near full and the
    // session silent since
    let other = [
        json!({"type": "assistant", "error": "unknown", "isApiErrorMessage": true,
                        "message": {"content": [{"type": "text", "text": "API Error"}]}})
        .to_string()
            + "\n",
    ];
    l.cur_quota(50);
    assert_eq!(l.watch(&other, 30, 0.05), None);
    l.cur_quota(92);
    assert_eq!(
        account_of(l.watch(&other, 40, 0.1)).as_deref(),
        Some("fresh")
    );
    l.take();
    // a failed sign-in switches too, also when the turn failed before the watcher found the session; a stale note's
    // low figure never wins over a current one
    l.cur_quota(10);
    let failed = json!({"type": "assistant", "error": "authentication_failed", "isApiErrorMessage": true,
                        "timestamp": now_stamp(), "message": {"content": [{"type": "text", "text": "Please run /login"}]}});
    append(&l.log, &format!("{failed}\n"));
    let out = l.watch(&[], 30, 120.0).expect("a switch");
    assert!(
        out["account"] == "fresh" && out["prompt"].as_str().unwrap().contains("sign-in failed"),
        "{out}"
    );
    l.take();
    // an account of the same company (here: the e-mail's domain) comes before another company's fresher, emptier one
    signed(&l.state.join("mate"));
    write_json(
        &l.state.join(".quota/mate.json"),
        &json!({"email": "mate@corp.test", "windows": [
        {"kind": "five_hour", "pct": 70, "resetsAt": FAR}]}),
    );
    write_json(
        &l.state.join(".quota/cur.json"),
        &json!({"email": "cur@corp.test", "windows": []}),
    );
    l.auto(json!({"enabled": true}));
    assert_eq!(
        account_of(l.watch(&[hit(json!({"timestamp": now_stamp()}))], 30, 120.0)).as_deref(),
        Some("mate")
    );
}

fn line(extra: Value) -> String {
    let mut v = json!({"isSidechain": false, "timestamp": now_stamp()});
    for (k, val) in extra.as_object().unwrap() {
        v[k] = val.clone();
    }
    format!("{v}\n")
}

fn notice(text: &str) -> String {
    line(json!({"type": "system", "subtype": "informational", "level": "notice", "content": text}))
}

fn wrap_up() -> String {
    line(
        json!({"type": "user", "isMeta": true, "turnCompanion": true, "usageLimitNote": "wrap_up",
        "message": {"role": "user", "content": "[Usage limit reached; a short grace allowance remains]"}}),
    )
}

fn turn_end() -> String {
    line(json!({"type": "system", "subtype": "turn_duration", "durationMs": 1}))
}

fn said(kind: &str, content: Value) -> String {
    line(json!({"type": kind, "message": {"role": kind, "content": content}}))
}

const WAITS: &str = "Usage limit reached \u{b7} set to continue automatically at 7pm";

#[test]
fn watch_limit_switches_after_a_grace_turn() {
    let l = Limit::new();
    let asks = |case: &str, lines: &[String]| {
        l.auto(json!({"enabled": true}));
        l.take();
        // every case reads its own lines only
        write(&l.log, "");
        let asked = l.watch(lines, 20, 120.0);
        if let Some(asked) = &asked {
            assert_eq!(asked["account"], "fresh", "{case}");
            assert!(
                asked["prompt"].as_str().unwrap().contains("usage limit"),
                "{case}"
            );
            let auto = read_json(&l.state.join(".auto.json"));
            assert_eq!(auto["switches"].as_array().map(Vec::len), Some(1), "{case}");
        }
        asked.is_some()
    };
    let work = || {
        said("assistant", json!([{"type": "text", "text": "saving"}]))
            + &said("user", json!([{"type": "tool_result", "content": "ok"}]))
    };
    let again = "Usage limit reached again \u{b7} set to continue automatically at 7pm";
    let reset = "Usage limit reset \u{b7} Continuing automatically";
    let old = json!({"type": "system", "subtype": "informational", "content": WAITS,
                     "timestamp": "1970-01-01T00:00:00Z"});
    let side = json!({"type": "system", "subtype": "informational", "content": WAITS, "isSidechain": true});
    let limited = || hit(json!({"timestamp": now_stamp()}));
    let mut wrong = Vec::new();
    for (case, lines, switches) in [
        (
            "the notice",
            vec![wrap_up(), work(), notice(WAITS), turn_end()],
            true,
        ),
        ("the notice alone", vec![notice(WAITS)], true),
        ("a later notice", vec![notice(again)], true),
        (
            "a limit error and its notice",
            vec![hit(json!({"timestamp": now_stamp()})), notice(WAITS)],
            true,
        ),
        (
            "no notice, the turn ended",
            vec![wrap_up(), work(), turn_end()],
            true,
        ),
        (
            "the turn still saves its state",
            vec![wrap_up(), work()],
            false,
        ),
        (
            "the wrapping-up line",
            vec![
                wrap_up(),
                notice("Usage limit reached \u{b7} wrapping up"),
                work(),
            ],
            false,
        ),
        ("a normal turn", vec![work(), turn_end()], false),
        ("a reset", vec![notice(reset), work(), turn_end()], false),
        (
            "a reset during the grace turn",
            vec![
                wrap_up(),
                notice("Usage limit available again \u{b7} continuing now"),
                work(),
                turn_end(),
            ],
            false,
        ),
        (
            "a limit already over when it is read",
            vec![notice(WAITS), notice(reset), work(), turn_end()],
            false,
        ),
        (
            "a notice, then a turn that went well",
            vec![
                notice(WAITS),
                turn_end(),
                said("user", json!("go on")),
                work(),
                turn_end(),
            ],
            false,
        ),
        (
            "a limit error, then a turn that went well",
            vec![
                limited(),
                notice(WAITS),
                said("user", json!("go on")),
                work(),
                turn_end(),
            ],
            false,
        ),
        (
            "a limit after a turn that went well",
            vec![
                limited(),
                said("user", json!("go on")),
                work(),
                turn_end(),
                limited(),
            ],
            true,
        ),
        (
            "a prompt no turn answered",
            vec![limited(), said("user", json!("go on"))],
            true,
        ),
        (
            "hook feedback and a placeholder answer after the limit",
            vec![
                limited(),
                line(
                    json!({"type": "user", "isMeta": true, "message": {"role": "user", "content": "Stop hook feedback"}}),
                ),
                line(
                    json!({"type": "assistant", "message": {"model": "<synthetic>", "role": "assistant",
                    "content": [{"type": "text", "text": "No response requested."}]}}),
                ),
            ],
            true,
        ),
        (
            "an interrupted grace turn, then a new one",
            vec![wrap_up(), said("user", json!("go on")), work(), turn_end()],
            false,
        ),
        (
            "another notice",
            vec![notice(
                "Compacted while idle \u{b7} set to continue automatically",
            )],
            false,
        ),
        (
            "a notice before the launch",
            vec![format!("{old}\n")],
            false,
        ),
        ("a subagent's", vec![line(side)], false),
    ] {
        if asks(case, &lines) != switches {
            wrong.push(case);
        }
    }
    assert!(wrong.is_empty(), "{wrong:?}");
}

#[test]
fn watch_limit_waits_for_the_grace_turn_to_end() {
    let l = Limit::new();
    l.auto(json!({"enabled": true}));
    let mut child = l.spawn(&l.cwd, 60, 120.0, None);
    sleep(Duration::from_millis(150));
    append(
        &l.log,
        &(wrap_up() + &said("assistant", json!([{"type": "text", "text": "saving"}]))),
    );
    sleep(Duration::from_millis(300));
    assert!(!l.sw.exists());
    append(&l.log, &turn_end());
    child.wait().unwrap();
    assert!(l.sw.exists());
}

#[test]
fn watch_limit_tries_again_while_the_limit_holds() {
    let l = Limit::new();
    // `free` makes an account available after the limit was read; the request the watcher writes within `wait` seconds
    let later = |auto: Value, line: String, wait: u64, free: &dyn Fn()| {
        l.take();
        l.auto(auto);
        write(&l.log, "");
        let mut c = l.command(Path::new(TOOL), &l.cwd, None);
        c.env("AI_DEV_TEAM_LIMIT_RETRY", "0.1");
        let mut child = c.spawn().unwrap();
        sleep(Duration::from_millis(150));
        append(&l.log, &line);
        sleep(Duration::from_millis(200));
        assert!(!l.sw.exists());
        free();
        let started = Instant::now();
        while !l.sw.exists() && started.elapsed() < Duration::from_secs(wait) {
            sleep(Duration::from_millis(20));
        }
        let _ = child.kill();
        child.wait().unwrap();
        l.sw.exists().then(|| read_json(&l.sw))
    };
    let limited = hit(json!({"timestamp": now_stamp()})) + &notice(WAITS) + &turn_end();
    let on = || l.auto(json!({"enabled": true}));
    let asked = later(json!({"enabled": false}), limited.clone(), 20, &on);
    assert_eq!(
        account_of(asked).as_deref(),
        Some("fresh"),
        "auto turned on"
    );

    let failed = line(
        json!({"type": "assistant", "error": "authentication_failed",
        "message": {"content": [{"type": "text", "text": "Please run /login"}]}}),
    );
    let asked = later(json!({"enabled": false}), failed + &turn_end(), 20, &on).expect("a switch");
    assert!(
        asked["prompt"].as_str().unwrap().contains("sign-in failed"),
        "{asked}"
    );

    // a try that finds nothing writes nothing after the first
    let (auto, note) = (l.state.join(".auto.json"), l.state.join(".quota/cur.json"));
    let changed = |p: &Path| fs::metadata(p).unwrap().modified().unwrap();
    let left =
        json!({"enabled": true, "tried": {"fresh": now_ms(), "idle": now_ms()}, "switches": []});
    let asked = later(left.clone(), limited.clone(), 20, &|| {
        assert!(read_json(&auto)["tried"].get("cur").is_some());
        let before = (changed(&auto), changed(&note));
        sleep(Duration::from_millis(350));
        assert_eq!((changed(&auto), changed(&note)), before);
        signed(&l.state.join("calm"));
    });
    assert_eq!(
        account_of(asked).as_deref(),
        Some("calm"),
        "an account signed in"
    );

    // the user went on after the reset: nothing to switch for any more
    let asked = later(json!({"enabled": false}), limited, 2, &|| {
        append(
            &l.log,
            &(said("user", json!("go on"))
                + &said("assistant", json!([{"type": "text", "text": "done"}]))),
        );
        sleep(Duration::from_millis(100));
        on();
    });
    assert_eq!(asked, None);
}

#[test]
fn watch_limit_switches_when_a_grace_turn_fails() {
    let l = Limit::new();
    let failed = |error: &str| {
        line(
            json!({"type": "assistant", "error": error, "isApiErrorMessage": true,
            "message": {"content": [{"type": "text", "text": "API Error"}]}}),
        )
    };
    for (error, says) in [
        ("authentication_failed", "sign-in failed"),
        ("unknown", "usage limit"),
    ] {
        l.take();
        l.auto(json!({"enabled": true}));
        write(&l.log, "");
        let asked = l.watch(&[wrap_up(), failed(error)], 60, 0.1);
        assert!(
            asked
                .as_ref()
                .is_some_and(|a| a["prompt"].as_str().unwrap().contains(says)),
            "{error}: {asked:?}"
        );
    }
}

#[test]
fn watch_limit_ignores_the_limit_that_caused_the_restart() {
    let l = Limit::new();
    l.auto(json!({"enabled": true}));
    write_json(
        &l.shared.join("sessions/11.json"),
        &json!({"pid": 11, "sessionId": "sess-limit-1", "cwd": l.cwd, "startedAt": now_ms()}),
    );
    let stamp = iso(now_ms() - 2_000.0);
    append(&l.log, &hit(json!({"timestamp": stamp})));
    append(
        &l.log,
        &line(
            json!({"type": "system", "subtype": "informational", "content": WAITS, "timestamp": stamp}),
        ),
    );
    assert_eq!(l.watch(&[], 20, 120.0), None);
}

#[test]
fn watch_limit_late_transcript_and_gone_launcher() {
    let l = Limit::new();
    let late_cwd = l.lw.join("late");
    fs::create_dir_all(&late_cwd).unwrap();
    write_json(
        &l.shared.join("sessions/13.json"),
        &json!({"pid": 13, "sessionId": "sess-late-3", "cwd": late_cwd, "startedAt": 1_000_005}),
    );
    let late_log = l.shared.join("projects/-p/sess-late-3.jsonl");
    let late = |text: String, launcher: Option<u32>| {
        l.auto(json!({"enabled": true}));
        let _ = fs::remove_file(&late_log);
        let mut child = l.spawn(&late_cwd, 30, 120.0, launcher);
        sleep(Duration::from_millis(100));
        write(&late_log, &text);
        child.wait().unwrap();
        let found = l.sw.exists();
        l.take();
        found
    };
    let mut gone = Command::new("true").spawn().unwrap();
    let gone_pid = gone.id();
    gone.wait().unwrap();
    assert!(
        !late(hit(json!({"timestamp": "1970-01-01T00:00:00Z"})), None),
        "a late transcript's old limit"
    );
    assert!(
        late(
            hit(json!({"timestamp": now_stamp()})),
            Some(std::process::id())
        ),
        "a new one"
    );
    assert!(
        !late(hit(json!({"timestamp": now_stamp()})), Some(gone_pid)),
        "a watcher whose launcher is gone stops"
    );
}

#[test]
fn watch_limit_reruns_itself_on_a_new_binary() {
    let l = Limit::new();
    let copy = l.lw.join("tool-copy");
    fs::copy(TOOL, &copy).unwrap();
    let args_out = l.lw.join("args");
    // a folder with no session, so nothing switches first
    // A thread that forks while fs::copy holds the file open leaves it busy for exec (ETXTBSY) for a moment.
    let mut child = (0..50)
        .find_map(|_| match l.command(&copy, &l.lw, None).spawn() {
            Err(e) if e.raw_os_error() == Some(26) => {
                sleep(Duration::from_millis(20));
                None
            }
            other => Some(other.unwrap()),
        })
        .expect("the copied tool stays busy");
    sleep(Duration::from_millis(200));
    let fresh = l.lw.join("tool-new");
    script(
        &fresh,
        &format!(
            "#!/bin/sh\nprintf '%s\\n' \"$@\" > '{}'\n",
            args_out.display()
        ),
    );
    fs::rename(&fresh, &copy).unwrap();
    let started = Instant::now();
    while !args_out.exists() && started.elapsed() < Duration::from_secs(10) {
        sleep(Duration::from_millis(20));
    }
    let _ = child.wait();
    let want: Vec<String> = [
        "accounts".into(),
        shown(&l.state),
        shown(&l.lw.join("global.json")),
        "watch-limit".into(),
        "cur".into(),
        shown(&l.sw),
        shown(&l.lw),
        shown(&l.shared),
        "1000000.0".into(),
    ]
    .into();
    assert_eq!(lines(&args_out), want);
}

#[test]
fn folders_of_one_login_settle_tidy_show_and_rename() {
    let t = tmp();
    let tw = t.0.join("twins");
    let (state, shared) = (tw.join("accounts"), tw.join("shared"));
    let g = tw.join("global.json");
    write(&shared.join("projects/keep.txt"), "shared");
    let mut env = base_env(&t.0);
    for (acc, email) in [
        ("work", "x@example.com"),
        ("work-2", "x@example.com"),
        ("spare", "x@example.com"),
        ("home", "y@example.com"),
        ("account-3", ""),
        ("account-9", "y@example.com"),
    ] {
        fs::create_dir_all(state.join(acc)).unwrap();
        if !email.is_empty() {
            signed(&state.join(acc));
            write_json(
                &state.join(".quota").join(format!("{acc}.json")),
                &json!({"email": email, "windows": []}),
            );
        }
    }
    symlink(shared.join("projects"), state.join("spare/projects")).unwrap();
    write_json(&state.join(".names.json"), &json!({"work": "Work"}));
    // mine: a folder of the shared login's Claude account; account-5: a new sign-in to it
    write_json(
        &state.join(".quota/default.json"),
        &json!({"email": "z@example.com", "windows": []}),
    );
    for acc in ["mine", "account-5"] {
        signed(&state.join(acc));
        write_json(
            &state.join(".quota").join(format!("{acc}.json")),
            &json!({"email": "z@example.com", "windows": []}),
        );
    }
    let run = |args: &[&str], env: &Env| tool(&state, &g, args, env);
    let settled_shared = run(&["settle", "account-5"], &env).stdout;
    // the new login is only there until `adopt` moves it to the shared folder
    assert!(settled_shared.trim() == "default" && state.join("account-5").exists());
    assert_eq!(run(&["remove", "account-5"], &env).code, 0);
    let listing = run(&["show"], &env).stdout;
    let extras: BTreeMap<String, String> = run(&["extras"], &env)
        .stdout
        .lines()
        .map(|l| {
            let f: Vec<&str> = l.split('\x1f').collect();
            (f[0].to_string(), f[2].to_string())
        })
        .collect();
    let signed_in = json!({"claudeAiOauth": {"accessToken": "secret-new"}});
    write_json(&state.join("account-9/.credentials.json"), &signed_in);
    let settled = run(&["settle", "account-9"], &env).stdout;
    assert_eq!(read_json(&state.join("home/.credentials.json")), signed_in);
    assert_eq!(
        extras.keys().cloned().collect::<Vec<_>>(),
        ["account-3", "account-9", "mine", "spare", "work-2"]
    );
    assert_eq!(extras["mine"], "same Claude account as the shared login");
    assert!(!listing.lines().any(|l| l.starts_with("mine")));
    assert!(
        listing.lines().any(|l| l.starts_with(&format!(
            "z@example.com {STAR}, the shared login, also in folder mine"
        ))),
        "{listing}"
    );
    write_json(
        &state.join(".names.json"),
        &json!({"work": "Work", "mine": "Personal"}),
    );
    let renamed = run(&["rename", "mine", "Personal"], &env);
    let labels = read_json(&state.join(".names.json"));
    assert!(
        renamed.code == 0 && labels["default"] == "Personal" && labels.get("mine").is_none(),
        "{renamed:?} {labels}"
    );
    // one e-mail in two organizations is two logins with two quotas: neither folded, removed nor merged
    write_json(
        &state.join("mine/.credentials.json"),
        &json!({"claudeAiOauth": {"accountUuid": "u", "organizationUuid": "team"}}),
    );
    write_json(
        &tw.join("shared-login/.credentials.json"),
        &json!({"claudeAiOauth": {"accountUuid": "u", "organizationUuid": "personal"}}),
    );
    env.insert("CLAUDE_CONFIG_DIR".into(), shown(&tw.join("shared-login")));
    assert!(run(&["list"], &env)
        .stdout
        .lines()
        .any(|l| l.starts_with("mine\x1f")));
    assert!(!run(&["extras"], &env)
        .stdout
        .lines()
        .any(|l| l.starts_with("mine\x1f")));
    assert!(!run(&["show"], &env)
        .stdout
        .lines()
        .any(|l| l.starts_with(&format!("Personal {STAR}")) && l.contains("also in")));
    // nearly spent, the shared login is offered the same e-mail's other organization, which has room
    write_json(
        &state.join(".quota/default.json"),
        &json!({"email": "z@example.com", "at": now_ms(), "windows": [
        {"kind": "five_hour", "pct": 95, "resetsAt": FAR}]}),
    );
    let offer = run(&["start-offer", "default"], &env).stdout;
    assert!(
        offer.lines().skip(1).any(|l| l.starts_with("mine\x1f")),
        "{offer:?}"
    );
    env.remove("CLAUDE_CONFIG_DIR");
    assert!(
        listing.contains("[work-2]") && listing.contains("[spare]") && !listing.contains("[work]"),
        "{listing}"
    );
    assert!(
        listing
            .lines()
            .any(|l| l.starts_with("Work") && l.contains("quota unknown")),
        "{listing}"
    );
    assert!(
        settled.trim() == "home"
            && !state.join("account-9").exists()
            && state.join("home/.team-signed-in").exists()
    );
    assert_eq!(run(&["remove", "spare"], &env).code, 0);
    assert!(!state.join("spare").exists() && shared.join("projects/keep.txt").exists());
}

#[test]
fn quota_text_in_the_list() {
    let t = tmp();
    let state = t.0.join("state");
    let g = t.0.join("global.json");
    let env = base_env(&t.0);
    let now = now_ms();
    let hour = 3_600_000.0;
    let fresh = |at: f64| {
        json!({"email": "X@example.com", "at": at, "windows": [
        {"kind": "fable", "pct": 30, "resetsAt": iso(now + 3.0 * hour)},
        {"kind": "five_hour", "pct": 42, "resetsAt": iso(now + 30.0 * 60_000.0)},
        {"kind": "seven_day", "pct": 12, "resetsAt": iso(now - 1000.0)}]})
    };
    let quota_of = |note: Value| {
        let _ = fs::remove_dir_all(&state);
        signed(&state.join("q"));
        write_json(&state.join(".quota/q.json"), &note);
        let out = tool(&state, &g, &["show"], &env).stdout;
        let line = out
            .lines()
            .find(|l| !l.contains(STAR))
            .unwrap_or("")
            .to_string();
        line.split_once(BAR)
            .map(|(_, q)| format!("{BAR}{q}"))
            .unwrap_or(line)
    };
    let qfresh = quota_of(fresh(now - 60_000.0));
    let rest = qfresh
        .strip_prefix(" \u{2502} 5h 42% \u{23f3}")
        .unwrap_or_else(|| panic!("{qfresh:?}"));
    let (clock, rest) = rest.split_once(" \u{b7} ").unwrap();
    assert!(
        clock.ends_with(" AM") || clock.ends_with(" PM"),
        "{qfresh:?}"
    );
    assert!(
        rest.starts_with("7d 0% \u{b7} Fable 30% \u{23f3}") && !qfresh.contains("as of"),
        "{qfresh:?}"
    );
    assert_eq!(
        quota_of(
            json!({"email": "x@example.com", "at": now, "windows": [{"kind": "five_hour", "pct": 42.5}]})
        ),
        " \u{2502} 5h 43%"
    );
    assert!(quota_of(fresh(now - 3.0 * hour)).ends_with(" (as of 3h ago)"));
    assert!(quota_of(fresh(now - 72.0 * hour)).ends_with(" (as of 3d ago)"));
    assert_eq!(quota_of(json!({})), " \u{2502} quota unknown");
    assert_eq!(
        quota_of(json!({"email": "x@example.com", "windows": []})),
        " \u{2502} quota unknown"
    );
    // a note of another login than the credential's: the e-mail is the config's, so the note is not this account's
    write_json(
        &state.join("q/.credentials.json"),
        &json!({"claudeAiOauth": {"accountUuid": "u1", "organizationUuid": "o1"}}),
    );
    write_json(
        &state.join("q/.claude.json"),
        &json!({"oauthAccount": {"emailAddress": "x@example.com", "accountUuid": "u1"}}),
    );
    write_json(
        &state.join(".quota/q.json"),
        &json!({"email": "other@example.com", "uuid": "u2", "windows": [{"kind": "five_hour", "pct": 3}]}),
    );
    let out = tool(&state, &g, &["show"], &env).stdout;
    assert!(
        out.lines()
            .any(|l| l == "x@example.com \u{2502} quota unknown"),
        "{out:?}"
    );
}

#[test]
fn launcher_list_and_tidy() {
    let t = tmp();
    let th = t.0.join("tidy-home");
    let tst = th.join(".local/state/ai-dev-team/accounts");
    fs::create_dir_all(th.join(".claude/projects")).unwrap();
    for (acc, email) in [
        ("work", "x@example.com"),
        ("work-2", "x@example.com"),
        ("home", "y@example.com"),
        ("account-3", ""),
    ] {
        fs::create_dir_all(tst.join(acc)).unwrap();
        if !email.is_empty() {
            signed(&tst.join(acc));
            write_json(
                &tst.join(".quota").join(format!("{acc}.json")),
                &json!({"email": email}),
            );
        }
    }
    symlink(th.join(".claude/projects"), tst.join("work-2/projects")).unwrap();
    let env = base_env(&th);
    let run = |args: &[&str]| bash(&launcher_path(), args, &env);
    let (listed, asked) = (run(&["list"]), run(&["tidy"]));
    let kept = tst.join("work-2").exists();
    let (tidied, after) = (run(&["tidy", "--yes"]), run(&["list"]));
    assert!(
        listed.stdout.contains("[work-2]") && asked.code != 0 && kept,
        "{listed:?} {asked:?}"
    );
    assert!(
        tidied.code == 0 && !tst.join("work-2").exists() && !tst.join("account-3").exists(),
        "{tidied:?}"
    );
    assert!(
        tst.join("work").exists()
            && th.join(".claude/projects").exists()
            && !after.stdout.contains('['),
        "{after:?}"
    );
}

#[test]
fn launchers_and_installers_run_without_python() {
    let text = fs::read_to_string(launcher_path()).unwrap();
    for needle in [
        "watch-limit",
        "\"$SHARED\"",
        "limiter=$!",
        "kill -KILL \"$watcher\" \"$limiter\"",
    ] {
        assert!(
            text.contains(needle),
            "the launcher must run the limit watcher beside Claude Code ({needle})"
        );
    }
    for file in [
        "scripts/ai-dev-team",
        "scripts/ai-dev-team.ps1",
        "install.sh",
        "install.ps1",
    ] {
        let body = fs::read_to_string(root().join(file))
            .unwrap()
            .to_lowercase();
        assert!(
            !body.contains("python") && !body.contains("team-accounts"),
            "{file} must need no Python"
        );
    }
}

#[test]
fn launcher_stops_a_blocked_claude_on_a_switch() {
    let h = Home::new();
    let blocked = h.base.join("blocked-claude");
    script(
        &blocked,
        r#"#!/usr/bin/env bash
if [ "$1" = auth ]; then echo '{"loggedIn": true}'; exit 0; fi
echo "$AI_DEV_TEAM_ACCOUNT|$*" >> "$BLOG"
if [ "$(wc -l < "$BLOG")" -eq 1 ]; then
  sleep 300 & echo $! > "$CHILD_PID"
  echo '{"account":"work.person","session":"abcd1234-aaaa","prompt":"record it"}' > "$AI_DEV_TEAM_SWITCH"
  sleep 300
fi
"#,
    );
    fs::create_dir_all(h.state.join("work.person")).unwrap();
    let (blog, child_pid) = (h.base.join("blog"), h.base.join("child.pid"));
    let started = Instant::now();
    let env = with(
        &h.env,
        &[
            ("AI_DEV_TEAM_BIN", &shown(&blocked)),
            ("BLOG", &shown(&blog)),
            ("CHILD_PID", &shown(&child_pid)),
        ],
    );
    let out = bash(&launcher_path(), &[], &env);
    let pid: i32 = fs::read_to_string(&child_pid)
        .ok()
        .and_then(|p| p.trim().parse().ok())
        .unwrap_or(0);
    // SAFETY: signal 0 only checks that the process exists
    let child_alive = pid > 0 && unsafe { libc::kill(pid, 0) } == 0;
    assert_eq!(
        lines(&blog),
        ["default|", "work.person|--resume abcd1234-aaaa record it"],
        "{out:?}"
    );
    assert!(!child_alive && started.elapsed() < Duration::from_secs(20));
}

#[test]
fn launcher_restarts_a_crashed_claude_and_caps_it() {
    let h = Home::new();
    let crashing = h.base.join("crashing-claude");
    script(
        &crashing,
        r#"#!/usr/bin/env bash
if [ "$1" = auth ]; then echo '{"loggedIn": true}'; exit 0; fi
echo "$AI_DEV_TEAM_ACCOUNT|$*" >> "$CLOG"
resume="${AI_DEV_TEAM_SWITCH%.json}.resume.json"
case $(wc -l < "$CLOG") in
  1) echo '{"account":"default","session":"abcd1234-aaaa","prompt":"carry on"}' > "$resume"; exit 137 ;;
  2) echo '{"account":"default","session":"abcd1234-aaaa","prompt":"carry on"}' > "$resume"; exit 0 ;;
esac
exit 3
"#,
    );
    let clog = h.base.join("clog");
    let out = bash(
        &launcher_path(),
        &[],
        &with(
            &h.env,
            &[
                ("AI_DEV_TEAM_BIN", &shown(&crashing)),
                ("CLOG", &shown(&clog)),
                ("AI_DEV_TEAM_RESTART_DELAY", "0"),
            ],
        ),
    );
    assert_eq!(out.code, 0, "{out:?}");
    assert_eq!(
        lines(&clog),
        ["default|", "default|--resume abcd1234-aaaa carry on"]
    );

    // a print run is never restarted; a process that keeps dying is restarted at most 5 times in a row of short runs
    let dying = h.base.join("dying-claude");
    let body = |line: &str| {
        format!(
            "#!/usr/bin/env bash\nif [ \"$1\" = auth ]; then echo '{{\"loggedIn\": true}}'; exit 0; fi\necho \"$*\" >> \"$DLOG\"\n\
             echo '{{\"account\":\"default\",\"session\":\"abcd1234-aaaa\",\"prompt\":\"\"}}' > \"${{AI_DEV_TEAM_SWITCH%.json}}.resume.json\"\n\
             {line}exit 137\n"
        )
    };
    script(&dying, &body("echo '{\"account\":\"default\",\"session\":\"abcd1234-aaaa\",\"prompt\":\"\"}' > \"$AI_DEV_TEAM_SWITCH\"\n"));
    let plog = h.base.join("plog");
    let printed = bash(
        &launcher_path(),
        &["-p", "hi"],
        &with(
            &h.env,
            &[
                ("AI_DEV_TEAM_BIN", &shown(&dying)),
                ("DLOG", &shown(&plog)),
                ("AI_DEV_TEAM_RESTART_DELAY", "0"),
            ],
        ),
    );
    assert!(
        printed.code == 137 && lines(&plog) == ["-p hi"],
        "{printed:?}"
    );
    // waits are not run time: a fake sleep makes every wait longer than AI_DEV_TEAM_CRASH_RUN; the 3rd run is long and
    // starts the count again, so the launcher stops at the 8th start
    let real_sleep = String::from_utf8(
        Command::new("sh")
            .arg("-c")
            .arg("command -v sleep")
            .output()
            .unwrap()
            .stdout,
    )
    .unwrap();
    let real_sleep = real_sleep.trim();
    script(
        &dying,
        &body(&format!(
            "[ \"$(wc -l < \"$DLOG\")\" -eq 3 ] && {real_sleep} 2.5\n"
        )),
    );
    let sbin = h.base.join("slow-sleep");
    script(
        &sbin.join("sleep"),
        &format!("#!/bin/sh\n[ \"$1\" = 0 ] && exit 0\nexec {real_sleep} 2.1\n"),
    );
    let dlog = h.base.join("dlog");
    let path = format!("{}:{}", sbin.display(), h.env["PATH"]);
    let capped = bash(
        &launcher_path(),
        &[],
        &with(
            &h.env,
            &[
                ("AI_DEV_TEAM_BIN", &shown(&dying)),
                ("DLOG", &shown(&dlog)),
                ("AI_DEV_TEAM_RESTART_DELAY", "1"),
                ("AI_DEV_TEAM_CRASH_RUN", "2"),
                ("PATH", &path),
            ],
        ),
    );
    assert!(
        capped.code == 137
            && lines(&dlog).len() == 8
            && capped.stderr.contains("died 6 times in a row"),
        "{capped:?} {:?}",
        lines(&dlog)
    );
}

#[test]
fn launcher_keeps_list_options_removes_names_and_merges_shared_folders() {
    let h = Home::new();
    let once = h.base.join("once-claude");
    script(
        &once,
        r#"#!/usr/bin/env bash
if [ "$1" = auth ]; then echo '{"loggedIn": true}'; exit 0; fi
echo "$*" >> "$OLOG"
if [ "$(wc -l < "$OLOG")" -eq 1 ]; then echo '{"account":"default","session":"abcd1234-aaaa","prompt":""}' > "$AI_DEV_TEAM_SWITCH"; fi
exit 0
"#,
    );
    let olog = h.base.join("olog");
    bash(
        &launcher_path(),
        &[
            "--add-dir",
            "a",
            "b",
            "--mcp-config",
            "c.json",
            "d.json",
            "--model",
            "m",
        ],
        &with(
            &h.env,
            &[("AI_DEV_TEAM_BIN", &shown(&once)), ("OLOG", &shown(&olog))],
        ),
    );
    let opts = "--add-dir a b --mcp-config c.json d.json --model m";
    assert_eq!(
        lines(&olog),
        [opts.to_string(), format!("{opts} --resume abcd1234-aaaa")]
    );
    // remove also drops the account's name, so a later folder of that id inherits none
    signed(&h.state.join("gone"));
    h.names(&["rename", "gone", "Gone"]);
    let removed = h.run(&["remove", "Gone"]);
    assert!(
        removed.code == 0 && !h.state.join("gone").exists(),
        "{removed:?}"
    );
    assert!(read_json(&h.state.join(".names.json"))
        .get("gone")
        .is_none());
    // a real folder Claude Code made in an account folder while the shared one was missing joins the shared one and
    // becomes a link; a file of the same name with other content stays where it was
    let merge = h.state.join("merge");
    for (rel, text) in [
        ("projects/-q/x.jsonl", "x"),
        ("todos/t.json", "t"),
        ("plans/p.md", "mine"),
    ] {
        write(&merge.join(rel), text);
    }
    signed(&merge);
    write(&merge.join(".claude.json"), "{}");
    let shared = h.home.join(".claude");
    write(&shared.join("plans/p.md"), "shared");
    let merged = bash(
        &launcher_path(),
        &["--account", "merge", "x"],
        &with(&h.env, &[("NO_SWITCH", "1")]),
    );
    let read = |p: PathBuf| fs::read_to_string(p).unwrap_or_default();
    assert_eq!(read(shared.join("projects/-q/x.jsonl")), "x");
    assert!(
        is_link(&merge.join("projects"))
            && is_link(&merge.join("todos"))
            && !is_link(&merge.join("plans"))
    );
    assert_eq!(read(shared.join("todos/t.json")), "t");
    assert_eq!(
        (
            read(merge.join("plans/p.md")),
            read(shared.join("plans/p.md"))
        ),
        ("mine".into(), "shared".into())
    );
    assert!(merged.stderr.contains("differs"), "{merged:?}");
}

#[test]
fn installer_adds_updates_links_and_uninstalls() {
    let t = tmp();
    let calls = t.0.join("calls");
    let fake_cli = t.0.join("fake-cli");
    script(
        &fake_cli,
        r#"#!/usr/bin/env bash
echo "$*" >> "$CALLS"
case "$*" in
  "plugin marketplace list") [ -f "$HOME/.m" ] && echo "mvanvu" ;;
  "plugin marketplace add mvanvu/ai-dev-team") touch "$HOME/.m"
    mkdir -p "$HOME/.claude/plugins/marketplaces/mvanvu/scripts"
    touch "$HOME/.claude/plugins/marketplaces/mvanvu/scripts/ai-dev-team" ;;
  "plugin list") [ -f "$HOME/.p" ] && echo "ai-dev-team@mvanvu" ;;
  "plugin install ai-dev-team@mvanvu --scope user") touch "$HOME/.p" ;;
esac
"#,
    );
    let ihome = t.0.join("ihome");
    let install = root().join("install.sh");
    let mut ienv = base_env(&ihome);
    for (k, v) in [
        ("CALLS", shown(&calls)),
        ("TEAM_INSTALL_CLAUDE", shown(&fake_cli)),
        ("TEAM_INSTALL_NO_CLAUDE_INSTALL", "1".into()),
        ("PATH", "/usr/bin:/bin".into()),
        ("SHELL", "/bin/zsh".into()),
    ] {
        ienv.insert(k.into(), v);
    }
    let old_link = ihome.join(".local/bin/team-claude");
    fs::create_dir_all(old_link.parent().unwrap()).unwrap();
    symlink(
        ihome.join(".claude/plugins/marketplaces/mvanvu/scripts/team-claude"),
        &old_link,
    )
    .unwrap();
    let codes = [
        bash(&install, &[], &ienv).code,
        bash(&install, &[], &ienv).code,
    ];
    let link = ihome.join(".local/bin/ai-dev-team");
    let rc = fs::read_to_string(ihome.join(".zshrc")).unwrap_or_default();
    assert_eq!(codes, [0, 0]);
    assert_eq!(
        lines(&calls),
        [
            "plugin marketplace list",
            "plugin marketplace add mvanvu/ai-dev-team",
            "plugin list",
            "plugin install ai-dev-team@mvanvu --scope user",
            "plugin marketplace list",
            "plugin marketplace update mvanvu",
            "plugin list",
            "plugin update ai-dev-team@mvanvu"
        ]
    );
    assert!(
        is_link(&link) && rc.matches("# >>> ai-dev-team >>>").count() == 1 && !is_link(&old_link)
    );
    bash(&install, &["--uninstall"], &ienv);
    assert!(
        fs::symlink_metadata(&link).is_err()
            && !fs::read_to_string(ihome.join(".zshrc"))
                .unwrap()
                .contains("ai-dev-team")
    );
    // a fresh machine: Claude Code's installer puts claude in ~/.local/bin, which the user's shells do not have on PATH
    // yet, so the block is written all the same; a zsh user with only an old ~/.bashrc gets a ~/.zshrc too
    let (fhome, fbin) = (t.0.join("fresh-home"), t.0.join("fresh-bin"));
    write(&fhome.join(".bashrc"), "# old\n");
    script(&fbin.join("curl"), &format!("#!/usr/bin/env bash\nprintf 'mkdir -p \"$HOME/.local/bin\" && cp {} \"$HOME/.local/bin/claude\"\\n'\n", fake_cli.display()));
    let mut fenv = ienv.clone();
    fenv.remove("TEAM_INSTALL_CLAUDE");
    fenv.remove("TEAM_INSTALL_NO_CLAUDE_INSTALL");
    fenv.insert("HOME".into(), shown(&fhome));
    fenv.insert("CALLS".into(), shown(&t.0.join("fresh-calls")));
    fenv.insert("PATH".into(), format!("{}:/usr/bin:/bin", fbin.display()));
    let fresh = bash(&install, &[], &fenv);
    let zrc = fs::read_to_string(fhome.join(".zshrc")).unwrap_or_default();
    assert!(
        fresh.code == 0 && zrc.contains("# >>> ai-dev-team >>>"),
        "{fresh:?}"
    );
    assert!(fs::read_to_string(fhome.join(".bashrc"))
        .unwrap()
        .contains("# >>> ai-dev-team >>>"));
}

const UPDATE_CLAUDE: &str = r#"#!/usr/bin/env bash
echo "$*" >> "$LOG"
if [ "$1 $2" = "plugin update" ]; then
  v=$(cat "$NEXT"); echo "{\"plugins\": {\"ai-dev-team@mk\": [{\"version\": \"$v\"}]}}" > "$INSTALLED"
fi
if [ -n "${FAIL:-}" ] && [ "$1 $2" = "plugin marketplace" ]; then echo "fetch refused" >&2; exit 1; fi
if [ -n "${CLEAR:-}" ] && [ "$1" != plugin ]; then
  echo "from=${AI_DEV_TEAM_FROM_SESSION:-}" >> "$LOG"
  if [ ! -e "$CLEAR" ]; then : > "$CLEAR"
    printf '{"account": "default", "session": "sess-0001-old", "prompt": "/ai-dev-team:on continue", "mode": "clear"}' > "$AI_DEV_TEAM_SWITCH"
    [ -n "${UPDATE:-}" ] && printf "\n# updated\n" >> "$UPDATE"
  fi
fi
exit 0
"#;

#[test]
fn launcher_updates_the_plugin_only_on_update_and_hands_off() {
    let t = tmp();
    let home = t.0.join("home");
    let launcher = place_launcher(&home.join(".claude/plugins/marketplaces/mk"));
    let installed = home.join(".claude/plugins/installed_plugins.json");
    write_json(
        &installed,
        &json!({"plugins": {"ai-dev-team@mk": [{"version": "1.0.1"}]}}),
    );
    write(&home.join(".claude.json"), "{}");
    let log = t.0.join("log");
    let fake = t.0.join("fake-claude");
    script(&fake, UPDATE_CLAUDE);
    let next = t.0.join("next");
    write(&next, "1.0.2");
    let mut env = base_env(&home);
    for (k, v) in [
        ("LOG", &log),
        ("AI_DEV_TEAM_BIN", &fake),
        ("INSTALLED", &installed),
        ("NEXT", &next),
    ] {
        env.insert(k.into(), shown(v));
    }
    let launch = |args: &[&str], extra: &[(&str, &str)]| bash(&launcher, args, &with(&env, extra));
    let calls = || lines(&log);
    let now = launch(&["update"], &[]);
    assert!(
        now.code == 0 && now.stdout.trim() == "ai-dev-team: plugin 1.0.1 \u{2192} 1.0.2",
        "{now:?}"
    );
    assert_eq!(
        calls(),
        [
            "plugin marketplace update mk",
            "plugin update ai-dev-team@mk -y"
        ]
    );
    assert_eq!(
        now.stderr.matches("ai-dev-team: claude plugin ").count(),
        2,
        "each step is announced"
    );
    fs::remove_file(&log).unwrap();
    let bad = launch(&["update"], &[("FAIL", "1")]);
    assert!(
        bad.code == 3
            && bad.stderr.contains("  fetch refused")
            && bad.stdout.starts_with("ai-dev-team: plugin failed"),
        "{bad:?}"
    );
    assert_eq!(calls(), ["plugin marketplace update mk"]);
    fs::remove_file(&log).unwrap();
    launch(&["--model", "opus"], &[]);
    assert_eq!(
        calls(),
        ["--model opus"],
        "no plugin update before a session"
    );
    fs::remove_file(&log).unwrap();
    let cleared_mark = shown(&t.0.join("cleared"));
    let cleared = launch(
        &["--model", "opus", "build it"],
        &[("CLEAR", &cleared_mark)],
    );
    let want = [
        "--model opus build it",
        "from=",
        "--model opus /ai-dev-team:on continue",
        "from=sess-0001-old",
    ];
    assert_eq!(calls(), want);
    assert!(cleared.stderr.contains("context handed off"), "{cleared:?}");
    // an update of the launcher file while a session runs: the restart goes on in the new launcher, same hand-off
    fs::remove_file(&log).unwrap();
    fs::remove_file(t.0.join("cleared")).unwrap();
    let updated = launch(
        &["--model", "opus", "build it"],
        &[("CLEAR", &cleared_mark), ("UPDATE", &shown(&launcher))],
    );
    assert_eq!(calls(), want);
    assert!(
        updated.stderr.contains("the launcher was updated")
            && updated.stderr.contains("context handed off"),
        "{updated:?}"
    );
}

#[test]
fn folder_marketplace_is_linked_and_updated_in_place() {
    let t = tmp();
    let home = t.0.join("home");
    let folder = t.0.join("src");
    let launcher = place_launcher(&folder);
    let refs = folder.join("skills/project-profiling/references");
    fs::create_dir_all(&refs).unwrap();
    for name in ["plugin-update.sh", "tool"] {
        fs::copy(
            root()
                .join("skills/project-profiling/references")
                .join(name),
            refs.join(name),
        )
        .unwrap();
    }
    write(
        &folder.join(".claude-plugin/plugin.json"),
        r#"{"version": "1.0.1"}"#,
    );
    let plugins = home.join(".claude/plugins");
    write_json(
        &plugins.join("known_marketplaces.json"),
        &json!({"mvanvu": {"source": {"source": "directory", "path": folder},
                                                                            "installLocation": folder}}),
    );
    write_json(
        &plugins.join("installed_plugins.json"),
        &json!({"plugins": {"ai-dev-team@mvanvu": [{"version": "1.0.1"}]}}),
    );
    write(&home.join(".claude.json"), "{}");
    let log = t.0.join("log");
    let fake = t.0.join("fake-claude");
    script(&fake, "#!/usr/bin/env bash\necho \"$*\" >> \"$LOG\"\ncase \"$*\" in \"plugin marketplace list\") echo mvanvu ;; \"plugin list\") echo ai-dev-team@mvanvu ;; esac\n");
    let bindir = t.0.join("bin");
    fs::create_dir_all(&bindir).unwrap();
    symlink(&fake, bindir.join("claude")).unwrap();
    let mut env = base_env(&home);
    env.insert("LOG".into(), shown(&log));
    env.insert("PATH".into(), format!("{}:/usr/bin:/bin", bindir.display()));
    let inst = bash(
        &root().join("install.sh"),
        &[],
        &with(&env, &[("TEAM_INSTALL_CLAUDE", &shown(&fake))]),
    );
    assert_eq!(inst.code, 0, "{inst:?}");
    assert_eq!(
        fs::read_link(home.join(".local/bin/ai-dev-team")).ok(),
        Some(launcher.clone()),
        "install.sh links a folder marketplace's launcher"
    );
    let up = bash(
        &launcher,
        &["update"],
        &with(&env, &[("AI_DEV_TEAM_BIN", &shown(&fake))]),
    );
    assert!(
        up.code == 0
            && !up.stdout.contains("checkout")
            && fs::read_to_string(&log)
                .unwrap()
                .contains("plugin update ai-dev-team@mvanvu -y"),
        "{up:?}"
    );
    let pu = bash(&refs.join("plugin-update.sh"), &["update", "--force"], &env);
    assert!(
        pu.code == 0 && !pu.stdout.contains("checkout"),
        "plugin-update.sh updates a folder marketplace: {pu:?}"
    );
}

#[test]
fn tool_reads_switch_requests_versions_and_copies_configs() {
    let t = tmp();
    let env = base_env(&t.0);
    let (s, g) = (t.0.join("state"), t.0.join("g.json"));
    let sw = t.0.join("sw.json");
    write_json(
        &sw,
        &json!({"account": "work", "session": "abcd1234-aaaa", "prompt": "go\n  on", "mode": "clear"}),
    );
    assert_eq!(
        tool(&s, &g, &["read-switch", &shown(&sw)], &env).stdout,
        "work\nabcd1234-aaaa\ngo on\nclear\n"
    );
    assert_eq!(
        tool(
            &s,
            &g,
            &["read-switch", &shown(&t.0.join("none.json"))],
            &env
        )
        .stdout,
        "\n\n\n\n"
    );
    let installed = t.0.join("installed.json");
    write_json(
        &installed,
        &json!({"plugins": {"ai-dev-team@mk": [{"version": "1.0.1"}]}}),
    );
    let version =
        |key: &str| tool(&s, &g, &["plugin-version", &shown(&installed), key], &env).stdout;
    assert_eq!(
        (version("ai-dev-team@mk"), version("other@mk")),
        ("1.0.1\n".into(), String::new())
    );
    assert_eq!(tool(&s, &g, &["bogus"], &env).code, 64);
    let copied = t.0.join("copy.json");
    write_json(
        &g,
        &json!({"oauthAccount": {"a": 1}, "primaryApiKey": "k", "theme": "dark", "note": "\u{e9}"}),
    );
    assert_eq!(
        tool(&s, &g, &["copy-config", &shown(&g), &shown(&copied)], &env).code,
        0
    );
    assert_eq!(
        fs::read_to_string(&copied).unwrap(),
        "{\n  \"theme\": \"dark\",\n  \"note\": \"\\u00e9\"\n}"
    );
    assert_eq!(mode(&copied), 0o600);
    assert_eq!(
        tool(&s, &g, &["copy-config", &shown(&g), &shown(&copied)], &env).code,
        1,
        "never overwritten"
    );
}

/// a process whose environment is hidden may use any account, also those of the tests beside it: a test that starts one
/// holds `alone`, every other test that moves a login `beside`
static HIDDEN: RwLock<()> = RwLock::new(());

fn beside() -> RwLockReadGuard<'static, ()> {
    HIDDEN.read().unwrap_or_else(|e| e.into_inner())
}

#[cfg(target_os = "linux")]
fn alone() -> std::sync::RwLockWriteGuard<'static, ()> {
    HIDDEN.write().unwrap_or_else(|e| e.into_inner())
}

fn login(user: &str, org: &str, token: &str) -> Value {
    json!({"claudeAiOauth": {"accessToken": format!("secret-{token}"), "refreshToken": format!("secret-r-{token}"),
        "accountUuid": user, "organizationUuid": org}})
}

fn account_keys(user: &str, org: &str) -> Value {
    json!({"accountUuid": user, "organizationUuid": org, "emailAddress": format!("{user}@example.com")})
}

/// a home whose shared login is `sue`, with the team account `work` signed in as `wim`
struct Logins(Home);

impl Logins {
    fn new() -> Logins {
        let h = Home::new();
        write_json(
            &h.home.join(".claude/.credentials.json"),
            &login("sue", "org", "sue"),
        );
        write_json(
            &h.global,
            &json!({"theme": "dark", "projects": {"/x": {"n": 1}}, "oauthAccount": account_keys("sue", "org")}),
        );
        let l = Logins(h);
        l.account("work", "wim", "org");
        l
    }

    /// a signed-in account folder: its token is the user's name
    fn account(&self, id: &str, user: &str, org: &str) {
        let dir = self.0.state.join(id);
        write_json(&dir.join(".credentials.json"), &login(user, org, user));
        write_json(
            &dir.join(".claude.json"),
            &json!({"theme": "light", "oauthAccount": account_keys(user, org)}),
        );
        signed(&dir);
    }

    /// run the tool; nothing it prints holds a token
    fn run(&self, args: &[&str]) -> Out {
        self.run_in(args, &self.0.env)
    }

    fn run_in(&self, args: &[&str], env: &Env) -> Out {
        let out = tool(&self.0.state, &self.0.global, args, env);
        assert!(
            !out.stdout.contains("secret-") && !out.stderr.contains("secret-"),
            "{args:?} shows a token"
        );
        out
    }

    fn said(&self, args: &[&str]) -> String {
        let out = self.run(args);
        assert_eq!(out.code, 0, "{args:?} {out:?}");
        out.stdout.trim_end().to_string()
    }

    /// refused with this text, and no file changed
    fn refused(&self, args: &[&str], text: &str) {
        self.refused_in(args, text, &self.0.env);
    }

    fn refused_in(&self, args: &[&str], text: &str, env: &Env) {
        let before = self.files();
        let out = self.run_in(args, env);
        assert!(
            out.code == 1 && out.stdout.is_empty() && out.stderr.contains(text),
            "{args:?} {out:?}"
        );
        assert_eq!(before, self.files(), "{args:?}");
    }

    fn files(&self) -> BTreeMap<PathBuf, String> {
        let (mut found, mut dirs) = (BTreeMap::new(), vec![self.0.home.clone()]);
        while let Some(dir) = dirs.pop() {
            for path in fs::read_dir(dir).unwrap().map(|e| e.unwrap().path()) {
                if is_link(&path) {
                    found.insert(
                        path.clone(),
                        format!("-> {}", shown(&fs::read_link(&path).unwrap())),
                    );
                } else if path.is_dir() {
                    dirs.push(path);
                } else {
                    found.insert(path.clone(), fs::read_to_string(&path).unwrap());
                }
            }
        }
        found
    }

    /// the account ids whose credential file holds the user's token
    fn holders(&self, user: &str) -> Vec<String> {
        let mut found: Vec<String> = self
            .files()
            .into_iter()
            .filter(|(_, text)| text.contains(&format!("\"secret-{user}\"")))
            .map(|(path, _)| {
                let id = path
                    .parent()
                    .unwrap()
                    .file_name()
                    .unwrap()
                    .to_string_lossy();
                id.replace(".claude", "default")
            })
            .collect();
        found.sort();
        found
    }
}

#[test]
fn a_picked_account_becomes_the_shared_login() {
    let _beside = beside();
    let l = Logins::new();
    let state = &l.0.state;
    l.account("other", "ola", "org");
    fs::create_dir_all(state.join("empty")).unwrap();
    write_json(
        &state.join(".names.json"),
        &json!({"work": "Work", "default": "Mine"}),
    );
    for (id, user) in [("default", "sue"), ("work", "wim")] {
        write_json(
            &state.join(format!(".quota/{id}.json")),
            &json!({"at": 1, "email": format!("{user}@example.com"), "uuid": user, "windows": []}),
        );
    }
    write_json(
        &state.join(".auto.json"),
        &json!({"enabled": false, "tried": {"work": 5.0}}),
    );
    // an older version stored the picked account as the launcher's default only
    write(&state.join(".default"), "work\n");
    assert_eq!(l.said(&["shared-login"]), "file");
    assert_eq!(
        l.said(&["default-offers", "file"])
            .lines()
            .collect::<Vec<_>>(),
        [
            "other\x1fola@example.com\x1fola@example.com",
            "work\x1fWork\x1fwim@example.com"
        ]
    );
    assert_eq!(l.said(&["default-check", "work", "file"]), "move");
    assert_eq!(l.said(&["adopt", "work"]), "sue");

    assert_eq!(
        (l.holders("wim"), l.holders("sue")),
        (vec!["default".into()], vec!["sue".into()])
    );
    assert_eq!(
        read_json(&l.0.global),
        json!({"theme": "dark", "projects": {"/x": {"n": 1}}, "oauthAccount": account_keys("wim", "org")})
    );
    assert_eq!(
        read_json(&state.join("sue/.claude.json"))["oauthAccount"],
        account_keys("sue", "org")
    );
    assert!(state.join("sue/.team-signed-in").exists() && !state.join("work").exists());
    assert_eq!(
        (l.said(&["default"]), l.said(&["last"])),
        ("default".into(), "default".into())
    );
    assert_eq!(
        read_json(&state.join(".names.json")),
        json!({"default": "Work", "sue": "Mine"})
    );
    assert_eq!(read_json(&state.join(".quota/default.json"))["uuid"], "wim");
    assert_eq!(read_json(&state.join(".quota/sue.json"))["uuid"], "sue");
    assert!(!state.join(".quota/work.json").exists());
    assert_eq!(
        read_json(&state.join(".auto.json")),
        json!({"enabled": false, "tried": {"default": 5.0}})
    );
    let list = l.said(&["show"]);
    assert!(
        list.contains(&format!(
            "Work (wim@example.com) {STAR}, the shared login, the default"
        )) && list
            .lines()
            .any(|x| x.starts_with("Mine (sue@example.com)") && !x.contains("not signed in")),
        "{list}"
    );
    assert_eq!(
        (
            mode(&state.join("sue")),
            mode(&state.join("sue/.claude.json"))
        ),
        (0o700, 0o600)
    );

    // and back
    assert_eq!(l.said(&["adopt", "sue"]), "wim");
    assert_eq!(
        (l.holders("sue"), l.holders("wim")),
        (vec!["default".into()], vec!["wim".into()])
    );
    assert_eq!(
        read_json(&state.join(".names.json")),
        json!({"default": "Mine", "wim": "Work"})
    );
}

#[test]
fn a_signed_out_shared_folder_takes_the_login() {
    let _beside = beside();
    let l = Logins::new();
    fs::remove_file(l.0.home.join(".claude/.credentials.json")).unwrap();
    fs::remove_file(&l.0.global).unwrap();
    assert_eq!(l.said(&["shared-login"]), "none");
    assert_eq!(l.said(&["adopt", "work"]), "");
    assert_eq!(l.holders("wim"), ["default"]);
    assert_eq!(
        read_json(&l.0.global)["oauthAccount"],
        account_keys("wim", "org")
    );
    assert_eq!(l.said(&["list"]).lines().count(), 1);
    assert_eq!(mode(&l.0.global), 0o600);

    // an API key is a login too: it gets a folder, also when the credential file is gone
    let l = Logins::new();
    fs::remove_file(l.0.home.join(".claude/.credentials.json")).unwrap();
    write_json(
        &l.0.global,
        &json!({"primaryApiKey": "secret-key", "theme": "dark"}),
    );
    assert_eq!(l.said(&["shared-login"]), "key");
    let parked = l.said(&["adopt", "work"]);
    assert_eq!(
        read_json(&l.0.state.join(&parked).join(".claude.json"))["primaryApiKey"],
        "secret-key"
    );
    assert!(l.0.state.join(&parked).join(".team-signed-in").exists());
    assert_eq!(read_json(&l.0.global).get("primaryApiKey"), None);
    assert_eq!(l.holders("wim"), ["default"]);
}

#[test]
fn what_cannot_be_read_or_is_a_link_moves_nothing() {
    let _beside = beside();
    let refused = |text: &str, spoil: &dyn Fn(&Logins)| {
        let l = Logins::new();
        spoil(&l);
        l.refused(&["default-check", "work", "file"], text);
        l.refused(&["adopt", "work"], text);
    };
    let aside = |path: &Path, l: &Logins| {
        let real = l.0.home.join("elsewhere");
        fs::rename(path, &real).unwrap();
        symlink(real, path).unwrap();
    };
    refused(".claude/.credentials.json is a link", &|l| {
        aside(&l.0.home.join(".claude/.credentials.json"), l)
    });
    refused("work/.credentials.json is a link", &|l| {
        aside(&l.0.state.join("work/.credentials.json"), l)
    });
    refused("work is a link", &|l| aside(&l.0.state.join("work"), l));
    refused("cannot read", &|l| write(&l.0.global, "{\"theme\": "));
    refused("cannot read", &|l| {
        write(&l.0.home.join(".claude/.credentials.json"), "{")
    });
    refused("cannot read", &|l| {
        write(&l.0.state.join("work/.credentials.json"), "")
    });
    refused("Sign the account in again", &|l| {
        write(&l.0.state.join("work/.claude.json"), "[]")
    });
    refused("cannot read", &|l| {
        fs::remove_file(&l.0.global).unwrap();
        write(
            &l.0.home.join(".claude/backups/.claude.json.backup.1"),
            "{}",
        );
    });
    refused("no account work", &|l| {
        fs::remove_dir_all(l.0.state.join("work")).unwrap()
    });
}

#[test]
fn a_login_outside_a_credential_file_is_not_moved() {
    let _beside = beside();
    let l = Logins::new();
    let state = &l.0.state;
    let before = l.files();
    assert_eq!(l.said(&["default-check", "work", "keychain"]), "keep");
    fs::remove_file(state.join("work/.credentials.json")).unwrap();
    assert_eq!(l.said(&["default-check", "work", "file"]), "keep");
    l.refused(&["adopt", "work"], "not kept in a credential file");
    write(
        &state.join("work/.credentials.json"),
        &before[&state.join("work/.credentials.json")],
    );
    assert_eq!(before, l.files());
    // the launcher's own default, as before, and the way back from it
    assert_eq!(l.run(&["set-default", "work"]).code, 0);
    assert_eq!(l.said(&["default"]), "work");
    assert_eq!(
        l.said(&["default-offers", "keychain"])
            .lines()
            .map(|r| r.split('\x1f').next().unwrap())
            .collect::<Vec<_>>(),
        ["work", "default"]
    );
}

#[test]
fn an_account_folder_is_never_taken_for_the_shared_one() {
    let _beside = beside();
    let l = Logins::new();
    let link = l.0.base.join("link");
    symlink(l.0.state.join("work"), &link).unwrap();
    for dir in [l.0.state.join("work"), l.0.state.join("gone"), link] {
        let env = with(&l.0.env, &[("CLAUDE_CONFIG_DIR", &shown(&dir))]);
        for args in [
            &["shared-login"][..],
            &["default-check", "work", "file"],
            &["adopt", "work"],
        ] {
            l.refused_in(args, "unset CLAUDE_CONFIG_DIR", &env);
        }
    }
    // a shared folder chosen by the user is no account's
    let own = l.0.home.join("own");
    fs::create_dir_all(&own).unwrap();
    let env = with(&l.0.env, &[("CLAUDE_CONFIG_DIR", &shown(&own))]);
    assert_eq!(l.run_in(&["adopt", "work"], &env).code, 0);
    assert_eq!(l.holders("wim"), ["own"]);
}

/// a process that looks like Claude Code and runs until it is dropped
#[cfg(target_os = "linux")]
struct Session(std::process::Child);

#[cfg(target_os = "linux")]
impl Session {
    fn start(env: &[(&str, &Path)]) -> Session {
        use std::os::unix::process::CommandExt;
        let mut c = Command::new("/bin/bash");
        c.arg0("claude")
            .args(["-c", "read line"])
            .env_clear()
            .envs(env.iter().copied());
        Session(c.stdin(Stdio::piped()).spawn().unwrap())
    }

    fn pid(&self) -> String {
        self.0.id().to_string()
    }
}

#[cfg(target_os = "linux")]
impl Drop for Session {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

#[cfg(target_os = "linux")]
#[test]
fn a_login_in_use_stays_where_it_is() {
    let _beside = beside();
    let l = Logins::new();
    let (home, state) = (&l.0.home, &l.0.state);
    let work = state.join("work");
    l.account("other", "ola", "org");
    {
        let one = Session::start(&[("CLAUDE_CONFIG_DIR", &work), ("HOME", home)]);
        l.refused(
            &["default-check", "work", "file"],
            "Close first: Claude Code (process",
        );
        l.refused(&["adopt", "work"], &one.pid());
        assert_eq!(l.said(&["default-check", "other", "file"]), "move");
    }
    // a launcher that waits to restart its session, and one that is gone
    assert_eq!(
        l.said(&["hold", "work", &std::process::id().to_string()]),
        "work"
    );
    let note = state.join(format!(".switch/{}.run.json", std::process::id()));
    fs::copy(&note, state.join(".switch/2147483646.run.json")).unwrap();
    let launcher = {
        let mut c = Command::new("/bin/bash");
        c.args(["-c", "read line"]).stdin(Stdio::piped());
        Session(c.spawn().unwrap())
    };
    fs::rename(
        &note,
        state.join(format!(".switch/{}.run.json", launcher.pid())),
    )
    .unwrap();
    let out = l.run(&["adopt", "work"]);
    assert!(
        out.code == 1
            && out.stderr.contains(&format!(
                "the ai-dev-team launcher (process {})",
                launcher.pid()
            )),
        "{out:?}"
    );
    assert_eq!(l.holders("wim"), ["work"]);
    assert!(!state.join(".switch/2147483646.run.json").exists());
    assert_eq!(l.run(&["release", &launcher.pid()]).code, 0);

    // sessions of the shared folder are only told
    let shared = Session::start(&[("HOME", home)]);
    write_json(
        &home.join(format!(".claude/sessions/{}.json", shared.pid())),
        &json!({"pid": shared.0.id(), "cwd": "/some/place"}),
    );
    let _elsewhere = Session::start(&[("HOME", &l.0.base)]);
    assert_eq!(
        l.said(&["default-check", "work", "file"]),
        format!(
            "move\nClaude Code in /some/place (process {})",
            shared.pid()
        )
    );
    assert_eq!(l.said(&["adopt", "work"]), "sue");
}

#[test]
fn a_direct_sign_in_of_the_shared_folder_keeps_one_folder_per_login() {
    let _beside = beside();
    let l = Logins::new();
    let state = &l.0.state;
    write_json(&state.join(".names.json"), &json!({"work": "Work"}));
    // the same person in another organization, and an API key of the same account, are other logins
    l.account("team", "wim", "org-2");
    l.account("key", "wim", "org");
    fs::remove_file(state.join("key/.credentials.json")).unwrap();
    write_json(
        &state.join("key/.claude.json"),
        &json!({"primaryApiKey": "secret-key", "oauthAccount": account_keys("wim", "org")}),
    );
    write_json(
        &l.0.home.join(".claude/.credentials.json"),
        &login("wim", "org", "new"),
    );
    write_json(
        &l.0.global,
        &json!({"oauthAccount": account_keys("wim", "org")}),
    );
    let offers = l.said(&["default-offers", "file"]);
    assert!(
        offers.starts_with("team\x1f") && offers.lines().count() == 1,
        "{offers}"
    );
    assert_eq!(l.run(&["absorb"]).code, 0);
    assert_eq!(
        (l.holders("new"), l.holders("wim")),
        (vec!["default".into()], vec!["team".into()])
    );
    assert!(!state.join("work").exists() && state.join("key/.claude.json").exists());
    assert_eq!(l.said(&["name", "default"]), "Work");
}

#[test]
fn the_shared_login_is_the_default_without_a_usable_account() {
    let l = Logins::new();
    let state = &l.0.state;
    let started = || (l.said(&["default"]), l.said(&["last"]));
    let store = |id: &str| {
        for file in [".default", ".last"] {
            write(&state.join(file), &format!("{id}\n"));
        }
    };
    let shared = ("default".to_string(), "default".to_string());
    store("gone");
    assert_eq!(started(), shared);
    // a sign-in that failed halfway took the mark, the login still works
    store("work");
    fs::remove_file(state.join("work/.team-signed-in")).unwrap();
    assert_eq!(started(), ("work".into(), "work".into()));
    fs::remove_file(state.join("work/.credentials.json")).unwrap();
    assert_eq!(started(), shared);
    let list = l.said(&["show"]);
    assert!(
        list.lines()
            .next()
            .is_some_and(|x| x.contains("the shared login, the default")),
        "{list}"
    );
    fs::remove_dir_all(state).unwrap();
    assert_eq!(started(), shared);
    assert!(l.said(&["show"]).contains("the shared login, the default"));
}

#[test]
fn signing_in_to_the_shared_login_again_renews_it() {
    let _beside = beside();
    let l = Logins::new();
    let state = &l.0.state;
    write_json(&state.join(".names.json"), &json!({"default": "Mine"}));
    let sign_in = |org: &str| {
        l.account("account-7", "sue", org);
        write_json(
            &state.join("account-7/.credentials.json"),
            &login("sue", org, "fresh"),
        );
        l.said(&["settle", "account-7"])
    };
    assert_eq!(sign_in("org"), "default");
    assert_eq!(
        (l.holders("sue"), l.holders("fresh")),
        (vec!["default".into()], vec!["account-7".into()])
    );
    assert_eq!(l.said(&["default-check", "account-7", "file"]), "move");
    assert_eq!(l.said(&["adopt", "account-7"]), "");
    assert_eq!(
        (l.holders("sue"), l.holders("fresh")),
        (vec![], vec!["default".to_string()])
    );
    assert!(!state.join("account-7").exists());
    assert_eq!(l.said(&["name", "default"]), "Mine");
    assert_eq!(read_json(&l.0.global)["theme"], "dark");

    // not wanted after all: the shared login stays as it was
    let before = l.files();
    assert_eq!(sign_in("org"), "default");
    assert_eq!(l.run(&["remove", "account-7"]).code, 0);
    assert_eq!(before, l.files());

    // the same e-mail in another organization is another login
    assert_eq!(sign_in("org-2"), "sue");
    assert_eq!(l.said(&["list"]).lines().count(), 3);
    // a folder signed in under a chosen id keeps it
    assert_eq!(l.said(&["settle", "work"]), "work");
}

#[cfg(target_os = "linux")]
#[test]
fn a_session_whose_account_is_unknown_counts_as_in_use() {
    let _alone = alone();
    let l = Logins::new();
    l.account("account-7", "sue", "org");
    let one = Session::start(&[]);
    assert_eq!(
        l.said(&["default-check", "account-7", "file"]),
        format!("move\nClaude Code (process {})", one.pid())
    );
    // it may be the picked account
    l.refused(&["adopt", "work"], "its account cannot be told");
    // so it may be for a folder with a later login of the shared account, which was there before
    l.account("copy", "sue", "org");
    for (file, at) in [
        (l.0.home.join(".claude/.credentials.json"), 1),
        (l.0.state.join("copy/.credentials.json"), 2),
    ] {
        let mut later = login("sue", "org", "sue");
        later["claudeAiOauth"]["expiresAt"] = json!(at);
        write_json(&file, &later);
    }
    for args in [&["default-check", "copy", "file"][..], &["adopt", "copy"]] {
        l.refused(args, "its account cannot be told");
    }
    drop(one);
    let inside = l.0.state.join("copy");
    let two = Session::start(&[("CLAUDE_CONFIG_DIR", &inside), ("HOME", &l.0.home)]);
    l.refused(&["adopt", "copy"], &two.pid());
    drop(two);
    assert_eq!(l.said(&["default-check", "copy", "file"]), "move");
}

#[test]
fn the_former_login_gets_an_id_no_account_has() {
    let _beside = beside();
    let l = Logins::new();
    let state = &l.0.state;
    l.account("Sue", "ola", "org");
    l.account("third", "tom", "org");
    write_json(&state.join(".names.json"), &json!({"third": "sue-2"}));
    assert_eq!(l.said(&["adopt", "work"]), "sue-3");
    assert_eq!(l.holders("ola"), ["Sue"]);
    assert_eq!(l.said(&["resolve", "sue-2"]), "third");
}

#[test]
fn runs_at_the_same_time_lose_no_login() {
    let _beside = beside();
    let l = Logins::new();
    fs::create_dir(l.0.state.join(".swap.lock")).unwrap();
    l.refused(
        &["adopt", "work"],
        "another change of the default account runs",
    );
    l.refused(
        &["hold", "work", "1"],
        "another change of the default account runs",
    );
    for _ in 0..5 {
        let l = Logins::new();
        l.account("other", "ola", "org");
        let spawn = |args: &[&str]| {
            let mut c = Command::new(TOOL);
            c.arg("accounts")
                .arg(&l.0.state)
                .arg(&l.0.global)
                .args(args);
            c.env_clear()
                .envs(&l.0.env)
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            c.spawn().unwrap()
        };
        let runs = [
            spawn(&["adopt", "work"]),
            spawn(&["adopt", "other"]),
            spawn(&["adopt", "work"]),
            spawn(&["recover"]),
        ];
        for mut run in runs {
            run.wait().unwrap();
        }
        let holders: Vec<Vec<String>> =
            ["sue", "wim", "ola"].iter().map(|u| l.holders(u)).collect();
        assert!(holders.iter().all(|h| h.len() == 1), "{holders:?}");
        let folders: BTreeSet<&String> = holders.iter().flatten().collect();
        assert_eq!(folders.len(), 3, "{holders:?}");
        assert!(!holders[0].contains(&"default".to_string()), "{holders:?}");
        assert!(!l.0.state.join(".swap.json").exists());
    }
}

/// a change stopped after the shared login was parked: the shared folder holds none
fn stopped_halfway() -> Logins {
    let l = Logins::new();
    let state = &l.0.state;
    l.account("sue", "sue", "org");
    fs::remove_file(l.0.home.join(".claude/.credentials.json")).unwrap();
    write_json(
        &state.join(".swap.json"),
        &json!({"picked": "work", "parked": "sue", "login": "login:wim:org", "phase": "take", "fresh": true, "renew": false}),
    );
    l
}

#[test]
fn a_stopped_change_is_finished_by_the_next_command() {
    let _beside = beside();
    let done = |l: &Logins| {
        assert_eq!(
            (l.holders("wim"), l.holders("sue")),
            (vec!["default".into()], vec!["sue".into()])
        );
        assert!(!l.0.state.join("work").exists() && !l.0.state.join(".swap.json").exists());
    };
    let l = stopped_halfway();
    assert_eq!(l.said(&["recover"]), "wim@example.com");
    done(&l);
    assert_eq!(l.said(&["recover"]), "");

    // a launcher that starts the moved account runs it where it is now
    let l = stopped_halfway();
    assert_eq!(l.said(&["hold", "work", "1"]), "default");
    done(&l);

    // the parked folder looks like a copy of the shared login while it holds the only one
    let l = stopped_halfway();
    assert_eq!(l.said(&["extras"]), "");
    done(&l);
}

#[cfg(target_os = "linux")]
#[test]
fn a_stopped_change_keeps_its_folders_while_the_account_runs() {
    let _beside = beside();
    let l = stopped_halfway();
    let one = Session::start(&[("CLAUDE_CONFIG_DIR", &l.0.state.join("work"))]);
    l.refused(&["recover"], "in use. Close first");
    l.refused(&["adopt", "work"], &one.pid());
    assert_eq!(l.said(&["extras"]), "");
    l.refused(&["remove", "sue"], "not finished");
    assert_eq!(l.said(&["hold", "sue", "1"]), "sue");
}

/// AS="<user> <organization> <token>" signs in; AS=refused fails, AS=cancelled is Ctrl+C in the terminal.
/// KEYCHAIN: every folder is signed in outside a file; KEYS=<file>: the folders it lists are, and a sign-in joins them.
/// STUCK: the sign-in leaves something in the folder that cannot be removed
const SIGN_IN_CLAUDE: &str = r#"#!/usr/bin/env bash
dir=${CLAUDE_CONFIG_DIR:-$HOME/.claude}
config=$HOME/.claude.json
[ -z "${CLAUDE_CONFIG_DIR:-}" ] || config=$dir/.claude.json
[ -z "${MASKS:-}" ] || grep SigIgn /proc/$$/status >> "$MASKS"
case "$1 ${2-}" in
  "auth login")
    echo "login ${CLAUDE_CONFIG_DIR:-shared}" >> "$LOG"
    [ -z "${STUCK:-}" ] || { mkdir "$dir/stuck"; : > "$dir/stuck/file"; chmod 500 "$dir/stuck"; }
    [ "$AS" != refused ] || exit 1
    [ "$AS" != cancelled ] || { kill -INT "$PPID"; kill -INT $$; }
    read -r user org token <<<"$AS"
    if [ -n "${KEYS:-}" ]; then
      echo "$dir" >> "$KEYS"
    else
      printf '{"claudeAiOauth": {"accessToken": "secret-%s", "accountUuid": "%s", "organizationUuid": "%s"}}' \
        "$token" "$user" "$org" > "$dir/.credentials.json"
    fi
    printf '{"oauthAccount": {"accountUuid": "%s", "organizationUuid": "%s", "emailAddress": "%s@example.com"}}' \
      "$user" "$org" "$user" > "$config" ;;
  "auth status")
    if [ -n "${KEYCHAIN:-}${ANTHROPIC_API_KEY:-}" ] || grep -qs claudeAiOauth "$dir/.credentials.json" ||
      grep -qsxF "$dir" "${KEYS:-/dev/null}"; then
      echo '{"loggedIn": true}'
    else
      echo '{"loggedIn": false}'
    fi ;;
  *)
    echo "$AI_DEV_TEAM_ACCOUNT|${CLAUDE_CONFIG_DIR:-shared}|$*" >> "$LOG"
    cp "${AI_DEV_TEAM_SWITCH%.json}.run.json" "$LOG.note" 2>/dev/null
    [ -z "${SWITCH_ONCE:-}" ] || [ "$(wc -l < "$LOG")" = 1 ] || exit 0
    [ -z "${SWITCH_TO:-}" ] ||
      printf '{"account": "%s", "session": "abcd1234-aaaa", "prompt": ""}' "$SWITCH_TO" > "$AI_DEV_TEAM_SWITCH" ;;
esac
exit 0
"#;

impl Logins {
    fn with_launcher(mut self) -> Logins {
        let fake = self.0.base.join("sign-in-claude");
        script(&fake, SIGN_IN_CLAUDE);
        self.0.env.insert("AI_DEV_TEAM_BIN".into(), shown(&fake));
        self
    }

    /// the shared folder signed out
    fn signed_out(self) -> Logins {
        fs::remove_file(self.0.home.join(".claude/.credentials.json")).unwrap();
        write_json(&self.0.global, &json!({"theme": "dark"}));
        self
    }

    /// run the launcher, on a terminal with these keys typed or without one; nothing it prints holds a token
    fn launch(&self, typed: Option<&str>, args: &[&str], extra: &[(&str, &str)]) -> Out {
        let env = with(&self.0.env, extra);
        let out = match typed {
            Some(typed) => tty(typed, args, &env),
            None => bash(&launcher_path(), args, &env),
        };
        assert!(
            !out.stdout.contains("secret-") && !out.stderr.contains("secret-"),
            "{args:?} shows a token"
        );
        out
    }

    /// the tool, which sends the launcher's group named in the second file `$AGAIN` once more while `$AT` works
    fn tool_stopped_again(&self) -> (PathBuf, PathBuf) {
        let tool = self.0.base.join("again-tool");
        script(
            &tool,
            &format!(
                "#!/bin/bash\nif [ \"$4\" = \"$AT\" ] && group=$(cat \"$ARMED\" 2>/dev/null); then\n  \
                 kill -s \"$AGAIN\" -- \"-$group\"\n  sleep 0.1\nfi\nexec '{TOOL}' \"$@\"\n"
            ),
        );
        (tool, self.0.base.join("armed"))
    }

    /// the tool as it runs while a question is open: before the first removal another terminal ran `change`
    fn changed_meanwhile(&self, change: &str) -> PathBuf {
        let tool = self.0.base.join("meanwhile-tool");
        script(
            &tool,
            &format!(
                "#!/bin/sh\nif [ \"$4\" = remove ] && [ ! -e '{once}' ]; then\n  : >'{once}'\n  \
                 '{TOOL}' \"$1\" \"$2\" \"$3\" {change} >/dev/null || exit 9\nfi\nexec '{TOOL}' \"$@\"\n",
                once = shown(&self.0.base.join("changed"))
            ),
        );
        tool
    }

    /// `login` stopped by this signal while its question waits: what it wrote to stderr. With `armed` the whole group
    /// is stopped, and that file names it to the tool
    #[cfg(target_os = "linux")]
    fn stop_at_the_question(
        &self,
        signal: i32,
        armed: Option<&Path>,
        extra: &[(&str, &str)],
    ) -> String {
        use std::io::Read;
        use std::os::unix::process::{CommandExt, ExitStatusExt};
        let (master, slave) = pty();
        let mut child = Command::new("bash")
            .arg(launcher_path())
            .arg("login")
            .env_clear()
            .envs(with(&self.0.env, extra))
            .stdin(Stdio::from(slave))
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .process_group(0)
            .spawn()
            .unwrap();
        let (mut said, mut byte) = (String::new(), [0]);
        let mut from = child.stdout.take().unwrap();
        while !said.ends_with("[y/N] ") {
            assert_eq!(from.read(&mut byte).unwrap(), 1, "ended early: {said}");
            said.push(byte[0] as char);
        }
        let group = child.id() as i32;
        if let Some(armed) = armed {
            write(armed, &group.to_string());
        }
        let to = if armed.is_none() { group } else { -group };
        let mut told = String::new();
        // SAFETY: a signal to the child started above or to the group it leads, and the end of its terminal
        unsafe {
            assert_eq!(libc::kill(to, signal), 0);
            let mut errors = child.stderr.take().unwrap();
            errors.read_to_string(&mut told).unwrap();
            assert_eq!(child.wait().unwrap().signal(), Some(signal));
            libc::close(master);
        }
        told
    }

    fn sign_in(&self, name: &[&str], login: &str) -> Out {
        self.launch(None, &[&["login"][..], name].concat(), &[("AS", login)])
    }

    fn folders(&self) -> Vec<String> {
        let mut found: Vec<String> = fs::read_dir(&self.0.state)
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .filter(|n| !n.starts_with('.'))
            .collect();
        found.sort();
        found
    }
}

fn holds(out: &Out, code: i32, texts: &[&str]) {
    let all = format!("{}{}", out.stdout, out.stderr);
    let missing: Vec<_> = texts.iter().filter(|t| !all.contains(**t)).collect();
    assert!(
        out.code == code && missing.is_empty(),
        "missing {missing:?} in {out:?}"
    );
}

#[test]
fn launcher_default_moves_the_login() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    // an older version stored the pick without moving the login: it is offered all the same
    write(&l.0.state.join(".default"), "work\n");
    let before = l.files();
    holds(
        &l.launch(Some("q"), &["default"], &[]),
        0,
        &[
            "Default now: wim@example.com",
            "> wim@example.com, the default of ai-dev-team, not of plain claude",
            "stays wim@example.com",
        ],
    );
    holds(
        &l.launch(None, &["default"], &[]),
        64,
        &["run it in a terminal"],
    );
    assert_eq!(before, l.files());

    holds(
        &l.launch(Some("\n"), &["default"], &[]),
        0,
        &[
            "wim@example.com is now the default; ai-dev-team and plain claude start on it",
            "an account of its own: ai-dev-team --account \"sue@example.com\"",
        ],
    );
    assert_eq!(
        (l.holders("wim"), l.holders("sue"), l.folders()),
        (
            vec!["default".into()],
            vec!["sue".into()],
            vec!["sue".into()]
        )
    );
    assert_eq!(l.launch(None, &["hello"], &[]).code, 0);
    assert_eq!(
        l.launch(None, &["--account", "sue@example.com", "again"], &[])
            .code,
        0
    );
    assert_eq!(
        l.0.log(),
        [
            "default|shared|hello".to_string(),
            format!("sue|{}|again", shown(&l.0.state.join("sue")))
        ]
    );

    let l = Logins::new().with_launcher().signed_out();
    holds(
        &l.launch(Some("\n"), &["default"], &[]),
        0,
        &[
            "Default now: default (not signed in)",
            "wim@example.com is now the default",
        ],
    );
    assert_eq!(
        (l.holders("wim"), l.folders()),
        (vec!["default".into()], vec![])
    );
    fs::remove_file(l.0.home.join(".claude/.credentials.json")).unwrap();
    holds(
        &l.launch(Some("\n"), &["default"], &[]),
        1,
        &["no account is signed in"],
    );
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_default_asks_before_sessions_change_account() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let before = l.files();
    {
        let one = Session::start(&[("CLAUDE_CONFIG_DIR", &l.0.state.join("work"))]);
        holds(
            &l.launch(Some("\ny\n"), &["default"], &[]),
            1,
            &["wim@example.com is in use", "Close first", &one.pid()],
        );
    }
    let shared = Session::start(&[("HOME", &l.0.home)]);
    let asked = [
        "they change to wim@example.com",
        &format!("  Claude Code (process {})", shared.pid()),
        "[y/N]",
    ];
    for typed in ["\nn\n", "\n\n"] {
        let kept = l.launch(Some(typed), &["default"], &[]);
        holds(&kept, 0, &asked);
        holds(&kept, 0, &["the default stays sue@example.com"]);
        assert_eq!(before, l.files());
    }
    holds(&l.launch(Some("\ny\n"), &["default"], &[]), 0, &asked);
    assert_eq!(l.holders("wim"), ["default"]);
}

#[test]
fn launcher_leaves_a_login_outside_a_file_alone() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    fs::remove_file(l.0.home.join(".claude/.credentials.json")).unwrap();
    let keychain = |typed: Option<&str>, args: &[&str], login: &str| {
        l.launch(typed, args, &[("KEYCHAIN", "1"), ("AS", login)])
    };
    holds(
        &keychain(Some("\n"), &["default"], ""),
        0,
        &[
            "wim@example.com is now the default",
            "Plain claude keeps its login",
            "/login",
        ],
    );
    assert_eq!(
        (l.holders("wim"), l.said(&["default"])),
        (vec!["work".into()], "work".into())
    );
    let back = keychain(Some("\x1b[B\n"), &["default"], "");
    holds(&back, 0, &["sue@example.com is now the default"]);
    assert!(!back.stdout.contains("/login"), "{back:?}");
    assert_eq!(l.said(&["default"]), "default");

    let before = l.files();
    holds(
        &keychain(None, &["login"], "sue org new"),
        1,
        &["/login in claude"],
    );
    assert_eq!(before, l.files());
    let other = keychain(None, &["login"], "tom org tom");
    holds(
        &other,
        0,
        &["tom@example.com is signed in", "ai-dev-team default"],
    );
    assert_eq!(l.holders("tom"), ["tom"]);
}

#[test]
fn launcher_never_takes_an_account_folder_for_the_shared_one() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let before = l.files();
    let inside = shown(&l.0.state.join("work"));
    for args in [["default"], ["login"]] {
        let extra = [
            ("CLAUDE_CONFIG_DIR", inside.as_str()),
            ("AS", "tom org tom"),
        ];
        holds(
            &l.launch(Some("\n"), &args, &extra),
            1,
            &["unset CLAUDE_CONFIG_DIR"],
        );
    }
    assert_eq!(before, l.files());
    assert!(l.0.log().is_empty(), "no browser sign-in began");
}

#[test]
fn launcher_signs_the_signed_out_shared_folder_in() {
    let _beside = beside();
    let l = Logins::new().with_launcher().signed_out();
    write_json(
        &l.0.state.join(".quota/default.json"),
        &json!({"email": "old@example.com", "windows": []}),
    );
    // a key in the environment is no login of the folder
    let out = l.launch(
        None,
        &["login", "My", "Work"],
        &[("AS", "wim org new"), ("ANTHROPIC_API_KEY", "secret-env")],
    );
    holds(
        &out,
        0,
        &[
            "My Work is signed in, for plain claude too",
            "--account \"My Work\"",
        ],
    );
    assert_eq!(l.0.log(), ["login shared"]);
    // the account that already held this login is dropped, so it is kept once
    assert_eq!(
        (l.holders("new"), l.holders("wim"), l.folders()),
        (vec!["default".into()], vec![], vec![])
    );
    assert!(!l.0.state.join(".quota/default.json").exists());

    let l = Logins::new().with_launcher().signed_out();
    let before = l.files();
    holds(&l.sign_in(&[], "refused"), 1, &["sign-in failed"]);
    assert_eq!(before, l.files());
}

#[test]
fn launcher_login_renews_the_shared_login() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    holds(
        &l.sign_in(&[], "sue org new"),
        0,
        &["sue@example.com is signed in, for plain claude too"],
    );
    holds(
        &l.sign_in(&["My", "Mail"], "sue org newer"),
        0,
        &["--account \"My Mail\""],
    );
    // by the name it has now
    holds(
        &l.sign_in(&["my mail"], "sue org newest"),
        0,
        &["My Mail is signed in, for plain claude too"],
    );
    assert_eq!(
        (l.holders("newest"), l.holders("sue"), l.folders()),
        (vec!["default".into()], vec![], vec!["work".into()])
    );
    assert_eq!(read_json(&l.0.global)["theme"], "dark");

    // another login under the shared one's name: an account of its own, the name stays where it is
    holds(
        &l.sign_in(&["My Mail"], "sue org-2 second"),
        0,
        &[
            "\"My Mail\" is another account",
            "sue@example.com is signed in",
            "ai-dev-team default",
        ],
    );
    assert_eq!(
        (l.holders("newest"), l.holders("second")),
        (vec!["default".into()], vec!["sue".into()])
    );
    assert_eq!(l.said(&["name", "default"]), "My Mail");
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_asks_before_it_renews_a_login_in_use() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let _shared = Session::start(&[("HOME", &l.0.home)]);
    let before = l.files();
    let sign_in =
        |typed: Option<&str>| l.launch(typed, &["login", "Mine"], &[("AS", "sue org new")]);
    for typed in [None, Some("n\n")] {
        holds(
            &sign_in(typed),
            1,
            &["Claude Code (process", "the new login was dropped"],
        );
        assert_eq!(before, l.files());
    }
    holds(&sign_in(Some("y\n")), 0, &["Mine is signed in"]);
    assert_eq!(
        (l.holders("new"), l.holders("sue")),
        (vec!["default".to_string()], vec![])
    );
}

#[test]
fn launcher_login_that_fails_leaves_nothing_behind() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    write_json(
        &l.0.state.join(".quota/work.json"),
        &json!({"email": "wim@example.com", "uuid": "wim", "windows": []}),
    );
    let mut before = l.files();
    let work = l.0.state.join("work");
    for login in ["refused", "cancelled"] {
        holds(&l.sign_in(&[], login), 1, &["sign-in failed"]);
        assert_eq!(before, l.files(), "{login}");
        holds(&l.sign_in(&["work"], login), 1, &["sign-in failed"]);
        assert_eq!(l.folders(), ["work"], "{login}");
        // the account got its links to the shared folder; its login, mark and quota note are as they were
        let after = l.files();
        let lost: Vec<_> = before
            .iter()
            .filter(|(p, t)| after.get(*p) != Some(*t))
            .collect();
        assert!(
            lost.is_empty() && after.contains_key(&work.join(".team-signed-in")),
            "{lost:?}"
        );
        before = after;
    }
}

#[test]
fn launcher_refusals_change_nothing() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let credential = l.0.home.join(".claude/.credentials.json");
    fs::rename(&credential, l.0.home.join("elsewhere")).unwrap();
    symlink(l.0.home.join("elsewhere"), &credential).unwrap();
    let before = l.files();
    holds(
        &l.launch(Some("\n"), &["default"], &[]),
        1,
        &["is a link: nothing was moved"],
    );
    holds(
        &l.sign_in(&[], "sue org new"),
        1,
        &["is a link: nothing was moved", "keeps the login it had"],
    );
    assert_eq!(before, l.files());
}

#[test]
fn launcher_notes_the_account_it_runs() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let notes = || {
        fs::read_dir(l.0.state.join(".switch"))
            .unwrap()
            .filter(|e| {
                let name = e.as_ref().unwrap().file_name();
                name.to_string_lossy().ends_with(".run.json")
            })
            .count()
    };
    for print in [&["x"][..], &["-p", "x"]] {
        let out = l.launch(None, &[&["--account", "work"][..], print].concat(), &[]);
        assert_eq!(out.code, 0, "{out:?}");
        let note = l.0.base.join("log.note");
        assert_eq!(read_json(&note), json!({"account": "work"}));
        fs::remove_file(note).unwrap();
        assert_eq!(notes(), 0);
    }
    // the account a switch names may be gone by the time its session ended
    holds(
        &l.launch(None, &["x"], &[("SWITCH_TO", "gone")]),
        1,
        &["no account gone", "ai-dev-team --resume abcd1234-aaaa"],
    );
    assert!(!l.0.state.join("gone").exists() && notes() == 0);
}

#[test]
fn launcher_goes_on_after_a_stopped_change() {
    let _beside = beside();
    let l = stopped_halfway().with_launcher();
    assert_eq!(l.launch(None, &["--account", "work", "x"], &[]).code, 0);
    assert_eq!(l.0.log(), ["default|shared|x"]);

    let l = stopped_halfway().with_launcher();
    holds(
        &l.launch(Some("q"), &["default"], &[]),
        0,
        &[
            "finished: wim@example.com is now the login of plain claude",
            "Default now: wim@example.com",
            "> sue@example.com",
        ],
    );
    assert_eq!(
        (l.holders("wim"), l.holders("sue")),
        (vec!["default".into()], vec!["sue".into()])
    );
}

#[test]
fn launcher_login_spares_the_login_an_undone_change_put_back() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    fs::rename(
        l.0.home.join(".claude/.credentials.json"),
        l.0.home.join("parked"),
    )
    .unwrap();
    let undoing = l.0.base.join("undoing-tool");
    script(
        &undoing,
        &format!(
            "#!/bin/sh\nif [ \"$4\" = recover ]; then\n  \
             [ ! -f \"$HOME/parked\" ] || mv \"$HOME/parked\" \"$HOME/.claude/.credentials.json\"\n  exit 0\nfi\n\
             exec '{TOOL}' \"$@\"\n"
        ),
    );
    let extra = [
        ("AI_DEV_TEAM_TOOL", shown(&undoing)),
        ("AS", "tom org tom".into()),
    ];
    let out = l.launch(
        None,
        &["login"],
        &extra.each_ref().map(|(k, v)| (*k, &v[..])),
    );
    holds(&out, 0, &["tom@example.com is signed in"]);
    assert!(!out.stdout.contains("cut off"), "{out:?}");
    assert_eq!(
        (l.holders("sue"), l.holders("tom")),
        (vec!["default".into()], vec!["tom".into()])
    );
}

#[test]
fn launcher_tidy_stops_when_the_tool_refuses() {
    let l = Logins::new().with_launcher();
    let refusing = l.0.base.join("refusing-tool");
    script(
        &refusing,
        "#!/bin/sh\necho 'ai-dev-team: unset CLAUDE_CONFIG_DIR first' >&2\nexit 1\n",
    );
    for args in [&["tidy"][..], &["tidy", "--yes"]] {
        let out = l.launch(
            Some("y\n"),
            args,
            &[("AI_DEV_TEAM_TOOL", &shown(&refusing))],
        );
        holds(&out, 1, &["unset CLAUDE_CONFIG_DIR"]);
        assert_eq!(out.stdout, "");
    }
}

#[test]
fn launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question() {
    let _beside = beside();
    let world = || {
        let l = Logins::new().with_launcher();
        l.account("copy", "sue", "org");
        fs::create_dir_all(l.0.state.join("account-9")).unwrap();
        l
    };
    for typed in [Some("y\n"), None] {
        let l = world();
        let tool = l.changed_meanwhile("adopt work");
        let args: &[&str] = match typed {
            Some(_) => &["tidy"],
            None => &["tidy", "--yes"],
        };
        let out = l.launch(typed, args, &[("AI_DEV_TEAM_TOOL", &shown(&tool))]);
        holds(
            &out,
            1,
            &[
                "[copy]: same Claude account as the shared login",
                "copy was not removed",
                "ai-dev-team: removed account-9",
            ],
        );
        assert!(!out.stdout.contains("ai-dev-team: removed copy"), "{out:?}");
        assert_eq!(
            (l.holders("sue"), l.holders("wim"), l.folders()),
            (
                vec!["copy".to_string()],
                vec!["default".to_string()],
                vec!["copy".to_string()]
            ),
            "{out:?}"
        );
    }
    let l = world();
    let out = l.launch(None, &["tidy", "--yes"], &[]);
    holds(
        &out,
        0,
        &[
            "ai-dev-team: removed copy",
            "ai-dev-team: removed account-9",
        ],
    );
    assert_eq!(
        (l.holders("sue"), l.folders()),
        (vec!["default".to_string()], vec!["work".to_string()])
    );
    // an older tool does not know the second argument: it removes nothing, and the launcher says so by its exit code
    let l = world();
    let old = l.0.base.join("old-tool");
    script(
        &old,
        &format!(
            "#!/bin/sh\nif [ \"$4\" = remove ] && [ $# -ne 5 ]; then echo 'usage: old' >&2; exit 64; fi\n\
             exec '{TOOL}' \"$@\"\n"
        ),
    );
    let out = l.launch(
        None,
        &["tidy", "--yes"],
        &[("AI_DEV_TEAM_TOOL", &shown(&old))],
    );
    assert!(out.code == 1 && !out.stdout.contains("removed"), "{out:?}");
    assert_eq!(l.holders("sue"), ["copy", "default"]);
    assert_eq!(l.folders(), ["account-9", "copy", "work"]);
}

#[test]
fn launcher_tidy_takes_its_exit_code_from_no_variable_of_the_caller() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    l.account("copy", "sue", "org");
    fs::create_dir_all(l.0.state.join("account-9")).unwrap();
    let out = l.launch(None, &["tidy", "--yes"], &[("stays", "7")]);
    holds(
        &out,
        0,
        &[
            "ai-dev-team: removed copy",
            "ai-dev-team: removed account-9",
        ],
    );
    assert_eq!(l.folders(), ["work"]);
}

#[test]
fn launcher_runs_with_an_older_tool() {
    let l = Logins::new().with_launcher();
    let old = l.0.base.join("old-tool");
    script(
        &old,
        &format!(
            "#!/bin/sh\ncase $4 in\n  hold | release | recover | absorb | adopt | shared-login | default-offers | default-check)\n    \
             echo 'usage: old' >&2; exit 64 ;;\nesac\nexec '{TOOL}' \"$@\"\n"
        ),
    );
    let old = shown(&old);
    let extra = [("AI_DEV_TEAM_TOOL", old.as_str()), ("AS", "tom org tom")];
    let started = l.launch(None, &["--account", "work", "x"], &extra);
    assert!(
        started.code == 0 && !started.stderr.contains("usage: old"),
        "{started:?}"
    );
    let before = l.files();
    for args in [["default"], ["login"]] {
        let out = l.launch(Some("\n"), &args, &extra);
        holds(&out, 1, &["ai-dev-team update"]);
        assert!(!out.stderr.contains("usage: old"), "{out:?}");
    }
    assert_eq!(before, l.files());
}

#[test]
fn launcher_starts_on_the_shared_login_without_an_account() {
    let l = Logins::new().with_launcher();
    fs::remove_file(l.0.state.join("work/.credentials.json")).unwrap();
    fs::remove_file(l.0.state.join("work/.team-signed-in")).unwrap();
    for stored in ["gone", "work"] {
        for file in [".default", ".last"] {
            write(&l.0.state.join(file), stored);
        }
        assert_eq!(l.launch(None, &[stored], &[]).code, 0);
    }
    fs::remove_dir_all(&l.0.state).unwrap();
    assert_eq!(l.launch(None, &["none"], &[]).code, 0);
    assert_eq!(
        l.0.log(),
        [
            "default|shared|gone",
            "default|shared|work",
            "default|shared|none"
        ]
    );
    holds(
        &l.launch(None, &["list"], &[]),
        0,
        &["the shared login, the default"],
    );
}

#[test]
fn launcher_login_by_name_never_signs_over_another_login() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    l.account("cee", "cid", "org");
    for (id, name) in [("work", "Work"), ("cee", "Cee"), ("default", "Mine")] {
        l.said(&["rename", id, name]);
    }
    let work = l.0.state.join("work");
    let own = || {
        let mut files = l.files();
        files.retain(|path, _| path.starts_with(&work));
        files
    };
    let before = own();
    for (login, new, holder, name) in [
        ("sue org new-s", "new-s", "default", "Mine"),
        ("cid org new-c", "new-c", "cee", "Cee"),
        ("tom org new-t", "new-t", "tom", "tom@example.com"),
    ] {
        holds(
            &l.sign_in(&["work"], login),
            0,
            &[
                "\"work\" is another account and stays as it was",
                &format!("{name} is signed in"),
            ],
        );
        assert_eq!(l.holders(new), [holder]);
        assert_eq!(l.said(&["name", holder]), name);
        assert_eq!(before, own(), "{login}");
    }
    assert_eq!(l.folders(), ["cee", "tom", "work"]);

    holds(
        &l.sign_in(&["Work"], "wim org new-w"),
        0,
        &["Work is signed in", "--account \"Work\""],
    );
    assert_eq!(l.holders("new-w"), ["work"]);
    assert!(l.holders("wim").is_empty());
    assert_eq!(l.folders(), ["cee", "tom", "work"]);
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_by_name_drops_only_the_new_login() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    l.said(&["rename", "work", "Work"]);
    let sign_in =
        |typed: Option<&str>| l.launch(typed, &["login", "Work"], &[("AS", "sue org new")]);
    let dropped = ["the new login was dropped, plain claude keeps"];
    let before = l.files();
    {
        let _shared = Session::start(&[("HOME", &l.0.home)]);
        for typed in [None, Some("n\n")] {
            holds(&sign_in(typed), 1, &dropped);
            assert_eq!(before, l.files());
        }
    }
    let credential = l.0.home.join(".claude/.credentials.json");
    fs::rename(&credential, l.0.home.join("elsewhere")).unwrap();
    symlink(l.0.home.join("elsewhere"), &credential).unwrap();
    let before = l.files();
    holds(&sign_in(None), 1, &dropped);
    assert_eq!(before, l.files());
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_of_a_signed_out_account_keeps_it_apart_from_the_shared_one() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    l.said(&["rename", "work", "Work"]);
    l.said(&["rename", "default", "Mine"]);
    let work = l.0.state.join("work");
    let servers = json!({"mcpOAuth": {"tracker": {"accessToken": "kept"}}});
    write_json(&work.join(".credentials.json"), &servers);
    write_json(&work.join(".claude.json"), &json!({"theme": "light"}));
    fs::remove_file(work.join(".team-signed-in")).unwrap();
    let own = || {
        let mut files = l.files();
        files.retain(|path, _| path.starts_with(&work));
        files
    };
    let before = own();
    let signed_out = |holder: &str| {
        assert_eq!(l.holders(holder), ["default"]);
        assert_eq!(l.folders(), ["work"]);
        assert_eq!(l.said(&["name", "work"]), "Work");
        assert_eq!(l.said(&["name", "default"]), "Mine");
        assert_eq!(before, own());
    };
    for login in ["refused", "cancelled"] {
        holds(&l.sign_in(&["Work"], login), 1, &["sign-in failed"]);
        signed_out("sue");
    }
    {
        let _shared = Session::start(&[("HOME", &l.0.home)]);
        let out = l.sign_in(&["Work"], "sue org new");
        holds(&out, 1, &["the new login was dropped"]);
        signed_out("sue");
        assert!(l.holders("new").is_empty());
    }
    holds(
        &l.sign_in(&["Work"], "sue org new"),
        0,
        &["\"Work\" is another account", "Mine is signed in"],
    );
    signed_out("new");

    let out = l.sign_in(&["Work"], "tom org tom");
    holds(&out, 0, &["Work is signed in"]);
    assert_eq!(
        (l.holders("tom"), l.folders()),
        (l.folders(), vec!["work".into()])
    );
    let credential = read_json(&work.join(".credentials.json"));
    assert_eq!(credential["mcpOAuth"], servers["mcpOAuth"]);
    let config = read_json(&work.join(".claude.json"));
    assert_eq!(config["theme"], "light");
    assert_eq!(config["oauthAccount"]["accountUuid"], "tom");
}

/// a keychain keeps a login by its folder, so it is signed in where it stays
#[test]
fn launcher_login_of_a_signed_out_account_in_a_keychain_stays_in_its_folder() {
    let _beside = beside();
    let l = Logins::new().with_launcher().signed_out();
    l.said(&["rename", "work", "Work"]);
    let work = l.0.state.join("work");
    fs::remove_file(work.join(".credentials.json")).unwrap();
    let keys = l.0.base.join("keys");
    write(&keys, &format!("{}\n", shown(&l.0.home.join(".claude"))));
    write_json(
        &l.0.global,
        &json!({"oauthAccount": account_keys("sue", "org")}),
    );
    let sign_in = |login: &str| {
        let env = [("AS", login), ("KEYS", &shown(&keys))];
        l.launch(None, &["login", "Work"], &env)
    };
    holds(&sign_in("tom org tom"), 0, &["Work is signed in"]);
    assert_eq!(l.folders(), ["work"]);
    assert_eq!(lines(&keys)[1..], [shown(&work)]);

    write(&keys, &format!("{}\n", shown(&l.0.home.join(".claude"))));
    let out = sign_in("sue org sue");
    holds(&out, 1, &["now signed in to the Claude account of plain"]);
    assert_eq!(l.folders(), ["work"]);
    assert_eq!(lines(&keys)[1..], [shown(&work)]);
}

/// bash can lose a TERM to a child it has just forked, so the launcher may not count on it
#[test]
fn launcher_ends_with_claude_when_its_limit_watcher_misses_a_term() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let (deaf, claude) = (l.0.base.join("deaf-tool"), l.0.base.join("brief-claude"));
    script(
        &deaf,
        &format!(
            "#!/bin/bash\nif [ \"$4\" = watch-limit ]; then\n  trap '' TERM\n  echo $$ > \"$LOG.watcher\"\n  \
             exec sleep 20\nfi\nexec '{TOOL}' \"$@\"\n"
        ),
    );
    script(
        &claude,
        "#!/bin/bash\nuntil [ -s \"$LOG.watcher\" ]; do sleep 0.1; done\n",
    );
    let began = Instant::now();
    let out = l.launch(
        None,
        &["--account", "default", "x"],
        &[
            ("AI_DEV_TEAM_TOOL", &shown(&deaf)),
            ("AI_DEV_TEAM_BIN", &shown(&claude)),
        ],
    );
    assert_eq!(out.code, 0, "{out:?}");
    assert!(began.elapsed() < Duration::from_secs(15), "it waited");
    let watcher = lines(&l.0.base.join("log.watcher")).remove(0);
    assert!(!runs(&watcher), "the watcher is left behind");
}

fn runs(pid: &str) -> bool {
    let ps = Command::new("ps").args(["-o", "stat=", "-p", pid]).output();
    let state = String::from_utf8(ps.unwrap().stdout).unwrap();
    !matches!(state.trim().chars().next(), None | Some('Z'))
}

#[test]
fn launcher_that_is_killed_leaves_no_switch_watcher() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let claude = l.0.base.join("slow-claude");
    script(&claude, "#!/bin/bash\necho up >> \"$LOG\"\nexec sleep 5\n");
    let env = with(&l.0.env, &[("AI_DEV_TEAM_BIN", &shown(&claude))]);
    let mut launcher = Command::new("bash")
        .arg(launcher_path())
        .args(["--account", "default", "x"])
        .env_clear()
        .envs(env)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let until = |done: &dyn Fn() -> bool| {
        let began = Instant::now();
        while !done() && began.elapsed() < Duration::from_secs(20) {
            std::thread::sleep(Duration::from_millis(100));
        }
        done()
    };
    assert!(until(&|| !l.0.log().is_empty()));
    let found = Command::new("pgrep")
        .args([
            "-P",
            &launcher.id().to_string(),
            "-f",
            "scripts/ai-dev-team",
        ])
        .output()
        .unwrap();
    let watcher = String::from_utf8(found.stdout).unwrap().trim().to_string();
    assert!(runs(&watcher), "one watcher: {watcher:?}");
    launcher.kill().unwrap();
    launcher.wait().unwrap();
    assert!(until(&|| !runs(&watcher)), "{watcher} is left behind");
}

#[test]
fn launcher_login_by_name_leaves_a_login_outside_a_file_alone() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    fs::remove_file(l.0.state.join("work/.credentials.json")).unwrap();
    let before = l.files();
    let out = l.launch(
        None,
        &["login", "work"],
        &[("KEYCHAIN", "1"), ("AS", "sue org new")],
    );
    holds(
        &out,
        1,
        &["not in a credential file", "--account \"", "/login"],
    );
    assert_eq!(before, l.files());
    assert!(l.0.log().is_empty(), "no browser sign-in began");
}

/// a login of sue at the launcher's question while another terminal makes work the default: sue's account moves into
/// the new folder, which then holds its only login
#[cfg(target_os = "linux")]
fn at_the_question() -> (Logins, Session, String) {
    let l = Logins::new().with_launcher();
    let shared = Session::start(&[("HOME", &l.0.home)]);
    let tool = shown(&l.changed_meanwhile("adopt work"));
    (l, shared, tool)
}

#[cfg(target_os = "linux")]
fn keeps_the_only_login(l: &Logins, said: &str) {
    assert_eq!(l.holders("sue"), ["account-1"], "{said}");
    assert_eq!(l.holders("wim"), ["default"], "{said}");
    assert!(
        said.contains("account-1 was not removed") && said.contains("the folder account-1 stays"),
        "{said}"
    );
    assert!(
        !said.contains("was dropped") && !said.contains("keeps"),
        "{said}"
    );
    assert!(l.said(&["show"]).contains("sue@example.com"));
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_keeps_the_only_login_of_its_account_at_a_no() {
    let _beside = beside();
    for typed in [Some("n\n"), None] {
        let (l, _shared, tool) = at_the_question();
        let extra = [("AS", "sue org new"), ("AI_DEV_TEAM_TOOL", tool.as_str())];
        let out = l.launch(typed, &["login"], &extra);
        holds(&out, 1, &["Claude Code (process"]);
        keeps_the_only_login(&l, &out.stderr);
    }
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_keeps_the_only_login_of_its_account_at_a_stop() {
    let _beside = beside();
    for signal in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
        let (l, _shared, tool) = at_the_question();
        let extra = [("AS", "sue org new"), ("AI_DEV_TEAM_TOOL", tool.as_str())];
        let said = l.stop_at_the_question(signal, None, &extra);
        keeps_the_only_login(&l, &said);
    }
}

/// the browser gave a login back, and the sign-in ends before `settle`
#[test]
fn launcher_login_that_ends_early_drops_only_a_login_that_is_held_elsewhere() {
    let _beside = beside();
    for (user, stays) in [("tom", true), ("wim", true), ("sue", false)] {
        let l = Logins::new().with_launcher();
        let ending = l.0.base.join("ending-claude");
        script(
            &ending,
            &format!(
                "#!/bin/sh\n'{}' \"$@\"\ncode=$?\n[ \"$1 $2\" != 'auth login' ] || exit 1\nexit $code\n",
                l.0.env["AI_DEV_TEAM_BIN"]
            ),
        );
        let (before, login) = (l.files(), format!("{user} org new"));
        let extra = [("AS", &login[..]), ("AI_DEV_TEAM_BIN", &shown(&ending))];
        let out = l.launch(None, &["login"], &extra);
        holds(&out, 1, &["sign-in failed"]);
        let dropped = "the new login was dropped, plain claude keeps the login it had";
        assert_eq!(out.stderr.contains(dropped), !stays, "{out:?}");
        if stays {
            holds(&out, 1, &["account-1 was not removed", "account-1 stays"]);
            assert_eq!(l.holders("new"), ["account-1"], "{out:?}");
            assert_eq!(l.holders("sue"), ["default"]);
        } else {
            assert_eq!(before, l.files(), "{out:?}");
        }
    }
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_with_a_tool_that_cannot_drop_deletes_nothing() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let _shared = Session::start(&[("HOME", &l.0.home)]);
    let old = l.0.base.join("old-tool");
    script(
        &old,
        &format!(
            "#!/bin/sh\nif [ \"$4\" = remove ] && [ $# -gt 5 ]; then echo 'usage: old' >&2; exit 64; fi\n\
             exec '{TOOL}' \"$@\"\n"
        ),
    );
    let extra = [("AS", "sue org new"), ("AI_DEV_TEAM_TOOL", &shown(&old))];
    let out = l.launch(Some("n\n"), &["login"], &extra);
    holds(
        &out,
        1,
        &["ai-dev-team update", "the folder account-1 stays"],
    );
    assert!(
        !out.stderr.contains("was dropped") && !out.stderr.contains("usage: old"),
        "{out:?}"
    );
    assert_eq!(l.holders("new"), ["account-1"]);
    assert_eq!(l.holders("sue"), ["default"]);
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_stopped_at_the_question_leaves_nothing_behind() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let _shared = Session::start(&[("HOME", &l.0.home)]);
    let (tool, armed) = l.tool_stopped_again();
    let masks = l.0.base.join("masks");
    let before = l.files();
    for signal in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
        for again in ["", "INT", "TERM", "HUP"] {
            let extra = [
                ("AS", "sue org new".to_string()),
                ("AI_DEV_TEAM_TOOL", shown(&tool)),
                ("ARMED", shown(&armed)),
                ("AT", "remove".into()),
                ("AGAIN", again.into()),
                ("MASKS", shown(&masks)),
            ];
            let armed_now = (!again.is_empty()).then_some(armed.as_path());
            let extra = extra.each_ref().map(|(k, v)| (*k, &v[..]));
            let said = l.stop_at_the_question(signal, armed_now, &extra);
            assert!(said.contains("the new login was dropped"), "{said}");
            let _ = fs::remove_file(&armed);
            assert_eq!(before, l.files(), "signal {signal}, then {again:?}");
        }
    }
    let stops = |status: String| -> Vec<u64> {
        let masks = status.lines().filter_map(|l| l.strip_prefix("SigIgn:"));
        masks
            .map(|m| u64::from_str_radix(m.trim(), 16).unwrap() & 0x4003)
            .collect()
    };
    let own = stops(fs::read_to_string("/proc/self/status").unwrap());
    let seen = stops(fs::read_to_string(&masks).unwrap());
    assert!(
        seen.len() >= 24 && seen.iter().all(|m| *m == own[0]),
        "Claude Code started with HUP, INT or TERM ignored: {seen:?}"
    );
}

#[test]
fn launcher_that_is_stopped_twice_leaves_no_run_note() {
    use std::os::unix::process::CommandExt;
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let claude = l.0.base.join("slow-claude");
    script(&claude, "#!/bin/bash\necho up >> \"$LOG\"\nexec sleep 5\n");
    let (tool, armed) = l.tool_stopped_again();
    for signal in ["INT", "TERM", "HUP"] {
        let extra = [
            ("AI_DEV_TEAM_BIN", shown(&claude)),
            ("AI_DEV_TEAM_TOOL", shown(&tool)),
            ("ARMED", shown(&armed)),
            ("AT", "release".into()),
            ("AGAIN", signal.into()),
        ];
        let mut launcher = Command::new("bash")
            .arg(launcher_path())
            .args(["--account", "default", "x"])
            .env_clear()
            .envs(with(&l.0.env, &extra.each_ref().map(|(k, v)| (*k, &v[..]))))
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .process_group(0)
            .spawn()
            .unwrap();
        let began = Instant::now();
        while l.0.log().is_empty() && began.elapsed() < Duration::from_secs(20) {
            sleep(Duration::from_millis(50));
        }
        let group = launcher.id().to_string();
        let note = l.0.state.join(format!(".switch/{group}.run.json"));
        assert!(note.exists(), "{signal}: the launcher runs");
        write(&armed, &group);
        let sent = Command::new("kill")
            .args(["-s", signal, "--", &format!("-{group}")])
            .status();
        assert!(sent.unwrap().success());
        launcher.wait().unwrap();
        assert!(!note.exists(), "{signal}: the run note stays");
        fs::remove_file(&armed).unwrap();
        fs::remove_file(l.0.base.join("log")).unwrap();
    }
}

#[test]
fn launcher_restart_waits_for_a_busy_change() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    // the second `hold` meets a change that runs; each one notes what it was asked and the run note it found
    let busy = l.0.base.join("busy-tool");
    script(
        &busy,
        &format!(
            "#!/bin/bash\nif [ \"$4\" = hold ]; then\n  \
             echo \"$5 $(cat \"$2\"/.switch/*.run.json 2>/dev/null | tr -d ' \\n')\" >> \"$LOG.holds\"\n  \
             if [ \"$(wc -l < \"$LOG.holds\")\" = 2 ]; then echo 'ai-dev-team: another change runs' >&2; exit 1; fi\nfi\n\
             exec '{TOOL}' \"$@\"\n"
        ),
    );
    let out = l.launch(
        None,
        &["--account", "work", "x"],
        &[
            ("AI_DEV_TEAM_TOOL", &shown(&busy)),
            ("SWITCH_TO", "default"),
            ("SWITCH_ONCE", "1"),
        ],
    );
    holds(&out, 0, &["another change runs", "trying again"]);
    let work = shown(&l.0.state.join("work"));
    assert_eq!(
        l.0.log(),
        [
            format!("work|{work}|x"),
            "default|shared|--resume abcd1234-aaaa".into()
        ]
    );
    // the restart keeps the note of the account it ran until the new one takes its place
    let kept = "default {\"account\":\"work\"}";
    assert_eq!(lines(&l.0.base.join("log.holds")), ["work ", kept, kept]);
}

#[cfg(target_os = "linux")]
#[test]
fn launcher_login_tells_which_dropped_login_stays() {
    use std::os::unix::fs::PermissionsExt;
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let stuck = l.0.state.join("account-1/stuck");
    let told = [
        "the folder account-1 stays, with the login it may hold",
        "ai-dev-team tidy removes it once no login is lost with it",
    ];
    for (login, said) in [
        ("refused", "sign-in failed"),
        ("sue org new", "Claude Code (process"),
    ] {
        let before = l.files();
        let out = {
            let _shared = Session::start(&[("HOME", &l.0.home)]);
            l.launch(None, &["login"], &[("AS", login), ("STUCK", "1")])
        };
        holds(&out, 1, &[said]);
        assert!(told.iter().all(|t| out.stderr.contains(t)), "{out:?}");
        assert_eq!(l.folders(), ["account-1", "work"]);
        fs::set_permissions(&stuck, fs::Permissions::from_mode(0o700)).unwrap();
        let out = l.launch(None, &["tidy", "--yes"], &[]);
        holds(&out, 0, &["removed account-1"]);
        assert_eq!((before, l.folders()), (l.files(), vec!["work".into()]));
    }
}

/// `new-id` makes the folder: a stop that comes while it does so still finds nobody to remove it
#[test]
fn launcher_login_stopped_while_its_folder_is_made_leaves_none() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let stopped = l.0.base.join("stopped-tool");
    script(
        &stopped,
        &format!(
            "#!/bin/bash\n[ \"$4\" = new-id ] || exec '{TOOL}' \"$@\"\nmkdir -p \"$2/account-1\"\n\
             over=$(ps -o ppid= -p $PPID | tr -d ' ')\n\
             [ \"$(ps -o comm= -p $over)\" != bash ] || kill -s $STOP $over\n\
             kill -s $STOP $PPID $$\necho account-1\n"
        ),
    );
    let before = l.files();
    for stop in ["INT", "TERM", "HUP"] {
        let extra = [
            ("AI_DEV_TEAM_TOOL", shown(&stopped)),
            ("AS", "tom org tom".into()),
            ("STOP", stop.into()),
        ];
        let out = l.launch(
            None,
            &["login"],
            &extra.each_ref().map(|(k, v)| (*k, &v[..])),
        );
        assert_ne!(out.code, 0, "{stop} {out:?}");
        assert!(l.0.log().is_empty(), "no browser sign-in began");
        assert_eq!((&before, l.folders()), (&l.files(), vec!["work".into()]));
    }
}

#[test]
fn launcher_login_that_the_tool_does_not_settle_is_no_success() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    let refusing = l.0.base.join("refusing-tool");
    script(
        &refusing,
        &format!(
            "#!/bin/sh\nif [ \"$4\" = settle ]; then\n  echo 'ai-dev-team: it cannot move' >&2\n  exit 1\nfi\n\
             exec '{TOOL}' \"$@\"\n"
        ),
    );
    let out = l.launch(
        None,
        &["login", "Tom"],
        &[
            ("AI_DEV_TEAM_TOOL", &shown(&refusing)),
            ("AS", "tom org tom"),
        ],
    );
    holds(
        &out,
        1,
        &["it cannot move", "the login stays in the folder account-1"],
    );
    assert_eq!(out.stdout, "");
    assert_eq!(l.holders("tom"), ["account-1"]);
    assert!(!l.0.state.join(".names.json").exists());
}

/// a keychain keeps a login by its folder: moving or removing the folder would lose it
#[test]
fn launcher_login_that_lands_in_a_keychain_stays_in_the_new_folder() {
    let _beside = beside();
    let l = Logins::new().with_launcher();
    l.said(&["rename", "work", "Work"]);
    let work = l.0.state.join("work");
    fs::remove_file(work.join(".credentials.json")).unwrap();
    fs::remove_file(work.join(".team-signed-in")).unwrap();
    let keys = l.0.base.join("keys");
    let sign_in = |name: &str, login: &str| {
        let env = [("AS", login), ("KEYS", &shown(&keys))];
        l.launch(None, &["login", name], &env)
    };
    let new = l.0.state.join("account-1");
    holds(&sign_in("Tom", "tom org tom"), 0, &["Tom is signed in"]);
    assert_eq!(l.folders(), ["account-1", "work"]);
    assert_eq!(l.said(&["name", "account-1"]), "Tom");

    for (name, login) in [("Work", "ann org ann"), ("Again", "tom org tom")] {
        let out = sign_in(name, login);
        holds(&out, 1, &["the login stays in the folder account-"]);
        assert!(!out.stdout.contains("is signed in"), "{out:?}");
    }
    assert_eq!(l.folders(), ["account-1", "account-2", "account-3", "work"]);
    assert_eq!(lines(&keys)[0], shown(&new));
}
