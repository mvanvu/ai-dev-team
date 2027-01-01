# End-to-end quality: test plan, plan review, specs

Applies to every task whose verifier writes or changes end-to-end specs for flows a user reaches through a screen (`BASE-55`): cases are planned in plain words, reviewed before any spec exists, proven able to fail, and run until stable.

## 1. The test plan
The verifier writes it in Prepare mode, from the spec, the plan's contracts and the UI spec, while the developer builds. One file per feature, `$TEAM_STATE/test-plans/<feature-slug>.md`, a team file committed with the task's work.

**Before writing**: list `$TEAM_STATE/test-plans/` and the project's own test-case documents. Follow the structure, case wording and naming of a similar feature's plan when one exists, else the template below.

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

**Clear and plain**: one user action per step; every expected result is something a person can see or read (a text, a value, a count, a page), never "works correctly" or "is handled"; words of the screen and the user, not selectors, components, endpoints or error keys; one case proves one thing. Every `AC-n` a user reaches through a screen has at least one positive case, and every edge case and error path the spec names its own negative or edge case. Case IDs (`TC-n`) are stable: a dropped case keeps its number as `TC-n — removed: <why>`.

## 2. Plan review
Nobody approves their own plan. The **plan's reviewer** is the leader, who holds the criteria; for a high-risk task (dev-team **Model per role**) a second `verifier` in **Plan review T{id}** mode. It reviews the plan before a single spec is written, against §1 and the spec: every criterion and edge case covered, each expected result observable and decided by the spec, nothing the spec does not ask for, the data each case needs and how it is removed. Verdict `PLAN_PASS T{id}` or `PLAN_FAIL T{id}` with the points to change, in a message; the plan's reviewer writes no file, and the plan's author copies each point into the plan's Review log with its resolution.

**The leader answers or relays every step**:
- `PLAN_READY T{id}` → the leader reviews the plan, or spawns the second verifier (`SendMessage` the same one for a later round).
- `PLAN_FAIL` → the author fixes the plan; `PLAN_PASS` → `SendMessage` it: "PLAN_PASS T{id}: write the specs"; it writes them as drafts and reports `PREPARED T{id}`.
- At `PREPARED`, and before any `APPROVED`, the plan's reviewer reads the drafts in full, with their fixture and config, against the plan and checks 1, 2, 4 and 6 to 9 below (`$TEAM_BIN/rule-checks.sh e2e-lint -- <draft files>` for 7), and sends one `## Rule check` row per check; the verifier fixes each `fail`, has it confirmed, and copies the rows as sent into its verdict file.
- Plan rounds are counted in the plan's Review log only, never in the task's Rounds column, and never mark the task `blocked`.
- The developer's `DONE` before `PLAN_PASS`, or a task without Prepare: the code review starts at once and the other criteria are tested; the screen flows wait for `PLAN_PASS` and the drafts. With nothing else left and no plan sent, the verifier writes it and ends its turn with `PLAN_READY T{id}`; after the drafts' check the leader resumes it with "Verify T{id}".

**Two rounds, nothing left open**: round 1 lists every point at once; in round 2 only the changed cases are checked. Still `PLAN_FAIL` → **adjudication**: one fresh `verifier` on `opus` rules on each open point against the spec. A valid point is fixed by the author and confirmed by the adjudicator on that point alone; an invalid one is closed in the Review log and in `decisions.md` with the reason; one that turns on an ambiguous spec is asked to the user while present, and while away takes the Recommended reading, recorded `confirm-on-return` (dev-team `references/hang-up.md` item 5). Then the plan's status becomes `approved`.

**Changes after approval**: a selector, wait or helper change needs no review. A change of what a case expects, or a case dropped or weakened, sets the status to `re-review` and goes back to the plan's reviewer before `APPROVED`; the author alone never loosens the test oracle.

