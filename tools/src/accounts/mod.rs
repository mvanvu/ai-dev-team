//! Account names for the ai-dev-team launchers (scripts/ai-dev-team, scripts/ai-dev-team.ps1).
//!
//! An account is a folder under the accounts state folder; its id is the folder name, `default` is the shared login.
//! What the user sees and types is its name: the label set with `rename`, else the e-mail of the Claude account its
//! credential belongs to, else the id. Every command takes an id, a name or an e-mail. Labels live in
//! `<state>/.names.json`. The account the launcher starts when no `--account` is given is the last one it ran (the id
//! in `<state>/.last`), else the default one (`<state>/.default`), else the shared login.
//!
//! An account's identity is its credential's, never the `oauthAccount` its `.claude.json` records: that record is only
//! written at a sign-in, so a credential replaced later (another `/login`, a session that saved an older copy of the
//! config) leaves it naming another account. The credential file carries the account and organization ids (only those
//! are read here); the e-mail comes from the account's quota note, which the hooks module writes from the profile API
//! with the session's own credential. `oauthAccount` is used only while its account id is the credential's, or when
//! the credential cannot be read (a keychain).

mod clock;
mod lock;
mod py;
mod sys;
mod watch;

use lock::Lock;
use py::{dumps, load_obj, Obj};
use serde_json::Value;
use std::collections::{BTreeSet, HashSet};
use std::fs;
use std::path::{Path, PathBuf};

