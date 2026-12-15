//! Small helpers that reproduce the Python standard-library behaviour the original scripts relied on: path splitting,
//! `fnmatch`, OSError texts, ISO date-times and local time.

use std::io;
use std::time::{SystemTime, UNIX_EPOCH};

/// `os.path.splitext`: leading dots of the base name never start an extension.
pub fn splitext(path: &str) -> (&str, &str) {
    let base_start = path.rfind('/').map_or(0, |i| i + 1);
    let base = &path[base_start..];
    match base.rfind('.') {
        Some(dot) if base[..dot].chars().any(|c| c != '.') => path.split_at(base_start + dot),
        _ => (path, ""),
    }
}

/// `os.path.basename`.
pub fn basename(path: &str) -> &str {
    path.rfind('/').map_or(path, |i| &path[i + 1..])
}

/// `os.path.dirname`.
pub fn dirname(path: &str) -> &str {
    match path.rfind('/') {
        Some(i) => {
            let head = &path[..i + 1];
            let trimmed = head.trim_end_matches('/');
            if trimmed.is_empty() {
                head
            } else {
                trimmed
            }
        }
        None => "",
    }
}

/// `os.path.join` for two parts.
pub fn join(a: &str, b: &str) -> String {
    if b.starts_with('/') {
        b.to_string()
    } else if a.is_empty() || a.ends_with('/') {
        format!("{a}{b}")
    } else {
        format!("{a}/{b}")
    }
}

/// `os.path.normpath` on a POSIX path.
pub fn normpath(path: &str) -> String {
    if path.is_empty() {
        return ".".into();
    }
    let lead = if path.starts_with("//") && !path.starts_with("///") {
        "//"
    } else if path.starts_with('/') {
        "/"
    } else {
        ""
    };
    let mut parts: Vec<&str> = Vec::new();
    for part in path.split('/') {
        match part {
            "" | "." => {}
            ".." if !parts.is_empty() && parts.last() != Some(&"..") => {
                parts.pop();
            }
            ".." if !lead.is_empty() => {}
            _ => parts.push(part),
        }
    }
    let joined = format!("{lead}{}", parts.join("/"));
    if joined.is_empty() {
        ".".into()
    } else {
        joined
    }
}

/// `os.path.abspath`: joined with the working folder and normalised, links not followed.
pub fn abspath(path: &str) -> String {
    if path.starts_with('/') {
        return normpath(path);
    }
    let cwd = std::env::current_dir()
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_else(|_| "/".into());
    normpath(&join(&cwd, path))
}

/// `os.path.realpath` (not strict): links resolved as far as the path exists, the rest kept as written.
pub fn realpath(path: &str) -> String {
    let abs = abspath(path);
    let mut head = abs.as_str();
    let mut tail: Vec<&str> = Vec::new();
    loop {
        if let Ok(real) = std::fs::canonicalize(head) {
            let mut out = real.to_string_lossy().into_owned();
            for part in tail.iter().rev() {
                out = join(&out, part);
            }
            return out;
        }
        match head.rfind('/') {
            Some(i) if i > 0 => {
                tail.push(&head[i + 1..]);
                head = &head[..i];
            }
            Some(_) => {
                tail.push(&head[1..]);
                head = "/";
            }
            None => return abs.clone(),
        }
    }
}

