# Team paths

The team keeps its state inside the project repository, in one folder, `.ai-dev-team/`, so the spec, plan, board, notes and decisions travel with the repo to every machine and branch. Scripts still run from the installed plugin, so a plugin update never leaves stale copies behind. Large, machine-specific output (screenshots, contact sheets, browser installs) stays out of git.

## Contents
1. The four paths
2. Resolving them
3. What is committed
4. Moving files left by older versions
5. Rules for every agent
6. Finished batches and the digest

## 1. The four paths
| Name | What | Value |
|---|---|---|
| `TEAM_BIN` | every team script the skills name (`run-heavy.sh`, `rule-checks.sh`, `overflow-check.mjs`, `device-preview.mjs`, `plugin-update.sh`, `pause.sh`, `team-browser.sh`, …) and `tool`, the plugin's own binary (`$TEAM_BIN/tool golden-diff …`; the scripts call its helpers through it) | the installed plugin's `skills/project-profiling/references/` |
| `TEAM_STATE` | this project's state, kept across runs: `project-profile.md`, `local.md` (this machine's values, git-ignored), `seed/`, `flows/`, `test-plans/` (reviewed e2e test plans), `memory/` (what sessions remember, `MEMORY.md` its index, `history.md` the digest of finished batches), and archived workspaces `workspace_<YYYYMMDD-HHMM>/` until they are pruned (§6) | `<repo root>/.ai-dev-team` |
| `TEAM_WS` | the current run: spec, plan, UI spec, threat model, task board, task notes, QC report, `qa-artifacts/`, ledgers | `$TEAM_STATE/workspace` |
| `TEAM_TOOLS` | QA tools shared by all projects on this machine (a Playwright install when the project has none; `chrome-profiles/`, one team Chrome profile per project with its sign-ins) | `${XDG_STATE_HOME:-~/.local/state}/ai-dev-team/qa-tools` |

`<repo root>` is the main repository root; git worktrees of one repository resolve to the same root, so a worktree task shares the state of its project.

## 2. Resolving them
The leader resolves the paths once per session, in Phase 0:

```bash
common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
root=${common:+$(dirname "$common")}; root=${root:-$(pwd)}
TEAM_STATE="$root/.ai-dev-team"; TEAM_WS="$TEAM_STATE/workspace"
TEAM_TOOLS="${XDG_STATE_HOME:-$HOME/.local/state}/ai-dev-team/qa-tools"
mkdir -p "$TEAM_WS"
for p in '**/qa-artifacts/' '**/sheets/' '**/*.png' '**/*.jpg' '**/*.jpeg' '**/*.webp' '**/*.gif' '**/*.mp4' '**/*.webm' '/local.md' '**/.task-base/' '/team-chrome'; do
  grep -qxF "$p" "$TEAM_STATE/.gitignore" 2>/dev/null || echo "$p" >> "$TEAM_STATE/.gitignore"
done
( cd "$root" && "${TEAM_BIN:?resolve TEAM_BIN first}/rule-checks.sh" tracked-media --fix )  # images an older ignore file let into the index
( cd "$root" && "$TEAM_BIN/rule-checks.sh" env-drift )  # keys .env lacks against .env.example (names only)
( cd "$root" && "$TEAM_BIN/rule-checks.sh" stray-team-files )  # .superpowers/, _workspace*/, design files in the source tree: move them (§4)
echo "TEAM_STATE=$TEAM_STATE TEAM_WS=$TEAM_WS TEAM_TOOLS=$TEAM_TOOLS"
```

`TEAM_BIN` is the `project-profiling/references` folder beside the dev-team skill's base directory (printed at the top of the loaded `dev-team` skill): `TEAM_BIN=$(realpath "${base%/dev-team}/project-profiling/references")`, with no `..` step. `realpath` follows links, so in a session the `ai-dev-team` launcher started on an account the value names the shared Claude folder's copy (`~/.claude/plugins/…`), never the account folder's link, which the guard refuses in any command that also climbs a folder. Without the base directory, use the newest `~/.claude/plugins/cache/*/ai-dev-team/*/skills/project-profiling/references`.

Every brief carries the four absolute values as one `export TEAM_BIN=… TEAM_STATE=… TEAM_WS=… TEAM_TOOLS=…` line (plus `PLAYWRIGHT_DIR` when the task uses a browser; dev-team **Brief skeleton** line 1). Shell state does not carry over between tool calls, so agents put that line in front of every command that uses the variables; agents never recompute the values and never use relative paths for team files.

