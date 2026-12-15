use crate::{has_ext, read, walk, Checker};
use fancy_regex::Regex;
use std::collections::{BTreeSet, HashMap};
use std::path::{Path, PathBuf};

const BUDGETS: [(&str, usize); 2] = [
    ("skills/dev-team/SKILL.md", 72_000),
    ("skills/dev-team/references/rule-packs.md", 46_000),
];
const BUDGET_AGENT: usize = 8_000;
const BUDGET_SKILL: usize = 20_000;
const BUDGET_REFERENCE: usize = 40_000;
const DESCRIPTION_MAX: usize = 260;
const SHARED_OK: [&str; 3] = [
    "applies only when the tools",
    "without them nothing in this section applies",
    "team files go only there",
];

fn re(pattern: &str) -> Regex {
    Regex::new(pattern).expect("check-plugin pattern")
}

/// Group 1 (and 2, when present) of every match.
fn groups(re: &Regex, text: &str) -> Vec<(String, String)> {
    re.captures_iter(text)
        .filter_map(Result::ok)
        .map(|c| {
            let g = |i| c.get(i).map(|m| m.as_str().to_string()).unwrap_or_default();
            (g(1), g(2))
        })
        .collect()
}

fn rel(c: &Checker, path: &Path) -> String {
    path.strip_prefix(&c.root)
        .unwrap_or(path)
        .display()
        .to_string()
}

/// Section labels of a file: '7' for '## 7. Checks', '4a' for '## 4a. ...'.
fn headings(path: &Path) -> BTreeSet<String> {
    groups(&re(r"(?m)^## (\d+[a-z]?)\."), &read(path))
        .into_iter()
        .map(|g| g.0)
        .collect()
}

/// Count of top-level numbered items in a '## <section>.' block, or in '## Checks ...' for "checks".
fn numbered_items(path: &Path, section: &str) -> usize {
    let text = read(path);
    let start = if section == "checks" {
        "## Checks".to_string()
    } else {
        format!("## {section}.")
    };
    let lines: Vec<&str> = text.split('\n').collect();
    let Some(at) = lines.iter().position(|l| l.starts_with(&start)) else {
        return 0;
    };
    let item = re(r"^\d+\. ");
    lines[at + 1..]
        .iter()
        .take_while(|l| !l.starts_with("## "))
        .filter(|l| item.is_match(l).unwrap_or(false))
        .count()
}

struct Refs {
    by_name: HashMap<String, Vec<PathBuf>>,
}

impl Refs {
    /// A referenced file: next to the source skill first, then anywhere under skills/.
    fn resolve(&self, name: &str, source: &Path) -> Option<PathBuf> {
        let parent = source.parent()?;
        let mut bases = vec![parent.to_path_buf(), parent.join("references")];
        if let Some(grand) = parent.parent() {
            bases.push(grand.join("references"));
        }
        for base in bases {
            if base.join(name).is_file() {
                return Some(base.join(name));
            }
        }
        self.by_name.get(name).and_then(|v| v.first().cloned())
    }
}

