# Task board

| ID | Task | Owner | Files | Depends | Rules | Status | Rounds | QP |
|---|---|---|---|---|---|---|---|---|
| T1 | Tool: move a login into the shared Claude folder, crash-safe, with live-session checks (security) | be | tools/src/accounts/*, tools/tests/accounts.rs | - | AC-1..AC-12 (tool part), SEC-1..SEC-3 | done | 3 | 0 |
| T2 | Launchers use the new commands for default and login; docs (security) | be | scripts/ai-dev-team, scripts/ai-dev-team.ps1, tools/tests/scripts.rs, tools/tests/accounts.rs, README.md, .claude/CLAUDE.md, skills/project-profiling/references/run-heavy.sh, tools/src/accounts/mod.rs and swap.rs (settle, D17), tools/src/accounts/live.rs (ended processes, D18) | T1 | AC-1, AC-4, AC-6..AC-12, SEC-1 | done | 3 | 0 |
| T3 | Checked removal of the dropped login of login (N1), last look before a never-signed-in folder goes (N3) (security) | be | tools/src/accounts/mod.rs, tools/src/accounts/swap.rs, scripts/ai-dev-team, scripts/ai-dev-team.ps1, tools/tests/accounts.rs, tools/tests/accounts_swap.rs | T1, T2 (relaxed: their code is frozen, T3 closes their open finding) | AC-5, AC-10, AC-12, SEC-1..SEC-3 | done | 0 | 0 |
| T4 | A team folder with the later login of the shared account: one menu entry, offered by default (N2) (security) | be | tools/src/accounts/mod.rs, tools/src/accounts/swap.rs, hooks/accounts.tsx, tools/tests/accounts.rs, tools/tests/accounts_swap.rs | T3 (relaxed: works in its own copy of the tree made from T3 frozen code) | AC-4, AC-5, AC-10, SEC-2 | done | 1 | 0 |

## Notes
- 21:05 phase0: upstream ✓ (up to date) · tree ✓ (clean) · machine 8 threads, about 5 GB free RAM
- 21:05 T1 single-verifier: the repository's rules name the reviewer (opus) as verifier; behaviour is proven by cargo tests on temporary folders, since real logins may not be touched
- 21:09 T1 scope: AC-11 and AC-12 added, both asked for by the user
- 21:12 approved by the user: commit and push T1 to master once it is done (review passed, checks green), with the bin/ build and one patch version bump; then tell the other sessions
- 21:21 push: over HTTPS with gh switched to the repository owner's account (done, left there as the user asked)
- 21:21 Windows launcher: read and review only, no PowerShell run; the report says so
- 21:21 fable: auto
- presence: present (/iam-back, 05:27)
- hand-off: ready (21:21)
- T1 handed over at the context limit; a fresh developer continues from 04_dev_T1.md, round count unchanged
- T2 single-verifier: as for T1, one opus review of T1 and T2 together plus cargo tests
- 22:39 parallel: T1 ∥ T2 — files disjoint; T1 only waits for its last target check, its tool commands are settled; T2 writes first and needs no slot until T1 is done
- 22:48 T1 and T2 interrupted by an account switch, resumed with the same developers
- 22:50 held for user: the credential matter of D12 (D12)
- 23:10 T2: its developer is at 242k tokens and ended its turn with full notes; a fresh developer continues T2 from 04_dev_T2.md once T1 is done (round count unchanged). tools/src is mutated on purpose while T1 red group 5 runs: nobody reads or builds it until T1 is done
- 23:22 T1 DONE gate: accepted; BASE-21 stays fail (D12, held for user). known-red until T2: launcher_names_menus_restarts_and_moves, launcher_stops_a_blocked_claude_on_a_switch, run_heavy_slot_count_ignores_the_callers_cpu_affinity (session environment)
- 23:22 parallel: review of tools/src/accounts ∥ T2 — T2 does not edit tools/src
- 23:27 T1 review: CHANGES_REQUESTED, 6 major and 8 minor. Round 1 goes to a fresh developer (the last one was at 225k tokens) in a copy of the tree outside the repository, since T2 compiles tools/src here; the files come back once T2 is done
- 23:34 T1 round 1: extras, remove, absorb exit 1 for a config folder inside the state folder; accepted, T2 told to stop tidy on it
- 23:40 T1 round 1 handed over at the context limit, code written, not compiled; a fresh developer continues it (still round 1)
- 23:41 T2 DONE gate: accepted (accounts 56 passed; full suite green before the last launcher change, runs again after the T1 merge); review starts
- 23:46 T2 review: CHANGES_REQUESTED, 1 major and 3 minor; round 1 to a fresh developer (the last one was at 227k tokens)
- 00:22 T1 round 1 DONE gate: accepted, 15 items fixed; copy back swap.rs, mod.rs, tests/accounts_swap.rs from the copy, then re-review
- 00:23 (superseded by the last resume note) hand-off
  Run: next step is one fresh developer for T2 (opus, high), then the re-reviews, then the release. User is away (/hangs-up), fable auto. Everything is uncommitted in the working tree on master. Commit and push are approved for when review and tests pass; gh is switched to the owner's account and stays so. No stack, no worktrees. No profile or local.md was written (small run on the plugin itself); the commands are in .claude/CLAUDE.md.
  T1 (review, round 1 done and accepted): the fixed files are NOT in the tree yet. Copies: qa-artifacts/T1/swap.rs.round1 and mod.rs.round1 go to tools/src/accounts/, accounts_swap.rs.round1 to tools/tests/accounts_swap.rs. The T2 developer copies them (the leader may not write project files). Waits for: that copy, then a fresh reviewer (opus, high) for the round 1 diff against qa-artifacts/T1/{swap,mod}.rs.round0, findings in qa-artifacts/T1/review-round1.md (15 items), results in 04_dev_T1.md under Fix round 1. BASE-21 stays fail (D12).
  T2 (fix, round 1 written, not reported): 04_dev_T2.md under Fix round 1, findings in qa-artifacts/T2/review-round1.md, launcher before the round in qa-artifacts/T2/fix1/. Six new tests were red on the old launcher; in fix1/green.log 29 tests are ok and launcher_updates_the_plugin_only_on_update_and_hands_off hung for 20 minutes (stopped by this restart). The developer was at 209k tokens, so a fresh one goes on from the notes.
  Hang evidence: the launcher sat in wait at scripts/ai-dev-team line 555; its only child left was the watch-limit process, started in the same second, alive and sleeping, SIGTERM neither ignored nor blocked in it. Likely cause, not proven: the kill on line 554 reached the forked child before its exec, where bash held a handler for SIGTERM because an EXIT trap is set (new in this change, line 523), so the signal was lost; it needs a claude that ends at once. The fix must hold for real use too: a launcher that never returns after claude ends. Check the watch_switch child for the same race.
  Next brief for T2 (scope scripts/ai-dev-team, .ps1, tools/tests/accounts.rs, scripts.rs, README.md, .claude/CLAUDE.md, plus the T1 copy; rules AC-1..AC-12, SEC-1, BASE-1, 3, 4, 5, 6, 9, 21, 51, COST-26): copy the T1 files, reproduce and fix the hang with a test, finish the round 1 report and table, then one full cargo test, check-plugin outside run-heavy.sh (only bin/SOURCE_HASH may fail), claude plugin validate, claude --plugin-dir . plugin details ai-dev-team. Keep the brief's hard limits: real logins are never touched or read, tests on temporary homes with fake tokens; never print the environment (D12); no cargo outside run-heavy.sh.
  Then the re-review of both tasks (opus, one reviewer may take both), neutral brief per .claude/CLAUDE.md. For T2 look at: the login path that moves files with mv out of a signed-out named account (scripts/ai-dev-team about lines 340 to 349: a stop between the two moves), and the .ps1, which is only read, never run (the user chose that).
  Release after both pass: re-check that scripts/ai-dev-team prints no credential file; commit 1 the locale fix (skills/project-profiling/references/run-heavy.sh and its test in tools/tests/scripts.rs), commit 2 the accounts change with its tests and docs, team files with it (never qa-artifacts); then scripts/build-tools.sh, version 1.0.107 in .claude-plugin/plugin.json, commit, push to origin master over HTTPS; then ListAgents and tell the other local sessions (.claude/CLAUDE.md, last item). A push the guard refuses while away goes to held for user.
  Only in this context: Docker for PowerShell was declined by the user. One account (the user was told which) failed its sign-in and needs /login. The build slots are shared with other projects, waits of 10 to 20 minutes are normal; those processes are never stopped. Decisions D4, D8 and D14 are confirm-on-return.
  Report to the user must say: Windows and macOS were never run, a real login was never moved, a claude started during the change is not seen, the older defects fixed on the way (tidy, locale, settle).
  held for user: the credential matter of D12 (D12).
  First ETA given: about 23:00; last one: about 02:45.
- 00:25 resumed light: upstream ✓ (up to date) · plugin ✓ (1.0.106 current) · stack n-a · caps 3 developers, 4 verifiers, 2 slots
- 00:25 spawn T2 round 1 continued: developer, opus, high, dev 1/3, disk 79 GB; copies the T1 round 1 files into the tree first
- eta: ~05:15 (T1 round 3 04:30, re-check 04:45; basis: small fix, slot queue, whole suite, build and push 30 min)
- 00:28 T2: hang cause proven by its developer (a TERM between fork and exec is lost while bash has an EXIT trap); settle in the tool added to its scope (D17), T1 has no agent running, so no overlap
- 00:42 T2: live.rs added to its scope for ended processes (D18)
- 00:56 T2: 9 mutations each caught by their own test, accounts green without one; live.rs test red on the old check; whole suite and hang counts running. Its developer is at 243k, a handover is near
- 01:11 T2: whole suite green (269 tests), hung launcher runs 1 of 900 before and 0 of 900 after; its last re-run waits for a slot, then the report
- 01:17 T2 round 1 DONE gate: accepted (whole suite green, four more account runs green); no developer runs, tools/src and scripts are frozen for the reviews
- 01:17 spawn re-review T1 round 1 and re-review T2 round 1: reviewer, opus, high, verifiers 2/4, disk 77 GB; diffs in qa-artifacts/rereview/
- 01:22 T2 re-review: CHANGES_REQUESTED, 1 blocker (a hand-made sign-in overwritten between check and write in renew_folder, in T1's code too), 2 minor, 1 uncertain; round 2 waits for the T1 verdict, one developer for both
- 01:23 verdict gate T1: ✓ · T2: ✓ (both round 1 re-checks, CHANGES_REQUESTED)
- 01:23 T1 re-review: 1 blocker (N1, park can overwrite a login that settle just renamed into place), 6 minor
- 01:23 spawn T1 round 2 and T2 round 2 together: one developer, opus, xhigh, dev 1/3, disk 77 GB; one developer since both blockers are the same class in the same files
- 01:35 round 2 handed over at the context limit, both blockers proven red, no fix written; split: T1 (tool) and T2 (launchers, texts), D19 narrows the fix
- 01:35 parallel: T1 ∥ T2 — files disjoint (T1: tools/src/accounts/*, tools/tests/accounts_swap.rs; T2: scripts/ai-dev-team, .ps1, README.md, tools/tests/accounts.rs, tested in a copy of the tree)
- 01:35 spawn T1 round 2: developer, opus, high (not xhigh: the last one spent its context on thinking) · T2 round 2: developer, opus, high · dev 2/3, disk 77 GB
- 01:47 T1 round 2 handed over at the context limit: narrow fix and tests written, nothing compiled; spawn its successor: developer, opus, high, dev 2/3, disk 77 GB, told to compile first and read little
- 01:57 T2 round 2 DONE gate: accepted (69 account tests green in its copy with T1's sources of 01:49; runs again in the tree after T1); its files are frozen
- 01:57 spawn T2 re-review round 2: reviewer, opus, high, fresh (the last one was at 215k), dev 1/3, verifiers 1/4, disk 77 GB
- 02:12 verdict gate T2 round 2: ✓ · CHANGES_REQUESTED, 1 major (a closed terminal leaves the dropped login behind), 1 minor accepted as D21
- 02:12 spawn T2 round 3, escalation: one fresh developer, fable (policy auto, case 1: two failed rounds), high, dev 2/3, disk 77 GB
- 02:32 T2 round 3: fix written, 0 of 80 and 0 of 120 runs left a folder (bash 5.2); its test run waits for a slot, new due time 03:05
- 02:35 T1 round 2: stress on the new tool lost 2 of 1500 with a writer that ignores Claude Code's lock; its developer proves whether that is only the gap D19 accepts, and checks that the old binary is really the old code
- 02:37 tools/target held a deliberately broken tool at about 01:59-02:11 and 02:27-02:36 (T1's mutations); account test runs from the tree in those windows do not count, T2 checks its own; the whole suite runs on a clean build before the release
- 02:38 leader at 255k tokens: hands off once T1 and T2 have reported (their commands still run), before the re-reviews
- 02:41 T2 round 3 (fable) DONE gate: accepted; 70 account tests green in its own build, 0 of 80 closed terminals and 0 of 120 second signals leave a folder; bash 3.2 not run. Its re-review starts after the hand-off
- 02:57 T1: code written, waits in the slot queue behind 5 callers for the old/new stress comparison
- 02:57 spawn T2 re-review round 3: reviewer, opus, high, fresh, dev 1/3, verifiers 1/4, disk 75 GB; started before the hand-off since T1 waits anyway
- 03:08 T2 re-review round 3: APPROVED, no findings, bash 3.2 and 5.2 walked; verdict gate T2: ✓ (the script counts line 6, the earlier major the verdict lists as resolved; read and accepted). Open for done: --test accounts in the tree with T1's final code (whole suite before the release)
- 03:18 T1: tests green, old and new tool built apart; its stress runs are the last step and wait for a slot
- 03:33 T1 round 2: old tool loses 167 of 500, new 0 of 1500, 0 of 3000 with Claude Code's lock respected; code frozen (sums in qa-artifacts/rereview/T1-round2.sums), its developer only runs the last checks and writes the notes
- 03:33 spawn T1 re-review round 2: reviewer, opus, high, fresh, dev 1/3, verifiers 1/4, disk 75 GB; started before the DONE report to use the queue wait, any code change afterwards voids it for that part
- 03:38 verdict gate T1 round 2: ✓ · CHANGES_REQUESTED, F1 blocker, F2 major, F3 minor; its developer stopped (checks on code that changes now are void), nothing runs
- 03:38 resume: hand-off on this machine
  Run: next step is T1 round 3, then its re-review, then the release. User is away (/hangs-up), fable policy auto. All work is uncommitted in the working tree on master. Commit and push to master are approved by the user for when review and tests pass; gh is on the owner's account and stays so. No stack, no worktrees, no profile (small run on the plugin itself; commands are in .claude/CLAUDE.md). Caps 3 developers, 4 verifiers.
  T1 (fix, round 3, not started): escalation, one fresh developer, model fable, effort high. Brief content is ready in qa-artifacts/T1/brief-round3.md; send it with the Brief skeleton's fixed lines, absolute paths and a report time. It also touches one line in each launcher (T2's files), so nobody else works on them. After its DONE: diff against qa-artifacts/T1/round3-before/, then a fresh reviewer (opus, high) for that diff, output qa-artifacts/T1/rereview-round3.md. If a blocker or major is still open after round 3: T1 is blocked and the user is told, nothing is released.
  T2 (review, round 3): APPROVED without findings (qa-artifacts/T2/rereview-round3.md), launchers walked on bash 5.2 and 3.2. Done as soon as --test accounts passes in the tree with T1's final code. The one launcher line of T1's F1 is reviewed with T1.
  Release after both: whole suite on a clean build of the final code (only if T1's developer has not run it on exactly that code); check that scripts/ai-dev-team prints no credential file; commit 1 the locale fix (skills/project-profiling/references/run-heavy.sh with its test in tools/tests/scripts.rs), commit 2 the accounts change with tests and docs (.claude/CLAUDE.md, README.md, scripts, tools) and the team files (.ai-dev-team without qa-artifacts, .task-base, local.md: the ignore file covers them); no AI attribution. Then scripts/build-tools.sh, version 1.0.107 in .claude-plugin/plugin.json, commit, push to origin master over HTTPS. Then ListAgents and tell the other local sessions (.claude/CLAUDE.md, last item). A push the guard refuses goes to held for user. Before the final report: digest entry in .ai-dev-team/memory/history.md with its line in MEMORY.md, and end-clean --fix.
  Only in this context: tools/target may hold a mutated tool only if a copy of the crate builds there; copies need a CARGO_TARGET_DIR of their own. TMPDIR is never set for run-heavy.sh. qa-artifacts/round2/tool/race.log is void, races.log counts. The wider design in qa-artifacts/round2/design.md is refused (D19). Developers ran out of context by reading everything first: tell them to read the findings and the functions they name only. Other projects hold the slots, waits of 10 to 45 minutes are normal; their processes are never stopped. Docker for PowerShell was declined by the user.
  Decisions to confirm on return: D4, D8, D14, D22; taken while away: D13 to D23.
  Report to the user must say: Windows and macOS were never run; a real login was never moved; a claude started during the change is not seen; the gap of D19 with the counts of D23 (an earlier message said 0 lost, which holds only with the lock or an empty folder); D21 and D22 for Windows; the restart loop was not run on bash 3.2; the older defects fixed on the way (tidy, locale, settle, a launcher that hung after claude ended, watchers that outlived it); Fable was used for T2 round 3 and T1 round 3 (escalation); one account failed its sign-in and needs /login (D11).
  held for user: the credential matter of D12 (D12).
  First ETA given: about 23:00; last one: about 05:15.
- 03:39 resumed light: upstream ✓ (up to date) · plugin ✓ (1.0.106 current) · stack n-a · caps 3 developers, 4 verifiers, 2 slots; the tree equals round3-before
- 03:39 spawn T1 round 3, escalation: developer, fable (policy auto, case 1: two failed rounds), high, dev 1/3, disk 73 GB; T2 waits for T1's final code (shared launcher files); slot queue in ALARM from other projects, this run has one caller only
- 03:55 T1 round 3: root cause found (two logins of one account count as the same login, so the later one can be dropped), fix and tests written, its test run waits for a slot; its developer is at 229k, notes requested, a handover is near
- 04:10 T1 round 3: code complete, notes complete for a successor (State for a successor in 04_dev_T1.md); red and related runs queued 16-19 min behind other projects, left in place since a new run would go to the end of the queue. Its developer (245k) hands over once they end; the successor does steps 2-9 of its open list
- eta: ~06:30 (T1 round 3 05:40, re-check beside its whole suite, build and push 30 min; basis: about 20 min queue per heavy run)
- 04:13 T1 round 3 handed over at the context limit: code complete and compiling, 9 of 10 new tests red on the old code for the right reason; spawn its successor: developer, fable (same case, same round), high, dev 1/3, disk 73 GB. The launcher lines beyond one each are accepted (tidy must exit 1 when a folder stays)
- 04:13 spawn T1 re-review round 3: reviewer, opus, high, fresh, dev 1/3, verifiers 1/4, disk 73 GB; started before the DONE report to use the queue wait (sums in qa-artifacts/rereview/T1-round3.sums), any code change afterwards voids it for that part
- 04:21 verdict gate T1 round 3: ✓ · CHANGES_REQUESTED, N1 blocker, N2 major, N3 minor; F1, F2 and F3 are resolved
- 04:21 T1 blocked: needs user (three rounds used). T2 blocked with it: N1 sits in both launchers, so its approval no longer covers AC-5 and AC-12. Nothing is committed, built or pushed: the approval holds only for a passed review
- 04:21 its developer only ends the queued proofs and the notes, no whole suite
- 04:25 T1 round 3 closed as blocked: related tests green (70, 71, 3), 10 of 10 new tests red on the old code, Windows and macOS targets compile; whole suite not run on this code
- 04:25 resume: hand-off on this machine
  Run: T1 and T2 are blocked after three rounds, D24. No agent runs. Next step needs the user's yes to a fourth round; without it nothing is changed, committed or pushed. All work is uncommitted on master, the six files equal qa-artifacts/rereview/T1-round3.sums. No stack, no worktrees, no profile; commands are in .claude/CLAUDE.md. gh is on the owner's account.
  Round 4 (one task over both, files of T1 and T2 plus hooks/accounts.tsx for N2): fresh developer, opus, high. Findings: qa-artifacts/T1/rereview-round3.md; approach and traps: 04_dev_T1.md under Next round; hard limits and commands: qa-artifacts/T1/brief-round3.md. Copy the current files to round4-before first. N1: a removal for the dropped login of login, checked under the swap lock, in both launchers and on Ctrl+C. N2: offer the later login in default and group the start menu by account. N3: one more look before a never-signed-in folder is removed. Also set stays=0 before the loop of tidy in scripts/ai-dev-team.
  Open in round 4: does a new sign-in end the earlier login of the same account (then no at the question leaves plain claude with a dead login); a stopped sign-in to another account would keep its folder.
  Then: fresh reviewer (opus, high) for the diff and both launchers, whole suite on the final code, check-plugin, plugin validate and details, and the release as written in the 03:38 note (locale fix as commit 1, accounts as commit 2, build, 1.0.107, push, tell the other sessions).
  Decisions to confirm: D4, D8, D14, D22, D24. D19 calls its gap microseconds; the review measured milliseconds on a debug build for the removal in tidy (92 of 1000 randomly timed sign-ins into that folder lost), no login of a normal run is concerned.
  held for user: the credential matter of D12 (D12); one account needs /login (D11).
- 04:26 D25: the last review's findings run as T3 and T4, one after the other since they share files; the resume note of 04:2x is superseded by the board rows
- 04:26 T3 single-verifier: as for T1, one opus review of T3 and T4 together plus cargo tests · T4 single-verifier: same
- 04:26 spawn T3: developer, opus, high, dev 1/3, disk 73 GB
- eta: ~07:00 (T3 05:10, T4 05:45, review 06:05, whole suite, build and push 06:50)
- 04:33 T3: its test run is queued or running, its developer is at 210k, notes requested
- 04:42 T3: code, tests and notes written, next in the slot queue; T4 waits since it edits the same two source files
- 04:57 T3: N1 and N3 red on the old code (6 launcher tests, 1 unit test), three mutations each caught; one compile slip fixed, the green run on the tree, a repeated red step and the Windows check wait for a slot (13 min so far)
- eta: ~07:20 (T3 05:25, T4 06:05, review 06:25, whole suite, build and push 07:10; basis: the queue)
- 05:09 T3: related tests green on the tree (75, 75, 4); D29 added, one more related run, due 05:40
- 05:12 the user asked for more speed: T3's review starts beside its last confirming run (code frozen, sums in qa-artifacts/T3/review/T3.sums), T4 starts now in its own copy qa-artifacts/T4/tree instead of waiting, and T4's green run and the whole suite become one run. No review or check is dropped
- 05:12 parallel: T3 (frozen) ∥ T4 — own copy, nothing of the tree is written until T3's review is in
- 05:12 spawn T3 review: reviewer, opus, high, verifiers 1/4 · T4: developer, opus, high, dev 2/3, disk 74 GB
- eta: ~06:35 (review 05:35, T4 05:40, whole suite 06:05, build and push 06:30)
- 05:13 scope of the release closed (D30)
- 05:17 release prepared: commit identity mvanvu = push account, gh on it, zig and cargo-zigbuild there. After both reviews: write qa-artifacts/release/approved.sums, then two independent suite parts at once through run-heavy.sh: part.sh A --lib --bins --test accounts --test accounts_swap, and part.sh B --test guard --test scripts; check-plugin beside them; commits, build-tools.sh, 1.0.107, push
- 05:19 T4: code and tests written in 6 minutes, its run waits for a slot; its review starts now on the frozen copy (sums in qa-artifacts/T4/review/T4.sums): reviewer, opus, high, verifiers 2/4, disk 74 GB
- 05:21 check-plugin on the tree: only SOURCE_HASH and one comment (tools/tests/accounts_swap.rs:197, BASE-6 history wording); the comment is reworded at the merge, not under the running reviews
- 05:22 verdict gate T3: ✓ · APPROVED, one minor (M1, a missing test); done once green3.log and windows2.log end green. Older items written down for later (D30): login with an API key helper and no login file (mod.rs:945), Ctrl+C in Test-SignedIn of the .ps1
- 05:23 T3's missing test (M1) and the comment go to T4's developer in the tree (test files only), no new agent: the leader is past 250k tokens and hands off once T4's run and review are in
- 05:23 T3 done: approved, related tests green on the final code (76, 75, 4), Windows check exit 0; M1 is added with T4's merge
- 05:23 verdict gate T4: ✓ · CHANGES_REQUESTED, F1 major (the default marks do not follow the picked login), 4 minor; round 1 to its developer with F1 and F3. F2, F4, F5 and the two older items are written down for a later update (D30)
- 05:23 next after its edits: re-check by the same reviewer on the round's diff, beside the queued run; then the merge, the suite in two parts, commits, build, push
- 05:24 T4 round 1 edits in, its run kept its place in the queue; re-check starts beside it (sums in qa-artifacts/T4/review/T4-round1.sums)
- 05:25 verdict gate T4 round 1: ✓ · APPROVED by reading, the red and green proof come with its queued run; its developer merges qa-artifacts/T4/merge.patch into the tree now
- 05:25 final suite queued in two parts (qa-artifacts/release/A.log, B.log); each prints a hash of the code it ran on, it counts only when that equals the merged code
- 05:26 T4 merged into the tree; approved code hash da8e048decd5da82
- 05:30 suite part A on the merged code: 164 passed, 1 failed (a_kill_while_a_change_is_finished_or_undone_loses_no_login) because T4's own run beside it had started its fake session of an unknown account, process 242534 in both logs; D4 refuses then by design. Runs of the account tests never go side by side; part A runs again alone as A2
- 05:30 T4: its own green stage had reused an old binary and does not count; its tests are green in A.log on the merged tree; only F1's red proof runs again
- 05:31 T4 done: approved, red and green proven (T4/red.log, red1-2.log, release/A2.log); T1 and T2 done with it: their open findings are closed by T3 and T4, account tests green on the merged code
- 05:34 suite part B green on the approved code; commits follow
- 05:37 built for five targets, check-plugin ok, version 1.0.107 committed locally in three commits; not pushed: held for user, the push to master. After it: ListAgents, tell the other local sessions, end-clean --fix, final report
