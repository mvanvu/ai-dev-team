# T1 Default account becomes the login of the shared Claude folder

Status: fix round 2: code final, under review; last checks queued: see "Fix round 2" at the end. Launchers, launcher tests, README and CLAUDE.md are T2.

## Progress
- 21:06 read the spec, the accounts tool, both launchers, hooks/accounts.tsx, the tests; AC-11 and AC-12 added by the leader
- 21:14 probed Claude Code 2.1.358 with a temporary HOME, a fake token and a dead proxy (facts below)
- 21:20 wrote accounts/live.rs, accounts/swap.rs, edited accounts/mod.rs and accounts/sys.rs
- 21:24 wrote the unit tests at the end of swap.rs; a first `cargo build` was still queued behind run-heavy
- 21:28 second developer: read all; simplified before the first build: live.rs drops the watch-limit reading, looks only at the user's own processes; adopt refuses a keychain itself
- 21:31 integration tests written at the end of tools/tests/accounts.rs; settle test changed for AC-12; first build still queued behind other projects in run-heavy (since 21:26)
- 21:30 PROVE FIRST HOLDS: a_kill_at_any_step_loses_no_login and the cross-file-system variant pass (first build, 14 unit tests: 12 ok, 2 test defects fixed)
- 21:32 first full round: tests/accounts.rs 41 passed (12 new), cargo check for Windows and macOS targets clean; red proofs started (qa-artifacts/T1/red.sh, 4 groups; sources kept as *.rs.keep)
- 21:33 red groups 1 to 4 done, sources restored and compared. Group 1 showed a defect: `adopt` said success when a
  login made meanwhile made it stop; fixed, with test a_login_made_during_the_change_is_told. Group 3 showed that a
  test session with a hidden environment blocks the tests beside it; fixed with a read/write lock in the test file
- 21:35 full round started: cargo test, 400 real SIGKILLs (kill_probe.py), red group 5, both targets, check-plugin
- 22:47 the round started at 21:35 ended (70 minutes, shared machine): results under "Results". Two follow-ups: the new
  test a_login_made_during_the_change_is_told counted steps past the end of the change (test defect, rewritten to stop
  when the change is over), and one comment in mod.rs reworded for BASE-6
- 22:49 restarted after an account switch; only the account tests and red group 5 run again (the full suite is after T2)
- 23:21 account rerun and red group 5 done, sources restored and compared; notes finished

## Files changed
- tools/src/accounts/live.rs (new): who uses an account now
- tools/src/accounts/swap.rs (new): journal, phases, undo, recover, hold, adopt, absorb, offers; unit tests at the end
- tools/src/accounts/mod.rs: `shared` field in Accounts (from CLAUDE_CONFIG_DIR or ~/.claude, set in `run`), `usable`
  (mark or credential file) used by `default()` and `last()` (AC-11), `stamp` + `save_config` taken out of
  `approve_moves`, `forget` taken out of `remove`, `free_id` taken out of `settle`, new commands, usage text
- tools/src/accounts/sys.rs: `unlink_link` is pub
- Copy of the original mod.rs: qa-artifacts/T1/mod.rs.orig

## Facts found
- Claude Code renews a login under two folder locks: `<config folder>/.oauth_refresh.lock` and `<config folder>.lock`
  (strace). swap.rs takes the second through Lock::of(shared folder), plus `<global config>.lock` (SEC-3).
- Session notes `<folder>/sessions/<pid>.json` carry pid, cwd, startedAt, but no account. On Linux the account of a live
  session is the CLAUDE_CONFIG_DIR of /proc/<pid>/environ (readable for own processes, checked on real sessions by key
  name only). macOS: `ps -Eww` (not tested here; an environment that is not shown counts as "cannot be told"). Windows:
  the environment is not readable, so a session is attributed by its parent launcher, else "cannot be told".
- Launchers from before this change keep no run note. Their sessions are seen all the same: by the environment on Linux
  and macOS; on Windows such a session counts as "cannot be told" and blocks.
- rustup has all five targets, so `cargo check --target x86_64-pc-windows-gnu` and `aarch64-apple-darwin` can check the
  cfg branches of live.rs. pwsh and wine are missing: the .ps1 can only be read.

## Prove first: a crash-safe order (AC-5)
Replaced in fix round 1 (D14): see "Order now" there. What follows is the order of round 0.
Order, with a journal `<state>/.swap.json` (ids and phase, no secret) under the lock `<state>/.swap.lock`:
1. park: the shared login S gets its folder: config (copy of the shared one with S's sign-in keys), name, quota note,
   tried entry, mark; last, S's credential file by one rename.
2. take: the picked login X's credential file into the shared folder by one rename; then X's sign-in keys over the
   shared ones under the config lock; then name, note, tried entry, `.default`/`.last`.
3. clean: X's folder goes (what only it holds is merged into the shared folder, what differs is kept in
   `<state>/.left-<id>-<ms>`), its note, name and tried entry too; folders repeating the new shared login are absorbed.
- API key: S's keys are written to its folder in step 1, before step 2 replaces the shared ones, so there is always a copy.
- `extras` and `remove` skip the folders the journal names, since after step 1 S's folder still looks like a twin of the
  shared config (`oauthAccount` of S) while it holds the only copy.
- Another file system, or a shared credential file with other keys (MCP sign-ins): private temp copy + rename, then the
  source goes; on resume the newer of two copies of one login stays.
- A login made by hand in between is never overwritten: the journal is dropped.
- An error (not a kill) before X moved is undone; after that the journal stays and the message says to run it again.
HOLDS (21:30): unit tests `a_kill_at_any_step_loses_no_login`, `a_kill_loses_nothing_across_file_systems`, `a_kill_loses_no_api_key_and_keeps_other_sign_ins` and `signing_in_again_replaces_the_shared_login` stop the run after every step.

## Decisions taken
- A linked credential file, a linked account folder, an unreadable credential file or config: refused, nothing moved.
- "cannot be told" sessions block a change (safe side), except for a login renewed for the shared account (AC-12), where
  they are listed with the shared sessions. On Windows a plain `claude` window therefore blocks `default` until closed.
- macOS with a recorded sign-in and no credential file counts as keychain (AC-7).
- X with only an API key (no credential file) is `keep`: the launcher default is set as before (AC-7 read literally).
- The menu offers the shared login only as the way back from a default set without moving a login (keychain case).
- S's folder: an existing folder of the same login (by account and organization) is reused, else a new id from the
  e-mail that clashes with no id or name.
- MCP sign-ins stay in the shared folder (D14); the ones only the picked folder has are added there.
- While the shared folder is signed out, `login` runs `claude auth login` directly in the shared folder: works with a
  keychain as well, needs no move.

## Tool commands (new or changed) for the launchers
- `shared-login` -> file|key|keychain|none; exit 1 with the fix when the shared folder lies in the state folder (AC-8)
- `default-offers <kind>` -> rows id, name, e-mail separated by \x1f
- `default-check <id> <kind>` -> first line `move` or `keep`, then one line per live shared session; exit 1 = refused
- `adopt <id>` -> does it, prints the id S moved to (empty when none)
- `recover` -> an unfinished change whose login had moved is finished and the shared login's name printed; one that had moved
  nothing yet is undone, nothing printed, exit 0; exit 1 = cannot now
- `absorb` -> after a direct sign-in of the shared folder, drops folders of the same login; their name and the MCP sign-ins
  only they have go to the shared login; exit 1 in a shell inside a session or while another change runs
- `extras`, `remove` -> exit 1 with the "unset CLAUDE_CONFIG_DIR" text when the shared folder lies in the state folder
- `hold <id> <launcher pid>` -> prints the id to run, exit 1 for the picked and the shared account while a change cannot be finished; `release <launcher pid>`
- `settle <id>`: now called for every id; prints `default` for the shared login's account WITHOUT removing the folder;
  ids that do not start with `account-` stay; into an existing folder of the account only the login moves, exit 1 when refused

## Left to do (for T2; T1's own items are done)
4. scripts/ai-dev-team (unchanged so far):
   - usage texts of `default` and `login`: the login moves into ~/.claude, the former one becomes its own account; signing
     in again works for the shared login too; while the shared folder is signed out the login goes there.
   - `shared_kind`: `names shared-login`; when `none`, `"$BIN" auth status --json` in the shared folder's environment,
     without ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN and CLAUDE_CODE_OAUTH_TOKEN; loggedIn -> keychain.
   - `prepare`: also skip `.credentials.json.*` when linking.
   - `default`: kind (exit on refusal), `recover` (say what was finished), rows from `default-offers`, pick; id `default`
     -> `set-default default` as before; `default-check`; `keep` -> `set-default <id>` and the message that plain claude
     keeps its login, change it with /login; shared sessions -> list them, say they change account, y/N; `adopt`; message
     naming the new shared login and the account the former one became.
   - `login`: kind first (AC-8 refusal before the browser). none: `auth login` in the shared folder, check, remove the
     `default` quota note, `absorb`, name it, say so (AC-9). Else as today with a new id also when the name resolves to
     `default`; a failed sign-in runs `signed_in <id>` so the mark of a login that still works comes back; `settle`;
     `default` -> `default-check` (`keep` -> remove the new folder, name /login, exit 1), y/N with live sessions (no or no
     terminal -> `remove` the new folder, say that the new login was dropped, shared one untouched), `adopt`, label on
     `default`, exit 0. Name resolved to `default` but another account signed in -> a normal new account, say so, do not
     apply the name. New account: also name `ai-dev-team default` as the way to make it plain claude's login.
   - main loop: after `rm -f switch resume`, `account=$(names hold "$account" "$$")`; exit 64 (an older tool) is ignored,
     another failure dies; `trap ... EXIT` that runs `release $$` (not after `exec`: same process id).
