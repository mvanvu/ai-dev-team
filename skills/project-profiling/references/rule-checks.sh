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
#                           transcript changed in the last <minutes> (default 30); `NOTES` past 200k, `HANDOVER` past 250k
#   run-cost [project dir] [since]
#                           COST-40   not a check: tokens (fresh input, cache write, cache read, output), turns and
#                           wall time of the leader and every agent, summed per agent, per task (T<n>, FR-<n>, C-<n> in
#                           the spawn description), per model and in total; reads the newest leader session, or
#                           every session of the project changed since <since> (ISO date-time, e.g.
#                           2026-12-09T14:05) so a resumed run counts all its sittings
#   clean-task <TEAM_WS> <id>
#                           COST-22   not a check: deletes the task's build output (target/, build/) under
#                           qa-artifacts/<id> and <id>-r<n>; run by the leader the moment the task is done
#   compact-board <TEAM_WS> [keep]
#                           COST-22   not a check: moves the board's old notes to 02_tasks-log.md — timeline
#                           entries (`- HH:MM` with their indented lines) but the newest [keep] (default 40) and those
#                           naming a task whose row is not done, and all but the newest resume / eta / presence /
#                           hand-off / running / TEAM_BIN note; clean-task runs it
#   prune-caches [repo]     COST-22   not a check: runs the package managers' own prune of entries no project uses
#                           (pnpm store prune, uv cache prune, npm cache verify), each only when installed; skips
#                           all while a team heavy command runs (an install outside run-heavy.sh is not seen);
#                           prints MB freed on the repo's filesystem (default $HOME) and fails when a prune fails
#   prune-archives <TEAM_STATE> [keep]
#                           COST-22   not a check: in every archived workspace_*/, deletes qa-artifacts/ and
#                           .task-base/; deletes whole archives beyond the newest <keep> (default 3); never touches
#                           the live workspace, and skips any folder that holds a Claude config (.claude.json,
#                           .credentials.json) or is the session's CLAUDE_CONFIG_DIR; prints the tracked paths the
#                           leader commits as one prune commit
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
#   disk [repo] [min GB] [--fix]
#                           COST-22   free space of the repository's filesystem (below <min GB>, default 20: no new
#                           worktree task), and the git-ignored directories over 100 MB (build output, dependency
#                           folders) of clean linked worktrees whose HEAD is merged into the main tree's HEAD,
#                           printed as paths to delete once their task is done; read only without --fix. `--fix`
#                           deletes them only for a worktree merged back with --no-ff (not reverted) whose output no
#                           build touched for 20 minutes, the build output of archived tasks, and below <min GB> the
#                           main tree's compiler incremental caches while no heavy command runs
#   end-clean <repo> [--fix]
#                           COST-22 / COST-39   end of a run (no agent and no heavy command running), whatever the free
#                           space: the main tree's git-ignored build output (target, build, dist, out, .next, .nuxt,
#                           .svelte-kit, .turbo, coverage), every entry over 100 MB under the team's qa-artifacts, the
#                           ignored output of merged worktrees, and the run's leaked processes (Linux: no terminal,
#                           orphaned, started from this Claude Code session or an ended one, never another live one,
#                           and whose folder, command or environment names the repository, never one started with
#                           AI_DEV_TEAM_KEEP_CHILDREN=1; plus an orphaned `ssh-agent -s` started during this session
#                           whose launcher is gone and whose socket no process uses); read only without
#                           --fix, `--fix` deletes and stops them (TERM, then KILL after 3 s); fails when any is left
#   verdict-gate developer|reviewer|qc <file>
#                           BASE / COST-26 / COST-31: the machine-checkable items of the DONE and verdict gates — a
#                           developer's notes have ## Rule compliance, ## Failure cases and ## Self-review and run no whole suite; a
#                           reviewer verdict has ## Files read rows, ## Rule check and no APPROVED with a serious
#                           finding; a qc report has a QC_ verdict, ## Rule check and no QC_PASS beside "not run"
#   worktree-base <worktree> [base ref]
#                           BASE (verdict gate 27): first-parent commits of the base (default: the main tree's HEAD)
#                           missing from the worktree's HEAD, oldest first with their commit dates; empty means the
#                           worktree starts on (or already merged) the current main branch; read only
#   worktree-team-files <worktree> [base ref]
#                           BASE (verdict gate 28): files under .ai-dev-team/ that the worktree's branch changed since
#                           its merge-base with the base (default: the main tree's HEAD), plus uncommitted or untracked
#                           (not ignored) ones in the worktree; empty means no team file rides on the branch; read only
#   review-coverage <id> <review file> [-- <task files>]
#                           BASE (verdict gate): changed files of task <id> (only the given files when tasks share
#                           a checkout) that the review's "## Files read" table does not mark read (rows marked part
#                           or grep only do not count)
#   comments <id> | -- <files...>
#                           BASE-6: added comment lines in code files of task <id> (or of the files given after --; with
#                           no task base, the uncommitted changes against HEAD) that tell history — previously, no
#                           longer, fixed a bug, now uses, changed from, round / quick pass / T<n> — as file:line; hits
#                           are candidates for the reviewer (a `T1` type name is not history)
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
# .ai-dev-team/**/qa-artifacts/ included. Keep the patterns up to `force` in step with E2E_LINT in hooks/leader-guard.py.
check_e2e_lint() {
  local diff
  diff=$(added_diff e2e-lint ${@+"$@"}) || return 64
  report E2E-7 "$(printf '%s\n' "$diff" | python3 -c '
import re, sys
SPEC = re.compile(r"(^|/)(e2e|playwright|cypress|integration_test)(/|$)|[._-](spec|test|e2e|cy)\.[cm]?[jt]sx?$|_test\.dart$")
BAD = re.compile(r"\bwaitForTimeout\s*\(|\bpage\.waitFor\s*\(\s*\d|\bcy\.wait\s*\(\s*\d"
                 r"|\b(test|it|describe|context|suite)\.only\s*\(|(^|[^\w.])f(it|describe)\s*\(|\bsolo\s*:\s*true"
                 r"|\.(click|dblclick|check|uncheck|fill|tap|hover|selectOption|press)\s*\([^)\n]*\bforce\s*:\s*true"
                 r"|\bsleep\s*\(|Future\.delayed\s*\(|setTimeout\s*\(\s*\w+\s*,\s*\d|\.pump\s*\(\s*(const\s+)?Duration\("
                 r"|xpath=|locator\(\s*[\x27\x22`]//|\.nth\s*\(")
path, line = None, 0
for raw in sys.stdin.read().splitlines():
    if raw.startswith("+++ "):
        name = raw[4:].strip()
        path = None if name == "/dev/null" else re.sub(r"^[ab]/", "", name)
        if path and ((".ai-dev-team/" in path and "/qa-artifacts/" not in path) or not SPEC.search(path)):
            path = None
    elif raw.startswith("@@"):
        m = re.search(r"\+(\d+)", raw)
        line = int(m.group(1)) if m else 0
    elif raw.startswith("+") and path:
        text = raw[1:]
        if not re.match(r"\s*(//|\*|/\*|#)", text) and BAD.search(text):
            print(f"{path}:{line}: {text.strip()[:160]}")
        line += 1
')"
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

stray_team_files() {
  local hits="" d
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
  python3 - "$dir" "$minutes" <<'PY'
import json, os, re, sys, time, glob
d, minutes = os.path.abspath(sys.argv[1]), float(sys.argv[2])
base = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
# Claude Code names a project's folder after its path with every character but a letter or digit turned into "-".
proj = os.path.join(base, "projects", re.sub(r"[^A-Za-z0-9]", "-", d))
sessions = sorted(glob.glob(proj + "/*.jsonl"), key=os.path.getmtime)
if not sessions:
    print(f"agent-context: no sessions under {proj}"); sys.exit(64)
# the newest leader session: the newest one that spawned agents (a later session without agents is not the run)
leaders = [s for s in sessions if os.path.isdir(s[:-6] + "/subagents")] or sessions
sub = os.path.join(leaders[-1][:-6], "subagents")
now, rows = time.time(), 0
for f in sorted(glob.glob(sub + "/agent-*.jsonl"), key=os.path.getmtime):
    if now - os.path.getmtime(f) > minutes * 60:
        continue
    ctx = turns = 0; desc = ""
    meta = f[:-6] + ".meta.json"
    if os.path.exists(meta):
        try: desc = json.load(open(meta)).get("description", "")
        except Exception: pass
    for line in open(f):
        try: m = json.loads(line).get("message") or {}
        except Exception: continue
        if isinstance(m, dict) and m.get("role") == "assistant" and m.get("usage"):
            u = m["usage"]; turns += 1
            ctx = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
    flag = " HANDOVER" if ctx >= 250000 else " NOTES" if ctx >= 200000 else ""
    age = int((now - os.path.getmtime(f)) / 60)
    print(f"agent-context {os.path.basename(f)[6:-6]} {ctx // 1000}k turns={turns} idle={age}m {desc}{flag}")
    rows += 1
print(f"agent-context summary: {rows} agent(s) active in the last {int(minutes)} min")
PY
}

run_cost() {
  local dir="${1:-$PWD}" since="${2:-}"
  python3 - "$dir" "$since" <<'PY'
import json, os, sys, glob, re
from datetime import datetime, timezone
d, since = os.path.abspath(sys.argv[1]), sys.argv[2]
base = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
proj = os.path.join(base, "projects", re.sub(r"[^A-Za-z0-9]", "-", d))
sessions = sorted(glob.glob(proj + "/*.jsonl"), key=os.path.getmtime)
if not sessions:
    print(f"run-cost: no sessions under {proj}"); sys.exit(64)
t0 = None
if since:
    try:
        t0 = datetime.fromisoformat(since)
        t0 = t0.astimezone(timezone.utc) if t0.tzinfo else t0.astimezone().astimezone(timezone.utc)
    except ValueError:
        print(f"run-cost: since must be an ISO date-time, got {since!r}"); sys.exit(64)
    sessions = [s for s in sessions if datetime.fromtimestamp(os.path.getmtime(s), timezone.utc) >= t0]
else:
    sessions = ([s for s in sessions if os.path.isdir(s[:-6] + "/subagents")] or sessions)[-1:]
FIELDS = ("in", "cw", "cr", "out", "turns")
def empty(): return {"in": 0, "cw": 0, "cr": 0, "out": 0, "turns": 0, "models": set(), "first": None, "last": None}
def stamp(o):
    try: return datetime.fromisoformat(o.get("timestamp", "").replace("Z", "+00:00"))
    except ValueError: return None
def tally(path):
    # Streamed replies repeat one message id per content block with the same usage: count each id once.
    seen, r = {}, empty()
    for line in open(path, errors="replace"):
        try: o = json.loads(line)
        except ValueError: continue
        m = o.get("message")
        if not (isinstance(m, dict) and m.get("role") == "assistant" and m.get("usage")) or m.get("model") == "<synthetic>":
            continue
        ts = stamp(o)
        if t0 and ts and ts < t0:
            continue
        seen[m.get("id") or o.get("uuid")] = (m, ts)
    for m, ts in seen.values():
        u = m["usage"]
        r["in"] += u.get("input_tokens") or 0; r["cw"] += u.get("cache_creation_input_tokens") or 0
        r["cr"] += u.get("cache_read_input_tokens") or 0; r["out"] += u.get("output_tokens") or 0
        r["turns"] += 1; r["models"].add(m.get("model", "?"))
        if ts:
            r["first"] = min(r["first"] or ts, ts); r["last"] = max(r["last"] or ts, ts)
    return r
def add(acc, r):
    for f in FIELDS: acc[f] += r[f]
    acc["models"] |= r["models"]
    for f, pick in (("first", min), ("last", max)):
        if r[f]: acc[f] = pick(acc[f] or r[f], r[f])
def k(n): return f"{n / 1000:.0f}k" if n < 10_000_000 else f"{n / 1_000_000:.1f}M"
def row(label, r):
    wall = int((r["last"] - r["first"]).total_seconds() // 60) if r["first"] else 0
    return (f"{label:<48} in={k(r['in'])} cache_w={k(r['cw'])} cache_r={k(r['cr'])} out={k(r['out'])}"
            f" turns={r['turns']} wall={wall}m")
per_task, per_model, total = {}, {}, empty()
for s in sessions:
    r = tally(s)
    if r["turns"]:
        print(row(f"run-cost leader {os.path.basename(s)[:8]}", r))
        add(total, r); add(per_model.setdefault(",".join(sorted(r["models"])), empty()), r)
    for f in sorted(glob.glob(s[:-6] + "/subagents/agent-*.jsonl"), key=os.path.getmtime):
        r = tally(f)
        if not r["turns"]:
            continue
        meta, desc, kind = f[:-6] + ".meta.json", "", "agent"
        if os.path.exists(meta):
            try:
                mj = json.load(open(meta)); desc = mj.get("description", ""); kind = mj.get("agentType", kind).split(":")[-1]
            except ValueError: pass
        hit = re.search(r"\b([A-Z]{1,4}-\d+[a-z]?|[A-Z]?T\d+[a-z]?)\b", desc)
        task = hit.group(1) if hit else "-"
        print(row(f"run-cost agent {kind} {task} {desc[:20]}", r))
        add(total, r); add(per_task.setdefault(task, empty()), r)
        add(per_model.setdefault(",".join(sorted(r["models"])), empty()), r)
for t, r in sorted(per_task.items()): print(row(f"run-cost task {t}", r))
for mdl, r in sorted(per_model.items()): print(row(f"run-cost model {mdl}", r))
print(row(f"run-cost total ({len(sessions)} session(s))", total))
PY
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

# Keep in step with HISTORY_COMMENT and COMMENT_LINE in hooks/leader-guard.py; COMMENT also takes an inline ` # ` comment.
check_comments() {
  local diff
  diff=$(added_diff comments ${@+"$@"}) || return 64
  report BASE-6 "$(printf '%s\n' "$diff" | python3 -c '
import re, sys
HISTORY = re.compile(
    r"\b(previously|used to|no longer|anymore|bug ?fix(es)?|hotfix|workaround for (the )?(old|previous)"
    r"|fixed (a |the |this )?(bug|issue|crash|regression)"
    r"|was (changed|renamed|moved|removed|replaced|broken|wrong)"
    r"|(changed|switched|migrated|renamed|moved) from"
    r"|now (uses|returns|calls|handles|checks|supports|reads|writes)"
    r"|(old|earlier|previous) (code|version|implementation|behaviou?r|logic)"
    r"|(fix |review |qc )?round \d+|quick pass|T\d{1,3})\b", re.I)
COMMENT = re.compile(r"^\s*(//|#(?![!\[{]|include\b|define\b|if|endif|else|pragma\b)|/\*|\*\s|--|<!--)|\s(//|#|--)\s")
PROSE = (".md", ".mdx", ".txt", ".rst", ".json", ".lock", ".csv", ".svg", ".snap", ".golden", ".log", ".patch", ".diff")
path, line = None, 0
for raw in sys.stdin.read().splitlines():
    if raw.startswith("+++ "):
        name = raw[4:].strip()
        path = None if name == "/dev/null" else re.sub(r"^[ab]/", "", name)
        if path and (path.lower().endswith(PROSE) or path.startswith(".ai-dev-team/")):
            path = None
    elif raw.startswith("@@"):
        m = re.search(r"\+(\d+)", raw)
        line = int(m.group(1)) if m else 0
    elif raw.startswith("+") and path:
        text = raw[1:]
        mark = COMMENT.search(text)
        if mark and HISTORY.search(text[mark.start():]):
            print(f"{path}:{line}: {text.strip()[:160]}")
        line += 1
')"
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

disk_check() {
  local fix=0 a
  local -a args=()
  for a in ${@+"$@"}; do
    if [ "$a" = "--fix" ]; then fix=1; else args+=("$a"); fi
  done
  local repo="${args[0]:-.}" min_gb="${args[1]:-20}" free_kb free_gb status=0 wt="" head="" line
  git -C "$repo" rev-parse --git-dir >/dev/null 2>&1 ||
    { echo "usage: $0 disk [repo] [min free GB] [--fix]" >&2; return 64; }
  printf '%s' "$min_gb" | grep -Eq '^[0-9]+$' || { echo "usage: $0 disk [repo] [min free GB] [--fix]" >&2; return 64; }
  repo=$(git -C "$repo" rev-parse --show-toplevel)
  DISK_FIX=$fix
  DISK_TOTAL_KB=0
  local min_mb="${AI_DEV_TEAM_DISK_MIN_MB:-100}"
  printf '%s' "$min_mb" | grep -Eq '^[0-9]+$' || min_mb=100
  DISK_MIN_KB=$((min_mb * 1024))
  DISK_HEAVY=$("$(dirname "$0")/run-heavy.sh" --status 2>/dev/null | grep -E '^slot [0-9]+/[0-9]+: ' | grep -Ev ': free$' || true)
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
  # Separate build output directories of tasks (a CARGO_TARGET_DIR or build folder under qa-artifacts): those of an
  # archived workspace are always deletable; those of the live one once their task is merged or done.
  local out kb
  for out in "$repo"/.ai-dev-team/workspace*/qa-artifacts/*/target "$repo"/.ai-dev-team/workspace*/qa-artifacts/*/build; do
    [ -d "$out" ] || continue
    kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
    [ -n "$kb" ] && [ "$kb" -ge "$DISK_MIN_KB" ] || continue
    case "${out#"$repo/.ai-dev-team/"}" in
      workspace_*/*)
        if [ "$fix" -eq 0 ]; then
          echo "COST-22 archived task build output: $out $((kb / 1024)) MB — delete it (disk --fix)"; status=1
        elif [ -L "$out" ]; then
          echo "COST-22 kept $out: a symlink"; status=1
        elif rm -rf -- "$out" 2>/dev/null; then
          echo "COST-22 removed archived task build output: $out $((kb / 1024)) MB"
        else
          echo "COST-22 failed to remove $out $((kb / 1024)) MB (permissions or a file in use)"; status=1
        fi ;;
      *) echo "COST-22 task build output: $out $((kb / 1024)) MB — delete it once its task is merged or done (clean-task)" ;;
    esac
  done
  free_kb=$(df -Pk "$repo" | awk 'NR == 2 { print $4 }')
  free_gb=$((free_kb / 1048576))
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

# end_clean <repo> [--fix]: COST-22 / COST-39, a deleting mode with --fix — what a finished run leaves on the machine.
end_clean() {
  local fix=0 a repo="" status=0 d kb out
  for a in ${@+"$@"}; do
    if [ "$a" = "--fix" ]; then fix=1; else repo="$a"; fi
  done
  [ -n "$repo" ] && git -C "$repo" rev-parse --git-dir >/dev/null 2>&1 ||
    { echo "usage: $0 end-clean <repo> [--fix]" >&2; return 64; }
  repo=$(git -C "$repo" rev-parse --show-toplevel)
  local min_mb="${AI_DEV_TEAM_DISK_MIN_MB:-100}"
  printf '%s' "$min_mb" | grep -Eq '^[0-9]+$' || min_mb=100
  local min_kb=$((min_mb * 1024))
  if "$(dirname "$0")/run-heavy.sh" --status 2>/dev/null | grep -E '^slot [0-9]+/[0-9]+: ' | grep -Evq ': free$'; then
    echo "COST-22 end-clean: a heavy command is running; run it again once run-heavy.sh --status shows every slot free"
    return 1
  fi
  while IFS= read -r d; do
    d="${d%/}"
    case "$d" in target|build|dist|out|.next|.nuxt|.svelte-kit|.turbo|coverage) out="$repo/$d" ;; *) continue ;; esac
    kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
    [ -n "$kb" ] && [ "$kb" -ge "$min_kb" ] && { end_clean_rm "$fix" "$out" "$kb" || status=1; }
  done <<EOF_M
$(git -C "$repo" ls-files -o -i --exclude-standard --directory 2>/dev/null | grep -E '^[^/]+/$')
EOF_M
  for out in "$repo"/.ai-dev-team/workspace*/qa-artifacts/*/*; do
    [ -e "$out" ] || continue
    kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
    [ -n "$kb" ] && [ "$kb" -ge "$min_kb" ] && { end_clean_rm "$fix" "$out" "$kb" || status=1; }
  done
  if [ "$fix" -eq 1 ]; then disk_check "$repo" 0 --fix | grep -v ' free' || true
  else disk_check "$repo" 0 | grep -v ' free' && status=1; fi
  end_clean_procs "$repo" "$fix" || status=1
  [ "$status" -eq 0 ] && echo "COST-22 end-clean: ok"
  return "$status"
}

end_clean_rm() {
  if [ "$1" -eq 0 ]; then echo "COST-22 end-clean: $2 $(($3 / 1024)) MB — delete it (end-clean --fix)"; return 1; fi
  if [ -L "$2" ]; then echo "COST-22 kept $2: a symlink"; return 1; fi
  if rm -rf -- "$2" 2>/dev/null; then echo "COST-22 removed $2 $(($3 / 1024)) MB"; return 0; fi
  echo "COST-22 failed to remove $2 $(($3 / 1024)) MB (permissions or a file in use)"; return 1
}

# end_clean_procs <repo> <fix>: COST-39 — orphaned processes with no terminal started from this Claude Code session (its
# CLAUDE_PID) or from one that has ended, that point into the repository; another live session's are left alone.
# AI_DEV_TEAM_PROC_SCAN=0 skips the scan, AI_DEV_TEAM_SSH_AGENTS=0 the ssh-agent part (tests).
end_clean_procs() {
  [ "${AI_DEV_TEAM_PROC_SCAN:-1}" = 0 ] && return 0
  python3 -I - "$1" "$2" "${CLAUDE_PID:-}" "${AI_DEV_TEAM_SSH_AGENTS:-1}" <<'PY'
import glob, os, signal, sys, time

repo, fix, session, ssh_agents = os.path.realpath(sys.argv[1]), sys.argv[2] == '1', sys.argv[3], sys.argv[4] != '0'
if not os.path.isdir('/proc/self'):
    print('COST-39 end-clean: no /proc here; leaked processes are not checked')
    sys.exit(0)
uid = os.getuid()


def stat(pid):
    return open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()


def owner(pid):
    # a process that hides itself (ssh-agent) has a root-owned /proc folder; its real uid is in status
    for line in open(f'/proc/{pid}/status'):
        if line.startswith('Uid:'):
            return int(line.split()[1])
    return -1


def started(pid):
    return int(stat(pid)[19])


def in_repo(text):
    return text == repo or (repo + '/') in text or text.endswith(repo)


mine, pid = set(), os.getpid()
while pid > 1:
    mine.add(pid)
    try:
        pid = int(stat(pid)[1])
    except (OSError, ValueError, IndexError):
        break
roots = {1}
for p in filter(str.isdigit, os.listdir('/proc')):
    try:
        if owner(p) == uid and open(f'/proc/{p}/comm').read().strip() == 'systemd':
            roots.add(int(p))
    except OSError:
        pass
try:
    session_start = started(session) if session.isdigit() else None
except (OSError, ValueError, IndexError):
    session_start = None
leaked, socks, agents = [], set(), []
for p in filter(str.isdigit, os.listdir('/proc')):
    if int(p) in mine:
        continue
    try:
        if owner(p) != uid:
            continue
        fields = stat(p)
        try:
            env = open(f'/proc/{p}/environ', 'rb').read().split(b'\0')
        except PermissionError:
            if not int(fields[4]) and int(fields[1]) in roots and open(f'/proc/{p}/comm').read().strip() == 'ssh-agent':
                agents.append(int(p))
            continue
        socks.update(e[len(b'SSH_AUTH_SOCK='):].decode('utf-8', 'replace') for e in env
                     if e.startswith(b'SSH_AUTH_SOCK='))
        cmd = open(f'/proc/{p}/cmdline', 'rb').read().replace(b'\0', b' ').decode('utf-8', 'replace').strip()
        cwd = os.readlink(f'/proc/{p}/cwd')
    except (OSError, ValueError, IndexError):
        continue
    if int(fields[4]) or int(fields[1]) not in roots or b'CLAUDECODE=1' not in env \
            or b'AI_DEV_TEAM_KEEP_CHILDREN=1' in env:
        continue
    owner_pid = next((e[len(b'CLAUDE_PID='):].decode() for e in env if e.startswith(b'CLAUDE_PID=')), '')
    if owner_pid and owner_pid != session and os.path.exists(f'/proc/{owner_pid}'):
        continue
    texts = [cwd, cmd] + [e.decode('utf-8', 'replace').partition('=')[2] for e in env]
    if any(in_repo(t) for t in texts):
        leaked.append((int(p), cmd[:120] or '?'))
# `ssh-agent -s` names its socket after the process that ran it and forks once, so the agent's pid is that one plus
# one; one started during this session whose launcher is gone and whose socket no process holds is unreachable
for pid in agents if ssh_agents and session_start is not None else []:
    try:
        if started(pid) < session_start:
            continue
        found = [d for d in glob.glob(f'/tmp/ssh-*/agent.{pid - 1}') if os.stat(d).st_uid == uid]
    except (OSError, ValueError, IndexError):
        continue
    if found and not os.path.exists(f'/proc/{pid - 1}') and not socks.intersection(found):
        leaked.append((pid, f'ssh-agent -s (socket {found[0]}, launcher gone, unused)'))
for pid, cmd in leaked:
    print(f'COST-39 leaked process {pid}: {cmd}' + ('' if fix else ' — stop it (end-clean --fix)'))
if not fix or not leaked:
    sys.exit(1 if leaked else 0)
for pid, _ in leaked:
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
time.sleep(3)
left = 0
for pid, _ in leaked:
    try:
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.2)
        os.kill(pid, 0)
        left += 1
    except OSError:
        pass
print(f'COST-39 end-clean: stopped {len(leaked) - left} leaked process(es)' + (f', {left} still running' if left else ''))
sys.exit(1 if left else 0)
PY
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

# clean_task <TEAM_WS> <task id>: COST-22, a deleting mode (prune-archives is the other) — removes the task's own build output under
# <TEAM_WS>/qa-artifacts (<id>/ and its round folders <id>-r<n>/: target/, build/) the moment the task is done;
# screenshots, logs and notes stay.
clean_task() {
  local ws="${1:-}" id="${2:-}" dir out kb freed=0
  if [ -z "$ws" ] || [ -z "$id" ] || [ ! -d "$ws" ] || ! printf '%s' "$id" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9_.-]*$'; then
    echo "usage: $0 clean-task <TEAM_WS> <task id>" >&2; return 64
  fi
  for dir in "$ws/qa-artifacts/$id" "$ws/qa-artifacts/$id"-r*; do
    [ -d "$dir" ] || continue
    for out in "$dir/target" "$dir/build"; do
      [ -d "$out" ] && [ ! -L "$out" ] || continue
      kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
      rm -rf -- "$out" && freed=$((freed + ${kb:-0})) && echo "COST-22 removed $out $(( ${kb:-0} / 1024 )) MB"
    done
  done
  echo "COST-22 clean-task $id: $((freed / 1024)) MB freed"
  if [ -f "$ws/02_tasks.md" ]; then compact_board "$ws"; fi
}

