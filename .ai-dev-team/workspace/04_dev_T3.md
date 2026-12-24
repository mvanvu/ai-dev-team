# T3 Checked removal of the dropped login of `login` (N1), last look before a never-signed-in folder goes (N3)
- 04:26 started; findings, `remove_extra`, `doubles`, `emptied` and their callers, both launchers' `login` read
- 04:33 code and tests written; green run on the tree and red run on a copy queued

## What changed
- tools/src/accounts/mod.rs
  - `remove <id> dropped <where>` (`remove_dropped`): the folder goes only while the shared folder holds a login of the same Claude account (account and organization both known and equal), or when the folder holds no login. Else exit 1, "<id> was not removed: it may hold the only login of its Claude account". `<where>` is the launcher's word for the place of the shared login, as in `default-check`: a keychain is nothing the tool can see, and then the config must still name the same account
  - the line "the new login was dropped, plain claude keeps the login it had" is now printed by the tool, after the removal and only when the shared login was there. Both launchers pass it on, so it stands in one place
  - `remove_while`: the one checked removal (swap lock, unfinished change, no such folder, rule, `emptied_while`, `remove`); `remove_extra` and `remove_dropped` only give it their rule
  - `never_signed_in`: the test `doubles` had inline, now also asked again right before the removal (N3)
- tools/src/accounts/swap.rs: `emptied` runs on `emptied_while`, which takes the rule; its other callers are unchanged
- scripts/ai-dev-team, scripts/ai-dev-team.ps1: the one place that drops a login of `login` (`drop_folder`; the `finally` of the .ps1) calls the new form. It covers a "no", no terminal, a refused `default-check`, a failed sign-in, a signal and Ctrl+C. The claims in the `die`/`Fail` texts before it are gone. When the folder stays, both name it with `list` and `tidy` (`tidy` checks; the old text sent the user to `remove`, which deletes)
- scripts/ai-dev-team: `tidy` sets `stays=0` before its loop
- Tests: tools/tests/accounts.rs (4 new, helpers `changed_meanwhile` and `stop_at_the_question` shared with the two existing tests they came from), tools/tests/accounts_swap.rs (1 new), swap.rs (5 new)

## Choices to know
- A stopped or failed sign-in whose new login belongs to another account than plain claude's keeps its folder (D26)
- A folder whose config names an account but that has no credential file counts as holding a login: on macOS the keychain keeps it for that folder
- Same account is asked by account and organization only, not by e-mail (`same_login` falls back to it): one e-mail can have two organizations, and a deletion cannot be undone
- After a signal the launcher still ends by that signal (130, 143, 129 for a shell), not with exit 1: a stopped script must look stopped, and the existing test asks for it. The message is the same
- An unknown word or `remove <id> dropped` without `<where>` is the usage text, exit 64, nothing removed

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| checked removal | `remove_extra`, `emptied` | one helper `remove_while`, `emptied_while` |
| terminal, wrapping tool in tests | tests/accounts.rs | taken out of the two existing tests as helpers |

## Failure cases
- check-then-act without the lock: test swap.rs::a_dropped_login_waits_for_a_change_of_the_default_account, ::a_login_made_while_a_dropped_one_goes_is_kept
- a stop between two steps: test, the same two (kill at every step of the removal, and of a change before it)
- exit 0 or a success text when nothing was done: test accounts_swap.rs::a_dropped_login_goes_only_while_plain_claude_holds_its_account; launcher tests assert that the text is absent
- new launcher, older tool: test accounts.rs::launcher_login_with_a_tool_that_cannot_drop_deletes_nothing
- old launcher, new tool: n-a, it calls plain `remove <id>`, which stays the user's own order; the window of N1 stays for that pair until the launcher is updated
- a signal at the question: test accounts.rs::launcher_login_keeps_the_only_login_of_its_account_at_a_stop (INT, TERM, HUP); a second signal: ::launcher_login_stopped_at_the_question_leaves_nothing_behind
- the terminal is gone when the message is written: the launcher catches the tool's output, so the tool never writes to a dead terminal
- a login made in a never-signed-in folder after the list: test swap.rs::a_login_made_while_tidy_removes_a_never_signed_in_folder_is_kept


- SEC-2, a link as account folder: test swap.rs::removing_a_linked_folder_leaves_what_it_points_to

## Added on the way: a linked account folder (SEC-2)
`sys::remove_folder` lists what the path points to, so `remove <id>` of an account folder that is itself a link emptied its target and then failed. Older than this task, but on the path of every checked removal here. mod.rs `remove` now takes the link away and stops there. Red, the tree before this fix, a temporary home:
```output
ai-dev-team: Not a directory (os error 20)
remove linked: exit 1          (the link still there, target/file gone)
```

## Red proofs
Sources of before the task in a copy (T3/red, target T3/target-developer), new tests; red.log and red2.log:
```output
test launcher_login_keeps_the_only_login_of_its_account_at_a_no ... FAILED      left: []  right: ["account-1"]
test launcher_login_keeps_the_only_login_of_its_account_at_a_stop ... FAILED    left: []  right: ["account-1"]
ai-dev-team: the new login was dropped, plain claude keeps the one it had       (said although no file held it)
test launcher_login_that_ends_early_drops_only_a_login_that_is_held_elsewhere ... FAILED
test launcher_login_with_a_tool_that_cannot_drop_deletes_nothing ... FAILED
test launcher_login_stopped_at_the_question_leaves_nothing_behind ... FAILED    (new text only)
test launcher_login_tells_which_dropped_login_stays ... FAILED                  (new text only)
test a_login_made_while_tidy_removes_a_never_signed_in_folder_is_kept ... FAILED   seen > 0: no look at all
```
Three mutations in the copy (red.log, step 2): no second look in `emptied_while`; the shared login always counted as there; no check of the account the config names:
```output
test a_dropped_login_goes_only_while_the_shared_folder_holds_its_account ... FAILED
test a_login_made_while_a_dropped_one_goes_is_kept ... FAILED
test a_login_made_while_tidy_removes_a_never_signed_in_folder_is_kept ... FAILED
test a_login_made_while_tidy_removes_its_folder_is_kept ... FAILED
test a_sign_in_that_left_no_login_leaves_no_folder ... FAILED
test result: FAILED. 29 passed; 7 failed    (the other two: older tests of `emptied`)
```
Green by construction, no mutation of their own: swap.rs::a_dropped_login_waits_for_a_change_of_the_default_account and the tool test in accounts_swap.rs (neither form exists before the task).