5. scripts/ai-dev-team.ps1: the same; the shim runs `powershell -File`, so a run note dies with its process id.
7. README lines 51-67 and .claude/CLAUDE.md: the accounts paragraph ("a signed-in account ... only itself writes") where
   it became wrong. hooks/accounts.tsx was read: ids, notes and names stay consistent, no change found necessary.

## Out-of-scope issues noticed
- The launcher and bin/ must ship together: an old tool answers the new commands with exit 64.

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| lock of a config | accounts/lock.rs | reused `Lock` for config, login renewal and the change itself |
| private write, merge, remove folder | accounts/sys.rs | reused `write_private`, `merge_into`, `remove_folder`, `unlink_link` |
| config save under the lock | `approve_moves` | taken out as `save_config`, used by both |
| folder id from an e-mail | `settle` | taken out as `free_id`, used by both |

## Results
- `cargo test` (full, 21:35 to 22:47): accounts.rs 41 passed, guard.rs 85 passed, check-plugin units 4 passed, lib 26
  passed and 1 failed (the test defect above), scripts.rs 66 passed and 1 failed:
  `run_heavy_slot_count_ignores_the_callers_cpu_affinity` (see "Not mine")
- `kill_probe.py`, the real binary, 400 SIGKILLs spread over the first 40 ms of `adopt`: no login lost, each run again ended
  right. Where the kill left the logins: 22 nothing moved with a journal, 231 nothing moved without one, 10 between the
  two moves, 7 both moved with a journal, 130 finished
- `cargo check` for x86_64-pc-windows-gnu (one old warning in check_plugin/shell.rs, not touched here) and
  aarch64-apple-darwin: clean. Compiled only, never run there
- account tests on the final sources (22:49 to 23:20, queued): lib 27 passed, 0 failed; accounts.rs 39 passed, 2 failed.
  All 25 tests that call the tool directly pass. The two are launcher tests, red since T2 edited the launcher:
  - `launcher_names_menus_restarts_and_moves` (line 322) expects "only signed-in account"; T2 changed that message
  - `launcher_stops_a_blocked_claude_on_a_switch` switches to `work.person`, which has no folder. The launcher made an
    empty one before; `hold` refuses an id without a folder. The test needs the folder, or T2 decides otherwise
- check-plugin, started outside run-heavy: only the expected bin/SOURCE_HASH line

## Red proofs (qa-artifacts/T1/red.sh, sources put back and compared after each group)
| Mutation | Tests that failed |
|---|---|
| picked login moved before the shared one is parked | a_kill_at_any_step_loses_no_login, a_kill_loses_nothing_across_file_systems, a_failed_move_is_undone, a_picked_account_becomes_the_shared_login |
| no journal | the kill tests, signing_in_again_replaces_the_shared_login, a_stopped_change_is_finished_by_the_next_command |
| journal folders not named to `extras` | a_kill_at_any_step_loses_no_login ("tidy would delete old") |
| no undo | a_failed_move_is_undone |
| picked copy always wins | the_newer_of_two_copies_stays |
| old folder deleted whole | what_only_the_old_folder_holds_is_kept |
| a newer login overwritten | a_login_made_meanwhile_is_not_overwritten |
| account folder accepted as shared (AC-8) | an_account_folder_is_never_taken_for_the_shared_one |
| links followed (SEC-2), broken config taken for empty | what_cannot_be_read_or_is_a_link_moves_nothing |
| default only needs its folder (AC-11) | the_shared_login_is_the_default_without_a_usable_account, start_offer_and_last_account |
| ids compared by case | the_former_login_gets_an_id_no_account_has |
| API key folder absorbed | a_direct_sign_in_of_the_shared_folder_keeps_one_folder_per_login |
| keychain ignored (AC-7) | a_login_outside_a_credential_file_is_not_moved |
| API key not kept, an empty login gets a folder (AC-3) | a_signed_out_shared_folder_takes_the_login, a_kill_loses_no_api_key_and_keeps_other_sign_ins |
| no sessions seen, unknown sessions pass (AC-6) | a_login_in_use_stays_where_it_is, a_session_whose_account_is_unknown_counts_as_in_use |
| settle removes the renewed login, or renames a chosen id (AC-12) | signing_in_to_the_shared_login_again_renews_it, folders_of_one_login_settle_tidy_show_and_rename |
| no lock | runs_at_the_same_time_lose_no_login |
| a login made meanwhile not told | a_login_made_during_the_change_is_told |
Several mutations ran together in one group, so a test that more than one of them can break is no proof for each alone.
Not shown red one by one: the 0600/0700 modes and "no token printed", asserted inside the tests above.

## Failure cases
- kill between steps: test swap.rs::a_kill_at_any_step_loses_no_login, a_kill_loses_nothing_across_file_systems, kill_probe.py
- API key only, MCP sign-ins kept: test swap.rs::a_kill_loses_no_api_key_and_keeps_other_sign_ins
- sign-in renewed (AC-12), kill at any step: test swap.rs::signing_in_again_replaces_the_shared_login
- a login made meanwhile: test swap.rs::a_login_made_meanwhile_is_not_overwritten, a_login_made_during_the_change_is_told
- the newer of two copies: test swap.rs::the_newer_of_two_copies_stays
- write errors, locked config: test swap.rs::a_failed_move_is_undone
- files only the old folder holds: test swap.rs::what_only_the_old_folder_holds_is_kept
- unparsable or missing config, linked credential file or folder: test accounts.rs::what_cannot_be_read_or_is_a_link_moves_nothing
- id clash, label clash: test accounts.rs::the_former_login_gets_an_id_no_account_has
- keychain: test accounts.rs::a_login_outside_a_credential_file_is_not_moved (the kind is passed in; no real keychain)
- concurrent runs: test accounts.rs::runs_at_the_same_time_lose_no_login
- kill of a recovery or an undo: test swap.rs::a_kill_while_a_change_is_finished_or_undone_loses_no_login
- a third login, also an API key, after a kill or during the change: tests swap.rs::an_api_key_signed_in_after_a_kill_is_kept, an_api_key_signed_in_during_the_change_is_kept, a_login_made_during_a_renewal_or_into_an_empty_folder_is_kept
- a stale signed-in mark: test swap.rs::a_signed_out_account_is_not_signed_in
- config folder inside the state folder: test accounts_swap.rs::a_shell_inside_a_session_deletes_no_login
- clean-up that keeps failing: test swap.rs::a_clean_up_that_keeps_failing_ends_the_change
- a lost lock: test swap.rs::a_taken_over_lock_stops_the_run
- other file systems: test swap.rs::a_kill_loses_nothing_across_file_systems (/dev/shm)
- kill of `settle`, a linked credential file there: tests swap.rs::a_new_sign_in_keeps_what_its_folder_held, a_new_sign_in_writes_through_no_link
- round 3, check-then-act without the lock (`tidy` removes after its question): tests swap.rs::tidy_removes_only_what_still_is_a_copy, tidy_waits_for_a_change_of_the_default_account, a_login_made_while_tidy_removes_its_folder_is_kept; accounts_swap.rs::tidy_looks_again_before_it_removes; accounts.rs::launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question
- round 3, the same class at a second caller, NOT covered and the defect is there (review N1): the launchers' `drop_folder` after the question of `login` calls plain `remove <id>`; no test
- round 3, an older login replacing a newer one: tests swap.rs::the_later_of_two_logins_of_one_account_stays, a_folder_whose_login_is_the_later_one_is_no_copy, a_copy_renewed_after_a_kill_is_not_dropped; accounts_swap.rs::a_change_of_default_keeps_the_later_login_of_the_former_account
- round 3, a stop between two steps: tests swap.rs::a_kill_never_costs_the_later_login, a_login_made_while_tidy_removes_its_folder_is_kept (its second loop: a kill of `remove_extra` at every step)
- round 3, exit code 0 when nothing was done: tests accounts_swap.rs::tidy_looks_again_before_it_removes (exit 1 of the tool), accounts.rs::launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question (exit 1 of `tidy`)
- round 3, a newer launcher on an older tool: test accounts.rs::launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question (last part: usage, exit 64, nothing removed, `tidy` exits 1). The shipped tool has only the arm `"remove" if n == 1` (git show HEAD:tools/src/accounts/mod.rs), so it answers a second word with usage
- round 3, an older launcher on a newer tool: n-a as a test: it calls `remove <id>`, the user's direct order, which the tool cannot tell from the user's own; F1's window stays for that pair (race.log, plain form: 2 of 500 lost)
- round 3, a folder that never held a login is signed in right before its removal: NOT covered (review N3): `remove_extra` takes no look after `doubles` for it; no test

