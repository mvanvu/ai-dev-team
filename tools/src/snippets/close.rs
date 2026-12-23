//! `close-batch <TEAM_STATE> [<running board> | all]` (COST-22): the finished tasks of the other boards go to an archive,
//! their open rows to the running board, which ends as `02_tasks.md`; `all` closes every board and leaves only open rows.
//!
//! Nothing moves on a guess: a board is read whole or the close is refused with the lines it cannot read, the leader
//! names the running board among several, and an entry leaves the workspace only when its name is that of a finished
//! task which no board left there names. What stays is printed.
//!
//! It may be killed between any two changes, and the next run goes on from what `closing/` holds: `running.<board |
//! all>` is what the first run closed, `next` the new board with `new` as its twin, the other boards copies. The turning
//! point is the step in which `next` and `02_tasks.md` change places: before it nothing has moved and a run starts
//! over, after it no open row is only on an old board, so there is no moment without a board and none with a row
//! missing from the workspace. What the board was comes out at `next` and is then called `before`.
//!
//! No version of the board is destroyed unread. One that a writer left there up to the turn, or wrote through a handle
//! it held, stays in the workspace as a second board, whose open rows the same command carries. An older copy written
//! over the new board takes the carried rows off it: the close then stops with `closing/` kept and prints the rows,
//! and `lost-rows` keeps the archive from a prune for as long as such a row is on no board.

use super::board::{self, board_rows, is_second_board, naming, note_blocks, task_rows, Kind, Row, CARRIED, DOUBT_FIX};
use super::swap;
use crate::guard::{py, stamp};
use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

type Res<T> = Result<T, (i32, String)>;
type Boards = BTreeMap<String, String>;

const BOARD: &str = "02_tasks.md";
const ALL: &str = "all";
/// The board the turn replaced, in `closing/`.
const BEFORE: &str = "before";
/// The new board in `closing/` until the turn, and its twin: `next` differs from it once the turn is made.
const NEXT: &str = "next";
const TWIN: &str = "new";
/// How the name of a board begins that a writer left while the close replaced it.
const WRITTEN: &str = "02_tasks-before-close_";
/// How the note of a row that took a new ID goes on; it keeps the files of the old ID in the workspace.
const EITHER: &str = ": a note or file that says";
/// The code of a run that a test stopped as a kill would, `closing/` left as it is.
const STOPPED: i32 = 75;

pub fn close_batch(args: &[String]) -> i32 {
    let (state, which) = match args {
        [state] => (state, None),
        [state, which] => (state, Some(which.as_str())),
        _ => return 64,
    };
    match close(Path::new(state), which, usize::MAX) {
        Ok(lines) => {
            lines.iter().for_each(|l| println!("COST-22 close: {l}"));
            0
        }
        Err((code, why)) => {
            eprintln!("COST-22 close: {why}");
            code
        }
    }
}

struct Close<'a> {
    ws: PathBuf,
    closing: PathBuf,
    before: &'a mut dyn FnMut(&Path) -> bool,
}

fn failed(path: &Path) -> impl Fn(std::io::Error) -> (i32, String) + '_ {
    move |e| (1, format!("{}: {e}; run it again once this is solved", path.display()))
}

fn names(dir: &Path) -> Vec<String> {
    let entries = std::fs::read_dir(dir).into_iter().flatten().flatten();
    let mut names: Vec<String> = entries.filter_map(|e| e.file_name().into_string().ok()).collect();
    names.sort();
    names
}

fn is_board(name: &str) -> bool {
    name == BOARD || is_second_board(name)
}

/// The boards of `dir` with their text; one that is not UTF-8 is an error, or read as far as it is with `lossy`.
fn read_boards(dir: &Path, lossy: bool) -> Res<Boards> {
    let read = |n: String| {
        let path = dir.join(&n);
        let bytes = std::fs::read(&path).map_err(failed(&path))?;
        let text = if lossy { Ok(String::from_utf8_lossy(&bytes).into_owned()) } else { String::from_utf8(bytes) };
        text.map(|text| (n, text)).map_err(|_| (1, format!("nothing moved: {} is not UTF-8 text", path.display())))
    };
    names(dir).into_iter().filter(|n| is_board(n)).map(read).collect()
}