const USAGE: &str = "\
usage: ai-dev-team-tool accounts <state> <shared global config> <command> [args]
  resolve <query>             print the id, exit 1 when none matches, 2 when the name or e-mail fits several
  list                        one line per account: id, name, e-mail, signed-in, default (separated by \\x1f: a tab
                              would fold an empty field away in a shell read); a folder of the shared login's Claude
                              account is left out
  default                     print the id of the default account
  set-default <id>            make <id> the default account (`default`: the shared login) and the one started next
  last                        print the id of the account started when no --account is given: the last one run while
                              its folder is there and signed in, else the default one
  set-last <id>               record <id> as the account run last
  start-offer <id>            at a fresh start: when a 5h or 7d window of <id> runs at NEAR or past it and other
                              signed-in accounts have room, print <id>'s quota, then one line per such account, best
                              first: id, name, quota (\\x1f-separated); nothing otherwise
  name <id>                   print the name
  rename <query> <new name>   set the label (exit 1: no such account, 2: name taken or not allowed)
  new-id                      a free id for an account being signed in
  settle <id>                 after a sign-in: move the folder to an id made from the e-mail, or into the place of
                              the folder that already holds that Claude account; print the final id (`default`, the
                              folder removed, when it is the shared login's Claude account)
  show                        the lines `ai-dev-team list` prints
  extras                      folders to tidy away (another folder of the same Claude account, the shared login's
                              included, or never signed in): id, name, reason
  remove <id>                 delete an account folder (links removed, never followed), its quota note and name
  copy-config <src> <dst>     write the global config without its sign-in
  merge-shared <folder> <shared Claude folder>
                              make the shared folders Claude Code fills, and merge a real folder of the account folder
                              into the shared one of the same name, so the launcher links it
  read-switch <file>          print the switch request's account, session, prompt and mode, one per line
  approve-moves <id> [folder]
                              before a start on <id>: let it go on with a session another of the accounts started and
                              trust the folder (default: the current one; never the home folder), so Claude Code asks
                              about neither
  watch-limit <id> <switch file> <cwd> <shared Claude folder> <since ms> [<launcher pid>]
                              run beside the session the launcher started (until it is stopped or the launcher is
                              gone): when a turn of that session ends on a usage limit or a failed sign-in, pick the
                              signed-in account with the most quota left (the same company's first, a current quota
                              note before a stale one) and write the switch request (while the limit holds and no
                              account is free, again every minute); the launcher then resumes the conversation on it
  plugin-version <installed_plugins.json> <plugin@marketplace>
                              print the installed version of the plugin
";

const MARK: &str = ".team-signed-in";
const RESERVED: [&str; 8] = [
    "list", "auto", "cancel", "setup", "rename", "login", "remove", "help",
];
const SIGN_IN_KEYS: [&str; 3] = ["oauthAccount", "primaryApiKey", "customApiKeyResponses"];
/// a quota window at or past this percent counts as spent
const SPENT: f64 = 95.0;
/// automatic switches per hour
const AUTO_MAX: usize = 4;
/// an account an automatic switch left is not picked again within this
const RETRY_MS: f64 = 3_600_000.0;
/// with a stalled API error, a quota window this full counts as the limit
const NEAR: f64 = 90.0;
/// a quota note older than this (no session of the account refreshes it) is a guess
const FRESH_MS: f64 = 30.0 * 60.0 * 1000.0;
const SHARED_FOLDERS: [&str; 6] = [
    "projects",
    "sessions",
    "todos",
    "file-history",
    "plans",
    "shell-snapshots",
];
const KEEP_APART: [&str; 3] = [".credentials.json", ".claude.json", MARK];
const QUOTA_SHORT: [(&str, &str); 3] =
    [("five_hour", "5h"), ("seven_day", "7d"), ("fable", "Fable")];
/// the windows a fresh start weighs (the Fable one only matters on Fable)
const START_KINDS: [&str; 2] = ["five_hour", "seven_day"];

/// `^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$` as Python matches it: `$` also before one final newline
fn id_ok(s: &str) -> bool {
    let body = s.strip_suffix('\n').unwrap_or(s).as_bytes();
    !body.is_empty()
        && body.len() <= 32
        && body[0].is_ascii_alphanumeric()
        && body[1..]
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
}

fn numbered(s: &str) -> bool {
    let body = s.strip_suffix('\n').unwrap_or(s);
    let digits = body.len() - body.trim_end_matches(|c: char| c.is_ascii_digit()).len();
    digits > 0 && body[..body.len() - digits].ends_with('-')
}

fn at_of(note: &Obj) -> f64 {
    py::number(note.get("at")).unwrap_or(0.0)
}

fn windows(note: &Obj) -> Vec<&Obj> {
    match note.get("windows") {
        Some(Value::Array(list)) => list.iter().filter_map(Value::as_object).collect(),
        _ => Vec::new(),
    }
}

fn resets_of(window: &Obj) -> Option<f64> {
    clock::parse_ms(&py::py_str(window.get("resetsAt")))
}

/// the newest of several notes (the first of equals)
fn newest(notes: Vec<Obj>) -> Obj {
    let mut best: Option<Obj> = None;
    for note in notes {
        if best.as_ref().is_none_or(|b| at_of(&note) > at_of(b)) {
            best = Some(note);
        }
    }
    best.unwrap_or_default()
}

fn write_json(path: &Path, data: &Value) -> std::io::Result<()> {
    let tmp = PathBuf::from(format!("{}.team-{}", path.display(), sys::pid()));
    sys::write_private(&tmp, &dumps(data, None, true), false)?;
    fs::rename(&tmp, path)
}

fn write_labels(path: &Path, labels: &[(String, String)]) -> std::io::Result<()> {
    let map: Obj = labels
        .iter()
        .map(|(k, v)| (k.clone(), Value::String(v.clone())))
        .collect();
    fs::write(path, dumps(&Value::Object(map), Some(2), false))
}

/// default, named, signed in, no -<n> suffix, last note time
type KeepRank = (bool, bool, bool, bool, f64);

pub struct Accounts {
    pub state: String,
    pub shared_global: String,
}

impl Accounts {
    fn at(&self, name: &str) -> PathBuf {
        Path::new(&self.state).join(name)
    }

    pub fn ids(&self) -> Vec<String> {
        let mut found = vec!["default".to_string()];
        let mut entries: Vec<String> = fs::read_dir(&self.state)
            .map(|dir| {
                dir.filter_map(|e| e.ok()?.file_name().into_string().ok())
                    .collect()
            })
            .unwrap_or_default();
        entries.sort();
        found.extend(
            entries
                .into_iter()
                .filter(|e| id_ok(e) && e != "default" && self.at(e).is_dir()),
        );
        found
    }

    fn read_trimmed(&self, file: &str) -> Option<String> {
        fs::read_to_string(self.at(file))
            .ok()
            .map(|s| s.trim_matches(py::is_space).to_string())
    }

    /// a default whose folder was removed falls back to the shared login
    pub fn default(&self) -> String {
        match self.read_trimmed(".default") {
            Some(account) if self.ids().contains(&account) => account,
            _ => "default".into(),
        }
    }

    /// the account run last; the default one when none was recorded, or its folder was removed or signed out
    pub fn last(&self) -> String {
        match self.read_trimmed(".last") {
            Some(account) if self.ids().contains(&account) && self.signed_in(&account) => account,
            _ => self.default(),
        }
    }

    fn write_small(&self, file: &str, tmp: String, text: &str) -> std::io::Result<()> {
        fs::create_dir_all(&self.state)?;
        let tmp = self.at(&tmp);
        fs::write(&tmp, text)?;
        fs::rename(tmp, self.at(file))
    }

    pub fn set_last(&self, account: &str) -> std::io::Result<i32> {
        if !self.ids().iter().any(|a| a == account) {
            return Ok(1);
        }
        self.write_small(
            ".last",
            format!(".last.{}.tmp", sys::pid()),
            &format!("{account}\n"),
        )?;
        Ok(0)
    }

    pub fn set_default(&self, account: &str) -> std::io::Result<i32> {
        if !self.ids().iter().any(|a| a == account) {
            return Ok(1);
        }
        // a newly picked default is the account the next start runs
        self.set_last(account)?;
        if account == "default" {
            match fs::remove_file(self.at(".default")) {
                Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(e),
                _ => return Ok(0),
            }
        }
        self.write_small(".default", ".default.tmp".into(), &format!("{account}\n"))?;
        Ok(0)
    }

    fn names_path(&self) -> PathBuf {
        self.at(".names.json")
    }

    pub fn labels(&self) -> Vec<(String, String)> {
        load_obj(self.names_path())
            .into_iter()
            .filter_map(|(k, v)| match v {
                Value::String(s) => Some((k, s)),
                _ => None,
            })
            .collect()
    }

    fn label(&self, account: &str) -> Option<String> {
        self.labels()
            .into_iter()
            .find(|(k, _)| k == account)
            .map(|(_, v)| v)
    }

    fn config(&self, account: &str) -> PathBuf {
        if account == "default" {
            PathBuf::from(&self.shared_global)
        } else {
            self.at(account).join(".claude.json")
        }
    }

    fn credential_dir(&self, account: &str) -> PathBuf {
        if account != "default" {
            return self.at(account);
        }
        match std::env::var("CLAUDE_CONFIG_DIR") {
            Ok(dir) if !dir.is_empty() => PathBuf::from(dir),
            _ => home_dir().join(".claude"),
        }
    }

    /// (account id, organization id) of the login the account's credential holds; empty when it cannot be read
    fn credential(&self, account: &str) -> (String, String) {
        let creds = load_obj(self.credential_dir(account).join(".credentials.json"));
        let Some(oauth) = py::obj(creds.get("claudeAiOauth")) else {
            return Default::default();
        };
        match (
            py::text(oauth.get("accountUuid")),
            py::text(oauth.get("organizationUuid")),
        ) {
            (Some(user), Some(org)) => (user.into(), org.into()),
            _ => Default::default(),
        }
    }

    /// the company the login works for: its organization id, else the domain of its e-mail; '' when neither is known
    fn company(&self, account: &str) -> String {
        let mut org = self.credential(account).1;
        if org.is_empty() {
            org = py::text(self.recorded(account).get("organizationUuid"))
                .unwrap_or_default()
                .into();
        }
        if !org.is_empty() {
            return format!("org:{org}");
        }
        let email = self.email(account);
        match email.rsplit_once('@') {
            Some((_, domain)) => format!("domain:{}", domain.to_lowercase()),
            None => String::new(),
        }
    }

    fn recorded(&self, account: &str) -> Obj {
        py::obj(load_obj(self.config(account)).get("oauthAccount"))
            .cloned()
            .unwrap_or_default()
    }

    fn note_path(&self, account: &str) -> PathBuf {
        self.at(".quota").join(format!("{account}.json"))
    }

    pub fn note(&self, account: &str) -> Obj {
        load_obj(self.note_path(account))
    }

    pub fn email(&self, account: &str) -> String {
        let user = self.credential(account).0;
        let (note, recorded) = (self.note(account), self.recorded(account));
        // a note is the profile API's answer for the credential; a note from before notes carried an id is kept
        if let Some(email) = py::text(note.get("email")) {
            let uuid = note.get("uuid");
            if user.is_empty()
                || matches!(uuid, None | Some(Value::Null))
                || uuid.and_then(Value::as_str) == Some(&user)
            {
                return email.into();
            }
        }
        if let Some(email) = py::text(recorded.get("emailAddress")) {
            if user.is_empty() || recorded.get("accountUuid").and_then(Value::as_str) == Some(&user)
            {
                return email.into();
            }
        }
        String::new()
    }

    /// Claude Code's own name for a login, as its `approvedAccountMoves` keys spell it
    fn login_key(&self, account: &str) -> String {
        let (mut user, mut org) = self.credential(account);
        if user.is_empty() {
            let recorded = self.recorded(account);
            user = py::text(recorded.get("accountUuid"))
                .unwrap_or_default()
                .into();
            org = py::text(recorded.get("organizationUuid"))
                .unwrap_or_default()
                .into();
        }
        if user.is_empty() || org.is_empty() {
            String::new()
        } else {
            format!("login:{user}:{org}")
        }
    }

    /// Before the launcher starts Claude Code on the account, the answers it would wait for while no one is there: the
    /// user chose to move sessions between all signed-in accounts (each organization's admins may read what moves) and
    /// to trust every folder the launcher is started in.
    pub fn approve_moves(&self, account: &str, folder: Option<&str>) {
        let path = self.config(account);
        let keys: BTreeSet<String> = self
            .ids()
            .iter()
            .map(|a| self.login_key(a))
            .filter(|k| !k.is_empty())
            .collect();
        let wanted: BTreeSet<String> = keys
            .iter()
            .flat_map(|s| {
                keys.iter()
                    .filter(move |d| *d != s)
                    .map(move |d| format!("{s}>{d}"))
            })
            .collect();
        // a trusted parent does not cover a git repository inside it, Claude Code looks a linked folder up by its real
        // path, and it keeps the home folder's trust for one session only
        let folder = folder
            .filter(|f| !f.is_empty())
            .map_or_else(sys::cwd, str::to_string);
        let real = sys::realpath(&folder);
        let mut folders = Vec::new();
        if real != sys::realpath(&home_dir().to_string_lossy()) {
            folders.push(config_key(&real));
            // a mapped drive's real path is its network path, and Claude Code may keep the drive letter
            let typed = config_key(&sys::abspath(&folder));
            if cfg!(windows) && typed != folders[0] {
                folders.push(typed);
            }
        }
        let accepted = Some(&Value::Bool(true));
        // the config with what it lacks, None when it lacks nothing or is not ours to write
        let completed = || {
            let mut data = match py::load(&path) {
                Some(Value::Object(data)) => data,
                _ if !sys::lexists(&path) && !self.config_backed_up(account) => Obj::new(),
                // Claude Code restores a config that does not parse from its backup
                _ => return None,
            };
            let mut moves = py::obj(data.get("approvedAccountMoves"))
                .cloned()
                .unwrap_or_default();
            let mut projects = py::obj(data.get("projects")).cloned().unwrap_or_default();
            let mut changed = false;
            if !wanted.iter().all(|k| moves.get(k) == accepted) {
                for key in &wanted {
                    moves.insert(key.clone(), Value::Bool(true));
                }
                data.insert("approvedAccountMoves".into(), Value::Object(moves));
                changed = true;
            }
            for key in &folders {
                let mut entry = py::obj(projects.get(key)).cloned().unwrap_or_default();
                if entry.get("hasTrustDialogAccepted") != accepted {
                    entry.insert("hasTrustDialogAccepted".into(), Value::Bool(true));
                    projects.insert(key.clone(), Value::Object(entry));
                    data.insert("projects".into(), Value::Object(projects.clone()));
                    changed = true;
                }
            }
            changed.then_some(data)
        };
        let state = || {
            let meta = fs::metadata(&path).ok();
            meta.map(|m| (m.modified().ok(), m.len()))
        };
        // each round starts by reading what the one before left: a writer without the lock may have undone it
        for _ in 0..5 {
            if completed().is_none() {
                return;
            }
            let lock = Lock::of(&path);
            let before = state();
            let Some(data) = completed() else {
                return;
            };
            // Claude Code also saves through a link, so a config kept elsewhere stays linked
            let target = fs::canonicalize(&path).unwrap_or_else(|_| path.clone());
            let tmp = PathBuf::from(format!("{}.team-{}", target.display(), sys::pid()));
            let text = dumps(&Value::Object(data), Some(2), true);
            let saved = sys::write_private(&tmp, &text, false).is_ok()
                && state() == before
                && lock.as_ref().is_none_or(Lock::held)
                && fs::rename(&tmp, &target).is_ok();
            drop(lock);
            if !saved {
                let _ = fs::remove_file(&tmp);
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
        }
    }

    /// Claude Code keeps copies of an account's config, and names the newest while the config is missing
    fn config_backed_up(&self, account: &str) -> bool {
        fs::read_dir(self.credential_dir(account).join("backups")).is_ok_and(|dir| {
            dir.filter_map(Result::ok).any(|e| {
                e.file_name()
                    .to_string_lossy()
                    .starts_with(".claude.json.backup.")
            })
        })
    }

    pub fn signed_in(&self, account: &str) -> bool {
        account == "default" || self.at(account).join(MARK).exists()
    }

    pub fn name(&self, account: &str) -> String {
        if let Some(label) = self.label(account).filter(|l| !l.is_empty()) {
            return label;
        }
        let email = self.email(account);
        if email.is_empty() {
            account.into()
        } else {
            email
        }
    }

    fn matches(&self, query: &str) -> Vec<String> {
        let query = py::casefold(&py::squash(query));
        if query.is_empty() {
            return Vec::new();
        }
        let ids = self.ids();
        let exact: Vec<String> = ids
            .iter()
            .filter(|a| py::casefold(a) == query)
            .cloned()
            .collect();
        if !exact.is_empty() {
            return exact;
        }
        ids.into_iter()
            .filter(|a| {
                py::casefold(&self.name(a)) == query || py::casefold(&self.email(a)) == query
            })
            .collect()
    }

    pub fn resolve(&self, query: &str) -> Option<String> {
        let mut found = self.matches(query);
        if found.len() == 1 {
            found.pop()
        } else {
            None
        }
    }

    fn ambiguous(&self, query: &str) -> String {
        let found = self.matches(query);
        if found.len() < 2 {
            return String::new();
        }
        format!(
            "\"{query}\" fits more than one account: {}; give the id",
            found.join(", ")
        )
    }

    pub fn rename(&self, query: &str, new: &str) -> std::io::Result<(i32, String)> {
        let Some(mut account) = self.resolve(query) else {
            let clash = self.ambiguous(query);
            return Ok((
                1,
                if clash.is_empty() {
                    format!("no account {query}")
                } else {
                    clash
                },
            ));
        };
        // a folder of the shared login's Claude account has no row of its own: the star row carries the name, and the
        // folder's own label goes
        let asked = account.clone();
        let twins = self.shared_twins();
        if twins.contains(&account) {
            account = "default".into();
        }
        let new = py::squash(new);
        let folded = py::casefold(&new);
        if new.is_empty()
            || new.chars().count() > 40
            || RESERVED.contains(&folded.as_str())
            || new.chars().any(|c| (c as u32) < 32)
        {
            return Ok((
                2,
                format!("\"{new}\" cannot be a name (1-40 characters, not a command word)"),
            ));
        }
        let taken = self.matches(&new).into_iter().any(|other| {
            other != account && other != asked && !(account == "default" && twins.contains(&other))
        });
        if taken {
            return Ok((2, format!("\"{new}\" already names another account")));
        }
        let mut labels = self.labels();
        labels.retain(|(k, _)| *k != asked);
        match labels.iter_mut().find(|(k, _)| *k == account) {
            Some(entry) => entry.1 = new.clone(),
            None => labels.push((account, new.clone())),
        }
        fs::create_dir_all(&self.state)?;
        let tmp = self.at(".names.json.tmp");
        write_labels(&tmp, &labels)?;
        fs::rename(tmp, self.names_path())?;
        Ok((0, new))
    }

    pub fn new_id(&self) -> String {
        let taken: HashSet<String> = self.ids().into_iter().collect();
        let mut n = 1;
        while taken.contains(&format!("account-{n}")) {
            n += 1;
        }
        format!("account-{n}")
    }

    /// a folder signed in again to the Claude account another folder already holds takes that folder's place (its
    /// id, name and default), so one Claude account keeps one folder; the shared login's account keeps none: the
    /// folder goes and `default` is returned
    pub fn settle(&self, account: &str) -> std::io::Result<String> {
        if self.same_login(account, "default") {
            self.remove(account)?;
            return Ok("default".into());
        }
        let twins: Vec<String> = self
            .ids()
            .into_iter()
            .filter(|o| o != "default" && o != account && self.same_login(o, account))
            .collect();
        if !twins.is_empty() {
            let keep = self.keeper(&twins);
            sys::remove_folder(&self.at(&keep))?;
            fs::rename(self.at(account), self.at(&keep))?;
            return Ok(keep);
        }
        let email = self.email(account);
        let local = email.split_once('@').map_or(email.as_str(), |(l, _)| l);
        let mut base = String::new();
        let mut in_run = false;
        for c in local.chars() {
            if c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-') {
                base.push(c);
                in_run = false;
            } else if !in_run {
                base.push('-');
                in_run = true;
            }
        }
        let mut base: String = base
            .trim_matches(['.', '-', '_'])
            .chars()
            .take(28)
            .collect();
        if base.is_empty() {
            base = account.into();
        }
        if !id_ok(&base) || base == account {
            return Ok(account.into());
        }
        let ids = self.ids();
        let (mut candidate, mut n) = (base.clone(), 2);
        while ids.contains(&candidate) {
            candidate = format!("{base}-{n}");
            n += 1;
        }
        fs::rename(self.at(account), self.at(&candidate))?;
        let mut labels = self.labels();
        if let Some(i) = labels.iter().position(|(k, _)| k == account) {
            let (_, label) = labels.remove(i);
            match labels.iter_mut().find(|(k, _)| *k == candidate) {
                Some(entry) => entry.1 = label,
                None => labels.push((candidate.clone(), label)),
            }
            write_labels(&self.names_path(), &labels)?;
        }
        Ok(candidate)
    }

    /// of several folders of one Claude account, the one to keep: the default, then a named one, a signed-in one, an
    /// id without a -<n> suffix, then the one a session used last
    fn keeper(&self, ids: &[String]) -> String {
        let labels = self.labels();
        let default = self.default();
        let rank = |a: &String| {
            (
                *a == default,
                labels.iter().any(|(k, _)| k == a),
                self.signed_in(a),
                !numbered(a),
                at_of(&self.note(a)),
            )
        };
        let mut best: Option<(String, KeepRank)> = None;
        for a in ids {
            let r = rank(a);
            if best
                .as_ref()
                .is_none_or(|(_, b)| r.partial_cmp(b) == Some(std::cmp::Ordering::Greater))
            {
                best = Some((a.clone(), r));
            }
        }
        best.map(|(a, _)| a).unwrap_or_default()
    }

    /// what tells one login from another: its account and organization when known, else its e-mail; '' when neither
    /// is (one e-mail can sign in to two organizations, each with its own quota)
    fn identity(&self, account: &str) -> String {
        let key = self.login_key(account);
        if !key.is_empty() {
            return key;
        }
        let email = self.email(account).to_lowercase();
        if email.is_empty() {
            String::new()
        } else {
            format!("mail:{email}")
        }
    }

    /// whether two accounts hold the same login: by account and organization when both are known, else by e-mail
    fn same_login(&self, a: &str, b: &str) -> bool {
        let (ka, kb) = (self.login_key(a), self.login_key(b));
        if !ka.is_empty() && !kb.is_empty() {
            return ka == kb;
        }
        let email = self.email(a).to_lowercase();
        !email.is_empty() && email == self.email(b).to_lowercase()
    }

    /// folders signed in to the login of the shared login: they only repeat it
    pub fn shared_twins(&self) -> Vec<String> {
        self.ids()
            .into_iter()
            .skip(1)
            .filter(|a| self.same_login(a, "default"))
            .collect()
    }

    /// folders that only repeat another (same Claude account, the shared login's included) or were never signed in:
    /// (id, reason)
    pub fn extras(&self) -> Vec<(String, String)> {
        let twins = self.shared_twins();
        let mut found: Vec<(String, String)> = twins
            .iter()
            .map(|a| {
                (
                    a.clone(),
                    "same Claude account as the shared login".to_string(),
                )
            })
            .collect();
        let mut groups: Vec<(String, Vec<String>)> = Vec::new();
        for account in self.ids().into_iter().skip(1) {
            let email = self.email(&account).to_lowercase();
            if twins.contains(&account) {
                continue;
            }
            if !self.signed_in(&account) && email.is_empty() {
                found.push((account, "never signed in".into()));
            } else if !email.is_empty() {
                let identity = self.identity(&account);
                match groups.iter_mut().find(|(k, _)| *k == identity) {
                    Some((_, list)) => list.push(account),
                    None => groups.push((identity, vec![account])),
                }
            }
        }
        for (_, ids) in groups {
            if ids.len() > 1 {
                let keep = self.keeper(&ids);
                found.extend(
                    ids.iter()
                        .filter(|o| **o != keep)
                        .map(|o| (o.clone(), format!("same Claude account as {keep}"))),
                );
            }
        }
        found
    }

    pub fn remove(&self, account: &str) -> std::io::Result<i32> {
        if account == "default" || !self.ids().iter().any(|a| a == account) {
            return Ok(1);
        }
        if self.default() == account {
            self.set_default("default")?;
        }
        sys::remove_folder(&self.at(account))?;
        match fs::remove_file(self.note_path(account)) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(e),
            _ => {}
        }
        let mut labels = self.labels();
        if let Some(i) = labels.iter().position(|(k, _)| k == account) {
            labels.remove(i);
            let map: Obj = labels
                .into_iter()
                .map(|(k, v)| (k, Value::String(v)))
                .collect();
            write_json(&self.names_path(), &Value::Object(map))?;
        }
        Ok(0)
    }

    /// what `ai-dev-team list` shows: the id beside a name more than one account carries; a folder of the shared
    /// login's Claude account is no row of its own, the star row names it
    pub fn show(&self) -> Vec<String> {
        let twins = self.shared_twins();
        let ids: Vec<String> = self
            .ids()
            .into_iter()
            .filter(|a| !twins.contains(a))
            .collect();
        let names: Vec<String> = ids.iter().map(|a| self.name(a)).collect();
        let default = self.default();
        let now = clock::now_ms();
        let mut lines = Vec::new();
        for (account, name) in ids.iter().zip(&names) {
            let email = self.email(account);
            let mut line = name.clone();
            if !email.is_empty() && email != line {
                line += &format!(" ({email})");
            }
            if names.iter().filter(|n| *n == name).count() > 1 {
                line += &format!(" [{account}]");
            }
            if account == "default" {
                line += " \u{2b50}, the shared login";
                if twins.len() == 1 {
                    line += &format!(
                        ", also in folder {} (ai-dev-team tidy removes it)",
                        twins[0]
                    );
                } else if !twins.is_empty() {
                    line += &format!(
                        ", also in folders {} (ai-dev-team tidy removes them)",
                        twins.join(", ")
                    );
                }
            }
            if *account == default || (account == "default" && twins.contains(&default)) {
                line += ", the default";
            }
            if !self.signed_in(account) {
                line += ", not signed in";
            }
            // the star row shows the newest note of the shared login and its folders: they share one quota
            let mut sources = vec![account.clone()];
            if account == "default" {
                sources.extend(twins.iter().cloned());
            }
            let note = newest(sources.iter().map(|a| self.note(a)).collect());
            line += &quota_text(&note, &email, now);
            lines.push(line);
        }
        lines
    }
}

