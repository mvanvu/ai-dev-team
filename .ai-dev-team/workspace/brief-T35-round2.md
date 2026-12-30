# T35 round 2 of 3
Repository /home/vu-dev/DEV/ai-dev-team; conventions in .claude/CLAUDE.md, "Working on the plugin". Original brief: brief-T35.md; notes of the first developer: 04_dev_T35.md (add a "Round 2" part). The change is uncommitted in the tree: build on it, do not commit.
File to fix: tools/team_tool/guard/drivers.py; cases in tools/tests/test_guard3_scripts.py. Each finding: a red case first, then green.

1. MAJOR drivers.py:53-54, 191-195: the first line of a Python block is joined to the line above, so the assigned name is misread and the start passes. Must be denied: `try:\n    cmd = ['playwright-mcp', '--extension']\n    subprocess.run(cmd)`, the same under `if not up:` and under `def main() -> None:`; one of the cases as a `python3 -` heredoc.
2. MAJOR drivers.py:39, 41: `asyncio.create_subprocess_shell('playwright-mcp --extension')` (and create_subprocess_exec) passes the guard and the raw-tabs scan.
3. MAJOR drivers.py:50, 181: an object with a `command` key counts as a start even when it is only printed or recorded. Must pass: `console.log({ command: 'npx', args: ['@playwright/mcp','--extension'] })`; a Python dict of MCP settings that is only `print(json.dumps(cfg))`; `results.push({ step: 'server', command: 'playwright-mcp --extension --port 8931 --shared-browser-context', pass: true })`. Must still be denied: the object passed to StdioClientTransport directly or through a name. The reviewer suggests: no immediate start, keep walking outwards; the rest stays unsure for raw-tabs.
4. minor: `npx -c 'playwright-mcp --extension'` passes.
5. minor: `const {spawn: run} = require('child_process'); run('playwright-mcp', ['--extension'])` passes the guard. Fix it only when it takes a line or two; otherwise name it in the notes as left to raw-tabs.

Only these five; no further forms, no rewrite. Every form denied or allowed by the present tests stays so. A smaller reader is welcome where it keeps the cases.

Tests: tools/tests/test_guard3_scripts.py and test_scripts2_browser.py while you work. Do not run the whole suite: the leader runs it on the final code. `python3 tools/check_plugin` at the end. Start several independent test files as separate Bash calls in one message, not one after another.
Never start Chrome or playwright-mcp; never read or print a token. Scratch output only in qa-artifacts/T35/.
Report under 15 lines: files, cases added, test numbers, anything left, then DONE T35 or BLOCKED T35.
