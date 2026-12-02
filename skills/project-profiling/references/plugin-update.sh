#!/usr/bin/env bash
# Compares the installed plugin with its marketplace's newest version and updates it.
#
# Usage: $TEAM_BIN/plugin-update.sh version                     one line: installed and upstream versions, and the
#                                                               update command when a newer one exists
#        $TEAM_BIN/plugin-update.sh update [--force]            download the newest version into the plugin cache
#                                                               (`claude plugin marketplace update` + `plugin update`);
#                                                               skipped when ~/.local/state/ai-dev-team/plugin-update says
#                                                               off (unless --force) or the plugin runs from a checkout.
#                                                               The running session loads it only after /reload-plugins.
#        $TEAM_BIN/plugin-update.sh hook start|end              the SessionStart / SessionEnd hook (end detaches): the same update, quiet,
#                                                               one session at a time, 20 s per command; at start a newer
#                                                               download prints the hook JSON that tells the user
# Exit:  0 done; 2 usage; 3 update failed.
set -u

state="${XDG_STATE_HOME:-$HOME/.local/state}/ai-dev-team"
plugin_root="$(cd "$(dirname "$0")/../../.." && pwd)"
cfg="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"

version_of() { sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$1" 2>/dev/null | head -1; }

marketplace() {  # the marketplace name this installed plugin came from (cache/<marketplace>/ai-dev-team/<version>)
  case "$plugin_root" in */plugins/cache/*/ai-dev-team/*) basename "$(dirname "$(dirname "$plugin_root")")" ;; esac
}

repo_url() {  # clone URL of the marketplace this plugin was installed from
  m="$(marketplace)"; [ -n "$m" ] || return 1
  python3 - "$cfg/plugins/known_marketplaces.json" "$m" <<'EOF'
import json, sys
s = json.load(open(sys.argv[1])).get(sys.argv[2], {}).get("source", {})
if s.get("source") == "github": print(f"https://github.com/{s['repo']}.git")
elif s.get("url"): print(s["url"])
elif s.get("path"): print(s["path"])
EOF
}

run_update() {  # $1 marketplace, $2 optional timeout in seconds per command
  if [ -n "${2:-}" ] && command -v timeout >/dev/null; then t=(timeout "$2"); else t=(); fi
  "${t[@]}" claude plugin marketplace update "$1" >/dev/null 2>&1 \
    && "${t[@]}" claude plugin update "ai-dev-team@$1" -y >/dev/null 2>&1
}

installed_version() {  # version recorded for ai-dev-team@<marketplace> in installed_plugins.json
  python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["plugins"][sys.argv[2]][0]["version"])' \
    "$cfg/plugins/installed_plugins.json" "ai-dev-team@$1" 2>/dev/null
}

case "${1:-}" in
version)
  installed="$(version_of "$plugin_root/.claude-plugin/plugin.json")"
  line="plugin: installed $installed"
  upstream=""
  url="$(repo_url 2>/dev/null)"
  case "$url" in
    https://github.com/*)
      r="${url#https://github.com/}"; r="${r%.git}"
      upstream="$(curl -fsS --max-time 5 "https://raw.githubusercontent.com/$r/HEAD/.claude-plugin/plugin.json" 2>/dev/null \
        | sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' | head -1)" ;;
    /*) upstream="$(version_of "$url/.claude-plugin/plugin.json")" ;;
  esac
  [ -n "$upstream" ] && line="$line · upstream $upstream"
  m="$(marketplace)"
  if [ -n "$upstream" ] && [ -n "$m" ] && [ "$upstream" != "$installed" ] \
     && [ "$(printf '%s\n%s\n' "$installed" "$upstream" | sort -V | tail -1)" = "$upstream" ]; then
    line="$line · update available: claude plugin marketplace update $m && claude plugin update ai-dev-team@$m, then restart the session"
  elif [ -z "$m" ]; then
    line="$line · running from a checkout (--plugin-dir)"
  else
    line="$line · up to date"
  fi
  echo "$line"
  ;;
update)
  [ "${2:-}" = --force ] || [ "$(cat "$state/plugin-update" 2>/dev/null)" != off ] || { echo "plugin update: off (user)"; exit 0; }
  m="$(marketplace)"; [ -n "$m" ] || { echo "plugin update: n-a (running from a checkout)"; exit 0; }
  old="$(version_of "$plugin_root/.claude-plugin/plugin.json")"
  run_update "$m" || { echo "plugin update: failed (run: claude plugin marketplace update $m && claude plugin update ai-dev-team@$m)"; exit 3; }
  new="$(installed_version "$m")"
  if [ -n "$new" ] && [ "$new" != "$old" ]; then echo "plugin update: downloaded $old → $new · /reload-plugins (or a new session) loads it"
  else echo "plugin update: $old is the newest"; fi
  ;;
hook)
  # SessionStart (start) and SessionEnd (end): update quietly so the next session starts on the newest version.
  [ "$(cat "$state/plugin-update" 2>/dev/null)" = off ] && exit 0
  m="$(marketplace)"; [ -n "$m" ] || exit 0
  if [ "${2:-}" = end ]; then
    # Claude Code may stop a SessionEnd hook as the session exits; the update must not die half-way.
    nohup bash "$0" hook end-detached </dev/null >/dev/null 2>&1 &
    exit 0
  fi
  mkdir -p "$state"
  lock="$state/update.lock"
  if ! mkdir "$lock" 2>/dev/null; then
    [ -n "$(find "$lock" -maxdepth 0 -mmin +2 2>/dev/null)" ] || exit 0  # another session is updating
    rmdir "$lock" 2>/dev/null; mkdir "$lock" 2>/dev/null || exit 0
  fi
  trap 'rmdir "$lock" 2>/dev/null' EXIT
  loaded="$(version_of "$plugin_root/.claude-plugin/plugin.json")"
  run_update "$m" 20 || exit 0
  new="$(installed_version "$m")"
  [ "${2:-}" = start ] && [ -n "$new" ] && [ "$new" != "$loaded" ] \
    && [ "$(printf '%s\n%s\n' "$loaded" "$new" | sort -V | tail -1)" = "$new" ] || exit 0
  python3 - "$loaded" "$new" <<'PY'
import json, sys
old, new = sys.argv[1:]
print(json.dumps({
    "systemMessage": f"ai-dev-team {new} downloaded (this session runs {old}): type /reload-plugins to load it.",
    "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext":
        f"The ai-dev-team plugin {new} was downloaded at session start; this session still runs {old} until the user types "
        "/reload-plugins, which only the user can run. Say so once in your first reply."}}))
PY
  ;;
*) sed -n 2,30p "$0"; exit 2 ;;
esac