## Not verified
- macOS and Windows behaviour: compiled only. `ps -Eww` on macOS and the keychain were never tried
- Whether Claude Code itself accepts a moved login: no real login was touched; the files are moved as they are
- Known limit: a session that starts between the live-session check and the move, without the launcher, is not seen

## Not mine
- scripts.rs::run_heavy_slot_count_ignores_the_callers_cpu_affinity: fails every time in this Claude session, run alone and
  outside run-heavy (3 of 3), passes with only HOME and PATH set (2 of 2). A variable of the session's environment changes
  its result; which one was not found (not the AI_DEV_TEAM_* ones). It runs only run-heavy.sh; neither that script nor
  scripts.rs is changed in this tree. The two run-heavy.sh lines of check-plugin at 22:47 are gone when it is not started under run-heavy

## Rule compliance
| Rule | Result | Evidence |
|---|---|---|
| AC-1 | pass | a_picked_account_becomes_the_shared_login |
| AC-2 | pass | same test: labels, notes, tried entry, `show`; a_direct_sign_in_takes_the_name_of_its_folder |
| AC-3 | pass | a_signed_out_shared_folder_takes_the_login |
| AC-4 | pass | a_picked_account_becomes_the_shared_login (offers with an old `.default`) |
| AC-5 | fail | review N1 (qa-artifacts/T1/rereview-round3.md): the launchers' `drop_folder` removes with plain `remove <id>` a folder that a change of default, made while the question of `login` is open, has turned into the only holder of a login; older than round 3 and not covered by it. N3: a never-signed-in folder gets no look right before `remove_extra` deletes it. What holds: kill tests after every step of all rounds (green1.log), F1 for `tidy` (race.log: `remove copy extra` 0 of 500 lost, the plain form 2 of 500). The gap D19 accepts, counts of D23: a writer that takes no lock, over an existing older login of the same account, 14 of 1500 aimed writes lost; 9 of 1500 when the writer's wait for the lock runs out; 0 with the lock respected; 0 where the folder holds no login. The gap between the last look of `emptied` and the deletion of the folder has only the reviewer's figures (rereview-round3.md, N3) |
| AC-6 | pass | tool part: a_login_in_use_stays_where_it_is, a_session_whose_account_is_unknown_counts_as_in_use; the y/N is T2 |
| AC-7 | pass | tool part: a_login_outside_a_credential_file_is_not_moved, a_login_in_no_file_keeps_its_folder; the message is T2; no real keychain |
| AC-8 | pass | an_account_folder_is_never_taken_for_the_shared_one, a_shell_inside_a_session_deletes_no_login |
| AC-9 | pass | tool part `absorb`: a_direct_sign_in_of_the_shared_folder_keeps_one_folder_per_login; `login` is T2 |
| AC-10 | pass | round 3, the `tidy` lines only: both launchers pass `extra` and exit 1 when a folder stays, accounts.rs::launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question; the .ps1 was read, never run; usage texts and README are T2 |
| AC-11 | pass | the_shared_login_is_the_default_without_a_usable_account, a_signed_out_account_is_not_signed_in |
| AC-12 | fail | review N1: on "no" in `login` the new login is dropped with plain `remove <id>`; after a change of default made meanwhile that folder holds the account's only login, and the message that plain claude keeps the one it had is false. The tool part is unchanged and green in green1.log: signing_in_to_the_shared_login_again_renews_it, signing_in_again_replaces_the_shared_login, a_login_of_an_unknown_organization_is_no_renewal |
| SEC-1 | pass | tool calls in the tests check their output for tokens; 0600 and 0700 asserted on every copy, red with umask 022 |
| SEC-2 | pass | what_cannot_be_read_or_is_a_link_moves_nothing, a_new_sign_in_writes_through_no_link, a_folder_made_after_a_kill_is_not_taken_for_ours |
| SEC-3 | pass | locked config in a_failed_move_is_undone, approve_moves_* still pass |
| BASE-1 | pass | round 3 changes only the six files of its brief: `sha256sum -c qa-artifacts/rereview/T1-round3.sums` all OK at 04:21; the launchers' `tidy` lines are 2 (bash) and 4 (.ps1) instead of one each, accepted by the leader |
| BASE-3 | pass | round 3: 10 of 10 new tests red on the old sources, each for its own reason (red.log: 9; redmut.log step 1: the launcher test, old launcher and old tool print "removed copy" and exit 0); the mutation `outlives` without `b > 0.0 &&` turns row (copy 2, shared 0) red (redmut.log step 2). Earlier rounds: their Red proofs sections |
| BASE-4 | pass | Results of round 3, trimmed from the logs in qa-artifacts/T1/round3/ |
| BASE-5 | pass | round 3: every cargo command through run-heavy.sh, one per call or one wrapper script (queue line at the top of green1.log, redmut.log, check-windows.log, check-darwin.log); race_tidy.py, two short tool processes per round, ran directly |
| BASE-6 | pass | the round's added comments read one by one (Self-review, item 6); the reviewer's `rule-checks.sh comments` tags none (rereview-round3.md, BASE-6 row). check-plugin was not run in round 3 |
| BASE-8 | pass | no new dependency |
| BASE-9 | pass | `remove <id> <word>`: any word but `extra` is usage, exit 64; the id must be on the tool's own list, so "../x", "default" and an unknown id are refused (swap.rs::tidy_removes_only_what_still_is_a_copy); no token in the refusal (accounts_swap.rs::tidy_looks_again_before_it_removes); fake tokens and temporary homes only; the environment was not printed |
| BASE-11 | pass | no git command that changes the tree or the index: `git status --short` and `git show HEAD:<file>` only |
| BASE-14 | pass | round 3: redmut and both target checks ran as background tasks whose end was announced; no sleep, no polling |
| BASE-15 | pass | no process was stopped; none of this agent's is left (`pgrep` for redmut, race_tidy and the target checks: 0) |
| BASE-16 | pass | Reuse table; round 3 reuses `emptied`, `swap_lock`, `unfinished` and `remove` in `remove_extra` |
| BASE-18 | pass | no agent spawned |
| BASE-21 | fail | a listing of variable names at 22:50 printed more than names (D12); nothing of it is in a file here, no real credential file was read |
| BASE-32 | fail | D19 (a delete looks right before it acts) does not hold at the launchers' `drop_folder` (review N1) and for a never-signed-in folder in `remove_extra` (N3). Held by the round's tests: D1 and D2 (the_later_of_two_logins_of_one_account_stays), D5 (a linked folder is only unlinked, mod.rs `remove_extra`), D15 and D23 (tidy_removes_only_what_still_is_a_copy), D14, D16, D17 and D20 untouched |
| BASE-38 | pass | `rustfmt --edition 2021 --check` on the four Rust files of the round only: clean at 04:15 |
| BASE-51 | pass | round 3: the mutation is only in the copy round3/red (redmut.log prints its diff against the tree: line 148 of swap.rs alone); the six files of the tree equal T1-round3.sums afterwards. Earlier rounds: sources compared after every red group, mutations in a copy |
| BASE-54 | pass | builds of the copy went only to qa-artifacts/T1/round3/target-developer/ (paths in red.log and redmut.log), and only that folder was removed (04:21); logs and scripts are in qa-artifacts/T1/round3/ |
| COST-8 | pass | round 3 continuation: batched commands, notes changed with the Edit tool; redmut.sh is a scratch script that writes only into the copy round3/red |
| COST-16 | pass | every run wrote to a log in qa-artifacts/T1/round3/; only its summary lines were read |
| COST-26 | pass | the related set only (lib, accounts, accounts_swap: green1.log). The one whole-suite run of the round was not made: the round ended before it |
| COST-31 | pass | `## Failure cases` and `## Self-review` are current for round 3; the two cases the review found open (N1, N3) are listed there as not covered |

## Fix round 1
Work happens in a copy of the tree (`$FIX`), on tools/src/accounts/{swap,mod}.rs and tools/tests/accounts_swap.rs only.
- 23:27 read the findings, the sources, the tests, both launchers' calls
- 23:33 probed `claude auth logout` (2.1.358, temporary HOME, fake token, dead proxy): it deletes the credential file and
  the config's `oauthAccount` and `primaryApiKey`; the mark stays (finding 4)
- 23:38 swap.rs rewritten around copies instead of renames (D14), new tests written, first build queued
- 23:39 HANDOVER at the context limit. unverified: nothing of round 1 was compiled or tested yet (rustfmt parsed both files);
  the first run (qa-artifacts/T1/round1.sh, log r1-a.log) had just got its slot

### Order now (D14), in swap.rs
Everything is a copy put in place by one rename; the source goes last. Only `claudeAiOauth`, `organizationUuid` and
`trustedDeviceToken` of a credential file belong to the Claude login (LOGIN_KEYS); every other key is a sign-in of its own.
1. Under .swap.lock and the two locks of Claude Code: plan, journal phase `park`.
2. `park`: S copied to its folder (config, credential, mark, name, note, tried). A probe file shows that the picked folder can
   be written. Journal phase `take`.
3. `place`: one write puts X's login in the shared file; the shared MCP sign-ins stay, missing ones are added. It checks that
   the shared login is still the one read at the start, and that the file did not change since it was read.