fn rows_of(name: &str, text: &str) -> Result<Vec<Row>, String> {
    task_rows(text).map_err(|unread| unread.iter().map(|line| format!("\n  {name} {line}")).collect())
}

/// Whether `name` is the task `id` itself or one of its rounds and roles (`<id>-r2`, `<id>-r2-qc`, `<id>-qc`), as
/// clean-task reads them; a longer number and `<id>-3` are other tasks.
fn belongs(name: &str, id: &str) -> bool {
    let role = |s: &str| ROLES.contains(&s);
    let Some(rest) = name.strip_prefix(id) else { return false };
    let Some(rest) = rest.strip_prefix('-') else { return rest.is_empty() };
    let round = rest.strip_prefix('r').map(|r| r.split_once('-').unwrap_or((r, "qc")));
    role(rest) || round.is_some_and(|(n, r)| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()) && role(r))
}

const ROLES: [&str; 5] = ["qc", "dev", "developer", "review", "reviewer"];

/// What an entry's name says of its task: `<id>-r2` for `04_dev_<id>-r2.md` and `review_<id>-r2.md`, a folder's whole
/// name.
fn task_part(name: &str) -> &str {
    let numbered = name.len() > 3 && name.as_bytes()[..2].iter().all(u8::is_ascii_digit) && name.as_bytes()[2] == b'_';
    match name[if numbered { 3 } else { 0 }..].split_once('_') {
        Some((role, rest)) if numbered || ROLES.contains(&role) => rest.rsplit_once('.').map_or(rest, |(stem, _)| stem),
        _ => name,
    }
}

/// Closes as the module text says, making at most `steps` changes on disk, so that a test can stop it like a kill.
/// Returns what to print, or the exit code and why.
pub fn close(state: &Path, which: Option<&str>, steps: usize) -> Res<Vec<String>> {
    let mut left = steps;
    close_with(state, which, &mut |_| {
        let go = left > 0;
        left = left.saturating_sub(1);
        go
    })
}

/// The same, with `before` called ahead of each change with the path it makes; false stops the run there.
pub fn close_with(state: &Path, which: Option<&str>, before: &mut dyn FnMut(&Path) -> bool) -> Res<Vec<String>> {
    let mut run = Close { ws: state.join("workspace"), closing: state.join("closing"), before };
    let mut said = Vec::new();
    let left = names(&run.closing);
    let begun = left.iter().find_map(|n| n.strip_prefix("running."));
    let held = |name: &str| std::fs::read(run.closing.join(name));
    // `next` is gone or holds what the board was; a file that cannot be read is never taken for a copy
    let turned = left.iter().any(|n| is_board(n)) && held(NEXT).map_or(true, |next| held(TWIN).map_or(true, |twin| twin != next));
    if turned {
        run.finish(state, &mut said)?;
        if which.is_none() || which == begun {
            return Ok(said);
        }
    } else {
        run.drop_copies(&left)?;
    }
    let boards = read_boards(&run.ws, false)?;
    if let Some(running) = run.running(which.or(begun.filter(|_| !turned)), &boards, &mut said)? {
        run.begin(&running, &boards, &mut said)?;
        run.finish(state, &mut said)?;
    }
    Ok(said)
}

