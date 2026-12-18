use crate::{
    file_url, output, output_within, q, read, repr, repr_list, tail, walk, which, Checker, Out,
    TempDir,
};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, SystemTime};

fn write(path: &Path, text: impl AsRef<[u8]>) {
    if let Some(dir) = path.parent() {
        let _ = fs::create_dir_all(dir);
    }
    let _ = fs::write(path, text);
}

/// A shell command with git's identity fixed and the user's git settings and GIT_* variables left out.
fn sh(cmd: &str, cwd: &Path) -> Out {
    let mut command = Command::new("sh");
    command.arg("-c").arg(cmd).current_dir(cwd);
    for (key, _) in std::env::vars_os() {
        if key.to_string_lossy().starts_with("GIT_") {
            command.env_remove(&key);
        }
    }
    command.envs([
        ("GIT_AUTHOR_NAME", "t"),
        ("GIT_AUTHOR_EMAIL", "t@e"),
        ("GIT_COMMITTER_NAME", "t"),
        ("GIT_COMMITTER_EMAIL", "t@e"),
        ("GIT_CONFIG_GLOBAL", "/dev/null"),
        ("GIT_CONFIG_NOSYSTEM", "1"),
    ]);
    output(&mut command)
}

fn bash(script: &Path, args: &[&str]) -> Command {
    let mut command = Command::new("bash");
    command.arg(script).args(args);
    command
}

/// Files under `dir`, relative and sorted.
fn files_under(dir: &Path) -> Vec<String> {
    let mut left: Vec<String> = walk(dir)
        .iter()
        .filter_map(|p| p.strip_prefix(dir).ok())
        .map(|p| p.display().to_string())
        .collect();
    left.sort();
    left
}

pub fn check(c: &mut Checker) {
    notes_and_verdicts(c);
    clean_task(c);
    disk_fix(c);
    prune_caches(c);
    prune_archives(c);
    pause(c);
    review_coverage(c);
    run_heavy(c);
    team_tools(c);
}

// rule-checks.sh notes-table — one row per rule ID (PACK-n or PACK-<letter>n), never a pack; expected IDs checked
fn notes_and_verdicts(c: &mut Checker) {
    let rule_checks = c.tools_dir().join("rule-checks.sh");
    let head = "## Rule compliance\n| Rule | Status | Evidence |\n|---|---|---|\n";
    let cases: Vec<(String, Vec<&str>, i32)> = vec![
        (
            format!("{head}| AC-R1 | pass | t1 |\n| SEC-R2 | pass | t2 |\n| BASE-1 | pass | t3 |\n\nn-a: BASE-2 (x), COST-1 not run\n"),
            vec!["BASE-1..2", "COST-1", "AC-R1", "SEC-R2"],
            0,
        ),
        (format!("{head}| AC-R1 | pass | t1 |\n"), vec!["AC-R1..2"], 1),
        (format!("{head}| BASE | pass | all |\n"), vec![], 1),
        (format!("{head}| AC-R | pass | t1 |\n"), vec![], 1),
        (format!("{head}| SEC-R2 | pass | t1 |\n\nn-a: SEC-R2\n"), vec![], 1),
        (format!("{head}| AC-1 | pass | t1 |\n"), vec!["BASE"], 64),
        (format!("{head}| AC-1 | pass | t1 |\n"), vec!["AC-"], 64),
        ("## Rule compliance\n\n## Self-review\n- ok\n".to_string(), vec![], 1),
    ];
    let tmp = TempDir::new();
    for (n, (text, args, expected)) in cases.iter().enumerate() {
        let path = tmp.path().join(format!("n{n}.md"));
        write(&path, text);
        let path_s = path.display().to_string();
        let code = output(&mut bash(
            &rule_checks,
            &[&["notes-table", path_s.as_str()][..], args].concat(),
        ))
        .code;
        if code != *expected {
            c.problem(
                &rule_checks,
                format!("notes-table case {n} should exit {expected}, got {code}"),
            );
        }
    }
    // COST-31: developer notes need ## Failure cases besides ## Rule compliance and ## Self-review
    let dev = [
        (format!("{head}## Self-review\n- ok\n"), 1),
        (
            format!("## Failure cases\n- n-a: x\n{head}## Self-review\n- ok\n"),
            0,
        ),
    ];
    for (n, (text, expected)) in dev.iter().enumerate() {
        let path = tmp.path().join(format!("dev{n}.md"));
        write(&path, text);
        let code = output(&mut bash(
            &rule_checks,
            &["verdict-gate", "developer", &path.display().to_string()],
        ))
        .code;
        if code != *expected {
            c.problem(
                &rule_checks,
                format!("verdict-gate developer case {n} should exit {expected}, got {code}"),
            );
        }
    }
    // a reviewer verdict: the checklist's own `[major] file:line` finding format counts, and a Files read table
    // holding only its header row is no list
    let files = "## Files read\n| File | Status |\n|---|---|\n";
    let rev = [
        (format!("APPROVED\n[major] src/a.ts:12 — x\n{files}| src/a.ts | read |\n## Rule check\n| a | b |\n"), 1),
        (format!("APPROVED\n{files}## Rule check\n| a | b |\n"), 1),
        (format!("APPROVED\n[minor] src/a.ts:3 — x\n{files}| src/a.ts | read |\n## Rule check\n| a | b |\n"), 0),
    ];
    for (n, (text, expected)) in rev.iter().enumerate() {
        let path = tmp.path().join(format!("rev{n}.md"));
        write(&path, text);
        let code = output(&mut bash(
            &rule_checks,
            &["verdict-gate", "reviewer", &path.display().to_string()],
        ))
        .code;
        if code != *expected {
            c.problem(
                &rule_checks,
                format!("verdict-gate reviewer case {n} should exit {expected}, got {code}"),
            );
        }
    }
}

