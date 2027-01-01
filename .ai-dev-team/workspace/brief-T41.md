# T41 — a leader's start and every agent's start cost far fewer tokens
Repository /home/rainy/DEV/ai-dev-team (the plugin itself). Conventions as in brief-T39.md. No commit, no version bump. The user's order: solve the re-reading of context and cache at the root; a session had used over half of its room before any work.

Measured (workspace/qa-artifacts/SPEED, `tok.py`, `start.py`; weighted by price, 8 leader sessions of one real project): a leader opens at 43 to 45k tokens and stood at 143k two minutes later, before its first result, against a hand-off limit of 250k; it then hands off after 54 to 183 calls and the next session pays again. The target "first brief within ~30k tokens after this skill loaded" (hand-off.md §2 item 5) is enforced by nothing. That start: this skill 50 KB, path and hand-off references 16 KB, board 29 KB although `board-open` prints 16 KB, notes of the next row 29 KB, resume note and user rules 10 KB, hang-up and Phase 0 details 10 KB, briefs 12 KB, gates 9 KB. Cache reads (calls times context) are the largest share of most sessions, above writes. Sub-agents open at 21k (reviewer) to 38k (developer, qc).

Requirements
- REQ-1 One command prints all a light start needs, bounded (about 12 KB): paths, caps, upstream, plugin, open rows, newest resume note, user rules, next step. Build on `board-open` in rule-checks.sh. hand-off.md §2 then asks for that one call.
- REQ-2 Guard: a team leader that has not spawned an agent in this session and has grown more than ~40k tokens since the skill loaded is refused one call, once: brief the next row now, let the agent read the rest. Same style as context_nudge (tools/team_tool/guard). Planning, profiling and research routes pass.
- REQ-3 skills/dev-team/SKILL.md keeps what every turn needs, about 30 KB; text used on one route or event moves to the existing reference that owns it, with a one-line trigger. No rule is lost: list each moved block with its new place. Lower its size budget in tools/check_plugin to match.
- REQ-4 The same look at agents/*.md and the skills each role loads at its start: name what is loaded and not used, move or cut it, give before and after in bytes.
Tests in tools/tests for REQ-1 and REQ-2. Notes: .ai-dev-team/workspace/04_dev_T41.md. Report under 20 lines with before and after numbers, DONE T41, SPLIT T41 or BLOCKED T41.

# Split, written after T44 was approved
T41 = texts (REQ-3, REQ-4, the text of REQ-1). T47 = code (REQ-1 command, REQ-2 guard), after T46 is merged.
Shared contract: `rule-checks.sh light-start <repo>` prints, in at most about 12 KB: the paths as one export line, caps, upstream, plugin version, the open rows, the newest `resume:` note, the user rules, the next step. hand-off.md §2 asks for that one call instead of its separate steps and still says where a full Phase 0 is needed.

## T41 (developer, opus, medium)
- Worktree wt-t41, branch task/t41 from task/t44 (85f6a18, holds T43 up to 4552b2d and T44). Files: skills/** without scripts and the workflow, agents/**, and of tools/** only the size budgets in tools/check_plugin/docs.py. Notes only in the main tree's workspace.
- Prove first: which parts of skills/dev-team/SKILL.md (50,391 bytes) every leader turn needs, as a table of sections with bytes, use and new place. If about 30 KB cannot be reached without a rule being unseen at the moment it is needed, say what size can and why; do not force it.
- REQ-4 covers agents/developer.md, agents/verifier.md and what each mode loads at its start (implementation, qa-verification, code-review-checklist, security-review-checklist, rule packs read whole): bytes before and after per role and mode.
- Moved text goes to the reference that owns the subject, never to a catch-all file; the line that stays names the moment to read it. Rules on what never to do stay. Notes hold a table `## Moved blocks` (block, old place, new place, trigger line).
- Leftover of T44: rule-packs.md BASE-46, a passed part is tested again after a change to a server part, schema or data it uses (now "whose answers it shows", which fits only a screen).
- Count the bytes of a light start and of a first brief before and after: more file reads must not eat the gain.
- Checks: `python3 tools/check_plugin`, `claude plugin validate .`; no test suite.

## T47 (developer, opus, medium)
- The command above on top of `board-open`, tests in test_scripts_board.py or a new test_scripts file; the guard nudge of REQ-2 in the style of `context_nudge`, limits taken from tools/team_tool/guard/compact.py, no fixed hand-over sizes.
- Second leftover of T44 for T41: skills/dev-team/SKILL.md (near line 100) and skills/qa-verification/references/e2e-quality.md (near line 57) say a verifier edits no project file "while another agent works"; contract and guard say while a developer runs.
- For T47, two minors of T46 (details: review-T46.md, `## Round 1`), in tools/team_tool/guard/rules.py: R1 near line 2048, a prepare verifier whose brief opens with the `export` line counts as verifying (skip such lines before the mode word); R2 near line 2088, a plan's reviewer told to read the drafts counts as verifying (a message without a mode word keeps a plan, threat, final, audit or sign-off mode).
