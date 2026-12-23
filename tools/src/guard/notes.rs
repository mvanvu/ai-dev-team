//! Text in a team note that is not the writer's own: a string of the product's language files and captured output.

use super::py::{self, R};
use super::rules::{USER_ENTRY, USER_QUOTE};
use super::session::plain_words;
use crate::py_re;
use std::time::{Duration, Instant};

const LANGUAGE_NAMES: &[&str] = &[
    "locale", "locales", "lang", "langs", "language", "languages", "i18n", "l10n", "translation", "translations",
    "intl", "messages",
];
const LANGUAGE_FILES: &[&str] = &["arb", "po", "pot", "xlf", "xliff", "strings", "xcstrings", "resx", "ftl"];
const TEXT_FILES: &[&str] = &[
    "json", "json5", "js", "ts", "mjs", "cjs", "php", "yml", "yaml", "ini", "properties", "xml", "toml", "py", "rb",
    "neon", "csv",
];
const SKIPPED: &[&str] = &["node_modules", "vendor", "target", "dist", "build", "out", "coverage"];
const MAX_ENTRIES: usize = 20_000;
const MAX_FILE: u64 = 2 << 20;
const MAX_BYTES: u64 = 32 << 20;
const MAX_TIME: Duration = Duration::from_millis(800);

fn is_language_name(name: &str) -> bool {
    LANGUAGE_NAMES.contains(&name) || name.starts_with("values-") || name.ends_with(".lproj")
}

/// `text` with its `\uXXXX` escapes, pairs included, as the characters they stand for.
fn unescaped(text: &str) -> String {
    let mut parts = text.split("\\u");
    let mut out = parts.next().unwrap_or("").to_string();
    let mut units: Vec<u16> = Vec::new();
    for part in parts {
        let code = part.get(..4).and_then(|hex| u16::from_str_radix(hex, 16).ok());
        let rest = code.map_or(part, |_| &part[4..]);
        units.extend(code);
        if code.is_none() || !rest.is_empty() {
            out.push_str(&String::from_utf16_lossy(&std::mem::take(&mut units)));
        }
        if code.is_none() {
            out.push_str("\\u");
        }
        out.push_str(rest);
    }
    out.push_str(&String::from_utf16_lossy(&units));
    out
}

/// The text of the project's language files, as many as the budget allows, shallow folders first.
pub fn language_texts(root: &str) -> Vec<String> {
    let start = Instant::now();
    let (mut seen, mut bytes) = (0, 0);
    let mut out = Vec::new();
    let mut dirs = std::collections::VecDeque::from([(std::path::PathBuf::from(root), false)]);
    while let Some((dir, language)) = dirs.pop_front() {
        let Ok(entries) = std::fs::read_dir(&dir) else { continue };
        for entry in entries.flatten() {
            seen += 1;
            if seen > MAX_ENTRIES || start.elapsed() > MAX_TIME {
                return out;
            }
            let name = entry.file_name().to_string_lossy().to_lowercase();
            let Ok(kind) = entry.file_type() else { continue };
            if kind.is_dir() {
                if !name.starts_with('.') && !SKIPPED.contains(&name.as_str()) {
                    dirs.push_back((entry.path(), language || is_language_name(&name)));
                }
                continue;
            }
            let (stem, ext) = name.rsplit_once('.').unwrap_or((&name, ""));
            let named = language || is_language_name(stem.split('.').next().unwrap_or(""));
            if !kind.is_file() || !(LANGUAGE_FILES.contains(&ext) || (named && TEXT_FILES.contains(&ext))) {
                continue;
            }
            let size = entry.metadata().map_or(u64::MAX, |m| m.len());
            if size > MAX_FILE || bytes + size > MAX_BYTES {
                continue;
            }
            bytes += size;
            if let Ok(text) = std::fs::read(entry.path()) {
                out.push(unescaped(&String::from_utf8_lossy(&text)));
            }
        }
    }
    out
}

// developer, review and QC notes; never a board, spec, decision or memory file
py_re!(ROLE_NOTE, r"(?:04_dev_|05_|(?:\d\d_)?(?:review|qc)[_.-])[^/]*\.md$");

pub fn is_role_note(path: &str) -> R<bool> {
    Ok(!path.contains("/memory/") && ROLE_NOTE.match_start(py::basename(path))?.is_some())
}

/// For each line, whether it lies in a closed ```output block that no line right above gives to the user.
pub fn output_lines(lines: &[&str]) -> R<Vec<bool>> {
    let mut out = vec![false; lines.len()];
    let mut open: Option<(usize, bool)> = None;
    let mut above = "";
    for (i, line) in lines.iter().enumerate() {
        let text = py::py_strip(line);
        match open {
            Some((start, captured)) if text == "```" => {
                out[start + 1..i].fill(captured);
                open = None;
            }
            None if text == "```output" => open = Some((i, !names_user(above)?)),
            _ => {}
        }
        if !text.is_empty() {
            above = text;
        }
    }
    Ok(out)
}

/// Whether `line` gives its words to the user: a `REQ-n` / `USER-n` entry, or `user:`, `the user said "…"`.
fn names_user(line: &str) -> R<bool> {
    if USER_ENTRY.match_start(line)?.is_some() || USER_QUOTE.is_match(line)? {
        return Ok(true);
    }
    for (at, c) in line.char_indices() {
        if matches!(c, ':' | '"' | '“' | '«' | '`') && USER_QUOTE.is_match(&line[..at])? {
            return Ok(true);
        }
    }
    Ok(false)
}

/// Whether a captured line is, for all the guard can see, not the user's words: nothing names the user, and no four
/// words in a row (all of a shorter line) with a non-English one among them stand in what the user typed (`typed`).
pub fn not_the_users(line: &str, typed: &str) -> R<bool> {
    if names_user(line)? {
        return Ok(false);
    }
    let words = plain_words(line);
    let typed = format!(" {typed} ");
    Ok(!words
        .windows(words.len().clamp(1, 4))
        .any(|w| w.iter().any(|x| !x.is_ascii()) && typed.contains(&format!(" {} ", w.join(" ")))))
}
