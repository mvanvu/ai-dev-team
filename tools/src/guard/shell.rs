//! Reading shell commands: the text a command only stores or searches (dropped before the shared-tree patterns),
//! the files it writes or removes, and the inline scripts that write files.

use super::py::{self, Fail, R};
use super::pyre::{self, group};
use super::shlex;
use crate::py_re;

py_re!(
    DATA_HEREDOC,
    r#"<<-?[ \t]*(['\"])(\w+)\1([^\n]*)\n(.*?)^[ \t]*\2[ \t]*$"#,
    "SM"
);
py_re!(
    PLAIN_HEREDOC,
    r"(?<!<)<<-?[ \t]*(\w+)([^\n]*)\n(.*?)^[ \t]*\1[ \t]*$",
    "SM"
);
py_re!(
    ANY_HEREDOC,
    r#"(?<!<)<<-?[ \t]*(['\"]?)([\w-]+)\1[^\n]*\n.*?^[ \t]*\2[ \t]*$"#,
    "SM"
);
py_re!(
    SUBST_HEREDOC,
    r#"(?<!<)(<<-?[ \t]*(['\"]?)(\w+)\2)([^\n]*)\n(.*?)^([ \t]*\3[ \t]*)$"#,
    "SM"
);
py_re!(
    LOOKUP_ARGS,
    concat!(
        r"((?:^|[;&|(\n])\s*(?:(?:if|elif|while|until|do|then|else|!)\s+)*(?:command\s+-[vV]|which|type|whereis)\b)",
        r"([^;&|\n)`]*)"
    )
);
py_re!(FOR_LIST, r"((?:^|[;&|(\n])\s*for\s+\w+\s+in\b)([^;\n]*)");
py_re!(
    PY_RUNS,
    r"\b(subprocess|Popen|pty|pexpect|commands)\b|\bos\.(system|popen|exec|spawn|posix_spawn|fork)"
);
py_re!(
    PY_STRING,
    r#"'''.*?'''|""".*?"""|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*""#,
    "S"
);
py_re!(
    RUNS_TEXT,
    concat!(
        r"\|\s*(?:sudo\s+)?(?:\S*/)?(?:(?:ba|z|da|k)?sh|python3?|perl|node|ruby|xargs|ssh|eval|source)\b",
        r"|(?:^|[;&|(\n]|\$\()\s*(?:eval|source|\.)\s"
    )
);
py_re!(COMMAND_SPLIT, r"[;&|(`\n]|\$\(");
py_re!(ASSIGN_WORD, r"\w+=");
// a heredoc body handed to a program that is not a shell is no shell code (an interpreter's own writes are not read)
py_re!(
    SHELL_WORD,
    r"(?:^|[\s/|;&(])(?:ba|z|da|k)?sh\b|\beval\b|\bsource\b"
);
py_re!(LINE_CONT, r"\\\r?\n");
py_re!(DESCRIPTOR, r"\d+-?|-");
py_re!(REMOTE, r"://|^[\w.-]+@|^[\w.-]+:");
py_re!(HAS_SPACE, r"\s");
py_re!(ENV_ASSIGN, r"[A-Za-z_]\w*=\S*");

const DATA_SINKS: &[&str] = &["cat", "tee"];
const DATA_COMMANDS: &[&str] = &[
    "cat", "tee", "grep", "egrep", "fgrep", "rg", "echo", "printf",
];
const COPY_PROGRAMS: &[&str] = &["cp", "mv", "ln", "install", "rsync"];
const REMOVE_PROGRAMS: &[&str] = &["rm", "rmdir", "unlink", "shred"];
const RUNNERS: &[&str] = &["rm", "rmdir", "unlink", "shred", "mv", "sh", "bash"];
const CODE_SHELLS: &[&str] = &["sh", "bash", "zsh", "dash", "ksh", "eval", "su", "watch"];
const SHELL_LEAD: &[&str] = &[
    "do", "then", "else", "elif", "if", "while", "until", "!", "{", "time", "nohup",
];
const PUNCT: &str = ";&|()<>";

/// Programs that run the next word as the command, with their options that take a value.
fn wrapper_options(base: &str) -> Option<&'static [&'static str]> {
    Some(match base {
        "env" => &["-u", "-C", "--unset", "--chdir"],
        "command" | "busybox" | "setsid" => &[],
        "exec" => &["-a"],
        "sudo" => &[
            "-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "--user", "--group",
        ],
        "doas" => &["-u", "-C"],
        "nice" => &["-n", "--adjustment"],
        "timeout" => &["-s", "-k", "--signal", "--kill-after"],
        "ionice" => &["-c", "-n", "-p"],
        "stdbuf" => &["-i", "-o", "-e"],
        _ => return None,
    })
}