fn home_dir() -> PathBuf {
    let var = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    std::env::var_os(var).map_or_else(|| PathBuf::from("~"), PathBuf::from)
}

/// a folder as Claude Code keys it in its config: forward slashes on Windows too
fn config_key(path: &str) -> String {
    if cfg!(windows) {
        path.replace('\\', "/")
    } else {
        path.to_string()
    }
}

/// before the launcher links an account folder: the shared folders exist, and a real folder Claude Code made in the
/// account folder while the shared one was missing is merged into the shared one, so the launcher links it now
fn merge_shared(folder: &str, shared: &str) -> i32 {
    for name in SHARED_FOLDERS {
        let _ = fs::create_dir_all(Path::new(shared).join(name));
    }
    let Ok(dir) = fs::read_dir(folder) else {
        return 0;
    };
    let entries: Vec<_> = dir.filter_map(Result::ok).collect();
    for entry in entries {
        let name = entry.file_name().to_string_lossy().into_owned();
        let source = Path::new(folder).join(&name);
        let target = Path::new(shared).join(&name);
        let real_dir = fs::symlink_metadata(&source).is_ok_and(|m| m.is_dir());
        if KEEP_APART.contains(&name.as_str())
            || name.starts_with(".claude.json")
            || sys::is_link(&source)
            || !real_dir
            || !target.is_dir()
        {
            continue;
        }
        if let Err(error) = sys::merge_into(&source, &target) {
            eprintln!(
                "ai-dev-team: could not merge {} into {}: {error}",
                source.display(),
                target.display()
            );
        }
    }
    0
}

