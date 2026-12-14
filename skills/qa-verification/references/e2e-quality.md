# End-to-end quality: test plan, plan review, specs

Applies to every task whose qc writes or changes end-to-end specs for flows a user reaches through a screen (`BASE-55`). A spec that passes while the feature is broken is worse than no spec, so the cases are planned in plain words, reviewed before any code is written for them, proven able to fail, and run until they are stable.

## Contents
1. The test plan
2. Plan review
3. Writing the specs
4. Running them
Checks

## 1. The test plan
qc writes the plan in Prepare mode, from the spec, the plan's contracts and the UI spec, while the developer builds. One file per feature: `$TEAM_STATE/test-plans/<feature-slug>.md`. It is a team file, committed with the task's work, so a later run, reviewer or person can compare the tests against what was approved.

**Before writing**: list `$TEAM_STATE/test-plans/` and the project's own test-case documents. When a plan of a similar feature exists (another list page, another checkout, another import), follow its structure, case wording and naming; otherwise use the template below. Its fields (title, preconditions, steps with expected results, priority, type) map onto the common test-management tools (TestRail, Xray, Qase, Zephyr), so the plan can be imported there.

```markdown
# Test plan — <Feature name>
Spec: <path> · UI spec: <path>
Status: draft | approved | re-review · Round <n> · Reviewer: <model> · <YYYY-MM-DD> · Commit: <sha or uncommitted>

## Scope
In scope / out of scope · platforms · widths · roles

## Test data and preconditions
Accounts (key names from test_logins), seed data, how each case creates and removes its own data

## Cases
### TC-01 — <what the user does and gets, in user words>
- AC: AC-1 · Priority: High | Medium | Low · Type: Positive | Negative | Edge · Automation: e2e `<spec file> › TC-01 …`
- Preconditions: <state before step 1>

| # | Step | Expected result |
|---|------|-----------------|
| 1 | <one user action> | <what the user sees> |
| 2 | Reload the page | <the saved result is still there> |

## Coverage
| AC | Cases |
|----|-------|

## Review log
| Round | Reviewer | Verdict | Findings → resolution |
|-------|----------|---------|-----------------------|
```

**Clear and plain**: one user action per step; every expected result is something a person can see or read (a text, a value, a count, a page), never "works correctly" or "is handled"; words of the screen and the user, not selectors, components, endpoints or error keys; one case proves one thing; every `AC-n` a user reaches through a screen has at least one positive case, and every edge case and error path the spec names has its own negative or edge case. Case IDs (`TC-n`) are stable: a case that is dropped keeps its number as `TC-n — removed: <why>`.

## 2. Plan review
The task's `reviewer` reviews the plan before qc writes a single spec for it, in **Plan review T{id}** mode, against §1 and the spec: every criterion and edge case covered, each expected result observable and decided by the spec, nothing the spec does not ask for, the data each case needs and how it is removed. Verdict `PLAN_PASS T{id}` or `PLAN_FAIL T{id}` with the points to change, in the verdict message; the reviewer writes no file, and qc copies each point into the plan's Review log with its resolution.

The review runs while the developer builds, so it seldom delays the task. **The leader relays every step**:
- `PLAN_READY T{id}` → spawn the task's reviewer (its Model per role model) in Plan review mode, or `SendMessage` the same reviewer for a later round.
- `PLAN_FAIL` → the round's qc (the table below) fixes the plan; `PLAN_PASS` → `SendMessage` the qc that holds the plan: "PLAN_PASS T{id}: write the specs"; it writes them as drafts and reports `PREPARED T{id}`.
- The agents kept are the last ones: the qc of the last plan round is the task's qc from then on ("QC T{id}" goes to it), and the reviewer of the last plan round is resumed for the task's review (dev-team Phase 4 step 2) instead of a fresh one; agents replaced by the ladder are retired.
- Plan rounds are counted in the plan's Review log only, never in the task's Rounds column, and never mark the task `blocked`.
- The developer's `DONE` before `PLAN_PASS`: the code review starts once the reviewer has returned its plan verdict, and qc's run waits for `PLAN_PASS` and the drafts; the task never runs qc on an unreviewed plan. **Rounds climb the model ladder until the plan is approved — nothing is left open**:

| Round | qc that writes or fixes the plan | reviewer |
|---|---|---|
| 1 | the task's Prepare-mode qc | the task's reviewer |
| 2 (after one `PLAN_FAIL`) | a fresh qc on `opus`, briefed with the plan and every open point | the same reviewer, on the changed cases only |
| 3 (after two) | a fresh qc on `fable` when the run's Fable policy allows it (`ai-dev-team:dev-team` → `references/fable.md`), else `opus` | the reviewer on `opus` (a fresh one when the first ran on `sonnet`) |

Still `PLAN_FAIL` after round 3 → **adjudication**: one fresh `reviewer` (on `fable` when the policy allows it, else `opus`) rules on each open point against the spec. A valid point is fixed by the round-3 qc and confirmed by the adjudicator on that point alone; an invalid one is closed in the Review log and in `decisions.md` with the reason; a point that turns on an ambiguous spec is asked to the user while present, and while the user is away takes the Recommended reading, recorded `confirm-on-return` (dev-team `references/hang-up.md` item 5). Every point ends fixed or ruled out; the plan's status becomes `approved`.

