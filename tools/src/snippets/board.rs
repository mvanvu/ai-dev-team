//! `compact-board <board> <log> <keep>` (COST-22): notes of finished work and superseded notes move from the board's
//! `## Notes` section to the log file, in order, and the board keeps one `- log:` line pointing there.

use super::{arg, close::belongs, py, swap};
use crate::guard::py::{getmtime, localtime, now, read_text_ignore};
use fancy_regex::Regex;
use std::collections::{BTreeSet, HashMap};
use std::io::{Read, Write};
use std::path::Path;
use std::sync::LazyLock;

fn re(pattern: &str) -> Regex {
    Regex::new(pattern).expect("board pattern")
}

fn matches(re: &Regex, text: &str) -> bool {
    re.is_match(text).unwrap_or(false)
}

fn strip_marks(s: &str) -> &str {
    s.trim_matches(|c| c == '*' || c == '`' || c == ' ')
}

/// (finished, unfinished) task rows of a board, wherever they stand on it.
pub fn row_counts(text: &str) -> (usize, usize) {
    let (finished, open, doubts) = row_states(text);
    (finished, open + doubts.len())
}

/// The finished rows and the plainly open ones of a board, and each row that is neither, as `<ID> (<why>)`.
pub fn row_states(text: &str) -> (usize, usize, Vec<String>) {
    let lines: Vec<&str> = text.lines().collect();
    let Rows { rows, split, .. } = board_rows(&lines);
    let rows: Vec<Row> = rows.into_iter().filter(|r| r.status.is_some()).collect();
    let mut doubts: Vec<String> = rows.iter().filter_map(|r| Some(format!("{} ({})", r.id, r.doubt()?))).collect();
    let finished = rows.iter().filter(|r| r.finished()).count();
    let open = rows.len() - finished - doubts.len();
    doubts.extend(split.iter().map(|(id, why)| format!("{id} ({why})")));
    (finished, open, doubts)
}

/// What to do with a row `Row::doubt` names.
pub const DOUBT_FIX: &str = "set the Status cell of each to `done`, `cancelled`, `dropped` or `merged` when the task is \
    over (a commit may follow, `done (3ba68cbe)`), else to one that opens with `todo`, `in progress`, `review`, `fix`, \
    `blocked`, `waiting` or `held`; in a row whose cells do not fit, write a `|` inside a cell as `\\|`";

/// A second board file of a workspace, by its name.
pub fn is_second_board(name: &str) -> bool {
    name.starts_with("02_tasks") && name.ends_with(".md") && !["02_tasks.md", "02_tasks-log.md"].contains(&name)
}

/// Whether the board holds a note `in use: <session, HH:MM>` of the last 30 minutes.
pub fn in_use(board: &str) -> bool {
    let changed = getmtime(board).unwrap_or(0.0);
    let clock = localtime(now());
    let (note, time) = (re(r"(?i)^[ \t]*[-*]?[ \t]*(?:\d\d:\d\d )?in use:"), re(r"\b([01]\d|2[0-3]):([0-5]\d)\b"));
    let recent = |line: &str| {
        time.captures_iter(line).flatten().any(|c| {
            let part = |i: usize| c.get(i).and_then(|m| m.as_str().parse::<i32>().ok()).unwrap_or(0);
            // a time up to 2 minutes ahead is another clock, not yesterday's
            (clock.hour * 60 + clock.min - part(1) * 60 - part(2) + 2).rem_euclid(1440) <= 32
        })
    };
    let text = read_text_ignore(board).unwrap_or_default();
    now() - changed < 1920.0 && text.lines().any(|l| matches(&note, l) && recent(l))
}

/// A row of a table that has an ID column.
pub(super) struct Row {
    pub id: String,
    pub task: String,
    /// The row's line, where the ID stands in it, and its table header's line.
    pub line: usize,
    pub id_at: usize,
    pub header: usize,
    /// Lower case, empty when the row's cells do not fit the header; None when the table has no Status column.
    pub status: Option<String>,
    pub fits: bool,
}

fn over(word: &str) -> bool {
    ["done", "dropped", "merged"].contains(&word) || word.starts_with("cancel")
}

/// The first word of a status that says the task is open.
const OPEN: [&str; 14] =
    ["todo", "in", "review", "reviewed", "fix", "blocked", "waiting", "held", "pending", "qc", "open", "wip", "doing", "ready"];

fn words(status: &str) -> impl Iterator<Item = &str> {
    status.split(|c: char| !c.is_alphabetic()).filter(|w| !w.is_empty())
}

/// The commits a finished row names in brackets, a branch name before each at most: `3ba68cbe`, `master 3ba68cbe`. Any
/// other word there may say the work is not over (`unpushed`), so only a main branch or a name with `/` is one.
fn names_commit(bracket: &str) -> bool {
    let hash = |w: &str| (7..=40).contains(&w.len()) && w.bytes().all(|b| b.is_ascii_hexdigit());
    bracket.split(',').all(|part| match part.split_whitespace().collect::<Vec<_>>()[..] {
        [commit] => hash(commit),
        [branch, commit] => hash(commit) && (["master", "main", "develop", "trunk"].contains(&branch) || branch.contains('/')),
        _ => false,
    })
}

/// The status says nothing but that the task is over, a commit in brackets aside: `done (push held)` and
/// `merged unfinished` are open.
fn finished(status: &str) -> bool {
    let said = match status.strip_suffix(')').and_then(|s| s.rsplit_once('(')) {
        Some((said, bracket)) if names_commit(bracket) => said,
        _ => status,
    };
    words(said).next().is_some() && words(said).all(over)
}

impl Row {
    pub fn finished(&self) -> bool {
        finished(self.status.as_deref().unwrap_or(""))
    }
    /// Why the row counts as open though it may be over: its cells do not fit, or its status opens like a finished one
    /// and says more, or opens with no word of an open one, or holds no word.
    pub fn doubt(&self) -> Option<String> {
        let status = self.status.as_deref()?;
        if !self.fits {
            return Some("its cells do not fit the table header".into());
        }
        match words(status).next() {
            None if status.is_empty() => Some("its Status cell is empty".into()),
            None => Some(format!("its status `{status}` holds no word")),
            Some(first) if over(first) && !self.finished() => {
                Some(format!("its status `{status}` says more than that the task is over"))
            }
            Some(first) if !over(first) && !OPEN.contains(&first) => {
                Some(format!("its status `{status}` does not say whether the task is over"))
            }
            _ => None,
        }
    }
}

