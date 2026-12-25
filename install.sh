#!/usr/bin/env bash
# Installs or updates the ai-dev-team plugin for the current user, and the ai-dev-team launcher.
#
#   curl -fsSL https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.sh | bash
#   bash install.sh --uninstall [--purge]
#
# User level only, safe to run again: a second run updates the marketplace and the plugin and changes nothing else.
# 1. Claude Code: installed with its official installer when `claude` is missing.
# 2. The `mvanvu` marketplace and the `ai-dev-team` plugin (user scope): added and installed, or updated.
# 3. `~/.local/bin/ai-dev-team`: a link to the launcher in the marketplace copy, so plugin updates update it too.
# 4. `~/.local/bin` on PATH: one marked block in ~/.bashrc, ~/.bash_profile and ~/.zshrc (those that exist, and the
#    login shell's) when it is not.
# --uninstall removes 3, 4 and the plugin; the accounts' logins stay unless --purge. Windows: install.ps1.
#
# Test seams: TEAM_INSTALL_CLAUDE (the claude command), TEAM_INSTALL_NO_CLAUDE_INSTALL=1 (never fetch Claude Code).
set -euo pipefail
umask 022

MARKET=mvanvu
SOURCE=mvanvu/ai-dev-team
PLUGIN=ai-dev-team@mvanvu
BIN_DIR="$HOME/.local/bin"
LINK="$BIN_DIR/ai-dev-team"
CONFIG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
LAUNCHER="$CONFIG/plugins/marketplaces/$MARKET/scripts/ai-dev-team"
ACCOUNTS="${XDG_STATE_HOME:-$HOME/.local/state}/ai-dev-team/accounts"
BEGIN='# >>> ai-dev-team >>>'
END='# <<< ai-dev-team <<<'
CLAUDE="${TEAM_INSTALL_CLAUDE:-claude}"
# the PATH the user's shells start with: step 1 adds ~/.local/bin to this script's own, which says nothing of theirs
USER_PATH=$PATH

say() { printf 'ai-dev-team: %s\n' "$1"; }
die() { printf 'ai-dev-team: %s\n' "$1" >&2; exit 1; }

# the shell start files that exist, and (with create) the login shell's even when missing: a new Mac has no ~/.zshrc
# yet, maybe only an old ~/.bashrc its zsh never reads
rc_files() {
  local f own=
  if [ "${1-}" = create ]; then
    case ${SHELL##*/} in zsh) own="$HOME/.zshrc" ;; *) own="$HOME/.bashrc" ;; esac
  fi
  for f in "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.zshrc"; do
    if [ -f "$f" ]; then
      printf '%s\n' "$f"
    elif [ "$f" = "$own" ]; then
      : >>"$f" && printf '%s\n' "$f"
    fi
  done
  return 0
}

drop_block() { # remove our marked block from a shell file
  local tmp
  grep -qF "$BEGIN" "$1" || return 0
  tmp=$(mktemp)
  awk -v b="$BEGIN" -v e="$END" '$0 == b { skip = 1; next } $0 == e { skip = 0; next } !skip' "$1" >"$tmp"
  cat "$tmp" >"$1" && rm -f "$tmp"
}

uninstall() {
  if [ -L "$LINK" ]; then rm -f "$LINK" && say "removed $LINK"; fi
  local f
  while IFS= read -r f; do drop_block "$f"; done < <(rc_files)
  if command -v "$CLAUDE" >/dev/null 2>&1; then
    "$CLAUDE" plugin uninstall "$PLUGIN" >/dev/null 2>&1 && say "uninstalled $PLUGIN" || true
  fi
  if [ "${1-}" = --purge ]; then
    rm -rf -- "$ACCOUNTS" && say "deleted the accounts' logins ($ACCOUNTS)"
  elif [ -d "$ACCOUNTS" ]; then
    say "kept the accounts' logins in $ACCOUNTS (--purge deletes them)"
  fi
  exit 0
}

case ${1-} in
  --uninstall) uninstall "${2-}" ;;
  -h | --help) sed -n '2,15p' "$0" 2>/dev/null || true; exit 0 ;;
  '') ;;
  *) die "unknown option $1 (use --uninstall [--purge])" ;;
esac

command -v git >/dev/null 2>&1 || die "git is needed; install it first"

