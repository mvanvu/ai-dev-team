# Verify POLISH-guard: diff 6960144..1eb325a

Tools: Bash, Read, Write, Skill, SubagentHandback. No screen in this task. Probes: `qa-artifacts/POLISH-guard/verify/` (`same.py`, `words.py`, `gate.py`, `hook.py`, `crash.py`), base tree from `git archive` beside them.

## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| start reader | `guard/drivers.py` | P1 | passed |
| environment listings | `guard/leaks.py` | P2 | passed |
| verdict gate | `rule-checks.sh` | P3 | passed |
| wordings and acting calls | `guard/rules.py`, `guard/shell.py` | P4 | passed |
| hook description | `hooks/hooks.json` | P5 | passed |
| watcher and its tests | `team-browser.sh`, `scripts_support.py` | P6 | passed |

## Findings
No finding holds approval. Five leftovers:

- leftover V1 [minor] tools/team_tool/guard/shell.py:718 — new slow case: `AWK_TEXT` is quadratic on escaped quotes that never close.
  Scenario: `awk '\"\"\"…' a.md` from a leader at the start nudge: 0.04 s at 3 KB, 0.38 s at 10 KB, 3.4 s at 30 KB, 17 s at 60 KB (hook limit 10 s). No normal awk program is that long.
  Fix: let the string end at the text's end too, `"[^"\\]*(?:\\.[^"\\]*)*(?:"|\Z)`, or skip the check above 4 KB.
- leftover V2 [minor] skills/project-profiling/references/rule-checks.sh:1453 — capitalised lines that name no open finding are now counted, so an approval is sent back once (exit 1, the text names the count).
  Scenario, old passes and new refuses: `Blocker: 0 | Major: 0`; a count row with more than one number (Critical, 0, - as three cells), also where a sentence quotes one; `Major: -`; `Major: no`; `- **High** priority criteria all pass`; `**High-risk path** src/a.ts:3 read`; `- Critical path src/a.ts:3 was driven`. The lower-case forms of the list and table lines were refused before as well.
  Fix: a count row may hold several cells of `0`, `none` or `-`; take `0` before `|` and a lone `-` or `no` as none; no label where a further word follows the severity before the file name or the closing bold.
- leftover V3 [minor] rule-checks.sh:1462 — still not read as open, as before the change: an id before the tag (`### F1 [major] …`, `- **F1** [Blocker] …`), `- [x] [major]`, `(major)`, `Severity: major`. The brief names only the bare tag, and the checklist's format opens with it; none of the 9 verdict and review files on this machine uses these forms.
  Fix: allow one short id (`f?[0-9]+[.:]?`) before a bracketed tag.
- leftover V4 [minor] tools/team_tool/guard/shell.py:719-721 — calls that act and still count as reading, refused at most once a session: `awk '{system ("x")}'` (blank before the bracket), `awk -f prog.awk`, `sed -n 'wf'` (no blank after `w`), `sed 's/a/b/e'`, `sort --out=f f; cat f`. `sed -i` passes, `writes_file` catches it. The other way, `sed 's/now x/w y/'` and `awk '{print ($1>2)}'` read but count as acting: the nudge comes at the next call.
  Fix: `system\s*\(`, `[wW][ \t]*\S` only after an address or `;`, `--o\w*`.
- leftover V5 [minor] tools/team_tool/guard/rules.py:557, :2025 — the dash now opens a part, so "Plan review first — verify T1 after the build" and "Later - verify T1" read as verifying; "Verify T1, its plan passed" and "Begin verifying T1" are missed. In planning notes "plan T1's review" and "profile the page speed of T1" count as planning, "finish the technical design" does not. Cost: one missed or needless reminder.

For the leader, `.claude/CLAUDE.md` → "Working on the plugin", guard paragraph: in the BASE-21 list "a process's or the whole environment" becomes "a process's or the whole environment, also through a filter meant to keep only its names (`compgen -e` lists them)". Nothing else there changed meaning: the start nudge is already described.

## Evidence
| Criterion | Result | Evidence |
|---|---|---|
| P1 | passed | `same.py`: 30,000 random texts (nested and unclosed brackets, comments, template strings, arrow bodies, runs of 70 to 210 characters, as JS and Python) and 20 large ones: old and new answers differ in 0. CPU s, old → new: many strings in nested calls 4.27 → 1.50, deep nesting 1.96 → 0.60, one array 2.73 → 0.74; the cheap cases stay under 0.6 (run beside each other, other probes on the machine). By reading: both caches depend only on the bracket, whose outer bracket is fixed. Test file with the 2 s limit green, 9 tests in 3.1 s; limit unchanged |
| P2 | passed | `words.py`: 44 ordinary calls pass (`env A=1 make`, `env -u X …`, `printenv HOME`, `set -e`, `grep env file`, quoted text, `compgen -e`, counts, `> /dev/null`); 21 filtered listings refused, also `perl`, `while read`, `tee`, `/proc/self/environ`, `bash -c`, `$(…)`. The deny text names `compgen -e` and why |
| P3 | passed | `gate.py`, 104 lines old against new: `### [major]`, `[Major]`, `**[Major]**`, `### **[major]**`, `1) [Major]`, `+ [major]`, `__Major__`, `[MAJOR]`, table cells in any case are open; `[fixed]` ones are not; the 9 real verdict and review files give the same count as before. Rest: V2, V3 |
| P4 | passed | every wording of L1, L2 and L3 in review-T47.md now reads right (`words.py`, `test_guard3_start.py`, `test_guard3_speed.py`). Rest: V1, V4, V5 |
| P5 | passed | the sentence stands after "is reminded once to hand off;" word for word; 40k is `compact.START_ROOM` |
| P6 | passed | `test_scripts_browser.py` green: watcher and its `sleep` gone after `stop`, bystander browsers stay, a hung browser is stopped. A browser killed 2.5 s into a watch (`crash.py`): the watcher ended after 3.2 s, removed its pid file and left another browser alive. By reading: the trap ends only `jobs -p` of its own shell; `stop` still takes the pid from this profile's file and checks that it is a watcher; the loop condition is unchanged |