fn copy_config(src: &str, dst: &str) -> std::io::Result<()> {
    let mut data = load_obj(src);
    for key in SIGN_IN_KEYS {
        data.shift_remove(key);
    }
    sys::write_private(
        Path::new(dst),
        &dumps(&Value::Object(data), Some(2), true),
        true,
    )
}

/// the quota shown after an account in a list: " | 5h 42% (reset clock) | 7d 12% | Fable 30%", with the note's age
/// past an hour, or "quota unknown" when the note is missing, empty or belongs to another e-mail
pub fn quota_text(note: &Obj, email: &str, now: f64) -> String {
    let unknown = " \u{2502} quota unknown".to_string();
    if !py::truthy(note.get("email"))
        || py::py_str(note.get("email")).to_lowercase() != email.to_lowercase()
    {
        return unknown;
    }
    let mut by_kind: Vec<(Value, &Obj)> = Vec::new();
    for w in windows(note) {
        let kind = w.get("kind").cloned().unwrap_or(Value::Null);
        match by_kind.iter_mut().find(|(k, _)| *k == kind) {
            Some(slot) => slot.1 = w,
            None => by_kind.push((kind, w)),
        }
    }
    let mut parts = Vec::new();
    for (kind, short) in QUOTA_SHORT {
        let Some((_, window)) = by_kind.iter().find(|(k, _)| k.as_str() == Some(kind)) else {
            continue;
        };
        if window.is_empty() {
            continue;
        }
        let resets = resets_of(window);
        if resets.is_some_and(|r| r <= now) {
            parts.push(format!("{short} 0%"));
            continue;
        }
        let Some(raw) = py::float_or_zero(window.get("pct")) else {
            continue;
        };
        let floored = (raw + 0.5).floor();
        if !floored.is_finite() {
            continue;
        }
        let pct = floored.clamp(0.0, 100.0) as i64;
        let clock = clock::reset_clock(resets, now);
        parts.push(if clock.is_empty() {
            format!("{short} {pct}%")
        } else {
            format!("{short} {pct}% \u{23f3}{clock}")
        });
    }
    if parts.is_empty() {
        return unknown;
    }
    let mut text = format!(" \u{2502} {}", parts.join(" \u{b7} "));
    if let Some(at) = py::number(note.get("at")) {
        if now - at > 3_600_000.0 {
            let hours = ((now - at) / 3_600_000.0).floor() as i64;
            text += &if hours > 48 {
                format!(" (as of {}d ago)", hours / 24)
            } else {
                format!(" (as of {hours}h ago)")
            };
        }
    }
    text
}

