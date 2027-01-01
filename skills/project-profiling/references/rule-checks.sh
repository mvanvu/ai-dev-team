#!/usr/bin/env bash
# Mechanical checks for ai-dev-team rules that a script can decide.
# Each violation is printed as "<RULE-ID> <file>:<line>: <text>"; the output is the
# evidence for that rule in the task notes (## Rule compliance) and in rule checks.
#
# Usage: $TEAM_BIN/rule-checks.sh <check> [args...]
#   arch [dir...]           ARCH-1    feature/page code importing headless or interaction libraries, or a template pack
#   list-storage [dir...]   LIST-4    list state (filters, sort, page, search) kept in web storage
#   commits [base]          BASE-7    AI attribution in commit messages of base..HEAD (default: upstream, else the
#                                     merge-base with the default branch), only when the project forbids it
#                                     (CLAUDE.md or .claude/CLAUDE.md says so, or .claude/settings.json sets attribution to ""); an unknown
#                                     base exits 64
#   prerelease              TOOL-2    pre-release versions in package.json / pubspec.yaml dependencies
#   flutter-overflow <log>  COMPACT-6 "overflowed" in saved flutter test / run output
#   ai-look [dir...]        REAL-2/4  placeholder copy (lorem ipsum, John Doe, Acme) and gradient text (candidates)
#   all [base]              every check above except flutter-overflow
#   staged-media            BASE-7    images or video staged under .ai-dev-team/ (they must stay git-ignored), and staged
#                                     media over ~200 KB elsewhere (sample data);
#                                     run before every commit that includes team files
#   tracked-media           BASE-7    images or video already tracked under .ai-dev-team/ (committed by an older
#                                     ignore file); `--fix` removes them from the index, the files stay on disk
#   env-drift [file]        not a check: keys of the example env file (.env.example, .env.dist, .env.sample)
#                           missing from .env (or [file]), keys only .env has, and non-secret keys whose value
#                           differs (names with PASS, SECRET, TOKEN, KEY, SALT, PRIVATE are skipped); prints
#                           key names, never values
#   build-id                not a check: prints one id of the working tree (HEAD + uncommitted changes +
#                           untracked files), equal for every agent on the same tree; screenshots record it
#   team-chrome             COST-5: fails while this project's team Chrome runs (close it before the final report)
#   raw-tabs [dir...]       COST-5    tabs opened in the team Chrome's profile without openTab that the guard does not
#                           see (a context from a function, a loop, a property or page.context(), Python), in the
#                           scripts under $TEAM_WS/qa-artifacts (or the folders given) that connect over CDP or,
#                           beside one, import a module of the run: candidates, confirm each
#                           BASE-29: those that start playwright-mcp with --extension (the user's own Chrome),
#                           shell scripts included
#   proof-hash <file...>    COST-23   not a check: one short hash over the names, as given, and contents of the files,
#                           the same in any order, for the Hash cell of a `## Proof results` row; a missing file or a
#                           folder exits 64 and is named
#   proof-table <notes>     COST-23   rows of the notes' `## Proof results` table (Result | Command | Files | Hash;
#                           files split by blanks or commas, no blank inside a path, relative to the current
#                           directory, so run it from the task's tree; a pipe inside a cell written \|) whose files
#                           changed or are gone since the run (`stale`), or that have an empty or extra cell
#                           (`malformed`); no table is `missing`, unless a line under that heading starts with
#                           `n-a: no proof scripts`
#   fan-out [path...]       COST-23   shell scripts under $TEAM_WS/qa-artifacts (or the files and folders given) that
#                           start jobs side by side, which the guard does not see: `&` after a command, `coproc`,
#                           `xargs -P`, `parallel`; candidates, confirm each (a server or load generator the
#                           script stops in a trap is none). Not seen: jobs started by another language, by `ssh` or
#                           `sem`, in the text of a heredoc no shell on its line runs, or from a command kept in a
#                           variable. A path that does not exist or cannot be read is named and exits 64 (1 with hits)
#   stray-team-files        not a check: team or third-party skill files left outside .ai-dev-team/ (.superpowers/,
#                           _workspace*/, .claude/team/, design drafts in the source tree); move them to $TEAM_WS
#   task-base <id>          not a check: records the tree as it is now (tracked + untracked, ignored files and
#                           .ai-dev-team/ left out) as the start of task <id>, in .ai-dev-team/workspace/.task-base/;
#                           uses a copy of the index, so the real index and the working tree are untouched
#   task-diff <id> [git diff options] [-- paths]
#                           not a check: the diff from task <id>'s start to the tree now (new untracked files
#                           included); limit it to the task's files with `-- <paths>` when tasks run in parallel
#   agent-context [project dir] [minutes]
#                           COST-16   context size (input + cache tokens of the last turn) and turn count of every
#                           agent of the newest leader session of the project (default: current dir) whose
#                           transcript changed in the last <minutes> (default 30); `HANDOVER` past the
#                           hand-over point (the compact limit of Claude Code less the room for it; none where
#                           it compacts a 200K window); an agent of a Workflow run (`workflow …`) takes no
#                           message: the guard ends it itself
#   run-cost [project dir] [since]
#                           COST-40   not a check: tokens (fresh input, cache write, cache read, output), turns and
#                           wall time of the leader and every agent, summed per agent, per task (T<n>, FR-<n>, C-<n> in
#                           the spawn description), per model and in total; reads the newest leader session, or
#                           every session of the project changed since <since> (ISO date-time, e.g.
#                           2026-12-09T14:05) so a resumed run counts all its sittings
#   review-groups <base> [head] | <a..b>
#                           not a check: the size of the diff (without a head: to the tree as it is now, untracked
#                           files included) and, above 250 KB, its split into groups of up to that size (at most 12 groups)
#                           of neighbouring modules as JSON for the `groups` of the final review, a WARNING when a
#                           group passes 300 KB, a `cost:` estimate per dimension, then the `scope:` to pass with it;
#                           `.ai-dev-team/` is left out, lock files count as 0 KB, a renamed file as its changed lines
#   clean-task <TEAM_WS> <id>
#                           COST-22   not a check: deletes the task's build output under qa-artifacts/<id>,
#                           <id>-r<n> and <id>-<role> (target/, target-<role>/, build/, and folders cargo marked with
#                           CACHEDIR.TAG — the cargo output itself when the target dir was the task folder), then
#                           names what is left over 100 MB; run by the leader the moment the task is done
#   compact-board <TEAM_WS> [keep]
#                           COST-22   not a check: moves the board's old notes to 02_tasks-log.md — timeline
#                           entries (`- HH:MM` with their indented lines) but the newest [keep] (default 40) and those
#                           naming a task whose row is not done, and all but the newest resume / eta / presence /
#                           hand-off / running / TEAM_BIN note; clean-task runs it
#   board-open <TEAM_WS>    not a check, changes nothing: prints what a session that takes the run over needs of the
#                           board: open rows, lines that may be tasks and are no row, holds for the user, standing
#                           notes, the user's newest decisions, the last `resume:` note and what is newer; the end
#                           names the board lines left out
#   light-start [repo]      not a check: prints, in at most 12 KB, what a session that goes on after a hand-off needs
#                           before its first brief: the team paths as one export line, the caps of this machine, upstream
#                           (after a `git fetch`, the one thing it changes), the plugin version, the next step, the open
#                           rows, the holds for the user, the newest `resume:` note and the user rules; what is cut names
#                           the lines to read
#   prune-caches [repo]     COST-22   not a check: runs the package managers' own prune of entries no project uses
#                           (pnpm store prune, uv cache prune, npm cache verify), each only when installed; skips
#                           all while a team heavy command runs (an install outside run-heavy.sh is not seen);
#                           prints MB freed on the repo's filesystem (default $HOME) and fails when a prune fails
#   prune-archives <TEAM_STATE> [--dry-run | --close [<running board> | all]]
#                           COST-22   not a check: deletes every archived workspace_<YYYYMMDD-HHMM>/ whole, committed or
#                           not, after adding a line for it to memory/history.md when none names it (and that file's
#                           line to MEMORY.md); keeps an archive whose line cannot be written, one moved or changed in
#                           the last 5 minutes (next run), one whose close left an open row on 02_tasks.md that is on no
#                           board now (it prints the rows and notes to put back) and a Claude config folder a live process uses or, without
#                           /proc, may use; prints the tracked paths to commit, then the state folder it ran on (the
#                           guard looks for that line). `--close` first ends old boards: open rows go to 02_tasks.md, the
#                           files named after their finished tasks to a new archive; the running board, which the leader
#                           names among several, stays, with `all` none does, and a lone board becomes 02_tasks.md. It
#                           moves nothing when a board has a line it cannot read as a task row, and prints what stays.
#                           Stopped halfway, `--close` goes on. AI_DEV_TEAM_ARCHIVE_SETTLE_MIN, AI_DEV_TEAM_PROC_DIR: tests
#   related-tests <id> | -- <files...>
#                           not a check: test files that import or name a changed source file of task <id> (or of
#                           the files given after --), found by the file's name stem across every test file of the
#                           repository, not only the feature's test folder (COST-10); the developer runs this set
#                           and the notes show the list; with no task base recorded for <id> it warns on stderr
#                           and uses the uncommitted changes against HEAD (git diff HEAD + untracked files)
#   guard-coverage [profile]
#                           BASE-25: meta tests (test files that walk or glob the source tree, or are named like
#                           *guard*, *no_raw*, *lint*_test*, *convention*) that no line of the profile's
#                           "## Guard map" or guard command names by path or basename; profile defaults to
#                           $TEAM_STATE/project-profile.md, else .ai-dev-team/project-profile.md
#   guard-line <notes> [profile]
#                           BASE-25: the task notes quote every part (split at && || ;) of the profile's guard
#                           command as written (a Commands row whose first cell starts with "guard", or a "guard:"
#                           line); a wrapper prefix is fine, a run narrowed to some files or one package is not
#   mask                    BASE-21   not a check: copies stdin to stdout with every token and secret value it knows
#                           replaced by `<masked:KIND>`, as the plugin does with tool output; process listings go
#                           through it: `ps -ef | $TEAM_BIN/rule-checks.sh mask`
#   disk [repo] [min GB] [--fix]
#                           COST-22   free space of the repository's filesystem (below <min GB>, default 20: no new
#                           worktree task), and the git-ignored directories over 100 MB (build output, dependency
#                           folders) of clean linked worktrees whose HEAD is merged into the main tree's HEAD,
#                           printed as paths to delete once their task is done; read only without --fix. `--fix`
#                           deletes them only for a worktree merged back with --no-ff (not reverted) whose output no
#                           build touched for 20 minutes, and below <min GB>,
#                           while no heavy command runs, the build output of tasks whose row on 02_tasks.md is done
#                           and the main tree's compiler incremental caches
#   end-clean <repo> [--fix]
#                           COST-22 / COST-39   end of a run, once no agent runs, whatever the free space: at once,
#                           waiting for no heavy command, prune-archives, then the main tree's git-ignored build output
#                           (target, build, dist, out, .next, .nuxt, .svelte-kit, .turbo, coverage), every entry over
#                           100 MB under the team's qa-artifacts, the ignored output of merged worktrees, fresh or not, and
#                           the run's leaked processes (Linux: no terminal, orphaned, started from this Claude Code
#                           session or an ended one, never another live one, and whose folder, command or environment
#                           names the repository, never one started with AI_DEV_TEAM_KEEP_CHILDREN=1; plus an orphaned
#                           `ssh-agent -s` started during this session whose launcher is gone and whose socket no process
#                           uses); outside a git work tree the git parts are skipped; names second board files and an
#                           unfinished close, and keeps live folders holding a Claude config; read only without
#                           --fix, `--fix` deletes and stops them (TERM, then KILL after 3 s); fails when any is left
#   verdict-gate developer|verifier <file>
#                           BASE / COST-26 / COST-31: the machine-checkable items of the DONE and verdict gates — a
#                           developer's notes have ## Rule compliance, ## Failure cases and ## Self-review and run no whole suite; a
#                           verdict file has ## Parts and ## Files read rows (05_sign-off.md needs neither), ## Rule check, a
#                           final line APPROVED, CHANGES_REQUESTED or BLOCKED, and no APPROVED beside a part not `passed`, a
#                           serious finding not marked [fixed] or a "not run" line; `reviewer` and `qc` check the verdict
#                           files of a run that began before the verifier
#   worktree-base <worktree> [base ref]
#                           BASE (verdict gate 27): first-parent commits of the base (default: the main tree's HEAD)
#                           missing from the worktree's HEAD, oldest first with their commit dates; empty means the
#                           worktree starts on (or already merged) the current main branch; read only
#   worktree-team-files <worktree> [base ref]
#                           BASE (verdict gate 28): files under .ai-dev-team/ that the worktree's branch changed since
#                           its merge-base with the base (default: the main tree's HEAD), plus uncommitted or untracked
#                           (not ignored) ones in the worktree; empty means no team file rides on the branch; read only
#   review-coverage <id> <verdict file>... [-- <task files>]
#                           BASE (verdict gate): changed files of task <id> (only the given files when tasks share
#                           a checkout) that no "## Files read" table of the verdict files marks read (rows marked part or
#                           grep only do not count); two verifiers on one task: both files in one call
#   comments <id> | -- <files...>
#                           BASE-6: every added comment line in code files of task <id> (or of the files given after
#                           --; with no task base, the uncommitted changes against HEAD) as file:line: [tag] text, run
#                           from the repository root: history (the guard's history words),
#                           names-next-line, long-block (over 3 lines), or other; exit 1 only for the first
#                           three, and the verifier rules on each `other`
#   e2e-lint <id> | -- <files...>
#                           E2E-7: added lines of e2e spec files (e2e/, playwright/, cypress/, integration_test/,
#                           *.spec.*, *.test.*, *_test.dart; drafts under qa-artifacts/ too) with fixed waits, focused
#                           tests, forced actions, sleep, XPath or .nth( — as file:line; .nth(, XPath and pump(Duration)
#                           hits are candidates
#   notes-table <notes> [ID | PACK-m..n ...]
#                           BASE (rule-packs.md §6, verdict gate 18): "## Rule compliance" rows whose first cell is not
#                           exactly one rule ID (a pack name, a list), a status other than pass / n-a, or no evidence;
#                           IDs that appear twice across rows and "n-a:" lines; each expected ID given (AC-3, AC-R11, or
#                           a range such as BASE-1..52) that is missing; a rule ID is PACK-n or PACK-<letter>n
# Exit: 0 no violation (or the check does not apply here), 1 violations found, 64 usage error.
# Portable to bash 3.2 (macOS): no mapfile, empty arrays expanded with ${a[@]+"${a[@]}"}.
set -u

