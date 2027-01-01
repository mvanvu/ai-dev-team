# Verify T42, round 3
Diff `c70b1bd..10564f7` (`task/t42b`). 2027-01-01, 15:03-15:13. "False skip" = the file passed once, its input changed, and `test-once` skipped it with exit 0. The findings were reproduced with the stand-in runner of `test_scripts_once.py`; finding 3 and the flow also with real Flutter 3.47.9. Probes: `qa-artifacts/T42/verify/` (`probe.py text|files|pkgs`, `probe2.py`, `probe3.py`, `churn.py`).
Tools: Bash, Skill, SubagentHandback; no screen, no browser. Project files written: none.

The design holds: key, record, store and state comparison gave no false pass. The gaps are in the look at the text, where a file left out of the key is not recognised when a test names it.

## Findings
**[major] 1. dart_inputs.py:18-20, test_store.py:20-32 — outputs left out of the key are recognised in one spelling only**
Scenario: false skips, with the named file changed and git-ignored:
- `File(p.join('build', 'x.json'))`, `File(join('coverage', 'lcov.info'))`
- `Directory('build').listSync()`, `Directory('test/failures').listSync()`
- `File('ios/Pods/x.json')`, `File('.idea/x.json')`
The sign needs a slash after `build`, `target`, `failures` or `coverage`. It has no pattern at all for `Pods`, `.idea`, `.gradle`, `.symlinks`, `.venv`, `__pycache__` and `flutter_export_environment.sh`, though the comment at test_store.py:20 says it looks for all of them.
Fix: build the sign from `OUTPUTS`, `OUTPUTS_BESIDE` and `GENERATED`, and accept a closing quote as well as a slash (`['"/]NAME['"/]`, not followed by `:`, so `{'build': 7}` stays skippable). Add the cases above to `test_what_can_reach_more_…`.

**[major] 2. dart_inputs.py:15-17, 25 — files outside the repository are missed**
Scenario: false skips, with the outside file changed: `File('$root/../../out/x.json')` where `root = Directory.current.path`, and `File('test/../../../out/x.json')`. `File('/data/x.json')` and `File('/workspace/x.json')` are recorded and skipped as well. `CLIMB` counts `../` only directly after the quote; absolute paths match only a list of known folders.
Fix: count the longest run of `../` anywhere in a string against the depth (`'$root/../contracts/x.json'` stays skippable), and take `File(`, `Directory(` or `Link(` with any text starting in `/` as outside.

**[major] 3. dart_inputs.py:73-75, 101-103 — `dart test` never skips anything**
Scenario: a real package with one pure test importing `package:test`. Both runs ran it, 0 recorded; `--why`: "uses package:test, which connects to servers". The browser runner inside `package:test` names `WebSocket`. Every `dart test` file importing it therefore always runs, while HELP, R4 and the R7 sentence promise the skip. The safe direction, but half of the feature does not work, and the notes list `dart test` as not measured.
Fix: leave the test packages themselves (`test`, `test_api`, `test_core`, `matcher`) out of `connects`, and add `package:test` with such a source to the hosted packages of the test world.

**[minor] 4. test_once.py:192, 185-189 — the exit code is lost when a test file disappears during the run.** The runner passed (exit 0) and the file was deleted meanwhile: `FileNotFoundError at pathlib.py`, exit 101, no summary. Never a false green, but against R4 and possible in a shared tree. Fix: no look at the text when the state changed, and read the text in `Reach.of` inside its `try`.

**[minor] 5. test_store.py:211-218, test_once.py:196 — a failure mark that cannot be written is dropped silently.** With `red/` not writable, a red `--full` run after a green one leaves the green record, and the next run skips the file. Needs a flaky test and a broken store. Fix: on a failure also delete the green record.

**[minor] 6. dart_inputs.py:53-54, 73-75 — hosted packages are searched only for servers, and only the one named.** Recorded and skipped: a package that reaches a server through a second package, and one that starts programs (`package:process`). R3 asks for local helpers only, so this is a limit: name it under "Not seen" in HELP, or search for `Process` too.

**[minor] 7. test_store.py:74 — a submodule at `worktrees/<name>` drops out of the key.** Its git folder ends in `/modules/worktrees/<name>` and reads as a worktree. False skip reproduced. Fix: match `/\.git/worktrees/[^/]+`.

**[minor] 8. test_store.py:181 — an ignored file changed and put back during the run is not noticed.** The write time is compared for files of git only (`.env` touched during the run: 1 recorded). R2 says nothing is recorded then. Fix: compare all, or state the limit in HELP.

**[minor] 9. Size: 674 lines against 300 to 400.** No unreachable code found. What can go without touching R1 to R5, about 70 to 90 lines:
- the "differs since run" part: `tell_difference`, `marks`, the `last` records; with it goes the only trace of variable values in the store
- `KEYED` and the rarer options (`--track-widget-creation`, `--test-assets`, `--chain-stack-traces`): unknown options run as given anyway
- grouping by run in `tell_skipped`; HELP repeats the notes

