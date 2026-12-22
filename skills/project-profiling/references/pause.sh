#!/usr/bin/env bash
# pause.sh: commits a paused run's unfinished work on the branches in use, for /ai-dev-team:pause --commit and --push
# (--push commits too).
# A plain pause changes nothing in git; the work stays in the checkouts and /ai-dev-team:continue goes on from there.
#
#   pause.sh commit    each checkout with uncommitted work (the main one and every worktree on a branch) gets one
#                      `ai-dev-team pause:` commit on its own branch (staged, unstaged and untracked files,
#                      .gitignore respected); the files stay as they are and the index matches the new commit; a
#                      submodule folder behind the commit its branch records is named on stderr and not committed
#   pause.sh push [<branch>...]   the same commits in the main checkout and the named branches' worktrees (no other);
#                      each named branch is merged into the active one (--no-ff), which is pushed (no force); then the
#                      named branches, their worktrees and remote copies go, unless that would lose a commit or a file
# A worktree whose folder was deleted (`prunable`) is skipped and named on stderr.
#
# Exit codes: 0 done, 1 nothing to do (no uncommitted work; for push, no unpushed work and no named branch either),
# 2 refused (the message says what to fix), 3 a merge conflict, 4 git or the push failed, 5 pushed, but a clean-up step
# failed. After 2, 3 or 4 nothing is deleted, and commits and merges already made stay local; the same push carries on.
set -u

die() { printf 'pause.sh: %s\n' "$1" >&2; exit "${2:-4}"; }
root=$(git rev-parse --show-toplevel 2>/dev/null) || die "not inside a git repository" 2
cd "$root" || exit 4
branch=$(git symbolic-ref --quiet --short HEAD) || die "HEAD is detached: switch to the run's branch first" 2
remote=$(git config "branch.$branch.remote" 2>/dev/null || true)
case $remote in ""|.) remote=$(git remote | head -n 1) ;; esac
# files a pause commit never carries, even when no .gitignore leaves them out
SECRET='(^|/)(\.env(\.[^/]*)?|id_rsa[^/]*|id_ed25519[^/]*|id_ecdsa[^/]*|credentials\.json|service-account[^/]*\.json|[^/]*\.(pem|key|p12|pfx|jks|keystore))$'
SECRET_OK='(^|/)\.env\.(example|sample|template|dist)$'

# NUL-separated paths in, the ones that look like secrets out; never the paths the user let through (pauseAllow)
secret_paths() {
  local allowed
  allowed=$(git config --get-all ai-dev-team.pauseAllow)
  # LC_ALL=C: elsewhere grep takes a name that is not UTF-8 for binary data and prints no path
  tr '\0' '\n' | LC_ALL=C grep -E "$SECRET" | LC_ALL=C grep -vE "$SECRET_OK" | LC_ALL=C grep -vxF -- "${allowed:-//}" | sort -u
}

refuse_secrets() {
  printf 'pause.sh: %s files that look like secrets:\n%s\n%s\n' "$1" "$2" \
    "$3; for a file the user says is no secret: git config --add ai-dev-team.pauseAllow <path>" >&2
}

# one commit holding the checkout at $1 exactly as it is, on top of its HEAD; prints its id
snapshot() {
  local dir=$1 index head tree secrets
  head=$(git -C "$dir" rev-parse HEAD) || return 4
  index=$(mktemp)
  # a private index: nothing in the checkout moves before every commit is ready
  GIT_INDEX_FILE=$index git -C "$dir" read-tree HEAD || { rm -f "$index"; return 4; }
  GIT_INDEX_FILE=$index git -C "$dir" -c advice.addEmbeddedRepo=false add -A . || { rm -f "$index"; return 4; }
  # `add -A` records a worktree or repository inside the checkout as a submodule link when this clone does not ignore
  # it; a pulled link leaves an empty folder where the worktree was, so new links are dropped (worktrees get their own
  # commits)
  GIT_INDEX_FILE=$index git -C "$dir" diff --cached --raw --no-renames --diff-filter=A HEAD |
    awk -F '\t' '$1 ~ /^:000000 160000 / {print $2}' |
    while IFS= read -r link; do GIT_INDEX_FILE=$index git -C "$dir" update-index --force-remove -- "$link" || exit 4; done ||
    { rm -f "$index"; return 4; }
  drop_stale_links "$dir" "$index" || { rm -f "$index"; return 4; }
  [ "$push" -eq 0 ] || drop_setup_links "$dir" "$index" || { set -- $?; rm -f "$index"; return "$1"; }
  secrets=$(GIT_INDEX_FILE=$index git -C "$dir" diff --cached --name-only -z --no-renames --diff-filter=AMT HEAD | secret_paths)
  if [ -n "$secrets" ]; then
    rm -f "$index"
    refuse_secrets "$dir holds" "$secrets" "Take them out (or add them to .gitignore) and pause again"
    return 2
  fi
  tree=$(GIT_INDEX_FILE=$index git -C "$dir" write-tree) || { rm -f "$index"; return 4; }
  rm -f "$index"
  git -C "$dir" commit-tree "$tree" -p "$head" -m "ai-dev-team pause: $2"
}