/// What the tables of a board hold: the rows of those with an ID column, whether one has both ID and Status, and the
/// lines that may be tasks no row stands for, each with why.
pub(super) struct Rows {
    pub rows: Vec<Row>,
    pub has_status: bool,
    pub unread: Vec<(usize, String)>,
    /// The unread rows that are finished under one table and open under another, each with its ID and why.
    pub split: Vec<(String, String)>,
    /// The lines that may be tasks and are too uncertain to be unread.
    pub maybe: Vec<usize>,
}

/// The cells of a table line, each with where it begins; `piped` says the line opens with `|`.
fn cells(line: &str, piped: bool) -> Vec<(usize, &str)> {
    let mut at = 0;
    let mut cells: Vec<(usize, &str)> = Vec::new();
    for part in line.split('|') {
        cells.push((at, part));
        at += part.len() + 1;
    }
    if piped {
        cells.remove(0);
    }
    if cells.last().is_some_and(|(_, c)| c.trim().is_empty()) {
        cells.pop();
    }
    cells
}

/// The task ID a cell of an ID column holds and where it begins: marks, a link around it and a remark in brackets
/// after it aside. None for a cell that holds anything else, as two IDs do.
fn task_id(cell: &str) -> Option<(usize, &str)> {
    let at = cell.find(|c: char| !"*`~[ \t".contains(c))?;
    let rest = &cell[at..];
    let id = &rest[..rest.find(|c: char| !(c.is_ascii_alphanumeric() || "_.-".contains(c))).unwrap_or(rest.len())];
    let after = rest[id.len()..].trim_start_matches(['*', '`', '~']);
    let plain = after.trim().is_empty() || after.starts_with("](") || after.trim_start().starts_with('(');
    (plain && id.starts_with(|c: char| c.is_ascii_alphanumeric())).then_some((at, id))
}

fn checklist_item(line: &str) -> bool {
    let item = line.trim_start().strip_prefix(['-', '*', '+']).and_then(|rest| rest.strip_prefix(' '));
    item.is_some_and(|rest| ["[ ]", "[x]", "[X]"].iter().any(|b| rest.starts_with(b)))
}

/// The lines of the `## Notes` section, where a table line is a task row only when it fits a table of tasks.
fn notes_of(lines: &[&str]) -> std::ops::Range<usize> {
    let Some(notes) = lines.iter().position(|l| l.trim() == "## Notes") else { return 0..0 };
    notes + 1..(notes + 1..lines.len()).find(|&i| lines[i].starts_with("## ")).unwrap_or(lines.len())
}

fn table_line(line: &str) -> bool {
    line.trim_start().starts_with('|')
}

fn ruler(cells: &[(usize, &str)]) -> bool {
    cells.iter().all(|(_, c)| c.chars().all(|c| "-: ".contains(c)))
}

/// A cell that reads as the status of a task.
fn says_status(cell: &str) -> bool {
    let cell = strip_marks(cell).to_lowercase();
    let first = words(&cell).next().unwrap_or("");
    over(first) || (OPEN.contains(&first) && (first != "in" || cell.starts_with("in progress") || cell.starts_with("in review")))
}

/// How the heading of a section begins that a close put on the board for the rows of another one.
pub(super) const CARRIED: &str = "## Carried over from ";

/// Whether each line stands in such a section.
fn carried(lines: &[&str]) -> Vec<bool> {
    let mut inside = false;
    let mut at = |l: &&str| {
        if l.starts_with("## ") {
            inside = l.starts_with(CARRIED);
        }
        inside
    };
    lines.iter().map(|l| at(l)).collect()
}

fn names_of(cells: &[(usize, &str)]) -> Vec<String> {
    cells.iter().map(|(_, c)| strip_marks(c).to_lowercase()).collect()
}

/// Whether a line that is no row may be a task all the same: it opens with an ID, and a cell after that reads as a
/// status or stands empty where a table of `heads` has its Status. In a table of its own (`own`) a cell counts only
/// when it says an open status and nothing else, so that a pasted list of findings passes.
fn reads_as_task(line: &str, own: bool, heads: &[&Vec<String>]) -> bool {
    let masked = line.replace("\\|", "\0\0");
    let piped = table_line(&masked);
    let text = masked.trim_start_matches(|c: char| ">-+ \t".contains(c));
    let text = text.strip_prefix("* ").unwrap_or(text);
    let cells: Vec<&str> = cells(text, table_line(text)).into_iter().map(|(_, c)| c).skip_while(|c| c.trim().is_empty()).collect();
    if masked.matches('|').count() < 2 || cells.len() < 2 {
        return false;
    }
    let id = cells[0].trim_start_matches(|c: char| "*`~[( \t".contains(c));
    let id = &id[..id.find(|c: char| !(c.is_ascii_alphanumeric() || "_.-".contains(c))).unwrap_or(id.len())];
    let after = cells[0].split_once(id).map_or("", |(_, after)| after);
    let time = after.starts_with(':') && after[1..].starts_with(|c: char| c.is_ascii_digit());
    if !id.starts_with(|c: char| c.is_ascii_alphanumeric()) || time {
        return false;
    }
    let rest = &cells[1..];
    let digit = id.bytes().any(|b| b.is_ascii_digit());
    let capitals = id.len() > 1 && id.bytes().any(|b| b.is_ascii_uppercase()) && !id.contains(|c: char| c.is_ascii_lowercase());
    if own {
        return (digit || capitals) && only_open(rest);
    }
    let says = rest.iter().any(|c| says_status(c));
    let alone = task_id(cells[0]).is_some();
    if (digit && (says || (alone && piped))) || (capitals && says) {
        return true;
    }
    let split = || rest.iter().any(|c| c.contains('→') || c.contains("->"));
    let unsaid = || {
        heads.iter().any(|head| {
            let left = head.iter().position(|c| c == "status").unwrap_or(0);
            let right = (cells.len() + left).checked_sub(head.len()).unwrap_or(0);
            [left, right].iter().any(|&at| at > 0 && cells.get(at).is_some_and(|c| c.trim().is_empty()))
        })
    };
    let capitals = capitals && id.contains(['-', '_']);
    alone && (piped || id.bytes().any(|b| b.is_ascii_alphabetic()) && digit) && (says || split() || unsaid() || capitals)
}

/// How a line that is no row reads: a task for sure, which refuses the close, or perhaps one, which the close prints.
#[derive(Clone, Copy, PartialEq)]
enum Reading {
    Task,
    Maybe,
    Text,
}

