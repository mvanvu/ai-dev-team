# T4 A team folder with the later login of the shared account: one menu entry, offered by default

- Work copy: `.ai-dev-team/workspace/qa-artifacts/T4/tree/`; originals in `qa-artifacts/T4/before/`
- Files changed: `tools/src/accounts/mod.rs`, `tools/src/accounts/swap.rs`, `hooks/accounts.tsx`, `tools/tests/accounts.rs`, `tools/tests/accounts_swap.rs`

## What changed
- `swap.rs` `holds_later`: both credential files name one Claude account and the folder's login is the later one (`outlives`).
- `swap.rs` `merges`: `holds_later`, the folder is no link, and no API key would be lost (two different keys: only one could stay).
- `swap.rs` `offers`: such a folder is offered by `ai-dev-team default`; the existing `adopt` does the move.
- `swap.rs` `can_adopt`, `place`: until now the shared account could only be picked through `login`, with a folder made
  seconds before, and two checks relied on that. Now that an older folder can be picked, (1) a session whose account cannot
  be told refuses the change (AC-6) and (2) a shared login renewed past the picked one while the menu was open stays, checked
  under the locks right before the write. A sign-in of `login` (`account-<n>`, the name `settle` also goes by) keeps both
  old answers (AC-12).
- `mod.rs` `shared_group`: the shared login, its copies and the later ones. `ranked_others` and `start_offer` use it, so the
  account is one entry. The later login stands for it: the menu row and the automatic switch start that folder.
- `mod.rs` `show`: the folder keeps its own row, since a hidden row would hide a login, and the row names `ai-dev-team default`.
- `accounts.tsx`: the line about repeated accounts names `ai-dev-team default` beside `tidy`. The module cannot tell the
  states apart: the time is in the credential file, which it must not read.

## Who uses the changed functions
| Function | User | Result |
|---|---|---|
| `shared_twins` | `rename`, `show`, `doubles`, `list` | unchanged: a later login is no copy, so it keeps its row, its label and its folder |
| `shared_twins` | `ranked_others`, `start_offer` | now `shared_group` |
| `repeats` | `adopt` (`place`, `undo`, `clean`), `absorb`, `tidy` | unchanged; after the move the folder repeats the shared login, so `clean` removes it |
| `offers` | `default-offers`, called by both launchers with the same argument | one more row, same format |
| `ranked_others` | `pick`, `start_offer` | one entry per account, the later login first; when it was left within the hour or is spent, the shared login as before |

## Prove first
The new tests on the old sources (`qa-artifacts/T4/red/`): see Commands.

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| the later of two logins | `swap.rs` | reused `outlives`, `one_login` |
| the move | `swap.rs` | reused `adopt` with its renewal path; no new move code |
| the fresh sign-in folder | `mod.rs` `settle` | same `account-` test |
| test worlds | `swap.rs`, `accounts_swap.rs`, `accounts.rs` | reused `two_logins`, `killed_after`, `after`, `with_copy`, `Logins`, `Session` |

## Commands
Red on the old sources (`qa-artifacts/T4/red.log`, exit 101), every new or extended test:
```output
a_later_login_of_the_shared_account_is_offered_once ... FAILED   left: ["default", "copy"]  right: ["copy"]
a_linked_folder_with_the_later_login_is_not_merged ... FAILED   left: ["default", "copy"]  right: ["copy"]
a_kill_while_the_later_login_moves_to_the_shared_folder_loses_none ... FAILED   left: ["work"]  right: ["copy", "work"]
a_shared_login_renewed_after_the_menu_is_not_replaced_by_an_older_one ... FAILED   adopt("copy") did not refuse
a_session_whose_account_is_unknown_counts_as_in_use ... FAILED   default-check copy answered "move"
the_later_login_of_the_shared_account_becomes_the_shared_login ... FAILED   left: ["default", "copy"]  right: ["copy"]
```
F1 red on the source before fix round 1 (`qa-artifacts/T4/red1-2.log`):
```output
a_kill_while_the_later_login_moves_to_the_shared_folder_loses_none ... FAILED   left: ["work", "work"]  right: ["default", "default"]
the_later_login_of_the_shared_account_becomes_the_shared_login ... FAILED   [".last"] left: "work"  right: "default"
```

Green on the merged tree (`qa-artifacts/release/A.log`, run by the leader, own target dir):
```output
--lib            79 passed; 1 failed
--test accounts  76 passed; 0 failed
--test accounts_swap  5 passed; 0 failed
```
The one failure, `a_kill_while_a_change_is_finished_or_undone_loses_no_login`, saw process 242534: the fake session the red run
of this task had started at that moment (`red.log:80`). The account tests look at every Claude process of the machine, so two
runs at once disturb each other. The leader repeated that part alone (`release/A2.log`): 80, 76 and 5 passed, 0 failed.

Windows check of the new sources (`qa-artifacts/T4/windows.log`), before the merge: `Finished`, exit 0; one warning, in `check-plugin`, not in a file of this task.

Not valid: `green.log` and `red1.log`. The copies share a target dir and kept their file times, so cargo ran the binary of the
old sources again. Nothing here rests on them.

