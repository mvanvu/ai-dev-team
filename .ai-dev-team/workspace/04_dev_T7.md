# T7 Guard, lower half: rt, session, shell, shlex_, notes, tabs

State at 06:37: the six files import, run and answer as the Rust tool on every event compared so far. The work goes on in
`04_dev_T8.md`: its `## Left` list and `## Commands` hold for both tasks. Of the list below, done: 1, 2, 3, the tabs.py line,
4 for the random sessions, tab scripts and a sample of the strings (`different 0`). Open: the full string set, 5, 7; 6 is covered by
compare.py, which compares every file of the temporary home and temp folder.
- Fixed at 06:30: `Heredoc` had no `[…]` access, so `heredoc_scripts` in rules.py failed and a denial was lost.
- Checked by `qa-artifacts/T8/patterns.py` (0 wrong answers): every row of the table below but SAID_BY_USER (added, not run).
State at 07:20: the review (`qa-artifacts/T7/review.md`, APPROVED) is worked in, finding by finding in the table of `04_dev_T8.md` `## Left, in order`.
State at 08:00: done; the runs on the final code stand in `04_dev_T8.md`.
State at 08:19: fix round 1 (review2.md: `_closing`, the mark in session.py) stands in `04_dev_T8.md` `## Fix round 1`.

- Files changed (new): tools/team_tool/guard/{rt,session,shell,shlex_,notes,tabs}.py
- Tests added: none yet
- Scratch: qa-artifacts/T7/fix1.pl (a one-off edit of shell.py, already applied; no further use)

## Progress
- 06:00 sources read: py, pyre, shlex, notes, tabs, shell, session, mod
- 06:09 rt.py written (T5 and T8 import it)
- 06:13 shell.py, shlex_.py, tabs.py, notes.py written; `py_compile` of shell.py and tabs.py ok
- after 06:13 one-line edit in tabs.py (`raw_tabs`: `m.group().rpartition("newContext(")`): the call that held it was
  refused by the context guard, so IT IS NOT APPLIED. The line still slices `m.group()[m.start(1) - m.start():]`, which
  gives the same result; simplify it
- then session.py written in full

## Left at 06:37, all done since (see 04_dev_T8.md)
1. `python3 -m py_compile` on the six files; import them with `-W error`; compile every `Re` of the modules once.
2. Compare the text constants of session.py (TEAM_NOTE_*, HANGUP_NOTE_*, HANDOFF_*, RESUME_AGENTS, DRAIN_REASON) with
   session.rs by script: they were copied by hand.
3. Check that rules.py and `__init__.py` (T8, both were there at 06:13) use names and argument orders these modules have;
   I did not get to read them. Points to look at: `sub(repl, text)` as in Python's `re`; `join_all(parts)` takes one
   list; `leading_run(data, honour_switch=True)`; `join_names(agents, limit=None)`; `users_words` imports `USER_ENTRY`
   from `rules` inside the function (circular otherwise); names that are gone (below).
4. The whole hook against the Rust binary with T8's comparer (qa-artifacts/T8/compare.py) once it exists.
5. Slow input: every item of the table below at 100 KB, timed.
6. State files byte for byte: team switch, hotfix, hang-up, launcher switch request.
7. The rows of `## Rule compliance`, `## Self-review`.

## Prove first: which patterns run away
Reasoned from the patterns and the Rust source, not measured yet. fancy-regex hands a pattern without look-around or
back-reference to a linear engine, so in Python these need a rewrite although Rust has no limit there.

| Rust pattern | Why Python would run on | Here |
|---|---|---|
| DATA / PLAIN / ANY / SUBST_HEREDOC | each opener without a last line reads to the end | class `Heredocs`: an index of the lines by content; also tries an unquoted word shortened, and `-EOF` for `<<-EOF`, as the backtracking pattern does |
| LOOKUP_ARGS, FOR_LIST | runs of newlines: each one is a start | `_empty_list` |
| PY_STRING | an unclosed literal with many `\'` | `_empty_py_strings` |
| RUNS_TEXT | `\S*/` and `\s*` over runs of pipes or newlines | rewritten pattern, equal for `search` only |
| NODE_EVAL, PY_INLINE | `node -node -node …` | class `InlineScript`, `search` only |
| SED_FANOUT | nested `[^\n]*` | `_sed_over_many` |
| PY_OPEN_WRITE | `open(` and blanks: four overlapping repeats (Rust gives Fail at its limit) | rewritten; group `path` may keep blanks, the caller strips |
| PY_METHOD_WRITE, PY_METHOD_OPEN | a long word (base64) is tried from every letter | one try per word; the receiver is group 1 or group 2 |
| GUARDED_VAR, ANY_VAR | `${` without `}` | `_sub_guarded`, `_sub_any` cut at the last `}` |
| END_CLEAN_CALL, PRUNE_CALL | many calls on one line | `_clean_up_call` |
| tabs SKIPPED | 2000 or 9000 units from each escaped quote | `_without_text`, `_Literal` |
| SAID_BY_USER | `(user,` repeated | text after the last `)` is neutralised; many `(user,` before one `)` stay quadratic with a very small constant: measure |
| the others | bounded or one start per run | as written |

