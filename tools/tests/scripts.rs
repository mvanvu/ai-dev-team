//! The team scripts that call the tool, run as the skills run them (`$TEAM_BIN/tool …`, `rule-checks.sh <mode>`),
//! with `AI_DEV_TEAM_TOOL` pointing the `tool` wrapper at this build.

#![cfg(unix)]

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

const TOOL: &str = env!("CARGO_BIN_EXE_ai-dev-team-tool");

fn refs() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../skills/project-profiling/references")
}

struct Tmp(PathBuf);

impl Tmp {
    fn new() -> Tmp {
        static N: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "ai-dev-team-scripts-{}-{}",
            std::process::id(),
            N.fetch_add(1, Ordering::SeqCst)
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        Tmp(dir.canonicalize().unwrap())
    }
    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for Tmp {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn cmd(program: impl AsRef<std::ffi::OsStr>) -> Command {
    let mut c = Command::new(program);
    for (k, _) in std::env::vars() {
        if k.starts_with("GIT_") || k == "CLAUDE_CONFIG_DIR" {
            c.env_remove(k);
        }
    }
    c.env("AI_DEV_TEAM_TOOL", TOOL)
        .env("GIT_AUTHOR_NAME", "t")
        .env("GIT_AUTHOR_EMAIL", "t@e")
        .env("GIT_COMMITTER_NAME", "t")
        .env("GIT_COMMITTER_EMAIL", "t@e")
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_NOSYSTEM", "1");
    c
}

fn script(name: &str) -> Command {
    let mut c = cmd("bash");
    c.arg(refs().join(name));
    c
}

fn text(o: &Output) -> String {
    String::from_utf8_lossy(&o.stdout).into_owned()
}

fn git(dir: &Path, args: &[&str]) {
    let ok = cmd("git").arg("-C").arg(dir).args(args).output().unwrap();
    assert!(
        ok.status.success(),
        "git {args:?}: {}",
        String::from_utf8_lossy(&ok.stderr)
    );
}

fn crc32(data: &[u8]) -> u32 {
    let mut crc = 0xffff_ffffu32;
    for &b in data {
        crc ^= b as u32;
        for _ in 0..8 {
            crc = if crc & 1 != 0 {
                0xedb8_8320 ^ (crc >> 1)
            } else {
                crc >> 1
            };
        }
    }
    crc ^ 0xffff_ffff
}

fn png(rows: &[Vec<u8>], width: u32, depth: u8, ctype: u8) -> Vec<u8> {
    let chunk = |kind: &[u8], body: &[u8]| {
        let mut c = (body.len() as u32).to_be_bytes().to_vec();
        let mut kb = kind.to_vec();
        kb.extend_from_slice(body);
        c.extend_from_slice(&kb);
        c.extend_from_slice(&crc32(&kb).to_be_bytes());
        c
    };
    let mut raw = Vec::new();
    for r in rows {
        raw.push(0);
        raw.extend_from_slice(r);
    }
    let mut ihdr = width.to_be_bytes().to_vec();
    ihdr.extend_from_slice(&(rows.len() as u32).to_be_bytes());
    ihdr.extend_from_slice(&[depth, ctype, 0, 0, 0]);
    let mut out = b"\x89PNG\r\n\x1a\n".to_vec();
    out.extend(chunk(b"IHDR", &ihdr));
    if ctype == 3 {
        out.extend(chunk(b"PLTE", &[0, 0, 0, 255, 255, 255]));
    }
    out.extend(chunk(
        b"IDAT",
        &miniz_oxide::deflate::compress_to_vec_zlib(&raw, 6),
    ));
    out.extend(chunk(b"IEND", b""));
    out
}

fn rgba(px: [u8; 4], w: usize, h: usize) -> Vec<Vec<u8>> {
    vec![px.repeat(w); h]
}

#[test]
fn golden_diff_from_a_subfolder_reads_odd_names_and_flags_unreadable_images() {
    let t = Tmp::new();
    let goldens = t.path().join("app/goldens");
    fs::create_dir_all(&goldens).unwrap();
    let plain = rgba([10, 20, 30, 255], 4, 4);
    fs::write(goldens.join("home é shot.png"), png(&plain, 4, 8, 6)).unwrap();
    fs::write(goldens.join("icon.png"), png(&vec![vec![0x12]; 4], 2, 4, 3)).unwrap();
    fs::write(goldens.join("broken.png"), b"\x89PNG\r\n\x1a\nbroken").unwrap();
    git(t.path(), &["init", "-q"]);
    git(t.path(), &["add", "-A"]);
    git(t.path(), &["commit", "-qm", "base"]);
    let mut changed = plain.clone();
    changed[0] = [10, 20, 31, 255].repeat(4);
    fs::write(goldens.join("home é shot.png"), png(&changed, 4, 8, 6)).unwrap();
    fs::write(goldens.join("icon.png"), png(&vec![vec![0x21]; 4], 2, 4, 3)).unwrap();
    fs::write(goldens.join("broken.png"), b"\x89PNG\r\n\x1a\nbroken too").unwrap();
    let out = t.path().join("out");
    let got = cmd(refs().join("tool"))
        .args(["golden-diff", "--base", "HEAD", "--out"])
        .arg(&out)
        .current_dir(t.path().join("app"))
        .output()
        .unwrap();
    let so = text(&got);
    assert_eq!(got.status.code(), Some(1), "{so}");
    assert!(
        so.contains(" 25.00%  -                  goldens/home é shot.png  box=(0, 0, 3, 0)"),
        "{so}"
    );
    assert!(
        so.lines()
            .any(|l| l.starts_with("SKIP goldens/icon.png:") && l.contains("flagged")),
        "{so}"
    );
    assert!(
        so.lines()
            .any(|l| l.starts_with("SKIP goldens/broken.png:") && l.contains("flagged")),
        "{so}"
    );
    assert!(so.contains("2 flagged") && !so.contains("GONE"), "{so}");
    assert!(out.join("goldens_home_é_shot.png").is_file());
}

#[test]
fn golden_diff_flags_new_gone_size_unexpected_and_outliers() {
    let t = Tmp::new();
    let g = t.path().join("g");
    fs::create_dir_all(&g).unwrap();
    let solid = |v: u8, w: usize, h: usize| png(&rgba([v, v, v, 255], w, h), w as u32, 8, 6);
    for (name, img) in [
        ("a_1x.png", solid(1, 8, 8)),
        ("a_2x.png", solid(2, 8, 8)),
        ("a_3x.png", solid(3, 8, 8)),
    ] {
        fs::write(g.join(name), img).unwrap();
    }
    fs::write(g.join("print.png"), solid(9, 4, 4)).unwrap();
    fs::write(g.join("gone.png"), solid(9, 4, 4)).unwrap();
    git(t.path(), &["init", "-q"]);
    git(t.path(), &["add", "-A"]);
    git(t.path(), &["commit", "-qm", "base"]);
    let one_changed = |v: u8| {
        let mut rows = rgba([v, v, v, 255], 8, 8);
        rows[0][..4].copy_from_slice(&[0, 0, 0, 255]);
        png(&rows, 8, 8, 6)
    };
    fs::write(g.join("a_1x.png"), one_changed(1)).unwrap();
    fs::write(g.join("a_2x.png"), one_changed(2)).unwrap();
    fs::write(g.join("a_3x.png"), solid(7, 8, 8)).unwrap();
    fs::write(g.join("print.png"), solid(9, 5, 4)).unwrap();
    fs::remove_file(g.join("gone.png")).unwrap();
    fs::write(g.join("new.png"), solid(5, 2, 2)).unwrap();
    let got = cmd(refs().join("tool"))
        .args([
            "golden-diff",
            "--base",
            "HEAD",
            "--expect-unchanged",
            "*print*",
            "--out",
            "o",
        ])
        .current_dir(t.path())
        .output()
        .unwrap();
    let so = text(&got);
    assert_eq!(got.status.code(), Some(1), "{so}");
    for want in [
        "100.00%  OUTLIER            g/a_3x.png  box=(0, 0, 7, 7)",
        "  1.56%  -                  g/a_1x.png  box=(0, 0, 0, 0)",
        "100.00%  GONE               g/gone.png",
        "100.00%  NEW                g/new.png",
        " 20.00%  UNEXPECTED SIZE    g/print.png  box=(4, 0, 4, 3)",
        "sheet o/g_a.png (3 images, median 1.56%)",
        "summary: 6 images, 4 sheets, 4 flagged",
    ] {
        assert!(so.contains(want), "missing {want:?} in\n{so}");
    }
    let usage = cmd(refs().join("tool"))
        .args(["golden-diff"])
        .current_dir(t.path())
        .output()
        .unwrap();
    assert_eq!(usage.status.code(), Some(64));
    let bad = cmd(refs().join("tool"))
        .args(["golden-diff", "--pa", "x"])
        .current_dir(t.path())
        .output()
        .unwrap();
    assert_eq!(bad.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&bad.stderr)
        .contains("ambiguous option: --pa could match --pair, --pair-map"));
}

#[test]
fn golden_diff_pair_mode_matches_by_stem_and_map() {
    let t = Tmp::new();
    let (r, b) = (t.path().join("ref"), t.path().join("build"));
    fs::create_dir_all(&r).unwrap();
    fs::create_dir_all(&b).unwrap();
    fs::write(
        r.join("home_dark.png"),
        png(&rgba([0, 0, 0, 255], 4, 8), 4, 8, 6),
    )
    .unwrap();
    fs::write(
        b.join("home_dark.png"),
        png(&rgba([255, 255, 255, 255], 4, 8), 4, 8, 6),
    )
    .unwrap();
    fs::write(
        r.join("design-login.png"),
        png(&rgba([9, 9, 9, 255], 8, 4), 8, 8, 6),
    )
    .unwrap();
    fs::write(
        b.join("login.png"),
        png(&rgba([9, 9, 9, 255], 8, 4), 8, 8, 6),
    )
    .unwrap();
    fs::write(
        b.join("extra.png"),
        png(&rgba([9, 9, 9, 255], 2, 2), 2, 8, 6),
    )
    .unwrap();
    fs::write(b.join("shot.jpg"), b"x").unwrap();
    fs::write(
        t.path().join("map"),
        "# build reference\nlogin design-login  # renamed\n",
    )
    .unwrap();
    let got = cmd(refs().join("tool"))
        .args(["golden-diff", "--pair"])
        .arg(&r)
        .arg("--pair-map")
        .arg(t.path().join("map"))
        .args(["--out", "o"])
        .arg(&b)
        .current_dir(t.path())
        .output()
        .unwrap();
    let so = text(&got);
    assert_eq!(got.status.code(), Some(0), "{so}");
    assert!(
        so.contains(&format!(
            "100.00  ref {}/home_dark.png 4x8  build {}/home_dark.png 4x8",
            r.display(),
            b.display()
        )),
        "{so}"
    );
    assert!(
        so.contains("  0.00  ref ") && so.contains("not a PNG"),
        "{so}"
    );
    assert!(
        so.contains("unmatched build ") && so.contains("extra.png"),
        "{so}"
    );
    assert!(
        so.contains("summary: 2 pairs, 2 sheets, 1 unmatched build, 0 unmatched reference"),
        "{so}"
    );
    assert!(
        t.path().join("o/home-pair.png").is_file() && t.path().join("o/login-pair.png").is_file()
    );
    let missing = cmd(refs().join("tool"))
        .args(["golden-diff", "--pair"])
        .arg(&r)
        .current_dir(t.path())
        .output()
        .unwrap();
    assert_eq!(missing.status.code(), Some(64));
}

#[test]
fn e2e_lint_and_history_comments_read_added_lines_only() {
    let t = Tmp::new();
    git(t.path(), &["init", "-q"]);
    fs::create_dir_all(t.path().join("e2e")).unwrap();
    fs::create_dir_all(t.path().join("src")).unwrap();
    fs::write(
        t.path().join("e2e/a.spec.ts"),
        "await page.waitForTimeout(1);\n",
    )
    .unwrap();
    fs::write(t.path().join("src/b.ts"), "const a = 1; // previously 0\n").unwrap();
    git(t.path(), &["add", "-A"]);
    git(t.path(), &["commit", "-qm", "base"]);
    fs::write(
        t.path().join("e2e/a.spec.ts"),
        "await page.waitForTimeout(1);\n// test.only( in a comment\nawait save.click({ force: true });\ntest.only('x', f);\n",
    )
    .unwrap();
    fs::write(
        t.path().join("src/b.ts"),
        "const a = 1; // previously 0\nconst b = 2; // fix round 2\n// plain note\n",
    )
    .unwrap();
    fs::write(
        t.path().join("src/c.spec.ts"),
        "page.locator('//div').nth(1);\n",
    )
    .unwrap();
    fs::write(t.path().join("notes.md"), "used to be here # previously\n").unwrap();
    let files = ["e2e/a.spec.ts", "src/b.ts", "src/c.spec.ts", "notes.md"];
    let lint = script("rule-checks.sh")
        .args(["e2e-lint", "--"])
        .args(files)
        .current_dir(t.path())
        .output()
        .unwrap();
    assert_eq!(
        text(&lint),
        "E2E-7 e2e/a.spec.ts:3: await save.click({ force: true });\nE2E-7 e2e/a.spec.ts:4: test.only('x', f);\n\
         E2E-7 src/c.spec.ts:1: page.locator('//div').nth(1);\n"
    );
    assert_eq!(lint.status.code(), Some(1));
    let comments = script("rule-checks.sh")
        .args(["comments", "--"])
        .args(files)
        .current_dir(t.path())
        .output()
        .unwrap();
    assert_eq!(
        text(&comments),
        "BASE-6 e2e/a.spec.ts:2: [other] // test.only( in a comment\nBASE-6 src/b.ts:2: [history] const b = 2; // fix round 2\n\
         BASE-6 src/b.ts:3: [other] // plain note\n"
    );
    assert_eq!(comments.status.code(), Some(1));
    let clean = script("rule-checks.sh")
        .args(["comments", "--", "e2e/a.spec.ts"])
        .current_dir(t.path())
        .output()
        .unwrap();
    assert_eq!(
        (clean.status.code(), text(&clean)),
        (Some(0), "BASE-6 e2e/a.spec.ts:2: [other] // test.only( in a comment\n".to_string())
    );
    fs::write(t.path().join("src/d.ts"), "x();\n// one\n// two\n// three\n// four\nlet a = 1;\n").unwrap();
    let long = script("rule-checks.sh")
        .args(["comments", "--", "src/d.ts"])
        .current_dir(t.path())
        .output()
        .unwrap();
    assert_eq!(
        (long.status.code(), text(&long)),
        (
            Some(1),
            "BASE-6 src/d.ts:2: [long-block] // one\nBASE-6 src/d.ts:3: [other] // two\n\
             BASE-6 src/d.ts:4: [other] // three\nBASE-6 src/d.ts:5: [other] // four\n"
                .to_string()
        )
    );
}

#[test]
fn history_pattern_is_shared() {
    let re = fancy_regex::Regex::new(ai_dev_team_tool::snippets::HISTORY_COMMENT).unwrap();
    assert!(
        re.is_match("no longer needed").unwrap() && !re.is_match("reads the newest entry").unwrap()
    );
}

#[test]
fn compact_board_moves_finished_and_superseded_notes_in_order() {
    let t = Tmp::new();
    let ws = t.path();
    let board = [
        "# Task board",
        "",
        "| ID | Title | Status | Rounds |",
        "|---|---|---|---|",
        "| T1 | one | done | 0 |",
        "| T2 | two | in progress | 1 |",
        "| T10 | ten | done | 0 |",
        "",
        "## Notes",
        "- phase0: paths ok",
        "- eta: ~14:00 (set 10:00)",
        "- 10:01 spawn T1",
        "  detail of T1",
        "- resume: (10:30) old plan",
        "  1. old step",
        "- resume add: 2. old extra",
        "- 10:40 DONE gate T10",
        "- 10:50 spawn T2 (fix round 1)",
        "- eta: ~15:00 (set 11:00)",
        "- resume: (11:05) new plan",
        "- resume add: 3. new extra",
        "- 11:10 commit T1",
        "- held for user: logo",
        "",
        "## Other",
        "kept",
    ]
    .join("\n")
        + "\n";
    fs::write(ws.join("02_tasks.md"), &board).unwrap();
    let run = || {
        script("rule-checks.sh")
            .arg("compact-board")
            .arg(ws)
            .arg("1")
            .output()
            .unwrap()
    };
    let out = run();
    let kept = fs::read_to_string(ws.join("02_tasks.md")).unwrap();
    let log = fs::read_to_string(ws.join("02_tasks-log.md")).unwrap();
    assert_eq!(
        out.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    for want in [
        "- phase0: paths ok",
        "- 10:50 spawn T2 (fix round 1)",
        "- eta: ~15:00",
        "- resume: (11:05) new plan",
        "- resume add: 3. new extra",
        "- 11:10 commit T1",
        "- held for user: logo",
        "- log: 5 earlier notes",
        "## Other\nkept",
        "| T2 | two | in progress | 1 |",
    ] {
        assert!(kept.contains(want), "{want:?} left the board:\n{kept}");
    }
    for moved in [
        "- eta: ~14:00",
        "- 10:01 spawn T1\n  detail of T1",
        "- resume: (10:30) old plan\n  1. old step",
        "- resume add: 2. old extra",
        "- 10:40 DONE gate T10",
    ] {
        assert!(
            log.contains(moved) && !kept.contains(moved),
            "{moved:?} not moved:\n{kept}\n---\n{log}"
        );
    }
    assert!(log.find("10:01") < log.find("10:40"));
    for line in board.lines() {
        assert!(
            kept.lines().any(|l| l == line) || log.lines().any(|l| l == line),
            "lost {line:?}"
        );
    }
    assert!(text(&run()).contains("none to move"));
    assert_eq!(fs::read_to_string(ws.join("02_tasks.md")).unwrap(), kept);
    let none = script("rule-checks.sh")
        .arg("compact-board")
        .arg(ws.join("none"))
        .output()
        .unwrap();
    assert_eq!(none.status.code(), Some(64));
}

#[test]
fn compact_board_keeps_open_tasks_pinned_notes_and_plain_log_notes() {
    let t = Tmp::new();
    let ws = t.path();
    let board = [
        "# Task board",
        "",
        "| ID | Title | Verify | Status |",
        "|---|---|---|---|",
        "| T1 | one | go test \\| tee x | in progress |",
        "| **T2** | two | make | review |",
        "| T3 | three | make | done |",
        "",
        "| Fix | Owner |",
        "|---|---|",
        "| F1 | be |",
        "",
        "## Notes",
        "- 09:00 phase0: paths ok",
        "- 09:10 spawn T1",
        "- 09:20 spawn T2",
        "- 09:25 Needs your decision: logo",
        "- log: qa log of T3 at qa-artifacts/T3",
        "  second line",
        "- 09:30 resume: old",
        "- 09:40 done T3",
        "- 09:45 resume: new",
        "- 09:46 resume qc T2 at DONE",
        "- 09:47 running T1 fix round 1",
        "- running: T3 qc",
        "- running: T1 qc",
        "- 09:50 commit T3",
        "",
    ]
    .join("\n")
        + "\n";
    fs::write(ws.join("02_tasks.md"), &board).unwrap();
    let out = script("rule-checks.sh")
        .arg("compact-board")
        .arg(ws)
        .arg("1")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(0));
    let kept = fs::read_to_string(ws.join("02_tasks.md")).unwrap();
    let log = fs::read_to_string(ws.join("02_tasks-log.md")).unwrap_or_default();
    for stay in [
        "- 09:00 phase0",
        "- 09:10 spawn T1",
        "- 09:20 spawn T2",
        "- 09:25 Needs your decision",
        "- log: qa log of T3",
        "  second line",
        "- 09:45 resume: new",
        "- 09:46 resume qc T2",
        "- 09:47 running T1 fix",
        "- running: T1 qc",
        "- 09:50 commit T3",
    ] {
        assert!(kept.contains(stay), "{stay:?} left the board:\n{kept}");
    }
    for go in ["- 09:30 resume: old", "- 09:40 done T3", "- running: T3 qc"] {
        assert!(
            !kept.contains(go) && log.contains(go),
            "{go:?} not moved:\n{kept}\n---\n{log}"
        );
    }
    fs::write(
        ws.join("02_tasks.md"),
        "## Notes\n- 09:00 a\n- 09:10 b\n- 09:20 c\n",
    )
    .unwrap();
    let out = script("rule-checks.sh")
        .arg("compact-board")
        .arg(ws)
        .arg("1")
        .output()
        .unwrap();
    assert!(text(&out).contains("none to move"), "{}", text(&out));
}

#[test]
fn compact_board_keeps_the_newest_timeline_entries_when_fewer_than_keep() {
    let t = Tmp::new();
    let ws = t.path();
    let board = "| ID | Status |\n|---|---|\n| T1 | done |\n\n## Notes\n- 09:00 done T1\n- 09:10 commit T1\n";
    fs::write(ws.join("02_tasks.md"), board).unwrap();
    let out = script("rule-checks.sh")
        .arg("compact-board")
        .arg(ws)
        .arg("3")
        .output()
        .unwrap();
    assert!(text(&out).contains("none to move"), "{}", text(&out));
}

fn board_open(ws: &Path) -> String {
    let out = script("rule-checks.sh").arg("board-open").arg(ws).output().unwrap();
    assert_eq!(out.status.code(), Some(0), "{}", String::from_utf8_lossy(&out.stderr));
    text(&out)
}

#[test]
fn board_open_prints_the_open_rows_and_the_notes_a_resume_acts_on() {
    let t = Tmp::new();
    let ws = t.path();
    let board = "\
# Task board
Plan: 02_plan.md, commits approved

| ID | Task | Files | Status | Rounds |
|---|---|---|---|---|
| T1 | one | a | done (3ba68cbe) | 0 |
| T2 | two | done | in progress | 1 |
| T3 | three | b | done (push held) | 0 |
| T4 | four | c | done (unverified: SEC-2) | 0 |
| T5 | five | d | merged | 0 |

T9 | lost row | todo

## Notes
- phase0: paths ok
- TEAM_BIN=/opt/old
- TEAM_BIN=/opt/new
- 10:00 resume: old plan
  old detail
- 10:05 spawn T2
- 10:06 bug candidate: empty export
- 10:07 T2 blocked: needs user
- 10:08 T2 worktree route: ../wt-t2
- 10:09 Held for User: logo
- verdict gate T1: ok
- approvals: local commits yes
- 11:00 resume: new plan
  T2: developer, sonnet
- eta: ~14:40
- 11:20 T5 merged after the note
";
    fs::write(ws.join("02_tasks.md"), board).unwrap();
    let out = board_open(ws);
    for want in [
        "Plan: 02_plan.md, commits approved",
        "| ID | Task | Files | Status | Rounds |",
        "| T2 | two |",
        "| T3 | three |",
        "| T4 | four |",
        "T9 | lost row | todo",
        "- phase0: paths ok",
        "- TEAM_BIN=/opt/new",
        "- 10:06 bug candidate: empty export",
        "- 10:07 T2 blocked: needs user",
        "- 10:08 T2 worktree route: ../wt-t2",
        "- 10:09 Held for User: logo",
        "- approvals: local commits yes",
        "- 11:00 resume: new plan\n  T2: developer, sonnet",
        "- eta: ~14:40",
        "- 11:20 T5 merged after the note",
        "3 open rows, 2 finished rows",
    ] {
        assert!(out.contains(want), "{want:?} missing in\n{out}");
    }
    for gone in ["| T1 |", "| T5 |", "/opt/old", "old plan", "old detail", "10:05", "verdict gate T1"] {
        assert!(!out.contains(gone), "{gone:?} in\n{out}");
    }
    let newer = out.find("newer than the `resume:` note").unwrap();
    assert!(newer < out.find("- 11:20").unwrap() && newer > out.find("- eta:").unwrap(), "{out}");
    assert_eq!(fs::read_to_string(ws.join("02_tasks.md")).unwrap(), board);
    assert_eq!(fs::read_dir(ws).unwrap().count(), 1);
}

#[test]
fn board_open_without_a_resume_note_says_so_and_prints_the_newest_timeline() {
    let t = Tmp::new();
    let ws = t.path();
    let notes: String = (10..30).map(|m| format!("- 09:{m} step {m}\n")).collect();
    let board = format!("| ID | Status |\n|---|---|\n| T1 | fix |\n\n## Notes\n{notes}");
    fs::write(ws.join("02_tasks.md"), board).unwrap();
    let out = board_open(ws);
    assert!(out.contains("no `resume:` note") && out.contains("- 09:29 step 29") && out.contains("- 09:20 step 20"), "{out}");
    assert!(!out.contains("- 09:19") && out.contains("10 older timeline"), "{out}");
    let missing = script("rule-checks.sh").arg("board-open").arg(ws.join("none")).output().unwrap();
    assert_eq!(missing.status.code(), Some(64));
}

fn board_open_of(board: &str) -> String {
    let t = Tmp::new();
    fs::write(t.path().join("02_tasks.md"), board).unwrap();
    board_open(t.path())
}

fn assert_shows(out: &str, wanted: &[&str], gone: &[&str]) {
    for want in wanted {
        assert!(out.contains(want), "{want:?} missing in\n{out}");
    }
    for gone in gone {
        assert!(!out.contains(gone), "{gone:?} in\n{out}");
    }
}

const TWO_TASKS: &str = "| ID | Task | Status |\n|---|---|---|\n| T1 | one | todo |\n| T2 | two | done |\n\n## Notes\n";

#[test]
fn board_open_reads_dated_notes_and_leaves_old_ones_out() {
    let long = "x".repeat(400);
    let board = format!(
        "{TWO_TASKS}- 12-22 09:00 resume: older plan
  older detail
- 12-22 09:05 eta: ~10:00
- 2026-12-22 09:06 presence: away
- 12-22 09:10 T1 first look
- 12-22 09:20 T1 second look {long}
- 12-22 09:21 waiting on the review of T2, worktree kept, known-red gone
- 12-22 09:22 blocked: needs user, the login {long}
- 12-22 09:23 checkpoint
- held for user: the push of T2
- held for user: the logo
- T2 blocked no more
resume (10:00, hand-off): undashed plan
- 12-23 10:00 eta: ~12:00
- 12-23 10:01 presence: here
- 12-23 14:49 resume: newest plan {long}

  T1: next step {long}
- 12-23 14:50 T2 merged {long}

## Later section
{}",
        "prose of that section\n".repeat(30)
    );
    let whole = [
        format!("needs user, the login {long}"),
        format!("- 12-23 14:49 resume: newest plan {long}\n\n  T1: next step {long}"),
        format!("- 12-23 14:50 T2 merged {long}"),
    ];
    let out = board_open_of(&board);
    assert_shows(&out, &whole.each_ref().map(String::as_str), &[]);
    assert_shows(
        &out,
        &[
            "- 12-22 09:20 T1 second look",
            "… (line 12)",
            "- held for user: the logo",
            "- 12-23 10:00 eta: ~12:00",
            "- 12-23 10:01 presence: here",
            "line 27: ## Later section",
            "22 more: board lines",
            "T1: line 11",
            "4 superseded",
            "3 of finished tasks",
            "holds for the user among them: line 16",
            "grep -n <task> 02_tasks.md",
        ],
        &["older plan", "older detail", "~10:00", "away", "first look", "waiting on", "checkpoint", "the push", "T2 blocked", "undashed plan"],
    );
}

#[test]
fn board_open_prints_the_newest_decisions_and_names_the_lines_of_the_others() {
    let mut board = TWO_TASKS.to_string();
    (10..30).for_each(|m| board += &format!("- 09:{m} user chose colour {m} {}\n", "y".repeat(300)));
    board += "- 10:00 D7 holds for T1\n- 10:01 USER-3 closed with T2\n- 10:02 T1 step\n- 11:00 resume: plan\n";
    let out = board_open_of(&board);
    assert_shows(
        &out,
        &["colour 29", "colour 16", "D7 holds for T1", "… (line 26)", "6 more: board lines 7, 8, 9, 10, 11, 12", "1 of finished tasks"],
        &["colour 15", "USER-3", &"y".repeat(201)],
    );
}

#[test]
fn board_open_keeps_the_lines_after_a_blank_one_with_their_note() {
    let out = board_open_of(&format!("{TWO_TASKS}- 09:00 a\n\n  T1 held detail\n- 10:00 resume: plan\n\n  step one\n\n\n- 10:01 b\n"));
    assert_shows(&out, &["- 09:00 a\n\n  T1 held detail\n", "- 10:00 resume: plan\n\n  step one\n", "- 10:01 b"], &[]);
}

#[test]
fn board_open_names_rows_without_a_status() {
    let side = "| ID | Files |\n|---|---|\n| T1 | a |\n| T8 | b |\n";
    let out = board_open_of(&format!("{side}\n{TWO_TASKS}"));
    assert_shows(&out, &["line 4: | T8 | b |", "1 open rows, 1 finished rows"], &["line 3:"]);
    let out = board_open_of(side);
    assert_shows(&out, &["no task table found", "line 3: | T1 | a |", "line 4: | T8 | b |"], &["open rows,"]);
}

#[test]
fn board_open_stays_short_on_a_long_board() {
    let mut board = "| ID | Task | Status | Rounds |\n|---|---|---|---|\n".to_string();
    (1..60).for_each(|n| board += &format!("| T{n} | {} | in progress, step {n} | 0 |\n", "z".repeat(500)));
    board += "\n## Notes\n- 08:59 held for user: the logo\n";
    (0..400).for_each(|n| board += &format!("- 09:{:02} opened worktree ../w{n} {}\n", n % 60, "w".repeat(300)));
    (0..200).for_each(|n| board += &format!("- standing {n} {}\n", "s".repeat(300)));
    board += "- 11:00 resume: plan\n";
    (0..200).for_each(|n| board += &format!("- 11:{:02} later {n} {}\n", n % 60, "v".repeat(300)));
    let out = board_open_of(&board);
    assert!(out.len() < 32_000, "{} bytes", out.len());
    assert_shows(
        &out,
        &["| T59 | ", "| in progress, step 59 |", "held for user: the logo", "- 11:00 resume: plan", "later 199", "standing 199", "400 older timeline"],
        &["later 0 ", "standing 0 ", "../w399"],
    );
}

#[test]
fn board_open_says_what_is_wrong_with_a_row_or_the_file() {
    let board = format!("{TWO_TASKS}- 10:00 resume: plan\n  T3 first\n").replace("| T2 | two | done |", "| T2 | two | done (push held) |");
    let out = board_open_of(&board.replace('\n', "\r\n"));
    assert_shows(&out, &["done (push held)", "(status unclear, read as open)", "- 10:00 resume: plan\n  T3 first\n", "2 open rows"], &["\r"]);
    let t = Tmp::new();
    let run = || {
        let out = script("rule-checks.sh").arg("board-open").arg(t.path()).output().unwrap();
        (out.status.code(), String::from_utf8_lossy(&out.stderr).into_owned())
    };
    let (code, said) = run();
    assert!(code == Some(64) && said.contains(&*t.path().join("02_tasks.md").to_string_lossy()), "{said}");
    fs::create_dir(t.path().join("02_tasks.md")).unwrap();
    let (code, said) = run();
    assert!(code == Some(1) && said.contains("board-open:") && said.contains("02_tasks.md"), "{said}");
}

#[test]
fn board_open_finds_notes_in_any_section() {
    let table = "| ID | Task | Status |\n|---|---|---|\n| T1 | one | todo |\n";
    let notes = "- 09:00 T1 older\n- 09:30 T1 old\n- resume (10:00 (leader), hand-off): the plan\n  step one\n- 10:05 after it\n";
    for board in [
        format!("# Board\nintro prose\n{table}\n{notes}"),
        format!("# Board\nintro prose\n{table}\n## Notes\n- 08:00 begun\n\n## Added during the run\n{notes}"),
    ] {
        let out = board_open_of(&board);
        assert_shows(
            &out,
            &["the `resume:` note:\n- resume (10:00 (leader), hand-off): the plan\n  step one\n", "- 10:05 after it", "intro prose", "T1 old", "T1: line"],
            &["T1 older", "no `resume:` note"],
        );
        assert_eq!(out.matches("- 10:05 after it").count(), 1, "{out}");
    }
    let out = board_open_of(&format!("{table}\n## Resume 12-02\nstep\n\n## Notes\n- 09:00 resume (new session). phase0: ok (all): yes\n"));
    assert_shows(&out, &["line 5: ## Resume 12-02", "no `resume:` note"], &[]);
}

#[test]
fn board_open_leaves_columns_out_of_many_rows() {
    let mut board = "| ID | Task | Rules | Files | Depends on | Status |\n|---|---|---|---|---|---|\n".to_string();
    (1..40).for_each(|n| board += &format!("| T{n} | {} | COST | src/{} | T0 | fix |\n", "z".repeat(80), "f".repeat(80)));
    let out = board_open_of(&board);
    assert_shows(&out, &["| ID | Task | Depends on | Status |", "| T0 | fix |", "columns left out: rules, files"], &["src/", "COST"]);
}

#[test]
fn compact_board_reads_dated_notes_and_keeps_a_note_in_one_piece() {
    let t = Tmp::new();
    let ws = t.path();
    let board = "| ID | Status |\n|---|---|\n| T1 | done |\n| T2 | fix |\n\n## Notes\n- 12-22 09:00 resume: old\n- 12-22 09:10 T1 done\n\n  \
                 its detail\n- 12-22 09:11 T2 fix\n- 12-22 09:12 held for user: T1 logo\n- 12-23 09:00 resume: new\n- 12-23 09:10 T1 closed\n";
    fs::write(ws.join("02_tasks.md"), board).unwrap();
    let out = script("rule-checks.sh").arg("compact-board").arg(ws).arg("1").output().unwrap();
    assert!(text(&out).contains("moved 2 of 7 notes"), "{}", text(&out));
    let kept = fs::read_to_string(ws.join("02_tasks.md")).unwrap();
    assert_shows(&kept, &["T1 logo", "resume: new"], &["resume: old", "T1 done", "its detail"]);
}

#[test]
fn compact_board_keeps_indented_lines_behind_the_log_pointer() {
    let t = Tmp::new();
    let ws = t.path();
    let timeline: String = (10..20).map(|m| format!("- 09:{m} step {m}\n")).collect();
    for gap in ["", "\n"] {
        let pointer = "- log: 3 earlier notes in 02_tasks-log.md";
        let board = format!("| ID | Status |\n|---|---|\n| T1 | fix |\n\n## Notes\n{pointer}\n{gap}  detail kept\n{timeline}");
        fs::write(ws.join("02_tasks.md"), board).unwrap();
        let _ = fs::remove_file(ws.join("02_tasks-log.md"));
        script("rule-checks.sh").arg("compact-board").arg(ws).arg("1").output().unwrap();
        let read = |name: &str| fs::read_to_string(ws.join(name)).unwrap();
        assert!((read("02_tasks.md") + &read("02_tasks-log.md")).contains("detail kept"), "gap {gap:?}");
        assert!(board_open(ws).contains("detail kept"), "gap {gap:?}");
    }
}

#[test]
fn board_open_names_an_addition_without_its_resume_note_and_what_the_user_said() {
    let out = board_open_of("| ID | Status |\n|---|---|\n| T1 | done |\n| T2 | fix |\n\n## Notes\n- resume add: next do Z\n- 09:00 the user said no push before Friday\n- 09:01 a\n- 09:02 resume: go\n");
    assert!(out.contains("no push before Friday"), "{out}");
    let out = board_open_of("| ID | Status |\n|---|---|\n| T2 | fix |\n\n## Notes\n- resume add: next do Z\n");
    assert!(out.contains("next do Z"), "{out}");
}

#[test]
fn agent_context_finds_a_project_path_with_underscore_and_space() {
    let t = Tmp::new();
    let proj = t.path().join("my_app v2");
    fs::create_dir_all(&proj).unwrap();
    let slug: String = proj
        .to_string_lossy()
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '-' })
        .collect();
    let sub = t
        .path()
        .join("cfg/projects")
        .join(&slug)
        .join("s1/subagents");
    fs::create_dir_all(&sub).unwrap();
    fs::write(
        sub.join("agent-a1.jsonl"),
        "{\"message\": {\"role\": \"assistant\", \"usage\": {\"input_tokens\": 1, \"cache_read_input_tokens\": 260000}}}\n",
    )
    .unwrap();
    fs::write(
        sub.join("agent-a1.meta.json"),
        "{\"description\": \"Build T4\"}",
    )
    .unwrap();
    fs::write(
        t.path().join("cfg/projects").join(&slug).join("s1.jsonl"),
        "{}\n",
    )
    .unwrap();
    let got = script("rule-checks.sh")
        .arg("agent-context")
        .arg(&proj)
        .env("CLAUDE_CONFIG_DIR", t.path().join("cfg"))
        .output()
        .unwrap();
    let so = text(&got);
    assert_eq!(got.status.code(), Some(0), "{so}");
    assert!(
        so.starts_with("agent-context a1 260k turns=1 idle=0m Build T4 HANDOVER\n"),
        "{so}"
    );
    assert!(
        so.ends_with("agent-context summary: 1 agent(s) active in the last 30 min\n"),
        "{so}"
    );
    let cost = script("rule-checks.sh")
        .arg("run-cost")
        .arg(&proj)
        .env("CLAUDE_CONFIG_DIR", t.path().join("cfg"))
        .output()
        .unwrap();
    let so = text(&cost);
    assert!(
        so.contains("run-cost agent agent T4 Build T4")
            && so.contains("in=0k cache_w=0k cache_r=260k"),
        "{so}"
    );
    assert!(
        so.contains("run-cost task T4") && so.contains("run-cost total (1 session(s))"),
        "{so}"
    );
    let bad = script("rule-checks.sh")
        .arg("run-cost")
        .arg(&proj)
        .arg("someday")
        .env("CLAUDE_CONFIG_DIR", t.path().join("cfg"))
        .output()
        .unwrap();
    assert_eq!(
        (bad.status.code(), text(&bad)),
        (
            Some(64),
            "run-cost: since must be an ISO date-time, got 'someday'\n".into()
        )
    );
}