4. `follow`: config sign-in keys, name, note, tried, default. Journal phase `clean`.
5. `clean`: X's folder goes if `repeats` says that the shared folder holds all its logins; then `absorb`; journal dropped.
Resume (`finish`): phase park -> undo; phase take -> finish when `placed` or when the shared folder is signed out, else undo;
phase clean -> clean. `undo` deletes the copy only if it `repeats` the shared folder, else it stays as an account of its own.
PROVE FIRST HOLDS: the kill-at-every-step tests and 400 SIGKILLs of the real binary lose no Claude login and no MCP sign-in, and
a later run always ends with each Claude login in one place.

### Findings
| # | State (tests green, each shown red: see Red proofs of round 1) | Tests (swap.rs unless named) |
|---|---|---|
| 1 | fixed: save_credential keeps other keys; a renewal keeps primaryApiKey and customApiKeyResponses; a twin with another API key is not reused | signing_in_again_replaces_the_shared_login, a_folder_of_the_shared_login_keeps_its_own_sign_ins, a_server_sign_in_saved_during_the_change_is_kept |
| 2 | fixed: write_sign_in leaves an API key it does not know; phase park is always undone | an_api_key_signed_in_after_a_kill_is_kept, an_api_key_signed_in_during_the_change_is_kept |
| 3 | fixed: extras, remove, absorb call outside(); shared_twins and extras need `repeats` | accounts_swap.rs::a_shell_inside_a_session_deletes_no_login, tidy_never_offers_the_only_copy |
| 4 | fixed: signed_in needs the mark and a credential file, an API key, on macOS `oauthAccount`, or a config with nothing in it | a_signed_out_account_is_not_signed_in |
| 5 | fixed: absorb(signed_in) takes the folder's name | a_direct_sign_in_takes_the_name_of_its_folder |
| 6 | fixed: renews only with two known, equal login keys | a_login_of_an_unknown_organization_is_no_renewal |
| 7 | fixed: hold refuses the picked and the shared id, and any id when the lock was lost | an_account_that_may_be_in_two_places_is_not_started |
| 8 | fixed: go_on in save_journal, drop_journal, undo, discard | a_taken_over_lock_stops_the_run |
| 9 | fixed: discard sets the folder aside (.left-<id>-<ms>), later clean-up errors are only told | a_clean_up_that_keeps_failing_ends_the_change |
| 10 | fixed: a change that had moved nothing is undone | a_kill_while_a_change_is_finished_or_undone_loses_no_login |
| 11 | fixed: drop_journal removes `.credentials.json.team` and `.claude.json.team` | residue checks in the kill tests and a_login_made_meanwhile_is_not_overwritten |
| 12 | fixed: 0600 asserted for `default` and `old`, now always the copy path | moved() |
| 13 | fixed: swap.rs has no mtime helper any more, it compares `expiresAt` of the two logins; the two older helpers are as before | the_newer_of_two_copies_stays |
| 14 | fixed: comment removed | - |
| 15 | fixed: `settle` moves the new login into the folder that holds the account (swap.rs renew_folder) and drops the fresh one; `ids` skips the lock folders `<id>.lock` | a_new_sign_in_keeps_what_its_folder_held, a_new_sign_in_writes_through_no_link, tidy_offers_what_a_stopped_deletion_left, settle_probe.py |

### Order of `settle` into an existing folder (item 15)
.swap.lock (from round 2 on held by `settle` itself) and the two locks of Claude Code for the kept folder; mark; sign-in keys of the
config, so a stop leaves no login under the name of another one; credential file (one rename: new login keys, its other sign-ins stay,
missing ones added); then the fresh folder goes, credential file first, if `repeats` says so. Until the
end the login is in both folders. After a kill the next sign-in picks the real folder (not a left `account-<n>`), and `tidy`
offers only the left one. A kept config that is missing or unreadable is replaced by the fresh one; an unreadable or linked
credential file, a linked folder and a lock held by someone else are refused (exit 1; the fresh folder stays as an account).

### Red proofs of round 1 (red1.sh, logs r1-final2.log, r1-final3.log and r1-red5.log)
24 mutations, one per finding and per item 15 case, each turns at least one named test red; sources compared after each.
In r1-final2.log a_new_sign_in_keeps_what_its_folder_held is red everywhere because of its own wrong step count (5 for 4);
it was corrected, and the item 15 group ran again. The other groups have a red test of their own. Three mutations of the
first run (r1-final.log) proved nothing and were rewritten: 1 (renewal), 8 (the test hook sat in the removed line) and
12 (umask 077 made every file private; it runs with 022 now).

### New states (round 1)
- two copies of one login during a change: kill, undo, renewed copy, third login: tests of findings 2, 10, 13 and the kill tests
- a folder set aside as `.left-<id>-<ms>`: a_clean_up_that_keeps_failing_ends_the_change; it is no account and nothing removes it
- fresh and kept folder with one login during `settle`: kill at each step, SIGKILL probe

### Left to do
Nothing of T1. After the files are copied back: check-plugin (it needs the git tree) and the launcher tests (T2).

### Results of round 1 (r1-final4.log)
```output
lib: 44 passed; 0 failed   tests/accounts.rs without launcher tests: 32 passed; 0 failed   tests/accounts_swap.rs: 1 passed; 0 failed
settle: nothing lost, 400 rounds (33 with the new login in both folders)
adopt: no login lost, 100 rounds; 400 rounds in r1-final2.log (76 with a login in two places)
cargo check x86_64-pc-windows-gnu and aarch64-apple-darwin: ok (one older warning in check_plugin.rs)
```
The settle probe found one more defect: a kill while a folder was being deleted could leave its credential and mark without a
config, an account `tidy` never offered. `remove` takes the mark away first now.

### Told to the leader
`extras` and `remove` exit 1 inside a session (sent 23:34, no answer yet). Both launchers ignore the code of `extras`.

### Out of scope, seen
- `backups/` of a dropped account folder is merged into the shared `backups/`, so an account's old config can become the
  newest backup there. As in round 0.
- macOS keychain: `settle` cannot move a new login that is only in the keychain entry of the fresh folder; the kept folder
  then has its former entry. As before (the folder rename did not move it either); not tried on a Mac.
- the hooks module reads the mark itself, so /ai-dev-team:account may still show a signed-out account (not checked).
- 23:41 the first run was stopped for the handover; what it had printed is in r1-a.log
- 23:40 continued by a new developer; first run of round1.sh queued (log r1-b.log)
- 23:41 round1.sh green on the first compile (r1-b.log): lib 41, accounts 32 (launcher tests skipped), accounts_swap 1. kill_probe1.py + probe1.sh written, not run yet
- 23:42 hold also refuses the parked id (its folder may still be a copy of the shared login); final1.sh queued: tests, probe, targets, red proofs (r1-final.log)
- 23:52 r1-final.log: 400 kills ok, both targets ok, 17 of 20 mutations red; 3 mutations not red and 1 failure in tests/accounts.rs to look at; item 15 (settle) received
- 23:54 item 15 written (swap.rs renew_folder, mod.rs settle and ids, 2 tests); the parked refusal of hold taken back (its folder can be the only copy, tests/accounts.rs says it starts); 3 weak mutations corrected; final2.sh queued (r1-final2.log)
- 00:07 r1-final2.log: 400 kills spread over the whole run ok, targets ok, all mutations red; own test's step count corrected (5 -> 4); settle_probe.py added; final3.sh queued (r1-final3.log)
- 00:12 r1-final3.log: tests green, item 15 mutations red; settle_probe.py found a defect: a kill while the fresh folder is deleted could leave its credential and mark without a config, which tidy does not offer. Fix: remove() takes the mark away first
- 00:22 last red proof done (r1-red5.log), sources compared with their copies, own temporary folders removed; round 1 finished

## Fix round 2
- 01:24 started; one round for T1 and T2 (this file: the tool; the launchers, texts and the macOS guard are in 04_dev_T2.md). Read the
  findings, all accounts sources, tests and launchers; copies of every file before the round: qa-artifacts/round2/before/
- 01:30 tests of both blockers written (qa-artifacts/round2/new_tests.rs) and run against the old sources in a copy (round2/red/)
- 01:34 HANDOVER at the context limit
- 01:36 next developer; the narrow fix is ruled (D19, D20), design.md is not taken. sys.rs put back from before/ and compared
- 01:46 narrow fix and its tests written in swap.rs, mod.rs, accounts_swap.rs; first run queued (round2/tool/run1.log)
- 01:48 last developer; first run queued (3 callers before it); mutate.py, race.py, race_id.py read: temporary folders and fake tokens only
- 01:49 compile slip in renew_folder fixed; 01:53 59 of 61 green, both blocker tests pass; two slips in new tests corrected (a mark written into the shared folder that has no folder there; the empty-folder case ran in a world with an open change and is a test of its own now)
- 01:57 62 + 1 green. Gap found on reading and closed: a stopped change that goes on wrote over a login made in the shared folder after its check (place)
- 02:11 mutations: 27 of 29 red; 1 and 12 not caught: tests added. accounts::live test failed once under load: it looked at the child before the kernel had set it up; the test waits for its echo now
- 02:13 tests, mutations 1 12 30, builds of the old and new tool and the stress runs queued (round2/tool/round.sh)