## 3. Writing the specs
After `PLAN_PASS`, the verifier writes one test per case as drafts under `$TEAM_WS/qa-artifacts/T{id}/`, in the suite's layout, outside the project tree while a developer runs (`BASE-50`); each test title starts with its case ID (`TC-03 — …`).
- Once the task is approved and no developer works on the tree, the verifier, told by the leader, copies the drafts into the suite unchanged (`cmp` each against its draft); a change made while moving them goes back to the plan's reviewer.
- It runs the drafts in place (red proof, burn-in, the final run) with a config in the drafts folder that extends the suite's and points its test folder at the drafts; fixture imports resolve from both places (the suite's path alias, or the same relative depth as the target folder).

What a spec must do is checks 4 and 6 to 9 below. Beyond them:
- **Page health** (check 6): a project without the shared fixture gets it in the e2e setup task (`BASE-55`).
- **Locators** (check 7): `getByRole`, `getByLabel`, `getByText` of user-visible text, or `data-testid`. Wait for a visible condition or a response.
- **Isolation** (check 8): data is created through the API or a fixture and removed in teardown (`BASE-30`); sign-in runs once in a setup project.
- **Evidence on failure** (check 9): `trace: 'retain-on-failure'`, `screenshot: 'only-on-failure'`, `video: 'retain-on-failure'`, or the runner's equivalents.
- Flutter `integration_test`, XCUITest and Espresso follow the same rules with their own tools: keys or semantics labels as locators, `pumpAndSettle` or a wait for a finder instead of a fixed delay, an error hook (`FlutterError.onError`, a failing log line) as the page-health fixture.

## 4. Running them
1. **Red proof**: every new spec is seen failing once with the feature broken: on the final build with the feature's key response replaced by an error or wrong data (`page.route`, the fake adapter, a stubbed service), or on a build of the task's base commit in a worktree outside the shared tree (`BASE-11`). Record each case's red line in the verdict file. A spec that stays green with its feature broken is rewritten before it counts.
2. **Burn-in**: on the final code, once, the new and changed specs run three times in parallel (`--repeat-each=3 --workers=2`, or three runs of the runner's equivalent) through `run-heavy.sh` (not the whole suite in parallel, which verdict gate item 5 keeps for sign-off). Any failure is a defect of the spec or of the app, fixed before `APPROVED`; quarantine (`COST-28`) is only for tests outside the task's diff.
3. **Final run**: the specs run on the final code, and the verdict file maps every case to its result and the commit (`BASE-46`).

## Checks
1. **Approved test plan**: every flow a user reaches through a screen has cases in `$TEAM_STATE/test-plans/<feature>.md` with status `approved` from the plan's reviewer, a Review log row per round and the file kept for the task's commit; the specs in the suite equal the reviewed drafts; each `TC-n` has exactly one test whose title starts with its ID and no test lacks a case; a changed expected result went through `re-review` before `APPROVED`.
2. **Plain, comparable plan**: the plan follows §1: the template or a similar feature's structure, one action per step, observable results in user words, a case for every criterion, edge case and error path.
3. **Red proof**: every new spec was seen failing once with its feature broken (§4 step 1), and the verdict file quotes the red line per case.
4. **Outcome asserted**: after each action a test asserts what the user sees and what was saved (a reload or an API read), not only that an action ran or a toast appeared.
5. **Burn-in**: new and changed specs passed three parallel repeats on the final code (§4 step 2); a failure there was fixed, not quarantined.
6. **Page health**: the suite's one shared fixture fails a test on an uncaught page error, `console.error` or unexpected 5xx; each expected one is listed in the test with the reason.
7. **Stable locators, no fixed waits**: no `waitForTimeout`, `page.waitFor(<ms>)`, `cy.wait(<ms>)`, `sleep`, `force: true` action, focused test (`.only`, `fit`, `fdescribe`, `solo: true`), CSS chain, XPath, or `.nth()` on a list whose order the case does not fix, in the specs or their drafts (`$TEAM_BIN/rule-checks.sh e2e-lint`; the guard denies fixed waits, focused tests and forced actions in new content).
8. **Isolated tests**: each test creates and removes its own data with unique names, passes alone, in any order and in parallel, and reuses one sign-in through `storageState`.
9. **Evidence on failure**: the suite config keeps a trace, screenshot and video of each failed test.