impl Close<'_> {
    fn change<T>(&mut self, path: &Path, f: impl FnOnce(&Path) -> std::io::Result<T>) -> Res<T> {
        if !(self.before)(path) {
            return Err((STOPPED, "stopped".to_string()));
        }
        f(path).map_err(failed(path))
    }

    /// Removes what a run left before its turning point: copies only.
    fn drop_copies(&mut self, left: &[String]) -> Res<()> {
        if let Some(foreign) = left.iter().find(|n| !(is_board(n) || [BEFORE, NEXT, TWIN].contains(&n.as_str()) || n.starts_with("running."))) {
            return Err((1, format!("nothing moved: closing/{foreign} is not from this command; move it out of closing/")));
        }
        // the boards first: with one of them and no `next`, or no twin of it, the turn counts as made
        for name in left.iter().filter(|n| is_board(n)).chain(left.iter().filter(|n| !is_board(n))) {
            self.change(&self.closing.join(name), |p| std::fs::remove_file(p))?;
        }
        if self.closing.is_dir() {
            self.change(&self.closing.clone(), |p| std::fs::remove_dir(p))?;
        }
        Ok(())
    }

    /// The board that goes on, or `all`; None when no board closes. Refuses what the close cannot be sure of.
    fn running(&mut self, which: Option<&str>, boards: &Boards, said: &mut Vec<String>) -> Res<Option<String>> {
        let list = boards.keys().cloned().collect::<Vec<_>>().join(", ");
        let which = match (which, boards.keys().next()) {
            (_, None) => return Err((64, format!("no board in {}", self.ws.display()))),
            (Some(ALL), _) => ALL,
            (Some(name), _) if boards.contains_key(name) => name,
            (Some(name), _) => return Err((64, format!("nothing moved: no board {name}; there are {list}"))),
            (None, Some(only)) if boards.len() == 1 => only.as_str(),
            (None, _) => {
                let how = "name the board this session works from as the last argument, or `all` when none of them runs";
                return Err((64, format!("nothing moved: {how}: {list}")));
            }
        };
        if let Some(name) = boards.keys().find(|n| board::in_use(&self.ws.join(n).to_string_lossy())) {
            return Err((1, format!("nothing moved: {name} has an `in use` note of another session")));
        }
        let unread: String = boards.iter().filter_map(|(n, text)| rows_of(n, text).err()).collect();
        let over = |name: &String| rows_of(name, &boards[name]).is_ok_and(|rows| rows.iter().any(Row::finished));
        let alone = boards.keys().next().filter(|_| boards.len() == 1);
        if let Some(only) = alone.filter(|n| which != ALL || (unread.is_empty() && !over(n))) {
            if only == BOARD {
                said.push("nothing to close: one board, and `all` was not asked or no row of it is finished".into());
                let doubts = board::row_states(&boards[only]).2;
                if which == ALL && !doubts.is_empty() {
                    said.push(format!("these rows count as open, though they may be over: {}; {DOUBT_FIX}", doubts.join(", ")));
                }
            } else {
                let from = self.ws.join(only);
                self.change(&self.ws.join(BOARD), |p| std::fs::rename(from, p))?;
                said.push(format!("{only} goes on as {BOARD}"));
            }
            return Ok(None);
        }
        if !unread.is_empty() {
            let how = "make each a row of a table with the columns ID and Status";
            return Err((1, format!("nothing moved: these lines may be tasks that no row stands for; {how}:{unread}")));
        }
        Ok(Some(which.to_string()))
    }

    /// Stages the new board and the copies, then turns: `next` and the board change places unless a board changed
    /// meanwhile. A failure before the turn leaves no `closing/`.
    fn begin(&mut self, which: &str, boards: &Boards, said: &mut Vec<String>) -> Res<()> {
        let running = boards.get(which).map(String::as_str);
        let old: Vec<(&String, &String)> = boards.iter().filter(|(n, _)| *n != which).collect();
        let next = self.merged(which, running, &old, said)?;
        let (closing, ws) = (self.closing.clone(), self.ws.clone());
        let (staged, before, board) = (closing.join(NEXT), closing.join(BEFORE), ws.join(BOARD));
        let mut stage = || {
            self.change(&closing.join(format!("running.{which}")), |p| {
                std::fs::create_dir_all(&closing)?;
                std::fs::write(p, running.unwrap_or(""))
            })?;
            for name in [TWIN, NEXT] {
                self.change(&closing.join(name), |p| std::fs::write(p, &next))?;
            }
            for (name, text) in &old {
                self.change(&closing.join(name), |p| std::fs::write(p, text))?;
            }
            if !read_boards(&ws, false).is_ok_and(|now| now == *boards) {
                return Ok(false);
            }
            self.change(&board, |p| match boards.contains_key(BOARD) {
                true => swap::put(&staged, p, &before).map(|()| true),
                false => match swap::place(&staged, p) {
                    Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => Ok(false),
                    placed => placed.map(|()| true),
                },
            })
        };
        let why = match stage() {
            Ok(true) => {
                said.extend(running.filter(|_| which != BOARD).map(|_| format!("{which} goes on as {BOARD}")));
                return Ok(());
            }
            Err(stop) if stop.0 == STOPPED => return Err(stop),
            Ok(false) => (1, "nothing moved: a board changed while the close read it; run it again".to_string()),
            Err(why) => why,
        };
        let _ = self.drop_copies(&names(&closing));
        Err(why)
    }

    /// After the turn: what the board was, left at `next` by the exchange, is called `before`, and the twin goes.
    fn settle(&mut self) -> Res<()> {
        let (next, twin) = (self.closing.join(NEXT), self.closing.join(TWIN));
        if next.symlink_metadata().is_ok() {
            self.change(&self.closing.join(BEFORE), |p| std::fs::rename(&next, p))?;
        }
        if twin.symlink_metadata().is_ok() {
            self.change(&twin, |p| std::fs::remove_file(p))?;
        }
        Ok(())
    }

    /// Stops the close while an open row of a board it closed, or of the board that went on, is not on the board: an
    /// older copy written over the new board leaves such a row in `closing/` alone.
    fn carried(&self) -> Res<()> {
        let board = self.ws.join(BOARD);
        let now = py::read_text_ignore(&board.to_string_lossy()).unwrap_or_default();
        let missing = missing(&self.closing, &[now]);
        if missing.is_empty() {
            return Ok(());
        }
        let why = "lacks open rows that this close left on it, as after an older copy of the board is written over it";
        let how = format!("add these lines to it above its `## Notes` ({} holds their boards), then run this again", self.closing.display());
        Err((1, format!("{} {why}; {how}:{missing}", board.display())))
    }

    /// The running board's text with the open rows of each old board in a section above its first table, so that a row
    /// added below a table or at the end is read as before, and the notes of those rows at the top of its notes.
    fn merged(&self, which: &str, running: Option<&str>, old: &[(&String, &String)], said: &mut Vec<String>) -> Res<String> {
        let base = running.unwrap_or("# Task board\n");
        let unread = |lines: String| (1, format!("nothing moved:{lines}"));
        let ran: Vec<&str> = running.unwrap_or("").lines().collect();
        let mut taken: BTreeMap<String, (String, String)> = rows_of(which, running.unwrap_or(""))
            .map_err(unread)?
            .into_iter()
            .map(|r| (r.id, (r.task, ran[r.line].to_string())))
            .collect();
        let mut used: String = old.iter().map(|(_, text)| text.as_str()).chain([base]).collect::<Vec<_>>().join("\n");
        used.push_str(&py::read_text_ignore(&self.ws.join("02_tasks-log.md").to_string_lossy()).unwrap_or_default());
        for dir in ["", "qa-artifacts", ".task-base"] {
            used.push_str(&names(&self.ws.join(dir)).join("\n"));
        }
        let (mut tables, mut notes) = (String::new(), String::new());
        let mut doubted = false;
        for (name, text) in old {
            let lines: Vec<&str> = text.lines().collect();
            let rows = rows_of(name, text).map_err(unread)?;
            let open: Vec<&Row> = rows.iter().filter(|r| !r.finished()).collect();
            // the board itself as a writer left it: only what differs from the board that goes on is said or carried
            let written = name.starts_with(WRITTEN);
            for row in rows.iter().filter(|_| written) {
                let line = lines[row.line].trim();
                if on_board(&taken, row).is_some_and(|read| read.trim() != line) {
                    let how = format!("{which} holds the row as the close read it: set there what changed");
                    said.push(format!("{} of {name} was written as `{line}` while the close replaced the board; {how}", row.id));
                }
            }
            let mut section = Section::default();
            for row in &open {
                let mut line = lines[row.line].to_string();
                let same = on_board(&taken, row).is_some();
                if same && written {
                    continue;
                }
                if let Some(why) = row.doubt() {
                    said.push(format!("{} of {name} goes on as an open row: {why}", row.id));
                    doubted = true;
                }
                match taken.get(&row.id) {
                    Some(_) if same => {
                        let kept = "the row is not added again, its notes are";
                        said.push(format!("{} of {name} is already on {which} with the same text: {kept}", row.id));
                        continue;
                    }
                    Some(_) => {
                        let (id, new) = (&row.id, free_id(&row.id, &used));
                        used.push_str(&format!("\n{new}"));
                        line.replace_range(row.id_at..row.id_at + id.len(), &new);
                        notes.push_str(&format!("- {new} was {id} on {name}{EITHER} {id} may be of either task\n"));
                        said.push(format!("{id} of {name} is now {new} on {BOARD}"));
                        taken.insert(new, (row.task.clone(), line.clone()));
                    }
                    None => {
                        taken.insert(row.id.clone(), (row.task.clone(), line.clone()));
                    }
                }
                section.add(&lines, row, &line);
            }
            tables.push_str(&section.under(name));
            let theirs = naming(open.iter().map(|r| r.id.as_str()));
            let blocks = note_blocks(&lines);
            let last = |key: &str| blocks.iter().rposition(|(_, k, _)| k.as_deref() == Some(key));
            let newest = [last("resume"), last("hand-off")];
            for (n, (kind, key, body)) in blocks.iter().enumerate() {
                let body = body.join("\n");
                let passing = key.as_ref().is_some_and(|k| board::LATEST.contains(&k.as_str())) || body.contains("phase0:");
                let named = theirs.as_ref().is_some_and(|re| re.is_match(&body).unwrap_or(false));
                let held = ["held for user", "held for the user"].iter().any(|h| body.to_lowercase().contains(h));
                let Some(text) = body.strip_prefix("- ") else { continue };
                // a newer note of the running board would pass for the one that replaces it, so the key is not at its head
                let last = newest.contains(&Some(n)) && (named || held);
                let note = if last {
                    format!("- from {name}, {text}")
                } else if !passing && (*kind == Kind::Pinned || named || (held && text.starts_with("from 02_tasks"))) {
                    body.clone()
                } else {
                    if newest.contains(&Some(n)) {
                        said.push(format!("not carried, as it names no open row and holds nothing for the user: {name}: {text}"));
                    }
                    continue;
                };
                if !base.contains(&note) {
                    notes.push_str(&format!("{note}\n"));
                    let key = key.as_deref().filter(|_| last);
                    said.extend(key.map(|key| format!("the last {key} note of {name} goes on in the notes of {BOARD}")));
                }
            }
        }
        if doubted {
            said.push(format!("for the rows that go on as open though they may be over: {DOUBT_FIX}"));
        }
        if tables.is_empty() && notes.is_empty() {
            return Ok(base.to_string());
        }
        let lines: Vec<&str> = base.split_inclusive('\n').collect();
        let noted = lines.iter().position(|l| l.trim() == "## Notes");
        if let Some(at) = noted {
            notes = format!("{}\n{notes}{}", lines[at].trim_end(), lines[at + 1..].concat());
        }
        let first = lines.iter().position(|l| l.trim_start().starts_with('|') || l.trim() == "## Notes").unwrap_or(lines.len());
        let heading = lines.iter().take(first + 1).rposition(|l| l.starts_with("## "));
        let at = heading.unwrap_or(first);
        let (above, below) = (lines[..at].concat(), lines[at..noted.unwrap_or(lines.len())].concat());
        // a heading ends the carried sections, or the notes that stand above a board's rows when it had none
        let batch = if below.is_empty() || heading.is_some() { "" } else { "\n## This batch\n\n" };
        let above = above.trim_end();
        Ok(match noted {
            Some(_) if tables.is_empty() => format!("{}{notes}", lines[..noted.unwrap_or(0)].concat()),
            Some(_) => format!("{above}\n{tables}{}{below}{notes}", if batch.is_empty() { "\n" } else { batch }),
            None => format!("{above}\n{tables}\n## Notes\n{notes}{batch}{below}"),
        })
    }

    /// After the turning point: the boards `closing/` holds leave the workspace, then the entries named after their
    /// finished tasks, then `closing/` becomes the archive. An entry that cannot move stays and is named.
    fn finish(&mut self, state: &Path, said: &mut Vec<String>) -> Res<()> {
        let left = names(&self.closing);
        self.carried()?;
        let mut closed = Vec::new();
        for name in &left {
            let original = name.strip_prefix("running.").unwrap_or(name);
            let (copy, board) = (self.closing.join(name), self.ws.join(original));
            if !is_second_board(original) || !board.exists() {
                continue;
            }
            if std::fs::read(&copy).ok() != std::fs::read(&board).ok() {
                let why = "changed after its rows moved to 02_tasks.md; copy its new lines there, delete it, then run this again";
                return Err((1, format!("{} {why}", board.display())));
            }
            closed.push(board);
        }
        self.settle()?;
        for board in closed {
            self.change(&board, |p| std::fs::remove_file(p))?;
        }
        let staying = self.staying(&left)?;
        let named = |id: &str| naming([id]).is_some_and(|re| re.is_match(&staying).unwrap_or(true));
        let (mut finished, mut open) = (BTreeSet::new(), 0);
        for (name, text) in read_boards(&self.closing, true)? {
            let Ok(rows) = rows_of(&name, &text) else {
                said.push(format!("nothing of closing/{name} moves: its rows cannot be read any more"));
                open += 1;
                continue;
            };
            open += rows.iter().filter(|r| !r.finished()).count();
            finished.extend(rows.into_iter().filter(Row::finished).map(|r| r.id));
        }
        let everything = open == 0 && left.iter().any(|n| n == "running.all");
        let begun = left.iter().find(|n| n.starts_with("running.")).or(left.first());
        let begun = begun.and_then(|n| py::getmtime(&self.closing.join(n).to_string_lossy()).ok()).unwrap_or(0.0);
        let shared = ["qa-artifacts", ".task-base"];
        let (mut moves, mut stay) = (Vec::new(), Vec::new());
        let unnamed = |e: &std::fs::DirEntry| e.file_name().to_str().is_none();
        let unnamed = std::fs::read_dir(&self.ws).into_iter().flatten().flatten().filter(unnamed).count();
        let mut others = 0;
        let mut sort = |path: String, name: &str| match finished.iter().find(|id| belongs(task_part(name), id)) {
            Some(id) if named(id) => stay.push(format!("{path} (a board there names {id})")),
            None if !everything => others += 1,
            _ => moves.push(path),
        };
        for name in names(&self.ws).into_iter().filter(|n| !is_board(n)) {
            if shared.contains(&name.as_str()) {
                names(&self.ws.join(&name)).iter().for_each(|inside| sort(format!("{name}/{inside}"), inside));
            } else {
                sort(name.clone(), &name);
            }
        }
        for path in moves {
            self.take(&self.ws.join(&path), &self.closing.join(&path), begun, &path, &mut stay)?;
        }
        self.late(&mut stay)?;
        self.carried()?;
        let history = py::read_text_ignore(&state.join("memory/history.md").to_string_lossy()).unwrap_or_default();
        let mut at = py::now();
        let archive = loop {
            let name = format!("workspace_{}", stamp(at));
            if state.join(&name).symlink_metadata().is_err() && !history.contains(&name) {
                break name;
            }
            at += 60.0;
        };
        self.change(&self.closing.clone(), |p| std::fs::rename(p, state.join(&archive)))?;
        let _ = shared.iter().try_for_each(|f| std::fs::remove_dir(self.ws.join(f)));
        said.push(format!(
            "{} finished tasks went to {archive}, {open} open rows are on {BOARD}; name {archive} in the batch's entry in \
             memory/history.md now (dev-team references/team-paths.md §6): a later prune-archives deletes it",
            finished.len()
        ));
        if !stay.is_empty() {
            said.push(format!("left in the workspace: {}", stay.join(", ")));
        }
        if others > 0 {
            let rule = "an entry moves only when its name is that of a finished task of a closed board";
            said.push(format!("{others} more entries stay: {rule}; the rest goes with `all` once no row is open"));
        }
        if unnamed > 0 {
            said.push(format!("{unnamed} entries stay whose names are not UTF-8"));
        }
        Ok(())
    }

    /// What the turn took out of the board's place goes when it is the text the close read. Any other text was written
    /// up to the turn, or later through a handle opened before it: that board stays in the workspace as a second board
    /// and is named.
    fn late(&mut self, stay: &mut Vec<String>) -> Res<()> {
        let before = self.closing.join(BEFORE);
        if before.symlink_metadata().is_err() {
            return Ok(());
        }
        let copy = [BOARD.to_string(), format!("running.{BOARD}")].iter().map(|n| self.closing.join(n)).find(|p| p.exists());
        if copy.is_some_and(|copy| std::fs::read(copy).ok() == std::fs::read(&before).ok()) {
            return self.change(&before, |p| std::fs::remove_file(p));
        }
        let mut at = py::now();
        let name = loop {
            let name = format!("{WRITTEN}{}.md", stamp(at));
            if self.ws.join(&name).symlink_metadata().is_err() {
                break name;
            }
            at += 60.0;
        };
        self.change(&self.ws.join(&name), |p| swap::place(&before, p))?;
        let how = format!("run this again with {BOARD} as the last argument, which puts its open rows on {BOARD}");
        stay.push(format!("{name} (the board as it was written while the close replaced it: {how})"));
        Ok(())
    }

    /// What the workspace still says of tasks: the board that went on as it was before the close, the rows of the
    /// board now with the notes of IDs that changed, and any other board whole. Another note carried over keeps no task there.
    fn staying(&self, left: &[String]) -> Res<String> {
        let was = left.iter().filter(|n| n.starts_with("running.")).map(|n| self.closing.join(n));
        let text = |bytes: Vec<u8>| String::from_utf8_lossy(&bytes).into_owned();
        let mut staying: Vec<String> = was.filter_map(|p| std::fs::read(p).ok()).map(text).collect();
        for (name, text) in read_boards(&self.ws, true)? {
            if name == BOARD && task_rows(&text).is_ok() {
                let lines: Vec<&str> = text.lines().collect();
                staying.extend(board_rows(&lines).rows.iter().map(|r| lines[r.line].to_string()));
                staying.extend(lines.iter().filter(|l| l.starts_with("- ") && l.contains(EITHER)).map(|l| l.to_string()));
            } else {
                staying.push(text);
            }
        }
        Ok(staying.join("\n"))
    }

    /// Moves `from` to `to`, but for the files changed after the close began, which are the new batch's, and for what
    /// the system refuses to move: both stay and are named.
    fn take(&mut self, from: &Path, to: &Path, begun: f64, name: &str, stay: &mut Vec<String>) -> Res<()> {
        let Ok(meta) = from.symlink_metadata() else { return Ok(()) };
        if !meta.is_dir() {
            if py::mtime_of(&meta).unwrap_or(0.0) > begun {
                stay.push(format!("{name} (changed since the close began)"));
                return Ok(());
            }
        } else if to.exists() || newer_inside(from, begun) {
            for child in names(from) {
                self.take(&from.join(&child), &to.join(&child), begun, &format!("{name}/{child}"), stay)?;
            }
            let _ = std::fs::remove_dir(from);
            return Ok(());
        }
        self.change(to, |p| {
            std::fs::create_dir_all(p.parent().unwrap_or(p))?;
            std::fs::rename(from, p).or_else(|e| Ok(stay.push(format!("{name} ({e})"))))
        })
    }
}

