#!/usr/bin/env bash
# The team's own Chrome, the first engine for browser checks (headless criteria after Lightpanda). One browser per project:
# its own profile under $TEAM_TOOLS/chrome-profiles/ and its own DevTools (CDP) port on 127.0.0.1, detached
# from Claude Code, so it keeps running and keeps its sign-ins across an account switch, a restart or a new
# session, and one project's run never stops or signs in another project's browser. Agents connect to it with
# Playwright `chromium.connectOverCDP(<endpoint>)` and open a tab in its profile (team-tab.mjs). It runs hidden
# (headless), so it takes no desktop focus; only `open` shows a window, for a page the user must sign in on. Sign-ins
# outlive a stop, session cookies included (checked on Linux only: elsewhere Chrome may refuse the setting that keeps
# those), so after a sign-in `stop` and the next `start` go on hidden; the tabs and their sessionStorage do not come
# back.
# A watcher started with it stops it after AI_DEV_TEAM_BROWSER_IDLE_MIN minutes (default 30) with no use (a status,
# start or open call, or a tab opened or closed), and kills it when its DevTools port stops answering for about
# four minutes (hung); it only ever stops the browser of this profile.
#
# Usage: $TEAM_BIN/team-browser.sh start [url...]   start this project's browser hidden (or reuse it as it runs,
#                                                     hidden or in a window), open the urls in new tabs, print
#                                                     `endpoint: http://127.0.0.1:<port>`
#        $TEAM_BIN/team-browser.sh status            print the endpoint and mode (window | headless), or
#                                                     `not running` (exit 1)
#        $TEAM_BIN/team-browser.sh open <url...>     open urls in a window, for a page the user signs in on:
#                                                     starts the browser with a window when it does not run; exit 4
#                                                     when it runs hidden (stop it while no agent uses it, then run
#                                                     open again) or when there is no display
#        $TEAM_BIN/team-browser.sh running           exit 0 when this project's browser runs, 1 otherwise; counts as no
#                                                     use (the idle watcher is not reset)
#        $TEAM_BIN/team-browser.sh stop              close this project's browser; its profile and sign-ins stay
# Env:   AI_DEV_TEAM_CHROME     browser binary (default: the first of google-chrome, google-chrome-stable,
#                               chromium, chromium-browser on the PATH, or Google Chrome.app on macOS)
#        AI_DEV_TEAM_CDP_PORT   fixed DevTools port (default: a free port Chrome picks, recorded in the profile)
#        AI_DEV_TEAM_BROWSER_IDLE_MIN  minutes without use before the watcher stops it (default 30)
#        AI_DEV_TEAM_BROWSER_KEY  the project key (default: from $TEAM_STATE's repository, else the git top
#                               level of the working directory, else the working directory)
#        TEAM_TOOLS             shared QA tools folder (default ~/.local/state/ai-dev-team/qa-tools)
# Exit:  0 ok, 1 not running, 2 no browser binary or no curl, 3 it did not answer in time (a process this call
#        started is stopped; a running one is left as it is), 4 no window for `open` (it runs hidden, or no display),
#        64 wrong usage, 75 another start of the same project holds the lock.
# The port listens on 127.0.0.1 only, without authentication: any process of any user on this machine can drive
# the signed-in profile through it. Sign it in only to test accounts and systems the user approved for the run.
set -u
umask 077

tools="${TEAM_TOOLS:-${XDG_STATE_HOME:-$HOME/.local/state}/ai-dev-team/qa-tools}"
if [ -n "${AI_DEV_TEAM_BROWSER_KEY:-}" ]; then
  key="$AI_DEV_TEAM_BROWSER_KEY"
else
  # the main worktree, so every worktree of the repository shares one browser; a TEAM_STATE in a folder that is no
  # worktree's top keeps that folder, and so does a git folder not named .git, whose parent may hold several
  root=$(cd "$(dirname "${TEAM_STATE:-./x}")" 2>/dev/null && pwd -P) || root=$(dirname "$TEAM_STATE")
  top=$(git -C "$root" rev-parse --show-toplevel 2>/dev/null || true)
  if [ -z "${TEAM_STATE:-}" ] || [ "$top" = "$root" ]; then
    common=$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
    if [ "${common##*/}" = .git ]; then root=$(dirname "$common"); else root="${top:-$root}"; fi
  fi
  hash=$(printf '%s' "$root" | cksum | cut -d' ' -f1)
  key="$(basename "$root" | tr -c 'A-Za-z0-9._\n-' '_')-$hash"