Changed test files, once through `run-heavy.sh` at 1eb325a: test_mask 24, test_guard3_start 15, test_guard3_speed 33, test_scripts2_misc 11, test_scripts_browser 2, test_guard3_scripts 9, all OK.

BLOCKED-STEP: a separate shell probe of the watcher's trap was refused by the guard (BASE-14, `&`) and not sent again; P6 rests on the test, on `crash.py` and on reading.

## Files read
| File | Status |
|---|---|
| hooks/hooks.json | read (description) |
| skills/project-profiling/references/rule-checks.sh | read (verdict_gate) |
| skills/project-profiling/references/team-browser.sh | read (watcher, stop, watch) |
| tools/team_tool/guard/drivers.py | read |
| tools/team_tool/guard/leaks.py | read |
| tools/team_tool/guard/rules.py | read (diff and callers) |
| tools/team_tool/guard/shell.py | read (diff and callers) |
| tools/tests/scripts_support.py | read (diff) |
| tools/tests/test_guard3_speed.py | read (diff) |
| tools/tests/test_guard3_start.py | read (diff) |
| tools/tests/test_mask.py | read (diff) |
| tools/tests/test_scripts2_misc.py | read (diff) |
| tools/tests/test_scripts_browser.py | read |

## Rule check
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | each hunk belongs to P1 to P6; five files outside the row, named in the notes, are needed by P2, P3, P6 |
| BASE-2 | pass | exit codes and texts of verdict-gate unchanged |
| BASE-6 | pass | added comments read by eye: none tells history, restates code or passes 3 lines |
| BASE-7 | pass | fixtures and texts in English, no attribution |
| BASE-9 | pass | P2 only refuses more; `kill` takes only the shell's own jobs |
| BASE-16 | pass | `wait_until` and `NOT_ITS_PART` reused |
| BASE-20 | pass | `NAMES_ONLY` and `FIRST_FIELD` removed with their only user |
| BASE-21 | pass | made-up commands as test strings only |
| BASE-25 | pass | `check_plugin` output in the notes: ok, 58 files |
| BASE-32 | pass | one sentence judged by itself; D12 and D37 kept |
| BASE-46 | pass | all probes and tests above ran on 1eb325a, the head of the branch |
| BASE-47 | pass | `_cuts`, `_hidden` and `_reads` have no other reader |
| BASE-52 | pass | P1 to P6 each have their evidence |
| BASE-56 | pass | no option or setting added |

n-a: BASE-8, BASE-10, BASE-12, BASE-22, BASE-23, BASE-26 to BASE-28, BASE-30, BASE-33, BASE-35 to BASE-39, BASE-42, BASE-44, BASE-45, BASE-48, BASE-53, BASE-55 (no dependency, app, screen, database, container, schema, CI setting or stored value)

APPROVED POLISH-guard

## Quick pass 1: diff 1eb325a..6ef79da
| Item | State | Evidence |
|---|---|---|
| V1 | fixed | tools/team_tool/guard/shell.py:719, :736. 150,000 random awk texts: same answer as the closed-string reading in all; no text of 60 KB, among them the one that took 17 s, takes over 0.3 s (`awk2.py`) |
| V2 | fixed | skills/project-profiling/references/rule-checks.sh:1461, :1484-1490. Every line named in V2 passes now; `Blocker: 0`, `Major: 2` on one line still counts |
| V3 | fixed | rule-checks.sh:1470-1480. An id of one or two letters and a number, a tick box, `(major)` and a `Severity:` line count as open; with `[fixed]` they do not |

The named limit (bold word, then text, no colon or file:line) is acceptable. The code review checklist prescribes `[severity] file:line — title` and `ai-dev-team:qa-verification` `[severity] P<n> — <title>`; each such form tried is read as open, in any case, with list, heading, bold or quote marks, and with `none`, `0` or a pipe later in the title (`extra.py`).

New edge cases, all outside the two prescribed formats, none holds approval:
- leftover V6 [minor] rule-checks.sh:1531 — a `Severity:` line is skipped after any earlier tagged line until the next `#` heading. Scenario: a fixed finding, then a second one titled in bold or as a list item with its own `Severity: major` line: the second is missed and the approval passes. Fix: reset `tagged` at a blank line followed by a list item or bold title too, or after one `Severity:` line is taken.
- leftover V7 [minor] rule-checks.sh:1490 — a bracketed tag whose title opens with `0 |` or `none |` is no longer counted. Fix: read the further parts only for a plain word, not for a bracketed tag.
- leftover V8 [minor] rule-checks.sh:1482 — `### Major 1: src/a.ts:3` and `MAJOR-1: src/a.ts:3` counted at 1eb325a and do not now; ids such as `F1a`, `T1/F1`, `Finding 1` before the tag are not taken.

Tests through `run-heavy.sh` at 6ef79da: test_guard3_start and test_scripts2_misc, 27 OK.

APPROVED POLISH-guard