/// A line that is no row: `own` when a table of its own holds it, `hidden` inside an HTML comment.
struct Loose {
    line: usize,
    own: bool,
    hidden: bool,
}

/// Whatever its marks, a line is a task when it opens with an ID of no row and says an open status and nothing else in
/// a cell after that, or stands behind an empty checkbox; with any of that missing it may be one.
fn reading(line: &str, at: &Loose, heads: &[&Vec<String>], ids: &[&str], names_row: &dyn Fn(&str) -> bool) -> Reading {
    let text = line.replace("\\|", "\0\0").replace("||", "\0\0").replace('｜', "|");
    let unmarked = |text: &str| text.trim_start_matches(|c: char| !c.is_alphanumeric()).to_string();
    let item = text.trim_start_matches(|c: char| "> \t".contains(c));
    let boxed = checklist_item(item) && item[1..].trim_start().starts_with("[ ]");
    if checklist_item(item) && !boxed {
        return Reading::Text;
    }
    let bare = unmarked(&text);
    let clock = bare.get(..5).filter(|c| c.bytes().enumerate().all(|(i, b)| if i == 2 { b == b':' } else { b.is_ascii_digit() }));
    let bare = clock.map_or(bare.clone(), |c| unmarked(&bare[c.len()..]));
    let id = bare.split(|c: char| !(c.is_ascii_alphanumeric() || "_.-".contains(c))).next().unwrap_or("").trim_end_matches(['.', '-']);
    let (pipes, own_row) = (text.matches('|').count(), ids.contains(&id));
    let has = |test: fn(&u8) -> bool| id.as_bytes().iter().any(test);
    let digit = has(u8::is_ascii_digit);
    let capitals = id.len() > 1 && has(u8::is_ascii_uppercase) && !has(u8::is_ascii_lowercase);
    let letters = |id: &str| id.split(|c: char| c.is_ascii_digit()).next().unwrap_or("").to_string();
    let kin = digit && !letters(id).is_empty() && ids.iter().any(|known| letters(known) == letters(id));
    let cells: Vec<&str> = bare.split('|').skip(1).collect();
    let open = |c: &&str| {
        let cell = strip_marks(c).to_lowercase();
        says_status(&cell) && !words(&cell).next().is_some_and(over)
    };
    let fit = if at.own { None } else { fits_open(&text, heads) };
    let as_row = || !at.own && reads_as_task(&format!("| {bare}"), false, heads);
    let read = if reads_as_task(line, at.own, heads) {
        match at.own {
            true if own_row => Reading::Text,
            true if names_row(line) => Reading::Maybe,
            _ => Reading::Task,
        }
    } else if at.own {
        if cells.iter().any(open) && !own_row { Reading::Maybe } else { Reading::Text }
    } else if !own_row && clock.is_none() && (fit == Some(true) || (boxed && kin) || (only_open(&cells) && (digit || capitals) && (pipes > 1 || has(u8::is_ascii_alphabetic)))) {
        Reading::Task
    } else if boxed || fit.is_some() || cells.iter().any(open) || (pipes > 1 && as_row()) || (pipes > 0 && kin && !own_row && !over_in(&cells)) {
        Reading::Maybe
    } else if pipes == 0 && says_open(line, ids) {
        Reading::Maybe
    } else {
        Reading::Text
    };
    if at.hidden && read == Reading::Task { Reading::Maybe } else { read }
}

/// Whether a line without a `|` may be an open task: it opens with a box that is not ticked, or with a number or the ID
/// of no row and has an open status alone between two marks or at its end. A timeline entry has it at its end only.
fn says_open(line: &str, ids: &[&str]) -> bool {
    static OPENS: LazyLock<[Regex; 4]> = LazyLock::new(|| {
        let id = r"^[^\p{Alphabetic}\p{N}]*(?:([01]\d|2[0-3]):[0-5]\d[^\p{Alphabetic}\p{N}]+)?([A-Za-z0-9][\w.-]*)(.*)$";
        [r"^[\s>#*+-]*(\(?\d+[.)]\s+)?(?:\[([^\w\]]?)\]\s|\[[xX]\]\s)?", id, r"\b(todo|wip|in progress)\b", r"\b(todo|wip|in progress)\W*$"].map(re)
    });
    let [mark, id, named, ends] = &*OPENS;
    let Ok(Some(marks)) = mark.captures(line) else { return false };
    if marks.get(2).is_some() {
        return true;
    }
    let ticked = marks.get(0).is_some_and(|m| m.as_str().contains(['x', 'X']));
    let Ok(Some(parts)) = id.captures(&line[marks.get(0).map_or(0, |m| m.end())..]) else { return false };
    let part = |i: usize| parts.get(i).map_or("", |m| m.as_str());
    let (timed, id, rest) = (!part(1).is_empty(), part(2).trim_end_matches(['.', '-']), part(3).to_lowercase());
    let capitals = id.contains(['-', '_']) && !id.contains(|c: char| c.is_ascii_lowercase());
    let task = marks.get(1).is_some() || capitals || id.contains(|c: char| c.is_ascii_digit());
    if ticked || !task || ids.iter().any(|known| belongs(id, known)) {
        return false;
    }
    let rest = rest.replace(" - ", ":").replace("->", ":");
    let said: Vec<&str> = rest.split([':', '(', ')', '[', ']', ',', ';', '—', '–', '→']).skip(1).filter(|s| !s.trim().is_empty()).collect();
    let last = said.len().saturating_sub(1);
    let whole = |part: &str| {
        let part = part.trim_matches(|c: char| "*`_~. \t".contains(c));
        ["in progress", "in review"].contains(&part) || (part != "in" && OPEN.contains(&part))
    };
    said.iter().enumerate().any(|(n, s)| (!timed || n == last) && whole(s)) || matches(if timed { ends } else { named }, &rest)
}

/// Whether a line under no header, read as a row of a table of `heads` wherever that stands, is an open task: true for sure,
/// false when its status is no known word.
fn fits_open(line: &str, heads: &[&Vec<String>]) -> Option<bool> {
    let cells = cells(line, table_line(line));
    let read = heads.iter().filter(|head| table_line(line) && head.len() == cells.len()).filter_map(|head| {
        let of = |name: &str| head.iter().position(|c| c == name).map(|at| cells[at].1);
        let (_, id) = task_id(of("id")?)?;
        let status = strip_marks(of("status")?).to_lowercase();
        let named = id.bytes().any(|b| b.is_ascii_digit()) || !id.contains(|c: char| c.is_ascii_lowercase());
        (!finished(&status)).then(|| named && says_status(&status))
    });
    read.max()
}

