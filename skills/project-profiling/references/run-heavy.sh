#!/usr/bin/env bash
# Runs a CPU-heavy command (test suite, build, e2e, dependency audit, browser launch) for the ai-dev-team
# agents. At most `heavy_slots` heavy commands run at a time on this machine, at low CPU priority, so
# parallel agents (of every project on the machine) queue instead of saturating the CPU.
#
# Usage: $TEAM_BIN/run-heavy.sh <command> [args...]
#        $TEAM_BIN/run-heavy.sh --status      print every slot: free, or the command, directory and start time
# Env:   AI_DEV_TEAM_LOCK       lock path (default: $TMPDIR or /tmp + ai-dev-team-heavy.lock; machine-wide; slot N > 1
#                               uses <lock>.N; without flock there is one slot, the directory <lock>.d holding the pid)
#        AI_DEV_TEAM_SLOTS      slots (default: `heavy_slots` in .ai-dev-team/local.md of the working directory,
#                               else max(1, min(CPU threads / 8, (available RAM GB - heavy_min_free_gb) / build_gb)),
#                               build_gb from local.md, else 3), so a machine without local.md is sized by RAM too
#        AI_DEV_TEAM_LOCK_WAIT  max seconds to wait for a slot (default 1800)
#        AI_DEV_TEAM_TIMEOUT    max seconds the command may run once it has a slot (default 1800; 0 = no limit).
#                               A hung test runner or build is killed instead of holding the slot and its
#                               caller forever; needs `timeout` (coreutils), else the command runs unlimited.
#        AI_DEV_TEAM_JOBS       parallel jobs inside the command (default: `heavy_workers` in local.md, else
#                               max(2, min(CPU threads / slots, memory cap GB / 2))); exported as CARGO_BUILD_JOBS, CMAKE_BUILD_PARALLEL_LEVEL,
#                               MAKEFLAGS=-jN and RUST_TEST_THREADS unless the caller set them.
#        AI_DEV_TEAM_MIN_FREE_GB  available RAM a second or later concurrent heavy command needs before it starts
#                               (default: `heavy_min_free_gb` in local.md, else 4); the first one always starts.
#        AI_DEV_TEAM_MAX_GB     hard memory cap of one heavy command's scope (MemoryMax; default: `heavy_max_gb` in
#                               local.md, else (total RAM - heavy_min_free_gb) / slots, at least 4; 0 = no cap). A
#                               command past it is killed (exit 137) instead of pushing the machine into swap.
#        AI_DEV_TEAM_CPU_PCT    hard CPU cap of one heavy command's scope, in % of the machine's threads (CPUQuota;
#                               default: `heavy_cpu_pct` in local.md, else 0 = no cap; 100 = no cap either), for a
#                               machine whose user wants builds kept off part of the cores.
#        AI_DEV_TEAM_IO_MAX     I/O pressure (% of the last 10 s every task stalled on I/O, /proc/pressure/io
#                               `full avg10`) above which a heavy command waits before it starts (default 40)
#        AI_DEV_TEAM_IO_WAIT    max seconds to wait for that pressure to fall; then it starts anyway (default 300)
#        AI_DEV_TEAM_MIN_DISK_GB  free disk a heavy command needs before it starts, on the filesystems of the working
#                               directory, CARGO_TARGET_DIR and TMPDIR (default 3; 0 = no gate)
#        AI_DEV_TEAM_DISK_WAIT  max seconds to wait for that space before giving up with exit 76 (default 600)
#        AI_DEV_TEAM_KEEP       regex of process names left running after the command (default: build daemons and
#                               compiler caches); every other process the command leaves behind is stopped.
#        AI_DEV_TEAM_KEEP_CHILDREN=1  leave every leftover process running (a command meant to start a daemon).
#        AI_DEV_TEAM_HEAVY_HELD=1  set for the command: a run-heavy.sh call inside it runs inline, taking no slot.
# Exit:  the command's exit code, 75 when the wait for a slot timed out, 76 when the disk stayed too full to start,
#        124 when the command ran past the timeout.
# While waiting it prints, once to stderr, what holds each slot (command, directory = project, start time).
# The command runs at low CPU and idle I/O priority (`nice`, `ionice -c3`) in its own systemd user scope with a
# low CPU weight, a MemoryHigh of the RAM above `heavy_min_free_gb` and a MemoryMax of `heavy_max_gb` (or its own
# session without systemd), so the
# desktop keeps its memory and page cache while a build writes gigabytes, and the processes it leaves behind — a test fake that ignores SIGTERM, a server a failed test never stopped — are found and stopped
# when it ends, and named on stderr as a leak to report.
set -u

