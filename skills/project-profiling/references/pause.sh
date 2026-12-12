#!/usr/bin/env bash
# pause.sh: keeps a paused run's unfinished work on pause branches, so the next session (any machine, any account)
# takes it up where it stopped. Used by /ai-dev-team:pause and /ai-dev-team:continue.
#
#   pause.sh save      snapshot the main checkout and every worktree of the repository, as they are (committed,
#                      staged, unstaged and untracked files, .gitignore respected), each as one commit on top of its
#                      HEAD, and push them to `ai-dev-team/pause/<branch>/main` and `.../wt/<worktree branch>`; the
#                      branches, index and files in use stay untouched
#   pause.sh save --current
#                      the same snapshots, committed on the branches themselves instead: each checkout with work
#                      gets one `ai-dev-team pause:` commit on its own branch, pushed there (no force); the files
#                      stay as they are, and a later `git pull` is all the next session needs
#   pause.sh show      the pause snapshots of the current branch on the remote (fetched first)
#   pause.sh restore   fetch them and put the work back as uncommitted changes: the main checkout's on the current
#                      branch, each worktree's in a worktree at its old path on its old branch
#   pause.sh drop      delete the pause branches of the current branch, on the remote and here
#
# Exit codes: 0 done, 1 nothing to do, 2 refused (a secret file, a detached HEAD, a dirty tree on restore),
# 3 the snapshot no longer fits (the branch moved on; pull or rebase first), 4 git or the push failed.
set -u

die() { printf 'pause.sh: %s\n' "$1" >&2; exit "${2:-4}"; }
root=$(git rev-parse --show-toplevel 2>/dev/null) || die "not inside a git repository" 2
cd "$root" || exit 4
branch=$(git symbolic-ref --quiet --short HEAD) || die "HEAD is detached: switch to the run's branch first" 2
remote=$(git config "branch.$branch.remote" 2>/dev/null || true)
[ -n "$remote" ] || remote=$(git remote | head -n 1)
prefix="ai-dev-team/pause/$branch"
# files a snapshot never carries, even when no .gitignore leaves them out
SECRET='(^|/)(\.env(\.[^/]*)?|id_rsa[^/]*|id_ed25519[^/]*|id_ecdsa[^/]*|credentials\.json|service-account[^/]*\.json|[^/]*\.(pem|key|p12|pfx|jks|keystore))$'
SECRET_OK='(^|/)\.env\.(example|sample|template|dist)$'

# one commit holding the checkout at $1 exactly as it is, on top of its HEAD; prints its id, or nothing when there is
# nothing beyond HEAD
snapshot() {
  local dir=$1 index head tree secrets
  head=$(git -C "$dir" rev-parse HEAD) || return 4
  index=$(mktemp)
  # a private index: the checkout's own index and staged state stay as they are
  GIT_INDEX_FILE=$index git -C "$dir" read-tree HEAD || { rm -f "$index"; return 4; }
  GIT_INDEX_FILE=$index git -C "$dir" -c advice.addEmbeddedRepo=false add -A . || { rm -f "$index"; return 4; }
  # `add -A` records a worktree or repository inside the checkout as a submodule link when this clone does not ignore
  # it; a pulled link leaves an empty folder where the worktree was, so new links are dropped (the worktrees have their
  # own snapshots)
  GIT_INDEX_FILE=$index git -C "$dir" diff --cached --raw --no-renames --diff-filter=A HEAD |
    awk -F '\t' '$1 ~ /^:000000 160000 / {print $2}' |
    while IFS= read -r link; do GIT_INDEX_FILE=$index git -C "$dir" update-index --force-remove -- "$link" || exit 4; done ||
    { rm -f "$index"; return 4; }
  secrets=$(GIT_INDEX_FILE=$index git -C "$dir" diff --cached --name-only --diff-filter=AM HEAD | grep -E "$SECRET" | grep -vE "$SECRET_OK")
  if [ -n "$secrets" ]; then
    rm -f "$index"
    printf 'pause.sh: %s holds files that look like secrets; add them to .gitignore (or remove them) and pause again:\n%s\n' "$dir" "$secrets" >&2
    return 2
  fi
  tree=$(GIT_INDEX_FILE=$index git -C "$dir" write-tree) || { rm -f "$index"; return 4; }
  rm -f "$index"
  if [ "$tree" = "$(git -C "$dir" rev-parse "HEAD^{tree}")" ]; then
    printf '%s\n' "$head"
    return 0
  fi
  git -C "$dir" commit-tree "$tree" -p "$head" -m "ai-dev-team pause: $2"
}