# the absolute path $1 without `.` and `..`, by its text alone
plain_path() (
  set -f
  IFS=/ out=""
  for part in $1; do
    case $part in ""|.) ;; ..) out=${out%/*} ;; *) out=$out/$part ;; esac
  done
  printf '%s\n' "${out:-/}"
)

# the same with the links in its folders followed as far as those exist; the last part is not followed (macOS has no
# `readlink -f`)
real_path() {
  local up=${1%/*} rest=${1##*/} real
  until real=$(CDPATH= cd -P -- "${up:-/}" 2>/dev/null && pwd -P); do
    rest=${up##*/}/$rest up=${up%/*}
  done
  plain_path "$real/$rest"
}

# a link with the text $3 at $2 in the checkout $1 leads into the main checkout and not back into $1, which can lie in it;
# the plain path goes first: a file reached through a setup link in $1 is still named inside $1
into_main() {
  local own target=$3 at
  own=$(real_dir "$1" 2>/dev/null) || own=$1
  case $target in /*) ;; *) at=$own/$2 target=${at%/*}/$target ;; esac
  for at in "$(plain_path "$target")" "$(real_path "$target")"; do
    case $at in
      "$own"|"$own"/*) return 1 ;;
      "$root"|"$root"/*) return 0 ;;
    esac
  done
  return 1
}

# $2 in the worktree $1 is a link into the main checkout (dependencies or a submodule linked at its setup): pushed, it
# would put a path of this machine in place of the real folder
setup_link() {
  [ "$1" != "$root" ] && [ -L "$1/$2" ] || return 1
  into_main "$1" "$2" "$(readlink "$1/$2")"
}

under_setup_link() {
  local up=$2
  while [ "$up" != "${up%/*}" ]; do
    up=${up%/*}
    setup_link "$1" "$up" && return 0
  done
  return 1
}

index_entry_from() { GIT_INDEX_FILE=$1 git -C "$2" reset --quiet "$3" -- ":(literal)$4"; }

# A merge or pull moves a submodule's link but not its folder, so `add -A` would record the older commit again: a
# folder $2 at a commit $3 the checkout $1 recorded before is behind, not changed
recorded_before() {
  git -C "$1" log --format= --raw --no-abbrev --full-history -m HEAD -- ":(literal)$2" | grep -q " $3 "
}

drop_stale_links() {
  local dir=$1 index=$2 meta path new
  while IFS= read -r -d '' meta && IFS= read -r -d '' path; do
    case $meta in ":160000 160000 "*) ;; *) continue ;; esac
    new=${meta% *} new=${new##* }
    recorded_before "$dir" "$path" "$new" || continue
    index_entry_from "$index" "$dir" HEAD "$path" || return 4
    printf 'pause.sh: %s: submodule folder %s is at an older commit than the branch, not committed (git submodule update moves it; if the older commit is intended, commit it yourself)\n' "$dir" "$path" >&2
  done < <(GIT_INDEX_FILE=$index git -C "$dir" diff --cached --raw -z --no-abbrev --no-renames HEAD)
}

# whether the branch in $1 itself changed $3 to anything but the link the index $2 holds, or left the active branch at two
# commits that disagree on it: then no commit tells what belongs there
unclear_path() {
  local dir=$1 index=$2 base=$4 commit
  local path=":(literal)$3"
  while IFS= read -r commit; do
    git -C "$dir" diff --quiet "$base" "$commit" -- "$path" || return 0
  done < <(git -C "$dir" merge-base --all HEAD "refs/heads/$branch")
  while IFS= read -r commit; do
    GIT_INDEX_FILE=$index git -C "$dir" diff --cached --quiet "$commit" -- "$path" && continue
    # -c: a merge that only took over a parent's version changed nothing itself
    [ -z "$(git -C "$dir" diff-tree -c -r --root --no-commit-id --name-only "$commit" -- "$path")" ] || return 0
  done < <(git -C "$dir" rev-list --full-history HEAD "^refs/heads/$branch" -- "$path")
  return 1
}

# also takes out a link the branch committed before: the path gets back what the active branch had when last taken in
drop_setup_links() {
  local dir=$1 index=$2 path base from
  [ "$dir" != "$root" ] || return 0
  base=$(git -C "$dir" merge-base HEAD "refs/heads/$branch") || return 0
  while IFS= read -r -d '' path; do
    setup_link "$dir" "$path" || continue
    from=HEAD
    if GIT_INDEX_FILE=$index git -C "$dir" diff --cached --quiet HEAD -- ":(literal)$path"; then
      from=$base
      if unclear_path "$dir" "$index" "$path" "$base"; then
        printf 'pause.sh: %s: %s is committed as a link into the main checkout, and the commits leave open which content belongs there: put it in place of the link (git log has the versions) and commit it in that worktree, then push again; nothing was changed\n' "$dir" "$path" >&2
        return 2
      fi
    fi
    index_entry_from "$index" "$dir" "$from" "$path" || return 4
  done < <(GIT_INDEX_FILE=$index git -C "$dir" diff --cached --name-only -z --no-renames --diff-filter=AT "$base")
}

# "<path>\t<branch>" of every worktree on a branch (with `all`, also of those on none); a worktree whose folder is gone is
# named on stderr and skipped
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
          elif [ -n "$wb${1-}" ]; then
            printf '%s\t%s\n' "$wt" "$wb"
          fi
        fi
        wt="" ;;
    esac
  done < <(git worktree list --porcelain; echo)
}

say() { printf 'pause.sh: %s\n' "$1"; }

real_dir() { (CDPATH= cd -- "$1" && pwd -P); }

contained() { git merge-base --is-ancestor "$1" "$2" 2>/dev/null; }

# a folder whose .git file is gone answers for the repository around it, so git -C there would act on the main checkout
is_checkout() { [ "$(git -C "$1" rev-parse --show-toplevel 2>/dev/null)" = "$1" ]; }

worktree_of() {
  git worktree list --porcelain | awk -v ref="branch refs/heads/$1" '/^worktree /{w = substr($0, 10)} $0 == ref {print w; exit}'
}

remote_tip() { printf '%s\n' "$remote_heads" | awk -F '\t' -v ref="refs/heads/$1" '$2 == ref {print $1}'; }

brief() { awk 'NR <= 10 {printf "%s%s", (NR > 1 ? ", " : ""), $0} END {if (NR > 10) printf " and %d more", NR - 10}'; }

in_progress() {
  local dir state
  dir=$(git -C "$1" rev-parse --absolute-git-dir) || return 0
  for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply; do
    [ -e "$dir/$state" ] && return 0
  done
  [ -n "$(git -C "$1" ls-files --unmerged | head -n 1)" ]
}

# `git merge` silently replaces git-ignored files: prints the untracked and ignored ones the merge of $1 would write over
overwritten() {
  local path up tree magic=literal
  local range=(--diff-filter=AMT "HEAD...$1")
  [ "$(git config --bool core.ignorecase)" = true ] && magic=literal,icase
  # the merge's own result where git can compute it (2.38+), else what the branch changed since the merge base
  tree=$(git merge-tree --write-tree HEAD "$1" 2>/dev/null | head -n 1)
  [ -n "$tree" ] && range=(--diff-filter=A HEAD "$tree")
  while IFS= read -r -d '' path; do
    if [ -e "$path" ] || [ -L "$path" ]; then
      git -c core.quotePath=false ls-files --others -- ":($magic)$path"
    fi
    up=$path
    while [ "$up" != "${up%/*}" ]; do
      up=${up%/*}
      if [ -L "$up" ] || { [ -e "$up" ] && [ ! -d "$up" ]; }; then
        git -c core.quotePath=false ls-files --others -- ":($magic)$up"
      fi
    done
  done < <(git diff --name-only -z --no-renames "${range[@]}") | sort -u
}

# git lists the worktree of a branch in a rebase or bisect as on no branch
moving() {
  grep -lxF -e "refs/heads/$1" -e "$1" "$common"/worktrees/*/rebase-merge/head-name \
    "$common"/worktrees/*/rebase-apply/head-name "$common"/worktrees/*/BISECT_START 2>/dev/null | grep -q .
}

