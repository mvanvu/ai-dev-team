//! Lints over the added lines of a unified diff read from stdin: E2E-7 (`e2e-lint`) and BASE-6 (`comments`).
//! Each prints `path:line: text` per hit.

use super::py;
use fancy_regex::Regex;
use std::io::{Read, Write};

/// BASE-6: a comment that tells history. The guard's edit check uses this same pattern; keep one copy.
pub const HISTORY_COMMENT: &str = concat!(
    r"(?i)\b(previously|used to|no longer|anymore|bug ?fix(es)?|hotfix|workaround for (the )?(old|previous)",
    r"|fixed (a |the |this )?(bug|issue|crash|regression)",
    r"|was (changed|renamed|moved|removed|replaced|broken|wrong)",
    r"|(changed|switched|migrated|renamed|moved) from",
    r"|now (uses|returns|calls|handles|checks|supports|reads|writes)",
    r"|(old|earlier|previous) (code|version|implementation|behaviou?r|logic)",
    r"|(fix |review |qc )?round \d+|quick pass|T\d{1,3})\b",
);

/// Unlike the guard's comment-line check, this also takes an inline ` # ` comment.
const COMMENT: &str = r"^\s*(//|#(?![!\[{]|include\b|define\b|if|endif|else|pragma\b)|/\*|\*\s|--|<!--)|\s(//|#|--)\s";
const PROSE: [&str; 13] = [
    ".md", ".mdx", ".txt", ".rst", ".json", ".lock", ".csv", ".svg", ".snap", ".golden", ".log",
    ".patch", ".diff",
];

const SPEC: &str = r"(^|/)(e2e|playwright|cypress|integration_test)(/|$)|[._-](spec|test|e2e|cy)\.[cm]?[jt]sx?$|_test\.dart$";
/// The patterns up to `force` are the guard's E2E-7 edit check; keep the two in step.
const BAD: &str = concat!(
    r"\bwaitForTimeout\s*\(|\bpage\.waitFor\s*\(\s*\d|\bcy\.wait\s*\(\s*\d",
    r"|\b(test|it|describe|context|suite)\.only\s*\(|(^|[^\w.])f(it|describe)\s*\(|\bsolo\s*:\s*true",
    r"|\.(click|dblclick|check|uncheck|fill|tap|hover|selectOption|press)\s*\([^)\n]*\bforce\s*:\s*true",
    r"|\bsleep\s*\(|Future\.delayed\s*\(|setTimeout\s*\(\s*\w+\s*,\s*\d|\.pump\s*\(\s*(const\s+)?Duration\(",
    r"|xpath=|locator\(\s*[\x27\x22`]//|\.nth\s*\(",
);

fn re(pattern: &str) -> Regex {
    Regex::new(pattern).expect("lint pattern")
}

fn hit(re: &Regex, text: &str) -> bool {
    re.is_match(text).unwrap_or(false)
}

/// Walks the added lines of the diff on stdin; `keep` decides from the `+++` name whether a file is checked and
/// `flag` whether an added line is a hit.
fn walk(keep: impl Fn(&str) -> bool, flag: impl Fn(&str) -> bool) -> i32 {
    let mut raw = Vec::new();
    if std::io::stdin().read_to_end(&mut raw).is_err() {
        return 1;
    }
    let text = String::from_utf8_lossy(&raw);
    let hunk = re(r"\+(\d+)");
    let stdout = std::io::stdout();
    let mut so = stdout.lock();
    let mut path: Option<String> = None;
    let mut line: i64 = 0;
    for raw in py::splitlines(&text) {
        if let Some(name) = raw.strip_prefix("+++ ") {
            let name = name.trim();
            path = if name == "/dev/null" {
                None
            } else {
                let p = name
                    .strip_prefix("a/")
                    .or_else(|| name.strip_prefix("b/"))
                    .unwrap_or(name);
                keep(p).then(|| p.to_string())
            };
        } else if raw.starts_with("@@") {
            line = hunk
                .captures(raw)
                .ok()
                .flatten()
                .and_then(|c| c.get(1).and_then(|m| m.as_str().parse().ok()))
                .unwrap_or(0);
        } else if let (Some(text), Some(p)) = (raw.strip_prefix('+'), path.as_deref()) {
            if flag(text) {
                let shown: String = text.trim().chars().take(160).collect();
                let _ = writeln!(so, "{p}:{line}: {shown}");
            }
            line += 1;
        }
    }
    0
}

pub fn e2e_lint() -> i32 {
    let (spec, bad, comment) = (re(SPEC), re(BAD), re(r"^\s*(//|\*|/\*|#)"));
    walk(
        |p| !((p.contains(".ai-dev-team/") && !p.contains("/qa-artifacts/")) || !hit(&spec, p)),
        |text| !hit(&comment, text) && hit(&bad, text),
    )
}

pub fn comments() -> i32 {
    let (history, comment) = (re(HISTORY_COMMENT), re(COMMENT));
    walk(
        |p| {
            let lower = p.to_lowercase();
            !(PROSE.iter().any(|s| lower.ends_with(s)) || p.starts_with(".ai-dev-team/"))
        },
        |text| match comment.find(text) {
            Ok(Some(mark)) => hit(&history, &text[mark.start()..]),
            _ => false,
        },
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn patterns_compile_and_match() {
        let history = re(HISTORY_COMMENT);
        assert!(hit(&history, "// previously returned null"));
        assert!(hit(&history, "# fix round 2"));
        assert!(!hit(&history, "// returns the newest entry"));
        let comment = re(COMMENT);
        assert!(hit(&comment, "  // x"));
        assert!(!hit(&comment, "#include <x>"));
        assert!(hit(&comment, "x = 1  # y"));
        let bad = re(BAD);
        assert!(hit(&bad, "await page.waitForTimeout(500);"));
        assert!(hit(&bad, "await el.click({ force: true });"));
        assert!(hit(&bad, "page.locator('//div')"));
        assert!(!hit(&bad, "await page.getByRole('button').click();"));
        let spec = re(SPEC);
        assert!(
            hit(&spec, "e2e/a.ts") && hit(&spec, "src/a.spec.ts") && hit(&spec, "test/a_test.dart")
        );
        assert!(!hit(&spec, "src/a.ts"));
    }
}