### Prove first: both blockers are real (red1.log, old sources with the new tests)
```output
an_account_that_takes_the_same_id_meanwhile_is_kept ... FAILED   after 0 steps, renamed true: Ok("old")   left: []  right: ["old"]
a_login_made_by_hand_while_another_is_settled_is_kept ... FAILED   after 0 steps, named true: Ok("work")   left: []  right: ["work"]
a_folder_made_after_a_kill_is_not_taken_for_ours ... ok
test result: FAILED. 1 passed; 2 failed
```
Both commands report success and the login made meanwhile is in no file. The third test guards the new design and needs a mutation as
its red proof.

### Findings (all fixed; tests in swap.rs unless named)
| # | Done | Tests |
|---|---|---|
| 1 N1 | `make_parked`: the folder is made non-recursively, "exists" refuses and touches nothing; journal flag `made` is set once a file of this run is all the folder holds, `undo` before that removes only our own temporary file and an empty folder. `settle` holds the swap lock for all of its decisions, the id and the rename. `new-id` makes the folder (`make_id`), skips ids an open change names | an_account_that_takes_the_same_id_meanwhile_is_kept, an_empty_folder_made_under_the_id_of_the_former_login_is_kept, a_folder_made_after_a_kill_is_not_taken_for_ours, each_sign_in_gets_a_folder_of_its_own, an_open_change_moves_no_login_but_a_new_account_gets_its_id, an_empty_folder_made_while_a_login_is_settled_is_kept |
| 2 T2 | `renew_folder` reads login and sign-in keys of the kept folder once under the locks; config edit and login write go through only while both are the same; else the old sign-in keys come back and it refuses "was signed in meanwhile: the new login stays in ..." | a_login_made_by_hand_while_another_is_settled_is_kept (same size and time too), a_login_made_by_hand_in_the_fresh_folder_is_kept |
| 3 | list below; no `known` answers true any more | a_login_made_by_hand_in_a_folder_of_the_change_is_kept, an_api_key_made_by_hand_in_the_folder_of_the_former_login_is_kept, a_shared_login_replaced_during_a_clean_up_deletes_no_other, a_shared_login_made_while_a_stopped_change_is_finished_is_kept |
| 4 N2 | `clear_left` at the start of every change (`finish`), at its end and in `extras` (`sweep`): `.team` files, and `<config>.team-<pid>` of a process that ended, also beside a linked config | copies_a_killed_save_left_go_unless_their_writer_runs, accounts_swap.rs::a_shell_inside_a_session_deletes_no_login |
| 5 N3 | `signed_in` needs a Claude login in the file; `extras` no longer calls a folder with a credential file or an API key "never signed in" | sign_ins_to_servers_are_no_login_and_are_kept; a_login_of_no_folder_goes_into_the_named_signed_out_account reads `.default` itself, and `default()` once settled |
| 6 N4 | an empty `<x>.lock` is no account | a_lock_left_by_a_killed_run_is_no_account |
| 6 N5 | `hold` refuses the parked id in a shell inside a session, and while its login is still in the shared folder; `undo` keeps a copy that was renewed later | a_copy_of_the_shared_login_is_not_started, a_copy_renewed_after_a_kill_is_not_dropped |
| 6 N6 | `settle` calls outside() first; `save_config` writes through `write_new`, which syncs | accounts_swap.rs::a_shell_inside_a_session_deletes_no_login; the sync has no test (it needs a power loss) |
| 7 | `settle` of a login in no file: with a twin or a named account that holds no login exit 1 with "Sign X in inside it: ai-dev-team --account "X", then /login"; else the folder stays the account, told on stderr | a_login_in_no_file_keeps_its_folder; the launcher test with the stand-in keychain is T2's |

### Every place that writes, renames or removes a credential file or an account folder
| Place | Looks right before it acts at |
|---|---|
| save_credential (default, parked, kept folder) | `known` for the login read, again just before it acts, and last the file's content byte by byte; no file there: a hard link, which replaces nothing; place() also asks that the parked copy still holds the former login |
| edit_config / save_config (sign-in keys, API key) | time, size and, on Unix, inode; lock held; callers ask inside the edit whether the sign-in keys are still the known ones |
| make_parked | exclusive create, then "our file is all it holds" |
| place(): the probe file in the picked folder | only our own `.team` name |
| emptied (used by discard, renew_folder, absorb) | `repeats` just before the credential file goes, and once more after it before the folder goes |
| drop_folder, remove_folder, set_aside after emptied | nothing more; a login file found then is set aside with the folder, the path is told |
| settle: rename of the fresh folder | the swap lock; the target is made exclusively first (Unix). On Windows a rename may replace an empty folder, depending on the Rust and Windows versions: one made by hand in that moment is empty, so no login is lost (line corrected in round 3, F3; it said a rename fails on an existing folder) |
| make_id | exclusive create |
| clear_left | our own names only, writer's process ended |
| remove (command `remove`) | nothing: the user's order. `tidy` asks first and the answer may take a while: a login made in that time goes too |
| copy_config | exclusive create |
| approve_moves | save_config, as above |
The gap that stays: below.

