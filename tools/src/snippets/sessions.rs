//! Readers of Claude Code's session transcripts: `agent-context <dir> <minutes>` (each recent agent's context size)
//! and `run-cost <dir> <since>` (token use per session, agent, task and model).

use super::{arg, py};
use fancy_regex::Regex;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::io::Write;

/// Claude Code names a project's folder after its path with every character but a letter or digit turned into "-".
fn project_dir(dir: &str) -> String {
    let base =
        py::expanduser(&std::env::var("CLAUDE_CONFIG_DIR").unwrap_or_else(|_| "~/.claude".into()));
    let slug: String = py::abspath(dir)
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '-' })
        .collect();
    py::join(&py::join(&base, "projects"), &slug)
}

/// `glob(<folder>/<prefix>*.jsonl)` sorted by modification time.
fn transcripts(folder: &str, prefix: &str) -> Vec<String> {
    let mut found: Vec<String> = std::fs::read_dir(folder)
        .map(|rd| {
            rd.filter_map(|e| e.ok())
                .map(|e| e.file_name().to_string_lossy().into_owned())
                .filter(|n| !n.starts_with('.') && n.starts_with(prefix) && n.ends_with(".jsonl"))
                .map(|n| format!("{folder}/{n}"))
                .collect()
        })
        .unwrap_or_default();
    found.sort();
    let mut keyed: Vec<(f64, String)> = found.into_iter().map(|f| (py::mtime(&f), f)).collect();
    keyed.sort_by(|a, b| a.0.total_cmp(&b.0));
    keyed.into_iter().map(|(_, f)| f).collect()
}

fn stem(path: &str) -> &str {
    &path[..path.len() - ".jsonl".len()]
}

fn has_agents(session: &str) -> bool {
    std::fs::metadata(format!("{}/subagents", stem(session))).is_ok_and(|m| m.is_dir())
}

/// The transcripts of a session's agents, those of its Workflow runs (`subagents/workflows/<run>/`) last.
fn agent_logs(session: &str) -> Vec<String> {
    let sub = format!("{}/subagents", stem(session));
    let mut found = transcripts(&sub, "agent-");
    let mut runs: Vec<String> = std::fs::read_dir(format!("{sub}/workflows"))
        .map(|rd| {
            rd.filter_map(|e| e.ok())
                .map(|e| e.path().to_string_lossy().into_owned())
                .collect()
        })
        .unwrap_or_default();
    runs.sort();
    found.extend(runs.iter().flat_map(|run| transcripts(run, "agent-")));
    found
}

fn in_workflow(log: &str) -> bool {
    log.contains("/subagents/workflows/")
}

/// The newest leader session: the newest one that spawned agents (a later session without agents is not the run).
fn leaders(sessions: &[String]) -> Vec<String> {
    let with: Vec<String> = sessions.iter().filter(|s| has_agents(s)).cloned().collect();
    if with.is_empty() {
        sessions.to_vec()
    } else {
        with
    }
}

fn read_meta(path: &str) -> Option<Value> {
    serde_json::from_str(&std::fs::read_to_string(format!("{}.meta.json", stem(path))).ok()?).ok()
}

fn int(v: Option<&Value>) -> i64 {
    v.and_then(|v| v.as_i64().or_else(|| v.as_f64().map(|f| f as i64)))
        .unwrap_or(0)
}

fn assistant_usage(o: &Value) -> Option<(&Value, &Value)> {
    let m = o.get("message")?;
    (m.get("role").and_then(Value::as_str) == Some("assistant") && py::truthy(m.get("usage")))
        .then(|| (m, &m["usage"]))
}