## 3. What is committed
- Everything under `.ai-dev-team/` is meant to be committed with the work it belongs to — profile, spec, plan, UI spec, board, notes, ledgers, seeds, flows, memory — except generated images and video — `qa-artifacts/`, contact `sheets/`, screenshots and recordings (`*.png`, `*.jpg`, `*.webp`, `*.mp4`, `*.webm`) — which are large and rebuilt on demand; `.ai-dev-team/.gitignore` leaves them out.
- The team commits nothing here on its own but `memory/` (`BASE-7`): the other files show up in `git status` and go in with the user's commit. When the user asks for a commit, `.ai-dev-team/` changes are included unless the user says otherwise.
- The resolve snippet adds any ignore line missing from an existing `.ai-dev-team/.gitignore` (one written by an older version included) and keeps lines the user added. Before every commit that includes team files, the leader runs `$TEAM_BIN/rule-checks.sh staged-media`; a hit is unstaged with `git rm --cached` and the ignore file fixed before the commit is made.
- Images and video that are already tracked (committed while an older ignore file was in place) stay tracked until they are removed from the index: the resolve snippet runs `rule-checks.sh tracked-media --fix`, which untracks them and keeps the files; the leader tells the user, and the removal goes into the next commit. Their copies in earlier commits stay in the history unless the user asks for a history rewrite.
- **Paths in committed files are repo-relative** (`.ai-dev-team/workspace/02_plan.md`, `apps/web/src/…`): notes, boards, specs, plans and the profile never hold an absolute path of one machine (`/home/<user>/…`), so another machine reads them unchanged. Absolute paths appear only in briefs, built from the resolved `TEAM_*` values.
- **Archives stay out of context**: no brief names a `workspace_*/` file and nobody opens one, except the leader while closing the batch (§6); the digest is read instead.
- On another machine, Phase 0 finds `.ai-dev-team/` in the checkout and resumes from its board like any resume. Machine-specific values live in the git-ignored `$TEAM_STATE/local.md` (`ai-dev-team:project-profiling` step 9) and are filled on each machine; the committed profile never changes because the machine did.

## 4. Moving files left by older versions
Before anything else, when team files of an older version exist:
1. `~/.local/state/ai-dev-team/projects/<slug>/` (state kept outside the repo; `<slug>` is the repo root path with every character other than a letter or digit replaced by `-`) → `.ai-dev-team/`: profile, `workspace/`, `workspace_*/`, `seed/`, `flows/` (keep the newer file when both exist). Leave the old folder in place and tell the user it can be deleted.
2. `.claude/team/project-profile.md` → `.ai-dev-team/project-profile.md`; delete `.claude/team/run-heavy.sh`, `rule-checks.sh`, `overflow-check.mjs`; remove `.claude/team/` when empty.
3. `_workspace/` → `$TEAM_WS/` (or `$TEAM_STATE/workspace_<timestamp>/` when `$TEAM_WS` is not empty); each `_workspace_*/` → `$TEAM_STATE/`.
4. `.superpowers/` (design sketches, brainstorm and plan files written by `superpowers` during a team run) → `$TEAM_WS/`; ask first when the user keeps their own files there. This is checked on every run (`rule-checks.sh stray-team-files`), not only after an upgrade: skills and agents keep writing there.
5. Profile commands that hold `.claude/team/<script>` or a versioned plugin path are rewritten to `$TEAM_BIN/<script>`. Lines the team added to `.git/info/exclude` (`_workspace/`, `_workspace_*/`, `.claude/team/`) are removed.
6. Machine fields in the committed profile (`playwright_dir`, `heavy_workers`, an app URL with a port, local tool paths) move to `$TEAM_STATE/local.md`; a field written twice keeps the newer value, once, in front matter. Absolute paths of a machine in committed team files (`/home/<user>/<repo>/…`) are rewritten once to repo-relative paths — one `sed` over `.ai-dev-team/`, not a hand edit per file.

## 5. Rules for every agent
- Team files (notes, reports, screenshots, throwaway scripts and specs, files of third-party skills run by the team such as `.superpowers/`) are written only under `TEAM_STATE` / `TEAM_WS`, and downloaded tools only under `TEAM_TOOLS` — never anywhere else in the repo. The rest of the repo receives only the code and tests the task asks for.
- Commands run with the project root as the working directory; the scripts find the project from there.
- Files the agent writes under `TEAM_STATE` / `TEAM_WS` name other files by repo-relative path (§3).
- A tool that can only write to its own output directory (some browser MCP servers) saves there, and the agent moves the file to `$TEAM_WS/qa-artifacts/` right away.
- `TEAM_TOOLS` is outside the project, so installing Playwright there may ask for permission once; the user can add `~/.local/state/ai-dev-team` to `permissions.additionalDirectories`. The plugin never edits settings itself.

