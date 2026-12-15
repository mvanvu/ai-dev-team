//! `compact-board <board> <log> <keep>` (COST-22): notes of finished work and superseded notes move from the board's
//! `## Notes` section to the log file, in order, and the board keeps one `- log:` line pointing there.

use super::{arg, py};
use fancy_regex::Regex;
use std::collections::{BTreeSet, HashMap};
use std::io::Write;

fn re(pattern: &str) -> Regex {
    Regex::new(pattern).expect("board pattern")
}

fn matches(re: &Regex, text: &str) -> bool {
    re.is_match(text).unwrap_or(false)
}

fn strip_marks(s: &str) -> &str {
    s.trim_matches(|c| c == '*' || c == '`' || c == ' ')
}

/// The IDs of table rows above the notes whose Status is not finished, and whether any table has ID and Status.
fn open_rows(lines: &[&str]) -> (BTreeSet<String>, bool) {
    let mut header: Option<Vec<String>> = None;
    let mut open = BTreeSet::new();
    let mut has_status = false;
    for l in lines {
        if !l.trim_start().starts_with('|') {
            header = None;
            continue;
        }
        let row = l.replace("\\|", "\0");
        let cells: Vec<String> = row
            .trim()
            .trim_matches('|')
            .split('|')
            .map(|c| c.trim().to_string())
            .collect();
        let Some(head) = &header else {
            has_status |= cells.iter().any(|c| c == "ID") && cells.iter().any(|c| c == "Status");
            header = Some(cells);
            continue;
        };
        if cells[0].chars().all(|c| "-: ".contains(c)) || !head.iter().any(|c| c == "ID") {
            continue;
        }
        let row_id = strip_marks(&cells[0]);
        let done = head.iter().position(|c| c == "Status").is_some_and(|at| {
            cells.len() == head.len() && {
                let status = strip_marks(&cells[at]).to_lowercase();
                ["done", "cancel", "dropped", "merged"]
                    .iter()
                    .any(|w| status.starts_with(w))
            }
        });
        if !row_id.is_empty() && !done {
            open.insert(row_id.to_string());
        }
    }
    (open, has_status)
}

#[derive(PartialEq)]
enum Kind {
    Pinned,
    Timed,
    Note,
}

