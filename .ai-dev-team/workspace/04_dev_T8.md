# T8 Guard, upper half: rules, entry, comparer

State at 08:19: fix round 1 is in the code, see `## Fix round 1`; what is open stands in `## Left`.

## Progress
- 06:02 sources read; constants taken over by script, functions written by hand
- 06:11 `__init__.py` and `rules.py` written
- 06:20 static check: all modules import, 0 undefined names, 0 wrong call signatures, 169 patterns compile
- 06:21 text constants: 717 Rust literals of 12+ characters looked up in the Python strings; none of the reason texts is missing,
  what is left are pattern texts and `{name}` placeholders (`T8/texts.out`)
- 06:25 comparer runs; 06:28 2,500 random sessions (6,165 events) `different 0`
- 06:28 the compiled Rust tests (`oracle/guard-tests`, their hook calls go to `tool.py`): 84 passed, 1 failed (tab test)
- 06:30 cause: `Heredoc` in shell.py had no `[…]` access, `raw_tab` swallowed the TypeError, a denial was lost. Fixed
  (`__getitem__ = group`); tab set 1,608 events `different 0`
- 06:34 rewritten patterns against the Rust text: 32 checks, 4,000 random strings each, 0 wrong answers
- 06:34 `guard.session` was the function, not the module, so `patterns()` missed the 14 patterns of session.py: fixed in `__init__.py`
- 06:36 failure probes: 66 of 68 as wanted; the other two end inside the interpreter, before any of our code
- 06:42 (fourth agent) timing taken at load 15 to 16 on 8 cores: plain Bash event through `bin/run` 91 ms, leader 109 ms (`timing.py`); 360 to 460 ms while
  no bytecode is stored (first call after an update, or a plugin folder that cannot be written)
- 06:46 every text that goes through `str.format` has exactly the fields its call passes (`braces.py`, 23 calls, 0 wrong)
- 06:46 raw set written (`rawcases.py`), long-input run and pattern run going; the code is frozen, findings go to `qa-artifacts/T8/open-fixes.md`
- 06:49 raw set: 12,050 events, `different 0`, broken 0 (`raw.log`); patterns at 40,000 strings: two differences no caller can see (open-fixes.md 1, 2)
- 06:50 full comparison started (`run-all.log`)
- 07:33 (fifth agent) direct.py: 0 wrong of 37 probes; WAIT_SLEEP rewritten (100 KB of newlines: 8 s before, 1 s now, compiled 3.9 s); the 7 broken cases compare equal; slow.py running on the final code

## Files
- `tools/team_tool/guard/__init__.py`, `rules.py` (T8), `shell.py`, `tabs.py` (T7; the two edits of 06:30 and the simpler `options` line)
- `qa-artifacts/T8/`:
  - `static.py`: names, attributes, call signatures, patterns compile
  - `texts.py`: Rust literals not found in Python
  - `harvest.py`: strings, `json!` values and files of tests/guard.rs per test function
  - `cases.py`, `scenarios.py`, `tabcases.py`: the events; sets `strings`, `values`, `own`, `tabs`, `mutated<N>`
  - `compare.py [--cli] [--cov] [--only TEXT] [--limit N] [--seed N] [--set a,b]`: both tools one after the other on one path under
    /dev/shm, compares stdout, exit code, stderr and every file; shows errors that ended the Python call and errors a handler
    swallowed; full list in `diffs.txt`; `GUARD_TOOLS=<dir>` runs a mutated copy (`T8/mut` lacks `__getitem__`: 9 of 100 tab cases differ)
  - `peek.py TEXT [N]`: both answers of the first cases whose name holds TEXT
  - `patterns.py [N] [SEED]`, `probes.py`, `slow.py [SIZE] [SECONDS]` (written, never run)
  - `consts.py`, `rules.tmpl`, `retouch.pl`, `draft.py`: made rules.py once; do not run them again
- The session's state in the temporary home is set by the tool itself from typed prompts (`typed` of a case). The live guard refuses
  a command text that names the real marker files; do not write such names into scripts.

## Findings of the reviews
Findings of both reviews and of my own runs (`qa-artifacts/T8/open-fixes.md`), all in the code since 07:20:

| Finding | State | Shown by |
|---|---|---|
| T8-1 timer cancelled when `run` ends (`limit_time(0)` in `finally`) | fixed | by reading; no test that rings the timer late |
| T8-2 `cat fordo; sleep 5` (`waits_in_loop`) | fixed | not rerun: `patterns.py` has the words `fordo`, `whiledo` now |
| T8-3 comments tagged `history` | fixed | `rule-checks.sh comments T8` tags none in guard/ |
| T7-1 deep nesting: `_closing` keeps the ends found (`_Ends`), recursion replaced by `_nested` | fixed | `nested.py`: 3,000 levels of `"$(…)"` denied as before, 0.22 s against 2.68 s |
| T7-2 I/O error while a folder is listed (`_entries` in notes.py) | fixed | by reading; no test with a failing iterator |
| T7-3 tool name before `input` (`_command_in`) | fixed | by reading |
| T7-4 five helpers without a caller removed from rt.py | fixed | `static.py`; the compiled tests use `head_chars` once: there it is `text[:70]` |
| T7-5 | no change (leader) | |
| own 1 `ANY_HEREDOC` quote group: the pattern has no groups now | fixed | `patterns.py` still compares its groups 1 and 2: change that check to the span only |
| lines over 120 characters | fixed | `lines.py` prints none |
| `ps` through `programs.program` | fixed | not run on its own (a 🏁 report with a recorded team Chrome) |
| `E2E_LINT` in the repaired form of snippets/lint.py | fixed | not timed |
| combining marks: `as_words` in `history_comment` only | fixed | `compare.py --set marks`: 2 of 5,864 cases differed before, 0 of 2,500 after |
| own 3 shlex costs 0.1 ms per line: lines without quotes, `\` or `#` go through one pattern (`shlex_.split`) | fixed | the comparisons below; not yet against `shlex` on random lines |

## Last checks on the final code (fifth agent, 07:22 to 08:00)
### Long inputs: `slow.py`, 4,004 calls of 20 KB and the slow ones at 100 KB
Times are processor time at 100 KB (at 20 KB where it says so); the timer ends a call after 8 s.

| Input repeated | Cause | Before | Now | Compiled |
|---|---|---|---|---|
| newline, `\r\n` | `WAIT_SLEEP`: every newline of a run was a start | 8 s, out of time | 0.6 to 1.6 s | 3.9 to 5.6 s |
| `do `, `sudo `, `\| sudo ` | `waits_in_loop` read the command again from its start for every `do` (`sudo ` holds `do`) | 7.1 to 7.9 s, out of time | 0.2 to 0.7 s | 0.5 to 1.6 s |
| `\"`, `"\` in a leader's Bash | `QUOTED_TEXT`: every quote read on to the end; now the function `empty_quotes` | 8 s, out of time | 1.6 to 1.8 s | 0.7 to 1.4 s |
| `/`, `//` (over 4,095 slashes) | `find_run_root` never ended: the parent of `//` is `//` | endless, cut at 8 s (already at 20 KB) | 0.05 to 0.3 s | endless (over 60 s at 5,000 slashes) |

The answers of the new forms against the Rust patterns: `patterns.py 12000 4` WAIT_LOOP, WAIT_SLEEP, QUOTED_TEXT 0 different; `loops.py` 300,000 command
lines made of loop words, 21,906 of them loops, 0 different.

