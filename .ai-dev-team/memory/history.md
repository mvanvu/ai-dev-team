# Finished batches

- 2026-12-30 — Tokens never reach a tool output (T36, version 1.0.116; workspace still in place)
  Decisions in force: a PostToolUse hook masks tokens in tool output in every session (`tools/team_tool/mask.py`, one source for the hook, `rule-checks.sh mask` and the deny texts); team sessions refuse commands that print process arguments, environments or tokens, because a hook cannot change the output of a failed command; writing a `<masked:…>` marker back into a file is refused in every session. A token goes into a session's environment file as the command that fetches it, never as its value (BASE-21).
  Open for a later update: a failed command nobody refused shows its raw output; `curl -u`, `X-Api-Key` and PowerShell commands; output too large for the reply is saved raw in the session's tool-results folder; a session-env path reached with `..`, or after a `cd` in a bracketed subshell; the marker as a mere search pattern is refused.
  Durations: 16:42 to 17:45, first ETA 17:35; one fix round, one quick pass.
  Trap: a mask over base64 fields breaks images; skip encoded payloads.
- 2026-12-30 — The user's own Chrome: one driver process and one tab per task (T35, version 1.0.115; workspace still in place)
  Decisions in force: BASE-29 and browser-testing.md engine U; the guard refuses a script or inline code that starts `playwright-mcp --extension` itself; the server is started once with `--port` and `--shared-browser-context`, scripts connect to it. No helper script is shipped. Unsure cases pass the guard and are left to `rule-checks.sh raw-tabs`.
  Open for a later update: `raw-tabs` does not list a settings object with a quoted `mcpServers` key; `npx <program> -c '<server command>'` is refused although -c belongs to the program.
  Durations: 15:47 to 16:40, first ETA 16:30; two fix rounds on the reader of scripts. The whole suite takes about 4 minutes in parts side by side.
- 2026-12-30 — The end-of-run clean-up waits for nothing (T34, no version bump; workspace still in place)
  Decisions in force: D45 end-clean runs every step at once, whatever heavy command runs and however fresh a merged worktree's output is; disk --fix during a run and prune-caches keep their waits.
  Accepted: another session still building in the same repository loses its build output and builds again.
  Open for a later update: no test covers the leaked-process step of end-clean while a heavy command runs; a failed delete of a merged worktree's output is printed but not in the exit status.
  Durations: 14:12 to 14:26, no fix round; the whole suite in a row took 7 minutes of it.
- 2026-12-30 — The hold guard also judges final reports, its leftovers are closed (T33, version 1.0.114; workspace still in place)
  Decisions in force: COST-36 as in D44. A mention of run-heavy.sh or the queue excuses only a busy machine. An agent's final report (SubagentHandback, else SubagentStop) that tells of held heavy work is refused once per agent, by one mark file per agent; the second always passes. A sentence about what the guard refuses is cut out and the rest is judged.
  Not built: a check for an agent that waits in silence. Of 625 old reports with something not run, 606 had other reasons, and run-heavy.sh --status shows only the present.
  Still not seen: silent waiting, reports of Workflow agents, a second report, wordings no pattern knows. Still refused although ordinary: a few sentences beside one about measuring, and some about the guard itself; one rewording or resend solves it.
  Trap: every widened excuse opened a hole; each fix is tried with new sentences in both directions, and by a reviewer who did not write it. The installed guard refuses briefs that spell the examples out: name them by file and line.
  Durations: 09:06 to 09:56, two fix rounds and a quick pass; first ETA 09:40.