lock="${AI_DEV_TEAM_LOCK:-${TMPDIR:-/tmp}/ai-dev-team-heavy.lock}"
wait_s="${AI_DEV_TEAM_LOCK_WAIT:-1800}"
run_s="${AI_DEV_TEAM_TIMEOUT:-1800}"
limit=""
if [ "$run_s" != "0" ] && command -v timeout >/dev/null 2>&1; then
  limit="timeout -k 30 $run_s"
fi

slots="${AI_DEV_TEAM_SLOTS:-}"
local_md=.ai-dev-team/local.md
if [ ! -f "$local_md" ]; then
  # a git worktree has no copy of the git-ignored local.md: read the main worktree's
  common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  [ -n "$common" ] && local_md="$(dirname "$common")/.ai-dev-team/local.md"
fi
if [ -z "$slots" ] && [ -f "$local_md" ]; then
  slots=$(sed -n 's/^heavy_slots:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$local_md" | head -n 1)
fi
local_value() {
  [ -f "$local_md" ] && sed -n "s/^$1:[[:space:]]*\([0-9][0-9]*\).*/\1/p" "$local_md" | head -n 1
}
threads=$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 8)
min_free_gb="${AI_DEV_TEAM_MIN_FREE_GB:-$(local_value heavy_min_free_gb)}"
[ -n "$min_free_gb" ] || min_free_gb=4
if [ -z "$slots" ]; then
  # Same formula as the profile's: min(CPU threads / 8, (available RAM - heavy_min_free_gb) / build GB), build GB
  # from `build_gb` in local.md (decimals allowed), else 3; without /proc (macOS) the CPU bound alone.
  slots=$(( threads / 8 ))
  build_mb=""
  [ -f "$local_md" ] && build_mb=$(sed -n 's/^build_gb:[[:space:]]*\([0-9][0-9.]*\).*/\1/p' "$local_md" | head -n 1 \
    | awk '{printf "%d", $1 * 1024}')
  [ -n "$build_mb" ] && [ "$build_mb" -gt 0 ] 2>/dev/null || build_mb=3072
  avail_mb=$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null)
  if [ -n "$avail_mb" ]; then
    ram_slots=$(( (avail_mb - min_free_gb * 1024) / build_mb ))
    [ "$ram_slots" -lt "$slots" ] && slots=$ram_slots
  fi
fi
[ "$slots" -ge 1 ] 2>/dev/null || slots=1
command -v flock >/dev/null 2>&1 || slots=1

cpu_pct="${AI_DEV_TEAM_CPU_PCT:-$(local_value heavy_cpu_pct)}"
[ -n "$cpu_pct" ] || cpu_pct=0
max_gb="${AI_DEV_TEAM_MAX_GB:-$(local_value heavy_max_gb)}"
if [ -z "$max_gb" ]; then
  total_gb=$(awk '/^MemTotal:/ {print int($2 / 1048576)}' /proc/meminfo 2>/dev/null)
  if [ -n "$total_gb" ]; then
    max_gb=$(( (total_gb - min_free_gb) / slots ))
    [ "$max_gb" -ge 4 ] || max_gb=4
  else
    max_gb=0
  fi
fi
jobs="${AI_DEV_TEAM_JOBS:-$(local_value heavy_workers)}"
if [ -z "$jobs" ]; then
  # The slots together use every thread, each job ~2 GB within the command's memory cap.
  jobs=$(( threads / slots ))
  [ "$max_gb" -gt 0 ] 2>/dev/null && [ $(( max_gb / 2 )) -lt "$jobs" ] && jobs=$(( max_gb / 2 ))
  [ "$jobs" -ge 2 ] || jobs=2