# refs/heads/<name> of every pause branch of this branch on the remote, fetched into refs/ai-dev-team-pause/
fetch_pause() {
  [ -n "$remote" ] || return 0
  git fetch --quiet --no-tags "$remote" "+refs/heads/$prefix/*:refs/ai-dev-team-pause/$branch/*" 2>/dev/null || true
}

pause_refs() { git for-each-ref --format='%(refname)' "refs/ai-dev-team-pause/$branch/"; }

# commit_current <dir> <branch> <stamp>: the checkout's work as one commit on its own branch, pushed there first
# (a rejected push leaves everything as it was), then the branch moved to it with the files and index unchanged
commit_current() {
  local snap head
  head=$(git -C "$1" rev-parse HEAD) || return 4
  snap=$(snapshot "$1" "WIP $2 at $3") || return $?
  [ "$snap" != "$head" ] || return 0
  if [ -n "$remote" ]; then
    git -C "$1" push --quiet "$remote" "$snap:refs/heads/$2" || { printf 'pause.sh: push of %s to %s failed\n' "$2" "$remote" >&2; return 4; }
  fi
  git -C "$1" update-ref "refs/heads/$2" "$snap" "$head" || return 4
  git -C "$1" reset --quiet || return 4
  printf 'pause.sh: committed %s on %s%s\n' "$(git -C "$1" rev-parse --short "$snap")" "$2" "${remote:+ and pushed it to $remote}"
}

