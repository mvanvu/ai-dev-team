# Task board

Planned: T5, T6, T7, T8, T9, T10, T11, T12, T13, T14, T15, T16, T17, T18, T19, T20, T21, T22, T23, T24, T25, T26, T27, T28

| ID | Task | Owner | Files | Depends | Rules | Status | Rounds | QP |
|---|---|---|---|---|---|---|---|---|
| T5 | Entry, bin/run, snippets board, close, review, swap (security) | be | tools/tool.py, bin/run, tools/team_tool/__init__.py, tools/team_tool/snippets/{__init__,board,close,review,swap}.py | - | AC-1..AC-3, SEC-1, SEC-3 | done | 1 | 0 |
| T6 | Snippets lint, sessions, procs, plugin; golden-diff (security) | be | tools/team_tool/snippets/{lint,sessions,procs,plugin}.py, tools/team_tool/golden.py | - | AC-1, AC-2, SEC-1, SEC-4 | done | 1 | 0 |
| T7 | Guard, lower half: rt, session, shell, shlex, notes, tabs (security) | be | tools/team_tool/guard/{rt,session,shell,shlex_,notes,tabs}.py | - | AC-1, AC-2, AC-4, AC-5, SEC-1 | done | 1 | 1 |
| T8 | Guard, upper half: rules, entry, comparer (security) | be | tools/team_tool/guard/{__init__,rules}.py | - | AC-1, AC-2, AC-4, AC-5, SEC-1 | done | 1 | 1 |
| T9 | Accounts base: sys, lock, live, clock, watch (security) | be | tools/team_tool/accounts/{sys_,live,clock,watch}.py | - | AC-1, AC-2, SEC-1, SEC-2, SEC-4 | done | 0 | 1 |
| T17 | Accounts commands (mod) (security) | be | tools/team_tool/accounts/__init__.py | - | AC-1, AC-2, SEC-1, SEC-2 | done | 0 | 0 |
| T10 | Accounts swap (1,270 lines without its tests) (security) | be | tools/team_tool/accounts/{swap,rt,lock}.py | - | AC-1, AC-2, SEC-1, SEC-2 | done | 1 | 0 |
| T18 | Unit tests inside the Rust files: swap.rs from line 1270, and the small modules | be | tools/tests/test_swap_*.py, tools/tests/test_units.py | T9, T10, T17 (relaxed: only tests are written; runs that need T9 or T17 wait for them) | AC-6 | done | 0 | 1 |
| T11 | check-plugin | be | tools/check_plugin/* | - | AC-1, AC-2 | done | 1 | 0 |
| T12 | Guard tests, guard.rs lines 1 to 1290 and the support file | be | tools/tests/guard_support.py, tools/tests/test_guard_*.py | T7, T8 (relaxed: names are fixed, only tests are written) | AC-6 | done | 0 | 1 |
| T13 | Guard tests, guard.rs lines 1291 to 3300 | be | tools/tests/test_guard2_*.py | T12 (relaxed: only guard_support.py) | AC-6 | done | 1 | 0 |
| T14 | Accounts tests, accounts.rs lines 1 to 2250 and the support file | be | tools/tests/accounts_support.py, tools/tests/test_accounts_*.py | - (runs against the Rust tool first) | AC-6 | done | 1 | 0 |
| T15 | Script tests, scripts.rs lines 1 to 1900 and the support file | be | tools/tests/scripts_support.py, tools/tests/test_scripts_*.py | - (runs against the Rust tool first) | AC-6 | done | 0 | 1 |
| T16 | Cutover, deletion part: Rust source, bin builds and build script go; whole suite and check-plugin run (security) | be | tools/{Cargo.*,build.rs,src,tests/*.rs}, bin/<target>, bin/SOURCE_HASH, scripts/build-tools.sh, .gitignore | T5 to T22 (relaxed: rehearsal on a copy; the live tree only after the leader's go) | AC-2, AC-3, AC-7, AC-8, SEC-1, SEC-3 | done | 0 | 0 |
| T19 | Guard tests, guard.rs from line 3301 | be | tools/tests/test_guard3_*.py | T12 (relaxed: only guard_support.py) | AC-6 | done | 1 | 0 |
| T20 | Accounts tests, accounts.rs from line 2251, accounts_swap.rs | be | tools/tests/test_accounts2_*.py | T14 (relaxed: only accounts_support.py) | AC-6 | done | 0 | 0 |
| T21 | Script tests, scripts.rs from line 1901 | be | tools/tests/test_scripts2_*.py | T15 (relaxed: only scripts_support.py) | AC-6 | done | 1 | 0 |
| T22 | Cutover, preparation: PowerShell launcher, installers, README, CLAUDE.md, skills and hooks name the Python tool (security) | be | scripts/ai-dev-team.ps1, install.*, README.md, .claude/CLAUDE.md, skills and hooks that name the tool | - | AC-3, AC-7, AC-8, SEC-1, SEC-3 | done | 2 | 0 |
| T23 | Duplicate work: proof set once per round on final code (COST-23, COST-1, COST-2), rule-checks.sh proof-hash / proof-table / fan-out, guard BASE-14 for jobs behind an ampersand and xargs -P over scripts | be | skills/dev-team/**, agents/*, tools/team_tool/guard/rules.py, skills/project-profiling/references/rule-checks.sh, tools/tests/**, README.md, .claude/CLAUDE.md | - | the repository CLAUDE.md | done | 1 | 1 |
| T24 | Fewer hand-overs: developers read less before the first edit, their context limit 250k to 290k | be | session.py and rules.py of the guard, resource-budget.md, dev-team SKILL.md (Brief skeleton, Agent context), agents/developer.md | T23 (same files) | the repository CLAUDE.md | done | 1 | 1 |
| T25 | Guard bug: the leader's Read of a project file is denied as if it were an edit | be | tools/team_tool/guard/rules.py, tools/tests/test_guard*.py | T24 (relaxed: no edits to Markdown files or to T24's lines) | the repository CLAUDE.md | done | 0 | 0 |
| T26 | Guard bug: words in an agent's or another session's message count as the user's prompt (hotfix switched on) | be | tools/team_tool/guard/session.py, tools/team_tool/guard/rules.py, tools/tests/test_guard3_hook.py | - | the repository CLAUDE.md | done | 2 | 0 |
| T27 | Heavy commands start by live load (under 90 % CPU and RAM) instead of a computed slot count | be | skills/project-profiling/references/run-heavy.sh, tools/tests/test_scripts2_heavy.py, tools/tests/scripts_support.py, tools/check_plugin/shell.py, and the rule text that names the slots | - | the repository CLAUDE.md, D39 | done | 2 | 0 |
| T28 | Findings stay in their task: one fix round, one capped leftover batch, a guard on rows added after the build started | be | skills/dev-team/SKILL.md, skills/dev-team/references/{resource-budget,gates,plan-phases,hand-off,test-scenarios}.md, skills/technical-design/SKILL.md, tools/team_tool/guard/**, tools/tests/test_guard*.py, .claude/CLAUDE.md, README.md | - | the repository CLAUDE.md, D41 | done | 1 | 1 |
| T29a | Shorten the reference files T28 does not touch (pwa-headless-ui, ui-ux-design, qa browser testing, audits) | be | skills/pwa-headless-ui/**, skills/ui-ux-design/references/{presets,design-gate,ease-of-use}.md, skills/qa-verification/references/browser-testing.md, skills/technical-design/references/**, skills/security-review-checklist/references/full-audit.md, skills/code-review-checklist/references/** | - | the repository CLAUDE.md, D42 | done | 0 | 0 |
| T29b | Shorten the core files: dev-team SKILL, rule-packs, resource-budget, gates and the other files of T28; lower the size limits of check_plugin | be | skills/dev-team/**, skills/{project-profiling,technical-design,implementation,qa-verification,hangs-up,pause}/SKILL.md, agents/**, tools/check_plugin/docs.py | T28 | the repository CLAUDE.md, D42 | done | 1 | 0 |
| T30a | The two open guard minors: a 🏁 line that describes the product, `Planned: T1, 3` | be | tools/team_tool/guard/**, tools/tests/test_guard*.py, .claude-plugin/plugin.json | T29 | the repository CLAUDE.md, D41 | done | 0 | 0 |
| T30b | Leader-only COST items in a file of their own; shorten the five files left; fixes of the audit of the UI and PWA references | be | skills/**, agents/**, tools/check_plugin/**, README.md, .claude/CLAUDE.md | T29 | the repository CLAUDE.md, D42, D43 | done | 1 | 0 |
| T31 | Remove THIRD-PARTY-NOTICES.md and the QR feature; the phone preview gives the address only | be | THIRD-PARTY-NOTICES.md, skills/project-profiling/references/**, skills/dev-team/**, README.md, .claude/CLAUDE.md, tools/** where they name QR | - | the repository CLAUDE.md | done | 1 | 0 |
| T32 | Heavy work waits only on the 90 % gate: no reserved quiet machine, no asking another session to pause; guard check | be | skills/dev-team/SKILL.md, skills/dev-team/references/{leader-budget,resource-budget}.md, tools/team_tool/guard/rules.py, tools/tests/test_guard_team.py, hooks/hooks.json, .claude/CLAUDE.md, README.md | - | COST-36 | done | 2 | 0 |
| T33 | Close the leftovers of the hold guard | be | tools/team_tool/guard/{holds,rules,__init__}.py, tools/tests/test_guard_holds.py, hooks/hooks.json, .claude/CLAUDE.md | T32 | COST-36 | done | 2 | 1 |

## Notes
- log: 190 earlier notes in 02_tasks-log.md (finished work, superseded resume and eta notes; read it only for the ETA basis or a question about past work)
- 22:50 held for user: the credential matter of D12 (D12)
- 05:58 phase0: paths ✓ · upstream ✓ (fetched, 3 ahead, not pushed) · plugin ✓ (1.0.106 current) · stack n-a · caps 3 developers, 4 verifiers, 2 slots (8 threads, 11 GB available, 77 GB disk) · no profile (the plugin itself, commands in .claude/CLAUDE.md)
- 05:58 held for user: the push of 1.0.107 (three local commits); one account needs /login
- eta: ~09:00 (review of the guard's quick pass and T16 side by side until 08:35, whole suite and last review 08:55)
- 10:43 correction: only T30a runs. The guard refused the T30b developer and the auditor (leader at 324k, past ~320k), so T30b is todo and goes to the next session with brief-T30b.md and brief-T30b-audit.md.
- 10:50 T30a DONE: guard modules 110 OK, check_plugin ok, version 1.0.112 set, uncommitted. Review by the T28 code reviewer (212k, small diff), verifiers 1/6.
- 10:51 T30a review (opus): APPROVED, 2 minors in `offers_work`; the cheap one (RUN_WORD) joins T30b, the other clears by rewording. Committed locally.
- 10:51 resume: hand-off on vu-dev-MS-7D90
  Run: the user wants everything left done now and pushed as 1.0.112, no further question (10:42, D43; the push of the shortened files was approved at 10:14). Version 1.0.112 is already set and committed. Local commits are allowed; master is ahead of origin by the digest and T30a. No worktree, no running agent, no app stack. Tell the user in Vietnamese, short.
  T30b, todo, only task left. Next step, in one message: a developer (opus, medium) on brief-T30b.md, and the audit by a reviewer (sonnet, medium) on brief-T30b-audit.md; both briefs are in this folder. The audit's findings go to the T30b developer by SendMessage and join the same build, no new row.
  Two additions to brief-T30b.md: (1) the developer may also edit tools/team_tool/guard/rules.py and tools/tests/test_guard_hangup.py now, T30a is finished: add migration, delete/deleting and commit to RUN_WORD, so that "The migration is waiting for the user's approval" and "Deleting the old rows: you have to confirm" are sent back in a 🏁 report, test first; also any guard text that names a moved COST item. (2) offers that are product text ("The export format is up to you") stay as they are.
  After its DONE: one fresh opus reviewer on the diff (rule lost or weakened, pointers, who reads leader-budget.md and when, registry and check_plugin counts, the guard change), beside the whole suite in parts, each its own background call through run-heavy.sh: test_guard*.py, test_scripts*.py, test_accounts*.py, test_[su][wn]*.py (372 tests or more in all, about 4 minutes). One fix round with everything, same developer.
  Then: commit, check_plugin and claude plugin validate on a clean clone, push master, ListAgents and a message to each other local session (1.0.112: shorter rules, /ai-dev-team:update, then /reload-plugins, then /ai-dev-team:on continue; a board under way needs its Planned: line), digest entry in memory/history.md with the Edit tool (update the 2026-12-29 entry: 1.0.112, drop "Waiting on the user"), end-clean --fix, 🏁 report with sizes before and after, also what a developer reads.
  Only in this context: the target of 35 to 45 % was set by the leader and is not reachable without dropping rules; do not chase it. The project the user complained about has been closed since 24 December; its steps to go on were given to the user in the message about the 1.0.111 push and only need the version number changed.
  Where to look: D41 to D43 in decisions.md; 04_dev_T28*.md, 04_dev_T29*.md, 04_dev_T30a.md.
- 10:51 phase0 (light, after the hand-off): paths ✓ · upstream ✓ (ahead 3, behind 0) · plugin 1.0.110 loaded, 1.0.111 available (updated after the push of 1.0.112) · stack n-a · caps 8 developers, 6 verifiers (16 threads, 21 GB free, disk 153 GB).
- 10:51 spawn T30b: developer, model opus because rules move between files, effort medium, dev 1/8, disk 153 GB. T30b single-verifier: one opus reviewer after DONE, no app to walk. Audit of the UI and PWA references: reviewer, model sonnet because it is a bounded read, effort medium, verifiers 1/6; its findings join T30b.
- 10:53 audit of the UI and PWA references: 2 major, 1 minor, sent to the T30b developer. Changed by the leader: accessibility failures stay blocker; wasted space stays major (the checklist text the auditor cited does not exist).
- 11:01 T30b DONE (202k at the end): resource-budget 33.6 to 26.4 KB, leader-budget.md 7.8 KB; DONE gate ✓. Correction: the checklist text on wasted space does exist (code-review-checklist line 15), so the leader's rejection was wrong; REAL-12 now says wasted space alone is minor (one-line fix by the leader), a user rule stays major.
- 11:01 spawn T30b review: reviewer, model opus because rules moved and the guard changes, effort high, verifiers 1/6, disk 153 GB; the whole suite runs beside it in four parts.
- 11:04 T30b review (opus): 1 major, 6 minor, verdict gate ✓; the major is in the leader's own one-line fix. Round 1 with all seven to the same developer (202k, small edits). Suite before the round: 7 of 8 parts OK, test_scripts2 still runs.
- 11:08 T30b round 1 DONE (223k). Same reviewer re-checks; whole suite runs again on the final code. The user: updating the plugin is very slow, and a few small changes should take no more than 5 minutes.
- 11:08 T30b re-check: APPROVED, seven findings closed, one leftover minor listed. verdict gate ✓. Committed; the push waits for the suite.
- 11:18 whole suite on the final code, six parts at once: 374 tests, OK (1 skipped), 2 min 57 s for the longest part. check_plugin and claude plugin validate pass on a clean clone. end-clean ok. Pushed to master as 1.0.112; no other local session to tell.
- 13:40 T31 own row: user
- 13:40 T31 opened: the user ordered the file removed and nothing else touched. The MIT text of the QR library has to stay with the code, so it goes beside qr.mjs. route: light tier. No commit or push asked.
- 13:40 T31 single-verifier: one opus reviewer after DONE, as the repository CLAUDE.md asks; no app to walk.
- 13:40 spawn T31: developer, model sonnet because it is a small removal, effort low, dev 1/8.
- 13:43 T31 scope: the user decided to remove everything about QR (13:43); the phone preview stays and gives an address to type. Same developer, same row.
- 13:45 T31 DONE: DONE gate ok (files in scope, proof runs in the notes).
- 13:45 spawn T31 review: reviewer, model opus because a script under references/ changes and it serves files on the network, effort high, verifiers 1/6.
- 13:47 T31 review (opus): CHANGES_REQUESTED, 1 major, 5 minor, verdict gate ok. Round 1 with all six to the same developer (99k).
- 13:50 T31 round 1 DONE, DONE gate ok; the same reviewer re-checks the new diff.
- 13:51 T31 re-check: APPROVED, six findings closed, one new minor listed in the digest. verdict gate ok. Uncommitted: the user was not asked for a commit or push yet.
- 15:21 T31 commit and push to master approved by the user; version stays 1.0.112.
- 17:17 T32 own row: user
- 17:17 route: light tier
- 17:17 T32 opened: the user ordered the fix now. Two sessions held their tests and measuring for each other for about two hours although the machine had room; the 90 % rule existed and was not followed. No commit or push asked.
- 17:17 T32 single-verifier: one opus reviewer after DONE, as the repository CLAUDE.md asks; no app to walk.
- 17:17 spawn T32: developer, model opus because the guard changes, effort medium, dev 1/8.
- 17:17 T32 scope: the user wants the guard strict. Added to the brief: brief files and notes, ScheduleWakeup prompts, the Stop check, Vietnamese wordings.
- 17:21 proposal on qc's e2e per batch and one total run on the same build (user, 17:20): critique by a reviewer, model opus because it judges conflicts between rules, verifiers 1/6. Nothing is built before the user answers; T32 goes on.
- 17:24 the user extends the e2e proposal: the e2e build stays usable for a manual retest through a launcher command; test variables prepared beforehand in a git-ignored .env.test. Same reviewer critiques the extension; still waits for the user's answer on the whole proposal.
- 17:25 e2e proposal final: proposal-e2e.md, waits for the user's yes.
- 17:26 the user dropped the e2e proposal (proposal-e2e.md). Nothing waits on the user.
- 17:26 T32 commit and push to master approved by the user. Order: DONE gate, opus review beside the whole suite, fixes, version 1.0.113 (the guard ships), commit, push, message to the other local sessions.
- 17:35 T32 DONE, 122 guard tests ok by its report. Spawn T32 review: reviewer, model opus because hooks/ and the guard change, effort high, verifiers 1/6; the whole suite runs beside it in parts.
- 17:38 T32 review (opus): CHANGES_REQUESTED, 4 major, 6 minor, verdict gate ok. T32 round 1/3 with all ten: a fresh developer, model opus because the guard changes, effort medium (the first one is at 217k); brief-T32-round1.md. dev 1/8.
- 17:53 T32 round 1 DONE (replay of 138 calls: 46 refused, 0 missed, 0 wrongly refused by its report; version 1.0.113 set). The same reviewer re-checks, the whole suite runs on the final code.
- 17:55 T32 re-check: CHANGES_REQUESTED, nine of ten closed, 1 new major (a stated gate reading or queue is refused), 4 minor. T32 round 2/3 to the same developer, model opus, although at 221k: a small edit in the file it just wrote, and the user waits. Guard suite 126 OK on the round 1 code.
- 17:57 T32 round 2 DONE (15 red first, then green). The reviewer re-checks the diff; guard suite runs on it.
- 17:59 T32 re-check round 2: APPROVED, two new minors listed in the digest; verdict gate ok. Suites on the final code: guard 126 OK; accounts, scripts and the rest 273 OK (1 skipped) on round 1, unchanged by round 2. T32 done; commit and push 1.0.113.
- 18:00 T33 own row: user
- 18:00 route: light tier
- 18:00 T33 single-verifier: one opus reviewer after DONE, as the repository CLAUDE.md asks; no app to walk.
- 18:00 resume: hand-off on vu-dev-MS-7D90
  Run: 1.0.113 (T32) is pushed, master = origin. The user asked why the guard's leftovers were not fixed; they had ordered the guard strict and the task finished, then committed and pushed. T33 closes them. No agent runs, no stack.
  Next: developer (opus, medium) on brief-T33.md; then an opus reviewer beside the suite in four parts through run-heavy.sh (guard, scripts, accounts, rest; about 4 minutes); fixes; version 1.0.114; commit; push to master (the user's order for the resource task covers it); message to the other local sessions; digest (rewrite the T32 entry's Open line); end-clean --fix; report.
  The user wants it fast, small changes in about 5 minutes: hold the round to the five items. The e2e proposal is dropped, do not raise it.
  To the user: Vietnamese, short, plain; say what is still not caught and why.
- 18:01 phase0: light start · paths ✓ · upstream ✓ (1 ahead: the board commit, not behind) · plugin ✓ (1.0.113 downloaded, session runs 1.0.112 until a reload) · stack n-a · caps 8 developers, 6 verifiers (16 threads, 20 GB available, 147 GB disk)
- 18:01 T33 spawn: developer, model opus because the guard changes, effort medium; brief-T33.md. eta: ~18:35
- 18:05 resume: pause on vu-dev-MS-7D90
  Run: paused by the user while T33 was starting. 1.0.113 (T32) is pushed; master is 1 commit ahead (the board commit "Open T33"). Uncommitted: only team files (board, decisions.md, 04_dev_T33.md). No code changed, no agent runs, no stack, no worktree. The user is annoyed that 1.0.113 went out with leftovers and wants all five items done fast.
  T33: in progress, round 0, no code yet. Next: a fresh developer (opus, medium) on brief-T33.md, told to read 04_dev_T33.md first; rules BASE, COST, COST-36, the repository CLAUDE.md, D44, D37; task base 8ff6a5a79a9a2be41949d43680e7d49af17cd66a. It reports as soon as it is done and runs the guard tests, check_plugin and plugin validate.
  Beside it the leader runs the tests outside the guard: python3 -m unittest discover -s tools/tests -p 'test_[!g]*.py' through run-heavy.sh (stopped at the pause, no result). At DONE one opus reviewer, fixes, then version 1.0.114 only when all five items are closed, commit, push to master (the user's order for the resource task covers it), message to the other local sessions, digest (rewrite the T32 entry's Open line), end-clean --fix, report.
  Plugin: 1.0.113 is downloaded on this machine, the paused session ran 1.0.112. The e2e proposal is dropped, do not raise it.
  To the user: Vietnamese, short, plain; say what is still not caught and why.
- 09:06 phase0: resumed after the pause · TEAM_BIN /home/vu-dev/.claude/plugins/cache/mvanvu/ai-dev-team/1.0.113/skills/project-profiling/references · upstream ✓ (not behind) · plugin ✓ (1.0.113, up to date) · stack n-a · caps 8 developers, 6 verifiers (16 threads, 25 GB available, 146 GB disk)
- 09:06 T33 spawn: a fresh developer goes on from the Paused step of 04_dev_T33.md, model opus because the guard changes, effort medium; the tests outside the guard run beside it. eta: ~09:40
- 09:16 T33 DONE: 130 guard tests OK by its report; the other files 273 OK (1 skipped), run by the leader. Spawn T33 review: reviewer, model opus because hooks/ and the guard change, effort high, verifiers 1/6. eta: ~09:40
- 09:19 T33 review (opus): CHANGES_REQUESTED, 1 major (new pattern refuses ordinary text), 5 minor; verdict gate ok. Round 1/3 with all of them and one wrong refusal the leader met, same developer (183k), its seven points went by message (the guard refused the brief file for its example sentences). eta: ~09:45
- 09:26 T33 round 1 DONE: 133 guard tests OK by its report. The same reviewer re-checks.
- 09:27 T33 re-check: CHANGES_REQUESTED, the six findings closed, 2 new majors (the own-reason excuse too wide in reports; active refusal wording refused), minors; verdict gate ok. T33 round 2/3 with every plausible wording left: a fresh developer, model opus because the guard changes, effort high (the first one is at 239k). eta: ~09:55
- 09:40 T33 round 2 DONE: 133 guard tests OK by its report. The same reviewer re-checks, the leader runs the guard suite beside it.
- 09:44 T33 re-check round 2: APPROVED, 5 minors; verdict gate ok; guard suite 133 OK, run by the leader. Quick pass 1 with the two the reviewer advises and one old gap, same developer (184k). eta: ~10:00
- 09:52 T33 quick pass DONE: 133 guard tests OK on the final code by its report. The same reviewer checks the diff (204k, a short look).
- 09:55 T33 quick pass APPROVED, one minor listed in the report (a text that lists what the guard refuses). T33 done; commit and push 1.0.114.
