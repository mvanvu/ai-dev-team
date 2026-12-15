include!("src/source_hash.rs");

fn main() {
    let tools = std::path::PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap());
    for path in ["src", "Cargo.toml", "Cargo.lock"] {
        println!("cargo:rerun-if-changed={path}");
    }
    let hash = source_hash(&tools).expect("hash the tool source");
    println!("cargo:rustc-env=AI_DEV_TEAM_SOURCE_HASH={hash}");
}
