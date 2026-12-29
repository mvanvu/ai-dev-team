---
name: code-review-checklist
description: "Checklist, severity anchors and output format for reviewing a code diff: correctness, edge cases, contracts, errors, tests, maintainability, N+1 performance; adversarial verification of findings. Used by the reviewer. Not for security audits or UI QA."
---

# Code review checklist

## Determine scope
- Task review: the task's own whole diff, never the developer's description of it, with the `## Files read` list — `ai-dev-team:dev-team` → `references/rule-packs.md` §7. The notes say what was intended, the diff says what was done.
- Reuse (`BASE-16`): anything the task added that the project already had (`$TEAM_STATE/capabilities.md`, a search by name) is a finding — `major` when it duplicates logic that must stay in one place (access checks, money, validation), else `minor`.
- Branch/PR review: `git diff <base>...HEAD`.

Test, lint and build results come from the task notes; do not rerun them or proof scripts (`COST-23`). Failing output, or missing output not produced on asking, is a `major` finding. Read the notes' `## Failure cases` against the diff: a case that applies but is marked `n-a` or missing, with the defect present, is a finding plus a `COST-31` fail.

## Rule check
Check the rules `ai-dev-team:dev-team` → `references/rule-packs.md` §2 gives the reviewer and return the `## Rule check T{id}` table as §7 of that file sets it (rerun a rule's script when §9 lists one; they are light commands). Without a `Rules` column (branch/PR review), pick the packs from the "Applies when" table. Severity of a failed rule: `ARCH`, `LIST`, `LIFE`, `QUERY` and `BASE-2`/`BASE-9` are `major` or higher; `COMPACT` is `major` when content can overflow or clip and `minor` when it only wastes space; untruncated pagination is `minor`. Any `major` fail means `CHANGES_REQUESTED`.

## Checklist (in priority order)
1. **Correctness** — does the code do what the spec/acceptance criteria say? Trace one realistic input end to end.
2. **Edge cases** — empty, null, boundaries, duplicates, concurrency, partial failure, time zones.
3. **Contract conformance** — request/response shapes, types, nullability and error codes match the design exactly. Contracts are qc's on a task with a qc (`ai-dev-team:dev-team` → `references/rule-packs.md` §2); the reviewer checks them fully only on a task without qc, and still reports a contract defect it reads in the diff.
4. **Error handling** — errors are not swallowed; user-facing errors are meaningful; resources are released.
5. **Tests** — critical logic has tests; tests assert behavior, not implementation; failure paths covered; a test on a shared or demo database asserts on the field it means (name and value), never on a bare auto-increment id or substring in page output that another row can share.
6. **Maintainability** — follows repo conventions; no dead code the diff created, no needless abstraction, speculative option or duplication of existing utilities (`BASE-1`, `BASE-56`); dead code that predates the diff is a note, not a finding.
7. **Performance** — query count must not grow with row count: no query or request per row, relations and aggregates loaded by eager loading / keyed batch / grouped query, set-based bulk writes, a query-count test for each list, export and bulk path (`references/query-performance.md` §4, rule pack `QUERY` — always check it when the diff touches data access, even without a `Rules` column; an N+1 on a list or bulk path is `major`). Also unbounded loops/queries, missing pagination, heavy work on hot paths or the UI thread.
8. **Security** — when the brief does not already include the security checklist and you see a security smell, load `ai-dev-team:security-review-checklist` and check it in the same pass.

## Finding format
```
[severity] file:line — title
Scenario: <input/state> → <wrong result>
Fix: <concrete suggestion>
```
Severity: `blocker | major | minor`. Verdict: `APPROVED` (no blocker/major) or `CHANGES_REQUESTED`. A re-check lists a non-reopening finding (`COST-30`) as `- leftover: …`, without holding approval.

**Severity anchors** — judge by what a user would hit, not by the size of the fix:
- `blocker`: data loss or corruption, a security hole, the build or main flow broken. So is a race window that can overwrite or delete a concurrent writer's data, however small, unless a stress test racing a writer against the operation many times loses nothing.
- `major`: the task's feature does not work, or fails silently, in a state a user can reach — a sound that never plays after a refresh, edits dropped on retry or replaced by an old value when a refresh arrives, a screen that keeps showing its old value instead of what the server answered, a list that never updates, a queue that grows without bound and delays other messages, text or a control that overflows or is clipped at a size or theme the app supports, a timeout or connection that is not released on one of the paths; an action that silently skips part of its work (a "restore all" that leaves some items behind without saying so); a control that stays stuck or disabled, or a page that stops updating, after a normal navigation (Back, a reload, the page restored from the back/forward cache); a redirect or retry loop with no user action; a script or step that restarts or stops services outside its scope; a contract mismatch; a missing test for a changed behavior; a test whose name says the opposite of what it asserts; a test-parallelism or timeout setting that exceeds a CI runner's resources or is not stated for one (`BASE-42`); tiles or cards of one grid that stretch or squash between widths, or a changed golden image nobody compared with the old one (`COMPACT-12`, `GOLDEN-1`).
- `minor`: no change in behavior a user can see — naming, structure, a defensive check for a caller that does not exist yet, style.
A visible UI defect the developer calls a trade-off or "known limit" (wasted space, early wrapping, characters shown as boxes) is still filed as a finding with the cost of each fix — the user decides it, never the reviewer (`ai-dev-team:dev-team`, Phase 2 step 4). A one-line fix can still be `major`; a `minor` or a "note" with "never", "lost", "silently", "stuck", "loop" or "stops working" in its scenario is mis-filed. In design QA of built UI, a screen that still has a `major` finding does not pass.

## Structured output (workflow)
```json
{ "findings": [ { "title": "", "file": "", "line": 0, "severity": "blocker|major|minor", "scenario": "", "fix": "" } ] }
```

## Adversarial verification
When asked to verify a finding: actively try to refute it (read surrounding code, callers, guards, tests). Return `confirmed` only if the failure scenario is reachable; `refuted` if a guard or invariant prevents it; `uncertain` otherwise. Always give the reason.
