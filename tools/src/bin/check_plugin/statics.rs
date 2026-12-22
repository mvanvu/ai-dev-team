use crate::{read, walk, Checker};
use fancy_regex::Regex;
use serde_json::Value;
use std::path::Path;

fn json(c: &mut Checker, path: &Path) -> Option<Value> {
    match serde_json::from_str(&read(path)) {
        Ok(v) => Some(v),
        Err(e) => {
            c.problem(path, format!("not valid JSON: {e}"));
            None
        }
    }
}

fn keeps(c: &mut Checker, path: &Path, names: &[&str], message: &str) {
    let text = read(path);
    if !names.iter().all(|n| text.contains(n)) {
        c.problem(path, message);
    }
}

/// The guard's hang-up state-file prefix, read from its source under tools/src/guard.
fn hangup_prefix(root: &Path) -> Option<String> {
    let rust = Regex::new(r#"HANGUP_PREFIX\s*:\s*&(?:'static\s+)?str\s*=\s*"([^"]+)""#).unwrap();
    let mut sources: Vec<_> = walk(&root.join("tools").join("src"))
        .into_iter()
        .filter(|p| {
            p.strip_prefix(root)
                .is_ok_and(|r| r.to_string_lossy().starts_with("tools/src/guard"))
        })
        .collect();
    sources.sort();
    for path in sources {
        if let Ok(Some(c)) = rust.captures(&read(&path)) {
            return Some(c[1].to_string());
        }
    }
    None
}

pub fn check(c: &mut Checker) {
    let root = c.root.clone();
    let hooks = root.join("hooks");

    // the plugin manifests
    let manifest = root.join(".claude-plugin").join("plugin.json");
    if let Some(v) = json(c, &manifest) {
        let version_ok = v["version"].as_str().is_some_and(|s| {
            let parts: Vec<&str> = s.split('.').collect();
            parts.len() == 3
                && parts
                    .iter()
                    .all(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()))
        });
        if v["name"] != "ai-dev-team" || !version_ok {
            c.problem(
                &manifest,
                "needs name ai-dev-team and a MAJOR.MINOR.PATCH version",
            );
        }
    }
    let market = root.join(".claude-plugin").join("marketplace.json");
    if let Some(v) = json(c, &market) {
        let listed = v["plugins"]
            .as_array()
            .is_some_and(|ps| ps.iter().any(|p| p["name"] == "ai-dev-team"));
        if !listed {
            c.problem(&market, "the marketplace must list the ai-dev-team plugin");
        }
    }

    // the prebuilt tool matches its source: scripts/build-tools.sh records the hash it was built from
    let recorded = root.join("bin").join("SOURCE_HASH");
    let source = ai_dev_team_tool::source_hash::source_hash(&root.join("tools"));
    let built = std::fs::read_to_string(&recorded).unwrap_or_default();
    match source {
        Ok(hash) if built.trim() != hash => c.problem(
            &recorded,
            format!(
                "bin/ was built from other source ({} vs tools/ {hash}): run scripts/build-tools.sh",
                built.trim()
            ),
        ),
        Ok(hash) if cfg!(all(target_os = "linux", target_arch = "x86_64")) => {
            let exe = root.join("bin/x86_64-unknown-linux-musl/ai-dev-team-tool");
            let out = crate::output(std::process::Command::new(&exe).arg("source-hash"));
            if out.stdout.trim() != hash {
                c.problem(
                    &exe,
                    format!("its source-hash is {:?}, not bin/SOURCE_HASH {hash}", out.stdout.trim()),
                );
            }
        }
        Ok(_) => {}
        Err(e) => c.problem(&root.join("tools"), format!("could not hash the tool source: {e}")),
    }

    // the hooks: one module, and a guard matcher that reaches Read, Grep and Glob
    let hooks_json = hooks.join("hooks.json");
    let entry = hooks.join("register.tsx");
    if let Some(v) = json(c, &hooks_json) {
        if v["modules"] != serde_json::json!(["./register.tsx"]) {
            c.problem(
                &entry,
                "hooks.json must list the one hooks module ./register.tsx under modules",
            );
        }
        let matcher = v["hooks"]["PreToolUse"][0]["matcher"]
            .as_str()
            .unwrap_or("");
        let names: Vec<&str> = matcher.split('|').collect();
        if !["Read", "Grep", "Glob"].iter().all(|n| names.contains(n)) {
            c.problem(
                &hooks_json,
                "the guard's PreToolUse matcher must include Read, Grep and Glob",
            );
        }
    }
    let entry_src = read(&entry);
    let entry_names = [
        "registerHangUp(on)",
        "registerAccounts(on)",
        "registerWatchdog(on)",
        "hangUpStart($)",
        "accountsStart($)",
        "watchdogStart($)",
        "'turn.step'",
        "accountsStep($, e)",
        "watchdogStep()",
        "classic.StopFailure",
        "watchdogStopFailure(",
    ];
    if !entry_names.iter().all(|n| entry_src.contains(n))
        || entry_src.contains("accountsStopFailure")
    {
        c.problem(
            &entry,
            "register.tsx must register the hang-up label, the accounts module and the watchdog, run their starts, and \
             own the one turn.step and StopFailure hook that feeds both",
        );
    }
    let label = hooks.join("hang-up-mode.tsx");
    let label_src = read(&label);
    let prefix_ok = hangup_prefix(&root).is_some_and(|p| label_src.contains(&p));
    if !(prefix_ok
        && label_src.contains(".local/state/ai-dev-team")
        && label_src.contains("'SessionMode'")
        && label_src.contains("active:")
        && label_src.contains("handoff:"))
    {
        c.problem(
            &label,
            "hang-up: the footer label must read the guard's state file (folder, prefix, active / handoff) and draw on \
             SessionMode",
        );
    }
    let accounts = hooks.join("accounts.tsx");
    let accounts_src = read(&accounts);
    for name in [
        "'StatusLine'",
        "loadColor",
        "fetchUsage",
        "resetClock",
        "accountsStep",
        "quotaResetAt",
        "await next(e)",
        "accountsStart",
        "registerAccounts",
        "'ai-dev-team:account'",
        "session.measure",
        "AI_DEV_TEAM_SWITCH",
    ] {
        if !accounts_src.contains(name) {
            c.problem(&accounts, format!("accounts module must carry {name}"));
        }
    }

    // the Windows scripts keep the steps the shell launcher and installer have
    let ps1: &[&str] = &[
        "auth login",
        "Junction",
        "HardLink",
        "$Mark",
        "--resume",
        "ai-dev-team-tool.exe",
        "'rename'",
        "Invoke-Names settle",
        "AI_DEV_TEAM_GLOBAL",
        "Update-Plugin 180",
        "$resumeFile",
        "AI_DEV_TEAM_RESTART_DELAY",
        "watch-limit",
        "$limiter",
    ];
    let install: &[&str] = &[
        "plugin install $Plugin --scope user",
        "ai-dev-team.ps1",
        "'User'",
        "-Uninstall",
    ];
    for (path, names) in [
        (root.join("scripts").join("ai-dev-team.ps1"), ps1),
        (root.join("install.ps1"), install),
    ] {
        keeps(
            c,
            &path,
            names,
            &format!("Windows script must keep {}", py_tuple(names)),
        );
    }

    // pause and continue keep the paused-run contract
    let skills = c.skills();
    let pause: &[&str] = &[
        "pause.sh commit",
        "pause.sh push",
        "--commit",
        "--push",
        "## Paused",
        "resume:",
        "merged unfinished:",
    ];
    let cont: &[&str] = &[
        "## Paused",
        "resume:",
        "ai-dev-team:dev-team",
        "merged unfinished:",
    ];
    let resume: &[&str] = &["## Paused", "merged unfinished:"];
    for (path, names) in [
        (skills.join("pause").join("SKILL.md"), pause),
        (skills.join("continue").join("SKILL.md"), cont),
        (skills.join("dev-team").join("SKILL.md"), resume),
    ] {
        keeps(c, &path, names, &format!("must keep {}", py_tuple(names)));
    }
}

fn py_tuple(names: &[&str]) -> String {
    let inner = names
        .iter()
        .map(|n| crate::repr(n))
        .collect::<Vec<_>>()
        .join(", ");
    format!("({inner})")
}
