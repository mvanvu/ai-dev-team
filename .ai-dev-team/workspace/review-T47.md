# Review T47

## Round 0 — whole diff c70b1bd..task/t47 (acc0a96), code and security

CHANGES_REQUESTED: 1 major, 4 minor. Probes: `qa-artifacts/T47/review/` (`nudge.py`, `light.py`, `holds.py`, `modes.py`, `notes.py`, `sess.py`, `boards.sh`, `replay.py`).

[major] tools/team_tool/snippets/start.py:247 — F1: light-start hides every hold for the user, and cannot tell whether there is one
Scenario: board with `- 10:00 resume: hand-off on <this host>` and after it `- 10:05 Needs your decision: delete the old table?` and `- waiting on user: which colour`. The output says `next step: the one the resume note names` and prints neither line, nor that they exist. The last line, "not shown: the board's other notes (holds for the user, decisions)", is the same on a board with no hold, so it tells nothing. hand-off.md §2 item 1 (task/t41) says "Make no other call for these", so the question is never repeated to the user; `board-open`, the step this call replaces, printed it. Of 48 committed boards with a hand-off note in three projects, all 48 held at least one hold line outside the rows and the note that light-start leaves out (some may be settled, or reworded in the note). A hold newer than the note also never switches the next step to Phase 0, as only TIMED blocks count (read_board, line 197).
Fix: print the hold notes as a part of their own (the blocks `HOLD` or the pinned head matches, `phase0:` aside, each shortened to ~200 characters, the newest first, within a share), with their board lines; name `board-open` only when something was left out. Tests: a hold before the note, one after it, none.

[minor] tools/team_tool/guard/rules.py (`READS`) — F2: calls that act are refused as reading
Scenario: refused in the probe: `git merge --no-edit task/t1 | tail -3`, `npm test 2>&1 | tail -5`, `git commit -m "$(cat <<'E' …)"`, `end-clean --fix /r | tail -20`, `kill $(cat /r/pid)`, `git fetch && git status --short`, even `light-start /r | head`. In the replay at least 2 of the 55 refused calls were actions (a worktree branch switch, a `git merge --no-ff`). It costs one retry, but it spends the only nudge on a call that reads little, with a text that says to brief instead.
Not caught: `for f in a b; do cat $f; done`, `X=1 cat a`, `git --no-pager log`, `cat a | tee x`. The next plain read catches these, so they need no work.
Fix: count a command only when every segment reads: the first program of each `;`, `&&` and newline segment is a reader, `echo`, `cd`, `export` or an assignment; a reader behind a pipe or inside `$(…)` does not count. Denied and allowed cases for both.

[minor] tools/team_tool/guard/rules.py (`PLANS_NEXT`) — F3: an ordinary note reads as planning and ends the nudge for the session
Scenario: `Run: verify T1, write the brief, then update the board`, `T1 finished Phase 3 plan gate; next: verify T1`, `redo the board row of T1`, `finish the verifier plan review of T1` all pass, and the marker is already made, so nothing is asked later. None of the 7 different resume notes in this repository's history matches, so it is rare.
Fix: drop `board` from the last group, and read `phase [1-3]` only on the `Run:` line when no word of completion stands before it.

[minor] tools/team_tool/guard/rules.py (`message_turn`, `keeps`) — F4: R2 is fixed for its own wording only
Scenario: a plan's reviewer told "Read the drafts of T1 and review them against the plan" or "The qc's drafts of T1 are ready: read them" gets mode '' and counts as verifying T1, so a missing verifier is not asked for. The sentence of R2 itself is right now, and a message that opens with Verify or Re-check still starts verifying.
Fix: only `verify`, `re-check` or `recheck` in the message ends the earlier mode, or a message that opens with `Review T<id>`; `review` and `qc` in mid-sentence do not.

[minor] tools/team_tool/snippets/start.py:64 — F5: a slow `git fetch` is ended with SIGKILL
Scenario: a fetch past 20 s that is just writing refs cannot remove its `*.lock` files, and later fetches and pulls stop at "Unable to create … .lock: File exists". By reading, not reproduced.
Fix: SIGTERM to the group first, SIGKILL after about 2 s.

For the leader, at the merge: `.claude/CLAUDE.md` (guard list) and the description in `hooks/hooks.json` do not name the nudge yet; the developer's sentence in `04_dev_T47.md` fits.

