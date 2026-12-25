---
name: feedback-enforce-rules-by-hook
description: rules the user wants strict get a deny in the guard (tools/team_tool/guard/), not only prose (first case: BASE-6 history comments)
metadata:
  type: feedback
---

When a rule can be checked mechanically and the user asks for it to be strict (or runs keep breaking it), enforce it in the guard (`tools/team_tool/guard/`) as well as in the rule text. First case: `BASE-6` — an Edit / Write / MultiEdit that adds a comment line telling history (previously, now uses, fixed, task or round IDs) to a code file is denied.

**Why:** the user said prose rules alone do not hold; agents ignore them, and the hook makes them hold. They asked for this to be remembered so later sessions apply it the same way.

**How to apply:**
- Rewrite the existing rule first ([[rewrite-never-stack]] in CLAUDE.md), and say in it that the hook enforces it.
- Deny only in team sessions, only new content (lines already in the file pass), with high-precision patterns. The deny text names the rule ID, the matched fragment and the allowed fix.
- Add a `rule-checks.sh` counterpart for what the hook cannot see (Bash edits, a task's whole diff).
- Add allowed and denied cases to `tools/tests/test_guard*.py`, and update the module doc of `tools/team_tool/guard/__init__.py` and the hooks sentence in CLAUDE.md.
