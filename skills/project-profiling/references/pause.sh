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
#                      gets one `ai-dev-team pause:` commit on its own branch, all pushed in one atomic push (no
#                      force; a rejected push changes nothing); the files stay as they are, and a later `git pull`
#                      is all the next session needs
# A worktree whose folder was deleted (`prunable`) is skipped and named on stderr.
#   pause.sh show      the pause snapshots of the current branch on the remote (fetched first)
#   pause.sh restore   fetch them and put the work back as uncommitted changes: the main checkout's on the current
#                      branch, each worktree's in a worktree at its old path on its old branch
#   pause.sh drop      delete the pause branches of the current branch, on the remote and here
#
# Exit codes: 0 done, 1 nothing to do (save: no checkout holds uncommitted or unpushed work), 2 refused (a secret file,
# a detached HEAD, no git user identity on save, a dirty tree on restore, local files the restore would overwrite),
# 3 the snapshot no longer fits (the branch moved on; pull or rebase first), 4 git or the push failed.
set -u

die() { printf 'pause.sh: %s\n' "$1" >&2; exit "${2:-4}"; }
self="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
root=$(git rev-parse --show-toplevel 2>/dev/null) || die "not inside a git repository" 2
cd "$root" || exit 4
branch=$(git symbolic-ref --quiet --short HEAD) || die "HEAD is detached: switch to the run's branch first" 2
remote=$(git config "branch.$branch.remote" 2>/dev/null || true)
[ -n "$remote" ] || remote=$(git remote | head -n 1)
prefix="ai-dev-team/pause/$branch"
# files a snapshot never carries, even when no .gitignore leaves them out
SECRET='(^|/)(\.env(\.[^/]*)?|id_rsa[^/]*|id_ed25519[^/]*|id_ecdsa[^/]*|credentials\.json|service-account[^/]*\.json|[^/]*\.(pem|key|p12|pfx|jks|keystore))$'
SECRET_OK='(^|/)\.env\.(example|sample|template|dist)$'

# one commit holding the checkout at $1 exactly as it is, on top of its HEAD (also when nothing changed: its parent is
# always the base a restore starts from); prints its id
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
  # on a pause branch ($3 = base) the body names the commit it was taken on, which pause_base reads
  git -C "$dir" commit-tree "$tree" -p "$head" -m "ai-dev-team pause: $2${3:+

pause-base: $head}"
}

# the checkout at $1 has work a pause keeps: its snapshot $2 differs from HEAD, or HEAD is on no ref of the remote
has_work() {
  [ "$(git -C "$1" rev-parse "$2^{tree}")" != "$(git -C "$1" rev-parse "HEAD^{tree}")" ] && return 0
  [ -n "$remote" ] && [ -z "$(git -C "$1" for-each-ref --contains HEAD --count=1 "refs/remotes/$remote/")" ]
}

# the commit a pause ref was taken on: its "pause-base:" line; a pause taken before that line existed is its parent, or
# the branch commit itself when it was clean then
pause_base() {
  local b
  b=$(git log -1 --format=%b "$1" | sed -n 's/^pause-base: \([0-9a-f]\{7,\}\)$/\1/p' | head -n 1)
  if [ -n "$b" ]; then git rev-parse "$b"; return; fi
  case $(git log -1 --format=%s "$1") in
    "ai-dev-team pause: WIP "*) git rev-parse "$1" ;;
    "ai-dev-team pause: "*) git rev-parse "$1^" ;;
    *) git rev-parse "$1" ;;
  esac
}

# "<path>\t<branch>" of every worktree on a branch, the main one first; a worktree whose folder is gone is named on
# stderr and skipped
list_worktrees() {
  local line wt="" wb="" gone=""
  while IFS= read -r line; do
    case $line in
      "worktree "*) wt=${line#worktree }; wb=""; gone="" ;;
      "branch refs/heads/"*) wb=${line#branch refs/heads/} ;;
      prunable*) gone=1 ;;
      "")
        if [ -n "$wt" ]; then
          if [ -n "$gone" ] || [ ! -d "$wt" ]; then
            printf 'pause.sh: worktree %s: its folder is gone, skipped (`git worktree prune` clears it)\n' "$wt" >&2
          elif [ -n "$wb" ]; then
            printf '%s\t%s\n' "$wt" "$wb"
          fi
        fi
        wt="" ;;
    esac
  done < <(git worktree list --porcelain; echo)
}