/// `str.splitlines()`: every line boundary Python knows, no trailing empty line.
pub fn splitlines(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut chars = text.char_indices().peekable();
    while let Some((i, c)) = chars.next() {
        let boundary = matches!(
            c,
            '\n' | '\r'
                | '\x0b'
                | '\x0c'
                | '\x1c'
                | '\x1d'
                | '\x1e'
                | '\u{85}'
                | '\u{2028}'
                | '\u{2029}'
        );
        if boundary {
            out.push(&text[start..i]);
            let mut next = i + c.len_utf8();
            if c == '\r' {
                if let Some(&(j, '\n')) = chars.peek() {
                    chars.next();
                    next = j + 1;
                }
            }
            start = next;
        }
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

/// Python truthiness of a JSON value.
pub fn truthy(v: Option<&serde_json::Value>) -> bool {
    use serde_json::Value;
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().is_some_and(|f| f != 0.0),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

/// `str()` of a JSON value as Python prints it after `json.load`.
pub fn py_str(v: &serde_json::Value) -> String {
    use serde_json::Value;
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        other => other.to_string(),
    }
}

/// `os.path.expanduser` for `~` and `~/…`.
pub fn expanduser(path: &str) -> String {
    if path == "~" || path.starts_with("~/") {
        if let Some(home) = std::env::var_os("HOME") {
            let home = home.to_string_lossy().into_owned();
            let home = if home.len() > 1 {
                home.trim_end_matches('/').to_string()
            } else {
                home
            };
            return format!("{home}{}", &path[1..]);
        }
    }
    path.to_string()
}

/// `repr()` of a Python str.
pub fn repr(text: &str) -> String {
    let quote = if text.contains('\'') && !text.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::new();
    out.push(quote);
    for c in text.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || c as u32 == 0x7f => {
                out.push_str(&format!("\\x{:02x}", c as u32))
            }
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

/// The text Python prints for an OSError raised on `path`: `[Errno 2] No such file or directory: 'x'`.
pub fn oserror(err: &io::Error, path: &str) -> String {
    match err.raw_os_error() {
        Some(code) => {
            let text = err.to_string();
            let suffix = format!(" (os error {code})");
            let desc = text.strip_suffix(&suffix).unwrap_or(&text);
            format!("[Errno {code}] {desc}: {}", repr(path))
        }
        None => err.to_string(),
    }
}

/// `fnmatch.fnmatch` on POSIX: `*` and `?` also match `/`; `[seq]`, `[!seq]`; an unclosed `[` is literal.
pub fn fnmatch(name: &str, pattern: &str) -> bool {
    let n: Vec<char> = name.chars().collect();
    let p: Vec<char> = pattern.chars().collect();
    fn set_end(p: &[char], start: usize) -> Option<usize> {
        let mut j = start + 1;
        if j < p.len() && p[j] == '!' {
            j += 1;
        }
        if j < p.len() && p[j] == ']' {
            j += 1;
        }
        while j < p.len() && p[j] != ']' {
            j += 1;
        }
        (j < p.len()).then_some(j)
    }
    fn in_set(set: &[char], c: char) -> bool {
        let (negate, body) = match set.first() {
            Some('!') => (true, &set[1..]),
            _ => (false, set),
        };
        let mut hit = false;
        let mut i = 0;
        while i < body.len() {
            if i + 2 < body.len() && body[i + 1] == '-' {
                if body[i] <= c && c <= body[i + 2] {
                    hit = true;
                }
                i += 3;
            } else {
                if body[i] == c {
                    hit = true;
                }
                i += 1;
            }
        }
        hit != negate
    }
    fn go(n: &[char], p: &[char]) -> bool {
        let Some(&first) = p.first() else {
            return n.is_empty();
        };
        match first {
            '*' => {
                let rest = &p[1..];
                (0..=n.len()).any(|k| go(&n[k..], rest))
            }
            '?' => !n.is_empty() && go(&n[1..], &p[1..]),
            '[' => match set_end(p, 0) {
                Some(end) => {
                    !n.is_empty() && in_set(&p[1..end], n[0]) && go(&n[1..], &p[end + 1..])
                }
                None => n.first() == Some(&'[') && go(&n[1..], &p[1..]),
            },
            c => n.first() == Some(&c) && go(&n[1..], &p[1..]),
        }
    }
    go(&n, &p)
}

/// Python's `round()` of a float to an integer: ties go to the even neighbour.
pub fn round_half_even(x: f64) -> i64 {
    x.round_ties_even() as i64
}

pub fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

pub fn mtime(path: &str) -> f64 {
    std::fs::metadata(path)
        .and_then(|m| m.modified())
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn days_in_month(y: i64, m: i64) -> i64 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        _ if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 => 29,
        _ => 28,
    }
}

/// A date-time as `datetime.fromisoformat` reads it (Python 3.11+): the wall clock in seconds since the epoch as if
/// it were UTC, and the UTC offset in seconds when the text carries one.
pub struct IsoTime {
    pub wall: f64,
    pub offset: Option<i64>,
}

impl IsoTime {
    /// The instant: an aware time by its offset, a naive one in the machine's local time zone (`astimezone()`).
    pub fn epoch(&self) -> f64 {
        match self.offset {
            Some(off) => self.wall - off as f64,
            None => self.wall - local_offset(self.wall) as f64,
        }
    }
}

fn digits(s: &str) -> Option<i64> {
    (!s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()))
        .then(|| s.parse().ok())
        .flatten()
}

pub fn parse_iso(text: &str) -> Option<IsoTime> {
    let (date, rest) = if text.len() >= 10 && text.as_bytes().get(4) == Some(&b'-') {
        (&text[..10], &text[10..])
    } else if text.len() >= 8
        && text.is_char_boundary(8)
        && text[..8].bytes().all(|b| b.is_ascii_digit())
    {
        (&text[..8], &text[8..])
    } else {
        return None;
    };
    let (y, m, d) = if date.len() == 10 {
        if date.as_bytes()[7] != b'-' {
            return None;
        }
        (
            digits(&date[..4])?,
            digits(&date[5..7])?,
            digits(&date[8..10])?,
        )
    } else {
        (
            digits(&date[..4])?,
            digits(&date[4..6])?,
            digits(&date[6..8])?,
        )
    };
    if y < 1 || !(1..=12).contains(&m) || d < 1 || d > days_in_month(y, m) {
        return None;
    }
    let mut secs = 0.0;
    let mut offset = None;
    if !rest.is_empty() {
        let mut chars = rest.chars();
        let sep = chars.next()?;
        if sep.is_ascii_digit() {
            return None;
        }
        let time = chars.as_str();
        let tz_at = time.find(['+', '-', 'Z']);
        let (clock, tz) = match tz_at {
            Some(i) => (&time[..i], &time[i..]),
            None => (time, ""),
        };
        let (main, frac) = match clock.find(['.', ',']) {
            Some(i) => (&clock[..i], Some(&clock[i + 1..])),
            None => (clock, None),
        };
        let parts: Vec<&str> = if main.contains(':') {
            main.split(':').collect()
        } else {
            main.as_bytes()
                .chunks(2)
                .map(|c| std::str::from_utf8(c).unwrap_or(""))
                .collect()
        };
        if parts.is_empty() || parts.len() > 3 || parts.iter().any(|p| p.len() != 2) {
            return None;
        }
        let h = digits(parts[0])?;
        let mi = parts.get(1).map_or(Some(0), |p| digits(p))?;
        let s = parts.get(2).map_or(Some(0), |p| digits(p))?;
        if h > 23 || mi > 59 || s > 59 {
            return None;
        }
        if frac.is_some() && parts.len() < 3 {
            return None;
        }
        let f = match frac {
            Some(f) if !f.is_empty() && f.bytes().all(|b| b.is_ascii_digit()) => {
                let f6: String = f.chars().take(6).collect();
                f6.parse::<f64>().ok()? / 10f64.powi(f6.len() as i32)
            }
            Some(_) => return None,
            None => 0.0,
        };
        secs = (h * 3600 + mi * 60 + s) as f64 + f;
        if tz == "Z" {
            offset = Some(0);
        } else if !tz.is_empty() {
            let sign = if tz.starts_with('-') { -1 } else { 1 };
            let body = &tz[1..];
            let tparts: Vec<&str> = if body.contains(':') {
                body.split(':').collect()
            } else {
                body.as_bytes()
                    .chunks(2)
                    .map(|c| std::str::from_utf8(c).unwrap_or(""))
                    .collect()
            };
            if tparts.is_empty() || tparts.len() > 3 || tparts.iter().any(|p| p.len() != 2) {
                return None;
            }
            let oh = digits(tparts[0])?;
            let om = tparts.get(1).map_or(Some(0), |p| digits(p))?;
            let os = tparts.get(2).map_or(Some(0), |p| digits(p))?;
            if oh > 23 || om > 59 || os > 59 {
                return None;
            }
            offset = Some(sign * (oh * 3600 + om * 60 + os));
        }
    }
    let wall = days_from_civil(y, m, d) as f64 * 86400.0 + secs;
    Some(IsoTime { wall, offset })
}

/// The machine's UTC offset in seconds at the local wall-clock time `wall` (seconds as if UTC).
#[cfg(unix)]
pub fn local_offset(wall: f64) -> i64 {
    let w = wall.floor() as i64;
    let days = w.div_euclid(86400);
    let rem = w.rem_euclid(86400);
    let (y, m, d) = civil_from_days(days);
    // SAFETY: tm is plain data; mktime only reads and normalises it.
    unsafe {
        let mut tm: libc::tm = std::mem::zeroed();
        tm.tm_year = (y - 1900) as libc::c_int;
        tm.tm_mon = (m - 1) as libc::c_int;
        tm.tm_mday = d as libc::c_int;
        tm.tm_hour = (rem / 3600) as libc::c_int;
        tm.tm_min = (rem % 3600 / 60) as libc::c_int;
        tm.tm_sec = (rem % 60) as libc::c_int;
        tm.tm_isdst = -1;
        let t = libc::mktime(&mut tm);
        if t == -1 {
            return 0;
        }
        w - t as i64
    }
}

#[cfg(not(unix))]
pub fn local_offset(_wall: f64) -> i64 {
    0
}

#[cfg(unix)]
fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitext_like_python() {
        assert_eq!(splitext("a/b.c.png"), ("a/b.c", ".png"));
        assert_eq!(splitext(".hidden"), (".hidden", ""));
        assert_eq!(splitext("..x.png"), ("..x", ".png"));
        assert_eq!(splitext("a.d/b"), ("a.d/b", ""));
    }

    #[test]
    fn fnmatch_like_python() {
        assert!(fnmatch("app/print/a.png", "*print*"));
        assert!(fnmatch("a/b.png", "a/?.png"));
        assert!(fnmatch("x1.png", "x[0-9].png"));
        assert!(!fnmatch("x1.png", "x[!0-9].png"));
        assert!(fnmatch("[a", "[a"));
    }

    #[test]
    fn iso_times() {
        let t = parse_iso("2026-01-02T03:04:05Z").unwrap();
        assert_eq!(t.epoch(), 1767323045.0);
        let t = parse_iso("2026-01-02T03:04:05.5+01:00").unwrap();
        assert_eq!(t.epoch(), 1767323045.5 - 3600.0);
        assert!(parse_iso("yesterday").is_none());
        assert!(parse_iso("2026-02-30").is_none());
        assert!(parse_iso("2026-01-02").unwrap().offset.is_none());
    }

    #[test]
    fn paths() {
        assert_eq!(normpath("/a/./b/../c//"), "/a/c");
        assert_eq!(dirname("a/b"), "a");
        assert_eq!(dirname("b"), "");
        assert_eq!(join("a/", "b"), "a/b");
        assert_eq!(repr("it's"), "\"it's\"");
    }
}