fi
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-$jobs}"
export CMAKE_BUILD_PARALLEL_LEVEL="${CMAKE_BUILD_PARALLEL_LEVEL:-$jobs}"
export RUST_TEST_THREADS="${RUST_TEST_THREADS:-$jobs}"
[ -n "${MAKEFLAGS:-}" ] || export MAKEFLAGS="-j$jobs"
keep="${AI_DEV_TEAM_KEEP:-GradleDaemon|KotlinCompileDaemon|kotlin-daemon|sccache|ccache|flutter_tools|dart.*frontend_server}"

io_max="${AI_DEV_TEAM_IO_MAX:-40}"
io_wait_s="${AI_DEV_TEAM_IO_WAIT:-300}"
# Percent of the last 10 s in which every task stalled on I/O; empty without PSI (macOS, old kernels).
io_full() { awk '/^full/ {split($2, a, "="); print int(a[2])}' /proc/pressure/io 2>/dev/null; }
io_busy() { local p; p=$(io_full); [ -n "$p" ] && [ "$p" -gt "$io_max" ]; }

disk_min="${AI_DEV_TEAM_MIN_DISK_GB:-3}"
disk_wait_s="${AI_DEV_TEAM_DISK_WAIT:-600}"
printf '%s' "$disk_wait_s" | grep -Eq '^[0-9]+$' || disk_wait_s=600
disk_free_gb() {
  local p f min=""
  for p in "$PWD" "${CARGO_TARGET_DIR:-}" "${TMPDIR:-}"; do
    [ -n "$p" ] || continue
    while [ ! -e "$p" ] && [ "$p" != / ] && [ "$p" != . ]; do p=$(dirname "$p"); done
    f=$(df -Pk "$p" 2>/dev/null | awk 'NR == 2 { print int($4 / 1048576) }')
    [ -n "$f" ] || continue
    if [ -z "$min" ] || [ "$f" -lt "$min" ]; then min=$f; fi
  done
  echo "$min"
}
disk_low() {
  local f
  [ "$disk_min" -gt 0 ] 2>/dev/null || return 1
  f=$(disk_free_gb)
  [ -n "$f" ] && [ "$f" -lt "$disk_min" ]
}

mem_avail_mb() { awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null; }
mem_line() {
  [ -r /proc/meminfo ] || return 0
  awk '/^MemAvailable:/ {a=$2} /^SwapTotal:/ {t=$2} /^SwapFree:/ {f=$2}
       END {printf "memory: %.1f GB available, swap %.1f/%.1f GB used", a/1048576, (t-f)/1048576, t/1048576}' /proc/meminfo
  if [ -r /proc/pressure/memory ]; then
    awk '/^some/ {split($2, a, "="); printf ", pressure avg10 %s%%", a[2]}' /proc/pressure/memory
  fi
  echo
}
# Room for one more heavy command: enough available RAM. Without /proc (macOS) there is no gate.
mem_ok() {
  local avail
  avail=$(mem_avail_mb)
  [ -z "$avail" ] && return 0
  [ "$avail" -ge $(( min_free_gb * 1024 )) ]
}

slot_lock() { if [ "$1" -eq 1 ]; then echo "$lock"; else echo "$lock.$1"; fi; }

if [ "$#" -eq 0 ]; then
  echo "usage: $0 <command> [args...] | --status" >&2
  exit 64
fi

