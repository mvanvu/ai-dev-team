//! The plugin's tools in one binary: the leader guard hook, the account helper, golden-diff and the helpers the team
//! scripts call. `main.rs` dispatches on the first argument; `check-plugin` is the repository's own test harness.

pub mod accounts;
pub mod golden;
pub mod guard;
pub mod snippets;
pub mod source_hash;

/// The hash of the source this binary was built from (`source_hash` at build time).
pub const SOURCE_HASH: &str = env!("AI_DEV_TEAM_SOURCE_HASH");
