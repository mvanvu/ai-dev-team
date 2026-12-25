# Finished batches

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
