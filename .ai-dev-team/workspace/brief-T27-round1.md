# T27 round 1

Read first: brief-T27-developer.md (required behaviour and limits, all still in force), 04_dev_T27.md (notes of the first developer), review-T27.md (the review, full text of the findings).

## Findings to fix
1. Major, run-heavy.sh:806-811: MemoryHigh below the command's need stalls it until the timeout instead of ending with exit 137. Expected: no command is slowed to a standstill by its own soft limit; one that passes its hard cap ends at once with 137 and the message. The reviewer suggests never setting MemoryHigh below the cap, or dropping it. The header, comment and test values follow.
2. Major, run-heavy.sh:401-405, 603, 690: a command cut inside a multibyte character breaks `--status` (exit 1, queue and ALARM lines lost) and the reading of the need. Expected: every ticket and owner file reads cleanly in any locale; an unreadable need counts as the default. Test in a UTF-8 locale. The reviewer's trial is qa-artifacts/T27-review/b_status.py.
3. Major, raised by the leader from the review's last section: the estimate of a command's need defeats the user's request. With 3 GB per command when build_gb is not set, a machine of 19.9 GB at 55 % RAM in use still refuses a third command, although its commands use far less. Expected:
   - the need of a command comes from what it really used: the wrapper records the peak memory of each run and uses the recent peaks of the same command in the same directory, with a small margin;
   - page cache is not counted as need or as present use (a build that writes gigabytes of files must not look like one that needs them); what is counted for the peak and for "uses now" is the same measure;
   - with no recorded run: build_gb of local.md, else 1.5 GB;
   - a run that was killed at its cap or by the timeout never lowers the estimate;
   - the log keeps its first seven columns, so older versions still read it; a missing or malformed value counts as not recorded;
   - without a scope or cgroup figures the estimate falls back to build_gb, else 1.5 GB.
   Test with fixed figures: 19.9 GB total, 55 % in use, two running commands with a recorded peak of 1 GB: a third and a fourth start; the same with recorded peaks of 4 GB: the third waits.
4. Minor findings 3 to 7 of the review: the AI_DEV_TEAM_JOBS text and rows in project-profiling/SKILL.md, the `queue:` wording in dev-team/SKILL.md, RAM of fast-lane runs (count it when that is simple with the recorded need, else name it in the header), the guard's deny text and AI_DEV_TEAM_CGROUP_DIR in rules.py (with an allowed and a denied case in the guard tests), the broken header paragraph.

Rule text that names the 3 GB / 1.5 GB default or build_gb follows (project-profiling step 7 and the local.md template, resource-budget.md §2), rewritten in place.

## Proof
Each finding: a test that is red before the fix and green after. Then the related modules, `python3 tools/check_plugin`, `bash -n`. Append a `## Round 1` section to 04_dev_T27.md, keep its compliance table current.
