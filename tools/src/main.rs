use std::process::exit;

const USAGE: &str =
    "usage: ai-dev-team-tool <guard | accounts | golden-diff | snippet | source-hash> [args...]";

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some((command, rest)) = args.split_first() else {
        eprintln!("{USAGE}");
        exit(64);
    };
    let code = match command.as_str() {
        "guard" => ai_dev_team_tool::guard::run(rest),
        "accounts" => ai_dev_team_tool::accounts::run(rest),
        "golden-diff" => ai_dev_team_tool::golden::run(rest),
        "snippet" => ai_dev_team_tool::snippets::run(rest),
        "source-hash" => {
            println!("{}", ai_dev_team_tool::SOURCE_HASH);
            0
        }
        _ => {
            eprintln!("{USAGE}");
            64
        }
    };
    exit(code);
}