# refs/heads/<name> of every pause branch of this branch on the remote, fetched into refs/ai-dev-team-pause/
fetch_pause() {
  [ -n "$remote" ] || return 0
  # --prune: a pause branch deleted on the remote leaves here too
  git fetch --quiet --prune --no-tags "$remote" "+refs/heads/$prefix/*:refs/ai-dev-team-pause/$branch/*" 2>/dev/null || true
}

pause_refs() { git for-each-ref --format='%(refname)' "refs/ai-dev-team-pause/$branch/"; }


case ${1-} in
  save)
    stamp=$(date -u +%Y-%m-%dT%H:%MZ)
    git var GIT_COMMITTER_IDENT >/dev/null 2>&1 ||
      die "git has no user identity here: set user.name and user.email (git config), then pause again" 2
    if [ "${2-}" = --current ]; then
      # every checkout is snapshotted (and checked for secrets) before anything is pushed or moved
      dirs=() names=() heads=() snaps=() pushes=()
      while IFS=$'\t' read -r wt wb; do
        [ "$wt" = "$root" ] && continue
        dirs+=("$wt"); names+=("$wb")
      done < <(list_worktrees)
      dirs+=("$root"); names+=("$branch")
      i=0
      while [ "$i" -lt "${#dirs[@]}" ]; do
        heads[i]=$(git -C "${dirs[i]}" rev-parse HEAD) || exit 4
        snaps[i]=$(snapshot "${dirs[i]}" "WIP ${names[i]} at $stamp") || exit $?
        if [ "$(git rev-parse "${snaps[i]}^{tree}")" != "$(git rev-parse "${heads[i]}^{tree}")" ]; then
          pushes+=("${snaps[i]}:refs/heads/${names[i]}")
        else
          snaps[i]=""
          # clean, but with commits the remote has nowhere: they go in the same push
          has_work "${dirs[i]}" "${heads[i]}" && pushes+=("${heads[i]}:refs/heads/${names[i]}") &&
            printf 'pause.sh: %s has no uncommitted work; its unpushed commits go with the push\n' "${names[i]}"
        fi
        i=$((i + 1))
      done
      [ "${#pushes[@]}" -gt 0 ] || { printf 'pause.sh: nothing to pause: no checkout has uncommitted or unpushed work\n'; exit 1; }
      if [ -n "$remote" ]; then
        # one atomic push: a rejected branch leaves every branch, here and on the remote, as it was
        git push --quiet --atomic "$remote" "${pushes[@]}" || die "push to $remote failed: nothing was committed" 4
      fi
      i=0
      while [ "$i" -lt "${#dirs[@]}" ]; do
        if [ -n "${snaps[i]}" ]; then
          git -C "${dirs[i]}" update-ref "refs/heads/${names[i]}" "${snaps[i]}" "${heads[i]}" || exit 4
          git -C "${dirs[i]}" reset --quiet || exit 4
          printf 'pause.sh: committed %s on %s%s\n' "$(git rev-parse --short "${snaps[i]}")" "${names[i]}" "${remote:+ and pushed it to $remote}"
        fi
        i=$((i + 1))
      done
      exit 0
    fi
    pushes=()
    manifest=""
    work=0
    # every other worktree that is on a branch, then the main checkout
    while IFS=$'\t' read -r wt wb; do
      [ "$wt" = "$root" ] && continue
      snap=$(snapshot "$wt" "$wb at $stamp" base) || exit $?
      has_work "$wt" "$snap" && work=1
      rel=$(python3 -c 'import os,sys; print(os.path.relpath(sys.argv[1], sys.argv[2]))' "$wt" "$root")
      pushes+=("$snap:refs/heads/$prefix/wt/$wb")
      manifest+="worktree $rel $wb"$'\n'
    done < <(list_worktrees)
    main_snap=$(snapshot "$root" "$branch at $stamp" base) || exit $?
    has_work "$root" "$main_snap" && work=1
    [ "$work" = 1 ] || { printf 'pause.sh: nothing to pause: every checkout is clean and on %s\n' "${remote:-this clone}"; exit 1; }
    if [ -n "$manifest" ]; then
      # the main snapshot names the worktrees, so a restore knows their paths and branches
      main_snap=$(git commit-tree "$main_snap^{tree}" -p "$(git rev-parse HEAD)" -m "ai-dev-team pause: $branch at $stamp

pause-base: $(git rev-parse HEAD)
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
    base=$(pause_base "$main")
    if [ "$base" = "$(git rev-parse HEAD)" ]; then
      # .ai-dev-team/ may hold this session's own edits: the paused team files come back only where the file here is
      # unchanged since HEAD
      git restore --source="$main" --worktree -- . ':!.ai-dev-team' || exit 4
      git diff --name-only --no-renames "$base" "$main" -- .ai-dev-team | while IFS= read -r f; do
        if [ -n "$(git status --porcelain --untracked-files=all -- "$f")" ]; then
          printf 'pause.sh: %s changed here since the pause, left as it is (the paused copy: git show %s:%s)\n' "$f" "$main" "$f" >&2
        elif git cat-file -e "$main:$f" 2>/dev/null; then
          git restore --source="$main" --worktree -- "$f" || exit 4
        else
          rm -f -- "$f"
        fi
      done || exit 4
    elif git merge-base --is-ancestor "$base" HEAD; then
      # the branch moved on since the pause: replay the paused work on top, as uncommitted changes
      if ! out=$(git cherry-pick --no-commit "$main" 2>&1); then
        conflicts=$(git diff --name-only --diff-filter=U)
        if [ -n "$conflicts" ]; then
          printf 'pause.sh: the paused work conflicts with commits made since; resolve these files:\n%s\n' "$conflicts" >&2
          exit 3
        fi
        printf '%s\n' "$out" >&2
        case $out in
          *"would be overwritten"*) die "files here (above) would be overwritten by the paused work: commit or set them aside first, then restore" 2 ;;
          *) die "git could not replay the paused work (above)" 4 ;;
        esac
      fi
      git reset --quiet
    else
      die "the pause was taken on $(git rev-parse --short "$base"), which this branch does not contain: pull first" 3
    fi
    printf 'pause.sh: restored %s into %s\n' "$branch" "$root"
    git log -1 --format=%b "$main" | while IFS= read -r line; do
      # "worktree <path> <branch>": a branch name has no space, a path may
      case $line in "worktree "*" "*) ;; *) continue ;; esac
      line=${line#worktree }
      wb=${line##* }
      rel=${line% *}
      ref="refs/ai-dev-team-pause/$branch/wt/$wb"
      git rev-parse --verify --quiet "$ref" >/dev/null || { printf 'pause.sh: worktree %s: its pause is missing\n' "$wb" >&2; continue; }
      path="$root/$rel"
      if [ -e "$path" ]; then
        printf 'pause.sh: worktree %s: %s already exists, left as it is\n' "$wb" "$path" >&2
        continue
      fi
      if git rev-parse --verify --quiet "refs/heads/$wb" >/dev/null; then
        [ "$(git rev-parse "refs/heads/$wb")" = "$(pause_base "$ref")" ] ||
          { printf 'pause.sh: worktree %s: the local branch differs from the paused one, left as it is\n' "$wb" >&2; continue; }
        git worktree add --quiet "$path" "$wb" || continue
      else
        git worktree add --quiet -b "$wb" "$path" "$(pause_base "$ref")" || continue
      fi
      git -C "$path" restore --source="$ref" --worktree -- . && printf 'pause.sh: restored worktree %s at %s\n' "$wb" "$path"
    done
    ;;
  drop)
    fetch_pause
    refs=$(pause_refs)
    on_remote=""
    if [ -n "$remote" ]; then
      # only the pause branches the remote still has: deleting one it lost already would fail the whole push
      listed=$(git ls-remote --heads "$remote" "refs/heads/$prefix/*") ||
        die "cannot reach $remote to delete the pause branches; nothing was dropped" 4
      on_remote=$(printf '%s\n' "$listed" | awk 'NF {print $2}')
    fi
    [ -n "$refs$on_remote" ] || exit 1
    failed=0
    if [ -n "$on_remote" ]; then
      git push --quiet "$remote" --delete $on_remote || failed=1
    fi
    for ref in $refs; do git update-ref -d "$ref"; done
    [ "$failed" = 0 ] || die "deleting the pause branches on $remote failed (removed here; drop again to retry there)" 4
    printf 'pause.sh: dropped the pause of %s\n' "$branch"
    ;;
  *)
    sed -n '2,/^set -u$/p' "$self" | sed '$d' >&2
    exit 64
    ;;
esac
