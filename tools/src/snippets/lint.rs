//! Lints over the added lines of a unified diff read from stdin: E2E-7 (`e2e-lint`) and BASE-6 (`comments`).
//! `e2e-lint` prints `path:line: text` per hit; `comments` prints `path:line: [tag] text` for every added comment.

use super::py;
use fancy_regex::Regex;
use std::collections::{BTreeMap, BTreeSet};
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

/// No Go: its linters want a doc comment to open with the name it documents.
const SOURCE_EXT: [&str; 29] = [
    ".rs", ".py", ".sh", ".bash", ".zsh", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".dart",
    ".kt", ".kts", ".java", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".php", ".rb", ".ps1", ".scala",
    ".lua",
];
const HASH_EXT: [&str; 6] = [".py", ".sh", ".bash", ".zsh", ".rb", ".ps1"];
const SLASH_LINE: &str = r"^\s*(///?(?!!)|/\*+|\*/|\*(\s|$))";
const HASH_LINE: &str = r"^\s*#(?![!\[])";
/// Linters and type checkers read these, so they never count as prose.
const DIRECTIVE: &str = concat!(
    r"(?i)eslint-|noqa|type:\s*ignore|@ts-|shellcheck\s|prettier-ignore|istanbul\s|nolint|rubocop:|pylint:|",
    r"biome-ignore|safety:|clippy::|isort:|mypy:|pyright:|nosonar|-\*-|",
    r"^\s*(?:///?|#|/?\*+)\s*(?:#?(?:end)?region\b|fmt:\s*(?:off|on)\b|",
    r"@(?:param|returns?|var|type|template|throws|deprecated|see|link|property|typedef)\b)"
);
const DEFINES: &str = concat!(
    r"(?:^|\s)(?:fn|def|function|class|struct|enum|trait|interface|type|const|let|var|val|func|mod)\s+",
    r"([A-Za-z_$][\w$]*)"
);
/// Only shell defines a function as `name()`; elsewhere that line is a call.
const SHELL_DEFINES: &str = r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*(?:[{(]|$)";
const PREAMBLE: &str =
    r#"^(?:import|use|from|package|require)\b|^<\?php|^\s*['"]use (?:strict|client|server)['"]"#;
const DELIMITER_ONLY: &str = r"^\s*(?:/\*+|\*+/|///?|\*|#)?\s*$";

pub struct Restating {
    pub line: usize,
    pub tag: &'static str,
    pub text: String,
}

fn comment_syntax(path: &str, text: &str) -> Option<&'static str> {
    let lower = path.to_lowercase();
    let name = lower.rsplit(['/', '\\']).next().unwrap_or(&lower);
    if HASH_EXT.iter().any(|e| lower.ends_with(e)) || (!name.contains('.') && text.starts_with("#!")) {
        return Some(HASH_LINE);
    }
    SOURCE_EXT.iter().any(|e| lower.ends_with(e)).then_some(SLASH_LINE)
}

/// Lines as git numbers them: split on `\n` only.
pub fn lines_of(text: &str) -> Vec<&str> {
    text.split('\n').map(|l| l.strip_suffix('\r').unwrap_or(l)).collect()
}

/// Shell heredoc bodies and Python triple-quoted strings are data, so their `#` lines are not comments.
fn is_shell(path: &str, lines: &[&str]) -> bool {
    let lower = path.to_lowercase();
    !lower.ends_with(".py")
        && ([".sh", ".bash", ".zsh"].iter().any(|e| lower.ends_with(e))
            || lines.first().is_some_and(|l| l.starts_with("#!") && l.contains("sh")))
}

fn quoted_lines(path: &str, lines: &[&str], marker: &Regex) -> Vec<bool> {
    let python = path.to_lowercase().ends_with(".py");
    let shell = is_shell(path, lines);
    let heredoc = re(r#"(?<!<)<<(?!<)-?\s*['"]?([A-Za-z_]\w*)['"]?"#);
    let arithmetic = re(r"\$\(\(.*?\)\)");
    let mut masked = vec![false; lines.len()];
    let (mut until, mut triple) = (None::<String>, false);
    for (n, l) in lines.iter().enumerate() {
        if let Some(tag) = &until {
            masked[n] = true;
            if l.trim() == tag {
                until = None;
            }
            continue;
        }
        masked[n] = triple;
        if python && !hit(marker, l) && (l.matches("\"\"\"").count() + l.matches("'''").count()) % 2 == 1 {
            triple = !triple;
            masked[n] = true;
        }
        if shell && !hit(marker, l) {
            let code = arithmetic.replace_all(l, "");
            until = heredoc.captures(&code).ok().flatten().and_then(|c| c.get(1)).map(|m| m.as_str().to_string());
        }
    }
    masked
}

/// `text` is the file as the edit leaves it; `is_new` takes 0-based line numbers of `lines_of`.
pub fn restating(path: &str, text: &str, is_new: impl Fn(usize) -> bool) -> Vec<Restating> {
    let Some(marker) = comment_syntax(path, text) else {
        return Vec::new();
    };
    let (marker, directive, preamble, delimiter) = (re(marker), re(DIRECTIVE), re(PREAMBLE), re(DELIMITER_ONLY));
    let lines = lines_of(text);
    let defines = re(if is_shell(path, &lines) { SHELL_DEFINES } else { DEFINES });
    let keyword = re(DEFINES);
    let opener = re(r"^\s*(?:/\*+|///?|\*|#)\s*`?([A-Za-z_$][\w$-]*)`?\s*([:<(\[])?");
    let masked = quoted_lines(path, &lines, &marker);
    let is_comment = |n: usize| !masked[n] && hit(&marker, lines[n]);
    let is_prose = |l: &str| !hit(&delimiter, l) && !hit(&directive, l);
    let mut out = Vec::new();
    let mut i = 0;
    let mut leading = true;
    while i < lines.len() {
        if !is_comment(i) {
            let l = lines[i];
            if !l.trim().is_empty() && !(i == 0 && l.starts_with("#!")) && !hit(&preamble, l) {
                leading = false;
            }
            i += 1;
            continue;
        }
        let start = i;
        while i < lines.len() && is_comment(i) {
            i += 1;
        }
        let prose: Vec<usize> = (start..i).filter(|&n| is_prose(lines[n])).collect();
        if prose.is_empty() {
            continue;
        }
        let block_leading = leading
            && lines.get(i).is_none_or(|l| l.trim().is_empty() || hit(&preamble, l) || !(hit(&defines, l) || hit(&keyword, l)));
        leading = false;
        if !(start..i).any(&is_new) {
            continue;
        }
        let first_new = prose.iter().copied().find(|&n| is_new(n)).unwrap_or(prose[0]);
        if block_leading {
            continue;
        }
        let shown = |n: usize| lines[n].trim().chars().take(160).collect::<String>();
        if prose.len() > 3 {
            out.push(Restating { line: first_new, tag: "long-block", text: shown(first_new) });
            continue;
        }
        let next = lines[i..]
            .iter()
            .find(|l| !l.trim().is_empty() && !l.trim_start().starts_with("#[") && !l.trim_start().starts_with('@'));
        let named = opener.captures(lines[prose[0]]).ok().flatten().and_then(|c| {
            let name = c.get(1)?.as_str().to_string();
            Some((name, c.get(2).is_some()))
        });
        if let (Some(code), Some((name, punctuated))) = (next, named) {
            let found = |r: &Regex| r.captures(code).ok().flatten().and_then(|c| c.get(1)).map(|m| m.as_str().to_string());
            let defined = found(&defines).or_else(|| found(&keyword));
            let identifier_like = name.contains(['_', '-'])
                || name.chars().any(|ch| ch.is_ascii_digit())
                || name.chars().skip(1).any(|ch| ch.is_ascii_uppercase())
                || punctuated;
            if defined.as_deref() == Some(name.as_str()) && identifier_like {
                out.push(Restating { line: first_new, tag: "names-next-line", text: shown(first_new) });
            }
        }
    }
    out
}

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

/// Line numbers are 1-based, as in the diff.
fn added_lines(keep: impl Fn(&str) -> bool) -> Option<BTreeMap<String, BTreeMap<usize, String>>> {
    let mut raw = Vec::new();
    std::io::stdin().read_to_end(&mut raw).ok()?;
    let text = String::from_utf8_lossy(&raw);
    let hunk = re(r"\+(\d+)");
    let mut files: BTreeMap<String, BTreeMap<usize, String>> = BTreeMap::new();
    let mut path: Option<String> = None;
    let mut line = 0usize;
    for raw in py::splitlines(&text) {
        if let Some(name) = raw.strip_prefix("+++ ") {
            let name = name.trim();
            let p = name.strip_prefix("a/").or_else(|| name.strip_prefix("b/")).unwrap_or(name);
            path = (name != "/dev/null" && keep(p)).then(|| p.to_string());
        } else if raw.starts_with("@@") {
            line = hunk
                .captures(raw)
                .ok()
                .flatten()
                .and_then(|c| c.get(1).and_then(|m| m.as_str().parse().ok()))
                .unwrap_or(0);
        } else if let (Some(text), Some(p)) = (raw.strip_prefix('+'), path.as_deref()) {
            files.entry(p.to_string()).or_default().insert(line, text.to_string());
            line += 1;
        }
    }
    Some(files)
}

/// Reads each file from the working tree, relative to the current directory.
pub fn comments() -> i32 {
    let (history, comment) = (re(HISTORY_COMMENT), re(COMMENT));
    let Some(files) = added_lines(|p| {
        let lower = p.to_lowercase();
        !(PROSE.iter().any(|s| lower.ends_with(s)) || p.starts_with(".ai-dev-team/"))
    }) else {
        return 1;
    };
    let stdout = std::io::stdout();
    let mut so = stdout.lock();
    for (path, added) in &files {
        let current = std::fs::read_to_string(path).unwrap_or_default();
        let new: BTreeSet<usize> = added.keys().map(|n| n.saturating_sub(1)).collect();
        let mut tags: BTreeMap<usize, &str> = restating(path, &current, |n| new.contains(&n))
            .into_iter()
            .map(|r| (r.line + 1, r.tag))
            .collect();
        let syntax = comment_syntax(path, &current).map(re);
        let directive = re(DIRECTIVE);
        for (n, text) in added {
            let Ok(Some(mark)) = comment.find(text) else {
                continue;
            };
            if hit(&history, &text[mark.start()..]) {
                tags.insert(*n, "history");
            } else if !tags.contains_key(n)
                && syntax.as_ref().is_some_and(|s| hit(s, text))
                && !hit(&directive, text)
            {
                tags.insert(*n, "other");
            }
        }
        for (n, tag) in tags {
            let shown: String = added.get(&n).map_or("", String::as_str).trim().chars().take(160).collect();
            let _ = writeln!(so, "{path}:{n}: [{tag}] {shown}");
        }
    }
    0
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

    fn tags(path: &str, text: &str) -> Vec<&'static str> {
        restating(path, text, |_| true).into_iter().map(|r| r.tag).collect()
    }

    #[test]
    fn restating_signs() {
        let head = "#!/bin/bash\n# usage: x\n# more\n# more\n# more\nset -u\n";
        assert!(tags("a.sh", head).is_empty(), "the leading block is a header");
        let ts = "import x from 'y'\n\n// one\n// two\n// three\n// four\n\nconst z = 1\n";
        assert!(tags("a.ts", ts).is_empty(), "a header after the imports is still the leading block");
        let named = format!("{head}\n# build_out <dir>: the build output.\nbuild_out() {{\n  :\n}}\n");
        assert_eq!(tags("a.sh", &named), ["names-next-line"]);
        let rust = "fn a() {}\n\n/// clean_task_out removes things.\npub fn clean_task_out() {}\n";
        assert_eq!(tags("a.rs", rust), ["names-next-line"]);
        let trap = "fn a() {}\n// key is per user, or two users share a cache entry\nlet key = user_key(user);\n";
        assert!(tags("a.rs", trap).is_empty(), "a plain word that is also the name is prose");
        let long = "fn a() {}\n// one\n// two\n// three\n// four\nfn b() {}\n";
        assert_eq!(tags("a.rs", long), ["long-block"]);
        let docs = "fn a() {}\n/**\n * Sums.\n * @param a first\n * @param b second\n */\nfunction sum(a, b) {}\n";
        assert!(tags("a.ts", docs).is_empty(), "typed doc tags are not prose");
        let go = "package a\n\n// FooBar returns x.\nfunc FooBar() {}\n";
        assert!(tags("a.go", go).is_empty(), "Go wants the name first");
        assert!(tags("a.yaml", "a: 1\n# one\n# two\n# three\n# four\nb: 2\n").is_empty());
        let directive = "x = 1\n# noqa: E501\n# type: ignore\n# pylint: disable=x\n# fmt: off\ny = 2\n";
        assert!(tags("a.py", directive).is_empty());
        let old = "fn a() {}\n// one\n// two\n// three\n// four\nfn b() {}\n";
        assert!(restating("a.rs", old, |_| false).is_empty(), "only blocks with a new line count");
        let call = "x();\n// init() must run before render, or the canvas is null\ninit()\n";
        assert!(tags("a.ts", call).is_empty(), "a call on the next line defines nothing");
        let first = "use std::io;\n\n/// clean_task_out removes things.\npub fn clean_task_out() {}\n";
        assert_eq!(tags("a.rs", first), ["names-next-line"], "a doc on the first item is not the file header");
        let jsdoc = "x();\n/**\n * Keyed per user.\n * Or two users share it.\n */\nconst a = 1;\n";
        assert!(tags("a.ts", jsdoc).is_empty(), "delimiter lines are not counted");
        let php = "<?php\n\nx();\n/**\n * getName returns the name.\n */\npublic function getName() {}\n";
        assert_eq!(tags("a.php", php), ["names-next-line"], "the name on the first text line");
        let shell = "set -u\n# prepare <name>: create the folder\nprepare() {\n  :\n}\n";
        assert_eq!(tags("a.sh", shell), ["names-next-line"]);
        let ticked = "x();\n/// `clean_task_out` removes things.\nfn clean_task_out() {}\n";
        assert_eq!(tags("a.rs", ticked), ["names-next-line"]);
        let region = "x();\n// each region keeps its own cache\n// one\n// two\n// three\nlet a = 1;\n";
        assert_eq!(tags("a.ts", region), ["long-block"], "prose that says region is still prose");
        let split = "x();\n// one\n// eslint-disable-next-line\n// two\n// three\n// four\nlet a = 1;\n";
        assert_eq!(tags("a.ts", split), ["long-block"], "a directive does not split a block");
        let sc = "#!/bin/bash\n# shellcheck disable=SC2034\n\n# usage: x\n# more\n# more\n# more\n\nset -u\n";
        assert!(tags("a.sh", sc).is_empty(), "a directive above the header keeps it the header");
        let client = "\"use client\"\n// one\n// two\n// three\n// four\n\nexport const a = 1;\n";
        assert!(tags("a.tsx", client).is_empty());
        assert!(tags("my.dir/tool", "#!/bin/sh\nx\n# one\n# two\n# three\n# four\ny\n").len() == 1);
        let heredoc = "x\ncat > f <<'EOF'\n# one\n# two\n# three\n# four\nEOF\n";
        assert!(tags("a.sh", heredoc).is_empty(), "heredoc text is data");
        let doc = "x = 1\ns = \"\"\"\n# one\n# two\n# three\n# four\n\"\"\"\n";
        assert!(tags("a.py", doc).is_empty(), "a triple-quoted string is data");
        assert!(tags("a.py", "x = 1\n# flush() first or the last line is lost\nflush()\n").is_empty());
        assert_eq!(tags("a.sh", "x\n# run_it: runs it\nrun_it() { :; }\n"), ["names-next-line"]);
        let shift = "x\nmask=$((1 << bits))\ngrep x <<< \"w\"\n# one\n# two\n# three\n# four\ny\n";
        assert_eq!(tags("a.sh", shift), ["long-block"], "a shift or here-string opens no heredoc");
        let quote = "x = 1\n# a \"\"\" in a comment\ny = 2\n# one\n# two\n# three\n# four\nz = 3\n";
        assert_eq!(tags("a.py", quote), ["long-block"]);
        let shown = restating("a.ts", "x();\n/**\n * one\n * two\n * three\n * four\n */\nlet a = 1;\n", |_| true);
        assert_eq!(shown[0].text, "* one", "the hit shows text, not a delimiter");
    }
}
