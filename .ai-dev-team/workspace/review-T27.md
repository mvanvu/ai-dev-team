# Review T27 — round 1

Verdict: **CHANGES_REQUESTED** (2 major, 5 minor)

## Findings

### 1. [major] skills/project-profiling/references/run-heavy.sh:806-811 — MemoryHigh below the command's need hangs it until the timeout
Scenario: `high = mem_limit - mem_used`, floor 2048 MB, while the cap (line 712-714) is raised to max(need, 4 GB). Whenever RAM free under 90 % is less than that floor, MemoryHigh stands below MemoryMax. With `MemorySwapMax=0` the kernel throttles the command to a standstill: no exit 137, no progress, only exit 124 after 30 minutes and the advice "report it as hung". It holds its slot and its reservation meanwhile.
Reached by: a command started because nothing else runs on a full machine; an aged big waiter that starts once the others drained; a start beside others with 3 to 4 GB left; `heavy_max_gb` above the free RAM.
Evidence, this machine, own lock:
- run-heavy.sh, AI_DEV_TEAM_MAX_LOAD=30 to stand for a full machine, timeout 25 s, need 3 GB, a process that allocates 2.6 GB: `timed out after 25s`. Without the throttle the same process takes 2.7 s (old script, same moment).
- plain scope, 300 MB process, MemoryMax 600M: MemoryHigh 200M, 270M and 290M all hang; 400M ends in 0.2 s. MemoryHigh = MemoryMax = 200M gives a clean 137 in 0.3 s.
The 2 GB floor is older than this task (old gate: available - 4 GB), but it defeats required behaviours 1 and 4, and test_run_heavy_sizes_jobs_and_cap_from_what_is_free_at_the_start asserts it (`MemoryHigh=2048M, MemoryMax=6G`).
Fix: never set MemoryHigh below the cap when there is one, and never below the need when there is none (or drop it: MemoryMax reclaims page cache before it kills). Correct header lines 65-69, the comment at 796-798 and the test values.

### 2. [major] run-heavy.sh:401-405, 603, 690 — a command cut inside a multibyte character breaks `--status` and the queue
Scenario: the ticket keeps the first 80 bytes of the command (`cut -c1-80`). When byte 80 falls inside a character such as `ạ`, sed in a UTF-8 locale cannot match `.*` across the broken byte, so `need_in` returns the start of the line plus the number instead of the number. Then:
- `--status`: `queue_line` puts that text into arithmetic: `line 177: sh: unbound variable`, exit 1. The `queue:` line and the "last 60 min" line with ALARM (COST-34) are missing.
- `waiters_ahead`: `$4 > free` compares as strings, so the waiter counts as held back by RAM and is passed for 2 minutes although it fits.
- the count of later callers is wrong (`$# / 4`).
Evidence: `sh -c 'sleep 0' 'xxx ạạạ…'` waiting on its own lock gives the error above in 2 of 3 paddings (qa-artifacts/T27-review/b_status.py). Paths, test names and `-k` filters in Vietnamese reach this.
Fix: `LC_ALL=C sed` in `need_in` (checked: returns 3072) and use the default unless the result is digits only; that also keeps ticket text out of `$(( ))`. Add a test with a UTF-8 locale.

### 3. [minor] skills/project-profiling/SKILL.md:25 with the table at 76-80 — the examples do not work as the text says
"N … in the table is that variable, single-quoted", but the table rows have no `sh -c`: `run-heavy.sh npx playwright test --workers=N` becomes an empty value (unquoted) or the literal text (quoted). The `test (related)` row runs outside the wrapper, where the variable is not set.
Fix: write the wrapped rows as `sh -c '… --workers=$AI_DEV_TEAM_JOBS'`; keep a plain number in rows run without the wrapper. Say that a `sh -c` command never takes the fast lane.

### 4. [minor] skills/dev-team/SKILL.md:69 — "the reason on its `queue:` line"
`--status` prints one `queue:` line, for the first waiter only. For any later waiter the leader finds no such line, or gives another command's reason.
Fix: "with the reason of the first waiter (`queue:` line)", or the waiter's own stderr line.