/// the highest share of a quota window still running on the account's note; None while one is spent
fn spent(accounts: &Accounts, account: &str, now: f64) -> Option<f64> {
    let note = accounts.note(account);
    let email = accounts.email(account);
    if py::truthy(note.get("email"))
        && !email.is_empty()
        && py::py_str(note.get("email")).to_lowercase() != email.to_lowercase()
    {
        return Some(0.0);
    }
    let mut worst = 0.0f64;
    for window in windows(&note) {
        let running = resets_of(window).is_none_or(|r| r > now);
        let pct = py::float_or_zero(window.get("pct")).unwrap_or(0.0);
        if pct >= SPENT && running {
            return None;
        }
        if running {
            worst = worst.max(pct);
        }
    }
    Some(worst)
}

/// the highest share of the account's 5h and 7d windows still running; 0 when its note is another login's or missing
fn window_load(accounts: &Accounts, account: &str, now: f64) -> f64 {
    let note = accounts.note(account);
    let email = accounts.email(account);
    if !py::truthy(note.get("email"))
        || email.is_empty()
        || py::py_str(note.get("email")).to_lowercase() != email.to_lowercase()
    {
        return 0.0;
    }
    let mut worst = 0.0f64;
    for window in windows(&note) {
        if !window
            .get("kind")
            .and_then(Value::as_str)
            .is_some_and(|k| START_KINDS.contains(&k))
        {
            continue;
        }
        if resets_of(window).is_none_or(|r| r > now) {
            if let Some(pct) = py::float_or_zero(window.get("pct")) {
                worst = worst.max(pct);
            }
        }
    }
    worst
}

