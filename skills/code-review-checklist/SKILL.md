---
name: code-review-checklist
description: "Checklist, severity anchors and output format for reviewing a code diff: correctness, edge cases, contracts, errors, tests, maintainability, N+1 performance; adversarial verification of findings. Used by the verifier. Not for security audits or UI QA."
---

# Code review checklist

## Determine scope
- Task review: the task's own whole diff with the `## Files read` list (`ai-dev-team:dev-team` → `references/rule-packs.md` §7). Branch/PR review: `git diff <base>...HEAD`.
- Reuse (`BASE-16`): anything the task added that the project already had (`$TEAM_STATE/capabilities.md`, a search by name) is a finding: `major` when it duplicates logic that must stay in one place (access checks, money, validation), else `minor`.
- Test, lint and build results come from the task notes; do not rerun them or proof scripts (`COST-23`). Failing output, or missing output not produced on asking, is a `major` finding.
- Read the notes' `## Failure cases` against the diff: a case that applies but is marked `n-a` or missing, with the defect present, is a finding plus a `COST-31` fail.

## Rule check
Check the rules `ai-dev-team:dev-team` → `references/rule-packs.md` §2 gives the task and return the `## Rule check T{id}` table (§7; rerun a rule's script when §9 lists one). Without a `Rules` column (branch/PR review), pick the packs from "Applies when". Severity of a failed rule: `ARCH`, `LIST`, `LIFE`, `QUERY` and `BASE-2`/`BASE-9` are `major` or higher; `COMPACT` is `major` when content can overflow or clip and `minor` when it only wastes space; untruncated pagination is `minor`. Any `major` fail means `CHANGES_REQUESTED`.

## Checklist (in priority order)
1. **Correctness**: does the code do what the spec/acceptance criteria say? Trace one realistic input end to end.
2. **Edge cases**: empty, null, boundaries, duplicates, concurrency, partial failure, time zones.
3. **Contract conformance** (`BASE-2`): read both sides in the diff; the full comparison is `ai-dev-team:qa-verification`'s boundary check.
4. **Error handling**: errors are not swallowed; user-facing errors are meaningful; resources are released.
5. **Tests**: critical logic and failure paths covered; tests assert behaviour, not implementation; a test on a shared or demo database asserts on the field it means (name and value), never on a bare auto-increment id or substring in page output that another row can share.
6. **Maintainability**: follows repo conventions; no dead code the diff created, needless abstraction, speculative option or duplication of existing utilities (`BASE-1`, `BASE-56`); older dead code is a note, not a finding.
7. **Performance**: query count must not grow with row count: no query or request per row, relations and aggregates by eager loading / keyed batch / grouped query, set-based bulk writes, a query-count test for each list, export and bulk path (`references/query-performance.md` §4, pack `QUERY`; always when the diff touches data access; an N+1 on a list or bulk path is `major`). Also unbounded loops/queries, missing pagination, heavy work on hot paths or the UI thread.
8. **Security**: on a security smell the brief's checklist does not cover, load `ai-dev-team:security-review-checklist` and check it in the same pass.

## Finding format
```
[severity] file:line — title
Scenario: <input/state> → <wrong result>
Fix: <concrete suggestion>
```
Severity: `blocker | major | minor`. No blocker or major: the part passes the review (a standalone review: `APPROVED`, else `CHANGES_REQUESTED`). A re-check lists a non-reopening finding (`COST-30`) as `- leftover: …`, without holding approval.

**Severity anchors**: judge by what a user would hit, not by the size of the fix.
- `blocker`: data loss or corruption, a security hole, the build or main flow broken; a race window that can overwrite or delete a concurrent writer's data, however small, unless a stress test racing a writer against the operation many times loses nothing.
- `major`: the task's feature does not work, or fails silently, in a state a user can reach. That includes:
  - edits dropped on retry or replaced by an old value when a refresh arrives; a screen or list that keeps its old value instead of the server's answer; an action that silently skips part of its work;
  - a queue that grows without bound; a timeout or connection not released on one of the paths;
  - text or a control that overflows or is clipped at a size or theme the app supports; tiles or cards of one grid that stretch or squash between widths, or a changed golden image nobody compared with the old one (`COMPACT-12`, `GOLDEN-1`);
  - a control that stays stuck or disabled, or a page that stops updating, after a normal navigation (Back, a reload, the back/forward cache); a redirect or retry loop with no user action;
  - a script or step that restarts or stops services outside its scope; a contract mismatch;
  - a missing test for a changed behaviour; a test whose name says the opposite of what it asserts; a test-parallelism or timeout setting that breaks `BASE-42`.
- `minor`: no change in behaviour a user can see: naming, structure, a defensive check for a caller that does not exist yet, style.

A visible UI defect the developer calls a trade-off or "known limit" is still filed, with the cost of each fix; the user decides it (`ai-dev-team:dev-team`, Phase 2 step 4). A one-line fix can still be `major`; a `minor` or "note" with "never", "lost", "silently", "stuck", "loop" or "stops working" in its scenario is mis-filed. In design QA of built UI, a screen that still has a `major` finding does not pass.

## Structured output (workflow)
```json
{ "findings": [ { "title": "", "file": "", "line": 0, "severity": "blocker|major|minor", "scenario": "", "fix": "" } ] }
```

## Adversarial verification
When asked to verify a finding: actively try to refute it (read surrounding code, callers, guards, tests). Return `confirmed` only if the failure scenario is reachable; `refuted` if a guard or invariant prevents it; `uncertain` otherwise. Always give the reason.
