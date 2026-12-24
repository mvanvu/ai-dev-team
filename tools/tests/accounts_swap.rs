//! The account commands that could delete a login, run in a shell inside a launcher session; temporary homes only.
#![cfg(unix)]

use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicU32, Ordering};

struct Home(PathBuf);

impl Drop for Home {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn put(path: &Path, value: &Value) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, value.to_string()).unwrap();
}

impl Home {
    fn new() -> Home {
        static N: AtomicU32 = AtomicU32::new(0);
        let name = format!(
            "adt-in-session-{}-{}",
            std::process::id(),
            N.fetch_add(1, Ordering::SeqCst)
        );
        let home = Home(std::env::temp_dir().join(name));
        home.sign_in(&home.0.join(".claude"), &home.0.join(".claude.json"), "sue");
        let work = home.state().join("work");
        home.sign_in(&work, &work.join(".claude.json"), "wim");
        fs::write(work.join(".team-signed-in"), "").unwrap();
        home
    }

    fn state(&self) -> PathBuf {
        self.0.join("state")
    }

    fn sign_in(&self, folder: &Path, config: &Path, user: &str) {
        let ids = json!({"accountUuid": user, "organizationUuid": "org"});
        let mut login = ids.clone();
        login["accessToken"] = json!(format!("secret-{user}"));
        put(
            &folder.join(".credentials.json"),
            &json!({"claudeAiOauth": login}),
        );
        put(config, &json!({"oauthAccount": ids}));
    }

    /// as the launchers call it: the global config they pass follows CLAUDE_CONFIG_DIR
    fn run(&self, folder: Option<&Path>, args: &[&str]) -> Output {
        let mut c = Command::new(env!("CARGO_BIN_EXE_ai-dev-team-tool"));
        c.env_clear()
            .env("HOME", &self.0)
            .arg("accounts")
            .arg(self.state());
        match folder {
            Some(dir) => c
                .env("CLAUDE_CONFIG_DIR", dir)
                .arg(dir.join(".claude.json")),
            None => c.arg(self.0.join(".claude.json")),
        };
        c.args(args).output().unwrap()
    }
}

#[test]
fn a_shell_inside_a_session_deletes_no_login() {
    let home = Home::new();
    let work = home.state().join("work");
    let kept = fs::read(work.join(".credentials.json")).unwrap();
    for args in [
        &["extras"][..],
        &["remove", "work"],
        &["absorb"],
        &["settle", "work"],
    ] {
        let out = home.run(Some(&work), args);
        let told = String::from_utf8(out.stderr).unwrap();
        assert_eq!(out.status.code(), Some(1), "{args:?} {told}");
        assert!(out.stdout.is_empty(), "{args:?}");
        assert!(told.contains("unset CLAUDE_CONFIG_DIR"), "{args:?} {told}");
        assert_eq!(fs::read(work.join(".credentials.json")).unwrap(), kept);
    }
    // a killed save of the config left its copy, with the API key in it; this test itself still runs
    let mut ended = Command::new("true").spawn().unwrap();
    ended.wait().unwrap();
    let copy = |pid: u32| home.0.join(format!(".claude.json.team-{pid}"));
    let (left, kept) = (copy(ended.id()), copy(std::process::id()));
    for file in [&left, &kept] {
        put(file, &json!({"primaryApiKey": "secret-key"}));
    }
    let out = home.run(None, &["extras"]);
    assert!(out.status.success() && out.stdout.is_empty());
    assert!(!left.exists() && kept.exists());
    assert_eq!(home.run(None, &["remove", "work"]).status.code(), Some(0));
    assert!(!work.exists());
}

