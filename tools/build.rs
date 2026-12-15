include!("src/source_hash.rs");

fn main() {
    let tools = std::path::PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap());
    for path in ["src", "build.rs", "Cargo.toml", "Cargo.lock"] {
        println!("cargo:rerun-if-changed={path}");
    }
    // the hash reads git's file list, which `git add` changes without touching src/
    let index = std::process::Command::new("git")
        .args(["rev-parse", "--path-format=absolute", "--git-path", "index"])
        .output()
        .ok()
        .filter(|o| o.status.success());
    if let Some(out) = index {
        println!(
            "cargo:rerun-if-changed={}",
            String::from_utf8_lossy(&out.stdout).trim()
        );
    }
    let hash = source_hash(&tools).expect("hash the tool source");
    println!("cargo:rustc-env=AI_DEV_TEAM_SOURCE_HASH={hash}");
}
