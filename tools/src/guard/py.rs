//! The parts of Python's runtime the guard's behaviour depends on: `posixpath`, `tempfile.gettempdir`, `time`,
//! `str` whitespace and line rules, `str()` / `repr()` of JSON values and `json.dumps` with its default settings.
//! Every helper that Python would raise from returns `Err(Fail)`, which ends the hook call silently.

use serde_json::{Map, Value};
use std::fs;
use std::io::{Read, Seek, SeekFrom};
use std::sync::OnceLock;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Fail;

pub type R<T> = Result<T, Fail>;

// ---------------------------------------------------------------------------------------------------------------
// JSON values read the way the Python code reads them

pub fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().is_some_and(|f| f != 0.0),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

/// `obj.get(key)`: an AttributeError when `obj` is no dict.
pub fn get<'a>(obj: &'a Value, key: &str) -> R<Option<&'a Value>> {
    match obj {
        Value::Object(map) => Ok(map.get(key)),
        _ => Err(Fail),
    }
}

pub fn empty_dict() -> &'static Value {
    static EMPTY: OnceLock<Value> = OnceLock::new();
    EMPTY.get_or_init(|| Value::Object(Map::new()))
}

/// `value or {}`
pub fn or_dict(v: Option<&Value>) -> &Value {
    match v {
        Some(value) if truthy(Some(value)) => value,
        _ => empty_dict(),
    }
}

/// `value if isinstance(value, dict) else {}`
pub fn dict_or_empty(v: Option<&Value>) -> &Value {
    match v {
        Some(value @ Value::Object(_)) => value,
        _ => empty_dict(),
    }
}

/// `value or default` used where a string is needed: another truthy type makes the string operation raise.
pub fn str_or<'a>(v: Option<&'a Value>, default: &'a str) -> R<&'a str> {
    match v {
        Some(Value::String(s)) if !s.is_empty() => Ok(s),
        Some(value) if truthy(Some(value)) => Err(Fail),
        _ => Ok(default),
    }
}

/// `str(value or '')`
pub fn str_of_or_empty(v: Option<&Value>) -> String {
    if truthy(v) {
        v.map(py_str).unwrap_or_default()
    } else {
        String::new()
    }
}

/// `value == 'text'` for a JSON value.
pub fn is_str(v: Option<&Value>, text: &str) -> bool {
    matches!(v, Some(Value::String(s)) if s == text)
}

/// The items `for x in value or []` visits; only dict items matter to the callers, so a string or dict (whose items
/// are strings) yields none, and a number raises.
pub fn iter_items(v: Option<&Value>) -> R<Vec<&Value>> {
    match v {
        Some(value) if truthy(Some(value)) => match value {
            Value::Array(items) => Ok(items.iter().collect()),
            Value::String(_) | Value::Object(_) => Ok(Vec::new()),
            _ => Err(Fail),
        },
        _ => Ok(Vec::new()),
    }
}

/// `int(value)` for a JSON value.
pub fn py_int(v: &Value) -> R<i128> {
    match v {
        Value::Bool(b) => Ok(i128::from(*b)),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Ok(i128::from(i))
            } else if let Some(u) = n.as_u64() {
                Ok(i128::from(u))
            } else {
                let f = n.as_f64().ok_or(Fail)?;
                if f.is_finite() {
                    Ok(f.trunc() as i128)
                } else {
                    Err(Fail)
                }
            }
        }
        Value::String(s) => parse_int(s).ok_or(Fail),
        _ => Err(Fail),
    }
}

/// `int(text)`: surrounding whitespace, a sign and single underscores between digits.
pub fn parse_int(text: &str) -> Option<i128> {
    let s = py_strip(text);
    let (neg, digits) = match s.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, s.strip_prefix('+').unwrap_or(s)),
    };
    if digits.is_empty()
        || digits.starts_with('_')
        || digits.ends_with('_')
        || digits.contains("__")
    {
        return None;
    }
    let mut value: i128 = 0;
    for c in digits.chars() {
        if c == '_' {
            continue;
        }
        let d = decimal_value(c)?;
        value = value.checked_mul(10)?.checked_add(i128::from(d))?;
    }
    Some(if neg { -value } else { value })
}

fn decimal_value(c: char) -> Option<u32> {
    c.to_digit(10)
}