/// Whether a cell says an open status and nothing else.
fn only_open(cells: &[&str]) -> bool {
    cells.iter().any(|c| {
        let cell = strip_marks(c).to_lowercase();
        let first = words(&cell).next().unwrap_or("");
        let more = cell.split_once(first).map_or("", |(_, more)| more).trim_start();
        says_status(&cell) && !over(first) && (first == "in" || !more.starts_with(char::is_alphanumeric))
    })
}

fn over_in(cells: &[&str]) -> bool {
    cells.iter().any(|c| words(&strip_marks(c).to_lowercase()).next().is_some_and(over))
}

/// Whether each line stands in an HTML comment that ends.
fn hidden(lines: &[&str]) -> Vec<bool> {
    let mut out = vec![false; lines.len()];
    let mut from = 0;
    while let Some(open) = (from..lines.len()).find(|&i| lines[i].trim_start().starts_with("<!--")) {
        let Some(end) = (open..lines.len()).find(|&i| lines[i].contains("-->")) else { break };
        out[open..=end].fill(true);
        from = end + 1;
    }
    out
}

/// Every table line of a board is a row or unread. One with no header of its own above it is a row of the latest table
/// with ID and Status that its cells fit; a carried table takes no line from outside of its section while the board has
/// another table, so that a close changes no reading. A line that only reads as a task is unread wherever it stands.
pub(super) fn board_rows(lines: &[&str]) -> Rows {
    let notes = notes_of(lines);
    let carried = carried(lines);
    let tracks = |l: &str| {
        let head = names_of(&cells(l, true));
        table_line(l) && ["id", "status"].iter().all(|name| head.iter().any(|c| c == name))
    };
    let apart = lines.iter().zip(&carried).any(|(l, carried)| !carried && tracks(l.trim_start()));
    let hidden = hidden(lines);
    // the lines that are no row and that no refusal names yet
    let mut loose: Vec<Loose> = Vec::new();
    let stray = |line: usize, own: bool| Loose { line, own, hidden: hidden[line] };
    let mut told = false;
    let mut header: Option<(usize, Vec<String>)> = None;
    let mut tables: Vec<(usize, Vec<String>)> = Vec::new();
    let (mut cut_off, mut below, mut owned) = (false, false, false);
    let mut out = Rows { rows: Vec::new(), has_status: false, unread: Vec::new(), split: Vec::new(), maybe: Vec::new() };
    for (line, l) in lines.iter().enumerate() {
        let noted = notes.contains(&line);
        let near = || tables.iter().rev().filter(|(at, _)| !apart || carried[*at] == carried[line]);
        // an escaped pipe is cell text, and masking it keeps every position
        let masked = l.replace("\\|", "\0\0");
        let piped = table_line(l);
        let cells = cells(&masked, piped);
        let id_in = |head: &[String]| {
            let (at, cell) = cells.get(head.iter().position(|c| c == "id")?)?;
            task_id(cell).map(|(i, id)| (at + i, id))
        };
        let digit = |id: &str| id.bytes().any(|b| b.is_ascii_digit());
        // a row that lost its first pipe, right below a line of its table
        let bare = !piped && below && cells.len() > 1 && {
            let heads = header.iter().chain(near().filter(|_| header.is_none()));
            heads.into_iter().any(|(_, head)| id_in(head).is_some_and(|(_, id)| digit(id) || head.len() == cells.len()))
        };
        below = piped || bare;
        if !below {
            (header, cut_off, told) = (None, false, false);
            if checklist_item(l) && !noted {
                out.unread.push((line, "a checklist item, not a table row".into()));
            } else {
                loose.push(stray(line, false));
            }
            continue;
        }
        if header.is_none() && !cut_off {
            let head = names_of(&cells);
            let has = |name: &str| head.iter().any(|c| c == name);
            let ruled = lines.get(line + 1).is_some_and(|next| table_line(next) && ruler(&self::cells(next, true)));
            if has("id") || ruled || near().next().is_none() {
                if has("id") && has("status") {
                    out.has_status = true;
                    tables.push((line, head.clone()));
                } else if !has("id") && !noted {
                    let rows = "table lines under no header; put the header of their table, with the columns ID and Status, above them";
                    out.unread.push((line, if ruled { "a table without an ID column" } else { rows }.into()));
                    told = true;
                } else if !has("id") && !ruled {
                    loose.push(stray(line, false));
                }
                if noted && !has("id") && ruled && head.first().is_some_and(|c| c.contains(|c: char| c.is_ascii_digit())) {
                    loose.push(stray(line, true));
                }
                owned = has("id") || ruled;
                header = Some((line, head));
                continue;
            }
            cut_off = true;
        }
        let fitting = || near().find(|(_, head)| head.len() == cells.len() && id_in(head).is_some());
        let Some((at, head)) = header.as_ref().or_else(fitting).or_else(|| near().next()) else { continue };
        let column = |name: &str| head.iter().position(|c| c == name);
        if ruler(&cells) {
            continue;
        }
        if column("id").is_none() {
            loose.extend((!told).then(|| stray(line, owned)));
            continue;
        }
        let id = id_in(head);
        let fits = cells.len() == head.len();
        let Some((id_at, id)) = id.filter(|_| fits || !cut_off) else {
            let (has, of, from) = (cells.len(), head.len(), at + 1);
            let how = "or repeat the header it belongs to above it";
            let task = id.is_some_and(|(_, id)| digit(id) || cells.iter().any(|(_, c)| says_status(c)));
            match (noted, cut_off, fits) {
                (true, false, _) if column("status").is_some() => {
                    out.unread.push((line, "no single task ID in the ID column of a table of tasks among the notes".into()));
                }
                (true, true, _) if task => out.unread.push((
                    line,
                    format!(
                        "a line among the notes that reads as a task and fits no table of tasks, with {has} cells where the \
                         header of line {from} has {of}; fix its cells (a `|` inside a cell is written `\\|`), {how}, or \
                         put the header and ruler of its own table above a line that is no task"
                    ),
                )),
                (true, ..) => loose.push(stray(line, !cut_off)),
                (_, false, _) => out.unread.push((line, "no single task ID in the ID column".into())),
                (_, _, false) => out.unread.push((
                    line,
                    format!(
                        "a line cut off from its table, with {has} cells where the header of line {from} has {of}; fix its \
                         cells (a `|` inside a cell is written `\\|`), {how}"
                    ),
                )),
                _ => out.unread.push((
                    line,
                    format!(
                        "a line cut off from its table, with no single task ID in the ID cell of the header of line {from}; \
                         give it one, {how}"
                    ),
                )),
            }
            continue;
        };
        let ends = |head: &[String]| {
            let status = strip_marks(cells.get(head.iter().position(|c| c == "status")?)?.1).to_lowercase();
            Some(finished(&status))
        };
        let mut others = near().filter(|(_, o)| header.is_none() && o.len() == cells.len() && id_in(o).is_some());
        if others.any(|(_, o)| ends(o) != ends(head)) {
            let why = "a line under no header that is finished under one table of this board and open under another; repeat the \
                       header it belongs to above it";
            out.split.push((id.to_string(), why.into()));
            out.unread.push((line, why.into()));
            continue;
        }
        let cell = |name: &str| Some(if fits { strip_marks(cells[column(name)?].1) } else { "" });
        let task = cell("task").or_else(|| cell("title")).filter(|t| !t.is_empty()).unwrap_or(l).to_string();
        let status = cell("status").map(str::to_lowercase);
        if status.is_some() || !noted {
            out.rows.push(Row { id: id.to_string(), task, line, id_at, header: *at, status, fits });
        } else {
            loose.push(stray(line, true));
        }
    }
    let heads: Vec<&Vec<String>> = tables.iter().map(|(_, head)| head).collect();
    let ids: Vec<&str> = out.rows.iter().filter(|r| r.status.is_some()).map(|r| r.id.as_str()).collect();
    let known = std::cell::LazyCell::new(|| naming(ids.iter().copied()));
    let names_row = |l: &str| known.as_ref().is_some_and(|re| matches(re, l));
    let read = |at: &Loose| reading(lines[at.line], at, &heads, &ids, &names_row);
    let (tasks, maybe): (Vec<_>, Vec<_>) =
        loose.iter().map(|at| (at.line, read(at))).filter(|(_, r)| *r != Reading::Text).partition(|(_, r)| *r == Reading::Task);
    out.maybe = maybe.into_iter().map(|(line, _)| line).collect();
    let why = "a line that reads as a task and is no row of a table with the columns ID and Status; put it into one whose \
               lines open with `|`, its ID alone in the ID cell and a `|` inside a cell written `\\|`, or delete it when it is no task";
    out.unread.extend(tasks.into_iter().map(|(line, _)| (line, why.to_string())));
    out
}

