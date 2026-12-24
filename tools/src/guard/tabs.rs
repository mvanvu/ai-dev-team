//! Tabs a Playwright script opens in the team Chrome's own profile without openTab (COST-5): `newPage()` on the first
//! context of a browser connected over CDP, directly or through a name. A name that held that context anywhere in the
//! script counts everywhere, so reusing it for a context of the script's own is reported too. What this reader does
//! not see is left to `rule-checks.sh raw-tabs`.

use super::py::{self, R};
use super::pyre::group;
use crate::py_re;
use std::collections::HashSet;

/// Characters read: a script written in one call is far smaller.
const MAX_READ: usize = 200_000;

py_re!(
    SKIPPED,
    r#"//[^\n]*|/\*.*?(?:\*/|$)|'(?:\\.|[^'\\\n]){0,2000}'|"(?:\\.|[^"\\\n]){0,2000}"|`(?:\\.|[^`\\]){0,9000}`"#,
    "S"
);
py_re!(CONNECTS, r"\bconnect\w*\s*\(");
py_re!(LAUNCHES, r"\blaunch\w*\s*\(");
py_re!(LIGHTPANDA, r"^.wss?://|lightpanda", "I");
py_re!(
    HOLDS,
    concat!(
        r"(?<![\w$.])([\w$][\w$.]{0,80})(?:\s*:\s*[\w$.]{1,80})?\s*(?:\?\?|\|\|)?=(?![=>])[^;\n=]{0,200}?",
        r"\bcontexts\(\)(?:(?:\?\.)?\[0\]|\??\.at\(0\))(?!\s*[?!]?\.)"
    )
);
py_re!(
    TAKES_FIRST,
    r"\[\s*([\w$]{1,80})[^\]\[\n=]{0,80}\]\s*=[^;\n=]{0,200}?\bcontexts\(\)(?!\s*[.\[?])"
);
py_re!(
    ALIAS,
    r"(?<![\w$.])([\w$][\w$.]{0,80})\s*=\s*([\w$][\w$.]{0,80})\s*(?=[;,\n]|$)"
);
py_re!(ON_NAME, r"(?<![\w$.])([\w$][\w$.]{0,80}?)[?!]?\.newPage\s*\(");
py_re!(
    DIRECT,
    concat!(
        r"(?:[\w$]{1,80}\.)?\bcontexts\(\)(?:(?:\?\.)?\[0\]|\??\.at\(0\))\s*",
        r"(?:(?:\|\||\?\?)[^;\n=]{0,200})?\)?[?!]?\.newPage\s*\("
    )
);

/// The `newPage()` calls that open a tab in the profile of a connected browser.
pub fn raw_tabs(script: &str) -> R<Vec<String>> {
    if !script.contains("newPage") || !script.contains("contexts") {
        return Ok(Vec::new());
    }
    let code = SKIPPED.sub(py::head_chars(script, MAX_READ), |m| {
        let part = group(m, 0);
        let kept = if part.starts_with('/') { " " } else if LIGHTPANDA.is_match(part)? { "lightpanda" } else { "''" };
        Ok(kept.to_string())
    })?;
    // a helper's connect() counts, but beside a launch() it is as likely a database's
    let connects = code.contains("connectOverCDP") || (CONNECTS.is_match(&code)? && !LAUNCHES.is_match(&code)?);
    if !connects || code.to_lowercase().contains("lightpanda") {
        return Ok(Vec::new());
    }
    let code = joined(&code);
    let mut names: HashSet<&str> = HashSet::new();
    for m in HOLDS.finditer(&code)?.iter().chain(&TAKES_FIRST.finditer(&code)?) {
        // the context goes into the options of one of the script's own
        let options = group(m, 0).rfind("newContext(").map_or("", |at| &group(m, 0)[at..]);
        if options.matches('(').count() > options.matches(')').count() {
            continue;
        }
        names.insert(m.get(1).map_or("", |x| x.as_str()));
    }
    for m in ALIAS.finditer(&code)? {
        if names.contains(group(&m, 2)) {
            names.insert(m.get(1).map_or("", |x| x.as_str()));
        }
    }
    let mut found: Vec<String> = DIRECT.finditer(&code)?.iter().map(|m| format!("{})", group(m, 0))).collect();
    for m in ON_NAME.finditer(&code)? {
        if names.contains(group(&m, 1)) {
            found.push(format!("{})", group(&m, 0)));
        }
    }
    Ok(found)
}

/// One statement per line and single spaces, so no pattern above meets a long run of blanks.
fn joined(code: &str) -> String {
    let mut out = String::with_capacity(code.len());
    for line in code.lines() {
        let line = line.split_whitespace().collect::<Vec<_>>().join(" ");
        if !line.starts_with(['.', '?', ':', '|', '&']) && !out.ends_with(['=', '(']) && !line.is_empty() {
            out.push('\n');
        }
        out.push_str(&line);
    }
    out
}