owner_file="$lock.owner"
slot_free() {
  # A slot is free when its lock can be taken right now (the lock is released before the probe returns).
  command -v flock >/dev/null 2>&1 || { [ ! -d "$lock.d" ]; return; }
  flock -n "$(slot_lock "$1")" true 2>/dev/null
}
# Every slot number in use on this machine: 1..slots, plus the slots of a project sized for more (its <lock>.N files),
# so a project with fewer slots still sees what the others hold.
slot_ids() {
  local i=1 f n
  while [ "$i" -le "$slots" ]; do echo "$i"; i=$(( i + 1 )); done
  for f in "$lock".[0-9]*; do
    n=${f#"$lock".}
    case $n in *[!0-9]*|'') continue ;; esac
    [ "$n" -gt "$slots" ] && echo "$n"
  done | sort -n
}
status() {
  local i
  for i in $(slot_ids); do
    if slot_free "$i"; then [ "$i" -le "$slots" ] && echo "slot $i/$slots: free"
    else echo "slot $i/$slots: $(cat "$(slot_lock "$i").owner" 2>/dev/null || echo unknown)"; fi
  done
  mem_line
  [ -n "$(io_full)" ] && echo "io: pressure full avg10 $(io_full)% (start gate ${io_max}%)"
  [ -n "$(disk_free_gb)" ] && echo "disk: $(disk_free_gb) GB free here (start gate ${disk_min} GB)"
  return 0
}
# Number of slots other than $1 that are held right now, by any project on the machine.
others_busy() {
  local i n=0
  for i in $(slot_ids); do
    if [ "$i" -ne "$1" ] && ! slot_free "$i"; then n=$(( n + 1 )); fi
  done
  echo "$n"
}
# Live callers that queued before this one and could start now (their own slot count above the slots in use); a
# ticket not refreshed for 10 s or of a gone process does not count.
waiters_ahead() {
  local f t p w n=0 now busy
  [ -n "${ticket:-}" ] || { echo 0; return; }
  now=$(date +%s)
  busy=$(others_busy 0)
  for f in "$queue"/*; do
    [ -f "$f" ] && [ "$f" != "$ticket" ] || continue
    read -r t p w < "$f" 2>/dev/null || continue
    case "$t$p" in *[!0-9]*|'') continue ;; esac
    case "$w" in ''|*[!0-9]*) w=1 ;; esac
    [ "$w" -gt "$busy" ] || continue
    if ! kill -0 "$p" 2>/dev/null; then rm -f "$f"; continue; fi
    [ $(( now - $(stat -c %Y "$f" 2>/dev/null || echo 0) )) -le 10 ] || continue
    if [ "$t" -lt "$start" ] || { [ "$t" -eq "$start" ] && [ "$p" -lt $$ ]; }; then n=$(( n + 1 )); fi
  done
  echo "$n"
}
say_waiting() {
  echo "run-heavy: all $slots heavy slot(s) busy, waiting; held by:" >&2
  status | sed 's/^/  /' >&2
}

if [ "$1" = "--status" ]; then
  status
  exit 0
fi

# Called from inside a command that already holds a slot: a second slot would starve others (or, with one slot,
# wait on itself), so the command runs inline under the outer call's slot and limits.
if [ "${AI_DEV_TEAM_HEAVY_HELD:-0}" = "1" ]; then
  "$@"
  exit $?
fi
# Only a script the team wrote (team workspace or temp folder) is checked: project wrappers (gradlew, getopts loops)
# are the stack's own build commands.
loop_script=""
case "$1" in
  bash|sh) [ -f "${2:-}" ] && loop_script="$2" ;;
  *) [ -f "$1" ] && loop_script="$1" ;;
esac
case "$loop_script" in
  */.ai-dev-team/*|.ai-dev-team/*|"${TMPDIR:-/tmp}"/*|/tmp/*) ;;
  *) loop_script="" ;;
esac
if [ -n "$loop_script" ] && grep -Eq '(^|[;&|[:space:]])(for|while|until)[[:space:]]' "$loop_script" 2>/dev/null; then
  echo "run-heavy: $loop_script loops; wrapped whole it holds one slot for every round while other agents wait." >&2
  echo "run-heavy: call run-heavy.sh for each heavy command inside the script instead (COST-23)" >&2
fi

if disk_low; then
  echo "run-heavy: $(disk_free_gb) GB free on disk (under ${disk_min} GB), waiting up to ${disk_wait_s}s for space" >&2
  disk_start=$(date +%s)
  while disk_low; do
    if [ $(( $(date +%s) - disk_start )) -ge "$disk_wait_s" ]; then
      echo "run-heavy: disk still under ${disk_min} GB free, not started: $*" >&2
      echo "run-heavy: report BLOCKED (qc: QC_BLOCKED) with reason \`disk\` and delete nothing yourself (COST-22)" >&2
      exit 76
    fi
    sleep 10
  done
fi

prio=""
command -v nice >/dev/null 2>&1 && prio="nice -n 10"
command -v ionice >/dev/null 2>&1 && ionice -c3 true 2>/dev/null && prio="$prio ionice -c3"
low_priority() { $limit $prio "$@"; }

# Run the command in its own systemd user scope (every descendant stays in its cgroup, also one that called
# setsid), else in its own session; stop what it leaves behind when it ends or when this wrapper is stopped.
scope=""
if [ "${AI_DEV_TEAM_KEEP_CHILDREN:-0}" != "1" ] && command -v systemd-run >/dev/null 2>&1 \
  && systemd-run --user --scope --quiet true >/dev/null 2>&1; then
  scope="ai-dev-team-heavy-$$-$(date +%s)"
fi
# Scope limits, kept only where the user manager accepts them: MemoryHigh makes the command reclaim its own page
# cache and memory before the desktop's (RAM above heavy_min_free_gb, at least 2 GB); MemoryMax kills a command that
# grows past heavy_max_gb after it started (no swap for it: a capped command that swaps is the thrash itself), so the
# slots together never push the desktop into swap.
scope_props=""
if [ -n "$scope" ]; then
  high=$(( $(mem_avail_mb || echo 0) - min_free_gb * 1024 ))
  [ "$high" -ge 2048 ] || high=2048
  if [ "$max_gb" -gt 0 ] 2>/dev/null; then
    [ "$high" -le $(( max_gb * 1024 )) ] || high=$(( max_gb * 1024 ))
  fi
  if systemd-run --user --scope --quiet -p CPUWeight=20 -p MemoryHigh="${high}M" true >/dev/null 2>&1; then
    scope_props="-p CPUWeight=20 -p MemoryHigh=${high}M"
    if [ "$max_gb" -gt 0 ] 2>/dev/null \
      && systemd-run --user --scope --quiet -p MemoryMax="${max_gb}G" -p MemorySwapMax=0 true >/dev/null 2>&1; then
      scope_props="$scope_props -p MemoryMax=${max_gb}G -p MemorySwapMax=0"
    fi
    if [ "$cpu_pct" -gt 0 ] 2>/dev/null && [ "$cpu_pct" -lt 100 ]; then
      quota=$(( threads * cpu_pct ))
      [ "$quota" -ge 100 ] || quota=100
      if systemd-run --user --scope --quiet -p CPUQuota="${quota}%" true >/dev/null 2>&1; then
        scope_props="$scope_props -p CPUQuota=${quota}%"
      fi
    fi
  fi
fi
child=""
oom=0
leftover_pids() {
  if [ -n "$scope" ]; then
    local cg
    cg=$(systemctl --user show -p ControlGroup --value "$scope.scope" 2>/dev/null)
    [ -n "$cg" ] && cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null
  elif [ -n "$child" ] && command -v pgrep >/dev/null 2>&1; then
    pgrep -s "$child" 2>/dev/null
  fi
}
stop_leftovers() {
  [ "${AI_DEV_TEAM_KEEP_CHILDREN:-0}" = "1" ] && return 0
  local pids="" p name names=""
  for p in $(leftover_pids); do
    [ "$p" = "$$" ] && continue
    name=$(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | cut -c1-120)
    [ -z "$name" ] && name=$(ps -o comm= -p "$p" 2>/dev/null)
    [ -z "$name" ] && continue
    if printf '%s' "$name" | grep -Eq "$keep"; then continue; fi
    pids="$pids $p"
    names="$names
  $name"
  done
  [ -z "$pids" ] && return 0
  # shellcheck disable=SC2086
  kill -TERM $pids 2>/dev/null
  sleep 1
  # shellcheck disable=SC2086
  kill -KILL $pids 2>/dev/null
  echo "run-heavy: stopped $(echo $pids | wc -w) process(es) the command left running (a leak to report, COST-39):" >&2
  printf '%s\n' "$names" | sed '/^$/d' | sort | uniq -c | sort -rn | head -n 10 >&2
}
run_command() {
  if [ -n "$scope" ]; then
    # shellcheck disable=SC2086
    # No --collect: a scope that failed stays until reset-failed below, so its Result (oom-kill) can be read.
    systemd-run --user --scope --quiet --unit="$scope" $scope_props -- $limit $prio "$@" <&0 &
  elif [ "${AI_DEV_TEAM_KEEP_CHILDREN:-0}" != "1" ] && command -v setsid >/dev/null 2>&1; then
    # A background child of this script is not a group leader, so setsid runs in it without forking:
    # its pid is the new session id.
    setsid $limit $prio "$@" <&0 &
  else
    low_priority "$@" <&0 &
  fi
  child=$!
  wait "$child"
  rc=$?
  stop_leftovers
  if [ -n "$scope" ] && [ "$rc" -ne 0 ]; then
    [ "$(systemctl --user show -p Result --value "$scope.scope" 2>/dev/null)" = "oom-kill" ] && oom=1
    systemctl --user reset-failed "$scope.scope" >/dev/null 2>&1
  fi
}
on_signal() {
  [ -n "$child" ] && kill -TERM "$child" 2>/dev/null
  stop_leftovers
  exit "$1"
}

timed_out() {
  echo "run-heavy: timed out after ${run_s}s and was stopped: $*" >&2
  echo "run-heavy: report it as hung (which test or step was running), do not rerun it unchanged" >&2
}

if command -v flock >/dev/null 2>&1; then
  # Take the first free slot; check again every 2 s until AI_DEV_TEAM_LOCK_WAIT. Callers queue in arrival order:
  # one that finds an earlier live waiter does not take a freed slot, or an agent calling again right after its own
  # command ended would win every slot back before a waiter polls.
  start=$(date +%s)
  queue="$lock.queue"
  mkdir -p "$queue" 2>/dev/null
  ticket="$queue/$$"
  echo "$start $$ $slots" > "$ticket" 2>/dev/null || ticket=""
  trap '[ -n "$ticket" ] && rm -f "$ticket"' EXIT
  announced=0
  mem_announced=0
  io_announced=0
  queued_announced=0
  got=0
  while [ "$got" -eq 0 ]; do
    [ -n "$ticket" ] && touch "$ticket" 2>/dev/null
    i=1
    ahead=$(waiters_ahead)
    if [ "$ahead" -gt 0 ]; then
      i=$(( slots + 1 ))
      if [ "$queued_announced" -eq 0 ]; then
        echo "run-heavy: queued behind $ahead earlier caller(s) that can start first" >&2
        queued_announced=1
      fi
    fi
    while [ "$i" -le "$slots" ]; do
      exec 9>>"$(slot_lock "$i")"
      if flock -n 9; then got=$i; break; fi
      exec 9>&-
      i=$(( i + 1 ))
    done
    # The cap is machine-wide: slots held beyond this caller's own (a project sized for more) count too.
    if [ "$got" -ne 0 ] && [ "$(others_busy "$got")" -ge "$slots" ]; then
      exec 9>&-
      got=0
    fi
    # A second or later concurrent heavy command also needs free RAM; the first always runs.
    if [ "$got" -ne 0 ] && ! mem_ok && [ "$(others_busy "$got")" -gt 0 ]; then
      exec 9>&-
      got=0
      if [ "$mem_announced" -eq 0 ]; then
        echo "run-heavy: a slot is free but available RAM is under ${min_free_gb} GB, waiting; $(mem_line)" >&2
        mem_announced=1
      fi
    fi
    # The disk is already saturated (another build, a swap storm): starting now would stall the desktop too.
    if [ "$got" -ne 0 ] && io_busy && [ $(( $(date +%s) - start )) -lt "$io_wait_s" ]; then
      exec 9>&-
      got=0
      if [ "$io_announced" -eq 0 ]; then
        echo "run-heavy: a slot is free but I/O pressure is $(io_full)% (over ${io_max}%), waiting up to ${io_wait_s}s" >&2
        io_announced=1
      fi
    fi
    [ "$got" -ne 0 ] && break
    if [ "$announced" -eq 0 ] && [ "$mem_announced" -eq 0 ] && [ "$io_announced" -eq 0 ] && [ "$queued_announced" -eq 0 ]; then
      say_waiting; announced=1
    fi
    if [ $(( $(date +%s) - start )) -ge "$wait_s" ]; then
      echo "run-heavy: waited ${wait_s}s for a heavy slot" >&2
      exit 75
    fi
    sleep 2
  done
  [ -n "$ticket" ] && rm -f "$ticket"
  printf "%s  [%s, since %s]\n" "$*" "$PWD" "$(date +%H:%M:%S)" > "$(slot_lock "$got").owner" 2>/dev/null
  trap 'on_signal 130' INT
  trap 'on_signal 143' TERM
  # 9>&-: the command does not inherit the lock, so daemons it keeps (Gradle, Flutter, test containers)
  # cannot hold the slot after it exits.
  export AI_DEV_TEAM_HEAVY_HELD=1
  run_command "$@" 9>&-
  exec 9>&-
  if [ "$oom" -eq 1 ]; then
    echo "run-heavy: killed at the ${max_gb} GB memory cap (heavy_max_gb), exit 137: $*" >&2
    echo "run-heavy: report it; lower the command's workers, or the user raises heavy_max_gb in local.md" >&2
    exit 137
  fi
  [ "$rc" -eq 124 ] && [ -n "$limit" ] && timed_out "$@"
  exit "$rc"
fi

# Fallback for systems without flock (macOS): an atomic mkdir lock. The owner pid is written
# atomically (pid.tmp then mv), so a reader sees either no pid or the whole pid.
dir="$lock.d"
start=$(date +%s)
nopid_since=""
announced=0
while :; do
  if mkdir "$dir" 2>/dev/null; then
    # Ours only if the pid lands in it (a breaker may have renamed the directory meanwhile).
    if echo $$ > "$dir/pid.tmp" 2>/dev/null && mv -f "$dir/pid.tmp" "$dir/pid" 2>/dev/null \
      && [ "$(cat "$dir/pid" 2>/dev/null || true)" = "$$" ]; then
      break
    fi
    continue
  fi
  owner=$(cat "$dir/pid" 2>/dev/null || true)
  stale=0
  if [ -n "$owner" ]; then
    nopid_since=""
    kill -0 "$owner" 2>/dev/null || stale=1
  else
    # No pid yet: the owner may be between mkdir and writing it. Stale after 10 s without one.
    now=$(date +%s)
    if [ -z "$nopid_since" ]; then nopid_since=$now
    elif [ $(( now - nopid_since )) -ge 10 ]; then stale=1
    fi
  fi
  if [ "$stale" -eq 1 ]; then
    # Break the stale lock by an atomic rename: of several waiters only one gets the directory.
    rm -rf "$dir.stale.$$"
    if mv "$dir" "$dir.stale.$$" 2>/dev/null; then
      taken=$(cat "$dir.stale.$$/pid" 2>/dev/null || true)
      if [ "$taken" != "$owner" ]; then
        # Not the lock judged stale: another waiter broke that one and a new owner took the path
        # in between. Hand it back while nobody has claimed the path yet, and wait again.
        if mkdir "$dir" 2>/dev/null && [ -n "$taken" ]; then mv "$dir.stale.$$/pid" "$dir/pid" 2>/dev/null; fi
      fi
      rm -rf "$dir.stale.$$"
    fi
    nopid_since=""
    continue
  fi
  if [ "$announced" -eq 0 ]; then say_waiting; announced=1; fi
  if [ $(( $(date +%s) - start )) -ge "$wait_s" ]; then
    echo "run-heavy: waited ${wait_s}s for $dir" >&2
    exit 75
  fi
  sleep 2
done
release() {
  # Remove the lock only while it is still ours.
  if [ "$(cat "$dir/pid" 2>/dev/null || true)" = "$$" ]; then rm -rf "$dir"; fi
}
printf "%s  [%s, since %s]\n" "$*" "$PWD" "$(date +%H:%M:%S)" > "$owner_file" 2>/dev/null
trap release EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM
export AI_DEV_TEAM_HEAVY_HELD=1
run_command "$@"
[ "$rc" -eq 124 ] && [ -n "$limit" ] && timed_out "$@"
exit "$rc"