#[cfg(target_os = "linux")]
#[test]
fn end_clean_stops_only_this_sessions_orphans_in_the_repository() {
    if Command::new("setsid")
        .arg("--version")
        .stdout(Stdio::null())
        .status()
        .is_err()
    {
        return;
    }
    let t = Tmp::new();
    let (repo, sib) = (t.path().join("proj"), t.path().join("proj-api"));
    for d in [&repo, &sib] {
        fs::create_dir_all(d).unwrap();
        git(d, &["init", "-q"]);
    }
    let mut other = Command::new("sleep").arg("60").spawn().unwrap();
    let me = std::process::id().to_string();
    let orphan = |cwd: &Path, extra: &[(&str, String)]| -> i32 {
        let mut c = cmd("setsid");
        c.args(["-f", "sh", "-c", "echo $$ > pid; exec sleep 60"])
            .current_dir(cwd)
            .env("CLAUDECODE", "1")
            .env("CLAUDE_PID", &me)
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        for (k, v) in extra {
            c.env(k, v);
        }
        c.status().unwrap();
        let pid_file = cwd.join("pid");
        for _ in 0..100 {
            if fs::read_to_string(&pid_file).is_ok_and(|s| !s.trim().is_empty()) {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        let pid = fs::read_to_string(&pid_file)
            .unwrap()
            .trim()
            .parse()
            .unwrap();
        fs::remove_file(&pid_file).unwrap();
        pid
    };
    let pids = [
        ("own", orphan(&repo, &[])),
        ("sibling", orphan(&sib, &[])),
        (
            "kept",
            orphan(&repo, &[("AI_DEV_TEAM_KEEP_CHILDREN", "1".into())]),
        ),
        (
            "other session",
            orphan(&repo, &[("CLAUDE_PID", other.id().to_string())]),
        ),
    ];
    let run = script("rule-checks.sh")
        .arg("end-clean")
        .arg(&repo)
        .arg("--fix")
        .env("AI_DEV_TEAM_SSH_AGENTS", "0")
        .env("CLAUDE_PID", &me)
        .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
        .output()
        .unwrap();
    let alive: Vec<(&str, bool)> = pids
        .iter()
        .map(|(k, pid)| {
            let stat = fs::read_to_string(format!("/proc/{pid}/stat")).unwrap_or_default();
            let running = stat
                .rsplit_once(')')
                .is_some_and(|(_, rest)| !rest[..3.min(rest.len())].contains('Z'));
            (*k, running)
        })
        .collect();
    for (_, pid) in &pids {
        unsafe { libc::kill(*pid, libc::SIGKILL) };
    }
    let _ = other.kill();
    let _ = other.wait();
    assert_eq!(
        alive,
        vec![
            ("own", false),
            ("sibling", true),
            ("kept", true),
            ("other session", true)
        ],
        "{}",
        text(&run)
    );
    assert!(
        text(&run).contains("COST-39 end-clean: stopped 1 leaked process(es)"),
        "{}",
        text(&run)
    );
}

fn fake_plugin(t: &Tmp) -> (PathBuf, PathBuf, PathBuf) {
    let folder = t.path().join("src");
    let refs_copy = folder.join("skills/project-profiling/references");
    fs::create_dir_all(&refs_copy).unwrap();
    for f in ["plugin-update.sh", "tool"] {
        fs::copy(refs().join(f), refs_copy.join(f)).unwrap();
    }
    fs::create_dir_all(folder.join("bin")).unwrap();
    fs::copy(refs().join("../../../bin/run"), folder.join("bin/run")).unwrap();
    fs::create_dir_all(folder.join(".claude-plugin")).unwrap();
    fs::write(
        folder.join(".claude-plugin/plugin.json"),
        "{\"version\": \"1.0.1\"}",
    )
    .unwrap();
    let home = t.path().join("home");
    let plugins = home.join(".claude/plugins");
    fs::create_dir_all(&plugins).unwrap();
    fs::write(
        plugins.join("known_marketplaces.json"),
        format!(
            "{{\"mvanvu\": {{\"source\": {{\"source\": \"directory\", \"path\": \"{0}\"}}, \"installLocation\": \"{0}\"}}}}",
            folder.display()
        ),
    )
    .unwrap();
    fs::write(
        plugins.join("installed_plugins.json"),
        "{\"plugins\": {\"ai-dev-team@mvanvu\": [{\"version\": \"1.0.2\"}]}}",
    )
    .unwrap();
    let bin = t.path().join("bin");
    fs::create_dir_all(&bin).unwrap();
    let fake = bin.join("claude");
    fs::write(&fake, "#!/usr/bin/env bash\necho \"$*\" >> \"$LOG\"\n").unwrap();
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(&fake, fs::Permissions::from_mode(0o755)).unwrap();
    (refs_copy, home, bin)
}

#[test]
fn plugin_update_reads_a_folder_marketplace_in_place() {
    let t = Tmp::new();
    let (refs_copy, home, bin) = fake_plugin(&t);
    let log = t.path().join("log");
    let run = |args: &[&str]| {
        let mut c = cmd("bash");
        c.arg(refs_copy.join("plugin-update.sh"))
            .args(args)
            .env("HOME", &home)
            .env("LOG", &log)
            .env("PATH", format!("{}:/usr/bin:/bin", bin.display()))
            .env_remove("XDG_STATE_HOME")
            .current_dir(t.path());
        c.output().unwrap()
    };
    let up = run(&["update", "--force"]);
    assert_eq!(up.status.code(), Some(0));
    assert_eq!(
        text(&up),
        "plugin update: downloaded 1.0.1 → 1.0.2 · /reload-plugins (or a new session) loads it\n"
    );
    assert!(fs::read_to_string(&log)
        .unwrap()
        .contains("plugin update ai-dev-team@mvanvu -y"));
    let version = run(&["version"]);
    assert_eq!(
        text(&version),
        "plugin: installed 1.0.1 · upstream 1.0.1 · up to date\n"
    );
}

#[test]
fn team_browser_without_a_browser_and_url_quoting() {
    let t = Tmp::new();
    let run = |args: &[&str]| {
        script("team-browser.sh")
            .args(args)
            .env("TEAM_TOOLS", t.path())
            .env("AI_DEV_TEAM_CDP_PORT", "1")
            .env("AI_DEV_TEAM_CHROME", "/nonexistent/chrome")
            .env("DISPLAY", ":none")
            .output()
            .unwrap()
    };
    for action in ["status", "stop"] {
        let got = run(&[action]);
        assert_eq!(got.status.code(), Some(1));
        assert!(text(&got).contains("not running"), "{}", text(&got));
    }
    assert_eq!(run(&["open"]).status.code(), Some(64));
    for args in [&["start"][..], &["open", "http://x"]] {
        let started = run(args);
        assert_eq!(started.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&started.stderr).contains("no Chrome"));
    }
    let bogus = run(&["bogus"]);
    assert_eq!(bogus.status.code(), Some(64));
    assert!(text(&bogus).contains("Usage"));
    let quoted = cmd(refs().join("tool"))
        .args([
            "snippet",
            "url-quote",
            "http://h:1/a b?x=é&y=[1]#top;~+,@%20",
        ])
        .output()
        .unwrap();
    assert_eq!(
        text(&quoted),
        "http://h:1/a%20b?x=%C3%A9&y=%5B1%5D%23top;~+,@%20\n"
    );
}

#[test]
fn end_clean_fix_deletes_ignored_build_output_and_big_qa_artifacts_only() {
    let t = Tmp::new();
    let repo = t.path().join("r");
    for rel in [
        "src/a.txt",
        "target/debug/x",
        "node_modules/m/y",
        ".ai-dev-team/workspace/qa-artifacts/T1/home/z",
    ] {
        let path = repo.join(rel);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, "x".repeat(2048)).unwrap();
    }
    fs::write(
        repo.join(".gitignore"),
        "target/\nnode_modules/\n.ai-dev-team/workspace/qa-artifacts/\n",
    )
    .unwrap();
    git(&repo, &["init", "-q"]);
    git(&repo, &["add", "src", ".gitignore"]);
    let run = |fix: bool| {
        let mut c = script("rule-checks.sh");
        c.arg("end-clean").arg(&repo);
        if fix {
            c.arg("--fix");
        }
        c.env("AI_DEV_TEAM_DISK_MIN_MB", "0")
            .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
            .env("AI_DEV_TEAM_PROC_SCAN", "0")
            .output()
            .unwrap()
    };
    let dry = run(false);
    assert_eq!(dry.status.code(), Some(1), "{}", text(&dry));
    assert!(
        repo.join("target/debug/x").exists(),
        "a dry run deletes nothing"
    );
    let fix = run(true);
    assert!(text(&fix).contains("end-clean: ok"), "{}", text(&fix));
    for gone in ["target", ".ai-dev-team/workspace/qa-artifacts/T1/home"] {
        assert!(!repo.join(gone).exists(), "{gone} is left");
    }
    for kept in ["src/a.txt", "node_modules/m/y"] {
        assert!(repo.join(kept).exists(), "{kept} is lost");
    }
}

