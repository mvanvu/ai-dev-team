# T9 accounts: system helpers, live sessions, clock, limit watcher in Python

## For the other tasks
- `sys_.py` stands (07:26). It has `cwd()`, `abspath(path)`, `realpath(path)`, `is_link`, `unlink_link`, `remove_folder`, `merge_into(src, dst) -> bool`, `alive(pid)`, `parent_pid()`, `write_private(path, text, exclusive)`, `lossy(path)`. Plain Python instead of the rest of `sys.rs`: `lexists` is `os.path.lexists`, `pid` is `os.getpid`.
- All four modules stand (07:30): `sys_.py`, `clock.py`, `live.py`, `watch.py`; their unit checks pass, the comparison with the oracle runs next.

## Names
- As T17 expects them: `live.Live`, `watch.Watch(account, switch, cwd, shared, since, launcher)`, `watch.watch_limit(team, w)`, `clock.now_ms`, `parse_ms`, `reset_clock`. No difference to adapt.
- The watcher restarts itself when the write time of `tools/tool.py`, `team_tool/*.py` or `team_tool/accounts/*.py` changed, held for one poll and the new code loads in a process of its own; otherwise it goes on with the old code and tries again. The test of that (`watch_limit_reruns_itself_on_a_new_binary`) needs a copy of the folder `tools/`, not of one file; `qa-artifacts/T9/life.py` shows how.
- For the cutover: `scripts/ai-dev-team.ps1` lines 26 to 44 and 641 copy the program to `ai-dev-team-tool-<pid>-<ms>.exe` and clean such copies up. Python locks no file it runs, so no copy is needed.

## Work
- Files changed: `tools/team_tool/accounts/{sys_,clock,live,watch}.py` (new); quick pass: `watch.py`, `rt.py`, `bin/run`, `tools/tool.py`
- Tests added: none in the repository (T18 and the account tests carry them). Scratch checks in `qa-artifacts/T9/`: `units.py`, `windows.py`, `live_cmp.py`, `clock_cmp.py`, `watch_cmp.py`, `life.py`; quick pass: `rerun.py`, `whole_folder.py`, `platform_check.py`.

## Places that recognise a process by its command line
Only `live.py` does: a session's program name is `claude`, a noted session's line holds `claude`, a launcher's holds `sh`. `python3 … tools/tool.py accounts …` has the program name `python3`, so it is no session, as `ai-dev-team-tool` was none; its other words (paths, `.claude.json`) are the same as before. The watcher and the launchers find each other by process id. Nothing had to change.

## Commands run + result
- Process entries (`live_cmp.py`, in a container with its own process table, no network, fake logins; `default-check` of both tools): made-up `claude`, `node`, `claude-code` processes with 10 kinds of environment, under launcher shells one and two levels deep, session and launcher notes of live, dead, unreaped and foreign processes.
  `seeds 100 calls 400 different 0`, 326 sessions and launchers named, 48 of them "cannot be told" (D4)
- `clock_cmp.py` (`show` of both tools, 6 time zones, 72 odd stamps and random ones): `stamps 9432 lines different 0`
- `watch_cmp.py` (request, `.auto.json`, quota note, exit code, output, files left): `fixed` 23 cases `different 0`, each with the expected answer; `0 90` random transcripts cut at random bytes, replaced or cleared: `runs 90 different 0`, 44 asked and 46 quiet
- `life.py`: SIGTERM -15 in 2 ms, SIGINT 0, launcher gone 0, launcher ends 0, parent gone: ends; all as the oracle. New code is run in the same process with the same arguments. Transcript of 171 MB: 13 MB of memory at most (oracle 680 MB), 4.2 s of processor time for the first read (oracle 1.8 s)
- `units.py` on 3.12 and 3.14: `Ran 13 tests OK`; `windows.py`: `stamps 3000 ok; alive, users ok` with made-up system calls
- `mutants.log`: a grace turn's end that no longer counts, and a session of unknown account that is skipped, are both noticed (1 of 23, 13 of 60)

## Deviations from the Rust code
- The transcript is read line by line, not as a whole. After a read error in the middle the lines before it count, and the next poll goes on there; Rust read all of it again.
- The watcher compares the write times of all its files, since the code is no longer one file; while one is missing it waits.
- A file moved to another file system is refused when it is a pipe or device; Rust opened it first and could hang.

## Defects of the Rust code, ported as they are
- `live`: a process whose name in `/proc/<pid>/stat` is no UTF-8 is not in the table, so it would not count as a session. Claude Code names itself `claude`, so none of its sessions is hit.
- `merge_into` across file systems: a moved folder gets the default mode, not its own; files keep theirs.
- `watch`: after `/clear` the last line of the old conversation still counts; an API error there can be weighed against the silence of the new transcript. It asks for a switch only with the quota at 90% or more.
- `watch`: a transcript replaced by a shorter one is not read until it outgrows the old length.

## Known limits, not fixed
- Finding 1 (Windows without the long path setting): a path over 260 characters is not opened. The watcher does not find such a transcript, and `merge_into` ends with an error on such a file; nothing is lost.
- Finding 2 (Windows): while the watcher reads a session note, a rename onto it is refused for that instant, since Python opens files without delete sharing. Whether Claude Code tries again was not checked.
- Finding 3, what remains: files of two versions that load together but do not fit each other when a function runs are not noticed. The files must also have stood still for a poll and while they were tried.
- A new version that never loads is tried again every second poll (4 s), one short start of Python each.

## Not proven
- After the quick pass `live_cmp.py` (container) was not run again: `live.py` is unchanged, and `rt.load` gives the same as before on 14 odd texts.
- The refused platform was run with a made-up `sys.platform`, not with a Python of Cygwin or MSYS2.
- Windows and macOS were not run: their calls are proven only against made-up answers (`windows.py`) and, for macOS, the texts of the `ps` lines (`units.py`).
- Python 3.9 itself was not run: the files parse with the 3.9 grammar.
- The account test programs were not run (T17 does).

