# Decisions

- D31 (05:55): the user decided, after the pros and cons, that everything ported to Rust goes back to Python: the whole tools/ crate with its tests; the bash and PowerShell scripts stay shell.
- D32: no new threat model; SEC-1 to SEC-4 carry over the login and process rules of the last batch, since behaviour stays the same. Why: the user wants speed, and the port adds one new surface only (module lookup, SEC-3).
- D33: tests are ported by sonnet developers: mechanical translation with the Rust tool as oracle.
- D34: a defect found in the Rust code is ported as it is and written down, so equality stays provable; only one that loses a login or a user's file is raised at once.

## Carried over from the last batch
- D4 (21:25, T1): a live session whose account cannot be determined blocks the change, on Windows also any plain claude window. Why: moving a login under a running session can lose it. confirm-on-return
- D12 (22:50): agents never print the environment or the value of a variable; names only. A credential matter of that evening is the user's to settle, outside this repository.
- D14 (23:27, T1): a change of default moves only the Claude login. Sign-ins to MCP servers stay in the shared folder, and ones only the picked account's folder has are added there. Why: they belong to the user's servers, not to the Claude account, and losing them on every change would surprise. confirm-on-return
- D19 (01:35, T1): round 2 takes the narrow fix. A write or delete of a login checks what it replaces right before it acts, under the locks held today; a new account folder is made exclusively; `settle` runs under the swap lock. Not taken: the wider design of the round's first developer (files that trade places, hidden folders, a Windows replace call). Why: it rewrites the move code for a gap of microseconds that Claude Code's own lock already covers, and new code in this place is itself a danger to logins. The gap that stays is written in the notes.
- D26 (04:26, T3): at a "no" or a stop in login, the new login is removed only when, under the swap lock, the shared folder still holds a login of the same Claude account or the folder holds none; otherwise the folder stays, the message says so, exit 1. A stopped sign-in to another account keeps its folder. Why: a kept login costs one extra folder, a deleted one cannot be brought back. confirm-on-return
- D28 (04:26, T4): the later login in a team folder is offered by default and merged by the existing adopt. Why: no new move code (D19), no browser sign-in (D3). confirm-on-return
- D35 (07:12): deny texts keep showing an expanded name from the call's own path, as the Rust tool does (D34); the text goes only to the session that wrote the call.
- D36 (07:39): the Windows exe goes with the other builds (AC-7). Cost: a Windows launcher still open across the update stops at its next account switch and is resumed by hand with `ai-dev-team --resume <session>`. Why: the user wants no binaries in the plugin, and the case ends with the first restart. confirm-on-return
- D37 (07:45): test fixtures that hold comment text are built from constants for the comment marks, since the live guard reads them as comments of the file (a false alarm). The strings at run time are compared with the Rust ones.
- D38 (08:00): one departure from D34 in the guard: a command that begins with a run of slashes sent the search for the run's root into an endless loop, in the Rust tool too; the Python tool ends it. Why: AC-4 (no input may run past the hook's limit).
