// Shared by build.rs (through `include!`) and the crate, so it uses nothing but std and sha1_smol.

/// The SHA-1 of the tool's source: its git-tracked files under `src/` but the checker's `src/bin/` (every such file
/// when git cannot list them), `build.rs`, `Cargo.toml` and `Cargo.lock`, by `/`-joined path, sorted, with CRLF read
/// as LF so a Windows checkout hashes the same. Untracked files are left out so a stray scratch file does not make
/// bin/ look stale.
pub fn source_hash(tools: &std::path::Path) -> std::io::Result<String> {
    fn walk(dir: &std::path::Path, rel: &str, out: &mut Vec<String>) -> std::io::Result<()> {
        for entry in std::fs::read_dir(dir)? {
            let entry = entry?;
            let name = entry.file_name().to_string_lossy().into_owned();
            let rel = format!("{rel}/{name}");
            if entry.file_type()?.is_dir() {
                walk(&entry.path(), &rel, out)?;
            } else {
                out.push(rel);
            }
        }
        Ok(())
    }
    let tracked = std::process::Command::new("git")
        .arg("-C")
        .arg(tools)
        .args(["ls-files", "-z", "--", "src"])
        .stderr(std::process::Stdio::null())
        .output()
        .ok()
        .filter(|o| o.status.success() && !o.stdout.is_empty())
        .map(|o| {
            String::from_utf8_lossy(&o.stdout)
                .split('\0')
                .filter(|p| !p.is_empty() && tools.join(p).is_file())
                .map(str::to_string)
                .collect::<Vec<_>>()
        });
    let mut files = match tracked {
        Some(files) => files,
        None => {
            let mut files = Vec::new();
            walk(&tools.join("src"), "src", &mut files)?;
            files
        }
    };
    files.retain(|rel| !rel.starts_with("src/bin/"));
    files.extend(["build.rs", "Cargo.toml", "Cargo.lock"].map(String::from));
    files.sort();
    let mut hash = sha1_smol::Sha1::new();
    for rel in files {
        let raw = std::fs::read(tools.join(&rel))?;
        let data: Vec<u8> = raw
            .iter()
            .enumerate()
            .filter(|&(i, &b)| !(b == b'\r' && raw.get(i + 1) == Some(&b'\n')))
            .map(|(_, &b)| b)
            .collect();
        hash.update(rel.as_bytes());
        hash.update(&[0]);
        hash.update(&(data.len() as u64).to_le_bytes());
        hash.update(&data);
    }
    Ok(hash.digest().to_string())
}
