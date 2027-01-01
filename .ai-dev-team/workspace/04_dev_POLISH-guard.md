# POLISH-guard Leftovers of the run in the guard and the scripts
- 14:57 started, base 6960144, tools: Bash, Read, Edit, Write, Skill, ToolSearch, SubagentHandback
- 15:01 read. Prove first, P1: one call climbs up to 40 open brackets for each of 2,400 strings and matches CALLEE, OBJECT and ARROW on the same text each time (195,000 searches, 1.9 of 2.6 s under the profiler; 2.1 to 2.4 s plain). Time grows in line with the size (1.07, 2.15, 4.68 s for 22, 45, 90 KB); the work per bracket can be kept, so no reference loop is needed.
- P6 cause: `team-browser.sh stop` ends its watcher and leaves the watcher's own `sleep 30`; the stand-in browsers leave `sleep 1` the same way (test_scripts_browser.py; board and start leave none).

## Failure cases
- a guard pattern that refuses ordinary calls or misses a reworded case: test test_mask.py::test_calls_that_print_none, ::test_calls_that_print_a_secret; test_guard3_start.py::test_what_counts_as_reading, ::test_a_call_that_acts_is_no_reading, ::test_a_hand_off_in_the_middle_of_planning_passes
- other states of a plan reviewer's message: test test_guard3_speed.py::test_a_mode_word_inside_a_sentence_starts_no_verifying
- a severity word that names no finding: test test_scripts2_misc.py::test_a_severity_word_that_names_no_finding
- a large hostile input: test test_guard3_scripts.py::test_a_server_start_among_odd_text_is_read_fast
- processes that outlive a stop: test test_scripts_browser.py::test_team_browser_starts_hidden_and_shows_a_window_only_for_open
- claims without a current run: n-a: all evidence below is from the final code
- a user's words in a team note: n-a: none is quoted
- 15:09 P1 to P6 written, each test red before its code; related set running on the final code

## Parts
- P1 guard/drivers.py: what stands before a bracket (object, callee) and whether an arrow stands in it is matched once per bracket. Worst case of the test, CPU time, alternated under the same load: old 3.69, 3.63 s; new 0.53, 0.39 s. `_Script.goes` gives the same answer on 24,000 random texts (old against new, qa-artifacts/POLISH-guard/same.py). The limit of 2 s is unchanged; the known-red line can go.
- P2 guard/leaks.py: no filter makes an environment listing pass any more; `| wc -l`, `grep -c`, `> /dev/null`, `compgen -e` and `env NAME=value command` do. The deny text names `compgen -e` and why a filter does not help.
- P3 rule-checks.sh verdict-gate: one function reads a line in lower case, in brackets, bold, heading, list, quote or table cell. A plain word counts only as a label (colon, dash, bold, a file:line) or as before; a count of none or 0 and a table header do not count. Old against new on this machine's verdict files: they differed on three files; one now reports a `### [major]` more, which is P3; the other two (a line that quotes an example in backticks, `[major, D79]`) were mistakes of the first version and now read as before, with a case each.
- P4 L1 guard/shell.py `ACTS`; L2 and L3 guard/rules.py `PLANS`, `PART`, `CHECKS_CODE`. All wordings of review-T47.md are cases, with counter-cases.
- P5 hooks/hooks.json description.
- P6 team-browser.sh: the watcher ends its own `sleep` when stop ends it. scripts_support.py: the stand-in browsers are one process. test_scripts_browser.py no longer makes run-heavy.sh stop anything.

- Files changed: hooks/hooks.json, skills/project-profiling/references/{rule-checks,team-browser}.sh, tools/team_tool/guard/{drivers,leaks,rules,shell}.py, tools/tests/{scripts_support,test_guard3_speed,test_guard3_start,test_mask,test_scripts2_misc,test_scripts_browser}.py
- Outside the row's files, needed by P2, P3, P6: team-browser.sh, scripts_support.py, test_mask.py, test_scripts2_misc.py, test_scripts_browser.py
- Deviation, P2: `env | rule-checks.sh mask` was refused before (test_mask.py) and stays refused: the mask knows only some shapes of secrets. The mask way stays open for process listings.
- BLOCKED-STEP: an equivalence probe over whole scripts that name the browser server was refused by the guard (BASE-29) and not sent again; the probe used compares `_Script.goes`, the only code changed, on texts without that name.
- Edit methods: Edit, git apply, perl -pi for single substitutions.

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| wait for a process state in a test | scripts_support.py | reused `wait_until` |
| exclusions after plan words | guard/rules.py | extended `PLANS`, shared `NOT_ITS_PART` |

## Self-review
- correctness: fixed while reviewing: a backtick example counted as a finding, `[major, D79]` lost, "Start verifying T1, its diff is on ..." missed, `sed -n '/show me/p'` taken for a write
- edge cases: unclosed quotes and long digit or space runs: bounded repeats in the new patterns
- contracts: exit codes and texts of verdict-gate unchanged
- errors: a stop while the watcher asks the browser waits for that request, at most 10 s, then the watcher ends
- tests: every new behaviour has denied and allowed cases
- maintainability: two unused patterns of leaks.py removed
- performance: patterns still compile on first use; P1 above
- security: P2 only refuses more

