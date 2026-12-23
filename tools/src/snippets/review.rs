//! `review-groups` (dev-team Phase 5): reads a `git diff -M` on stdin and splits one too large for a single reviewer
//! into groups of paths, each a run of neighbouring modules.

use serde_json::json;
use std::collections::BTreeMap;
use std::io::Read;

/// Bytes of diff in one group (~70k tokens): with callers and contracts, a much larger one takes its reviewer past
/// the ~250k tokens of COST-16 before it is done.
const LIMIT: usize = 250_000;
const WARN_AT: usize = 300_000;
const MAX_GROUPS: usize = 12;
/// A rough model of a reviewer's input-equivalent tokens (a cache read counts a tenth) over ~65 turns: a share for
/// the skill, brief and spec, and one per byte of diff (3.6 bytes a token, written once, then re-read).
const COST_PER_REVIEWER: f64 = 230_000.0;
const COST_PER_BYTE: f64 = 1.25;

#[derive(Default)]
struct Change {
    path: String,
    old: Option<String>,
    bytes: usize,
}

/// Neighbouring files that stay in one group.
struct Unit {
    files: usize,
    bytes: usize,
}

fn is_lock(path: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or(path);
    [".lock", "-lock.json", "-lock.yaml", ".lockb", "go.sum"]
        .iter()
        .any(|end| name.ends_with(end))
}

