# T2 Launchers use the new commands for default and login; docs

Status: DONE (T2) after fix round 2 (last section); round 1: launchers, their tests, docs, the run-heavy.sh locale fix (D13), `settle` with a named
account (D17), ended processes in live.rs (D18). Results, red proofs and tables below are of the final code

## Progress
- 22:41 started; read the spec, the board, the decisions, the T1 notes and both launchers
- scripts/ai-dev-team written: bash -n ok, shellcheck shows only findings that were there before (SC1007 x2, SC2015, SC2207)
- .ps1, README and .claude/CLAUDE.md written. A smoke script on a temporary home was refused by the guard; dropped, the
  Rust launcher tests cover it
- launcher_tests.rs drafted in qa-artifacts/T2
- 22:51 resumed after a restart; read both launchers again against tools/src/accounts/mod.rs and swap.rs. Fixed: `session`
  was taken from the environment before the first switch (bash); Ctrl+C at the sign-in left the new folder behind (ps1);
  one draft test called a command that does not exist
- 23:22 third developer: read notes, spec, launchers, tool. Tests appended to tools/tests/accounts.rs, the three red ones adapted
- 23:24 cause of the red run-heavy test found: LC_NUMERIC with a comma; leader added the fix to T2 (D13)
- 23:26 prove first holds: `default` and `login` through the bash launcher do AC-1, AC-9, AC-12; 22 launcher tests pass. Locale test red, then fixed in two steps
- 23:31 red proofs of the launcher done, launcher restored and compared; full suite and check-plugin started
- 23:35 leader: `tidy` stops when `extras` fails, `recover` may undo. Found on the way: both launchers read the kind of the shared login before `recover`, so after an undo `login` overwrote the login put back; now read after it. Two tests with stand-in tools, red first
- 23:39 full suite, account tests on the final launcher, check-plugin and plugin validate done; nothing left running

