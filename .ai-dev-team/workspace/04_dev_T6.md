# T6 snippets lint, sessions, procs, plugin and golden-diff in Python

- Files changed: `tools/team_tool/snippets/{lint,sessions,procs,plugin}.py`, `tools/team_tool/golden.py` (all new)
- Tests added: none in the repository (the `unittest` port is another task). Comparers in `qa-artifacts/T6/`: `compare.py`, `golden_compare.py`, `procs_compare.py`, `agent_compare.py`, `loop.py`.

## For the other tasks
- `lint`: `lines_of(text)`, `restating(path, text, is_new)` (items `.line` 0-based, `.tag`, `.text`), `HISTORY_COMMENT`; patterns compile on first use.
- `golden`: `read_png(bytes)` gives `Image(width, height, rows)`, `rows` a list of RGBA bytes; `write_png(path, width, rows)` takes rows of RGB bytes; `group_of`, `sheet_path`, `pair_size(a, b)` for the unit tests of the Rust module.
- `sessions.strict_json(text)`: standard JSON only, else ValueError; `plugin.py` uses it too. `guard/rt.py` has its own, since importing the guard package loads all of it.

## Commands run + result
- `scripts-tests e2e_lint agent_context golden plugin_update_reads`: 7 passed, 0 failed. `scripts-tests end_clean`: 5 passed, 0 failed (with `end_clean_stops_only_this_sessions_orphans_in_the_repository`).
- `compare.py`, stdout, stderr, exit code and files of oracle and Python:
  - `lint 1 600`: `calls 1200 different 0`; `gitlint 0 120` (the diffs of the last 120 commits on their own trees): `calls 240 different 0`
  - `sessions 1 400`: `calls 3600 different 0`: half-written lines, bad UTF-8, half surrogate pairs, NaN, control characters, a byte order mark, float, negative, text and missing counts, many time forms, three time zones, Workflow runs, broken meta files
  - `plugin 1 400`: `calls 4400 different 16`, all 16 the wording of a JSON syntax error (below); the first run also showed the usage printed twice
- `golden_compare.py`: seeds 1-60, 1000-1119 and 7000-7004: 521 calls, `different 0`, 1477 sheets equal pixel by pixel. Every color type, depth 8 and 16, every filter, broken files, subfolder, odd names, pair maps. In 15 calls a SKIP line has other zlib wording (below)
  - `argv`: 44 argument lists, 4 different (below)
- `procs_compare.py`: 26 listings of 22 kinds of own processes per tool, `different 0`; with fix 1 each tool ended the same 11 of its own set and nothing else (a process that ignores TERM included). Left alone: of a live session, kept, not an orphan, no `CLAUDECODE=1`, a folder whose name only begins like the repository's, far away.
- `agent_compare.py`: ssh agents, listing only, `different 0`, one of four agents listed by both (the other pids were not in sequence).
- The same comparers with Python 3.14: lint 120, sessions 360, golden 68 calls without a difference, plugin 440 with 1 (JSON wording), argv the same 4.
- Time, two 1920x1080 RGBA images: screen-like content 0.2 to 1.3 s in base mode and 0.4 to 1.9 s in pair mode (oracle 0.3 to 0.8 and 0.3 to 2.0), with every row on one filter. Worst case, not within a few seconds: random noise in all four channels, all rows Paeth, took 16 s in base mode and 31 s in pair mode (oracle 1.6 and 1.7) at a machine load of 20; with the average filter 4.8 s. No screenshot looks like that, but one that is mostly photographs lies in between. The loop itself took 195 ns a byte at a load of 9 and 500 to 650 at a higher one, so a quiet machine is about three times faster
- `run-cost` on a transcript of 119 MB: 1.9 s (oracle 2.9 s), same output.