fn put(path: PathBuf, body: &str) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, body).unwrap();
}

/// A repository under a path with a space, its team folder and the ignore lines the resolve snippet writes.
fn archive_repo(t: &Tmp) -> (PathBuf, PathBuf) {
    let repo = t.path().join("my repo");
    let state = repo.join(".ai-dev-team");
    put(
        state.join(".gitignore"),
        "**/qa-artifacts/\n**/*.png\n**/.task-base/\n",
    );
    git(t.path(), &["init", "-q", "my repo"]);
    git(&repo, &["add", "."]);
    git(&repo, &["commit", "-qm", "init"]);
    (repo, state)
}

fn generated(archive: &Path) {
    put(archive.join("qa-artifacts/T1/big one.bin"), "x");
    put(archive.join(".task-base/T1"), "x");
    put(archive.join("shots/a b.png"), "x");
}

fn prune(t: &Tmp, args: &[&std::ffi::OsStr]) -> Output {
    script("rule-checks.sh")
        .args(args)
        .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
        .env("AI_DEV_TEAM_SLOTS", "1")
        .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0")
        .env("AI_DEV_TEAM_PROC_SCAN", "0")
        .output()
        .unwrap()
}

const ROWS: &str = "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n| T2 | b | todo |\n";

#[test]
fn prune_archives_clears_every_closed_batch_in_one_run() {
    let t = Tmp::new();
    let (repo, state) = archive_repo(&t);
    let archive = |n: usize| state.join(format!("workspace_2025010{n}-1000"));
    for n in 1..=8 {
        put(archive(n).join("02_tasks.md"), &format!("board {n}\n"));
    }
    put(archive(1).join("01_spec.md"), "# Spec: Order list — filters\n\n## Goal\nx\n");
    put(archive(1).join("02_tasks.md"), ROWS);
    put(archive(1).join("02_tasks-polish.md"), ROWS);
    put(archive(2).join("01_spec.md"), "# Danh sách đơn hàng\n\n## Goal\nFilter orders\n");
    put(archive(3).join("01_spec.md"), "\n## Goal\n\nExport the monthly report\n");
    let live = state.join("workspace");
    put(live.join("02_tasks.md"), ROWS);
    generated(&live);
    put(state.join("memory/history.md"), "- 2025-01-04 batch four: `workspace_20250104-1000`.");
    git(&repo, &["add", "."]);
    git(&repo, &["commit", "-qm", "archives"]);
    put(archive(4).join("02_tasks.md"), "changed after the commit\n");
    put(archive(5).join("notes/04 dev.md"), "never committed\n");
    put(archive(6).join("staged.md"), "x");
    git(&repo, &["add", "."]);
    put(archive(9).join("a\nb"), "x");
    for n in 1..=8 {
        generated(&archive(n));
    }
    let outside = t.path().join("outside");
    put(outside.join("f"), "x");
    std::os::unix::fs::symlink(&outside, archive(7).join("link")).unwrap();
    std::os::unix::fs::symlink(&outside, state.join("workspace_20250110-1000")).unwrap();
    let alike = [
        "workspace_old/a", "workspace_20250101-1000-2/a", "workspace_20250101-1000.bak/a", "workspace_2025010-1000/a",
        "workspace_20250111-1000", "xworkspace_20250101-1000/a",
    ];
    for name in alike {
        put(state.join(name), "x");
    }
    let run = prune(&t, &["prune-archives".as_ref(), state.as_os_str()]);
    let out = text(&run);
    assert_eq!(run.status.code(), Some(0), "{out}");
    for n in 1..=9 {
        assert!(!archive(n).exists(), "{n} is left: {out}");
    }
    for name in alike.iter().copied().chain(["workspace/02_tasks.md", "workspace/qa-artifacts/T1/big one.bin"]) {
        assert!(state.join(name).exists(), "{name} is lost: {out}");
    }
    assert!(outside.join("f").exists() && state.join("workspace_20250110-1000").is_symlink(), "{out}");
    let history = fs::read_to_string(state.join("memory/history.md")).unwrap();
    let lines: Vec<&str> = history.lines().collect();
    assert_eq!(lines.len(), 9, "{history}");
    for want in [
        "- 2025-01-04 batch four: `workspace_20250104-1000`.",
        "- workspace_20250101-1000: Order list — filters; 2 of 4 rows finished, open: T2",
        "- workspace_20250102-1000",
        "- workspace_20250103-1000: Export the monthly report",
        "- workspace_20250105-1000",
    ] {
        assert!(lines.contains(&want), "{want}: {history}");
    }
    let tracked = out.lines().find(|l| l.contains("commit the removal of tracked files")).unwrap_or("");
    assert!(tracked.contains("workspace_20250101-1000") && !tracked.contains("workspace_20250109-1000"), "{out}");
    assert!(!out.contains("at most 5"), "{out}");
    let long = "- 2025-01-09 five lines\n  a\n  b\n  c\n  d\n- 2025-01-10 six lines\n  a\n\n  b\n  c\n  d\n  e\n";
    let history = history + long;
    fs::write(state.join("memory/history.md"), &history).unwrap();
    let again = prune(&t, &["prune-archives".as_ref(), state.as_os_str()]);
    assert_eq!(again.status.code(), Some(0), "{}", text(&again));
    assert!(text(&again).contains("an entry of 6 lines (at most 5): - 2025-01-10 six"), "{}", text(&again));
    assert_eq!(text(&again).matches("at most 5").count(), 1, "{}", text(&again));
    assert_eq!(fs::read_to_string(state.join("memory/history.md")).unwrap(), history);
    let keep = prune(&t, &["prune-archives".as_ref(), state.as_os_str(), "1".as_ref()]);
    assert_eq!(keep.status.code(), Some(64), "a count of archives to keep is no longer read");
}

#[test]
fn prune_archives_keeps_an_archive_it_cannot_name_or_that_just_changed() {
    let t = Tmp::new();
    let state = t.path().join("no repo/.ai-dev-team");
    let archive = state.join("workspace_20250101-1000");
    put(archive.join("02_tasks.md"), ROWS);
    generated(&archive);
    let run = || prune(&t, &["prune-archives".as_ref(), state.as_os_str()]);
    fs::create_dir_all(state.join("memory/history.md")).unwrap();
    let kept = run();
    assert_eq!(kept.status.code(), Some(1), "{}", text(&kept));
    assert!(text(&kept).contains("workspace_20250101-1000: ") && text(&kept).contains("cannot be written"), "{}", text(&kept));
    assert!(archive.join("qa-artifacts/T1/big one.bin").exists(), "{}", text(&kept));
    fs::remove_dir_all(state.join("memory")).unwrap();

    put(archive.join("notes.md"), "x");
    let recent = script("rule-checks.sh").arg("prune-archives").arg(&state).output().unwrap();
    assert_eq!(recent.status.code(), Some(0), "{}", text(&recent));
    assert!(text(&recent).contains("next run") && archive.join("02_tasks.md").exists(), "{}", text(&recent));
    assert!(!state.join("memory/history.md").exists(), "no entry before the archive goes");
    let done = run();
    assert!(!archive.exists(), "{}", text(&done));
    let history = fs::read_to_string(state.join("memory/history.md")).unwrap();
    assert_eq!(history, "- workspace_20250101-1000: 1 of 2 rows finished, open: T2\n");
}

#[cfg(target_os = "linux")]
#[test]
fn prune_archives_keeps_only_a_claude_config_a_process_uses() {
    let t = Tmp::new();
    let (_repo, state) = archive_repo(&t);
    let archive = state.join("workspace_20250101-1000");
    let qa = archive.join("qa-artifacts/M5");
    let (env, cwd, open, idle) = (qa.join("env [1]"), qa.join("cwd"), qa.join("open"), qa.join("idle"));
    for dir in [&env, &cwd, &open, &idle] {
        put(dir.join(".credentials.json"), "secret-value");
        put(dir.join("logs/a.log"), "x");
    }
    put(archive.join("02_tasks.md"), ROWS);
    generated(&archive);
    let sleeper = || {
        let mut c = cmd("sleep");
        c.arg("60").stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
        c
    };
    let mut users = [
        sleeper().env("CLAUDE_CONFIG_DIR", &env).spawn().unwrap(),
        sleeper().current_dir(&cwd).spawn().unwrap(),
        sleeper().stdin(fs::File::open(open.join("logs/a.log")).unwrap()).spawn().unwrap(),
        sleeper().env("CLAUDE_CONFIG_DIR", t.path()).spawn().unwrap(),
    ];
    let run = || prune(&t, &["prune-archives".as_ref(), state.as_os_str()]);
    let busy = run();
    let out = text(&busy);
    for user in &mut users {
        user.kill().unwrap();
        user.wait().unwrap();
    }
    for (dir, name) in [(&env, "env [1]"), (&cwd, "cwd"), (&open, "open")] {
        assert!(dir.join(".credentials.json").exists() && dir.join("logs/a.log").exists(), "{name}: {out}");
        assert!(out.contains(&format!("M5/{name}: ")), "{name}: {out}");
    }
    for gone in ["qa-artifacts/M5/idle", "qa-artifacts/T1", "02_tasks.md", ".task-base", "shots"] {
        assert!(!archive.join(gone).exists(), "{gone}: {out}");
    }
    assert!(!out.contains("secret-value") && busy.status.code() == Some(0), "{out}");
    let free = run();
    assert!(!archive.exists(), "{}", text(&free));
    let history = fs::read_to_string(state.join("memory/history.md")).unwrap();
    assert_eq!(history.lines().count(), 1, "{history}");
}

#[test]
fn end_clean_prunes_archives_while_a_heavy_command_runs() {
    let t = Tmp::new();
    let (repo, state) = archive_repo(&t);
    let archive = state.join("workspace_20261101-1000");
    let linked = state.join("workspace_20261102-1000");
    let outside = t.path().join("outside");
    put(outside.join("f"), "x");
    put(archive.join("02_tasks.md"), "board\n");
    git(&repo, &["add", "."]);
    git(&repo, &["commit", "-qm", "archive"]);
    generated(&archive);
    fs::create_dir_all(&linked).unwrap();
    std::os::unix::fs::symlink(&outside, linked.join("qa-artifacts")).unwrap();
    let live = state.join("workspace/qa-artifacts/T9");
    put(live.join("home/.claude.json"), "{}");
    put(live.join("old/b.bin"), "x");
    let end_clean = |fix: bool| {
        let mut args = vec!["end-clean".as_ref(), repo.as_os_str()];
        if fix {
            args.push("--fix".as_ref());
        }
        prune(&t, &args)
    };
    let dry = end_clean(false);
    assert_eq!(dry.status.code(), Some(1), "{}", text(&dry));
    assert!(text(&dry).contains("prune-archives"), "{}", text(&dry));
    assert!(archive.join("shots/a b.png").exists() && !state.join("memory").exists());

    let slot = hold_slot(t.path());
    let busy = end_clean(true);
    drop(slot);
    let out = text(&busy);
    assert!(out.contains("a heavy command is running"), "{out}");
    let proof = format!("COST-22 end-clean --fix ran for {}", repo.canonicalize().unwrap().display());
    assert_eq!(out.lines().last(), Some(proof.as_str()), "the line the guard reads: {out}");
    assert!(!archive.exists() && !linked.exists(), "{out}");
    assert!(outside.join("f").exists(), "{out}");

    let mut fix = script("rule-checks.sh");
    let done = fix
        .arg("end-clean")
        .arg(&repo)
        .arg("--fix")
        .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
        .env("AI_DEV_TEAM_DISK_MIN_MB", "0")
        .env("AI_DEV_TEAM_PROC_SCAN", "0")
        .output()
        .unwrap();
    assert!(live.join("home/.claude.json").exists(), "{}", text(&done));
    assert!(!live.join("old").exists(), "{}", text(&done));
    assert!(outside.join("f").exists(), "{}", text(&done));
}

#[test]
fn prune_archives_leaves_an_archive_whose_close_step_just_ran() {
    let t = Tmp::new();
    let (repo, state) = archive_repo(&t);
    let (live, archive) = (state.join("workspace"), state.join("workspace_20250101-1000"));
    put(live.join("02_tasks.md"), ROWS);
    put(live.join("04_dev_T2.md"), "notes of an open row\n");
    put(live.join(".task-base/T2"), "x");
    for file in ["02_tasks.md", "04_dev_T2.md", ".task-base/T2"] {
        let old = std::time::SystemTime::now() - std::time::Duration::from_secs(3600);
        fs::File::open(live.join(file)).unwrap().set_modified(old).unwrap();
    }
    fs::rename(&live, &archive).unwrap();
    let at = |mode: &str, path: &Path, minutes: &str| {
        let mut c = script("rule-checks.sh");
        c.arg(mode).arg(path);
        if mode == "end-clean" {
            c.arg("--fix");
        }
        c.env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
            .env("AI_DEV_TEAM_DISK_MIN_MB", "0")
            .env("AI_DEV_TEAM_PROC_SCAN", "0")
            .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", minutes)
            .output()
            .unwrap()
    };
    let run = at("prune-archives", &state, "5");
    assert_eq!(run.status.code(), Some(0), "the close step goes on: {}", text(&run));
    assert!(text(&run).contains("next run"), "{}", text(&run));
    for file in ["02_tasks.md", "04_dev_T2.md", ".task-base/T2"] {
        assert!(archive.join(file).exists(), "{file}: {}", text(&run));
    }
    at("end-clean", &repo, "5");
    assert!(archive.join("04_dev_T2.md").exists(), "end-clean of another session");
    let later = at("prune-archives", &state, "0");
    assert!(!archive.exists(), "{}", text(&later));
}

#[cfg(target_os = "linux")]
#[test]
fn prune_archives_keeps_a_config_a_process_names_by_its_old_path() {
    let t = Tmp::new();
    let (_repo, state) = archive_repo(&t);
    let (live, archive) = (state.join("workspace"), state.join("workspace_20250101-1000"));
    for name in ["used", "idle"] {
        put(live.join("qa-artifacts/M5").join(name).join(".credentials.json"), "x");
    }
    let mut user = cmd("sleep")
        .arg("60")
        .env("CLAUDE_CONFIG_DIR", live.join("qa-artifacts/M5/used"))
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    fs::rename(&live, &archive).unwrap();
    let moved = prune(&t, &["prune-archives".as_ref(), state.as_os_str()]);
    put(live.join("qa-artifacts/M5/used/.credentials.json"), "x");
    let twin = prune(&t, &["prune-archives".as_ref(), state.as_os_str()]);
    user.kill().unwrap();
    user.wait().unwrap();
    for run in [&moved, &twin] {
        assert_eq!(run.status.code(), Some(0), "{}", text(run));
        assert!(text(run).contains("M5/used: "), "{}", text(run));
    }
    assert!(archive.join("qa-artifacts/M5/used/.credentials.json").exists(), "{}", text(&twin));
    assert!(!archive.join("qa-artifacts/M5/idle").exists(), "{}", text(&moved));
    prune(&t, &["prune-archives".as_ref(), state.as_os_str()]);
    assert!(!archive.exists());
}

#[test]
fn end_clean_and_disk_leave_what_prune_archives_kept() {
    let t = Tmp::new();
    let (repo, state) = archive_repo(&t);
    let archive = state.join("workspace_20250101-1000");
    let (big, built) = (archive.join("qa-artifacts/T1/big.bin"), archive.join("qa-artifacts/T1/target/a"));
    put(big.clone(), "x");
    put(built.clone(), "x");
    fs::create_dir_all(state.join("memory/history.md")).unwrap();
    for (mode, floor) in [("end-clean", None), ("disk", Some("0"))] {
        let run = script("rule-checks.sh")
            .arg(mode)
            .arg(&repo)
            .args(floor)
            .arg("--fix")
            .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
            .env("AI_DEV_TEAM_DISK_MIN_MB", "0")
            .env("AI_DEV_TEAM_PROC_SCAN", "0")
            .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0")
            .output()
            .unwrap();
        assert!(big.exists() && built.exists(), "{mode}: {}", text(&run));
    }
}