/// Programs whose options name the file or folder they write: (short letters, long options) taking a value.
fn output_options(base: &str) -> Option<(&'static str, &'static [&'static str])> {
    Some(match base {
        "curl" => ("o", &["--output", "--output-dir"]),
        "wget" => (
            "OPoa",
            &[
                "--output-document",
                "--directory-prefix",
                "--output-file",
                "--append-output",
            ],
        ),
        "tar" | "bsdtar" => ("C", &["--directory"]),
        "unzip" => ("d", &[]),
        _ => return None,
    })
}

fn is_punct(tok: &str) -> bool {
    !tok.is_empty() && tok.chars().all(|c| PUNCT.contains(c))
}

fn line_head(text: &str, at: usize) -> &str {
    let start = text[..at].rfind('\n').map(|i| i + 1).unwrap_or(0);
    &text[start..at]
}

fn slice(chars: &[char], from: usize, to: usize) -> String {
    let to = to.min(chars.len());
    if from >= to {
        return String::new();
    }
    chars[from..to].iter().collect()
}

fn find_char(chars: &[char], c: char, from: usize) -> Option<usize> {
    chars
        .iter()
        .skip(from)
        .position(|&x| x == c)
        .map(|i| i + from)
}

fn starts_subst(chars: &[char], j: usize) -> bool {
    chars.get(j) == Some(&'$') && chars.get(j + 1) == Some(&'(')
}

/// First word of the last simple command in `text`, skipping `VAR=value` prefixes.
pub fn command_word(text: &str) -> R<String> {
    let mut last = 0;
    for caps in COMMAND_SPLIT.finditer(text)? {
        if let Some(m) = caps.get(0) {
            last = m.end();
        }
    }
    let mut words = py::py_split_ws(&text[last..]);
    while let Some(first) = words.first() {
        if ASSIGN_WORD.match_start(first)?.is_some() {
            words.remove(0);
        } else {
            break;
        }
    }
    Ok(words
        .first()
        .map(|w| py::basename(w).to_string())
        .unwrap_or_default())
}

/// Index of the `)` closing the `$(` at chars[i], or of the last character when it never closes. An unclosed `"`
/// inside sends the scan back to the start of the text, which can loop for ever; past a step budget that is a
/// `Fail`, where the hook would hang until its timeout.
fn subst_end(chars: &[char], i: usize) -> R<usize> {
    let n = chars.len();
    let mut depth: i64 = 0;
    let mut j = i + 1;
    let mut steps: u64 = 0;
    while j < n {
        steps += 1;
        if steps > 20_000_000 {
            return Err(Fail);
        }
        let ch = chars[j];
        if ch == '\\' {
            j += 2;
            continue;
        }
        if ch == '\'' {
            j = find_char(chars, '\'', j + 1).map(|e| e + 1).unwrap_or(n);
            continue;
        }
        if ch == '"' {
            j = (dquote_end(chars, j)? + 1) as usize;
            continue;
        }
        if ch == '(' {
            depth += 1;
        } else if ch == ')' {
            depth -= 1;
            if depth == 0 {
                return Ok(j);
            }
        }
        j += 1;
    }
    Ok(n.saturating_sub(1))
}

/// Index of the `"` closing the double quote at chars[i] (a `$(...)` inside may hold its own quotes); -1 if none.
fn dquote_end(chars: &[char], i: usize) -> R<i64> {
    let n = chars.len();
    let mut j = i + 1;
    while j < n {
        let ch = chars[j];
        if ch == '\\' {
            j += 2;
        } else if ch == '"' {
            return Ok(j as i64);
        } else if starts_subst(chars, j) {
            j = subst_end(chars, j)? + 1;
        } else if ch == '`' {
            j = find_char(chars, '`', j + 1).map(|e| e + 1).unwrap_or(n);
        } else {
            j += 1;
        }
    }
    Ok(-1)
}

/// Only the `$(...)` and backtick parts of double-quoted text: the shell runs them, the rest is plain data.
pub fn substitutions(text: &str, strip: Option<bool>) -> R<String> {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut kept = Vec::new();
    let mut j = 0;
    while j < n {
        if chars[j] == '\\' {
            j += 2;
        } else if starts_subst(&chars, j) {
            let end = subst_end(&chars, j)?;
            kept.push(quoted_args(&slice(&chars, j, end + 1), strip)?);
            j = end + 1;
        } else if chars[j] == '`' {
            let end = find_char(&chars, '`', j + 1).unwrap_or(n - 1);
            kept.push(slice(&chars, j, end + 1));
            j = end + 1;
        } else {
            j += 1;
        }
    }
    Ok(kept.join(" "))
}

/// `command` with quoted arguments of DATA_COMMANDS emptied (all of them when strip is None).
///
/// A double-quoted argument keeps its `$(...)` and backtick substitutions, which the shell runs.
pub fn quoted_args(command: &str, strip: Option<bool>) -> R<String> {
    let chars: Vec<char> = command.chars().collect();
    let n = chars.len();
    let mut out = String::new();
    let mut scan = String::new();
    let mut i = 0;
    while i < n {
        let ch = chars[i];
        if ch == '\\' {
            out.push_str(&slice(&chars, i, i + 2));
            scan.push_str("xx");
            i += 2;
        } else if ch == '"' {
            let j = dquote_end(&chars, i)?;
            if j < 0 {
                out.push_str(&slice(&chars, i, n));
                break;
            }
            let j = j as usize;
            let data = strip.is_none() || DATA_COMMANDS.contains(&command_word(&scan)?.as_str());
            if data {
                out.push('"');
                out.push_str(&substitutions(&slice(&chars, i + 1, j), strip)?);
                out.push('"');
            } else {
                out.push_str(&slice(&chars, i, j + 1));
            }
            scan.push_str("\"\"");
            i = j + 1;
        } else if ch == '\'' {
            let Some(end) = find_char(&chars, '\'', i + 1) else {
                out.push_str(&slice(&chars, i, n));
                break;
            };
            let data = strip.is_none() || DATA_COMMANDS.contains(&command_word(&scan)?.as_str());
            if data {
                out.push_str("''");
            } else {
                out.push_str(&slice(&chars, i, end + 1));
            }
            scan.push_str("''");
            i = end + 1;
        } else {
            out.push(ch);
            scan.push(ch);
            i += 1;
        }
    }
    Ok(out)
}

/// Drop text a command only stores or searches and never runs, so the shared-tree patterns do not match words
/// inside it: the body of a heredoc fed to `cat` / `tee` (an unquoted one keeps its `$(...)` / backtick parts),
/// the string literals of a `python3 -` heredoc that starts no process, quoted arguments of cat, tee, grep, rg,
/// echo and printf (single- or double-quoted; a double-quoted one keeps its `$(...)` / backtick parts), the names
/// after `command -v` / `which` / `type` / `whereis` and the words of a `for` list. Nothing is dropped when that
/// text is piped into a shell or interpreter, or eval'd.
pub fn strip_data(command: &str) -> R<String> {
    let command = DATA_HEREDOC.sub(command, |m| {
        let start = m.get(0).map(|x| x.start()).unwrap_or(0);
        let head = line_head(command, start);
        let word = command_word(head)?;
        if RUNS_TEXT.is_match(&format!("{head}{}", group(m, 3)))? {
            return Ok(group(m, 0).to_string());
        }
        let body = PY_STRING.sub_str(group(m, 4), "''")?;
        if (word == "python" || word == "python3") && !PY_RUNS.is_match(&body)? {
            return Ok(format!(
                "<<'{}'{}\n{}{}",
                group(m, 2),
                group(m, 3),
                body,
                group(m, 2)
            ));
        }
        if !DATA_SINKS.contains(&word.as_str()) {
            return Ok(group(m, 0).to_string());
        }
        Ok(format!(
            "<<'{}'{}\n{}",
            group(m, 2),
            group(m, 3),
            group(m, 2)
        ))
    })?;
    let current = command.clone();
    let command = PLAIN_HEREDOC.sub(&current, |m| {
        let start = m.get(0).map(|x| x.start()).unwrap_or(0);
        let head = line_head(&current, start);
        if !DATA_SINKS.contains(&command_word(head)?.as_str())
            || RUNS_TEXT.is_match(&format!("{head}{}", group(m, 2)))?
        {
            return Ok(group(m, 0).to_string());
        }
        Ok(format!(
            "<<{}{}\n{}\n{}",
            group(m, 1),
            group(m, 2),
            substitutions(group(m, 3), Some(true))?,
            group(m, 1)
        ))
    })?;
    if RUNS_TEXT.is_match(&quoted_args(&command, None)?)? {
        return Ok(command);
    }
    strip_lists(&quoted_args(&command, Some(true))?)
}

/// Empty the names of a lookup and the words of a `for` list outside heredoc bodies; substitutions stay.
fn strip_lists(command: &str) -> R<String> {
    fn lists(text: &str) -> R<String> {
        let keep = |m: &fancy_regex::Captures| -> R<String> {
            Ok(format!(
                "{} {}",
                group(m, 1),
                substitutions(group(m, 2), Some(true))?
            ))
        };
        let first = LOOKUP_ARGS.sub(text, keep)?;
        FOR_LIST.sub(&first, keep)
    }
    let mut out = String::new();
    let mut last = 0;
    for m in ANY_HEREDOC.finditer(command)? {
        let Some(whole) = m.get(0) else { continue };
        out.push_str(&lists(&command[last..whole.start()])?);
        out.push_str(whole.as_str());
        last = whole.end();
    }
    out.push_str(&lists(&command[last..])?);
    Ok(out)
}

/// Drop the body of a heredoc that only `cat` / `tee` store (a note appended to a file). A body the line runs
/// (piped into a shell or interpreter) or an unquoted one holding a substitution stays and is checked.
fn drop_note_heredocs(command: &str) -> R<String> {
    SUBST_HEREDOC.sub(command, |m| {
        let start = m.get(0).map(|x| x.start()).unwrap_or(0);
        let head = line_head(command, start);
        let runs = RUNS_TEXT.is_match(&format!("{head}{}", group(m, 4)))?;
        let body = group(m, 5);
        let live = group(m, 2).is_empty() && (body.contains("$(") || body.contains('`'));
        if !DATA_SINKS.contains(&command_word(head)?.as_str()) || runs {
            return Ok(group(m, 0).to_string());
        }
        let kept = if live {
            substitutions(body, Some(true))?
        } else {
            String::new()
        };
        let kept = if kept.is_empty() {
            String::new()
        } else {
            format!("{kept}\n")
        };
        Ok(format!(
            "{}{}\n{}{}",
            group(m, 1),
            group(m, 4),
            kept,
            group(m, 6)
        ))
    })
}

/// `command` with the body of a heredoc fed to a program that is not a shell dropped: a quoted body whole, an
/// unquoted one down to its `$(…)` / backtick parts, which the shell still runs (python writes stay judged by
/// py_write_denied).
pub fn code_heredocs(command: &str) -> R<String> {
    let first = DATA_HEREDOC.sub(command, |m| {
        let start = m.get(0).map(|x| x.start()).unwrap_or(0);
        if SHELL_WORD.is_match(&format!("{}{}", line_head(command, start), group(m, 3)))? {
            return Ok(group(m, 0).to_string());
        }
        Ok(format!(
            "<<'{}'{}\n{}",
            group(m, 2),
            group(m, 3),
            group(m, 2)
        ))
    })?;
    PLAIN_HEREDOC.sub(&first, |m| {
        let start = m.get(0).map(|x| x.start()).unwrap_or(0);
        if SHELL_WORD.is_match(&format!("{}{}", line_head(&first, start), group(m, 2)))? {
            return Ok(group(m, 0).to_string());
        }
        Ok(format!(
            "<<{}{}\n{}\n{}",
            group(m, 1),
            group(m, 2),
            substitutions(group(m, 3), Some(true))?,
            group(m, 1)
        ))
    })
}

/// `text` with each `$(...)` and backtick part replaced by __SUBST__, plus the bodies (the shell runs them).
/// Single-quoted text holds no substitution; inside double quotes a `'` is a plain character.
pub fn split_substitutions(text: &str) -> R<(String, Vec<String>)> {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut bodies = Vec::new();
    let mut out = String::new();
    let mut j = 0;
    let mut in_dq = false;
    while j < n {
        let ch = chars[j];
        if ch == '\\' {
            out.push_str(&slice(&chars, j, j + 2));
            j += 2;
        } else if ch == '"' {
            in_dq = !in_dq;
            out.push(ch);
            j += 1;
        } else if ch == '\'' && !in_dq {
            let end = find_char(&chars, '\'', j + 1).unwrap_or(n - 1);
            out.push_str(&slice(&chars, j, end + 1));
            j = end + 1;
        } else if starts_subst(&chars, j) {
            let end = subst_end(&chars, j)?;
            bodies.push(slice(&chars, j + 2, end));
            out.push_str(" __SUBST__ ");
            j = end + 1;
        } else if ch == '`' {
            let end = find_char(&chars, '`', j + 1).unwrap_or(n - 1);
            bodies.push(slice(&chars, j + 1, end));
            out.push_str(" __SUBST__ ");
            j = end + 1;
        } else {
            out.push(ch);
            j += 1;
        }
    }
    Ok((out, bodies))
}

/// `text` with each newline outside quotes turned into `;`, or unchanged when its quotes do not close.
fn newlines_as_separators(text: &str) -> String {
    let mut out = String::new();
    let mut quote: Option<char> = None;
    let mut prev: Option<char> = None;
    for ch in text.chars() {
        let mut piece = ch.to_string();
        if let Some(q) = quote {
            if ch == q && !(q == '"' && prev == Some('\\')) {
                quote = None;
            }
        } else if (ch == '\'' || ch == '"') && prev != Some('\\') {
            quote = Some(ch);
        } else if ch == '\n' {
            piece = " ; ".into();
        }
        out.push_str(&piece);
        prev = Some(ch);
    }
    if quote.is_some() {
        text.to_string()
    } else {
        out
    }
}

pub fn line_tokens(line: &str) -> Option<Vec<String>> {
    shlex::split(line)
}

/// The simple commands of a token list, split at every operator; a redirect's file descriptor is dropped.
pub fn segments(tokens: &[String]) -> Vec<Vec<String>> {
    joined_segments(tokens).into_iter().map(|(_, seg)| seg).collect()
}

/// `segments`, each with the operators right before it.
fn joined_segments(tokens: &[String]) -> Vec<(String, Vec<String>)> {
    let mut out = Vec::new();
    let mut joint = String::new();
    let mut seg: Vec<String> = Vec::new();
    let end = [";".to_string()];
    for tok in tokens.iter().chain(end.iter()) {
        if is_punct(tok) {
            if seg.last().is_some_and(|last| py::py_isdigit(last)) && tok.contains(['<', '>']) {
                seg.pop();
            }
            if !seg.is_empty() {
                out.push((std::mem::take(&mut joint), std::mem::take(&mut seg)));
            }
            joint.push_str(tok);
        } else {
            seg.push(tok.clone());
        }
    }
    out
}

/// Index of the program word of one simple command, past `VAR=x`, shell keywords and wrappers such as `env`,
/// `sudo`, `nice`, `timeout <time>` (any path) with their options; -1 when it cannot be read (`env -S`, whose
/// program sits inside one string).
pub fn command_at(tokens: &[String]) -> R<i64> {
    let mut i = 0;
    while i < tokens.len() {
        let tok = &tokens[i];
        let base = py::basename(tok);
        if SHELL_LEAD.contains(&tok.as_str()) || ENV_ASSIGN.fullmatch(tok)? {
            i += 1;
        } else if let Some(options) = wrapper_options(base) {
            i += 1;
            while i < tokens.len() && tokens[i].starts_with('-') && tokens[i] != "-" {
                let t = &tokens[i];
                if base == "env"
                    && (t == "-S"
                        || t == "--split-string"
                        || t.starts_with("-S")
                        || t.starts_with("--split-string="))
                {
                    return Ok(-1);
                }
                i += if options.contains(&t.as_str()) { 2 } else { 1 };
            }
            if base == "timeout" && i < tokens.len() {
                i += 1;
            }
        } else {
            return Ok(i as i64);
        }
    }
    // an option cut off from its value counts past the end
    Ok(i.min(tokens.len()) as i64)
}

/// The values of the options of `args` named by short letters (a cluster ending in one) or long names.
pub fn option_values(args: &[String], shorts: &str, longs: &[&str]) -> Vec<String> {
    let mut out = Vec::new();
    for (j, a) in args.iter().enumerate() {
        let next = args.get(j + 1);
        if longs.contains(&a.as_str()) && next.is_some() {
            out.extend(next.cloned());
        } else if longs.iter().any(|name| a.starts_with(&format!("{name}="))) {
            out.push(a.split_once('=').map(|x| x.1).unwrap_or("").to_string());
        } else if a.starts_with('-')
            && !a.starts_with("--")
            && a.chars().count() > 1
            && a.chars().last().is_some_and(|c| shorts.contains(c))
            && next.is_some()
        {
            out.extend(next.cloned());
        }
    }
    out.into_iter().filter(|v| v != "-").collect()
}

/// Files an in-place `sed` / `perl` call rewrites (the script itself left out), else [].
fn in_place_files(words: &[String]) -> Vec<String> {
    let Some(first) = words.first() else {
        return Vec::new();
    };
    let base = py::basename(first);
    if base == "sed" {
        return sed_files(&words[1..]).unwrap_or_default();
    }
    if base != "perl" {
        return Vec::new();
    }
    let (mut in_place, mut script, mut files) = (false, false, Vec::new());
    let mut i = 1;
    while i < words.len() {
        let tok = &words[i];
        if tok.starts_with('-') && !tok.starts_with("--") && tok.chars().count() > 1 {
            in_place = in_place || tok[1..].contains('i');
            if tok.ends_with(['e', 'E']) {
                script = true;
                i += 1;
            }
        } else if !tok.starts_with('-') {
            files.push(tok.clone());
        }
        i += 1;
    }
    if !in_place {
        return Vec::new();
    }
    if script {
        files
    } else {
        files.into_iter().skip(1).collect()
    }
}

/// Files named by one `sed` call (tokens after `sed`), or None when it is not in-place.
pub fn sed_files(tokens: &[String]) -> Option<Vec<String>> {
    let (mut in_place, mut script_given, mut rest) = (false, false, Vec::new());
    let mut i = 0;
    while i < tokens.len() {
        let tok = &tokens[i];
        if tok == "--" {
            rest.extend(tokens[i + 1..].iter().cloned());
            break;
        }
        if tok.starts_with("--") {
            if tok.starts_with("--in-place") {
                in_place = true;
            } else if tok == "--expression" || tok == "--file" {
                script_given = true;
                i += 1;
            } else if tok.starts_with("--expression=") || tok.starts_with("--file=") {
                script_given = true;
            }
        } else if tok.starts_with('-') && tok.chars().count() > 1 {
            let mut flags = &tok[1..];
            if let Some(pos) = flags.find('i') {
                in_place = true;
                flags = &flags[..pos];
            }
            if flags.contains('e') || flags.contains('f') {
                script_given = true;
                if flags.ends_with(['e', 'f']) {
                    i += 1;
                }
            }
        } else {
            rest.push(tok.clone());
        }
        i += 1;
    }
    if !in_place {
        return None;
    }
    Some(if script_given {
        rest
    } else {
        rest.into_iter().skip(1).collect()
    })
}

fn line_write_targets(tokens: &[String], removes: bool) -> R<Vec<String>> {
    let mut targets = Vec::new();
    for (i, tok) in tokens.iter().enumerate() {
        if is_punct(tok) && tok.contains('>') && i + 1 < tokens.len() {
            let next = &tokens[i + 1];
            if is_punct(next) || (tok.ends_with('&') && DESCRIPTOR.fullmatch(next)?) {
                continue;
            }
            targets.push(next.clone());
        }
    }
    for seg in segments(tokens) {
        let at = command_at(&seg)?;
        if at < 0 || at as usize >= seg.len() {
            continue;
        }
        let words = &seg[at as usize..];
        let base = py::basename(&words[0]);
        let args = &words[1..];
        let plain: Vec<String> = args
            .iter()
            .filter(|a| !a.starts_with('-'))
            .cloned()
            .collect();
        let runner = |a: &String| RUNNERS.contains(&py::basename(a));
        if base == "tee" || (removes && REMOVE_PROGRAMS.contains(&base)) {
            targets.extend(plain);
        } else if removes
            && base == "find"
            && args.iter().enumerate().any(|(j, a)| {
                a == "-delete"
                    || (["-exec", "-execdir", "-ok", "-okdir"].contains(&a.as_str())
                        && j + 1 < args.len()
                        && runner(&args[j + 1]))
            })
        {
            let mut roots = Vec::new();
            for a in args {
                if a.starts_with('-') || a == "(" || a == "!" {
                    break;
                }
                roots.push(a.clone());
            }
            if roots.is_empty() {
                roots.push(".".into());
            }
            targets.extend(roots);
        } else if removes && base == "xargs" && args.iter().any(runner) {
            targets.push("__SUBST__".into());
        } else if COPY_PROGRAMS.contains(&base) {
            if removes && base == "mv" && !plain.is_empty() {
                targets.extend(plain[..plain.len() - 1].iter().cloned());
            }
            let mut named: Vec<String> = Vec::new();
            if args.len() > 1 {
                for (j, a) in args[..args.len() - 1].iter().enumerate() {
                    if a == "-t" || a == "--target-directory" {
                        named.push(args[j + 1].clone());
                    }
                }
            }
            for a in args {
                if let Some(v) = a.strip_prefix("--target-directory=") {
                    named.push(v.to_string());
                }
            }
            if named.is_empty() {
                targets.extend(plain.last().cloned());
            } else {
                targets.extend(named);
            }
        } else if base == "dd" {
            targets.extend(
                args.iter()
                    .filter_map(|a| a.strip_prefix("of=").map(str::to_string)),
            );
        } else if base == "truncate"
            || (removes && ["mkdir", "touch", "chmod", "chown", "chgrp"].contains(&base))
        {
            targets.extend(plain);
        } else if base == "git" && args.iter().any(|a| a == "clone") {
            let at = args.iter().position(|a| a == "clone").unwrap_or(0);
            let rest: Vec<&String> = args[at + 1..]
                .iter()
                .filter(|a| !a.starts_with('-'))
                .collect();
            if rest.len() >= 2 {
                let last = rest[rest.len() - 1];
                if !REMOTE.is_match(last)? {
                    targets.push(last.clone());
                }
            }
        } else if let Some((shorts, longs)) = output_options(base) {
            targets.extend(option_values(args, shorts, longs));
            let mode: String = match args.first() {
                Some(a) if !a.starts_with("--") => a.trim_start_matches('-').to_string(),
                _ => String::new(),
            };
            if (base == "tar" || base == "bsdtar")
                && mode.chars().any(|c| "cru".contains(c))
                && mode.ends_with('f')
                && args.len() > 1
                && args[1] != "-"
            {
                targets.push(args[1].clone());
            }
        } else {
            targets.extend(in_place_files(words));
        }
    }
    Ok(targets)
}

/// (targets, unread): the files a Bash command writes by the forms above, also inside `$(...)`, backticks and
/// code strings (`bash -c '…'`); `unread` is True when a line cannot be read. With `removes`, the files rm / rmdir /
/// unlink / shred delete and the sources of mv count too.
pub fn bash_write_targets(command: &str, depth: u32, removes: bool) -> R<(Vec<String>, bool)> {
    if depth > 6 {
        return Ok((Vec::new(), true));
    }
    let command = code_heredocs(&LINE_CONT.sub_str(command, "")?)?;
    let (flat, bodies) = split_substitutions(&drop_note_heredocs(&command)?)?;
    let mut targets = Vec::new();
    let mut unread = false;
    for body in bodies {
        let (more, bad) = bash_write_targets(&body, depth + 1, removes)?;
        targets.extend(more);
        unread = unread || bad;
    }
    // the whole command at once, a newline outside quotes being a separator (a quoted message may span lines);
    // line by line only when the whole cannot be read
    let lines: Vec<Option<Vec<String>>> = match line_tokens(&newlines_as_separators(&flat)) {
        Some(whole) => vec![Some(whole)],
        None => flat
            .split('\n')
            .filter(|l| !py::py_strip(l).is_empty())
            .map(line_tokens)
            .collect(),
    };
    for tokens in lines {
        let Some(tokens) = tokens else {
            unread = true;
            continue;
        };
        targets.extend(line_write_targets(&tokens, removes)?);
        for seg in segments(&tokens) {
            let Some(shell) = seg
                .iter()
                .position(|t| CODE_SHELLS.contains(&py::basename(t)))
            else {
                continue;
            };
            for tok in &seg[shell + 1..] {
                if HAS_SPACE.is_match(tok)? {
                    let (more, bad) = bash_write_targets(tok, depth + 1, removes)?;
                    targets.extend(more);
                    unread = unread || bad;
                }
            }
        }
    }
    Ok((targets, unread))
}

py_re!(GUARDED_VAR, r"\$\{\w+:\?[^}]*\}");
py_re!(ANY_VAR, r"\$(?:[A-Za-z_][A-Za-z0-9_]*|[0-9@*?!$-]|\{[^}]*\})");
py_re!(NAMED_VAR, r"\$(?:([A-Za-z_][A-Za-z0-9_]*|[0-9])|\{(\w+)\})");
// private characters: one of these plus a character's code is that character as plain text, or as quoting
const LITERAL: u32 = 0xE000;
const QUOTING: u32 = 0xE100;
// a part of a path whose value is not known
const LOOSE: &str = "\u{E200}";
const SUBST: &str = "__SUBST__";

fn mask(c: char, base: u32) -> char {
    char::from_u32(base + c as u32).unwrap_or(c)
}

/// `c` as plain text that neither splits a line nor starts a variable.
fn literal(c: char) -> char {
    if c == '$' || "'\"\\# \t\r\n".contains(c) || PUNCT.contains(c) { mask(c, LITERAL) } else { c }
}

/// `text` on one line for `line_tokens`, its comments dropped and its quoting masked, so a token keeps how it was
/// quoted and a `$` left in it is a live one; None when a quote does not close.
fn masked_line(text: &str) -> Option<String> {
    let mut out = String::new();
    let mut quote: Option<char> = None;
    let mut prev = ' ';
    let mut chars = text.chars().peekable();
    while let Some(ch) = chars.next() {
        let next = chars.peek().copied();
        match (ch, quote) {
            ('\\', q) if q.is_none() || (q == Some('"') && next.is_some_and(|c| "$`\"\\".contains(c))) => {
                out.push(mask(ch, QUOTING));
                out.extend(chars.next().map(literal));
            }
            ('"' | '\'', None) => {
                quote = Some(ch);
                out.push(mask(ch, QUOTING));
            }
            (_, Some(q)) if ch == q => {
                quote = None;
                out.push(mask(ch, QUOTING));
            }
            ('$', q) if q != Some('\'') && !matches!(next, Some('"' | '\'')) => out.push(ch),
            ('#', None) if prev.is_whitespace() || PUNCT.contains(prev) => {
                while chars.peek().is_some_and(|c| *c != '\n') {
                    chars.next();
                }
            }
            ('$' | '#', _) | (_, Some(_)) => out.push(literal(ch)),
            ('\n', None) => out.push_str(" ; "),
            _ => out.push(ch),
        }
        prev = ch;
    }
    quote.is_none().then_some(out)
}

/// A token of `masked_line` as the shell reads it, or as it was written (`quoting`).
fn unmasked(token: &str, quoting: bool) -> String {
    let plain = |c: char| match c as u32 {
        n @ 0xE000..=0xE07F => char::from_u32(n - LITERAL),
        n @ 0xE100..=0xE17F => char::from_u32(n - QUOTING).filter(|_| quoting),
        _ => Some(c),
    };
    token.chars().filter_map(plain).collect()
}

/// Where the arguments of the `rm` that a simple command runs start, itself or through `xargs` or `find -exec`.
fn rm_args(words: &[String]) -> Option<usize> {
    let at = match py::basename(words.first()?) {
        "rm" => 0,
        "xargs" => {
            let mut i = 1;
            while words.get(i).is_some_and(|w| w.starts_with('-')) {
                i += if ["-n", "-I", "-P", "-L", "-d", "-s", "-a", "-E"].contains(&words[i].as_str()) { 2 } else { 1 };
            }
            i
        }
        "find" => words.iter().position(|w| ["-exec", "-execdir", "-ok", "-okdir"].contains(&w.as_str()))? + 1,
        _ => return None,
    };
    words.get(at).is_some_and(|w| py::basename(w) == "rm").then_some(at + 1)
}

const COMPOUND: &[&str] = &["if", "for", "while", "until", "case", "select", "function", "{"];
const LITERAL_PATH: &str = "the literal absolute path";

/// What to write in place of an `rm` target (a masked token): the same word with each variable guarded, or only the
/// literal path where a guard would change the meaning or not help.
fn rm_rewrite(target: &str) -> R<String> {
    if target.contains(SUBST) {
        return Ok(format!("{LITERAL_PATH} (run the `$(…)` on its own first)"));
    }
    let mut always_set = false;
    let fix = NAMED_VAR.sub(target, |m| {
        let name = [group(m, 1), group(m, 2)].concat();
        always_set |= ["HOME", "PWD"].contains(&name.as_str());
        Ok(format!("${{{name}:?}}"))
    })?;
    if always_set || GUARDED_VAR.sub_str(&fix, "")?.contains('$') {
        return Ok(LITERAL_PATH.into());
    }
    Ok(format!("`{}`, or {LITERAL_PATH}", unmasked(&fix, true)))
}

/// Whether `value` (a masked token) is a literal absolute path other than `/`.
fn is_literal_path(value: &str) -> bool {
    let path = unmasked(value, false);
    path.starts_with('/')
        && !path.trim_matches('/').is_empty()
        && !path.split('/').any(|part| part == "." || part == "..")
        && !value.contains(['$', '*', '?', '[', '{'])
        && !value.contains(SUBST)
}

/// The first `rm` target that a value nobody can read before the command runs could turn into `/` or a top folder,
/// and what to write instead. A bare `"$file"` (empty, it removes nothing) passes, a `$(…)` alone if not recursive, and
/// a variable set once to a literal absolute path before it, outside and ahead of any loop, branch, group or function.
pub fn unguarded_rm(command: &str, depth: u32) -> R<Option<(String, String)>> {
    if depth > 6 || !command.contains("rm") {
        return Ok(None);
    }
    let mut scripts = Vec::new();
    let whole = command;
    let command = ANY_HEREDOC.sub(whole, |m| {
        let (first, body) = group(m, 0).split_once('\n').unwrap_or_default();
        let start = m.get(0).map_or(0, |x| x.start());
        if CODE_SHELLS.contains(&command_word(line_head(whole, start))?.as_str()) {
            scripts.push(body.to_string());
        }
        Ok(first.to_string())
    })?;
    let (flat, bodies) = split_substitutions(&LINE_CONT.sub_str(&command, "")?)?;
    for script in scripts.iter().chain(&bodies) {
        if let Some(found) = unguarded_rm(script, depth + 1)? {
            return Ok(Some(found));
        }
    }
    let tokens = masked_line(&flat.replace(" __SUBST__ ", SUBST)).and_then(|line| line_tokens(&line));
    let tokens = tokens.unwrap_or_default();
    let plain: Vec<String> = tokens.iter().map(|t| unmasked(t, false)).collect();
    // each value with whether it holds only up to the end of its `&&` chain
    let mut known = std::collections::HashMap::<String, (String, bool)>::new();
    let mut compound = false;
    let segs = joined_segments(&tokens);
    for (i, (joint, seg)) in segs.iter().enumerate() {
        let ends = |joint: &str| joint.chars().all(|c| c == ';');
        let chains = |joint: &str| joint.trim_end_matches(';') == "&&";
        if !chains(joint) && !joint.contains(['<', '>']) {
            known.retain(|_, (_, chained)| !*chained);
        }
        compound |= joint.contains('(') || COMPOUND.contains(&seg[0].as_str());
        let at = command_at(seg)?.max(0) as usize;
        let words: Vec<String> = seg[at..].iter().map(|w| unmasked(w, false)).collect();
        let base = words.first().map_or("", |w| py::basename(w));
        if seg[0] == "export" || (base.is_empty() && seg[0].contains('=')) {
            let after = segs.get(i + 1).map_or(";", |(joint, _)| joint.as_str());
            let sure = ends(joint) && after.starts_with(';');
            let made = sure || ((ends(joint) || chains(joint)) && chains(after));
            for (name, value) in seg.iter().filter_map(|w| w.split_once('=')) {
                let sets = |t: &&String| {
                    let rest = t.strip_prefix("-v").unwrap_or(t).strip_prefix(name);
                    rest.is_some_and(|rest| rest.is_empty() || rest.starts_with(['=', '+', '[']))
                };
                if made && !compound && is_literal_path(value) && plain.iter().filter(sets).count() == 1 {
                    known.insert(name.to_string(), (value.to_string(), !sure));
                }
            }
            continue;
        }
        if ["eval", "source", "."].contains(&base) {
            known.clear();
        }
        if base == "trap" || CODE_SHELLS.contains(&base) {
            let args = &seg[at + 1..];
            let code = match base {
                "eval" => vec![args.join(" ")],
                "trap" => args.iter().find(|a| !a.starts_with('-')).cloned().into_iter().collect(),
                _ => option_values(args, "c", &["--command"]),
            };
            for text in code {
                if let Some((target, fix)) = unguarded_rm(&unmasked(&text, false), depth + 1)? {
                    // escaped code reads differently where it stands, so a fixed word would not fit there
                    let escaped = text.contains(mask('\\', QUOTING));
                    return Ok(Some((target, if escaped { LITERAL_PATH.into() } else { fix })));
                }
            }
        }
        let Some(first) = rm_args(&words) else { continue };
        let recursive = words[first..]
            .iter()
            .any(|w| w == "--recursive" || (w.starts_with('-') && !w.starts_with("--") && w.contains(['r', 'R'])));
        for target in &seg[at + first..] {
            let shape = NAMED_VAR.sub(&GUARDED_VAR.sub_str(target, "x")?, |m| {
                Ok(known.get(&[group(m, 1), group(m, 2)].concat()).map_or(LOOSE.into(), |(value, _)| value.clone()))
            })?;
            let shape = unmasked(&ANY_VAR.sub_str(&shape, LOOSE)?.replace(SUBST, LOOSE), false);
            let shape = shape.strip_prefix('~').filter(|rest| rest.starts_with('/')).unwrap_or(&shape);
            let top = shape.split('/').find(|part| !part.is_empty()).unwrap_or("");
            let emptied = shape.replace(LOOSE, "");
            let parts = emptied.split('/').filter(|part| !part.is_empty()).count();
            if (shape.starts_with(LOOSE) && shape.contains('/'))
                || (shape.starts_with('/') && top.contains(LOOSE) && parts <= 1)
                || (recursive && unmasked(target, false).starts_with(SUBST))
            {
                return Ok(Some((unmasked(target, true).replace(SUBST, "$(…)"), rm_rewrite(target)?)));
            }
        }
    }
    Ok(None)
}

/// The write targets of a Bash command, each with the `cd` arguments in force where it is written (each one relative
/// to those before it); a subshell's `cd` ends with it. An interpreter (python, node, perl) adds an empty target: the
/// folder its script runs in.
pub fn placed_write_targets(
    command: &str,
    folders: &[String],
    depth: u32,
) -> R<Vec<(Vec<String>, String)>> {
    let mut out = Vec::new();
    if depth > 6 {
        return Ok(out);
    }
    let command = code_heredocs(&LINE_CONT.sub_str(command, "")?)?;
    let (flat, bodies) = split_substitutions(&drop_note_heredocs(&command)?)?;
    for body in bodies {
        out.extend(placed_write_targets(&body, folders, depth + 1)?);
    }
    let tokens = match line_tokens(&newlines_as_separators(&flat)) {
        Some(whole) => whole,
        None => flat
            .split('\n')
            .filter_map(line_tokens)
            .flat_map(|mut line| {
                line.push(";".into());
                line
            })
            .collect(),
    };
    let mut here = folders.to_vec();
    let mut before = here.clone();
    let (mut outer, mut pushed) = (Vec::new(), Vec::new());
    let mut part: Vec<String> = Vec::new();
    let end = [";".to_string()];
    for tok in tokens.iter().chain(end.iter()) {
        if !is_punct(tok) || (tok.contains(['<', '>']) && !tok.contains(['(', ')'])) {
            part.push(tok.clone());
            continue;
        }
        for target in line_write_targets(&part, false)? {
            out.push((here.clone(), target));
        }
        for seg in segments(&part) {
            if let Some(shell) = seg.iter().position(|t| CODE_SHELLS.contains(&py::basename(t))) {
                for code in &seg[shell + 1..] {
                    if HAS_SPACE.is_match(code)? {
                        out.extend(placed_write_targets(code, &here, depth + 1)?);
                    }
                }
            }
            let at = command_at(&seg)?;
            let words = seg.get(at.max(0) as usize..).unwrap_or_default();
            let program = match words.first() {
                Some(word) if at >= 0 => word.as_str(),
                _ => continue,
            };
            if ["python", "node", "perl"]
                .iter()
                .any(|p| py::basename(program).starts_with(p))
            {
                out.push((here.clone(), String::new()));
            } else if program == "popd" {
                before = here.clone();
                here = pushed.pop().unwrap_or(here);
            } else if program == "cd" || program == "pushd" {
                if program == "pushd" {
                    pushed.push(here.clone());
                }
                let to = words[1..].iter().find(|a| *a == "-" || !a.starts_with('-'));
                let left = here.clone();
                match to.map(String::as_str) {
                    Some("-") => here = before,
                    Some(dir) => here.push(dir.to_string()),
                    None => here.push("~".into()),
                }
                before = left;
            }
        }
        part.clear();
        for c in tok.chars() {
            if c == '(' {
                outer.push(here.clone());
            } else if c == ')' {
                here = outer.pop().unwrap_or(here);
            }
        }
    }
    Ok(out)
}

// ---------------------------------------------------------------------------------------------------------------
// inline scripts

py_re!(
    NODE_EVAL,
    r"\bnode\s+(-[A-Za-z-]+\s+)*(-e\b|--eval\b|-p\b|--print\b|-\s*<<|<<)"
);
py_re!(
    NODE_WRITES,
    r"\b(writeFileSync|writeFile|appendFileSync|appendFile)\s*\("
);
py_re!(PY_INLINE, r"\bpython3?(?:\.\d+)?\s+(-[A-Za-z]+\s+)*(-\s*<<|-c\b)");
py_re!(
    PY_OPEN_WRITE,
    r#"(?<![\w.])open\(\s*(?P<path>[^,()]+(?:\([^()]*\))?[^,()]*?)\s*,\s*(?:mode\s*=\s*)?[rbf]?['"](?P<mode>[rwaxbt+]+)['"]"#
);
py_re!(
    PY_METHOD_WRITE,
    r"((?:pathlib\.)?Path\([^()]*\)|[A-Za-z_][\w.]*)\.(?:write_text|write_bytes)\("
);
py_re!(
    PY_METHOD_OPEN,
    r#"((?:pathlib\.)?Path\([^()]*\)|[A-Za-z_][\w.]*)\.open\(\s*(?:mode\s*=\s*)?['"](?P<mode>[rwaxbt+]+)['"]"#
);
py_re!(PY_ANY_METHOD_WRITE, r"\.(write_text|write_bytes)\(");
py_re!(
    SCRATCH_PATH,
    r#"\.ai-dev-team/|\.ai-dev-team['"]|TEAM_WS|TEAM_STATE|['"/]tmp/|^['"]?/tmp/"#
);
py_re!(
    SED_FANOUT,
    concat!(
        r"\bxargs\b[^|;&\n]*\bsed\s[^|;&\n]*(-[A-Za-z]*i|--in-place)",
        r"|-exec(dir)?\s+sed\s[^;\n]*(-[A-Za-z]*i|--in-place)",
        r"|\bfor\s+\w+\s+in\b[^\n]*?;?\s*do\b[^\n]*?\bsed\s[^|;&\n]*(-[A-Za-z]*i|--in-place)"
    ),
    "S"
);
py_re!(IDENT, r"[A-Za-z_]\w*");
py_re!(SED_WORD, r"\bsed\b");
py_re!(SIMPLE_SUBST, r"\$\([^()]*\)|`[^`]*`");
py_re!(GLOB_CHARS, r"[*?\[]");

fn writes_mode(mode: &str) -> bool {
    mode.chars().any(|c| "wax+".contains(c))
}

/// The text of a written path: the expression, plus the right side of a simple `name = ...` assignment.
fn resolve(expr: &str, script: &str) -> R<String> {
    let expr = py::py_strip(expr);
    if IDENT.fullmatch(expr)? {
        let re = pyre::dynamic(
            &format!(r"(?m)(?:^|[;\s]){}\s*=\s*([^\n;]+)", pyre::escape(expr)),
            "",
        )?;
        let found = re.captures(script).map_err(|_| Fail)?;
        return Ok(found.map(|c| group(&c, 1).to_string()).unwrap_or_default());
    }
    Ok(expr.to_string())
}

/// A python heredoc or `python3 -c` that writes a file outside the team and scratch folders.
pub fn py_write_denied(command: &str) -> R<bool> {
    if !PY_INLINE.is_match(command)? {
        return Ok(false);
    }
    let mut targets: Vec<String> = Vec::new();
    for m in PY_OPEN_WRITE.finditer(command)? {
        if writes_mode(m.name("mode").map(|x| x.as_str()).unwrap_or("")) {
            targets.push(m.name("path").map(|x| x.as_str()).unwrap_or("").to_string());
        }
    }
    for m in PY_METHOD_OPEN.finditer(command)? {
        if writes_mode(m.name("mode").map(|x| x.as_str()).unwrap_or("")) {
            targets.push(group(&m, 1).to_string());
        }
    }
    let receivers: Vec<String> = PY_METHOD_WRITE
        .finditer(command)?
        .iter()
        .map(|m| group(m, 1).to_string())
        .collect();
    if receivers.len() < PY_ANY_METHOD_WRITE.count(command)? {
        return Ok(true);
    }
    targets.extend(receivers);
    for t in targets {
        if !SCRATCH_PATH.is_match(&resolve(&t, command)?)? {
            return Ok(true);
        }
    }
    Ok(false)
}

/// `sed -i` over two or more files, a glob, a command substitution, xargs, find -exec or a loop.
pub fn sed_fanout_denied(command: &str) -> R<bool> {
    if SED_FANOUT.is_match(command)? {
        return Ok(true);
    }
    for line in command.split('\n') {
        if !SED_WORD.is_match(line)? {
            continue;
        }
        let line = SIMPLE_SUBST.sub_str(line, " __SUBST__ ")?;
        let Some(tokens) = line_tokens(&line) else {
            continue;
        };
        for seg in segments(&tokens) {
            if py::basename(&seg[0]) != "sed" {
                continue;
            }
            if let Some(files) = sed_files(&seg[1..]) {
                if files.len() >= 2 {
                    return Ok(true);
                }
                for f in &files {
                    if f.contains("__SUBST__") || GLOB_CHARS.is_match(f)? {
                        return Ok(true);
                    }
                }
            }
        }
    }
    Ok(false)
}
