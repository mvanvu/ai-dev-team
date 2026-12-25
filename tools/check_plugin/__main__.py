"""Consistency check of the ai-dev-team plugin repository.

Cross-references between agents, skills and reference files, the rule-pack registry, rule IDs, frontmatter, size
budgets, description length, sentences repeated across files, the plugin manifests and hooks module, the tool's
Python sources, BASE-6 on the plugin's own changed code, and the behaviour of the pure-shell team scripts. The
guard, accounts and launcher cases run in the tool's tests.

Usage: python3 tools/check_plugin   (exit 0 clean, 1 problems)
"""
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(1, str(TOOLS))

import base6  # noqa: E402
import docs  # noqa: E402
import presets  # noqa: E402
import shell  # noqa: E402
import statics  # noqa: E402
from common import Checker  # noqa: E402


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    # the team scripts run the tool through bin/run, which takes this variable over the sources being checked
    named = os.environ.get("AI_DEV_TEAM_TOOL")
    if named is not None and not os.path.isfile(named):
        del os.environ["AI_DEV_TEAM_TOOL"]
    c = Checker(TOOLS.parent)
    doc_count, packs = docs.check(c)
    statics.check(c)
    base6.check(c)
    presets.check(c)
    shell.check(c)
    print("check-plugin: the guard, accounts and launcher cases and the golden-diff, team-browser, plugin-update and "
          "tool-backed rule-checks.sh cases are the tool's tests under tools/tests; run both", file=sys.stderr)
    if c.problems:
        print("\n".join(c.problems))
        print("\n%d problem(s)" % len(c.problems))
        return 1
    summary = ", ".join("%s:%d" % item for item in packs.items())
    print("ok: %d files, %d rule packs (%s)" % (doc_count, len(packs), summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