## Deviations from the Rust code
- A missing argument prints the usage once, not once per missing argument (as in T5).
- The wording of errors that a library gives: a JSON syntax error (`repo-url`, `installed-version`, `keep-session`, stderr) and zlib's "Error -3 while decompressing data: ..." in a SKIP line of golden-diff. Exit code, number of lines and files are the same.
- `golden-diff` uses argparse: `--help=x` is an error, `-hx` prints the help, and an argument with a dash and a space (`-a b`) is a path. All other argument lists are equal.
- golden-diff makes the tiles of an image at once and drops its pixels; the Rust code kept every image of the run in memory.
- The compressed bytes of a sheet differ (another zlib), the pixels do not.
- Token sums past 64 bits do not wrap around; `agent-context <dir> inf` says "last 0 min" where the oracle prints the largest 64-bit number.
- File names that are not UTF-8 are kept in a listing of a folder, where the Rust code could not open them. In git's list they are replaced as before.
- `\x1c` to `\x1f` count as white space at the ends of a line in `lint.py` and `sessions.py`. `procs.py` trims with `board.SPACE`, exactly as the Rust code.
- On Windows a naive time is read in the local zone and a project path as a Windows path (`os.path`, `datetime`); the Rust helpers were POSIX only.

## Defects found in the Rust code
- `agent-context` and `run-cost` pass over a whole reply whose text holds half a surrogate pair, so its tokens are not counted (ported as it is).
- `e2e-lint` and `comments` read an added line that begins with `++ ` as a file header (ported as it is).
- None of them loses a user's file.

## Not proven
- macOS and Windows: no such machine. `end-clean-procs` prints its "no /proc here" line there, before any call that Windows lacks.
- Python 3.9 itself: not installed. The files parse with the 3.9 grammar (`ast.parse(feature_version=(3, 9))`); they ran on 3.12 and 3.14.

## Fix round 1
Checks: `qa-artifacts/T6/fix1/check.py`; `check_old.py` runs the same on a copy of the files before the round (`fix1/old/`).

1. fixed. `programs.say` flushes each line and on an OSError points stdout to the null device and goes on; used where the Rust code ignores write errors. Lines it prints with `println!` stay plain: a failed write there is exit 101 (the oracle aborts, 134), `golden-diff -h` included. Reader gone and full disk, 11 cases: before `pair` 101 with 0 of 150 sheets and `base` 101 with 47 of 150, now 0 and 1 with 150 as the oracle. `tools/tool.py` needs no change.
2. fixed. `lint.is_word` follows the Unicode definition. Before: 7 sheets where the oracle has 9, and 240 of 752 names of all assigned characters outside the big blocks differ; now 0. The same cause in `lint.py` and `sessions.py` (`\w`, `\b`): `as_words` replaces such characters one for one before a pattern sees the text. Before: 306 of 500 made-up lint calls and one `run-cost` differ; now 0.
3. fixed. `programs.program(name)`: absolute PATH folders only, on every system; `.exe` only on Windows. Before, a `git` in the current folder ran with an empty PATH entry (PATH=:/usr/bin); now it does not. Windows shown with `ntpath` in place only. Rust also looks in the Windows system folders without PATH; not copied.
4. fixed. One character or word repeated to 100 KB, every pattern and `restating`: before 44 of 1080 inputs over 0.5 s of CPU, 20 s and more for white space. After the pattern fixes a sample of 426 still had 9 over, up to 2.2 s: many short comment blocks, a copy of the rest of the file for each in `restating`, now gone. On the final code 294 inputs (all repeated words and `.`), 0 over; single characters other than `.` were last run before that last change. A row of 100 KB of dots takes 0.17 s in `group_of`. Same matches: 300,000 random strings per pattern (SUFFIX, BAD, DELIMITER_ONLY, ARITHMETIC), 0 differ.
5. fixed. Before: agent listed by Python only; now by neither tool.

