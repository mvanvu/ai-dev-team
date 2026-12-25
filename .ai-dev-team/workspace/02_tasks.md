# Task board

| ID | Task | Owner | Files | Depends | Rules | Status | Rounds | QP |
|---|---|---|---|---|---|---|---|---|
| T5 | Entry, bin/run, snippets board, close, review, swap (security) | be | tools/tool.py, bin/run, tools/team_tool/__init__.py, tools/team_tool/snippets/{__init__,board,close,review,swap}.py | - | AC-1..AC-3, SEC-1, SEC-3 | done | 1 | 0 |
| T6 | Snippets lint, sessions, procs, plugin; golden-diff (security) | be | tools/team_tool/snippets/{lint,sessions,procs,plugin}.py, tools/team_tool/golden.py | - | AC-1, AC-2, SEC-1, SEC-4 | done | 1 | 0 |
| T7 | Guard, lower half: rt, session, shell, shlex, notes, tabs (security) | be | tools/team_tool/guard/{rt,session,shell,shlex_,notes,tabs}.py | - | AC-1, AC-2, AC-4, AC-5, SEC-1 | done | 1 | 1 |
| T8 | Guard, upper half: rules, entry, comparer (security) | be | tools/team_tool/guard/{__init__,rules}.py | - | AC-1, AC-2, AC-4, AC-5, SEC-1 | done | 1 | 1 |
| T9 | Accounts base: sys, lock, live, clock, watch (security) | be | tools/team_tool/accounts/{sys_,live,clock,watch}.py | - | AC-1, AC-2, SEC-1, SEC-2, SEC-4 | done | 0 | 1 |
| T17 | Accounts commands (mod) (security) | be | tools/team_tool/accounts/__init__.py | - | AC-1, AC-2, SEC-1, SEC-2 | done | 0 | 0 |
| T10 | Accounts swap (1,270 lines without its tests) (security) | be | tools/team_tool/accounts/{swap,rt,lock}.py | - | AC-1, AC-2, SEC-1, SEC-2 | done | 1 | 0 |
| T18 | Unit tests inside the Rust files: swap.rs from line 1270, and the small modules | be | tools/tests/test_swap_*.py, tools/tests/test_units.py | T9, T10, T17 (relaxed: only tests are written; runs that need T9 or T17 wait for them) | AC-6 | done | 0 | 1 |
| T11 | check-plugin | be | tools/check_plugin/* | - | AC-1, AC-2 | done | 1 | 0 |
| T12 | Guard tests, guard.rs lines 1 to 1290 and the support file | be | tools/tests/guard_support.py, tools/tests/test_guard_*.py | T7, T8 (relaxed: names are fixed, only tests are written) | AC-6 | done | 0 | 1 |
| T13 | Guard tests, guard.rs lines 1291 to 3300 | be | tools/tests/test_guard2_*.py | T12 (relaxed: only guard_support.py) | AC-6 | done | 1 | 0 |
| T14 | Accounts tests, accounts.rs lines 1 to 2250 and the support file | be | tools/tests/accounts_support.py, tools/tests/test_accounts_*.py | - (runs against the Rust tool first) | AC-6 | done | 1 | 0 |
| T15 | Script tests, scripts.rs lines 1 to 1900 and the support file | be | tools/tests/scripts_support.py, tools/tests/test_scripts_*.py | - (runs against the Rust tool first) | AC-6 | done | 0 | 1 |
| T16 | Cutover, deletion part: Rust source, bin builds and build script go; whole suite and check-plugin run (security) | be | tools/{Cargo.*,build.rs,src,tests/*.rs}, bin/<target>, bin/SOURCE_HASH, scripts/build-tools.sh, .gitignore | T5 to T22 (relaxed: rehearsal on a copy; the live tree only after the leader's go) | AC-2, AC-3, AC-7, AC-8, SEC-1, SEC-3 | done | 0 | 0 |
| T19 | Guard tests, guard.rs from line 3301 | be | tools/tests/test_guard3_*.py | T12 (relaxed: only guard_support.py) | AC-6 | done | 1 | 0 |
| T20 | Accounts tests, accounts.rs from line 2251, accounts_swap.rs | be | tools/tests/test_accounts2_*.py | T14 (relaxed: only accounts_support.py) | AC-6 | done | 0 | 0 |
| T21 | Script tests, scripts.rs from line 1901 | be | tools/tests/test_scripts2_*.py | T15 (relaxed: only scripts_support.py) | AC-6 | done | 1 | 0 |
| T22 | Cutover, preparation: PowerShell launcher, installers, README, CLAUDE.md, skills and hooks name the Python tool (security) | be | scripts/ai-dev-team.ps1, install.*, README.md, .claude/CLAUDE.md, skills and hooks that name the tool | - | AC-3, AC-7, AC-8, SEC-1, SEC-3 | done | 2 | 0 |

## Notes
- 22:50 held for user: the credential matter of D12 (D12)
- 05:58 phase0: paths ✓ · upstream ✓ (fetched, 3 ahead, not pushed) · plugin ✓ (1.0.106 current) · stack n-a · caps 3 developers, 4 verifiers, 2 slots (8 threads, 11 GB available, 77 GB disk) · no profile (the plugin itself, commands in .claude/CLAUDE.md)
- 05:58 held for user: the push of 1.0.107 (three local commits); one account needs /login
- 05:58 fable: auto · presence: present
- 05:58 archive: workspace_20261225-0557, uncommitted
- 05:58 T5 single-verifier: the repository's rules name the reviewer as verifier; behaviour is proven against the Rust tool · T6 single-verifier: same · T7 single-verifier: same · T8 single-verifier: same · T9 single-verifier: same · T10 single-verifier: same · T11 single-verifier: same · T12 single-verifier: same · T13 single-verifier: same · T14 single-verifier: same · T15 single-verifier: same · T16 single-verifier: same
- 05:58 T12 to T15 on sonnet: test translation with an oracle (D33)
- 05:58 parallel: T5 ∥ T7 ∥ T8 — files disjoint; T7 and T8 share only the names of the plan's contract
- 05:58 oracle test binaries built (qa-artifacts/oracle)
- 05:58 spawn T5, T7, T8: developer, opus, high, dev 3/3, disk 77 GB
- eta: ~09:20 (T5 T7 T8 06:45, T6 T9 T10 07:25, T11 to T15 08:15, reviews and fixes 08:45, cutover and its review 09:20; basis: module sizes, no compiler queue)
- 05:59 agents: T5 a30ad298cc87b41f4, T7 a6295248308b1f8b3, T8 a5e6e7ebe25869977; next in line T9, T10, T6, then T14, T15, T11, T12, T13
- 06:12 T8 handed over at the context limit (274k, 12 minutes): rules written, never run; its successor starts when T7's modules stand (04_dev_T8.md, Left, in order)
- 06:12 T9 and T10 split (T17, T18): 3,600 Rust lines fill one developer's context
- 06:12 T17 single-verifier: as for T5 · T18 single-verifier: as for T5
- 06:12 spawn T6: developer, opus, high, dev 3/3; lint.py first, the guard needs it
- 06:17 T5 DONE gate: accepted (18,000 board cases equal; its procs test waits for T6); review spawned: reviewer, opus, high, verifiers 1/4 · spawn T10: developer, opus, high, dev 3/3; T10 also writes accounts/rt.py and lock.py
- 06:18 T7 handed over at the context limit: written, not run. T7 and T8 go on with one developer (opus, high), since the rest is one job: run the guard, compare it, fix it
- 06:22 names between the accounts modules: qa-artifacts/port/accounts-contract.md; goes into the briefs of T9 and T17
- 06:29 verdict gate T5: ✓ · CHANGES_REQUESTED, 2 major, 1 minor; round 1 goes to a fresh developer (the last one was at 249k) with the next free slot, ahead of T9
- 06:30 T10 DONE gate: accepted (3,800 stop runs without a lost login, on stand-ins for the modules of T9 and T17); review spawned: reviewer, opus, high · T5 round 1 spawned: developer, opus, medium, dev 3/3
- 06:36 verdict gate T10: ✓ · CHANGES_REQUESTED, 1 major (Windows only: a rename onto an open file), 1 minor; round 1 to its developer (215k) with the next free slot
- 06:37 T7 and T8 handed over again (context): the guard runs, about 14,700 events compared, 0 different; left: full string set, long inputs, timing, notes. Next free slot after T10 round 1 (fix rounds first) · T10 round 1 resumed, dev 3/3
- 06:38 reviews of T7 and T8 start on the frozen code, before their last checks (review beside the runs): 2 reviewers, opus, high, verifiers 2/4; the developer who takes the checks edits nothing until both verdicts are in
- 06:39 T10 round 1 back, 0 bad stop runs; re-check with its reviewer · last checks of T7 and T8 spawned: developer, opus, high, edits nothing before the verdicts, dev 3/3
- 06:40 verdict gate T10 round 1: sent back, no `## Files read` list (approved otherwise); its stop runs repeat on the real modules after T9 and T17
- 06:41 verdict gate T10 round 1: ✓ · APPROVED, T10 done
- 06:43 T6 DONE gate: accepted; golden-diff on pure noise images takes up to 31 s, accepted since real screens take under 2 s; review spawned: reviewer, opus, high, verifiers 3/4 · T9 not started: this session is past 250k tokens and hands off once its agents have reported
- 06:54 verdict gate T6: ✓ · CHANGES_REQUESTED, 3 major, 2 minor; round 1 to a fresh developer (the last one is at 244k): opus, medium, dev 3/3; the Windows lookup of git gets one shared helper
- 06:59 T7 review: APPROVED, 5 minor; AC-4 not observed there (measured by the last checks); the minors and the empty self-review and rule table go to the developer of the last checks, once T8's verdict is in; load of the machine about 30, runs are slow
- 07:11 machine: load 30 to 40 came from this run's own comparisons (about 30 processes on 8 threads); agents told to stop surplus runs, briefs now cap a comparison at 2 workers and 3 minutes; the user asked for more speed: power profile set from balanced to performance (undo: powerprofilesctl set balanced)
- 07:11 T5 round 1 DONE gate: accepted (33 script tests green, 0 different); re-check with its reviewer
- 07:12 verdict gate T7: ✓ · T8: ✓ · both APPROVED with minors; one quick pass for both with the developer of the last checks, AC-1 sample and AC-4 timing on the final code after it
- 07:12 the guard recorded a hotfix for this session although no user prompt named one: an agent's report holding that word was read as a prompt. The leader does not use it. Older defect, also in the Rust tool: written down for a later update (D30)
- 07:13 verdict gate T5 round 1: ✓ · APPROVED, T5 done
- 07:14 T6 round 1 DONE gate: accepted, 5 findings red then green; re-check with its reviewer; tools/team_tool/programs.py is the one way to start a program
- 07:18 verdict gate T6 round 1: ✓ · APPROVED, T6 done; the guard's developer hands over at a safe point, so the fresh session can fill all slots at once
- 07:21 T7 and T8 handed over at a safe point: every finding of both reviews fixed; AC-4 through bin/run 29 ms plain, 51 ms leader in a run
- eta: ~10:00 (guard checks 07:50, T9 T17 08:05, T11 T14 T15 08:25, T12 T13 T18 08:45, reviews and fixes 09:15, cutover and its review 10:00)
- 07:21 first hand-off (taken over at 07:22) on rainy-Lenovo-IdeaPad-S145-15IWL
  Run: tool from Rust to Python (01_spec.md, 02_plan.md, D31 to D35). Done: T5, T6, T10. No agent runs. The user is present and wants speed; start three developers at once. All work is uncommitted on master beside three unpushed commits of 1.0.107. Commits of this batch are not approved yet: ask once in plain text at the end of the build (one commit for the port), and whether 1.0.107 is pushed before it or with it. No stack, no worktrees, no profile. Caps 3 developers, 4 verifiers. ScheduleWakeup must be armed at each turn end while agents run.
  Start at once, in one message: (a) T7 and T8 last checks, developer, opus, medium, one agent for both, brief: continue from "Left, in order" in 04_dev_T8.md: rerun on the final code what is listed there (10,000 sample with at most 4 workers, accent set, --cli, long inputs with 2 workers, patterns.py, nested.py), a test for the timer cancel, the folder error, the tool-name order, fordo and ps, then self-review and both rule tables in 04_dev_T7.md and 04_dev_T8.md; (b) T9 developer, opus, high; (c) T17 developer, opus, high. The texts of all briefs not yet sent: qa-artifacts/port/briefs-next.md; common part: qa-artifacts/port/common.md; module names: qa-artifacts/port/accounts-contract.md. Run rule-checks.sh task-base for each first (T9 and T17 have one).
  T7 and T8 (fix, quick pass written): after the last checks a fresh reviewer (opus, medium; the two before are past 250k) reads only the diff of the quick pass, findings in qa-artifacts/T7/review.md and qa-artifacts/T8/review.md. Is there no copy from before the pass, the reviewer checks each finding in the code. Then done.
  Next, as slots free: T11 (sonnet), T14 and T15 (sonnet, run on the Rust tool first), T12 and T13 when T7 and T8 are done, T18 after T9 and T17, T16 last (opus). Reviews: T9 and T17 opus high; tests and T11 sonnet medium, common part qa-artifacts/port/review.md.
  Only in this context: our own comparison runs overloaded the machine (load 40), the user was angry: at most 2 workers and about 3 minutes per comparison (in common.md); watch the load at each checkpoint and act on it, never report the machine as the reason. Developers spend about 100k tokens on reading 3,000 Rust lines: keep tasks near 2,000 lines. An agent past 250k is replaced, not resumed. Never two account test runs at once. The power profile was set to performance at the user's wish (undo: powerprofilesctl set balanced).
  The live guard switched this session to hotfix by itself, since an agent's report held that word; it was not used. Older defect for a later update, also: the Rust tool skips a reply with half a surrogate pair when it counts tokens; the other older items of the last batch are in memory/history.md.
  Decisions to name in the report: D32 (no new threat model), D33, D34, D35. The report must also say: Windows, macOS and Python 3.9 itself were never run; golden-diff on two noise images takes up to 31 s; each hook call takes about 30 to 50 ms where Rust took about 10; without stored bytecode 120 to 170 ms.
  Waits for the user: push of 1.0.107; the credential matter of D12 (D12); one account needs /login.
  First ETA given: about 09:20; last one: about 10:00.
- 07:22 resumed after the hand-off: upstream ✓ (3 ahead, not pushed) · plugin ✓ (1.0.106 current) · stack n-a · caps 3 developers, 4 verifiers (8 threads, 10 GB available, 75 GB disk), load 2
- 07:22 parallel: T7+T8 ∥ T9 ∥ T17 — files disjoint; T17 needs sys_.py from T9's first minutes
- 07:22 spawn T7+T8 last checks: developer, opus, medium (a2a6893199f60e72f) · T9: developer, opus, high (ae0b26af5dcc07fe1) · T17: developer, opus, high (a88e8bcf84794ab3e); dev 3/3; due 07:55, 08:00, 08:00
- 07:33 T19 single-verifier: as for T5 · T20 single-verifier: as for T5 · T21 single-verifier: as for T5 · T22 single-verifier: as for T5
- 07:33 the user wants the work done before 09:00: every open part starts now, above the cap of 3 developers for this stretch (writing is model time; runs stay on the 2 slots); T13, T14, T15 split (T19, T20, T21), T16 split (T22)
- 07:33 parallel: T7+T8 ∥ T9 ∥ T17 ∥ T11 ∥ T12 ∥ T13 ∥ T14 ∥ T15 ∥ T18 ∥ T19 ∥ T20 ∥ T21 ∥ T22 — files disjoint; common brief of the tests: qa-artifacts/port/tests.md
- 07:34 spawned at 07:35: T11 aff492129c78fe014, T12 adbd73c3be806e492, T13 a97d184bd70275997, T14 a8872a182cab29032, T15 a6c80a926f9a32acc, T18 ad05571157f66e8cd, T19 a2a55227e82041a44, T20 ae18c8c52967b3356, T21 aeff3e6329b7ca1a5: developers, sonnet, medium · T22 a1ad99d9b81c9b66f: developer, opus, high; due 08:00 to 08:10
- 07:34 T17 code written, frozen while its account runs go on; review spawned: reviewer, opus, high, verifiers 1/4, due 08:05
- eta: ~09:15 (writing 08:10, reviews 08:25, fixes 08:45, deletion, whole suite and last review 09:15; the user wants 09:00)
- 07:37 T9 DONE gate: accepted (live 400, clock 9,432, watch 113 cases, 0 different; Windows and macOS not run); review spawned: reviewer, opus, high, verifiers 2/4, due 08:05
- 07:38 verdict gate T17: ✓ · APPROVED, 2 minor (named in the notes, no fix); done waits for the account runs and the missing sections of its notes
- 07:39 T17 account run: 75 of 76 green; the last one (watch_limit_reruns_itself_on_a_new_binary) waited for ever, since the compiled test copies one file and the Python tool is a folder; its child process (of this run) stopped by the leader, so the kill runs start. The Python version of that test (T14) copies the folder
- 07:39 T22 DONE gate: accepted; PowerShell parts only read so far (no pwsh): a portable pwsh goes into TEAM_TOOLS for parse and probe runs; review spawned: reviewer, opus, high, verifiers 2/4, due 08:05
- 07:40 T12 DONE gate: accepted (16 of 16 tests, all green, 0.5 s); it skipped loading its skill and the rule text, so the reviewer checks those rules; review spawned: reviewer, sonnet, medium, verifiers 3/4 · pwsh 7.7.1 in TEAM_TOOLS (checksum ok)
- 07:41 T15 DONE gate: accepted (38 of 38 tests, green on both tools, 57 s); review spawned: reviewer, sonnet, medium, verifiers 4/4
- 07:41 T18 DONE gate: accepted (swap 61 of 61, units 23 of 23 with one skipped); open point for the review: the tests stub the process table, the Rust ones do not; review spawned: reviewer, sonnet, medium, verifiers 5 (one above the cap, 5 developers left)
- 07:43 verdict gate T12: ✓ · APPROVED, 4 minor; quick pass to its developer, with one test of the guard as a program
- 07:43 verdict gate T9: ✓ · APPROVED, 4 minor and a SEC-3 note on bin/run and the PowerShell launcher (a Cygwin or MSYS2 Python); quick pass to a fresh developer (the last one is at 237k): opus, medium; re-check by its reviewer. Two Windows minors stay as known limits (paths over 260 characters, a rename over a file open for a moment)
- 07:43 verdict gate T15: ✓ · APPROVED, 3 minor; quick pass to its developer
- 07:44 T14 written (25 tests), full run queued on both tools; review of the frozen files spawned beside it: reviewer, sonnet, medium, verifiers 3/4; it also settles a refused shell write of a test file (written with the Write tool after)
- 07:44 T12 quick pass back: 17 tests green in all three modes; re-check with its reviewer
- 07:44 T15 quick pass back, 18 affected tests green on both tools; re-check with its reviewer
- 07:45 verdict gate T12 quick pass: ✓ · APPROVED, T12 done
- 07:45 verdict gate T15 quick pass: ✓ · APPROVED, T15 done
- 07:45 T19 handed over at the context limit: five files written, two run green; finished by a fresh developer (sonnet, medium)
- 07:45 long inputs of T8 at 100 KB: some end at the 8 s timer and pass (most of them pass in the compiled tool too, 'do ' repeated did not); two permission events differ (heredoc opener repeated): to settle at T8's report
- 07:45 T11 DONE gate: accepted (planted faults found as in the Rust checker, 94 against 95 in one group: for the review); review spawned: reviewer, sonnet, medium, verifiers 4/4 (T11, T14, T18, T22)
- 07:45 verdict gate T22: ✓ · CHANGES_REQUESTED, 2 major (a wrong message without Python in login, default and remove; a skill text that names a deleted folder), 2 minor; round 1 to its developer (167k), with the Cygwin/MSYS2 refusal of T9's review for the PowerShell launcher and the installers
- 07:46 verdict gate T14: ✓ · CHANGES_REQUESTED, 1 major (a dead writer thread leaves a test green), 4 minor; no test reaches the real home, the refused shell write was harmless; round 1 and the runs to a fresh developer (the first one is at 231k and only finishes the notes)
- 07:46 T13 DONE gate: accepted (39 of 39 tests, green on both tools, 45 to 75 s); review spawned: reviewer, sonnet, medium, verifiers 3/4 (T11, T13, T18)
- 07:47 verdict gate T18: ✓ · APPROVED, 2 minor; the stubbed process table hides no difference (the Rust code refuses the same way beside a session it cannot read); quick pass to its developer
- 07:47 T21 DONE gate: accepted (30 of 30 tests, green on both tools); review spawned: reviewer, sonnet, medium, verifiers 3/4 (T11, T13, T21)
- 07:48 T17 handed over: code approved and unchanged; swap tests 5 of 5, account tests 75 of 76 (the one is the test's own), 4,434 stop runs without a lost login; the restart proof goes with T9's quick pass, then T17 is done
- 07:48 T8 long inputs settled in part: seven inputs end at the timer though the compiled tool answers in under 2 s ('/' already at 20 KB); its developer fixes these patterns first, then the final comparison runs once; due 08:10
- eta: ~09:10 (account runs one after another until about 08:15, guard fixes and comparison 08:15, re-checks 08:25, deletion with whole suite 08:50, last review 09:10)
- 07:48 T18 quick pass back: 61 and 23 green; re-check with its reviewer
- 07:48 verdict gate T18 quick pass: ✓ · APPROVED, T18 done
- 07:49 T17 done: restart proven with the whole folder replaced, no leftovers, notes complete
- 07:49 T9 quick pass back (new code is tried once before the watcher restarts; Cygwin and MSYS2 Pythons refused in bin/run and tool.py); re-check with its reviewer, verifiers 4/4 (T9, T11, T13, T21)
- 07:49 verdict gate T21: ✓ · CHANGES_REQUESTED, 2 major (a failed curl and a dead thread leave a test green), 1 minor; round 1 to its developer
- 07:49 verdict gate T13: ✓ · CHANGES_REQUESTED, 1 major (checks in guard_support.py that vanish under -O), 3 minor; round 1 to its developer, guard_support.py included
- 07:50 verdict gate T11: ✓ · CHANGES_REQUESTED, 1 major (a tool that cannot load passes the check), 3 minor; round 1 to its developer
- 07:50 T19 DONE gate: accepted (30 of 30 tests, green on both tools); older defect written down for a later update: a browser script written into a qa-artifacts folder that does not exist yet passes unchecked; review spawned: reviewer, sonnet, medium, verifiers 2/4 (T9, T19)
- 07:50 T20 DONE gate: accepted (56 of 56 tests, green on both tools); review spawned: reviewer, sonnet, medium, verifiers 3/4 (T9, T19, T20)
- 07:51 T13 round 1 DONE gate: accepted (39 and 17 tests green); re-check with its reviewer, verifiers 4/4
- 07:51 T22 round 1 DONE gate: accepted, red and green logs for each point; re-check with its reviewer, verifiers 5 (T9, T13, T19, T20, T22)
- 07:51 verdict gate T13 round 1: ✓ · APPROVED, T13 done
- 07:51 verdict gate T9 quick pass: ✓ · APPROVED, T9 done; one new minor (a trial process of a killed watcher can outlive it when its load never ends: signal.alarm(30) in LOADS, watch.py:158) goes with T16
- 07:52 T16 not started: this session is past 250k tokens, so it only finishes the open rounds (T7, T8, T11, T14, T19 to T22) and hands off; the brief is written: qa-artifacts/T16/brief-developer.md
- 07:52 verdict gate T20: ✓ · APPROVED, 3 minor, T20 done; unused imports and pass-through wrappers go with T16 (in its brief); one watcher left at the end of its launcher run ends itself, as in the Rust tests
- 07:52 verdict gate T19: ✓ · CHANGES_REQUESTED, 2 major (allowed rows that pass through a swallowed error; a bare assert), 1 minor; round 1 to its developer
- 07:53 T19 round 1 DONE gate: accepted (30 of 30 green, planted errors turn 3 files red); re-check with its reviewer
- 07:53 verdict gate T22 round 1: ✓ · CHANGES_REQUESTED, the five points fixed, 1 new major (update no longer runs without Python on a normal install); round 2 to its developer (209k)
- 07:54 verdict gate T19 round 1: ✓ · APPROVED, T19 done
- 07:54 T11 round 1 DONE gate: accepted (a tool that cannot load is reported now; planted faults as before); re-check with its reviewer
- 07:55 T21 round 1 DONE gate: accepted (24 tests green on both tools, planted faults red); re-check with its reviewer
- 07:55 verdict gate T21 round 1: ✓ · APPROVED, T21 done
- 07:56 verdict gate T11 round 1: ✓ · APPROVED, T11 done; one minor goes with T16 (a line break before LOAD in check_loads)
- 07:56 T22 round 2 DONE gate: accepted, red and green shown (the account run of T14 on the Python tool began after the launcher's replacement at 07:55:00); re-check with its reviewer
- 07:56 T14 round 1 DONE gate: accepted (25 of 25 on both tools, 60 and 86 s); re-check with its reviewer
- 07:57 verdict gate T14 round 1: ✓ · APPROVED, the dead writer proven to turn the test red, T14 done
- 07:57 verdict gate T22 round 2: ✓ · APPROVED, T22 done; only T7 and T8 (last checks) and T16 are left; the guard's developer closes within minutes, then hand-off
- 08:00 T7 T8 DONE gate: accepted: 10,000 cases (11,637 events), 5,864 accent cases, 1,000 through the command line, all different 0; 86 guard tests green; the slow inputs named by the leader now take 0.05 to 1.8 s (D38)
- eta: ~09:00 (review of the guard's quick pass and T16 side by side until 08:35, whole suite and last review 08:55)
- 08:00 resume: hand-off on rainy-Lenovo-IdeaPad-S145-15IWL
  Run: tool from Rust to Python (01_spec.md, 02_plan.md, D31 to D38). Done: all but T7, T8 (one review left) and T16. No agent runs. The user is present, wants it finished before 09:00 and wants short plain messages in Vietnamese. All work is uncommitted on master beside three unpushed commits of 1.0.107. Commits of this batch are not approved: ask once in plain text at the end (one commit for the port), and whether 1.0.107 is pushed before it or with it. No stack, no worktrees, no profile. Caps 3 developers, 4 verifiers; the user's wish for speed allowed more for a while. ScheduleWakeup must be armed at each turn end while agents run.
  Start both at once, in one message:
  (a) T7 and T8, fresh reviewer, opus, medium: only the diff of the quick pass. Common part qa-artifacts/port/review.md; findings in qa-artifacts/T7/review.md and qa-artifacts/T8/review.md; notes 04_dev_T7.md, 04_dev_T8.md (table of fixes, Left). There is no copy from before the first fixes, so each finding is checked in the code; rules.py is compared with qa-artifacts/T8/rules.before-long.py (the WAIT_SLEEP edit is older than that copy). Look hardest at waits_in_loop, empty_quotes, find_run_root (D38), _closing/_nested in shell.py, shlex_.split, limit_time. Rules BASE-1, 2, 6, 9, 21, AC-1, AC-2, AC-4, AC-5, SEC-1. Verdict: qa-artifacts/T8/review2.md. Then both rows done. A fix goes to a fresh developer (all four before are past 250k).
  (b) T16, developer, opus, high: qa-artifacts/T16/brief-developer.md (complete but for the export line and the role lines; common part qa-artifacts/port/common.md). Run rule-checks.sh task-base T16 first. It may rehearse on its copy at once; the deletion in the live tree waits for T7 and T8 done, since the Rust tool is their oracle. It also takes the small leftovers of T9, T11 and T20 named in the brief.
  After T16: its review (opus, high, common part review.md), which is also the last review the repository asks for before the report: whole suite green, check_plugin, claude plugin validate ., claude --plugin-dir . plugin details ai-dev-team, nothing deleted that is not in git. The dimensions of Phase 5 (correctness, security) were reviewed task by task; the leader decides whether a final Workflow adds anything and says so in the report.
  Only in this context: the user asked what "credential" means; explained as login data, that the matter of D12 is probably a token shown by an agent, and that it does not touch this work. Account test runs: one at a time on this machine (lock /tmp/adt-account-tests.lock). At most 2 workers and 3 minutes per comparison. pwsh 7.7.1 lies in TEAM_TOOLS/pwsh-7.7.1. The live guard refuses shell text that holds account paths, stash commands or comment fixtures even in test data; the Write tool is the way (D37). Power profile stands on performance at the user's wish (undo: powerprofilesctl set balanced).
  For the report: D32, D33, D34, D35, D36 (an open Windows launcher stops at its next account switch), D38. Windows, macOS and Python 3.9 itself were never run, only pwsh on Linux with fakes. golden-diff on two noise images up to 31 s; each hook call about 30 to 50 ms where Rust took about 10, without stored bytecode 120 to 170 ms; 41 odd inputs of 100 KB still end at the 8 s limit and pass, as they mostly did in the Rust tool. Known Windows limits: paths over 260 characters, a rename over a file open for a moment. Older defects for a later update: an agent's report with the word hotfix switches the live guard to hotfix; a browser script written into a qa-artifacts folder that does not exist yet passes unchecked; half a surrogate pair in a reply is skipped when tokens are counted; the others in memory/history.md. Version: the rule in CLAUDE.md now ties the bump to bin/run, tools/tool.py and tools/team_tool; 1.0.107 is not pushed, so the port shares that number unless it was pushed before.
  At the end: digest entry in memory/history.md, rule-checks.sh end-clean --fix, then the final report.
  Waits for the user: push of 1.0.107; the credential matter of D12 (D12); one account needs /login.
  First ETA given: about 09:20; last one: about 09:00.
- 08:00 resumed after the hand-off: upstream ✓ (3 ahead, not pushed) · plugin ✓ (1.0.106 current) · stack n-a · caps 3 developers, 4 verifiers (8 threads, 10 GB available, 76 GB disk), load 2
- 08:00 parallel: T16 ∥ review of T7 and T8: T16 works on its copy; the deletion in the live tree waits for the leader's go
- 08:00 spawn T7+T8 review of the quick pass: reviewer, opus, medium, verifiers 1/4, due 08:25 · T16: developer, opus, high, dev 1/3, rehearsal due 08:30
- 08:11 verdict gate T7 T8: ✓ · CHANGES_REQUESTED, 2 major (a remembered end past the text in _closing; waits_in_loop still quadratic), 1 minor; one round 1 for both, fresh developer (the four before are past 250k): opus, high, dev 2/3, due 08:25; re-check with the same reviewer; T16 keeps off guard/
- 08:14 T16 stage 1 (rehearsal) accepted: 51 files equal HEAD, copy without them passes check_plugin and plugin validate, installed layout works; whole suite on the copy 321 run, 2 errors from its own edit, fixed, account tests 81 green after; the green whole run is stage 2. Deletion script read by the leader
- 08:14 review of T16 stage 1 spawned beside the guard fix: reviewer, opus, high, verifiers 1/4, due 08:35; T16 edits nothing until its verdict; go only after T7 and T8 are done
- 08:19 verdict gate T16 stage 1: ✓ · APPROVED, 2 minor: the /tools/target/ line stays in .gitignore (a checkout built on another machine keeps its output out of git), the deletion is checked afterwards; for the report and the push message: without Python 3.9 an update turns the guard off and a plain claude session says nothing (AC-3)
- 08:19 T7 T8 round 1 DONE gate: accepted (both inputs denied, the slow one in 0.12 s; 88 guard tests green; comparisons 0 different); re-check with its reviewer, due 08:35
- 08:22 verdict gate T7 T8 round 1: ✓ · APPROVED, T7 and T8 done; go for T16 stage 2 (deletion in the live tree), due 08:42; a copy of the Rust tool for later comparisons: qa-artifacts/oracle/rust-tool
- 08:38 T16 stage 2 DONE gate: accepted (51 files gone, whole suite in the tree 323 run, OK, 1 skipped); last re-check with its reviewer, due 08:52
- 08:39 verdict gate T16 stage 2: ✓ · APPROVED, 1 minor (for a later update), T16 done; every row done
- 08:39 Phase 5 workflow left out: every module, the cutover and the final tree were reviewed by opus reviewers for correctness and security, and the whole suite is green on the final code
- 08:49 the user approved the commit and the push of 1.0.107 with the port in it