/// Checks the docs; returns the doc count and the rule packs with their check counts, in registry order.
pub fn check(c: &mut Checker) -> (usize, Vec<(String, usize)>) {
    let root = c.root.clone();
    let skills = c.skills();
    let registry = skills
        .join("dev-team")
        .join("references")
        .join("rule-packs.md");
    let agents_dir = root.join("agents");

    let agent_files: Vec<PathBuf> = walk(&agents_dir)
        .into_iter()
        .filter(|p| p.parent() == Some(agents_dir.as_path()) && has_ext(p, "md"))
        .collect();
    let skill_files = walk(&skills);
    let mut docs: Vec<PathBuf> = agent_files.clone();
    docs.extend(skill_files.iter().filter(|p| has_ext(p, "md")).cloned());
    docs.sort();
    let mut all_docs = docs.clone();
    all_docs.push(root.join("README.md"));
    all_docs.push(root.join(".claude").join("CLAUDE.md"));

    let mut sorted_skill_files = skill_files.clone();
    sorted_skill_files.sort();
    let mut by_name: HashMap<String, Vec<PathBuf>> = HashMap::new();
    for p in &sorted_skill_files {
        if p.parent()
            .and_then(Path::file_name)
            .is_some_and(|n| n == "references")
        {
            by_name
                .entry(p.file_name().unwrap().to_string_lossy().into_owned())
                .or_default()
                .push(p.clone());
        }
    }
    let refs = Refs { by_name };
    let skill_names: BTreeSet<String> = sorted_skill_files
        .iter()
        .filter(|p| {
            p.file_name().is_some_and(|n| n == "SKILL.md")
                && p.parent().and_then(Path::parent) == Some(skills.as_path())
        })
        .filter_map(|p| {
            p.parent()
                .and_then(Path::file_name)
                .map(|n| n.to_string_lossy().into_owned())
        })
        .collect();
    let agent_names: BTreeSet<String> = agent_files
        .iter()
        .filter_map(|p| p.file_stem().map(|s| s.to_string_lossy().into_owned()))
        .collect();

    // file and section references
    let ref_re = re(r"references/([\w.-]+\.(?:md|sh|mjs|js|py))");
    let bin_re = re(r"\$TEAM_BIN/([\w.-]+\.(?:sh|mjs|js|py))");
    let sec_re = re(r"`?([\w-]+\.md)`? §(\d+[a-z]?)");
    for path in &all_docs {
        let text = read(path);
        let names: BTreeSet<String> = groups(&ref_re, &text).into_iter().map(|g| g.0).collect();
        for name in names {
            if !refs.by_name.contains_key(&name) {
                c.problem(path, format!("references/{name} does not exist"));
            }
        }
        let names: BTreeSet<String> = groups(&bin_re, &text).into_iter().map(|g| g.0).collect();
        for name in names {
            if !c.tools_dir().join(&name).is_file() {
                c.problem(
                    path,
                    format!(
                        "$TEAM_BIN/{name} does not exist in skills/project-profiling/references"
                    ),
                );
            }
        }
        let pairs: BTreeSet<(String, String)> = groups(&sec_re, &text).into_iter().collect();
        for (name, section) in pairs {
            match refs.resolve(&name, path) {
                None => c.problem(path, format!("{name} §{section}: file not found")),
                Some(target) if !headings(&target).contains(&section) => {
                    let t = rel(c, &target);
                    c.problem(
                        path,
                        format!("{name} §{section}: no '## {section}.' heading in {t}"),
                    )
                }
                _ => {}
            }
        }
    }

    // namespaced skill / agent names
    let ns_re = re(r"ai-dev-team:([a-z][a-z0-9-]+)");
    for path in &all_docs {
        let names: BTreeSet<String> = groups(&ns_re, &read(path))
            .into_iter()
            .map(|g| g.0)
            .collect();
        for name in names {
            if !skill_names.contains(&name) && !agent_names.contains(&name) {
                c.problem(
                    path,
                    format!("ai-dev-team:{name} is neither a skill nor an agent"),
                );
            }
        }
    }

    // rule packs
    let mut packs: Vec<(String, usize)> = Vec::new();
    let row_re = re(r"(?m)^\| `([A-Z][A-Z0-9]*)` \|(.*)\|$");
    let md_re = re(r"`([\w./-]+\.md)`");
    let num_re = re(r"§(\d+)");
    let range_re = re(r"§(\d+)–§(\d+)");
    let section_re = re(r"§(\d+[a-z]?)");
    let named_re = re(r"`([\w-]+\.md)`");
    for (pack, rest) in groups(&row_re, &read(&registry)) {
        let cells: Vec<&str> = rest.split('|').map(str::trim).collect();
        if cells.len() < 3 {
            c.problem(
                &registry,
                format!("pack {pack}: the row needs applies-when, must-read and checks cells"),
            );
            set_pack(&mut packs, &pack, 0);
            continue;
        }
        let (must_read, checks) = (cells[1], cells[2]);
        let listed: Vec<String> = groups(&md_re, must_read).into_iter().map(|g| g.0).collect();
        for r in &listed {
            if !skills.join(r).is_file() {
                c.problem(
                    &registry,
                    format!("pack {pack}: must-read {r} does not exist"),
                );
            }
        }
        let files: Vec<PathBuf> = listed
            .iter()
            .map(|r| skills.join(r))
            .filter(|p| p.is_file())
            .collect();
        let first = |re: &Regex| groups(re, checks).into_iter().next();
        let count = if checks.contains("this file") || must_read.contains("this file") {
            first(&num_re)
                .map(|(s, _)| numbered_items(&registry, &s))
                .unwrap_or(0)
        } else if let Some((a, b)) = first(&range_re) {
            // a pack of whole sections (`ABUSE-3` = §3): the range in the registry, every heading in it present
            let (lo, hi): (u64, u64) = (a.parse().unwrap_or(1), b.parse().unwrap_or(0));
            match files.last() {
                Some(last) => {
                    let have = headings(last);
                    if (lo..=hi).all(|n| have.contains(&n.to_string())) {
                        hi as usize
                    } else {
                        0
                    }
                }
                None => 0,
            }
        } else {
            let section = first(&section_re)
                .map(|g| g.0)
                .unwrap_or_else(|| "checks".into());
            let target = match first(&named_re) {
                Some((name, _)) => refs.resolve(&name, &registry),
                None => files.last().cloned(),
            };
            target.map(|t| numbered_items(&t, &section)).unwrap_or(0)
        };
        if count == 0 {
            c.problem(
                &registry,
                format!("pack {pack}: no numbered checks found ({checks})"),
            );
        }
        set_pack(&mut packs, &pack, count);
    }

    // rule IDs
    let id_re = re(r"\b([A-Z][A-Z0-9]{2,7})-(\d+)\b");
    for path in &all_docs {
        let ids: BTreeSet<(String, String)> = groups(&id_re, &read(path)).into_iter().collect();
        for (pack, number) in ids {
            if let Some((_, max)) = packs.iter().find(|(p, _)| *p == pack) {
                let ok = number.parse::<usize>().is_ok_and(|n| n >= 1 && n <= *max);
                if !ok {
                    c.problem(
                        path,
                        format!("rule {pack}-{number} does not exist (pack has {max} checks)"),
                    );
                }
            }
        }
    }

    // frontmatter
    let name_re = re(r"(?m)^name: (.+)$");
    let mut fm: Vec<PathBuf> = agent_files.clone();
    fm.extend(skill_names.iter().map(|n| skills.join(n).join("SKILL.md")));
    for path in &fm {
        let expected = if path.parent() == Some(agents_dir.as_path()) {
            path.file_stem().unwrap().to_string_lossy().into_owned()
        } else {
            path.parent()
                .and_then(Path::file_name)
                .unwrap()
                .to_string_lossy()
                .into_owned()
        };
        let got = groups(&name_re, &read(path))
            .into_iter()
            .next()
            .map(|g| g.0.trim().to_string());
        if got.as_deref() != Some(expected.as_str()) {
            c.problem(path, format!("frontmatter name should be '{expected}'"));
        }
    }

    // compact context — size budgets, short descriptions, no sentence stated in two files
    let head_re = re(r"(?s)\A---\n(.*?)\n---");
    let desc_re = re(r"(?m)^description:\s*(.*)$");
    for path in &docs {
        let r = rel(c, path);
        let limit = BUDGETS
            .iter()
            .find(|(p, _)| *p == r)
            .map(|b| b.1)
            .unwrap_or(if r.starts_with("agents/") {
                BUDGET_AGENT
            } else if path.file_name().is_some_and(|n| n == "SKILL.md") {
                BUDGET_SKILL
            } else {
                BUDGET_REFERENCE
            });
        let size = std::fs::metadata(path)
            .map(|m| m.len() as usize)
            .unwrap_or(0);
        if size > limit {
            c.problem(
                path,
                format!(
                    "{size} bytes, over the {limit}-byte budget: move trigger-only text to a reference or replace \
                     restated rules with their check ID"
                ),
            );
        }
        let text = read(path);
        if let Some((front, _)) = groups(&head_re, &text).into_iter().next() {
            if let Some((desc, _)) = groups(&desc_re, &front).into_iter().next() {
                let n = desc.chars().count();
                if n > DESCRIPTION_MAX {
                    c.problem(path, format!("description is {n} chars, over {DESCRIPTION_MAX} (loaded in every session)"));
                }
            }
        }
    }
    let code_re = re(r"`[^`]*`");
    let split_re = re(r"(?<=[.;:])\s+|\n");
    let mut seen: HashMap<String, PathBuf> = HashMap::new();
    for path in &docs {
        let text = code_re.replace_all(&read(path), "x").into_owned();
        for sentence in split(&split_re, &text) {
            let lower: String = sentence
                .to_lowercase()
                .chars()
                .filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == ' ')
                .collect();
            let words: Vec<&str> = lower.split_whitespace().collect();
            let key = words.join(" ");
            if words.len() < 12
                || SHARED_OK
                    .iter()
                    .any(|s| key.starts_with(s) || key.contains(s))
            {
                continue;
            }
            match seen.get(&key) {
                Some(first) if first != path => {
                    let f = rel(c, first);
                    c.problem(
                        path,
                        format!(
                            "sentence also in {f} — keep one copy, point to it: {}",
                            crate::repr(&crate::head(&key, 80))
                        ),
                    );
                }
                Some(_) => {}
                None => {
                    seen.insert(key, path.clone());
                }
            }
        }
    }

    (docs.len(), packs)
}

fn set_pack(packs: &mut Vec<(String, usize)>, pack: &str, count: usize) {
    match packs.iter_mut().find(|(p, _)| p == pack) {
        Some(entry) => entry.1 = count,
        None => packs.push((pack.to_string(), count)),
    }
}

fn split<'t>(re: &Regex, text: &'t str) -> Vec<&'t str> {
    let mut out = Vec::new();
    let mut last = 0;
    for m in re.find_iter(text).filter_map(Result::ok) {
        out.push(&text[last..m.start()]);
        last = m.end();
    }
    out.push(&text[last..]);
    out
}
