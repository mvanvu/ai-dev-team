#!/usr/bin/env bash
# pause.sh: commits a paused run's unfinished work on the branches in use, for /ai-dev-team:pause --commit and --push
# (--push commits too).
# A plain pause changes nothing in git; the work stays in the checkouts and /ai-dev-team:continue goes on from there.
#
#   pause.sh commit    each checkout with uncommitted work (the main one and every worktree on a branch) gets one
#                      `ai-dev-team pause:` commit on its own branch (staged, unstaged and untracked files,
#                      .gitignore respected); the files stay as they are and the index matches the new commit
#   pause.sh push      the same commits, then the current branch goes to the remote (no force), its unpushed commits
#                      included; worktree branches stay local; a rejected push commits nothing
# A worktree whose folder was deleted (`prunable`) is skipped and named on stderr.
#
# Exit codes: 0 done, 1 nothing to do (no uncommitted work; for push, no unpushed work either), 2 refused (a secret
# file, a detached HEAD, no git user identity, no remote for push), 4 git or the push failed.
set -u

die() { printf 'pause.sh: %s\n' "$1" >&2; exit "${2:-4}"; }
root=$(git rev-parse --show-toplevel 2>/dev/null) || die "not inside a git repository" 2
cd "$root" || exit 4
branch=$(git symbolic-ref --quiet --short HEAD) || die "HEAD is detached: switch to the run's branch first" 2
remote=$(git config "branch.$branch.remote" 2>/dev/null || true)
[ -n "$remote" ] || remote=$(git remote | head -n 1)
# files a pause commit never carries, even when no .gitignore leaves them out
SECRET='(^|/)(\.env(\.[^/]*)?|id_rsa[^/]*|id_ed25519[^/]*|id_ecdsa[^/]*|credentials\.json|service-account[^/]*\.json|[^/]*\.(pem|key|p12|pfx|jks|keystore))$'
SECRET_OK='(^|/)\.env\.(example|sample|template|dist)$'

# one commit holding the checkout at $1 exactly as it is, on top of its HEAD; prints its id
snapshot() {
  local dir=$1 index head tree secrets
  head=$(git -C "$dir" rev-parse HEAD) || return 4
  index=$(mktemp)
  # a private index: nothing in the checkout moves before every commit is ready (and, with --push, pushed)
  GIT_INDEX_FILE=$index git -C "$dir" read-tree HEAD || { rm -f "$index"; return 4; }
  GIT_INDEX_FILE=$index git -C "$dir" -c advice.addEmbeddedRepo=false add -A . || { rm -f "$index"; return 4; }
  # `add -A` records a worktree or repository inside the checkout as a submodule link when this clone does not ignore
  # it; a pulled link leaves an empty folder where the worktree was, so new links are dropped (worktrees get their own
  # commits)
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
  git -C "$dir" commit-tree "$tree" -p "$head" -m "ai-dev-team pause: $2"
}

# the checkout at $1 has commits the remote has on no ref
unpushed() {
  [ -n "$remote" ] && [ -z "$(git -C "$1" for-each-ref --contains HEAD --count=1 "refs/remotes/$remote/")" ]
}

# "<path>\t<branch>" of every worktree on a branch; a worktree whose folder is gone is named on stderr and skipped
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

case ${1-} in
  commit) push=0 ;;
  push) push=1 ;;
  *) die "usage: pause.sh commit | push" 2 ;;
esac
[ "$push" -eq 0 ] || [ -n "$remote" ] || die "no remote to push to" 2
git var GIT_COMMITTER_IDENT >/dev/null 2>&1 ||
  die "git has no user identity here: set user.name and user.email (git config), then pause again" 2
stamp=$(date -u +%Y-%m-%dT%H:%MZ)
# every checkout is committed in memory (and checked for secrets) before anything is pushed or moved
dirs=() names=() heads=() snaps=() pushes=()
while IFS=$'\t' read -r wt wb; do
  [ "$wt" = "$root" ] && continue
  dirs+=("$wt"); names+=("$wb")
done < <(list_worktrees)
dirs+=("$root"); names+=("$branch")
i=0 work=0 last=$((${#dirs[@]} - 1))
while [ "$i" -lt "${#dirs[@]}" ]; do
  heads[i]=$(git -C "${dirs[i]}" rev-parse HEAD) || exit 4
  snaps[i]=$(snapshot "${dirs[i]}" "WIP ${names[i]} at $stamp") || exit $?
  [ "$(git rev-parse "${snaps[i]}^{tree}")" != "$(git rev-parse "${heads[i]}^{tree}")" ] && work=1 || snaps[i]=""
  i=$((i + 1))
done
if [ "$push" -eq 1 ]; then
  # only the current branch goes out; worktree branches stay local
  if [ -n "${snaps[last]}" ]; then pushes=("${snaps[last]}:refs/heads/$branch")
  elif unpushed "$root"; then pushes=("${heads[last]}:refs/heads/$branch")
  fi
fi
[ "$work" -eq 1 ] || [ "${#pushes[@]}" -gt 0 ] || { printf 'pause.sh: nothing to commit or push\n'; exit 1; }
if [ "${#pushes[@]}" -gt 0 ]; then
  # pushed before any branch moves here: a rejected push commits nothing
  git push --quiet "$remote" "${pushes[@]}" || die "push to $remote failed: nothing was committed" 4
fi
i=0
while [ "$i" -lt "${#dirs[@]}" ]; do
  if [ -n "${snaps[i]}" ]; then
    git -C "${dirs[i]}" update-ref "refs/heads/${names[i]}" "${snaps[i]}" "${heads[i]}" || exit 4
    git -C "${dirs[i]}" reset --quiet || exit 4
    printf 'pause.sh: committed %s on %s\n' "$(git rev-parse --short "${snaps[i]}")" "${names[i]}"
  fi
  i=$((i + 1))
done
[ "${#pushes[@]}" -gt 0 ] && printf 'pause.sh: pushed %s to %s\n' "$branch" "$remote"
exit 0
