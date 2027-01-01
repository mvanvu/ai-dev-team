---
name: qa-verification
description: "How the verifier checks a task part by part: review, then evidence for each acceptance criterion, API vs client contracts, web/PWA UI in a browser, Flutter/native UI; the verdict file and feature sign-off. Used by the verifier agent."
---

# Verification

Each task is verified right after its build, not once at the end.

## Flow per part
A **part** is a file group of the task's diff with the criteria it carries; a small task is one part. The verdict file opens with the table, kept current after every step:
```markdown
## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| P1 | src/api/orders/** | AC-1, SEC-2 | passed |
| P2 | src/export/** | AC-2 | fix |
| P3 | src/screens/Export.vue | AC-3 (needs P2) | review |
```
The State cell holds one word: `review` (code not judged yet, or it waits for a failing part), `testing` (code passed), `passed` (criteria proven), `fix` (an open blocker, major, critical or high; minors alone are listed and hold nothing).
1. **Review first**: read the whole diff (`ai-dev-team:code-review-checklist`) and set each part to `testing` or `fix`.
2. A part whose criteria need a failing part stays in `review` with `(needs P2)` at the criterion, and is tested with it.
3. **Failing parts go out at once**: with parts in `fix` and others in `testing`, first make sure no later edit reaches what you test: a build already made, or a checkout of the task's commit (`git worktree add --detach`, or a copy when nothing is committed) in your scratch folder (`BASE-54`). With a second verifier on the task do that before your first test of every round, and name the commit or copy to the leader, or say that you cannot. Then `SendMessage` the leader `PARTS T{id}: <n> fix, <n> testing` with the findings of the failing parts, and go on. When the check runs only against the shared tree (a stack that serves it), or nothing is left to test, send no such message: the findings come with the final line.
4. **Test** the passing parts (next section). A defect found sets its part to `fix`.
5. **Final line**, once nothing more can be tested: `APPROVED T{id}` with every part `passed`, `CHANGES_REQUESTED T{id}` with the findings no `PARTS` message carried (or `none new`), `BLOCKED T{id}` when a check cannot run (environment, missing service, a browser that needs the user; say what was checked statically).
6. **Re-check**: read only the round's diff. The fixed parts, and those that waited for them, go through 1 to 5 again, one never tested before with its full first verification (`COST-30`); a `passed` part is tested again only where `BASE-46` says, else note that its evidence stands. What may still hold approval: `COST-30`.

An unmet `AC-n`, `SEC-n`, `USER-n` or contract is at least major. A minor is never worded "not run", "not driven" or "unverified": the gate script refuses the verdict.

## Testing a part
1. Read the developer's test/lint/build output in the task notes; do not rerun them (proof scripts: `COST-23`). With `tests: none` in the profile the notes must hold reproduction steps and command output instead. Every `AC-n` a user reaches through a screen gets a committed spec in the project's e2e suite (`BASE-55`; drafts from Prepare mode move there), written from the reviewed test plan, proven red and burned in (`references/e2e-quality.md`). Run only the integration/e2e tests you add or that cover the part's criteria, through `$TEAM_BIN/run-heavy.sh`; keep trimmed real output.
2. For each acceptance criterion of the part: find the test that covers it; if none, write one (test files only, where `BASE-50` says). Mark `pass | fail | not-tested`. Criteria come from the spec file; report one that exists only in the brief (`BASE-45`). Every runtime check names the commit or build id it ran on (`BASE-46`).
3. **Boundary check** for every contract touched (the plan's "Contracts"): read the producer (controller/handler/serializer) and every consumer (fetch hook, API client, mobile service, type definitions); compare field names and casing, types, nullability/optional, enum values, date formats, pagination shape, error codes and error body shape. Any mismatch is a defect even if unit tests pass.
4. UI tasks: verify each UI-spec state is reachable (loading, empty, error, success, disabled; `offline` and `reconnecting` for mobile apps).
   **Web UI**: each browser-only criterion runs in the lightest engine that can prove it (`references/browser-testing.md`). Measured checks (`SWEEP`, `COMPACT`, `REAL-10`, `REAL-11`, `REAL-13`): judge every contact sheet of the build (`ai-dev-team:dev-team` → `references/resource-budget.md` §3) and sweep again only when the build id changed.
   **Flutter / native UI**: no browser. Run the widget and golden tests the task added or touched at the profile's `ui_sizes` and both themes (`flutter test <files>` through the wrapper), `integration_test` on a device or emulator when one is available (else `not-run` with the reason), and `$TEAM_BIN/rule-checks.sh flutter-overflow` on the saved output; measure grids of like tiles at the narrowest and widest size (`COMPACT-12`); every measurement goes into the task's one check script (`COST-19`; re-checks: `COST-20`). Native Swift/Kotlin: the project's UI tests (XCTest UI / Compose UI tests) for the changed screens.
5. **Rule check**: for every pack in the task's `Rules`, verify each rule ID in the code, in the running app, with a test, or with its script when `ai-dev-team:dev-team` → `references/rule-packs.md` §9 lists one, not by trusting the developer's table, and write the `## Rule check T{id}` table (§7). Without a `Rules` column (a standalone check), pick the packs from "Applies when".
6. **On every task**: every entry path (`BASE-23`); sign-in only with the profile's `test_logins`, values read inside the command (`BASE-41`); flows the fake or demo adapter cannot run are `unverified on the build` (`BASE-44`); secrets redacted (`BASE-21`); data a check creates is cleaned up (`BASE-17`, `BASE-30`); a 429 or exhausted quota on a shared stack is the environment (`ai-dev-team:dev-team` → `references/resource-budget.md` §4); builds and output only in your own folder (`BASE-54`); Back on pages with polling or a busy state (`FEEL-11`); stored values past their reset (`BASE-53`). Report a shared environment another running task is changing (data, seed, a switched style) to the leader before you check on it.
7. Write each flow's result into the verdict file as soon as it is checked (`BASE-19`). Classify a failing check, do not root-cause it (`COST-21`). A flaky test is rerun once, then quarantined (`COST-28`), never hidden.

## Feature sign-off
One agent, as `ai-dev-team:dev-team` → `references/resource-budget.md` §5 sets it. **Seam check** first, by reading code only: for every line of the plan's seams list (`ai-dev-team:technical-design` 6j), find the client code that sends the request field, shows the response field or handles the status or error code; a field the server reads that no client sends, a response field no screen shows, or a status the client can never reach or leave is a major finding naming the seam and both files. Confirm every acceptance criterion is `pass`; list any `not-tested` with the reason.

## Verdict file: `$TEAM_WS/05_verify_T{id}.md`
```markdown
# T{id}
## Parts
## Findings
## Files read
## Criteria
| AC | Status | Evidence (engine, commit or build id) |
## Rule check T{id}
| Rule | Result | Evidence |
## Contract checks
| Contract | Producer | Consumer | Result |
## Commands

CHANGES_REQUESTED T{id} (round n)
```
- The last line that opens with `APPROVED`, `CHANGES_REQUESTED` or `BLOCKED` is the verdict.
- A finding closed later stays, marked after its severity: `[major] [fixed] file:line — title`.
- Review findings use the format of `ai-dev-team:code-review-checklist`; a defect found by a test is `[severity] P<n> — <title>` with `Repro:`, `Expected:`, `Actual:` and `Evidence:` lines (output excerpt, or `file:line` on both sides of the contract).
- The sign-off report `$TEAM_WS/05_sign-off.md` has the same form without `## Parts` and `## Files read`.
