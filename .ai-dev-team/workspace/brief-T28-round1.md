# T28 round 1: findings of the code review (code and tests only)

Files: tools/team_tool/guard/**, tools/tests/**, skills/dev-team/references/final-review.workflow.js. All Markdown belongs to other developers; a text that must match your code goes as an exact line into your notes.
Findings as the reviewer wrote them (the fixes named are the reviewer's suggestions; choose others if better):
1. major, rules.py read_board as used by late_row: a table row after a note or a blank line starts a "new table" with that row as its header, so it is never read. On the largest real board 215 of 227 rows are unseen. Suggested: a `|` block with no `|---|` line under its first row keeps the last ID header when the cell count matches. Test a row after a note and after a blank line; recheck tasks_without_qc and every other user of read_board, which now see those rows too (no new wrong refusals).
2. major, rules.py about :1417: `Planned:` as a range (T1–T12, T1-T12, T1..T12, T1 to T12), wrapped onto a second line, or as bullets below it refuses planned rows. An ID may itself hold a dash (FR-1). Suggested: read on to the next blank line or table; expand ranges, or pass when the line has one. The deny texts say: ID by ID, on one line.
3. major, LEFT_HEADING and hangup_stop: offers in a 🏁 report now pass: `**Proposals (pick any):**`, `**Proposals:** tell me which to build.`, `**Đề xuất chờ duyệt:**`, `**Đề xuất (bạn chọn):**`, `**Recommendations, waiting for your approval:**`. A plain list may pass, an offer may not. Suggested: run waits_on_user on 🏁 reports too, respecting LEFT_EXEMPT; add the phrases.
4. minor: `Đã biết, 2 mục chưa làm: A, B.` and `**Follow-ups (known, not built):**` are sent back; they are allowed lists unless they hold an offer.
5. minor, OWN_ROW: `own row: user-visible defect…` counts as `user`; end the reason with (?![\w-]).
6. minor: near misses are refused: `T7: own row: split`, `T7, T8 own row: split`, `own row: other-side`.
7. minor: a task only mentioned blocks the spawn: `Build T5 (after T7)`.
8. minor, workflow `verified`: verdict numbers that are not exactly 1..n, each once, must make the whole share uncertain, never drop a finding.
9, 10. minor: tests: board shapes of 1 and 2 in LateRows; an offer without a question mark in test_guard_hangup.py.
Each fix has a test that is red first. Probes of the reviewer: qa-artifacts/T28-review/{probe,left}.py; run them again. Replay the guard over the real boards /home/vu-dev/DEV/*/.ai-dev-team/workspace/02_tasks.md (read-only; no name of them in the repo): no planned row refused with a full one-line list, late rows seen.
Checks: the guard modules, test_scripts2_misc, python3 tools/check_plugin (Markdown failures belong to others). No commit, push or bump.
Notes: 04_dev_T28-r1.md, short, with `## Rule compliance` and `## Self-review`. End with DONE T28 round 1 and at most 10 lines.
