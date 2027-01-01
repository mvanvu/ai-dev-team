# T49 verify (reviewer and qc in one), commit d4dcd58 against e82ab6f

## Findings
No blocker, major or minor finding.

Notes, no change asked:
- `~/.cache/ai-dev-team/tests` (2.0 MB: green, red, parsed, reports) is left on this machine by the removed command. Nothing in the tree reads or prunes it now. The introducing commit 00e7385 is not on origin/master, so it was never released; the folder can be deleted by hand.
- The brief's grep still matches `tools/tests/test_guard_holds.py:886` (`test_reports_at_the_same_moment`), an unrelated name, as the notes say.

## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| Removal of the skip and its command | tools/tool.py, tools/team_tool/test_once.py, test_store.py, dart_inputs.py, test_report.py, tools/tests/test_scripts_once.py | files and command removed, no leftovers, support code, bin/run behaviour | passed |
| REQ-4 of T42 kept (not in the diff) | run-heavy.sh, rule-checks.sh, tools/tests/test_scripts2_heavy.py | REQ-4 of T42 kept | passed |

## Rule check T49
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | 6 files in the diff, all named by the brief and board row; 2 lines added, 1835 removed |
| BASE-2 | pass | five files and the `test-once` command gone; kept items unchanged |
| BASE-4 | pass | logs in qa-artifacts/T49: heavy 36 OK, units 27 OK (1 skipped), hangup 3 OK, clean 16 OK, check_plugin ok, validate passed |
| BASE-9 | n-a | no input handling, output or auth code added |
| BASE-20 | pass | no name, doc, hook, check_plugin entry or helper of the removed code left |
| CLAUDE.md, plugin rules | pass | English; no version bump (the brief says none); no project named |

## Evidence per criterion
| Criterion | Status | Evidence |
|---|---|---|
| Files and command removed | pass | `git ls-files` finds none of the five files; tools/tool.py usage line, docstring and dispatch have no `test-once` |
| No leftovers | pass | case-insensitive grep over the worktree (team notes aside) for the names, `AI_DEV_TEAM_TEST_ONCE`, "passed test" and skip wording: only unrelated hits (guard wording about held work, technical-design, rules.py) |
| Support code | pass | `say` (programs.py) still used by golden.py and three snippets; the helpers the removed test imported (Tmp, cmd, git, put, read, refs, text) have other users; the `tool` wrapper in references serves the other commands |
| REQ-4 of T42 kept | pass | run-heavy.sh and rule-checks.sh:819 (`--status --whole`) not in the diff; the case at tools/tests/test_scripts2_heavy.py:529 is there and in the developer's 36 OK run; it drives run-heavy.sh, not the rule-checks.sh line (unchanged by this task) |
| `bin/run` behaviour | pass | same calls on base and HEAD, scratch HOME: no argument, `bogus`, `test-once` and `test-once --why ...` print the usage and exit 64; `guard`, `guard mask`, `mask`, `golden-diff`, `snippet`, `accounts` give output identical to base (first 8 lines and exit code) |

## Files read
| File | Part |
|---|---|
| tools/tool.py | whole, and its diff |
| bin/run, references/tool | whole |
| removed test_store.py, test_report.py | whole (base) |
| removed test_once.py, test_scripts_once.py | first part and imports (base) |
| diff of 00e7385 over skills and test_scripts2_heavy.py | whole |
| brief-T49.md, 04_dev_T49.md, D52, qa-artifacts/T49 logs | whole or tails |

APPROVED T49
