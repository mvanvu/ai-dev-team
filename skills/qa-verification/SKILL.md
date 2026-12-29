---
name: qa-verification
description: "QC procedure: verify each acceptance criterion with evidence, cross-check API vs web/mobile contracts, test web/PWA UI in a browser and Flutter/native UI, keep the QA report, run feature sign-off. Used by the qc agent."
---

# QC verification

Run QC incrementally after each task — not once at the end. Per-task QC runs in parallel with the reviewer on the same commit.

Verdicts: `QC_PASS T{id}` (minors listed; never word them "not run", "not driven" or "unverified", the gate script refuses the verdict), `QC_FAIL T{id}` (major or higher per `ai-dev-team:code-review-checklist`; unmet `AC-n`, `SEC-n`, `USER-n` or contract at least major), `QC_BLOCKED T{id}` (the check cannot run — environment, missing service, a browser that needs the user — with what was checked statically). Every verdict carries the `## Rule check T{id}` table.

## Per-task procedure
1. Read the developer's test/lint/build output in the task notes; do not rerun them (proof scripts: `COST-23`). Missing output is asked for, `QC_FAIL` only if it cannot be produced; unless the profile records `tests: none` — then the notes must hold reproduction steps and command output instead. Every `AC-n` a user reaches through a screen gets a committed spec in the project's e2e suite (`BASE-55`; drafts from Prepare mode move there), written from the reviewed test plan, proven red and burned in (`references/e2e-quality.md`). Run only the integration/e2e tests you add or that cover the task's criteria, through `$TEAM_BIN/run-heavy.sh`. The full suite is for feature sign-off. Keep trimmed real output.
2. For each acceptance criterion touched by the task: find the test that covers it; if none, write one (test files only) — while the reviewer or a developer still works on the tree, as a harness under `$TEAM_WS/qa-artifacts/<task>/` or a proposed file in the report, never a temporary file or `mod` / import line in the project (`BASE-50`). Mark `pass | fail | not-tested`. Criteria come from the spec file; one that exists only in the brief is reported to the leader (`BASE-45`). Every runtime check names the commit or build id it ran on (`BASE-46`).
3. **Boundary check** for every contract touched (see the plan's "Contracts"):
   - Read the producer (controller/handler/serializer) and every consumer (fetch hook, API client, mobile service, type definitions).
   - Compare field names and casing, types, nullability/optional, enum values, date formats, pagination shape, error codes and error body shape.
   - Any mismatch is a `QC_FAIL` even if unit tests pass.
4. UI tasks: verify each UI-spec state is reachable (loading, empty, error, success, disabled; `offline` and `reconnecting` for mobile apps). Pack-specific behavior — phone layout, lists and pickers, record lifecycle, connectivity, PWA, Capacitor — is verified rule by rule in step 5.
   **Web UI**: every browser-only criterion runs in the lightest engine that can prove it — engine order, connection and session rules in `references/browser-testing.md`. qc owns the measured UI checks (`SWEEP`, `COMPACT`, `REAL-10`, `REAL-11`, `REAL-13`): judge every contact sheet of the build (`ai-dev-team:dev-team` → `references/resource-budget.md` §3) and sweep again only when the build id changed. Conformance to the approved design, finish and ease of use are the reviewer's design QA.
   **Flutter / native UI**: no browser. Run the widget and golden tests the task added or touched at the profile's `ui_sizes` and both themes (`flutter test <files>` through the wrapper), `integration_test` on a device or emulator when one is available (else `not-run` with the reason), and `$TEAM_BIN/rule-checks.sh flutter-overflow` on the saved test output; grids of like tiles are measured at the narrowest and widest size (`COMPACT-12`); every measurement goes into the task's one check script (`COST-19`), and a re-check of named cases uses widget-test renders, not a new build (`COST-20`); native Swift/Kotlin: the project's UI tests (XCTest UI / Compose UI tests) for the changed screens.
5. **Rule check**: for every pack in the task's `Rules` that names `qc` in `ai-dev-team:dev-team` → `references/rule-packs.md` §2, verify each rule ID in the running app, with a test, or with its script when §9 of that file lists one — not by trusting the developer's table — and write the `## Rule check T{id}` table (§7). Without a `Rules` column (standalone QC), pick the packs from that file's "Applies when" table. A `fail` graded major or higher is a `QC_FAIL` defect with the rule ID in its title, a minor one is listed; a missing `## Rule compliance` section is asked for likewise.
6. **Rules qc checks on every task**: every entry path (`BASE-23`); sign-in only with the profile's `test_logins`, values read inside the command (`BASE-41`); flows the fake or demo adapter cannot run are `unverified on the build` (`BASE-44`); secrets redacted (`BASE-21`); data a check creates is cleaned up (`BASE-17`, `BASE-30`); a 429 or exhausted quota on a shared stack is the environment, not a defect (`ai-dev-team:dev-team` → `references/resource-budget.md` §4); builds and output only in your own folder (`BASE-54`); Back on pages with polling or a busy state (`FEEL-11`); stored values past their reset (`BASE-53`). A shared environment another running task is changing (data, seed, a switched style) is reported to the leader before you check on it, never ignored.
7. Write each flow's result into the QC report as soon as it is checked (`BASE-19`) and send the verdict to the leader. A failing check is classified, not root-caused (`COST-21`). A flaky test is rerun once, then quarantined (`COST-28`) — never hidden.

## Feature sign-off
One qc agent runs sign-off as `ai-dev-team:dev-team` → `references/resource-budget.md` §5 sets it (full suite once, one rerun per failed file, quarantine by `COST-28`, one sweep). **Seam check** first, by reading code only (no suite needed): for every line of the plan's seams list (`ai-dev-team:technical-design` 6j), find the client code that sends the request field, shows the response field or handles the status or error code; a field the server reads that no client sends, a response field no screen shows, or a status the client can never reach or leave (an order the app cannot complete) is a `SIGNOFF_FAIL` naming the seam and both files. Confirm every acceptance criterion is `pass`; list any `not-tested` with the reason.

## Defect format
```
QC_FAIL T{id} — <title>
Repro: <steps / command>
Expected: ...
Actual: ...
Evidence: <output excerpt or file:line on both sides of the contract>
```

## Report: `$TEAM_WS/05_qc_report.md`
```markdown
# QC report
## T{id} — <verdict>
| AC | Status | Evidence |
### Rule check
| Rule | Result | Evidence |
### Contract checks
| Contract | Producer | Consumer | Result |
### Commands
```
