# T5 entry, bin/run and the board snippets in Python

- Files changed: `tools/tool.py`, `bin/run`, `tools/team_tool/__init__.py`, `tools/team_tool/snippets/{__init__,board,close,review,swap}.py`
- Tests added: none in the repository (the `unittest` port is another task). Comparers in `qa-artifacts/T5/`: `fuzz.py`, `checks.py`, `groups.py`, `run-cases.sh`, `time.py`.

## For the other tasks
- `from team_tool.snippets import is_second_board, row_counts, row_states, in_use, DOUBT_FIX, close_with, lines_of, restating, HISTORY_COMMENT` loads only the module it needs.
- The function `close` clashes with its module: use `from team_tool.snippets.close import close`. `close(state, which, steps=None)`; None is no limit.
- A refused close raises `close.Refused` with `.code` and `.why` (75: stopped by `before` / `steps`), not `Fail`.
- `snippets.arg(args, i, usage)` prints the usage and raises `snippets.Exit(64)`, which `snippets.run` turns into the exit code.
- `tool.py` sets stdin, stdout and stderr to UTF-8 with `\n`, so a plain `print` is safe. An error a module lets out ends in exit 101 with only its type, file and line; for `guard` exit 0 and silence.
- `bin/run` starts `python3 -I -S -X utf8 tools/tool.py`. The PowerShell launcher should pass `-X utf8` too, so that arguments and file names do not depend on the locale.

## Commands run + result
- `scripts-tests` (calls the Python tool), filters `board_ compact_board review_groups a_close two_prunes prune_archives end_clean final_review`: 32 passed, 1 failed. The failing one, `end_clean_stops_only_this_sessions_orphans_in_the_repository`, needs `snippets/procs.py` of T6, which did not exist yet.
- `fuzz.py`, seeds 11-14 (1500 each) and 31-34 (3000 each): 18,000 cases, `different 0`. Each case runs the oracle and the Python code on the same path one after the other and compares stdout, stderr, exit code and every file with its mode. Boards come from the literals of `tests/guard.rs` and `tests/scripts.rs`, mutated, and from a generator; kinds: board-open, compact-board, archive-entry, close-batch, lost-rows (after a stopped close).
- The fuzz notices a change: four of five mutated copies gave 8, 9, 59 and 11 differences in 400 cases. The fifth (order in which `drop_copies` deletes) gave 0, so that order is proven by the system calls below instead.
- `checks.py`: `different: 0`
  - `strace` of oracle and Python: same order of opens for writing, writes, renames, exchanges, unlinks, mkdir and rmdir for close-batch (three targets, and begun again before its turn) and compact-board.
  - close stopped at each step (17, 18 and 13 steps): a board and every open row are there at every step, and either tool resumes to the same end state.
  - folders without write permission: same exit code, text and files.
  - the exchange by libc name, by system call number and the fallback without it; another writer during a compaction.
- `groups.py 1 300`: `review-groups 300 different 0 with several groups 133`.
- `run-cases.sh`: 13 of 13 ok: python3 with and without a versioned twin, python only, py -3 only, a stub that fails, a stub that exits 0, an old python3 with and without another, a version manager's shims that start nothing (alone, with python, with py -3), none (guard exit 0 silent, others 69). All with `json.py`, `re.py`, `os.py`, `sys.py`, `time.py`, `ctypes.py`, `team_tool.py` that leave a mark in the working folder and in PYTHONPATH: no mark. Same output as the oracle in C, POSIX, C.UTF-8 and vi_VN.UTF-8.
- Time, median of 25: `bin/run snippet` 9.7 ms with the check for a versioned twin that round 1 removed (2.6 ms before the port), board-open 19 ms (oracle 13 ms). A board of 3000 rows and 3000 notes: 3.7 s (oracle 13.6 s), same output.

## Deviations from the Rust code
- `belongs` and `names` stand in `board.py` (used there and in `close.py`), which avoids a circular import.
- Nothing is imported from `guard/rt.py`: the helpers these files used are one plain Python call each, and importing the guard package would load it for every snippet.
- `task_rows` returns `(rows, refused lines)` instead of a Result.
- A reader that closes stdout early: exit 101 with one line on stderr, where the oracle aborts with 134.
- An interrupt (Ctrl-C) ends with exit 130 instead of the signal itself.
- `isalpha` / `isalnum` do not count letter numbers (Roman numeral signs) and some vowel signs as letters, as the Rust property does. Only a status or ID made of such characters reads differently.
- `bin/run` asks every Python for its version before it hands over (one more start, about 8 ms here on an idle machine).
- The pointer line of `compact-board`: a count that would pass 2^64 is printed as the sum, where the oracle wraps to 0.

## Defects found in the Rust code (ported as they are)
- `compact-board` with fewer than three arguments prints its usage once per missing argument.
- After a close, `.task-base/` is not removed when `qa-artifacts/` is missing or not empty, since the clean-up stops at its first error.
- None of them loses a user's file.

## Out-of-scope issues noticed
- The first run writes `__pycache__` folders into the plugin folder (git ignores them).

## Not proven
- macOS and Windows: no such machine. Untested there: the macOS exchange call, the check for the developer tools in `bin/run`, Git Bash and the real Microsoft Store stub (faked here).
- Python 3.9 itself: not installed here. The files parse with the 3.9 grammar (`ast.parse(feature_version=(3, 9))`); they ran on 3.12.
- The `guard` command through `bin/run`: only silence and exit 0 were checked, as the guard package was not complete.

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| time, file and path helpers | `guard/rt.py`, standard library | standard library |
| reading of a board in the close | `snippets/board.py` | imported by `close.py` |