pub fn compact_board(args: &[String]) -> i32 {
    let usage = "compact-board <board> <log> <keep>";
    let (board, log, keep) = match (
        arg(args, 0, usage),
        arg(args, 1, usage),
        arg(args, 2, usage),
    ) {
        (Ok(b), Ok(l), Ok(k)) => (b, l, k),
        (Err(c), _, _) | (_, Err(c), _) | (_, _, Err(c)) => return c,
    };
    let Ok(keep) = keep.parse::<usize>() else {
        eprintln!("usage: ai-dev-team-tool snippet {usage}");
        return 64;
    };
    let text = match std::fs::read(board)
        .map_err(|e| py::oserror(&e, board))
        .and_then(|b| String::from_utf8(b).map_err(|_| format!("{board}: not UTF-8 text")))
    {
        Ok(t) => t,
        Err(e) => {
            eprintln!("compact-board: {e}");
            return 1;
        }
    };
    let lines: Vec<&str> = text.split('\n').collect();
    let Some(notes) = lines.iter().position(|l| l.trim() == "## Notes") else {
        println!("COST-22 compact-board: no `## Notes` section; nothing moved");
        return 0;
    };
    let end = (notes + 1..lines.len())
        .find(|&i| lines[i].starts_with("## "))
        .unwrap_or(lines.len());
    let (open_ids, has_status) = open_rows(&lines[..notes]);

    let timed_re = re(r"^- ([01]\d|2[0-3]):[0-5]\d\b");
    let pointer_re = re(r"^- log: (\d+) earlier notes in 02_tasks-log\.md");
    let keyed_re = re(
        r"^- (?:\d\d:\d\d )?(?:(resume add|eta|presence|hand-off|resume|running)(?: add)?:|(TEAM_BIN)=)",
    );
    let pinned_re =
        re(r"(?i)^- (?:\d\d:\d\d )?(phase0:|Needs your decision|waiting on user|held for user)");
    const LATEST: [&str; 6] = [
        "eta", "presence", "hand-off", "resume", "running", "TEAM_BIN",
    ];

    let mut blocks: Vec<(Kind, Option<String>, &[&str])> = Vec::new();
    let mut i = notes + 1;
    while i < end {
        let mut j = i + 1;
        while j < end
            && (lines[j].starts_with(' ') || lines[j].starts_with('\t'))
            && !lines[j].trim().is_empty()
        {
            j += 1;
        }
        let head = lines[i];
        let body = &lines[i..j];
        let keyed = keyed_re.captures(head).ok().flatten();
        if matches(&pointer_re, head) {
            // the old pointer is dropped here; a new one with the running count is inserted when notes move
        } else if matches(&pinned_re, head) {
            blocks.push((Kind::Pinned, None, body));
        } else if let Some(c) = keyed {
            let key = c
                .get(1)
                .or_else(|| c.get(2))
                .map(|m| m.as_str().to_string());
            blocks.push((Kind::Note, key, body));
        } else if matches(&timed_re, head) {
            blocks.push((Kind::Timed, None, body));
        } else {
            blocks.push((Kind::Note, None, body));
        }
        i = j;
    }

    let mut ids: Vec<&String> = open_ids.iter().collect();
    ids.sort_by_key(|s| std::cmp::Reverse(s.len()));
    let names_open = (!ids.is_empty()).then(|| {
        let alt: Vec<String> = ids
            .iter()
            .map(|s| fancy_regex::escape(s).into_owned())
            .collect();
        re(&format!(r"(?<![\w-])({})(?![\w-])", alt.join("|")))
    });
    let names = |body: &[&str]| {
        names_open
            .as_ref()
            .is_some_and(|r| matches(r, &body.join("\n")))
    };
    let timed: Vec<usize> = blocks
        .iter()
        .enumerate()
        .filter(|(_, b)| b.0 == Kind::Timed)
        .map(|(n, _)| n)
        .collect();
    let recent: BTreeSet<usize> = timed[timed.len().saturating_sub(keep)..]
        .iter()
        .copied()
        .collect();
    let mut last: HashMap<&str, usize> = HashMap::new();
    for (n, b) in blocks.iter().enumerate() {
        if let Some(k) = b.1.as_deref().filter(|k| LATEST.contains(k)) {
            last.insert(k, n);
        }
    }

    let mut moved = Vec::new();
    for (n, (kind, key, body)) in blocks.iter().enumerate() {
        let go = if *kind == Kind::Timed {
            // without a readable Status column nothing tells finished work apart, so timeline entries stay
            has_status && !recent.contains(&n) && !names(body)
        } else if key.as_deref() == Some("resume add") {
            last.get("resume").is_some_and(|&r| n < r)
        } else {
            key.as_deref()
                .and_then(|k| last.get(k))
                .is_some_and(|&l| n != l && !(key.as_deref() == Some("running") && names(body)))
        };
        if go {
            moved.push(n);
        }
    }
    if moved.is_empty() {
        println!(
            "COST-22 compact-board: {} notes, none to move",
            blocks.len()
        );
        return 0;
    }

    let mut before = 0u64;
    for l in &lines[notes + 1..end] {
        if let Ok(Some(c)) = pointer_re.captures(l) {
            before = c.get(1).and_then(|m| m.as_str().parse().ok()).unwrap_or(0);
        }
    }
    let appended = std::fs::OpenOptions::new().create(true).append(true).open(log).and_then(|mut fh| {
        if fh.metadata()?.len() == 0 {
            fh.write_all("# Task board log — notes moved off the board (rule-checks.sh compact-board)\n\n".as_bytes())?;
        }
        for &n in &moved {
            fh.write_all(format!("{}\n", blocks[n].2.join("\n")).as_bytes())?;
        }
        Ok(())
    });
    if let Err(e) = appended {
        eprintln!("compact-board: {}", py::oserror(&e, log));
        return 1;
    }

    let mut body: Vec<&str> = Vec::new();
    for (n, b) in blocks.iter().enumerate() {
        if !moved.contains(&n) {
            body.extend_from_slice(b.2);
        }
    }
    let pointer = format!(
        "- log: {} earlier notes in 02_tasks-log.md (finished work, superseded resume and eta notes; read it only \
         for the ETA basis or a question about past work)",
        before + moved.len() as u64
    );
    let first = body
        .iter()
        .position(|l| matches(&timed_re, l))
        .unwrap_or(body.len());
    body.insert(first, &pointer);
    let mut out: Vec<&str> = lines[..=notes].to_vec();
    out.extend(body);
    out.extend_from_slice(&lines[end..]);
    let new = out.join("\n");
    let tmp = format!("{board}.tmp");
    if let Err(e) = std::fs::write(&tmp, &new).and_then(|()| std::fs::rename(&tmp, board)) {
        eprintln!("compact-board: {}", py::oserror(&e, board));
        return 1;
    }
    println!(
        "COST-22 compact-board: moved {} of {} notes to 02_tasks-log.md; board {} KB -> {} KB",
        moved.len(),
        blocks.len(),
        text.len() / 1024,
        new.len() / 1024
    );
    0
}