fn newer_inside(dir: &Path, begun: f64) -> bool {
    std::fs::read_dir(dir).into_iter().flatten().flatten().any(|e| {
        let path = e.path();
        path.symlink_metadata().is_ok_and(|m| {
            if m.is_dir() { newer_inside(&path, begun) } else { py::mtime_of(&m).unwrap_or(0.0) > begun }
        })
    })
}

/// The line of the row with the ID and the task text of `row` on the board that goes on.
fn on_board<'a>(taken: &'a BTreeMap<String, (String, String)>, row: &Row) -> Option<&'a String> {
    taken.get(&row.id).filter(|(task, _)| *task == row.task).map(|(_, line)| line)
}

/// The rows of one board for the board that goes on, each under the header of its table.
#[derive(Default)]
struct Section {
    text: String,
    header: Option<usize>,
}

impl Section {
    fn add(&mut self, lines: &[&str], row: &Row, line: &str) {
        if self.header.replace(row.header) != Some(row.header) {
            let head = lines[row.header];
            let columns = head.trim().trim_matches('|').split('|').count();
            self.text.push_str(&format!("\n{head}\n|{}\n", "---|".repeat(columns)));
        }
        self.text.push_str(&format!("{line}\n"));
    }

    fn under(&self, name: &str) -> String {
        if self.text.is_empty() {
            return String::new();
        }
        format!("\n{CARRIED}{name}\n{}", self.text)
    }
}