# `git ls-remote` lines in, "^<id>" out for each commit the repository $1 has: git stops at an id it does not know
known_tips() {
  awk 'NF {print $1}' | GIT_NO_LAZY_FETCH=1 git -C "$1" cat-file --batch-check | awk '$2 == "commit" {print "^" $1}'
}

# 0: a remote of the submodule $1 has its commit $2; 1: it was made here and none has it; 2: cannot be told. Only the
# reflog proves the 1: a commit fetched by id, or cut off in a shallow clone, is on no remote-tracking branch either
submodule_commit() {
  local sub=$1 id=$2 name tips
  is_checkout "$sub" && git -C "$sub" cat-file -e "$id^{commit}" 2>/dev/null || return 2
  [ -z "$(git -C "$sub" for-each-ref --contains "$id" --count=1 refs/remotes/)" ] || return 0
  git -C "$sub" log -g --all --format='%H %gs' |
    grep -E "^$id (\$|commit|cherry-pick|revert|am:|[^:]*\((pick|reword|edit|squash|fixup|continue)\):|.*: Merge made)" >/dev/null || return 2
  for name in $(git -C "$sub" remote); do
    tips=$(git -C "$sub" ls-remote --heads --tags "$name") || return 2
    # no output: one of those tips holds it
    tips=$(printf '%s\n' "$tips" | known_tips "$sub" | git -C "$sub" rev-list -n 1 --stdin "$id") || return 2
    [ -n "$tips" ] || return 0
  done
  return 1
}