SRC_EXT=(--include='*.ts' --include='*.tsx' --include='*.js' --include='*.jsx' --include='*.vue' --include='*.mjs')
SKIP_DIRS=(--exclude-dir=node_modules --exclude-dir=dist --exclude-dir=build --exclude-dir=.git --exclude-dir=coverage --exclude-dir=.ai-dev-team)

# Prints grep hits prefixed with the rule ID; returns 1 when there were any.
report() {
  local rule="$1" hits="$2"
  if [ -n "$hits" ]; then
    printf '%s\n' "$hits" | sed "s|^|$rule |"
    return 1
  fi
  echo "$rule ok"
}

feature_dirs() {
  find . \( -name node_modules -o -name .git -o -name dist -o -name build -o -name .ai-dev-team \) -prune -o \
    -type d \( -path '*/src/features' -o -path '*/src/pages' \) -print
}

source_dirs() {
  find . \( -name node_modules -o -name .git -o -name dist -o -name build -o -name .ai-dev-team \) -prune -o \
    -type d -name src -print
}

check_arch() {
  local dirs=(${@+"$@"}) d
  if [ "${#dirs[@]}" -eq 0 ]; then
    while IFS= read -r d; do dirs+=("$d"); done < <(feature_dirs)
  fi
  if [ "${#dirs[@]}" -eq 0 ]; then echo "ARCH-1 n-a: no src/features or src/pages directory"; return 0; fi
  local libs="reka-ui|radix-ui|@radix-ui/[^'\"]+|react-aria-components|motion|motion/[^'\"]+|motion-v|vaul|vaul-vue|sonner|vue-sonner|@use-gesture/[^'\"]+|@tanstack/(vue|react)-(virtual|table)"
  # App template packs only, not any path that happens to contain /templates/.
  local templates="@/templates(/[^'\"]*)?|([^'\"]*/)?src/templates(/[^'\"]*)?"
  local hits
  # Comment lines and type-only imports carry no runtime dependency.
  hits=$(grep -rnE "${SRC_EXT[@]}" "${SKIP_DIRS[@]}" \
    "(from|import|require\()[[:space:]]*\(?['\"]($libs|$templates)['\"]" "${dirs[@]}" 2>/dev/null \
    | grep -vE '^[^:]+:[0-9]+:[[:space:]]*(//|\*|/\*|<!--|#)' \
    | grep -vE '^[^:]+:[0-9]+:[[:space:]]*import[[:space:]]+type[[:space:]{]')
  report ARCH-1 "$hits"
}

# E2E-7: fixed waits, focused tests, forced actions, XPath and .nth( in added lines of e2e spec files, drafts under
# .ai-dev-team/**/qa-artifacts/ included. The patterns live in the tool (tools/team_tool/snippets/lint.py).
check_e2e_lint() {
  local diff
  diff=$(added_diff e2e-lint ${@+"$@"}) || return 64
  report E2E-7 "$(printf '%s\n' "$diff" | "$(dirname "$0")/tool" snippet e2e-lint)"
}

check_list_storage() {
  local dirs=(${@+"$@"}) d
  if [ "${#dirs[@]}" -eq 0 ]; then
    while IFS= read -r d; do dirs+=("$d"); done < <(source_dirs)
  fi
  if [ "${#dirs[@]}" -eq 0 ]; then echo "LIST-4 n-a: no src directory"; return 0; fi
  # Storage access on a line that names list state; column visibility is allowed in localStorage.
  local hits
  hits=$(grep -rnEi "${SRC_EXT[@]}" "${SKIP_DIRS[@]}" \
    "(localStorage|sessionStorage|useLocalStorage|useSessionStorage|useStorage)[^;]*(filter|sort|search|order|query|page|offset)" \
    "${dirs[@]}" 2>/dev/null | grep -viE "column|\.(spec|test)\.")
  report LIST-4 "$hits"
}

# The default branch: origin/HEAD, else main, else master; empty when none exists.
default_branch() {
  local ref
  ref=$(git symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || true)
  for ref in $ref main master; do
    if git rev-parse --verify --quiet "$ref^{commit}" >/dev/null; then echo "$ref"; return 0; fi
  done
}

attribution_forbidden() {
  # The project forbids AI attribution when its settings blank the commit attribution or its CLAUDE.md says so.
  if [ -f .claude/settings.json ] && grep -Eq '"(commit|attribution)"[[:space:]]*:[[:space:]]*""' .claude/settings.json; then return 0; fi
  local f
  for f in CLAUDE.md .claude/CLAUDE.md; do
    [ -f "$f" ] && grep -Eiq 'no ai attribution|without ai attribution|no .?co-authored-by|never .*co-authored-by' "$f" && return 0
  done
  return 1
}

check_commits() {
  git rev-parse --git-dir >/dev/null 2>&1 || { echo "BASE-7 n-a: not a git repository"; return 0; }
  attribution_forbidden || { echo "BASE-7 n-a: the project does not forbid AI attribution (its CLAUDE.md and settings say nothing against it)"; return 0; }
  local base="${1:-}" branch
  if [ -n "$base" ]; then
    if ! git rev-parse --verify --quiet "$base^{commit}" >/dev/null; then
      echo "BASE-7 error: unknown base $base"
      return 64
    fi
  else
    base=$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || true)
    if [ -z "$base" ]; then
      branch=$(default_branch)
      [ -n "$branch" ] && base=$(git merge-base HEAD "$branch" 2>/dev/null || true)
      # On the default branch itself the merge-base is HEAD: there is nothing to compare against.
      if [ -n "$base" ] && [ "$base" = "$(git rev-parse HEAD 2>/dev/null)" ]; then base=""; fi
    fi
    if [ -z "$base" ]; then echo "BASE-7 n-a: no base — pass one"; return 0; fi
  fi
  local hits
  # One output line per message line, prefixed with the commit's short hash.
  hits=$(git log "$base..HEAD" --format='%x1e%h%n%B' 2>/dev/null \
    | awk 'BEGIN { RS = "\036" } NF { n = split($0, l, "\n"); for (i = 2; i <= n; i++) if (l[i] != "") print l[1] ": " l[i] }' \
    | grep -Ei \
    "co-authored-by:.*(claude|anthropic|copilot|chatgpt|openai|cursor|gemini)|generated (with|by).*(claude|copilot|chatgpt|gemini|\bai\b)|noreply@anthropic\.com|🤖")
  report BASE-7 "$hits"
}

check_prerelease() {
  local files=() f hits=""
  while IFS= read -r f; do files+=("$f"); done < <(find . \( -name node_modules -o -name .git -o -name dist \
    -o -name build -o -name Pods -o -name .dart_tool -o -name vendor -o -path '*/android/app/build' -o -path '*/ios/Pods' \) -prune -o \
    -type f \( -name package.json -o -name pubspec.yaml \) -print)
  if [ "${#files[@]}" -eq 0 ]; then echo "TOOL-2 n-a: no package.json or pubspec.yaml"; return 0; fi
  # A pre-release tag anywhere in the version string: plain, after >=, <, ~, ^, or in an npm: alias.
  # The project's own top-level "version" (package.json) is not a dependency; a top-level
  # pubspec.yaml version has no indent and is never matched.
  local tags="(alpha|beta|rc|canary|next|nightly|dev|pre)"
  hits=$(grep -nEi "(\"[@a-z0-9_./-]+\":[[:space:]]*\"[^\"]*|^[[:space:]]+[a-z0-9_]+:[[:space:]]*[^#]*)[0-9]+\.[0-9]+\.[0-9]+-$tags" \
    "${files[@]}" /dev/null 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*"version"[[:space:]]*:')
  report TOOL-2 "$hits"
}

check_ai_look() {
  local dirs=(${@+"$@"}) d
  if [ "${#dirs[@]}" -eq 0 ]; then
    while IFS= read -r d; do dirs+=("$d"); done < <(source_dirs)
  fi
  if [ "${#dirs[@]}" -eq 0 ]; then echo "REAL n-a: no src directory"; return 0; fi
  local status=0 hits
  # Mocks, stories, tests and fixtures may hold placeholder data; example.com is the reserved
  # placeholder domain (RFC 2606) and is correct in placeholders.
  hits=$(grep -rnEi "${SRC_EXT[@]}" --include='*.html' --include='*.json' --include='*.dart' "${SKIP_DIRS[@]}" \
    --exclude-dir=__mocks__ --exclude-dir=__tests__ --exclude-dir=tests --exclude-dir=test --exclude-dir=fixtures \
    --exclude-dir=e2e --exclude='*.stories.*' --exclude='*.spec.*' --exclude='*.test.*' --exclude='*fixtures*' \
    "lorem ipsum|john doe|jane doe|acme (inc|corp)" "${dirs[@]}" 2>/dev/null \
    | grep -viE '(^|/)(__mocks__|__tests__|tests?|fixtures|e2e)/|\.(spec|test|stories)\.|fixtures')
  report REAL-2 "$hits" || status=1
  hits=$(grep -rnE "${SRC_EXT[@]}" --include='*.css' --include='*.scss' "${SKIP_DIRS[@]}" \
    "bg-clip-text[^\"']*text-transparent|text-transparent[^\"']*bg-clip-text|background-clip:[[:space:]]*text" "${dirs[@]}" 2>/dev/null)
  report REAL-4 "$hits" || status=1
  return "$status"
}

check_flutter_overflow() {
  local log="${1:-}"
  if [ -z "$log" ] || [ ! -f "$log" ]; then echo "usage: $0 flutter-overflow <log file>" >&2; return 64; fi
  report COMPACT-6 "$(grep -nE "overflowed by" "$log" /dev/null)"
}

sha1_stdin() {
  if command -v sha1sum >/dev/null 2>&1; then sha1sum | awk '{ print $1 }'
  elif command -v shasum >/dev/null 2>&1; then shasum -a 1 | awk '{ print $1 }'
  else openssl sha1 | awk '{ print $NF }'
  fi
}

# Same tree, same id: HEAD, the diff of tracked files against it and every untracked,
# non-ignored file (name and content, sorted). Outside git: the newest 200 file mtimes.
# The team's own output (.ai-dev-team/, _workspace*, .claude/) is left out, so writing screenshots or
# notes does not change the id of the code under test.
build_id() {
  local top
  if top=$(git rev-parse --show-toplevel 2>/dev/null) && [ -n "$top" ]; then
    (
      cd "$top" || exit 1
      local listed=(--others)
      if git rev-parse --verify --quiet HEAD >/dev/null; then
        git rev-parse HEAD
        git -c core.quotepath=off diff --no-ext-diff --no-color --binary HEAD -- . ':(exclude)_workspace*' ':(exclude).claude' ':(exclude).ai-dev-team'
      else
        echo "no-head"
        listed=(--cached --others)
      fi
      git ls-files -z "${listed[@]}" --exclude-standard -- . ':(exclude)_workspace*' ':(exclude).claude' ':(exclude).ai-dev-team' | LC_ALL=C sort -z -u | while IFS= read -r -d '' f; do
        printf '%s\0' "$f"
        [ -f "$f" ] && cat "$f"
        printf '\0'
      done
    ) | sha1_stdin
  else
    local fmt=(-f '%m %N')
    if stat -c '%Y %n' . >/dev/null 2>&1; then fmt=(-c '%Y %n'); fi
    find . \( -name node_modules -o -name .git -o -name '_workspace*' -o -name .claude -o -name .ai-dev-team \) -prune -o -type f -print0 \
      | xargs -0 stat "${fmt[@]}" 2>/dev/null | LC_ALL=C sort -k1,1nr -k2 | head -n 200 | sha1_stdin
  fi
}

check="${1:-}"
[ "$#" -gt 0 ] && shift
check_staged_media() {
  git rev-parse --git-dir >/dev/null 2>&1 || { echo "BASE-7 ok (not a git repository)"; return 0; }
  local hits
  hits=$(git diff --cached --name-only --diff-filter=AM -- .ai-dev-team \
    | grep -iE '\.(png|jpe?g|webp|gif|mp4|webm)$' | sed 's|$|: staged image or video (git rm --cached it, fix .ai-dev-team/.gitignore)|')
  # Elsewhere (sample data, assets), staged images and video over ~200 KB are reported for recompression.
  local f size big=""
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    size=$(wc -c < "$f" | tr -d ' ')
    [ "$size" -gt 204800 ] && big="${big}${f}: staged media of $((size / 1024)) KB outside .ai-dev-team (recompress to about 150 KB or reference an existing image)"$'\n'
  done < <(git diff --cached --name-only --diff-filter=AM | grep -v '^\.ai-dev-team/' | grep -iE '\.(png|jpe?g|webp|gif|mp4|webm)$' || true)
  report BASE-7 "$(printf '%s\n%s' "$hits" "$big" | sed '/^$/d')"
}

check_tracked_media() {
  git rev-parse --git-dir >/dev/null 2>&1 || { echo "BASE-7 ok (not a git repository)"; return 0; }
  # -z: a name git would quote (non-ASCII, spaces) reaches git rm as it is
  local hits="" f n=0 list
  list=$(mktemp "${TMPDIR:-/tmp}/ai-dev-team-media.XXXXXX") || return 2
  while IFS= read -r -d '' f; do
    case $(printf '%s' "$f" | tr '[:upper:]' '[:lower:]') in *.png|*.jpg|*.jpeg|*.webp|*.gif|*.mp4|*.webm) ;; *) continue ;; esac
    printf '%s\0' "$f" >> "$list"; hits="$hits$f"$'\n'; n=$((n + 1))
  done < <(git ls-files -z -- .ai-dev-team)
  if [ "$n" -gt 0 ] && [ "${1:-}" = "--fix" ]; then
    if ! xargs -0 git rm --cached -q -- < "$list"; then
      rm -f "$list"; echo "BASE-7 tracked-media --fix: git rm --cached failed (see above); the files are still tracked" >&2; return 1
    fi
    rm -f "$list"
    echo "BASE-7 fixed: $n image/video file(s) removed from the index (kept on disk); commit the removal"
    return 0
  fi
  rm -f "$list"
  report BASE-7 "$(printf '%s' "$hits" | sed '/^$/d; s|$|: tracked image or video (tracked-media --fix)|')"
}

