# Plan: tool in Python

## Layout (final)
- `tools/tool.py` entry: adds its own folder to `sys.path`, dispatches on argument 1 to `team_tool.<module>.run(args)`
  (lazy import; same usage text and exit 64 as `main.rs`, without `source-hash`).
- `tools/team_tool/guard/{__init__,rules,session,shell,shlex_,notes,tabs,rt}.py`
- `tools/team_tool/accounts/{__init__,sys_,lock,live,clock,watch,swap,rt}.py` (`__init__` = `mod.rs`)
- `tools/team_tool/snippets/{__init__,board,close,lint,plugin,procs,review,sessions,swap}.py`, `tools/team_tool/golden.py`
- `tools/check_plugin/` package with `__main__.py`, run as
  `python3 tools/check_plugin`.
- `tools/tests/test_*.py`, run with `python3 -m unittest discover -s tools/tests`.
- Started as `python3 -I -S tools/tool.py <command>`.

## Contract between modules (this is what lets tasks run side by side)
A Python module mirrors its Rust file: same file name (table above where Python would clash), same function and constant
names, same argument order. `R<T>` returns the value and raises `Fail` (one class, `team_tool.guard.rt.Fail`); `Option`
is None; `Data` is a dict; structs are small classes with the same field names; `Out` has `lines`, `live`, `emit`, `block`,
`deny`, `text`. `rt.py` holds only what is left of `py.rs` / `pyre.rs`: helpers whose behaviour the standard library does
not give directly, under their Rust names (`now`, `localtime`, `normpath_in`, `abspath_in`, `isabs_in`, `join_in`,
`relpath_abs_in`, `to_slashes`, `Style`, `gettempdir`, `head_chars`, `read_text_ignore`, `getmtime`, `listdir`, `dumps`,
`obj`), and `Re(pattern, flags)`: compiled on first use, with `search`, `match`, `fullmatch`, `finditer`, `findall`, `sub`,
`split` as of Python's `re`. What is only a Rust stand-in for Python goes.
`team_tool.guard` re-exports `rules` and `session` as `mod.rs` does.
From `snippets`: `is_second_board`, `row_counts`, `row_states`, `in_use`, `DOUBT_FIX`, `close`, `close_with`, `lines_of`,
`restating`, `HISTORY_COMMENT` (imported inside the function that needs them, so a plain guard call stays quick).

## Proof
- Oracle: `bin/x86_64-unknown-linux-musl/ai-dev-team-tool` (the Rust tool of this tree).
- The Rust tests of `scripts`, `accounts`, `accounts_swap` drive the tool as a program; built binaries that call the Python
  tool instead are `qa-artifacts/oracle/{scripts,accounts,accounts_swap}-tests` (options as of any Rust test binary: a name filter, `--exact`, `--test-threads`).
- Guard: a comparer feeds the same events to both tools in twin temporary homes and compares output and files.

## Risks
- Regex: `fancy-regex` stops at a backtrack limit, Python runs on (AC-4): patterns with nested repeats are tried on long input.
- A fresh Python process per hook call: lazy imports and lazy patterns.
- Account tests see every Claude process of the machine: one run at a time, ever.