## Failure cases
- a file lost when a step fails midway: test `qa-artifacts/T5/checks.py` parts 2 and 3
- another writer between the check and the write: test `checks.py` part 5, `fuzz.py` kind `lost`
- wrong exit code: test `fuzz.py`, `checks.py` part 3, `run-cases.sh`
- an import from the caller's folder: test `run-cases.sh`
- an error text that shows content: `tool.py` `failed` prints type, file and line only

## Self-review
- Went through each function against its Rust source while writing, before the comparison; no second full read after it. Changed since the first version: a slow lookup in `free_id`, the header of `bin/run` cut to 3 lines.
- One of my checks read `/dev/full` as a board, which never ends and may have taken much memory for some seconds. The kernel's `oom_kill` counter stayed 0. The case is removed from `checks.py`.

## Skills called
- `ai-dev-team:implementation`

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | `git status`: of this task only `bin/run`, `tools/tool.py`, `tools/team_tool/__init__.py` and five files in `tools/team_tool/snippets/` |
| BASE-3 | pass | comparison with the oracle, `fuzz.py` 18,000 cases, `different 0`; mutated copies give differences |
| BASE-4 | pass | results under "Commands run", logs `qa-artifacts/T5/fuzz-*.log`, `checks.log`, `run-cases.log` |
| BASE-5 | pass | `pgrep -fl qa-artifacts/T5` prints nothing; temporary folders removed |
| BASE-6 | pass | `rule-checks.sh comments T5`: no line of these files tagged history, names-next-line or long-block |
| BASE-9 | pass | paths reach the system through Python calls and ctypes, never a shell; `bin/run` quotes every argument |
| BASE-14 | pass | no sleep and no polling; long runs were background tasks; in round 1 the guard refused one command with a trailing `&`, which did not run |
| BASE-21 | pass | `tool.py` `failed` prints no error message; no environment value printed |
| BASE-51 | pass | mutations made in copies under `qa-artifacts/T5/mut`, removed after |
| COST-8 | pass | whole modules written in one go, no edit script |
| COST-26 | pass | only the 33 related tests of `scripts-tests` |
| AC-1 | pass | for the snippets of this task: `fuzz.py`, `checks.py`, `groups.py` without a difference |
| AC-2 | pass | standard library only, 3.9 grammar checked; other systems under "Not proven" |
| AC-4 | pass | the part in these files: `long-lines.py patterns`, `naming.py`; numbers under "Fix round 1" |
| AC-3 | pass | `run-cases.log`, 13 of 13 ok; the shim layout failed before the fix (`run-cases.red.log`) |
| SEC-1 | pass | `tool.py` `failed`: type, file name and line only |
| SEC-3 | pass | `run-cases.log`: hostile modules in the working folder and PYTHONPATH never ran |

n-a: BASE-11 (no checkout, restore or stash used) · BASE-15 (nothing stopped by name; own background tasks ended by their task ID) · COST-16 (well below the limit)

## Fix round 1
1. Long lines (major): fixed. `IN_USE` accepts one marker with blanks after it, so blanks split in one way only.
   - Red: 10,000 spaces 7.98 s on a loaded machine; green 0.002 s, 100,000 spaces 0.025 s. Old and new pattern on 137,257 lines built of blanks, markers, times and `in use:`: 0 different.
   - Found by the same check: `naming` put every ID into one pattern. An ID cell of 100 KB took 0.3 s to compile and, as `a.a.a.…`, 28 s for four searches (`naming.red.log`). `naming` now returns a test; IDs over 100 characters are looked up as plain text. Green: at most 0.37 s of CPU for the compile and four searches (`naming.log`); 3,000 random cases against one plain pattern, 0 different.
   - Also `free_id`: with an ID made of digits only it read the digits from every position of a long number; it now checks the character before first.
2. `bin/run` (major): fixed. The shortcut is gone, every Python is probed; the comment says why. Red: three shim cases exit 1 for `snippet` and `guard`, with the shim's error; green: 69, or the next name on the list, and `guard` silent.
3. Long numbers (minor): fixed. `number` in `board.py` is the one reader for the three places: leading zeros aside, over 20 digits or past 64 bits is no number, digits of other alphabets neither.
   - `digits.py`, 14 kinds of number in IDs, texts, `keep` and the pointer line: red 28 of 154 different, green 1 of 165, the sum past 2^64 named under "Deviations".
   - Found by it: a board whose only number of a kind is 0 gave `T2` as the next ID, the oracle `T1`. Fixed.
   - Whole snippets on boards with a 100 KB line (`long-lines.py boards`, 216 cases): 0 different from the oracle. It showed that a line of 100,000 `|` cost 2.2 s per reading of a board (cells taken from the front of a list one by one), 15.8 s for `close-batch`. Fixed: 1.6 s, and twice the length takes twice the time (`long-pipes.log`). The slowest left are such closes, which read the boards over ten times.
   - Every pattern of `board.py`, `close.py` and `review.py` with the call the code makes, 238,128 runs (`long-lines.py patterns`; 22 openings, about 70 repeated characters and words, 3 endings): at 20,000 characters, anything over 20 ms of CPU again at 100,000. None went over 20 ms. The old `IN_USE` is reported by the same check (`long-patterns.red.log`).
4. After the last edit: `scripts-tests` 33 passed, 0 failed; `run-cases.sh` 13 of 13; `checks.py` and fuzz seeds 51 and 52 (1,500 each) `different 0`. On the final code ran only seeds 51 and 52. Seeds 11-14 (1,500 each) and 31-34 (3,000 each) also ended with `different 0`, but were started before or around the last edit (the loop over leading empty cells). `groups.py` and `digits.py` were not run again after that edit, which touches neither `review.py` nor the numbers; `groups.log` is empty, as its repeat was stopped (the run before it: 300 cases, `different 0`).

New states: none.
