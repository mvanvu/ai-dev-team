# T29a shorten reference files (skills only, no code)

| file | before | after |
|---|---|---|
| skills/code-review-checklist/references/golden-review.md | 1180 | 1180 |
| skills/code-review-checklist/references/query-performance.md | 5208 | 5199 |
| skills/pwa-headless-ui/references/architecture.md | 12929 | 11423 |
| skills/pwa-headless-ui/references/capacitor.md | 4498 | 4426 |
| skills/pwa-headless-ui/references/capacitor-native-feel.md | 8179 | 8037 |
| skills/pwa-headless-ui/references/compact-layout.md | 16449 | 13932 |
| skills/pwa-headless-ui/references/connectivity.md | 7885 | 7728 |
| skills/pwa-headless-ui/references/list-page.md | 11790 | 11477 |
| skills/pwa-headless-ui/references/mobile-options.md | 3832 | 3814 |
| skills/pwa-headless-ui/references/native-feel.md | 17549 | 16367 |
| skills/pwa-headless-ui/references/pull-to-refresh.md | 9312 | 8989 |
| skills/pwa-headless-ui/references/pwa.md | 3162 | 3162 |
| skills/pwa-headless-ui/SKILL.md | 6349 | 6332 |
| skills/qa-verification/references/browser-testing.md | 19761 | 17281 |
| skills/security-review-checklist/references/full-audit.md | 9697 | 9674 |
| skills/technical-design/references/record-lifecycle.md | 11334 | 11015 |
| skills/ui-ux-design/references/design-gate.md | 9949 | 9620 |
| skills/ui-ux-design/references/ease-of-use.md | 2874 | 2847 |
| skills/ui-ux-design/references/presets.md | 13306 | 13278 |
| total | 175243 | 165781 (-5.4%) |

## Removed items with a number, code span or ID
Compared with `qa-artifacts/T29a/cmp.py`; no rule ID, threshold or command of a rule is gone.
- browser-testing.md: `136` (Chrome version behind a reason), `context` and `lightpanda mcp` (parentheticals), `pgrep` / `sleep` (§7 row repeating COST-3; the P.1 wording stays). Three §7 rows that repeated §1 are merged into one.
- compact-layout.md: `min-width: auto`, `overflow-wrap: break-word` (reasons).
- architecture.md: example tokens CSS and `tv()` recipe code (colour values 0.02..600, template file paths, `buttonRecipe`) and the Vue provider code, replaced by prose with the same contract. Pagination code kept, comment shortened.
- pull-to-refresh.md §1, design-gate.md §6 items 1, 3, 5, 10: text repeated from other sections.

## Check output
`python3 tools/check_plugin`: ok: 57 files, 22 rule packs

## Rule compliance
n-a: documentation edit; rule list not supplied in the brief.

## Self-review
- Headings and section numbers referenced elsewhere (§1 A item 2, A.3, P.1, §7, §8, §10, §12) unchanged.
- The 35-45% target is not reached: these files are mostly rules, formats and code.

## Hand-over
none