/// What a row says apart from its ID: its task text, or its whole line without the ID in a table with no such column.
fn wording(row: &Row, line: &str) -> String {
    if row.task != line {
        return row.task.clone();
    }
    format!("{}{}", &line[..row.id_at], &line[row.id_at + row.id.len()..])
}

/// The open rows of the board copies in `dir` (a `closing/` or the archive it became) that are rows of no text in
/// `live`, as sections to paste into a board; empty when no row is missing. A row of a closed board whose ID the board
/// that went on had for another task took a new one, so only its wording finds it.
fn missing(dir: &Path, live: &[String]) -> String {
    let rows_in = |text: &str| -> Vec<(String, String)> {
        let lines: Vec<&str> = text.lines().collect();
        board_rows(&lines).rows.iter().map(|r| (r.id.clone(), wording(r, lines[r.line]))).collect()
    };
    let here: Vec<(String, String)> = live.iter().flat_map(|text| rows_in(text)).collect();
    let copy = |name: &str| String::from_utf8_lossy(&std::fs::read(dir.join(name)).unwrap_or_default()).into_owned();
    let copies: Vec<String> = names(dir).into_iter().filter(|n| is_board(n.strip_prefix("running.").unwrap_or(n))).collect();
    let ran: Vec<(String, String)> = copies.iter().filter(|n| n.starts_with("running.")).flat_map(|n| rows_in(&copy(n))).collect();
    let mut out = String::new();
    for name in &copies {
        let text = copy(name);
        let lines: Vec<&str> = text.lines().collect();
        let Ok(rows) = task_rows(&text) else { continue };
        let mut section = Section::default();
        for row in rows.iter().filter(|r| !r.finished()) {
            let said = wording(row, lines[row.line]);
            let renamed = !name.starts_with("running.") && ran.iter().any(|(id, text)| *id == row.id && *text != said);
            if !here.iter().any(|(id, text)| *text == said || (!renamed && *id == row.id)) {
                section.add(&lines, row, lines[row.line]);
            }
        }
        out.push_str(&section.under(name.strip_prefix("running.").unwrap_or(name)));
    }
    out
}

