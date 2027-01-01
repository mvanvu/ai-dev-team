# Review T42, round 0

**CHANGES_REQUESTED**: review of 00e7385, 8 major, 5 minor. The store, the exit codes and the queue lines hold. The content key does not: in ordinary Flutter and Dart projects it skips tests that would now be red.

Tools available: Read, Bash, Write, Skill, SendMessage, SubagentHandback. "Reproduced" means a test passed once with the stand-in runner of `test_scripts_once.py`, its real input changed, and `test-once` skipped it with exit 0. No real `flutter` run was made. Cases: `/home/rainy/DEV/ai-dev-team/.ai-dev-team/workspace/qa-artifacts/T42/review/probe.py` and `probe2.py`. The control (a fixture named as a whole path) ran again as it should.

Each of 1 to 7 drops an input without a word. The general cure: an input that is named but cannot be followed raises `Unresolved`, so the file runs.

## Major

**[major] 1. dart_inputs.py:348 — files outside the package are dropped when there is no pub workspace**
Scenario: `app/.dart_tool/package_config.json` lies in the package itself. The test reads `File('../contracts/api.json')`. `top` is then `app/`, so the path is filtered out and a changed contract is skipped. The test world keeps its config at the repository root, which hides this.
Fix: accept any existing path a relative text leads to, or raise `Unresolved` for one that leaves `top`.

**[major] 2. dart_inputs.py:151-162 — a root kept in a constant is dropped**
Scenario: `const root = '../../'; File('$root/repo/contracts/api.json')`. The strip at line 151 removes the text, and only an exact `'..'` or a direct call argument stops the skip. `p.dirname(p.current)` gets through as well.
Fix: any string made only of `.`, `..` and `/` with a `..` in it gives no answer; so does `current` of `package:path`.

**[major] 3. dart_inputs.py:311, 326, 345 — goldens and fixtures reached through a helper are not in the key**
Reproduced, each with the image or fixture changed:
- `screenMatchesGolden(tester, 'login')` from a hosted golden package, file `test/goldens/login.png`
- a helper in a local package's `lib/` with `matchesGoldenFile('goldens/$n.png')`: resolved from the package only, never from the test's folder
- a helper in a local package's `lib/` with `File(join('test', 'fixtures', n))`: counts as product code, so words without a slash are ignored
Such a helper may also start programs or read the whole environment, which HELP says always runs.
Fix: treat a local source as test code when it imports `flutter_test`, `test` or `matcher`, or is reached only from tests. Allow-list hosted packages that test code may import; any other one gives no answer, or adds the test's folder to the key.

**[major] 4. test_store.py:44 — subfolders are left out of a folder's hash without a word**
Scenario: `File('test/fixtures/$n/x.json')` with `test/fixtures/failures/x.json` changed, or `Directory('lib')` with `lib/build/x.dart` changed. Line 354 raises when such a folder is named directly; the walk just skips it. Symlinked folders are not followed either (read, not run).
Fix: drop only what git ignores, or raise when the walk meets such a folder; follow or refuse symlinks.

**[major] 5. dart_inputs.py:350 — globs match nothing and are ignored**
Scenario: a source rule test over `Glob('lib/**/*_page.dart')`, also with `dart:io`: `lib/**` is no folder, so nothing is added and a changed page is skipped.
Fix: take the nearest existing parent folder of the text, for every test that names a pattern.

**[major] 6. test_once.py:80 — integration tests are skipped**
Scenario: `flutter test integration_test/app_test.dart` passes, `android/app/Main.kt` changes, the second call is skipped. Flutter runs that folder on a device (`_shouldRunAsIntegrationTests` in its `test.dart`), so native code, device and backend decide the result.
Fix: `AsGiven` when a file lies under `integration_test/`.

**[major] 7. dart_inputs.py:45, 163 — live servers and databases are not seen**
Scenario: `Socket.connect('localhost', 5432)`, `Endpoint(host: '127.0.0.1', port: 5432)` and a request to `https://staging.example.com` are recorded and skipped. The pattern needs host and port in one string. HELP says a server on a fixed port always runs.
Fix: a local host name alone in test code gives no answer, as do `Socket`, `HttpClient` and database client imports.

**[major] 8. test_once.py:82 — `filename:` is ignored when a folder is given**
Scenario: `dart_test.yaml` has `filename: '*_spec.dart'` and the call is `dart test test`. Only `*_test.dart` files reach the runner, so the specs never run and the exit is 0. `dart test` applies that setting to folders (test_core `loader.dart:249`).
Fix: make the check whenever a folder is expanded.

## Minor

