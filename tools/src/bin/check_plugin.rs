//! Consistency check for the ai-dev-team plugin repo: cross-references between agents, skills and reference
//! files, the rule-pack registry, rule IDs, frontmatter, size budgets, description length, sentences repeated
//! across files, the plugin manifests and hooks module, BASE-6 on the plugin's own changed code, and the
//! behaviour of the pure-shell team scripts (pause.sh, run-heavy.sh, the shell modes of rule-checks.sh).
//! The guard, accounts and launcher cases and the team-script cases backed by the tool run in
//! `cargo test --manifest-path tools/Cargo.toml`.
//!
//! Usage: cargo run --quiet --manifest-path tools/Cargo.toml --bin check-plugin   (exit 0 clean, 1 problems)

#[path = "check_plugin/base6.rs"]
mod base6;
#[path = "check_plugin/docs.rs"]
mod docs;
#[path = "check_plugin/presets.rs"]
mod presets;
#[path = "check_plugin/shell.rs"]
mod shell;
#[path = "check_plugin/statics.rs"]
mod statics;

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

pub struct Checker {
    pub root: PathBuf,
    pub problems: Vec<String>,
}

impl Checker {
    pub fn problem(&mut self, path: &Path, message: impl AsRef<str>) {
        let rel = path.strip_prefix(&self.root).unwrap_or(path);
        self.problems
            .push(format!("{}: {}", rel.display(), message.as_ref()));
    }

    pub fn skills(&self) -> PathBuf {
        self.root.join("skills")
    }

    pub fn tools_dir(&self) -> PathBuf {
        self.skills().join("project-profiling").join("references")
    }
}

pub fn read(path: &Path) -> String {
    fs::read_to_string(path).unwrap_or_default()
}

/// Every file under `dir`, at any depth, in no particular order.
pub fn walk(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    let mut stack = vec![dir.to_path_buf()];
    while let Some(d) = stack.pop() {
        let Ok(entries) = fs::read_dir(&d) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            match entry.file_type() {
                Ok(t) if t.is_dir() => stack.push(path),
                Ok(_) if path.is_file() => out.push(path),
                _ => {}
            }
        }
    }
    out
}

pub fn has_ext(path: &Path, ext: &str) -> bool {
    path.extension().is_some_and(|e| e == ext)
}

pub struct Out {
    pub code: i32,
    pub stdout: String,
    pub stderr: String,
}

pub fn output(cmd: &mut Command) -> Out {
    match cmd.stdin(Stdio::null()).output() {
        Ok(o) => Out {
            code: o.status.code().unwrap_or(-1),
            stdout: String::from_utf8_lossy(&o.stdout).into_owned(),
            stderr: String::from_utf8_lossy(&o.stderr).into_owned(),
        },
        Err(e) => Out {
            code: -1,
            stdout: String::new(),
            stderr: e.to_string(),
        },
    }
}

/// Like `output`, but a run past `secs` seconds is killed and reported as exit -1.
pub fn output_within(cmd: &mut Command, secs: u64) -> Out {
    use std::io::Read;
    let child = cmd
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn();
    let mut child = match child {
        Ok(c) => c,
        Err(e) => {
            return Out {
                code: -1,
                stdout: String::new(),
                stderr: e.to_string(),
            }
        }
    };
    // drained on threads: a child that fills a pipe would otherwise never exit
    let drain = |pipe: Option<Box<dyn Read + Send>>| {
        std::thread::spawn(move || {
            let mut buf = Vec::new();
            if let Some(mut p) = pipe {
                let _ = p.read_to_end(&mut buf);
            }
            String::from_utf8_lossy(&buf).into_owned()
        })
    };
    let out = drain(
        child
            .stdout
            .take()
            .map(|p| Box::new(p) as Box<dyn Read + Send>),
    );
    let err = drain(
        child
            .stderr
            .take()
            .map(|p| Box::new(p) as Box<dyn Read + Send>),
    );
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(secs);
    let code = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status.code().unwrap_or(-1),
            Ok(None) if std::time::Instant::now() < deadline => {
                std::thread::sleep(std::time::Duration::from_millis(50))
            }
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                break -1;
            }
        }
    };
    Out {
        code,
        stdout: out.join().unwrap_or_default(),
        stderr: err.join().unwrap_or_default(),
    }
}