/// `float(value)` for a JSON value.
pub fn py_float(v: &Value) -> R<f64> {
    match v {
        Value::Bool(b) => Ok(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64().ok_or(Fail),
        Value::String(s) => {
            let t = py_strip(s).replace('_', "");
            let lower = t.to_ascii_lowercase();
            let body = lower.trim_start_matches(['+', '-']);
            if matches!(body, "inf" | "infinity" | "nan") {
                let neg = lower.starts_with('-');
                return Ok(match (body, neg) {
                    ("nan", _) => f64::NAN,
                    (_, true) => f64::NEG_INFINITY,
                    _ => f64::INFINITY,
                });
            }
            if t.is_empty() || !t.chars().all(|c| c.is_ascii_digit() || "+-.eE".contains(c)) {
                return Err(Fail);
            }
            t.parse::<f64>().map_err(|_| Fail)
        }
        _ => Err(Fail),
    }
}

// ---------------------------------------------------------------------------------------------------------------
// str methods

pub fn py_isspace(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

pub fn py_strip(s: &str) -> &str {
    s.trim_matches(py_isspace)
}

pub fn py_lstrip(s: &str) -> &str {
    s.trim_start_matches(py_isspace)
}

/// `str.split()` with no separator.
pub fn py_split_ws(s: &str) -> Vec<&str> {
    s.split(py_isspace).filter(|w| !w.is_empty()).collect()
}

fn is_line_break(c: char) -> bool {
    matches!(
        c,
        '\n' | '\r'
            | '\u{0b}'
            | '\u{0c}'
            | '\u{1c}'
            | '\u{1d}'
            | '\u{1e}'
            | '\u{85}'
            | '\u{2028}'
            | '\u{2029}'
    )
}

/// `str.splitlines()`
pub fn py_splitlines(s: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut chars = s.char_indices().peekable();
    while let Some((i, c)) = chars.next() {
        if is_line_break(c) {
            out.push(&s[start..i]);
            let mut end = i + c.len_utf8();
            if c == '\r' {
                if let Some(&(_, '\n')) = chars.peek() {
                    chars.next();
                    end += 1;
                }
            }
            start = end;
        }
    }
    if start < s.len() {
        out.push(&s[start..]);
    }
    out
}

/// `bytes.splitlines()`
pub fn bytes_splitlines(s: &[u8]) -> Vec<&[u8]> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut i = 0;
    while i < s.len() {
        let c = s[i];
        if c == b'\n' || c == b'\r' {
            out.push(&s[start..i]);
            i += if c == b'\r' && s.get(i + 1) == Some(&b'\n') {
                2
            } else {
                1
            };
            start = i;
        } else {
            i += 1;
        }
    }
    if start < s.len() {
        out.push(&s[start..]);
    }
    out
}

/// `str.isdigit()`
pub fn py_isdigit(s: &str) -> bool {
    !s.is_empty()
        && s.chars()
            .all(|c| c.is_ascii_digit() || (!c.is_ascii() && c.is_numeric()))
}

/// The first `n` characters (`s[:n]`).
pub fn head_chars(s: &str, n: usize) -> &str {
    match s.char_indices().nth(n) {
        Some((i, _)) => &s[..i],
        None => s,
    }
}

/// The last `n` characters (`s[-n:]`).
pub fn tail_chars(s: &str, n: usize) -> &str {
    let count = s.chars().count();
    if count <= n {
        return s;
    }
    match s.char_indices().nth(count - n) {
        Some((i, _)) => &s[i..],
        None => s,
    }
}

/// All but the last `n` characters (`s[:-n]`).
pub fn drop_tail_chars(s: &str, n: usize) -> &str {
    let count = s.chars().count();
    if count <= n {
        return "";
    }
    match s.char_indices().nth(count - n) {
        Some((i, _)) => &s[..i],
        None => s,
    }
}

pub fn char_len(s: &str) -> usize {
    s.chars().count()
}

/// `len(value)` of a JSON value read with `.get(key, '')`.
pub fn py_len(v: Option<&Value>) -> R<usize> {
    match v {
        None => Ok(0),
        Some(Value::String(s)) => Ok(char_len(s)),
        Some(Value::Array(a)) => Ok(a.len()),
        Some(Value::Object(o)) => Ok(o.len()),
        Some(_) => Err(Fail),
    }
}

/// `str.isprintable()` for one character, without the full Unicode tables: control and format characters, the
/// separators, surrogates and private use count as unprintable.
fn printable(c: char) -> bool {
    let n = c as u32;
    if c.is_control() {
        return false;
    }
    !matches!(n,
        0xA0 | 0xAD | 0x061C | 0x0600..=0x0605 | 0x06DD | 0x070F | 0x08E2 | 0x1680
        | 0x180E | 0x2000..=0x200F | 0x2028..=0x202F | 0x205F..=0x2064 | 0x2066..=0x206F | 0x3000 | 0xFEFF
        | 0xFFF9..=0xFFFB | 0x110BD | 0x110CD | 0x1BCA0..=0x1BCA3 | 0x1D173..=0x1D17A | 0xE0001
        | 0xE0020..=0xE007F | 0xE000..=0xF8FF | 0xF0000..=0x10FFFF)
}

/// `repr(text)`
pub fn py_repr_str(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::with_capacity(s.len() + 2);
    out.push(quote);
    for c in s.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if printable(c) => out.push(c),
            c => {
                let n = c as u32;
                if n < 0x100 {
                    out.push_str(&format!("\\x{n:02x}"));
                } else if n < 0x10000 {
                    out.push_str(&format!("\\u{n:04x}"));
                } else {
                    out.push_str(&format!("\\U{n:08x}"));
                }
            }
        }
    }
    out.push(quote);
    out
}

