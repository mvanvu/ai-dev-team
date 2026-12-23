//! `review-groups <max>` (dev-team Phase 5): reads a `git diff` on stdin and splits one too large for a single
//! reviewer into groups of paths, each a run of neighbouring modules.

use super::arg;
use serde_json::json;
use std::collections::BTreeMap;
use std::io::Read;

/// Bytes of diff one reviewer reads (~55k tokens), so callers and contracts still fit its context.
const LIMIT: usize = 200_000;
const MAX_GROUPS: usize = 4;

struct Unit {
    path: String,
    files: usize,
    bytes: usize,
}

fn is_lock(path: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or(path);
    [".lock", "-lock.json", "-lock.yaml", ".lockb", "go.sum"]
        .iter()
        .any(|end| name.ends_with(end))
}

/// Bytes of diff per file. The header repeats one path (`a/<path> b/<path>`), as the diff is taken without renames;
/// a lock file counts as nothing, since nobody reads it line by line.
fn sizes(diff: &str) -> BTreeMap<String, usize> {
    let mut out = BTreeMap::new();
    let mut path = String::new();
    for line in diff.split_inclusive('\n') {
        if let Some(names) = line.strip_prefix("diff --git ") {
            let names = names.trim_end_matches(['\n', '\r']);
            let half = names.get(..names.len() / 2).unwrap_or(names);
            path = match half.strip_prefix('"') {
                Some(quoted) => quoted.trim_end_matches('"').to_string(),
                None => half.to_string(),
            };
            path = path.strip_prefix("a/").unwrap_or(&path).to_string();
            out.insert(path.clone(), 0);
        }
        if let Some(bytes) = out.get_mut(&path) {
            if !is_lock(&path) {
                *bytes += line.len();
            }
        }
    }
    out
}

/// The whole directory `dir` when it fits one reviewer, else its parts.
fn units(dir: &str, files: &[(&String, &usize)], out: &mut Vec<Unit>) {
    let prefix = if dir.is_empty() {
        String::new()
    } else {
        format!("{dir}/")
    };
    let mut rest = files;
    while let Some((first, _)) = rest.first() {
        let inner = &first[prefix.len()..];
        let (path, take) = match inner.split_once('/') {
            Some((child, _)) => {
                let path = format!("{prefix}{child}");
                let inside = format!("{path}/");
                let take = rest.iter().take_while(|(f, _)| f.starts_with(&inside)).count();
                (path, take)
            }
            None => (first.to_string(), 1),
        };
        let (own, after) = rest.split_at(take);
        let bytes = own.iter().map(|(_, b)| **b).sum();
        if bytes > LIMIT && path != **first {
            units(&path, own, out);
        } else {
            out.push(Unit {
                path,
                files: take,
                bytes,
            });
        }
        rest = after;
    }
}

fn pack(units: &[Unit], cap: usize) -> Vec<Vec<&Unit>> {
    let mut groups: Vec<Vec<&Unit>> = Vec::new();
    let mut used = 0;
    for unit in units {
        match groups.last_mut() {
            Some(group) if used + unit.bytes <= cap => group.push(unit),
            _ => {
                groups.push(vec![unit]);
                used = 0;
            }
        }
        used += unit.bytes;
    }
    groups
}

pub fn review_groups(args: &[String]) -> i32 {
    let usage = "review-groups <max>";
    let max = match arg(args, 0, usage) {
        Ok(m) => m,
        Err(c) => return c,
    };
    let Ok(max) = max.parse::<usize>() else {
        eprintln!("review-groups: <max> must be a number, got {max}");
        return 64;
    };
    let mut raw = Vec::new();
    if std::io::stdin().read_to_end(&mut raw).is_err() {
        return 2;
    }
    let sizes = sizes(&String::from_utf8_lossy(&raw));
    let total: usize = sizes.values().sum();
    let files: Vec<(&String, &usize)> = sizes.iter().collect();
    let mut parts = Vec::new();
    units("", &files, &mut parts);
    let mut cap = LIMIT.max(total.div_ceil(max.clamp(1, MAX_GROUPS)));
    let mut groups = pack(&parts, cap);
    while groups.len() > max.clamp(1, MAX_GROUPS) {
        cap += cap / 20;
        groups = pack(&parts, cap);
    }
    let about = format!("{} KB of diff in {} file(s)", total / 1000, files.len());
    if total <= LIMIT || groups.len() < 2 {
        println!("review-groups: 1 group, {about}: pass no `groups`");
        return 0;
    }
    println!("review-groups: {} groups, {about}", groups.len());
    let rows: Vec<_> = groups
        .iter()
        .map(|group| {
            json!({
                "paths": group.iter().map(|u| u.path.as_str()).collect::<Vec<_>>(),
                "files": group.iter().map(|u| u.files).sum::<usize>(),
                "kb": group.iter().map(|u| u.bytes).sum::<usize>() / 1000,
            })
        })
        .collect();
    println!("{}", json!(rows));
    0
}