#[test]
fn end_clean_runs_where_the_project_root_is_no_work_tree() {
    let t = Tmp::new();
    let (plain, bare) = (t.path().join("no repo"), t.path().join("bare one"));
    fs::create_dir_all(&plain).unwrap();
    fs::create_dir_all(&bare).unwrap();
    git(&bare, &["init", "-q", "--bare", ".bare"]);
    fs::write(bare.join(".git"), "gitdir: ./.bare\n").unwrap();
    let outer = t.path().join("outer");
    let inner = outer.join("project");
    put(outer.join("build/a"), "x");
    put(outer.join(".gitignore"), "build/\n");
    git(t.path(), &["init", "-q", "outer"]);
    fs::create_dir_all(&inner).unwrap();
    for repo in [&plain, &bare, &inner] {
        let state = repo.join(".ai-dev-team");
        let archive = state.join("workspace_20250101-1000");
        put(archive.join("02_tasks.md"), ROWS);
        put(state.join("workspace/02_tasks.md"), ROWS);
        put(state.join("workspace/qa-artifacts/T1/big"), "x");
        put(repo.join("build/a"), "x");
        let end_clean = |fix: Option<&str>| {
            script("rule-checks.sh")
                .arg("end-clean")
                .arg(repo)
                .args(fix)
                .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
                .env("AI_DEV_TEAM_PROC_SCAN", "0")
                .env("AI_DEV_TEAM_DISK_MIN_MB", "0")
                .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0")
                .output()
                .unwrap()
        };
        let dry = end_clean(None);
        assert_eq!(dry.status.code(), Some(1), "{}", text(&dry));
        assert!(archive.exists() && !text(&dry).contains(" ran for "), "{}", text(&dry));
        let run = end_clean(Some("--fix"));
        let out = text(&run);
        assert!(out.ends_with(&format!("COST-22 end-clean --fix ran for {}\n", repo.display())), "{out}");
        assert!(!archive.exists() && !state.join("workspace/qa-artifacts/T1/big").exists(), "{out}");
        assert!(state.join("workspace/02_tasks.md").exists() && outer.join("build/a").exists(), "{out}");
        assert_eq!(repo.join("build/a").exists(), repo != &inner, "without git nothing tells what is ignored: {out}");
        assert_eq!(run.status.code(), Some(0), "{out}");
        if repo != &inner {
            let disk = script("rule-checks.sh").arg("disk").arg(repo).arg("--fix").output().unwrap();
            assert_eq!(disk.status.code(), Some(64), "never on /: {}", text(&disk));
        }
    }
    let none = prune(&t, &["end-clean".as_ref(), t.path().join("gone").as_os_str(), "--fix".as_ref()]);
    assert_eq!(none.status.code(), Some(64), "{}", text(&none));
}

#[test]
fn two_prunes_at_once_write_one_digest_line() {
    let t = Tmp::new();
    let (_repo, state) = archive_repo(&t);
    let archive = state.join("workspace_20250101-1000");
    put(archive.join("02_tasks.md"), ROWS);
    let slow = t.path().join("slow-tool");
    fs::write(&slow, format!("#!/bin/sh\nsleep 0.7\nexec '{TOOL}' \"$@\"\n")).unwrap();
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(&slow, fs::Permissions::from_mode(0o755)).unwrap();
    let start = || {
        script("rule-checks.sh")
            .arg("prune-archives")
            .arg(&state)
            .env("AI_DEV_TEAM_TOOL", &slow)
            .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .unwrap()
    };
    let mut runs = [start(), start()];
    for run in &mut runs {
        run.wait().unwrap();
    }
    let history = fs::read_to_string(state.join("memory/history.md")).unwrap();
    assert_eq!(history, "- workspace_20250101-1000: 1 of 2 rows finished, open: T2\n");
    let left: Vec<_> = fs::read_dir(state.join("memory")).unwrap().flatten().map(|e| e.file_name()).collect();
    assert_eq!(left.len(), 2, "{left:?}");

    let index = fs::read_to_string(state.join("memory/MEMORY.md")).unwrap();
    assert_eq!(index.matches("](history.md)").count(), 1, "{index}");
    fs::write(state.join("memory/MEMORY.md"), "- [Batches](history.md) — mine").unwrap();
    put(state.join("workspace_20250102-1000/02_tasks.md"), ROWS);
    let mut again = start();
    again.wait().unwrap();
    assert_eq!(fs::read_to_string(state.join("memory/MEMORY.md")).unwrap(), "- [Batches](history.md) — mine");
    put(state.join("workspace_20250103-1000/02_tasks.md"), ROWS);
    fs::write(state.join("memory/history.md.lock"), "").unwrap();
    let mut stale = start();
    stale.wait().unwrap();
    assert!(!state.join("workspace_20250103-1000").exists(), "the lock of a killed run does not hold for ever");
}

#[test]
fn prune_archives_names_its_state_folder_and_what_the_user_must_delete() {
    let t = Tmp::new();
    let (repo, state) = archive_repo(&t);
    let archive = state.join("workspace_20250101-1000");
    put(archive.join("qa-artifacts/M5/cfg/.claude.json"), "{}");
    put(archive.join("02_tasks.md"), ROWS);
    put(state.join("workspace/02_tasks.md"), ROWS);
    put(state.join("workspace/02_tasks_b.md"), ROWS);
    put(state.join("workspace/02_tasks-log.md"), "- old\n");
    let end_clean = |fix: Option<&str>| {
        script("rule-checks.sh")
            .arg("end-clean")
            .arg(&repo)
            .args(fix)
            .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
            .env("AI_DEV_TEAM_PROC_SCAN", "0")
            .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0")
            .env("AI_DEV_TEAM_PROC_DIR", t.path().join("no proc"))
            .output()
            .unwrap()
    };
    let pruned = format!("COST-22 prune-archives: {}: ", state.display());
    let ran = format!("COST-22 end-clean --fix ran for {}\n", repo.display());
    let dry = text(&end_clean(None));
    assert!(!dry.contains(&pruned) && !dry.contains(&ran), "a dry run is no clean-up: {dry}");
    let out = text(&end_clean(Some("--fix")));
    assert!(out.contains(&pruned) && out.ends_with(&ran), "{out}");
    assert!(archive.join("qa-artifacts/M5/cfg/.claude.json").exists() && !archive.join("02_tasks.md").exists(), "{out}");
    let kept = out.lines().find(|l| l.contains("M5/cfg: ")).unwrap_or("");
    assert!(kept.contains("the user deletes it"), "no /proc, so no later run can tell: {out}");
    let boards: Vec<&str> = out.lines().filter(|l| l.contains("second board")).collect();
    assert_eq!(boards.len(), 1, "{out}");
    assert!(boards[0].contains("02_tasks_b.md") && boards[0].contains("team-paths.md"), "{out}");
}

/// A local server; returns its port and the requests it got, headers included.
fn serve(answer: impl Fn(&str) -> String + Send + Sync + 'static) -> (u16, Arc<Mutex<Vec<String>>>) {
    let answer = Arc::new(answer);
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let seen = Arc::new(Mutex::new(Vec::new()));
    let log = seen.clone();
    std::thread::spawn(move || {
        use std::io::{Read, Write};
        for mut conn in listener.incoming().flatten() {
            let (log, answer) = (log.clone(), answer.clone());
            std::thread::spawn(move || {
                let mut buf = [0u8; 8192];
                let n = conn.read(&mut buf).unwrap_or(0);
                let request = String::from_utf8_lossy(&buf[..n]).into_owned();
                log.lock().unwrap().push(request.clone());
                let _ = conn.write_all(answer(&request).as_bytes());
            });
        }
    });
    (port, seen)
}

/// `head`: the status, then header lines.
fn answer(head: &str, body: &str) -> String {
    format!("HTTP/1.0 {head}\r\nContent-Length: {}\r\n\r\n{body}", body.len())
}

/// A server that gives every request the same answer.
fn web_server(header: &'static str, body: &'static str) -> (u16, Arc<Mutex<Vec<String>>>) {
    serve(move |_| answer(&format!("200 OK\r\n{header}"), body))
}

/// A stand-in browser: a shell loop whose arguments carry the profile flag as Chrome's do, and, when it answers, a
/// DevTools endpoint served by this test (port written to the profile's DevToolsActivePort as Chrome writes it).
fn fake_browser(tools: &Path, key: &str, answering: bool) -> std::process::Child {
    let prof = tools.join("chrome-profiles").join(key);
    fs::create_dir_all(&prof).unwrap();
    if answering {
        let (port, _) = web_server("Content-Type: application/json", "[]");
        fs::write(
            prof.join("DevToolsActivePort"),
            format!("{port}\n/devtools/browser/x\n"),
        )
        .unwrap();
    }
    // a loop, not one command: a shell would exec a lone `sleep` and drop the flag from the process's arguments
    Command::new("sh")
        .args(["-c", "while :; do sleep 1; done", "fake-chrome"])
        .arg(format!("--user-data-dir={}", prof.display()))
        .arg("x")
        .spawn()
        .unwrap()
}

#[test]
fn team_browser_watch_stops_only_this_profiles_idle_or_hung_browser() {
    let t = Tmp::new();
    let watch = |key: &str, idle_s: Option<&str>| {
        let mut c = script("team-browser.sh");
        c.arg("watch")
            .env("TEAM_TOOLS", t.path())
            .env("AI_DEV_TEAM_BROWSER_KEY", key)
            .env("AI_DEV_TEAM_BROWSER_POLL_S", "1")
            .env("AI_DEV_TEAM_BROWSER_HANG_POLLS", "2")
            .env_remove("AI_DEV_TEAM_CDP_PORT");
        if let Some(s) = idle_s {
            c.env("AI_DEV_TEAM_BROWSER_IDLE_S", s);
        }
        c.output().unwrap()
    };
    // bystanders: another project's browser, and one whose profile path only starts like the idle one's
    let mut bystanders = [
        fake_browser(t.path(), "other", true),
        fake_browser(t.path(), "idle2", true),
    ];
    let mut idle_one = fake_browser(t.path(), "idle", true);
    let mut hung_one = fake_browser(t.path(), "hung", false);
    let idle_out = watch("idle", Some("2"));
    let hung_out = watch("hung", None);
    let stopped = |child: &mut std::process::Child| {
        let started = std::time::Instant::now();
        while started.elapsed() < std::time::Duration::from_secs(10) {
            if child.try_wait().unwrap().is_some() {
                return true;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        false
    };
    let gone = [stopped(&mut idle_one), stopped(&mut hung_one)];
    let still: Vec<bool> = bystanders
        .iter_mut()
        .map(|b| b.try_wait().unwrap().is_none())
        .collect();
    let running = script("team-browser.sh")
        .arg("running")
        .env("TEAM_TOOLS", t.path())
        .env("AI_DEV_TEAM_BROWSER_KEY", "other")
        .output()
        .unwrap();
    for child in bystanders.iter_mut().chain([&mut idle_one, &mut hung_one]) {
        let _ = child.kill();
        let _ = child.wait();
    }
    let (idle_err, hung_err) = (
        String::from_utf8_lossy(&idle_out.stderr),
        String::from_utf8_lossy(&hung_out.stderr),
    );
    assert_eq!(gone, [true, true], "{idle_err} {hung_err}");
    assert_eq!(still, [true, true], "bystanders must stay");
    assert!(idle_err.contains("no use for 2 s"), "{idle_err}");
    assert!(
        hung_err.contains("has not answered for 2 polls"),
        "{hung_err}"
    );
    assert_eq!(running.status.code(), Some(0));
    assert!(
        !t.path().join("chrome-profiles/other.used").exists(),
        "running records no use"
    );
}

/// Stops the browser of a test that fails halfway.
struct StopBrowser<'a>(&'a dyn Fn(&Path, &[&str], Option<&Path>) -> Output, PathBuf);

impl Drop for StopBrowser<'_> {
    fn drop(&mut self) {
        (self.0)(&self.1, &["stop"], None);
    }
}

/// A browser binary for `AI_DEV_TEAM_CHROME` that shows nothing: it writes `port` to its profile as Chrome does and
/// adds its arguments as a line to the second file returned.
fn launchable_browser(dir: &Path, port: u16) -> (PathBuf, PathBuf) {
    use std::os::unix::fs::PermissionsExt;
    let (chrome, launches) = (dir.join("fake-chrome"), dir.join("launches"));
    fs::write(
        &chrome,
        format!(
            "#!/bin/sh\necho \"$@\" >>'{}'\nfor a; do case $a in --user-data-dir=*) p=${{a#*=}};; esac; done\n\
             printf '{port}\\n/devtools/browser/x\\n' >\"$p/DevToolsActivePort\"\nwhile :; do sleep 1; done\n",
            launches.display()
        ),
    )
    .unwrap();
    fs::set_permissions(&chrome, fs::Permissions::from_mode(0o755)).unwrap();
    (chrome, launches)
}

#[test]
fn team_browser_starts_hidden_and_shows_a_window_only_for_open() {
    let t = Tmp::new();
    let (port, seen) = web_server("Content-Type: application/json", "[]");
    let (chrome, launches) = launchable_browser(t.path(), port);
    let call = |args: &[&str], display: bool, headless: bool| {
        let mut c = script("team-browser.sh");
        c.args(args)
            .current_dir(t.path())
            .env("TEAM_TOOLS", t.path().join("tools"))
            .env("AI_DEV_TEAM_CHROME", &chrome)
            .env("AI_DEV_TEAM_BROWSER_KEY", "k")
            .env_remove("DISPLAY")
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("AI_DEV_TEAM_HEADLESS")
            .env_remove("AI_DEV_TEAM_CDP_PORT")
            .env_remove("TEAM_STATE");
        if display {
            c.env("DISPLAY", ":none");
        }
        if headless {
            c.env("AI_DEV_TEAM_HEADLESS", "1");
        }
        c.output().unwrap()
    };
    let run = |args: &[&str]| call(args, true, false);
    let _stop = StopBrowser(&|_, args, _| run(args), t.path().to_path_buf());
    let last_launch = || fs::read_to_string(&launches).unwrap_or_default().lines().last().unwrap_or("").to_string();
    let count = || fs::read_to_string(&launches).unwrap_or_default().lines().count();
    let tabs = || seen.lock().unwrap().iter().filter(|r| r.starts_with("PUT ")).count();
    let err = |o: &Output| String::from_utf8_lossy(&o.stderr).into_owned();
    let endpoint = format!("endpoint: http://127.0.0.1:{port}");

    for headless in [false, true] {
        let hidden = call(&["start"], true, headless);
        assert_eq!(text(&hidden), format!("{endpoint}\nmode: headless\n"), "{}", err(&hidden));
        let flags = last_launch();
        assert!(flags.contains("--headless=new") && flags.contains("--window-size=1280,800"), "{flags}");
        assert!(flags.contains("--no-startup-window"), "{flags}");
        if !headless {
            assert_eq!(run(&["stop"]).status.code(), Some(0));
        }
    }
    let refused = run(&["open", "http://app/signin"]);
    assert_eq!(refused.status.code(), Some(4));
    assert!(err(&refused).contains("no agent uses it") && err(&refused).contains("open again"), "{}", err(&refused));
    assert_eq!((tabs(), count()), (0, 2), "the hidden browser stays as it is");
    if cfg!(target_os = "linux") {
        let blind = call(&["open", "http://app/signin"], false, false);
        assert!(blind.status.code() == Some(4) && err(&blind).contains("no display"), "{}", err(&blind));
        assert_eq!(run(&["running"]).status.code(), Some(0));
    }
    assert_eq!(run(&["stop"]).status.code(), Some(0));
    if cfg!(target_os = "linux") {
        let blind = call(&["open", "http://app/signin"], false, false);
        assert!(blind.status.code() == Some(4) && err(&blind).contains("no display"), "{}", err(&blind));
        assert_eq!(count(), 2, "nothing starts without a display");
    }

    let shown = run(&["open", "http://app/signin"]);
    assert_eq!(text(&shown), format!("{endpoint}\nmode: window\n"), "{}", err(&shown));
    let told = |o: &Output, before: &str| {
        let out = text(o);
        let note = out.strip_prefix(before).unwrap_or_else(|| panic!("{out}")).to_string();
        assert!(note.lines().count() == 1 && note.contains("the leader") && note.contains("stop"), "{note}");
    };
    told(&run(&["status"]), &format!("{endpoint}\nmode: window\n"));
    let flags = last_launch();
    assert!(!flags.contains("headless") && !flags.contains("--window-size"), "{flags}");
    assert!(flags.ends_with(" http://app/signin") && !flags.contains("--no-startup-window"), "{flags}");
    assert_eq!(tabs(), 0, "the start itself opens the page");
    told(&run(&["start"]), &format!("{endpoint} (already running, window)\n"));
    let more = run(&["open", "http://app/other"]);
    assert_eq!((more.status.code(), tabs(), count()), (Some(0), 1, 3), "{}", err(&more));
    // the window is there already, whatever this session's display
    assert_eq!(call(&["open", "http://app/third"], false, false).status.code(), Some(0));
    assert_eq!(run(&["stop"]).status.code(), Some(0));
    assert!(text(&run(&["start"])).contains("mode: headless"));
    assert_eq!(run(&["stop"]).status.code(), Some(0));
}