/// The task rows of a board, when every table line and checklist item outside its notes is one for sure and a board
/// with other text has a row; else the lines that are not, as `line <n>: <why>: <the line>`.
pub(super) fn task_rows(text: &str) -> Result<Vec<Row>, Vec<String>> {
    let lines: Vec<&str> = text.lines().collect();
    let Rows { rows, mut unread, .. } = board_rows(&lines);
    let (tasks, beside): (Vec<Row>, Vec<Row>) = rows.into_iter().partition(|r| r.status.is_some());
    let stray = beside.iter().filter(|r| !tasks.iter().any(|t| t.id == r.id));
    unread.extend(stray.map(|r| (r.line, "a table without a Status column, and no row with a status has this ID".into())));
    if tasks.is_empty() && unread.is_empty() {
        let notes = notes_of(&lines);
        let prose = |(n, l): &(usize, &&str)| !(notes.contains(n) || l.trim().is_empty() || l.starts_with('#') || table_line(l));
        let why = "no task row can be read on this board, and this line may be a task; write each task as a row of a \
                   table with the columns ID and Status whose lines open with `|` (a file that holds no task is no \
                   board: give it a name that does not open with 02_tasks)";
        let mut found = lines.iter().enumerate().filter(prose).take(8).map(|(n, _)| n);
        unread.extend(found.next().map(|n| (n, why.to_string())));
        unread.extend(found.map(|n| (n, "another line of that board".to_string())));
    }
    if unread.is_empty() {
        return Ok(tasks);
    }
    unread.sort();
    Err(unread.into_iter().map(|(n, why)| format!("line {}: {why}: {}", n + 1, lines[n].trim())).collect())
}

/// `archive-entry <archive>`: what the digest says of it — the spec's title, else the first line of its goal, when that
/// is plain English, the finished rows of its boards and the IDs of the open ones.
pub fn archive_entry(args: &[String]) -> i32 {
    let [dir] = args else { return 64 };
    let read = |name: &str| std::fs::read_to_string(std::path::Path::new(dir).join(name)).unwrap_or_default();
    let spec = read("01_spec.md");
    let mut lines = spec.lines().map(str::trim);
    let heading = lines.clone().find_map(|l| l.strip_prefix("# "));
    let title = heading.or_else(|| {
        lines.by_ref().find(|l| *l == "## Goal")?;
        lines.find(|l| !l.is_empty())
    });
    let title = title.map(|t| t.trim_start_matches("Spec:").trim()).unwrap_or("");
    let english = !title.chars().any(|c| c.is_control() || (c.is_alphabetic() && !c.is_ascii()));
    let mut parts = Vec::new();
    if !title.is_empty() && english {
        parts.push(title.chars().take(120).collect::<String>());
    }
    let (mut finished, mut unfinished, mut open) = (0, 0, Vec::new());
    let mut names: Vec<String> = std::fs::read_dir(dir).into_iter().flatten().flatten().filter_map(|e| e.file_name().into_string().ok()).collect();
    names.sort();
    for name in names.iter().filter(|n| *n == "02_tasks.md" || is_second_board(n)) {
        let text = read(name);
        for row in board_rows(&text.lines().collect::<Vec<_>>()).rows.into_iter().filter(|r| r.status.is_some()) {
            if row.finished() {
                finished += 1;
            } else {
                unfinished += 1;
                if !open.contains(&row.id) {
                    open.push(row.id);
                }
            }
        }
    }
    let all = finished + unfinished;
    if all > 0 {
        let more = open.len().saturating_sub(12);
        let ids = open.iter().take(12).map(String::as_str).collect::<Vec<_>>().join(", ");
        let rest = if more > 0 { format!(" and {more} more") } else { String::new() };
        let named = if open.is_empty() { String::new() } else { format!(", open: {ids}{rest}") };
        parts.push(format!("{finished} of {all} rows finished{named}"));
    }
    println!("{}", parts.join("; "));
    0
}