// COST-22 clean-task: deletes only the task's build output, refuses bad ids and a repository root
fn clean_task(c: &mut Checker) {
    let rule_checks = c.tools_dir().join("rule-checks.sh");
    let tmp = TempDir::new();
    let ws = tmp.path();
    for rel in [
        "02_tasks.md",
        "qa-artifacts/T7/target/a",
        "qa-artifacts/T7/target-qc/a",
        "qa-artifacts/T7/CACHEDIR.TAG",
        "qa-artifacts/T7/debug/.fingerprint/a",
        "qa-artifacts/T7/tmp/harness.sh",
        "qa-artifacts/T7/qc/target/CACHEDIR.TAG",
        "qa-artifacts/T7/qc/run.log",
        "qa-artifacts/T7/debuglogs/a",
        "qa-artifacts/T7-r2/build/b",
        "qa-artifacts/T7-qc/target/b",
        "qa-artifacts/T7/shot.png",
        "qa-artifacts/T7-3/target/c",
        "qa-artifacts/T8/target/c",
    ] {
        write(&ws.join(rel), "x");
    }
    let ws_s = ws.display().to_string();
    let code = output(&mut bash(&rule_checks, &["clean-task", &ws_s, "T7"])).code;
    let left = files_under(ws);
    let expected = [
        "02_tasks.md",
        "qa-artifacts/T7-3/target/c",
        "qa-artifacts/T7/debuglogs/a",
        "qa-artifacts/T7/qc/run.log",
        "qa-artifacts/T7/shot.png",
        "qa-artifacts/T7/tmp/harness.sh",
        "qa-artifacts/T8/target/c",
    ];
    if code != 0 || left != expected {
        c.problem(
            &rule_checks,
            format!(
                "clean-task T7 should remove only T7's build output, exit {code}, left {}",
                repr_list(&left)
            ),
        );
    }
    if output(&mut bash(&rule_checks, &["clean-task", &ws_s, "../T8"])).code != 64 {
        c.problem(
            &rule_checks,
            "clean-task must refuse a task id with a path in it",
        );
    }
    let repo = TempDir::new();
    write(&repo.path().join(".ai-dev-team/workspace/02_tasks.md"), "x");
    let repo_s = repo.path().display().to_string();
    if output(&mut bash(&rule_checks, &["clean-task", &repo_s, "T7"])).code != 64 {
        c.problem(
            &rule_checks,
            "clean-task must refuse a repository root given in place of $TEAM_WS",
        );
    }
}

fn set_age(path: &Path, minutes: u64) {
    let old = SystemTime::now() - Duration::from_secs(minutes * 60);
    if let Ok(f) = fs::File::open(path) {
        let _ = f.set_times(fs::FileTimes::new().set_accessed(old).set_modified(old));
    }
}