### 5. [minor] run-heavy.sh:412-431, 899-906 — RAM of fast-lane runs is not reserved
Up to CPU threads / 2 fast runs can start in the same second, each against the same free RAM, and a queued start does not count what they may still take. On 8 threads that is up to 6 GB uncounted. The brief asks a reservation only for running heavy commands, so this is a limit to accept or to name in the header.

### 6. [minor] tools/team_tool/guard/rules.py:1186-1191 — the guard text no longer covers what the switch does
AI_DEV_TEAM_PROC_DIR now also fakes the load for run-heavy.sh, which the deny text does not say, and the new AI_DEV_TEAM_CGROUP_DIR (hides reservations) is not denied.
Fix: add CGROUP_DIR to the pattern and one clause to the text, with a guard case.

### 7. [minor] run-heavy.sh:65-69 — the header paragraph is broken mid-sentence ("systemd), so the" / "desktop keeps …")
Rewrap it with the fix of finding 1.

## For the leader and the user (no defect: this is the approved design)
On this machine (19.9 GB, need 3 GB) one running command that uses little RAM keeps a full 15 % reserved. Measured in my trials: at 60 % RAM in use a second command was refused ("RAM would reach 91 %"). So two run beside each other up to about 59 % in use, three only below about 44 %; the old rule allowed two whenever 4 GB were available. At the 55 % of the user's complaint a third command would still wait unless the running ones already use most of their need. A measured `build_gb` per project (1.5 GB for stacks that are not compiled) decides whether the user sees the improvement; without one the script counts 3 GB.

## Required behaviours
| # | Result | Evidence |
|---|---|---|
| 1 start gate | met | gates_open 647-669; full_machine test passes; but see finding 1 for what follows the start |
| 2 projected RAM | met | survey 412-431; scope found on the real cgroup path; trial status 55 % -> 71 % |
| 3 serialised starts | met | fd 7 closed before the command runs (946), gates read again under it; spacing test passes |
| 4 jobs and cap | not met | cap and jobs correct, exported; MemoryHigh under the cap (finding 1), so 137 is not reached |
| 5 fast lane | met | 899-917: ram_fits and fast_room only |
| 6 settings | met | max_load, ceiling without default; heavy_min_free_gb removed, documented once (step 7) |
| 7 queue | met, one hole | waiters_ahead 629-642; finding 2 misreads the need |
| 8 --status | not met | slot lines correct (also slot 5, unknown owner); queue and ALARM lines lost in finding 2 |
| 9 mixed versions | met | trial old + new on one lock: both see each other's slots, two at once at most, all four ended with 0 |
| 10 no /proc, no flock | met | read the code and its two tests; not run on macOS |
| 11 test readings | met | every start that depends on load reads the fake folder; the few cases on the real /proc set a ceiling of 1 |

Tests: five run by me (older files, sizes, spacing, high slot, full machine): OK. The three dropped tests cover behaviour that is gone and have replacements. Missing: finding 2; finding 1 is asserted the wrong way round. Bash 3.2: read only, no construct found that it lacks.

## Files read
- skills/project-profiling/references/run-heavy.sh: read (whole file, and the old version for comparison)
- tools/tests/test_scripts2_heavy.py: read
- tools/tests/scripts_support.py: read (diff)
- skills/dev-team/SKILL.md, skills/dev-team/references/resource-budget.md, skills/dev-team/references/team-paths.md, skills/project-profiling/SKILL.md: read (diff and the changed paragraphs)
- Followed: rule-checks.sh status callers, tools/check_plugin/shell.py run_heavy, guard/rules.py CLEAN_SWITCH

## Rule check T27
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | 7 files, all named by the brief |
| BASE-2 | pass | slot lines match the three greps in rule-checks.sh; ticket keeps 3 lines and a numeric third field |
| BASE-6 | pass | `rule-checks.sh comments T27`: no history, long block or name-first; the rest mark traps |
| BASE-7 | pass | no commit after 7e52e9d; version not bumped |
| BASE-8 | pass | no dependency added |
| BASE-9 | fail | ticket text reaches arithmetic unchecked (finding 2) |
| BASE-16 | pass | slot probe, ticket, owner file and log reused |
| BASE-20 | pass | grep: old field names only in the "delete them" line and in tests |
| BASE-21 | pass | no secret in notes or diff |
| BASE-22 | pass | new variables follow AI_DEV_TEAM_* |
| BASE-32 | fail | D39: "jobs and the memory cap come from what is free at the start" holds, but the scope is throttled below that cap (finding 1); every other point of D39 is kept |
| BASE-46 | pass | the notes' runs came after the last script change; my trials ran on the same tree |
| BASE-56 | pass | START_GAP and the two folders serve required behaviours 3 and 11 |
| COST-34 | fail | the ALARM line is lost in finding 2; the rule text itself is consistent |
| COST-36 | pass | rewritten in place, same ID, no conflict with §2 |