#[test]
fn team_browser_is_one_per_repository_and_later_calls_add_tabs_to_it() {
    let t = Tmp::new();
    let (main, wt, link) = (t.path().join("main"), t.path().join("wt"), t.path().join("link"));
    fs::create_dir_all(main.join("sub")).unwrap();
    git(&main, &["init", "-q"]);
    git(&main, &["commit", "-q", "--allow-empty", "-m", "a"]);
    git(&main, &["worktree", "add", "-q", wt.to_str().unwrap()]);
    std::os::unix::fs::symlink(&main, &link).unwrap();
    for dir in [&main, &wt] {
        fs::create_dir_all(dir.join(".ai-dev-team")).unwrap();
    }
    let (port, seen) = web_server("Content-Type: application/json", "[]");
    let (chrome, launches) = launchable_browser(t.path(), port);
    let run = |dir: &Path, args: &[&str], state: Option<&Path>| {
        let mut c = script("team-browser.sh");
        c.args(args)
            .current_dir(dir)
            .env("TEAM_TOOLS", t.path().join("tools"))
            .env("AI_DEV_TEAM_CHROME", &chrome)
            .env("DISPLAY", ":none")
            .env_remove("AI_DEV_TEAM_HEADLESS")
            .env_remove("AI_DEV_TEAM_BROWSER_KEY")
            .env_remove("AI_DEV_TEAM_CDP_PORT")
            .env_remove("TEAM_STATE");
        if let Some(s) = state {
            c.env("TEAM_STATE", s);
        }
        c.output().unwrap()
    };
    // a submodule's git folder and a bare repository lie beside those of others
    let (sub, bare) = (t.path().join("super"), t.path().join("bare"));
    for name in ["a", "b"] {
        fs::create_dir_all(sub.join(name).join(".ai-dev-team")).unwrap();
        fs::create_dir_all(sub.join(".git/modules")).unwrap();
        git(&sub.join(name), &["init", "-q", "--separate-git-dir", sub.join(".git/modules").join(name).to_str().unwrap()]);
        fs::create_dir_all(bare.join(name)).unwrap();
        git(&bare.join(name), &["init", "-q", "--bare"]);
    }
    for (one, other, state) in [
        (sub.join("a"), sub.join("b"), Some(sub.join("b/.ai-dev-team"))),
        (bare.join("a"), bare.join("b"), None),
    ] {
        assert_eq!(run(&one, &["start"], None).status.code(), Some(0));
        let _stop = StopBrowser(&run, one);
        assert_eq!(text(&run(&other, &["status"], state.as_deref())), "not running\n", "{}", other.display());
    }
    fs::remove_file(&launches).unwrap();
    let first = run(&main, &["start"], None);
    let _stop = StopBrowser(&run, main.clone());
    assert_eq!(first.status.code(), Some(0), "{}", String::from_utf8_lossy(&first.stderr));
    let states = [&main, &wt, &link].map(|d| d.join(".ai-dev-team"));
    let relative = PathBuf::from(".ai-dev-team");
    for (dir, state) in [
        (&wt, None),
        (&main.join("sub"), None),
        (&wt, Some(&states[0])),
        (&main, Some(&states[1])),
        (&main, Some(&states[2])),
        (&wt, Some(&relative)),
    ] {
        let got = run(dir, &["status"], state.map(PathBuf::as_path));
        let want = format!("endpoint: http://127.0.0.1:{port}\nmode: headless\n");
        assert_eq!(text(&got), want, "{} {state:?}", dir.display());
    }
    let again = run(&wt, &["start", "http://app/one"], Some(&states[0]));
    assert!(text(&again).contains("already running"), "{}", text(&again));
    assert_eq!(run(&main, &["start", "http://app/two"], None).status.code(), Some(0));
    let tabs: Vec<String> = seen
        .lock()
        .unwrap()
        .iter()
        .filter(|r| r.starts_with("PUT "))
        .map(|r| r.split(' ').nth(1).unwrap().to_string())
        .collect();
    assert_eq!(tabs, ["/json/new?http://app/one", "/json/new?http://app/two"]);
    assert_eq!(fs::read_to_string(&launches).unwrap().lines().count(), 1, "one browser");
    // a new start keeps the profile's session cookies and forgets its old tabs
    let profile = PathBuf::from(fs::read_to_string(states[0].join("team-chrome")).unwrap().trim());
    put(profile.join("Default/Sessions/Tabs_1"), "old tabs");
    put(profile.join("Default/Preferences"), r#"{"session":{"restore_on_startup":5}}"#);
    assert_eq!(run(&main, &["stop"], None).status.code(), Some(0));
    assert_eq!(run(&main, &["start"], None).status.code(), Some(0));
    assert!(!profile.join("Default/Sessions").exists());
    let prefs = fs::read_to_string(profile.join("Default/Preferences")).unwrap();
    assert_eq!(prefs, r#"{"session":{"restore_on_startup":1}}"#);
}

#[test]
fn keep_session_changes_one_setting_and_leaves_what_it_cannot_read() {
    let t = Tmp::new();
    let file = t.path().join("Preferences");
    let keep = || {
        cmd(TOOL).args(["snippet", "keep-session"]).arg(&file).output().unwrap().status.code()
    };
    assert_eq!(keep(), Some(0));
    assert_eq!(fs::read_to_string(&file).unwrap(), r#"{"session":{"restore_on_startup":1}}"#);
    let before = r#"{"z":{"big":"13442491873910388"},"session":{"startup_urls":["a"],"restore_on_startup":5},"a":1.5}"#;
    fs::write(&file, before).unwrap();
    assert_eq!(keep(), Some(0));
    let after = before.replace(":5}", ":1}");
    assert_eq!(fs::read_to_string(&file).unwrap(), after);
    for bad in ["{\"session\":", "[1]", r#"{"session":3}"#] {
        fs::write(&file, bad).unwrap();
        assert_eq!(keep(), Some(1), "{bad}");
        assert_eq!(fs::read_to_string(&file).unwrap(), bad);
    }
    assert_eq!(fs::read_dir(t.path()).unwrap().count(), 1, "no temp file left");
}

/// The team browser with a real, headless Chrome and `tools` as its folder.
fn real_chrome(tools: &Path, args: &[&str]) -> Output {
    script("team-browser.sh")
        .args(args)
        .current_dir(tools)
        .env("TEAM_TOOLS", tools)
        .env("AI_DEV_TEAM_BROWSER_KEY", "real")
        // no keyring of the desktop is asked for a key
        .env("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent")
        .env_remove("AI_DEV_TEAM_CHROME")
        .env_remove("AI_DEV_TEAM_CDP_PORT")
        .env_remove("TEAM_STATE")
        .output()
        .unwrap()
}

/// A sign-in held by a session cookie outlives the last tab, a stop and a new start. Needs a real Chrome.
#[test]
fn team_browser_keeps_a_session_sign_in_after_the_last_tab_and_a_restart() {
    let t = Tmp::new();
    let (port, seen) = web_server("Content-Type: text/html\r\nSet-Cookie: sess=1; Path=/login", "<title>x</title>");
    let run = |dir: &Path, args: &[&str], _: Option<&Path>| real_chrome(dir, args);
    let started = run(t.path(), &["start"], None);
    if started.status.code() == Some(2) {
        eprintln!("skipped, no Chrome here: {}", String::from_utf8_lossy(&started.stderr));
        return;
    }
    assert!(started.status.success(), "{}", String::from_utf8_lossy(&started.stderr));
    let _stop = StopBrowser(&run, t.path().to_path_buf());
    let wait = |what: &str, done: &dyn Fn() -> bool| {
        let from = std::time::Instant::now();
        while !done() {
            assert!(from.elapsed() < std::time::Duration::from_secs(20), "{what}");
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
    };
    let endpoint = || {
        let out = text(&run(t.path(), &["status"], None));
        out.lines().next().unwrap().trim_start_matches("endpoint: ").to_string()
    };
    let curl = |path: &str| text(&cmd("curl").args(["-fsS", &format!("{}{path}", endpoint())]).output().unwrap());
    let pages = || {
        let list: serde_json::Value = serde_json::from_str(&curl("/json/list")).unwrap_or_default();
        let ours = |p: &&serde_json::Value| p["url"].as_str().is_some_and(|u| u.contains("/login/"));
        let ids = list.as_array().unwrap().iter().filter(ours).map(|p| p["id"].as_str().unwrap().to_string());
        ids.collect::<Vec<_>>()
    };
    // opens the page in a tab, closes the tab, and tells whether the request carried the sign-in
    let visit = |name: &str| {
        let path = format!("/login/{name}");
        run(t.path(), &["start", &format!("http://127.0.0.1:{port}{path}")], None);
        let request = || seen.lock().unwrap().iter().find(|r| r.starts_with(&format!("GET {path} "))).cloned();
        wait("the page is asked for", &|| request().is_some());
        wait("its tab is listed", &|| !pages().is_empty());
        for id in pages() {
            curl(&format!("/json/close/{id}"));
        }
        wait("its tab closes", &|| pages().is_empty());
        std::thread::sleep(std::time::Duration::from_secs(1));
        request().unwrap().contains("sess=1")
    };
    let first = visit("first");
    let after_last_tab = visit("second");
    assert_eq!(run(t.path(), &["stop"], None).status.code(), Some(0));
    assert_eq!(run(t.path(), &["start"], None).status.code(), Some(0));
    let after_restart = visit("third");
    assert_eq!([first, after_last_tab, after_restart], [false, true, true]);
}

/// A script that dies leaves no tab of openTab behind, except one it asked to keep. Needs a real Chrome and Playwright.
#[test]
fn team_tab_closes_its_tab_however_the_script_ends() {
    let t = Tmp::new();
    // a space in the profile's path, which the browser reports unquoted
    let tools = t.path().join("qa tools");
    fs::create_dir_all(&tools).unwrap();
    let (port, _) = web_server("Content-Type: text/html", "<title>x</title>");
    let run = |dir: &Path, args: &[&str], _: Option<&Path>| real_chrome(dir, args);
    let started = run(&tools, &["start"], None);
    if started.status.code() == Some(2) {
        eprintln!("skipped, no Chrome here: {}", String::from_utf8_lossy(&started.stderr));
        return;
    }
    assert!(started.status.success(), "{}", String::from_utf8_lossy(&started.stderr));
    let _stop = StopBrowser(&run, tools.clone());
    let endpoint = text(&started).lines().next().unwrap().trim_start_matches("endpoint: ").to_string();
    let js = t.path().join("ends.mjs");
    put(js.clone(), r#"
import { createRequire } from 'node:module'
import os from 'node:os'
const { openTab, openCopy } = await import(process.env.TAB)
let chromium
for (const base of [process.env.PLAYWRIGHT_DIR, `${os.homedir()}/.local/state/ai-dev-team/qa-tools`].filter(Boolean)) {
  for (const name of ['playwright', '@playwright/test', 'playwright-core']) {
    try { chromium ??= createRequire(`${base}/package.json`)(name).chromium } catch {}
  }
}
if (!chromium) process.exit(77)
const [how, endpoint, url] = process.argv.slice(2)
const browser = await chromium.connectOverCDP(endpoint)
const size = { width: 390, height: 844 }
if (how === 'keep') {
  const tab = await openTab(browser, { keep: true })
  await tab.page.goto(`${url}/keep`)
  process.exit(0)
}
const tab = await openTab(browser, size)
await tab.page.goto(`${url}/${how}`)
if (how === 'many') {
  for (let i = 0; i < 15; i++) await (await openTab(browser)).close()
  await openTab(browser)
  await openCopy(browser, [url])
  if (process.listenerCount('exit') > 3) throw Error('exit listeners leak')
  process.exit(5)
}
if (how === 'close') { await tab.close(); await browser.close(); process.exit(0) }
if (how.startsWith('own-')) {
  // a script's own handler that takes its time decides how the script ends
  const own = () => setTimeout(() => process.exit(7), 300)
  if (how === 'own-once') process.once('SIGTERM', own)
  else process.on('SIGTERM', own)
}
if (how === 'lib') {
  // signal-exit's way: it ends the process by the signal itself, once every listener left is its own
  const lib = () => {
    if (process.listeners('SIGTERM').length > 1) return
    process.off('SIGTERM', lib)
    process.kill(process.pid, 'SIGTERM')
  }
  process.on('SIGTERM', lib)
}
if (/^SIG|^own-|^lib/.test(how)) {
  setTimeout(() => process.exit(9), 10_000)
  process.kill(process.pid, how.startsWith('SIG') ? how : 'SIGTERM')
  await new Promise(() => {})
}
if (how === 'released') {
  await tab.close()
  if (['exit', 'SIGTERM', 'SIGINT', 'SIGHUP'].some((e) => process.listeners(e).some((l) => /closeLeft|exitOn/.test(l.name)))) throw Error('handler left')
  process.exit(0)
}
if (how === 'disconnected') { await browser.close(); throw Error('late') }
if (how === 'rejected') Promise.reject(Error('nobody waits'))
else if (how === 'uncaught') setTimeout(() => { throw Error('uncaught') })
else process.exit(3)
await new Promise(() => {})
"#);
    let pages = || {
        let out = cmd("curl").args(["-fsS", &format!("{endpoint}/json/list")]).output().unwrap();
        let list: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
        let ours = |p: &serde_json::Value| p["type"] == "page" && !p["url"].as_str().unwrap().starts_with("chrome:");
        list.as_array().unwrap().iter().filter(|p| ours(p)).map(|p| p["url"].as_str().unwrap().to_string()).collect::<Vec<_>>()
    };
    let url = format!("http://127.0.0.1:{port}");
    let before = pages();
    let mut kept = before.clone();
    for (how, code) in [
        ("exit", 3), ("uncaught", 1), ("rejected", 1), ("disconnected", 1), ("many", 5), ("close", 0), ("released", 0), ("keep", 0), ("exit", 3),
        ("SIGTERM", 143), ("SIGINT", 130), ("SIGHUP", 129), ("own-on", 7), ("own-once", 7),
        // ended by the signal, so there is no exit code
        ("lib", -1),
    ] {
        let out = cmd("node").arg(&js).args([how, &endpoint, &url]).env("TAB", refs().join("team-tab.mjs")).output();
        let Some(out) = out.ok().filter(|o| o.status.code() != Some(77)) else {
            eprintln!("skipped, no Node or Playwright here");
            return;
        };
        assert_eq!(out.status.code().unwrap_or(-1), code, "{how}: {}", String::from_utf8_lossy(&out.stderr));
        if how == "keep" {
            kept.insert(0, format!("{url}/keep"));
        }
        let from = std::time::Instant::now();
        let sorted = |mut v: Vec<String>| { v.sort(); v };
        while sorted(pages()) != sorted(kept.clone()) {
            assert!(from.elapsed() < std::time::Duration::from_secs(5), "{how}: {:?} instead of {kept:?}", pages());
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    }
}

/// Only a tab that gets no close at exit is worth a line, and one asked to stay is not.
#[test]
fn team_tab_says_when_a_tab_gets_no_close_at_exit() {
    let run = |keep: bool| {
        let js = format!(
            "const {{ openTab }} = await import(process.env.TAB)\n\
             const page = {{ close: async () => {{}} }}\n\
             const context = {{ newPage: async () => page, newCDPSession: async () => ({{ send: async () => ({{}}) }}) }}\n\
             const browser = {{ contexts: () => [context], newBrowserCDPSession: async () => {{ throw Error('no') }} }}\n\
             await openTab(browser, {{ keep: {keep} }}); await openTab(browser, {{ keep: {keep} }})"
        );
        cmd("node").args(["--input-type=module", "-e", &js]).env("TAB", refs().join("team-tab.mjs")).output()
    };
    let Ok(plain) = run(false) else {
        eprintln!("skipped, no Node here");
        return;
    };
    let err = String::from_utf8_lossy(&plain.stderr).into_owned();
    assert!(plain.status.success() && err.lines().count() == 1 && err.contains("DevTools port"), "{err}");
    let keep = run(true).unwrap();
    assert!(keep.status.success() && keep.stderr.is_empty(), "{keep:?}");
}

#[test]
fn raw_tabs_lists_the_profile_tabs_the_guard_does_not_see() {
    let t = Tmp::new();
    let ws = t.path().join("work space");
    let check = |args: &[&str]| {
        script("rule-checks.sh").arg("raw-tabs").args(args).current_dir(t.path()).env("TEAM_WS", &ws).output().unwrap()
    };
    assert!(text(&check(&[])).contains("n-a"), "{}", text(&check(&[])));
    let dir = ws.join("qa-artifacts/T1");
    let js = "const browser = await chromium.connectOverCDP(e)\n";
    let py = "browser = p.chromium.connect_over_cdp(e)\n";
    let own = "const own = await browser.newContext({ x: 1 })\nawait own.newPage()\nawait (await browser.newContext()).newPage()\n\
        await browser.newPage()\n";
    for (name, body) in [
        ("own.mjs", format!("{js}{own}const t = await openTab(browser)\n// ctx.newPage()\n")),
        ("state.mjs", format!("{js}{own}await browser.contexts()[0].storageState()\nconst f = (c) => c.newPage()\n")),
        ("own.py", format!("{py}own = browser.new_context()\npage = own.new_page()\n")),
        ("launched.mjs", "const b = await chromium.launch()\nfor (const c of b.contexts()) await c.newPage()\n".into()),
        ("light.mjs", "// lightpanda\nconst b = await chromium.connectOverCDP('ws://x')\nawait b.contexts()[0].newPage()\n".into()),
    ] {
        put(dir.join(name), &body);
    }
    let clean = check(&[]);
    assert!(clean.status.success() && text(&clean).contains("ok"), "{}", text(&clean));
    for (name, body, line) in [
        ("function.mjs", format!("{js}{own}const profile = () => browser.contexts()[0]\nconst p = await profile().newPage()\n"), 7),
        ("tab.mjs", format!("{js}const t = await openTab(browser)\nawait t.page.context().newPage()\n"), 3),
        ("loop.mjs", format!("{js}for (const c of browser.contexts()) {{\n  await c.newPage()\n}}\n"), 3),
        ("object.mjs", format!("{js}const s = {{ ctx: browser.contexts()[0] }}\nawait s.ctx.newPage()\n"), 3),
        ("list.mjs", format!("{js}const all = browser.contexts()\nawait all[0].newPage()\n"), 3),
        ("direct.py", format!("{py}page = browser.contexts[0].new_page()\n"), 2),
        ("alias.py", format!("{py}ctx = browser.contexts[0]\npage = ctx.new_page()\n"), 3),
    ] {
        put(dir.join(name), &body);
        let got = check(&[]);
        assert_eq!(got.status.code(), Some(1), "{name}");
        let want = format!("COST-5 {}:{line}: ", dir.join(name).display());
        assert!(text(&got).lines().count() == 1 && text(&got).starts_with(&want), "{name}: {}", text(&got));
        assert_eq!(text(&check(&[dir.to_str().unwrap()])), text(&got), "a folder given");
        // a folder that is gone hides nothing of the one beside it
        assert_eq!(text(&check(&["gone", dir.to_str().unwrap()])), text(&got), "a missing folder given too");
        fs::remove_file(dir.join(name)).unwrap();
    }
    assert!(text(&check(&["gone", "gone too"])).contains("n-a"));
    // the context comes from a module beside the script, which connects
    put(dir.join("lib.mjs"), &format!("export async function connect() {{\n  {js}  return {{ browser, ctx: browser.contexts()[0] }}\n}}\n"));
    put(dir.join("lib.py"), &format!("def connect():\n    {py}    return browser.contexts[0]\n"));
    let used = "const { browser, ctx } = await connect()\n";
    for (name, body) in [
        ("tab.mjs", format!("import {{ connect }} from './lib.mjs'\n{used}const t = await openTab(browser)\n{own}")),
        ("alone.mjs", "const ctx = await own()\nawait ctx.newPage()\n".into()),
    ] {
        put(dir.join(name), &body);
    }
    let clean = check(&[]);
    assert!(clean.status.success(), "{}", text(&clean));
    for (name, body) in [
        ("check.mjs", format!("import {{ connect }} from './lib.mjs'\n{used}await ctx.newPage()\n")),
        ("load.mjs", format!("const {{ connect }} = await import('./lib.mjs')\n{used}await ctx.newPage()\n")),
        ("need.cjs", format!("const {{ connect }} = require(\"../T1/lib.mjs\")\n{used}await ctx.newPage()\n")),
        ("check.py", "from lib import connect\nctx = connect()\nctx.new_page()\n".into()),
        ("near.py", "from .lib import connect\nctx = connect()\nctx.new_page()\n".into()),
    ] {
        put(dir.join(name), &body);
        let got = check(&[]);
        let want = format!("COST-5 {}:3: ", dir.join(name).display());
        assert!(got.status.code() == Some(1) && text(&got).lines().count() == 1 && text(&got).starts_with(&want), "{name}: {}", text(&got));
        fs::remove_file(dir.join(name)).unwrap();
    }
}

/// Sweeps of an app that replaces its cookie and its stored token on each load and ends the session when an old one
/// comes back. Needs a real Chrome and Playwright (`PLAYWRIGHT_DIR` or the shared QA tools folder).
#[test]
fn overflow_check_over_cdp_keeps_a_rotating_sign_in_and_leaves_no_test_data() {
    #[derive(Default)]
    struct Session {
        cookie: usize,
        token: usize,
        ended: bool,
    }
    let t = Tmp::new();
    let session = Mutex::new(Session::default());
    let page = |script: &str| {
        answer(
            "200 OK\r\nContent-Type: text/html\r\nSet-Cookie: seen=1",
            &format!("<!doctype html><meta name=viewport content='width=device-width'><title>x</title><p>x</p><script>{script}</script>"),
        )
    };
    let (port, seen) = serve(move |request| {
        let mut s = session.lock().unwrap();
        let path = request.split(' ').nth(1).unwrap_or_default();
        let sent: Vec<&str> = request
            .lines()
            .filter_map(|l| l.strip_prefix("Cookie: "))
            .flat_map(|l| l.split("; "))
            .filter_map(|c| c.strip_prefix("sid="))
            .collect();
        if path.starts_with("/login") {
            let n = s.cookie.max(s.token) + 10;
            *s = Session { cookie: n, token: n, ended: false };
            return page(&format!("localStorage.token = {n}; localStorage.theme = 'light'; localStorage.cart = 'mine'"))
                .replacen("seen=1", &format!("sid={n}; Path=/; HttpOnly"), 1);
        }
        if path.starts_with("/app") {
            if s.ended || sent != [s.cookie.to_string()] {
                s.ended = true;
                return answer("302 Found\r\nLocation: /signin", "");
            }
            s.cookie += 1;
            let body = "localStorage.size = innerWidth; \
                fetch('/renew?' + localStorage.token).then((r) => r.text()).then((t) => { \
                if (t) { localStorage.token = t; document.title = 'app' } else location = '/signin' })";
            return page(body).replacen("seen=1", &format!("sid={}; Path=/; HttpOnly; Max-Age=86400", s.cookie), 1);
        }
        if let Some(token) = path.strip_prefix("/renew?") {
            s.ended |= token != s.token.to_string();
            s.token += 1;
            return answer("200 OK", &if s.ended { String::new() } else { s.token.to_string() });
        }
        page(if path == "/state" {
            "fetch('/kept?' + ['theme', 'cart', 'size', 'seed'].map((k) => localStorage[k]) + '&' + document.cookie)"
        } else {
            ""
        })
    });
    let run = |dir: &Path, args: &[&str], _: Option<&Path>| real_chrome(dir, args);
    let started = run(t.path(), &["start"], None);
    if started.status.code() == Some(2) {
        eprintln!("skipped, no Chrome here: {}", String::from_utf8_lossy(&started.stderr));
        return;
    }
    assert!(started.status.success(), "{}", String::from_utf8_lossy(&started.stderr));
    let _stop = StopBrowser(&run, t.path().to_path_buf());
    let endpoint = text(&started).lines().next().unwrap().trim_start_matches("endpoint: ").to_string();
    let url = |path: &str| format!("http://127.0.0.1:{port}{path}");
    let last = |start: &str| seen.lock().unwrap().iter().rev().find(|r| r.starts_with(start)).cloned();
    // opens a tab of the profile and returns the request `wanted` it leads to
    let visit = |path: &str, wanted: &str| {
        seen.lock().unwrap().clear();
        run(t.path(), &["start", &url(path)], None);
        let from = std::time::Instant::now();
        loop {
            if let Some(request) = last(wanted) {
                return request.split(' ').nth(1).unwrap().to_string();
            }
            assert!(from.elapsed() < std::time::Duration::from_secs(20), "{path}: {wanted} is never asked for");
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
    };
    let init = t.path().join("init.js");
    put(init.clone(), "localStorage.cart = 'worst case'; localStorage.seed = 'x'; document.cookie = 'seeded=1' // end");
    let theme = "setTimeout(() => { localStorage.theme = theme; document.cookie = 'mode=' + theme })";
    let sweep = |path: &str, extra: &[&str]| {
        let out = cmd("node")
            .arg(refs().join("overflow-check.mjs"))
            .args(["--cdp", &endpoint, "--widths", "360,390,1024", "--scale", "1"])
            .args(extra)
            .arg(url(path))
            .current_dir(t.path())
            .output();
        out.ok().filter(|o| o.status.code() != Some(2))
    };
    let Some(probe) = sweep("/plain", &[]) else {
        eprintln!("skipped, no Node or Playwright here");
        return;
    };
    assert!(text(&probe).contains("summary: 3 clean cell(s)"), "{probe:?}");
    let shots = t.path().join("shots");
    let init = init.to_str().unwrap();
    for (extra, size) in [
        (vec!["--shots", shots.to_str().unwrap(), "--sheet"], "1024"),
        (vec!["--theme-set", theme, "--themes", "light,dark"], "1024"),
        (vec!["--init", init, "--theme-set", theme, "--themes", "dark", "--shots", shots.to_str().unwrap()], "1024"),
        // a sweep that fails halfway
        (vec!["--init", init, "--theme-set", "if (innerWidth === 390) throw Error('halfway')"], "390"),
    ] {
        visit("/login", "GET /login");
        // the token is stored once the page asks for its state
        visit("/state", "GET /kept?");
        let out = sweep("/app", &extra).unwrap();
        let shown = format!("{extra:?}\n{}{}", text(&out), String::from_utf8_lossy(&out.stderr));
        let cells = if extra.contains(&"light,dark") { 6 } else { 3 };
        if size == "1024" {
            assert!(shown.contains(&format!("summary: {cells} clean cell(s), 0 ")), "{shown}");
            assert!(!shown.contains("/signin"), "{shown}");
        } else {
            assert_eq!(out.status.code(), Some(70), "{shown}");
        }
        assert_eq!(visit("/state", "GET /kept?"), format!("/kept?light,mine,{size},&seen=1"), "{shown}");
        visit("/app", "GET /renew?");
        std::thread::sleep(std::time::Duration::from_millis(500));
        assert_eq!(last("GET /signin"), None, "the profile is signed out: {shown}");
    }
    assert!(shots.join("app-sheet.png").is_file());
    visit("/app", "GET /renew?");
    let width = |file: &str| fs::read(shots.join(file)).unwrap()[16..20].try_into().map(u32::from_be_bytes).unwrap();
    assert_eq!([width("app-360-light-x1.png"), width("app-1024-light-x1.png")], [720, 1024]);
    // a new sign-in in a tab of the profile while a sweep runs stays the profile's
    visit("/login", "GET /login");
    visit("/state", "GET /kept?");
    seen.lock().unwrap().clear();
    std::thread::scope(|scope| {
        let swept = scope.spawn(|| sweep("/app", &["--theme-set", theme, "--widths", "360,390", "--wait", "3000"]));
        let from = std::time::Instant::now();
        while last("GET /renew?").is_none() {
            assert!(from.elapsed() < std::time::Duration::from_secs(20), "the sweep never loads the app");
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        visit("/login", "GET /login");
        let out = text(&swept.join().unwrap().unwrap());
        assert!(out.contains("summary: 2 clean cell(s), 0 "), "{out}");
    });
    visit("/app", "GET /renew?");
    std::thread::sleep(std::time::Duration::from_millis(500));
    assert_eq!(last("GET /signin"), None, "the new sign-in is overwritten");
    // signed out: the sign-in page is no clean cell of the app
    visit("/login", "GET /login");
    visit("/renew?0", "GET /renew?0");
    let out = text(&sweep("/app", &[]).unwrap());
    assert!(out.contains("/app: ended on /signin") && out.contains("summary: 0 clean cell(s)"), "{out}");
}

#[test]
fn run_heavy_runs_nested_calls_inline_queues_in_order_and_warns_on_loop_scripts() {
    let t = Tmp::new();
    let lock = t.path().join("heavy.lock");
    let rh = refs().join("run-heavy.sh");
    let heavy = |args: &[&str]| {
        let mut c = script("run-heavy.sh");
        c.args(args)
            .current_dir(t.path())
            .env("AI_DEV_TEAM_LOCK", &lock)
            .env("AI_DEV_TEAM_SLOTS", "1")
            .env("AI_DEV_TEAM_LOCK_WAIT", "3")
            .env("AI_DEV_TEAM_KEEP_CHILDREN", "1")
            .env("AI_DEV_TEAM_MIN_DISK_GB", "0")
            .env("AI_DEV_TEAM_IO_MAX", "100")
            .env("AI_DEV_TEAM_MIN_FREE_GB", "0")
            .env("RH", &rh)
            .env_remove("AI_DEV_TEAM_HEAVY_HELD");
        c.output().unwrap()
    };
    let nested = heavy(&["bash", "-c", "bash \"$RH\" echo inner"]);
    assert_eq!(nested.status.code(), Some(0), "{}", String::from_utf8_lossy(&nested.stderr));
    assert_eq!(text(&nested).trim(), "inner");

    let mut waiter = Command::new("sleep").arg("30").spawn().unwrap();
    let queue = t.path().join("heavy.lock.queue");
    fs::create_dir_all(&queue).unwrap();
    fs::write(queue.join(waiter.id().to_string()), format!("1 {}\n", waiter.id())).unwrap();
    let behind = heavy(&["true"]);
    assert_eq!(behind.status.code(), Some(75), "an earlier live waiter goes first");
    waiter.kill().unwrap();
    waiter.wait().unwrap();
    assert_eq!(heavy(&["true"]).status.code(), Some(0), "a gone waiter's ticket is dropped");

    let looped = t.path().join("loop.sh");
    fs::write(&looped, "for i in 1 2; do true; done\n").unwrap();
    let warned = heavy(&["bash", looped.to_str().unwrap()]);
    assert_eq!(warned.status.code(), Some(0));
    assert!(String::from_utf8_lossy(&warned.stderr).contains("COST-23"));
}

#[test]
fn run_heavy_lets_held_slots_drain_for_an_aged_waiter() {
    use std::os::unix::io::AsRawFd;
    let t = Tmp::new();
    let lock = t.path().join("heavy.lock");
    let queue = t.path().join("heavy.lock.queue");
    fs::create_dir_all(&queue).unwrap();
    let holder = fs::File::create(&lock).unwrap();
    // SAFETY: flock on a descriptor this test owns; it is released when `holder` drops
    assert_eq!(unsafe { libc::flock(holder.as_raw_fd(), libc::LOCK_EX) }, 0);
    let me = std::process::id();
    let behind_one_slot_waiter_of_age = |age: u64| {
        let now = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_secs();
        fs::write(queue.join(me.to_string()), format!("{} {me} 1\n", now - age)).unwrap();
        script("run-heavy.sh")
            .arg("true")
            .current_dir(t.path())
            .env("AI_DEV_TEAM_LOCK", &lock)
            .env("AI_DEV_TEAM_SLOTS", "2")
            .env("AI_DEV_TEAM_LOCK_WAIT", "2")
            .env("AI_DEV_TEAM_KEEP_CHILDREN", "1")
            .env("AI_DEV_TEAM_MIN_DISK_GB", "0")
            .env("AI_DEV_TEAM_IO_MAX", "100")
            .env("AI_DEV_TEAM_MIN_FREE_GB", "0")
            .env_remove("AI_DEV_TEAM_HEAVY_HELD")
            .output()
            .unwrap()
    };
    let fresh = behind_one_slot_waiter_of_age(5);
    assert_eq!(
        fresh.status.code(),
        Some(0),
        "a waiter that cannot start yet leaves the free slot to others: {}",
        String::from_utf8_lossy(&fresh.stderr)
    );
    let aged = behind_one_slot_waiter_of_age(300);
    assert_eq!(aged.status.code(), Some(75), "an aged waiter is not overtaken");
    assert!(String::from_utf8_lossy(&aged.stderr).contains("queued behind 1 earlier"));
}

#[test]
fn run_heavy_sizes_slots_and_jobs_from_the_machine_not_from_local_md() {
    use std::os::unix::fs::PermissionsExt;
    let t = Tmp::new();
    let bin = t.path().join("bin");
    fs::create_dir_all(&bin).unwrap();
    let real_path = std::env::var("PATH").unwrap();
    let stub = |name: &str, body: &str| {
        let p = bin.join(name);
        fs::write(&p, format!("#!/bin/sh\n{body}\n")).unwrap();
        fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
    };
    stub("nproc", "echo 16");
    stub("cat", ONLINE_CAT);
    stub(
        "awk",
        concat!(
            "case \"$1\" in\n",
            "  '/^MemAvailable:/ {print'*) echo 1; exit ;;\n",
            "  '/^MemTotal:/ {print'*) echo 'MemTotal: 67108864 kB' | PATH=\"$REAL_PATH\" awk \"$1\"; exit ;;\n",
            "esac\n",
            "PATH=\"$REAL_PATH\" exec awk \"$@\""
        ),
    );
    fs::create_dir_all(t.path().join(".ai-dev-team")).unwrap();
    fs::write(
        t.path().join(".ai-dev-team/local.md"),
        "---\nheavy_slots: 1\nheavy_workers: 77\nheavy_max_gb: 100\n---\n",
    )
    .unwrap();
    let run = |args: &[&str]| {
        let out = script("run-heavy.sh")
            .args(args)
            .current_dir(t.path())
            .env("PATH", format!("{}:{real_path}", bin.display()))
            .env("REAL_PATH", &real_path)
            .env("ONLINE", "0-15")
            .env("AI_DEV_TEAM_LOCK", t.path().join("heavy.lock"))
            .env("AI_DEV_TEAM_LOCK_WAIT", "2")
            .env("AI_DEV_TEAM_KEEP_CHILDREN", "1")
            .env("AI_DEV_TEAM_MIN_DISK_GB", "0")
            .env("AI_DEV_TEAM_IO_MAX", "100")
            .env_remove("AI_DEV_TEAM_SLOTS")
            .env_remove("AI_DEV_TEAM_JOBS")
            .env_remove("AI_DEV_TEAM_MIN_FREE_GB")
            .env_remove("AI_DEV_TEAM_MAX_GB")
            .env_remove("CARGO_BUILD_JOBS")
            .env_remove("AI_DEV_TEAM_HEAVY_HELD")
            .output()
            .unwrap();
        text(&out)
    };
    let status = run(&["--status"]);
    assert!(status.contains("slot 4/4: free"), "16 threads / 4: {status}");
    assert_eq!(run(&["sh", "-c", "echo $CARGO_BUILD_JOBS"]).trim(), "4");
}

/// Stub `cat`: $ONLINE for the kernel's list of online CPUs, else the real one from $REAL_PATH.
const ONLINE_CAT: &str = "case \"$*\" in /sys/devices/system/cpu/online) [ -n \"$ONLINE\" ] && echo \"$ONLINE\"; exit ;; esac
PATH=\"$REAL_PATH\" exec cat \"$@\"";

fn isolated_heavy(dir: &Path) -> Command {
    let mut c = script("run-heavy.sh");
    c.current_dir(dir)
        .env("AI_DEV_TEAM_LOCK", dir.join("heavy.lock"))
        .env("AI_DEV_TEAM_SLOTS", "1")
        .env("AI_DEV_TEAM_LOCK_WAIT", "0")
        .env("AI_DEV_TEAM_KEEP_CHILDREN", "1")
        .env("AI_DEV_TEAM_MIN_DISK_GB", "0")
        .env("AI_DEV_TEAM_IO_MAX", "100")
        .env("AI_DEV_TEAM_MIN_FREE_GB", "0")
        .env("HOME", dir)
        .env_remove("PYTEST_ADDOPTS")
        .env_remove("DART_TEST_CONFIG")
        .env_remove("AI_DEV_TEAM_HEAVY_HELD");
    c
}

/// `isolated_heavy` with no variable of the caller's session.
fn clean_heavy(dir: &Path) -> Command {
    let heavy = isolated_heavy(dir);
    let mut c = Command::new("bash");
    c.args(heavy.get_args())
        .current_dir(dir)
        .env_clear()
        .envs(heavy.get_envs().filter_map(|(k, v)| Some((k, v?))));
    c
}

fn hold_slot(dir: &Path) -> fs::File {
    use std::os::unix::io::AsRawFd;
    let holder = fs::File::create(dir.join("heavy.lock")).unwrap();
    // SAFETY: flock on a descriptor the returned file owns; it is released when that file drops
    assert_eq!(unsafe { libc::flock(holder.as_raw_fd(), libc::LOCK_EX) }, 0);
    holder
}

fn epoch() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_secs()
}

#[test]
fn run_heavy_fast_lane_takes_only_small_test_file_runs() {
    use std::os::unix::fs::PermissionsExt;
    let t = Tmp::new();
    let bin = t.path().join("bin");
    let vendor = t.path().join("vendor/bin");
    for d in [&bin, &vendor, &t.path().join("test"), &t.path().join("integration_test"), &t.path().join("e2e")] {
        fs::create_dir_all(d).unwrap();
    }
    for p in ["flutter", "dart", "npx", "pnpm", "yarn", "vitest", "jest", "pytest", "node", "cargo", "swift", "go", "playwright"]
        .map(|n| bin.join(n))
        .into_iter()
        .chain([vendor.join("phpunit"), t.path().join("gradlew"), t.path().join("vitest")])
    {
        fs::write(&p, "#!/bin/sh\necho \"held=${AI_DEV_TEAM_HEAVY_HELD:-no} nice=$(nice)\"\nexit 3\n").unwrap();
        fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
    }
    for f in [
        "test/a_test.dart", "test/b_test.dart", "test/c_test.dart", "test/d_test.dart", "test/e_test.dart",
        "test/f_test.dart", "test/a.test.ts", "test/test_a.py", "test/ATest.php", "test/helper.ts",
        "integration_test/app_test.dart", "e2e/login.spec.ts",
    ] {
        fs::write(t.path().join(f), "x\n").unwrap();
    }
    fs::write(t.path().join("test/browser.test.ts"), "import { chromium } from 'playwright'\n").unwrap();
    fs::create_dir_all(t.path().join("test/ui")).unwrap();
    for (f, body) in [
        ("test/ui/test_b.py", "def test_b(client):\n    pass\n"),
        ("test/ui/conftest.py", "from playwright.sync_api import sync_playwright\n"),
        ("test/test_page.py", "def test_title(\n    page: Page,\n):\n    pass\n"),
        ("jest.unit.js", "module.exports = { testEnvironment: 'node' }\n"),
        ("jest.browser.js", "module.exports = { preset: 'jest-puppeteer' }\n"),
    ] {
        fs::write(t.path().join(f), body).unwrap();
    }
    let path = format!("{}:{}", bin.display(), std::env::var("PATH").unwrap());
    let _holder = hold_slot(t.path());
    let run = |line: &str, min_free: &str| {
        isolated_heavy(t.path())
            .args(line.split(' '))
            .env("PATH", &path)
            .env("AI_DEV_TEAM_MIN_FREE_GB", min_free)
            .output()
            .unwrap()
    };
    for line in [
        "flutter test test/a_test.dart",
        "flutter test --no-pub -j 2 -r expanded test/a_test.dart test/b_test.dart test/c_test.dart test/d_test.dart test/e_test.dart",
        "dart test test/a_test.dart",
        "npx vitest run --maxWorkers=8 test/a.test.ts",
        "npx --no-install jest test/a.test.ts -t adds",
        "pnpm exec vitest run test/a.test.ts",
        "yarn jest --watchAll=false test/a.test.ts",
        "pytest -q test/test_a.py::test_one",
        "vendor/bin/phpunit --filter adds test/ATest.php",
        "node --test test/a.test.ts",
        "flutter test --reporter expanded --name adds --plain-name adds --update-goldens -j4 --timeout=2x test/a_test.dart",
        "npx jest --runInBand --ci --config jest.unit.js test/a.test.ts",
        "pytest -x -k one --tb=short -n 2 test/test_a.py",
        "vendor/bin/phpunit --colors=never --testdox test/ATest.php",
    ] {
        let out = run(line, "0");
        assert_eq!(out.status.code(), Some(3), "runs beside a held slot: {line}: {}", String::from_utf8_lossy(&out.stderr));
        assert!(text(&out).contains("held=no"), "a heavy command inside it still queues: {line}");
        assert!(!text(&out).contains("nice=0"), "low priority: {line}: {}", text(&out));
    }
    let mut wrong = Vec::new();
    for line in [
        "flutter test",
        "flutter test test",
        "flutter test test/a_test.dart test",
        "flutter test test/a_test.dart test/b_test.dart test/c_test.dart test/d_test.dart test/e_test.dart test/f_test.dart",
        "flutter test integration_test/app_test.dart",
        "flutter test -d linux test/a_test.dart",
        "flutter build apk",
        "npx vitest run login",
        "npx vitest run test/a.test.ts login",
        "npx vitest related --run test/a.test.ts",
        "npx vitest run --browser=chromium test/a.test.ts",
        "npx vitest run test/browser.test.ts",
        "npx vitest run test/helper.ts",
        "npx vitest run test/missing.test.ts",
        "npx jest --findRelatedTests test/a.test.ts",
        "npx jest e2e/login.spec.ts",
        "npx playwright test test/a.test.ts",
        "yarn test test/a.test.ts",
        "./vitest run test/a.test.ts",
        "node test/a.test.ts",
        "cargo test test/a.test.ts",
        "swift test test/a.test.ts",
        "go test test/a.test.ts",
        "./gradlew test test/a.test.ts",
        "sh -c true test/a.test.ts",
        "npx jest --testPathPattern=. test/a.test.ts",
        "npx jest --selectProjects=all test/a.test.ts",
        "npx jest --unknown-flag=. test/a.test.ts",
        "npx jest --config jest.browser.js test/a.test.ts",
        "npx jest --config=missing.js test/a.test.ts",
        "pytest --headed test/test_a.py",
        "pytest --count=500 test/test_a.py",
        "pytest test/test_page.py",
        "pytest test/ui/test_b.py",
        "flutter test --platform=chrome test/a_test.dart",
    ] {
        if run(line, "0").status.code() != Some(75) {
            wrong.push(line);
        }
    }
    for (config, body, line) in [
        ("vitest.config.ts", "export default { test: { browser: { enabled: true } } }", "npx vitest run test/a.test.ts"),
        ("package.json", "{ \"jest\": { \"preset\": \"jest-puppeteer\" } }", "npx jest test/a.test.ts"),
        ("dart_test.yaml", "platforms: [chrome]", "dart test test/a_test.dart"),
        ("pytest.ini", "[pytest]\naddopts = --browser chromium", "pytest test/test_a.py"),
        ("phpunit.xml", "<extension class=\"Symfony\\Component\\Panther\\ServerExtension\"/>", "vendor/bin/phpunit test/ATest.php"),
    ] {
        let file = t.path().join(config);
        fs::write(&file, body).unwrap();
        if run(line, "0").status.code() != Some(75) {
            wrong.push(config);
        }
        fs::write(&file, "plain\n").unwrap();
        assert_eq!(run(line, "0").status.code(), Some(3), "a plain {config}: {line}");
        fs::remove_file(&file).unwrap();
    }
    assert!(wrong.is_empty(), "must queue: {wrong:#?}");
    if Path::new("/proc/meminfo").exists() {
        assert_eq!(run("flutter test test/a_test.dart", "99999").status.code(), Some(75), "low RAM queues");
    }
}

#[test]
fn run_heavy_logs_waits_and_status_raises_the_alarm() {
    let t = Tmp::new();
    let log = t.path().join("heavy.lock.log");
    let rows = || -> Vec<Vec<String>> {
        fs::read_to_string(&log)
            .unwrap()
            .lines()
            .map(|l| l.split('\t').map(str::to_owned).collect())
            .collect()
    };
    let status = || {
        let out = text(&isolated_heavy(t.path()).arg("--status").output().unwrap());
        out.lines().find(|l| l.starts_with("last 60 min:")).unwrap().to_owned()
    };
    assert!(status().contains("waited 0 min, ran 0 min, wait share 0%"));

    let ran = isolated_heavy(t.path()).args(["sh", "-c", "exit 4", "a\tb\nc"]).output().unwrap();
    assert_eq!(ran.status.code(), Some(4));
    let holder = hold_slot(t.path());
    assert_eq!(isolated_heavy(t.path()).arg("true").output().unwrap().status.code(), Some(75));
    let got = rows();
    assert_eq!(got.len(), 2, "{got:?}");
    assert!(got.iter().all(|r| r.len() == 7 && r[5] == t.path().to_str().unwrap()), "{got:?}");
    assert_eq!((got[0][3].as_str(), got[0][4].as_str(), got[0][6].as_str()), ("4", "slot", "sh -c exit 4 a b c"));
    assert_eq!((got[1][3].as_str(), got[1][6].as_str()), ("75", "true"));

    let now = epoch();
    let queue = t.path().join("heavy.lock.queue");
    let me = std::process::id();
    let waiter = |age: u64| {
        fs::write(queue.join(me.to_string()), format!("{} {me} 1\n", now - age)).unwrap();
    };
    let idle = || fs::remove_file(queue.join(me.to_string())).unwrap();
    let starved = format!("{now}\t1500\t600\t0\tslot\t/p/two\tbuild all\n");

    fs::write(&log, &starved).unwrap();
    let past = status();
    assert!(!past.contains("ALARM") && past.contains("waited 25 min, ran 10 min"), "nobody waits any more: {past}");
    waiter(30);
    let alarm = status();
    assert!(alarm.contains("ALARM") && alarm.contains("held longest by build all [/p/two], 10 min"), "{alarm}");
    fs::write(&log, format!("{now}\t0\t3600\t0\tfast\t/p/two\tquick\n{starved}")).unwrap();
    assert!(status().contains("ALARM"), "fast runs hide no wait: {}", status());
    fs::write(
        &log,
        format!("{}\t9000\t9000\t0\tslot\t/p/old\told\n{now}\t1100\t100\t0\tslot\t/p/one\tbuild\ntorn line\n", now - 4000),
    )
    .unwrap();
    assert!(!status().contains("ALARM"), "under 20 minutes: {}", status());

    let full = format!("{now}\t0\t3600\t0\tslot\t/p/two\tbuild\n").repeat(2);
    fs::write(&log, &full).unwrap();
    waiter(300);
    assert!(!status().contains("ALARM"), "a 5 minute wait: {}", status());
    waiter(1680);
    let one = status();
    assert!(one.contains("ALARM") && one.contains("longest current wait 28 min"), "one starved caller: {one}");
    idle();
    fs::write(&log, format!("{full}{}\t1800\t0\t75\tslot\t/p/one\tcheck\n", now - 60)).unwrap();
    assert!(status().contains("1 gave up"), "{}", status());
    fs::write(&log, format!("{full}{}\t1800\t0\t75\tslot\t/p/one\tcheck\n", now - 900)).unwrap();
    assert!(!status().contains("ALARM"), "gave up long ago: {}", status());

    let owner = t.path().join("heavy.lock.owner");
    fs::remove_file(&log).unwrap();
    let mut gone = Command::new("true").spawn().unwrap();
    let gone_pid = gone.id();
    gone.wait().unwrap();
    for (pid, ran) in [(gone_pid, 0), (me, 40)] {
        fs::write(&owner, format!("build  [/p/two, since 01:00:00]\n{pid}\n")).unwrap();
        let old = std::time::SystemTime::now() - std::time::Duration::from_secs(2400);
        fs::File::options().write(true).open(&owner).unwrap().set_modified(old).unwrap();
        assert!(status().contains(&format!("ran {ran} min")), "owner pid {pid}: {}", status());
    }
    fs::write(&log, "").unwrap();
    drop(holder);

    let held = isolated_heavy(t.path()).args(["bash", "-c", "cat \"$AI_DEV_TEAM_LOCK.owner\""]).output().unwrap();
    assert!(text(&held).starts_with("bash -c cat"), "{held:?}");
    assert!(!owner.exists(), "the owner file goes with the slot");

    fs::write(&log, "x\n".repeat(200_000)).unwrap();
    let writers: Vec<_> = (0..6)
        .map(|_| isolated_heavy(t.path()).env("AI_DEV_TEAM_LOCK_WAIT", "0").arg("true").spawn().unwrap())
        .collect();
    for mut w in writers {
        w.wait().unwrap();
    }
    let kept = rows();
    assert!(kept.len() <= 506, "bounded: {}", kept.len());
    assert_eq!(kept.iter().filter(|r| r.len() == 7).count(), 6, "no line lost beside a trim");

    fs::remove_file(&log).unwrap();
    fs::create_dir(&log).unwrap();
    let out = isolated_heavy(t.path()).args(["sh", "-c", "echo ok; exit 5"]).output().unwrap();
    assert_eq!((out.status.code(), text(&out).as_str()), (Some(5), "ok\n"), "a failed log write changes nothing");
}

#[test]
fn run_heavy_gives_every_caller_a_turn_whatever_its_slot_count() {
    use std::time::{Duration, Instant};
    let t = Tmp::new();
    let done = t.path().join("done");
    let call = |slots: &str, secs: &str| {
        let out = isolated_heavy(t.path())
            .args(["sleep", secs])
            .env("AI_DEV_TEAM_SLOTS", slots)
            .env("AI_DEV_TEAM_AGED", "1")
            .env("AI_DEV_TEAM_LOCK_WAIT", "14")
            .output()
            .unwrap();
        out.status.code()
    };
    std::thread::scope(|s| {
        // Two agents of a 2-slot project whose commands overlap for as long as the others wait.
        let stream = |delay: u64| {
            let (call, done) = (&call, &done);
            s.spawn(move || {
                std::thread::sleep(Duration::from_millis(delay));
                let t0 = Instant::now();
                let mut codes = Vec::new();
                while !done.exists() && t0.elapsed() < Duration::from_secs(40) {
                    codes.push(call("2", "4"));
                }
                codes
            })
        };
        let streams = [stream(0), stream(2000)];
        std::thread::sleep(Duration::from_millis(3000));
        let small: Vec<_> = ["1", "1", "3"].map(|n| { let call = &call; s.spawn(move || (n, call(n, "0.2"))) }).into_iter().collect();
        let small: Vec<_> = small.into_iter().map(|h| h.join().unwrap()).collect();
        fs::write(&done, "").unwrap();
        let streams: Vec<_> = streams.into_iter().flat_map(|h| h.join().unwrap()).collect();
        assert!(small.iter().all(|(_, c)| *c == Some(0)), "{small:?}");
        assert!(streams.iter().all(|c| *c == Some(0)), "{streams:?}");
    });
}
#[test]
fn run_heavy_slot_count_ignores_the_callers_cpu_affinity() {
    use std::os::unix::fs::PermissionsExt;
    let t = Tmp::new();
    let bin = t.path().join("bin");
    fs::create_dir_all(&bin).unwrap();
    let path = std::env::var("PATH").unwrap();
    for name in [
        "bash", "sh", "awk", "sed", "grep", "date", "mkdir", "mv", "rm", "ls", "sleep", "stat", "tr", "cut", "head",
        "sort", "dirname", "df", "timeout", "nice", "tail", "wc", "touch", "cksum", "git", "true", "flock",
    ] {
        let real = path.split(':').map(|d| Path::new(d).join(name)).find(|p| p.exists());
        std::os::unix::fs::symlink(real.unwrap_or_else(|| panic!("no {name}")), bin.join(name)).unwrap();
    }
    let stub = |name: &str, body: &str| {
        fs::write(bin.join(name), format!("#!/bin/sh\n{body}\n")).unwrap();
        fs::set_permissions(bin.join(name), fs::Permissions::from_mode(0o755)).unwrap();
    };
    fs::create_dir_all(t.path().join(".ai-dev-team")).unwrap();
    fs::write(t.path().join(".ai-dev-team/local.md"), "build_gb: 0.1\n").unwrap();
    // Slots shown by --status, then the jobs a command gets.
    let sized = |online: &str, allowed: &str| {
        let call = |args: &[&str]| {
            let out = clean_heavy(t.path())
                .args(args)
                .env("PATH", &bin)
                .env("REAL_PATH", &path)
                .env("ONLINE", online)
                .env("ALLOWED", allowed)
                .env("AI_DEV_TEAM_MAX_GB", "0")
                .env_remove("AI_DEV_TEAM_SLOTS")
                .env_remove("AI_DEV_TEAM_JOBS")
                .env_remove("CARGO_BUILD_JOBS")
                .output()
                .unwrap();
            text(&out)
        };
        let slots = call(&["--status"]).lines().filter(|l| l.starts_with("slot ")).count();
        (slots, call(&["sh", "-c", "echo $CARGO_BUILD_JOBS"]).trim().to_owned())
    };
    let is = |slots: usize, jobs: &str| (slots, jobs.to_owned());
    stub("cat", ONLINE_CAT);
    // 64 possible CPUs, 32 of them online.
    stub("nproc", "[ \"$1\" = --all ] && echo 64 || echo \"$ALLOWED\"");
    assert_eq!(sized("0-31", "32"), is(8, "4"), "the whole machine");
    assert_eq!(sized("0-7,16-38,40", "3"), is(8, "3"), "pinned to 3 CPUs");
    assert_eq!(sized("0-31", "1"), is(8, "2"), "pinned to 1 CPU");
    assert_eq!(sized("0", "1"), is(1, "2"), "one CPU");
    stub("getconf", "[ \"$1\" = _NPROCESSORS_ONLN ] && echo 24");
    assert_eq!(sized("", "24"), is(6, "4"), "no list of online CPUs");
    fs::remove_file(bin.join("getconf")).unwrap();
    assert_eq!(sized("", "64"), is(16, "4"), "nproc alone");
    fs::remove_file(bin.join("nproc")).unwrap();
    stub("sysctl", "[ \"$2\" = hw.ncpu ] && echo 12");
    assert_eq!(sized("", "1"), is(3, "4"), "without nproc");
    fs::remove_file(bin.join("sysctl")).unwrap();
    assert_eq!(sized("", "1"), is(2, "4"), "no tool");
}

#[test]
fn run_heavy_reads_and_prints_decimals_alike_in_every_locale() {
    use std::io::Write;
    use std::os::unix::fs::PermissionsExt;
    let t = Tmp::new();
    let bin = t.path().join("bin");
    fs::create_dir_all(&bin).unwrap();
    let path = std::env::var("PATH").unwrap();
    // 64 GB in every machine, so only build_gb decides the slots.
    let awk = concat!(
        "case \"$1\" in '/^MemTotal:/ {print'*) echo 'MemTotal: 67108864 kB' | PATH=\"$REAL_PATH\" awk \"$1\"; exit ;; esac\n",
        "PATH=\"$REAL_PATH\" exec awk \"$@\""
    );
    for (name, body) in [("cat", ONLINE_CAT), ("awk", awk)] {
        fs::write(bin.join(name), format!("#!/bin/sh\n{body}\n")).unwrap();
        fs::set_permissions(bin.join(name), fs::Permissions::from_mode(0o755)).unwrap();
    }
    fs::create_dir_all(t.path().join(".ai-dev-team")).unwrap();
    fs::write(t.path().join(".ai-dev-team/local.md"), "build_gb: 2.5\n").unwrap();
    let check = |locale: &str| {
        let out = clean_heavy(t.path())
            .arg("--status")
            .env("PATH", format!("{}:{path}", bin.display()))
            .env("REAL_PATH", &path)
            .env("ONLINE", "0-255")
            .env("LC_NUMERIC", locale)
            .env_remove("AI_DEV_TEAM_SLOTS")
            .output()
            .unwrap();
        let status = text(&out);
        let slots = status.lines().filter(|l| l.starts_with("slot ")).count();
        assert_eq!(slots, 25, "64 GB / 2.5 GB with LC_NUMERIC={locale}: {status}");
        if let Some((_, memory)) = status.split_once("memory: ") {
            let free = memory.split(' ').next().unwrap();
            assert!(free.contains('.') && free.parse::<f64>().is_ok(), "LC_NUMERIC={locale}: {memory}");
        }
    };
    check("C");
    let known = cmd("locale").arg("-a").output().map(|o| text(&o)).unwrap_or_default();
    let comma = known.lines().find(|locale| {
        let shown = Command::new("awk")
            .arg("BEGIN { printf \"%.1f\", 3 / 2 }")
            .env_clear()
            .env("PATH", &path)
            .env("LC_NUMERIC", locale)
            .output();
        shown.is_ok_and(|o| text(&o) == "1,5")
    });
    match comma {
        Some(locale) => check(locale),
        // Not eprintln!, which cargo hides for a test that passes.
        None => writeln!(std::io::stderr(), "NOT CHECKED: no locale here makes awk use a decimal comma").unwrap(),
    }
}

#[test]
fn run_heavy_status_names_the_waiter_that_holds_a_free_slot_back() {
    let t = Tmp::new();
    let _holder = hold_slot(t.path());
    let queue = t.path().join("heavy.lock.queue");
    fs::create_dir_all(&queue).unwrap();
    let mut other = Command::new("sleep").arg("60").spawn().unwrap();
    let me = std::process::id();
    let line = |age: u64, count: u32, command: &str, behind: bool| {
        let now = epoch();
        fs::write(queue.join(me.to_string()), format!("{} {me} {count}\n{now}\n{command}", now - age)).unwrap();
        let next = queue.join(other.id().to_string());
        if behind {
            fs::write(next, format!("{now} {} 4\n{now}\n", other.id())).unwrap();
        } else {
            let _ = fs::remove_file(next);
        }
        let out = isolated_heavy(t.path())
            .arg("--status")
            .env("AI_DEV_TEAM_SLOTS", "4")
            .env("AI_DEV_TEAM_AGED", "20")
            .output()
            .unwrap();
        text(&out).lines().find(|l| l.starts_with("queue: ")).unwrap_or_default().to_owned()
    };
    let named = "build all  [/p/one, since 01:00:00]\n";
    let who = "queue: build all  [/p/one, since 01:00:00] holds 1 later caller(s) back from a free slot: ";
    let gate = "it waits at its memory or I/O gate, or starts within seconds";
    let got = [
        line(25, 1, named, true),
        line(100, 1, named, true),
        line(100, 4, named, true),
        line(100, 1, "", true),
        line(1, 1, named, true),
        line(1, 4, named, true),
        line(100, 1, named, false),
    ];
    other.kill().unwrap();
    other.wait().unwrap();
    let want = [
        format!("{who}it counts 1 slot(s), 1 in use"),
        format!("{who}it counts 1 slot(s), 1 in use; {gate}"),
        format!("{who}{gate}"),
        format!("queue: pid {me} holds 1 later caller(s) back from a free slot: it counts 1 slot(s), 1 in use"),
        String::new(),
        String::new(),
        String::new(),
    ];
    assert_eq!(got, want);
}

#[test]
fn run_heavy_queue_files_are_private_short_and_printable() {
    use std::os::unix::fs::PermissionsExt;
    let t = Tmp::new();
    let dir = t.path().join("d\u{1b}[2J");
    fs::create_dir(&dir).unwrap();
    let long = format!("a\u{1b}]0;x\u{7}\r{}", "z".repeat(100));
    let heavy = |last: &str, wait: &str| {
        let mut c = isolated_heavy(t.path());
        c.args(["echo", &long, last]).current_dir(&dir).env("AI_DEV_TEAM_LOCK_WAIT", wait);
        c
    };
    let owner = t.path().join("heavy.lock.owner");
    fs::write(&owner, "left by a crash\n").unwrap();
    fs::set_permissions(&owner, fs::Permissions::from_mode(0o644)).unwrap();
    let seen = isolated_heavy(t.path())
        .args(["sh", "-c", "ls -l \"$1\"; cat \"$1\"", "sh", owner.to_str().unwrap(), &long])
        .current_dir(&dir)
        .output()
        .unwrap();
    let seen = text(&seen);
    assert!(seen.starts_with("-rw-------"), "{seen:?}");

    let holder = hold_slot(t.path());
    for last in ["one", "two"] {
        assert_eq!(heavy(last, "0").output().unwrap().status.code(), Some(75));
    }
    let keys: std::collections::HashSet<_> = fs::read_dir(t.path().join("heavy.lock.rejoin"))
        .unwrap()
        .map(|e| e.unwrap().path().file_stem().unwrap().to_owned())
        .collect();
    assert_eq!(keys.len(), 2, "commands that differ past the stored part keep their own places");
    let mut waiter = heavy("three", "60").spawn().unwrap();
    let ticket = t.path().join("heavy.lock.queue").join(waiter.id().to_string());
    wait_until("the waiter queues", || fs::read_to_string(&ticket).is_ok_and(|s| s.lines().count() == 3));
    let stored = fs::read_to_string(&ticket).unwrap();
    let mode = fs::metadata(&ticket).unwrap().permissions().mode() & 0o777;
    let status = text(&isolated_heavy(t.path()).arg("--status").output().unwrap());
    term(&waiter);
    waiter.wait().unwrap();
    drop(holder);
    assert_eq!(mode, 0o600);
    assert!(stored.contains("echo a ]0;x") && !stored.contains(&"z".repeat(80)), "{stored:?}");
    assert!(seen.contains(&"z".repeat(100)), "the clean-up finds a worktree's path in the holder's whole command: {seen:?}");
    let log = fs::read_to_string(t.path().join("heavy.lock.log")).unwrap().replace('\t', "");
    for (what, shown) in [("owner", &seen), ("ticket", &stored), ("log", &log), ("status", &status)] {
        assert!(!shown.chars().any(|c| c.is_control() && c != '\n'), "{what}: {shown:?}");
    }
}

#[test]
fn run_heavy_low_slot_count_holds_free_slots_only_for_a_while() {
    let t = Tmp::new();
    let queue = t.path().join("heavy.lock.queue");
    let call = |slots: &str, args: &[&str]| {
        let mut c = isolated_heavy(t.path());
        c.args(args)
            .env("AI_DEV_TEAM_SLOTS", slots)
            .env("AI_DEV_TEAM_AGED", "6")
            .env("AI_DEV_TEAM_LOCK_WAIT", "25");
        c
    };
    let status = || text(&call("4", &["--status"]).output().unwrap());
    let holder = hold_slot(t.path());
    let mut low = call("1", &["sh", "-c", "echo low >> order"]).spawn().unwrap();
    let ticket = queue.join(low.id().to_string());
    wait_until("the low caller queues", || ticket.exists());
    assert!(!status().contains("queue: "), "nobody waits behind it: {}", status());
    let arrived: u64 = fs::read_to_string(&ticket).unwrap().split(' ').next().unwrap().parse().unwrap();
    wait_until("the low caller ages", || epoch() >= arrived + 6);
    let mut later: Vec<_> = (0..2).map(|_| call("4", &["sh", "-c", "echo later >> order"]).spawn().unwrap()).collect();
    wait_until("both later callers queue", || {
        later.iter().all(|c| fs::read_to_string(queue.join(c.id().to_string())).is_ok_and(|s| s.lines().count() == 3))
    });
    let held = status();
    let codes: Vec<_> = std::iter::once(&mut low).chain(&mut later).map(|c| c.wait().unwrap().code()).collect();
    assert_eq!(codes, [Some(0); 3], "all start while slot 1 stays held");
    drop(holder);
    assert_eq!(fs::read_to_string(t.path().join("order")).unwrap(), "low\nlater\nlater\n");
    let line = held.lines().find(|l| l.starts_with("queue: ")).unwrap_or_else(|| panic!("{held}"));
    assert!(line.contains("sh -c echo low >> order  [") && line.contains("holds 2 later caller(s) back"), "{line}");
}

#[test]
fn run_heavy_never_runs_more_than_any_waiting_caller_allows() {
    let t = Tmp::new();
    let _holder = hold_slot(t.path());
    let callers: Vec<_> = (0..2)
        .map(|_| {
            isolated_heavy(t.path())
                .arg("true")
                .env("AI_DEV_TEAM_AGED", "0")
                .env("AI_DEV_TEAM_LOCK_WAIT", "4")
                .spawn()
                .unwrap()
        })
        .collect();
    for mut c in callers {
        assert_eq!(c.wait().unwrap().code(), Some(75), "every caller counts one slot");
    }
}

fn wait_until(what: &str, ready: impl Fn() -> bool) {
    let t0 = std::time::Instant::now();
    while !ready() {
        assert!(t0.elapsed().as_secs() < 30, "timed out: {what}");
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
}

fn term(child: &std::process::Child) {
    // SAFETY: signals a child this test started and has not reaped yet
    assert_eq!(unsafe { libc::kill(child.id() as i32, libc::SIGTERM) }, 0);
}

fn log_codes(dir: &Path) -> Vec<String> {
    fs::read_to_string(dir.join("heavy.lock.log"))
        .unwrap_or_default()
        .lines()
        .filter_map(|l| l.split('\t').nth(3).map(str::to_owned))
        .collect()
}

#[test]
fn run_heavy_logs_a_stopped_waiter_and_a_stopped_run() {
    let t = Tmp::new();
    let queue = t.path().join("heavy.lock.queue");
    let started = t.path().join("started");
    let mut runner = isolated_heavy(t.path())
        .args(["bash", "-c", "touch started; sleep 60 & echo $! > pid; wait"])
        .spawn()
        .unwrap();
    wait_until("the run starts", || started.exists() && t.path().join("pid").exists());
    let mut waiter = isolated_heavy(t.path()).arg("true").env("AI_DEV_TEAM_LOCK_WAIT", "60").spawn().unwrap();
    let ticket = queue.join(waiter.id().to_string());
    wait_until("the waiter queues", || ticket.exists());
    std::thread::sleep(std::time::Duration::from_millis(300));
    term(&waiter);
    assert!(!waiter.wait().unwrap().success());
    assert!(!ticket.exists());
    assert_eq!(log_codes(t.path()), ["143"], "the waiter");
    term(&runner);
    assert_eq!(runner.wait().unwrap().code(), Some(143));
    assert_eq!(log_codes(t.path()), ["143", "143"], "the run");
    assert!(!t.path().join("heavy.lock.owner").exists());
    let sleeper = fs::read_to_string(t.path().join("pid")).unwrap();
    let _ = Command::new("kill").arg(sleeper.trim()).stderr(Stdio::null()).status();
}

#[test]
fn run_heavy_keeps_the_place_of_a_caller_that_reruns_after_exit_75() {
    let t = Tmp::new();
    let queue = t.path().join("heavy.lock.queue");
    let rejoin = t.path().join("heavy.lock.rejoin");
    let _holder = hold_slot(t.path());
    let give_up = || {
        let out = isolated_heavy(t.path()).args(["echo", "same"]).output().unwrap();
        assert_eq!(out.status.code(), Some(75));
    };
    give_up();
    let left: Vec<_> = fs::read_dir(&rejoin).unwrap().map(|e| e.unwrap().path()).collect();
    assert_eq!(left.len(), 1, "{left:?}");
    let first = epoch() - 200;
    fs::write(&left[0], format!("{first}\n")).unwrap();
    let mut callers: Vec<_> = [["echo", "same"], ["echo", "same"], ["echo", "other"]]
        .iter()
        .map(|args| isolated_heavy(t.path()).args(args).env("AI_DEV_TEAM_LOCK_WAIT", "60").spawn().unwrap())
        .collect();
    let arrival = |id: u32| -> Option<u64> {
        fs::read_to_string(queue.join(id.to_string())).ok()?.split(' ').next()?.parse().ok()
    };
    wait_until("all three queue", || callers.iter().all(|c| arrival(c.id()).is_some()));
    let got: Vec<u64> = callers.iter().map(|c| arrival(c.id()).unwrap()).collect();
    for c in &mut callers {
        term(c);
        c.wait().unwrap();
    }
    assert_eq!(got[..2].iter().filter(|a| **a == first).count(), 1, "one rerun takes the place: {got:?}");
    assert!(got[2] > first, "another command starts fresh: {got:?}");

    give_up();
    let left = fs::read_dir(&rejoin).unwrap().next().unwrap().unwrap().path();
    let old = std::time::SystemTime::now() - std::time::Duration::from_secs(900);
    fs::write(&left, format!("{first}\n")).unwrap();
    fs::File::options().write(true).open(&left).unwrap().set_modified(old).unwrap();
    give_up();
    let kept = fs::read_dir(&rejoin).unwrap().next().unwrap().unwrap().path();
    assert_ne!(fs::read_to_string(kept).unwrap().trim(), first.to_string(), "an old place expires");
}

#[test]
fn run_heavy_bounds_live_fast_runs() {
    use std::os::unix::fs::PermissionsExt;
    let t = Tmp::new();
    let bin = t.path().join("bin");
    fs::create_dir_all(&bin).unwrap();
    for (name, body) in [("nproc", "echo 4"), ("cat", ONLINE_CAT), ("pytest", "touch \"up.$$\"; n=0; while [ ! -e stop ] && [ $n -lt 600 ]; do sleep 0.1; n=$((n+1)); done")] {
        fs::write(bin.join(name), format!("#!/bin/sh\n{body}\n")).unwrap();
        fs::set_permissions(bin.join(name), fs::Permissions::from_mode(0o755)).unwrap();
    }
    fs::write(t.path().join("test_a.py"), "x\n").unwrap();
    let _holder = hold_slot(t.path());
    let fast = || {
        let mut c = isolated_heavy(t.path());
        c.args(["pytest", "test_a.py"])
            .env("PATH", format!("{}:{}", bin.display(), std::env::var("PATH").unwrap()))
            .env("REAL_PATH", std::env::var("PATH").unwrap())
            .env("ONLINE", "0-3");
        c
    };
    let up = || {
        fs::read_dir(t.path())
            .unwrap()
            .filter(|e| e.as_ref().unwrap().file_name().to_string_lossy().starts_with("up."))
            .count()
    };
    let mut live = Vec::new();
    for n in 1..=2 {
        live.push(fast().spawn().unwrap());
        wait_until("a fast run starts", || up() == n);
    }
    let mut third = fast().spawn().unwrap();
    wait_until("the third run queues or starts", || up() == 3 || third_done(t.path()));
    fs::write(t.path().join("stop"), "").unwrap();
    assert_eq!(third.wait().unwrap().code(), Some(75), "4 threads allow 2 fast runs");
    for mut c in live {
        assert_eq!(c.wait().unwrap().code(), Some(0));
    }
    assert_eq!(fast().output().unwrap().status.code(), Some(0), "ended runs free their places");
}

fn third_done(dir: &Path) -> bool {
    log_codes(dir).iter().any(|c| c == "75")
}

#[test]
fn run_heavy_without_flock_queues_in_order() {
    let t = Tmp::new();
    let bin = t.path().join("bin");
    fs::create_dir_all(&bin).unwrap();
    let path = std::env::var("PATH").unwrap();
    for name in [
        "bash", "sh", "env", "nproc", "awk", "sed", "grep", "cat", "date", "mkdir", "mv", "rm", "ls", "sleep", "stat", "tr",
        "cut", "head", "sort", "dirname", "df", "timeout", "nice", "tail", "wc", "touch", "cksum", "git", "true",
    ] {
        let real = path.split(':').map(|d| Path::new(d).join(name)).find(|p| p.exists());
        std::os::unix::fs::symlink(real.unwrap_or_else(|| panic!("no {name}")), bin.join(name)).unwrap();
    }
    let call = |args: &[&str], wait: &str| {
        let mut c = isolated_heavy(t.path());
        c.args(args).env("PATH", &bin).env("AI_DEV_TEAM_LOCK_WAIT", wait);
        c
    };
    assert_eq!(call(&["sh", "-c", "exit 6"], "0").output().unwrap().status.code(), Some(6));
    assert!(!t.path().join("heavy.lock.d").exists(), "released");
    assert!(!t.path().join("heavy.lock.owner").exists());

    let queue = t.path().join("heavy.lock.queue");
    let me = std::process::id();
    fs::write(queue.join(me.to_string()), format!("1 {me} 1\n")).unwrap();
    let behind = call(&["true"], "0").output().unwrap();
    assert_eq!(behind.status.code(), Some(75), "an earlier live waiter goes first");
    fs::remove_file(queue.join(me.to_string())).unwrap();

    let dir = t.path().join("heavy.lock.d");
    fs::create_dir(&dir).unwrap();
    fs::write(dir.join("pid"), format!("{me}\n")).unwrap();
    assert_eq!(call(&["sh", "-c", "true"], "0").output().unwrap().status.code(), Some(75), "held");
    let mut gone = Command::new("true").spawn().unwrap();
    let gone_pid = gone.id();
    gone.wait().unwrap();
    fs::write(dir.join("pid"), format!("{gone_pid}\n")).unwrap();
    assert_eq!(call(&["sh", "-c", "exit 0"], "10").output().unwrap().status.code(), Some(0), "a gone holder's lock is broken");
    assert_eq!(log_codes(t.path()), ["6", "75", "75", "0"]);
}

#[test]
fn run_heavy_warns_on_a_shell_chain_of_heavy_commands() {
    let t = Tmp::new();
    let warned = |script: &str| {
        let out = isolated_heavy(t.path()).args(["bash", "-c", script]).output().unwrap();
        assert_eq!(out.status.code(), Some(0), "warning only: {script}");
        String::from_utf8_lossy(&out.stderr).contains("COST-23")
    };
    assert!(warned("true scripts/ci.sh > a.log 2>&1; true && true flutter test --no-pub"));
    assert!(warned("true cargo build\ntrue cargo test"));
    assert!(!warned("true; true flutter test --no-pub > test.log"));
    assert!(!warned("true && echo done"));
}

#[test]
fn a_close_and_clean_task_agree_on_the_folders_of_a_task() {
    let t = Tmp::new();
    let state = t.path().join(".ai-dev-team");
    let ws = state.join("workspace");
    let names = [
        "T1", "T1-qc", "T1-dev", "T1-developer", "T1-review", "T1-reviewer", "T1-r2", "T1-r12-qc", "T10", "T1-3", "T1-r", "T1-rx",
        "T1-r2-x", "T1-r2-qc-2", "T1-", "T1x", "T1_b", "AT1", "t1",
    ];
    for name in names {
        put(ws.join("qa-artifacts").join(name).join("target/x"), "x");
    }
    let rows = "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n| T2 | b | todo |\n";
    put(ws.join("02_tasks.md"), rows);
    let cleaned = script("rule-checks.sh").arg("clean-task").arg(&ws).arg("T1").output().unwrap();
    let out = text(&cleaned);
    let of_clean_task: Vec<&str> =
        names.into_iter().filter(|n| !ws.join("qa-artifacts").join(n).join("target").exists()).collect();
    assert_eq!(of_clean_task.len(), 8, "{out}");
    let closed = script("rule-checks.sh").args(["prune-archives".as_ref(), state.as_os_str(), "--close".as_ref(), "all".as_ref()]).output().unwrap();
    let of_close: Vec<&str> = names.into_iter().filter(|n| !ws.join("qa-artifacts").join(n).exists()).collect();
    assert_eq!(of_close, of_clean_task, "{}{}", text(&closed), String::from_utf8_lossy(&closed.stderr));
}

#[test]
fn agent_context_and_run_cost_count_workflow_agents() {
    let t = Tmp::new();
    let proj = t.path().join("app");
    fs::create_dir_all(&proj).unwrap();
    let slug: String = proj
        .to_string_lossy()
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '-' })
        .collect();
    let session = t.path().join("cfg/projects").join(&slug);
    let run = session.join("s1/subagents/workflows/wf_1");
    fs::create_dir_all(&run).unwrap();
    fs::write(session.join("s1.jsonl"), "{}\n").unwrap();
    fs::write(run.join("journal.jsonl"), "{\"type\":\"launched\"}\n").unwrap();
    fs::write(
        run.join("agent-r1.jsonl"),
        "{\"message\": {\"role\": \"assistant\", \"usage\": {\"input_tokens\": 1, \"cache_read_input_tokens\": 260000}}}\n",
    )
    .unwrap();
    fs::write(
        run.join("agent-r1.meta.json"),
        "{\"description\": \"review:security\", \"agentType\": \"ai-dev-team:reviewer\"}",
    )
    .unwrap();
    let call = |check: &str| {
        text(
            &script("rule-checks.sh")
                .arg(check)
                .arg(&proj)
                .env("CLAUDE_CONFIG_DIR", t.path().join("cfg"))
                .output()
                .unwrap(),
        )
    };
    let so = call("agent-context");
    assert!(
        so.starts_with("agent-context r1 260k turns=1 idle=0m workflow review:security HANDOVER\n"),
        "{so}"
    );
    let so = call("run-cost");
    assert!(so.contains("run-cost agent reviewer - review:security"), "{so}");
}

#[test]
fn review_groups_split_a_large_diff_by_module() {
    let t = Tmp::new();
    let repo = t.path().join("repo");
    let put = |path: &str, kb: usize| {
        let file = repo.join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(file, format!("{}\n", "x".repeat(99)).repeat(kb * 10)).unwrap();
    };
    fs::create_dir_all(&repo).unwrap();
    git(&repo, &["init", "-q"]);
    put("README.md", 1);
    git(&repo, &["add", "."]);
    git(&repo, &["commit", "-qm", "base"]);
    let run = |args: &[&str]| {
        let out = script("rule-checks.sh")
            .arg("review-groups")
            .args(args)
            .current_dir(&repo)
            .output()
            .unwrap();
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        text(&out)
    };
    let groups = |so: &str| -> Vec<Vec<String>> {
        let line = so.lines().find(|l| l.starts_with('[')).unwrap_or_else(|| panic!("{so}"));
        let v: serde_json::Value = serde_json::from_str(line).unwrap();
        v.as_array()
            .unwrap()
            .iter()
            .map(|g| {
                g["paths"].as_array().unwrap().iter().map(|p| p.as_str().unwrap().to_string()).collect()
            })
            .collect()
    };

    put("server/orders/api.rs", 90);
    put("server/orders/my model.rs", 60);
    put("package-lock.json", 900);
    put(".ai-dev-team/workspace/05_review_T1.md", 900);
    let so = run(&["HEAD"]);
    assert!(so.starts_with("review-groups: 1 group") && !so.contains('['), "{so}");
    assert!(so.contains("\ncost: an estimate of 0.4M input-equivalent tokens per dimension (1 reviewer)"), "{so}");

    put("server/users/api.rs", 120);
    put("web/orders/list.ts", 100);
    put("web/users/list.ts", 80);
    let so = run(&["HEAD"]);
    let got = groups(&so);
    assert_eq!(
        got,
        [vec!["package-lock.json", "server/orders"], vec!["server/users"], vec!["web"]],
        "{so}"
    );
    assert!(so.contains("scope: git diff -M HEAD ") && !so.contains("WARNING"), "{so}");
    for i in 0..9 {
        put(&format!("lib/m{i}/a.rs"), 150);
    }
    let so = run(&["HEAD"]);
    assert!(groups(&so).len() == 12 && !so.contains("WARNING"), "{so}");
    assert!(so.contains("\ncost: an estimate of 5.0M input-equivalent tokens per dimension (12 reviewers)"), "{so}");
    for i in 0..12 {
        put(&format!("lib/n{i}/a.rs"), 150);
    }
    let so = run(&["HEAD"]);
    assert!(groups(&so).len() <= 12 && so.contains("WARNING"), "{so}");

    git(&repo, &["add", "."]);
    git(&repo, &["commit", "-qm", "work"]);
    let so = run(&["HEAD~1..HEAD"]);
    assert!(so.contains("scope: git diff -M HEAD~1..HEAD -- . ':(exclude).ai-dev-team'\n") && so.contains("[{"), "{so}");
    let bad = script("rule-checks.sh")
        .args(["review-groups", "no-such-ref..HEAD"])
        .current_dir(&repo)
        .output()
        .unwrap();
    assert_eq!(bad.status.code(), Some(2));
}

#[test]
fn review_groups_fill_a_group_before_the_next_one_starts() {
    let t = Tmp::new();
    let repo = t.path().join("repo");
    fs::create_dir_all(&repo).unwrap();
    git(&repo, &["init", "-q"]);
    git(&repo, &["commit", "-q", "--allow-empty", "-m", "base"]);
    let run = |sizes: &[(&str, usize)]| {
        let _ = fs::remove_dir_all(repo.join("src"));
        for (name, kb) in sizes {
            let file = repo.join("src").join(name).join("a.rs");
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(file, format!("{}\n", "x".repeat(99)).repeat(kb * 10)).unwrap();
        }
        let out = script("rule-checks.sh").args(["review-groups", "HEAD"]).current_dir(&repo).output().unwrap();
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        text(&out)
    };
    let modules = ["m1", "m2", "m3", "m4", "m5", "m6", "m7", "m8", "m9"].map(|name| (name, 110));
    let so = run(&modules);
    assert!(so.starts_with("review-groups: 5 groups"), "two modules of 110 KB share a reviewer: {so}");
    for (kb, warns) in [(202, false), (285, false), (320, true)] {
        let so = run(&[("big", kb)]);
        assert_eq!(so.contains("WARNING"), warns, "{kb} KB: {so}");
    }
}

#[test]
fn review_groups_measure_what_the_reviewers_read() {
    let t = Tmp::new();
    let repo = t.path().join("repo");
    let put = |path: &str, kb: usize| {
        let file = repo.join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        let lines: String = (0..kb * 10).map(|i| format!("{path} {i} {:>1$}\n", "x", 90 - path.len())).collect();
        fs::write(file, lines).unwrap();
    };
    let diff = |range: &str, paths: &[&str]| -> String {
        let out = Command::new("git")
            .args(["diff", "-M", range, "--"])
            .args(paths)
            .current_dir(&repo)
            .output()
            .unwrap();
        text(&out)
    };
    let run = || {
        let out = script("rule-checks.sh")
            .args(["review-groups", "HEAD~1..HEAD"])
            .current_dir(&repo)
            .output()
            .unwrap();
        assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        text(&out)
    };
    let commit = || {
        git(&repo, &["add", "-A"]);
        git(&repo, &["commit", "-qm", "step"]);
    };
    fs::create_dir_all(&repo).unwrap();
    git(&repo, &["init", "-q"]);
    // a user setting must not make the measured diff differ from the one reviewers read
    git(&repo, &["config", "diff.renames", "false"]);
    for i in 0..10 {
        put(&format!("old/m{i}/a.rs"), 150);
    }
    commit();
    git(&repo, &["mv", "old", "new"]);
    commit();
    let so = run();
    assert!(so.starts_with("review-groups: 1 group, 1 KB") && !so.contains('['), "{so}");

    // a file moved between modules of two groups, and names git quotes
    git(&repo, &["mv", "new/m0/a.rs", "zeta.rs"]);
    put("new/m0/b.rs", 150);
    put("new/we\"ird/tab\there.rs", 60);
    put("new/z\\back.rs", 60);
    put("yard/a.rs", 150);
    commit();
    let so = run();
    let line = so.lines().find(|l| l.starts_with('[')).unwrap_or_else(|| panic!("{so}"));
    let groups: serde_json::Value = serde_json::from_str(line).unwrap();
    let mut read = 0;
    for group in groups.as_array().unwrap() {
        let paths: Vec<&str> = group["paths"].as_array().unwrap().iter().map(|p| p.as_str().unwrap()).collect();
        for path in &paths {
            assert!(!diff("HEAD~1..HEAD", &[path]).is_empty(), "{path}: {so}");
        }
        let own = diff("HEAD~1..HEAD", &paths);
        assert_eq!(group["kb"].as_u64().unwrap() as usize, own.len() / 1000, "{so}");
        read += own.len();
    }
    assert_eq!(read, diff("HEAD~1..HEAD", &["."]).len(), "every file once, renames whole: {so}");

    put("dump.sql", 900);
    commit();
    let so = run();
    assert!(so.starts_with("review-groups: 1 group") && so.contains("WARNING"), "{so}");
}

/// Runs the final-review Workflow script with fake agents: `answer(label, prompt)` is a JavaScript function body.
fn final_review(args: &str, answer: &str) -> Option<serde_json::Value> {
    let harness = r#"
const fs = require('fs')
const [file, args, answer] = process.argv.slice(1)
const AsyncFunction = (async () => {}).constructor
const src = fs.readFileSync(file, 'utf8').replace(/^export const meta/m, 'const meta')
const reply = new Function('label', 'prompt', answer)
const calls = [], logs = []
let live = 0, peak = 0
const agent = async (prompt, o) => {
  calls.push({ label: o.label, prompt, schema: o.schema }); live++; peak = Math.max(peak, live)
  await new Promise(r => setTimeout(r, 2)); live--
  return reply(o.label, prompt)
}
const parallel = fs => Promise.all(fs.map(f => f().catch(() => null)))
const pipeline = (items, ...stages) => Promise.all(items.map(async (item, i) => {
  try { let v = item; for (const s of stages) v = await s(v, item, i); return v } catch { return null }
}))
new AsyncFunction('args', 'agent', 'pipeline', 'parallel', 'log', src)(JSON.parse(args), agent, pipeline, parallel, m => logs.push(m))
  .then(result => console.log(JSON.stringify({ result, calls, logs, peak })))
"#;
    let file = refs().join("../../dev-team/references/final-review.workflow.js");
    let out = match Command::new("node").arg("-e").arg(harness).arg(file).arg(args).arg(answer).output() {
        Ok(out) => out,
        Err(_) => return None,
    };
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
    Some(serde_json::from_slice(&out.stdout).unwrap())
}

#[test]
fn final_review_never_drops_what_a_reviewer_left() {
    let labels = |v: &serde_json::Value| -> Vec<String> {
        v["calls"].as_array().unwrap().iter().map(|c| c["label"].as_str().unwrap().to_string()).collect()
    };
    let finding = r#"{ title: 't', file: 'a.rs', severity: 'major', scenario: 's', fix: 'f' }"#;

    let Some(got) = final_review(
        r#"{"dimensions": ["correctness", "ui"], "scope": "git diff a..b"}"#,
        &format!("return label.startsWith('verify') ? {{ status: 'confirmed', reason: 'r' }} : {{ findings: label === 'review:ui' ? [] : [{finding}], notReviewed: [] }}"),
    ) else {
        return;
    };
    assert_eq!(labels(&got), ["review:correctness", "review:ui", "verify:a.rs"]);
    assert_eq!(got["result"]["confirmed"].as_array().unwrap().len(), 1);
    assert_eq!(got["result"]["notReviewed"], serde_json::json!([]));
    assert_eq!(got["result"]["missingDimensions"], 0);
    // a complete review must be able to answer []: each entry costs a further reviewer
    let left = got["calls"][0]["schema"]["properties"]["notReviewed"]["description"].as_str().unwrap();
    for part in ["you were asked to review", "matter for your dimension", "did not get to", "lock files", "[]"] {
        assert!(left.contains(part), "{part}: {left}");
    }

    // the further agent covers one file and leaves one
    let got = final_review(
        r#"{"dimensions": ["correctness"], "scope": "git diff a..b"}"#,
        &format!("if (label.startsWith('verify')) return {{ status: 'confirmed', reason: 'r' }}; \
                  return label.endsWith(':rest') ? {{ findings: [{finding}], notReviewed: ['c.rs'] }} : {{ findings: [{finding}], notReviewed: ['b.rs', 'c.rs'] }}"),
    )
    .unwrap();
    assert_eq!(labels(&got)[..2], ["review:correctness", "review:correctness:rest"]);
    let rest = got["calls"][1]["prompt"].as_str().unwrap();
    assert!(rest.contains("b.rs") && rest.contains("c.rs"), "{rest}");
    assert_eq!(got["result"]["confirmed"].as_array().unwrap().len(), 2, "both agents' findings count");
    assert_eq!(
        got["result"]["notReviewed"],
        serde_json::json!([{"dimension": "correctness", "files": ["c.rs"]}])
    );

    // groups: each agent gets its own paths, the other groups and the contracts; a failed group is reported
    let got = final_review(
        r#"{"dimensions": ["correctness", "security"], "scope": "git diff a..b", "maxAgents": 2,
            "groups": [{"paths": ["server"]}, {"paths": ["web/a", "web/b"]}], "contracts": ["POST /orders: server/orders, web/a"]}"#,
        "if (label === 'review:security:2') throw new Error('x'); return { findings: [], notReviewed: [] }",
    )
    .unwrap();
    assert_eq!(
        labels(&got),
        ["review:correctness:1", "review:correctness:2", "review:security:1", "review:security:2"]
    );
    let first = got["calls"][0]["prompt"].as_str().unwrap();
    assert!(
        first.contains("\"server\"") && first.contains("web/a, web/b") && first.contains("POST /orders"),
        "{first}"
    );
    assert_eq!(got["peak"], 2);
    assert_eq!(got["result"]["missingDimensions"], 0);
    assert_eq!(
        got["result"]["notReviewed"],
        serde_json::json!([{"dimension": "security", "files": ["web/a", "web/b"]}])
    );

    let got = final_review(r#"{"dimensions": ["ui"], "scope": "x"}"#, "return null").unwrap();
    assert_eq!(got["result"]["missingDimensions"], 1);
    assert_eq!(got["result"]["notReviewed"][0]["dimension"], "ui");
}