## Failure cases
- a live session not seen: test `live_cmp.py`; `units.py::test_no_table_counts_every_live_one`, `test_only_a_process_that_runs_is_a_session`
- a switch asked for with no limit: test `watch_cmp.py`, 14 quiet cases of `fixed`
- a token or e-mail in an error text: test `watch_cmp.py` looks for the fake tokens in output, request and notes; the modules print only `<path> differs from <path>` and system errors. The request names the accounts, as in Rust
- half a line, a replaced file, a late transcript: test `watch_cmp.py fixed`
- a login readable to others while it is copied: test `units.py::test_move_to_another_file_system`

- a watcher that never picks up new code: test `rerun.py` "repaired", `whole_folder.py`, `life.py`
- a watcher that ends on broken code: test `rerun.py` "goes on", "the old code still asks for a switch"
- a Python refused that was taken before: test `platform_check.py`, linux, darwin and win32 are taken

## Quick pass on the review
- Finding 3 fixed: `watch.py::_loads` starts the new code once (30 s at most) before `rerun`; if it fails or the files changed meanwhile, the old code goes on and tries again.
- Finding 4 fixed: `rt.parse(content)`, used by `rt.load` and `watch.classify`; `_entry` is gone.
- SEC-3 note fixed in `bin/run`: a Python with `sys.platform` `cygwin` or `msys` is passed over. `tool.py` refuses it too (exit 69; `guard` 0, as with an old Python), before it touches the import path, so every caller is covered.
- Line for `scripts/ai-dev-team.ps1` (not changed here): `$probe = "import sys; sys.version_info >= (3, 9) and sys.platform not in ('cygwin', 'msys') and sys.stdout.write('ok')"`
- Red (`rerun-red.log`): `failed 23`, the watcher ended on each of 5 kinds of broken code. Green (`rerun.log`): `failed 0`, 6 kinds
- Red (`platform-red.log`): `failed 9`, 8 of them the refused platforms; the ninth was the check itself (`tool.py` under a made-up win32 on Linux), dropped. Green (`platform.log`): `failed 0`
- Again after the change: `watch_cmp.py fixed` `runs 23 different 0`, `0 30` `runs 30 different 0`; `rev_watch.py` `cases 111 different 0 asked 55`; `clock_cmp.py` `lines different 0`; `units.py` `Ran 13 tests OK` (its use of `watch.json` replaced); `life.py` as before; `windows.py` ok; `restart.py` of T17 and `whole_folder.py`: restarted, `failed 0`

## New states (quick pass)
The try of the new code, a child process of the watcher:
- it never ends: stopped after 30 s, the old code goes on (`rerun.py`, "never ends its import")
- the watcher is stopped meanwhile: the child ends by itself once loaded, it writes nothing but Python's own cache
- the files change meanwhile: write times are compared again, no restart (by reading)
- Python itself cannot be started: the old code goes on (by reading)

## Self-review
- Found and fixed: `ctypes.wintypes` has no `SYSTEMTIME`, so the clock would have failed on Windows only.
- Quick pass: the new code is tried by loading it, not by running `tool.py accounts`: the test `watch_limit_reruns_itself_on_a_new_binary` puts a stand-in in place of `tool.py` that ends with 0 and writes its arguments.

## Skills called
- `ai-dev-team:implementation`

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | new files `tools/team_tool/accounts/{sys_,clock,live,watch}.py`; quick pass: only the four files its brief names |
| BASE-3 | pass | comparison with the oracle: `qa-artifacts/T9/{live,clock,watch}.log` `different 0`; `mutants.log` shows it notices a change; quick pass: `rerun-red.log`, `platform-red.log`, then `rerun.log`, `platform.log` |
| BASE-4 | pass | `qa-artifacts/T9/*.log`, trimmed above |
| BASE-5 | pass | `ps` finds no process of `qa-artifacts/T9`, `docker ps --filter ancestor=ruby:3.3` is empty |
| BASE-6 | pass | `rule-checks.sh comments T9`: every added comment of the four files tagged `other`, no history, long block or name-first |
| BASE-9 | pass | no shell; programs start through `programs.program`; process ids are checked for digits and range before they become paths (`units.py::test_notes_of_launchers`) |
| BASE-14 | pass | every run in the foreground, under 2 minutes; no polling |
| BASE-15 | pass | the checks stop only processes they started, by process id |
| BASE-21 | pass | fake tokens only; no environment printed |
| BASE-51 | pass | mutations only in a copy under `qa-artifacts/T9/mut`, removed |
| COST-8 | pass | modules written whole |
| AC-1 | pass | `live.log`, `clock.log`, `watch.log` |
| AC-3 | pass | `platform.log`: the next candidate is taken, none left gives 69 and `guard` 0; `py -3` not run |
| AC-2 | pass | standard library, 3.9 grammar (`life.py`), `windows.py`; limits under "Not proven" |
| SEC-1 | pass | `watch.log`: no fake token in output, request or notes; `claude_folder` gives back only the folder |
| SEC-2 | pass | `units.py::test_private` (0600, exclusive), `test_folders` (links removed, never followed), `test_move_to_another_file_system` |
| SEC-4 | pass | `live.log` `different 0` over 400 calls |
| SEC-3 | pass | `platform.log`: `bin/run` and `tool.py` refuse Cygwin and MSYS2; the import path stays the tool's folder |

n-a: BASE-11 (no checkout, restore or stash used) · COST-16 (below the limit) · COST-26 (no repository test in this task)