Comparers after the round: on the final code `lint` 150 calls, 0 different, and `e2e_lint` of `scripts-tests` ok. Before the last one-line change in `lint.py`: `lint` 550, `gitlint` 80, `sessions` 1125, `golden` 152 calls (397 sheets equal pixel by pixel), 0 different; `argv` the same 4 of 44 as before; `procs_compare.py` 26 and `agent_compare.py` 0 different; `scripts-tests e2e_lint agent_context golden end_clean` 11 passed. `check.py pipe` and `ssh` are green on the final code. A last larger run was stopped to spare the machine and is not counted.

Not mine, for the leader: `guard/rules.py:1482` starts `ps` by its bare name (the only other place in `tools/team_tool`; none in `plugin.py`, `review.py`). `guard/rules.py` uses `\w`, `\b` and `HISTORY_COMMENT` without `as_words`, and its `E2E_LINT` holds the slow `force` pattern.

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| white space as Unicode has it | `snippets/board.py` | `SPACE` imported by `procs.py` |
| strict JSON | `guard/rt.py` | own function in `sessions.py`: importing `rt` loads the whole guard package |

## Failure cases
- a process of another project ended: test `qa-artifacts/T6/procs_compare.py`
- a token count off through int / float formatting: test `compare.py sessions` (counts 500, 1500, 2500, 9999500, 10050000, 12.7, 1e3, negative)
- an unreadable or half-written transcript line: test `compare.py sessions`
- a profile file left half written: test `compare.py plugin` (a folder without write permission leaves the file and no temporary one)
- a broken, truncated, interlaced or palette-less PNG: test `golden_compare.py`, function `broken`

## Self-review
- Each module was written from its Rust source in one go and compared after. Changed since: the wording of three `plugin.py` errors back to the oracle's, the loops of the average and Paeth filters (`loop.py` holds them against the first version), a cache for equal rows.

## Skills called
- `ai-dev-team:implementation`

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | the five files of the task and `programs.py`, which the fix brief asks for |
| BASE-3 | pass | fix round 1: each finding red on a copy of the files before it, then green (`fix1/check_old.py`, `fix1/check.py`); comparison with the oracle, counts under "Commands run"; it showed real differences (usage line, 64-bit sums, JSON wording) |
| BASE-4 | pass | output under "Commands run", repeatable with the scripts in `qa-artifacts/T6/` |
| BASE-5 | pass | `procs_compare.py` and `agent_compare.py` end every process they start by pid; `qa-artifacts/T6/tmp` removed |
| BASE-6 | pass | `rule-checks.sh comments T6`: no line of these files tagged history, names-next-line or long-block |
| BASE-9 | pass | git is started by its full path from the absolute folders of PATH (`programs.program`); git is called with an argument list, never a shell; `keep-session` writes a temporary file and renames it |
| BASE-14 | pass | long runs went to background tasks; no polling |
| BASE-15 | pass | processes ended by the pid their start returned, never by name |
| BASE-21 | pass | no environment value printed; transcripts and homes in the comparers are made up |
| COST-8 | pass | whole modules written in one go |
| COST-26 | pass | only the 12 related tests of `scripts-tests` |
| AC-1 | pass | fix round 1: closed pipe, full disk and sheet names as the oracle; counts above; the remaining differences are listed under "Deviations" |
| AC-2 | pass | the Windows lookup is tested with `ntpath` in place, not on Windows; standard library only, 3.9 grammar checked; other systems under "Not proven" |
| SEC-1 | pass | JSON errors name a position, not content; file errors name the path; `procs.py` prints a command line as before, never the environment |
| SEC-4 | pass | a `/tmp/ssh-*` name that is no UTF-8 is judged as in the oracle (`check.py ssh`); `procs_compare.py` 26 listings and one ending each, `agent_compare.py`: `different 0`; test `end_clean_stops_only_this_sessions_orphans_in_the_repository` ok |

n-a: BASE-11 (no checkout, restore or stash used) · BASE-51 (no temporary change to a project file) · COST-16 (below the limit)