env_drift() {
  local env="${1:-.env}" example="" f
  for f in .env.example .env.dist .env.sample; do [ -f "$f" ] && { example="$f"; break; }; done
  if [ -z "$example" ]; then echo "env-drift n-a: no .env.example / .env.dist / .env.sample"; return 0; fi
  if [ ! -f "$env" ]; then echo "env-drift: $env missing; copy $example and fill in the secrets"; return 1; fi
  keys() { sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}\([A-Za-z_][A-Za-z0-9_]*\)=.*/\2/p' "$1" | LC_ALL=C sort -u; }
  pairs() { sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}\([A-Za-z_][A-Za-z0-9_]*\)=\(.*\)$/\2=\3/p' "$1" \
    | grep -viE '^[^=]*(PASS|SECRET|TOKEN|KEY|SALT|PRIVATE)[^=]*=' | LC_ALL=C sort -u; }
  local missing extra differs
  missing=$(LC_ALL=C comm -23 <(keys "$example") <(keys "$env"))
  extra=$(LC_ALL=C comm -13 <(keys "$example") <(keys "$env"))
  differs=$(LC_ALL=C comm -23 <(pairs "$example") <(pairs "$env") | sed 's/=.*//' \
    | LC_ALL=C comm -12 - <(keys "$env"))
  if [ -z "$missing" ] && [ -z "$extra" ] && [ -z "$differs" ]; then echo "env-drift ok: $env matches the keys of $example"; return 0; fi
  [ -n "$missing" ] && printf '%s\n' "$missing" | sed "s|^|env-drift missing in $env (present in $example): |"
  [ -n "$extra" ] && printf '%s\n' "$extra" | sed "s|^|env-drift only in $env: |"
  [ -n "$differs" ] && printf '%s\n' "$differs" | sed "s|^|env-drift value differs from $example (may be a local choice): |"
  [ -n "$missing" ] && return 1
  return 0
}

# COST-5: the final report waits until this project's team Chrome is closed (the guard checks it in leader sessions)
team_chrome() {
  if bash "$(dirname "$0")/team-browser.sh" running; then
    echo "COST-5 team-chrome: this project's team Chrome still runs: \$TEAM_BIN/team-browser.sh stop"
    return 1
  fi
  echo "COST-5 team-chrome ok"
}