/// `repr(float)`
pub fn py_float_repr(f: f64) -> String {
    if f.is_nan() {
        return "nan".into();
    }
    if f.is_infinite() {
        return if f > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if f == 0.0 {
        return if f.is_sign_negative() {
            "-0.0".into()
        } else {
            "0.0".into()
        };
    }
    let sci = format!("{f:e}");
    let (mantissa, exp) = sci.split_once('e').unwrap_or((&sci, "0"));
    let exp: i32 = exp.parse().unwrap_or(0);
    let neg = mantissa.starts_with('-');
    let digits: String = mantissa.chars().filter(|c| c.is_ascii_digit()).collect();
    let mut out = String::new();
    if neg {
        out.push('-');
    }
    if (-4..16).contains(&exp) {
        if exp >= 0 {
            let point = exp as usize + 1;
            if digits.len() <= point {
                out.push_str(&digits);
                out.push_str(&"0".repeat(point - digits.len()));
                out.push_str(".0");
            } else {
                out.push_str(&digits[..point]);
                out.push('.');
                out.push_str(&digits[point..]);
            }
        } else {
            out.push_str("0.");
            out.push_str(&"0".repeat((-exp - 1) as usize));
            out.push_str(&digits);
        }
    } else {
        out.push_str(&digits[..1]);
        if digits.len() > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        out.push('e');
        out.push(if exp < 0 { '-' } else { '+' });
        out.push_str(&format!("{:02}", exp.abs()));
    }
    out
}

fn number_str(n: &serde_json::Number) -> String {
    if n.is_i64() || n.is_u64() {
        n.to_string()
    } else {
        py_float_repr(n.as_f64().unwrap_or(0.0))
    }
}

/// `repr(value)` of a value parsed from JSON.
pub fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => py_repr_str(s),
        Value::Array(items) => format!(
            "[{}]",
            items.iter().map(py_repr).collect::<Vec<_>>().join(", ")
        ),
        Value::Object(map) => format!(
            "{{{}}}",
            map.iter()
                .map(|(k, v)| format!("{}: {}", py_repr_str(k), py_repr(v)))
                .collect::<Vec<_>>()
                .join(", ")
        ),
        other => py_str(other),
    }
}

/// `str(value)` of a value parsed from JSON.
pub fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => number_str(n),
        Value::String(s) => s.clone(),
        other => py_repr(other),
    }
}

// ---------------------------------------------------------------------------------------------------------------
// json.dumps with the default settings (ensure_ascii, ", " and ": " separators)

pub fn dumps(v: &Value) -> String {
    let mut out = String::new();
    dump_into(v, &mut out);
    out
}

fn dump_into(v: &Value, out: &mut String) {
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => {
            if n.is_i64() || n.is_u64() {
                out.push_str(&n.to_string());
            } else {
                let f = n.as_f64().unwrap_or(0.0);
                if f.is_nan() {
                    out.push_str("NaN");
                } else if f.is_infinite() {
                    out.push_str(if f > 0.0 { "Infinity" } else { "-Infinity" });
                } else {
                    out.push_str(&py_float_repr(f));
                }
            }
        }
        Value::String(s) => dump_str(s, out),
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                dump_into(item, out);
            }
            out.push(']');
        }
        Value::Object(map) => {
            out.push('{');
            for (i, (k, item)) in map.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                dump_str(k, out);
                out.push_str(": ");
                dump_into(item, out);
            }
            out.push('}');
        }
    }
}