## 6. Finished batches and the digest
On disk stay only the batch in development, the digest and the shared files of §1; `COST-22` names the script and what the guard refuses.
- **Finished**: every board row is `done` or cancelled, sign-off (and Phase 5 when required) passed, no agent or Workflow run goes on, nothing is held for the user, and the final report goes out. Right before that report the leader writes the batch's digest entry. The workspace stays: a follow-up on the same work goes on in it, as new rows, and updates the entry.
- **Closed**: the user brings a new, unrelated request, and no agent or Workflow run goes on. One waiting row never keeps a batch open. The digest entry comes first, for the finished part; then `rule-checks.sh prune-archives "$TEAM_STATE" --close all` leaves only the unfinished and held rows, with their notes, on `02_tasks.md` and moves the files named after the finished tasks to a new `workspace_<YYYYMMDD-HHMM>/`, whose name it prints for the entry. The spec, plan and shared reports go too when no row is left, else they stay for the open rows: the next batch then writes its spec and plan into those same files under a new `## <batch title>` heading, its `AC`, `D` and task IDs going on after the highest one there, and overwrites nothing. The archive goes with the first prune 5 minutes later; the work goes on, and the guard asks for that run before a later spawn or new Workflow run.
- **Second board** (any `02_tasks*.md` beside `02_tasks.md` but its log): only the other boards close, by the same command with the file name of the board this session works from in place of `all`; among several the script never picks one, and a lone board under another name just becomes `02_tasks.md`. The named board ends as `02_tasks.md`, with the others' open rows in a `## Carried over from <board>` section above its first table, so that its own rows are read as before, and their notes in its notes: a row whose ID it already has gets a new one in its ID cell, or, with the same text, is named with its status where that differs and adds only its notes. With `all`, a finished row never replaces an open one of the same ID and text. Only entries named after a finished task of a closed board move (`04_dev_<ID>.md`, `qa-artifacts/<ID>/`, rounds and roles included), never one whose ID a row there, the running board as it was or another board still names (a note carried over keeps none); documents and all other entries wait for an `all` that leaves no open row.
- **Nothing moves on a guess**: a board closes only when every table line and checklist item outside its `## Notes` is a row of a table with the columns ID and Status (a side table of the same IDs aside), and a board with other text has a row; a row under no header, among the notes too, counts when its cells fit such a table above it, as does one that lost its first `|` inside a table, and any other line with two or more `|` that opens with an ID (with a digit or in capitals) and holds a status word is such a line too, whatever marks stand before the ID, as are one with a single `|` or full-width ones and a cell that says an open status and nothing else, an empty checkbox before an ID like those of the board, and a row under no header that is finished under one table it fits and open under another. Otherwise the command moves nothing and prints the lines to fix. A line too uncertain for that (no such ID, prose with a `|`, an ID and an open status but no `|`, an HTML comment) goes with its board and is printed; a row between the lines of a comment is read as any other. A row is finished only when its status says nothing but `done`, `cancelled`, `dropped` or `merged`, a commit in brackets aside (`done (3ba68cbe)`, `done (master 3ba68cbe)`, or several with commas; the branch is `master`, `main`, `develop`, `trunk` or a name with `/`): `done, push held` goes on as an open row, as does a status that opens with no word of an open or a finished one (`split → T5a`) or holds none; where only such rows keep a batch open, the close and the 🏁 check name each with what to set. What stays is printed (an ID still named, a file changed since the close began, an entry the system does not let move), and the close ends all the same. The last `resume:` and `hand-off:` note of a closed board go on as `- from <board>, …` when they name an open row or say held for user, and are printed when they do not.
- **No version of the board is lost**: the new board and the old one change places in one step. A board written while the close replaced it stays as `02_tasks-before-close_<stamp>.md`, a second board that the same command closes. When an older copy is written over the new board, the close stops with `closing/` kept and prints the rows, under their new IDs, and the carried notes to put back, and a prune keeps the archive, printing them, for as long as such a row is on no board. An edited row, one with another ID or one split into `T5a` and `T5b` counts as there; one taken off by hand is settled by its row with the status `dropped`, an answered note by its old line in `02_tasks-log.md`.
- A close cut short leaves `$TEAM_STATE/closing/`, with every open row still on a board of the workspace. `--close` goes on from there, and given another last argument than the cut run had (`all` after a board), does that next; the spawn check, `end-clean` and Phase 0 (`stray-team-files`) name it with the command. A close refused before any row moved leaves no `closing/`.
- While another session still works from a board nothing moves: the note `- in use: <session>, <HH:MM>` on it lets this session's spawns go on for 30 minutes, and the 🏁 report names the board that stays. An agent or a Workflow run seen at work, here or in another session of the project, lets them go on without a note; a Workflow run that ended, or whose log is 30 minutes old, does not.
- **Digest**: `$TEAM_STATE/memory/history.md`, with one line in `MEMORY.md`; it is committed as all of `memory/` is (`BASE-7`). One entry per batch, at most 5 lines, the first opening with `- ` and the rest indented: date and title (with the archive folder's name once closed); decisions still in force that belong to this batch only; open work; PR and issue links, which hold the features and test results; real durations per task size (small / medium / large, with review and qc). A decision that outlasts the batch goes to `user-rules.md` or its own `memory/` file. Past ~200 lines older entries are merged to one line each; a decision still in force and the name of an archive still on disk are kept.
- An archive no entry names (one an older version left) gets its line from `prune-archives`: folder name, spec title, finished rows.
- The digest is read in place of old boards: by Phase 0, for the ETA (`COST-35`) and for the brief's `Decisions` line (`BASE-32`).