# compact_board <TEAM_WS> [keep]: COST-22 — the leader reads the board at every step, so its notes stay short:
# notes of finished work and superseded notes move to 02_tasks-log.md, in order, and the board keeps one `- log:`
# line pointing there.
compact_board() {
  local ws="${1:-}" keep="${2:-40}"
  if [ -z "$ws" ] || [ ! -f "$ws/02_tasks.md" ] || ! printf '%s' "$keep" | grep -Eq '^[0-9]+$'; then
    echo "usage: $0 compact-board <TEAM_WS> [keep]" >&2; return 64
  fi
  python3 - "$ws/02_tasks.md" "$ws/02_tasks-log.md" "$keep" <<'PY'
import os, re, sys

board, log, keep = sys.argv[1], sys.argv[2], int(sys.argv[3])
text = open(board, encoding='utf-8').read()
lines = text.split('\n')
notes = next((i for i, l in enumerate(lines) if l.strip() == '## Notes'), None)
if notes is None:
    print('COST-22 compact-board: no `## Notes` section; nothing moved')
    sys.exit(0)
end = next((i for i in range(notes + 1, len(lines)) if lines[i].startswith('## ')), len(lines))

# rows whose Status is not finished: notes naming them stay on the board
header, open_ids, has_status = None, set(), False
for l in lines[:notes]:
    if not l.lstrip().startswith('|'):
        header = None
        continue
    cells = [c.strip() for c in l.replace('\\|', '\x00').strip().strip('|').split('|')]
    if header is None:
        header = cells
        has_status = has_status or ('ID' in header and 'Status' in header)
        continue
    if set(cells[0]) <= set('-: ') or 'ID' not in header:
        continue
    row_id = cells[0].strip('*` ')
    done = ('Status' in header and len(cells) == len(header)
            and re.match(r'(done|cancel|dropped|merged)', cells[header.index('Status')].strip('*` ').lower()))
    if row_id and not done:
        open_ids.add(row_id)

TIMED = re.compile(r'- ([01]\d|2[0-3]):[0-5]\d\b')
POINTER = re.compile(r'- log: (\d+) earlier notes in 02_tasks-log\.md')
# notes whose newest copy replaces the older ones (a leading time allowed); `resume add` lines belong to the
# `resume:` before them
LATEST = ('eta', 'presence', 'hand-off', 'resume', 'running', 'TEAM_BIN')
KEYED = re.compile(r'- (?:\d\d:\d\d )?(?:(resume add|eta|presence|hand-off|resume|running)(?: add)?:|(TEAM_BIN)=)')
# notes that never leave the board: the run start (run-cost reads it) and open questions to the user
PINNED = re.compile(r'- (?:\d\d:\d\d )?(phase0:|Needs your decision|waiting on user|held for user)', re.I)

blocks = []  # (kind, key, lines): a note line with the indented lines under it
i = notes + 1
while i < end:
    j = i + 1
    while j < end and lines[j][:1] in (' ', '\t') and lines[j].strip():
        j += 1
    head = lines[i]
    keyed = KEYED.match(head)
    if POINTER.match(head):
        pass
    elif PINNED.match(head):
        blocks.append(('pinned', None, lines[i:j]))
    elif keyed:
        blocks.append(('note', keyed.group(1) or keyed.group(2), lines[i:j]))
    elif TIMED.match(head):
        blocks.append(('timed', None, lines[i:j]))
    else:
        blocks.append(('note', None, lines[i:j]))
    i = j

ids = '|'.join(re.escape(x) for x in sorted(open_ids, key=len, reverse=True))
names_open = re.compile(r'(?<![\w-])(' + ids + r')(?![\w-])') if ids else None
timed = [n for n, b in enumerate(blocks) if b[0] == 'timed']
recent = set(timed[len(timed) - keep:]) if keep else set()
last = {b[1]: n for n, b in enumerate(blocks) if b[1] in LATEST}

moved = []
for n, (kind, key, body) in enumerate(blocks):
    if kind == 'timed':
        # without a readable Status column nothing tells finished work apart, so timeline entries stay
        go = has_status and n not in recent and not (names_open and names_open.search('\n'.join(body)))
    elif key == 'resume add':
        go = n < last.get('resume', -1)
    else:
        go = key in last and n != last[key] and not (key == 'running' and names_open
                                                     and names_open.search('\n'.join(body)))
    if go:
        moved.append(n)
if not moved:
    print(f'COST-22 compact-board: {len(blocks)} notes, none to move')
    sys.exit(0)

before = 0
for l in lines[notes + 1:end]:
    m = POINTER.match(l)
    if m:
        before = int(m.group(1))
with open(log, 'a', encoding='utf-8') as fh:
    if fh.tell() == 0:
        fh.write('# Task board log — notes moved off the board (rule-checks.sh compact-board)\n\n')
    for n in moved:
        fh.write('\n'.join(blocks[n][2]) + '\n')

gone = set(moved)
body = [l for n, b in enumerate(blocks) if n not in gone for l in b[2]]
pointer = (f'- log: {before + len(moved)} earlier notes in 02_tasks-log.md (finished work, superseded resume and '
           'eta notes; read it only for the ETA basis or a question about past work)')
first = next((x for x, l in enumerate(body) if TIMED.match(l)), len(body))
body.insert(first, pointer)
new = '\n'.join(lines[:notes + 1] + body + lines[end:])
with open(board + '.tmp', 'w', encoding='utf-8') as fh:
    fh.write(new)
os.replace(board + '.tmp', board)
print(f'COST-22 compact-board: moved {len(moved)} of {len(blocks)} notes to 02_tasks-log.md; '
      f'board {len(text.encode()) // 1024} KB -> {len(new.encode()) // 1024} KB')
PY
}