impl Home {
    /// the folder "copy", signed in to the shared login's Claude account with this token
    fn with_copy(self, token: &str, runs_out: u64) -> Home {
        let copy = self.state().join("copy");
        self.sign_in(&copy, &copy.join(".claude.json"), "sue");
        let ids = json!({"accountUuid": "sue", "organizationUuid": "org"});
        for (folder, token, at) in [
            (self.0.join(".claude"), "secret-sue", 1),
            (copy, token, runs_out),
        ] {
            let mut login = ids.clone();
            login["accessToken"] = json!(token);
            if runs_out > 0 {
                login["expiresAt"] = json!(at);
            }
            put(
                &folder.join(".credentials.json"),
                &json!({"claudeAiOauth": login}),
            );
        }
        fs::write(self.state().join("copy/.team-signed-in"), "").unwrap();
        self
    }

    fn holds(&self, folder: &str, token: &str) -> bool {
        let file = match folder {
            "default" => self.0.join(".claude"),
            id => self.state().join(id),
        };
        fs::read_to_string(file.join(".credentials.json"))
            .unwrap_or_default()
            .contains(&format!("\"{token}\""))
    }
}

#[test]
fn tidy_looks_again_before_it_removes() {
    // `tidy` listed "copy" and asks; meanwhile `default` in another terminal moves the shared login into it
    let home = Home::new().with_copy("secret-sue", 0);
    let listed = String::from_utf8(home.run(None, &["extras"]).stdout).unwrap();
    assert!(listed.starts_with("copy\x1f"), "{listed}");
    assert_eq!(home.run(None, &["adopt", "work"]).status.code(), Some(0));
    assert!(home.holds("default", "secret-wim") && home.holds("copy", "secret-sue"));
    let out = home.run(None, &["remove", "copy", "extra"]);
    let told = String::from_utf8(out.stderr).unwrap();
    assert_eq!(out.status.code(), Some(1), "{told}");
    assert!(
        out.stdout.is_empty() && told.contains("copy was not removed"),
        "{told}"
    );
    assert!(!told.contains("secret-"), "{told}");
    assert!(home.holds("copy", "secret-sue"));
    // no other word stands for it, and `remove <id>` stays the user's own order
    assert_eq!(
        home.run(None, &["remove", "copy", "all"]).status.code(),
        Some(64)
    );
    assert!(home.holds("copy", "secret-sue"));
    assert_eq!(home.run(None, &["remove", "copy"]).status.code(), Some(0));
    assert!(!home.state().join("copy").exists());

    let home = Home::new().with_copy("secret-sue", 0);
    let out = home.run(None, &["remove", "copy", "extra"]);
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert!(!home.state().join("copy").exists() && home.holds("default", "secret-sue"));
    for id in ["work", "default", "gone"] {
        let out = home.run(None, &["remove", id, "extra"]);
        assert_eq!(out.status.code(), Some(1), "{id} {out:?}");
        assert!(home.holds("work", "secret-wim") && home.holds("default", "secret-sue"));
    }
}

#[test]
fn a_dropped_login_goes_only_while_plain_claude_holds_its_account() {
    let kept = "the new login was dropped, plain claude keeps the login it had";
    let drop = |home: &Home| {
        let out = home.run(None, &["remove", "copy", "dropped", "file"]);
        let text = |bytes| String::from_utf8(bytes).unwrap();
        (out.status.code(), text(out.stdout), text(out.stderr))
    };
    // the new login runs out later than the shared one
    let home = Home::new().with_copy("secret-later", 2);
    let (code, said, told) = drop(&home);
    assert_eq!((code, told.as_str()), (Some(0), ""));
    assert_eq!(said, format!("ai-dev-team: {kept}\n"));
    assert!(!home.state().join("copy").exists() && home.holds("default", "secret-sue"));

    let home = Home::new().with_copy("secret-later", 2);
    assert_eq!(home.run(None, &["adopt", "work"]).status.code(), Some(0));
    let (code, said, told) = drop(&home);
    assert_eq!((code, said.as_str()), (Some(1), ""), "{told}");
    assert!(told.contains("copy was not removed") && !told.contains("secret-"));
    assert!(home.holds("copy", "secret-later") && home.holds("default", "secret-wim"));
    // a folder that is gone is an error, not a success
    assert_eq!(home.run(None, &["remove", "copy"]).status.code(), Some(0));
    let (code, said, told) = drop(&home);
    assert_eq!((code, said.as_str()), (Some(1), ""));
    assert!(told.contains("no such account folder"), "{told}");

    // a failed sign-in left no login: nothing is said about one
    let home = Home::new();
    fs::create_dir(home.state().join("copy")).unwrap();
    assert_eq!(drop(&home), (Some(0), String::new(), String::new()));
    // without the place of the shared login it is no order at all
    let home = Home::new().with_copy("secret-sue", 0);
    let out = home.run(None, &["remove", "copy", "dropped"]);
    assert_eq!(out.status.code(), Some(64));
    let inside = home.state().join("copy");
    let out = home.run(Some(&inside), &["remove", "copy", "dropped", "file"]);
    assert_eq!(out.status.code(), Some(1));
    assert!(home.holds("copy", "secret-sue"));
}