fn dump_str(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            ' '..='~' => out.push(c),
            c => {
                let mut buf = [0u16; 2];
                for unit in c.encode_utf16(&mut buf) {
                    out.push_str(&format!("\\u{unit:04x}"));
                }
            }
        }
    }
    out.push('"');
}

/// Builds a JSON object in the given key order.
pub fn obj(pairs: Vec<(&str, Value)>) -> Value {
    let mut map = Map::new();
    for (k, v) in pairs {
        map.insert(k.to_string(), v);
    }
    Value::Object(map)
}

// ---------------------------------------------------------------------------------------------------------------
// posixpath. On Windows the event's paths are first turned to forward slashes (`to_slashes`), so the same rules
// serve both, with `X:/` also counted as absolute; each helper has an `_in` form taking the style, for the tests.

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Style {
    Posix,
    Windows,
}

pub const STYLE: Style = if cfg!(windows) {
    Style::Windows
} else {
    Style::Posix
};

/// `path` with Windows separators turned to `/` (unchanged in the POSIX style).
pub fn to_slashes(path: &str, style: Style) -> String {
    match style {
        Style::Posix => path.to_string(),
        Style::Windows => {
            let mut path = path.replace('\\', "/");
            // a drive letter's case varies by source, and the guard compares paths as strings
            if drive_len(&path, style) == 2 {
                path[..1].make_ascii_uppercase();
            }
            path
        }
    }
}

/// An environment variable holding a path, with Windows separators turned to `/`.
pub fn env_path(name: &str) -> Option<String> {
    std::env::var(name).ok().map(|v| to_slashes(&v, STYLE))
}

/// The length of a drive prefix (`C:`) the path starts with, in the Windows style.
fn drive_len(path: &str, style: Style) -> usize {
    let b = path.as_bytes();
    if style == Style::Windows && b.len() >= 2 && b[0].is_ascii_alphabetic() && b[1] == b':' {
        2
    } else {
        0
    }
}

pub fn isabs_in(path: &str, style: Style) -> bool {
    path[drive_len(path, style)..].starts_with('/')
}

pub fn isabs(path: &str) -> bool {
    isabs_in(path, STYLE)
}

pub fn getcwd() -> R<String> {
    let dir = std::env::current_dir().map_err(|_| Fail)?;
    let dir = dir.into_os_string().into_string().map_err(|_| Fail)?;
    Ok(to_slashes(&dir, STYLE))
}

pub fn join_in(a: &str, b: &str, style: Style) -> String {
    if isabs_in(b, style) {
        b.to_string()
    } else if a.is_empty() || a.ends_with('/') {
        format!("{a}{b}")
    } else {
        format!("{a}/{b}")
    }
}

pub fn join(a: &str, b: &str) -> String {
    join_in(a, b, STYLE)
}

pub fn join_all(parts: &[&str]) -> String {
    let mut path = parts.first().map(|s| s.to_string()).unwrap_or_default();
    for part in parts.iter().skip(1) {
        path = join(&path, part);
    }
    path
}

pub fn normpath_in(path: &str, style: Style) -> String {
    if path.is_empty() {
        return ".".into();
    }
    let (drive, path) = path.split_at(drive_len(path, style));
    let initial = if drive.is_empty() && path.starts_with("//") && !path.starts_with("///") {
        2
    } else if path.starts_with('/') {
        1
    } else {
        0
    };
    let mut comps: Vec<&str> = Vec::new();
    for comp in path.split('/') {
        if comp.is_empty() || comp == "." {
            continue;
        }
        if comp != ".." || (initial == 0 && comps.is_empty()) || comps.last() == Some(&"..") {
            comps.push(comp);
        } else if !comps.is_empty() {
            comps.pop();
        }
    }
    let joined = comps.join("/");
    let out = format!("{drive}{}{}", "/".repeat(initial), joined);
    if out.is_empty() {
        ".".into()
    } else {
        out
    }
}

pub fn normpath(path: &str) -> String {
    normpath_in(path, STYLE)
}