# refuses what the commit $2 of the checkout $1 (empty: a branch without one) adds since $3 and nobody else could use
check_links() {
  local dir=$1 meta path new sub text
  while IFS= read -r -d '' meta && IFS= read -r -d '' path; do
    new=${meta% *} new=${new##* }
    case $meta in
      *" 120000 "*)
        [ "$dir" != "$root" ] || continue
        text=$(git cat-file blob "$new")
        # a branch without a worktree is judged as one beside the main checkout, where a relative link leads from
        case $text in "$root"/*) ;; *) into_main "${dir:-$root.no-worktree}" "$path" "$text" || continue ;; esac
        die "$path is committed on a named branch as a link into this checkout: take it out of the branch, then push again; nothing was changed" 2 ;;
      *" 160000 "*)
        sub=${dir:-$root}/$path
        submodule_commit "$sub" "$new"
        case $? in
          1) die "submodule $sub: commit $new is on no branch or tag of its remote: push it there (or fetch there), then push again; nothing was changed" 2 ;;
          2) printf 'pause.sh: submodule %s: cannot tell whether its remote has commit %s; the push goes on, check it there\n' "$path" "$new" >&2 ;;
        esac ;;
    esac
  done < <(git diff --raw -z --no-abbrev --no-renames --diff-filter=AMT "$3" "$2")
}

merge_subject() { printf 'ai-dev-team pause: merge WIP %s into %s' "$1" "$branch"; }

# the merge an earlier push made of the branch $1
earlier_merge() { git log --first-parent --merges -n 1 --format=%h --fixed-strings --grep="$(merge_subject "$1")"; }

merge_branch() {
  local name=$1 ref=refs/heads/$1 files out
  if contained "$ref" HEAD; then
    out=$(git rev-list --first-parent --merges --parents HEAD | awk -v tip="$(git rev-parse "$ref")" '$3 == tip {print $1; exit}')
    [ -n "$out" ] && out=$(git rev-parse --short "$out") || out=$(earlier_merge "$name")
    if [ -n "$out" ]; then say "$name is already merged as $out"
    else say "$name is already in $branch, without a merge commit of its own"; fi
    return 0
  fi
  files=$(overwritten "$ref")
  [ -z "$files" ] ||
    die "$name not merged: it would write over local files git does not track; move them away, then push again: $(printf '%s\n' "$files" | brief)" 2
  # hooks and signing off: a commit-tree pause commit runs neither, and either can stop a merge nobody attends
  if out=$(git -c core.hooksPath=/dev/null -c commit.gpgSign=false merge --no-ff -m "$(merge_subject "$name")" "$ref" 2>&1); then
    say "merged $name as $(git rev-parse --short HEAD)"
    return 0
  fi
  files=$(git -c core.quotePath=false diff --name-only --diff-filter=U)
  if git rev-parse --quiet --verify MERGE_HEAD >/dev/null; then
    git merge --abort || die "merging $name stopped and could not be undone: $root is in the middle of that merge" 4
  fi
  [ -z "$files" ] || die "$name conflicts with $branch, nothing pushed or deleted: $(printf '%s\n' "$files" | brief)" 3
  die "$name not merged, nothing pushed or deleted: $out" 4
}

regenerable() {
  local path=${2%/}
  case ${path##*/} in
    *.pyc|*.tsbuildinfo|.eslintcache|.DS_Store) return 0 ;;
    node_modules|vendor|Pods|venv|.venv|target|build|dist|out|coverage|DerivedData|__pycache__|.next|.nuxt|.output|\
    .svelte-kit|.turbo|.vite|.parcel-cache|.angular|.expo|.dart_tool|.gradle|.tox|.nyc_output|.pytest_cache|\
    .mypy_cache|.ruff_cache)
      [ -d "$1/$path" ] || [ -L "$1/$path" ]; return ;;
  esac
  [ -f "$1/$path/CACHEDIR.TAG" ]
}