#[test]
fn a_change_of_default_keeps_the_later_login_of_the_former_account() {
    // the shared folder holds a login of sue left unused, "copy" the one in use, which runs out later
    let home = Home::new().with_copy("secret-later", 2);
    let out = home.run(None, &["adopt", "work"]);
    assert_eq!(String::from_utf8(out.stdout).unwrap(), "copy\n");
    assert!(home.holds("copy", "secret-later") && home.holds("default", "secret-wim"));
    assert!(!home.state().join("work").exists());
    // the later one is no folder to tidy away either
    let home = Home::new().with_copy("secret-later", 2);
    assert!(home.run(None, &["extras"]).stdout.is_empty());
    assert_eq!(
        home.run(None, &["remove", "copy", "extra"]).status.code(),
        Some(1)
    );
    assert!(home.holds("copy", "secret-later"));
}

#[test]
fn the_later_login_of_the_shared_account_becomes_the_shared_login() {
    let said = |home: &Home, args: &[&str]| {
        let out = home.run(None, args);
        assert_eq!(out.status.code(), Some(0), "{args:?} {out:?}");
        String::from_utf8(out.stdout).unwrap()
    };
    let ids = |text: &str| -> Vec<String> {
        let first = |l: &str| l.split('\x1f').next().unwrap().to_string();
        text.lines().map(first).collect()
    };
    let home = Home::new().with_copy("secret-later", 2);
    fs::write(home.state().join(".default"), "copy\n").unwrap();
    put(
        &home.state().join(".quota/work.json"),
        &json!({"email": "wim@example.com", "uuid": "wim",
            "windows": [{"kind": "five_hour", "pct": 95}]}),
    );
    let menu = said(&home, &["start-offer", "work"]);
    assert_eq!(ids(&menu)[1..], ["copy"], "{menu}");
    assert_eq!(
        ids(&said(&home, &["default-offers", "file"])),
        ["copy", "work"]
    );
    let list = said(&home, &["show"]);
    let row = list.lines().find(|l| l.starts_with("copy")).unwrap();
    assert!(row.contains("ai-dev-team default moves it"), "{list}");
    assert!(!list.contains("tidy"), "{list}");

    assert_eq!(said(&home, &["default-check", "copy", "file"]), "move\n");
    assert_eq!(said(&home, &["adopt", "copy"]), "\n");
    assert!(home.holds("default", "secret-later") && home.holds("work", "secret-wim"));
    assert!(!home.state().join("copy").exists());
    assert_eq!(said(&home, &["default"]), "default\n");
    assert_eq!(ids(&said(&home, &["default-offers", "file"])), ["work"]);
    let menu = said(&home, &["start-offer", "work"]);
    assert_eq!(ids(&menu)[1..], ["default"], "{menu}");
    // the picked account is the default and starts next, whichever account was either before
    for files in [&[".last"][..], &[".default", ".last"]] {
        let home = Home::new().with_copy("secret-later", 2);
        for file in files {
            fs::write(home.state().join(file), "work\n").unwrap();
        }
        said(&home, &["adopt", "copy"]);
        assert_eq!(said(&home, &["default"]), "default\n", "{files:?}");
        assert_eq!(said(&home, &["last"]), "default\n", "{files:?}");
    }
}