pub fn abspath_in(path: &str, cwd: &str, style: Style) -> String {
    if isabs_in(path, style) {
        normpath_in(path, style)
    } else {
        normpath_in(&join_in(cwd, path, style), style)
    }
}

pub fn abspath(path: &str) -> R<String> {
    if isabs(path) {
        Ok(normpath(path))
    } else {
        Ok(abspath_in(path, &getcwd()?, STYLE))
    }
}

pub fn dirname(path: &str) -> String {
    let i = path.rfind('/').map(|i| i + 1).unwrap_or(0);
    let head = &path[..i];
    if !head.is_empty() && head.chars().any(|c| c != '/') {
        head.trim_end_matches('/').to_string()
    } else {
        head.to_string()
    }
}

pub fn basename(path: &str) -> &str {
    match path.rfind('/') {
        Some(i) => &path[i + 1..],
        None => path,
    }
}

/// `relpath` of two absolute paths; a path on another drive has none.
pub fn relpath_abs_in(path_abs: &str, start_abs: &str, style: Style) -> R<String> {
    let drive = |p: &'_ str| p[..drive_len(p, style)].to_ascii_uppercase();
    if drive(path_abs) != drive(start_abs) {
        return Err(Fail);
    }
    let start_list: Vec<&str> = start_abs[drive_len(start_abs, style)..]
        .split('/')
        .filter(|s| !s.is_empty())
        .collect();
    let path_list: Vec<&str> = path_abs[drive_len(path_abs, style)..]
        .split('/')
        .filter(|s| !s.is_empty())
        .collect();
    let common = start_list
        .iter()
        .zip(path_list.iter())
        .take_while(|(a, b)| a == b)
        .count();
    let mut rel: Vec<&str> = vec![".."; start_list.len() - common];
    rel.extend(&path_list[common..]);
    if rel.is_empty() {
        Ok(".".into())
    } else {
        Ok(rel.join("/"))
    }
}

pub fn relpath(path: &str, start: &str) -> R<String> {
    if path.is_empty() {
        return Err(Fail);
    }
    relpath_abs_in(&abspath(path)?, &abspath(start)?, STYLE)
}

/// The first part of `path.split('/', 1)`.
pub fn first_part(path: &str) -> &str {
    path.split('/').next().unwrap_or("")
}

pub fn isdir(path: &str) -> bool {
    !path.contains('\0') && fs::metadata(path).map(|m| m.is_dir()).unwrap_or(false)
}

pub fn isfile(path: &str) -> bool {
    !path.contains('\0') && fs::metadata(path).map(|m| m.is_file()).unwrap_or(false)
}

pub fn exists(path: &str) -> bool {
    !path.contains('\0') && !path.is_empty() && fs::metadata(path).is_ok()
}

pub fn mtime_of(meta: &fs::Metadata) -> R<f64> {
    let t = meta.modified().map_err(|_| Fail)?;
    Ok(match t.duration_since(UNIX_EPOCH) {
        Ok(d) => d.as_secs_f64(),
        Err(e) => -e.duration().as_secs_f64(),
    })
}

pub fn getmtime(path: &str) -> R<f64> {
    if path.contains('\0') {
        return Err(Fail);
    }
    mtime_of(&fs::metadata(path).map_err(|_| Fail)?)
}

pub fn getsize(path: &str) -> R<u64> {
    if path.contains('\0') {
        return Err(Fail);
    }
    fs::metadata(path).map(|m| m.len()).map_err(|_| Fail)
}

pub fn home_dir() -> Option<String> {
    if let Some(home) = env_path("HOME") {
        return Some(home);
    }
    user_home(None)
}

#[cfg(unix)]
fn user_home(name: Option<&str>) -> Option<String> {
    use std::ffi::{CStr, CString};
    let mut pwd: libc::passwd = unsafe { std::mem::zeroed() };
    let mut buf = vec![0 as libc::c_char; 16384];
    let mut result: *mut libc::passwd = std::ptr::null_mut();
    let rc = match name {
        Some(name) => {
            let cname = CString::new(name).ok()?;
            // SAFETY: every pointer is valid for the call and the buffer outlives the result.
            unsafe {
                libc::getpwnam_r(
                    cname.as_ptr(),
                    &mut pwd,
                    buf.as_mut_ptr(),
                    buf.len(),
                    &mut result,
                )
            }
        }
        // SAFETY: as above.
        None => unsafe {
            libc::getpwuid_r(
                libc::getuid(),
                &mut pwd,
                buf.as_mut_ptr(),
                buf.len(),
                &mut result,
            )
        },
    };
    if rc != 0 || result.is_null() || pwd.pw_dir.is_null() {
        return None;
    }
    // SAFETY: pw_dir points into `buf`, a NUL-terminated string set by the call above.
    let dir = unsafe { CStr::from_ptr(pwd.pw_dir) };
    dir.to_str().ok().map(str::to_string)
}

