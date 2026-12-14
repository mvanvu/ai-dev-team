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
# Exit:  0 done; 2 usage; 3 update failed.
set -u

state="${XDG_STATE_HOME:-$HOME/.local/state}/ai-dev-team"
plugin_root="$(cd "$(dirname "$0")/../../.." && pwd)"
cfg="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"

version_of() { sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$1" 2>/dev/null | head -1; }

marketplace() {  # the marketplace name this installed plugin came from (cache/<marketplace>/ai-dev-team/<version>)
  case "$plugin_root" in */plugins/cache/*/ai-dev-team/*) basename "$(dirname "$(dirname "$plugin_root")")"; return ;; esac
  # a folder marketplace is not copied: the plugin is then read from the marketplace's install location
  python3 -I -c 'import json, os, sys
try:
    for name, m in json.load(open(sys.argv[1])).items():
        if os.path.realpath(m.get("installLocation", "")) == os.path.realpath(sys.argv[2]):
            print(name); break
except Exception:
    pass' "$cfg/plugins/known_marketplaces.json" "$plugin_root"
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

run_update() {  # $1 marketplace
  claude plugin marketplace update "$1" >/dev/null 2>&1 && claude plugin update "ai-dev-team@$1" -y >/dev/null 2>&1
}

installed_version() {  # version recorded for ai-dev-team@<marketplace> in installed_plugins.json: the install of this
  # project (project or local scope) when there is one, else the user-scope one, which `plugin update` updates
  python3 -I -c 'import json, os, sys
entries = json.load(open(sys.argv[1]))["plugins"][sys.argv[2]]
here = os.path.realpath(sys.argv[3])
pick = [e for e in entries if e.get("projectPath") and os.path.realpath(e["projectPath"]) == here] \
    or [e for e in entries if e.get("scope") == "user"] or entries
print(pick[0]["version"])' "$cfg/plugins/installed_plugins.json" "ai-dev-team@$1" \
    "$(git rev-parse --show-toplevel 2>/dev/null || pwd)" 2>/dev/null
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
    line="$line · update available: claude plugin marketplace update $m && claude plugin update ai-dev-team@$m, then /reload-plugins (or a new session)"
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
*) sed -n '2,/^# Exit:/p' "$0"; exit 2 ;;
esac