/// A `file://` URL of an absolute path, percent-encoded the way Python's Path.as_uri() does.
pub fn file_url(path: &Path) -> String {
    let mut url = String::from("file://");
    for b in path.display().to_string().bytes() {
        if b.is_ascii_alphanumeric() || b"/-._~".contains(&b) {
            url.push(b as char);
        } else {
            url.push_str(&format!("%{b:02X}"));
        }
    }
    url
}

pub fn which(name: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path)
        .map(|d| d.join(name))
        .find(|p| p.is_file())
}

/// A folder under the system temp dir, removed on drop.
pub struct TempDir(pub PathBuf);

impl Default for TempDir {
    fn default() -> TempDir {
        TempDir::new()
    }
}

impl TempDir {
    pub fn new() -> TempDir {
        use std::sync::atomic::{AtomicUsize, Ordering};
        static COUNT: AtomicUsize = AtomicUsize::new(0);
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.subsec_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!(
            "check-plugin-{}-{}-{}",
            std::process::id(),
            COUNT.fetch_add(1, Ordering::SeqCst),
            nanos
        ));
        fs::create_dir_all(&dir).expect("temp dir");
        TempDir(dir.canonicalize().unwrap_or(dir))
    }

    pub fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// A quoted string with escapes, the way Python's repr() writes it.
pub fn repr(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::from(quote);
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
            c if (c as u32) < 0x20 || c as u32 == 0x7f => {
                out.push_str(&format!("\\x{:02x}", c as u32))
            }
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

pub fn repr_list<S: AsRef<str>>(items: &[S]) -> String {
    format!(
        "[{}]",
        items
            .iter()
            .map(|s| repr(s.as_ref()))
            .collect::<Vec<_>>()
            .join(", ")
    )
}

/// The last `n` characters of `s`.
pub fn tail(s: &str, n: usize) -> String {
    let count = s.chars().count();
    s.chars().skip(count.saturating_sub(n)).collect()
}

pub fn head(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

/// A path as one single-quoted shell word.
pub fn q(path: &Path) -> String {
    format!("'{}'", path.display().to_string().replace('\'', r"'\''"))
}

fn repo_root() -> PathBuf {
    let manifest = std::env::var_os("CARGO_MANIFEST_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")));
    let root = manifest.parent().map(Path::to_path_buf).unwrap_or(manifest);
    root.canonicalize().unwrap_or(root)
}

/// The tool the team scripts run through their `tool` wrapper: the caller's AI_DEV_TEAM_TOOL, else a fresh build of
/// this crate's ai-dev-team-tool beside this binary.
fn team_tool(root: &Path) -> Option<PathBuf> {
    if let Some(tool) = std::env::var_os("AI_DEV_TEAM_TOOL").filter(|t| Path::new(t).is_file()) {
        return Some(PathBuf::from(tool));
    }
    let cargo = std::env::var_os("CARGO").unwrap_or_else(|| "cargo".into());
    let manifest = root.join("tools").join("Cargo.toml");
    let built = output(
        Command::new(cargo)
            .args([
                "build",
                "--quiet",
                "--bin",
                "ai-dev-team-tool",
                "--manifest-path",
            ])
            .arg(&manifest),
    );
    let exe = std::env::current_exe()
        .ok()?
        .with_file_name(format!("ai-dev-team-tool{}", std::env::consts::EXE_SUFFIX));
    (built.code == 0 && exe.is_file()).then_some(exe)
}

fn main() {
    let mut c = Checker {
        root: repo_root(),
        problems: Vec::new(),
    };
    match team_tool(&c.root) {
        Some(tool) => std::env::set_var("AI_DEV_TEAM_TOOL", tool),
        None => c.problem(
            &c.root.clone().join("tools").join("Cargo.toml"),
            "could not build ai-dev-team-tool for the team scripts",
        ),
    }
    let (doc_count, packs) = docs::check(&mut c);
    statics::check(&mut c);
    base6::check(&mut c);
    presets::check(&mut c);
    shell::check(&mut c);
    eprintln!(
        "check-plugin: the guard, accounts and launcher cases and the golden-diff, team-browser, plugin-update and tool-backed rule-checks.sh \
         cases run in `cargo test --manifest-path tools/Cargo.toml`; run both"
    );
    if !c.problems.is_empty() {
        println!("{}", c.problems.join("\n"));
        println!("\n{} problem(s)", c.problems.len());
        std::process::exit(1);
    }
    let summary: Vec<String> = packs.iter().map(|(k, v)| format!("{k}:{v}")).collect();
    println!(
        "ok: {} files, {} rule packs ({})",
        doc_count,
        packs.len(),
        summary.join(", ")
    );
}