# holds_claude_config <dir>: true when <dir> is, holds or lies inside a Claude config folder; such a folder may be a
# live session's (a test that pointed CLAUDE_CONFIG_DIR into qa-artifacts), so it is never deleted here.
holds_claude_config() {
  local dir="$1" cfg="${CLAUDE_CONFIG_DIR:-}" real conf
  real=$(cd "$dir" && pwd -P) || return 0
  if [ -n "$cfg" ] && conf=$(cd "$cfg" 2>/dev/null && pwd -P); then
    case "$conf/" in "$real/"*) return 0 ;; esac
    case "$real/" in "$conf/"*) return 0 ;; esac
  fi
  [ -n "$(find "$dir" \( -name .claude.json -o -name .credentials.json \) -print -quit 2>/dev/null)" ]
}

# prune_archives <TEAM_STATE> [keep]: COST-22 — archived workspaces lose their generated output (qa-artifacts/,
# .task-base/) and only the newest <keep> stay; the live workspace is never touched.
prune_archives() {
  local state="${1:-}" keep="${2:-3}" dir out kb freed=0 n=0 total tracked=""
  local target=()
  if [ -z "$state" ] || [ ! -d "$state" ] || ! printf '%s' "$keep" | grep -Eq '^[0-9]+$'; then
    echo "usage: $0 prune-archives <TEAM_STATE> [keep]" >&2; return 64
  fi
  local archives=()
  for dir in "$state"/workspace_*; do
    [ -d "$dir" ] && [ ! -L "$dir" ] && archives+=("$dir")
  done
  total=${#archives[@]}
  # workspace_<YYYYMMDD-HHMM> sorts by time; the glob already lists them in that order
  for dir in ${archives[@]+"${archives[@]}"}; do
    n=$((n + 1))
    if [ $((total - n)) -ge "$keep" ]; then target=("$dir"); else target=("$dir/qa-artifacts" "$dir/.task-base"); fi
    for out in "${target[@]}"; do
      [ -d "$out" ] && [ ! -L "$out" ] || continue
      if holds_claude_config "$out"; then
        echo "COST-22 skipped $out: holds a Claude config folder (a session may run on it) — tell the user, never delete it"
        continue
      fi
      kb=$(du -sk "$out" 2>/dev/null | awk '{ print $1 }')
      if git -C "$state" ls-files --error-unmatch -- "$out" >/dev/null 2>&1; then tracked="$tracked${out}"$'\n'; fi
      rm -rf -- "$out" && freed=$((freed + ${kb:-0})) && echo "COST-22 removed $out $(( ${kb:-0} / 1024 )) MB"
    done
  done
  echo "COST-22 prune-archives: $total archives, newest $keep kept, $((freed / 1024)) MB freed"
  if [ -n "$tracked" ]; then
    printf 'COST-22 commit the removal of tracked files: %s\n' "$(printf '%s' "$tracked" | tr '\n' ' ')"
  fi
}

# disk_worktree <main tree> <worktree> <HEAD>: prints (with DISK_FIX=1 deletes) the ignored directories over
# DISK_MIN_KB of a linked worktree whose HEAD is an ancestor of the main tree's HEAD; returns 1 when any is left.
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
      if printf '%s\n' "${DISK_HEAVY:-}" | grep -qF "$wt" \
        || ! recent=$(find "$wt/$d" -maxdepth 3 -mmin -20 -print -quit 2>/dev/null) || [ -n "$recent" ]; then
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
  # A changed file is covered when the review's "## Files read" table has a row whose first cell is its path
  # (or a path suffix of it) and whose second cell starts with "read", or "skipped" for generated, lock or
  # binary files. "part" and "grep" rows do not count.
  # With `-- <task files>` only those count: in a shared checkout the tree also holds parallel tasks' work.
  local id="${1:-}" review="${2:-}" files status=0 f
  [ -n "$id" ] && [ -f "$review" ] && { [ "$#" -le 2 ] || [ "$3" = "--" ]; } ||
    { echo "usage: $0 review-coverage <task id> <review file> [-- <task files>]" >&2; return 64; }
  shift 2
  files=$(task_diff "$id" --name-only ${@+"$@"}) || return 64
  files=$(printf '%s\n' "$files" | grep -v '^\.ai-dev-team/')
  local rows
  rows=$(awk '/^## Files read/{f=1; next} /^## /{f=0} f && /^\|/' "$review" |
    awk -F'|' '{p=$2; s=$3; gsub(/^[ `]+|[ `]+$/, "", p); gsub(/^ +| +$/, "", s); s=tolower(s);
      if (s ~ /^read/ && s !~ /part|grep/) print p;
      else if (s ~ /^skipped/ && s ~ /generated|lock|binary/) print p }')
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if ! printf '%s\n' "$rows" | awk -v f="$f" 'NF && (f == $0 || (length(f) > length($0) && substr(f, length(f) - length($0)) == "/" $0)) {found=1} END {exit !found}'; then
      echo "BASE review-coverage $f: changed by $id, not marked read in $review"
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
      echo "usage: expected IDs are rule IDs (AC-3, AC-R11) or PACK-m..n ranges, not '$a'" >&2; return 64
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
  # reads one line instead of walking the checklist: developer notes, reviewer verdicts and qc reports.
  local role="${1:-}" file="${2:-}"
  case "$role" in developer|reviewer|qc) ;; *) echo "usage: $0 verdict-gate developer|reviewer|qc <notes or verdict file>" >&2; return 64 ;; esac
  [ -f "$file" ] || { echo "usage: $0 verdict-gate $role <file>: no such file" >&2; return 64; }
  awk -v role="$role" -v file="$file" '
    function bad(rule, msg) { print rule " verdict-gate " file ": " msg; status = 1 }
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
    /(^|[^A-Z_])(APPROVED|CHANGES_REQUESTED)([^A-Z_]|$)/ { verdict = verdict " " ($0 ~ /CHANGES_REQUESTED/ ? "changes" : "approved") }
    /QC_(PASS|FAIL|BLOCKED)/ { qcv = 1; if ($0 ~ /QC_PASS/) qcpass = 1 }
    /\|[[:space:]]*(blocker|major|critical|high)[[:space:]]*\|/ || /^[[:space:]]*[-*0-9.]+[[:space:]]*\**\[?(blocker|major|critical|high)\]?/ ||
      /^[[:space:]]*\**\[(blocker|major|critical|high)\]/ { serious++ }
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
  task-base) task_base ${@+"$@"} ;;
  task-diff) task_diff ${@+"$@"} ;;
  agent-context) agent_context ${@+"$@"} ;;
  run-cost) run_cost ${@+"$@"} ;;
  disk) disk_check ${@+"$@"} ;;
  clean-task) clean_task ${@+"$@"} ;;
  end-clean) end_clean ${@+"$@"} ;;
  compact-board) compact_board ${@+"$@"} ;;
  prune-caches) prune_caches ${@+"$@"} ;;
  prune-archives) prune_archives ${@+"$@"} ;;
  worktree-base) worktree_base ${@+"$@"} ;;
  worktree-team-files) worktree_team_files ${@+"$@"} ;;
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