pub fn agent_context(args: &[String]) -> i32 {
    let usage = "agent-context <project dir> <minutes>";
    let (dir, minutes_text) = match (arg(args, 0, usage), arg(args, 1, usage)) {
        (Ok(d), Ok(m)) => (d, m),
        (Err(c), _) | (_, Err(c)) => return c,
    };
    let Ok(minutes) = minutes_text.trim().parse::<f64>() else {
        eprintln!(
            "agent-context: minutes must be a number, got {}",
            py::repr(minutes_text)
        );
        return 64;
    };
    let proj = project_dir(dir);
    let sessions = transcripts(&proj, "");
    if sessions.is_empty() {
        println!("agent-context: no sessions under {proj}");
        return 64;
    }
    let leader = leaders(&sessions).pop().unwrap_or_default();
    let now = py::now_secs();
    let stdout = std::io::stdout();
    let mut so = stdout.lock();
    let mut rows = 0;
    for f in agent_logs(&leader) {
        let age_s = now - py::mtime(&f);
        if age_s > minutes * 60.0 {
            continue;
        }
        let mut desc = read_meta(&f)
            .and_then(|m| m.get("description").map(py::py_str))
            .unwrap_or_default();
        if in_workflow(&f) {
            desc = format!("workflow {desc}");
        }
        let text = String::from_utf8_lossy(&std::fs::read(&f).unwrap_or_default()).into_owned();
        let (mut ctx, mut turns) = (0i64, 0);
        for line in text.lines() {
            let Ok(o) = serde_json::from_str::<Value>(line) else {
                continue;
            };
            if let Some((_, u)) = assistant_usage(&o) {
                turns += 1;
                ctx = int(u.get("input_tokens"))
                    + int(u.get("cache_read_input_tokens"))
                    + int(u.get("cache_creation_input_tokens"));
            }
        }
        let flag = if ctx >= 250_000 {
            " HANDOVER"
        } else if ctx >= 200_000 {
            " NOTES"
        } else {
            ""
        };
        let name = py::basename(&f);
        let id = &name["agent-".len()..name.len() - ".jsonl".len()];
        let _ = writeln!(
            so,
            "agent-context {id} {}k turns={turns} idle={}m {desc}{flag}",
            ctx.div_euclid(1000),
            (age_s / 60.0) as i64
        );
        rows += 1;
    }
    let _ = writeln!(
        so,
        "agent-context summary: {rows} agent(s) active in the last {} min",
        minutes as i64
    );
    0
}

#[derive(Default, Clone)]
struct Tally {
    input: i64,
    cache_w: i64,
    cache_r: i64,
    out: i64,
    turns: i64,
    models: BTreeSet<String>,
    first: Option<f64>,
    last: Option<f64>,
}

impl Tally {
    fn add(&mut self, r: &Tally) {
        self.input += r.input;
        self.cache_w += r.cache_w;
        self.cache_r += r.cache_r;
        self.out += r.out;
        self.turns += r.turns;
        self.models.extend(r.models.iter().cloned());
        if let Some(f) = r.first {
            self.first = Some(self.first.map_or(f, |x| x.min(f)));
        }
        if let Some(l) = r.last {
            self.last = Some(self.last.map_or(l, |x| x.max(l)));
        }
    }
}

fn stamp(o: &Value) -> Option<f64> {
    let text = match o.get("timestamp") {
        None => String::new(),
        Some(Value::String(s)) => s.replace('Z', "+00:00"),
        Some(_) => return None,
    };
    py::parse_iso(&text).map(|t| t.epoch())
}

/// Streamed replies repeat one message id per content block with the same usage: each id counts once.
fn tally(path: &str, t0: Option<f64>) -> Tally {
    let text = String::from_utf8_lossy(&std::fs::read(path).unwrap_or_default()).into_owned();
    let mut order: Vec<String> = Vec::new();
    let mut seen: HashMap<String, (Value, Option<f64>)> = HashMap::new();
    for line in text.lines() {
        let Ok(o) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        let Some((m, _)) = assistant_usage(&o) else {
            continue;
        };
        if m.get("model").and_then(Value::as_str) == Some("<synthetic>") {
            continue;
        }
        let ts = stamp(&o);
        if let (Some(t0), Some(ts)) = (t0, ts) {
            if ts < t0 {
                continue;
            }
        }
        let id = if py::truthy(m.get("id")) {
            m.get("id")
        } else {
            o.get("uuid")
        };
        let key = id.map_or_else(|| "null".to_string(), Value::to_string);
        if !seen.contains_key(&key) {
            order.push(key.clone());
        }
        seen.insert(key, (m.clone(), ts));
    }
    let mut r = Tally::default();
    for key in order {
        let (m, ts) = &seen[&key];
        let u = &m["usage"];
        r.input += int(u.get("input_tokens"));
        r.cache_w += int(u.get("cache_creation_input_tokens"));
        r.cache_r += int(u.get("cache_read_input_tokens"));
        r.out += int(u.get("output_tokens"));
        r.turns += 1;
        r.models
            .insert(m.get("model").map_or_else(|| "?".to_string(), py::py_str));
        if let Some(ts) = *ts {
            r.first = Some(r.first.map_or(ts, |x| x.min(ts)));
            r.last = Some(r.last.map_or(ts, |x| x.max(ts)));
        }
    }
    r
}