// COST-22 disk --fix: frees only idle output of --no-ff merged worktrees and archived tasks
fn disk_fix(c: &mut Checker) {
    let rule_checks = c.tools_dir().join("rule-checks.sh");
    let tmp = TempDir::new();
    let git = |args: &[&str], cwd: &Path| -> bool {
        output(
            Command::new("git")
                .args(["-c", "user.email=t@t", "-c", "user.name=t"])
                .args(args)
                .current_dir(cwd),
        )
        .code
            == 0
    };
    let big = |path: &Path, age_min: u64| {
        write(path, vec![b'x'; 2 * 1024 * 1024]);
        for p in path.ancestors().take(4) {
            set_age(p, age_min);
        }
    };
    let repo = tmp.path().join("workspace_x").join("main");
    let parent = repo.parent().unwrap().to_path_buf();
    write(&repo.join(".gitignore"), "target/\nnode_modules/\n");
    let mut ok = git(&["init", "-q", "-b", "main"], &repo)
        && git(&["add", "."], &repo)
        && git(&["commit", "-qm", "init"], &repo);
    for name in ["done", "fresh", "new"] {
        ok = ok
            && git(
                &["worktree", "add", "-q", &format!("../{name}"), "-b", name],
                &repo,
            );
    }
    for name in ["done", "fresh"] {
        let wt = parent.join(name);
        write(&wt.join(format!("{name}.txt")), name);
        ok = ok
            && git(&["add", &format!("{name}.txt")], &wt)
            && git(&["commit", "-qm", name], &wt)
            && git(
                &[
                    "merge",
                    "-q",
                    "--no-ff",
                    "-m",
                    &format!("merge {name}"),
                    name,
                ],
                &repo,
            );
    }
    if !ok {
        c.problem(
            &rule_checks,
            "disk --fix: could not set up the test repository",
        );
        return;
    }
    let lock = tmp.path().join("lock");
    let repo_s = repo.display().to_string();
    let run = |args: &[&str]| {
        let mut cmd = bash(
            &rule_checks,
            &[&["disk", repo_s.as_str()][..], args].concat(),
        );
        cmd.env("AI_DEV_TEAM_LOCK", &lock)
            .env("AI_DEV_TEAM_DISK_MIN_MB", "1");
        output(&mut cmd)
    };
    for (rel, age) in [
        ("done/target/a", 120),
        ("fresh/target/a", 1),
        ("new/node_modules/a", 120),
    ] {
        big(&parent.join(rel), age);
    }
    #[cfg(unix)]
    let _ = std::os::unix::fs::symlink(
        parent.join("new").join("node_modules"),
        parent.join("done").join("node_modules"),
    );
    big(
        &repo.join(".ai-dev-team/workspace/qa-artifacts/T1/target/a"),
        120,
    );
    big(
        &repo.join(".ai-dev-team/workspace_old/qa-artifacts/T1/target/a"),
        120,
    );
    let res = run(&["1", "--fix"]);
    let want = [
        ("done/target", false),
        ("fresh/target", true),
        ("new/node_modules", true),
        ("done/node_modules", true),
        ("main/.ai-dev-team/workspace/qa-artifacts/T1/target", true),
        (
            "main/.ai-dev-team/workspace_old/qa-artifacts/T1/target",
            false,
        ),
    ];
    let exists: Vec<(&str, bool)> = want
        .iter()
        .map(|(rel, _)| (*rel, parent.join(rel).exists()))
        .collect();
    if exists != want || res.code != 1 {
        let shown: Vec<String> = exists
            .iter()
            .map(|(k, v)| format!("{}: {}", repr(k), if *v { "True" } else { "False" }))
            .collect();
        c.problem(
            &rule_checks,
            format!(
                "disk --fix should free only merged, idle output and report the kept folders (exit 1): exit {}, {{{}}}\n{}",
                res.code,
                shown.join(", "),
                res.stdout
            ),
        );
    }
    let ws = repo.join(".ai-dev-team/workspace");
    write(
        &ws.join("02_tasks.md"),
        "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n| T2 | b | fix |\n\n## Notes\n| T2 | part | done |\n",
    );
    big(&ws.join("qa-artifacts/T1/target-qc/a"), 120);
    big(&ws.join("qa-artifacts/T2/target-qc/a"), 120);
    let res = run(&["999999", "--fix"]);
    let kept: Vec<bool> = ["T1/target", "T1/target-qc", "T2/target-qc"]
        .iter()
        .map(|rel| ws.join("qa-artifacts").join(rel).exists())
        .collect();
    if kept != [false, false, true] || res.code != 1 {
        c.problem(
            &rule_checks,
            format!(
                "disk --fix below the floor should delete only done tasks' build output: exit {}, kept {kept:?}\n{}",
                res.code, res.stdout
            ),
        );
    }
    if run(&["abc"]).code != 64 {
        c.problem(
            &rule_checks,
            "disk must refuse a floor that is not a number",
        );
    }
}