behind_submodule() {
  is_checkout "$1" && [ -z "$(git -C "$1" status --porcelain | head -n 1)" ] &&
    recorded_before "$2" "$3" "$(git -C "$1" rev-parse HEAD)"
}

# removes the worktree of $1, or keeps its folder on a detached HEAD; returns 1 when the branch has to stay with it
free_worktree() {
  local name=$1 wt entry path why list changes=() own=() links=()
  wt=$(worktree_of "$name")
  [ -n "$wt" ] || return 0
  if [ ! -d "$wt" ]; then
    why=$(git worktree remove "$wt" 2>&1) && return 0
    say "kept $name, its worktree $wt is gone from disk but registered: $why"
    return 1
  fi
  is_checkout "$wt" || { say "kept $name and $wt: that folder is no usable worktree"; return 1; }
  if [ -e "$(git -C "$wt" rev-parse --absolute-git-dir)/locked" ]; then
    say "kept $name and $wt: the worktree is locked"
    return 1
  fi
  # git status fails while a submodule's path is a link; the empty folder keeps a later `add -A` from recording a deletion
  while IFS= read -r -d '' entry; do
    case $entry in "160000 "*) path=${entry#*$'\t'} ;; *) continue ;; esac
    if setup_link "$wt" "$path"; then rm -f -- "${wt:?}/${path:?}" && mkdir -- "$wt/$path"; fi
  done < <(git -C "$wt" ls-files --stage -z)
  list=$(mktemp)
  if ! git -C "$wt" status --porcelain -z --untracked-files=all --ignored=matching --ignore-submodules=none >"$list"; then
    rm -f "$list"
    say "kept $name and $wt: git status failed there"
    return 1
  fi
  while IFS= read -r -d '' entry; do
    path=${entry#???}
    if setup_link "$wt" "$path"; then links+=("$path"); continue; fi
    case $entry in
      ' D '*) under_setup_link "$wt" "$path" || changes+=("$path") ;;
      '!! '*) regenerable "$wt" "$path" || own+=("$path") ;;
      *) behind_submodule "$wt/$path" "$wt" "$path" || changes+=("$path") ;;
    esac
  done <"$list"
  rm -f "$list"
  if [ "${#changes[@]}" -gt 0 ]; then
    say "kept $name and $wt, changed after the pause commit: $(printf '%s\n' "${changes[@]}" | brief)"
    return 1
  fi
  if [ "${#own[@]}" -gt 0 ]; then
    why="it holds git-ignored files: $(printf '%s\n' "${own[@]}" | brief)"
  else
    for path in ${links[@]+"${links[@]}"}; do rm -f -- "${wt:?}/${path:?}"; done
    # brings back what those links replaced, or git calls it a change; without -f no file is written over
    git -C "$wt" checkout-index --all --quiet
    why=$(git worktree remove "$wt" 2>&1) && return 0
  fi
  # every commit of the clean checkout is in the pushed one, so its branch can go without it
  if is_checkout "$wt" && ! git -C "$wt" -c core.hooksPath=/dev/null checkout --quiet --detach; then
    say "kept $name and $wt: $why"
    return 1
  fi
  say "kept folder $wt (on no branch now): $why"
}