`subst_end` / `dquote_end` are one loop with its own stack (`_closing`) and a budget; `quoted_args` / `substitutions` still
recurse, so ~300 nested `"$(…)"` levels end in RecursionError. The top level must catch `Exception`, not only `Fail`.
`command_word` over a growing prefix was quadratic: `_CommandWord` is fed piece by piece.

## Deviations from the Rust code
- Gone as names: LOOKUP_ARGS, FOR_LIST, PY_STRING, SED_FANOUT, SKIPPED (tabs), END_CLEAN_CALL, PRUNE_CALL, `first_group`,
  `py_strip` and the other plain-Python stand-ins. `find`, `rfind`, `contains` of session.rs are bytes methods.
- `\w` and `isalnum` follow Python: combining marks are no word characters, some other numerals are.
- `last_assistant_text` reads from the end and stops at the first hit, so a malformed older line no longer ends the call.
- JSON deeper than 128 levels is read (Rust refuses it). NaN, a lone surrogate and an overflowing number are refused as in Rust.
- `\u+123` in a language file is no escape here (Rust's number parser takes the sign).

## Defects found in the Rust code (D34)
- `substitutions` / `split_substitutions` / `quoted_args` can loop for ever and grow in memory when `subst_end` returns a
  place before its start, e.g. a `cat <<EOF` body holding `) $("`. Read from the source, not run. The Python raises `Fail`
  on the same jump made twice: the call passes, as after the hook's time limit.

## Proposal for the leader (T8's `run`)
A last guard for AC-4: end the process with exit 0 after ~8 s (`signal.setitimer` on POSIX; `re` checks signals while it matches).

## Failure cases
- a denied call that passes since an error was swallowed: covered by the comparison, different 0
- a slow pattern: slow.py, table in 04_dev_T8.md
- bytes that are no UTF-8 in a transcript: written for (`loads_bytes`, `read_text_ignore`, strict `read_text` in
  `_first_line_time`): sets `raw` and `values`

## Self-review
- Every finding of `qa-artifacts/T7/review.md` is in the code; finding 5 (very large transcripts) needs no change by decision of the leader.
- The six files did not change in the last pass; the runs of `04_dev_T8.md` ("Last checks on the final code") cover both tasks.
- Rewritten patterns were compared with the Rust text on random strings (`patterns.py`, 0 different), `shlex_.split` with `shlex` on 200,000 lines (0 different).
- Not tested: Windows and macOS, Python 3.9, a transcript over 80 MB.

## Skills called
ai-dev-team:implementation

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| AC-1 | pass | round 1: the crossing text is denied as by the compiled tool (`qa-artifacts/T8/round1/both-after.out`); crossfuzz.py 80,000 calls and compare.py different 0 |
| AC-2 | pass | qa-artifacts/T8/static.py: standard library only, all patterns compile, 0 problems; Python 3.9, Windows and macOS not run here |
| AC-4 | pass | qa-artifacts/T8/slow.out and the table in 04_dev_T8.md: every call ends within the 8 s timer; nested.py 3,000 levels 0.22 s |
| AC-5 | pass | qa-artifacts/T8/direct.py: failing folder listing, `input` of a wrong type: same answer as the compiled tool, exit 0, no stderr |
| SEC-1 | pass | no print or log in the six files; exceptions carry no value |
| BASE-1 | pass | `git status`: of this task only tools/team_tool/guard/ |
| BASE-2 | pass | round 1: same answers as the compiled tool, evidence as AC-1 |
| BASE-3 | pass | round 1: `test_a_quote_that_ends_past_its_part_hides_nothing` red in `round1/red.log`, green in `round1/green.log` |
| BASE-4 | pass | `### Runs` of 04_dev_T8.md, logs in qa-artifacts/T8/ |
| BASE-5 | pass | long runs through run-heavy.sh, nothing left running |
| BASE-6 | pass | round 1: the mark in session.py is gone (`grep -rn AC-T tools/team_tool/guard` empty); `rule-checks.sh comments`: no line of the files tagged history, long-block or names-next-line |
| BASE-9 | pass | session ids filtered before they enter a path; no shell call, no eval |
| BASE-11 | pass | no checkout, stash or restore |
| BASE-14 | pass | long runs as background tasks, no wait loop |
| BASE-15 | pass | only my own tasks stopped, with TaskStop |
| BASE-21 | pass | temporary homes only; no environment value in a log |
| BASE-51 | pass | old code only in a copy (`qa-artifacts/T8/round1/old`), project files never put back or mutated |
| COST-8 | pass | whole modules written in one go |
| COST-16 | pass | handed over at the context limit, notes complete |
| COST-26 | pass | only the guard tests ran |
