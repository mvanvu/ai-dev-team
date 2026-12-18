use crate::{output, Checker};
use std::path::Path;
use std::process::Command;

const CODE_EXT: [&str; 8] = [".py", ".sh", ".tsx", ".ts", ".ps1", ".rs", ".mjs", ".js"];

/// Files whose pattern lists and test cases quote history words inside string literals.
fn quotes_patterns(path: &str) -> bool {
    [
        "tools/src/guard",
        "tools/src/snippets",
        "tools/tests/",
        "tools/src/bin/check_plugin",
    ]
    .iter()
    .any(|p| path.starts_with(p))
}

fn git(root: &Path, args: &[&str]) -> String {
    output(Command::new("git").arg("-C").arg(root).args(args)).stdout
}

fn is_code(root: &Path, rel: &str) -> bool {
    let path = root.join(rel);
    if !path.is_file() {
        return false;
    }
    if CODE_EXT.iter().any(|e| rel.ends_with(e)) {
        return true;
    }
    std::fs::read(&path).is_ok_and(|b| b.starts_with(b"#!"))
}

/// A hit inside a string literal of a file that quotes the pattern words (`path:line: text`).
fn quoted(hit: &str) -> bool {
    let path = hit.split(':').next().unwrap_or("");
    let text = hit.split_once(": ").map_or("", |x| x.1);
    let text = text.split_once("] ").map_or(text, |x| x.1);
    let (code, quotes): (&str, &[char]) = if path.ends_with(".rs") {
        (text.split("//").next().unwrap_or(""), &['"'])
    } else {
        (text.split('#').next().unwrap_or(""), &['"', '\''])
    };
    quotes_patterns(path) && code.contains(quotes)
}

/// BASE-6 on the plugin itself, through the shipped `rule-checks.sh comments`; its `[other]` lines are the
/// reviewer's to rule on, not failures.
pub fn check(c: &mut Checker) {
    let root = c.root.clone();
    let rule_checks = c.tools_dir().join("rule-checks.sh");
    let mut changed: Vec<String> = git(&root, &["diff", "--name-only", "HEAD"])
        .lines()
        .map(String::from)
        .collect();
    changed.extend(
        git(&root, &["ls-files", "--others", "--exclude-standard"])
            .lines()
            .map(String::from),
    );
    let code: Vec<String> = changed.into_iter().filter(|f| is_code(&root, f)).collect();
    if code.is_empty() {
        return;
    }
    let res = output(
        Command::new("bash")
            .arg(&rule_checks)
            .args(["comments", "--"])
            .args(&code)
            .current_dir(&root),
    );
    let hits: Vec<&str> = res
        .stdout
        .lines()
        .filter(|h| {
            h.starts_with("BASE-6 ")
                && !h.contains(": [other] ")
                && h.contains(": [")
                && !quoted(&h["BASE-6 ".len()..])
        })
        .collect();
    if !hits.is_empty() {
        c.problem(
            &rule_checks,
            format!(
                "BASE-6: comments that tell history or restate the code added to the plugin's code (before commit):\n{}",
                hits.join("\n")
            ),
        );
    } else if res.code != 0 && !res.stdout.contains("BASE-6 ") {
        c.problem(
            &rule_checks,
            format!(
                "BASE-6: the comments check failed: exit {} {}",
                res.code,
                crate::repr(res.stderr.trim())
            ),
        );
    }
}