## The questions of the brief
| Question | Answer |
|---|---|
| Can a red test be skipped? | Yes, by 1 and 2; 5 to 7 in rare set-ups |
| Ignored files, also inside an untracked folder; submodule; link to an outside file; `assume-unchanged`, `skip-worktree` | changed, all ran again |
| Packages, SDK, environment, arguments, folder | in the key (code read, `test_any_difference_…` green) |
| State changing during the run; files appearing and vanishing (25 runs) | nothing recorded on a change; no crash |
| Flaky | red after green on one state: the next run ran it and did not record it |
| Two writers, damaged store | atomic replace, name and age checked; cases green |
| D47 exception | holds: named folder or listing from a computed or root path always runs |
| Server, address, clock in test or helper | always run; product code is the stated limit |
| Exit code and output | kept with the real runner (0 and 1); exception: 4 |
| Secrets | no value in store, `--why` or messages (`--token=…`, `--dart-define=…`, a multi-line variable). Kept: variable names and 4 hex digits of a hash per value, in 0700 folders |

**Deviations.** The date in the key holds: product code can read the day unseen, and a run over midnight records nothing. CI scripts as given holds: R4 asks for it.

## Requirements
| Req | Result | Evidence |
|---|---|---|
| R1 | fail | finding 1: outputs out of the key and not recognised; the rest of the key holds |
| R2 | pass | probes of flaky, red after green, change during the run; limit: 8 |
| R3 | pass | 32 signs in 5 places green; limits: 6 |
| R4 | fail | finding 3; 4. Real Flutter: 2 of 2 ran (23.5 s), then 2 of 2 skipped with run and folder (0.1 s); red file: exit 1, runs again |
| R5 | pass | damaged, foreign, old, future records and 4 writers green; limit: 5 |
| R6 | pass | queue lines not in the diff; no unused code; size: 9 |
| R7 | pass | sentence in the notes; true for Dart only after 3 |

Files outside the repository (brief, "judge above all"): fail, finding 2.
Run: `test_scripts_once.py` through `run-heavy.sh`: 17 OK in 27 s. `check_plugin` ok.

## Files read
| File | Read |
|---|---|
| tools/team_tool/test_once.py | whole |
| tools/team_tool/test_store.py | whole |
| tools/team_tool/dart_inputs.py | whole |
| tools/team_tool/test_report.py | whole |
| tools/tests/test_scripts_once.py | whole |

## Rule check T42
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | five files, all of the task |
| BASE-2 | n-a | no interface of an app |
| BASE-6 | pass | comments read by eye: none restates code or tells history; test_store.py:20 is wrong in content (finding 1). `rule-checks.sh comments` found no task base and did not cover the commit |
| BASE-7 | pass | one commit, imperative English, no attribution |
| BASE-8 | pass | standard library only |
| BASE-9 | pass | argument lists to `git` and the runner, no shell text |
| BASE-16 | pass | `run-heavy.sh` and `programs.say` reused |
| BASE-20 | pass | no reader of the removed parser left |
| BASE-21 | pass | diff and store hold no value; the developer's own slip is in his notes |
| BASE-22 | pass | names follow the module |
| BASE-25 | pass | `python3 tools/check_plugin` ok here, 57 files, 22 rule packs |
| BASE-32 | pass | D46 and D47 kept |
| BASE-46 | pass | real runs and cases repeated here on 10564f7 |
| BASE-47 | pass | own search: the modules, `tools/tool.py` and the test file only |
| BASE-52 | fail | R1 and R4 not fully met: findings 1, 3 |
| BASE-56 | pass | options beyond need: finding 9, minor |

n-a: BASE-10, BASE-12, BASE-23, BASE-26 to BASE-28, BASE-30, BASE-33, BASE-35 to BASE-39, BASE-42, BASE-44, BASE-45, BASE-48, BASE-53, BASE-55 (no app, screen, database, container, schema, CI setting or outward write in the diff).

CHANGES_REQUESTED T42

## Round 4
Diff `10564f7..55bee9e`, 2027-01-01, 15:19-15:24. New probes: `qa-artifacts/T42/verify/probe4.py`, with the stand-in runner. Read, not repeated: `r4/final-a.log`, `r4/final-b.log` (both complete). Run here on 55bee9e: `test_scripts_once.py` 21 OK in 16 s, `check_plugin` ok. Project files written: none.

### Findings of round 3
| No. | Status | Where |
|---|---|---|
| 1 outputs in one spelling | fixed; one shape left, see 11 | dart_inputs.py:11-12, 26; test_store.py:22 |
| 2 files outside the repository | fixed for the shapes reported; split climbs left, see 12 | dart_inputs.py:22-25, 35-37, 87-88, 148 |
| 3 `dart test` never skips | fixed, also with the real runner: 1 recorded, then 1 of 1 skipped | dart_inputs.py:10, 71 |
| 4 exit code lost | fixed: exits 0 and 1 kept | test_once.py:189-191, dart_inputs.py:122-125 |
| 5 failure mark dropped | fixed: the pass goes first, a mark that cannot be stored is told | test_store.py:230-238 |
| 6 hosted packages | fixed for servers and programs, through other packages too | dart_inputs.py:92-105 |
| 7 submodule at `worktrees/` | fixed | test_store.py:64-68 |
| 8 ignored file put back | not changed, now a limit in HELP: acceptable | test_once.py:34 |
| 9 size | the named parts are gone; 718 lines in all, 674 before | - |