- 2026-12-29 — Heavy work waits only on the 90 % gate (T32, version 1.0.113; workspace still in place)
  Decisions in force: D44 the gate of run-heavy.sh is the only reason to hold heavy work for the machine's sake, measuring included; speed is measured by alternating the old and the new version under the same load. The guard (COST-36, tools/team_tool/guard/holds.py) refuses such holds in briefs, messages, wake-ups, Workflow scripts, workspace and scratchpad notes and the leader's turn end, in English and Vietnamese. The user dropped a proposal on e2e runs per build, a kept build and .env.test (proposal-e2e.md).
  Open for a later update: the leftovers of the hold guard were closed by T33. verdict-gate qc looks for `## Rule check` while the qc template writes `###`, and does not know SIGNOFF_PASS.
  Trap: before saying that no rule covers something, read the rule files of that subject; a keyword search missed the 90 % rule here. A text guard is tested against real transcripts: the first version missed 18 of 41 real holds.
  Durations: 17:17 to about 18:02, two fix rounds.
- 2026-12-29 — No QR feature and no third-party notices (T31, no version bump; workspace still in place)
  Decisions in force: the user wants no third-party code or notice in the plugin; the phone preview prints an address to type (8-character key), Android pairs with the 6-digit code; code taken from others in future keeps its licence text in a file beside it.
  Open for a later update: test_device_preview.py could reach a real adb where the temp folder is mounted noexec (use the scratch folder alone as PATH). apk and android-code were not tried on a real phone.
  Durations: 13:40 to 13:52, one fix round.
- 2026-12-29 — Findings stay in their task, and the Markdown is shorter (T28, version 1.0.111; T29 and T30, version 1.0.112; workspace still in place)
  Decisions in force: D41 findings are fixed on their task's row in one round, after it only blockers, high security findings and defects of the fix reopen it, the rest goes to one capped leftover batch; the guard refuses a developer for a row that is neither on the board's `Planned:` line nor has an `own row:` note; born rows past a quarter of the planned ones, or 1.5 times the first ETA, are told to the user and only serious rows open from then on; only a major or higher gives QC_FAIL; a hang-up report may list what is known and not built. D42 the Markdown keeps rules, limits, commands and exceptions only; check_plugin holds the new sizes. D43 the COST items only the leader follows stand in leader-budget.md, IDs unchanged; an agent's COST range is in resource-budget.md §6. Wasted space alone is minor, a broken user rule always major.
  Open for a later update: a `Planned:` range counts a split row such as T5a as planned; a late ID written onto that line gets past the guard; a 🏁 line such as "Delete button: you have to confirm first" is still sent back once; the footer label "not via ai-dev-team" says nothing about team mode on or off (the user was asked, no answer yet).
  To measure on the next run: born rows against planned ones, hand-overs per task, the leader's context at the first spawn.
  Trap: /tmp can be tmpfs, where a written file is RAM.
  Sizes: all Markdown of agents and skills 575 KB to 511 KB, dev-team SKILL.md 72 KB to 51 KB, resource-budget.md (every agent reads it) 40 KB to 26.5 KB.
  Durations: 09:32 to 10:12 for T28, 09:51 to 10:20 for T29; 10:52 to 11:10 for T30b; one fix round each. The user finds this far too slow: a few small changes should take 5 minutes, and the ETA of an hour was padded. Final suite and push of 1.0.112: 11:14 to 11:18. The whole suite takes about 2.5 minutes in eight parts at once, 3 in six parts (test_scripts2 is the longest), 7.5 in a row. Downloading an update takes about 6 seconds.
- 2026-12-25 — Heavy commands start by live load, no computed slot count (T27, version 1.0.110; workspace still in place)
  Decisions in force: a heavy command waits only while CPU or projected RAM is over 90 % (AI_DEV_TEAM_MAX_LOAD); with nothing heavy running it always starts; starts are 10 s apart; its RAM need is the measured peak of its own last 5 runs plus 20 %, else build_gb, else 1.5 GB; a failed or killed run only raises that need; jobs keep about 2 GB of the memory cap each; AI_DEV_TEAM_SLOTS is an optional strict ceiling; heavy_min_free_gb is gone; the `slot n/m:` lines of --status keep their format, rule-checks.sh reads them before it deletes build output.
  Open for a later update: work of docker or a running Gradle daemon is not in a command's peak; macOS keeps the old formula (not run there); a session on an older version ignores the 10 s spacing; a new worktree or a changed file list has no recorded peak yet.
  To measure on the next run: waiting time per hour in run-heavy.sh --status (before: 88 min waited, 107 min run, at 32 to 57 % CPU).
  Trap: MemoryHigh under a command's need with no swap stalls it until the timeout instead of killing it.
  Durations: 17:55 to 19:10, two fix rounds.