/// the signed-in accounts to move to from <account>, best first: the same company's first, then one whose quota note
/// is current, then the one with the most quota left; skip(other) and a load at or past `limit` rule one out, and of
/// several folders of one Claude account only the best ranked is kept (they share one quota)
fn ranked_others(
    accounts: &Accounts,
    account: &str,
    now: f64,
    skip: &dyn Fn(&str) -> bool,
    limit: Option<f64>,
) -> Vec<String> {
    let mut found: Vec<((u8, u8, f64), String, String)> = Vec::new();
    // another folder signed in to the same login shares its quota: moving there gains nothing (one e-mail in another
    // organization has a quota of its own)
    let company = accounts.company(account);
    let twins = accounts.shared_twins();
    for other in accounts.ids() {
        if other == account
            || !accounts.signed_in(&other)
            || skip(&other)
            || accounts.same_login(&other, account)
        {
            continue;
        }
        // the shared login and its folders are one login
        let identity = if other == "default" || twins.contains(&other) {
            "shared".into()
        } else {
            accounts.identity(&other)
        };
        let Some(load) = spent(accounts, &other, now) else {
            continue;
        };
        if limit.is_some_and(|l| window_load(accounts, &other, now) >= l) {
            continue;
        }
        // a note no session refreshed lately (a signed-out or unused login) shows an old or no figure: it ranks after
        // every account whose figure is current, so a working login is never passed over for a guess
        let at = py::number(accounts.note(&other).get("at"));
        // an account of the same company comes first; another company's only when none of those can take over
        let rank = (
            u8::from(company.is_empty() || accounts.company(&other) != company),
            u8::from(!at.is_some_and(|at| now - at < FRESH_MS)),
            load,
        );
        found.push((rank, other, identity));
    }
    found.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
    let mut seen = HashSet::new();
    let mut ranked = Vec::new();
    for (_, other, identity) in found {
        if !identity.is_empty() && seen.contains(&identity) {
            continue;
        }
        seen.insert(identity);
        ranked.push(other);
    }
    ranked
}