Checked, no finding:
- Nudge: refused once with 8 calls side by side, with a lost marker and after a resume (the text in the transcript counts); no marker folder means no refusal. Errors let the call through (`checked`). Agents, hotfix, team off, no run and no open row pass. Own rerun of the replay: 184 leaders, 55 refused, 0 twice, slowest call 0.024 s; reading this board takes 0.005 s. 166 of the 184 sessions typed only go-on words before the first spawn, and `/clear` leaves no word in the new transcript.
- light-start: 11,936 bytes at most in my probes; a note of 5,982 characters is whole beside 39 long rows and 39 long rules. Worktree, subfolder, no git, no upstream, failed fetch and LC_ALL=C are right; a wrong call ends with 64. Board and git text is only printed, never run; paths are quoted in the export line; commands are argument lists. Apart from F1 the output matches hand-off.md §2 and the steps of phase0-identity.md.
- R1 fixed (plain, fenced, several export lines). `board-open` prints the same bytes before and after on 22 boards of this repository. test_guard3_speed.py only gained two tests.

Tests run: test_guard3_start 12, test_scripts_start 10, test_guard3_speed 32, test_scripts_board 16, all OK. Not run by me: check_plugin, `claude plugin validate`, the other 15 files of related.sh (from the notes). One step dropped: a submodule probe needed a commit, which the guard refused (BASE-24); `main_root` takes the same path as team-paths.md §2 there.

## Files read
| File | State |
|---|---|
| skills/project-profiling/references/rule-checks.sh | read (the diff) |
| tools/team_tool/guard/compact.py | read |
| tools/team_tool/guard/rules.py | read (the diff and its callers) |
| tools/team_tool/guard/session.py | read (the diff and the functions it uses) |
| tools/team_tool/snippets/__init__.py | read (the diff) |
| tools/team_tool/snippets/board.py | read (the diff and the functions start.py uses) |
| tools/team_tool/snippets/start.py | read |
| tools/tests/test_guard3_speed.py | read (the diff) |
| tools/tests/test_guard3_start.py | read |
| tools/tests/test_scripts_start.py | read |

## Rule check T47
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | 10 files, all in the row's folders; the board.py change is what start.py reuses |
| BASE-2 | pass | parts, bound and exit codes as agreed in brief-T41.md; holds were not in its list, see F1 |
| BASE-6 | pass | `rule-checks.sh comments` ok; added comments read |
| BASE-7 | n-o | commits are the leader's |
| BASE-8 | pass | no dependency added |
| BASE-9 | pass | `shlex.quote`, argument lists, no git error text printed |
| BASE-10 | n-o | merged rule |
| BASE-12 | n-o | no other repository touched |
| BASE-16 | pass | board, session and shell helpers reused; `caps` had no script before |
| BASE-20 | n-o | nothing removed |
| BASE-21 | pass | output holds no secret; the fetch error is dropped |
| BASE-22 | pass | `light-start` / `light_start` beside `board-open` / `board_open` |
| BASE-23 | pass | worktree, subfolder, no git, LC_ALL=C: `light.py` and the tests |
| BASE-25 | pass | guard line in the notes, exit 0 |
| BASE-26, BASE-27, BASE-28, BASE-30 | n-o | no data, container or outside system |
| BASE-32 | pass | D44: no machine hold added. Waiting is judged by a row's own line, modes by agent state. D35: the deny shows the call's own text. D37: no comment fixtures |
| BASE-33, BASE-35, BASE-36, BASE-37, BASE-38, BASE-39, BASE-42, BASE-44, BASE-45, BASE-48, BASE-53, BASE-55 | n-o | no screen, environment, runner or stored data in the diff |
| BASE-46 | pass | replay rerun on acc0a96 gives the numbers of the notes |
| BASE-47 | pass | both readers of a brief and the message reader use `opening` |
| BASE-52 | pass | notes in English, no words of the user |
| BASE-56 | pass | no option or setting added |
| COST-16 | pass | deny text names the rule, the match and the fix; once per session; the 40k room stands beside the ~30k target of §2 |
| COST-31 | fail | "refuses ordinary calls" is listed, its tests leave out piped and `$(…)` actions (F2, minor) |

## Round 1 — diff acc0a96..5ffe628

APPROVED: F1 to F5 fixed, no blocker or major. Three minor leftovers, none holds approval. Probes: `qa-artifacts/T47/review/r1/` (`reads.py`, `words.py`, `room.py`), and `light.py`, `replay.py`, `boards.sh` of round 0 run again.