## Mutations
- none: every new test was seen red on the code before

## Proof results
n-a: no proof scripts

## Commands
```output
python3 tools/check_plugin
ok: 58 files, 22 rule packs
claude plugin validate .
Validation passed
```
Inside run-heavy.sh check_plugin reports two cases of run-heavy.sh itself, which meet the outer caller's slot; run as the brief writes it, it is ok.

## Hand-over
none

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | every change belongs to P1 to P6; files outside the row are listed above |
| BASE-2 | pass | exit codes and texts of verdict-gate kept, test_scripts2_misc.py VerdictGate |
| BASE-3 | pass | red runs of 15:02 to 15:04: 10 + 1, 19, 6, 16 and 1 failures, then none |
| BASE-4 | pass | qa-artifacts/POLISH-guard/a.log, b.log, c.log and ## Commands |
| BASE-5 | pass | related set through run-heavy.sh, nothing left running |
| BASE-6 | pass | `rule-checks.sh comments` lists 8 added comments, all tagged other |
| BASE-9 | pass | leaks.py refuses every filtered environment listing, test_mask.py |
| BASE-14 | pass | three background tasks, no waiting loop |
| BASE-16 | pass | ## Reuse |
| BASE-18 | pass | no agent started |
| BASE-19 | pass | progress lines above |
| BASE-20 | pass | NAMES_ONLY and FIRST_FIELD searched in tools before removal, no other user |
| BASE-21 | pass | only made-up commands as test strings, no environment printed |
| BASE-24 | pass | nothing staged or committed |
| BASE-25 | pass | `python3 tools/check_plugin` as written: ok: 58 files |
| BASE-32 | pass | wording judged by sentence (rules.py PART), no machine hold added |
| BASE-34 | pass | BLOCKED-STEP line above |
| BASE-46 | pass | the related set ran after the last edit |
| BASE-54 | pass | only qa-artifacts/POLISH-guard used |
| BASE-56 | pass | no option or setting added |
| COST-1 | pass | test runs through run-heavy.sh; single files of one class directly |
| COST-5 | pass | the stand-in browsers and watchers end with their test, c.log |
| COST-8 | pass | edit methods above |
| COST-10 | pass | `rule-checks.sh related-tests` list, in a.log, b.log, c.log |
| COST-16 | pass | full output in logs, summary lines here |
| COST-23 | pass | ## Mutations, ## Proof results |
| COST-26 | pass | related files by name only |
| COST-31 | pass | ## Failure cases, ## Self-review |
| COST-39 | pass | c.log: run-heavy.sh stopped nothing of test_scripts_browser.py |

n-a: BASE-7, BASE-10 (the brief) · BASE-8, BASE-17 (no dependency or shared tool) · BASE-11, BASE-12, BASE-13, BASE-15 (no such action on the tree, another repository or a process) · BASE-22, BASE-23, BASE-26, BASE-28, BASE-36, BASE-39, BASE-43, BASE-44, BASE-53, BASE-55 (no app, schema, screen or stored value) · BASE-27, BASE-30, BASE-31, BASE-42 (no shared data, container or test setting) · BASE-29, BASE-40, BASE-41 (no account or outward write) · BASE-33, BASE-48 (no other system) · BASE-35, BASE-45, BASE-52 (leader's files) · BASE-37 (no app) · BASE-38 (no formatter run) · BASE-47 (no value read elsewhere) · BASE-49 (no unknown program) · BASE-50 (verifier) · BASE-51 (no mutation)
n-a: COST-2, COST-3, COST-6, COST-7, COST-11, COST-13, COST-15, COST-17, COST-18, COST-19, COST-20, COST-21, COST-24, COST-25, COST-27, COST-28, COST-30, COST-37, COST-38 (no screen, golden, e2e, load, merge, flake or compiled build; rounds are the leader's) · COST-4, COST-9 (merged into other rules)

## Related set
15:11, final code, run-heavy.sh, three groups: a.log 230 tests OK (147 s); c.log 147 OK, 1 skipped (186 s); b.log: Ran 65 tests in 227.746s OK 

## Quick pass 1, 15:20, base 1eb325a
- V1 fixed: guard/shell.py AWK_TEXT, _acts: text that never closes is matched once to the end and kept. 30 KB of escaped quotes: red at 4.2 s, now under the 1 s limit; same answer as before on 100,000 random texts (qa-artifacts/POLISH-guard/awk.py).
- V2 fixed: rule-checks.sh finding(): count rows of several cells, `Blocker: 0 | Major: 0` (each part is read, so `Blocker: 0 | Major: 2` counts), `-`, `no`, and a further word between the severity and the file name.
- V3 fixed: an id, a tick box, `(major)` and a `Severity:` line count. Below a finding whose own line has the tag, a `Severity:` line counts only after the next heading, so a `[fixed]` finding stays closed.
- Known limit: `**Major** missing check`, capitalised with neither a colon nor a file:line, is not counted, as `**High** priority criteria pass` reads the same.
- Red first: 1 case of V1, 11 of V2, 9 of V3. Final code: test_guard3_start 16 OK, test_scripts2_misc 11 OK, `python3 tools/check_plugin` ok: 58 files.
- The related set of round 0 ran before this pass; only these two test files ran again, as asked.
