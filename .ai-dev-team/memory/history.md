# Finished batches

- 2026-12-25 — The default account is the login of the shared Claude folder (T1 to T4, version 1.0.107)
  Decisions in force: D4 a session of unknown account blocks a change; D14 server sign-ins stay in the shared folder; D19 narrow fixes only, the small gaps are accepted; D26 a dropped login goes only while its account is held elsewhere; D28 a later login in a team folder is offered by default.
  Open for a later update: a leftover account-<n> folder skips two checks; equal rows in the default menu; no test for the hint in hooks/accounts.tsx; login with an API key helper and no login file; an automatic switch onto a copy with the same spent quota. Never run on Windows or macOS.
  Durations: planned about 2 h, took about 8.5 h (fix rounds on rare races, 5 to 20 min of slot queue per run). Next time: fix the release scope before the first review, review beside the queued runs.
  Trap: account tests look at every Claude process of the machine, so two runs of them at once break each other.