fn k(n: i64) -> String {
    if n < 10_000_000 {
        format!("{:.0}k", n as f64 / 1000.0)
    } else {
        format!("{:.1}M", n as f64 / 1_000_000.0)
    }
}

fn row(label: &str, r: &Tally) -> String {
    let wall = match (r.first, r.last) {
        (Some(f), Some(l)) => ((l - f) / 60.0).floor() as i64,
        _ => 0,
    };
    format!(
        "{label:<48} in={} cache_w={} cache_r={} out={} turns={} wall={wall}m",
        k(r.input),
        k(r.cache_w),
        k(r.cache_r),
        k(r.out),
        r.turns
    )
}

pub fn run_cost(args: &[String]) -> i32 {
    let usage = "run-cost <project dir> [since]";
    let dir = match arg(args, 0, usage) {
        Ok(d) => d,
        Err(c) => return c,
    };
    let since = args.get(1).map_or("", String::as_str);
    let proj = project_dir(dir);
    let mut sessions = transcripts(&proj, "");
    if sessions.is_empty() {
        println!("run-cost: no sessions under {proj}");
        return 64;
    }
    let mut t0 = None;
    if !since.is_empty() {
        let Some(t) = py::parse_iso(since) else {
            println!(
                "run-cost: since must be an ISO date-time, got {}",
                py::repr(since)
            );
            return 64;
        };
        let t = t.epoch();
        t0 = Some(t);
        sessions.retain(|s| py::mtime(s) >= t);
    } else {
        sessions = leaders(&sessions).pop().into_iter().collect();
    }
    let task_re = Regex::new(r"\b([A-Z]{1,4}-\d+[a-z]?|[A-Z]?T\d+[a-z]?)\b").expect("task pattern");
    let stdout = std::io::stdout();
    let mut so = stdout.lock();
    let mut per_task: BTreeMap<String, Tally> = BTreeMap::new();
    let mut per_model: BTreeMap<String, Tally> = BTreeMap::new();
    let mut total = Tally::default();
    let models_key = |r: &Tally| r.models.iter().cloned().collect::<Vec<_>>().join(",");
    for s in &sessions {
        let r = tally(s, t0);
        if r.turns > 0 {
            let short: String = py::basename(s).chars().take(8).collect();
            let _ = writeln!(so, "{}", row(&format!("run-cost leader {short}"), &r));
            total.add(&r);
            per_model.entry(models_key(&r)).or_default().add(&r);
        }
        for f in agent_logs(s) {
            let r = tally(&f, t0);
            if r.turns == 0 {
                continue;
            }
            let (mut desc, mut kind) = (String::new(), "agent".to_string());
            if let Some(mj) = read_meta(&f) {
                desc = mj.get("description").map(py::py_str).unwrap_or_default();
                if let Some(t) = mj.get("agentType") {
                    kind = py::py_str(t)
                        .rsplit(':')
                        .next()
                        .unwrap_or_default()
                        .to_string();
                }
            }
            let task = task_re
                .captures(&desc)
                .ok()
                .flatten()
                .and_then(|c| c.get(1).map(|m| m.as_str().to_string()))
                .unwrap_or_else(|| "-".into());
            let short: String = desc.chars().take(20).collect();
            let _ = writeln!(
                so,
                "{}",
                row(&format!("run-cost agent {kind} {task} {short}"), &r)
            );
            total.add(&r);
            per_task.entry(task).or_default().add(&r);
            per_model.entry(models_key(&r)).or_default().add(&r);
        }
    }
    for (t, r) in &per_task {
        let _ = writeln!(so, "{}", row(&format!("run-cost task {t}"), r));
    }
    for (m, r) in &per_model {
        let _ = writeln!(so, "{}", row(&format!("run-cost model {m}"), r));
    }
    let _ = writeln!(
        so,
        "{}",
        row(
            &format!("run-cost total ({} session(s))", sessions.len()),
            &total
        )
    );
    0
}