## Failure cases
- double entry in the start menu, missing entry in `default`: test tools/src/accounts/swap.rs::a_later_login_of_the_shared_account_is_offered_once
- the whole way through the tool: test tools/tests/accounts_swap.rs::the_later_login_of_the_shared_account_becomes_the_shared_login
- an older login replacing a later one (the shared one renewed after the menu, and at every step of the change): test tools/src/accounts/swap.rs::a_shared_login_renewed_after_the_menu_is_not_replaced_by_an_older_one
- a missing or equal expiry: test tools/src/accounts/swap.rs::a_later_login_of_the_shared_account_is_offered_once (six pairs of times)
- a stop in the middle of the merge: test tools/src/accounts/swap.rs::a_kill_while_the_later_login_moves_to_the_shared_folder_loses_none (every step, then recover and run again)
- a folder in use by a live session, or by one whose account cannot be told: test tools/tests/accounts.rs::a_session_whose_account_is_unknown_counts_as_in_use
- a linked folder: test tools/src/accounts/swap.rs::a_linked_folder_with_the_later_login_is_not_merged
- two different API keys: test tools/src/accounts/swap.rs::a_later_login_of_the_shared_account_is_offered_once
- a linked credential file: n-a: `login` refuses it, so `holds_later` is false and nothing changes for it
- client cases (background, offline, double tap): n-a: a command line tool; two runs at once are held apart by the swap lock

## Merge
- In the project tree, asked by the leader: `accounts.rs::launcher_tidy_takes_its_exit_code_from_no_variable_of_the_caller` (red proof of the old launcher: `qa-artifacts/T3/review/stays.log`) and one comment reworded in `accounts_swap.rs`; `rustfmt --check` clean, not compiled here, the final suite does.
- `qa-artifacts/T4/merge.patch` holds the changes of this task against `before/`; `patch -p1 --dry-run` applies on top of those two edits.

## Out of scope, not changed
- In `default` the new row can read the same as the "Default now" line when neither has a label (both show the e-mail). The
  launchers print it; a hint there needs a change in both.
- When the later folder is at 90% or more and the shared login has an old note, the start menu still offers the shared login,
  with the newest quota shown. Copies behave the same way today.
- A team folder still named `account-<n>` counts as a fresh sign-in, so the two added checks do not hold for it. `settle`
  gives such a name up when the e-mail is known.
- The README describes `default` in general and says nothing wrong; it has no line on this state.
- The text in `hooks/accounts.tsx` was not run: its test file is outside this task and still expects only the unchanged start
  of the line (read, `hooks/accounts.test.tsx:276`).

## Self-review
- Read the diff once more against AC-1, AC-4, AC-5, AC-6, AC-10, AC-12. The review found one major I had missed (F1: after the pick, `.default` and `.last` still named another account), fixed in round 1.
- Every place that relied on "a renewal comes from `login`" was looked up again after F1: `can_adopt`, `place`, `follow`. `write_sign_in` and `relabel` give the picked account's keys and name to the shared login on both ways.
- Open by decision D30, not fixed here: F2, F4 and F5 of `qa-artifacts/T4/review.md`.
- My own slip: the first green run tested the old binary. Found by the line numbers in its panics, reported, and replaced by the run on the merged tree.

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| AC-4 | pass | a_later_login_of_the_shared_account_is_offered_once: one row in the start menu, "copy" in `default`, five other pairs of times as before (A.log) |
| AC-5 | pass | a_kill_while_the_later_login_moves_to_the_shared_folder_loses_none, every step; a_shared_login_renewed_after_the_menu_is_not_replaced_by_an_older_one (A.log) |
| AC-10 | pass | no launcher changed; both print the rows of `default-offers` (scripts/ai-dev-team:318, scripts/ai-dev-team.ps1:352) |
| SEC-2 | pass | a_linked_folder_with_the_later_login_is_not_merged: not offered, `adopt` refuses, both logins stay (A.log) |
| BASE-1 | pass | qa-artifacts/T4/merge.patch touches the five files of the brief; two more edits in the test files were asked by the leader (Merge) |
| BASE-3 | pass | red.log: 6 of 6 red; F1: red1-2.log |
| BASE-4 | pass | trimmed output under Commands, logs named there |
| BASE-5 | pass | the test runs went through run-heavy.sh (run.log, red1-2.log) |
| BASE-6 | pass | review round 1 approved after F3; mod.rs `ranked_others` comment is 3 lines |
| BASE-9 | pass | `can_adopt` checks the id against `ids()`; tests use fake tokens in temporary homes |
| BASE-11 | pass | no git command that changes a tree or an index was run |
| BASE-14 | pass | background tasks btm68adv1, b5yddlicy and the red proof of F1; no wait loop |
| BASE-15 | pass | only b5yddlicy was stopped, with TaskStop, as the leader asked |
| BASE-18 | pass | no agent started |
| BASE-21 | pass | logs hold only the made-up tokens of the tests |
| BASE-32 | pass | D28: no new move code, `adopt` does the move; D19: the shared login is looked at again under the locks (swap.rs `place`); D5: links refused |
| BASE-38 | pass | `rustfmt --check` on the four .rs files: exit 0 |
| BASE-51 | pass | experiments only in the copies red/ and red1/; originals in before/ and round1/; `cmp` of the merged sources with the copy was clean |
| BASE-54 | pass | everything under qa-artifacts/T4/; target-developer/ removed at the end |
| COST-8 | pass | edits in one pass per file with the Edit tool, reads batched |
| COST-16 | pass | runs write to logs; only summary and failing lines were read |
| COST-26 | pass | --lib, accounts, accounts_swap; the whole suite is the leader's |