n-o: none. Other BASE rules do not apply (no UI, data, schema, container, outside system or rewrite) or are self-attested.

## Round 1

Verdict: **CHANGES_REQUESTED** (1 major, 2 minor, all in the new need estimate; findings 1 to 7 are closed)

### Earlier findings
| # | Result | Evidence |
|---|---|---|
| 1 | closed | replay of my trial (MAX_LOAD=30, 2.6 GB): ends with 0 in 2.0 s, was a hang; no MemoryHigh left; test values corrected |
| 2 | closed | b_status.py: 3 of 3 paddings exit 0 with `queue:` and `last 60 min:` lines; the need read is digits only; test in C.UTF-8 passes |
| 3 | closed | wrapped rows are `sh -c '… $AI_DEV_TEAM_JOBS'`, the unwrapped row has a plain number, fast-lane note added |
| 4 | closed | "with the reason of the first waiter (the `queue:` line)" |
| 5 | closed | fast runs claim first, then count each other (survey 1st loop, fast_room); test passes; older files count 1.5 GB |
| 6 | closed | pattern, text, one denied and one allowed case; test_guard3_final 11 OK; clause in .claude/CLAUDE.md is right |
| 7 | closed | header paragraph rewrapped |

### New findings

**8. [major] run-heavy.sh recorded_need / size_run — one small or failed run replaces a measured `build_gb`, for the need and for the cap**
Scenario: `build_gb: 8`. The first `sh build.sh` fails after 0.5 s (exit 1, peak 1 MB). Every exit code under 124 counts as a whole run, so the need of the real build becomes 256 MB and `proven_mb` too. The next build starts beside others with a cap of 4 GB and is killed with 137, although the project states that it needs 8 GB. Same after five incremental builds followed by a full rebuild. 137 is then reported and not rerun (resource-budget §2).
Evidence (r1_cap.py, own lock, real scopes): no run recorded: "RAM would reach 93 % with the 8192 MB it needs", waits. After one failed run, same load: starts beside the holder with memory.max 4294967296.
It breaks required behaviour 4: the cap is never under max(build need, 4 GB). The test "20 % more, whatever build_gb says" covers the need only; no test covers the cap or a failed run.
Fix: (a) the cap's floor is max(proven need, build_gb when local.md sets it, 4 GB); (b) a run that ended with any code but 0 only raises the need, as a cut run does. Tests: a failed small run keeps build_gb; five small runs keep the cap at build_gb.

**9. [minor] run-heavy.sh watch_peak — peaks shorter than the 1 s pause are recorded at about half**
Evidence: 700 MB held for 0.1 to 0.4 s: recorded 363, 375, 411, 467; held 1.1 s: 704. The 2.6 GB replay was recorded as 1315. The 20 % margin does not cover that; the hard cap still protects the machine. Fix: keep the pause at 0.2 to 0.3 s (one sleep and one awk each), or name the limit in the header.

**10. [minor] run-heavy.sh:29 — `# Env:  AI_DEV_TEAM_LOCK` lost one space and stands out of its column.**

### The new part, checked
- Sampler: outside the scope, so never reported as a leak. Wrapper killed with SIGKILL: slot free at once, helper gone within 1.3 s; only the command itself goes on in its scope, as before. 24 commands of 0 to 1.2 s with different codes: every exit code kept. It adds no delay (`wait -n` returns with the command). Bash under 5, no scope, no cgroup figures: no loop, column 8 is `-`.
- Killed and timed-out runs: codes of 124 and above only raise the need; a kill at the cap records at least the cap; the rerun's cap stays (test passes). The need after a kill makes the rerun wait for that room, so its cap is then at least that need or it runs alone.
- Log: old readers use columns 1 to 7 and `NF >= 7`; lines of 7 columns and malformed values count as not recorded (tested). Trimming keeps the last 500 lines of the machine: a rarely run command falls back to build_gb, which is safe.
- `heavy_max_gb: 0`: no memory limit on the scope; it matches "0 = none" in the template and the header.
- Rule text: §2, step 7, the template and the header say the same thing; no restatement elsewhere.