/// `lost-rows <archive> <TEAM_STATE>`: prints the open rows of the boards a close left in the archive that are on no
/// board of the workspace, of an unfinished close or of another archive, and fails then: a prune keeps that archive.
pub fn lost_rows(args: &[String]) -> i32 {
    let [archive, state] = args else { return 64 };
    let (archive, state) = (Path::new(archive), Path::new(state));
    if !names(archive).iter().any(|n| n.starts_with("running.")) {
        return 0;
    }
    let mut live = Vec::new();
    let others = names(state).into_iter().filter(|n| n == "workspace" || n == "closing" || n.starts_with("workspace_"));
    for dir in others.map(|n| state.join(n)).filter(|dir| dir != archive) {
        for name in names(&dir).into_iter().filter(|n| is_board(n.strip_prefix("running.").unwrap_or(n))) {
            live.push(String::from_utf8_lossy(&std::fs::read(dir.join(name)).unwrap_or_default()).into_owned());
        }
    }
    let missing = missing(archive, &live);
    print!("{missing}");
    i32::from(!missing.is_empty())
}

/// The next ID with the letters of `id` whose number nothing in `used` has.
fn free_id(id: &str, used: &str) -> String {
    let letters = id.trim_end_matches(|c: char| c.is_ascii_digit());
    let letters = if letters == id { format!("{id}-") } else { letters.to_string() };
    let whole = |at: &usize| !used[..*at].ends_with(|c: char| c.is_ascii_alphanumeric());
    let numbers = used.match_indices(&letters).map(|(at, _)| at).filter(whole).filter_map(|at| {
        let digits: String = used[at + letters.len()..].chars().take_while(char::is_ascii_digit).collect();
        digits.parse::<u64>().ok()
    });
    format!("{letters}{}", numbers.max().unwrap_or(1) + 1)
}