#[cfg(not(unix))]
fn user_home(name: Option<&str>) -> Option<String> {
    match name {
        None => env_path("USERPROFILE"),
        Some(_) => None,
    }
}

pub fn expanduser(path: &str) -> String {
    if !path.starts_with('~') {
        return path.to_string();
    }
    let i = path[1..].find('/').map(|i| i + 1).unwrap_or(path.len());
    let home = if i == 1 {
        match env_path("HOME") {
            Some(home) => home,
            None => match user_home(None) {
                Some(home) => home,
                None => return path.to_string(),
            },
        }
    } else {
        match user_home(Some(&path[1..i])) {
            Some(home) => home,
            None => return path.to_string(),
        }
    };
    let home = home.trim_end_matches('/');
    let out = format!("{home}{}", &path[i..]);
    if out.is_empty() {
        "/".into()
    } else {
        out
    }
}

/// `os.path.expandvars`: `$name` and `${name}` with an ASCII word name; unknown variables stay.
pub fn expandvars(path: &str) -> String {
    if !path.contains('$') {
        return path.to_string();
    }
    let mut path = path.to_string();
    let mut i = 0;
    while let Some((start, end, name)) = find_var(&path, i) {
        let value = if name.is_empty() || name.contains(['=', '\0']) {
            None
        } else {
            std::env::var_os(&name).and_then(|v| v.into_string().ok())
        };
        match value {
            Some(value) => {
                let tail = path[end..].to_string();
                path.truncate(start);
                path.push_str(&value);
                i = path.len();
                path.push_str(&tail);
            }
            _ => i = end,
        }
    }
    path
}

fn find_var(path: &str, from: usize) -> Option<(usize, usize, String)> {
    let bytes = path.as_bytes();
    let mut j = from;
    while j < bytes.len() {
        if bytes[j] == b'$' {
            let rest = &path[j + 1..];
            let word: usize = rest
                .bytes()
                .take_while(|b| b.is_ascii_alphanumeric() || *b == b'_')
                .count();
            if word > 0 {
                return Some((j, j + 1 + word, rest[..word].to_string()));
            }
            if rest.starts_with('{') {
                if let Some(close) = rest.find('}') {
                    return Some((j, j + 1 + close + 1, rest[1..close].to_string()));
                }
            }
        }
        j += 1;
    }
    None
}

pub fn expand(target: &str) -> String {
    expandvars(&expanduser(target))
}

// ---------------------------------------------------------------------------------------------------------------
// tempfile.gettempdir

pub fn gettempdir() -> R<String> {
    static DIR: OnceLock<Option<String>> = OnceLock::new();
    DIR.get_or_init(find_tempdir).clone().ok_or(Fail)
}

fn find_tempdir() -> Option<String> {
    let mut dirs: Vec<String> = Vec::new();
    for name in ["TMPDIR", "TEMP", "TMP"] {
        if let Some(dir) = env_path(name) {
            if !dir.is_empty() {
                dirs.push(dir);
            }
        }
    }
    dirs.extend(["/tmp", "/var/tmp", "/usr/tmp"].map(String::from));
    // Python ends with the cwd, which would put the guard's markers in the project
    if let Some(dir) = std::env::temp_dir().to_str() {
        dirs.push(to_slashes(dir, STYLE));
    }
    for dir in dirs {
        let Ok(dir) = abspath(&dir) else {
            continue;
        };
        let probe = join(&dir, &format!(".ai-dev-team-probe-{}", std::process::id()));
        let created = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&probe);
        if let Ok(mut fh) = created {
            use std::io::Write;
            let _ = fh.write_all(b"blat");
            drop(fh);
            let _ = fs::remove_file(&probe);
            return Some(dir);
        }
    }
    None
}

// ---------------------------------------------------------------------------------------------------------------
// files