## Results
Before the link fix (green2.log, windows.log):
```output
test result: ok. 75 passed; 0 failed      (lib)
test result: ok. 75 passed; 0 failed      (accounts)
test result: ok. 4 passed; 0 failed       (accounts_swap)
exit 0
cargo check x86_64-pc-windows-gnu: Finished, exit 0; one warning, not mine: src/bin/check_plugin/shell.rs:1272 unused `c`
```
Final code (green3.log, windows2.log; no source changed since 05:08:36):
```output
test result: ok. 76 passed; 0 failed      (lib)
test result: ok. 75 passed; 0 failed      (accounts)
test result: ok. 4 passed; 0 failed       (accounts_swap)
exit 0
```
bash -n scripts/ai-dev-team and rustfmt --check on the four Rust files: ok


## Self-review
Read with `ai-dev-team:code-review-checklist` against the diff to before/.
1. The tool said nothing about which removal failed when the folder was already gone (another terminal removed or moved it): it now says there is no such account folder, exit 1, and the launcher claims nothing. Tested
2. The first version let the tool write straight to the terminal; on a closed terminal its print would fail half way through the message. The launcher now catches the output first
3. `forget` failing after the folder is gone keeps its plain error, without "was not removed", which would be false
4. The gap that stays (D19, D27): a login written between the second look and the deletion, or a sign-in of plain claude to another account between the first look and the removal of the credential file. Neither goes through the swap lock
5. For the leader: a "y" at the question of `login`, after another terminal changed the default, makes the new account the default again (`adopt` parks the other one; no login is lost). Seen by reading, not part of N1, not changed
6. README.md says nothing about a folder that stays after a stopped `login`; not a file of this task
7. The .ps1 was not run. With an older tool it shows that tool's usage text before the line about it; the bash launcher hides the text. Only a tool built between two unreleased states answers so: any released one is refused at the start of `login`

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| AC-5 | pass | launcher_login_keeps_the_only_login_of_its_account_at_a_no and _at_a_stop; swap.rs a_login_made_while_a_dropped_one_goes_is_kept, a_dropped_login_waits_for_a_change_of_the_default_account (a kill at every step) |
| AC-10 | pass | scripts/ai-dev-team `drop_folder` and the `finally` of `login` in scripts/ai-dev-team.ps1: same call, same texts, same exits, by reading (the .ps1 is never run); one difference in Self-review 7 |
| AC-12 | pass | launcher_login_asks_before_it_renews_a_login_in_use, launcher_login_by_name_drops_only_the_new_login: "no" keeps the shared login, drops the new one, says so |
| SEC-1 | pass | accounts_swap.rs a_dropped_login_goes_only_while_plain_claude_holds_its_account checks the refusal for "secret-"; `launch` in tests/accounts.rs checks the output of every launcher run; the new form takes an id and a place, no token |
| SEC-2 | pass | swap.rs removing_a_linked_folder_leaves_what_it_points_to; a linked credential file: a_sign_in_that_left_no_login_leaves_no_folder |
| SEC-3 | n-a | no write of the global config was added or changed |
| BASE-1 | pass | only the six files of the brief differ from before/; the link fix in `remove` is for SEC-2 |
| BASE-3 | pass | `## Red proofs`: red.log, red2.log |
| BASE-4 | pass | output blocks above, copied from the logs in qa-artifacts/T3 |
| BASE-5 | pass | every cargo command went through run-heavy.sh, one per call: green1-3.log, red.log, red2.log, windows.log, windows2.log |
| BASE-6 | pass | comments added in mod.rs, swap.rs and scripts/ai-dev-team: at most 3 lines, a trap or a contract each |
| BASE-9 | pass | mod.rs `remove_while` takes only an id of `ids()`; "../x" and "default" refused in a_sign_in_that_left_no_login_leaves_no_folder |
| BASE-11 | pass | git was only read (status, diff); no tracked file moved or deleted; both launchers were set back once from the copies in before/ after a wrong edit of this task |
| BASE-14 | pass | runs were background tasks; no sleep, no polling |
| BASE-18 | pass | no agent spawned |
| BASE-21 | pass | logs searched for tokens: none; tests use fake ones |
| BASE-32 | pass | D26 (what stays, exit 1), D19 and D27 (no hidden folder), D22 (Windows console) kept |
| BASE-38 | pass | rustfmt ran on mod.rs, swap.rs, accounts.rs, accounts_swap.rs only |
| BASE-51 | pass | mutations only in the copy T3/red with its own target; copies of before the task in T3/before |
| BASE-54 | pass | scratch only in qa-artifacts/T3; T3/target-developer is this task's |
| COST-8 | pass | findings, code and tests read in 7 batched calls; edits per file together |
| COST-16 | pass | runs to logs, only summary lines read |
| COST-26 | pass | --lib, --test accounts, --test accounts_swap; not the whole suite |
| COST-31 | pass | `## Failure cases`, `## Self-review` |

n-a: BASE-15 (no process of its own had to be stopped)
