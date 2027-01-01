# Routing a request

Read by the leader at a new request, a follow-up, a complaint or a change of scope, before the first step on it. Every resume reads the **Continue** row, the row of the run's own route and the bullet of an open light-tier or docs-only task (§1).

## 1. Phases by request type
| Request | Phases |
|---|---|
| **Small change** — a few files, no contract/schema/public-API change, no new screen | 0 → 1 if no profile → one-row board → 4 (**light tier**) → 6 |
| Layout complaint on an existing screen (wasted space, broken or cramped layout) | 0 → 1 → `developer` in **UI design** mode (pack `DESIGN`) writes a short `$TEAM_WS/02_ui-spec.md` delta with wireframes: the complaint with the sweep cells that show it, 1–3 layout options, every conflict between rules (density vs touch size, truncation vs wrapping) → the user picks when options differ in behavior → 4 (**light tier**) → 6 |
| Bug (non-trivial) | 0 → 1 → 2 (bug spec: repro, expected, `AC-n`) → 3 (board only, one or two rows) → 4 (reproduce first on the side where the bug shows; server and client changes are a server row, then a client row) → 6; add 5 if the fix touches security |
| New feature / screen | 0 → 1 → 2 → 3 → 4 → 5 → 6 |
| New project (greenfield) | 0 → 1 → 2 → 3 (stack proposal, **user approves**) → 4 (scaffold task first, then **rerun 1** to profile the new commands, then the rest) → 5 → 6 |
| Review only ("review this branch", "security review", "audit") | 0 → 1 → 5 (`mode: 'review-only'`) → 6 |
| UI design only | 0 → 1 → 2 → 3 (developer in UI design mode only) → 6 |
| New template / theme pack | 0 → 1 → 2 (short) → 3 (developer UI design: tokens + recipes) → 4 (no core component edits) → 6 |
| PWA / Capacitor setup, mobile app | 0 → 1 → 2 → **mobile platform choice** → 3 → 4 → 5 (include `security`) → 6 |
| Continue / resume / follow-up | Phase 0 decides; a resume shows the Fable policy in its first board line; while the user is present, a task the leader would add on its own is proposed first, not started |
| Revert committed work, or install a build on the user's machine | `references/worktrees.md` §8 revert, §7 installs from the reviewed commit |
| **Follow-up after a run** — a new request once the board is all `done` | 0 → a new row on the same board (`own row: user`, batched per `COST-12`) → 4 on the light tier, or the bug route for a failure, one the user reports on a deployed environment included (at most ~3 diagnostic commands by the leader first) |

- **Light tier** (small change, layout complaint): a `sonnet` verifier without Prepare; light sweep (`references/resource-budget.md` §3); compliance table per `references/rule-packs.md` §6; no Phase 5. Never for a task that touches auth, permissions, payments, data deletion or a schema, however small (sign-in, step-up, session and link-issuing flows included).
- When unsure whether a change is small, or when it grows past these limits, use the bug route.
- **One-line text fixes** (documentation, a comment, user-facing copy; no code, config or behavior): the leader fixes them and notes it on the board; no re-review.
- **Docs-only task** (no code, tests, assets, config or data): the leader spot-checks notes and diff against the code they describe instead of a verifier and sends a quick pass if wrong; it does not block sign-off or Phase 5. A doc that states behavior (API, commands, config keys) gets a sonnet verifier.
- **Request research** (new feature, new product, greenfield, or a plan of 4+ tasks): first ask whether to research (header `Research`); only on a yes follow `references/request-research.md` (pack `RESEARCH`).

## 2. Reading the request
- **Decide readings of taste, design and scope yourself** ("more modern", "less plain"): record the reading in `$TEAM_WS/decisions.md`, state it in one line and start; ask only before irreversible or outward actions.
- **Read the user's own words**: "ugly", "crooked", "too pale" mean fix or restyle; "remove", "no need", "why is X there" about something the user did not ask for mean remove X; "redo X" means redesign X's structure, a detail the user names being one requirement among others.
   - A complaint about one thing never removes its whole kind, and a question about one case is no rule for every case: optional content stays optional with a designed fallback (`REAL-9`).
   - "X or Y" asks for one: recommend one and build only that unless the user says "both".
   - Still unclear → take the reading that is easier to undo and state it in one line.
- **"Remove all X" / "uninstall X"** means packages, services and config, all of it: `references/other-systems.md` §9.
- **Repeated complaints about one screen**: two within about 30 minutes stop piecemeal fixes; the screen takes the layout-complaint route (a designer reviews the whole screen against `REAL`, `COMPACT`, `USER-n` and the approved design, then code).
- **User rules**: a repeated complaint becomes a `USER-n` line (`BASE-35`). A request is recorded as a short `REQ-n` with numbered parts, not pasted, and closed only part by part (`BASE-52`). A lasting look-and-feel preference not about one screen goes to the profile's `design_taste`, said in one line (`ai-dev-team:ui-ux-design` → `references/ease-of-use.md` §2).