/// the automatic switch after a usage limit or a failed sign-in: the signed-in account (not this one, not left
/// within RETRY_MS) of the same company first, then the one whose quota note is current, then the one with the most
/// quota left; None when switching is off, AUTO_MAX switches this hour are done, or every other account is spent
fn pick(accounts: &Accounts, account: &str, now: f64, first: bool) -> Option<String> {
    let path = accounts.at(".auto.json");
    let auto = load_obj(&path);
    if auto.get("enabled") == Some(&Value::Bool(false)) {
        return None;
    }
    let mut tried = py::obj(auto.get("tried")).cloned().unwrap_or_default();
    let mut switches: Vec<Value> = match auto.get("switches") {
        Some(Value::Array(list)) => list
            .iter()
            .filter(|t| py::number(Some(t)).is_some_and(|t| now - t < 3_600_000.0))
            .cloned()
            .collect(),
        _ => Vec::new(),
    };
    if switches.len() >= AUTO_MAX {
        return None;
    }
    let skip = |other: &str| now - py::float_or_zero(tried.get(other)).unwrap_or(0.0) < RETRY_MS;
    let best = ranked_others(accounts, account, now, &skip, None)
        .into_iter()
        .next();
    // the watcher asks again every minute: a stamp or note renewed each time would never age
    if best.is_none() && !first {
        return None;
    }
    tried.insert(account.into(), float_value(now));
    let note_path = accounts.note_path(account);
    let mut note = load_obj(&note_path);
    if !note.is_empty() {
        let list: Vec<Value> = windows(&note)
            .into_iter()
            .map(|w| {
                let mut w = w.clone();
                if w.get("kind").and_then(Value::as_str) == Some("five_hour") {
                    let pct = py::float_or_zero(w.get("pct")).unwrap_or(0.0);
                    // Python's max(float(pct), 100) keeps the int 100 unless the float is at least as large
                    w.insert(
                        "pct".into(),
                        if pct >= 100.0 {
                            float_value(pct)
                        } else {
                            Value::from(100)
                        },
                    );
                }
                Value::Object(w)
            })
            .collect();
        note.insert("windows".into(), Value::Array(list));
        let _ = write_json(&note_path, &Value::Object(note));
    }
    if best.is_some() {
        switches.push(float_value(now));
    }
    let mut out = Obj::new();
    out.insert("enabled".into(), Value::Bool(true));
    out.insert("tried".into(), Value::Object(tried.clone()));
    out.insert("switches".into(), Value::Array(switches));
    let _ = write_json(&path, &Value::Object(out));
    best
}

fn float_value(x: f64) -> Value {
    serde_json::Number::from_f64(x).map_or(Value::Null, Value::Number)
}

/// what a fresh start offers when the account it would run is nearly spent: (own quota, [(id, name, quota), ...]
/// best first), or None when the account has room or no other one does
fn start_offer(accounts: &Accounts, account: &str, now: f64) -> Option<(String, Vec<[String; 3]>)> {
    if window_load(accounts, account, now) < NEAR {
        return None;
    }
    let others = ranked_others(accounts, account, now, &|_| false, Some(NEAR));
    if others.is_empty() {
        return None;
    }
    let twins = accounts.shared_twins();
    let mut rows = Vec::new();
    for other in others {
        if other == "default" || twins.contains(&other) {
            // a folder of the shared login is offered as the shared login, with the newest note of the two
            let mut sources = vec!["default".to_string()];
            sources.extend(twins.iter().cloned());
            let note = newest(sources.iter().map(|a| accounts.note(a)).collect());
            rows.push([
                "default".into(),
                accounts.name("default") + " \u{2b50}",
                quota_text(&note, &accounts.email("default"), now),
            ]);
        } else {
            rows.push([
                other.clone(),
                accounts.name(&other),
                quota_text(&accounts.note(&other), &accounts.email(&other), now),
            ]);
        }
    }
    Some((
        quota_text(&accounts.note(account), &accounts.email(account), now),
        rows,
    ))
}

