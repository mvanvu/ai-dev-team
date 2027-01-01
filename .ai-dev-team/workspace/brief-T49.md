# T49 — take the skip of passed tests out
Developer, sonnet (removal without new logic), effort low; side be; skill ai-dev-team:implementation; own new worktree from master, branch task/t49. Decision D52.
- Remove tools/team_tool/test_once.py, test_store.py, dart_inputs.py, test_report.py, tools/tests/test_scripts_once.py and the `test-once` command in tools/tool.py (its dispatch, help and imports).
- Keep REQ-4 of T42: the shortened command lines of run-heavy.sh, `--status --whole` in rule-checks.sh and their case in tools/tests/test_scripts2_heavy.py.
- `grep -rn 'test_once\|test-once\|test_store\|dart_inputs\|test_report' .` over the tree, team notes aside, finds nothing afterwards; a helper in scripts_support.py used only by the removed tests goes too.
- Checks: test_scripts2_heavy.py and the test files that touch tools/tool.py, `python3 tools/check_plugin`, `claude plugin validate .`. No commit, no version bump.
Board row: | T49 | Take the skip of passed tests out | be | tools/tool.py, tools/team_tool/test_once.py, test_store.py, dart_inputs.py, test_report.py, tools/tests/test_scripts_once.py | T42 | BASE-20 |
Notes: 04_dev_T49.md, short. Then one verifier (sonnet) on the diff.
