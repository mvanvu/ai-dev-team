// Shared by build.rs (through `include!`) and the crate, so it uses nothing but std and sha1_smol.

/// The SHA-1 of the tool's source: every file under `src/` but the checker's `src/bin/` (by `/`-joined path,
/// sorted), `Cargo.toml` and `Cargo.lock`, with CRLF read as LF so a Windows checkout hashes the same.
pub fn source_hash(tools: &std::path::Path) -> std::io::Result<String> {
    fn walk(
        dir: &std::path::Path,
        rel: &str,
        out: &mut Vec<(String, std::path::PathBuf)>,
    ) -> std::io::Result<()> {
        for entry in std::fs::read_dir(dir)? {
            let entry = entry?;
            let name = entry.file_name().to_string_lossy().into_owned();
            let rel = format!("{rel}/{name}");
            if rel == "src/bin" {
                continue;
            }
            if entry.file_type()?.is_dir() {
                walk(&entry.path(), &rel, out)?;
            } else {
                out.push((rel, entry.path()));
            }
        }
        Ok(())
    }
    let mut files = Vec::new();
    walk(&tools.join("src"), "src", &mut files)?;
    for name in ["Cargo.toml", "Cargo.lock"] {
        files.push((name.to_string(), tools.join(name)));
    }
    files.sort();
    let mut hash = sha1_smol::Sha1::new();
    for (rel, path) in files {
        let raw = std::fs::read(path)?;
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