## Files changed
- fix round 1: scripts/ai-dev-team, scripts/ai-dev-team.ps1, README.md, tools/tests/accounts.rs; D17: tools/src/accounts/mod.rs and
  swap.rs, D18: tools/src/accounts/live.rs (all three before my edits in qa-artifacts/T2/fix1/*.before-*; T1's round is in them)
- tools/tests/accounts.rs: 15 new launcher tests; launcher_names_menus_restarts_and_moves and launcher_stops_a_blocked_claude_on_a_switch adapted; the test home also drops ANTHROPIC_* and CLAUDE_CODE_OAUTH_TOKEN of the session
- own commit (D13): skills/project-profiling/references/run-heavy.sh, tools/tests/scripts.rs (clean_heavy, the affinity test on it, the new locale test)
- scripts/ai-dev-team, scripts/ai-dev-team.ps1: usage; shared_kind, open_shared, agreed, tell_parked, drop_fresh (ps1:
  Get-SharedKind, Open-Shared, Test-Agreed, Get-ParkedText); `default` and `login`; `hold` and `release` around the start
  loop; temporary credential files are not linked. The ps1 loop is indented into a try/finally: read it with `git diff -w`
- README.md (accounts part), .claude/CLAUDE.md (accounts sentence)
- Copies of the originals: qa-artifacts/T2/

## Decisions
- An older tool is told by `release` failing (exit 64, output dropped), since `hold` would print its whole usage text. The
  start then goes on without a note as before; `default` and `login` stop with "ai-dev-team update".
- The tool's `none` is asked again of `claude auth status` in the shared folder's environment, without the three variables
  that sign Claude Code in by themselves; signed in there means keychain.
- `login` never drops a folder that existed before, except after a "no" when that folder now only holds the dropped login.
- `login <name>` whose name is another account than the one signed in: success, the name stays where it is, one line says so.
- `remove default` stays refused; `login default` now signs in (AC-12) instead of being refused.
- `hold` refuses an account without a folder: no user flow meets this by itself. `--account`, `.last` and `.default` only resolve to existing
  folders, the limit watcher picks a signed-in one, and `adopt` refuses while a launcher runs the account. Only a folder deleted by hand or by
  `remove` during a session gets there: the launcher then names the account and how to resume. The test now makes the folder.
- hooks/accounts.tsx and the installers' texts stay right; unchanged.

## Failure cases
All in tools/tests/accounts.rs unless named.
- tool refusal, nothing half done: launcher_refusals_change_nothing, launcher_never_takes_an_account_folder_for_the_shared_one
- "no", Enter and no terminal: launcher_default_asks_before_sessions_change_account, launcher_login_asks_before_it_renews_a_login_in_use
- failed or cancelled sign-in: launcher_login_that_fails_leaves_nothing_behind, launcher_signs_the_signed_out_shared_folder_in
- a launcher whose account moved: launcher_goes_on_after_a_stopped_change, launcher_notes_the_account_it_runs
- older tool: launcher_runs_with_an_older_tool
- the tool refuses `tidy`: launcher_tidy_stops_when_the_tool_refuses (stand-in tool; the real refusal comes with the T1 fix)
- an unfinished change is undone, not finished: launcher_login_spares_the_login_an_undone_change_put_back (stand-in tool)
- names with spaces: launcher_signs_the_signed_out_shared_folder_in, launcher_login_renews_the_shared_login
- keychain: launcher_leaves_a_login_outside_a_file_alone
- a decimal comma in the locale, no such locale: scripts.rs run_heavy_reads_and_prints_decimals_alike_in_every_locale
- bash 3.2: n-a: no such shell here; read for bash 4 features, none used
- PowerShell 5.1: n-a: no PowerShell here; read only

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| menu, sign-in check, names | both launchers | reused menu, signed_in, names and their ps1 twins |
| test home, terminal, fake sessions | tools/tests/accounts.rs | reuses Logins, tty, Session, beside |


## Results
```output
whole suite on the final code (fix1/full.log), exit 0:
lib 46, check-plugin units 4, accounts 65, accounts_swap 1, guard 85, scripts 68 passed; 0 failed
check-plugin, outside run-heavy: 1 problem(s), bin/SOURCE_HASH (expected)
claude plugin validate .: Validation passed; plugin details ai-dev-team: read, 1.0.106
bash -n: ok; rustfmt --check of accounts.rs, mod.rs, swap.rs, live.rs: ok; usage texts of both launchers equal by diff
shellcheck: SC1007 x2, SC2015, SC2207, all there before
```
Four more runs of lib and accounts: see the end of Fix round 1.

## Red proofs (qa-artifacts/T2/red.sh, red2.sh, round3.sh; the launcher put back and compared after each run)
| Mutation of scripts/ai-dev-team | Tests that failed |
|---|---|
| original launcher | 13 launcher tests |
| no hold | launcher_goes_on_after_a_stopped_change, launcher_notes_the_account_it_runs |
| no question; "no" taken as yes | launcher_default_asks_before_sessions_change_account, launcher_login_asks_before_it_renews_a_login_in_use |
| a failed sign-in leaves its folder | launcher_login_that_fails_leaves_nothing_behind and 2 more |
| no recover | launcher_goes_on_after_a_stopped_change |
| a key in the environment counts as a login; twin folder stays; old quota note stays | launcher_signs_the_signed_out_shared_folder_in (each alone) |
| a failed sign-in drops the mark | launcher_login_that_fails_leaves_nothing_behind |
| a login outside a file is moved anyway | launcher_leaves_a_login_outside_a_file_alone, launcher_names_menus_restarts_and_moves |
| an older tool is not told | launcher_runs_with_an_older_tool |
| a token is shown (SEC-1) | 5 tests |
| kind read before recover; `extras` failure ignored | launcher_login_spares_the_login_an_undone_change_put_back; launcher_tidy_stops_when_the_tool_refuses |

run-heavy.sh: with the original the new test gives 32 slots in place of 25; with only the build_gb line fixed it fails on "10,2 GB available"; with both it passes.
With no comma locale it writes "NOT CHECKED: no locale here makes awk use a decimal comma" to the terminal.
Other awk calls under skills/project-profiling/references/ handle whole numbers, take the whole part of a decimal, or pass text through; same result under vi_VN, unchanged.

## Not verified
- scripts/ai-dev-team.ps1 was only read: no PowerShell here
- macOS (bash 3.2, a real keychain) and the browser sign-in of a real Claude Code; no real login was touched
- AC-11 of the launcher has no red proof of its own: that test also passes with the original launcher, the rule is in the tool

## Out-of-scope issues noticed
- check-plugin started inside run-heavy.sh reports two run-heavy.sh problems that are not there outside it

## Self-review
- fix round 3: read the diff against round3/before line by line. Every path of `login` after `new_folder`: a normal end and each `die` go through
  the EXIT trap, a signal through `stopped`; both drop only `mine`. `mine` is empty in the two places where the folder may hold an account's
  only login and for a named signed-out account in a keychain (`inside`), whose folder is never this run's. No signal is ignored outside the
  clean-up, so no program of `login` starts with one ignored (test and mutation). Limits kept in the notes: nothing ran on bash 3.2, where the
  exit code of a stopped `login` most likely becomes 129, 130 or 143; a lone signal to the launcher waits for the running step; a stop in
  `settle` or `adopt` is silent; the Windows launcher on a closed console window
- fix round 2: read both launcher diffs side by side: same message, same condition (the folder is still there), exit codes untouched. Walked the
  refusals of the new `settle`: the tool tells why on stderr, the launcher adds the folder and exits 1, no name is given. The one
  difference left is the moment of a Ctrl+C in the .ps1 (Findings of round 2)
- fix round 1: read the final `login` branch, the end of the loop and their ps1 twins side by side; a stop at any point of `login <name>`:
  before `settle` the fresh folder goes, in `settle` the login is in the fresh folder until the named one has it under its own name,
  a SIGKILL leaves at most the fresh folder, which tidy offers
- the KILL of the watchers changes nothing for the tool: it handled no TERM before either
- read the whole launcher diff and its ps1 twin side by side: same order, same messages, usage texts equal by diff
- an awk probe of mine left two files in the repository root (23:24); removed at 23:26

## Rule compliance
| Rule | Result | Evidence |
|---|---|---|
| AC-1 | pass | launcher_default_moves_the_login |
| AC-4 | pass | same test, with a pick stored by an older version |
| AC-6 | pass | launcher_default_asks_before_sessions_change_account; round 3: a closed terminal at the question counts as no, qa-artifacts/round3/harness-final.log (close.py 0 of 80 left, the `close` row of the walk) |
| AC-7 | pass | launcher_leaves_a_login_outside_a_file_alone; the keychain is a stand-in |
| AC-8 | pass | launcher_never_takes_an_account_folder_for_the_shared_one |
| AC-9 | pass | launcher_signs_the_signed_out_shared_folder_in, launcher_leaves_a_login_outside_a_file_alone |
| AC-10 | pass | usage texts equal by diff; keychain accounts told in both and in README; both launchers tell a failed removal alike; the Windows launcher was read, never run. Round 3 changes bash only (HUP and TERM do not exist on Windows; .ps1 equal to round3/before by cmp); open for a decision like D21: a closed console window there, see Fix round 3, Windows launcher |
| AC-11 | pass | launcher_starts_on_the_shared_login_without_an_account |
| AC-12 | pass | launcher_login_renews_the_shared_login, launcher_login_asks_before_it_renews_a_login_in_use, launcher_login_by_name_*, launcher_login_of_a_signed_out_account_*; round 3: the dropped login goes however often INT, TERM and HUP arrive, launcher_login_stopped_at_the_question_leaves_nothing_behind and round3/harness-final.log |
| SEC-1 | pass | `launch` checks every output for tokens, the new message included (it names only the folder); seen red in round 1; round 3 adds no output of its own, and bash's report of a child ended by a signal shows the command as written, no value |
| BASE-1 | pass | round 3: scripts/ai-dev-team (the login clean-up and the loop's EXIT trap, the same class the brief asked to check) and tools/tests/accounts.rs only; round 2: both launchers, README.md, tools/tests/accounts.rs only; round 1: run-heavy.sh by D13, mod.rs and swap.rs by D17, live.rs by D18 |
| BASE-3 | pass | Red proofs, Red proofs of round 2 (round2/launchers/red.log, red-mutations.log) and of round 3 (round3/red.log; the finding seen red on the launcher before any change), with the limit for AC-11 under Not verified |
| BASE-4 | pass | Results of round 2 and of round 3 |
| BASE-5 | pass | round 3: one cargo run, through run-heavy.sh with its own target folder (round3/run-heavy.log), `pgrep` on the scratchpad path finds nothing; nothing left running; cargo ran through run-heavy.sh; the first run of round 2 (red.log) had its own TMPDIR and so its own lock file, not the shared slots; corrected for the later runs |
| BASE-6 | pass | round 3: scripts/ai-dev-team:134-135, 139, 156-157, 164 and 558 mark traps, at most 2 lines each; the comment on the order of traps is gone with that order; the new test helper has one doc line; diff read |
| BASE-8 | pass | no dependency added |
| BASE-9 | pass | the folder in the new message comes from `new-id`; accounts.rs is rustfmt clean; fake tokens only |
| BASE-11 | pass | no git command that changes the tree |
| BASE-14 | pass | long runs as background tasks |
| BASE-18 | pass | no agent spawned |
| BASE-21 | pass | fake tokens only |
| BASE-38 | pass | rustfmt on accounts.rs only in rounds 2 and 3 (`--check`: ok) |
| BASE-15 | pass | no process of others stopped; my mutation's leftover 1202677 was gone when looked for; round 3: the tests signal only the launcher they started and the process group it leads (`process_group(0)`), the reviewer's scripts a session of their own |
| BASE-51 | pass | mutations of rounds 2 and 3 ran in the scratchpad copy ("launcher restored" in red-mutations.log and round3/red.log); the tested files equal the tree by cmp; round3/before untouched |
| BASE-54 | pass | scratchpad T2-developer/ removed; logs in qa-artifacts/round2/launchers/ and round3/ |
| COST-8 | pass | edits in one pass per file |
| COST-16 | pass | full logs in fix1/ and round3/, summaries read |
| COST-26 | pass | related tests while working, the whole suite once at the end; round 3: `--test accounts` only, name filters for the mutations |
| COST-31 | pass | Failure cases, Failure cases of round 2 and of round 3, New states (round 3), Self-review |

## Fix round 1
- 23:47 started; read the notes, the findings, both launchers and T1's copy of mod.rs and swap.rs. Copies: qa-artifacts/T2/fix1/
- 23:50 asked the leader: `settle` in the tool should keep what a replaced folder holds besides its login; agreed (D16), T1 does it and tests it
- 23:53 design: a named account that is signed in gets the browser's login in a fresh folder first; one that is signed out is signed
  in in place (its folder and default mark stay), and when the browser gives back the shared account, that login moves out to a fresh folder
- 23:57 six new tests seen red on the launcher as reviewed (fix1/red.log): each for its finding; both launchers and README written
- 00:25 fourth developer. T1's round 1 is in the tree: swap.rs and mod.rs equalled `.round0`, then `swap.rs.round1`, `mod.rs.round1`,
  `accounts_swap.rs.round1` copied and compared equal
- 00:26 cause of the hang proven (below); 00:29 asked the leader about `login <signed-out account>`; answer A, logged as D17
- 00:33 tool, both launchers and tests written; first tool run: 32 ok, 1 failed (see Open)
- 00:34 running: fix1/green1.sh through run-heavy.sh (lib, accounts, accounts_swap), log fix1/green1.log

### The hang
- Cause: once bash has an EXIT trap it handles TERM itself. A forked child still has that handler until its exec, notes the
  signal and then execs, so the TERM is lost. The launcher's `kill` hit the limit watcher there and `wait` never ended.
- Proof, hang/race.sh (a child that execs `sleep`, TERM sent at once): with the trap 24 and 27 of 1500 lost, without it 0 and 0.
- Fix, scripts/ai-dev-team after claude ends: `kill -KILL` for both watchers; it cannot be lost and the tool handles no TERM.
  No "Killed" line is printed (hang/noise.sh).
- Same class: `watch_switch` ran for ever once its launcher was killed (hang/term.sh, before this task too); it now ends with it.
- .ps1, read only: Stop-Process -Force and taskkill /F end the process itself, WaitForExit has a limit of 5 s and the watcher
  checks the launcher's process id: not affected, unchanged.
- hang/many.sh, a whole launcher with a claude that ends at once, stopped after 15 s: 1 of 900 runs hung before, 0 of 900 now. The
  count alone proves little at that rate; launcher_ends_with_claude_when_its_limit_watcher_misses_a_term shows it every time.

### `login <signed-out account>` (D17)
- Tool: `settle <id> [<named>]`. The named account must exist and be neither `default` nor <id>. When it holds no login and no
  other folder has the Claude account, `renew_folder` puts the login there, under its locks. Otherwise it is left alone.
- `renew_folder`: for another account's login the old quota note, switch mark and recorded account go first; the config is now
  written before the login, so a stop never leaves a login under another name. mod.rs and swap.rs before this edit:
  fix1/mod.rs.before-settle, fix1/swap.rs.before-settle.
- Both launchers: the sign-in always gets a fresh folder and `settle` gets the name; the two `mv` are gone. Only where the shared
  login is in a keychain is a signed-out account signed in inside its folder, since a keychain login cannot move.

### Findings of the review
1. login by name: fixed, as above; launcher_login_by_name_* and launcher_login_of_a_signed_out_account_*
2. Ctrl+C at the question: fixed, EXIT trap / finally; launcher_login_stopped_at_the_question_leaves_nothing_behind
3. restart gives up its note, one failed hold ends the run: fixed, `release 0` and 3 more tries; launcher_restart_waits_for_a_busy_change
4. .ps1 new-id and copy-config unchecked: fixed in New-AccountId and Initialize-Account; read only

### Tests of this part (green; each seen red, fix1/red2.log and last.log)
- swap.rs: a_login_of_no_folder_goes_into_the_named_signed_out_account (a stop at every step; passed in the first run)
- accounts.rs: launcher_ends_with_claude_when_its_limit_watcher_misses_a_term, launcher_that_is_killed_leaves_no_switch_watcher,
  launcher_login_of_a_signed_out_account_in_a_keychain_stays_in_its_folder; the signed-out test now also has MCP sign-ins
- live.rs: only_a_process_that_runs_is_a_session; red with the old check at "ended, not reaped", which proves D18's cause
- 9 mutations (fix1/red2.py), each fails exactly the test of its case

### Open
- a_kill_while_a_change_is_finished_or_undone_loses_no_login (T1's) failed once with "that account is in use ... process 814002": the
  test counts real Claude processes of this machine. Watch it in the next runs
- Noticed: on macOS `settle` renames or removes the fresh folder, and a keychain login belongs to the folder's path; as before this task
- 00:41 green1.log: lib 45 ok, accounts_swap ok, accounts 62 of 65. Two failures were the tests' own (wrong test data; a check for the text
  of the kill line), both corrected. The third is the one under Open, now also in a_picked_account_becomes_the_shared_login: asked the
  leader whether live.rs may be fixed (a claude that ends during the scan counts as a session of an unknown account)
- 00:42 running: fix1/red2.py through run-heavy.sh, log fix1/red2.log (first a run without a mutation)
- 00:43 leader: live.rs may be fixed (D18). Plan, to apply once red2.py is done, since that builds the tree:
  - live.rs before the edit: fix1/live.rs.before-ended; the edit: fix1/edit4.py
  - an ended process is told by its state (Z or X) or by being gone, never by an empty environment alone
  - `users` hands its process list to `among`, so a unit test can give it a real unreaped child that the list still named (red on
    the old check), and a running process with an empty environment, which must still block (D4)
  - do the tests see this machine's real sessions: yes, `users` lists every process of the user named claude. Each one is dropped
    when its environment names another Claude folder, so only one with an unreadable environment reaches a result. That is what
    failed at random. Hiding the list from the tests needs a switch in the shipped tool: not done
- 00:53 red2.log: without a mutation all of accounts passes; each of the 9 mutations fails exactly its own test; files put back and compared.
  The mutation "switch watcher outlives the launcher" left one such process (1202677) behind, stopped by its id
- 00:53 running: fix1/last.sh through run-heavy.sh, log fix1/last.log: live.rs red and green, whole suite (fix1/full.log), many.sh counts
- 01:05 last.log: live.rs red then green, whole suite green, hang counts; 01:06 check-plugin, plugin validate and details
- 01:17 four more runs of lib and accounts on the final code (fix1/again.log): 8 results ok, 0 failed (two per run)
```output
test result: ok. 46 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 19.24s
test result: ok. 65 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 33.08s
test result: ok. 46 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 18.78s
test result: ok. 65 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 32.81s
test result: ok. 46 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 14.21s
test result: ok. 65 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 31.49s
test result: ok. 46 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 23.49s
test result: ok. 65 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 33.47s
```
- hand-over at the context limit: all steps of the round are done and the tree is compiled and tested as it stands; nothing left running

## Fix round 2
- 01:24 started together with T1 (its part of the notes: 04_dev_T1.md, Fix round 2)
- 01:34 HANDOVER at the context limit: nothing of T2 (launchers, usage texts, README, macOS guard) is changed yet; the plan is in
  qa-artifacts/round2/design.md, the state in 04_dev_T1.md, Fix round 2. The Rule compliance table above is of round 1: AC-10 is `fail` until then

- 01:38 T2 developer started on the launchers, texts and tests; a copy of the tree with the tool of before the round is in the scratchpad
- 01:39 tests written; launchers, usage texts and README changed; red run (old launchers, tests new, a stand-in of the new tool) in round2/launchers/red.log
- 01:41 red.log read: the two new tests for the silent removal and the stop during new-id fail, the rest pass. That one build ran outside the shared slots (TMPDIR moved the lock files); fixed. Running: green.sh (new tool stand-in, mutations, old tool), logs in round2/launchers/
- 01:49 first green run: my new_folder lost the EXIT trap on a HUP (an older test caught it), order changed; the credential of FAKE_CLAUDE was no Claude login, so the new settle kept its folder: fixture changed. Second run started, also against a snapshot of the unfinished tool of T1
- 01:57 all runs done, notes brought up to the final code, scratchpad folder removed; nothing left running

### Findings of round 2
| # | Done | Shown by |
|---|---|---|
| 1 AC-10 texts | both usage texts and README (accounts part): an account whose login is in a keychain is signed in again with `/login` inside it (`ai-dev-team --account <name>`) | usage texts equal by diff |
| 2 silent removal | bash: one function `drop_folder` for both EXIT traps; ps1: the same after the removal in `finally`. When the folder is still there, stderr names it, says the dropped login may still be in it, and names `ai-dev-team tidy, or ai-dev-team remove <folder>`; exit codes stay | launcher_login_tells_which_dropped_login_stays (a folder of mode 0500 in it; exit 1; `launch` checks for tokens; then cleared by `tidy --yes` and by `remove`) |
| 3 new tool | `prepare` / `Initialize-Account` take a folder that exists; a refused `settle` ends with exit 1 and names the folder, in both: unchanged. Changed: a stop while `new-id` runs left the folder it had just made; bash now waits until the id is known, then removes it | launcher_login_stopped_while_its_folder_is_made_leaves_none, launcher_login_that_the_tool_does_not_settle_is_no_success, launcher_login_that_lands_in_a_keychain_stays_in_the_new_folder; launcher_login_that_fails_leaves_nothing_behind now also looks for an empty folder |
| 4 account-9 | gets a fake credential before `settle`, and the test checks that it arrives in `home` | folders_of_one_login_settle_tidy_show_and_rename |

- `remove <folder>` is named beside `tidy` because the new `extras` does not offer a folder that kept its credential file but lost its config
- FAKE_CLAUDE wrote a credential file that is no Claude login (`{"t": 1}`): the new `settle` rightly keeps such a folder, so
  launcher_names_menus_restarts_and_moves needed `claudeAiOauth` in it
- Found on the way: bash loses the EXIT trap on a HUP when HUP's own trap is taken back after EXIT was set; the order in `new_folder` is
  commented, and launcher_login_stopped_at_the_question_leaves_nothing_behind fails with the other order
- .ps1: Ctrl+C in the moment between `new-id` and `$drop = $folder` leaves an empty folder, which `tidy` offers. Not closed: it needs a
  change of the console mode that nobody can try here

### Results of round 2 (in a copy of the tree, --test accounts; logs in qa-artifacts/round2/launchers/)
```output
green-new-tool.log         stand-in of the new tool (stand-in-mod.rs.txt)  ok. 69 passed; 0 failed
tool-of-T1-unfinished.log  T1's sources as they stood at 01:49             ok. 69 passed; 0 failed
old-tool.log               the tool from before the round                  68 passed; 1 failed
  launcher_login_that_lands_in_a_keychain_stays_in_the_new_folder: it needs the new `settle` (T1, finding 7)
bash -n: ok; rustfmt --check of accounts.rs: ok; usage texts equal by diff; shellcheck: the same four older remarks
```
To run after T1: `--test accounts` in the tree itself; the last test above is red until T1's `settle` is in.

### Red proofs of round 2
| Launcher | Tests that failed |
|---|---|
| as before the round (red.log) | launcher_login_tells_which_dropped_login_stays, launcher_login_stopped_while_its_folder_is_made_leaves_none |
| a refused `settle` taken as success | launcher_login_that_the_tool_does_not_settle_is_no_success, launcher_login_that_lands_in_a_keychain_stays_in_the_new_folder |
| a stop during `new-id` forgotten | launcher_login_stopped_while_its_folder_is_made_leaves_none |
| EXIT trap set before the others are taken back | launcher_login_stopped_at_the_question_leaves_nothing_behind |
| a failed removal is silent | launcher_login_tells_which_dropped_login_stays |
| nothing is removed | 6 tests, launcher_login_that_fails_leaves_nothing_behind among them |

### Failure cases of round 2
- a removal that fails: launcher_login_tells_which_dropped_login_stays
- a stop during the sign-in: launcher_login_that_fails_leaves_nothing_behind (Ctrl+C), launcher_login_stopped_at_the_question_leaves_nothing_behind
  (INT, HUP), launcher_login_stopped_while_its_folder_is_made_leaves_none (INT, TERM, HUP)
- a folder that already exists: every login test against the stand-in, whose `new-id` makes the folder

## Fix round 3
- 02:14 started (fable, escalation): reading the finding, the reviewer scripts in qa-artifacts/rereview/sig and the launcher traps; nothing changed yet
- 02:19 prove first, red on the launcher as it stands (bash 5.2, the reviewer's close.py and rep.py with its stand-in tool, in the scratchpad): a closed terminal at the question left the folder with its login in 14 of 40 runs; a second INT, TERM or HUP during the removal in 8 of 8 each at the sign-in, `default-check` and the question
- 02:22 root cause: the clean-up hangs on the EXIT trap alone, so it runs inside bash's own end for a signal that has no trap. There the next such signal ends bash at once, and the tool that removes the folder dies of it too. Plan: from the moment the folder exists INT, TERM and HUP have a trap of their own that drops the folder and then ends the script by the same signal; which folder goes is a variable (`mine`), not a trap that is set and taken back
- 02:25 launcher changed (`mine`, `drop_folder`, `stopped`, `catch_stops`, `new_folder`, the login branch). The reviewer's scripts on it, bash 5.2, log qa-artifacts/round3/harness-fixed-1.log: closed terminal 0 of 80 left; a second signal during the removal 0 of 72 left; the walk of all steps keeps every result of the reviewer's bash52.log (same exit codes), and `status INT leader` now ends with the folder gone where it went on to the question before
- 02:27 next: the Rust tests (second signal by a wrapper tool, masks of ignored signals that Claude Code starts with), the same class in the restart loop's EXIT trap (`release`), then --test accounts in a copy of the tree

### Failure cases of round 3
- a second signal during the clean-up: test tools/tests/accounts.rs::launcher_login_stopped_at_the_question_leaves_nothing_behind (INT, TERM, HUP first, then each of the three again while `remove` works) and ::launcher_that_is_stopped_twice_leaves_no_run_note (the run note of the restart loop)
- a signal to the whole process group: the same two tests send the first signal to the launcher's own group; all steps of `login` by the reviewer's run.py and rep.py (harness logs)
- a child that inherits an ignored signal: test ::launcher_login_stopped_at_the_question_leaves_nothing_behind reads the ignored-signal mask of every Claude Code the login starts; only the tool's `remove` and `release` inside the clean-up ignore them, and nothing starts after those
- a signal between two steps of `new_folder`: n-a for a test (a gap of single instructions), closed by reading: the flag trap stays until `catch_stops` replaces it, `mine` is set before the EXIT trap
- a signal while `settle` or `adopt` works: the folder stays (`mine` is empty), by the reviewer's walk (settle rows of the harness log)
- 02:28 tests written (tools/tests/accounts.rs), the run note's EXIT trap hardened; 02:29 round3.sh started in the copy through run-heavy.sh (queued behind 1 caller); 02:32 the reviewer's scripts on the final launcher: qa-artifacts/round3/harness-final.log; leader told that the report moves to 03:05

### Finding of round 3: fixed
| Part | Done | Shown by |
|---|---|---|
| closed terminal at the question | from the moment the folder exists, HUP, INT and TERM have a trap of their own (`catch_stops` → `stopped`): it ignores all three, drops the folder, then ends the script by the same signal. bash no longer ends by itself there, so no later signal can kill the clean-up | close.py: 0 of 80 left (before: 14 of 40) |
| second Ctrl+C or TERM during the removal | `drop_folder` and `stopped` start with `trap '' INT TERM HUP`, which the tool's `remove` inherits | launcher_login_stopped_at_the_question_leaves_nothing_behind; rep.py `second`: 0 of 120 left (before: 8 of 8 per row) |
| a closed terminal counts as no | the trap drops the folder, or `read` fails and the answer is empty: both end with the new login dropped and the shared one as it was | close.py; the `close` row of the walk |
| a login `settle` or `adopt` works on | which folder goes is the variable `mine`, empty while they work; no trap is set or taken back for it any more | settle rows of the walk (the folder and its login stay); mutations in red.log |
| exit codes | a stopped launcher still ends by the signal it got; `new-id` 130, a Ctrl+C in the sign-in 1 as before | the walk equals the reviewer's bash52.log row by row, but `status INT leader`, which went on to the question before and now ends with the folder gone |

### Root cause
The clean-up was hung on the EXIT trap alone. For a signal without a trap bash runs that trap from inside its own end, and that place has three traps of its own:
1. a second such signal ends bash at once, and the tool that removes the folder has the default action and dies too (the finding);
2. one HUP to the group at `prepare` left the folder in 10 of 25 of the reviewer's runs; why was not traced here (my guess: the signal noted during the command substitution is acted on in the middle of the EXIT trap). With the trap of their own it is 0 of 18 there;
3. bash ends while the step it started still runs (by reading, not measured): a lone TERM in the sign-in removed the folder under a running `claude auth login`, which could then write its login into a folder nobody knows.
Rounds 1 and 2 moved the EXIT trap around (set, taken back, set again, with an order that matters). The fix takes the three signals away from bash's own end for as long as the folder is this run's: a trap of their own only notes the signal, bash runs it after the running step has ended, and the handler does the whole clean-up with all three ignored. The window between a first signal and the first `trap ''` of the reviewer's variant (6 of 100 on bash 3.2 with step 1 alone) does not exist here: a signal with a trap never ends bash, however many arrive.

### Other traps and clean-ups of the script, same class
| Place | Result |
|---|---|
| `new_folder` | the flag trap stays until `catch_stops` replaces it and `mine` is set before the EXIT trap, so the gap of a few instructions the reviewer named is closed; the order trap of round 2 is gone with its comment, since HUP's trap is no longer taken back |
| EXIT trap of the restart loop (`release` of the run note) | same class: a second signal killed `release` and the note stayed. The tool drops a note of a launcher that is gone, so only a reused process id could make it count. Fixed with the construct the reviewer measured (`trap "" INT TERM HUP` first in the EXIT trap); test launcher_that_is_stopped_twice_leaves_no_run_note |
| restart loop | the watcher ends when the launcher is gone, the limit watcher gets the launcher's id (launcher_that_is_killed_leaves_no_switch_watcher); the switch and resume files are removed at the next start with the same id. No change |
| `menu` (INT trap in a command substitution) | restores the cursor and ends; nothing is made before it. No change |
| `default`, `tidy`, `remove` | no trap; a stopped `adopt` is finished by `recover` (AC-5), a stopped `tidy` removes the rest when run again. No change |
| `update_plugin` | a signal leaves its temp log of `claude plugin` output in the temp folder (no login in it). Not changed: outside the finding |

### What a later child inherits
- An ignored signal passes to every program started later; a signal with a trap does not (it is the default action again in the child). So the fix ignores nothing outside the clean-up: `claude auth login`, `claude auth status` and every tool command of `login` start with HUP, INT and TERM at their default. The reviewer's second line (`trap '' HUP` after the sign-in) would have started `claude auth status` and the tool with HUP ignored; it is not taken.
- Ignored on purpose: the tool's `remove` in `drop_folder` and `release` in the loop's EXIT trap. Nothing starts after either; an `exec` of a newer launcher does not run the EXIT trap.
- Test: the fake Claude Code of launcher_login_stopped_at_the_question_leaves_nothing_behind writes the ignored-signal mask it starts with; all 24 starts must equal the test's own for HUP, INT and TERM.

### New states (round 3)
| State | Behaviour |
|---|---|
| `mine` (folder to drop, or empty) | set by `new_folder` and before `default-check`; emptied before `settle` and before `adopt`. An assignment cannot be cut by a trap, so no moment has the folder owned by nobody |
| a signal noted while a step runs | acted on when the step ends: a signal to the group ends the step too; one to the launcher alone waits for the step (the sign-in included, as INT did before) |
| a second signal, any of the three, in the handler or in `drop_folder` | ignored; the removal goes to its end, then the launcher ends by the first signal |
| a second signal before the handler's first line | noted, never fatal. Probe on bash 5.2 with up to three signals waiting at once (qa-artifacts/round3/probe.py, probe-two.sh, probe.log): one handler runs, the clean-up runs once and to its end, the script ends by that handler's signal, nothing on stderr |
| a removal that fails or hangs | fails: the message of round 2 names the folder; hangs: only as long as the tool's `remove` waits, since the launcher ignores the signals then (the reviewer's variant has the same limit) |
| the question on a closed terminal | handler or failed `read`: both drop the new login |

### bash 3.2 (macOS): not run here
- Used and covered by the reviewer's runs on 3.2.57: a trap that sets a flag, `trap ''` in a command substitution and as the first line of the clean-up, `trap drop_folder EXIT`.
- Not covered by any run on 3.2: a trap that calls a function for HUP, INT and TERM during a foreground child and during `read` (the `menu` does this for INT since long), and `trap - EXIT <signal>; kill -s <signal> $$` at its end. By the 3.2 source the signal is blocked while its trap runs, so the `kill` cannot end the script there and the `exit 129 | 130 | 143` after it does: on 3.2 a stopped `login` most likely ends with that code where 5.2 ends by the signal. The folder is dropped before either.
- `bash -n` passes on 5.2 only; the reviewer's 3.2 build is gone with its scratchpad. A re-check there: close.py and rep.py `second` from qa-artifacts/rereview/sig.

### Windows launcher (read, not changed)
- HUP and TERM do not exist there. Ctrl+C runs the `finally` at scripts/ai-dev-team.ps1:460; a second Ctrl+C can end the tool's `remove`, and then the message at :464 names the folder, if PowerShell lets the `finally` go on.
- A closed console window ends PowerShell without the `finally`: the new folder stays with the dropped login and nobody is told; `tidy` offers it as a repeat of the shared login. Closing that needs a console control handler, which cannot be tried here: a decision like D21 is asked of the leader.

### Seen on the way
- bash now reports a child that a signal to the group ended in the sign-in or `auth status` ("Terminated", "Hangup" with the script's line) on stderr, because the launcher outlives the child. It names no token.
- A stop while `settle` or `adopt` works ends the launcher without a word; the login is then in the new folder or in its final place, and `ai-dev-team list` shows it. Not changed: the reviewer's walk accepts it and the brief asks for no message there.

### Results of round 3
Files changed: scripts/ai-dev-team, tools/tests/accounts.rs. scripts/ai-dev-team.ps1 is untouched (cmp with round3/before). Logs: qa-artifacts/round3/.
```output
--test accounts in the copy (green.log), fixed launcher, T1's sources as they stood at 02:27
test launcher_login_stopped_while_its_folder_is_made_leaves_none ... ok
test launcher_login_stopped_at_the_question_leaves_nothing_behind ... ok
test launcher_that_is_stopped_twice_leaves_no_run_note ... ok
test result: ok. 70 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 34.06s

the reviewer's scripts on the final launcher, bash 5.2.21, stand-in tool (harness-final.log)
close.py x80 (terminal closed at the question)     Counter({'[]': 80})
rep.py second x8 (a second signal during remove)   prepare, signin, status, check, question x INT, TERM, HUP: 0 of 120 left
rep.py x10 (one signal to the group)               the same 15 rows: 0 of 150 left
run.py (walk, leader and group)                    recover, prepare, check, question: ends by the signal, nothing left
                                                   new-id: rc=130, nothing left; settle: the folder and its login stay
                                                   signin INT leader: goes on to the question, as before the round
                                                   close: rc=-1, nothing left

bash -n scripts/ai-dev-team: ok; rustfmt --check tools/tests/accounts.rs: ok; shellcheck: the same four older remarks
```

### Red proofs of round 3 (red.log; mutations in the copy only, "launcher restored" at its end, tested files equal the tree by cmp)
| Launcher | Tests that failed |
|---|---|
| as before the round | both new ones: `INT: the run note stays`; files differ after `signal 2, then "INT"` |
| `drop_folder` and `stopped` ignore no signal | launcher_login_stopped_at_the_question_leaves_nothing_behind |
| the signals' traps taken back after the EXIT trap, no trap of their own | the same test, at TERM alone |
| `release` ignores no signal | launcher_that_is_stopped_twice_leaves_no_run_note |
| `auth status` started with HUP ignored | the same login test: 12 of the 24 masks have the HUP bit |
| `mine` not emptied before `settle` | launcher_login_that_the_tool_does_not_settle_is_no_success, launcher_login_that_lands_in_a_keychain_stays_in_the_new_folder |
| `mine` not set again before the question | 5 tests, launcher_login_asks_before_it_renews_a_login_in_use among them |
Seen red on the real launcher before any change (02:19): close.py 14 of 40 left, rep.py `second` 8 of 8 in 9 rows.

### Which tool the tests ran (asked by the leader, 02:37)
- Target folder: only /tmp/claude-1000/s/385903658607/scratchpad/T2-developer/target-developer, set as CARGO_TARGET_DIR in round3.sh and on the run-heavy.sh call. It did not exist before 02:36; build.log shows every crate compiled there in one clean build (48.96 s) and `Compiling ai-dev-team-tool v0.1.0 (…/T2-developer/tree/tools)`.
- The test binary holds the path …/T2-developer/target-developer/debug/ai-dev-team-tool (2 hits) and no path under tools/target (0 hits). That tool was built at 02:37:42; the one in the repository's tools/target is another file (02:27:47, other sha256).
- Sources: copied from the tree at 02:27. swap.rs and live.rs carry the time 02:11:51, so they are the files as put back after T1's first mutation window; T1 mutates a copy (round2/tool/mut), not the tree. The copy differs from the tree of 02:38 in one place: the block T1 added to swap.rs at 02:36 (a link in place of a rename where no file was). No launcher test depends on it; `--test accounts` in the tree itself is still due once T1 is done.
- The reviewer's scripts (close.py, rep.py, run.py) use a stand-in shell tool, no built one.
- No run I rely on used tools/target.

- 02:40 all runs read; notes brought up to the final code; scratchpad folder removed; nothing left running