### Can a red test still be skipped?
Yes, by one shape real projects write (10). The others are rare.

**[major] 10. dart_inputs.py:76-78 — what a shared test package does inside is not looked at**
Scenario: a package `kit` beside the app; `kit/lib/kit.dart` imports `package:test` and imports or exports a file of its own `lib/src/`. The test calls it. Passed once, then skipped on the same state, four cases:
- `src/api.dart` calls `http://localhost:8080` through an HTTP package, imported by `kit.dart`
- `src/api.dart` holds the address, exported
- `src/clock.dart` uses `DateTime.now().hour`, once imported, once exported
`kit.dart` counts as a helper, but a file it names counts only when that file itself names `dart:io` or a test package. A file it imports is not even searched for hosted packages. Control: with `dart:io` in `src/api.dart` the test runs.
Why major: a test-support package with `lib/src/` is the usual layout in a repository of several packages, and D46 and R3 say tests that reach a server or the clock are never skipped. HELP excludes "product code"; this is test code.
Fix: a file named by a helper that is below a `lib` and uses a test package is a helper too, and passes that on to the files it names. Add the four cases to `test_what_can_reach_more_…`, where the package helper always has `dart:io` today.

**[minor] 11. dart_inputs.py:12 — `fast ? 'build' : 'out'` reads as a map key.** False skip of `build/x.json`. Rare. Fix: let a key through only after `{` or `,`.

**[minor] 12. dart_inputs.py:59, 148 — ways up split over two places.** False skips, package one folder deep, file beside the repository: `root = Directory('..')` with `'${root.path}/../out/x.json'` or `join(root.path, '..', 'out', 'x.json')`, and `up = '..'` with `'$up/$up/out/x.json'`. Rare: a test that reads beside its repository, in two steps. Fix: do not take a `Directory('..')` out of the sum; a `..` kept in a name always runs.

**[minor] 13. dart_inputs.py:39-42 — an own walk over a plain folder.** `walk(Directory('ios'))` calling itself reaches `ios/Pods`. Only folders that hold outputs; rare. Fix: name it in HELP.

**[minor] 14. HELP, test_once.py:33-34 — limits not named:** a hosted package that reads the clock (reproduced), build hooks of hosted packages, and the variables left out of the key.

### The stated limits
- An ignored file changed and put back during a run: acceptable as written. It needs two writes in one run, and tools rewrite such files all the time.
- Product code that reads a session variable: acceptable as a limit, because a test or helper that reads the environment always runs. But `## Design` and HELP do not say it: HELP promises "the environment" whole. `TEAM_\w+` also matches a project's own names such as `TEAM_ID`; keep it to the plugin's four (part of 14).

### Requirements
R1 pass · R2 pass, limit 8 · R3 **fail**, finding 10 · R4 pass · R5 pass · R6 pass (queue lines untouched; size above the aim, reported) · R7 pass.

### Files read
| File | Read |
|---|---|
| tools/team_tool/dart_inputs.py | whole |
| tools/team_tool/test_once.py | whole diff of the round, whole in round 3 |
| tools/team_tool/test_store.py | whole diff of the round, whole in round 3 |
| tools/tests/test_scripts_once.py | whole diff of the round, whole in round 3 |

### Rule check, round 4
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | four files of the task |
| BASE-6 | pass | six changed comment lines read by eye, at most 3 lines each, no history |
| BASE-7 | pass | one commit, imperative English, no attribution |
| BASE-9 | pass | `git worktree list` by argument list |
| BASE-20 | pass | no reader left of `marks`, `last`, `tell_*`, `KEYED` |
| BASE-21 | pass | the hash parts of variable values are gone; no value in the store |
| BASE-25 | pass | `check_plugin` ok on 55bee9e, twice; the "2 problem(s)" in `final-a.log` came inside `run-heavy.sh`, per the notes |
| BASE-32 | fail | D46, "tests that need a server or the clock are never skipped": finding 10. D47 kept |
| BASE-46 | pass | logs of 15:18 follow the last edit (15:17:26); own run on 55bee9e |
| BASE-47 | pass | `OUTPUTS`, `GENERATED`, `TEAM` read by the key and the look, one source |
| BASE-52 | fail | R3, finding 10 |
| BASE-56 | pass | nothing beyond the findings |

BLOCKED-STEP: `check_plugin` on a clone with the commit undone, to see its comment check on this diff; `git checkout` refused by the guard (`BASE-24`). Not tried another way; the comments were read by eye instead.

CHANGES_REQUESTED T42
