# T48 verify (single verifier: diff review, then proof), commit a1363c9 against master; re-check on 0ff3a30

Skills loaded: ai-dev-team:code-review-checklist, ai-dev-team:qa-verification. Probes and their scripts: `qa-artifacts/T48/verify/`.

## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| Rule texts | resource-budget.md, gates.md, rule-packs.md, implementation/SKILL.md, project-profiling/SKILL.md, e2e-quality.md | P1, P2, P3 | passed |
| Parallel runner | tools/run_tests.py, tools/tests/test_run_tests.py, .claude/CLAUDE.md, README.md | P4 | passed |

## Findings

**[major] [fixed] 1. tools/run_tests.py:99-113, 213-216, 265-271 — a stopped run leaves test processes behind (P4)**
Scenario: every worker gets a session of its own, so Ctrl-C or a closed terminal no longer reaches the tests; only `stop_rest` does. It misses these cases, each reproduced:
- a second Ctrl-C or SIGTERM while the first is handled ends the `finally` loop early: 2 of 4 hanging files keep running (`sig.py m INT 2`, `m TERM 2`);
- SIGHUP (terminal closed) has no handler: nothing is stopped (`d HUP`);
- a child started with a replaced environment has no mark and is never found, also in the worker's own session and after a run that ends green: the line then names another leftover and this one stays (`drive.py e`). `tools/tests` starts children with cleared environments (accounts_support.py:692, test_units.py:302, scripts_support.py:435);
- without `/proc` only the direct Python child is killed, not what it started (`d TERM 1 noproc`);
- an inner runner replaces `RUN_TESTS_UNIT`, so stopping the whole run while test_run_tests.py works leaves the inner runner's tests (`n TERM`: 4 left).

Fix: kill the worker's own process group (`os.killpg(process.pid, SIGKILL)`, its session starts as one group) before reaping it, and then the marked processes; handle SIGHUP as SIGTERM; ignore further SIGINT, SIGTERM and SIGHUP once the clean-up has begun; give every unit a variable name of its own, so an inner runner keeps the outer mark. By reading, not reproduced: a signal between `Popen` and `running.append` loses the unit too: register it at once. Add a test for the second signal, for SIGHUP, and for a child with an empty environment in the same session. What starts a new session with an empty environment stays out of reach: say so in the docstring.

**[minor] [fixed] 2. tools/run_tests.py:122-130 — the result is read from the printed text**
Scenario: a test that prints `Ran 2 tests in 0.1s` and then ends the process with `os._exit(0)` makes a file with a failing second test `ok 2 tests` (`a/test_imit.py`). Contrived; every other early end is red.
Fix: let the worker use `unittest.main(exit=False)` and write `testsRun` and the skips to a file or pipe the runner gave it; a missing record is red.

**[minor] [fixed] 3. tools/run_tests.py:128 — a class skipped in `setUpClass`, or a module that raises `SkipTest`, is red**
Scenario: unittest does not count such tests (`OK (skipped=1)`, exit 0), the runner shows `RED 0 tests (1 skipped; 2 collected)`. No file does this today, and the error is on the safe side.
Fix: with the record of finding 2, accept the difference when it is explained by class or module skips and name it.

**[minor] [fixed] 4. tools/run_tests.py:166-170 — one module that prints at exit, or ends the process on import, breaks the count for all files**
Scenario: `atexit` output becomes the last line, `json.loads` raises, and the run ends with a traceback and code 1 without running a test (`c/`).
Fix: write the count to a file instead of the last output line, and name the module in the message.

**[minor] [fixed] 5. tools/run_tests.py:6 — the header leaves out the codes of a stopped run** (143 on SIGTERM, 130 on Ctrl-C).
Fix: add them.

**[minor] [fixed] 6. skills/dev-team/references/resource-budget.md:53 — COST-3: waits without a `sleep` are no longer named**
Scenario: the old list forbade `while ! test -f …` and `until grep …` as such; the new one only a loop "with a `sleep`", so a busy loop reads as allowed.
Fix: "a `for`, `until` or `while` that waits, with or without `sleep`".

## Rule check T48
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | 10 files; each outside the board row removes a contradiction, allowed by the leader |
| BASE-2 | pass | round 1: P4 "no process left behind" holds on Linux, limits named in the header; exit codes as the header says |
| BASE-3 | pass | notes: tests written after the runner, 6 mutations red, what was not mutated is named; self-attested |
| BASE-4 | pass | notes: runner, check_plugin and validate output; check_plugin run again here: ok |
| BASE-6 | pass | the comments of run_tests.py, those of round 1 included, each give a reason the code does not show; none tells history or passes 3 lines |
| BASE-9 | n-a | no outside input, query or auth code |
| BASE-15 | pass | the runner kills only its own unreaped child's group, processes with its own random mark, and what these started |
| BASE-20 | pass | no reference to the discover command is left in skills, agents, README.md or CLAUDE.md |
| BASE-32 | pass | compared with D49 (P1 to P3 in full), D44 (no text holds work for the machine), D42 (27492 of 27500 bytes, budget not raised) |
| BASE-46 | pass | round 1 probes ran on 0ff3a30; the whole folder on this commit is the leader's run, its result not seen here |
| COST-23 | pass | mutations 6, one over the cap with its reason; no proof scripts |
| COST-26 | pass | the whole-folder runs are allowed by the brief |
| COST-31 | pass | round 1: the cases of a stopped run, a foreign process and a hanging clean-up are listed with their tests; the stopped-run cases were red on the former runner, the foreign-process case is a guard that was green on both |
| CLAUDE.md, plugin rules | pass | English, generic wording, no version bump, no attribution, rules rewritten under the same IDs, README and CLAUDE.md changed together |