/// Text as Python's text mode gives it: universal newlines (`\r\n` and `\r` read as `\n`).
fn universal(text: String) -> String {
    if text.contains('\r') {
        text.replace("\r\n", "\n").replace('\r', "\n")
    } else {
        text
    }
}

pub fn read_bytes(path: &str) -> R<Vec<u8>> {
    if path.is_empty() || path.contains('\0') {
        return Err(Fail);
    }
    fs::read(path).map_err(|_| Fail)
}

/// `open(path, encoding='utf-8').read()`: Err on an I/O error (OSError) or on bad UTF-8 (`decode` tells which).
pub enum ReadError {
    Os,
    Decode,
}

pub fn read_text(path: &str) -> Result<String, ReadError> {
    let bytes = read_bytes(path).map_err(|_| ReadError::Os)?;
    let text = String::from_utf8(bytes).map_err(|_| ReadError::Decode)?;
    Ok(universal(text))
}

/// `open(path, encoding='utf-8', errors='ignore').read()`
pub fn read_text_ignore(path: &str) -> R<String> {
    Ok(decode_ignore(&read_bytes(path)?))
}

pub fn decode_ignore(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len());
    for chunk in bytes.utf8_chunks() {
        out.push_str(chunk.valid());
    }
    universal(out)
}

/// The last `n` bytes of a file.
pub fn read_tail(path: &str, n: u64) -> R<Vec<u8>> {
    if path.is_empty() || path.contains('\0') {
        return Err(Fail);
    }
    let mut fh = fs::File::open(path).map_err(|_| Fail)?;
    let len = fh.seek(SeekFrom::End(0)).map_err(|_| Fail)?;
    fh.seek(SeekFrom::Start(len.saturating_sub(n)))
        .map_err(|_| Fail)?;
    let mut buf = Vec::new();
    fh.read_to_end(&mut buf).map_err(|_| Fail)?;
    Ok(buf)
}

pub fn write_text(path: &str, text: &str) -> R<()> {
    if path.is_empty() || path.contains('\0') {
        return Err(Fail);
    }
    fs::write(path, text).map_err(|_| Fail)
}

pub fn makedirs(path: &str) -> R<()> {
    fs::create_dir_all(path).map_err(|_| Fail)
}

pub fn remove(path: &str) -> R<()> {
    if path.is_empty() || path.contains('\0') {
        return Err(Fail);
    }
    fs::remove_file(path).map_err(|_| Fail)
}

/// The entries of `path`; a name that is not UTF-8 is left out, as no rule can spell it.
pub fn listdir(path: &str) -> R<Vec<String>> {
    let mut names = Vec::new();
    for entry in fs::read_dir(path).map_err(|_| Fail)? {
        let entry = entry.map_err(|_| Fail)?;
        names.extend(entry.file_name().into_string());
    }
    Ok(names)
}

/// `json.loads` of one line of bytes, as a dict-or-other value; Err when it does not parse.
pub fn loads_bytes(raw: &[u8]) -> Option<Value> {
    let raw = raw.strip_prefix(b"\xef\xbb\xbf".as_slice()).unwrap_or(raw);
    serde_json::from_slice(raw).ok()
}

// ---------------------------------------------------------------------------------------------------------------
// time

pub fn now() -> f64 {
    match SystemTime::now().duration_since(UNIX_EPOCH) {
        Ok(d) => d.as_secs_f64(),
        Err(_) => 0.0,
    }
}

/// `time.localtime(t)`: the fields the guard reads; `wday` counts from Monday = 0 as Python does.
#[derive(Debug, Clone, Copy)]
pub struct Tm {
    pub year: i32,
    pub mon: i32,
    pub mday: i32,
    pub hour: i32,
    pub min: i32,
    pub wday: i32,
}

#[cfg(unix)]
pub fn localtime(t: f64) -> Tm {
    let secs = t.floor() as libc::time_t;
    let mut tm: libc::tm = unsafe { std::mem::zeroed() };
    // SAFETY: both pointers are valid for the call.
    unsafe { libc::localtime_r(&secs, &mut tm) };
    Tm {
        year: tm.tm_year + 1900,
        mon: tm.tm_mon + 1,
        mday: tm.tm_mday,
        hour: tm.tm_hour,
        min: tm.tm_min,
        wday: (tm.tm_wday + 6) % 7,
    }
}