**[minor] dart_inputs.py:257-264 — some declared assets are missed.** Reproduced: a root `.env`, `assets: [assets/words.json]`, and `flutter: # comment`, which loses the whole section. Fix: take every existing path, and give no answer for a section that is not understood. Fix this one with the round too: it is the same cause as 1 to 5.

**[minor] test_store.py:167 — settings missing from the key.** `LC_MESSAGES`, and the file a `dart_test.yaml` names with `include:` (both reproduced); the system time zone when `TZ` is unset (read only).

**[minor] test_once.py:46, 70 — options.** `--test-randomize-ordering-seed=random` is skipped the second time; `--dart-define=HOST=10.0.2.2:8080` is an address without `://`. Fix: pass both on as given.

**[minor] test_once.py:212-215 — a filter that matches nothing is recorded as passed.** `--name x a b` with a match only in `a` records `b`; then `--name x b` says "passed before" with exit 0, where the runner exits 79. Fix: do not record a file with 0 tests.

**[minor] test_once.py:272-283 — a script that finds its SDK from the PATH breaks.** `$(dirname "$(which flutter)")/cache/...` points into the stand-in folder. It fails visibly; say so in HELP.

## The points asked for
| Point | Tried | Result |
|---|---|---|
| Inputs missing from the key | 23 cases in `probe.py` | findings 1 to 7, minors |
| Two writers | green and red at once on one content, 8 rounds | red always wins |
| Red, flaky, cut off, changed during the run | the 17 tests; runner exit 3 after all green; `kill -9`; SIGTERM; a record 8 days old; a broken record | nothing false recorded |
| Date, machine | `TZ`, `LC_MESSAGES`; the date is a stated limit | minor |
| Arguments and options | filters, random seed, defines, folders | 8, minors |
| Stand-ins | `sh` and `bash`, pipe, quoted argument, `which`; stopped inside `run-heavy.sh` | one minor; the runner is gone and results are kept |
| Exit codes | 0, 1, 3, 7 from a script, 137, 143 | passed on |

Tests run once: `test_scripts_once.py` 17 OK, `test_scripts2_heavy.py` 36 OK, `check_plugin` ok.

## Files read
- `tools/team_tool/test_once.py`: read
- `tools/team_tool/dart_inputs.py`: read
- `tools/team_tool/test_report.py`: read
- `tools/team_tool/test_store.py`: read
- `tools/tool.py`: read
- `skills/project-profiling/references/run-heavy.sh`: read (the diff and the functions it calls)
- `skills/project-profiling/references/rule-checks.sh`: read (the diff and the other `--status` caller, line 970, which needs no `--whole`)
- `tools/tests/test_scripts_once.py`: read
- `tools/tests/test_scripts2_heavy.py`: read (the diff)

## Rule check T42
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | nine files, all traced to REQ-2 and REQ-4 |
| BASE-2 | pass | exit codes and runner arguments passed on (`probe2.py`) |
| BASE-6 | pass | added comments read; English, at most 3 lines, no history |
| BASE-7 | pass | commit message imperative, no AI attribution |
| BASE-8 | pass | standard library and shell only |
| BASE-9 | pass | store and stand-ins mode 0700; arguments passed as lists, no shell string from input |
| BASE-16 | pass | reuses `run-heavy.sh` and the tool entry |
| BASE-21 | pass | commands are masked before they are cut (`run-heavy.sh:796`) |
| BASE-32 | pass | no installed dependency; REQ-3 left out as decided |
| BASE-42 | pass | new tests wait on events, no fixed deadline |
| BASE-46 | fail | a skip is reported as proof for content that changed: findings 1 to 7 |
| BASE-47 | pass | both callers of `--status` checked |
| BASE-52 | fail | REQ-2 "what it cannot resolve makes the file run" does not hold: findings 1 to 7 |
| BASE-56 | pass | no unused option found |
| COST-10 | n-o | the rule sentence is the leader's to place; no skill text names `test-once` yet |
| COST-23 | pass | notes say no proof scripts; changed tests run once here |
| COST-26 | pass | only the related test files were run |
| COST-31 | fail | the failure cases miss a repository without a workspace, helpers, integration tests and live servers |
| COST-1..9, 11, 13, 15..21, 24, 25, 27, 28, 30, 37..39 | n-o | self-attested or not touched by this diff |

## Round 1

**CHANGES_REQUESTED**: re-check of d4642ad, 3 major, 5 minor. Every failing case of round 0 now runs again or is passed on as given (replayed, the `filename:` call included). Findings 2 and 3 still fail in neighbouring shapes, and finding 7 in one of them. Probes: `/home/rainy/DEV/ai-dev-team/.ai-dev-team/workspace/qa-artifacts/T42/review/r1.py` and `r1b.py`. Each test below was skipped while nothing changed, and skipped again after its input changed.