### The gap that stays (coordinator's points of 02:35)
Old and new tool were one binary in the first comparison: this cargo gives every copy of the crate one build folder, so both were the last
mutation. Now each is built in a folder of its own (three different checksums); round2/red differs from round2/before only by added tests.
The first counts (1 of 500, 2 of 1500) are void. Counts with the right binaries (races.log; fake logins, temporary folders):
```output
old race.py: rounds 500: overwritten while settle said success 167, refused 49, written after settle's login 284
new race.py: rounds 1500: overwritten while settle said success 0, refused 430, written after settle's login 1070
old race_id settle, rounds 500: lost 5     new, rounds 1500: lost 0
old race_id rename, rounds 500: lost 4     new, rounds 1500: lost 0 (refused 686)
nolink: absent raw, 1500: lost 1           nolink: absent raw traced, 600: lost 1, in the gap 1, outside 0; median gap 38 us
new: absent raw, 1500: lost 0              new: absent raw traced, 600: lost 0
new: absent lock, 1500: lost 0             new: absent timeout, 1500 (417 without the lock): lost 0
new: present raw, 1500: lost 14            new: present raw traced, 600: lost 3, in the gap 3, outside 0; median gap 112 us
new: present lock, 1500: lost 0            new: present timeout, 1500 (206 without the lock): lost 9
```
- absent / present: the kept folder holds no login / an older one of the same account. raw: a writer that takes no lock. lock: waits for
  `<folder>.lock`. timeout: waits up to 3 ms, then writes without it (stands for Claude Code's wait running out). nolink: the tool of this
  round without the hard link below
- traced: the tool runs under strace; the writer's rename is compared with the times of the tool's last open of the credential file and of
  its own rename. A longer traced run (2500 rounds) is queued
- Changed for it: where the folder has no credential file, `save_credential` puts its copy there with a hard link, which fails on a file made
  since, so nothing can be replaced (absent: 0 lost). A file system without links falls back to the rename (read from the code, not tested)
- Where a file is there, the compare was already the last step: written, synced, lock held, login known, content compared, rename. What is
  left is one read and one rename. Closing it needs files that trade places, which D19 does not take
- So a login is lost only when it is written over an existing file, without the lock, in that moment. The tool holds the locks for a few ms
  per move; Claude Code's own wait is about 1.5 s for its config, so its wait should not run out. Not known: whether `/login` of Claude Code
  takes the folder lock; it was seen (strace, 2.1.358) for a renewal
- The other gap: between the last look and the delete in `emptied`; Claude Code's locks are held for the shared and the kept folder, not for
  the fresh and the picked one. It has no stress run of its own, so its size is not measured
- On Windows a config saved twice in one 100 ns tick with one size looks unchanged. A power loss or kill between making the empty target of
  `settle` and the rename leaves an empty folder `tidy` offers

### Found by this round's own reading and runs
- a stopped change that goes on (`place`, resumed) wrote over a login made in the shared folder after `finish` had looked: it looks again
  under the locks now. Test a_shared_login_made_while_a_stopped_change_is_finished_is_kept, mutation 29
- accounts::live::tests::only_a_process_that_runs_is_a_session failed once in a loaded run. Likely cause, not proven: it read /proc before the
  kernel had set the child up. The test waits for the child's echo now (300 of 300 pass, run alone); only the test in live.rs changed
- wrong expectations in new tests, corrected: a sign-in mark written into the shared folder's id; the empty-folder case ran in a world with
  an open change, where the step it aims at comes later (own test now)

### New states (round 2)
- journal with `made: false`: kill, someone else's folder, our own empty folder: tests of finding 1. An empty folder someone else makes in
  the moment between a kill and its undo is removed: it cannot be told from ours and holds nothing
- a refused renewal that puts the former sign-in keys back: kill in between leaves the new name on the kept folder, the new login whole in
  the fresh one; the next sign-in repairs it. Read from the code, no test of its own
- a kill between the hard link and the removal of its first name: `clear_left` takes the copy away, the login stays. Read from the code

### Red proofs of round 2 (tool/mutate.py, a copy of the crate; mutate.log, mutate2.log)
30 mutations, one at a time, each turns its own test red; two were not caught at first (1 and 12) and got a better test. They ran before the
hard link was added; the lines they change are the same.
```output
 1 red someone else's folder is taken for ours: an_empty_folder_made_under_the_id_of_the_former_login_is_kept
 2 red undo does not ask who made it: a_folder_made_after_a_kill_is_not_taken_for_ours
 3 red renewal writes over any login: a_login_made_by_hand_while_another_is_settled_is_kept
 4 red time and size instead of content: a_login_made_by_hand_while_another_is_settled_is_kept
 5 red a refused renewal keeps the new account's name: a_login_made_by_hand_while_another_is_settled_is_kept
 6 red no look before the credential goes: a_login_made_by_hand_in_the_fresh_folder_is_kept
 7 red no look after the credential went: a_login_made_by_hand_in_the_fresh_folder_is_kept
 8 red copy of the former login not checked: a_login_made_by_hand_in_a_folder_of_the_change_is_kept
 9 red nor right before the rename: a_login_made_by_hand_in_a_folder_of_the_change_is_kept
10 red the former login replaces any login of its folder: a_login_made_by_hand_in_a_folder_of_the_change_is_kept
11 red nor its undo: a_login_made_by_hand_in_a_folder_of_the_change_is_kept
12 red API key of the folder not checked: an_api_key_made_by_hand_in_the_folder_of_the_former_login_is_kept
13 red clean-up trusts its first look: a_shared_login_replaced_during_a_clean_up_deletes_no_other
14 red copies of killed saves stay: copies_a_killed_save_left_go_unless_their_writer_runs
15 red a running writer loses its copy: copies_a_killed_save_left_go_unless_their_writer_runs
16 red a copy behind a link stays: copies_a_killed_save_left_go_unless_their_writer_runs
17 red server sign-ins count as a login: sign_ins_to_servers_are_no_login_and_are_kept
18 red tidy offers server sign-ins: sign_ins_to_servers_are_no_login_and_are_kept
19 red a left lock is an account: a_lock_left_by_a_killed_run_is_no_account
20 red the parked account starts: a_copy_of_the_shared_login_is_not_started
21 red it starts outside a session: a_copy_of_the_shared_login_is_not_started
22 red a renewed copy is dropped: a_copy_renewed_after_a_kill_is_not_dropped
23 red two sign-ins share a folder: each_sign_in_gets_a_folder_of_its_own
24 red an id of an open change is given out: each_sign_in_gets_a_folder_of_its_own
25 red a keychain login is moved: a_login_in_no_file_keeps_its_folder
26 red an empty folder is replaced: an_empty_folder_made_while_a_login_is_settled_is_kept
27 red settle in a shell inside a session: a_shell_inside_a_session_deletes_no_login
28 red tidy clears nothing: a_shell_inside_a_session_deletes_no_login
29 red a stopped change goes over a login made since: a_shared_login_made_while_a_stopped_change_is_finished_is_kept
30 red a folder that replaced our empty one is taken for ours: an_account_that_takes_the_same_id_meanwhile_is_kept

```
No unit test: the hard link (the moment has no step to stop at) is shown by nolink against new above, only 1 lost in 1500 and 1 in 600
without it, so its main proof is that a link never replaces a file; the sync needs a power loss.

### Results of round 2 (final code)
```output
$ cargo test --lib --test accounts_swap       (run6.log)
test result: ok. 64 passed; 0 failed; 0 ignored
test result: ok. 1 passed; 0 failed; 0 ignored
$ check-plugin: 1 problem(s): bin/SOURCE_HASH (expected until build-tools.sh)
$ rustfmt --check swap.rs mod.rs live.rs accounts_swap.rs: clean
```
Queued: `--test accounts`, the two other targets, the longer traced run (tool/last.sh).

### Told to the leader
- Copies of the crate share one build folder in tools/target. Runs of `--test accounts` at about 01:59-02:11 and 02:27-02:36 may have used a
  mutated tool: T2 repeats them. Since then all copies build in folders of their own

## Self-review
- Read after writing: the diff of swap.rs, mod.rs and accounts_swap.rs against round2/before, and every later edit; one gap found and
  closed (above).
- place() asks for the parked copy too: a login made by hand in the parked folder between its copy and the move would have cost the former one.
- `settle` needs the swap lock also for `default` and for ids that stay: exit 1 after 2 s when another change runs, the login stays in its folder.

Round 3 (04:20, the round's diff of the six files against qa-artifacts/T1/round3-before/, read by the successor who did not write it; `ai-dev-team:code-review-checklist`, one line per item):
1. Correctness: ok for what the round covers. Traced: `tidy` lists "copy", `adopt work` parks the shared login in it, `remove copy extra` takes the swap lock, `doubles` no longer lists it, exit 1. Traced `park` with the twin's login the later one: its credential file is not written, mark, name, note and tried entry follow, and `place` may write over the older shared login because `repeats("default", twin)` holds. Not found by this reading, found by the review: N1 (another caller of plain `remove` after a question) and N2 (the later twin is listed twice)
2. Edge cases: unknown or equal time answers as before the round (rows (2,2), (2,0), (0,2), (0,0)); ids "work", "default", "gone", "../x" are refused; the lock held by another change refuses at once; a kill of `remove_extra` at every step. Open: a never-signed-in folder gets no second look (N3). Minor, not changed: `exit "${stays-0}"` in scripts/ai-dev-team reads a variable the script sets only when a folder stayed, so a variable of that name in the caller's environment changes the exit code of a `tidy` that removed everything (never to 0 when a folder stayed); `stays=0` before the loop would close it
3. Contracts: `remove <id> extra` exits 0 removed, 1 kept with one line "<id> was not removed: <why>", 64 for another second word; `remove <id>` unchanged; USAGE names it. `extras` prints the same three reasons as before
4. Error handling: every refusal is an Err that names the folder; an I/O error of `emptied` or `remove` comes out through `code` as before, without the "was not removed" lead
5. Tests: each new behaviour has a test that was red on the old code; one mutation for the rows the old code passed. A newer launcher on an older tool prints the old tool's whole usage text once per folder (seen by the review, not asserted)
6. Maintainability: `doubles` holds the one rule, `extras` only words it; `remove_extra` reuses `emptied` and `remove`. Added comments: `outlives`, `repeats`, the line in `park`, `extras`, `doubles`, `remove_extra` (3 lines), the linked-folder line, the two lines in `settle`, the test helpers: each states a trap or a contract, none tells history or opens with its name
7. Performance: ok, n-a: no query; `remove_extra` reads the accounts once more per folder
8. Security: no token in any message (asserted); the id is matched against the tool's list before any path is built; a linked folder is never emptied through the link

## Fix round 3
- 03:40 started (escalation, fresh developer). Skills called: ai-dev-team:implementation; ai-dev-team:code-review-checklist for the self-review. Read: the brief, rereview-round2.md, 01_spec.md, decisions.md, this file's `## Fix round 2`, swap.rs 1-1216 and the tests the findings name, mod.rs settle/extras/remove/run, lock.rs, the tidy lines of both launchers. The six files equal round3-before/ at the start (cmp)
- 03:48 root cause of the class (F2): `repeats` and `one_login` take any two logins of one Claude account for one login, so every place that deletes or writes over a login on their word can drop the later one for an older one: park (F2), and the same in `absorb`, `tidy` (`extras`, `shared_twins`) and `emptied`. F1: `remove` decides on a list made before the question, with no lock
- plan: one helper `outlives` (both times known, the first later); `repeats` is false for a login that outlives the other's; `park` leaves a twin's later login; `remove <id> extra` looks again under the swap lock and deletes through `emptied`; tests first, run red on a copy of the tree with the old sources
- 03:52 tests written first, then the fix; all six files edited; rustfmt clean on the four Rust files, `bash -n scripts/ai-dev-team` ok
- 03:53 red run queued (background task, log qa-artifacts/T1/round3/red.log); 03:54 related run on the real tree queued (log round3/green1.log, starts with the sha256 sums of the six files). Neither had finished when this was written: read the two logs first
- 03:55 the coordinator asked for the full state here (context about 229k); written below

### State for a successor (round 3, written 03:55)
unverified: tree not compiled since the fix was written (both runs still wait for a build slot)

Changed, per file and function (the diff against qa-artifacts/T1/round3-before/ is the whole round):
- tools/src/accounts/swap.rs
  - new `outlives(a, b)`: true only when both logins name the time they run out (`expiresAt` > 0) and a's is the later
  - `repeats(account, other)`: a login of the same Claude account with another token stands for <account>'s only while <account>'s own does not outlive it (`one_login && !outlives`); equal tokens as before
  - `park`: when the twin's own login outlives the shared one, the credential of the twin is left as it is (`later`); mark, name, quota note, tried entry and the sign-in keys (`sign_twin_in`) follow as before
  - `emptied` is `pub(super)` now (called by `remove_extra`)
  - tests added in the test module, see below; a_copy_renewed_after_a_kill_is_not_dropped goes on with `adopt("work")`
- tools/src/accounts/mod.rs
  - `extras()` split: private `doubles()` returns (id, the folder that holds its login too; None: never signed in), `extras()` turns that into the same three reason texts as before
  - new `remove_extra(account)`: swap lock, refuses an id an unfinished change names, asks `doubles()` again, takes the credential file out through `emptied` (two looks; skipped for a linked folder, which is only unlinked), then `remove`. Every refusal is an Err "<id> was not removed: <why>", exit 1
  - `run`: new arm `"remove" if n == 2 && args[1] == "extra"`; `remove <id>` unchanged; any other second word is usage, exit 64. USAGE text names `remove <id> [extra]`
  - F3: the comment above the rename in `settle` no longer says a rename fails on an existing folder on Windows
- scripts/ai-dev-team: `tidy` calls `names remove "$id" extra`, goes on with the next folder and exits 1 when one stayed (`stays`); two lines changed
- scripts/ai-dev-team.ps1: the same (`$stays`), four lines changed or added; never run, read only
- tools/tests/accounts_swap.rs: `Home::new` gives each test its own folder (a counter); `with_copy`, `holds`; tests tidy_looks_again_before_it_removes, a_change_of_default_keeps_the_later_login_of_the_former_account
- tools/tests/accounts.rs: launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question (a wrapping tool runs `adopt work` right before the first removal, on a terminal with "y" and with --yes; then the plain case; then an older tool that answers the second argument with usage)
Deviation from the brief: "one line each" in the launchers became two (bash) and four (ps1) so that `tidy` exits 1 when a folder stayed (the brief's failure case "exit code 0 when nothing was done"); say so in the report.

Tests of the round and their red proof (BASE-3). The red run uses a copy of the crate, qa-artifacts/T1/round3/red/: sources and launchers of round3-before, the new tests, and one stand-in in its mod.rs, `remove_extra` that only calls `remove` (what the old launcher did). Its target folder is round3/target-developer/. Expected red in red.log, to be confirmed when it ends:
- swap.rs: a_copy_renewed_after_a_kill_is_not_dropped, the_later_of_two_logins_of_one_account_stays, a_kill_never_costs_the_later_login, a_folder_whose_login_is_the_later_one_is_no_copy, tidy_removes_only_what_still_is_a_copy, tidy_waits_for_a_change_of_the_default_account, a_login_made_while_tidy_removes_its_folder_is_kept
- accounts_swap.rs: tidy_looks_again_before_it_removes, a_change_of_default_keeps_the_later_login_of_the_former_account
- accounts.rs: launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question (the F1 flow itself: old launcher and old tool delete the only copy and exit 0)
Not seen red yet, needs a mutation in the copy (BASE-51, never in the tree): the rows of the_later_of_two_logins_of_one_account_stays with a time missing or equal pass on the old code; mutation `outlives` without `b > 0.0 &&` must turn row (2, 0) red. Build it in round3/red (sources of the tree copied in first), same target folder, never at the same time as another build there.

Open, in this order:
1. red.log: all ten tests failed for their own reason; green1.log: lib, accounts, accounts_swap all pass (a compile slip is possible, nothing was compiled yet)
2. the mutation above
3. optional evidence: qa-artifacts/T1/round3/race_tidy.py is written, not run yet: `python3 race_tidy.py tools/target/debug/ai-dev-team-tool 500 extra`, then `... plain` for contrast, once green1.log shows the tool built (races `adopt work` against `remove copy extra` and against plain `remove copy` in temporary homes with fake tokens, counts rounds where the former shared login is in no file; its homes are made and removed under round3/homes/)
4. cargo check --target x86_64-pc-windows-gnu and --target aarch64-apple-darwin (through run-heavy.sh, one command per call)
5. rustfmt --edition 2021 --check on the four Rust files; bash -n scripts/ai-dev-team
6. exactly one whole-suite run on the final code: run-heavy.sh cargo test --manifest-path tools/Cargo.toml --no-fail-fast; right then sha256sum of the six files into qa-artifacts/T1/round3/final.sums
7. cargo run --quiet --manifest-path tools/Cargo.toml --bin check-plugin outside run-heavy.sh (only bin/SOURCE_HASH may fail); claude plugin validate . ; claude --plugin-dir . plugin details ai-dev-team
8. cmp of every file a mutation touched against its copy; remove only round3/target-developer/
9. notes: `## Rule compliance` rows current (AC-5 names the D19 gap with the counts of D23; BASE-21 stays fail, D12), `## Failure cases`, `## Self-review`; rule-checks.sh notes-table until ok; correct the line of the round 2 table that says "a rename fails on an existing one (Windows)"

Rulings a successor needs:
- What decides where one login of an account meets another (the class of F2):
  | Place | Decides |
  |---|---|
  | `park` into a twin folder | the later login stays (`outlives`); a time missing or equal: the shared login is written over the twin's, as before |
  | `place`, first run of a renewal (AC-12) and `renew_folder` (`settle`, D17) | the sign-in the user has just made; `known` refuses when the kept folder was signed in meanwhile. Not changed |
  | `place`, resumed | the later one (`expires`, round 2). Not changed |
  | `place`, the look at the parked copy (`parked()`) | `repeats`: a shared login renewed after its copy was made is not written over; the change is undone and run again |
  | `undo` | the later copy stays (`renewed`, round 2) and `repeats` |
  | `absorb`, `clean`/`discard`, `emptied`, `tidy` (`doubles`, `shared_twins`), `hold` | `repeats`: a folder whose login outlives the kept one is not deleted, not offered and not hidden in `list` |
  | `remove <id>` | the user's direct order, no look |
- Unknown or equal time: `outlives` is false both ways, so `repeats` answers as before the round (the other login of the same account stands for it) and `park` writes the shared login over the twin's. The account keeps a login in every case, and it is the shared one, which plain claude runs on at that moment (D2). What goes is the twin's own login of the same account, as before the round; keeping both would need a second folder per account, which D1 and D19 rule out. A missing time must never count as 0: that would make the login that names none the older one and drop it for any login that names a time (row (2, 0) and (0, 2) of the test)
- Known effect: a twin folder whose login is the later one is listed as an account of its own, `tidy` offers nothing for it and `default` does not offer it (same account as the shared login). It flips when the shared login is renewed later. No login is lost in either state; a way to tidy it (move the later login into the kept folder first) is the wider design D19 refuses
- Compatibility: a newer launcher on an older tool gets usage and exit 64 for `remove <id> extra`: nothing is removed, `tidy` exits 1 (tested with a wrapping tool). An older launcher on a newer tool calls `remove <id>`, the direct order: it works as before the round, so the window of F1 stays open for that pair only; the tool cannot tell that call from the user's own `ai-dev-team remove`
- The gap that stays in `remove_extra`: between the second look of `emptied` and the deletion of the folder, for a writer that takes no swap lock (Claude Code signing in inside that folder). Same gap as in every use of `emptied` (round 2 notes, D19, D23); not measured
- Not done on purpose: no block or question for a live session on the twin folder in `park` (the reviewer mentions it in F2's scenario, the fix asked for is the order of the two logins)

### Hand-over (round 3, 04:12, context limit)
unverified: tree not compiled since the fix was written (green1.log had reached "Compiling ai-dev-team-tool" at 04:12 and was still running as a background task of the leaving developer; read its end, or run the related set again)
- Done: all edits of the round (list above); rustfmt clean; bash -n ok; the red run ended (qa-artifacts/T1/round3/red.log, exit 101)
- Red, each for its own reason (old sources, new tests): 9 of 10
  - swap.rs: a_folder_whose_login_is_the_later_one_is_no_copy (tidy offers "copy"), the_later_of_two_logins_of_one_account_stays (copy 2, shared 1: the later login is in no file), a_kill_never_costs_the_later_login (after the rerun), a_copy_renewed_after_a_kill_is_not_dropped (after 8: the renewed login is in no file), tidy_removes_only_what_still_is_a_copy and tidy_waits_for_a_change_of_the_default_account (the removal answers Ok), a_login_made_while_tidy_removes_its_folder_is_kept (no look at all: seen 0)
  - accounts_swap.rs: a_change_of_default_keeps_the_later_login_of_the_former_account (line 170: "copy" lost the later login), tidy_looks_again_before_it_removes (panicked at line 143; which assertion that is was not looked up: check it is the exit code 64 against 1, not the setup)
- Red for the WRONG reason, to repeat: accounts.rs::launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question failed because the copy has no bin/run (the launcher always starts <root>/bin/run, which reads AI_DEV_TEAM_TOOL). Fix: copy bin/run to qa-artifacts/T1/round3/red/bin/run, then run only that test in the copy (same command as red.log's, filter launcher_tidy_keeps); expected: exit 0 of `tidy`, "removed copy", and the token of sue in no file
- Failing: nothing known; left: everything under "Open, in this order" above, from item 1 (green1.log) on, plus the repeat of the launcher red proof
- Next step: read the end of round3/green1.log; a compile slip is most likely in the new tests of swap.rs (after a_copy_renewed_after_a_kill_is_not_dropped) or in `remove_extra` (mod.rs)
- Nothing of mine is left running except that one queued cargo test (green1.log); no mutation is in the tree; round3/red/ is a scratch copy and round3/target-developer/ its build folder

### Continued by a successor (round 3, from 04:13)
- 04:13 skills called: ai-dev-team:implementation, ai-dev-team:code-review-checklist. Read: the brief, brief-round3.md, this section, the round's diff of the six files against round3-before/, `park`, `save_credential` and the `remove` arms of `run`
- 04:14 green1.log ended at 04:13:34, exit 0, on the six files as they are now (sums compared): lib 70 passed, accounts 71 passed, accounts_swap 3 passed. The tree compiles: the `unverified` lines above are settled
- 04:14 queued as background tasks through run-heavy.sh: redmut.sh (the launcher red proof on the old sources, then the mutation of `outlives` on the tree's sources, both in the copy round3/red, built into round3/target-developer; log redmut.log), cargo check for x86_64-pc-windows-gnu (check-windows.log) and for aarch64-apple-darwin (check-darwin.log)
- 04:15 rustfmt --edition 2021 --check on the four Rust files: clean; bash -n scripts/ai-dev-team: ok
- 04:17 race run (race.log; the debug tool green1 built at 04:11, temporary homes with fake tokens, 500 rounds each): `remove copy extra` lost 0 (removed 3, refused 497, default changed 500); plain `remove copy`, what the launcher called before, lost 2 (rounds 274 and 476, removed 500). No home left under round3/homes/
- 04:20 redmut.log ended, both steps red for their own reason (output below). The launcher test needed bin/run in the copy (round3/red/bin/run, copied from the tree)
- 04:21 both target checks ended with exit 0. The Windows check prints one warning, not in a file of this task: unused variable `c`, src/bin/check_plugin/shell.rs:1272
- 04:21 the coordinator ended the round: the re-check of round 3 is CHANGES_REQUESTED (qa-artifacts/T1/rereview-round3.md: N1 blocker, N2 major, N3 minor), no code change any more. Not run on its order: the whole-suite run, check-plugin, `claude plugin validate .`, `claude --plugin-dir . plugin details ai-dev-team`, final.sums; `rule-checks.sh notes-table` was run on these notes only
- 04:21 round3/target-developer/ removed (only that folder); `sha256sum -c qa-artifacts/rereview/T1-round3.sums`: all six files OK, so the tree is what the reviewer read and what green1.log ran on. Nothing of this agent is left running; round3/red/ (a scratch copy that holds the mutation) and the empty round3/homes/ stay
- No code was changed by the successor: the six files are the predecessor's
- 04:24 `rule-checks.sh notes-table` with the 34 IDs of the brief: its only lines are the four fail rows (AC-5, AC-12, BASE-21, BASE-32), no missing or doubled ID. Reported BLOCKED T1: round 3 failed review

### Results of round 3 (the six files as in qa-artifacts/rereview/T1-round3.sums)
```output
green1.log   run-heavy.sh cargo test --manifest-path tools/Cargo.toml --no-fail-fast --lib --test accounts --test accounts_swap
  unittests src/lib.rs:        test result: ok. 70 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 57.53s
  tests/accounts.rs:           test result: ok. 71 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 37.60s
  tests/accounts_swap.rs:      test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.15s
  exit 0
redmut.log   step 1, sources of round3-before with the new tests: --test accounts launcher_tidy_keeps
  panicked at tests/accounts.rs:3166:5: missing ["copy was not removed"] in Out { code: 0, stdout: "... Remove these 2 account folders
  and their logins? [y/N] ai-dev-team: removed copy\nai-dev-team: removed account-9\n", stderr: "" }
  test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 70 filtered out
redmut.log   step 2, sources of the tree, swap.rs:148 `b > 0.0 && a > b` -> `a > b` (the only difference, by diff -r): --lib the_later_of_two_logins_of_one_account_stays
  panicked at src/accounts/swap.rs:2847:13: assertion `left == right` failed: copy 2, shared 0   left: []   right: ["copy"]
  test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 69 filtered out
check-windows.log  cargo check --target x86_64-pc-windows-gnu: Finished `dev` profile, exit 0 (1 warning, src/bin/check_plugin/shell.rs:1272)
check-darwin.log   cargo check --target aarch64-apple-darwin:  Finished `dev` profile, exit 0
race.log     extra, rounds 500: lost 0, removed 3, refused 497, default changed 500
             plain, rounds 500: lost 2, removed 500, refused 0, default changed 500
rustfmt --edition 2021 --check (four Rust files): clean      bash -n scripts/ai-dev-team: ok
```
Not run in round 3: the whole suite, check-plugin, `claude plugin validate .`, `claude --plugin-dir . plugin details ai-dev-team`; the .ps1 was never run.

## Next round
Written at the end of round 3 from the review text and the round's diff; no further code was opened for it, so every function named below is to be read first.
- N1 (blocker), a checked removal for the login the launchers drop:
  - Tool: a third form next to `remove <id>` and `remove <id> extra`, e.g. `remove <id> dropped`. Under the swap lock, after the refusal for an id an unfinished change names: the folder goes only when it holds no login and no API key, or when the shared folder still holds a login of the same Claude account (`same_login(id, "default")`); otherwise it stays, one line "<id> was not removed: <why>", exit 1. `extra` cannot be used: the fresh login runs out later, so since round 3 it is no extra
  - Build it on the parts of `remove_extra` (lock, `unfinished`, the two looks of `emptied`, then `remove`) as one helper with the rule passed in, not a second copy of the sequence
  - Launchers: `drop_folder` (bash, about line 142) and its twin in the .ps1 (about line 463) call the new form; the text that plain claude keeps the login it had is printed only on exit 0; on exit 1 the launcher names the folder that still holds the login and ends non-zero. The Ctrl+C path (`stopped`) goes through the same call
  - To decide before coding (the review names it): a sign-in to another account that is stopped before `settle` would keep its folder. Also not known: whether a new sign-in makes the earlier login of the same account invalid; if it does, dropping the fresh one on "no" leaves plain claude with a dead login, and keeping the folder would be the safer answer
  - Tests, red first: launcher `login` at its question, a wrapping tool that runs `adopt work` right before the first `remove` (as in launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question), then "n", and the same with a signal: the login stays in the fresh folder, exit 1, no false message; unit tests with a kill at every step and with a login made by hand at every step; a newer launcher on an older tool (usage, exit 64: nothing removed, and the launcher must not say it was dropped)
  - An older launcher on a newer tool still calls plain `remove <id>`: the window stays for that pair, as with `tidy`. Closing it would change what the user's own `ai-dev-team remove` does, which is the user's decision
- N2 (major), the later twin shows up twice and cannot be merged:
  - As the review proposes: `offers` also lists a folder of the shared account whose login outlives the shared one; `ranked_others` groups by `same_login(other, "default")` instead of `shared_twins`, so `list` and the start menu show one entry per Claude account; the row in `list` names `ai-dev-team default` for this state
  - hooks/accounts.tsx (its hidden folder and its hint to run `tidy`) is outside T1's files: the leader has to widen the task or split it
  - Tests: `two_logins(2, 1)`: one row in `start-offer`, "copy" in `default-offers`, `adopt copy` leaves t-copy in the shared folder only; a kill of that `adopt copy` at every step never leaves the later login in no file; the rows with an equal or missing time stay as they are
  - Watch: `repeats` is not symmetric since round 3, so every caller that hides, offers or deletes on its word (`absorb`, `discard`, `emptied`, `doubles`, `shared_twins`, `hold`) has to be checked with the later login on either side
- N3 (minor), no look before a never-signed-in folder goes: in `remove_extra`, for `None`, `go_on(lock)` and one more look for the credential file and the API key right before `remove`; test with the `by_hand` and `after(steps, ...)` helpers used by a_login_made_while_tidy_removes_its_folder_is_kept, on "account-9"
  - The review measured the gap between the last look and the deletion in milliseconds on a debug build (figures in rereview-round3.md, N3), not microseconds as D19 says. If that is not accepted any more, the narrow way is inside `remove`: rename the folder aside first, look into it, delete only when it holds no login, else rename it back. D19 refused hidden folders, so this needs a decision
- Small: `stays=0` before the loop of `tidy` in scripts/ai-dev-team (Self-review, round 3, item 2); the old tool's usage text printed once per folder could be silenced there too
- What to watch out for:
  - Context: swap.rs has about 3000 lines; three developers ran out by reading it whole. Read the diff against round3-before/ and the functions named above
  - Red runs: a copy of the crate with `--target-dir` of its own (this cargo gives every copy one build folder otherwise); a copy needs bin/run for launcher tests; the mutation never in the tree. redmut.sh in qa-artifacts/T1/round3/ is a pattern for one queued run with two steps
  - A wait of 5 to 20 minutes per queued run; queue the target checks beside the red run
  - Owed from round 3, to run on the next final code: the whole suite once (--no-fail-fast), check-plugin, both plugin commands, sha256 sums of the files right then
  - Never run the .ps1; never read or touch a real login; never print the environment (D12)

- 04:13 green1.log ended after the hand-over; its summary lines, read once, not analysed:
```output
test result: ok. 70 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 57.53s
test result: ok. 71 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 37.60s
test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.15s
exit 0
```
