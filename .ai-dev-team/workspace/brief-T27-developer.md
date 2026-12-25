# T27: heavy commands start by live load

User's request (translated): "The formula for measuring run slots is unreasonable. It must not be fixed; it must be based on the system's current resources. Only when resources are loaded up to 90 % should a command stop and wait for its turn." The user approved the design below (D39 in decisions.md).

Evidence: 8 threads, CPU 32 to 57 % busy, RAM 55 % used, yet both computed slots were full and callers waited 88 minutes within one hour.

## Required behaviour (skills/project-profiling/references/run-heavy.sh)
1. No computed slot count where /proc is readable. A queued command starts when no other heavy command runs, or when CPU busy share (from /proc/stat, about 10 s average, iowait counted as idle) is under 90 % and projected RAM is at or under 90 % of total. With nothing else running it starts at once, without waiting for a CPU sample.
2. Projected RAM = used (MemTotal - MemAvailable) + the newcomer's need (build_gb of local.md, else today's default) + for every running heavy command max(0, its need - what its scope uses now; the full need when that cannot be read). The holder's need is recorded where other callers can read it.
3. Starts are serialised machine-wide, with about 10 s between two queued starts, so waiters do not all count the same free capacity. A holder that dies must never leave the start lock or a reservation behind.
4. Jobs inside the command: from the threads free at its start, at least 2; all usable threads when nothing else heavy runs. Memory cap: from 90 % of total minus used minus reservations, never under max(build need, 4 GB); heavy_max_gb still overrides. The exit 137 message stays true. Export the job count to the command (AI_DEV_TEAM_JOBS) so profile commands of tools that ignore the usual variables can use it.
5. Fast lane: gated on RAM only (not CPU), with the existing count of live fast runs kept.
6. The 90 is one setting, AI_DEV_TEAM_MAX_LOAD. AI_DEV_TEAM_SLOTS stays as an optional ceiling with no default (containers, cpusets, tests). Decide what heavy_min_free_gb still means (it feeds MemoryHigh and the cap too): remove it or keep it as a user override, and document the choice once. Disk and I/O gates stay.
7. Queue: arrival order. A small command may pass a head waiter held back only by its RAM need, for a bounded time, after which the head is served first; no caller may starve. Remove ageing code the new rule makes dead.
8. `--status` keeps `slot <n>/<m>: <owner>` for every holder and `slot <n>/<m>: free` in the forms rule-checks.sh greps (its disk, end-clean and prune-caches commands delete build output when they see no holder). It also shows CPU and RAM % against the threshold and why the first waiter waits. Keep the ALARM line.
9. Sessions still on the older version share the lock files: keep the <lock>.N files and the 3-line ticket with a numeric third field, so neither version misreads the other or runs on a held slot.
10. Without /proc (macOS) today's formula stays; without flock, one command at a time as today.
11. Readings need a test override (for instance a directory in place of /proc), so no test depends on the load of the machine.

How you build it is yours to choose; prefer the smallest change to the present lock, ticket and status code.

## Rule text that changes with it
skills/dev-team/references/resource-budget.md §2, COST-34 and COST-36; skills/project-profiling/SKILL.md step 7, the portable/machine fields and the local.md template; skills/dev-team/SKILL.md (Resource budget, Phase 0); references/team-paths.md; any other mention found by grep for heavy_slots, heavy_workers, AI_DEV_TEAM_SLOTS and "slot". Rewrite in place, same rule IDs, one source per rule, plain wording. max_agents and max_verifiers keep their formula.

## Tests (first red, then green), in tools/tests/test_scripts2_heavy.py
Under 90 %: a third and fourth command start beside two running. CPU at or over 90 %: waits, starts when it falls. RAM projection with a reservation: waits. Nothing running at 100 % load: starts. Two waiters at once: spaced. A killed holder frees its reservation. Small passes big, then big is served. Fast lane under CPU load. The optional ceiling. No /proc: old formula. `--status` lines still seen by rule-checks.sh disk and end-clean with a holder on a slot number above 2. Fix existing tests whose meaning changed; drop only those whose behaviour no longer exists and name each.

## Limits
- Read .claude/CLAUDE.md first; its conventions apply (English files, BASE-6 comments, no project names, no version bump).
- Other sessions on this machine use the live queue. Tests and trials use their own AI_DEV_TEAM_LOCK in a temporary folder; never touch, stop or clear the machine's lock, its log or a process you did not start.
- No commit, no push, no bump. No new dependency.
- Run related test modules that do not depend on each other as separate tool calls side by side; no `&`, no `xargs -P`. The leader runs the whole suite once after review.
- Checks at the end: `python3 tools/check_plugin`, the related modules (test_scripts2_heavy, test_scripts_clean and others that call run-heavy.sh), `bash -n` on the script.

## Report
Notes in $TEAM_WS/04_dev_T27.md: what changed per file, decisions taken, commands with trimmed output, `## Rule compliance`, `## Self-review`. End with `DONE T27` or `BLOCKED T27` and at most 20 lines of summary.
