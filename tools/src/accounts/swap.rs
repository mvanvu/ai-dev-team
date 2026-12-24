//! Moves an account's login into the shared Claude folder, so plain `claude` and the default account use it.
//!
//! Only the Claude login moves: the other sign-ins of a credential file (MCP servers, plugins) stay where they are, and
//! the shared folder gets those only the picked account has. A login has two parts: its keys in the credential file, and
//! the sign-in keys of the folder's config (an API key lives only there). Each is copied to its new place by one rename
//! before the old one goes, and a journal in the state folder names the phase:
//!   park   the shared login is copied to a folder of its own, with its sign-in keys, name and quota note
//!   take   the picked login replaces the shared one in one write, then its sign-in keys, name, quota note and the
//!          default follow
//!   clean  the picked folder, which only repeats the shared login now, goes
//! A run that finds the journal of a killed one looks where the picked login is: in the shared folder, then the change
//! is finished, else the copies go and nothing has changed. A folder goes only when all it holds is held elsewhere, and a
//! login someone made by hand in between is never overwritten.

use super::lock::Lock;
use super::py::{dumps, load, load_obj, number, obj, text, Obj};
use super::{
    newest, stamp, sys, write_json, write_labels, Accounts, KEEP_APART, MARK, SIGN_IN_KEYS,
};
use serde_json::Value;
use std::fs;
use std::io::{Error, ErrorKind, Result};
use std::path::{Path, PathBuf};

const JOURNAL: &str = ".swap.json";
const CREDENTIAL: &str = ".credentials.json";
/// the keys of a credential file that belong to the Claude account; every other one is a sign-in of its own
const LOGIN_KEYS: [&str; 3] = ["claudeAiOauth", "organizationUuid", "trustedDeviceToken"];

#[derive(Clone, Copy, PartialEq)]
enum Phase {
    Park,
    Take,
    Clean,
}

const PHASES: [(Phase, &str); 3] = [
    (Phase::Park, "park"),
    (Phase::Take, "take"),
    (Phase::Clean, "clean"),
];

struct Swap {
    picked: String,
    /// the folder the shared login moves to; empty when there is none to keep
    parked: String,
    /// that id was free: its folder is made by this change
    fresh: bool,
    /// it is made and ours; before that, what stands there may be someone else's
    made: bool,
    /// the picked login is the shared one, signed in again
    renew: bool,
    phase: Phase,
}

/// this kind stops a run where it stands, with nothing undone: the next run goes on from the journal
fn stopped(why: &str) -> Error {
    Error::new(ErrorKind::Interrupted, why)
}

fn refuse<T>(why: String) -> Result<T> {
    Err(Error::other(why))
}

pub(super) fn go_on(lock: &Lock) -> Result<()> {
    #[cfg(all(test, unix))]
    tests::tick()?;
    if lock.held() {
        Ok(())
    } else {
        Err(stopped(
            "another change of the default account took over; run the command again",
        ))
    }
}

/// an error of the clean-up is told, but the login has moved: it never keeps the change open
fn told(result: Result<()>) -> Result<()> {
    match result {
        Err(e) if e.kind() != ErrorKind::Interrupted => {
            eprintln!("ai-dev-team: {e}");
            Ok(())
        }
        other => other,
    }
}

pub(super) fn private_folder(path: &Path) -> Result<()> {
    make_folder(path, true)
}

/// a private folder that did not exist before
pub(super) fn new_folder(path: &Path) -> Result<()> {
    make_folder(path, false)
}

fn make_folder(path: &Path, recursive: bool) -> Result<()> {
    let mut builder = fs::DirBuilder::new();
    builder.recursive(recursive);
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    builder.create(path)
}

fn remove_if_there(path: &Path) -> Result<()> {
    match fs::remove_file(path) {
        Err(e) if e.kind() != ErrorKind::NotFound => Err(e),
        _ => Ok(()),
    }
}

/// a private file that did not exist before: nothing planted under the name is written through
pub(super) fn write_new(path: &Path, content: &str) -> Result<()> {
    remove_if_there(path)?;
    sys::write_private(path, content, true)?;
    fs::OpenOptions::new().append(true).open(path)?.sync_all()
}

fn part(data: &Obj, keys: &[&str]) -> Obj {
    keys.iter()
        .filter_map(|k| Some((k.to_string(), data.get(*k)?.clone())))
        .collect()
}

fn without(mut data: Obj, keys: &[&str]) -> Obj {
    for key in keys {
        data.shift_remove(*key);
    }
    data
}

fn is_login(data: &Obj) -> bool {
    obj(data.get("claudeAiOauth")).is_some_and(|o| !o.is_empty())
}

/// a renewed login runs out later than the one it replaces
fn expires(login: &Obj) -> f64 {
    number(obj(login.get("claudeAiOauth")).and_then(|o| o.get("expiresAt"))).unwrap_or(0.0)
}

/// Of two logins of one Claude account <a> is the one to keep: both name the time they run out, and its own is the
/// later. A file that names none says nothing: 0 would make the login it holds the older one
fn outlives(a: &Obj, b: &Obj) -> bool {
    let (a, b) = (expires(a), expires(b));
    b > 0.0 && a > b
}

fn key_of(config: &Obj) -> Option<&str> {
    text(config.get("primaryApiKey"))
}

/// what <data> lacks of <more>, also inside a key both have (`mcpOAuth` holds one entry per server)
fn add_missing(data: &mut Obj, more: Obj) {
    for (key, value) in more {
        match (data.get_mut(&key), value) {
            (Some(Value::Object(old)), Value::Object(new)) => {
                for (name, entry) in new {
                    old.entry(name).or_insert(entry);
                }
            }
            (Some(_), _) => {}
            (None, value) => {
                data.insert(key, value);
            }
        }
    }
}

impl Accounts {
    pub(super) fn credential_file(&self, account: &str) -> PathBuf {
        self.credential_dir(account).join(CREDENTIAL)
    }

    /// Err when the file is a link or cannot be read: whose login it is, or what else uses it, is unknown
    fn credentials(&self, account: &str) -> Result<Obj> {
        let path = self.credential_file(account);
        if !sys::lexists(&path) {
            return Ok(Obj::new());
        }
        if sys::is_link(&path) {
            return refuse(format!(
                "{} is a link: nothing was moved. Put the file itself there, then run the command again",
                path.display()
            ));
        }
        match load(&path) {
            Some(Value::Object(data)) => Ok(data),
            _ => refuse(format!("cannot read {}: nothing was moved", path.display())),
        }
    }

    pub(super) fn login(&self, account: &str) -> Result<Option<Obj>> {
        let data = self.credentials(account)?;
        Ok(is_login(&data).then(|| part(&data, &LOGIN_KEYS)))
    }

    pub fn in_file(&self, account: &str) -> bool {
        is_login(&load_obj(self.credential_file(account)))
    }

    pub fn api_key(&self, account: &str) -> Option<String> {
        key_of(&load_obj(self.config(account))).map(str::to_string)
    }

    /// Every login in <account>'s files is held by <other> too, so the folder can go without losing one. Another
    /// login of the same Claude account stands for it only while <account>'s own is not the later of the two
    pub fn repeats(&self, account: &str, other: &str) -> bool {
        let login = match (self.login(account), self.login(other)) {
            (Ok(None), _) => true,
            (Ok(Some(a)), Ok(Some(b))) => {
                a["claudeAiOauth"] == b["claudeAiOauth"]
                    || self.one_login(account, other) && !outlives(&a, &b)
            }
            _ => false,
        };
        let key = self.api_key(account);
        login && (key.is_none() || key == self.api_key(other))
    }

    /// both credential files name their account, and it is the same one
    fn one_login(&self, a: &str, b: &str) -> bool {
        let (a, b) = (self.credential(a), self.credential(b));
        !a.0.is_empty() && a == b
    }

    /// <account> is signed in to the shared login's Claude account, and its own login is the later one, so of
    /// the two the shared folder's is the one to give up
    pub fn holds_later(&self, account: &str) -> bool {
        self.one_login(account, "default")
            && matches!((self.login(account), self.login("default")),
                (Ok(Some(own)), Ok(Some(shared))) if outlives(&own, &shared))
    }

    /// `holds_later`, and `adopt` can put that login in the shared folder without costing one: of two API keys only
    /// one would stay
    pub fn merges(&self, account: &str) -> bool {
        let (own, shared) = (self.api_key(account), self.api_key("default"));
        self.holds_later(account)
            && !sys::is_link(&self.at(account))
            && (own.is_none() || shared.is_none() || own == shared)
    }

    /// `settle` has just sent <account>, a sign-in of `login`, to replace the shared login; every other folder of that
    /// Claude account was one before
    fn just_signed_in(&self, account: &str) -> bool {
        account.starts_with("account-") && self.renews(account)
    }

    /// Err when the shared folder lies in the accounts folder: in a shell inside a launcher session CLAUDE_CONFIG_DIR
    /// names the account's folder
    pub fn outside(&self) -> Result<()> {
        let real = |p: &Path| PathBuf::from(sys::realpath(&p.to_string_lossy()));
        if !real(&self.shared).starts_with(real(Path::new(&self.state))) {
            return Ok(());
        }
        refuse(format!(
            "CLAUDE_CONFIG_DIR is {}, the folder of a team account (a shell inside a session has it set): run this in \
             a new terminal, or unset CLAUDE_CONFIG_DIR first",
            self.shared.display()
        ))
    }