# returns 1 when a step failed that the next push can finish; the local branch goes last, so that run still finds it
clean_up() {
  local name=$1 ref=refs/heads/$1 tip
  contained "$ref" "$pushed" || { say "kept $name: it got commits after its merge"; return 0; }
  free_worktree "$name" || return 0
  tip=$(remote_tip "$name")
  if [ -n "$tip" ] && contained "$tip" "$pushed"; then
    git -c core.hooksPath=/dev/null push --quiet --force-with-lease="$ref:$tip" "$remote" ":$ref" || return 1
    say "deleted $name on $remote"
  elif [ -n "$tip" ]; then
    say "kept $name on $remote: it has commits $branch lacks"
  fi
  contained "$ref" "$pushed" || { say "kept $name: it got commits after its merge"; return 0; }
  tip=$(git rev-parse --short "$ref")
  git branch --quiet -D -- "$name" || return 1
  say "deleted $name (was $tip)"
}

case ${1-} in
  commit) push=0 ;;
  push) push=1 ;;
  *) die "usage: pause.sh commit | push [<branch>...]" 2 ;;
esac
shift
[ "$push" -eq 0 ] || [ -n "$remote" ] || die "no remote to push to" 2
git var GIT_COMMITTER_IDENT >/dev/null 2>&1 ||
  die "git has no user identity here: set user.name and user.email (git config), then pause again" 2
merges=()
if [ "$push" -eq 1 ]; then
  common=$(real_dir "$(git rev-parse --git-common-dir)") || exit 4
  [ "$(real_dir "$(git rev-parse --git-dir)")" = "$common" ] ||
    die "this is a linked worktree: run push from the main checkout" 2
  for name in ${@+"$@"}; do
    if ! git show-ref --verify --quiet "refs/heads/$name"; then
      done_as=$(earlier_merge "$name")
      [ -n "$done_as" ] || die "no local branch $name, and no earlier push merged it" 2
      say "$name is already merged as $done_as and deleted"
      continue
    fi
    [ "$name" != "$branch" ] || die "$name is the active branch: name only the branches to merge into it" 2
    case " ${merges[*]-} " in *" $name "*) continue ;; esac
    merges+=("$name")
  done
  for name in "$branch" ${merges[@]+"${merges[@]}"}; do
    moving "$name" && die "$name is in the middle of a rebase or bisect: finish or abort it first; nothing was changed" 2
    wt=$(worktree_of "$name")
    [ -d "$wt" ] && is_checkout "$wt" && in_progress "$wt" &&
      die "$wt is in the middle of a merge or rebase: finish or abort it first" 2
  done
  remote_heads=$(git ls-remote --heads "$remote") || die "cannot read $remote: nothing was changed" 4
  tip=$(remote_tip "$branch")
  if [ -n "$tip" ]; then
    git fetch --quiet --no-recurse-submodules "$remote" "refs/heads/$branch" || die "fetch from $remote failed: nothing was changed" 4
    contained "$tip" HEAD || die "$remote has commits on $branch that are not here: pull them first; nothing was changed" 2
  fi
fi
stamp=$(date -u +%Y-%m-%dT%H:%MZ)
# every checkout is committed in memory (and checked for secrets) before any branch moves
dirs=() names=() heads=() snaps=()
while IFS=$'\t' read -r wt wb; do
  [ "$wt" = "$root" ] && continue
  # push touches only the run's own branches
  [ "$push" -eq 0 ] || case " ${merges[*]-} " in *" $wb "*) ;; *) continue ;; esac
  dirs+=("$wt"); names+=("$wb")