case ${1-} in
  save)
    stamp=$(date -u +%Y-%m-%dT%H:%MZ)
    if [ "${2-}" = --current ]; then
      while IFS= read -r line; do
        case $line in
          "worktree "*) wt=${line#worktree } ;;
          "branch refs/heads/"*) [ "$wt" = "$root" ] || commit_current "$wt" "${line#branch refs/heads/}" "$stamp" || exit $? ;;
        esac
      done < <(git worktree list --porcelain)
      commit_current "$root" "$branch" "$stamp" || exit $?
      exit 0
    fi
    pushes=()
    manifest=""
    # the main checkout first, then every other worktree that is on a branch
    main_snap=""
    while IFS= read -r line; do
      case $line in
        "worktree "*) wt=${line#worktree } ;;
        "branch refs/heads/"*)
          wb=${line#branch refs/heads/}
          if [ "$wt" = "$root" ]; then
            continue
          fi
          snap=$(snapshot "$wt" "$wb at $stamp") || exit $?
          rel=$(python3 -c 'import os,sys; print(os.path.relpath(sys.argv[1], sys.argv[2]))' "$wt" "$root")
          pushes+=("$snap:refs/heads/$prefix/wt/$wb")
          manifest+="worktree $rel $wb"$'\n'
          ;;
      esac
    done < <(git worktree list --porcelain)
    main_snap=$(snapshot "$root" "$branch at $stamp") || exit $?
    if [ -n "$manifest" ]; then
      # the main snapshot names the worktrees, so a restore knows their paths and branches
      main_snap=$(git commit-tree "$main_snap^{tree}" -p "$(git rev-parse HEAD)" -m "ai-dev-team pause: $branch at $stamp

$manifest") || exit 4
    fi
    pushes=("$main_snap:refs/heads/$prefix/main" ${pushes[@]+"${pushes[@]}"})
    if [ -z "$remote" ]; then
      for p in "${pushes[@]}"; do
        git update-ref "refs/ai-dev-team-pause/$branch/${p#*:refs/heads/$prefix/}" "${p%%:*}" || exit 4
      done
      printf 'pause.sh: no remote: the pause is kept in this clone only (refs/ai-dev-team-pause/%s/)\n' "$branch"
      exit 0
    fi
    # the pause branches belong to the team: the newest pause replaces the last one
    git push --quiet --force "$remote" "${pushes[@]}" || die "push to $remote failed" 4
    git push --quiet "$remote" --delete $(git ls-remote --heads "$remote" "refs/heads/$prefix/wt/*" | awk '{print $2}' |
      while IFS= read -r ref; do case " ${pushes[*]} " in *":$ref "*) ;; *) echo "$ref" ;; esac; done) 2>/dev/null || true
    printf 'pause.sh: pushed to %s: %s\n' "$remote" "$(printf '%s ' "${pushes[@]#*:refs/heads/}")"
    ;;
  show)
    fetch_pause
    refs=$(pause_refs)
    [ -n "$refs" ] || { printf 'pause.sh: no pause of %s on %s\n' "$branch" "${remote:-this clone}"; exit 1; }
    for ref in $refs; do
      printf '%s  %s\n' "${ref#refs/ai-dev-team-pause/$branch/}" "$(git log -1 --format='%h %s' "$ref")"
    done
    ;;
  restore)
    fetch_pause
    main="refs/ai-dev-team-pause/$branch/main"
    git rev-parse --verify --quiet "$main" >/dev/null || { printf 'pause.sh: no pause of %s on %s\n' "$branch" "${remote:-this clone}"; exit 1; }
    [ -z "$(git status --porcelain --untracked-files=normal -- . ':!.ai-dev-team')" ] ||
      die "the checkout has changes of its own: commit or set them aside first, then restore" 2
    base=$(git rev-parse "$main^")
    if [ "$base" = "$(git rev-parse HEAD)" ]; then
      git restore --source="$main" --worktree -- . || exit 4
    elif git merge-base --is-ancestor "$base" HEAD; then
      # the branch moved on since the pause: replay the paused work on top, as uncommitted changes
      if ! git cherry-pick --no-commit "$main" >/dev/null 2>&1; then
        printf 'pause.sh: the paused work conflicts with commits made since; resolve these files:\n' >&2
        git diff --name-only --diff-filter=U >&2
        exit 3
      fi
      git reset --quiet
    else
      die "the pause was taken on $(git rev-parse --short "$base"), which this branch does not contain: pull first" 3
    fi
    printf 'pause.sh: restored %s into %s\n' "$branch" "$root"
    git log -1 --format=%b "$main" | while read -r kind rel wb; do
      [ "$kind" = worktree ] || continue
      ref="refs/ai-dev-team-pause/$branch/wt/$wb"
      git rev-parse --verify --quiet "$ref" >/dev/null || { printf 'pause.sh: worktree %s: its pause is missing\n' "$wb" >&2; continue; }
      path="$root/$rel"
      if [ -e "$path" ]; then
        printf 'pause.sh: worktree %s: %s already exists, left as it is\n' "$wb" "$path" >&2
        continue
      fi
      if git rev-parse --verify --quiet "refs/heads/$wb" >/dev/null; then
        [ "$(git rev-parse "refs/heads/$wb")" = "$(git rev-parse "$ref^")" ] ||
          { printf 'pause.sh: worktree %s: the local branch differs from the paused one, left as it is\n' "$wb" >&2; continue; }
        git worktree add --quiet "$path" "$wb" || continue
      else
        git worktree add --quiet -b "$wb" "$path" "$ref^" || continue
      fi
      git -C "$path" restore --source="$ref" --worktree -- . && printf 'pause.sh: restored worktree %s at %s\n' "$wb" "$path"
    done
    ;;
  drop)
    fetch_pause
    refs=$(pause_refs)
    [ -n "$refs" ] || exit 1
    if [ -n "$remote" ]; then
      git push --quiet "$remote" --delete $(for ref in $refs; do echo "refs/heads/$prefix/${ref#refs/ai-dev-team-pause/$branch/}"; done) ||
        die "deleting the pause branches on $remote failed" 4
    fi
    for ref in $refs; do git update-ref -d "$ref"; done
    printf 'pause.sh: dropped the pause of %s\n' "$branch"
    ;;
  *)
    sed -n '2,17p' "$0" >&2
    exit 64
    ;;
esac