| Finding | State | Evidence |
|---|---|---|
| F1 holds | fixed | snippets/start.py:250, :280; board.py `holds_of`. Holds before and after the note are printed with their board line; the last line says how many, or that there is none. On 102 real boards the 72 with open holds show all of them |
| F2 acting calls | fixed | guard/shell.py `reads_only`. All calls named in F2 pass now; 43 acting commands tried, 5 odd ones left (L1) |
| F3 planning notes | fixed | guard/rules.py:560. The four notes named in F3 are nudged now; the other side is L2 |
| F4 mode words | fixed | guard/rules.py:2020, :2211. Both sentences keep the plan mode; the other side is L3 |
| F5 SIGKILL | fixed | snippets/start.py `end`: SIGTERM to the group, SIGKILL after 2 s; the test holds a real fetch inside its ref locks |

- leftover L1 [minor] guard/shell.py:749 — `awk '{print > "f"}'`, `awk '{print | "sh"}'`, `sed -n 'w f'`, `sort -o f f` and `git diff --output=f` still count as reading. Cost: one needless refusal of a rare call. Fix: None for these options and for `>` or `|` inside an awk program that prints.
- leftover L2 [minor] guard/rules.py:560 — real planning on the `Run:` line is missed: "finish planning", "T1 done. Plan T3 next", "continue the technical design of the export", "update the spec with the user's answer", "research three stacks", "profile the repo first". The first was read as planning in round 0. Such a leader is refused once, unless it has opened a planning skill or file before 40k; the deny text tells it to go on. Fix: `finish|continue planning`, `plan T<id>`, `technical design`, `research`, `profile` as the first words.
- leftover L3 [minor] guard/rules.py:2020 — a plan's reviewer told "T1 is DONE - verify it" (either dash), "Re-verify T1", "Start verifying T1" or "Verify T1: drafts are in place" stays in plan mode, so the guard asks once for a verifier that is already at work. Round 0 read these right, "Start verifying T1" aside. "Verify T1", the wording SKILL.md gives, is right alone and with text after a full stop. Fix: a dash as a part's start, `re-?verify` and `verifying`, and no object look-up past a colon.

**New `reads_only`, the other direction**: `diff`, `tac`, `strings`, `case`, a pipe into python and `cat a; exit 0` count as acting, so they pass; the next plain read is refused instead. Accepted: 47 of the 184 replayed sessions are refused once, none twice, slowest call 0.032 s. Inputs of 140 to 1,020 KB take at most 0.11 s, and one it cannot read goes through.

**Room taken from the rows**: on 24 of the 102 boards the holds take 12 or fewer row lines. All 24 have 77 or more row lines and were cut before the holds too; at least 21 rows stay, and the output names how many are missing and where. No board whose rows all fitted loses one. The `resume:` note is the same on all 102; the largest output is 11,956 bytes.

**A hold newer than the `resume:` note without a full Phase 0**: accepted. hand-off.md §2 (task/t41) asks for the full Phase 0 when newer timeline notes follow, because the note may then be out of date. Any other timed note still triggers it, and work done after the hand-off leaves such notes. A hold alone changes what the user is asked, and light-start now shows it first under its own heading, which a full Phase 0 would not add to. None of the 48 boards of round 0 had this case. No change of text needed.

Tests run on 5ffe628: test_guard3_start 15, test_scripts_start 16, test_guard3_speed 33, test_scripts_board 16, all OK. `board-open` prints the same bytes as c70b1bd on 22 boards. Not run by me: check_plugin, `claude plugin validate`, the other related test files (from the notes). A probe call of mine was refused for a `&` (BASE-14); the probes ran one per call instead.

Still for the leader at the merge: the nudge in `.claude/CLAUDE.md` and in the description of `hooks/hooks.json`.

### Files read
All 8 files of the round, each its whole diff: rule-checks.sh, guard/rules.py, guard/shell.py, snippets/board.py, snippets/start.py, test_guard3_speed.py, test_guard3_start.py, test_scripts_start.py. Also `04_dev_T47.md` and hand-off.md §2 on task/t41.

### Rule check T47, round 1
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | every change belongs to one of F1 to F5 |
| BASE-2 | pass | bound kept, exit codes unchanged, one part added |
| BASE-6 | pass | `rule-checks.sh comments` ok; added comments read |
| BASE-9 | pass | board text and commands are only read and printed, never run |
| BASE-16 | pass | `newest_notes` shared with board-open; `reads_only` builds on the parser of shell.py |
| BASE-32 | pass | wording is judged by sentence, modes by agent state, no machine hold; D35 and D37 untouched |
| BASE-46 | pass | tests, replay and board probes rerun on 5ffe628 |
| BASE-47 | pass | `read_board` gives named fields; its two readers, start.py and rules.py, are changed with it |
| BASE-56 | pass | no option or setting added |
| COST-16 | pass | one refusal at most; the deny text is unchanged |
| COST-31 | pass | piped and `$(…)` actions are tested now: test_a_call_that_acts_is_no_reading |

APPROVED T47
