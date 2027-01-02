# T51
## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| P1 | start.py: `section_of`, `commands`, light-start switch | ranges at run time, missing heading, light start only | passed |
| P2 | start.py: `named_briefs`, `row_briefs`, `before_brief` | brief files of the open rows, cheap search, 1,500 bytes | passed |
| P3 | start.py: `shared`, `light_start` | 12,000 bytes, the note keeps its room | passed |
| P4 | hand-off.md | complete, no contradiction with the output | passed |

## Findings
[major] [fixed] tools/team_tool/snippets/start.py:245 - a brief the resume note names by a short path is dropped without a word, and other files take its place
Scenario: the note says `briefs/T1-close.md` (the file is qa-artifacts/T1/briefs/T1-close.md) and the row has newer files. `named_briefs` joins the path to the workspace only, so nothing is found; the newest six are listed and the next brief falls into "(2 more brief files not listed)". A large real board has this form: its note names 5 existing briefs as `briefs/<id>.md`, 0 were resolved, 84 files matched by row ID, and of the 6 listed 1 was named in the note.
Fix: look up a note path that does not exist under the workspace among the walked files by its tail (`path.endswith("/" + said)`), in the order of the note, before the other files of the rows. The walk must then also return files whose path carries no open ID. Name a note path found nowhere. Add a test with a short path and six newer files.

[minor] [fixed] tools/team_tool/snippets/start.py:255,268 - files that are no brief of an open row are listed
Scenario: open row T1, finished row T1-B: `qa-artifacts/T1-B/brief-developer.md` is listed, as `-` ends the ID match. `qa-artifacts/T1/briefs/run.log` is listed too, as any file type passes. Both take places of the six.
Fix: require `.md`; where a path matches IDs of several rows, take the longest, and skip it when that row is finished.

[minor] [fixed] tools/team_tool/snippets/start.py:33 - `routing.md` is in no printed command
Scenario: hand-off.md section 2 item 3 and dev-team "Routing by request type" have every resume read the **Continue** row and the row of the run's route; the part titled `read before the first brief` does not mention it, and the developer's notes say every section was found.
Fix: add `("routing.md", (r"\| Continue / resume",))`, and say in the closing line that the row of the run's own route is read too.

[minor] [fixed] tools/team_tool/snippets/start.py:307 - with all parts long, a note of permitted length is now cut while room stays unused
Scenario: note 5,933 bytes (limit about 6,000 characters), 40 rows, 40 rules: before, the note was whole; now 3,829 bytes of it are printed and the total is 10,138 of 12,000. Outside the agreed limit, which covers short other parts.
Fix: let the rules give way down to a floor before the note goes below what it wants, up to 6,100 bytes.

[minor] [fixed] tools/team_tool/snippets/start.py:32 - the comment holds a literal `\u00a72`
Fix: write the sign itself, as the module docstring does.

## Files read
| File | Read |
|---|---|
| tools/team_tool/snippets/start.py | whole |
| tools/tests/test_scripts_start.py | whole diff |
| skills/dev-team/references/hand-off.md | whole |

Also: openings and headings of gates.md, leader-budget.md, rule-packs.md and routing.md; the routing and resume lines of the dev-team SKILL.md.

## Criteria
Working tree on 81058f5, uncommitted.
| AC | Status | Evidence |
|---|---|---|
| Commands give the right sections | pass | printed export and `sed` lines run in bash: gates Brief, 24, 25, Ledger, Recurring defect classes; leader-budget 1 and 35; rule-packs 2; 9,843 bytes in all |
| Missing heading gives no wrong range | pass | test read and green |
| Whole output at most 12,000 bytes | pass | 24 fixtures of rows, note, rules and holds with long brief names: highest 11,963 |
| New part at most about 1,500 bytes | pass | 691 bytes on the large board; cap test green |
| Note keeps its room when the other parts are short | pass | old and new code compared: 5,933 and 8,873 bytes unchanged beside short parts |
| Light start only | pass | code path and test |
| Search is cheap | pass | large real workspace, over 146,000 entries, 10 worktrees: 1.18 s first, 0.18 s second |
| Brief files of the open rows | pass | round 1: repro and large real board, below |
| hand-off.md complete | pass | items 1 to 5 agree with the output, routing gap closed in round 1 |

## Rule check T51
| Rule | Result | Evidence |
|---|---|---|
| BASE-6 | pass | `rule-checks.sh comments`: added comments state constraints; the escape is a minor |
| COST-23 | pass | only the task's test file run, as the brief asks: 23 tests ok |
| CLAUDE.md: Python 3.9, standard library, no project names | pass | diff read |
| CLAUDE.md: one source per rule | pass | pointers only, no rule text in the output |
| CLAUDE.md: files that change together | pass | the other mentions of light-start in the dev-team skill stay true |

## Contract checks
n-a: no API contract

## Commands
`python3 tools/run_tests.py test_scripts_start.py`; `rule-checks.sh light-start` (repository copy) on a fixture; qa-artifacts/T51/probe.py, cmp.py. Proposed test: the fixture of the major finding.

CHANGES_REQUESTED T51 (round 1)

## Round 1
All five findings are fixed, checked on the uncommitted tree over 81058f5.
| Check | Result | Evidence |
|---|---|---|
| Major repro (fx2) | pass | `T1/briefs/T1-close.md` listed first; `run.log` and the brief of finished T1-B gone |
| Note paths on the large real board | pass | the 5 named briefs are the first five, in note order; part 795 bytes; 1.05 s first, 0.20 s second |
| Long note, 24 size combinations | pass | the 5,933-byte note is whole in every one; highest total 11,886 |
| routing.md | pass | fourth command gives line 17, the Continue row; the closing line names the route's row |
| Names found nowhere | pass | printed, at most three, cut to 60 characters; part 1,096 bytes with nine long non-ASCII names |
| Tests | read | 26 green in the developer's notes, each fix has a case; whole suite with the leader |

[minor] tools/team_tool/snippets/start.py:292 - a bare file name several tasks share resolves to the newest file, also one of a finished row
Scenario: the note says `T1: brief-developer.md` and finished T9 has a newer file of that name: T9's file is listed first as the one the note names, T1's own follows among the row files. The full path is shown and hand-off.md section 1 asks for the full form, so it holds nothing.
Fix: among the files that fit a tail, take one of an open row first.

APPROVED T51 (round 1)
