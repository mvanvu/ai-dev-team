//! The plugin's tools in one binary: the leader guard hook, the account helper, golden-diff and the helpers the team
//! scripts call. `main.rs` dispatches on the first argument; `check-plugin` is the repository's own test harness.

pub mod accounts;
pub mod golden;
pub mod guard;
pub mod snippets;