**Changes after approval**: a selector, wait or helper change needs no review. A change of what a case expects, or a case dropped or weakened, sets the status to `re-review` and goes back to the same reviewer (`SendMessage`) before `QC_PASS` — the test oracle is never loosened by qc alone. **Single-verifier tasks** (Verify mode, no reviewer) skip the review: qc writes the plan, checks it against §1 itself and logs `self-check (single verifier)` in the Review log.

## 3. Writing the specs
After `PLAN_PASS`, qc writes one test per case as drafts under `$TEAM_WS/qa-artifacts/T{id}/`, in the suite's layout, while another agent works on the tree (`BASE-50`); the reviewer reviews the drafts in the task's review and runs `$TEAM_BIN/rule-checks.sh e2e-lint -- <draft files>`. Once the review verdict is in and no developer works on the tree, qc copies the reviewed drafts into the suite unchanged (`cmp` each against its draft) — a change made while moving them goes back to the same reviewer. Each test title starts with its case ID (`TC-03 — …`); no test exists without a case. qc runs the drafts in place (red proof, burn-in, the QC run) with a config in the drafts folder that extends the suite's config and points its test folder at the drafts; drafts import the suite's fixtures through a path that resolves from both places (the suite's path alias, or the same relative depth as their target folder), so the copy stays unchanged.
- **Outcome, not clicks**: after each action assert what the user sees and what was saved — reload the page or read it back through the API. A toast alone proves nothing.
- **Page health**: the suite has one shared fixture that fails a test on an uncaught page error, a `console.error` or an unexpected 5xx response; expected ones are listed in the test with the reason. A project without it gets it in the e2e setup task (`BASE-55`).
- **Stable locators, no fixed waits**: `getByRole`, `getByLabel`, `getByText` of user-visible text, or `data-testid`; never `waitForTimeout`, `page.waitFor(<ms>)`, `cy.wait(<ms>)`, `sleep`, a `force: true` click, CSS chains, XPath or `.nth()` on a list whose order the case does not fix; never a focused test (`.only`, `fit`, `fdescribe`, `solo: true`). Wait for a visible condition or a response.
- **Isolation**: each test creates its own data through the API or a fixture with unique names, removes it in teardown (`BASE-30`), and passes alone, in any order and in parallel; sign-in runs once in a setup project and is reused through `storageState`.
- **Evidence on failure**: the suite config keeps a trace, a screenshot and a video of every failed test (`trace: 'retain-on-failure'`, `screenshot: 'only-on-failure'`, `video: 'retain-on-failure'`, or the runner's equivalents).
- Flutter `integration_test`, XCUITest and Espresso follow the same rules with their own tools: keys or semantics labels as locators, `pumpAndSettle` or a wait for a finder instead of a fixed delay, an error hook (`FlutterError.onError`, a failing log line) as the page-health fixture.

## 4. Running them
1. **Red proof** — every new spec is seen failing once with the feature broken: on the final build with the feature's key response replaced by an error or wrong data (`page.route`, the fake adapter, a stubbed service), or on a build of the task's base commit in a worktree outside the shared tree (`BASE-11`). Record each case's red line in the QA report. A spec that stays green with its feature broken is rewritten before it counts.
2. **Burn-in** — on the final code, once, the new and changed specs run three times in parallel (`--repeat-each=3 --workers=2`, or three runs of the runner's equivalent) through `run-heavy.sh`. This repeat of the task's own new specs is not the project's parallel test mode that verdict gate item 5 keeps for sign-off. Any failure is a defect of the spec or of the app, fixed before `QC_PASS`; quarantine (`COST-28`) is only for tests outside the task's diff.
3. **Final run** — the specs run on the final code, and the QA report maps every case to its result and the commit (`BASE-46`).

## Checks
1. **Approved test plan** — every flow a user reaches through a screen has cases in `$TEAM_STATE/test-plans/<feature>.md` with status `approved` from the task's reviewer (or the single-verifier self-check), a Review log row per round and the file kept for the task's commit; the specs in the suite equal the reviewed drafts; each `TC-n` has exactly one test whose title starts with its ID and no test lacks a case; a changed expected result went through `re-review` before `QC_PASS`.
2. **Plain, comparable plan** — the plan follows §1: the template or the structure of the existing plan of a similar feature, one action per step, observable expected results in user words, one point per case, a positive case per criterion and a negative or edge case per edge case and error path of the spec.
3. **Red proof** — every new spec was seen failing once with its feature broken (§4 step 1), and the QA report quotes the red line per case.
4. **Outcome asserted** — each test asserts what the user sees and what was saved (a reload or an API read), not only that an action ran or a toast appeared.
5. **Burn-in** — new and changed specs passed three parallel repeats on the final code (§4 step 2); a failure there was fixed, not quarantined.
6. **Page health** — the suite's shared fixture fails a test on an uncaught page error, `console.error` or unexpected 5xx; each allowed one is listed in the test with the reason.
7. **Stable locators, no fixed waits** — no `waitForTimeout`, `page.waitFor(<ms>)`, `cy.wait(<ms>)`, `sleep`, `force: true` action, focused test (`.only`, `fit`, `fdescribe`, `solo: true`), CSS chain, XPath or unfixed `.nth()` in the specs or their drafts (`$TEAM_BIN/rule-checks.sh e2e-lint`; the guard hook denies fixed waits, focused tests and forced actions in new content).
8. **Isolated tests** — each test creates and removes its own data with unique names, passes alone and in any order, and reuses one sign-in through `storageState`.
9. **Evidence on failure** — the suite config keeps a trace, screenshot and video of each failed test.