done < <(list_worktrees)
dirs+=("$root"); names+=("$branch")
i=0 work=0
while [ "$i" -lt "${#dirs[@]}" ]; do
  heads[i]=$(git -C "${dirs[i]}" rev-parse HEAD) || exit 4
  snaps[i]=$(snapshot "${dirs[i]}" "WIP ${names[i]} at $stamp") || exit $?
  [ "$(git rev-parse "${snaps[i]}^{tree}")" != "$(git rev-parse "${heads[i]}^{tree}")" ] && work=1 || snaps[i]=""
  i=$((i + 1))
done
if [ "$push" -eq 1 ]; then
  # everything the active branch gets, before any branch moves
  outgoing=() i=0
  while [ "$i" -lt "${#dirs[@]}" ]; do
    outgoing+=("${snaps[i]:-${heads[i]}}")
    [ "${dirs[i]}" = "$root" ] && from=${tip:-$(git hash-object -t tree /dev/null)} || from=$(git merge-base "${outgoing[i]}" HEAD) || from=""
    [ -z "$from" ] || check_links "${dirs[i]}" "${outgoing[i]}" "$from"
    i=$((i + 1))
  done
  for name in ${merges[@]+"${merges[@]}"}; do
    case " ${names[*]} " in *" $name "*) continue ;; esac
    outgoing+=("refs/heads/$name")
    from=$(git merge-base "refs/heads/$name" HEAD) && check_links "" "refs/heads/$name" "$from"
  done
  paths=$(mktemp)
  # not --remotes: a tracking ref may name a branch the remote deleted, whose commits would go out again
  printf '%s\n' "$remote_heads" | known_tips "$root" |
    git log --format= --name-only -z -c --no-renames --diff-filter=AMT --stdin "${outgoing[@]}" -- >"$paths" ||
    { rm -f "$paths"; die "cannot list the commits to push: nothing was changed" 4; }
  secrets=$(secret_paths <"$paths")
  rm -f "$paths"
  [ -z "$secrets" ] || {
    refuse_secrets "commits not pushed yet hold" "$secrets" "Taking a file out now leaves it in those commits: rewrite them without it (git fetch first, in case $remote has them already) and pause again"
    exit 2
  }
fi
if [ "$work" -eq 0 ] && { [ "$push" -eq 0 ] || { [ "$#" -eq 0 ] && [ "$tip" = "$(git rev-parse HEAD)" ]; }; }; then
  say "nothing to commit or push"
  exit 1
fi
i=0
while [ "$i" -lt "${#dirs[@]}" ]; do
  if [ -n "${snaps[i]}" ]; then
    git -C "${dirs[i]}" update-ref "refs/heads/${names[i]}" "${snaps[i]}" "${heads[i]}" || exit 4
    git -C "${dirs[i]}" reset --quiet || exit 4
    say "committed $(git rev-parse --short "${snaps[i]}") on ${names[i]}"
  fi
  i=$((i + 1))
done
[ "$push" -eq 1 ] || exit 0

for name in ${merges[@]+"${merges[@]}"}; do merge_branch "$name"; done
pushed=$(git rev-parse HEAD) || exit 4
if [ "$tip" != "$pushed" ]; then
  git push --quiet "$remote" "$pushed:refs/heads/$branch" ||
    die "push to $remote failed: nothing was deleted, the commits and merges stay local; the same push carries on" 4
  say "pushed $branch to $remote"
fi
left=0
if [ "${#merges[@]}" -gt 0 ]; then
  remote_heads=$(git ls-remote --heads "$remote") || die "$branch is pushed, but $remote cannot be read: the clean-up is left, push again" 5
  for name in "${merges[@]}"; do clean_up "$name" || left=1; done
fi
while IFS=$'\t' read -r wt name; do
  case " $branch ${merges[*]-} " in *" ${name:-/} "*) continue ;; esac
  note=""
  [ -z "$(git -C "$wt" status --porcelain 2>/dev/null | head -n 1)" ] || note=", with uncommitted changes"
  if [ -z "$name" ]; then
    contained "$(git -C "$wt" rev-parse HEAD)" "$pushed" || note="$note, with commits $branch lacks"
    [ -n "$note" ] || continue
  fi
  say "left local: ${name:-a worktree on no branch} ($wt)$note"
done < <(list_worktrees all 2>/dev/null)
[ "$left" -eq 0 ] || die "$branch is pushed, but part of the clean-up failed: push again" 5
exit 0
