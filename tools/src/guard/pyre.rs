//! Python `re` patterns on `fancy-regex`. A pattern is written as in Python and translated once, when first used:
//! `\s` / `\S` take the four separators Python counts as space (U+001C..U+001F) and `$` outside `re.M` also
//! matches before a final newline. `search`, `match` (anchored at the start), `fullmatch`, `finditer`, `findall`
//! and `sub` keep Python's results; a pattern that fails to build or a search past the backtrack limit is a `Fail`.

use super::py::{Fail, R};
use fancy_regex::{Captures, Regex, RegexBuilder};
use std::sync::OnceLock;

pub struct Re {
    pattern: &'static str,
    flags: &'static str,
    search: OnceLock<Option<Regex>>,
    anchored: OnceLock<Option<Regex>>,
    full: OnceLock<Option<Regex>>,
}

const SPACE: &str = r"\s\x1c-\x1f";

/// The pattern in fancy-regex syntax; `flags` holds Python's I, M and S.
pub fn translate(pattern: &str, flags: &str) -> String {
    let multiline = flags.contains('M') || pattern.starts_with("(?m)");
    let mut out = String::new();
    if flags.contains('I') {
        out.push_str("(?i)");
    }
    if flags.contains('M') {
        out.push_str("(?m)");
    }
    if flags.contains('S') {
        out.push_str("(?s)");
    }
    let chars: Vec<char> = pattern.chars().collect();
    let mut i = 0;
    let mut in_class = false;
    while i < chars.len() {
        let c = chars[i];
        if c == '\\' && i + 1 < chars.len() {
            let n = chars[i + 1];
            match n {
                's' if in_class => out.push_str(SPACE),
                's' => out.push_str(&format!("[{SPACE}]")),
                'S' if in_class => out.push_str(r"\S"),
                'S' => out.push_str(&format!("[^{SPACE}]")),
                n if n.is_ascii_alphanumeric() => {
                    out.push('\\');
                    out.push(n);
                }
                n if "\\.+*?()|[]{}^$#&-~".contains(n) => {
                    out.push('\\');
                    out.push(n);
                }
                n => out.push(n),
            }
            i += 2;
            continue;
        }
        if in_class {
            if c == ']' {
                in_class = false;
            } else if c == '[' {
                out.push('\\');
                i += 1;
                continue;
            }
            out.push(c);
            i += 1;
            continue;
        }
        match c {
            '[' => {
                in_class = true;
                out.push('[');
                if chars.get(i + 1) == Some(&'^') {
                    out.push('^');
                    i += 1;
                }
                if chars.get(i + 1) == Some(&']') {
                    out.push_str(r"\]");
                    i += 1;
                }
            }
            '$' if !multiline => out.push_str(r"(?=\n?\z)"),
            c => out.push(c),
        }
        i += 1;
    }
    out
}

pub fn build(pattern: &str) -> Option<Regex> {
    RegexBuilder::new(pattern)
        .backtrack_limit(50_000_000)
        .build()
        .ok()
}

impl Re {
    pub const fn new(pattern: &'static str, flags: &'static str) -> Self {
        Re {
            pattern,
            flags,
            search: OnceLock::new(),
            anchored: OnceLock::new(),
            full: OnceLock::new(),
        }
    }