# only a start tells a Python from a version manager's shim that has none to run; stdin may be this script (curl | bash)
answers() {
  [ "$("$@" -I -S -c 'import sys; sys.version_info >= (3, 9) and sys.platform not in ("cygwin", "msys") and sys.stdout.write("ok")' 2>/dev/null </dev/null)" = ok ]
}
has_python() {
  local name py
  for name in python3 python; do
    py=$(command -v "$name") || continue
    # without the developer tools this one of macOS opens a dialog that offers to install them
    [ "$py" = /usr/bin/python3 ] && [ -x /usr/bin/xcode-select ] && ! /usr/bin/xcode-select -p >/dev/null 2>&1 && continue
    answers "$py" && return 0
  done
  command -v py >/dev/null 2>&1 && answers py -3
}
has_python || die "Python 3.9 or later is needed; install it first"

# 1. Claude Code
if ! command -v "$CLAUDE" >/dev/null 2>&1; then
  [ "${TEAM_INSTALL_NO_CLAUDE_INSTALL:-}" = 1 ] && die "claude is not installed"
  command -v curl >/dev/null 2>&1 || die "curl is needed to install Claude Code"
  say "installing Claude Code with its official installer"
  curl -fsSL https://claude.ai/install.sh | bash
  export PATH="$BIN_DIR:$PATH"
  command -v "$CLAUDE" >/dev/null 2>&1 || die "Claude Code did not install; see https://code.claude.com/docs"
fi

# 2. marketplace and plugin
if "$CLAUDE" plugin marketplace list 2>/dev/null | grep -qw "$MARKET"; then
  "$CLAUDE" plugin marketplace update "$MARKET" >/dev/null || die "could not update the $MARKET marketplace"
  say "updated the $MARKET marketplace"
else
  "$CLAUDE" plugin marketplace add "$SOURCE" >/dev/null || die "could not add the $MARKET marketplace ($SOURCE)"
  say "added the $MARKET marketplace"
fi
if "$CLAUDE" plugin list 2>/dev/null | grep -qF "$PLUGIN"; then
  "$CLAUDE" plugin update "$PLUGIN" >/dev/null || die "could not update $PLUGIN"
  say "updated $PLUGIN"
else
  "$CLAUDE" plugin install "$PLUGIN" --scope user >/dev/null || die "could not install $PLUGIN"
  say "installed $PLUGIN"
fi

# 3. the launcher: in the marketplace's install location (a folder marketplace stays where it is, not copied)
# read with sed, not the plugin's tool: the tool is what this lookup locates (one level of nested objects, as Claude
# Code writes the file)
LOC=$(tr -d '\n' <"$CONFIG/plugins/known_marketplaces.json" 2>/dev/null |
  sed -nE "s/.*\"$MARKET\" *: *\{([^{}]|\{[^{}]*\})*\"installLocation\" *: *\"([^\"]*)\".*/\2/p" || true)
if [ -n "$LOC" ] && [ -f "$LOC/scripts/ai-dev-team" ]; then LAUNCHER="$LOC/scripts/ai-dev-team"; fi
[ -f "$LAUNCHER" ] || die "the launcher is missing from the marketplace copy: $LAUNCHER"
chmod +x "$LAUNCHER" 2>/dev/null || true
mkdir -p "$BIN_DIR"
if [ -e "$LINK" ] && [ ! -L "$LINK" ]; then
  die "$LINK exists and is not a link this installer made; move it away and run again"
fi
ln -sfn "$LAUNCHER" "$LINK"
# a `team-claude` link this installer made points at no launcher: removed
OLD_LINK="$BIN_DIR/team-claude"
case $(readlink "$OLD_LINK" 2>/dev/null) in */plugins/marketplaces/*/scripts/team-claude) rm -f -- "$OLD_LINK" ;; esac
say "ai-dev-team → $LAUNCHER"

# 4. PATH
case ":$USER_PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    while IFS= read -r f; do
      grep -qF "$BEGIN" "$f" && continue
      printf '\n%s\nexport PATH="$HOME/.local/bin:$PATH"\n%s\n' "$BEGIN" "$END" >>"$f"
      say "added ~/.local/bin to PATH in $f (open a new terminal)"
    done < <(rc_files create)
    ;;
esac

cat <<EOF

Done. Start Claude Code with:   ai-dev-team            (or: ai-dev-team --account <name>)
Add another Claude account:     ai-dev-team login [<name>]   (named by its Claude e-mail when no name is given)
In a session:                   /ai-dev-team:account list | <name> | auto on|off
Running sessions: type /reload-plugins when no agent runs.
EOF