/// the account's own quota note shows a window at NEAR or past it that has not reset yet
fn near_limit(accounts: &Accounts, account: &str, now: f64) -> bool {
    windows(&accounts.note(account)).into_iter().any(|window| {
        py::float_or_zero(window.get("pct")).unwrap_or(0.0) >= NEAR
            && resets_of(window).is_none_or(|r| r > now)
    })
}

fn read_switch(path: &str) {
    let data = load_obj(path);
    for key in ["account", "session", "prompt", "mode"] {
        let v = data.get(key);
        println!(
            "{}",
            if py::truthy(v) {
                py::squash(&py::py_str(v))
            } else {
                String::new()
            }
        );
    }
}

fn plugin_version(installed: &str, key: &str) {
    let Some(Value::Object(data)) = py::load(installed) else {
        return;
    };
    let version = py::obj(data.get("plugins"))
        .and_then(|p| p.get(key))
        .and_then(Value::as_array)
        .and_then(|list| list.first())
        .and_then(Value::as_object)
        .and_then(|first| first.get("version"));
    if let Some(v) = version {
        println!("{}", py::py_str(Some(v)));
    }
}

fn failed(error: std::io::Error) -> i32 {
    eprintln!("ai-dev-team: {error}");
    1
}

fn code(result: std::io::Result<i32>) -> i32 {
    result.unwrap_or_else(failed)
}

pub fn run(argv: &[String]) -> i32 {
    if argv.len() < 3 {
        eprint!("{USAGE}");
        return 64;
    }
    let accounts = Accounts {
        state: argv[0].clone(),
        shared_global: argv[1].clone(),
    };
    let (command, args) = (argv[2].as_str(), &argv[3..]);
    let n = args.len();
    match command {
        "resolve" => {
            let query = args.join(" ");
            if let Some(found) = accounts.resolve(&query) {
                println!("{found}");
                return 0;
            }
            let clash = accounts.ambiguous(&query);
            if clash.is_empty() {
                1
            } else {
                eprintln!("ai-dev-team: {clash}");
                2
            }
        }
        "list" => {
            let (default, twins) = (accounts.default(), accounts.shared_twins());
            for account in accounts.ids() {
                if twins.contains(&account) {
                    continue;
                }
                let yes = |b: bool| if b { "yes" } else { "no" };
                println!(
                    "{}\x1f{}\x1f{}\x1f{}\x1f{}",
                    account,
                    accounts.name(&account),
                    accounts.email(&account),
                    yes(accounts.signed_in(&account)),
                    yes(account == default)
                );
            }
            0
        }
        "default" => {
            println!("{}", accounts.default());
            0
        }
        "set-default" if n == 1 => code(accounts.set_default(&args[0])),
        "last" => {
            println!("{}", accounts.last());
            0
        }
        "set-last" if n == 1 => code(accounts.set_last(&args[0])),
        "start-offer" if n == 1 => {
            if let Some((own, rows)) = start_offer(&accounts, &args[0], clock::now_ms()) {
                println!("{}", py::squash(&own));
                for row in rows {
                    println!(
                        "{}",
                        row.iter()
                            .map(|p| py::squash(p))
                            .collect::<Vec<_>>()
                            .join("\x1f")
                    );
                }
            }
            0
        }
        "name" if n > 0 => {
            println!("{}", accounts.name(&args[0]));
            0
        }
        "rename" if n >= 2 => match accounts.rename(&args[0], &args[1..].join(" ")) {
            Ok((0, text)) => {
                println!("{text}");
                0
            }
            Ok((code, text)) => {
                eprintln!("{text}");
                code
            }
            Err(e) => failed(e),
        },
        "new-id" => {
            println!("{}", accounts.new_id());
            0
        }
        "settle" if n > 0 => match accounts.settle(&args[0]) {
            Ok(id) => {
                println!("{id}");
                0
            }
            Err(e) => failed(e),
        },
        "merge-shared" if n == 2 => merge_shared(&args[0], &args[1]),
        "copy-config" if n == 2 => copy_config(&args[0], &args[1])
            .map(|_| 0)
            .unwrap_or_else(failed),
        // a launcher started before an update passes a third argument
        "approve-moves" if n > 0 => {
            accounts.approve_moves(&args[0], args.get(1).map(String::as_str));
            0
        }
        "show" => {
            println!("{}", accounts.show().join("\n"));
            0
        }
        "extras" => {
            for (account, why) in accounts.extras() {
                println!("{account}\x1f{}\x1f{why}", accounts.name(&account));
            }
            0
        }
        "remove" if n == 1 => code(accounts.remove(&args[0])),
        "watch-limit" if n == 5 || n == 6 => {
            let launcher = args
                .get(5)
                .filter(|a| !a.is_empty() && a.bytes().all(|b| b.is_ascii_digit()));
            let launcher = launcher.map(|a| a.parse::<i64>().unwrap_or(i64::MAX));
            let Some(since) = py::parse_float(&args[4]) else {
                eprintln!(
                    "ai-dev-team: could not convert string to float: '{}'",
                    args[4]
                );
                return 1;
            };
            watch::watch_limit(
                &accounts,
                watch::Watch {
                    account: &args[0],
                    switch: &args[1],
                    cwd: &args[2],
                    shared: &args[3],
                    since,
                    launcher,
                },
            )
        }
        "read-switch" if n > 0 => {
            read_switch(&args[0]);
            0
        }
        "plugin-version" if n == 2 => {
            plugin_version(&args[0], &args[1]);
            0
        }
        _ => {
            eprint!("{USAGE}");
            64
        }
    }
}