/// A path as git prints it: one with a quote, backslash or control character is quoted with C escapes.
fn unquote(name: &str) -> String {
    let Some(inner) = name.strip_prefix('"').and_then(|n| n.strip_suffix('"')) else {
        return name.to_string();
    };
    let mut out = Vec::new();
    let mut rest = inner.bytes().peekable();
    while let Some(byte) = rest.next() {
        if byte != b'\\' {
            out.push(byte);
            continue;
        }
        out.push(match rest.next().unwrap_or(b'\\') {
            b'a' => 7,
            b'b' => 8,
            b't' => b'\t',
            b'n' => b'\n',
            b'v' => 11,
            b'f' => 12,
            b'r' => b'\r',
            first @ b'0'..=b'7' => (0..2).fold(first - b'0', |value, _| {
                match rest.next_if(|b| (b'0'..=b'7').contains(b)) {
                    Some(digit) => value.wrapping_mul(8).wrapping_add(digit - b'0'),
                    None => value,
                }
            }),
            other => other,
        });
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// The changed files with their bytes of diff; a lock file counts as nothing, since nobody reads it line by line.
fn changes(diff: &str) -> Vec<Change> {
    let mut out: Vec<Change> = Vec::new();
    for line in diff.split_inclusive('\n') {
        let text = line.trim_end_matches('\n');
        if let Some(names) = text.strip_prefix("diff --git ") {
            // `a/<path> b/<path>`; the two differ only in a rename, whose own lines follow
            let half = unquote(names.get(..names.len() / 2).unwrap_or(names));
            out.push(Change {
                path: half.strip_prefix("a/").unwrap_or(&half).to_string(),
                ..Change::default()
            });
        }
        let Some(change) = out.last_mut() else {
            continue;
        };
        if let Some(old) = text.strip_prefix("rename from ") {
            change.old = Some(unquote(old));
        } else if let Some(new) = text.strip_prefix("rename to ") {
            change.path = unquote(new);
        }
        change.bytes += line.len();
    }
    for change in out.iter_mut().filter(|c| is_lock(&c.path)) {
        change.bytes = 0;
    }
    out
}

/// The entry of `dir` that holds the first of `files` (sorted, all inside `dir`), and how many of them it holds.
fn first_entry<T>(dir: &str, files: &[(&str, T)]) -> (String, usize) {
    let path = files[0].0;
    let skip = if dir.is_empty() { 0 } else { dir.len() + 1 };
    match path[skip..].find('/') {
        Some(end) => {
            let inside = &path[..=skip + end];
            let count = files
                .iter()
                .take_while(|(f, _)| f.starts_with(inside))
                .count();
            (path[..skip + end].to_string(), count)
        }
        None => (path.to_string(), 1),
    }
}

/// Each directory whole when it fits one reviewer, else its parts.
fn units(dir: &str, mut files: &[(&str, usize)], out: &mut Vec<Unit>) {
    while !files.is_empty() {
        let (entry, count) = first_entry(dir, files);
        let (own, after) = files.split_at(count);
        let bytes = own.iter().map(|(_, b)| b).sum();
        if bytes > LIMIT && entry != own[0].0 {
            units(&entry, own, out);
        } else {
            out.push(Unit {
                files: count,
                bytes,
            });
        }
        files = after;
    }
}

/// The group number of each unit.
fn pack(units: &[Unit], cap: usize) -> Vec<usize> {
    let (mut group, mut used) = (0, 0);
    units
        .iter()
        .map(|unit| {
            if used > 0 && used + unit.bytes > cap {
                group += 1;
                used = 0;
            }
            used += unit.bytes;
            group
        })
        .collect()
}

/// The shortest paths that hold every changed file of a group and none of another group.
fn cover(dir: &str, mut files: &[(&str, usize)], out: &mut [Vec<String>]) {
    while !files.is_empty() {
        let (entry, count) = first_entry(dir, files);
        let (own, after) = files.split_at(count);
        if own.iter().all(|(_, group)| *group == own[0].1) {
            out[own[0].1].push(entry);
        } else {
            cover(&entry, own, out);
        }
        files = after;
    }
}

pub fn review_groups() -> i32 {
    let mut raw = Vec::new();
    if std::io::stdin().read_to_end(&mut raw).is_err() {
        return 2;
    }
    let changes = changes(&String::from_utf8_lossy(&raw));
    let mut sizes: BTreeMap<&str, usize> = BTreeMap::new();
    for change in &changes {
        *sizes.entry(&change.path).or_default() += change.bytes;
    }
    let files: Vec<(&str, usize)> = sizes.into_iter().collect();
    let total: usize = files.iter().map(|(_, b)| b).sum();
    let mut parts = Vec::new();
    units("", &files, &mut parts);
    let mut cap = LIMIT;
    let mut numbers = pack(&parts, cap);
    while numbers.last().is_some_and(|last| *last >= MAX_GROUPS) {
        cap += cap / 20;
        numbers = pack(&parts, cap);
    }
    let count = numbers.last().map_or(1, |last| last + 1);
    let mut kb = vec![0; count];
    let mut held = vec![0; count];
    let mut owner: BTreeMap<&str, usize> = BTreeMap::new();
    let mut names = files.iter().map(|(name, _)| *name);
    for (unit, group) in parts.iter().zip(&numbers) {
        kb[*group] += unit.bytes;
        held[*group] += unit.files;
        owner.extend(names.by_ref().take(unit.files).map(|name| (name, *group)));
    }
    let about = format!("{} KB of diff in {} file(s)", total / 1000, files.len());
    if count < 2 {
        println!("review-groups: 1 group, {about}: pass no `groups`");
    } else {
        // git shows a rename as one only to a reader whose paths hold both names
        for change in &changes {
            if let Some(old) = &change.old {
                let group = owner[change.path.as_str()];
                owner.entry(old).or_insert(group);
            }
        }
        let owned: Vec<(&str, usize)> = owner.into_iter().collect();
        let mut paths = vec![Vec::new(); count];
        cover("", &owned, &mut paths);
        let rows: Vec<_> = (0..count)
            .map(|i| json!({"paths": paths[i], "files": held[i], "kb": kb[i] / 1000}))
            .collect();
        println!("review-groups: {count} groups, {about}");
        println!("{}", json!(rows));
    }
    let largest = kb.iter().max().copied().unwrap_or(0);
    if largest > WARN_AT {
        println!(
            "review-groups: WARNING: up to {} KB for one reviewer, meant for about {} KB: name generated and data files in \
             the scope as not to be read, and expect files in `notReviewed`",
            largest / 1000,
            LIMIT / 1000
        );
    }
    let cost = count as f64 * COST_PER_REVIEWER + total as f64 * COST_PER_BYTE;
    println!(
        "cost: an estimate of {:.1}M input-equivalent tokens per dimension ({count} reviewer{}), before follow-ups and \
         verifiers",
        cost / 1e6,
        if count == 1 { "" } else { "s" }
    );
    0
}