    fn get<'a>(
        &'a self,
        cell: &'a OnceLock<Option<Regex>>,
        wrap: fn(&str) -> String,
    ) -> R<&'a Regex> {
        cell.get_or_init(|| build(&wrap(&translate(self.pattern, self.flags))))
            .as_ref()
            .ok_or(Fail)
    }

    fn searcher(&self) -> R<&Regex> {
        self.get(&self.search, |p| p.to_string())
    }

    /// Whether the pattern builds (for the tests).
    pub fn compiles(&self) -> bool {
        self.searcher().is_ok()
            && self.get(&self.anchored, anchor).is_ok()
            && self.get(&self.full, full).is_ok()
    }

    pub fn search<'t>(&self, text: &'t str) -> R<Option<Captures<'t>>> {
        self.searcher()?.captures(text).map_err(|_| Fail)
    }

    pub fn is_match(&self, text: &str) -> R<bool> {
        self.searcher()?.is_match(text).map_err(|_| Fail)
    }

    /// `pattern.match(text)`: anchored at the start.
    pub fn match_start<'t>(&self, text: &'t str) -> R<Option<Captures<'t>>> {
        self.get(&self.anchored, anchor)?
            .captures(text)
            .map_err(|_| Fail)
    }

    pub fn fullmatch(&self, text: &str) -> R<bool> {
        self.get(&self.full, full)?.is_match(text).map_err(|_| Fail)
    }

    pub fn finditer<'t>(&self, text: &'t str) -> R<Vec<Captures<'t>>> {
        finditer(self.searcher()?, text)
    }

    /// `findall` with one group: the group's text ('' when it did not take part).
    pub fn findall1(&self, text: &str) -> R<Vec<String>> {
        Ok(self
            .finditer(text)?
            .iter()
            .map(|c| c.get(1).map(|m| m.as_str().to_string()).unwrap_or_default())
            .collect())
    }

    pub fn count(&self, text: &str) -> R<usize> {
        Ok(self.finditer(text)?.len())
    }

    pub fn sub(&self, text: &str, f: impl FnMut(&Captures) -> R<String>) -> R<String> {
        sub(self.searcher()?, text, f)
    }

    pub fn sub_str(&self, text: &str, with: &str) -> R<String> {
        self.sub(text, |_| Ok(with.to_string()))
    }
}

fn anchor(p: &str) -> String {
    format!(r"\A(?:{p})")
}

fn full(p: &str) -> String {
    format!(r"\A(?:{p})\z")
}

/// A pattern built at run time (Python's `re.search(pattern % values, ...)`).
pub fn dynamic(pattern: &str, flags: &str) -> R<Regex> {
    build(&translate(pattern, flags)).ok_or(Fail)
}

pub fn escape(text: &str) -> String {
    fancy_regex::escape(text).into_owned()
}

pub fn finditer<'t>(re: &Regex, text: &'t str) -> R<Vec<Captures<'t>>> {
    let mut out = Vec::new();
    let mut pos = 0;
    let mut last_empty_at: Option<usize> = None;
    while pos <= text.len() {
        let Some(caps) = re.captures_from_pos(text, pos).map_err(|_| Fail)? else {
            break;
        };
        let Some(m) = caps.get(0) else { break };
        if m.start() == m.end() && last_empty_at == Some(m.start()) {
            match text[pos..].chars().next() {
                Some(c) => {
                    pos += c.len_utf8();
                    continue;
                }
                None => break,
            }
        }
        let (start, end) = (m.start(), m.end());
        out.push(caps);
        if start == end {
            last_empty_at = Some(end);
            pos = end;
        } else {
            last_empty_at = None;
            pos = end;
        }
    }
    Ok(out)
}

pub fn sub(re: &Regex, text: &str, mut f: impl FnMut(&Captures) -> R<String>) -> R<String> {
    let mut out = String::with_capacity(text.len());
    let mut last = 0;
    for caps in finditer(re, text)? {
        let Some(m) = caps.get(0) else { continue };
        out.push_str(&text[last..m.start()]);
        out.push_str(&f(&caps)?);
        last = m.end();
    }
    out.push_str(&text[last..]);
    Ok(out)
}

/// Group `i` of a match, '' when it did not take part (callers that need Python's None use `caps.get`).
pub fn group<'t>(caps: &Captures<'t>, i: usize) -> &'t str {
    caps.get(i).map(|m| m.as_str()).unwrap_or("")
}

#[macro_export]
#[doc(hidden)]
macro_rules! py_re {
    ($name:ident, $pattern:expr) => {
        pub static $name: $crate::guard::pyre::Re = $crate::guard::pyre::Re::new($pattern, "");
    };
    ($name:ident, $pattern:expr, $flags:expr) => {
        pub static $name: $crate::guard::pyre::Re = $crate::guard::pyre::Re::new($pattern, $flags);
    };
}