## Evidence per criterion
| Criterion | Status | Evidence |
|---|---|---|
| P1 | pass | COST-23 Proof set: both roles, own replay, probe or measurement, a sample of up to about a minute, same tests and count, speed figure no result, whole set once per round in the background on the final code |
| P2 | pass | COST-26 second bullet, section 2 (a run with workers is heavy, so through run-heavy.sh), gates item 5, TDD step 6. One call, workers or pool runner, alone again, both told, shared database, port or stack in turn, whole suite at sign-off |
| P3 | pass | COST-26 first paragraph, TDD steps 1 and 4, Applying feedback; BASE-14 and agents/developer.md both allow work meanwhile |
| Nothing lost in shortening | pass | word diff of resource-budget.md read in full (`wd.py`): the rerun alone (COST-1, COST-10), a round's own files (COST-10) and the workers (COST-23) stand in COST-26; the owner of a red in gates **Unowned reds**; exception: finding 6 |
| No conflict between texts | pass | searched skills, agents and README for related runs, sign-off, parallel mode, rerun alone and end of turn: no text contradicts P1 to P3; COST-28 agrees with "red only in the pool" |
| P4: no test lost | pass | `count.py`: round 1: discover 553, runner 553, no difference in any file |
| P4: red is never green | pass | 22 made-up files: failure, subtest, load error, `setUpClass`, `setUpModule`, `tearDownClass`, unexpected success, `sys.exit(0)`, SIGKILL, SIGSEGV: all red; expected failure and skip: ok; `load_tests` and a file name that is no module count 0, as discover does. Run again in round 1, with 10 more files: exception finding 7 |
| P4: split by class | pass | test_scripts2_heavy.py split into its two classes through run-heavy.sh: 36 of 36 tests, 107 s of work in 65 s, green (`split-real.txt`); imported classes keep a file whole |
| P4: choice of files | pass | a duplicate argument runs once; an unknown name or option: code 2, nothing runs |
| P4: no `/proc` | pass | with every `/proc` access failing: 8 workers from the CPU count, run ok, code 0; round 1: stopping leaves nothing |
| P4: SIGTERM, Ctrl-C | pass | round 1: codes 143, 130 and 129, also with two or three signals, nothing left; under `timeout` 5 of 5 |

## Re-check round 1
Commit 0ff3a30 against a1363c9, all three files of the diff read; probes run on this commit. Findings 1 to 6 above are kept as they were raised.

| Finding | State | Evidence |
|---|---|---|
| 1 major, processes left | fixed | `probes.sh` again: INT, TERM, HUP, two and three signals, no `/proc`, empty environment after a green run: nothing left, codes 130, 143, 129; `timeout.py` 5 of 5 clean. Nested runner: the new case test_a_stopped_run_stops_the_runner_a_test_started, red on the former runner in the developer's log |
| 2 minor, printed result | fixed | `a/test_imit.py` is red; the result comes from a report file |
| 3 minor, class or module skip | fixed | `test_skipcls.py`, `test_skipmod.py` green and named; a red class beside a skipped one, and an error in a class clean-up after the skip, stay red |
| 4 minor, one module breaks the count | fixed | `c/` green; the new case for a module that quits on import |
| 5 minor, header codes | fixed | header lines 6 and 7 match the codes seen |
| 6 minor, COST-3 | fixed | "that waits, with `sleep` or not"; 27492 of 27500 bytes, check_plugin ok |

What the new code could break:
- Foreign process killed: no case found. The group is killed only while its leader is not reaped, so its id cannot be reused; the rest needs the unit's own random mark or a parent among its processes. The neighbour case covers a second run.
- Test lost: discover 553, runner 553, no difference in any file.
- Clean-up that hangs: each step ends after 5 s and names what stays.

New findings, both minor:
- [minor] 7. tools/run_tests.py:78, 203 — the record has no verdict, so red depends on the exit code. Scenario: a file whose `atexit` handler calls `os._exit(0)` has a failing test and is shown `ok 1 tests` (`h/test_exitafter.py`). unittest alone also exits 0 there, and no file of tools/tests does this. Fix: put `result.wasSuccessful()` into the record and make the file red when it is false.
- [minor] 8. tools/run_tests.py:9-11 — the header is too narrow for Windows. Scenario: without killpg, `/proc` and ps, a stopped run leaves what its tests started too, not only a file that ended by itself (`nowin.py`, simulated: 3 of 3 left). Fix: "on Windows everything a test file started".

The leftovers the header names are otherwise stated rightly and acceptable: a process in its own session, with a replaced environment and an ended parent, has no link to the run that could be followed without risk to foreign processes; SIGKILL cannot be handled; the other two are limits of systems this repository's tests do not mainly run on.

## Files read
| File | Part |
|---|---|
| tools/run_tests.py | read |
| tools/tests/test_run_tests.py | read |
| .claude/CLAUDE.md | read |
| README.md | read |
| skills/dev-team/references/gates.md | read |
| skills/dev-team/references/resource-budget.md | read |
| skills/dev-team/references/rule-packs.md | read |
| skills/implementation/SKILL.md | read |
| skills/project-profiling/SKILL.md | read |
| skills/qa-verification/references/e2e-quality.md | read |

APPROVED T48