// COST-22 prune-caches: runs only the package managers' own prune commands (stubs, so no real cache is touched)
fn prune_caches(c: &mut Checker) {
    let rule_checks = c.tools_dir().join("rule-checks.sh");
    let tmp = TempDir::new();
    let log = tmp.path().join("calls");
    for tool in ["pnpm", "uv", "npm"] {
        let stub = tmp.path().join(tool);
        write(
            &stub,
            format!("#!/bin/sh\necho \"{tool} $*\" >> {}\n", log.display()),
        );
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&stub, fs::Permissions::from_mode(0o755));
        }
    }
    let mut cmd = bash(&rule_checks, &["prune-caches"]);
    cmd.env("PATH", format!("{}:/usr/bin:/bin", tmp.path().display()))
        .env("AI_DEV_TEAM_LOCK", tmp.path().join("lock"));
    let res = output(&mut cmd);
    let calls: Vec<String> = read(&log).lines().map(String::from).collect();
    if res.code != 0 || calls != ["pnpm store prune", "uv cache prune", "npm cache verify"] {
        c.problem(
            &rule_checks,
            format!(
                "prune-caches should run only the package managers' own prune: exit {}, {}",
                res.code,
                repr_list(&calls)
            ),
        );
    }
}

// COST-22 prune-archives: archives lose qa-artifacts/ and .task-base/, only the newest <keep> stay, the live
// workspace and any folder holding a Claude config are left alone
fn prune_archives(c: &mut Checker) {
    let rule_checks = c.tools_dir().join("rule-checks.sh");
    let tmp = TempDir::new();
    let st = tmp.path();
    let mut rels = vec![
        "workspace/qa-artifacts/T1/a.png".to_string(),
        "workspace/.task-base/T1".to_string(),
    ];
    for d in 1..5 {
        for f in ["02_tasks.md", "qa-artifacts/T1/a.png", ".task-base/T1"] {
            rels.push(format!("workspace_2026110{d}-1000/{f}"));
        }
    }
    rels.push("workspace_20261104-1000/qa-artifacts/M5/cfg/.claude.json".into());
    for rel in &rels {
        write(&st.join(rel), "x");
    }
    let st_s = st.display().to_string();
    let mut cmd = bash(&rule_checks, &["prune-archives", &st_s, "2"]);
    cmd.env_remove("CLAUDE_CONFIG_DIR");
    let code = output(&mut cmd).code;
    let left = files_under(st);
    let want = [
        "workspace/.task-base/T1",
        "workspace/qa-artifacts/T1/a.png",
        "workspace_20261103-1000/02_tasks.md",
        "workspace_20261104-1000/02_tasks.md",
        "workspace_20261104-1000/qa-artifacts/M5/cfg/.claude.json",
        "workspace_20261104-1000/qa-artifacts/T1/a.png",
    ];
    if code != 0 || left != want {
        c.problem(
            &rule_checks,
            format!("prune-archives 2 should keep two archives without generated output, exit {code}, left {}", repr_list(&left)),
        );
    }
    if output(&mut bash(&rule_checks, &["prune-archives", &st_s, "x"])).code != 64 {
        c.problem(
            &rule_checks,
            "prune-archives must refuse a keep count that is not a number",
        );
    }
}