    /// where the shared folder keeps its login: "file", "key" (an API key in the config), "keychain" or "none". A
    /// keychain is only told from none on macOS; the launcher also asks `claude auth status` when this says "none".
    pub fn shared_login(&self) -> &'static str {
        if self.in_file("default") {
            "file"
        } else if text(load_obj(&self.shared_global).get("primaryApiKey")).is_some() {
            "key"
        } else if cfg!(target_os = "macos") && !self.recorded("default").is_empty() {
            "keychain"
        } else {
            "none"
        }
    }

    /// the accounts the user can make the default: every signed-in one but the shared login, which is offered only as
    /// the way back from a default that was set without moving a login. A folder with a later login of the shared
    /// login's account is offered too: picked, that login replaces the shared one
    pub fn offers(&self, kind: &str) -> Vec<String> {
        let current = self.default();
        let other = |a: &str| kind == "none" || !self.same_login(a, "default") || self.merges(a);
        let mut found: Vec<String> = self
            .ids()
            .into_iter()
            .skip(1)
            .filter(|a| self.signed_in(a) && other(a))
            .collect();
        if current != "default" && (kind == "keychain" || !self.in_file(&current)) {
            found.push("default".into());
        }
        found
    }

    fn global(&self) -> Result<Obj> {
        let path = Path::new(&self.shared_global);
        match load(path) {
            Some(Value::Object(data)) => Ok(data),
            _ if !sys::lexists(path) && !self.config_backed_up("default") => Ok(Obj::new()),
            _ => refuse(format!(
                "cannot read {}: nothing was moved. Start claude once, which restores it from its backup",
                path.display()
            )),
        }
    }

    fn picked_config(&self, account: &str) -> Result<Obj> {
        let path = self.config(account);
        match load(&path) {
            Some(Value::Object(data)) => Ok(data),
            _ => refuse(format!(
                "cannot read {}: nothing was moved. Sign the account in again: ai-dev-team login \"{}\"",
                path.display(),
                self.name(account)
            )),
        }
    }

    /// whether the login can move into the shared folder (false: it is not kept in a credential file), and the live
    /// sessions of the shared folder; Err when nothing may be moved now
    pub fn can_adopt(&self, picked: &str, kind: &str) -> Result<(bool, Vec<String>)> {
        self.outside()?;
        if picked == "default" || !self.ids().iter().any(|a| a == picked) {
            return refuse(format!("no account {picked}"));
        }
        if kind == "keychain" || self.login(picked)?.is_none() {
            return Ok((false, Vec::new()));
        }
        if sys::is_link(&self.at(picked)) {
            return refuse(format!(
                "{} is a link: nothing was moved",
                self.at(picked).display()
            ));
        }
        self.credentials("default")?;
        self.picked_config(picked)?;
        self.global()?;
        let new = self.just_signed_in(picked);
        let (mut block, mut shared) = (Vec::new(), Vec::new());
        for user in self.users() {
            match user.account.as_deref() {
                Some("default") => shared.push(user.text()),
                Some(account) if account == picked => block.push(user.text()),
                Some(_) => {}
                // a login just signed in again is in use nowhere yet
                None if new => shared.push(user.text()),
                None => block.push(format!("{}, its account cannot be told", user.text())),
            }
        }
        if !block.is_empty() {
            return refuse(format!(
                "{} is in use: nothing was moved. Close first: {}",
                self.name(picked),
                block.join("; ")
            ));
        }
        Ok((true, shared))
    }

    fn renews(&self, picked: &str) -> bool {
        let login = self.login_key("default");
        self.in_file("default") && !login.is_empty() && login == self.login_key(picked)
    }

    pub(super) fn swap_lock(&self) -> Result<Lock> {
        private_folder(Path::new(&self.state))?;
        Lock::of(&self.at(".swap")).map_or_else(
            || {
                refuse(
                    "another change of the default account runs, or was just stopped: try again in 10 seconds"
                        .into(),
                )
            },
            Ok,
        )
    }

    fn shared_locks(&self) -> Result<(Lock, Lock)> {
        private_folder(&self.shared)?;
        self.claude_locks("default")
    }

    /// the locks Claude Code takes to renew a login and to save its config, in this order
    fn claude_locks(&self, account: &str) -> Result<(Lock, Lock)> {
        let locked = |path: &Path| match Lock::of(path) {
            Some(lock) => Ok(lock),
            None => refuse(format!(
                "Claude Code is saving {}: try again",
                path.display()
            )),
        };
        // Claude Code (2.1.358, seen with strace) holds a lock beside its folder while it renews a login
        Ok((
            locked(
                &self
                    .credential_dir(account)
                    .components()
                    .collect::<PathBuf>(),
            )?,
            locked(&self.config(account))?,
        ))
    }

    fn journal(&self) -> Option<Swap> {
        let data = load_obj(self.at(JOURNAL));
        let word = |key: &str| text(data.get(key)).unwrap_or_default().to_string();
        let flag = |key: &str| data.get(key) == Some(&Value::Bool(true));
        let phase = PHASES.iter().find(|(_, name)| *name == word("phase"))?.0;
        Some(Swap {
            picked: Some(word("picked")).filter(|p| super::id_ok(p))?,
            parked: Some(word("parked")).filter(|p| p.is_empty() || super::id_ok(p))?,
            fresh: flag("fresh"),
            made: flag("made"),
            renew: flag("renew"),
            phase,
        })
    }

    fn save_journal(&self, swap: &Swap, lock: &Lock) -> Result<()> {
        go_on(lock)?;
        let phase = PHASES.iter().find(|(p, _)| *p == swap.phase);
        let mut data = Obj::new();
        for (key, value) in [
            ("picked", swap.picked.as_str()),
            ("parked", &swap.parked),
            ("phase", phase.map_or("", |(_, name)| name)),
        ] {
            data.insert(key.into(), Value::from(value));
        }
        for (key, value) in [
            ("fresh", swap.fresh),
            ("made", swap.made),
            ("renew", swap.renew),
        ] {
            data.insert(key.into(), Value::Bool(value));
        }
        write_json(&self.at(JOURNAL), &Value::Object(data))
    }

    fn drop_journal(&self, lock: &Lock) -> Result<()> {
        go_on(lock)?;
        self.clear_left()?;
        remove_if_there(&self.at(JOURNAL))
    }

    /// The copies a killed write left behind go: they hold a login or an API key. The swap lock is held, so no other run
    /// writes one now; a config is saved without it too, under a name with its writer's process id
    fn clear_left(&self) -> Result<()> {
        for account in self.ids() {
            if account == "default" || !sys::is_link(&self.at(&account)) {
                for file in [CREDENTIAL, ".claude.json"] {
                    let left = self.credential_dir(&account).join(format!("{file}.team"));
                    told(remove_if_there(&left))?;
                }
            }
            let config = self.config(&account);
            let config = fs::canonicalize(&config).unwrap_or(config);
            let (Some(folder), Some(name)) = (config.parent(), config.file_name()) else {
                continue;
            };
            let start = format!("{}.team-", name.to_string_lossy());
            for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
                let writer = (entry.file_name().to_string_lossy().strip_prefix(&start))
                    .and_then(|pid| pid.parse::<i64>().ok());
                if writer.is_some_and(|pid| pid == i64::from(sys::pid()) || !sys::alive(pid)) {
                    told(remove_if_there(&entry.path()))?;
                }
            }
        }
        Ok(())
    }

    /// `clear_left` for `tidy`, which may find no change to finish; while another change runs that one clears
    pub fn sweep(&self) {
        if Path::new(&self.state).is_dir() {
            let _ = self.swap_lock().and_then(|_lock| self.clear_left());
        }
    }

    /// the folders of a change that was not finished: one of them may hold the only copy of a login
    pub fn unfinished(&self) -> Vec<String> {
        self.journal()
            .map(|s| vec![s.picked, s.parked])
            .unwrap_or_default()
    }

    /// finish or undo a change that was stopped halfway: true when its account is the shared login now
    pub fn recover(&self) -> Result<bool> {
        if self.journal().is_none() {
            return Ok(false);
        }
        self.outside()?;
        Ok(self.finish(&self.swap_lock()?)?.is_some())
    }

    pub(super) fn finish(&self, lock: &Lock) -> Result<Option<String>> {
        self.clear_left()?;
        let Some(mut swap) = self.journal() else {
            return Ok(None);
        };
        // no session was asked about a change that moved nothing yet
        let forward = match swap.phase {
            Phase::Park => false,
            Phase::Take => self.placed(&swap) || self.shared_login() == "none",
            Phase::Clean => true,
        };
        if !forward {
            self.undo(&mut swap, lock)?;
            return Ok(None);
        }
        let busy: Vec<String> = self
            .users()
            .iter()
            .filter(|u| u.account.as_ref().is_none_or(|a| *a == swap.picked))
            .map(super::live::User::text)
            .collect();
        if !busy.is_empty() {
            return refuse(format!(
                "a change of the default account to {} was not finished, and that account is in use. Close first: {}",
                self.name(&swap.picked),
                busy.join("; ")
            ));
        }
        let locks = match swap.phase {
            Phase::Clean => None,
            _ => Some(self.shared_locks()?),
        };
        let whole = self.go(&mut swap, lock, locks)?;
        Ok(whole.then_some(swap.picked))
    }

    /// the picked login is in the shared folder
    fn placed(&self, swap: &Swap) -> bool {
        let (Ok(Some(new)), Ok(Some(now))) = (self.login(&swap.picked), self.login("default"))
        else {
            return false;
        };
        // a renewal has one account on both sides: only a later login than the picked one came after it
        new == now
            || (self.one_login(&swap.picked, "default")
                && (!swap.renew || expires(&now) > expires(&new)))
    }

    /// the launcher <pid> starts the account: refused while a login moves, so none is taken from under the start. An
    /// unfinished change is finished first; the id to run is the shared login's when it moved the account there.
    pub fn hold(&self, account: &str, launcher: i64) -> Result<String> {
        let lock = self.swap_lock()?;
        self.drop_run(launcher);
        let mut account = account;
        if let Some(swap) = self.journal() {
            let outside = self.outside();
            // in a shell inside a session the real shared folder is unknown, so this cannot be ruled out
            let copy = outside.is_err() || self.repeats(&swap.parked, "default");
            match outside.and_then(|()| self.finish(&lock)) {
                Ok(Some(moved)) if moved == account => account = "default",
                Ok(_) => {}
                // these may hold one login now, which two sessions would sign out of each other
                Err(e)
                    if account == "default"
                        || account == swap.picked
                        || account == swap.parked && copy
                        || e.kind() == ErrorKind::Interrupted =>
                {
                    return Err(e)
                }
                Err(e) => eprintln!("ai-dev-team: {e}"),
            }
        }
        if !self.ids().iter().any(|a| a == account) {
            return refuse(format!("no account {account} (ai-dev-team list)"));
        }
        self.note_run(account, launcher)?;
        Ok(account.into())
    }

    /// make the picked account's login the one of the shared folder; the id of the folder the former login moved to,
    /// empty when there was none to keep
    pub fn adopt(&self, picked: &str) -> Result<String> {
        self.outside()?;
        let lock = self.swap_lock()?;
        self.finish(&lock)?;
        if !self.can_adopt(picked, self.shared_login())?.0 {
            return refuse(format!(
                "the login of {} is not kept in a credential file: nothing was moved",
                self.name(picked)
            ));
        }
        let locks = self.shared_locks()?;
        let renew = self.renews(picked);
        let keep = !renew && matches!(self.shared_login(), "file" | "key");
        // a folder that already repeats the shared login takes it back, so the login ends in one folder
        let key = self.api_key("default");
        let twins: Vec<String> = self
            .ids()
            .into_iter()
            .skip(1)
            .filter(|a| self.one_login(a, "default") && !sys::is_link(&self.at(a)))
            .filter(|a| self.api_key(a).is_none_or(|own| Some(own) == key))
            .collect();
        let (parked, fresh) = if !keep {
            (String::new(), false)
        } else if twins.is_empty() {
            let id = self.free_id(&self.email("default"), "default");
            (id.unwrap_or_else(|| self.new_id()), true)
        } else {
            (self.keeper(&twins), false)
        };
        let mut swap = Swap {
            picked: picked.into(),
            parked,
            fresh,
            made: false,
            renew,
            phase: Phase::Park,
        };
        self.save_journal(&swap, &lock)?;
        if !self.go(&mut swap, &lock, Some(locks))? {
            return refuse(
                "someone signed the shared folder in meanwhile: that login was left alone. Run the command again"
                    .into(),
            );
        }
        Ok(swap.parked)
    }

    /// false: a login turned up that this change does not know; nothing was overwritten and the change is undone
    fn go(&self, swap: &mut Swap, lock: &Lock, locks: Option<(Lock, Lock)>) -> Result<bool> {
        if let Some((_login, config)) = locks {
            let resumed = swap.phase != Phase::Park;
            let unfinished = |e: Error| {
                if e.kind() == ErrorKind::Interrupted {
                    return e;
                }
                Error::other(format!(
                    "{e}. The change is not finished: run ai-dev-team default again to finish it"
                ))
            };
            match self.place(swap, lock, resumed) {
                Ok(true) => {}
                Err(e) if e.kind() == ErrorKind::Interrupted => return Err(e),
                Err(e) if resumed && self.placed(swap) => return Err(unfinished(e)),
                other => {
                    self.undo(swap, lock)?;
                    return other;
                }
            }
            self.follow(swap, lock, &config).map_err(unfinished)?;
        }
        let whole = self.clean(swap, lock)?;
        self.drop_journal(lock)?;
        Ok(whole)
    }

    /// the picked login takes the place of the shared one, which is copied to its own folder first; its last write is
    /// the one that counts, so after an error of a first run the shared login is still there
    fn place(&self, swap: &mut Swap, lock: &Lock, resumed: bool) -> Result<bool> {
        go_on(lock)?;
        let old = self.login("default")?;
        if resumed {
            // signed in since `finish` looked
            if old.is_some() && !self.placed(swap) {
                return Ok(false);
            }
        } else {
            // the shared login may have been renewed past the picked one since the menu was shown
            let passed = |picked: &str| {
                matches!((&old, self.login(picked)), (Some(shared), Ok(Some(own))) if outlives(shared, &own))
                    && !self.just_signed_in(picked)
            };
            let planned = if swap.renew {
                self.renews(&swap.picked) && !passed(&swap.picked)
            } else {
                old.is_none() || !swap.parked.is_empty()
            };
            if !planned {
                return Ok(false);
            }
            if !swap.parked.is_empty() {
                self.park(swap, old.as_ref(), lock)?;
            }
            // a folder that cannot be written would keep its login beside the shared one
            let probe = self.at(&swap.picked).join(format!("{CREDENTIAL}.team"));
            write_new(&probe, "").and_then(|()| remove_if_there(&probe))?;
            swap.phase = Phase::Take;
            self.save_journal(swap, lock)?;
        }
        go_on(lock)?;
        let Some(mut new) = self.login(&swap.picked)? else {
            return Ok(false);
        };
        // a session renewed the shared copy after the run that was stopped: it is the one that still works
        if let Some(now) = old
            .as_ref()
            .filter(|now| resumed && expires(now) > expires(&new))
        {
            new = now.clone();
        }
        // the copy may have been signed in to another account since it was made
        let parked = || resumed || swap.parked.is_empty() || self.repeats("default", &swap.parked);
        let known = |now: &Option<Obj>| (now.is_none() || *now == old) && parked();
        let more = self.credentials(&swap.picked)?;
        self.save_credential("default", Some(&new), more, &known, lock)
    }

    fn follow(&self, swap: &mut Swap, lock: &Lock, config: &Lock) -> Result<()> {
        let picked = &swap.picked;
        go_on(lock)?;
        self.write_sign_in(swap, config)?;
        go_on(lock)?;
        self.relabel(picked, "default", !swap.renew)?;
        go_on(lock)?;
        let mut notes = vec![self.note(picked)];
        if swap.renew {
            notes.push(self.note("default"));
        }
        let note = newest(notes);
        if note.is_empty() {
            remove_if_there(&self.note_path("default"))?;
        } else {
            write_json(&self.note_path("default"), &Value::Object(note))?;
        }
        go_on(lock)?;
        self.retry(picked, "default")?;
        // `login` changes no default, a pick from the menu does
        if !swap.renew || !self.just_signed_in(picked) {
            self.set_default("default")?;
        }
        swap.phase = Phase::Clean;
        self.save_journal(swap, lock)
    }

    /// a copy of the shared login in its own folder; the shared one stays until the picked login replaces it
    fn park(&self, swap: &mut Swap, login: Option<&Obj>, lock: &Lock) -> Result<()> {
        go_on(lock)?;
        let held = if swap.fresh {
            self.make_parked(swap, lock)?;
            None
        } else {
            self.sign_twin_in(&swap.parked)?
        };
        let parked = &swap.parked;
        go_on(lock)?;
        // the folder's own login of this account is the later one: it stays, and only the rest follows
        let later = matches!((&held, login), (Some(own), Some(shared)) if outlives(own, shared));
        if login.is_some() && !later {
            if !self.save_credential(parked, login, Obj::new(), &|now| *now == held, lock)? {
                return self.taken(parked);
            }
            go_on(lock)?;
        }
        fs::write(self.at(parked).join(MARK), "")?;
        go_on(lock)?;
        self.relabel("default", parked, false)?;
        let note = newest(vec![self.note(parked), self.note("default")]);
        if !note.is_empty() {
            write_json(&self.note_path(parked), &Value::Object(note))?;
        }
        go_on(lock)?;
        self.retry("default", parked)
    }

    fn taken<T>(&self, account: &str) -> Result<T> {
        refuse(format!(
            "{} was signed in meanwhile: that login was left alone. Run the command again",
            self.name(account)
        ))
    }

    /// The new folder of the shared login, with its config. Only once a file of this run is all it holds is it ours: a
    /// rename replaces an empty folder, so an account may have taken the id until then
    fn make_parked(&self, swap: &mut Swap, lock: &Lock) -> Result<()> {
        let folder = self.at(&swap.parked);
        let taken = |at: &Path| {
            refuse(format!(
                "{} was made by someone else meanwhile. Run the command again",
                at.display()
            ))
        };
        match new_folder(&folder) {
            Err(e) if e.kind() == ErrorKind::AlreadyExists => {
                swap.parked.clear();
                return taken(&folder);
            }
            other => other?,
        }
        go_on(lock)?;
        let tmp = folder.join(".claude.json.team");
        write_new(&tmp, &dumps(&Value::Object(self.global()?), Some(2), true))?;
        if fs::read_dir(&folder)?.count() != 1 {
            return taken(&folder);
        }
        swap.made = true;
        self.save_journal(swap, lock)?;
        go_on(lock)?;
        fs::rename(&tmp, folder.join(".claude.json"))
    }

    /// The folder that repeats the shared login gets its sign-in keys; the login it holds, which its copy may replace
    fn sign_twin_in(&self, twin: &str) -> Result<Option<Obj>> {
        let (_login, config) = self.claude_locks(twin)?;
        let held = self.login(twin)?;
        if !self.one_login(twin, "default") {
            return self.taken(twin);
        }
        self.edit_config(twin, &config, &|| {
            let global = self.global()?;
            let old = load_obj(self.config(twin));
            if key_of(&old).is_some_and(|key| Some(key) != key_of(&global)) {
                return self.taken(twin);
            }
            let mut data = if old.is_empty() {
                global.clone()
            } else {
                old.clone()
            };
            data.extend(part(&global, &SIGN_IN_KEYS));
            Ok((data != old).then_some(data))
        })?;
        Ok(held)
    }

    /// The shared folder still has its own login: the copies go. One that holds more than the shared folder does now
    /// (someone signed it in to another account since) stays as an account of its own.
    fn undo(&self, swap: &mut Swap, lock: &Lock) -> Result<()> {
        go_on(lock)?;
        if swap.fresh && !swap.made && !swap.parked.is_empty() {
            let folder = self.at(&swap.parked);
            told(remove_if_there(&folder.join(".claude.json.team")))?;
            let _ = fs::remove_dir(&folder);
            swap.parked.clear();
        }
        let parked = &swap.parked;
        if !parked.is_empty() {
            let used = || {
                self.users()
                    .iter()
                    .any(|u| u.account.as_ref() == Some(parked))
            };
            let (copy, shared) = (self.login(parked), self.login("default"));
            let renewed =
                matches!((&copy, &shared), (Ok(Some(a)), Ok(Some(b))) if expires(a) > expires(b));
            let mut stays = !self.repeats(parked, "default") || renewed || used();
            if !stays && swap.fresh {
                let remove = |a: &str| sys::remove_folder(&self.at(a));
                stays = !self.discard(parked, "default", lock, remove)?;
            } else if let (false, Ok(copy), Ok(shared)) = (stays, copy, shared) {
                if copy == shared
                    && self.save_credential(
                        parked,
                        Some(&Obj::new()),
                        Obj::new(),
                        &|now| *now == copy,
                        lock,
                    )?
                    && self.api_key(parked).is_none()
                {
                    told(remove_if_there(&self.at(parked).join(MARK)))?;
                }
            }
            if stays {
                told(fs::write(self.at(parked).join(MARK), ""))?;
            }
            go_on(lock)?;
        }
        self.drop_journal(lock)
    }

    /// false: the shared folder does not hold the picked login any more, so its folder stays
    fn clean(&self, swap: &Swap, lock: &Lock) -> Result<bool> {
        let remove = |a: &str| self.drop_folder(a, lock);
        if !self.discard(&swap.picked, "default", lock, remove)? {
            return Ok(false);
        }
        go_on(lock)?;
        told(self.absorb(false, lock))?;
        Ok(true)
    }

    /// Takes the credential file out of a folder that goes, looking right before it and once more after it; false: the
    /// folder holds a login or an API key <other> does not, so it stays
    pub(super) fn emptied(&self, account: &str, other: &str, lock: &Lock) -> Result<bool> {
        self.emptied_while(account, lock, || self.repeats(account, other))
    }

    /// `emptied` with the rule that lets the folder go
    pub(super) fn emptied_while(
        &self,
        account: &str,
        lock: &Lock,
        goes: impl Fn() -> bool,
    ) -> Result<bool> {
        go_on(lock)?;
        if !goes() {
            return Ok(false);
        }
        remove_if_there(&self.credential_file(account))?;
        go_on(lock)?;
        Ok(goes())
    }

    /// a folder whose logins <other> holds too goes, with what is kept beside it; what cannot be deleted is set aside,
    /// so it is no account any more. False: it holds more, so it stays
    fn discard(
        &self,
        account: &str,
        other: &str,
        lock: &Lock,
        remove: impl FnOnce(&str) -> Result<()>,
    ) -> Result<bool> {
        let removed = match self.emptied(account, other, lock) {
            Ok(false) => return Ok(false),
            Ok(true) => remove(account),
            Err(e) => Err(e),
        };
        match removed {
            Err(e) if e.kind() == ErrorKind::Interrupted => return Err(e),
            Err(e) => {
                let folder = self.at(account);
                eprintln!("ai-dev-team: cannot delete {}: {e}", folder.display());
                told(self.set_aside(account))?;
            }
            Ok(()) => {}
        }
        go_on(lock)?;
        told(self.forget(account))?;
        Ok(true)
    }

    fn set_aside(&self, account: &str) -> Result<()> {
        let aside = self.at(&format!(
            ".left-{account}-{}",
            super::clock::now_ms() as u64
        ));
        fs::rename(self.at(account), &aside)?;
        eprintln!("ai-dev-team: what is left of it is in {}", aside.display());
        Ok(())
    }

    /// One write replaces the file: `login` becomes its Claude login (None: it stays), every other sign-in stays, and
    /// those of `more` it lacks are added. False when `known` does not know the login that is there.
    fn save_credential(
        &self,
        account: &str,
        login: Option<&Obj>,
        more: Obj,
        known: &dyn Fn(&Option<Obj>) -> bool,
        lock: &Lock,
    ) -> Result<bool> {
        let path = self.credential_file(account);
        let tmp = self
            .credential_dir(account)
            .join(format!("{CREDENTIAL}.team"));
        let more = without(more, &LOGIN_KEYS);
        // by content: two writes within one clock tick of the file system carry one time
        let content = || fs::read(&path).ok();
        for _ in 0..5 {
            let before = content();
            let now = self.credentials(account)?;
            let held = is_login(&now).then(|| part(&now, &LOGIN_KEYS));
            if !known(&held) {
                return Ok(false);
            }
            let mut data = now.clone();
            if let Some(login) = login {
                data = without(data, &LOGIN_KEYS);
                data.extend(login.clone());
            }
            add_missing(&mut data, more.clone());
            if data == now {
                return Ok(true);
            }
            let written = write_new(&tmp, &dumps(&Value::Object(data), None, true))
                .and_then(|()| go_on(lock))
                .and_then(|()| {
                    // a login or a sign-in to an MCP server saved since the read would be lost
                    if !known(&held) || content() != before {
                        return remove_if_there(&tmp).map(|()| false);
                    }
                    // where no file was, a link fails on one made since; a rename would replace it
                    if before.is_none() {
                        let linked = fs::hard_link(&tmp, &path);
                        let taken =
                            matches!(&linked, Err(e) if e.kind() == ErrorKind::AlreadyExists);
                        if linked.is_ok() || taken {
                            let _ = fs::remove_file(&tmp);
                            return Ok(!taken);
                        }
                    }
                    fs::rename(&tmp, &path).map(|()| true)
                });
            match written {
                Ok(true) => return Ok(true),
                Ok(false) => {}
                Err(e) => {
                    if e.kind() != ErrorKind::Interrupted {
                        let _ = fs::remove_file(&tmp);
                    }
                    return Err(e);
                }
            }
        }
        refuse(format!(
            "Claude Code is saving {}: try again",
            path.display()
        ))
    }

    /// the shared config gets the sign-in keys of the picked one; every other key stays
    fn write_sign_in(&self, swap: &Swap, lock: &Lock) -> Result<()> {
        let path = Path::new(&self.shared_global);
        let new = part(&self.picked_config(&swap.picked)?, &SIGN_IN_KEYS);
        let parked = load_obj(self.at(&swap.parked).join(".claude.json"));
        self.edit_config("default", lock, &|| {
            let global = self.global()?;
            let mut keys = new.clone();
            if swap.renew {
                add_missing(&mut keys, part(&global, &SIGN_IN_KEYS));
            } else if key_of(&global)
                .is_some_and(|key| ![key_of(&new), key_of(&parked)].contains(&Some(key)))
            {
                eprintln!(
                    "ai-dev-team: someone signed the shared folder in with an API key meanwhile: it stays in {}",
                    path.display()
                );
                return Ok(None);
            }
            if part(&global, &SIGN_IN_KEYS) == keys {
                return Ok(None);
            }
            let mut data = without(global, &SIGN_IN_KEYS);
            data.extend(keys);
            Ok(Some(data))
        })
    }

    /// saves what `edit` makes of the account's config, and asks it again when someone else saved one meanwhile
    fn edit_config(
        &self,
        account: &str,
        lock: &Lock,
        edit: &dyn Fn() -> Result<Option<Obj>>,
    ) -> Result<()> {
        let path = self.config(account);
        for _ in 0..5 {
            let before = stamp(&path);
            let Some(data) = edit()? else {
                return Ok(());
            };
            if super::save_config(&path, data, before, Some(lock)) {
                return Ok(());
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        refuse(format!("cannot save {}", path.display()))
    }

    /// The login just made in the folder `fresh` replaces the one of the same Claude account in `keep`, or goes in there
    /// when it holds none; its other sign-ins and files stay, and `fresh` goes last: a run stopped halfway loses no login.
    /// What `keep` holds is read once: a login saved there since is not written over
    pub(super) fn renew_folder(&self, fresh: &str, keep: &str, lock: &Lock) -> Result<()> {
        let folder = self.at(keep);
        if sys::is_link(&folder) || !folder.is_dir() || !self.at(fresh).is_dir() {
            return refuse(format!(
                "{} is no folder of its own (a link, or gone): nothing was moved",
                folder.display()
            ));
        }
        let (_login, config) = self.claude_locks(keep)?;
        let new = self.login(fresh)?;
        let more = self.credentials(fresh)?;
        let signed = load_obj(self.config(fresh));
        let held = self.login(keep)?;
        let former = part(&load_obj(self.config(keep)), &SIGN_IN_KEYS);
        let late = || {
            Error::other(format!(
                "{} was signed in meanwhile: the new login stays in {}",
                self.name(keep),
                self.at(fresh).display()
            ))
        };
        let other = !self.same_login(fresh, keep);
        if other {
            if held.is_some() || key_of(&former).is_some() {
                return Err(late());
            }
            // both belong to the login the account had before
            remove_if_there(&self.note_path(keep))?;
            self.retry(fresh, keep)?;
        }
        // before the login: a folder that has one but no mark counts as signed out, and `tidy` offers it
        fs::write(folder.join(MARK), "")?;
        go_on(lock)?;
        // the config names the account, so it goes in before the login: a stop in between leaves no login under the
        // name of another one
        let mut keys = part(&signed, &SIGN_IN_KEYS);
        let mut kept = former.clone();
        if other {
            kept.shift_remove("oauthAccount");
        }
        add_missing(&mut keys, kept);
        self.edit_config(keep, &config, &|| {
            let old = load_obj(self.config(keep));
            if part(&old, &SIGN_IN_KEYS) != former || self.login(keep)? != held {
                return Err(late());
            }
            let mut data = if old.is_empty() {
                signed.clone()
            } else {
                without(old.clone(), &SIGN_IN_KEYS)
            };
            data.extend(keys.clone());
            Ok((data != old).then_some(data))
        })?;
        go_on(lock)?;
        match self.save_credential(keep, new.as_ref(), more, &|now| *now == held, lock) {
            Ok(true) => {}
            Err(e) if e.kind() == ErrorKind::Interrupted => return Err(e),
            refused => {
                // the config names the new login by now, and the one that is there is another
                told(self.edit_config(keep, &config, &|| {
                    let now = load_obj(self.config(keep));
                    let ours = part(&now, &SIGN_IN_KEYS) == keys;
                    let mut data = without(now, &SIGN_IN_KEYS);
                    data.extend(former.clone());
                    Ok(ours.then_some(data))
                }))?;
                refused?;
                return Err(late());
            }
        }
        if !self.emptied(fresh, keep, lock)? {
            return refuse(format!(
                "the new login stays in {}",
                self.at(fresh).display()
            ));
        }
        self.remove(fresh).map(|_| ())
    }

    /// the name follows its login; `clear`: a login with no name leaves none on <to>
    fn relabel(&self, from: &str, to: &str, clear: bool) -> Result<()> {
        let mut labels = self.labels();
        let old = labels.clone();
        let label = self.label(from);
        if label.is_none() && !clear {
            return Ok(());
        }
        labels.retain(|(k, _)| k != to);
        labels.extend(label.map(|l| (to.to_string(), l)));
        if labels == old {
            return Ok(());
        }
        let tmp = self.at(".names.json.tmp");
        write_labels(&tmp, &labels)?;
        fs::rename(tmp, self.names_path())
    }

    /// the time an automatic switch left <from>, which keeps its login from being picked again, counts for <to> now
    fn retry(&self, from: &str, to: &str) -> Result<()> {
        self.edit_tried(|tried| match tried.get(from).cloned() {
            Some(at) => {
                tried.insert(to.into(), at);
            }
            None => {
                tried.shift_remove(to);
            }
        })
    }

    pub fn edit_tried(&self, edit: impl FnOnce(&mut Obj)) -> Result<()> {
        let path = self.at(".auto.json");
        let mut auto = load_obj(&path);
        let Some(Value::Object(tried)) = auto.get_mut("tried") else {
            return Ok(());
        };
        let before = tried.clone();
        edit(tried);
        if *tried == before {
            return Ok(());
        }
        write_json(&path, &Value::Object(auto))
    }

    /// the folder of a login that moved away goes; what only it holds moves to the shared folder, and what differs
    /// there is kept aside
    fn drop_folder(&self, account: &str, lock: &Lock) -> Result<()> {
        let folder = self.at(account);
        let list = match fs::read_dir(&folder) {
            Err(e) if e.kind() == ErrorKind::NotFound => return Ok(()),
            other => other?,
        };
        for entry in list.filter_map(std::result::Result::ok) {
            let name = entry.file_name().to_string_lossy().into_owned();
            let path = entry.path();
            let own = KEEP_APART.iter().any(|n| name.starts_with(n)) || name.ends_with(".lock");
            if sys::is_link(&path) {
                sys::unlink_link(&path)?;
            } else if own && path.is_dir() {
                sys::remove_folder(&path)?;
            } else if own {
                fs::remove_file(&path)?;
            }
        }
        go_on(lock)?;
        if !sys::merge_into(&folder, &self.shared)? {
            self.set_aside(account)?;
        }
        Ok(())
    }

    /// `absorb` as a command, after someone signed the shared folder in directly
    pub fn absorb_signed_in(&self) -> Result<()> {
        self.outside()?;
        let lock = self.swap_lock()?;
        self.finish(&lock)?;
        self.absorb(true, &lock)
    }

    /// The folders that only repeat the shared login go, their other sign-ins and name kept. `signed_in`: the shared
    /// folder has just got this login, so the name it carried was the former one's.
    fn absorb(&self, signed_in: bool, lock: &Lock) -> Result<()> {
        let login = self.login_key("default");
        if login.is_empty() {
            return Ok(());
        }
        let mut twins: Vec<String> = self
            .ids()
            .into_iter()
            .skip(1)
            .filter(|a| self.login_key(a) == login && !sys::is_link(&self.at(a)))
            .filter(|a| self.repeats(a, "default"))
            .collect();
        if twins.is_empty() {
            return Ok(());
        }
        let users = self.users();
        let used = |a: &String| {
            users
                .iter()
                .any(|u| u.account.as_ref().is_none_or(|x| x == a))
        };
        twins.retain(|a| !used(a));
        go_on(lock)?;
        if signed_in || self.label("default").is_none() {
            if let Some(named) = twins.iter().find(|a| self.label(a).is_some()) {
                self.relabel(named, "default", false)?;
            }
        }
        for twin in twins {
            go_on(lock)?;
            let more = without(self.credentials(&twin)?, &LOGIN_KEYS);
            if !more.is_empty() {
                let _locks = self.shared_locks()?;
                let held = self.login("default")?;
                self.save_credential("default", None, more, &|now| *now == held, lock)?;
            }
            // the shared folder may have been signed in to another account since
            if self.emptied(&twin, "default", lock)? {
                self.remove(&twin)?;
            }
        }
        Ok(())
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use serde_json::json;
    use std::cell::{Cell, RefCell};
    use std::os::unix::fs::{symlink, MetadataExt, PermissionsExt};
    use std::rc::Rc;
    use std::sync::atomic::{AtomicU32, Ordering};

    type Act = Box<dyn FnOnce()>;
    thread_local!(static STEPS: RefCell<Option<(u32, Option<Act>)>> = const { RefCell::new(None) });

    pub fn tick() -> Result<()> {
        let Some((left, act)) = STEPS.take() else {
            return Ok(());
        };
        match (left, act) {
            (0, Some(act)) => act(),
            (0, None) => {
                STEPS.set(Some((0, None)));
                return Err(stopped("killed"));
            }
            (n, act) => STEPS.set(Some((n - 1, act))),
        }
        Ok(())
    }

    /// after this many steps `act` happens; with none the run stops where it is, which stands for a kill
    fn after<T>(steps: u32, act: Option<Act>, run: impl FnOnce() -> T) -> T {
        STEPS.set(Some((steps, act)));
        let out = run();
        STEPS.set(None);
        out
    }

    fn killed_after<T>(steps: u32, run: impl FnOnce() -> T) -> T {
        after(steps, None, run)
    }

    struct World {
        roots: Vec<PathBuf>,
        a: Accounts,
    }

    impl Drop for World {
        fn drop(&mut self) {
            for root in &self.roots {
                let _ = fs::remove_dir_all(root);
            }
        }
    }

    fn put(path: &Path, value: &Value) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, value.to_string()).unwrap();
    }

    fn credential(user: &str, token: &str) -> Value {
        json!({"claudeAiOauth": {"accessToken": token, "refreshToken": format!("r-{token}"),
            "accountUuid": user, "organizationUuid": format!("org-{user}")}})
    }

    fn sign_in(user: &str) -> Value {
        json!({"accountUuid": user, "organizationUuid": format!("org-{user}"),
            "emailAddress": format!("{user}@example.com")})
    }

    /// `old` in the shared folder, `new` in the account folder "work"
    fn world(state_base: &Path) -> World {
        static N: AtomicU32 = AtomicU32::new(0);
        let name = format!(
            "adt-swap-{}-{}",
            std::process::id(),
            N.fetch_add(1, Ordering::SeqCst)
        );
        let home = std::env::temp_dir().join(&name);
        let state_root = state_base.join(format!("{name}-s"));
        let state = state_root.join("accounts");
        let shared = home.join(".claude");
        fs::create_dir_all(shared.join("projects")).unwrap();
        let mcp = |mut login: Value, servers: Value| {
            login["mcpOAuth"] = servers;
            login
        };
        put(
            &shared.join(CREDENTIAL),
            &mcp(
                credential("old", "t-old"),
                json!({"both": "m-shared", "mine": "m-mine"}),
            ),
        );
        put(
            &home.join(".claude.json"),
            &json!({"theme": "dark", "oauthAccount": sign_in("old"), "projects": {"/x": {"n": 1}}}),
        );
        let work = state.join("work");
        put(
            &work.join(CREDENTIAL),
            &mcp(
                credential("new", "t-new"),
                json!({"both": "m-work", "theirs": "m-theirs"}),
            ),
        );
        put(
            &work.join(".claude.json"),
            &json!({"theme": "light", "oauthAccount": sign_in("new"), "customApiKeyResponses": {"approved": ["a"]}}),
        );
        fs::write(work.join(super::super::MARK), "").unwrap();
        symlink(shared.join("projects"), work.join("projects")).unwrap();
        put(
            &state.join(".names.json"),
            &json!({"default": "Old name", "work": "New name"}),
        );
        for (id, user) in [("default", "old"), ("work", "new")] {
            put(
                &state.join(format!(".quota/{id}.json")),
                &json!({"at": 1, "email": format!("{user}@example.com"), "uuid": user, "windows": []}),
            );
        }
        put(
            &state.join(".auto.json"),
            &json!({"enabled": true, "tried": {"default": 7.0}, "switches": []}),
        );
        fs::write(state.join(".default"), "work\n").unwrap();
        fs::write(state.join(".last"), "work\n").unwrap();
        World {
            a: Accounts {
                state: state.display().to_string(),
                shared_global: home.join(".claude.json").display().to_string(),
                shared,
            },
            roots: vec![home, state_root],
        }
    }

    impl World {
        /// every credential file that holds this access token
        fn holders(&self, token: &str) -> Vec<String> {
            self.a
                .ids()
                .into_iter()
                .filter(|id| {
                    load_obj(self.a.credential_file(id))
                        .get("claudeAiOauth")
                        .is_some_and(|o| o["accessToken"] == token)
                })
                .collect()
        }

        /// a folder where the Claude account of "work" has just signed in
        fn fresh(&self, id: &str, token: &str, servers: Value) {
            let mut login = credential("new", token);
            login["mcpOAuth"] = servers;
            put(&self.a.credential_file(id), &login);
            let mut account = sign_in("new");
            account["displayName"] = json!(token);
            put(
                &self.a.config(id),
                &json!({"theme": "new", "oauthAccount": account}),
            );
            fs::write(self.a.at(id).join(MARK), "").unwrap();
        }

        fn global(&self) -> Obj {
            load_obj(&self.a.shared_global)
        }

        fn servers(&self, id: &str) -> Value {
            let data = load_obj(self.a.credential_file(id));
            data.get("mcpOAuth").cloned().unwrap_or_default()
        }

        /// the account folders whose config holds this API key
        fn key_holders(&self, key: &str) -> Vec<String> {
            let mut ids = self.a.ids();
            ids.retain(|id| self.a.api_key(id).as_deref() == Some(key));
            ids
        }

        /// signs the shared folder in with an API key, which only its config holds
        fn sign_in_with_key(&self, key: &str) {
            let mut global = self.global();
            global.insert("primaryApiKey".into(), json!(key));
            global.insert("oauthAccount".into(), sign_in("third"));
            put(Path::new(&self.a.shared_global), &Value::Object(global));
        }

        fn residue(&self) -> Vec<String> {
            let mut found = Vec::new();
            let mut dirs: Vec<PathBuf> = self.roots.clone();
            while let Some(dir) = dirs.pop() {
                for e in fs::read_dir(dir).unwrap().map(|e| e.unwrap()) {
                    let name = e.file_name().to_string_lossy().into_owned();
                    if [".team", ".lock", ".swap.json"]
                        .iter()
                        .any(|x| name.ends_with(x))
                        || name.contains(".team-") && name != super::super::MARK
                        || name.starts_with(".left")
                    {
                        found.push(name);
                    }
                    if e.file_type().unwrap().is_dir() {
                        dirs.push(e.path());
                    }
                }
            }
            found
        }

        fn rerun(&self) {
            self.a.recover().unwrap();
            if self.a.ids().contains(&"work".to_string()) {
                self.a.adopt("work").unwrap();
            }
        }
    }

    fn moved(w: &World, at: &str) {
        assert_eq!(w.holders("t-new"), ["default"], "{at}");
        assert_eq!(w.holders("t-old"), ["old"], "{at}");
        assert_eq!(w.a.ids(), ["default", "old"], "{at}");
        assert_eq!(
            w.servers("default"),
            json!({"both": "m-shared", "mine": "m-mine", "theirs": "m-theirs"}),
            "{at}"
        );
        assert_eq!(w.servers("old"), Value::Null, "{at}");
        let global = w.global();
        assert_eq!(global["oauthAccount"], sign_in("new"), "{at}");
        assert_eq!(global["customApiKeyResponses"], json!({"approved": ["a"]}));
        assert_eq!(global["theme"], "dark", "{at}");
        assert_eq!(global["projects"], json!({"/x": {"n": 1}}), "{at}");
        let own = load_obj(w.a.config("old"));
        assert_eq!(own["oauthAccount"], sign_in("old"), "{at}");
        assert_eq!(own.get("customApiKeyResponses"), None, "{at}");
        assert!(w.a.signed_in("old"), "{at}");
        assert_eq!(
            w.a.labels()
                .into_iter()
                .collect::<std::collections::BTreeMap<_, _>>(),
            [("default", "New name"), ("old", "Old name")]
                .map(|(k, v)| (k.to_string(), v.to_string()))
                .into(),
            "{at}"
        );
        assert_eq!(w.a.note("default")["uuid"], "new", "{at}");
        assert_eq!(w.a.note("old")["uuid"], "old", "{at}");
        assert!(w.a.note("work").is_empty(), "{at}");
        assert_eq!(
            load_obj(w.a.at(".auto.json"))["tried"],
            json!({"old": 7.0}),
            "{at}"
        );
        assert_eq!(
            (w.a.default(), w.a.last()),
            ("default".into(), "default".into())
        );
        assert!(!w.a.at(".default").exists(), "{at}");
        assert!(w.a.shared.join("projects").is_dir(), "{at}");
        assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
        for id in ["default", "old"] {
            let mode = fs::metadata(w.a.credential_file(id)).unwrap().mode();
            assert_eq!(mode & 0o777, 0o600, "{at} {id}");
        }
        assert_eq!(fs::metadata(w.a.at("old")).unwrap().mode() & 0o777, 0o700);
        assert_eq!(
            fs::metadata(w.a.config("old")).unwrap().mode() & 0o777,
            0o600
        );
    }

    /// kill the change after every step it takes, check that no login is lost or offered for deletion, run it again
    fn killed_everywhere(
        make: &dyn Fn() -> World,
        safe: &dyn Fn(&World, &str),
        done: &dyn Fn(&World, &str),
    ) -> u32 {
        for steps in 0.. {
            let w = make();
            let at = format!("killed after {steps} steps");
            match killed_after(steps, || w.a.adopt("work")) {
                Ok(_) => {
                    done(&w, "never killed");
                    return steps;
                }
                Err(e) => assert_eq!(e.kind(), ErrorKind::Interrupted, "{at}: {e}"),
            }
            safe(&w, &at);
            for (id, _) in w.a.extras() {
                assert!(
                    !w.a.in_file(&id)
                        || w.a.unfinished().contains(&id)
                        || w.a.repeats(&id, "default"),
                    "{at}: tidy would delete {id}"
                );
            }
            w.rerun();
            done(&w, &at);
        }
        unreachable!()
    }

    fn nothing_lost(w: &World, at: &str) {
        for token in ["t-old", "t-new"] {
            assert!(!w.holders(token).is_empty(), "{at} {token}");
        }
        assert_eq!(w.servers("default")["mine"], "m-mine", "{at}");
        let ids = ["default", "work"];
        assert!(
            ids.iter().any(|id| w.servers(id)["theirs"] == "m-theirs"),
            "{at}"
        );
    }

    /// as before the change
    fn untouched(w: &World, at: &str) {
        assert_eq!(w.holders("t-old"), ["default"], "{at}");
        assert_eq!(w.holders("t-new"), ["work"], "{at}");
        assert_eq!(w.a.ids(), ["default", "work"], "{at}");
        assert_eq!(w.global()["oauthAccount"], sign_in("old"), "{at}");
        assert_eq!(
            (w.a.name("default"), w.a.name("work")),
            ("Old name".into(), "New name".into()),
            "{at}"
        );
        assert_eq!(w.a.default(), "work", "{at}");
        assert!(w.a.note("old").is_empty(), "{at}");
        assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
    }

    #[test]
    fn a_kill_at_any_step_loses_no_login() {
        let steps = killed_everywhere(&|| world(&std::env::temp_dir()), &nothing_lost, &moved);
        assert!(steps >= 15, "{steps}");
    }

    #[test]
    fn a_kill_while_a_change_is_finished_or_undone_loses_no_login() {
        let (mut undone, mut finished) = (0, 0);
        for first in 0.. {
            for second in 0.. {
                let w = world(&std::env::temp_dir());
                if killed_after(first, || w.a.adopt("work")).is_ok() {
                    assert!(undone > 5 && finished > 5, "{undone} {finished}");
                    return;
                }
                let at = format!("killed after {first} steps, then after {second}");
                let went_on = killed_after(second, || w.a.recover());
                nothing_lost(&w, &at);
                if went_on.is_ok() {
                    break;
                }
                // whether the picked login had moved decides, and one more run ends it
                if w.a.recover().unwrap() || w.holders("t-new") == ["default"] {
                    finished += 1;
                    moved(&w, &at);
                } else {
                    undone += 1;
                    untouched(&w, &at);
                }
            }
        }
    }

    #[test]
    fn a_kill_loses_nothing_across_file_systems() {
        let other = Path::new("/dev/shm");
        let device = |p: &Path| fs::metadata(p).map(|m| m.dev()).ok();
        if device(other).is_none() || device(other) == device(&std::env::temp_dir()) {
            eprintln!("not run: /dev/shm is no second file system here");
            return;
        }
        killed_everywhere(&|| world(other), &nothing_lost, &moved);
    }

    #[test]
    fn a_kill_loses_no_api_key_and_keeps_other_sign_ins() {
        let make = || {
            let w = world(&std::env::temp_dir());
            // an API key is the shared login; the credential file holds only an MCP server's sign-in
            put(
                &w.a.credential_file("default"),
                &json!({"mcpOAuth": {"server": {"accessToken": "t-mcp"}}}),
            );
            let mut global = w.global();
            global.insert("primaryApiKey".into(), json!("k-old"));
            put(Path::new(&w.a.shared_global), &Value::Object(global));
            w
        };
        let key_at = |w: &World| w.key_holders("k-old");
        killed_everywhere(
            &make,
            &|w, at| {
                assert!(!key_at(w).is_empty(), "{at}");
                assert!(!w.holders("t-new").is_empty(), "{at}");
            },
            &|w, at| {
                assert_eq!(key_at(w), ["old"], "{at}");
                assert!(w.a.signed_in("old") && !w.a.in_file("old"), "{at}");
                assert_eq!(w.holders("t-new"), ["default"], "{at}");
                let kept = load_obj(w.a.credential_file("default"));
                assert_eq!(kept["mcpOAuth"]["server"]["accessToken"], "t-mcp", "{at}");
                let mode = fs::metadata(w.a.credential_file("default")).unwrap().mode();
                assert_eq!(mode & 0o777, 0o600, "{at}");
                assert_eq!(w.global().get("primaryApiKey"), None, "{at}");
                assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
            },
        );
    }

    #[test]
    fn signing_in_again_replaces_the_shared_login() {
        let make = || {
            let w = world(&std::env::temp_dir());
            put(&w.a.credential_file("work"), &credential("old", "t-again"));
            let config = json!({"oauthAccount": sign_in("old")});
            put(&w.a.config("work"), &config);
            // another folder that already repeated the shared login goes with the change
            put(&w.a.credential_file("copy"), &credential("old", "t-copy"));
            put(&w.a.config("copy"), &config);
            fs::write(w.a.at("copy").join(super::super::MARK), "").unwrap();
            put(&w.a.at(".names.json"), &json!({"default": "Old name"}));
            fs::write(w.a.at(".default"), "other\n").unwrap();
            let mut global = w.global();
            global.insert("primaryApiKey".into(), json!("k-mine"));
            global.insert("customApiKeyResponses".into(), json!({"approved": ["b"]}));
            put(Path::new(&w.a.shared_global), &Value::Object(global));
            w
        };
        killed_everywhere(
            &make,
            &|w, at| {
                assert!(!w.holders("t-again").is_empty(), "{at}");
                assert_eq!(w.servers("default")["mine"], "m-mine", "{at}");
            },
            &|w, at| {
                assert_eq!(w.holders("t-again"), ["default"], "{at}");
                assert_eq!(w.a.ids(), ["default"], "{at}");
                assert_eq!(w.a.name("default"), "Old name", "{at}");
                assert_eq!(
                    w.servers("default"),
                    json!({"both": "m-shared", "mine": "m-mine"}),
                    "{at}"
                );
                let global = w.global();
                assert_eq!(global["theme"], "dark", "{at}");
                assert_eq!(global["primaryApiKey"], "k-mine", "{at}");
                assert_eq!(global["customApiKeyResponses"], json!({"approved": ["b"]}));
                assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
            },
        );
    }

    #[test]
    fn a_login_made_meanwhile_is_not_overwritten() {
        let mut hit = (0, 0);
        for steps in 0..40 {
            let w = world(&std::env::temp_dir());
            if killed_after(steps, || w.a.adopt("work")).is_ok() {
                break;
            }
            // before its copy is made the old login is the user's to replace
            if !w.holders("t-old").contains(&"old".to_string()) {
                continue;
            }
            let x_moved = !w.holders("t-new").contains(&"work".to_string());
            put(
                &w.a.credential_file("default"),
                &credential("third", "t-third"),
            );
            let mut global = w.global();
            global.insert("oauthAccount".into(), sign_in("third"));
            put(Path::new(&w.a.shared_global), &Value::Object(global));
            assert!(!w.a.recover().unwrap() || x_moved, "after {steps}");
            assert_eq!(w.holders("t-third"), ["default"], "after {steps}");
            assert_eq!(w.holders("t-old"), ["old"], "after {steps}");
            assert!(w.a.unfinished().is_empty());
            assert_eq!(w.residue(), Vec::<String>::new(), "after {steps}");
            if x_moved {
                hit.1 += 1;
            } else {
                hit.0 += 1;
                assert_eq!(w.holders("t-new"), ["work"], "after {steps}");
                assert_eq!(w.global()["oauthAccount"], sign_in("third"));
                // picked again: three logins, three places
                w.a.adopt("work").unwrap();
                assert_eq!(w.holders("t-new"), ["default"]);
                assert_eq!(w.holders("t-third"), ["third"]);
                assert_eq!(w.holders("t-old"), ["old"]);
            }
        }
        assert!(hit.0 > 0 && hit.1 > 0, "{hit:?}");
    }

    #[test]
    fn a_login_made_during_the_change_is_told() {
        let mut told = 0;
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            let file = w.a.credential_file("default");
            let signed = Rc::new(Cell::new(false));
            let seen = signed.clone();
            let sign_in = move || {
                put(&file, &credential("third", "t-third"));
                seen.set(true);
            };
            let result = after(steps, Some(Box::new(sign_in)), || w.a.adopt("work"));
            if !signed.get() {
                assert!(steps >= 10, "{steps}");
                break;
            }
            assert_eq!(w.holders("t-third").len(), 1, "after {steps}");
            assert!(w.a.unfinished().is_empty(), "after {steps}");
            if let Err(e) = result {
                told += 1;
                assert!(e.to_string().contains("Run the command again"), "{e}");
                assert_eq!(w.holders("t-new"), ["work"], "after {steps}");
                assert_eq!(w.holders("t-old"), ["old"], "after {steps}");
            } else {
                assert_ne!(w.holders("t-new"), ["work"], "after {steps}");
            }
            assert_eq!(w.residue(), Vec::<String>::new(), "after {steps}");
        }
        assert!(told > 0);
    }

    #[test]
    fn a_login_made_during_a_renewal_or_into_an_empty_folder_is_kept() {
        for renew in [true, false] {
            for steps in 0.. {
                let w = world(&std::env::temp_dir());
                if renew {
                    put(&w.a.credential_file("work"), &credential("old", "t-again"));
                    put(
                        &w.a.config("work"),
                        &json!({"oauthAccount": sign_in("old")}),
                    );
                } else {
                    fs::remove_file(w.a.credential_file("default")).unwrap();
                }
                let signed = Rc::new(Cell::new(false));
                let (seen, file) = (signed.clone(), w.a.credential_file("default"));
                let act = move || {
                    put(&file, &credential("third", "t-third"));
                    seen.set(true);
                };
                let _ = after(steps, Some(Box::new(act)), || w.a.adopt("work"));
                if !signed.get() {
                    assert!(steps >= 10, "{steps}");
                    break;
                }
                assert_eq!(w.holders("t-third"), ["default"], "after {steps} {renew}");
            }
        }
    }

    #[test]
    fn the_picked_login_signed_in_by_hand_after_a_kill_keeps_the_former_one() {
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            if killed_after(steps, || w.a.adopt("work")).is_ok() {
                break;
            }
            if !w.holders("t-old").contains(&"old".to_string()) {
                continue;
            }
            put(
                &w.a.credential_file("default"),
                &credential("new", "t-hand"),
            );
            w.a.recover().unwrap();
            assert_eq!(w.holders("t-old"), ["old"], "after {steps}");
            assert!(!w.holders("t-new").is_empty() || !w.holders("t-hand").is_empty());
        }
    }

    #[test]
    fn a_failed_move_is_undone() {
        // the picked folder cannot be written: its credential file cannot leave it
        let w = world(&std::env::temp_dir());
        let work = w.a.at("work");
        fs::set_permissions(&work, fs::Permissions::from_mode(0o500)).unwrap();
        let names = load_obj(w.a.at(".names.json"));
        let error = w.a.adopt("work").unwrap_err();
        fs::set_permissions(&work, fs::Permissions::from_mode(0o700)).unwrap();
        assert_ne!(error.kind(), ErrorKind::Interrupted);
        assert_eq!(w.holders("t-old"), ["default"], "{error}");
        assert_eq!(w.holders("t-new"), ["work"]);
        assert_eq!(w.a.ids(), ["default", "work"]);
        assert_eq!(w.global()["oauthAccount"], sign_in("old"));
        assert_eq!(names, load_obj(w.a.at(".names.json")));
        assert_eq!(w.residue(), Vec::<String>::new());
        // the config is locked by another process for longer than the wait
        let lock = PathBuf::from(format!("{}.lock", w.a.shared_global));
        fs::create_dir(&lock).unwrap();
        let error = w.a.adopt("work").unwrap_err().to_string();
        assert!(error.contains("try again"), "{error}");
        assert_eq!(w.holders("t-old"), ["default"]);
        assert_eq!(w.a.ids(), ["default", "work"]);
        fs::remove_dir(&lock).unwrap();
        w.a.adopt("work").unwrap();
        moved(&w, "after both failures");
    }

    #[test]
    fn the_newer_of_two_copies_stays() {
        // stopped between the copy and the end of the move, then the shared copy was renewed
        let w = world(&std::env::temp_dir());
        for steps in 0..40 {
            let _ = killed_after(steps, || w.a.adopt("work"));
            if w.a.journal().is_some_and(|s| s.phase == Phase::Take) {
                break;
            }
        }
        let mut renewed = credential("new", "t-renewed");
        renewed["claudeAiOauth"]["expiresAt"] = json!(2);
        put(&w.a.credential_file("default"), &renewed);
        assert!(w.a.recover().unwrap());
        assert_eq!(w.holders("t-renewed"), ["default"]);
        assert_eq!(w.a.ids(), ["default", "old"]);
    }

    #[test]
    fn what_only_the_old_folder_holds_is_kept() {
        let w = world(&std::env::temp_dir());
        fs::write(w.a.at("work").join("notes.txt"), "only here").unwrap();
        fs::write(w.a.at("work").join("history.jsonl"), "theirs").unwrap();
        fs::write(w.a.shared.join("history.jsonl"), "ours").unwrap();
        w.a.adopt("work").unwrap();
        let read = |p: PathBuf| fs::read_to_string(p).unwrap_or_default();
        assert_eq!(read(w.a.shared.join("notes.txt")), "only here");
        assert_eq!(read(w.a.shared.join("history.jsonl")), "ours");
        assert!(!w.a.at("work").exists());
        let aside = fs::read_dir(&w.a.state)
            .unwrap()
            .map(|e| e.unwrap().path())
            .find(|p| {
                p.file_name()
                    .unwrap()
                    .to_string_lossy()
                    .starts_with(".left-work")
            })
            .unwrap();
        assert_eq!(read(aside.join("history.jsonl")), "theirs");
        assert_eq!(fs::read_dir(aside).unwrap().count(), 1);
    }

    #[test]
    fn an_api_key_signed_in_after_a_kill_is_kept() {
        for out_of_file in [true, false] {
            for steps in 0.. {
                let w = world(&std::env::temp_dir());
                if killed_after(steps, || w.a.adopt("work")).is_ok() {
                    assert!(steps >= 15, "{steps}");
                    break;
                }
                let at = format!("after {steps}, {out_of_file}");
                w.sign_in_with_key("k-third");
                if out_of_file {
                    // the sign-in took the Claude login out of the file; the user had it only there before the copy
                    let data = without(w.a.credentials("default").unwrap(), &LOGIN_KEYS);
                    put(&w.a.credential_file("default"), &Value::Object(data));
                } else {
                    nothing_lost(&w, &at);
                }
                w.a.recover().unwrap();
                assert_eq!(w.key_holders("k-third"), ["default"], "{at}");
                assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
                if !out_of_file {
                    nothing_lost(&w, &at);
                }
                if w.a.ids().contains(&"work".to_string()) {
                    w.a.adopt("work").unwrap();
                    assert_eq!(w.key_holders("k-third").len(), 1, "{at}");
                    assert_ne!(w.key_holders("k-third"), ["default"], "{at}");
                    assert_eq!(w.holders("t-new"), ["default"], "{at}");
                }
            }
        }
    }

    #[test]
    fn an_api_key_signed_in_during_the_change_is_kept() {
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            let (path, signed) = (w.a.shared_global.clone(), Rc::new(Cell::new(false)));
            let seen = signed.clone();
            let act = move || {
                let mut global = load_obj(&path);
                global.insert("primaryApiKey".into(), json!("k-third"));
                put(Path::new(&path), &Value::Object(global));
                seen.set(true);
            };
            let _ = after(steps, Some(Box::new(act)), || w.a.adopt("work"));
            if !signed.get() {
                assert!(steps >= 15, "{steps}");
                break;
            }
            assert!(!w.key_holders("k-third").is_empty(), "after {steps}");
            nothing_lost(&w, &format!("after {steps}"));
            assert!(w.a.unfinished().is_empty(), "after {steps}");
        }
    }

    #[test]
    fn a_server_sign_in_saved_during_the_change_is_kept() {
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            let (path, signed) = (w.a.credential_file("default"), Rc::new(Cell::new(false)));
            let seen = signed.clone();
            let act = move || {
                let mut data = load_obj(&path);
                data["mcpOAuth"]["late"] = json!("m-late");
                put(&path, &Value::Object(data));
                seen.set(true);
            };
            let result = after(steps, Some(Box::new(act)), || w.a.adopt("work"));
            if !signed.get() {
                assert!(steps >= 15, "{steps}");
                break;
            }
            result.unwrap();
            assert_eq!(w.servers("default")["late"], "m-late", "after {steps}");
        }
    }

    #[test]
    fn a_folder_of_the_shared_login_keeps_its_own_sign_ins() {
        let make = || {
            let w = world(&std::env::temp_dir());
            let mut copy = credential("old", "t-copy");
            copy["mcpOAuth"] = json!({"own": "m-own"});
            put(&w.a.credential_file("copy"), &copy);
            put(
                &w.a.config("copy"),
                &json!({"oauthAccount": sign_in("old"), "customApiKeyResponses": {"approved": ["c"]}}),
            );
            fs::write(w.a.at("copy").join(MARK), "").unwrap();
            w
        };
        let w = make();
        assert_eq!(w.a.adopt("work").unwrap(), "copy");
        assert_eq!(w.holders("t-old"), ["copy"]);
        assert_eq!(w.servers("copy"), json!({"own": "m-own"}));
        assert_eq!(
            load_obj(w.a.config("copy"))["customApiKeyResponses"],
            json!({"approved": ["c"]})
        );
        // with an API key of its own it is not written over
        let w = make();
        put(
            &w.a.config("copy"),
            &json!({"oauthAccount": sign_in("old"), "primaryApiKey": "k-copy"}),
        );
        let mut global = w.global();
        global.insert("primaryApiKey".into(), json!("k-old"));
        put(Path::new(&w.a.shared_global), &Value::Object(global));
        assert_eq!(w.a.adopt("work").unwrap(), "old");
        assert_eq!(w.key_holders("k-copy"), ["copy"]);
        assert_eq!(w.key_holders("k-old"), ["old"]);
        // undone, the login is in one place again
        for steps in 0.. {
            let w = make();
            if killed_after(steps, || w.a.adopt("work")).is_ok() {
                break;
            }
            if !w.a.recover().unwrap() && w.holders("t-new") == ["work"] {
                assert_eq!(w.holders("t-old"), ["default"], "after {steps}");
                assert_eq!(w.servers("copy"), json!({"own": "m-own"}));
            }
            w.rerun();
            assert_eq!(w.holders("t-old").len(), 1, "after {steps}");
            assert_eq!(w.holders("t-new"), ["default"], "after {steps}");
        }
    }

    /// "work" holds a login of its own, "account-3" a new one of the same Claude account
    fn signed_in_again() -> World {
        let w = world(&std::env::temp_dir());
        fs::write(w.a.at("work").join("notes.txt"), "only here").unwrap();
        w.fresh(
            "account-3",
            "t-again",
            json!({"both": "m-fresh", "late": "m-late"}),
        );
        w
    }

    #[test]
    fn a_new_sign_in_keeps_what_its_folder_held() {
        for signed_out in [false, true] {
            for steps in 0.. {
                let w = signed_in_again();
                if signed_out {
                    fs::remove_file(w.a.credential_file("work")).unwrap();
                    fs::remove_file(w.a.names_path()).unwrap();
                }
                let own = |w: &World, at: &str| {
                    let notes = fs::read_to_string(w.a.at("work").join("notes.txt"));
                    assert_eq!(notes.unwrap(), "only here", "{at}");
                    assert!(w.a.shared.join("projects").is_dir(), "{at}");
                    let config = load_obj(w.a.config("work"));
                    assert_eq!(config["theme"], "light", "{at}");
                    assert_eq!(config["customApiKeyResponses"], json!({"approved": ["a"]}));
                    if !signed_out {
                        assert_eq!(w.servers("work")["both"], "m-work", "{at}");
                        assert_eq!(w.servers("work")["theirs"], "m-theirs", "{at}");
                    }
                };
                let whole = |w: &World, token: &str, at: &str| {
                    own(w, at);
                    assert_eq!(w.holders(token), ["work"], "{at}");
                    assert_eq!(w.servers("work")["late"], "m-late", "{at}");
                    let config = load_obj(w.a.config("work"));
                    assert_eq!(config["oauthAccount"]["displayName"], token, "{at}");
                    if !signed_out {
                        assert_eq!(w.a.name("work"), "New name", "{at}");
                    }
                    assert_eq!(w.a.ids(), ["default", "work"], "{at}");
                    assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
                };
                let at = format!("killed after {steps} steps, {signed_out}");
                if let Ok(id) = killed_after(steps, || w.a.settle("account-3", None)) {
                    assert!(id == "work" && steps >= 4, "{id} {steps}");
                    whole(&w, "t-again", "never killed");
                    let mode = fs::metadata(w.a.credential_file("work")).unwrap().mode();
                    assert_eq!(mode & 0o777, 0o600);
                    break;
                }
                own(&w, &at);
                assert!(!w.holders("t-again").is_empty(), "{at}");
                // the user signs in once more, then tidies what the stopped run left
                w.fresh("account-4", "t-last", json!({"late": "m-late"}));
                assert_eq!(w.a.settle("account-4", None).unwrap(), "work", "{at}");
                for (id, _) in w.a.extras() {
                    assert_eq!(id, "account-3", "{at}");
                    w.a.remove(&id).unwrap();
                }
                whole(&w, "t-last", &at);
            }
        }
    }

    #[test]
    fn a_login_of_no_folder_goes_into_the_named_signed_out_account() {
        let sign_in_as = |w: &World, id: &str, user: &str, token: &str| {
            put(&w.a.credential_file(id), &credential(user, token));
            put(&w.a.config(id), &json!({"oauthAccount": sign_in(user)}));
            fs::write(w.a.at(id).join(MARK), "").unwrap();
        };
        let signed_out = || {
            let w = world(&std::env::temp_dir());
            put(
                &w.a.credential_file("work"),
                &json!({"mcpOAuth": {"theirs": "m-theirs"}}),
            );
            put(
                &w.a.at(".auto.json"),
                &json!({"enabled": true, "tried": {"work": 7.0}, "switches": []}),
            );
            w
        };
        let own = |w: &World, at: &str| {
            assert_eq!(w.a.name("work"), "New name", "{at}");
            let default = fs::read_to_string(w.a.at(".default")).unwrap();
            assert_eq!(default, "work\n", "{at}");
            assert_eq!(w.servers("work")["theirs"], "m-theirs", "{at}");
            assert_eq!(load_obj(w.a.config("work"))["theme"], "light", "{at}");
        };
        for steps in 0.. {
            let w = signed_out();
            sign_in_as(&w, "account-3", "tom", "t-tom");
            let at = format!("killed after {steps} steps");
            let done = killed_after(steps, || w.a.settle("account-3", Some("work")));
            own(&w, &at);
            let holders = w.holders("t-tom");
            assert!(!holders.is_empty(), "{at}");
            let whole = |w: &World| {
                assert_eq!(w.a.default(), "work", "{at}");
                assert_eq!(w.a.email("work"), "tom@example.com", "{at}");
                assert_eq!(w.a.recorded("work")["accountUuid"], "tom", "{at}");
                assert!(!w.a.note_path("work").exists(), "{at}");
                let auto = load_obj(w.a.at(".auto.json"));
                assert_eq!(auto["tried"], json!({}), "{at}");
            };
            if holders.contains(&"work".to_string()) {
                whole(&w);
            }
            if let Ok(id) = done {
                assert!(id == "work" && steps >= 4, "{id} {steps}");
                assert_eq!(w.a.ids(), ["default", "work"]);
                assert_eq!(w.residue(), Vec::<String>::new());
                break;
            }
            sign_in_as(&w, "account-4", "tom", "t-last");
            assert_eq!(w.a.settle("account-4", Some("work")).unwrap(), "work");
            for (id, _) in w.a.extras() {
                assert_eq!(id, "account-3", "{at}");
                w.a.remove(&id).unwrap();
            }
            own(&w, &at);
            whole(&w);
            assert_eq!(w.holders("t-last"), ["work"], "{at}");
            assert_eq!(w.a.ids(), ["default", "work"], "{at}");
            assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
        }
        // the account of the shared login or of another folder leaves the named one alone, and so does a named one
        // that holds a login
        let state = |w: &World| {
            let files = [w.a.credential_file("work"), w.a.config("work")];
            files.map(|f| fs::read(f).unwrap())
        };
        for (user, settled) in [("old", "default"), ("cid", "cee"), ("tom", "tom")] {
            let w = signed_out();
            sign_in_as(&w, "cee", "cid", "t-cid");
            if user == "tom" {
                put(&w.a.credential_file("work"), &credential("new", "t-new"));
            }
            sign_in_as(&w, "account-3", user, "t-again");
            let before = state(&w);
            assert_eq!(w.a.settle("account-3", Some("work")).unwrap(), settled);
            assert_eq!(state(&w), before, "{user}");
            assert_eq!(w.a.name("work"), "New name");
        }
        for wrong in ["", "gone", "../work", "default", "account-3"] {
            let w = signed_out();
            sign_in_as(&w, "account-3", "tom", "t-tom");
            let error = w.a.settle("account-3", Some(wrong)).unwrap_err();
            assert!(error.to_string().contains("no account"), "{error}");
            assert_eq!(w.holders("t-tom"), ["account-3"]);
        }
        // without the argument the login gets a folder of its own
        let w = signed_out();
        sign_in_as(&w, "account-3", "tom", "t-tom");
        assert_eq!(w.a.settle("account-3", None).unwrap(), "tom");
        assert_eq!(w.holders("t-tom"), ["tom"]);
    }

    #[test]
    fn tidy_offers_what_a_stopped_deletion_left() {
        let w = signed_in_again();
        let fresh = w.a.at("account-3");
        // the order of a folder's entries is random: with ten that cannot go, one comes before the mark
        let stuck: Vec<PathBuf> = (0..10).map(|n| fresh.join(format!("stuck{n}"))).collect();
        for dir in &stuck {
            put(&dir.join("file"), &json!(1));
            fs::set_permissions(dir, fs::Permissions::from_mode(0o500)).unwrap();
        }
        let failed = w.a.settle("account-3", None).is_err();
        for dir in stuck.iter().filter(|d| d.exists()) {
            fs::set_permissions(dir, fs::Permissions::from_mode(0o700)).unwrap();
        }
        assert!(failed);
        assert!(w.holders("t-again").contains(&"work".to_string()));
        let _ = fs::remove_file(w.a.config("account-3"));
        assert_eq!(w.a.extras().len(), 1);
        assert_eq!(w.a.extras()[0].0, "account-3");
    }

    #[test]
    fn a_new_sign_in_writes_through_no_link() {
        let w = signed_in_again();
        let real = w.roots[0].join("elsewhere.json");
        fs::rename(w.a.credential_file("work"), &real).unwrap();
        symlink(&real, w.a.credential_file("work")).unwrap();
        let before = fs::read(&real).unwrap();
        let error = w.a.settle("account-3", None).unwrap_err().to_string();
        assert!(error.contains("is a link"), "{error}");
        assert_eq!(fs::read(&real).unwrap(), before);
        assert_eq!(w.holders("t-again"), ["account-3"]);
        // the lock beside a folder is no account
        fs::create_dir(w.a.at("work.lock")).unwrap();
        assert_eq!(w.a.ids(), ["default", "account-3", "work"]);
    }

    #[test]
    fn a_login_of_an_unknown_organization_is_no_renewal() {
        let w = world(&std::env::temp_dir());
        let token = |t: &str| json!({"claudeAiOauth": {"accessToken": t}});
        let person = json!({"accountUuid": "old", "emailAddress": "old@example.com"});
        put(&w.a.credential_file("default"), &token("t-old"));
        put(
            Path::new(&w.a.shared_global),
            &json!({"theme": "dark", "oauthAccount": person}),
        );
        put(&w.a.credential_file("work"), &token("t-new"));
        put(
            &w.a.config("work"),
            &json!({"oauthAccount": sign_in("old")}),
        );
        let _ = fs::remove_dir_all(w.a.at(".quota"));
        assert_eq!(w.a.settle("work", None).unwrap(), "default");
        let parked = w.a.adopt("work").unwrap();
        assert_eq!(w.holders("t-new"), ["default"]);
        assert_eq!(w.holders("t-old"), [parked.clone()]);
        assert!(w.a.extras().is_empty() && w.a.shared_twins().is_empty());
    }

    #[test]
    fn a_taken_over_lock_stops_the_run() {
        let other = json!({"picked": "x", "parked": "y", "phase": "park"});
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            let state = w.a.at("");
            let (put_other, taken) = (other.clone(), Rc::new(Cell::new(false)));
            let seen = taken.clone();
            let act = move || {
                let lock = state.join(".swap.lock");
                fs::remove_dir(&lock).unwrap();
                std::thread::sleep(std::time::Duration::from_millis(5));
                fs::create_dir(&lock).unwrap();
                put(&state.join(JOURNAL), &put_other);
                seen.set(true);
            };
            let result = after(steps, Some(Box::new(act)), || w.a.adopt("work"));
            if !taken.get() {
                assert!(steps >= 15, "{steps}");
                break;
            }
            assert_eq!(result.unwrap_err().kind(), ErrorKind::Interrupted);
            let journal = Value::Object(load_obj(w.a.at(JOURNAL)));
            assert_eq!(journal, other, "after {steps}");
            nothing_lost(&w, &format!("after {steps}"));
        }
    }

    #[test]
    fn a_clean_up_that_keeps_failing_ends_the_change() {
        let w = world(&std::env::temp_dir());
        // a folder that cannot be written neither moves nor goes
        let stuck = w.a.at("work").join("stuck");
        put(&stuck.join("file"), &json!(1));
        fs::set_permissions(&stuck, fs::Permissions::from_mode(0o500)).unwrap();
        assert_eq!(w.a.adopt("work").unwrap(), "old");
        assert!(w.a.unfinished().is_empty());
        assert_eq!(w.a.ids(), ["default", "old"]);
        assert_eq!(w.holders("t-new"), ["default"]);
        assert_eq!(w.a.hold("default", 1).unwrap(), "default");
        assert!(w.a.label("work").is_none());
        for dir in fs::read_dir(&w.a.state).unwrap().map(|e| e.unwrap()) {
            let stuck = dir.path().join("stuck");
            if stuck.exists() {
                assert!(!dir.path().join(CREDENTIAL).exists());
                fs::set_permissions(&stuck, fs::Permissions::from_mode(0o700)).unwrap();
            }
        }
        let _ = fs::set_permissions(w.a.shared.join("stuck"), fs::Permissions::from_mode(0o700));
    }

    #[test]
    fn an_account_that_may_be_in_two_places_is_not_started() {
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            if killed_after(steps, || w.a.adopt("work")).is_ok() {
                break;
            }
            if !w
                .a
                .journal()
                .is_some_and(|s| s.phase != Phase::Clean && w.a.placed(&s))
            {
                continue;
            }
            put(&w.a.credential_file("other"), &credential("other", "t-x"));
            // the config is broken: the change cannot be finished
            let global = fs::read(&w.a.shared_global).unwrap();
            fs::write(&w.a.shared_global, "{").unwrap();
            for id in ["work", "default"] {
                let error = w.a.hold(id, 1).unwrap_err().to_string();
                assert!(error.contains("cannot read"), "{id} {error}");
            }
            assert_eq!(w.a.hold("other", 1).unwrap(), "other");
            fs::write(&w.a.shared_global, global).unwrap();
            assert_eq!(w.a.hold("work", 1).unwrap(), "default");
            return;
        }
        panic!("no run stopped with the login in two places");
    }

    #[test]
    fn a_direct_sign_in_takes_the_name_of_its_folder() {
        let signed_in = || {
            let w = world(&std::env::temp_dir());
            // the former login signed out; the new one is the login of the folder "work"
            let shared = json!({"mcpOAuth": {"both": "m-shared"}, "claudeAiOauth":
                credential("new", "t-direct")["claudeAiOauth"]});
            put(&w.a.credential_file("default"), &shared);
            put(
                Path::new(&w.a.shared_global),
                &json!({"oauthAccount": sign_in("new")}),
            );
            w
        };
        let w = signed_in();
        w.a.absorb_signed_in().unwrap();
        assert_eq!(w.a.ids(), ["default"]);
        assert_eq!(w.a.name("default"), "New name");
        assert_eq!(
            w.servers("default"),
            json!({"both": "m-shared", "theirs": "m-theirs"})
        );
        assert_eq!(w.holders("t-direct"), ["default"]);
        assert_eq!(w.residue(), Vec::<String>::new());
        // a folder without a name takes none away
        let w = signed_in();
        put(&w.a.at(".names.json"), &json!({"default": "Mine"}));
        w.a.absorb_signed_in().unwrap();
        assert_eq!(w.a.name("default"), "Mine");
    }

    #[test]
    fn a_signed_out_account_is_not_signed_in() {
        let w = world(&std::env::temp_dir());
        assert!(w.a.signed_in("work") && w.a.default() == "work");
        // as `claude auth logout` leaves the folder
        fs::remove_file(w.a.credential_file("work")).unwrap();
        put(&w.a.config("work"), &json!({"theme": "light"}));
        assert!(!w.a.signed_in("work"));
        assert_eq!(w.a.default(), "default");
        assert_eq!(w.a.last(), "default");
        assert!(w.a.offers("file").is_empty());
        put(&w.a.config("work"), &json!({"primaryApiKey": "k"}));
        assert!(w.a.signed_in("work"));
    }

    #[test]
    fn tidy_never_offers_the_only_copy() {
        // the shared folder is signed out, its config still names the login
        let w = world(&std::env::temp_dir());
        fs::remove_file(w.a.credential_file("default")).unwrap();
        put(&w.a.credential_file("copy"), &credential("old", "t-copy"));
        put(
            &w.a.config("copy"),
            &json!({"oauthAccount": sign_in("old")}),
        );
        assert!(w.a.extras().is_empty(), "{:?}", w.a.extras());
        // two folders of one login: the named one is signed out, the other holds the login
        put(&w.a.credential_file("copy"), &credential("new", "t-copy"));
        put(
            &w.a.config("copy"),
            &json!({"oauthAccount": sign_in("new")}),
        );
        fs::remove_file(w.a.credential_file("work")).unwrap();
        assert!(w.a.extras().is_empty(), "{:?}", w.a.extras());
        put(&w.a.credential_file("work"), &credential("new", "t-new"));
        assert_eq!(w.a.extras().len(), 1);
    }

    /// signs the folder `id` in, as the launcher and `claude auth login` do
    fn sign_in_as(w: &World, id: &str, user: &str, token: &str) {
        put(&w.a.credential_file(id), &credential(user, token));
        put(&w.a.config(id), &json!({"oauthAccount": sign_in(user)}));
        if id != "default" {
            fs::write(w.a.at(id).join(MARK), "").unwrap();
        }
    }

    /// signs the folder `id` in as bob when it runs, and then tells whether `file` held `token` at that moment
    fn by_hand(w: &World, id: &str, file: PathBuf, token: &str) -> (Act, Rc<Cell<Option<bool>>>) {
        let (own, token) = (w.a.credential_file(id), token.to_string());
        let hit = Rc::new(Cell::new(None));
        let seen = hit.clone();
        let act = move || {
            let text = fs::read_to_string(file).unwrap_or_default();
            seen.set(Some(text.contains(&format!("\"{token}\""))));
            put(&own, &credential("bob", "t-bob"));
        };
        (Box::new(act), hit)
    }

    #[test]
    fn an_account_that_takes_the_same_id_meanwhile_is_kept() {
        let mut took = 0;
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            sign_in_as(&w, "account-3", "other", "t-other");
            let (from, to) = (w.a.at("account-3"), w.a.at("old"));
            let hit = Rc::new(Cell::new(None));
            let seen = hit.clone();
            let act = move || seen.set(Some(fs::rename(from, to).is_ok()));
            let result = after(steps, Some(Box::new(act)), || w.a.adopt("work"));
            let Some(renamed) = hit.get() else {
                assert!(steps >= 10 && took > 0, "{steps} {took}");
                break;
            };
            let at = format!("after {steps} steps, renamed {renamed}: {result:?}");
            let place = if renamed { "old" } else { "account-3" };
            assert_eq!(w.holders("t-other"), [place], "{at}");
            assert_eq!(w.a.recorded(place)["accountUuid"], "other", "{at}");
            assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
            if renamed {
                took += 1;
                assert!(result.is_err(), "{at}");
                assert_eq!(w.holders("t-old"), ["default"], "{at}");
                assert_eq!(w.holders("t-new"), ["work"], "{at}");
                assert_eq!(w.a.adopt("work").unwrap(), "old-2", "{at}");
            }
            assert_eq!(w.holders("t-new"), ["default"], "{at}");
            assert_eq!(w.holders("t-old").len(), 1, "{at}");
            assert_eq!(w.holders("t-other"), [place], "{at}");
        }
    }

    #[test]
    fn an_empty_folder_made_under_the_id_of_the_former_login_is_kept() {
        let mut took = 0;
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            let made = Rc::new(Cell::new(None));
            let (folder, seen) = (w.a.at("old"), made.clone());
            let act = move || seen.set(Some(fs::create_dir(folder).is_ok()));
            let result = after(steps, Some(Box::new(act)), || w.a.adopt("work"));
            match made.get() {
                None => break,
                Some(false) => continue,
                Some(true) => took += 1,
            }
            assert!(result.is_err(), "after {steps}: {result:?}");
            assert_eq!(fs::read_dir(w.a.at("old")).unwrap().count(), 0);
            assert_eq!(w.holders("t-old"), ["default"], "after {steps}");
        }
        assert!(took > 0);
    }

    #[test]
    fn a_folder_made_after_a_kill_is_not_taken_for_ours() {
        let mut took = 0;
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            if killed_after(steps, || w.a.adopt("work")).is_ok() {
                assert!(took > 0);
                break;
            }
            // it repeats the shared login, so only its maker tells it from the copy
            sign_in_as(&w, "account-3", "old", "t-twin");
            fs::write(w.a.at("account-3").join("notes.txt"), "theirs").unwrap();
            if fs::rename(w.a.at("account-3"), w.a.at("old")).is_err() {
                continue;
            }
            // without a journal nothing is taken for a copy
            took += i32::from(!w.a.unfinished().is_empty());
            let _ = w.a.recover();
            assert_eq!(w.holders("t-twin"), ["old"], "killed after {steps} steps");
            assert!(w.a.at("old").join("notes.txt").exists(), "after {steps}");
        }
    }

    #[test]
    fn a_login_made_by_hand_while_another_is_settled_is_kept() {
        for named in [true, false] {
            let (mut refused, user) = (0, if named { "tom" } else { "new" });
            for steps in 0.. {
                let w = world(&std::env::temp_dir());
                let file = w.a.credential_file("work");
                if named {
                    fs::remove_file(&file).unwrap();
                } else {
                    put(&file, &credential("new", "t-new"));
                }
                sign_in_as(&w, "account-3", user, "t-fresh");
                let former = w.a.recorded("work");
                let signed = Rc::new(Cell::new(false));
                let seen = signed.clone();
                let act = move || {
                    // of the same size and, as within one clock tick, of the same time
                    let time = fs::metadata(&file).and_then(|m| m.modified());
                    put(&file, &credential("bob", "t-bob"));
                    if let Ok(time) = time {
                        let file = fs::File::options().write(true).open(&file).unwrap();
                        file.set_modified(time).unwrap();
                    }
                    seen.set(true);
                };
                let into = named.then_some("work");
                let result = after(steps, Some(Box::new(act)), || w.a.settle("account-3", into));
                if !signed.get() {
                    assert_eq!(result.unwrap(), "work");
                    assert!(steps >= 5 && refused >= 2, "{steps} {refused}");
                    break;
                }
                let at = format!("after {steps} steps, named {named}: {result:?}");
                assert_eq!(w.holders("t-bob"), ["work"], "{at}");
                assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
                if let Err(e) = result {
                    assert!(e.to_string().contains("stays in"), "{at}");
                    assert_eq!(w.holders("t-fresh"), ["account-3"], "{at}");
                    if e.to_string().contains("signed in meanwhile") {
                        refused += 1;
                        assert_eq!(w.a.recorded("work"), former, "{at}");
                    }
                }
            }
        }
    }

    #[test]
    fn a_login_made_by_hand_in_the_fresh_folder_is_kept() {
        for (user, named, id) in [
            ("new", None, "work"),
            ("tom", Some("work"), "work"),
            ("tom", None, "tom"),
        ] {
            for steps in 0.. {
                let w = world(&std::env::temp_dir());
                if named.is_some() {
                    fs::remove_file(w.a.credential_file("work")).unwrap();
                }
                sign_in_as(&w, "account-3", user, "t-fresh");
                let (act, hit) = by_hand(&w, "account-3", PathBuf::new(), "");
                let result = after(steps, Some(act), || w.a.settle("account-3", named));
                if hit.get().is_none() {
                    assert_eq!(result.unwrap(), id);
                    break;
                }
                assert_eq!(w.holders("t-bob").len(), 1, "after {steps}: {result:?}");
            }
        }
    }

    /// "copy" repeats the shared login, so the shared one moves there
    fn with_twin() -> World {
        let w = world(&std::env::temp_dir());
        sign_in_as(&w, "copy", "old", "t-copy");
        w
    }

    #[test]
    fn a_login_made_by_hand_in_a_folder_of_the_change_is_kept() {
        for (id, twin) in [("work", true), ("copy", true), ("old", false)] {
            let make = || {
                if twin {
                    with_twin()
                } else {
                    world(&std::env::temp_dir())
                }
            };
            let check = |w: &World, moved: bool, at: &str| {
                // a folder whose deletion had begun is set aside whole
                let aside = |e: fs::DirEntry| {
                    let text = fs::read_to_string(e.path().join(CREDENTIAL)).unwrap_or_default();
                    e.file_name().to_string_lossy().starts_with(".left-") && text.contains("t-bob")
                };
                let kept = fs::read_dir(&w.a.state).unwrap().flatten().any(aside);
                assert!(kept || !w.holders("t-bob").is_empty(), "{at}");
                // moved: the folder signed in by hand held the only copy by then
                assert!(moved || !w.holders("t-old").is_empty(), "{at}");
                assert!(id == "work" || !w.holders("t-new").is_empty(), "{at}");
            };
            for steps in 0.. {
                let w = make();
                let (act, hit) = by_hand(&w, id, w.a.credential_file("default"), "t-new");
                let result = after(steps, Some(act), || w.a.adopt("work"));
                let Some(moved) = hit.get() else {
                    break;
                };
                let at = format!("{id} after {steps} steps: {result:?}");
                check(&w, moved, &at);
            }
            for first in (0..).step_by(2) {
                let mut over = false;
                for second in 0.. {
                    let w = make();
                    if killed_after(first, || w.a.adopt("work")).is_ok() {
                        over = true;
                        break;
                    }
                    let (act, hit) = by_hand(&w, id, w.a.credential_file("default"), "t-new");
                    let result = after(second, Some(act), || w.a.recover());
                    let Some(moved) = hit.get() else {
                        break;
                    };
                    let at = format!("{id}, killed after {first}, {second} more: {result:?}");
                    check(&w, moved, &at);
                }
                if over {
                    break;
                }
            }
        }
    }

    #[test]
    fn a_shared_login_made_while_a_stopped_change_is_finished_is_kept() {
        for first in 0.. {
            for second in 0.. {
                let w = world(&std::env::temp_dir());
                if killed_after(first, || w.a.adopt("work")).is_ok() {
                    return;
                }
                let (act, hit) = by_hand(&w, "default", w.a.credential_file("default"), "t-new");
                let result = after(second, Some(act), || w.a.recover());
                let Some(moved) = hit.get() else {
                    break;
                };
                let at = format!("killed after {first}, {second} more: {result:?}");
                assert_eq!(w.holders("t-bob"), ["default"], "{at}");
                assert!(moved || !w.holders("t-new").is_empty(), "{at}");
            }
        }
    }

    #[test]
    fn an_api_key_made_by_hand_in_the_folder_of_the_former_login_is_kept() {
        for shared_key in [false, true] {
            for steps in 0.. {
                let w = with_twin();
                if shared_key {
                    let mut data = load_obj(&w.a.shared_global);
                    data.insert("primaryApiKey".into(), json!("k-shared"));
                    put(Path::new(&w.a.shared_global), &Value::Object(data));
                }
                let config = w.a.config("copy");
                let hit = Rc::new(Cell::new(false));
                let seen = hit.clone();
                let act = move || {
                    let mut data = load_obj(&config);
                    data.insert("primaryApiKey".into(), json!("k-hand"));
                    put(&config, &Value::Object(data));
                    seen.set(true);
                };
                let result = after(steps, Some(Box::new(act)), || w.a.adopt("work"));
                if !hit.get() {
                    break;
                }
                let at = format!("{shared_key} after {steps}: {result:?}");
                assert_eq!(w.key_holders("k-hand"), ["copy"], "{at}");
                assert!(!w.holders("t-old").is_empty(), "{at}");
            }
        }
    }

    #[test]
    fn a_shared_login_replaced_during_a_clean_up_deletes_no_other() {
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            sign_in_as(&w, "default", "new", "t-direct");
            let (act, hit) = by_hand(&w, "default", w.a.credential_file("work"), "t-new");
            let result = after(steps, Some(act), || w.a.absorb_signed_in());
            let Some(there) = hit.get() else {
                assert!(steps >= 2, "{steps}");
                break;
            };
            assert_eq!(w.holders("t-bob"), ["default"], "after {steps}: {result:?}");
            let kept = w.holders("t-new") == ["work"];
            assert_eq!(kept, there, "after {steps}: {result:?}");
        }
    }

    #[test]
    fn copies_a_killed_save_left_go_unless_their_writer_runs() {
        let mut ended = std::process::Command::new("true").spawn().unwrap();
        ended.wait().unwrap();
        let mut runs = std::process::Command::new("sleep")
            .arg("60")
            .spawn()
            .unwrap();
        for change in [false, true] {
            let w = world(&std::env::temp_dir());
            // the shared config is kept elsewhere, so its copies are too
            let real = w.roots[0].join("dotfiles/claude.json");
            fs::create_dir_all(real.parent().unwrap()).unwrap();
            fs::rename(&w.a.shared_global, &real).unwrap();
            symlink(&real, &w.a.shared_global).unwrap();
            sign_in_as(&w, "spare", "spare", "t-spare");
            let (spare, key) = (w.a.config("spare"), json!({"primaryApiKey": "k"}));
            let copy = |of: &Path, pid: &str| {
                let path = PathBuf::from(format!("{}.team-{pid}", of.display()));
                put(&path, &key);
                path
            };
            let dead = ended.id().to_string();
            let left = [
                copy(&real, &dead),
                copy(&spare, &dead),
                w.a.at("spare").join(".credentials.json.team"),
            ];
            put(&left[2], &credential("spare", "t-spare"));
            let kept = [copy(&spare, &runs.id().to_string()), copy(&spare, "notes")];
            if change {
                w.a.adopt("work").unwrap();
            } else {
                w.a.sweep();
            }
            assert!(left.iter().all(|p| !p.exists()), "{left:?} {change}");
            assert!(kept.iter().all(|p| p.exists()), "{kept:?} {change}");
            assert_eq!(w.holders("t-spare"), ["spare"]);
        }
        runs.kill().unwrap();
        runs.wait().unwrap();
    }

    #[test]
    fn sign_ins_to_servers_are_no_login_and_are_kept() {
        let w = world(&std::env::temp_dir());
        put(
            &w.a.credential_file("work"),
            &json!({"mcpOAuth": {"theirs": "m-theirs"}}),
        );
        assert!(!w.a.signed_in("work") && !w.a.offers("file").contains(&"work".into()));
        assert_eq!(
            (w.a.default(), w.a.last()),
            ("default".into(), "default".into())
        );
        // with nothing that names the account either, `tidy` does not offer the folder
        put(&w.a.config("work"), &json!({}));
        fs::remove_file(w.a.note_path("work")).unwrap();
        assert!(!w.a.signed_in("work") && w.a.extras().is_empty());
        fs::remove_file(w.a.credential_file("work")).unwrap();
        fs::remove_file(w.a.at("work").join(MARK)).unwrap();
        assert_eq!(w.a.extras().len(), 1);
        put(&w.a.config("work"), &json!({"primaryApiKey": "k"}));
        assert!(w.a.extras().is_empty());
    }

    #[test]
    fn a_lock_left_by_a_killed_run_is_no_account() {
        let w = world(&std::env::temp_dir());
        fs::create_dir(w.a.at("gone.lock")).unwrap();
        assert_eq!(w.a.ids(), ["default", "work"]);
        // a folder that only has such a name holds something
        fs::write(w.a.at("gone.lock").join("file"), "").unwrap();
        assert_eq!(w.a.ids(), ["default", "gone.lock", "work"]);
    }

    #[test]
    fn a_copy_of_the_shared_login_is_not_started() {
        let (mut nested, mut copies) = (0, 0);
        for steps in 0.. {
            let w = with_twin();
            if killed_after(steps, || w.a.adopt("work")).is_ok() {
                break;
            }
            sign_in_as(&w, "other", "other", "t-x");
            if w.holders("t-old").len() < 2 {
                continue;
            }
            // a shell inside a session of that account
            let shell = Accounts {
                state: w.a.state.clone(),
                shared: w.a.at("copy"),
                shared_global: w.a.config("copy").display().to_string(),
            };
            let error = shell.hold("copy", 1).unwrap_err().to_string();
            assert!(error.contains("CLAUDE_CONFIG_DIR"), "{error}");
            assert_eq!(shell.hold("other", 1).unwrap(), "other");
            nested += 1;
            // the change cannot be undone, as the copy cannot be written
            let folder = w.a.at("copy");
            fs::set_permissions(&folder, fs::Permissions::from_mode(0o500)).unwrap();
            let held = w.a.hold("copy", 1);
            fs::set_permissions(&folder, fs::Permissions::from_mode(0o700)).unwrap();
            copies += i32::from(held.is_err());
            assert_eq!(held.is_err(), w.holders("t-old").len() > 1, "{held:?}");
        }
        assert!(nested > 0 && copies > 0, "{nested} {copies}");
    }

    #[test]
    fn a_copy_renewed_after_a_kill_is_not_dropped() {
        let mut seen = 0;
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            if killed_after(steps, || w.a.adopt("work")).is_ok() {
                break;
            }
            if w.holders("t-old").len() < 2 {
                continue;
            }
            seen += 1;
            let mut renewed = credential("old", "t-renewed");
            renewed["claudeAiOauth"]["expiresAt"] = json!(2);
            put(&w.a.credential_file("old"), &renewed);
            let mut shared = credential("old", "t-old");
            shared["claudeAiOauth"]["expiresAt"] = json!(1);
            put(&w.a.credential_file("default"), &shared);
            assert!(!w.a.recover().unwrap());
            assert_eq!(w.holders("t-renewed"), ["old"], "after {steps}");
            assert!(w.a.signed_in("old") && w.a.unfinished().is_empty());
            // the change is run again, as the user is told: the renewed copy is the one that still works
            assert_eq!(w.a.adopt("work").unwrap(), "old", "after {steps}");
            assert_eq!(w.holders("t-renewed"), ["old"], "after {steps}");
            assert_eq!(w.holders("t-new"), ["default"], "after {steps}");
            assert_eq!(w.a.ids(), ["default", "old"], "after {steps}");
        }
        assert!(seen > 0);
    }

    /// the login in `id` runs out at this time
    fn runs_out(w: &World, id: &str, at: u64) {
        let mut data = Value::Object(load_obj(w.a.credential_file(id)));
        data["claudeAiOauth"]["expiresAt"] = json!(at);
        put(&w.a.credential_file(id), &data);
    }

    /// `with_twin`, the logins of "copy" and of the shared folder running out at these times; 0: the file names none
    fn two_logins(copy: u64, shared: u64) -> World {
        let w = with_twin();
        for (id, at) in [("copy", copy), ("default", shared)] {
            if at > 0 {
                runs_out(&w, id, at);
            }
        }
        w
    }

    #[test]
    fn the_later_of_two_logins_of_one_account_stays() {
        // without both times nothing tells the later one: the shared login, which plain claude runs on, is kept
        for (copy, shared, stays) in [
            (2, 1, "t-copy"),
            (1, 2, "t-old"),
            (2, 2, "t-old"),
            (2, 0, "t-old"),
            (0, 2, "t-old"),
            (0, 0, "t-old"),
        ] {
            let at = format!("copy {copy}, shared {shared}");
            let w = two_logins(copy, shared);
            assert_eq!(w.a.adopt("work").unwrap(), "copy", "{at}");
            assert_eq!(w.holders(stays), ["copy"], "{at}");
            assert_eq!(w.holders("t-new"), ["default"], "{at}");
            assert_eq!(w.a.ids(), ["default", "copy"], "{at}");
            assert!(w.a.signed_in("copy"), "{at}");
            assert_eq!(w.a.label("copy").as_deref(), Some("Old name"), "{at}");
            assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
        }
    }

    #[test]
    fn a_kill_never_costs_the_later_login() {
        for steps in 0.. {
            let w = two_logins(2, 1);
            let done = killed_after(steps, || w.a.adopt("work")).is_ok();
            assert_eq!(w.holders("t-copy"), ["copy"], "after {steps}");
            assert!(!w.holders("t-new").is_empty(), "after {steps}");
            w.rerun();
            assert_eq!(w.holders("t-copy"), ["copy"], "after {steps}");
            assert_eq!(w.holders("t-new"), ["default"], "after {steps}");
            assert_eq!(w.a.ids(), ["default", "copy"], "after {steps}");
            assert_eq!(w.residue(), Vec::<String>::new(), "after {steps}");
            if done {
                break;
            }
        }
    }

    /// the ids a fresh start on "work", nearly spent, offers
    fn start_rows(w: &World) -> Vec<String> {
        let spent = json!([{"kind": "five_hour", "pct": 95}]);
        let note = json!({"at": 1, "email": "new@example.com", "uuid": "new", "windows": spent});
        put(&w.a.at(".quota/work.json"), &note);
        let offer = super::super::start_offer(&w.a, "work", 10.0);
        offer
            .map(|(_, rows)| rows.into_iter().map(|[id, ..]| id).collect())
            .unwrap_or_default()
    }

    #[test]
    fn a_later_login_of_the_shared_account_is_offered_once() {
        for (copy, shared) in [(2, 1), (1, 2), (2, 2), (2, 0), (0, 2), (0, 0)] {
            let at = format!("copy {copy}, shared {shared}");
            let w = two_logins(copy, shared);
            let later = (copy, shared) == (2, 1);
            let (row, offers) = if later {
                ("copy", &["copy", "work"][..])
            } else {
                ("default", &["work"][..])
            };
            assert_eq!(start_rows(&w), [row], "{at}");
            assert_eq!(w.a.offers("file"), offers, "{at}");
            let list = w.a.show().join("\n");
            assert_eq!(list.contains("ai-dev-team default"), later, "{at}: {list}");
            assert_eq!(list.contains("ai-dev-team tidy"), !later, "{at}: {list}");
        }
        // left within the hour, the folder is not picked again, and the shared login takes its place
        let w = two_logins(2, 1);
        let now = 1e7;
        for (tried, picked) in [(json!({"copy": now}), "default"), (json!({}), "copy")] {
            put(
                &w.a.at(".auto.json"),
                &json!({"enabled": true, "tried": tried}),
            );
            let best = super::super::pick(&w.a, "work", now, true);
            assert_eq!(best.as_deref(), Some(picked));
        }
        // of two different API keys the change could keep only one
        let w = two_logins(2, 1);
        let with_key = |path: &Path, key: &str| {
            let mut config = load_obj(path);
            config.insert("primaryApiKey".into(), json!(key));
            put(path, &Value::Object(config));
        };
        with_key(&w.a.config("copy"), "k-copy");
        assert_eq!(w.a.offers("file"), ["copy", "work"]);
        with_key(Path::new(&w.a.shared_global), "k-shared");
        assert_eq!(w.a.offers("file"), ["work"]);
        assert_eq!(start_rows(&w), ["copy"]);
        assert!(!w.a.show().join("\n").contains("ai-dev-team default"));
    }

    #[test]
    fn a_linked_folder_with_the_later_login_is_not_merged() {
        let w = two_logins(2, 1);
        let elsewhere = w.roots[0].join("elsewhere");
        fs::rename(w.a.at("copy"), &elsewhere).unwrap();
        symlink(&elsewhere, w.a.at("copy")).unwrap();
        assert_eq!(start_rows(&w), ["copy"]);
        assert_eq!(w.a.offers("file"), ["work"]);
        assert!(!w.a.show().join("\n").contains("ai-dev-team default"));
        let error = w.a.adopt("copy").unwrap_err().to_string();
        assert!(error.contains("is a link: nothing was moved"), "{error}");
        assert_eq!(w.holders("t-copy"), ["copy"]);
        assert_eq!(w.holders("t-old"), ["default"]);
    }

    #[test]
    fn a_kill_while_the_later_login_moves_to_the_shared_folder_loses_none() {
        for steps in 0.. {
            let at = format!("after {steps}");
            let w = two_logins(2, 1);
            let done = killed_after(steps, || w.a.adopt("copy")).is_ok();
            assert!(!w.holders("t-copy").is_empty(), "{at}");
            assert_eq!(w.holders("t-new"), ["work"], "{at}");
            w.a.recover().unwrap();
            if w.a.ids().contains(&"copy".to_string()) {
                assert_eq!(w.a.offers("file"), ["copy", "work"], "{at}");
                assert_eq!(w.a.adopt("copy").unwrap(), "", "{at}");
            }
            assert_eq!(w.holders("t-copy"), ["default"], "{at}");
            assert_eq!(w.a.ids(), ["default", "work"], "{at}");
            assert_eq!(w.a.offers("file"), ["work"], "{at}");
            assert_eq!([w.a.default(), w.a.last()], ["default", "default"], "{at}");
            assert_eq!(w.a.label("default").as_deref(), Some("Old name"), "{at}");
            assert_eq!(
                w.servers("default"),
                json!({"both": "m-shared", "mine": "m-mine"}),
                "{at}"
            );
            assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
            if done {
                break;
            }
        }
    }

    #[test]
    fn a_shared_login_renewed_after_the_menu_is_not_replaced_by_an_older_one() {
        let w = two_logins(2, 3);
        assert!(w.a.adopt("copy").is_err());
        assert_eq!(w.holders("t-old"), ["default"]);
        assert_eq!(w.holders("t-copy"), ["copy"]);
        assert_eq!(w.residue(), Vec::<String>::new());
        for steps in 0.. {
            let at = format!("renewed after {steps}");
            let w = two_logins(2, 1);
            let file = w.a.credential_file("default");
            let in_time = Rc::new(Cell::new(None));
            let seen = in_time.clone();
            let act = move || {
                let mut data = Value::Object(load_obj(&file));
                let old = data["claudeAiOauth"]["accessToken"] == "t-old";
                seen.set(Some(old));
                if old {
                    data["claudeAiOauth"]["expiresAt"] = json!(3);
                    put(&file, &data);
                }
            };
            let result = after(steps, Some(Box::new(act)), || w.a.adopt("copy"));
            match in_time.get() {
                None => break,
                Some(true) => {
                    assert!(result.is_err(), "{at}");
                    assert_eq!(w.holders("t-old"), ["default"], "{at}");
                    assert_eq!(w.holders("t-copy"), ["copy"], "{at}");
                }
                Some(false) => assert_eq!(w.holders("t-copy"), ["default"], "{at}"),
            }
            assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
        }
        // what `login` has just signed in replaces the shared login whatever the times say
        let w = world(&std::env::temp_dir());
        sign_in_as(&w, "account-1", "old", "t-fresh");
        runs_out(&w, "account-1", 1);
        runs_out(&w, "default", 2);
        w.a.adopt("account-1").unwrap();
        assert_eq!(w.holders("t-fresh"), ["default"]);
        assert_eq!([w.a.default(), w.a.last()], ["work", "work"]);
    }

    #[test]
    fn a_folder_whose_login_is_the_later_one_is_no_copy() {
        let offered =
            |w: &World| -> Vec<String> { w.a.extras().into_iter().map(|e| e.0).collect() };
        let w = two_logins(2, 1);
        assert_eq!(offered(&w), Vec::<String>::new());
        assert!(w.a.shared_twins().is_empty());
        w.a.absorb_signed_in().unwrap();
        assert_eq!(w.holders("t-copy"), ["copy"]);
        for (copy, shared) in [(1, 2), (2, 2), (2, 0), (0, 2), (0, 0)] {
            let w = two_logins(copy, shared);
            assert_eq!(offered(&w), ["copy"], "copy {copy}, shared {shared}");
            w.a.absorb_signed_in().unwrap();
            assert_eq!(
                w.a.ids(),
                ["default", "work"],
                "copy {copy}, shared {shared}"
            );
            assert_eq!(w.holders("t-old"), ["default"]);
        }
        // two team folders of one account: the one `keeper` would drop holds the later login
        let w = world(&std::env::temp_dir());
        sign_in_as(&w, "work-2", "new", "t-two");
        assert_eq!(offered(&w), ["work-2"]);
        runs_out(&w, "work", 1);
        runs_out(&w, "work-2", 2);
        assert_eq!(offered(&w), Vec::<String>::new());
    }

    #[test]
    fn tidy_removes_only_what_still_is_a_copy() {
        let offered =
            |w: &World| -> Vec<String> { w.a.extras().into_iter().map(|e| e.0).collect() };
        // the user is asked; meanwhile a change of the default account moves the shared login into the listed folder
        let w = with_twin();
        assert_eq!(offered(&w), ["copy"]);
        assert_eq!(w.a.adopt("work").unwrap(), "copy");
        let before = fs::read(w.a.credential_file("copy")).unwrap();
        let error = w.a.remove_extra("copy").unwrap_err().to_string();
        assert!(error.contains("was not removed"), "{error}");
        assert_eq!(fs::read(w.a.credential_file("copy")).unwrap(), before);
        assert!(w.a.signed_in("copy"));
        for id in ["work", "default", "gone", "../x"] {
            let w = with_twin();
            assert!(w.a.remove_extra(id).is_err(), "{id}");
            assert_eq!(w.a.ids(), ["default", "copy", "work"], "{id}");
            assert_eq!(w.holders("t-new"), ["work"], "{id}");
        }
        let w = with_twin();
        assert_eq!(w.a.remove_extra("copy").unwrap(), 0);
        assert_eq!(w.a.ids(), ["default", "work"]);
        assert_eq!(w.holders("t-old"), ["default"]);
        assert!(w.a.label("copy").is_none() && w.residue().is_empty());
        // a folder that never held a login
        let w = world(&std::env::temp_dir());
        fs::create_dir(w.a.at("account-9")).unwrap();
        assert_eq!(offered(&w), ["account-9"]);
        assert_eq!(w.a.remove_extra("account-9").unwrap(), 0);
        assert!(!w.a.at("account-9").exists());
    }

    #[test]
    fn tidy_waits_for_a_change_of_the_default_account() {
        let w = with_twin();
        let held = w.a.swap_lock().unwrap();
        let error = w.a.remove_extra("copy").unwrap_err().to_string();
        assert!(error.contains("another change"), "{error}");
        assert_eq!(w.holders("t-copy"), ["copy"]);
        drop(held);
        // a change that was stopped names the folder: it may hold the only copy
        let mut seen = 0;
        for steps in 0..40 {
            let w = with_twin();
            let _ = killed_after(steps, || w.a.adopt("work"));
            if w.a.journal().is_none() {
                continue;
            }
            seen += 1;
            let held = fs::read(w.a.credential_file("copy")).unwrap();
            let error = w.a.remove_extra("copy").unwrap_err().to_string();
            assert!(error.contains("not finished"), "after {steps}: {error}");
            assert_eq!(
                fs::read(w.a.credential_file("copy")).unwrap(),
                held,
                "after {steps}"
            );
        }
        assert!(seen > 0);
    }

    #[test]
    fn a_login_made_while_tidy_removes_its_folder_is_kept() {
        let mut seen = 0;
        for steps in 0.. {
            let w = with_twin();
            let (act, hit) = by_hand(&w, "copy", w.a.credential_file("copy"), "t-copy");
            let result = after(steps, Some(act), || w.a.remove_extra("copy"));
            if hit.get().is_none() {
                break;
            }
            seen += 1;
            assert!(result.is_err(), "after {steps}");
            assert_eq!(w.holders("t-bob"), ["copy"], "after {steps}");
            assert_eq!(w.holders("t-old"), ["default"], "after {steps}");
        }
        assert!(seen > 0);
        // a stop between two steps: the shared login stays, and the next run takes the rest away
        for steps in 0.. {
            let w = with_twin();
            let done = killed_after(steps, || w.a.remove_extra("copy")).is_ok();
            assert_eq!(w.holders("t-old"), ["default"], "after {steps}");
            if done {
                break;
            }
            assert_eq!(w.a.remove_extra("copy").unwrap(), 0, "after {steps}");
            assert_eq!(w.a.ids(), ["default", "work"], "after {steps}");
            assert_eq!(w.residue(), Vec::<String>::new(), "after {steps}");
        }
    }

    /// `login` signed in to the shared login's Claude account again: the new login is in "account-1"
    fn signed_in_twice() -> World {
        let w = world(&std::env::temp_dir());
        sign_in_as(&w, "account-1", "old", "t-fresh");
        runs_out(&w, "account-1", 2);
        runs_out(&w, "default", 1);
        w
    }

    /// `remove_dropped` leaves the folder and what is in it, and says so
    fn keeps_dropped(w: &World, place: &str, at: &str) {
        let file = w.a.credential_file("account-1");
        let state = || (fs::read(&file).ok(), load_obj(w.a.config("account-1")));
        let before = state();
        let error = w.a.remove_dropped("account-1", place).unwrap_err();
        assert!(error.to_string().contains("was not removed"), "{at}");
        assert_eq!(state(), before, "{at}");
        assert!(w.a.at("account-1").is_dir(), "{at}");
    }

    fn drops(w: &World, place: &str, at: &str) {
        assert_eq!(w.a.remove_dropped("account-1", place).unwrap(), 0, "{at}");
        assert_eq!(w.a.ids(), ["default", "work"], "{at}");
        assert_eq!(w.residue(), Vec::<String>::new(), "{at}");
    }

    #[test]
    fn a_dropped_login_goes_only_while_the_shared_folder_holds_its_account() {
        let w = signed_in_twice();
        drops(&w, "file", "the shared login is there");
        assert_eq!(w.holders("t-old"), ["default"]);

        let w = signed_in_twice();
        assert_eq!(w.a.adopt("work").unwrap(), "account-1");
        keeps_dropped(&w, "file", "another account is the default now");

        let w = signed_in_twice();
        sign_in_as(&w, "default", "tom", "t-tom");
        keeps_dropped(&w, "file", "plain claude was signed in as another");

        // the config still names the login that is gone; a keychain is where the launcher saw it
        let w = signed_in_twice();
        fs::remove_file(w.a.credential_file("default")).unwrap();
        keeps_dropped(&w, "file", "the shared folder is signed out");
        drops(&w, "keychain", "the shared login is in a keychain");
        let w = signed_in_twice();
        sign_in_as(&w, "account-1", "tom", "t-tom");
        keeps_dropped(&w, "keychain", "a keychain holds another account");

        // nothing tells the organization: it may be another one with the same e-mail
        let w = signed_in_twice();
        let mut data = credential("old", "t-old");
        data["claudeAiOauth"]
            .as_object_mut()
            .unwrap()
            .shift_remove("organizationUuid");
        put(&w.a.credential_file("default"), &data);
        let mut account = sign_in("old");
        account
            .as_object_mut()
            .unwrap()
            .shift_remove("organizationUuid");
        put(
            Path::new(&w.a.shared_global),
            &json!({"oauthAccount": account}),
        );
        keeps_dropped(&w, "file", "an unknown organization");

        let w = signed_in_twice();
        fs::remove_file(w.a.credential_file("default")).unwrap();
        w.sign_in_with_key("k-shared");
        keeps_dropped(&w, "key", "an API key of another account");
        sign_in_as(&w, "account-1", "third", "t-third");
        drops(&w, "key", "an API key of the same account");
        assert_eq!(w.key_holders("k-shared"), ["default"]);
    }

    #[test]
    fn a_sign_in_that_left_no_login_leaves_no_folder() {
        let empty = || {
            let w = world(&std::env::temp_dir());
            fs::create_dir(w.a.at("account-1")).unwrap();
            put(&w.a.config("account-1"), &json!({"theme": "dark"}));
            w
        };
        let file = |w: &World, data: Value| put(&w.a.credential_file("account-1"), &data);
        drops(&empty(), "file", "no credential file");
        let w = empty();
        file(&w, json!({"mcpOAuth": {"a": "b"}}));
        drops(&w, "file", "only a sign-in to a server");

        let w = empty();
        put(
            &w.a.config("account-1"),
            &json!({"oauthAccount": sign_in("tom")}),
        );
        keeps_dropped(&w, "file", "a login in a keychain");
        let w = empty();
        put(
            &w.a.config("account-1"),
            &json!({"primaryApiKey": "k-only"}),
        );
        keeps_dropped(&w, "file", "an API key");
        let w = empty();
        fs::write(w.a.credential_file("account-1"), "{\"claudeAi").unwrap();
        keeps_dropped(&w, "file", "a file that cannot be read");
        let w = empty();
        let elsewhere = w.roots[0].join("elsewhere");
        put(&elsewhere, &credential("tom", "t-tom"));
        symlink(&elsewhere, w.a.credential_file("account-1")).unwrap();
        keeps_dropped(&w, "file", "a linked file");
        assert!(sys::is_link(&w.a.credential_file("account-1")));

        let w = world(&std::env::temp_dir());
        for id in ["account-1", "default", "../x", "work"] {
            assert!(w.a.remove_dropped(id, "file").is_err(), "{id}");
        }
        assert_eq!(
            (w.holders("t-old"), w.holders("t-new")),
            (vec!["default".into()], vec!["work".into()])
        );
    }

    #[test]
    fn a_login_made_while_a_dropped_one_goes_is_kept() {
        let mut seen = 0;
        for steps in 0.. {
            let w = signed_in_twice();
            let file = w.a.credential_file("account-1");
            let (act, hit) = by_hand(&w, "account-1", file, "t-fresh");
            let result = after(steps, Some(act), || w.a.remove_dropped("account-1", "file"));
            if hit.get().is_none() {
                break;
            }
            seen += 1;
            assert!(result.is_err(), "after {steps}");
            assert_eq!(w.holders("t-bob"), ["account-1"], "after {steps}");
            assert_eq!(w.holders("t-old"), ["default"], "after {steps}");
        }
        assert!(seen > 0);
        for steps in 0.. {
            let w = signed_in_twice();
            let done = killed_after(steps, || w.a.remove_dropped("account-1", "file")).is_ok();
            assert_eq!(w.holders("t-old"), ["default"], "after {steps}");
            if done {
                break;
            }
            drops(&w, "file", "again");
        }
    }

    #[test]
    fn a_dropped_login_waits_for_a_change_of_the_default_account() {
        let w = signed_in_twice();
        let held = w.a.swap_lock().unwrap();
        keeps_dropped(&w, "file", "a change runs");
        drop(held);
        // a change stopped at any step, then the "no": the account keeps a login, and the change can still be finished
        let mut open = 0;
        for steps in 0.. {
            let at = format!("after {steps}");
            let w = signed_in_twice();
            let old = || [w.holders("t-old"), w.holders("t-fresh")].concat();
            let done = killed_after(steps, || w.a.adopt("work")).is_ok();
            if w.a.journal().is_some() {
                open += 1;
                keeps_dropped(&w, "file", &at);
            } else {
                let _ = w.a.remove_dropped("account-1", "file");
            }
            assert!(!old().is_empty() && !w.holders("t-new").is_empty(), "{at}");
            w.rerun();
            let _ = w.a.remove_dropped("account-1", "file");
            assert!(!old().is_empty(), "{at}");
            assert_eq!(w.holders("t-new"), ["default"], "{at}");
            if done {
                break;
            }
        }
        assert!(open > 0);
    }

    #[test]
    fn a_login_made_while_tidy_removes_a_never_signed_in_folder_is_kept() {
        let mut seen = 0;
        for steps in 0.. {
            let w = world(&std::env::temp_dir());
            fs::create_dir(w.a.at("account-9")).unwrap();
            let (act, hit) = by_hand(&w, "account-9", w.a.credential_file("account-9"), "");
            let result = after(steps, Some(act), || w.a.remove_extra("account-9"));
            if hit.get().is_none() {
                assert_eq!(result.unwrap(), 0, "after {steps}");
                break;
            }
            seen += 1;
            assert!(result.is_err(), "after {steps}");
            assert_eq!(w.holders("t-bob"), ["account-9"], "after {steps}");
        }
        assert!(seen > 0);
        // an API key, which only the config holds
        let w = world(&std::env::temp_dir());
        fs::create_dir(w.a.at("account-9")).unwrap();
        let config = w.a.config("account-9");
        let act = move || put(&config, &json!({"primaryApiKey": "k-9"}));
        let result = after(0, Some(Box::new(act)), || w.a.remove_extra("account-9"));
        assert!(result.is_err());
        assert_eq!(w.key_holders("k-9"), ["account-9"]);
    }

    #[test]
    fn removing_a_linked_folder_leaves_what_it_points_to() {
        type Remove = fn(&Accounts) -> Result<i32>;
        let ways: [Remove; 3] = [
            |a| a.remove("linked"),
            |a| a.remove_extra("linked"),
            |a| a.remove_dropped("linked", "file"),
        ];
        for (n, remove) in ways.into_iter().enumerate() {
            let w = world(&std::env::temp_dir());
            let target = w.roots[0].join("target");
            put(&target.join("kept"), &json!({}));
            symlink(&target, w.a.at("linked")).unwrap();
            assert_eq!(remove(&w.a).unwrap(), 0, "way {n}");
            assert!(!sys::lexists(&w.a.at("linked")), "way {n}");
            assert!(target.join("kept").exists(), "way {n}");
        }
    }

    #[test]
    fn each_sign_in_gets_a_folder_of_its_own() {
        let w = world(&std::env::temp_dir());
        // a journal may name an id whose folder is not made yet
        put(
            &w.a.at(JOURNAL),
            &json!({"picked": "work", "parked": "account-2", "phase": "park", "fresh": true}),
        );
        fs::write(w.a.at("account-3"), "a file").unwrap();
        let mut ids: Vec<String> = std::thread::scope(|s| {
            let all: Vec<_> = (0..8).map(|_| s.spawn(|| w.a.make_id().unwrap())).collect();
            all.into_iter().map(|t| t.join().unwrap()).collect()
        });
        ids.sort();
        let want = [1, 10, 4, 5, 6, 7, 8, 9].map(|n| format!("account-{n}"));
        assert_eq!(ids, want);
        let mode = fs::metadata(w.a.at("account-1")).unwrap().mode();
        assert_eq!(mode & 0o777, 0o700);
    }

    #[test]
    fn a_login_in_no_file_keeps_its_folder() {
        for (user, named, own) in [
            ("tom", Some("work"), Some("New name")),
            ("new", None, Some("New name")),
            ("tom", None, None),
        ] {
            let w = world(&std::env::temp_dir());
            if named.is_some() {
                fs::remove_file(w.a.credential_file("work")).unwrap();
            }
            // what a keychain holds is only named by the config
            sign_in_as(&w, "account-3", user, "");
            fs::remove_file(w.a.credential_file("account-3")).unwrap();
            let state = || {
                let ids = w.a.ids();
                let configs: Vec<_> = ids.iter().map(|id| load_obj(w.a.config(id))).collect();
                (ids, configs, w.a.labels(), w.a.note("work"))
            };
            let before = state();
            match (w.a.settle("account-3", named), own) {
                (Ok(id), None) => assert_eq!(id, "account-3"),
                (Err(e), Some(name)) => {
                    let way = format!("--account \"{name}\", then /login");
                    assert!(e.to_string().contains(&way), "{e}");
                }
                (other, _) => panic!("{user} {named:?} {other:?}"),
            }
            assert_eq!(state(), before, "{user} {named:?}");
        }
    }

    #[test]
    fn an_open_change_moves_no_login_but_a_new_account_gets_its_id() {
        let w = world(&std::env::temp_dir());
        for steps in 0.. {
            let _ = killed_after(steps, || w.a.adopt("work"));
            if w.holders("t-new").len() > 1 {
                break;
            }
        }
        let global = fs::read(&w.a.shared_global).unwrap();
        fs::write(&w.a.shared_global, "{").unwrap();
        sign_in_as(&w, "spare", "spare", "t-spare");
        sign_in_as(&w, "account-3", "spare", "t-fresh");
        let error = w.a.settle("account-3", None).unwrap_err().to_string();
        assert!(error.contains("not finished"), "{error}");
        assert_eq!(w.holders("t-fresh"), ["account-3"]);
        sign_in_as(&w, "account-4", "tom", "t-tom");
        assert_eq!(w.a.settle("account-4", None).unwrap(), "tom");
        fs::write(&w.a.shared_global, global).unwrap();
        w.rerun();
        assert_eq!(w.holders("t-new"), ["default"]);
    }

    #[test]
    fn an_empty_folder_made_while_a_login_is_settled_is_kept() {
        let w = world(&std::env::temp_dir());
        sign_in_as(&w, "account-5", "ann", "t-ann");
        let ann = w.a.at("ann");
        let act = move || fs::create_dir(ann).unwrap();
        assert!(after(0, Some(Box::new(act)), || w.a.settle("account-5", None)).is_err());
        assert_eq!(w.holders("t-ann"), ["account-5"]);
        assert!(w.a.at("ann").is_dir());
    }
}
