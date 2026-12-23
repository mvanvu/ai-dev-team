//! Text in a team note that is not the writer's own: a string of the product's language files and captured output.

use super::py::{self, R};
use super::rules::USER_ENTRY;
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

/// The text of the language files under `roots`, as many as the budget allows, shallow folders first.
pub fn language_texts(roots: impl Iterator<Item = String>) -> Vec<String> {
    let start = Instant::now();
    let (mut seen, mut bytes) = (0, 0);
    let mut out = Vec::new();
    let mut dirs: std::collections::VecDeque<_> = roots.map(|root| (std::path::PathBuf::from(root), false)).collect();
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
            // Android keeps the default language in a plain `values/strings.xml`
            let named = language || name == "strings.xml" || is_language_name(stem.split('.').next().unwrap_or(""));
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

/// For each line in a closed ```output block, the line above the block; None for the others.
pub fn output_lines(lines: &[&str]) -> Vec<Option<String>> {
    let mut out = vec![None; lines.len()];
    let mut open: Option<(usize, &str)> = None;
    let mut above = "";
    for (i, line) in lines.iter().enumerate() {
        let text = py::py_strip(line);
        match open {
            Some((start, header)) if text == "```" => {
                out[start + 1..i].fill(Some(header.to_string()));
                open = None;
            }
            None if text == "```output" => open = Some((i, above)),
            _ => {}
        }
        if !text.is_empty() {
            above = text;
        }
    }
    out
}

// words given to the user as said or written, up to the `:` or quote before them; a bare `user:` is also a log line
py_re!(
    SAID_BY_USER,
    concat!(
        r"(?:\b(?:user|người dùng)\s+(?:(?:has|had|just|đã|vừa)\s+)?",
        r"(?:said|says|asked|asks|wrote|writes|typed|replied|answered|nói|viết|gõ|hỏi|nhắn|trả lời|yêu cầu)",
        r"|\buser['’]s\s+(?:(?:own|exact|first|last)\s+)?(?:words|message|request|prompt|reply|answer)",
        r"|\b(?:said|asked|written|typed)\s+by\s+the\s+user|(?:REQ|USER)-\d+\s*\(user\)|\(user,[^)]*\))",
        r#"[\s*_,]*(?:\([^)]*\)[\s*_]*)?[:"“«`]"#
    ),
    "I"
);

// a heading that gives the words under it to the user; as captured output the same line can be a log
py_re!(
    USER_HEADING,
    concat!(
        r"^[\s\-*>#_]*(?:(?:the\s+)?user\s+(?:request|message|prompt|\(verbatim\)|(?:said|wrote|asked|told)\s+(?:this|that|us|me))",
        r"|(?:request|message|prompt|relayed)\s+from\s+the\s+user|USER-\d+)[\s*_]*:"
    ),
    "I"
);

/// Why a captured line is still refused as the user's words, else None: the line, or the one above its block, says so,
/// or four words in a row (all of a shorter line), a non-English one among them, stand in what the user typed.
pub fn users_words(line: &str, above: &str, typed: Option<&str>) -> R<Option<&'static str>> {
    let heading = format!("{above}:");
    if USER_ENTRY.match_start(line)?.is_some()
        || SAID_BY_USER.is_match(line)?
        || SAID_BY_USER.is_match(&heading)?
        || USER_HEADING.is_match(&heading)?
    {
        return Ok(Some("the note gives these words to the user"));
    }
    let Some(typed) = typed else {
        return Ok(Some("captured output, but the session's transcript cannot be read to check the user did not type it"));
    };
    let words = plain_words(line);
    let typed = format!(" {typed} ");
    let is_typed = words
        .windows(words.len().clamp(1, 4))
        .any(|w| w.iter().any(|x| !x.is_ascii()) && typed.contains(&format!(" {} ", w.join(" "))));
    Ok(is_typed.then_some("the user typed these words in this session"))
}