// pause.sh: `commit` commits each checkout's work on its own branch and pushes nothing; `push` commits and pushes
// the current branch only (its unpushed commits too); a secret file is refused; nothing to do exits 1; a nested
// worktree or repository is never committed as a submodule link
fn pause(c: &mut Checker) {
    let script = c.tools_dir().join("pause.sh");
    let tmp = TempDir::new();
    let t = tmp.path();
    let pause = |action: &str, cwd: &Path| sh(&format!("bash {} {action}", q(&script)), cwd);
    sh(
        "git init -q --bare remote.git && git clone -q remote.git a",
        t,
    );
    let a = t.join("a");
    sh(
        "git checkout -q -b dev && echo one > f.txt && git add f.txt && git commit -qm init && git push -q -u origin dev \
         && git worktree add -q -b task-1 ../wt/t1 && echo w > ../wt/t1/n.txt && echo two >> f.txt && echo u > u.txt",
        &a,
    );
    sh("git worktree add -q -b t2 ../wt/t2 && rm -rf ../wt/t2", &a);
    sh("echo K=1 > .env", &a);
    let secret = pause("commit", &a);
    sh("rm .env", &a);
    let remote_before = sh("git ls-remote --heads origin", &a).stdout;
    let committed = pause("commit", &a);
    if secret.code != 2 || !secret.stderr.contains(".env") {
        c.problem(
            &script,
            format!(
                "pause.sh commit must refuse a secret file: {} {}",
                secret.code,
                repr(&secret.stderr)
            ),
        );
    }
    if committed.code != 0
        || !sh("git status --porcelain", &a).stdout.is_empty()
        || !sh("git status --porcelain", &t.join("wt").join("t1"))
            .stdout
            .is_empty()
        || !sh("git log -1 --format=%s", &a)
            .stdout
            .starts_with("ai-dev-team pause: WIP dev")
        || sh("git ls-remote --heads origin", &a).stdout != remote_before
        || !committed.stderr.contains("t2")
    {
        c.problem(
            &script,
            format!(
                "pause.sh commit must commit every checkout locally, push nothing and skip a gone worktree: {} {}",
                committed.code,
                repr(&committed.stderr)
            ),
        );
    }
    if pause("commit", &a).code != 1 {
        c.problem(
            &script,
            "pause.sh commit with nothing uncommitted must exit 1",
        );
    }
    let pushed = pause("push", &a);
    let heads = sh("git ls-remote --heads origin", &a).stdout;
    let head = sh("git rev-parse HEAD", &a).stdout.trim().to_string();
    if pushed.code != 0 || !heads.contains(&head) || heads.contains("task-1") {
        c.problem(
            &script,
            format!(
                "pause.sh push must push the current branch's unpushed commits and no worktree branch: {} {} {}",
                pushed.code,
                repr(&pushed.stderr),
                repr(&heads)
            ),
        );
    }
    sh("echo three >> f.txt", &a);
    let pushed = pause("push", &a);
    let head = sh("git rev-parse HEAD", &a).stdout.trim().to_string();
    if pushed.code != 0
        || !sh("git status --porcelain", &a).stdout.is_empty()
        || !sh("git ls-remote --heads origin dev", &a)
            .stdout
            .contains(&head)
    {
        c.problem(
            &script,
            format!(
                "pause.sh push must commit the work and push it: {} {}",
                pushed.code,
                repr(&pushed.stderr)
            ),
        );
    }
    sh(
        "git clone -q remote.git n && cd n && git checkout -q dev && git worktree add -q -b task-3 .worktrees/t3 \
         && git init -q inner && git -C inner commit -q --allow-empty -m x && echo n > n.txt",
        t,
    );
    let n = t.join("n");
    let run = pause("commit", &n);
    let links: Vec<String> = sh("git ls-tree -r HEAD", &n)
        .stdout
        .lines()
        .filter(|l| l.starts_with("160000"))
        .map(String::from)
        .collect();
    if run.code != 0 || !links.is_empty() {
        c.problem(
            &script,
            format!(
                "pause.sh must not commit a nested worktree or repository as a submodule link: {} {}",
                repr(&run.stderr),
                repr_list(&links)
            ),
        );
    }
}