fi
profile="$tools/chrome-profiles/$key"
pidfile="$profile.pid"
lock="$profile.lock.d"
log="$profile.log"
used="$profile.used"      # touched on every use; the watcher stops the browser after a long idle
watchpid="$profile.watch.pid"

[ "${1:-}" = running ] || command -v curl >/dev/null 2>&1 \
  || { echo "team-browser: curl is required" >&2; exit 2; }

port() {
  if [ -n "${AI_DEV_TEAM_CDP_PORT:-}" ]; then echo "$AI_DEV_TEAM_CDP_PORT"; return; fi
  head -n 1 "$profile/DevToolsActivePort" 2>/dev/null
}

answers() {  # this project's browser runs and answers on its port, which another browser may have taken; $1: seconds
  local p; p=$(port)
  [ -n "$p" ] && curl -fsS --max-time "${1:-2}" "http://127.0.0.1:$p/json/version" >/dev/null 2>&1 || return 1
  [ -z "$(browser_pid)" ] || return 0
  [ -z "${AI_DEV_TEAM_CDP_PORT:-}" ] \
    || echo "team-browser: port $p is held by another browser, not this project's; set another AI_DEV_TEAM_CDP_PORT" >&2
  return 1
}

browser_pid() {  # the main browser process started with this profile (not a renderer or helper)
  ps -ww -eo pid=,args= 2>/dev/null | grep -F -- "--user-data-dir=$profile " | grep -v -- '--type=' \
    | grep -v grep | awk '{print $1; exit}'
}

headless() {
  local pid; pid=$(browser_pid)
  [ -n "$pid" ] && ps -ww -p "$pid" -o args= 2>/dev/null | grep -q -- '--headless'
}

open_tabs() {
  local url enc p; p=$(port)
  for url in "$@"; do
    enc=$("$(dirname "$0")/tool" snippet url-quote "$url" 2>/dev/null \
      || printf '%s' "$url" | sed 's/#/%23/g')
    curl -fsS --max-time 5 -X PUT "http://127.0.0.1:$p/json/new?$enc" >/dev/null 2>&1 \
      || echo "team-browser: could not open $url" >&2
  done
}

find_binary() {
  if [ -n "${AI_DEV_TEAM_CHROME:-}" ]; then [ -x "$AI_DEV_TEAM_CHROME" ] && echo "$AI_DEV_TEAM_CHROME"; return; fi
  local name
  for name in google-chrome google-chrome-stable chromium chromium-browser; do
    if command -v "$name" >/dev/null 2>&1; then command -v "$name"; return 0; fi
  done
  local mac="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  if [ -x "$mac" ]; then echo "$mac"; return 0; fi
  return 1
}

stop_pid() {
  local pid="$1"
  kill "$pid" 2>/dev/null
  for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || return 0; sleep 0.25; done
  kill -9 "$pid" 2>/dev/null
}