### At 55 % of 19.9 GB in use
Limit 17890 MB, in use 10932 MB, 6958 MB free under the gate. Worst case, none of the running commands uses anything yet:
| Need of each command | Fit at once | Third starts |
|---|---|---|
| recorded peak 1 GB (1228 MB) | 5 | yes |
| nothing recorded, no build_gb (1536 MB) | 4 | yes |
| `build_gb: 3`, nothing recorded | 2 | no, unless the two already use about 2.3 GB of their 6 |
| recorded peak 4 GB (4915 MB) | 1 | no, as intended |
So **yes, a third ordinary command starts**. Exception to tell the user: in a project whose local.md still says `build_gb: 3`, a command without a record keeps counting 3 GB. That is each command's first run, each new worktree (another directory), and commands whose file list changes every time.

### Files read
run-heavy.sh (whole, again), test_scripts2_heavy.py (new and changed tests), test_guard3_final.py and rules.py (diff), scripts_support.py (diff), .claude/CLAUDE.md (diff), resource-budget.md, project-profiling/SKILL.md and dev-team/SKILL.md (changed paragraphs), brief-T27-round1.md, D40, 04_dev_T27.md Round 1.
Run by me: 7 tests of test_scripts2_heavy, test_guard3_final, trials b_status.py, r1_trials.py, r1_cap.py, spike.py.

### Rule check, changed rows
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | rules.py, its test and CLAUDE.md are named by the round's brief or follow from it |
| BASE-6 | pass | `rule-checks.sh comments T27`: no history, long block or name-first |
| BASE-9 | pass | ticket needs are digits only before arithmetic |
| BASE-32 | fail | D39 as detailed in required behaviour 4 (finding 8); D40 is kept |
| BASE-46 | pass | runs came after the last script change |
| COST-34 | pass | ALARM line present in every padding |

## Round 2

Verdict: **APPROVED**. Findings 8, 9 and 10 are closed; no new finding.

| Check | Result | Evidence |
|---|---|---|
| 8, need | closed | r1_cap.py replayed: after the failed run the build waits "with the 8192 MB it needs", as before it |
| 8, cap | closed | size_run floor = max(4 GB, build_gb, proven need); test_run_heavy_sizes_jobs_and_cap covers five small runs, a failed run and a kill |
| 9 | closed | 700 MB held 0.1 to 1.1 s: 704 recorded in 6 of 6 runs (363 to 467 before) |
| 10 | closed | line 29 is back in its column |
| Sampler cost | fine | 1.6 % of one thread, measured over 10 s; same figure as the notes |
| Wrapper killed with SIGKILL | fine | slot free at once, helper gone after 0.5 s, only the command itself goes on in its scope |
| Only failures (build_gb 8) | right | small ones keep 8192 for need and cap; a 9000 MB one gives 10800 for both |
| Only kills | right | need 4915 after kills at 4 GB, cap floor stays at 1536 (so 4 GB); with build_gb 8 both stay 8192 |
| Mixed | right | ok 1000, kill 6000, fail 2000, ok 900: need 7200, proven 2400; a kill or failure is forgotten after 5 good runs, not after 4 |
| Waits only (75), signals | right | count as nothing recorded |
| Caps rising without end | no | a failed run raises the cap only to 1.2 x what it really held. A child killed at the cap while its parent exits 1 or 0 is still logged as 137 (tried both, systemd 255, OOMPolicy=stop), so it does not raise the cap |

Files read: run-heavy.sh (changed functions and header), test_scripts2_heavy.py (changed tests), 04_dev_T27.md Round 2. Trials: r1_cap.py, r2_mix.py, hi/spike.py, hi/big.py.

Rule check, changed rows: BASE-32 pass (D39 and D40 kept, required behaviour 4 met) · BASE-6 pass (`rule-checks.sh comments T27`: no history, long block or name-first) · BASE-46 pass (run-heavy.r2.sh equals the tree).