### Major
**[major] 1. dart_inputs.py:252, 256, 261, 270, 273 — a source is judged by its own imports only**
`io`, the `package:path` check and the `package:http` check look at the directives of one file. A `part` file has none, and a file can get `dart:io`, `path` or `http` from a local file that exports them. All reproduced in both shapes:
- `p.dirname(p.current)` (or `dirname(current)`) joined with `contracts/api.json`, the contract changed
- `File('pubspec.yaml').absolute.parent.parent.path` followed by `/contracts/api.json`, the contract changed
- `http.get(url)` or `get(url)`, never run again
Fix: in `parse`, record these signs without looking at the imports. In `inputs`, count them when any source of the closure imports the package.

**[major] 2. dart_inputs.py:573-590 — climbs in a `lib` helper of a shipped package are ignored**
`roots` and `.parent` count only for test code. A fixture helper that imports only `dart:io`, in the app's own `lib` or in a package the product depends on, is product code. Skipped after the file changed:
- `File('../$d/$n')`, `const root = '..'` with `'$root/contracts/$n'`, `join('..', 'contracts', n)`
- `.absolute.parent.parent`
- `Directory('.').listSync(recursive: true)`
HELP says such a folder stands for the whole repository and that `.parent` always runs, without this exception.
Fix: apply both to every source of the closure that can read files.

**[major] 3. dart_inputs.py:624-630 — a folder git ignores is dropped although the source names it**
`const root = '..'; File('$root/gen/$n.json')` with `gen/` ignored: a changed `gen/a.json` is skipped. `_from_roots` keeps only names that are files. Generated contracts are often ignored.
Fix: when a name is an existing folder the listing does not hold, hash it or give no answer.

### What the key does not see
The notes hold no such list; this grades HELP and the self-review.
| Limit | Effect | Named plainly in HELP |
|---|---|---|
| Time of day | low: the day is in the key | yes |
| Ignored files met by a listing from `.` or `..`, without a name | minor: a generated file can be stale | half: "every file that git does not ignore", not that ignored ones are unseen |
| Product code that starts a program or calls a server, also with the address in one file and the call in another | minor: such a test is no unit test | yes |
| A test with its own server that also connects to another one by a variable port | minor | no |
| A local package used as an asset transformer | minor, rare | no |

### Minor
- **[minor] test_once.py:31 — HELP.** Put the "no" and "half" rows of the table into the "Not seen" sentence.
- **[minor] dart_inputs.py:59 — `serve(` of any object counts as starting a server.** `table.serve(1)` hides `Socket.connect('localhost', dbPort)`. Fix: count it only where the closure imports `shelf`.
- **[minor] dart_inputs.py:658 — a root made by text replacement.** `Directory('test').absolute.path.replaceAll('/app/test', '') + '/contracts/api.json'` is skipped. Fix: a text that starts with `/`, is not on the machine and exists below the repository is an input.
- **[minor] dart_inputs.py:456 — local transformers.** A package under `transformers:` runs during the asset build and is not in the key. Fix: no answer when it is a local one.
- **[minor] dart_inputs.py:110 — the known packages hold `mobile_scanner` and `flutter_foreground_task`.** They look taken from one project; this repository's rules keep project tools out. Fix: drop them, or choose by a general criterion.

Checked without a finding: round 0's store, signal, exit code and script cases repeated; goldens reached by folder, name or comparator; 1 MB strings parse in under 1 s. `test_scripts_once.py` 26 OK, `check_plugin` ok.

### Files read
- `tools/team_tool/dart_inputs.py`: read whole
- `tools/team_tool/test_once.py`: read (the diff)
- `tools/team_tool/test_store.py`: read (the diff)
- `tools/tests/test_scripts_once.py`: read (the diff)

### Rule check T42, round 1
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | four files, all for the listed findings |
| BASE-6 | pass | added comments and docstrings read; no history |
| BASE-8 | pass | standard library and `git` only |
| BASE-9 | pass | `git` called with a list |
| BASE-46 | fail | majors 1 to 3: a skip stands as proof for changed content |
| BASE-47 | pass | `inputs` has one reader, `test_store.py` `Keys.of` |
| BASE-52 | fail | REQ-2 "cannot resolve, so it runs" does not hold in majors 1 to 3 |
| COST-26 | pass | one related test file run |
| COST-31 | fail | no case for a `part` file, a re-export or a shipped helper that climbs |
