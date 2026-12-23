//! Helpers the team's shell scripts call: `ai-dev-team-tool snippet <name> [args...]`.

mod board;
mod close;
mod lint;
mod plugin;
mod procs;
pub(crate) mod py;
mod review;
mod sessions;
mod swap;

pub use board::{in_use, is_second_board, row_counts, row_states, DOUBT_FIX};
pub use close::{close, close_with};
pub use lint::{lines_of, restating, HISTORY_COMMENT};

const USAGE: &str = "usage: ai-dev-team-tool snippet <e2e-lint | comments | agent-context | run-cost | review-groups | end-clean-procs | \
compact-board | board-open | archive-entry | close-batch | lost-rows | marketplace | repo-url | installed-version | url-quote | keep-session> [args...]";

pub fn run(args: &[String]) -> i32 {
    let Some((name, rest)) = args.split_first() else {
        eprintln!("{USAGE}");
        return 64;
    };
    match name.as_str() {
        "e2e-lint" => lint::e2e_lint(),
        "comments" => lint::comments(),
        "agent-context" => sessions::agent_context(rest),
        "run-cost" => sessions::run_cost(rest),
        "review-groups" => review::review_groups(),
        "end-clean-procs" => procs::end_clean_procs(rest),
        "compact-board" => board::compact_board(rest),
        "board-open" => board::board_open(rest),
        "archive-entry" => board::archive_entry(rest),
        "close-batch" => close::close_batch(rest),
        "lost-rows" => close::lost_rows(rest),
        "marketplace" => plugin::marketplace(rest),
        "repo-url" => plugin::repo_url(rest),
        "installed-version" => plugin::installed_version(rest),
        "url-quote" => plugin::url_quote(rest),
        "keep-session" => plugin::keep_session(rest),
        _ => {
            eprintln!("{USAGE}");
            64
        }
    }
}

/// The argument at `i`, or a usage error naming the snippet.
fn arg<'a>(args: &'a [String], i: usize, usage: &str) -> Result<&'a str, i32> {
    args.get(i).map(String::as_str).ok_or_else(|| {
        eprintln!("usage: ai-dev-team-tool snippet {usage}");
        64
    })
}
