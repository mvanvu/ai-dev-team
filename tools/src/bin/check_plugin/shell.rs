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
    pause_push(c);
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
// the current branch (its unpushed commits too); a secret file is refused; nothing to do exits 1; a nested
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

// `push` merges the named branches into the active one, pushes it, then deletes what the pushed commit holds; every
// refusal, conflict or failed push leaves branches, worktrees and local files where they are
fn pause_push(c: &mut Checker) {
    let script = c.tools_dir().join("pause.sh");
    let tmp = TempDir::new();
    let t = tmp.path();
    let push = |cwd: &Path, names: &str| sh(&format!("bash {} push {names}", q(&script)), cwd);
    // clone `<name>` on dev with a worktree `<name>-<task>` per task, each holding one uncommitted file
    let repo = |name: &str, tasks: &[&str]| {
        let mut cmd = format!(
            "git init -q --bare {name}.git && git clone -q {name}.git {name} 2>/dev/null && cd {name} \
             && git checkout -q -b dev && printf '.env\\nnotes.txt\\ntarget/\\n' > .gitignore && echo one > f.txt \
             && git add . && git commit -qm init && git push -q -u origin dev"
        );
        for task in tasks {
            cmd += &format!(
                " && git worktree add -q -b {task} ../{name}-{task} && echo {task} > ../{name}-{task}/{task}.txt"
            );
        }
        let made = sh(&cmd, t);
        assert!(
            made.code == 0,
            "pause.sh test repository {name}: {}",
            made.stderr
        );
        t.join(name)
    };
    let state = |cwd: &Path| {
        sh(
            "git for-each-ref refs/heads; git ls-remote --heads origin; git worktree list; git status --porcelain",
            cwd,
        )
        .stdout
    };
    let mut check = |ok: bool, what: &str, run: &Out| {
        if !ok {
            c.problem(
                &script,
                format!(
                    "pause.sh push must {what}: {} {} {}",
                    run.code,
                    repr(&run.stdout),
                    repr(&run.stderr)
                ),
            );
        }
    };
    let has = |cwd: &Path, branch: &str| {
        sh(
            &format!("git rev-parse -q --verify refs/heads/{branch}"),
            cwd,
        )
        .code
            == 0
    };
    let on_remote = |cwd: &Path, branch: &str| {
        !sh(&format!("git ls-remote origin refs/heads/{branch}"), cwd)
            .stdout
            .is_empty()
    };
    let synced = |cwd: &Path| {
        sh(
            "test \"$(git rev-parse HEAD)\" = \"$(git ls-remote origin refs/heads/dev | cut -f1)\"",
            cwd,
        )
        .code
            == 0
    };

    let a = repo("a", &["t1", "t2", "t3", "t4", "t9"]);
    sh(
        "git push -q origin t1 && git push -q origin t3 && git clone -q -b t3 ../a.git ../other && cd ../other \
         && git commit -q --allow-empty -m extra && git push -q origin t3",
        &a,
    );
    sh(
        "mkdir ../a-t1/target && echo o > ../a-t1/target/o && echo K=1 > ../a-t4/.env && ln -s \"$PWD/f.txt\" ../a-t3/dep \
         && git -C ../a-t2 add . && git -C ../a-t2 commit -qm t2 && git worktree remove ../a-t2 && echo two >> f.txt \
         && mkdir hooks && printf '#!/bin/sh\\nexit 1\\n' | tee hooks/pre-merge-commit hooks/commit-msg hooks/pre-commit \
         >/dev/null && chmod +x hooks/* && git config core.hooksPath \"$PWD/hooks\" && echo hooks >> .git/info/exclude",
        &a,
    );
    let run = push(&a, "t1 t2 t3 t4");
    let subjects = sh("git log --first-parent --merges --format=%s", &a).stdout;
    check(
        run.code == 0
            && synced(&a)
            && subjects.lines().count() == 4
            && ["t1.txt", "t2.txt", "t3.txt", "t4.txt"]
                .iter()
                .all(|f| a.join(f).is_file()),
        "merge every named branch with its uncommitted work, one merge commit each, and push, whatever the hooks say",
        &run,
    );
    let merge = sh("git log -1 --merges --format=%h --grep=t1", &a).stdout;
    check(
        run.stdout
            .lines()
            .any(|l| l.contains("t1") && l.contains(merge.trim())),
        "print each branch with its merge commit",
        &run,
    );
    check(
        ["t1", "t2", "t3", "t4"].iter().all(|b| !has(&a, b))
            && !t.join("a-t1").exists()
            && !t.join("a-t3").exists(),
        "delete the merged branches and their worktrees, build output and links into the main checkout included",
        &run,
    );
    check(
        t.join("a-t4/.env").is_file() && run.stdout.contains("a-t4") && run.stdout.contains(".env"),
        "keep and name a worktree folder that holds an ignored .env",
        &run,
    );
    check(
        !on_remote(&a, "t1") && on_remote(&a, "t3") && !a.join("dep").exists(),
        "delete a remote copy only when the pushed commit holds it, and commit no link into the main checkout",
        &run,
    );
    check(
        has(&a, "t9")
            && t.join("a-t9").is_dir()
            && !a.join("t9.txt").exists()
            && sh("git status --porcelain", &t.join("a-t9"))
                .stdout
                .contains("t9.txt")
            && run
                .stdout
                .lines()
                .any(|l| l.contains("left local: t9") && l.contains("uncommitted")),
        "commit nothing in an unnamed worktree and name it with its uncommitted changes",
        &run,
    );
    let run = push(&a, "");
    check(run.code == 1, "exit 1 with nothing left to do", &run);
    sh("git branch late HEAD", &a);
    let run = push(&a, "late");
    check(
        run.code == 0 && !has(&a, "late"),
        "clean up a branch that is already merged and pushed",
        &run,
    );
    let run = push(&a, "late t1");
    check(
        run.code == 2 && run.stderr.contains("late"),
        "still refuse a deleted name no pause merged",
        &run,
    );
    let run = push(&a, "t1");
    check(
        run.code == 0 && run.stdout.contains(merge.trim()),
        "take a name an earlier push merged and deleted as done, with its merge commit",
        &run,
    );
    sh("git branch t1 HEAD", &a);
    let run = push(&a, "t1");
    check(
        run.code == 0 && run.stdout.contains(merge.trim()) && !has(&a, "t1"),
        "print the merge commit of a merged branch that took the active branch in since",
        &run,
    );
    let before = state(&a);
    for bad in ["nope", "dev", "t9 --all"] {
        let run = push(&a, bad);
        check(
            run.code == 2 && state(&a) == before,
            "refuse a name that is no local branch or the active one",
            &run,
        );
    }

    let b = repo("b", &["t1", "t2"]);
    sh("echo mine > ../b-t2/f.txt && echo main > f.txt", &b);
    let run = push(&b, "t1 t2");
    check(
        run.code == 3
            && run.stderr.contains("t2")
            && run.stderr.contains("f.txt")
            && !synced(&b)
            && has(&b, "t1")
            && t.join("b-t1").is_dir()
            && t.join("b-t2").is_dir()
            && sh(
                "git status --porcelain; git rev-parse -q --verify MERGE_HEAD",
                &b,
            )
            .stdout
            .is_empty(),
        "abort a conflict with exit 3 naming branch and files, pushing and deleting nothing",
        &run,
    );
    sh("git merge -q dev", &t.join("b-t2"));
    let before = state(&b);
    let run = push(&b, "t1 t2");
    check(
        run.code == 2 && state(&b) == before,
        "refuse while a named worktree is in the middle of a merge",
        &run,
    );
    sh(
        "echo both > f.txt && git add f.txt && git commit -q --no-edit",
        &t.join("b-t2"),
    );
    let run = push(&b, "t1 t2");
    check(
        run.code == 0 && synced(&b) && !has(&b, "t1") && !has(&b, "t2") && !t.join("b-t2").exists(),
        "carry on after the conflict is resolved in the worktree",
        &run,
    );

    let d = repo("d", &["t1"]);
    sh(
        "git clone -q -b dev ../d.git ../ahead && cd ../ahead && git commit -q --allow-empty -m x && git push -q",
        &d,
    );
    let before = state(&d);
    let run = push(&d, "t1");
    check(
        run.code == 2 && state(&d) == before,
        "refuse when the remote branch is ahead, changing nothing",
        &run,
    );

    let e = repo("e", &["t1"]);
    let hook = t.join("e.git/hooks/pre-receive");
    write(&hook, "#!/bin/sh\nexit 1\n");
    sh("chmod +x e.git/hooks/pre-receive", t);
    let run = push(&e, "t1");
    check(
        run.code == 4 && has(&e, "t1") && t.join("e-t1").is_dir() && e.join("t1.txt").is_file(),
        "delete nothing and keep the local merge when the push is rejected",
        &run,
    );
    let _ = fs::remove_file(&hook);
    let merged = sh("git log -1 --merges --format=%h", &e).stdout;
    // the remote's hook stands in for a process that still writes in the worktree while the push runs
    write(
        &t.join("e.git/hooks/post-receive"),
        format!("#!/bin/sh\necho late > {}\n", q(&t.join("e-t1/late.txt"))),
    );
    sh("chmod +x e.git/hooks/post-receive", t);
    let run = push(&e, "t1");
    check(
        run.code == 0
            && synced(&e)
            && has(&e, "t1")
            && t.join("e-t1/late.txt").is_file()
            && run.stdout.contains("late.txt")
            && run.stdout.contains(merged.trim()),
        "print the merge commit on a rerun too, and keep a worktree and its branch when a file was written there late",
        &run,
    );
    let _ = fs::remove_file(t.join("e.git/hooks/post-receive"));
    let run = push(&e, "t1");
    check(
        run.code == 0 && synced(&e) && !has(&e, "t1") && e.join("late.txt").is_file(),
        "take the late file along on the next run",
        &run,
    );

    let g = repo("g", &["t1", "t2"]);
    sh(
        "echo team > ../g-t1/notes.txt && git -C ../g-t1 add -f notes.txt && git -C ../g-t1 commit -qm x && echo private > notes.txt \
         && mkdir ../g-t2/target && echo x > ../g-t2/target/x && git -C ../g-t2 add -f target/x && git -C ../g-t2 commit -qm x && echo local > target",
        &g,
    );
    sh("echo target >> .git/info/exclude", &g);
    for (task, file, text) in [("t1", "notes.txt", "private"), ("t2", "target", "local")] {
        let run = push(&g, task);
        check(
            run.code == 2
                && run.stderr.contains(file)
                && read(&g.join(file)).trim() == text
                && has(&g, task)
                && t.join(format!("g-{task}")).is_dir(),
            "refuse a merge that would write over an ignored file of the main checkout",
            &run,
        );
    }

    let h = repo("h", &["t1"]);
    write(
        &t.join("h.git/hooks/pre-receive"),
        "#!/bin/sh\nwhile read old new ref; do case $new in *[!0]*) ;; *) exit 1 ;; esac; done\n",
    );
    sh(
        "chmod +x ../h.git/hooks/pre-receive && git push -q origin t1",
        &h,
    );
    let run = push(&h, "t1");
    check(
        run.code == 5 && synced(&h) && has(&h, "t1"),
        "exit 5 when the branch is pushed but a clean-up step failed",
        &run,
    );

    let k = repo("k", &["t1", "t2", "t9"]);
    sh(
        "git worktree add -q --detach ../k-loose && echo l > ../k-loose/l.txt && echo base > g.txt && git add g.txt \
         && git commit -qm g && for w in t1 t9; do echo $w > ../k-$w/g.txt && git -C ../k-$w add . \
         && git -C ../k-$w commit -qm $w; done; git -C ../k-t1 rebase dev; git -C ../k-t9 merge dev",
        &k,
    );
    let before = state(&k);
    let run = push(&k, "t1");
    check(
        run.code == 2 && run.stderr.contains("t1") && state(&k) == before,
        "refuse a branch whose rebase is in progress, changing nothing",
        &run,
    );
    let marked = "git log -1 --format=%h; git rev-parse MERGE_HEAD; git status --porcelain";
    let before = sh(marked, &t.join("k-t9")).stdout;
    let run = push(&k, "t2");
    check(
        run.code == 0
            && sh(marked, &t.join("k-t9")).stdout == before
            && run.stdout.contains("left local: t9")
            && run.stdout.lines().any(|l| l.contains("left local") && l.contains("k-loose")),
        "leave an unnamed worktree in the middle of a merge as it is, and name a detached one with changes",
        &run,
    );
    sh("echo more > more.txt", &k);
    let run = push(&k, "");
    check(
        run.code == 0 && run.stdout.contains("k-loose"),
        "name a detached worktree with changes when no branch is given",
        &run,
    );

    let m = repo("m", &["t1", "t2", "t3"]);
    sh(
        "echo K=1 > ../m-t1/.env && git -C ../m-t1 add -f . && git -C ../m-t1 commit -qm env \
         && git -C ../m-t1 rm -q --cached .env && git -C ../m-t1 commit -qm gone \
         && mkdir ../m-t2/café && echo k > ../m-t2/café/prod.pem \
         && echo K=some-long-value-to-keep-the-rename > ../m-t3/.env.example && git -C ../m-t3 add . \
         && git -C ../m-t3 commit -qm example && mv ../m-t3/.env.example ../m-t3/.env.local && git branch bare t1",
        &m,
    );
    let before = state(&m);
    for (names, file) in [
        ("t1", ".env"),
        ("bare", ".env"),
        ("t2", "prod.pem"),
        ("t3", ".env.local"),
    ] {
        let run = push(&m, names);
        check(
            run.code == 2 && run.stderr.contains(file) && state(&m) == before,
            "refuse a secret file in a renamed or non-ASCII path or in an unpushed commit, changing nothing",
            &run,
        );
    }
    sh("git config --add ai-dev-team.pauseAllow café/prod.pem", &m);
    let run = push(&m, "t2");
    check(
        run.code == 0 && m.join("café/prod.pem").is_file(),
        "let a file through that the repository's pauseAllow setting names",
        &run,
    );

    let n = repo("n", &["t1", "t2"]);
    sh(
        "ln -s \"$PWD/f.txt\" ../n-t1/dep && ln -s \"$PWD/f.txt\" ../n-t2/dep",
        &n,
    );
    sh(&format!("bash {} commit", q(&script)), &n);
    sh("git worktree remove ../n-t2", &n);
    let before = state(&n);
    let run = push(&n, "t2");
    check(
        run.code == 2 && run.stderr.contains("dep") && state(&n) == before,
        "refuse a branch without a worktree that holds a link into the main checkout",
        &run,
    );
    let run = push(&n, "t1");
    check(
        run.code == 0
            && n.join("t1.txt").is_file()
            && !n.join("dep").exists()
            && !t.join("n-t1").exists(),
        "take a link into the main checkout out of a branch that already committed it",
        &run,
    );

    let p = repo("p", &["t1", "t2", "t3"]);
    sh(
        "for w in t1 t2 t3; do echo own-$w > ../p-$w/dep-$w; done; \
         cd ../p-t2 && mkdir dir && echo own > dir/x && cd ../p && for w in t1 t2 t3; do git -C ../p-$w add . \
         && git -C ../p-$w commit -qm own; done; for f in p-t1/dep-t1 p-t2/dir p-t3/dep-t3; do rm -r ../$f \
         && ln -s \"$PWD/f.txt\" ../$f; done; git -C ../p-t3 commit -qam link && echo more > ../p-t3/more.txt",
        &p,
    );
    let own = |files: &[(&str, &str)]| {
        files.iter().all(|(f, text)| {
            !p.join(f).is_symlink() && p.join(f).is_file() && read(&p.join(f)).trim() == *text
        })
    };
    let run = push(&p, "t1 t2");
    check(
        run.code == 0
            && synced(&p)
            && ["t1", "t2"]
                .iter()
                .all(|w| !has(&p, w) && !t.join(format!("p-{w}")).exists())
            && own(&[("dep-t1", "own-t1"), ("dir/x", "own")]),
        "keep what a branch committed itself at a path that is now a link into the main checkout",
        &run,
    );
    let before = state(&p);
    let run = push(&p, "t3");
    check(
        run.code == 2 && run.stderr.contains("dep-t3") && state(&p) == before,
        "refuse a committed link into the main checkout over a path the branch changed itself, changing nothing",
        &run,
    );
    sh("rm ../p-t3/dep-t3 && echo own-t3 > ../p-t3/dep-t3", &p);
    let run = push(&p, "t3");
    check(
        run.code == 0 && synced(&p) && !has(&p, "t3") && own(&[("dep-t3", "own-t3")]),
        "take the branch once the link is replaced as the refusal says",
        &run,
    );

    let u = repo("u", &[]);
    sh(
        "git init -q -b main ../ulib && git -C ../ulib commit -q --allow-empty -m l1 && git config protocol.file.allow always \
         && git -c protocol.file.allow=always submodule --quiet add ../ulib lib && mkdir cfg && echo one > cfg/a \
         && git add . && git commit -qm base && git push -q && for w in t1 t2 t3; do git worktree add -q -b $w ../u-$w \
         && echo $w > ../u-$w/$w.txt; done; git -C ../u-t1 add . && git -C ../u-t1 commit -qm work && rm -r ../u-t1/cfg ../u-t1/lib && ln -s \"$PWD/cfg\" \"$PWD/lib\" ../u-t1 \
         && git -C ../u-t1 add . && git -C ../u-t1 commit -qm links && git -C ../ulib commit -q --allow-empty -m l2 \
         && git -C lib pull -q origin main && echo two > cfg/a && git commit -qam two && git -C ../u-t1 merge -q -s ours dev",
        &u,
    );
    let current = || {
        sh(
            "test \"$(git show HEAD:cfg/a)\" = two && test \"$(git rev-parse HEAD:lib)\" = \"$(git -C ../ulib rev-parse main)\"",
            &u,
        )
        .code
            == 0
    };
    let gone = |run: &Out, task: &str| {
        !has(&u, task)
            && u.join(format!("{task}.txt")).is_file()
            && (!t.join(format!("u-{task}")).exists()
                || run.stdout.contains(&format!(
                    "kept folder {}",
                    t.join(format!("u-{task}")).display()
                )))
    };
    let run = push(&u, "t1");
    check(
        run.code == 0 && synced(&u) && current() && gone(&run, "t1"),
        "keep the active branch's folder and submodule commit where a merged branch committed only a link to them",
        &run,
    );
    sh(
        "rm -r ../u-t2/lib && ln -s \"$PWD/lib\" ../u-t2 && cd ../u-t3 \
         && git -c protocol.file.allow=always submodule --quiet update --init && echo edit > lib/edit.txt",
        &u,
    );
    let run = push(&u, "t2");
    check(
        run.code == 0 && synced(&u) && current() && gone(&run, "t2"),
        "delete a branch whose worktree links a submodule into the main checkout",
        &run,
    );
    let run = push(&u, "t3");
    check(
        run.code == 0
            && has(&u, "t3")
            && t.join("u-t3/lib/edit.txt").is_file()
            && run.stdout.contains("lib"),
        "keep a branch whose worktree has edits inside a submodule folder",
        &run,
    );

    let v = repo("v", &[]);
    sh(
        "git init -q -b main ../vlib && git -C ../vlib commit -q --allow-empty -m l1 \
         && git -c protocol.file.allow=always submodule --quiet add ../vlib lib && mkdir -p cfg pkg/sub && echo one > cfg/a \
         && echo x > pkg/sub/x && git add . && git commit -qm base && git push -q && echo .worktrees >> .git/info/exclude \
         && ln -s . ../via && for w in t1 t3 t4; do git worktree add -q -b $w ../v-$w; done \
         && git worktree add -q -b t2 .worktrees/t2",
        &v,
    );
    let mode = |path: &str| {
        sh(&format!("git ls-tree HEAD {path}"), &v)
            .stdout
            .chars()
            .take(6)
            .collect::<String>()
    };
    let kept = || mode("lib") == "160000" && mode("cfg") == "040000" && mode("pkg/sub") == "040000";
    sh(
        "cd ../v-t1 && rm -r lib cfg pkg/sub && ln -s ../v/lib lib && ln -s ../v/cfg cfg && ln -s ../../v/pkg/sub pkg/sub \
         && ln -s ../../v/node_modules pkg/dead && ln -s \"$PWD/../via/v/cfg\" abs && ln -s pkg/new own1 && echo n > pkg/new",
        &v,
    );
    sh(&format!("bash {} commit", q(&script)), &v);
    let run = push(&v, "t1");
    check(
        run.code == 0
            && synced(&v)
            && kept()
            && ["pkg/dead", "abs"].iter().all(|f| mode(f).is_empty())
            && mode("own1") == "120000"
            && !has(&v, "t1"),
        "leave out a link into the main checkout that is relative or goes through a linked folder, as an absolute one",
        &run,
    );
    sh(
        "cd .worktrees/t2 && ln -s cfg/a own2 && ln -s ../cfg/a pkg/up && ln -s . top && ln -s ../../cfg main",
        &v,
    );
    let run = push(&v, "t2");
    check(
        run.code == 0
            && synced(&v)
            && kept()
            && ["own2", "pkg/up", "top"]
                .iter()
                .all(|f| mode(f) == "120000")
            && mode("main").is_empty()
            && !has(&v, "t2"),
        "keep a link that stays inside its own worktree, one nested in the main checkout included",
        &run,
    );
    sh(
        "ln -s ../v/cfg ../v-t3/out && ln -s ../cfg/a ../v-t4/pkg/in && for w in t3 t4; do git -C ../v-$w add . \
         && git -C ../v-$w commit -qm $w; rm -rf ../v-$w; done; git worktree prune",
        &v,
    );
    let before = state(&v);
    let run = push(&v, "t3");
    check(
        run.code == 2 && run.stderr.contains("out") && state(&v) == before,
        "refuse a relative link into the main checkout on a branch without a worktree, changing nothing",
        &run,
    );
    let run = push(&v, "t4");
    check(
        run.code == 0 && synced(&v) && mode("pkg/in") == "120000" && !has(&v, "t4"),
        "take a branch without a worktree whose link stays inside the repository",
        &run,
    );

    let o = repo("o", &["t1"]);
    sh(
        "cd ../o-t1 && echo K=1 > .env && git add -f .env && git commit -qm env && git push -q origin t1:old \
         && git rm -q .env && git commit -qm gone && git -C ../o.git update-ref -d refs/heads/old",
        &o,
    );
    let before = state(&o);
    let run = push(&o, "t1");
    check(
        run.code == 2
            && run.stderr.contains(".env")
            && run.stderr.contains("rewrite")
            && state(&o) == before,
        "refuse a secret commit that only a deleted remote branch held, and say the commits must be rewritten",
        &run,
    );
    sh(
        "git push -q origin t1~1:refs/heads/old && git update-ref -d refs/remotes/origin/old",
        &o,
    );
    let run = push(&o, "t1");
    check(
        run.code == 0 && synced(&o) && !has(&o, "t1"),
        "not refuse for a commit that a branch on the remote holds",
        &run,
    );

    let s = repo("s", &[]);
    sh(
        "git init -q -b main ../lib && git -C ../lib commit -q --allow-empty -m l1 && git config protocol.file.allow always \
         && git -c protocol.file.allow=always submodule --quiet add ../lib lib && git commit -qm lib && git push -q \
         && for w in t1 t2 t3; do git worktree add -q -b $w ../s-$w \
         && git -C ../s-$w -c protocol.file.allow=always submodule --quiet update --init; done \
         && git -C ../lib commit -q --allow-empty -m l2 && git -C ../s-t1/lib fetch -q \
         && git -C ../s-t1/lib checkout -q origin/main && echo t2 > ../s-t2/f.txt && echo main > f.txt",
        &s,
    );
    let bumped = || {
        sh(
            "test \"$(git rev-parse HEAD:lib)\" = \"$(git -C ../lib rev-parse main)\"",
            &s,
        )
        .code
            == 0
    };
    let run = push(&s, "t1 t2");
    let merged = bumped();
    sh(
        "git merge -q dev; echo both > f.txt && git add f.txt && git commit -q --no-edit",
        &t.join("s-t2"),
    );
    let rerun = push(&s, "t1 t2");
    check(
        run.code == 3 && merged && rerun.code == 0 && bumped() && synced(&s) && !has(&s, "t2"),
        "keep a merged submodule commit on the rerun after a conflict, and still delete the branch",
        &rerun,
    );
    sh("echo record > r.txt", &s);
    let run = push(&s, "");
    check(
        run.code == 0 && bumped() && synced(&s) && run.stderr.contains("lib"),
        "keep a merged submodule commit on the next push and name the folder that is behind",
        &run,
    );
    sh("echo record2 > r2.txt", &s);
    let run = sh(&format!("bash {} commit", q(&script)), &s);
    check(
        run.code == 0 && s.join("lib/.git").exists() && bumped() && run.stderr.contains("lib"),
        "leave a merged submodule commit to a later `commit` too, which names the folder that is behind",
        &run,
    );
    sh(
        "git -C ../s-t3/lib fetch -q && git -C ../s-t3/lib checkout -q origin/main \
         && git -C ../s-t3/lib commit -q --allow-empty -m unpushed && git -C ../s-t3/lib tag local",
        &s,
    );
    let before = state(&s);
    let run = push(&s, "t3");
    check(
        run.code == 2 && run.stderr.contains("lib") && state(&s) == before,
        "refuse a submodule commit that is on no remote of the submodule",
        &run,
    );
    sh(
        "git -C ../s-t3/lib push -q origin local && git -C lib fetch -q origin tag local",
        &s,
    );
    let run = push(&s, "t3");
    check(
        run.code == 0 && synced(&s),
        "take a submodule commit that only a tag on its remote holds",
        &run,
    );
    // commits of others that no remote-tracking branch of the submodule holds
    for fetch in [
        "git -C ../lib tag rel && git -C lib fetch -q origin tag rel",
        "git -C ../lib update-ref refs/pull/1/head HEAD && git -C lib fetch -q --depth=1 origin refs/pull/1/head",
    ] {
        sh(
            &format!(
                "git -C ../lib checkout -q --detach && git -C ../lib commit -q --allow-empty -m far && {fetch} \
                 && git -C lib checkout -q FETCH_HEAD"
            ),
            &s,
        );
        let run = push(&s, "");
        check(
            run.code == 0
                && synced(&s)
                && run.stderr.contains("submodule")
                && sh("test \"$(git rev-parse HEAD:lib)\" = \"$(git -C ../lib rev-parse HEAD)\"", &s).code == 0,
            "warn and go on for a submodule commit fetched by a tag or by id, which it cannot prove unpushed",
            &run,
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