has_display() { [ "$(uname)" = "Darwin" ] || [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }

mode() { if headless; then echo headless; else echo window; fi; }

window_note() {
  headless || echo "note: the window can take the user's focus; after the sign-in the leader runs stop, unless this" \
                   "system keeps the window (browser-testing.md §1 A item 2)"
}

touch_used() { : >>"$used" 2>/dev/null && touch "$used" 2>/dev/null; }

# the run's state names the profile, so the leader guard can tell whether this project's browser still runs
record_profile() {
  [ -n "${TEAM_STATE:-}" ] && [ -d "$TEAM_STATE" ] && printf '%s\n' "$profile" >"$TEAM_STATE/team-chrome" 2>/dev/null
  return 0
}

watcher_alive() {
  local w; w=$(cat "$watchpid" 2>/dev/null) || return 1
  [ -n "$w" ] && ps -ww -p "$w" -o args= 2>/dev/null | grep -qF -- "team-browser.sh watch"
}

start_watcher() {
  watcher_alive && return 0
  if command -v setsid >/dev/null 2>&1; then
    setsid bash "$0" watch </dev/null >>"$log" 2>&1 &
  else
    nohup bash "$0" watch </dev/null >>"$log" 2>&1 &
  fi
  echo $! >"$watchpid"
}

# every process of this profile: the main one and its helpers (matched by the profile path, never by name, so no
# other browser is touched)
kill_profile() {
  local pid; pid=$(browser_pid)
  [ -n "$pid" ] && stop_pid "$pid"
  # the exact flag as one argument, so a profile whose path only starts the same is never matched
  # (args split on spaces: with a space in TEAM_TOOLS only the main process, stopped above, goes)
  ps -ww -eo pid=,args= 2>/dev/null | awk -v flag="--user-data-dir=$profile" \
    '{ for (i = 2; i <= NF; i++) if ($i == flag) { print $1; next } }' \
    | while read -r p; do kill -9 "$p" 2>/dev/null; done
}

targets() {  # the ids of this browser's tabs, one line; '' when it does not answer
  curl -fsS --max-time 10 "http://127.0.0.1:$(port)/json/list" 2>/dev/null | grep -o '"id": *"[^"]*"' | tr -d '\n'
}

case "${1:-}" in
  running)
    [ -n "$(browser_pid)" ] && exit 0
    exit 1 ;;
  status)
    if answers; then touch_used; echo "endpoint: http://127.0.0.1:$(port)"; echo "mode: $(mode)"; window_note; exit 0; fi
    echo "not running"; exit 1 ;;
  start|open)
    action=$1
    shift
    if [ "$action" = open ] && [ $# -eq 0 ]; then echo "usage: team-browser.sh open <url...>" >&2; exit 64; fi
    mkdir -p "$tools/chrome-profiles"
    got=0
    # the lock holds its owner's pid: it is ours only while the pid in it is
    take_lock() { mkdir "$lock" 2>/dev/null && echo $$ >"$lock/pid" && got=1; }
    if ! take_lock; then
      owner=$(cat "$lock/pid" 2>/dev/null || true)
      if { [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null; } ||
         { [ -z "$owner" ] && [ -n "$(find "$lock" -maxdepth 0 -mmin +1 2>/dev/null)" ]; }; then  # a killed start's
        # Break it by an atomic rename: of several waiters only one gets the old directory. One that got a lock other
        # than the one it judged (another waiter broke that and took the path in between) hands it back while the
        # path is free, and waits.
        if mv "$lock" "$lock.stale.$$" 2>/dev/null; then
          if [ "$(cat "$lock.stale.$$/pid" 2>/dev/null || true)" = "$owner" ]; then
            rm -rf "$lock.stale.$$"; take_lock
          elif mkdir "$lock" 2>/dev/null; then
            mv "$lock.stale.$$/pid" "$lock/pid" 2>/dev/null; rm -rf "$lock.stale.$$"
          else
            rm -rf "$lock.stale.$$"  # the path was taken again: leave no folder behind
          fi
        fi
      fi
    fi
    if [ "$got" = 1 ]; then
      trap '[ "$(cat "$lock/pid" 2>/dev/null)" = "$$" ] && rm -rf "$lock"' EXIT
    else  # another agent is starting it: wait for that start instead of launching a second Chrome
      for _ in $(seq 1 30); do answers && break; sleep 0.5; done
      answers || { echo "team-browser: another start of this project's browser did not finish; run status" >&2; exit 75; }
    fi
    pid=$(browser_pid)
    if [ "$action" = open ] && { [ -z "$pid" ] || headless; }; then
      if ! has_display; then
        echo "team-browser: this session has no display, so no window can be shown to sign in on; run open from a" \
             "session with a display (or report the check as needing the user)" >&2
        exit 4
      elif [ -n "$pid" ]; then
        echo "team-browser: this project's browser runs hidden (headless); stop it while no agent uses it, then run" \
             "open again" >&2
        exit 4
      fi
    fi
    if answers; then
      touch_used; record_profile; start_watcher
      open_tabs "$@"
      echo "endpoint: http://127.0.0.1:$(port) (already running, $(mode))"
      [ "$action" = open ] || window_note
      exit 0
    fi
    if [ -n "$pid" ]; then
      # This profile's browser runs but did not answer in 2 s (a loaded machine): never launch a second one over it
      # or remove its port file; give it longer, and leave it running when it still does not answer.
      for _ in 1 2 3; do
        if answers 10; then
          open_tabs "$@"
          echo "endpoint: http://127.0.0.1:$(port) (already running, slow to answer, $(mode))"
          [ "$action" = open ] || window_note
          exit 0
        fi
      done
      echo "team-browser: this project's browser runs (pid $pid) but does not answer on its DevTools port; left running." \
           "Retry later, or run stop and then start; log: $log" >&2
      exit 3
    fi
    bin=$(find_binary) || {
      echo "team-browser: no Chrome or Chromium found; install one or set AI_DEV_TEAM_CHROME" >&2; exit 2; }
    mkdir -p "$profile/Default"
    rm -f "$profile/DevToolsActivePort"
    # Without this setting Chrome drops session cookies when the last tab closes, also while it runs on. The setting
    # would open the old tabs again too, so their list goes.
    "$(dirname "$0")/tool" snippet keep-session "$profile/Default/Preferences" >/dev/null 2>&1 \
      || echo "team-browser: could not set the profile to keep session cookies; some sign-ins end with the last tab" >&2
    rm -rf "$profile/Default/Sessions"
    flags=(--user-data-dir="$profile" --remote-debugging-port="${AI_DEV_TEAM_CDP_PORT:-0}"
           --remote-debugging-address=127.0.0.1 --no-first-run --no-default-browser-check
           --disable-background-networking
           # a window behind the user's work keeps full-speed timers and rendering, so checks do not flake
           --disable-backgrounding-occluded-windows --disable-renderer-backgrounding
           --disable-background-timer-throttling)
    [ $# -gt 0 ] || flags+=(--no-startup-window)
    [ "$action" = open ] || flags+=(--headless=new --window-size=1280,800)
    # Its own session, so the browser outlives the Claude Code process that started it.
    if command -v setsid >/dev/null 2>&1; then
      setsid "$bin" "${flags[@]}" "$@" </dev/null >"$log" 2>&1 &
    else
      nohup "$bin" "${flags[@]}" "$@" </dev/null >"$log" 2>&1 &
    fi
    started=$!
    echo "$started" >"$pidfile"
    for _ in $(seq 1 30); do
      if answers; then
        touch_used; record_profile; start_watcher
        echo "endpoint: http://127.0.0.1:$(port)"; echo "mode: $(mode)"; exit 0
      fi
      sleep 0.5
    done
    # the process this call started (setsid and nohup exec the browser in place), and a browser of this profile that
    # a forking launcher left behind: none ran when this call checked, under the lock
    stop_pid "$started"
    pid=$(browser_pid); [ -n "$pid" ] && stop_pid "$pid"
    echo "team-browser: started but it did not answer in 15 s; stopped it; log: $log" >&2
    exit 3 ;;
  stop)
    if watcher_alive; then kill "$(cat "$watchpid")" 2>/dev/null; fi
    rm -f "$watchpid"
    pid=$(browser_pid)
    rm -f "$pidfile"
    if [ -n "$pid" ]; then kill_profile; echo "stopped"; exit 0; fi
    echo "not running"; exit 1 ;;
  watch)  # started by start, detached: stops this profile's browser when idle or hung, then exits
    poll="${AI_DEV_TEAM_BROWSER_POLL_S:-30}"
    idle=$(( ${AI_DEV_TEAM_BROWSER_IDLE_MIN:-30} * 60 ))
    [ -z "${AI_DEV_TEAM_BROWSER_IDLE_S:-}" ] || idle="$AI_DEV_TEAM_BROWSER_IDLE_S"
    # one watcher per profile: a second start that raced this one leaves
    if watcher_alive && [ "$(cat "$watchpid" 2>/dev/null)" != "$$" ]; then exit 0; fi
    echo $$ >"$watchpid"
    # stop ends this shell alone: without the trap its sleep outlives it, and a foreground one would hold the trap back
    trap 'kill $(jobs -p) 2>/dev/null; exit 0' TERM
    fails=0 last="" seen=$(date +%s)
    while [ -n "$(browser_pid)" ]; do
      now=$(date +%s)
      if answers 10; then
        fails=0
        list=$(targets)
        if [ "$list" != "$last" ]; then last=$list; seen=$now; fi
        mtime=$(stat -c %Y "$used" 2>/dev/null || stat -f %m "$used" 2>/dev/null || echo 0)
        [ "$mtime" -le "$seen" ] || seen=$mtime
        if [ $((now - seen)) -ge "$idle" ]; then
          echo "team-browser: no use for ${idle} s; stopping this project's browser" >&2
          kill_profile; break
        fi
      else
        fails=$((fails + 1))
        # several misses in a row, each with a long timeout: a loaded machine is not taken for a hang
        if [ "$fails" -ge "${AI_DEV_TEAM_BROWSER_HANG_POLLS:-6}" ]; then
          echo "team-browser: the DevTools port has not answered for $fails polls; killing this project's browser" >&2
          kill_profile; break
        fi
      fi
      sleep "$poll" & wait $!
    done
    [ "$(cat "$watchpid" 2>/dev/null)" != "$$" ] || rm -f "$watchpid"
    exit 0 ;;
  *)
    sed -n '2,/^set -u$/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
    exit 64 ;;
esac
