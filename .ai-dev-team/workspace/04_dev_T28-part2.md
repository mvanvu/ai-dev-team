# T28 part 2: rule text (brief-T28-part2 and the addendum's text points)

## Changes (file, heading)
Part 2 brief:
- P1 ui-ux-design/references/authentic-design.md §5 item 12; ui-ux-design/SKILL.md Design QA.
- P2 dev-team/references/worktrees.md §5 Merging back; §9 item 29.
- P3 security-review-checklist/references/automated-abuse.md §3 (shared control).
- P4 project-profiling/SKILL.md Procedure step 4 and Profile template rows.
- P5 dev-team/references/device-preview.md opening paragraph; dev-team/SKILL.md needs no word.

Addendum:
- 1 dev-team/SKILL.md Phase 4 step 3.
- 2 hangs-up/SKILL.md Nothing parked; iam-back/SKILL.md item 4; hang-up.md item 9.
- 3 SKILL.md step 3; qa-verification/SKILL.md Verdicts, steps 1 and 5; agents/qc.md Return; gates.md item 25 and Coverage; code-review-checklist.
- 4 SKILL.md Watchdog sample line, Progress to the user, Growth brake.
- 5 rule-packs.md §1 and §6; gates.md Brief; SKILL.md Brief skeleton line 5; implementation/SKILL.md; agents/developer.md.
- 6 gates.md DONE gate and Verdict gate; rule-packs.md §7.
- 7 SKILL.md New plugin checks.
- 8 e2e-quality.md §2; SKILL.md Phase 4 step 1; fable.md case 6.
- 9 SKILL.md Model ladder; gates.md item 20; technical-design/SKILL.md board text.
- 10 hang-up.md item 7.
- 11 resource-budget.md COST-33; SKILL.md Progress (about 20 minutes).
- 12 resource-budget.md COST-30; test-scenarios.md findings flow.
- Condensing (user order): touched paragraphs shortened.

## Check output
`python3 tools/check_plugin`: ok, 57 files, 22 rule packs. `claude plugin validate .`: passed. No tests run (text only).

## Above the 35353c3 size (new rules with no other home)
gates.md (late rows, leftover list), test-scenarios.md (new flow), worktrees.md (integration branch), automated-abuse.md (shared control), qa-verification, code-review-checklist, README, qc.md and a few others by under 100 bytes.
Markdown changes in browser-testing.md, compact-layout.md and native-feel.md are not from this task.

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | only the brief's and addendum's Markdown files edited |
| BASE-6 | pass | no code comment added |
| BASE-24 | pass | nothing staged or committed |
n-a: other BASE and COST rules (text only, no code, tests or heavy command)

## Self-review
Each point checked by grep after editing; several substitutions had silently failed on an escaped apostrophe and were redone. The workflow script and guard were not edited here.

## Round 1
All 4 major and 8 minor text findings fixed: resource-budget COST-29/30/33; gates items 11, 12; dev-team SKILL growth brake and late rows; plan-phases Phase 5; automated-abuse §3; technical-design step 6 and Planned line; worktrees §5; qa-verification verdicts and step 5. `check_plugin` ok.