#[cfg(not(unix))]
pub fn localtime(t: f64) -> Tm {
    #[repr(C)]
    struct CTm {
        sec: i32,
        min: i32,
        hour: i32,
        mday: i32,
        mon: i32,
        year: i32,
        wday: i32,
        yday: i32,
        isdst: i32,
    }
    extern "C" {
        fn _localtime64_s(tm: *mut CTm, time: *const i64) -> i32;
    }
    let secs = t.floor() as i64;
    let mut tm = CTm {
        sec: 0,
        min: 0,
        hour: 0,
        mday: 1,
        mon: 0,
        year: 70,
        wday: 4,
        yday: 0,
        isdst: 0,
    };
    // SAFETY: both pointers are valid for the call.
    unsafe { _localtime64_s(&mut tm, &secs) };
    Tm {
        year: tm.year + 1900,
        mon: tm.mon + 1,
        mday: tm.mday,
        hour: tm.hour,
        min: tm.min,
        wday: (tm.wday + 6) % 7,
    }
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn month_days(y: i64, m: i64) -> i64 {
    match m {
        2 if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    }
}

/// `calendar.timegm(time.strptime(value[:19], "%Y-%m-%dT%H:%M:%S"))`, or None where Python raises.
pub fn ts(value: &str) -> Option<i64> {
    let s = head_chars(value, 19);
    let chars: Vec<char> = s.chars().collect();
    let mut p = 0;
    let digit = |p: usize| chars.get(p).and_then(|c| c.to_digit(10)).map(i64::from);
    let mut year = 0;
    for _ in 0..4 {
        year = year * 10 + digit(p)?;
        p += 1;
    }
    let expect = |p: &mut usize, c: char| -> Option<()> {
        let got = chars.get(*p)?;
        if got.eq_ignore_ascii_case(&c) {
            *p += 1;
            Some(())
        } else {
            None
        }
    };
    expect(&mut p, '-')?;
    let month = two_digit(&chars, &mut p, |a, b| match (a, b) {
        (1, Some(b @ 0..=2)) => Some((10 + b, 2)),
        (0, Some(b @ 1..=9)) => Some((b, 2)),
        (a @ 1..=9, _) => Some((a, 1)),
        _ => None,
    })?;
    expect(&mut p, '-')?;
    let day = if chars.get(p) == Some(&' ') {
        let d = digit(p + 1).filter(|d| (1..=9).contains(d))?;
        p += 2;
        d
    } else {
        two_digit(&chars, &mut p, |a, b| match (a, b) {
            (3, Some(b @ 0..=1)) => Some((30 + b, 2)),
            (a @ 1..=2, Some(b)) => Some((a * 10 + b, 2)),
            (0, Some(b @ 1..=9)) => Some((b, 2)),
            (a @ 1..=9, _) => Some((a, 1)),
            _ => None,
        })?
    };
    expect(&mut p, 'T')?;
    let hour = two_digit(&chars, &mut p, |a, b| match (a, b) {
        (2, Some(b @ 0..=3)) => Some((20 + b, 2)),
        (a @ 0..=1, Some(b)) => Some((a * 10 + b, 2)),
        (a, _) => Some((a, 1)),
    })?;
    expect(&mut p, ':')?;
    let minute = two_digit(&chars, &mut p, |a, b| match (a, b) {
        (a @ 0..=5, Some(b)) => Some((a * 10 + b, 2)),
        (a, _) => Some((a, 1)),
    })?;
    expect(&mut p, ':')?;
    let second = two_digit(&chars, &mut p, |a, b| match (a, b) {
        (6, Some(b @ 0..=1)) => Some((60 + b, 2)),
        (a @ 0..=5, Some(b)) => Some((a * 10 + b, 2)),
        (a, _) => Some((a, 1)),
    })?;
    if p != chars.len() || year < 1 || day > month_days(year, month) {
        return None;
    }
    Some(days_from_civil(year, month, day) * 86400 + hour * 3600 + minute * 60 + second)
}

fn two_digit(
    chars: &[char],
    p: &mut usize,
    pick: impl Fn(i64, Option<i64>) -> Option<(i64, usize)>,
) -> Option<i64> {
    let a = chars.get(*p).and_then(|c| c.to_digit(10)).map(i64::from)?;
    let b = chars
        .get(*p + 1)
        .and_then(|c| c.to_digit(10))
        .map(i64::from);
    let (value, used) = pick(a, b)?;
    *p += used;
    Some(value)
}