Still out of time at 100 KB, left as they are because the compiled tool needs 5 to over 11 s there as well (Claude Code ends the hook after 10 s), so the call goes
through with both: a note of one line full of `"`, `` ` ``, `""`, `"\`, `\"`, `"$(`, `$("`, `` `$( ``, `"user" `, `said: "`, ```` ``` ```` (LITERAL_KIND and USER_QUOTE are searched
before every quote); a leader's `git add `, `git commit `, `xargs `, `xargs sed `, `(cd `; a permission event with `curl `, `curl -o `, `wget `, `wget -O `, `rsync `, `gh api a `.
At 20 KB all of them end in time.

### The two heredoc differences (permission event, `cat <<'EOF'\n` and `python3 - <<'E'\n` at 100 KB)
The compiled tool only ran into its own step limit: it prints nothing after 3 s, where the Python tool answers `allow`. At 19,996 characters, cut at the same place of the
text, both answer `allow`. No fix. The rows with `"$(`, `$("`, `$("$(` differ since the compiled tool crashes there (signal 11, exit -11); ours ends with no answer or passes.

### Fixes shown "by reading" before: `direct.py`, 37 probes, wrong 0
Timer cancelled when `run` ends, and it does end a call that hangs; a folder listing that fails at its third entry keeps the first two; the tool name after `input`, also with an
`input` that is no object; `cat fordo; sleep 5` passes; a final report with a recorded team Chrome: `ps` found on PATH, missing, failing, printing no UTF-8, and a real
process; `shlex_.split` against `shlex` on 200,000 lines, 20,931 with quotes, 0 different.

### The 7 broken cases
A harvested file name without a folder stopped the set-up (`cases.py`): repaired. All 21 cases of that test: `different 0, broken 0`.

### Runs
```output
compare.py strings,values,own,tabs,raw --limit 10000 --seed 12 --cov   cases 10000, events 11637, different 0, broken 0
compare.py --set marks                                                 cases 5864, events 6353, different 0, broken 0, 145 s
compare.py ... --cli --limit 1500 --seed 21                            stopped at the hand-over, no result on the final code
compare.py --set more                                                  cut by its 110 s limit, no result
patterns.py 12000 4      wrong 12, all in "ECHO_ARG, own words" (a newline inside, which its caller never passes); every other pattern 0
loops.py                 300000, hits 21906, different 0
direct.py                wrong: 0
static.py                170 patterns compile; 0 problems
tools/tests test_guard*  Ran 86 tests in 49.4 s, result line in unit1.log
```

## Fix round 1 (review2.md; T7 and T8)
08:12 to 08:25. Prove first: both inputs still gave the reviewer's result (`round1/both-before.out`: the crossing text passes, the loop line takes 7.3 s for a developer
and runs out of time for the leader; the compiled tool denies both in 0.3 s).

| Finding | State | What |
|---|---|---|
| 1 major, `_closing` | fixed | `_Ends.within(at, size)` gives a known end only when it lies inside the part; both lookups in shell.py use it |
| 2 major, `waits_in_loop` | fixed | the search goes on from the loop word it found (as proposed); on top `split` keeps how far `;` and newlines were looked for, so `rfind` does not read back to that word for every `do` |
| 3 minor, `(AC-T10)` | fixed | mark dropped in session.py |

Tests, both in `tools/tests/test_guard_tree.py`, red before the fix and green after it (`round1/red.log`, `round1/green.log`):
- `SharedTree.test_a_quote_that_ends_past_its_part_hides_nothing`
- `Program.test_a_long_line_of_loops_is_denied_before_the_time_limit`: 200 KB through the real program, since at 100 KB the old code could just make it in 8 s; the compiled tool passes it too

```output
both.py       crossing texts: both tools deny (BASE-11); loop line of 100 KB: both deny (BASE-14, COST-3), compiled 0.22 s, Python 0.12 s
nestfuzz.py   7 15000: 60,000 calls, no difference
loopfuzz.py   seed 71, 45 s: 621,800 texts each for waits_in_loop, WAIT_SLEEP, empty_quotes, split, force; different 0
crossfuzz.py  80,000 calls on texts near the crossing one, 64,262 with an answer: old code 7,660 different, now 0
pumps.py      9 loop inputs at 400 KB at most 0.13 s; 9 quote inputs at 100 KB at most 1.00 s
fails.py      the quote inputs that end in `Fail` there: the compiled tool crashes on them (exit -11), so the call passes with both
static.py     170 patterns compile; 0 problems
test_guard*   Ran 88 tests in 37.0s, OK
compare.py    --set strings,values,own,tabs,raw --limit 2500 --seed 31 --workers 2: cases 2500, events 2918, different 0, broken 0, 56 s
compare --cli the same sets, --limit 300 --seed 32: cases 300, events 358, different 0, broken 0, 9 s
```
Not proven: a random text on which the compiled tool never ends is only covered by nestfuzz.py. Python 3.9, Windows and macOS not run.

## Left
- `--set more` (`morecases.py`): cut by a time limit before its result, so its cases are not compared; run it with 2 workers.
- `nested.py` and `direct.py`: they ran before the last changes in rules.py (`waits_in_loop`, `empty_quotes`, `find_run_root`); once more on the final code.
- `uncovered.py cov-final.pickle`: 2,413 of 3,019 lines ran in the 10,000 sample. What no case of it reached is mostly language files, captured output in notes, qc beside the
  developer, a second board with another session; `morecases.py` (set `more`) and the ported tests are meant for these.
- Windows, macOS and Python 3.9 were not run here. Windows has no timer signal: there only the patterns bound the time.

## Results of the fourth agent (06:40 to 07:20)
```output
before the fixes
  compare.py --set raw                         cases 12050, events 12050, different 0, broken 0
  compare.py --limit 10000 --seed 11           cases 10000, events 12052, different 0, broken 7, 214 s
  patterns.py 40000 2                          different: ANY_HEREDOC 1 (a group nobody reads), ECHO_ARG own words 32, all others 0
  the full set was stopped at 22,900 of 49,683 cases for the load; its result is lost
after the fixes
  compare.py strings,values,own,tabs,raw --limit 300    cases 300, events 349, different 0, broken 0
  compare.py --set marks --limit 2500                   cases 2500, events 2711, different 0, broken 0
  static.py                                             169 patterns compile; 0 problems
  braces.py                                             format calls 23 wrong 0
AC-4, median of 20 in ms, load 5.2     bin/run   python3   no bytecode stored   compiled
  plain Bash event, no run                  29        21                  118         16
  leader Bash in a run                      51        34                  166         67
  leader Stop, 21 MB transcript             48        38                  152         97
```
"No bytecode stored" is python3 alone, the first call after an update or a plugin folder that cannot be written: only there a leader's call is over 150 ms.

Accepted difference (combining marks): the other patterns with `\w` or `\b` (USER_TAG, USER_QUOTE, SAID_BY_USER, USER_HEADING, GUESSED_READING, LITERAL_KIND, the
shell patterns) keep Python's reading. 5,864 cases with decomposed Vietnamese beside their key words showed no difference in them.

## Commands
```output
static.py        169 patterns compile; 0 problems
compare.py --set own --limit 2500          cases 2500, events 6165, different 0, broken 0, 57 s
compare.py --limit 1500 (strings, values)  cases 1500, events 1663, different 0, broken 4, 45 s
compare.py --set values,own --limit 2300   cases 2300, events 5313, different 0, broken 35, 27 s
compare.py --set tabs                      cases 1608, events 1608, different 0, broken 0, 38 s   (135 different before the fix)
patterns.py 4000                           same text 119, other 32, wrong answers 0
probes.py                                  wrong: 2 (stdin a folder; ulimit -n 3: libm not loaded)
guard-tests (before the fix)               84 passed; 1 failed; finished in 244.23s
```
"broken" were cases whose harvested files clash (a file where a folder stands); compare.py skips such a file since 06:32.

## Prove first: patterns that run away
Probe of all 94 patterns at 3,000 and 12,000 characters. None is exponential among the pumps tried; the timer is the second line of
defence. Rewritten: ECHO_ARG, CODE_CHANGES, USER_QUOTE, LIGHT_ROUTE, TEAM_NOTE_TARGET, TEAM_WRITE, SCRIPT_TARGET, WAIT_LOOP
(`waits_in_loop`), CD_INTO, LEADER_CD, LEFT_HEADING. All of them gave the same answers as the Rust text in `patterns.py`.
Left as they are: QUOTED_TEXT (0.55 s at 12,000 on `"\` repeated: measure at 100 KB), ASKS_USER (input at most 600 characters),
ACCOUNTS_SHARED, SPEC_COMMENT, FIRST_WORD, LEAD_CD (only used anchored with `match`).

## Deviations from the Rust code
- `limit_time`: a timer signal ends the call silently after 8 s, also inside a pattern search; it stands in for the backtrack limit
  of 50 million steps. Windows has no such signal, so there only the patterns themselves bound the time.
- `remaining(?: items| work)?+` in LEFT_HEADING is possessive, which needs Python 3.11: written as `(?=(…))\1`.
- `plugin_root` starts from the module's own path instead of argv, CLAUDE_PLUGIN_ROOT and the running program.
- `{line!r}` is Python's own repr, where the Rust code carried a short table of unprintable characters.
- `shown_line` builds the quoted form of refused note lines; combining marks as `\u{301}` is assumed, check with the oracle.
- Names of the flow: `pre_tool_use` became `denial`, `common_denial`, `agent_denial`, `leader_denial`, `spawn_denial`, same order.
- Expected small differences: `\w` / `\b` beside combining marks, letters counted with `isalpha`, `strip()` on U+001C to U+001F.
- `guard.session` is the function `session`, as in the Rust module; the module is `guard.sessions`.

## Defects found in the Rust code
- An unclosed `"$(` 50 levels deep, or a heredoc inside each of 50 levels, ends the compiled tool with a crash (signal 11), so the call passes; ours
  ends with exit 0 and no answer, the same outcome (`nested.py`).
- Not a defect but worth knowing: `leftover_board` lists the transcript's folder, so a missing folder ends the call silently.

## Failure cases
- a denial lost since an error was swallowed: one found (tabs in a heredoc) and fixed; compare.py now reports every swallowed TypeError,
  AttributeError, NameError, KeyError, IndexError
- a wrong reason text: compared in every event, `different 0`
- a slow pattern: `slow.py`, table in "Last checks on the final code"
- a stop check that loops: up to four events in a row per random session, state files compared, `different 0`
- probes: closed stdin, stdout, stderr, full disk, reader gone, no JSON, empty, bad UTF-8, deep JSON, 5,000 nested substitutions, memory
  limits, HOME unset, no temp folder, folder gone, interrupt: exit 0, nothing on stderr

## Not mine / to report
- `lint.py` (T6): no difference seen in it so far.
- A stdin that is a folder, or no free file handle, ends the interpreter itself with a text on stderr (exit 1, 127); only `bin/run` could cover it.

## Self-review
- Scope: only the eight guard files, the two notes files and scratch in `qa-artifacts/T8/`. In the last pass only `rules.py` changed: WAIT_SLEEP, `waits_in_loop`,
  `empty_quotes`, `find_run_root`.
- A denial lost to a swallowed error: compare.py reports every swallowed TypeError, AttributeError, NameError, KeyError, IndexError; the ones left come from inputs of a wrong type,
  where both tools let the call through.
- `find_run_root` departs from D34 (a defect ported as it is) by order of the leader: the compiled tool never ends there, so no answer of it is lost.
- Not tested: a system without `setitimer`; a transcript over 80 MB.

## Skills called
ai-dev-team:implementation

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| AC-1 | pass | round 1: `round1/both-after.out`, both inputs answered as by the compiled tool; crossfuzz.py, nestfuzz.py, loopfuzz.py, compare.py (also `--cli`) different 0 |
| AC-2 | pass | static.py: standard library only, 170 patterns compile, 0 problems; Python 3.9, Windows and macOS not run here |
| AC-4 | pass | round 1: loop line of 100 KB 0.12 s, 400 KB 0.05 s in the function (`round1/pumps.out`); before: timing.out, slow.out |
| AC-5 | pass | probes.py and direct.py: exit 0, nothing on stderr; the timer is cancelled when `run` ends |
| SEC-1 | pass | no print or log in the guard files; exceptions carry no value; errors end in the catch-all of `run` |
| BASE-1 | pass | `git status`: only tools/team_tool/guard/ of this task's files |
| BASE-2 | pass | round 1: same answers as the compiled tool, evidence as AC-1 |
| BASE-3 | pass | round 1: both new tests red in `round1/red.log`, green in `round1/green.log` |
| BASE-4 | pass | `### Runs` above, logs in qa-artifacts/T8/ |
| BASE-5 | pass | long runs through run-heavy.sh; no process and no /dev/shm/gc-* folder of mine left |
| BASE-6 | pass | `rule-checks.sh comments`: no line of guard/ tagged history, long-block or names-next-line |
| BASE-9 | pass | event read as strict JSON, no shell call, `ps` started by its full path (`programs.program`) |
| BASE-11 | pass | no checkout, stash or restore; rules.py copied to qa-artifacts/T8/rules.before-long.py before the change |
| BASE-14 | pass | long runs as background tasks, no wait loop |
| BASE-15 | pass | only my own tasks stopped, with TaskStop |
| BASE-21 | pass | temporary homes only; no environment value in a log |
| BASE-51 | pass | old code only in a copy (`round1/old`, `round1/before`), project files never put back or mutated |
| COST-8 | pass | edits of one file in one pass |
| COST-16 | pass | notes complete, handed back before 250k |
| COST-26 | pass | only the guard tests ran, not the whole suite |