// review-coverage lists only the task's files: team files committed meanwhile and files outside the given
// `-- <task files>` stay out; tracked-media --fix removes a non-ASCII name from the index
fn review_coverage(c: &mut Checker) {
    let rule_checks = c.tools_dir().join("rule-checks.sh");
    let rc = q(&rule_checks);
    let tmp = TempDir::new();
    let t = tmp.path();
    sh(
        &format!(
            "git init -q && mkdir -p src .ai-dev-team && echo a > src/a.ts && echo n > .ai-dev-team/b.md && git add -A \
             && git commit -qm init && bash {rc} task-base T1 && echo b >> src/a.ts && echo c > src/c.ts \
             && echo m >> .ai-dev-team/b.md && git add .ai-dev-team/b.md && git commit -qm team"
        ),
        t,
    );
    write(
        &t.join("rev.md"),
        "## Files read\n| File | Status |\n|---|---|\n| src/a.ts | read |\n",
    );
    let whole = sh(&format!("bash {rc} review-coverage T1 rev.md"), t);
    let scoped = sh(
        &format!("bash {rc} review-coverage T1 rev.md -- src/a.ts"),
        t,
    );
    if whole.stdout.contains(".ai-dev-team")
        || !whole.stdout.contains("src/c.ts")
        || scoped.code != 0
    {
        c.problem(
            &rule_checks,
            format!(
                "review-coverage must list only the task's files: {} {}",
                repr(&whole.stdout),
                repr(&scoped.stdout)
            ),
        );
    }
    sh(
        "echo x > '.ai-dev-team/ảnh.png' && git add -f .ai-dev-team",
        t,
    );
    let fixed = sh(&format!("bash {rc} tracked-media --fix"), t);
    if fixed.code != 0 || sh("git ls-files .ai-dev-team", t).stdout.contains(".png") {
        c.problem(
            &rule_checks,
            format!(
                "tracked-media --fix must untrack a non-ASCII name: {} {}",
                repr(&fixed.stdout),
                repr(&fixed.stderr)
            ),
        );
    }
}

// run-heavy.sh: the slot cap is machine-wide, so slots another project holds beyond the caller's own count
fn run_heavy(c: &mut Checker) {
    #[cfg(unix)]
    {
        use std::os::unix::io::AsRawFd;
        let script = c.tools_dir().join("run-heavy.sh");
        let tmp = TempDir::new();
        let mut cmd = bash(&script, &["true"]);
        cmd.current_dir(tmp.path())
            .env("AI_DEV_TEAM_LOCK", tmp.path().join("d.lock"))
            .env("AI_DEV_TEAM_MIN_DISK_GB", "999999")
            .env("AI_DEV_TEAM_DISK_WAIT", "0");
        let run = output_within(&mut cmd, 60);
        if run.code != 76 || !run.stderr.contains("BLOCKED") {
            c.problem(
                &script,
                format!(
                    "run-heavy.sh must refuse to start on a full disk with exit 76: {} {}",
                    run.code,
                    repr(&run.stderr)
                ),
            );
        }
        if which("flock").is_none() {
            return;
        }
        let lock = tmp.path().join("h.lock");
        let Ok(holder) = fs::File::create(format!("{}.2", lock.display())) else {
            return;
        };
        // SAFETY: flock on a descriptor this function owns; it is released when `holder` drops
        if unsafe { libc::flock(holder.as_raw_fd(), libc::LOCK_EX) } != 0 {
            return;
        }
        let mut cmd = bash(&script, &["true"]);
        cmd.current_dir(tmp.path())
            .env("AI_DEV_TEAM_LOCK", &lock)
            .env("AI_DEV_TEAM_SLOTS", "1")
            .env("AI_DEV_TEAM_LOCK_WAIT", "2")
            .env("AI_DEV_TEAM_MIN_DISK_GB", "0");
        let run = output_within(&mut cmd, 60);
        if run.code != 75 || !run.stderr.contains("slot 2/1") {
            c.problem(
                &script,
                format!(
                    "run-heavy.sh must count slots held beyond its own: {} {}",
                    run.code,
                    repr(&run.stderr)
                ),
            );
        }
        drop(holder);
    }
}

fn sorted_refs(c: &Checker, ext: &str) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = walk(&c.skills())
        .into_iter()
        .filter(|p| {
            crate::has_ext(p, ext)
                && p.parent()
                    .and_then(Path::file_name)
                    .is_some_and(|n| n == "references")
        })
        .collect();
    out.sort();
    out
}

