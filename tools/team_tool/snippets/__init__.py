"""Helpers the team's shell scripts call: `tool.py snippet <name> [args...]`.

The names other modules need are loaded on first use, so a snippet or a guard call imports only its own module.
"""
import sys
from importlib import import_module

USAGE = (
    "usage: ai-dev-team-tool snippet <e2e-lint | comments | fan-out | agent-context | run-cost | review-groups | "
    "end-clean-procs | compact-board | board-open | archive-entry | close-batch | lost-rows | marketplace | repo-url | "
    "installed-version | url-quote | keep-session | user-chrome | light-start> [args...]"
)

# snippet name: (module, function, whether it takes arguments)
SNIPPETS = {
    "e2e-lint": ("lint", "e2e_lint", False),
    "comments": ("lint", "comments", False),
    "fan-out": ("fanout", "fan_out", True),
    "user-chrome": ("fanout", "user_chrome", True),
    "agent-context": ("sessions", "agent_context", True),
    "run-cost": ("sessions", "run_cost", True),
    "review-groups": ("review", "review_groups", False),
    "end-clean-procs": ("procs", "end_clean_procs", True),
    "compact-board": ("board", "compact_board", True),
    "board-open": ("board", "board_open", True),
    "light-start": ("start", "light_start", True),
    "archive-entry": ("board", "archive_entry", True),
    "close-batch": ("close", "close_batch", True),
    "lost-rows": ("close", "lost_rows", True),
    "marketplace": ("plugin", "marketplace", True),
    "repo-url": ("plugin", "repo_url", True),
    "installed-version": ("plugin", "installed_version", True),
    "url-quote": ("plugin", "url_quote", True),
    "keep-session": ("plugin", "keep_session", True),
}

EXPORTS = {
    "in_use": "board",
    "is_second_board": "board",
    "row_counts": "board",
    "row_states": "board",
    "DOUBT_FIX": "board",
    "close_with": "close",
    "lines_of": "lint",
    "restating": "lint",
    "HISTORY_COMMENT": "lint",
}


class Exit(Exception):
    """Ends a snippet with an exit code; what there is to say is already printed."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def __getattr__(name):
    if name in EXPORTS:
        return getattr(import_module("." + EXPORTS[name], __name__), name)
    raise AttributeError(name)


def run(args):
    if not args or args[0] not in SNIPPETS:
        print(USAGE, file=sys.stderr)
        return 64
    module, function, takes_args = SNIPPETS[args[0]]
    call = getattr(import_module("." + module, __name__), function)
    try:
        return call(args[1:]) if takes_args else call()
    except Exit as stop:
        return stop.code


def arg(args, i, usage):
    """The argument at `i`; without it, prints the usage of the snippet and ends it."""
    if i < len(args):
        return args[i]
    print("usage: ai-dev-team-tool snippet " + usage, file=sys.stderr)
    raise Exit(64)