raw_tabs() {
  local dirs=() d hits files status=0
  local near="(from|import|import *\\(|require *\\() *['\"]\\.\\.?/"
  [ $# -gt 0 ] || set -- "${TEAM_WS:-.ai-dev-team/workspace}/qa-artifacts"
  for d in "$@"; do [ ! -d "$d" ] || dirs+=("$d"); done
  if [ "${#dirs[@]}" -eq 0 ]; then echo "COST-5 raw-tabs n-a: no $*"; echo "BASE-29 raw-tabs n-a: no $*"; return 0; fi
  files=$(find "${dirs[@]}" -name node_modules -prune -o -type f \
    \( -name '*.mjs' -o -name '*.cjs' -o -name '*.js' -o -name '*.ts' -o -name '*.py' \) -print | sort)
  # no script connects, so none can get the context from a module either
  [ -n "$(printf '%s\n' "$files" | tr '\n' '\0' | xargs -0 grep -lE 'connectOverCDP|connect_over_cdp' 2>/dev/null)" ] || files=""
  # In a script that uses the profile's context as a value or imports such a module, every newPage() counts but those
  # on a browser or on a name set from newContext(). `contexts()[0].cookies()` and the like use no context as a value.
  hits=$(printf '%s\n' "$files" | while IFS= read -r file; do
    [ -n "$file" ] || continue
    shared=0
    if [ "${file##*.}" != py ]; then
      grep -qE "$near" "$file" && shared=1
    elif grep -qE '^ *from +\.' "$file"; then
      shared=1
    else
      for d in $(sed -nE 's/^ *(from|import) +([A-Za-z_][A-Za-z0-9_]*).*/\2/p' "$file"); do
        [ ! -f "$(dirname "$file")/$d.py" ] || shared=1
      done
    fi
    [ "$shared" = 1 ] || grep -qE 'connectOverCDP|connect_over_cdp' "$file" || continue
    grep -qiE 'lightpanda|(connectOverCDP|connect_over_cdp)\(.wss?:' "$file" && continue
    awk -v profile="$shared" '
      BEGIN { own["browser"] = 1 }
      { raw[NR] = $0; line = $0
        if (FILENAME ~ /\.py$/) sub(/(^|[ \t])#.*/, "", line); else sub(/(^|[ \t])\/\/.*/, "", line)
        gsub(/new_page/, "newPage", line); gsub(/new_context/, "newContext", line); gsub(/[?!]\./, ".", line)
        code[NR] = line
        value = line; gsub(/contexts(\(\))?(\[0\]|\.at\(0\))\.[a-mo-zA-Z]/, "", value)
        if (value ~ /contexts(\(\)|\[| *$|:)/) profile = 1
        rest = line
        while (match(rest, /[A-Za-z0-9_$.]+ *=[^=>]/)) {
          name = substr(rest, RSTART, RLENGTH); sub(/ *=.$/, "", name); rest = substr(rest, RSTART + RLENGTH - 1)
          set = rest; sub(/;.*/, "", set)
          if (set ~ /contexts/ && set !~ /newContext/) taken[name] = 1
          else if (set ~ /newContext|connectOverCDP|connect_over_cdp|launch/) own[name] = 1
        } }
      END { for (n = 1; n <= NR; n++) {
          rest = code[n]; hit = 0
          while (match(rest, /\.newPage *\(/)) {
            before = substr(rest, 1, RSTART - 1); rest = substr(rest, RSTART + RLENGTH)
            if (before ~ /\.context(\(\))?$/) { hit = 1; continue }
            if (!profile || before ~ /newContext\(.*\)$/) continue
            name = before; sub(/.*[^A-Za-z0-9_$.]/, "", name)
            if (name == "" || !(name in own) || (name in taken)) hit = 1
          }
          if (hit) { text = raw[n]; sub(/^[ \t]+/, "", text); print FILENAME ":" n ": " substr(text, 1, 160) } } }
    ' "$file"
  done)
  report COST-5 "$hits" || status=1
  "$(dirname "$0")/tool" snippet user-chrome "${dirs[@]}" || { d=$?; [ "$status" = 1 ] || status=$d; }
  return "$status"
}

proof_hash() {
  local f listed bad=0
  [ $# -gt 0 ] || { echo "usage: $0 proof-hash <file...>" >&2; return 64; }
  for f in "$@"; do
    [ -f "$f" ] && [ -r "$f" ] || { echo "proof-hash: not a readable file: $f" >&2; bad=1; }
  done
  [ "$bad" = 0 ] || return 64
  listed=$(for f in "$@"; do printf '%s\n' "${f#./}"; done | LC_ALL=C sort -u | while IFS= read -r f; do
    printf '%s  %s\n' "$(sha1_stdin < "$f")" "$f"
  done)
  printf '%s\n' "$listed" | sha1_stdin | cut -c1-12
}

proof_table() {
  local notes="${1:-}" rows n why cmd files hash f missing total=0 status=0 list na=""
  [ -f "$notes" ] || { echo "usage: $0 proof-table <notes>" >&2; return 64; }
  # one line per row, its fields split by \037: line, what is wrong with the row, command, files, hash
  rows=$(awk '
    BEGIN { split("Result Command Files Hash", column, " ") }
    function clean(s) { gsub(/`/, "", s); gsub(/\001/, "|", s); gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
    { sub(/\r$/, "") }
    /^#+[ \t]/ {
      match($0, /^#+/); level = RLENGTH
      if (tolower($0) ~ /^#+[ \t]+proof results/) { on = 1; own = (level > 2 ? level : 2); next }
      if (level <= own) on = 0
    }
    !on { next }
    index($0, "n-a: no proof scripts") == 1 { print "n-a\037"; next }
    { line = $0; gsub(/\\\|/, "\001", line); cells = line; pipes = gsub(/\|/, "", cells) }
    line !~ /^[ \t]*\|/ && pipes < 3 { next }
    line ~ /^[ \t|:-]+$/ && line ~ /--/ { next }
    { sub(/^[ \t]*\|/, "", line); sub(/\|[ \t]*$/, "", line)
      n = split(line, c, "|"); for (i = 1; i <= n; i++) c[i] = clean(c[i])
      if (tolower(c[1] " " c[2] " " c[3] " " c[4]) == "result command files hash") next
      why = ""
      if (n != 4) why = n " cells, not 4; write a pipe inside a cell as \\|"
      else for (i = 4; i > 0; i--) if (c[i] == "") why = "empty " column[i] " cell"
      printf "%d\037%s\037%s\037%s\037%s\n", NR, why, c[2], c[3], c[4] }' "$notes")
  while IFS=$'\037' read -r n why cmd files hash; do
    [ -n "$n" ] || continue
    if [ "$n" = n-a ]; then na=1; continue; fi
    total=$((total + 1))
    if [ -n "$why" ]; then
      echo "COST-23 malformed $notes:$n: ${cmd:-(no command)} ($why)"
      status=1
      continue
    fi
    IFS=$', \t' read -r -a list <<EOF
$files
EOF
    missing=""
    for f in ${list[@]+"${list[@]}"}; do [ -f "$f" ] || missing="$missing $f"; done
    if [ -n "$missing" ]; then why="missing:$missing"
    elif [ "$(proof_hash ${list[@]+"${list[@]}"} 2>/dev/null)" != "$hash" ]; then why="a file changed since the run"
    else continue
    fi
    echo "COST-23 stale $notes:$n: $cmd ($why)"
    status=1
  done <<EOF
$rows
EOF
  if [ "$total" -eq 0 ]; then
    if [ -n "$na" ]; then echo "COST-23 n-a: $notes says no proof scripts"; return 0; fi
    echo "COST-23 missing $notes: no row under ## Proof results; a task without its own proof scripts has a line starting \`n-a: no proof scripts\` there"
    return 1
  fi
  [ "$status" -ne 0 ] || echo "COST-23 ok: $total rows"
  return "$status"
}

fan_out() {
  if [ $# -eq 0 ]; then
    set -- "${TEAM_WS:-.ai-dev-team/workspace}/qa-artifacts"
    [ -d "$1" ] || { echo "COST-23 fan-out n-a: no $1"; return 0; }
  fi
  "$(dirname "$0")/tool" snippet fan-out "$@"
}

stray_team_files() {
  local hits="" d
  hits=$(left_to_close .ai-dev-team)
  hits="${hits:+$hits$'\n'}"
  for d in .superpowers _workspace .claude/team; do [ -e "$d" ] && hits="$hits$d/: move to \$TEAM_WS (team-paths.md §4)"$'\n'; done
  for d in _workspace_*; do [ -e "$d" ] && hits="$hits$d/: move to \$TEAM_STATE"$'\n'; done
  # Mockup code inside a source tree (lib/mockup*, src/mockup*, apps/*/lib/mockup*): design drafts belong in $TEAM_WS.
  while IFS= read -r d; do [ -n "$d" ] && hits="$hits$d: design draft in the source tree (DESIGN-3)"$'\n'; done \
    < <(find . -path ./node_modules -prune -o -path ./.git -prune -o -path ./.ai-dev-team -prune -o -type d \
        \( -path '*/lib/mockup*' -o -path '*/src/mockup*' \) -print 2>/dev/null | head -20)
  if [ -z "$hits" ]; then echo "stray-team-files ok"; return 0; fi
  printf '%s' "$hits" | sed '/^$/d; s|^|stray-team-files |'
  return 1
}

task_tree() {
  # Writes the current tree (tracked + untracked, ignored files and .ai-dev-team/ excluded) to the object store
  # through a copy of the index, and prints its id. The real index and the working tree are not changed.
  local idx tmp tree
  idx=$(git rev-parse --git-path index)
  tmp=$(mktemp "${TMPDIR:-/tmp}/ai-dev-team-index.XXXXXX") || return 2
  if [ -f "$idx" ]; then cp "$idx" "$tmp"; else rm -f "$tmp"; fi
  # tracked team files leave the copy too: their staged or committed state would otherwise differ between the base
  # and now when the user commits team files during the task
  GIT_INDEX_FILE="$tmp" git rm -r -q --cached --ignore-unmatch -- .ai-dev-team >/dev/null &&
    GIT_INDEX_FILE="$tmp" git add -A -- . ':(exclude).ai-dev-team' >/dev/null &&
    tree=$(GIT_INDEX_FILE="$tmp" git write-tree) && [ -n "$tree" ] ||
    { rm -f "$tmp"; echo "task-tree: git could not record the working tree (see the git error above)" >&2; return 2; }
  rm -f "$tmp"
  echo "$tree"
}

task_base() {
  local id="${1:-}" dir=.ai-dev-team/workspace/.task-base tree
  [ -n "$id" ] || { echo "usage: $0 task-base <task id>" >&2; return 64; }
  git rev-parse --git-dir >/dev/null 2>&1 || { echo "task-base n-a: not a git repository"; return 0; }
  mkdir -p "$dir"
  tree=$(task_tree) || return 2
  echo "$tree" > "$dir/$id"
  echo "task-base $id $tree"
}

agent_context() {
  local dir="${1:-$PWD}" minutes="${2:-30}"
  "$(dirname "$0")/tool" snippet agent-context "$dir" "$minutes"
}

run_cost() {
  local dir="${1:-$PWD}" since="${2:-}"
  "$(dirname "$0")/tool" snippet run-cost "$dir" "$since"
}

review_groups() {
  local base="${1:-}" head="${2:-}" diff
  [ -n "$base" ] || { echo "usage: $0 review-groups <base> [head] | <a..b>" >&2; return 64; }
  case "$base" in *..*) set -- "$base" ;; *) [ -n "$head" ] || head=$(task_tree) || return 2; set -- "$base" "$head" ;; esac
  diff=$(mktemp "${TMPDIR:-/tmp}/ai-dev-team-review.XXXXXX") || return 2
  if git -c core.quotePath=false diff --no-color --no-ext-diff -M --src-prefix=a/ --dst-prefix=b/ "$@" -- \
      . ":(exclude).ai-dev-team" > "$diff" && "$(dirname "$0")/tool" snippet review-groups < "$diff"; then
    echo "scope: git diff -M $* -- . ':(exclude).ai-dev-team'"
  else
    rm -f "$diff"
    return 2
  fi
  rm -f "$diff"
}

task_diff() {
  local id="${1:-}" dir=.ai-dev-team/workspace/.task-base base now
  [ -n "$id" ] || { echo "usage: $0 task-diff <task id> [git diff options] [-- paths]" >&2; return 64; }
  shift
  base=$(cat "$dir/$id" 2>/dev/null) || { echo "task-diff: no base for $id; the leader records it with task-base when the task starts" >&2; return 64; }
  now=$(task_tree) || return 64
  git diff "$base" "$now" ${@+"$@"}
}

# The added lines of a task (<id>, from its task base) or of the given files (-- <files>), as a -U0 diff.
added_diff() {
  local name="$1" diff f; shift
  if [ "${1:-}" = "--" ]; then shift; diff=$(git diff -U0 HEAD -- "$@" 2>/dev/null)
    for f in "$@"; do git ls-files --error-unmatch -- "$f" >/dev/null 2>&1 || diff+=$'\n'$(git diff -U0 --no-index /dev/null "$f" 2>/dev/null); done
  elif [ -n "${1:-}" ] && [ -f ".ai-dev-team/workspace/.task-base/$1" ]; then diff=$(task_diff "$1" -U0) || return 64
  elif [ -n "${1:-}" ]; then
    git rev-parse --git-dir >/dev/null 2>&1 || { echo "$name: not a git repository and no task base for $1" >&2; return 64; }
    echo "$name: no task base for $1 — using uncommitted changes against HEAD" >&2
    diff=$(git diff -U0 HEAD 2>/dev/null)
    while IFS= read -r f; do [ -n "$f" ] && diff+=$'\n'$(git diff -U0 --no-index /dev/null "$f" 2>/dev/null); done \
      < <(git ls-files --others --exclude-standard | grep -v '^\.ai-dev-team/')
  else echo "usage: $0 $name <task id> | -- <files...>" >&2; return 64; fi
  printf '%s\n' "$diff"
}

# The tags come from tools/team_tool/snippets/lint.py, which the guard's edit check shares.
check_comments() {
  local diff hits
  diff=$(added_diff comments ${@+"$@"}) || return 64
  hits=$(printf '%s\n' "$diff" | "$(dirname "$0")/tool" snippet comments)
  [ -n "$hits" ] || { echo "BASE-6 ok"; return 0; }
  printf '%s\n' "$hits" | sed 's|^|BASE-6 |'
  ! printf '%s\n' "$hits" | grep -qv ': \[other\] '
}

related_tests() {
  local files f stem tests
  if [ "${1:-}" = "--" ]; then shift; files=$(printf '%s\n' "$@")
  elif [ -n "${1:-}" ] && [ -f ".ai-dev-team/workspace/.task-base/$1" ]; then
    files=$(task_diff "$1" --name-only) || return 64
    files=$(printf '%s\n' "$files" | grep -v '^\.ai-dev-team/')
  elif [ -n "${1:-}" ]; then
    git rev-parse --git-dir >/dev/null 2>&1 || { echo "related-tests: not a git repository and no task base for $1" >&2; return 64; }
    # On stderr: written before the sorted list, and the list on stdout stays file paths only.
    echo "related-tests: no task base for $1 — using uncommitted changes against HEAD" >&2
    files=$( { git diff --name-only HEAD 2>/dev/null; git ls-files --others --exclude-standard; } | grep -v '^\.ai-dev-team/' | sort -u)
  else echo "usage: $0 related-tests <task id> | -- <files...>" >&2; return 64; fi
  tests=$( { git ls-files; git ls-files --others --exclude-standard; } 2>/dev/null |
    grep -v '^\.ai-dev-team/' |
    grep -E '(^|/)(test|tests|spec|__tests__|integration_test)/|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$|Test\.[a-z]+$|(^|/)test_[^/]+\.py$' |
    sort -u)
  [ -n "$tests" ] || return 0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    printf '%s\n' "$tests" | grep -qxF "$f" && { echo "$f"; continue; }
    stem=$(basename "$f"); stem=${stem%.*}
    [ ${#stem} -ge 3 ] || continue
    printf '%s\n' "$tests" | while IFS= read -r t; do
      [ -f "$t" ] && grep -qwF "$stem" "$t" 2>/dev/null && echo "$t"
    done
  done <<EOF_FILES
$files
EOF_FILES
}

# Test files of the repository (tracked + untracked, or every file outside git), team and build folders left out.
test_files() {
  local all
  if git rev-parse --git-dir >/dev/null 2>&1; then
    all=$( { git ls-files; git ls-files --others --exclude-standard; } 2>/dev/null)
  else
    all=$(find . \( -name node_modules -o -name vendor -o -name .git -o -name dist -o -name build -o -name coverage \
      -o -name .dart_tool -o -name .ai-dev-team -o -name Pods \) -prune -o -type f -print 2>/dev/null | sed 's|^\./||')
  fi
  printf '%s\n' "$all" |
    grep -vE '(^|/)(\.ai-dev-team|node_modules|vendor|dist|build|coverage|\.dart_tool|Pods)/' |
    grep -E '(^|/)(test|tests|spec|__tests__|integration_test)/|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$|Test\.[a-z]+$|(^|/)test_[^/]+\.py$' |
    sort -u
}

guard_coverage() {
  # Meta tests (tests that scan the source tree instead of exercising code) that neither the profile's
  # "## Guard map" nor its guard command names, by path or basename (BASE-25).
  local profile="${1:-}" text tests t base hits="" count=0 total=0
  if [ -z "$profile" ]; then
    if [ -n "${TEAM_STATE:-}" ] && [ -f "$TEAM_STATE/project-profile.md" ]; then profile="$TEAM_STATE/project-profile.md"
    else profile=.ai-dev-team/project-profile.md; fi
  fi
  [ -f "$profile" ] || { echo "usage: $0 guard-coverage [profile]  (no profile at $profile)" >&2; return 64; }
  # Guard text: the "## Guard map" section, a front-matter "guard:" line and Commands rows whose purpose starts with guard.
  text=$(awk '
    /^## Guard map/ { g = 1; print; next }
    /^## / { g = 0 }
    g { print; next }
    /^[[:space:]]*guard[[:space:]]*:/ { print; next }
    /^\|[[:space:]]*`?guard/ { print }' "$profile")
  tests=$(test_files)
  local walkers='listSync\([^)]*recursive|Directory\([^)]*\)\.(list|listSync)\(|readdirSync|readdir\(|globSync|fast-glob|\bglob\(|os\.walk\(|\.rglob\(|glob\.glob\(|RecursiveDirectoryIterator|scandir\(|filepath\.Walk|WalkDir|Files\.walk\('
  while IFS= read -r t; do
    [ -n "$t" ] && [ -f "$t" ] || continue
    base=$(basename "$t")
    if ! printf '%s\n' "$base" | grep -qiE 'no_raw|guard|lint.*_test|convention' &&
       ! grep -qE "$walkers" "$t" 2>/dev/null; then continue; fi
    total=$((total + 1))
    printf '%s\n' "$text" | grep -qF -e "$t" -e "$base" && continue
    hits="${hits}guard-coverage uncovered: $t"$'\n'
    count=$((count + 1))
  done <<EOF_T
$tests
EOF_T
  printf '%s' "$hits"
  if [ "$count" -gt 0 ]; then
    echo "guard-coverage: $count of $total meta test(s) not named in the Guard map or guard command of $profile"
    return 1
  fi
  echo "guard-coverage ok: $total meta test(s), all named in $profile"
}

guard_line() {
  # The guard counts only when the notes quote every part of the profile's guard command as written (BASE-25):
  # parts split at && / || / ; may sit on separate lines or behind a wrapper such as run-heavy.sh, but a part
  # narrowed to some files or one package does not match.
  local notes="${1:-}" profile="${2:-}" cmds c part missing
  if [ -z "$profile" ]; then
    if [ -n "${TEAM_STATE:-}" ] && [ -f "$TEAM_STATE/project-profile.md" ]; then profile="$TEAM_STATE/project-profile.md"
    else profile=.ai-dev-team/project-profile.md; fi
  fi
  [ -f "$notes" ] && [ -f "$profile" ] || { echo "usage: $0 guard-line <notes> [profile]" >&2; return 64; }
  cmds=$(awk -F'`' '
    /^\|[[:space:]]*guard/ && NF >= 3 { print $2; next }
    /^[[:space:]]*guard[[:space:]]*:/ { sub(/^[[:space:]]*guard[[:space:]]*:[[:space:]]*/, ""); gsub(/`/, ""); if ($0 != "") print }' "$profile")
  [ -n "$cmds" ] || { echo "BASE-25 n-a: no guard command in $profile"; return 0; }
  while IFS= read -r c; do
    [ -n "$c" ] || continue
    missing=""
    while IFS= read -r part; do
      [ -n "$part" ] || continue
      grep -qF -- "$part" "$notes" || missing="${missing}  ${part}"$'\n'
    done <<EOF_P
$(printf '%s\n' "$c" | awk '{ gsub(/[[:space:]]*(&&|\|\||;)[[:space:]]*/, "\n"); print }' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
EOF_P
    [ -z "$missing" ] && { echo "BASE-25 ok: $c"; return 0; }
  done <<EOF_G
$cmds
EOF_G
  echo "BASE-25 $notes: the profile guard is not quoted as written (narrowed or not run); parts missing:"
  printf '%s' "$missing"
  return 1
}

# 1: the output of a merged worktree goes even when it is fresh or a heavy command names it (end-clean).
DISK_AT_ONCE=0

disk_check() {
  local fix=0 a
  local -a args=()
  for a in ${@+"$@"}; do
    if [ "$a" = "--fix" ]; then fix=1; else args+=("$a"); fi
  done
  local repo="${args[0]:-.}" min_gb="${args[1]:-20}" free_kb free_gb status=0 wt="" head="" line
  printf '%s' "$min_gb" | grep -Eq '^[0-9]+$' || { echo "usage: $0 disk [repo] [min free GB] [--fix]" >&2; return 64; }
  repo=$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null) ||
    { echo "usage: $0 disk [repo] [min free GB] [--fix]: ${args[0]:-.} is no git work tree" >&2; return 64; }
  DISK_FIX=$fix
  DISK_TOTAL_KB=0
  local min_mb="${AI_DEV_TEAM_DISK_MIN_MB:-100}"
  printf '%s' "$min_mb" | grep -Eq '^[0-9]+$' || min_mb=100
  DISK_MIN_KB=$((min_mb * 1024))
  DISK_HEAVY=$("$(dirname "$0")/run-heavy.sh" --status --whole 2>/dev/null | grep -E '^slot [0-9]+/[0-9]+: ' | grep -Ev ': free$' || true)
  while IFS= read -r line; do
    case "$line" in
      "worktree "*) disk_worktree "$repo" "$wt" "$head" || status=1; wt="${line#worktree }"; head="" ;;
      "HEAD "*) head="${line#HEAD }" ;;
    esac
  done <<EOF_W
$(git -C "$repo" worktree list --porcelain)
EOF_W
  disk_worktree "$repo" "$wt" "$head" || status=1
  if [ "$DISK_TOTAL_KB" -gt 0 ]; then
    if [ "$fix" -eq 1 ]; then echo "COST-22 freed $((DISK_TOTAL_KB / 1024)) MB of ignored output in merged worktrees"
    else echo "COST-22 merged worktrees hold $((DISK_TOTAL_KB / 1024)) MB of ignored output (disk --fix deletes it)"; fi
  fi
  # Separate build output directories of tasks (a CARGO_TARGET_DIR or build folder under qa-artifacts): an archive's
  # goes with it, another old workspace folder's now, the live one's once its task is merged or done.
  local out kb tdir
  while IFS= read -r out; do
    [ -d "$out" ] || continue
    kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
    [ -n "$kb" ] && [ "$kb" -ge "$DISK_MIN_KB" ] || continue
    if in_archive "$repo" "$out"; then
      echo "COST-22 archived task build output: $out $((kb / 1024)) MB — prune-archives deletes it with its archive"; status=1
      continue
    fi
    case "${out#"$repo/.ai-dev-team/"}" in
      workspace_*/*)
        if [ "$fix" -eq 0 ]; then
          echo "COST-22 archived task build output: $out $((kb / 1024)) MB — delete it (disk --fix)"; status=1
        elif [ -L "$out" ]; then
          echo "COST-22 kept $out: a symlink"; status=1
        elif holds_claude_config "$out"; then
          echo "COST-22 kept $out: holds a Claude config"; status=1
        elif rm -rf -- "$out" 2>/dev/null; then
          echo "COST-22 removed archived task build output: $out $((kb / 1024)) MB"
        else
          echo "COST-22 failed to remove $out $((kb / 1024)) MB (permissions or a file in use)"; status=1
        fi ;;
      *) echo "COST-22 task build output: $out $((kb / 1024)) MB — delete it once its task is merged or done (clean-task)" ;;
    esac
  done <<EOF_T
$(for tdir in "$repo"/.ai-dev-team/workspace*/qa-artifacts/*/; do [ -d "$tdir" ] && build_out "${tdir%/}"; done)
EOF_T
  free_kb=$(df -Pk "$repo" | awk 'NR == 2 { print $4 }')
  free_gb=$((free_kb / 1048576))
  if [ "$fix" -eq 1 ] && [ "$free_gb" -lt "$min_gb" ] && [ -n "$DISK_HEAVY" ] && grep -Eq '\|[[:space:]]*done[[:space:]]*\|' "$repo/.ai-dev-team/workspace/02_tasks.md" 2>/dev/null; then
    echo "COST-22 kept the build output of done tasks: a heavy command is running; run disk --fix again once run-heavy.sh --status shows every slot free"
    status=1
  elif [ "$fix" -eq 1 ] && [ "$free_gb" -lt "$min_gb" ] && [ -f "$repo/.ai-dev-team/workspace/02_tasks.md" ]; then
    local ws="$repo/.ai-dev-team/workspace" tid
    for tid in $(awk -F'|' '
        function cell(i) { c = $i; gsub(/^[[:space:]]+|[[:space:]]+$/, "", c); return c }
        /^## Notes/ { exit }
        !/^\|/ { col = 0 }
        !col && /^\|/ { for (i = 2; i <= NF; i++) if (cell(i) == "Status") col = i; next }
        col && cell(col) == "done" { print cell(2) }' "$ws/02_tasks.md" | sort -u); do
      printf '%s' "$tid" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9_.-]*$' || continue
      clean_task_out "$ws" "$tid" | grep -E '^COST-22 (removed|kept)' | sed "s/^COST-22 /COST-22 done task $tid: /"
    done
    free_kb=$(df -Pk "$repo" | awk 'NR == 2 { print $4 }')
    free_gb=$((free_kb / 1048576))
  fi
  # A build outside run-heavy.sh is not seen in DISK_HEAVY, so incremental caches go only below the floor.
  if [ "$fix" -eq 1 ] && [ "$free_gb" -lt "$min_gb" ]; then
    local inc
    for inc in "$repo"/target/*/incremental; do
      [ -d "$inc" ] && [ ! -L "$inc" ] || continue
      if [ -n "$DISK_HEAVY" ]; then
        echo "COST-22 kept $inc: a heavy command is running; run disk --fix again once run-heavy.sh --status shows every slot free"
        status=1; continue
      fi
      kb=$(du -sk "$inc" 2>/dev/null | awk '{ print $1 }')
      if rm -rf -- "$inc" 2>/dev/null; then echo "COST-22 removed incremental cache: $inc $(( ${kb:-0} / 1024 )) MB"
      else echo "COST-22 failed to remove $inc (permissions or a file in use)"; status=1; fi
    done
    free_kb=$(df -Pk "$repo" | awk 'NR == 2 { print $4 }')
    free_gb=$((free_kb / 1048576))
  fi
  if [ "$free_gb" -lt "$min_gb" ]; then
    echo "COST-22 disk: ${free_gb}G free (below ${min_gb}G) — waiting: start no new worktree task"
    status=1
  else
    echo "COST-22 disk: ${free_gb}G free — ok"
  fi
  return "$status"
}

# What a close still has to do under <state>, with its command; fails when there is nothing.
left_to_close() {
  local f what status=1
  for f in "$1"/closing "$1"/workspace/02_tasks*.md; do
    case "$f" in */closing) what="unfinished close" ;; */02_tasks.md|*/02_tasks-log.md) continue ;; *) what="second board" ;; esac
    [ -e "$f" ] || continue
    echo "COST-22 $what $f: \"$0\" prune-archives \"$1\" --close ends it, with the board this session works from (or all) as the last argument when there are several (dev-team references/team-paths.md §6); a board that stays, in use by another session, is named in the final report"
    status=0
  done
  return "$status"
}

end_clean() {
  local fix=0 a repo="" status=0 d kb out tree=1
  for a in ${@+"$@"}; do
    if [ "$a" = "--fix" ]; then fix=1; else repo="$a"; fi
  done
  [ -n "$repo" ] && [ -d "$repo" ] || { echo "usage: $0 end-clean <repo> [--fix]" >&2; return 64; }
  # no repository, a bare one with its worktrees beside the team folder, or a folder inside someone else's work tree
  d=$(cd "$repo" && pwd -P)
  out=$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null) &&
    { [ "$(cd "$out" && pwd -P)" = "$d" ] || [ ! -d "$d/.ai-dev-team" ]; } || { tree=0; out="$d"; }
  repo="$out"
  local min_mb="${AI_DEV_TEAM_DISK_MIN_MB:-100}"
  printf '%s' "$min_mb" | grep -Eq '^[0-9]+$' || min_mb=100
  local min_kb=$((min_mb * 1024))
  left_to_close "$repo/.ai-dev-team" && status=1
  for d in "$repo"/.ai-dev-team/workspace_*; do
    [ -d "$d" ] && [ ! -L "$d" ] || continue
    if [ "$fix" -eq 1 ]; then prune_archives "$repo/.ai-dev-team" || status=1
    else prune_archives "$repo/.ai-dev-team" --dry-run || status=1; fi
    break
  done
  while IFS= read -r d; do
    d="${d%/}"
    case "$d" in target|build|dist|out|.next|.nuxt|.svelte-kit|.turbo|coverage) out="$repo/$d" ;; *) continue ;; esac
    kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
    [ -n "$kb" ] && [ "$kb" -ge "$min_kb" ] && { end_clean_rm "$fix" "$out" "$kb" || status=1; }
  done <<EOF_M
$(git -C "$repo" ls-files -o -i --exclude-standard --directory 2>/dev/null | grep -E '^[^/]+/$')
EOF_M
  for out in "$repo"/.ai-dev-team/workspace*/qa-artifacts/*/*; do
    [ -e "$out" ] && ! in_archive "$repo" "$out" || continue
    kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
    [ -n "$kb" ] && [ "$kb" -ge "$min_kb" ] && { end_clean_rm "$fix" "$out" "$kb" || status=1; }
  done
  if [ "$tree" -eq 0 ]; then :
  elif [ "$fix" -eq 1 ]; then DISK_AT_ONCE=1; disk_check "$repo" 0 --fix | grep -v ' free' || true
  else disk_check "$repo" 0 | grep -v ' free' && status=1; fi
  end_clean_procs "$repo" "$fix" || status=1
  [ "$status" -eq 0 ] && echo "COST-22 end-clean: ok"
  [ "$fix" -eq 0 ] || echo "COST-22 end-clean --fix ran for $repo"
  return "$status"
}

end_clean_rm() {
  if [ "$1" -eq 0 ]; then echo "COST-22 end-clean: $2 $(($3 / 1024)) MB — delete it (end-clean --fix)"; return 1; fi
  if [ -L "$2" ]; then echo "COST-22 kept $2: a symlink"; return 1; fi
  if [ -d "$2" ] && holds_claude_config "$2"; then echo "COST-22 kept $2: holds a Claude config — tell the user, never delete it"; return 1; fi
  if rm -rf -- "$2" 2>/dev/null; then echo "COST-22 removed $2 $(($3 / 1024)) MB"; return 0; fi
  echo "COST-22 failed to remove $2 $(($3 / 1024)) MB (permissions or a file in use)"; return 1
}

# Another live session's processes are left alone. AI_DEV_TEAM_PROC_SCAN=0 skips the scan, AI_DEV_TEAM_SSH_AGENTS=0
# the ssh-agent part (tests).
end_clean_procs() {
  [ "${AI_DEV_TEAM_PROC_SCAN:-1}" = 0 ] && return 0
  "$(dirname "$0")/tool" snippet end-clean-procs "$1" "$2" "${CLAUDE_PID:-}" "${AI_DEV_TEAM_SSH_AGENTS:-1}"
}

prune_caches() {
  local where="${1:-$HOME}" before after heavy tool status=0
  heavy=$("$(dirname "$0")/run-heavy.sh" --status 2>/dev/null | grep -E '^slot [0-9]+/[0-9]+: ' | grep -Ev ': free$' || true)
  if [ -n "$heavy" ]; then
    echo "COST-22 prune-caches: a heavy command is running; run it again once every slot is free"
    return 1
  fi
  before=$(df -Pk "$where" 2>/dev/null | awk 'NR == 2 { print $4 }')
  for tool in "pnpm store prune" "uv cache prune" "npm cache verify"; do
    command -v "${tool%% *}" >/dev/null 2>&1 || continue
    if $tool >/dev/null 2>&1; then echo "COST-22 $tool: done"
    else echo "COST-22 $tool: failed (exit $?)"; status=1; fi
  done
  after=$(df -Pk "$where" 2>/dev/null | awk 'NR == 2 { print $4 }')
  case "$before$after" in ''|*[!0-9]*) return "$status" ;; esac
  [ "$after" -gt "$before" ] || after=$before  # other writers on the disk can make the difference negative
  echo "COST-22 prune-caches: $(( (after - before) / 1024 )) MB freed on $where"
  return "$status"
}

# IDs may hold dashes (<id> and <id>-3 are two tasks): only round and role suffixes belong to <id>.
task_out_dirs() {
  local ws="$1" id="$2" dir
  for dir in "$ws/qa-artifacts/$id" "$ws/qa-artifacts/$id"-*; do
    [ -d "$dir" ] && [ ! -L "$dir" ] || continue
    case "${dir##*/}" in
      "$id") ;;
      "$id"-qc|"$id"-verify|"$id"-verifier|"$id"-dev|"$id"-developer|"$id"-review|"$id"-reviewer) ;;
      "$id"-r*) printf '%s' "${dir##*/"$id"-r}" | grep -Eq '^[0-9]+(-(qc|verify|verifier|dev|developer|review|reviewer))?$' || continue ;;
      *) continue ;;
    esac
    echo "$dir"
  done
}

# A cargo target dir pointed at the task folder itself puts CACHEDIR.TAG there: delete only cargo's entries, never
# the folder with the notes and screenshots beside them.
build_out() {
  local dir="$1" e tag
  for e in "$dir"/target "$dir"/target-* "$dir"/build; do
    [ -d "$e" ] && [ ! -L "$e" ] && echo "$e"
  done
  if [ -f "$dir/CACHEDIR.TAG" ]; then
    for e in "$dir"/debug "$dir"/release "$dir"/*-*-*/debug "$dir"/*-*-*/release; do
      [ -d "$e/.fingerprint" ] && [ ! -L "$e" ] && echo "$e"
    done
    for e in "$dir"/.rustc_info.json "$dir"/CACHEDIR.TAG; do
      [ -f "$e" ] && [ ! -L "$e" ] && echo "$e"
    done
  fi
  find -P "$dir" -xdev -mindepth 2 -maxdepth 3 -name CACHEDIR.TAG -type f 2>/dev/null | while IFS= read -r tag; do
    e="${tag%/CACHEDIR.TAG}"
    case "$e" in "$dir"/target|"$dir"/target-*|"$dir"/build) continue ;; esac
    [ -L "$e" ] || echo "$e"
  done
}

clean_task() {
  clean_task_out "$@" || return
  if [ -f "$1/02_tasks.md" ]; then compact_board "$1"; fi
}

clean_task_out() {
  local ws="${1:-}" id="${2:-}" dir out kb freed=0 left=""
  if [ -z "$ws" ] || [ -z "$id" ] || [ ! -d "$ws" ] || ! printf '%s' "$id" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9_.-]*$'; then
    echo "usage: $0 clean-task <TEAM_WS> <task id>" >&2; return 64
  fi
  if [ ! -f "$ws/02_tasks.md" ] && [ ! -d "$ws/qa-artifacts" ]; then
    if [ -d "$ws/.ai-dev-team/workspace" ]; then
      echo "usage: $0 clean-task <TEAM_WS> <task id> — $ws is the repository; pass $ws/.ai-dev-team/workspace" >&2
    else
      echo "usage: $0 clean-task <TEAM_WS> <task id> — $ws holds no 02_tasks.md or qa-artifacts" >&2
    fi
    return 64
  fi
  while IFS= read -r dir; do
    [ -n "$dir" ] || continue
    while IFS= read -r out; do
      [ -n "$out" ] && [ -e "$out" ] || continue
      if [ -d "$out" ] && holds_claude_config "$out"; then echo "COST-22 kept $out: holds a Claude config"; continue; fi
      kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
      rm -rf -- "$out" && freed=$((freed + ${kb:-0})) && echo "COST-22 removed $out $(( ${kb:-0} / 1024 )) MB"
    done <<EOF_O
$(build_out "$dir")
EOF_O
    left="$left$(du -sk "$dir"/* "$dir"/.[!.]* 2>/dev/null | awk -F'\t' '$1 >= 102400 { printf "\n  %s %d MB", $2, $1 / 1024 }')"
  done <<EOF_D
$(task_out_dirs "$ws" "$id")
EOF_D
  echo "COST-22 clean-task $id: $((freed / 1024)) MB freed"
  [ -z "$left" ] || echo "COST-22 clean-task $id: left over 100 MB (not known build output; name them in the report):$left"
  return 0
}

compact_board() {
  local ws="${1:-}" keep="${2:-40}"
  if [ -z "$ws" ] || [ ! -f "$ws/02_tasks.md" ] || ! printf '%s' "$keep" | grep -Eq '^[0-9]+$'; then
    echo "usage: $0 compact-board <TEAM_WS> [keep]" >&2; return 64
  fi
  "$(dirname "$0")/tool" snippet compact-board "$ws/02_tasks.md" "$ws/02_tasks-log.md" "$keep"
}

board_open() {
  if [ ! -e "${1:-}/02_tasks.md" ]; then
    echo "usage: $0 board-open <TEAM_WS> (no file ${1:-}/02_tasks.md)" >&2; return 64
  fi
  "$(dirname "$0")/tool" snippet board-open "$1/02_tasks.md"
}

light_start() {
  local repo="${1:-.}" bin
  if [ $# -gt 1 ] || [ ! -d "$repo" ]; then
    echo "usage: $0 light-start [repo] (no folder $repo)" >&2; return 64
  fi
  bin="$(cd "$(dirname "$0")" && pwd -P)"
  "$bin/tool" snippet light-start "$repo" "$bin"
}

# A Claude config folder may be a live session's (a test that pointed CLAUDE_CONFIG_DIR into qa-artifacts): never
# delete one.
holds_claude_config() {
  local dir="$1" cfg="${CLAUDE_CONFIG_DIR:-}" real conf
  real=$(cd "$dir" && pwd -P) || return 0
  if [ -n "$cfg" ] && conf=$(cd "$cfg" 2>/dev/null && pwd -P); then
    case "$conf/" in "$real/"*) return 0 ;; esac
    case "$real/" in "$conf/"*) return 0 ;; esac
  fi
  [ -n "$(find "$dir" \( -name .claude.json -o -name .credentials.json \) -print -quit 2>/dev/null)" ]
}

# Fills PRUNE_KEEP with the Claude config folders of <dir> (a real path) that a live process uses: its CLAUDE_CONFIG_DIR,
# working directory or an open file. PRUNE_BLIND is set where no readable /proc tells: every config folder is kept.
used_configs() {
  local dir="$1" real value config seen="" pat proc="${AI_DEV_TEAM_PROC_DIR:-/proc}" head rest
  PRUNE_KEEP=(); PRUNE_BLIND=1
  if [ -r "$proc/self/environ" ] && [ -n "$(find "$proc/self/cwd" -maxdepth 0 -lname '*' 2>/dev/null)" ]; then seen=1; PRUNE_BLIND=""; fi
  while IFS= read -r value; do
    value="${value#CLAUDE_CONFIG_DIR=}"
    case "$value" in '') continue ;; /*) ;; *) seen="" ;; esac
    # a moved workspace: the process still names the folder by its path under workspace/
    head="" rest="$value/"
    while case "$rest" in */workspace/*) true ;; *) false ;; esac; do
      head="$head${rest%%/workspace/*}" rest="${rest#*/workspace/}"
      if [ "$(cd "$head/" 2>/dev/null && pwd -P)" = "${dir%/*}" ] && real=$(cd "$dir/$rest" 2>/dev/null && pwd -P); then
        case "$real/" in "$dir/"*) PRUNE_KEEP+=("$real") ;; esac
      fi
      head="$head/workspace/"
    done
    real=$(cd "$value" 2>/dev/null && pwd -P) || continue
    case "$real/" in "$dir/"*) PRUNE_KEEP+=("$real") ;; esac
  done < <(printf '%s\n' "${CLAUDE_CONFIG_DIR:-}"
    grep -ahz '^CLAUDE_CONFIG_DIR=' "$proc"/[0-9]*/environ 2>/dev/null | tr '\0' '\n' | sort -u)
  while IFS= read -r -d '' config; do
    config="${config%/*}"
    pat=$(printf '%s' "$config" | sed 's/[][\\*?]/\\&/g')
    if [ -z "$seen" ] || [ -n "$(find "$proc"/[0-9]*/cwd "$proc"/[0-9]*/fd -maxdepth 1 \
      \( -lname "$pat" -o -lname "$pat/*" \) -print -quit 2>/dev/null)" ]; then
      PRUNE_KEEP+=("$config")
    fi
  done < <(find "$dir" \( -name .claude.json -o -name .credentials.json \) -print0 2>/dev/null)
}

# rm -rf of <dir>, but for the folders in PRUNE_KEEP, which are named.
rm_around_keep() {
  local dir="$1" e inside="" status=0
  for e in ${PRUNE_KEEP[@]+"${PRUNE_KEEP[@]}"}; do
    if [ "$e" = "$dir" ]; then
      if [ -n "$PRUNE_BLIND" ]; then
        echo "COST-22 kept $dir: a Claude config, and this system does not show whether a process uses it; name it in the report: the user deletes it once no session runs on it"
      else echo "COST-22 kept $dir: a Claude config that a running process uses (or may use); it goes with a later run"; fi
      return 0
    fi
    case "$e/" in "$dir/"*) inside=1 ;; esac
  done
  if [ -z "$inside" ]; then rm -rf -- "$dir" 2>/dev/null; return; fi
  for e in "$dir"/* "$dir"/.[!.]* "$dir"/..?*; do
    if [ -d "$e" ] && [ ! -L "$e" ]; then rm_around_keep "$e" || status=1
    else rm -f -- "$e" 2>/dev/null || status=1; fi
  done
  return "$status"
}

digest_names() {
  [ -f "$1" ] && LC_ALL=C tr -c 'A-Za-z0-9._-' '\n' < "$1" 2>/dev/null | sed 's/\.*$//' | grep -qxF -- "$2"
}

append_line() {
  { [ ! -s "$1" ] || [ -z "$(tail -c 1 "$1")" ] || echo >> "$1"; } && printf '%s\n' "$2" >> "$1"
}

# Adds the digest line of <archive> to <history> unless one names it, and the digest's own line to MEMORY.md beside it;
# fails when the digest cannot be written. The lock is no `mkdir`: not every coreutils makes that exclusive.
digest_entry() {
  local dir="$1" history="$2" name="${1##*/}" line lock="$2.lock" index="${2%/*}/MEMORY.md" n=0
  digest_names "$history" "$name" && return 0
  line=$("$(dirname "$0")/tool" snippet archive-entry "$dir" 2>/dev/null | head -n 1)
  mkdir -p "${history%/*}" 2>/dev/null || return 1
  until (set -C; : > "$lock") 2>/dev/null; do
    n=$((n + 1))
    [ -f "$lock" ] && [ "$n" -le 50 ] || break
    sleep 0.1
  done
  if ! digest_names "$history" "$name" && append_line "$history" "- $name${line:+: $line}" 2>/dev/null; then
    echo "COST-22 added the digest line of $name to $history"
    grep -qF '(history.md)' "$index" 2>/dev/null ||
      append_line "$index" '- [Finished batches](history.md) — one entry per closed batch: decisions in force, open work, links, durations' 2>/dev/null
  fi
  rm -f -- "$lock" 2>/dev/null
  digest_names "$history" "$name"
}

# An archived workspace by its name, whose clean-up belongs to prune-archives alone.
is_archive() {
  local d='[0-9]'
  # shellcheck disable=SC2254
  case "${1##*/}" in workspace_$d$d$d$d$d$d$d$d-$d$d$d$d) [ -d "$1" ] && [ ! -L "$1" ] ;; *) return 1 ;; esac
}

# <path> under <repo>'s team folder lies in an archive.
in_archive() {
  local rest="${2#"$1/.ai-dev-team/"}"
  is_archive "$1/.ai-dev-team/${rest%%/*}"
}

prune_archives() {
  local state="${1:-}" dry="${2:-}" dir real recent before after lost tracked="" lines total=0 left=0 freed=0 status=0
  if [ "$dry" = --close ] && [ -d "$state" ] && [ $# -le 3 ]; then
    "$(dirname "$0")/tool" snippet close-batch "$state" ${3+"$3"} || return
    dry=""; set -- "$state"
  fi
  if [ -z "$state" ] || [ ! -d "$state" ] || [ $# -gt 2 ] || { [ -n "$dry" ] && [ "$dry" != --dry-run ]; }; then
    echo "usage: $0 prune-archives <TEAM_STATE> [--dry-run | --close [<running board> | all]]" >&2; return 64
  fi
  local history="$state/memory/history.md" settle="${AI_DEV_TEAM_ARCHIVE_SETTLE_MIN:-5}"
  printf '%s' "$settle" | grep -Eq '^[0-9]+$' || settle=5
  for dir in "$state"/workspace_*; do
    is_archive "$dir" && real=$(cd "$dir" 2>/dev/null && pwd -P) || continue
    total=$((total + 1))
    # the change time: a move keeps the old write times, and the session that made the archive may still take files out
    if ! recent=$(find "$dir" \( -type f -o -type d \) -cmin "-$settle" -print -quit 2>/dev/null) || [ -n "$recent" ]; then
      echo "COST-22 left $dir for the next run: ${recent:-a folder that cannot be read}${recent:+ changed in the last $settle minutes}"
      left=$((left + 1)); [ -n "$recent" ] || status=1; continue
    fi
    before=$(du -sk "$dir" 2>/dev/null | awk '{ print $1 }')
    if [ -n "$dry" ]; then
      echo "COST-22 archived workspace: $dir $(( ${before:-0} / 1024 )) MB — delete it (end-clean --fix or prune-archives)"
      left=$((left + 1)); status=1; continue
    fi
    if ! lost=$("$(dirname "$0")/tool" snippet lost-rows "$dir" "$state" 2>/dev/null); then
      if [ -z "$lost" ]; then echo "COST-22 kept $dir: the open rows its close left on 02_tasks.md could not be checked ($(dirname "$0")/tool snippet lost-rows \"$dir\" \"$state\" fails); run this again once that works"
      else echo "COST-22 kept $dir: open rows its close left on 02_tasks.md are on no board now: an older copy of the board was written over it, or they were taken off by hand. Add these rows to $state/workspace/02_tasks.md above its \`## Notes\`, with the status \`dropped\` for a task that is over, was split or has another row now, then run this again:$lost"; fi
      left=$((left + 1)); status=1; continue
    fi
    [ -z "$lost" ] || echo "COST-22 $dir goes, and notes its close put on 02_tasks.md are on no board now; put back what still holds:$lost"
    if ! digest_entry "$dir" "$history"; then
      echo "COST-22 kept $dir: $history cannot be written, so nothing would name the batch"
      left=$((left + 1)); status=1; continue
    fi
    [ -z "$(git -C "$dir" ls-files -- . 2>/dev/null | head -n 1)" ] || tracked="$tracked$dir "
    used_configs "$real"
    rm_around_keep "$real" || { echo "COST-22 failed to remove all of $dir (permissions or a file in use)"; status=1; }
    after=0
    if [ -d "$dir" ]; then left=$((left + 1)); after=$(du -sk "$dir" 2>/dev/null | awk '{ print $1 }'); fi
    freed=$((freed + ${before:-0} - ${after:-0}))
  done
  [ -z "$tracked" ] || echo "COST-22 commit the removal of tracked files: $tracked"
  if [ -f "$history" ]; then
    lines=$(wc -l < "$history" | tr -d ' ')
    [ "${lines:-0}" -le 200 ] || echo "COST-22 $history has $lines lines (cap ~200): merge older entries to one line each"
    awk -v f="$history" 'function over() { if (n > 5) printf "COST-22 %s: an entry of %d lines (at most 5): %s\n", f, n, substr(head, 1, 80) }
      /^(- |#)/ { over(); n = 0; head = $0 } NF { n++ } END { over() }' "$history"
  fi
  # the guard reads this line and end-clean's last one as the proof that the clean-up ran on this project
  if [ -n "$dry" ]; then echo "COST-22 $total archives, $left to delete or settling"
  else echo "COST-22 prune-archives: $(cd "$state" && pwd -P): $total archives, $left left, $((freed / 1024)) MB freed"; fi
  return "$status"
}

disk_worktree() {
  local repo="$1" wt="$2" head="$3" d kb shown=0 recent
  [ -n "$wt" ] && [ "$wt" != "$repo" ] && [ -d "$wt" ] && [ -n "$head" ] || return 0
  git -C "$repo" merge-base --is-ancestor "$head" HEAD 2>/dev/null || return 0
  # A worktree with uncommitted changes is a task still running (a new worktree's HEAD is merged too).
  # Linked dependency folders show as untracked symlinks; once the merge is proven only tracked changes count.
  local untracked=all
  [ "${DISK_FIX:-0}" -eq 1 ] && untracked=no
  if [ -n "$(git -C "$wt" status --porcelain --untracked-files="$untracked" 2>/dev/null | head -n 1)" ]; then
    echo "COST-22 skipped $wt: uncommitted changes (a running task)"
    return 0
  fi
  # A new worktree's HEAD is an ancestor of HEAD too; only a --no-ff merge with it as second parent, not reverted
  # since, marks it done.
  if [ "${DISK_FIX:-0}" -eq 1 ]; then
    local merge
    merge=$(git -C "$repo" rev-list --merges --parents HEAD 2>/dev/null | awk -v h="$head" '$3 == h { print $1; exit }')
    [ -n "$merge" ] || return 0
    [ -z "$(git -C "$repo" rev-list --grep="This reverts commit $merge" "$merge..HEAD" 2>/dev/null | head -n 1)" ] || return 0
  fi
  while IFS= read -r d; do
    d="${d%/}"
    case "$d" in ''|.ai-dev-team|.ai-dev-team/*|.env*) continue ;; esac
    kb=$(du -sk "$wt/$d" 2>/dev/null | awk '{ print $1 }')
    [ -n "$kb" ] && [ "$kb" -ge "$DISK_MIN_KB" ] || continue
    if [ "${DISK_FIX:-0}" -eq 1 ]; then
      # A failing `find` must keep the folder, so its exit status is tested, not only its output.
      if [ "$DISK_AT_ONCE" -eq 0 ] && { printf '%s\n' "${DISK_HEAVY:-}" | grep -qF "$wt" \
        || ! recent=$(find "$wt/$d" -maxdepth 3 -mmin -20 -print -quit 2>/dev/null) || [ -n "$recent" ]; }; then
        echo "COST-22 kept $wt/$d $((kb / 1024)) MB: a build used it in the last 20 minutes — run disk --fix again later"
        shown=1; continue
      fi
      if ! rm -rf -- "${wt:?}/$d" 2>/dev/null; then
        echo "COST-22 failed to remove $wt/$d $((kb / 1024)) MB (permissions or a file in use)"; shown=1; continue
      fi
      echo "COST-22 removed merged worktree output: $wt/$d $((kb / 1024)) MB"
      DISK_TOTAL_KB=$((DISK_TOTAL_KB + kb)); continue
    fi
    echo "COST-22 merged worktree: $wt/$d $((kb / 1024)) MB — when its task is done on the board, delete it (disk --fix) or remove the worktree"
    DISK_TOTAL_KB=$((DISK_TOTAL_KB + kb)); shown=1
  done <<EOF_D
$(git -C "$wt" ls-files -o -i --exclude-standard --directory 2>/dev/null | grep '/$')
EOF_D
  [ "$shown" -eq 0 ]
}

worktree_base() {
  # Verdict gate 27, read only: a worktree task must start on the main branch's current HEAD (a worktree made by
  # the agent tool can start at the session's start commit). Prints the base's first-parent commits the worktree
  # lacks, oldest first, so the leader can tell a stale start from merges made after the task began.
  local wt="${1:-}" base="${2:-}" main label head missing n
  [ -n "$wt" ] && git -C "$wt" rev-parse --git-dir >/dev/null 2>&1 ||
    { echo "usage: $0 worktree-base <worktree> [base ref]" >&2; return 64; }
  if [ -z "$base" ]; then
    main=$(git -C "$wt" worktree list --porcelain | awk 'NR == 1 { sub(/^worktree /, ""); print; exit }')
    base=$(git -C "$main" rev-parse HEAD) || return 64
    label="the main tree's HEAD ($(git -C "$main" rev-parse --abbrev-ref HEAD) $(git -C "$main" rev-parse --short HEAD))"
  else
    label="$base"
    base=$(git -C "$wt" rev-parse --verify "$base^{commit}" 2>/dev/null) ||
      { echo "usage: $0 worktree-base <worktree> [base ref]: unknown ref $label" >&2; return 64; }
  fi
  head=$(git -C "$wt" rev-parse HEAD)
  missing=$(git -C "$wt" log --first-parent --reverse --format='  %h %cI %s' "$head..$base")
  if [ -z "$missing" ]; then
    echo "BASE worktree-base $wt: contains $label — ok"
    return 0
  fi
  n=$(printf '%s\n' "$missing" | wc -l | tr -d ' ')
  echo "BASE worktree-base $wt: $n first-parent commit(s) of $label missing (merge-base $(git -C "$wt" merge-base "$head" "$base" | cut -c1-7)), oldest first:"
  printf '%s\n' "$missing"
  return 1
}

worktree_team_files() {
  # Verdict gate 28, read only: team files (task notes, capabilities.md) belong to the main tree; one committed or
  # left in a worktree collides with the main tree's copy when the branches are merged either way.
  local wt="${1:-}" base="${2:-}" main label committed working all
  [ -n "$wt" ] && git -C "$wt" rev-parse --git-dir >/dev/null 2>&1 ||
    { echo "usage: $0 worktree-team-files <worktree> [base ref]" >&2; return 64; }
  if [ -z "$base" ]; then
    main=$(git -C "$wt" worktree list --porcelain | awk 'NR == 1 { sub(/^worktree /, ""); print; exit }')
    base=$(git -C "$main" rev-parse HEAD) || return 64
    label="the main tree's HEAD"
  else
    label="$base"
    base=$(git -C "$wt" rev-parse --verify "$base^{commit}" 2>/dev/null) ||
      { echo "usage: $0 worktree-team-files <worktree> [base ref]: unknown ref $label" >&2; return 64; }
  fi
  committed=$(git -C "$wt" diff --name-only "$(git -C "$wt" merge-base HEAD "$base")" HEAD -- .ai-dev-team |
    sed 's/^/  committed  /')
  working=$(git -C "$wt" status --porcelain --untracked-files=all -- .ai-dev-team | sed 's/^\(..\) /  working \1 /')
  all=$(printf '%s\n%s\n' "$committed" "$working" | sed '/^$/d')
  if [ -z "$all" ]; then
    echo "BASE worktree-team-files $wt: no team file on the branch (vs $label) — ok"
    return 0
  fi
  echo "BASE worktree-team-files $wt: team files on the branch (vs $label) — move them to the main tree, then reset them here:"
  printf '%s\n' "$all"
  return 1
}

review_coverage() {
  # A row covers the file whose path, or path suffix, is its first cell when the second cell starts with "read", or
  # with "skipped" for a generated, lock or binary file; "part" and "grep" rows do not count.
  local id="${1:-}" review="" files rows="" status=0 f
  [ "$#" -eq 0 ] || shift
  while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do
    [ -f "$1" ] || { review=""; break; }
    rows="$rows
$(awk '/^## Files read/{f=1; next} /^## /{f=0} f && /^\|/' "$1")"
    review="$review $1"
    shift
  done
  [ -n "$id" ] && [ -n "$review" ] ||
    { echo "usage: $0 review-coverage <task id> <verdict file>... [-- <task files>]" >&2; return 64; }
  files=$(task_diff "$id" --name-only ${@+"$@"}) || return 64
  files=$(printf '%s\n' "$files" | grep -v '^\.ai-dev-team/')
  rows=$(printf '%s\n' "$rows" |
    awk -F'|' '{p=$2; s=$3; gsub(/^[ `]+|[ `]+$/, "", p); gsub(/^ +| +$/, "", s); s=tolower(s);
      if (s ~ /^read/ && s !~ /part|grep/) print p;
      else if (s ~ /^skipped/ && s ~ /generated|lock|binary/) print p }')
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if ! printf '%s\n' "$rows" | awk -v f="$f" 'NF && (f == $0 || (length(f) > length($0) && substr(f, length(f) - length($0)) == "/" $0)) {found=1} END {exit !found}'; then
      echo "BASE review-coverage $f: changed by $id, not marked read in$review"
      status=1
    fi
  done <<EOF
$files
EOF
  return "$status"
}

notes_table() {
  # The task notes' "## Rule compliance" section as rule-packs.md §6 writes it: each table row's first cell is
  # exactly one rule ID (never a pack name or a list), its status is pass / n-a / fail with evidence, every ID
  # appears once across the rows and the "n-a:" lines, and every expected ID given as an argument (an ID such as
  # AC-3 or AC-R11, or a range such as BASE-1..52) is present. Reasons in parentheses on n-a lines are not read as IDs.
  # A rule ID is PACK-n or PACK-<letter>n (task boards write criteria such as AC-R11, SEC-R10); a bare pack never is.
  # A row's ID may be followed by the rule's text in double quotes; a USER-n row must carry it.
  local notes="${1:-}" want="" a pack lo hi i
  [ -f "$notes" ] || { echo "usage: $0 notes-table <notes> [ID | PACK-m..n ...]" >&2; return 64; }
  shift
  for a in ${@+"$@"}; do
    if [[ "$a" =~ ^([A-Z][A-Z0-9]*-[A-Z]?)([0-9]+)\.\.([0-9]+)$ ]]; then
      pack="${BASH_REMATCH[1]}"; lo="${BASH_REMATCH[2]}"; hi="${BASH_REMATCH[3]}"
      i="$lo"; while [ "$i" -le "$hi" ]; do want="$want $pack$i"; i=$((i + 1)); done
    elif [[ "$a" =~ ^[A-Z][A-Z0-9]*-[A-Z]?[0-9]+$ ]]; then
      want="$want $a"
    else
      echo "usage: expected IDs are rule IDs (AC-3, AC-R11) or PACK-m..n ranges, not '$a' (a bug or follow-up spec continues the workspace's AC-n numbering)" >&2; return 64
    fi
  done
  awk -v want="$want" -v file="$notes" '
    function trim(s) { gsub(/^[[:space:]]+|[[:space:]]+$/, "", s); return s }
    function bad(msg) { print "BASE notes-table " file ":" NR ": " msg; status = 1 }
    function count(id) { entries++; if (id in seen) bad(id " appears more than once (first at line " seen[id] ")"); else seen[id] = NR }
    /^## Rule compliance/ { sec = 1; found = 1; next }
    sec && /^## / { sec = 0 }
    !sec { next }
    /^[[:space:]]*\|/ {
      n = split($0, c, "|"); id = trim(c[2]); gsub(/[`*]/, "", id)
      if (id == "Rule" || id ~ /^:?-+:?$/) next
      st = tolower(trim(c[3])); gsub(/[`*]/, "", st); ev = (n >= 5) ? trim(c[4]) : ""
      quoted = (id ~ /^[A-Z][A-Z0-9]*-[A-Z]?[0-9]+[[:space:]]+".+"$/)
      if (quoted) sub(/[[:space:]]+".*$/, "", id)
      if (id !~ /^[A-Z][A-Z0-9]*-[A-Z]?[0-9]+$/) { bad("row \"" id "\" is not one rule ID: one row per rule ID, never one per pack or a list"); next }
      if (id ~ /^USER-/ && !quoted) bad(id " row does not repeat the rule text from user-rules.md: " id " \"<text>\"")
      count(id)
      if (st !~ /^(pass|n-a|fail)$/) bad(id " status \"" st "\" is not pass, n-a or fail")
      else if (st == "fail") bad(id " is fail: the task is not done")
      if (ev == "") bad(id " has no evidence or reason")
      next
    }
    /^[[:space:]]*(- )?n-a:/ {
      s = $0; sub(/^[^:]*:/, "", s)
      while (gsub(/\([^()]*\)/, "", s)) {}
      while (match(s, /[A-Z][A-Z0-9]*-[A-Z]?[0-9]+/)) { count(substr(s, RSTART, RLENGTH)); s = substr(s, RSTART + RLENGTH) }
    }
    END {
      if (!found) { print "BASE notes-table " file ": no ## Rule compliance section"; exit 1 }
      if (!entries) { print "BASE notes-table " file ": the ## Rule compliance section has no rule row and no n-a: line"; status = 1 }
      k = split(want, w, " ")
      for (j = 1; j <= k; j++) if (!(w[j] in seen)) { print "BASE notes-table " file ": " w[j] " missing (no row and not on an n-a: line)"; status = 1 }
      if (!status) print "BASE notes-table ok: " file
      exit status
    }' "$notes"
}

verdict_gate() {
  # The machine-checkable items of the leader's DONE and verdict gates (dev-team references/gates.md), so the leader
  # reads one line instead of walking the checklist: developer notes and verdict files.
  local role="${1:-}" file="${2:-}" signoff=0
  case "${file##*/}" in 05_sign-off*) signoff=1 ;; esac
  case "$role" in developer|verifier|reviewer|qc) ;; *) echo "usage: $0 verdict-gate developer|verifier <notes or verdict file>" >&2; return 64 ;; esac
  [ -f "$file" ] || { echo "usage: $0 verdict-gate $role <file>: no such file" >&2; return 64; }
  awk -v role="$role" -v file="$file" -v signoff="$signoff" '
    function bad(rule, msg) { print rule " verdict-gate " file ": " msg; status = 1 }
    # 2 for a line (in lower case) that opens with a severity of blocker to high, 1 for one marked fixed, else 0; a
    # plain word counts only as a label: "high contrast passes" and "### Major findings" name no finding
    function finding(line,   label, lead) {
      ownline = 0
      gsub(/—|–/, "-", line)
      if (line ~ /\|[[:space:]*`[]*(blocker|major|critical|high)[]*`[:space:]]*\|/) {
        gsub(/[*`]/, "", line)
        # a row of counts, or one that a sentence quotes
        if (line ~ /^[[:space:]]*\|[^|]*(\|[[:space:]]*(0|none|-)[[:space:]]*)+\|?[[:space:]]*$/) return 0
        if (line !~ /^[[:space:]]*\|/) {
          gsub(/\|[[:space:]]*(blocker|major|critical|high)[[:space:]]*(\|[[:space:]]*(0|none|-)[[:space:]]*)+\|/, "", line)
          if (line !~ /\|[[:space:]]*\[?(blocker|major|critical|high)\]?[[:space:]]*\|/) return 0
        }
        return line ~ /^[[:space:]]*\|(.*\|)?[[:space:]]*(\[?(blocker|major|critical|high)\]?[[:space:]]*\|[[:space:]]*\[fixed\]|(fixed|\[fixed\])[[:space:]]*(\||$))/ ? 1 : 2
      }
      match(line, /^[]#>*_0-9.)+[:space:]-]*/)
      line = substr(line, RLENGTH + 1)
      sub(/^\[[x ]\][*_[:space:]]+/, "", line)
      # an id such as F1 before the tag
      if (match(line, /^[a-z]?[a-z]?-?[0-9]+[]*_.:)[:space:]-]+[[(]/)) {
        lead = substr(line, RLENGTH)
        if (lead ~ /^(\[|\((blocker|major|critical|high)\))/) line = lead
      }
      if (match(line, /^severity[*_`]*[[:space:]]*:[*_`[:space:]]*[[(]?(blocker|major|critical|high)[])*_`]*([[:space:]]*$|[[:space:]]+[[(-]|[.;,])/)) {
        ownline = 1
        sub(/^severity[*_`]*[[:space:]]*:[*_`[:space:]]*[[(]?[a-z]+[])*_`]*/, "", line)
      } else if (match(line, /^(\[(blocker|major|critical|high)([^]a-z0-9][^]]*)?\]|\((blocker|major|critical|high)\))/)) {
        line = substr(line, RLENGTH + 1)
      } else {
        if (!match(line, /^(blocker|major|critical|high)/) || substr(line, RLENGTH + 1, 1) ~ /[a-z0-9]/) return 0
        line = substr(line, RLENGTH + 1)
        label = line ~ /^[*_`]*([[:space:]]*:|[[:space:]]+-[[:space:]]|[[:space:]]*\[fixed\])/ ||
          line ~ /^[*_`]*[[:space:]]+[`(]?((in|at)[[:space:]]+`?)?[^[:space:]]*[a-z0-9_]\.[a-z0-9]+:[0-9]/ ||
          $0 ~ /^[[:space:]]*[-*0-9.]+[[:space:]]*\**(blocker|major|critical|high)/
        if (!label || line ~ /^[*_`]*[[:space:]]*:[*_`[:space:]]*(-|no[.]?)?[[:space:]]*$/) return 0
      }
      sub(/^[*_`:[:space:]-]+/, "", line)
      if (match(line, /^(none|nothing|no|0|n-?a|-)?[*_`[:space:]]*\|/)) return finding(substr(line, RLENGTH + 1))
      if (line ~ /^(none|nothing|0|n-?a|no findings?)([[:space:]]+(left|open|found))?[*_`[:space:]]*([.;,(]|$)/) return 0
      return line ~ /^\[fixed\]/ ? 1 : 2
    }
    { low = tolower($0) }
    /^## Rule compliance/ { compliance = 1 }
    /^## Rule check/ { rulecheck = 1 }
    /^## Self-review/ { selfrev = 1 }
    /^## Failure cases/ { failcases = 1 }
    /^## Files read/ { files = 1; infiles = 1; next }
    infiles && /^## / { infiles = 0 }
    # a table counts only the rows after its |---| separator (the row above it is the header); a list counts every item
    infiles && /^[[:space:]]*\|[[:space:]]*:?-+/ { filesep = 1; next }
    infiles && /^[[:space:]]*\|/ { if (filesep) filerows++; next }
    infiles && /^[[:space:]]*- / { filerows++ }
    /^## / { inparts = 0 }
    /^## Parts/ { inparts = 1; statecol = 0; next }
    inparts && /^[[:space:]]*\|/ {
      gsub(/\\\|/, "/")
      cells = split($0, cell, "|")
      for (i = 2; i <= cells; i++) gsub(/^[[:space:]*`]+|[[:space:]*`]+$/, "", cell[i])
      if (!statecol) { for (i = 2; i <= cells; i++) if (tolower(cell[i]) == "state") statecol = i; if (!statecol) statecol = -1; next }
      if (cell[2] ~ /^:?-+:?$/) next
      partrows++
      state = statecol > 0 ? cell[statecol] : ""
      if (state !~ /^(review|testing|passed|fix)$/) badstate = badstate " " cell[2] " (" state ")"
      if (state != "passed") unpassed = unpassed " " cell[2] " (" state ")"
      next
    }
    # the last line that opens with a verdict counts: an earlier round may have left its own
    /^[[:space:]#>*_`]*(APPROVED|CHANGES_REQUESTED|BLOCKED)[*_`:]*([[:space:]]|$)/ {
      final = /^[^A-Z]*CHANGES_REQUESTED/ ? "changes" : /^[^A-Z]*APPROVED/ ? "approved" : "blocked"
    }
    /(^|[^A-Z_])(APPROVED|CHANGES_REQUESTED)([^A-Z_]|$)/ { verdict = verdict " " ($0 ~ /CHANGES_REQUESTED/ ? "changes" : "approved") }
    /QC_(PASS|FAIL|BLOCKED)/ { qcv = 1; if ($0 ~ /QC_PASS/) qcpass = 1 }
    # the row above a |---| separator is a header, its severities are column names
    header == NR - 1 && /^[[:space:]]*\|[-:|[:space:]]+$/ { serious--; open -= headeropen }
    /^#/ { tagged = 0 }
    {
      found = finding(low)
      # the severity line of a finding whose own line has the tag and its state
      if (found && ownline && tagged) found = 0
      if (found) { tagged = 1; serious++; if (found == 2) open++ }
    }
    found && /^[[:space:]]*\|/ { header = NR; headeropen = found == 2 }
    low ~ /(^|[^a-z])(not run|not driven|unverified)([^a-z]|$)/ { notrun++ }
    role == "developer" && /^[[:space:]]*(\$ |`|- `|[[:space:]]*(run|ran|cmd|command):)/ {
      cmd = $0
      if (cmd ~ /make[[:space:]]+(e2e|test|tests|check)[[:space:]]*(`|$)/ ||
          cmd ~ /(npm|pnpm|yarn|bun)[[:space:]]+(run[[:space:]]+)?(test|e2e|test:e2e)[[:space:]]*(`|$)/ ||
          cmd ~ /(cargo[[:space:]]+test([[:space:]]+--workspace)?|go[[:space:]]+test[[:space:]]+\.\/\.\.\.|pytest|phpunit|playwright[[:space:]]+test|flutter[[:space:]]+test)[[:space:]]*(`|$)/)
        bad("COST-26", "line " NR " runs a whole suite or target: " cmd)
    }
    END {
      if (role == "developer") {
        if (!compliance) bad("BASE", "no ## Rule compliance section")
        if (!selfrev) bad("COST-31", "no ## Self-review section")
        if (!failcases) bad("COST-31", "no ## Failure cases section")
      } else {
        if (!rulecheck) bad("BASE", "no ## Rule check table")
      }
      if (role == "reviewer") {
        if (!files || !filerows) bad("BASE", "no ## Files read list with one row per changed file")
        if (verdict == "") bad("BASE", "no APPROVED or CHANGES_REQUESTED verdict")
        else if (verdict ~ /approved/ && verdict !~ /changes/ && serious) bad("BASE", serious " blocker/major/critical/high finding(s) with an APPROVED verdict")
      }
      if (role == "qc") {
        if (!qcv) bad("BASE", "no QC_PASS, QC_FAIL or QC_BLOCKED verdict")
        else if (qcpass && notrun) bad("BASE", "QC_PASS with " notrun " not run / not driven / unverified line(s): verdict gate 30")
      }
      if (role == "verifier") {
        if (!signoff && (!files || !filerows)) bad("BASE", "no ## Files read list with one row per changed file")
        if (!signoff && !partrows) bad("BASE", "no ## Parts table with one row per part (Part, Files, Criteria, State)")
        if (badstate != "") bad("BASE", "part(s) whose State is not review, testing, passed or fix:" badstate)
        if (final == "") bad("BASE", "no final line APPROVED T<id>, CHANGES_REQUESTED T<id> or BLOCKED T<id>: an interim PARTS list is no verdict")
        if (final == "approved") {
          if (unpassed != "") bad("BASE", "APPROVED with part(s) not passed:" unpassed "; finish them or write CHANGES_REQUESTED")
          if (open) bad("BASE", open " blocker/major/critical/high finding(s) without [fixed] under APPROVED")
          if (notrun) bad("BASE", "APPROVED with " notrun " not run / not driven / unverified line(s): verdict gate 30")
        }
      }
      if (!status) print "verdict-gate ok: " role " " file
      exit status
    }' "$file"
}

case "$check" in
  arch) check_arch ${@+"$@"} ;;
  notes-table) notes_table ${@+"$@"} ;;
  verdict-gate) verdict_gate ${@+"$@"} ;;
  guard-coverage) guard_coverage ${@+"$@"} ;;
  guard-line) guard_line ${@+"$@"} ;;
  review-coverage) review_coverage ${@+"$@"} ;;
  comments) check_comments ${@+"$@"} ;;
  e2e-lint) check_e2e_lint ${@+"$@"} ;;
  related-tests) related_tests ${@+"$@"} | sort -u ;;
  list-storage) check_list_storage ${@+"$@"} ;;
  commits) check_commits ${@+"$@"} ;;
  prerelease) check_prerelease ;;
  flutter-overflow) check_flutter_overflow ${@+"$@"} ;;
  ai-look) check_ai_look ${@+"$@"} ;;
  staged-media) check_staged_media ;;
  tracked-media) check_tracked_media ${@+"$@"} ;;
  env-drift) env_drift ${@+"$@"} ;;
  build-id) build_id ;;
  stray-team-files) stray_team_files ;;
  team-chrome) team_chrome ;;
  raw-tabs) raw_tabs ${@+"$@"} ;;
  proof-hash) proof_hash ${@+"$@"} ;;
  proof-table) proof_table ${@+"$@"} ;;
  fan-out) fan_out ${@+"$@"} ;;
  task-base) task_base ${@+"$@"} ;;
  task-diff) task_diff ${@+"$@"} ;;
  agent-context) agent_context ${@+"$@"} ;;
  run-cost) run_cost ${@+"$@"} ;;
  review-groups) review_groups ${@+"$@"} ;;
  disk) disk_check ${@+"$@"} ;;
  clean-task) clean_task ${@+"$@"} ;;
  end-clean) end_clean ${@+"$@"} ;;
  compact-board) compact_board ${@+"$@"} ;;
  board-open) board_open ${@+"$@"} ;;
  light-start) light_start ${@+"$@"} ;;
  prune-caches) prune_caches ${@+"$@"} ;;
  prune-archives) prune_archives ${@+"$@"} ;;
  worktree-base) worktree_base ${@+"$@"} ;;
  worktree-team-files) worktree_team_files ${@+"$@"} ;;
  mask) exec "$(dirname "$0")/tool" mask ;;
  all)
    status=0
    check_arch || status=1
    check_list_storage || status=1
    check_commits ${@+"$@"}
    rc=$?
    [ "$rc" -ne 0 ] && status=1
    check_prerelease || status=1
    check_ai_look || status=1
    [ "$rc" -eq 64 ] && status=64
    exit "$status"
    ;;
  *)
    sed -n '6,/^# Exit:/p' "$0" | sed 's/^# \{0,1\}//' >&2
    exit 64
    ;;
esac