#[derive(PartialEq)]
pub(super) enum Kind {
    Pinned,
    Timed,
    Note,
}

/// The notes a newer one of the same key replaces.
pub(super) const LATEST: [&str; 6] = ["eta", "presence", "hand-off", "resume", "running", "TEAM_BIN"];

/// The notes between the lines of a `## Notes` section, each with its kind and key; the pointer to the log is no note.
pub(super) fn note_blocks<'a>(lines: &'a [&'a str]) -> Vec<(Kind, Option<String>, &'a [&'a str])> {
    static RES: LazyLock<[Regex; 4]> = LazyLock::new(|| {
        let keyed = format!(r"^(?:- )?(?:{STAMP} )?(?:(resume add|eta|presence|hand-off|resume|running)(?: add)?(?: \((?:[^()]|\([^()]*\))*\))?:|(TEAM_BIN)=)");
        let pinned = format!(r"(?i)^- (?:{STAMP} )?(phase0:|Needs your decision|waiting on user|held for (?:the )?user)");
        [&timed_head(), POINTER, &keyed, &pinned].map(re)
    });
    let [timed_re, pointer_re, keyed_re, pinned_re] = &*RES;
    let mut blocks = Vec::new();
    let mut i = 0;
    while i < lines.len() {
        let mut j = i + 1;
        // a blank line ends a note only when no indented line follows; the pointer, thrown away below, is one line
        while !lines[i].trim().is_empty() && !matches(pointer_re, lines[i]) {
            let Some(next) = (j..lines.len()).find(|&n| !lines[n].trim().is_empty()) else { break };
            if !lines[next].starts_with([' ', '\t']) {
                break;
            }
            j = next + 1;
        }
        let head = lines[i];
        let body = &lines[i..j];
        let keyed = keyed_re.captures(head).ok().flatten();
        if matches(pointer_re, head) {
            // compact-board writes a new one with the running count
        } else if matches(pinned_re, head) {
            blocks.push((Kind::Pinned, None, body));
        } else if let Some(c) = keyed {
            let key = c.get(1).or_else(|| c.get(2)).map(|m| m.as_str().to_string());
            blocks.push((Kind::Note, key, body));
        } else if matches(timed_re, head) {
            blocks.push((Kind::Timed, None, body));
        } else {
            blocks.push((Kind::Note, None, body));
        }
        i = j;
    }
    blocks
}

/// The time a note opens with, a date before it at most: `14:05`, `12-23 14:05`.
const STAMP: &str = r"(?:(?:\d{4}-)?\d\d-\d\d )?(?:[01]\d|2[0-3]):[0-5]\d";

fn timed_head() -> String {
    format!(r"^- {STAMP}\b")
}

const POINTER: &str = r"^- log: (\d+) earlier notes in 02_tasks-log\.md";

/// Matches a text that names one of the task IDs as a whole word; None without IDs.
pub(super) fn naming<'a>(ids: impl IntoIterator<Item = &'a str>) -> Option<Regex> {
    let mut ids: Vec<String> = ids.into_iter().map(|s| fancy_regex::escape(s).into_owned()).collect();
    ids.sort_by_key(|s| std::cmp::Reverse(s.len()));
    (!ids.is_empty()).then(|| re(&format!(r"(?<![\w-])({})(?![\w-])", ids.join("|"))))
}

pub fn compact_board(args: &[String]) -> i32 {
    compact(args, &mut || {})
}