- 2026-12-25 — Only the user's own prompts switch a mode (T26, version 1.0.109; workspace still in place)
  Decisions in force: text of agents, other sessions, background results and scheduled wake-ups is recognised by its opening or by the wake-up call in the transcript; a missing transcript counts as the user's; channel text counts as the user's; a typed command equal to the newest wake-up changes nothing, the user is told and adds a word.
  Open for a later update: what the hook really gets in its prompt was never captured, the shapes come from transcripts; a wake-up from before a clear, of another session's cron or of a subagent counts as typed; a user who pastes a report holding the word still switches a hotfix on.
  Durations: 15:36 to 15:55, two fix rounds.
- 2026-12-25 — Less repeated work and fewer hand-overs (T23 to T25, version 1.0.108; workspace still in place)
  Decisions in force: the proof set runs once per round on final code and is cited afterwards (COST-23); no jobs side by side, inside a heavy slot either; test runners by bare name under xargs -P stay allowed; developers hand over at 290k, refused again at 330k, everyone else at 250k; only the agent ai-dev-team:developer gets the higher limit.
  Dropped after critique: a result cache in run-heavy.sh, one guard run shared by several tasks, a check of every background script, line ranges named by the leader, an index of rule headings.
  Open for a later update: one constant for the four write tools in rules.py; tools under xargs through an sh -c wrapper are denied; fan-out is slow on thousands of heredocs that never close. Not run on macOS or Windows.
  To measure on the next run: context at the first edit and hand-overs per task (before: 157k, 43 of 71 developers). Oversized tasks are not solved by this, only split at the second hand-over.
  Durations: 14:06 to 15:35; the whole suite takes 6 to 14 minutes with the load of the machine.
  Trap: two time-bound tests (test_accounts_watch, the linear case of test_guard_tree) failed under load and passed on a quieter machine.
- 2026-12-25 — The plugin's tool is Python again, no binaries (T5 to T22, version 1.0.107; workspace still in place)
  Decisions in force: D31 Python 3.9 or later, standard library only; D34 defects of the old tool were kept and are listed here; D36 an open Windows launcher stops at its next account switch; D38 a run of slashes no longer loops for ever in the guard.
  Open for a later update: a browser script written into a qa-artifacts folder that does not exist yet passes unchecked; half a surrogate pair in a reply is skipped when tokens are counted; test_scripts2_browser.py fails to load under a user id without an entry in the user database; built inputs of 100 KB can still end at the 8 s limit and pass; Windows paths over 260 characters. Never run on Windows, macOS or Python 3.9 itself.
  Durations: planned 3 h 20 min, took about 2 h 40 min (05:58 to 08:40). A module of 2,000 lines is one developer's context; comparisons with the old tool found what reviews alone would not have.
  Trap: several agents' comparison runs at once overload the machine (2 workers, 3 minutes each).
- 2026-12-25 — The default account is the login of the shared Claude folder (T1 to T4, version 1.0.107; workspace_20261225-0557)
  Decisions in force: D4 a session of unknown account blocks a change; D14 server sign-ins stay in the shared folder; D19 narrow fixes only, the small gaps are accepted; D26 a dropped login goes only while its account is held elsewhere; D28 a later login in a team folder is offered by default.
  Open for a later update: a leftover account-<n> folder skips two checks; equal rows in the default menu; no test for the hint in hooks/accounts.tsx; login with an API key helper and no login file; an automatic switch onto a copy with the same spent quota. Never run on Windows or macOS.
  Durations: planned about 2 h, took about 8.5 h (fix rounds on rare races, 5 to 20 min of slot queue per run). Next time: fix the release scope before the first review, review beside the queued runs.
  Trap: account tests look at every Claude process of the machine, so two runs of them at once break each other.