// team tools: every script parses; overflow-check catches clipped text and touch targets below the fold
fn team_tools(c: &mut Checker) {
    let node = which("node");
    if let Some(node) = &node {
        let mut scripts = sorted_refs(c, "mjs");
        scripts.extend(sorted_refs(c, "js"));
        for script in scripts {
            let got = if crate::has_ext(&script, "mjs") {
                output_within(Command::new(node).arg("--check").arg(&script), 60)
            } else {
                // a Workflow script: an async function body with top-level await and return
                let body = "const AsyncFunction = (async () => {}).constructor; new AsyncFunction('args', 'agent', 'pipeline', \
                            'parallel', 'log', require('fs').readFileSync(process.argv[1], 'utf8').replace(/^export const meta/m, \
                            'const meta'))";
                output_within(Command::new(node).arg("-e").arg(body).arg(&script), 60)
            };
            if got.code != 0 {
                c.problem(
                    &script,
                    format!("does not parse: {}", crate::head(got.stderr.trim(), 300)),
                );
            }
        }
    }
    let Some(node) = node else { return };
    let overflow = c.tools_dir().join("overflow-check.mjs");
    let tmp = TempDir::new();
    let head = r#"<!doctype html><meta name="viewport" content="width=device-width"><body style="margin:0;font:16px sans-serif">"#;
    let bad = format!(
        "{head}{}{}{}{}",
        r#"<div id="nowrap" style="width:200px;overflow:hidden"><span style="white-space:nowrap">A very long label that never fits in two hundred pixels</span></div>"#,
        r#"<div id="card" style="height:40px;overflow:hidden;width:300px"><p style="margin:0">Card text that runs over several lines so the card cuts off the rest of it at the bottom edge.</p></div>"#,
        r#"<div id="wrapped" style="width:200px;height:40px;overflow:hidden;text-overflow:ellipsis">Wrapping text with an ellipsis that never shows because it wraps and is cut at the bottom instead.</div>"#,
        r#"<div style="height:1200px"></div><button id="tiny" style="width:20px;height:20px;padding:0;margin-left:100px">x</button>"#,
    );
    let good = format!(
        "{head}{}{}{}{}{}{}",
        r#"<div style="width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">A very long label truncated with an ellipsis the right way</div>"#,
        r#"<p style="width:200px;margin:0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">Clamped text over many lines that goes on and on and on and on and on and on.</p>"#,
        r#"<div style="width:300px;overflow:hidden"><div style="display:flex;width:900px"><div style="width:300px">Slide one</div><div style="width:300px">Slide two</div></div></div>"#,
        r##"<a href="#main" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0">Skip to content</a>"##,
        r#"<span style="position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap">Screen reader only label</span>"#,
        r#"<div style="height:1200px"></div><button style="width:48px;height:48px;margin-left:100px">ok</button>"#,
    );
    let bad_path = tmp.path().join("bad.html");
    let good_path = tmp.path().join("good.html");
    write(&bad_path, bad);
    write(&good_path, good);
    let (bad_url, good_url) = (file_url(&bad_path), file_url(&good_path));
    let got = output_within(
        Command::new(&node)
            .arg(&overflow)
            .args([
                "--widths",
                "360",
                "--scale",
                "1",
                "--touch",
                "44",
                "--verbose",
                &bad_url,
                &good_url,
            ])
            .current_dir(tmp.path()),
        180,
    );
    // exit 2: Playwright is not installed on this machine, nothing to test
    if got.code == 2 {
        return;
    }
    let lines: Vec<&str> = got.stdout.lines().collect();
    let bad_lines: Vec<&str> = lines
        .iter()
        .copied()
        .filter(|l| l.contains(&bad_url))
        .collect();
    for needle in [
        "clipped-horizontally div#nowrap",
        "clipped-vertically div#card",
        "clipped-vertically div#wrapped",
        "touch-target-under-44px button#tiny",
    ] {
        if !bad_lines.iter().any(|l| l.contains(needle)) {
            c.problem(
                &overflow,
                format!(
                    "overflow-check must report {}: {} {} {}",
                    repr(needle),
                    got.code,
                    repr(&tail(&got.stdout, 600)),
                    repr(&tail(&got.stderr, 300))
                ),
            );
        }
    }
    if got.code != 1
        || lines
            .iter()
            .any(|l| l.contains(&good_url) && !l.contains(" ok "))
    {
        c.problem(
            &overflow,
            format!(
                "overflow-check must pass ellipsis, line-clamp, hidden slides and a big target below the fold, and exit 1 \
                 for the bad page: {} {}",
                got.code,
                repr(&tail(&got.stdout, 600))
            ),
        );
    }
}