/// The same, with `logged` called once the notes are in the log and before the board is replaced.
fn compact(args: &[String], logged: &mut dyn FnMut()) -> i32 {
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
    let Rows { rows, has_status, .. } = board_rows(&lines);
    let blocks = note_blocks(&lines[notes + 1..end]);
    let names_open = naming(rows.iter().filter(|r| !r.finished()).map(|r| r.id.as_str()));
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
        if go && body[0].starts_with("- ") {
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

    let (timed_re, pointer_re) = (re(&timed_head()), re(POINTER));
    let mut before = 0u64;
    for l in &lines[notes + 1..end] {
        if let Ok(Some(c)) = pointer_re.captures(l) {
            before = c.get(1).and_then(|m| m.as_str().parse().ok()).unwrap_or(0);
        }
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
    let changed = || eprintln!("compact-board: {board} changed while its notes moved; nothing replaced, run it again");
    if std::fs::read(board).ok().as_deref() != Some(text.as_bytes()) {
        changed();
        return 1;
    }
    let append = || {
        let mut fh = std::fs::OpenOptions::new().create(true).read(true).append(true).open(log)?;
        let mut was = Vec::new();
        fh.read_to_end(&mut was)?;
        let was = String::from_utf8_lossy(&was);
        let mut ours = match was.as_ref() {
            "" => "# Task board log — notes moved off the board (rule-checks.sh compact-board)\n\n".to_string(),
            text if text.ends_with('\n') => String::new(),
            _ => "\n".to_string(),
        };
        // a run that ended in a conflict has logged its notes, and others may have written to the log since
        let there = format!("\n{was}\n");
        let notes = moved.iter().map(|&n| blocks[n].2.join("\n")).filter(|note| !there.contains(&format!("\n{note}\n")));
        notes.for_each(|note| ours.push_str(&format!("{note}\n")));
        fh.write_all(ours.as_bytes())
    };
    if let Err(e) = append() {
        eprintln!("compact-board: {}", py::oserror(&e, log));
        return 1;
    }
    logged();

    let tmp = format!("{board}.tmp");
    let (tmp, at) = (Path::new(&tmp), Path::new(board));
    match std::fs::write(tmp, &new).and_then(|()| swap::put_if(tmp, at, text.as_bytes())) {
        Ok(true) => drop(std::fs::remove_file(tmp)),
        Ok(false) => {
            if std::fs::read(tmp).is_ok_and(|ours| ours == new.as_bytes()) {
                let _ = std::fs::remove_file(tmp);
            } else {
                eprintln!("compact-board: {} holds what was written to the board between the two exchanges", tmp.display());
            }
            changed();
            return 1;
        }
        Err(e) => {
            eprintln!("compact-board: {}", py::oserror(&e, board));
            return 1;
        }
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

/// `board-open <board>`: what a session that takes the run over acts on. Prints to stdout and changes nothing; the last
/// lines name what was left out and the board lines where it stands.
pub fn board_open(args: &[String]) -> i32 {
    let board = match arg(args, 0, "board-open <board>") {
        Ok(b) => b,
        Err(code) => return code,
    };
    let text = match std::fs::read(board) {
        Ok(bytes) => String::from_utf8_lossy(&bytes).into_owned(),
        Err(e) => {
            eprintln!("board-open: {}", py::oserror(&e, board));
            return 1;
        }
    };
    let lines: Vec<&str> = text.lines().collect();
    let Rows { rows, has_status, unread, maybe, .. } = board_rows(&lines);
    let (rows, beside): (Vec<Row>, Vec<Row>) = rows.into_iter().partition(|r| r.status.is_some());
    let (over, open): (Vec<&Row>, Vec<&Row>) = rows.iter().partition(|r| r.finished());
    if has_status {
        println!("open rows:");
    } else {
        println!("no task table found (one with the columns ID and Status)");
    }
    let long = open.iter().map(|r| lines[r.line].len()).sum::<usize>() > 3000;
    let many = long && open.len() > 20;
    let mut header = None;
    for row in &open {
        let head = names_of(&cells(lines[row.header], table_line(lines[row.header])));
        let kept = |name: &str| !many || KEPT.iter().any(|k| name.starts_with(k));
        if header.replace(row.header) != Some(row.header) {
            println!("{}", if many { narrow(lines[row.header], &head, &kept) } else { lines[row.header].trim().to_string() });
            let out: Vec<&str> = head.iter().map(String::as_str).filter(|h| !kept(h)).collect();
            if !out.is_empty() {
                println!("(columns left out: {})", out.join(", "));
            }
        }
        let line = if long && row.fits { narrow(lines[row.line], &head, &kept) } else { lines[row.line].trim().to_string() };
        let doubt = match row.doubt() {
            Some(_) if !row.fits => "  (cells do not fit the header)",
            Some(_) => "  (status unclear, read as open)",
            None => "",
        };
        println!("{line}{doubt}");
    }

    let strays = beside.iter().filter(|r| !rows.iter().any(|t| t.id == r.id)).map(|r| r.line);
    let unsure: BTreeSet<usize> = unread.into_iter().map(|(n, _)| n).chain(maybe).chain(strays).collect();
    let named = |n: &usize| (*n, format!("line {}: {}", n + 1, short(lines[*n].trim(), *n, 200)));
    section("lines that may be tasks and are no row", unsure.iter().map(named).collect(), 20);
    let notes = notes_of(&lines);
    // notes stand in other sections too, so every line that is no heading, table or row is read as one
    let noted: Vec<&str> = (0..lines.len())
        .map(|n| {
            let row = rows.iter().chain(&beside).any(|r| r.line == n);
            let apart = !notes.contains(&n) && (lines[n].starts_with('#') || table_line(lines[n]));
            if row || apart || unsure.contains(&n) { "" } else { lines[n] }
        })
        .collect();
    let mut blocks = note_blocks(&noted);
    blocks.retain(|(_, _, body)| body.iter().any(|l| !l.trim().is_empty()));
    let line_of = |body: &[&str]| (body.as_ptr() as usize - noted.as_ptr() as usize) / size_of::<&str>();
    let prose = |(_, key, body): &(Kind, Option<String>, &[&str])| {
        key.is_none() && !body[0].starts_with("- ") && !notes.contains(&line_of(body))
    };
    let other = blocks.iter().filter(|b| prose(b)).flat_map(|(_, _, body)| {
        let at = line_of(body);
        body.iter().enumerate().filter(|(_, l)| !l.trim().is_empty()).map(move |(i, l)| (at + i, short(l, at + i, 200)))
    });
    // the head of the board says what it is, so this section keeps its first lines
    section_from("other text of the board", other.collect(), 8, true);
    let headings = (0..lines.len()).filter(|&n| lines[n].starts_with("## ") && lines[n].trim() != "## Notes");
    section("sections of the board", headings.map(|n| (n, format!("line {}: {}", n + 1, short(lines[n], n, 80)))).collect(), 12);
    blocks.retain(|b| !prose(b));

    let last = |key: &str| blocks.iter().rposition(|(_, k, _)| k.as_deref() == Some(key));
    let resume = last("resume");
    let timed: Vec<usize> = (0..blocks.len()).filter(|&n| blocks[n].0 == Kind::Timed).collect();
    let newest = &timed[timed.len().saturating_sub(10)..];
    let of_over = naming(over.iter().map(|r| r.id.as_str()));
    let of_open = naming(open.iter().map(|r| r.id.as_str()));
    let names = |ids: &Option<Regex>, body: &str| ids.as_ref().is_some_and(|re| matches(re, body));
    let after = |n: usize| resume.map_or(newest.contains(&n), |r| n > r);
    let past: Vec<(String, Vec<usize>)> = open
        .iter()
        .map(|row| {
            let id = naming([row.id.as_str()]);
            let of = timed.iter().copied().filter(|&n| !after(n) && names(&id, &blocks[n].2.join("\n")));
            (row.id.clone(), of.collect())
        })
        .collect();
    let latest: BTreeSet<usize> = past.iter().filter_map(|(_, of)| of.last().copied()).collect();
    let hold = re(r"(?i)\b(held for (the )?user|blocked: needs user|waiting on user|needs your decision)\b");
    let decision = re(r"\b(?:USER|REQ)-\d+|\bD\d+\b|\b[Uu]ser (?:has )?(?:chose|decided|approved|wants|said)\b");
    let marker = re(r"(?i)\bbug candidate\b|\bworktree route\b|\bmerged unfinished\b");
    let (mut held, mut decided, mut standing, mut newer) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    let (mut superseded, mut finished, mut older, mut settled) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    let mut shown = BTreeSet::new();
    let mut plan = Vec::new();
    for (n, (kind, key, body)) in blocks.iter().enumerate() {
        let at = line_of(body);
        let whole = body.join("\n").trim_end().to_string();
        let cut = |max| {
            let kept = body.iter().take(4).enumerate().map(|(i, l)| short(l, at + i, max)).collect::<Vec<_>>().join("\n");
            let more = if body.len() > 4 { format!("\n  … (to line {})", at + body.len()) } else { String::new() };
            (at, kept.trim_end().to_string() + &more)
        };
        let of_finished = names(&of_over, &whole) && !names(&of_open, &whole);
        let holds = matches(&hold, body[0]);
        let current = match key.as_deref() {
            Some("resume add") => resume.is_none_or(|r| n > r),
            Some(key) => last(key) == Some(n),
            None => true,
        };
        if !current {
            superseded.push(at);
        } else if key.as_deref().is_some_and(|k| k.starts_with("resume")) {
            plan.push(whole);
        } else if key.is_some() || body[0].contains("phase0:") {
            standing.push(cut(200));
        } else if *kind == Kind::Timed && after(n) {
            newer.push((at, whole));
        } else if of_finished {
            finished.push(at);
            settled.extend(holds.then_some(at));
        } else if holds {
            held.push((at, whole));
        } else if *kind == Kind::Timed && matches(&decision, &whole) {
            decided.push(cut(200));
        } else if *kind != Kind::Timed || latest.contains(&n) || matches(&marker, &whole) {
            standing.push(cut(200));
        } else {
            older.push(at);
            continue;
        }
        shown.insert(n);
    }
    let all = held.len();
    section("held for the user", held, all);
    section("standing notes, and the newest older note of each open task", standing, 12);
    section("older notes with a decision of the user", decided, 15);
    match resume {
        Some(_) => println!("\nthe `resume:` note:\n{}", plan.join("\n")),
        None if plan.is_empty() => println!("\nno `resume:` note"),
        None => println!("\nno `resume:` note, only an addition to one:\n{}", plan.join("\n")),
    }
    let title = if resume.is_some() { "newer than the `resume:` note, which may be stale" } else { "the newest timeline notes" };
    section(title, newer, 12);

    println!("\nleft out (the rest of a task: grep -n <task> 02_tasks.md):");
    for (id, of) in &past {
        let of: Vec<usize> = of.iter().filter(|n| !shown.contains(n)).map(|&n| line_of(blocks[n].2)).collect();
        if !of.is_empty() {
            println!("{id}: {}", places(&of));
        }
    }
    let counts = [(&superseded, "superseded"), (&finished, "of finished tasks"), (&older, "older timeline")];
    let counts: Vec<String> = counts
        .iter()
        .map(|(at, what)| match (at.first(), at.last()) {
            (Some(a), Some(b)) => format!("{} {what} (lines {}-{})", at.len(), a + 1, b + 1),
            _ => format!("0 {what}"),
        })
        .collect();
    println!("notes: {}", counts.join(", "));
    if !settled.is_empty() {
        println!("holds for the user among them: {}", places(&settled));
    }
    if has_status {
        println!("board-open: {} open rows, {} finished rows left out", open.len(), over.len());
    }
    0
}

/// `line 3`, or the numbers of several board lines; a long list by its newest ones and where the others begin.
fn places(at: &[usize]) -> String {
    let (old, new) = at.split_at(at.len().saturating_sub(12));
    let new: Vec<String> = new.iter().map(|n| (n + 1).to_string()).collect();
    let old = old.first().map_or(String::new(), |a| format!("{} from {} on, then ", old.len(), a + 1));
    format!("line{} {old}{}", if at.len() > 1 { "s" } else { "" }, new.join(", "))
}

fn section(title: &str, items: Vec<(usize, String)>, cap: usize) {
    section_from(title, items, cap, false);
}

/// Prints the newest `cap` items under the title, or the first ones, and names the board lines of the others.
fn section_from(title: &str, mut items: Vec<(usize, String)>, cap: usize, first: bool) {
    if items.is_empty() {
        return;
    }
    let more = items.len().saturating_sub(cap);
    let rest: Vec<_> = if first { items.split_off(items.len() - more) } else { items.drain(..more).collect() };
    println!("\n{title}:");
    items.iter().for_each(|(_, text)| println!("{text}"));
    if more > 0 {
        println!("{more} more: board {}", places(&rest.iter().map(|(at, _)| *at).collect::<Vec<_>>()));
    }
}

/// A line of the board, cut at `max` characters with its number.
fn short(line: &str, at: usize, max: usize) -> String {
    match line.char_indices().nth(max) {
        Some((end, _)) => format!("{}… (line {})", &line[..end], at + 1),
        None => line.to_string(),
    }
}

/// The columns a long table of open rows keeps.
const KEPT: [&str; 8] = ["id", "task", "title", "owner", "depend", "status", "round", "qp"];

/// The `kept` cells of a row, its ID and Status whole, its Task cut at 60 characters and each other one at 40.
fn narrow(line: &str, head: &[String], kept: &dyn Fn(&str) -> bool) -> String {
    let masked = line.replace("\\|", "\0\0");
    let name = |i: usize| head.get(i).map_or("", String::as_str);
    let cells = cells(&masked, table_line(line)).into_iter().enumerate().filter(|(i, _)| kept(name(*i))).map(|(i, (at, cell))| {
        let text = line[at..at + cell.len()].trim();
        let max = match name(i) {
            "id" | "status" => usize::MAX,
            "task" | "title" => 60,
            _ => 40,
        };
        match text.char_indices().nth(max) {
            Some((end, _)) => format!("{}…", &text[..end]),
            _ => text.to_string(),
        }
    });
    format!("| {} |", cells.collect::<Vec<_>>().join(" | "))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_compaction_run_again_after_a_conflict_logs_no_note_twice() {
        let dir = std::env::temp_dir().join(format!("ai-dev-team-compact-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let path = |name: &str| dir.join(name).to_string_lossy().into_owned();
        let (board, log) = (path("02_tasks.md"), path("02_tasks-log.md"));
        let args = [board.clone(), log.clone(), "0".to_string()];
        let text = "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n\n## Notes\n- 10:00 T1 done\n";
        let read = |p: &str| std::fs::read_to_string(p).unwrap_or_default();
        for was in ["", "# log\n- 09:00 earlier\n"] {
            std::fs::write(&board, text).unwrap();
            let _ = std::fs::remove_file(&log);
            if !was.is_empty() {
                std::fs::write(&log, was).unwrap();
            }
            let written = format!("{text}- 10:05 T2 begins\n");
            let mut other = || std::fs::write(&board, &written).unwrap();
            assert_eq!(compact(&args, &mut other), 1);
            let logged = read(&log);
            assert_eq!(read(&board), written);
            assert!(logged.starts_with(was) && logged.ends_with("- 10:00 T1 done\n"), "{logged}");
            std::fs::write(&log, format!("{logged}- another writer")).unwrap();
            std::fs::write(&board, written.replace("- 10:05", "- 10:01 T1 done\n  and pushed\n- 10:05")).unwrap();
            assert_eq!(compact(&args, &mut || {}), 0);
            assert_eq!(read(&log), format!("{logged}- another writer\n- 10:01 T1 done\n  and pushed\n- 10:05 T2 begins\n"));
            assert!(!read(&board).contains("T1 done"));
        }
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
