#!/usr/bin/env bash
# Runs a CPU-heavy command (test suite, build, e2e, dependency audit, browser launch) for the ai-dev-team
# agents. At most `slots` heavy commands run at a time on this machine, at low CPU priority, so
# parallel agents (of every project on the machine) queue instead of saturating the CPU.
#
# Usage: $TEAM_BIN/run-heavy.sh <command> [args...]
#        $TEAM_BIN/run-heavy.sh --status      print every slot (free, or the command, directory and start time), the
#                               memory, I/O and disk gates, the waiter that holds free slots back from later callers
#                               and the waits of the last 60 minutes (ALARM: the slots starve)
# Fast lane: a known test runner naming 1-5 test files (fast_lane below) starts at once and takes no slot, under the
# same limits and clean-up, unless available RAM is under the floor or CPU threads / 2 such runs are live. Compiled
# stacks, e2e and browser runs, shell strings, scripts and any option not listed there queue.
# Queue: arrival order; a caller that got exit 75 keeps its place when the same command reruns within 5 minutes.
#        A waiter whose own slot count is not above the slots in use (AI_DEV_TEAM_SLOTS=1, a large build_gb) is passed by
#        later callers for AI_DEV_TEAM_AGED s, holds them back for as long again so the held slots drain, then starts
#        under the highest count of the callers waiting behind it: in its turn it gets the next free slot after 2 x AGED
#        at the latest (with nobody behind it, once the running commands end) and may run beside other commands, and a
#        later caller is held back for at most 2 x AGED (4 minutes) from its own arrival, however many such waiters are
#        ahead of it. The memory and I/O gates come on top of both.
# Log:   <lock>.log, one tab-separated line per run: end time, seconds waited, seconds run, exit code, lane, directory,
#        command (first 80 characters).
# Env:   AI_DEV_TEAM_LOCK       lock path (default: $TMPDIR or /tmp + ai-dev-team-heavy.lock; machine-wide; slot N > 1
#                               uses <lock>.N; without flock there is one slot, the directory <lock>.d holding the pid)
#        AI_DEV_TEAM_SLOTS      slots (default, sized from the machine at every call:
#                               max(1, min(online CPU threads / 4, (total RAM GB - heavy_min_free_gb) / build_gb)),
#                               build_gb from .ai-dev-team/local.md, else 3). The host's CPUs count: set it in a
#                               container limited by a cpuset. A low count is no exclusive run (see Queue).
#        AI_DEV_TEAM_LOCK_WAIT  max seconds to wait for a slot (default 1800)
#        AI_DEV_TEAM_AGED       seconds after which no later caller may start before a waiter (default 120; see Queue)
#        AI_DEV_TEAM_TIMEOUT    max seconds the command may run once it has a slot (default 1800; 0 = no limit).
#                               A hung test runner or build is killed instead of holding the slot and its
#                               caller forever; needs `timeout` (coreutils), else the command runs unlimited.
#        AI_DEV_TEAM_JOBS       parallel jobs inside the command (default: max(2, min(online CPU threads / slots, CPUs
#                               this caller may use, memory cap GB / 2))); exported as CARGO_BUILD_JOBS,
#                               CMAKE_BUILD_PARALLEL_LEVEL, MAKEFLAGS=-jN and RUST_TEST_THREADS unless the caller set
#                               them.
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
local_value() {
  [ -f "$local_md" ] && sed -n "s/^$1:[[:space:]]*\([0-9][0-9]*\).*/\1/p" "$local_md" | head -n 1
}
# CPUs online, the same for every caller: plain nproc follows the caller's CPU affinity, and nproc --all may count
# CPUs that are only possible. The list reads like 0-7,16-23.
online_cpus() {
  local n
  n=$(cat /sys/devices/system/cpu/online 2>/dev/null | tr ',' '\n' | awk -F- 'NF { n += $NF - $1 + 1 } END { print n }')
  [ -n "$n" ] || n=$(getconf _NPROCESSORS_ONLN 2>/dev/null || nproc --all 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null)
  [ "$n" -ge 1 ] 2>/dev/null || n=8
  echo "$n"
}
threads=$(online_cpus)
cpus=$(nproc 2>/dev/null || echo "$threads")
min_free_gb="${AI_DEV_TEAM_MIN_FREE_GB:-$(local_value heavy_min_free_gb)}"
[ -n "$min_free_gb" ] || min_free_gb=4
if [ -z "$slots" ]; then
  # Total RAM, not available: callers must agree on the count whatever runs now; mem_ok gates each start.
  # build_gb may have decimals, which awk reads as whole numbers in a locale with a decimal comma; without /proc
  # (macOS) the CPU bound alone.
  slots=$(( threads / 4 ))
  build_mb=""
  [ -f "$local_md" ] && build_mb=$(sed -n 's/^build_gb:[[:space:]]*\([0-9][0-9.]*\).*/\1/p' "$local_md" | head -n 1 \
    | LC_ALL=C awk '{printf "%d", $1 * 1024}')
  [ -n "$build_mb" ] && [ "$build_mb" -gt 0 ] 2>/dev/null || build_mb=3072
  total_mb=$(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null)
  if [ -n "$total_mb" ]; then
    ram_slots=$(( (total_mb - min_free_gb * 1024) / build_mb ))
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
jobs="${AI_DEV_TEAM_JOBS:-}"
if [ -z "$jobs" ]; then
  # The slots together use every thread, each job ~2 GB within the command's memory cap.
  jobs=$(( threads / slots ))
  [ "$cpus" -lt "$jobs" ] && jobs=$cpus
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
  LC_ALL=C awk '/^MemAvailable:/ {a=$2} /^SwapTotal:/ {t=$2} /^SwapFree:/ {f=$2}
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

# True when a test file or its helper drives a browser.
drives_browser() {
  grep -Eqi 'playwright|puppeteer|selenium|webdriver|integration_test|cypress|splinter|panther|dusk|page\.goto|browser\.newpage' \
    -- "$1" 2>/dev/null && return 0
  case "$1" in *.py) ;; *) return 1 ;; esac
  # Fixtures of a browser plugin are named by a parameter alone, with no import and no conftest.py.
  tr '\n' ' ' < "$1" | grep -Eq "def +[A-Za-z0-9_]+\(([^)]*[, ])?(page|new_page|browser|browser_context|new_context|context|driver|selenium)[ ,:)]|(usefixtures|getfixturevalue)\([^)]*[\"'](page|browser|context|driver|selenium)[\"']"
}
# True when the runner's own configuration ($2..: files named on the command line) starts a browser or cannot be read.
config_browser() {
  local prog=$1 d f re
  shift
  for f in "$@"; do [ -f "$f" ] || return 0; done
  case "$prog" in
    vitest)
      re="(^|[^A-Za-z])browser['\"]?[[:space:]]*[:,}]|@vitest/browser"
      set -- "$@" vitest.config.* vite.config.* vitest.workspace.* vitest.projects.* ;;
    jest)
      re='jest-(environment-)?(puppeteer|playwright)|(preset|testEnvironment|runner|globalSetup|setupFiles(AfterEnv)?)['\''"]?[[:space:]]*:.*(puppeteer|playwright|browser|selenium)'
      d=$PWD
      while [ "$d" != / ] && [ ! -e "$d/package.json" ] && ! ls "$d"/jest.config.* >/dev/null 2>&1; do d=$(dirname "$d"); done
      set -- "$@" "$d"/jest.config.* "$d/package.json" "$d"/jest-puppeteer.config.* ;;
    flutter|dart)
      re='(^|[^a-z])(chrome|firefox|safari|edge|browser)([^a-z]|$)|^[[:space:]]*include:'
      set -- "$@" dart_test.yaml "${HOME:-}/.dart_test.yaml" ${DART_TEST_CONFIG:+"$DART_TEST_CONFIG"} ;;
    phpunit)
      re='panther|dusk|selenium|webdriver'
      set -- "$@" phpunit.xml phpunit.xml.dist phpunit.dist.xml ;;
    pytest)
      [ -z "${PYTEST_ADDOPTS:-}" ] || return 0
      re='--(browser|headed|headless|driver)'
      d=$PWD
      while :; do
        set -- "$@" "$d/pytest.ini" "$d/.pytest.ini" "$d/pyproject.toml" "$d/tox.ini" "$d/setup.cfg"
        [ -e "$d/.git" ] || [ "$d" = / ] && break
        d=$(dirname "$d")
      done ;;
    *) return 1 ;;
  esac
  for f in "$@"; do
    [ -f "$f" ] && grep -Eqi -e "$re" -- "$f" 2>/dev/null && return 0
  done
  return 1
}
# conftest.py files that apply to test file $1: beside it and in every directory up to the repository root.
conftest_browser() {
  local d
  d=$(cd "$(dirname "$1")" 2>/dev/null && pwd) || return 0
  while :; do
    if [ -f "$d/conftest.py" ]; then
      drives_browser "$d/conftest.py" && return 0
      grep -Eqi 'browser|chrom|firefox|webkit' "$d/conftest.py" 2>/dev/null && return 0
    fi
    [ -e "$d/.git" ] || [ "$d" = / ] && return 1
    d=$(dirname "$d")
  done
}
# True for a test runner that names 1-5 existing test files with options that cannot widen the run. `valued` options
# take the next word or `=value`, `eq` ones only `=value`, `flags` neither.
fast_lane() {
  local a f prog name value valued eq="" flags n=0 want=""
  local -a configs=()
  case "$1" in
    npx) shift; while [ "${1:-}" = --no-install ] || [ "${1:-}" = --yes ] || [ "${1:-}" = -y ]; do shift; done ;;
    pnpm|yarn) shift; [ "${1:-}" = exec ] && shift ;;
  esac
  [ "$#" -ge 2 ] || return 1
  case "$PWD/" in */[Ee]2[Ee]/*|*/integration_test/*) return 1 ;; esac
  prog=${1##*/}
  case "$1" in "$prog"|*/bin/"$prog"|*/.bin/"$prog") ;; *) return 1 ;; esac
  shift
  case "$prog" in
    flutter|dart)
      [ "$1" = test ] || return 1
      shift
      valued="-j --concurrency -r --reporter --file-reporter --name --plain-name -N -t --tags -x --exclude-tags --timeout --test-randomize-ordering-seed"
      [ "$prog" = dart ] && valued="$valued -n" || valued="$valued --dart-define --dart-define-from-file --coverage-path"
      flags="--no-pub --pub --update-goldens --coverage --branch-coverage --fail-fast --run-skipped --color --no-color -v --verbose --offline --test-assets --no-test-assets --track-widget-creation --no-track-widget-creation --ignore-timeouts --chain-stack-traces" ;;
    vitest)
      [ "$1" = run ] && shift
      valued="-t --testNamePattern --reporter --outputFile --maxWorkers --minWorkers --maxConcurrency --testTimeout --hookTimeout --teardownTimeout --pool --environment --bail --config -c"
      flags="--run --no-watch --watch=false --no-coverage --coverage=false --globals --silent --color --no-color --passWithNoTests -u --update --no-file-parallelism --no-isolate --logHeapUsage --allowOnly" ;;
    jest)
      valued="-t --testNamePattern -w --maxWorkers --testTimeout --env --config -c"
      eq="--reporters --bail"
      flags="-i --runInBand -b --bail --ci --verbose --silent --passWithNoTests --runTestsByPath --watch=false --watchAll=false --no-watchman --watchman=false --colors --no-color --no-coverage --coverage=false --forceExit --detectOpenHandles -u --updateSnapshot --no-cache --logHeapUsage -e --expand" ;;
    node)
      [ "$1" = --test ] || return 1
      shift
      valued="--import --require -r --test-reporter --test-reporter-destination --test-name-pattern --test-skip-pattern --test-concurrency --test-timeout"
      eq="--env-file"
      flags="--experimental-strip-types --experimental-test-module-mocks --experimental-vm-modules --enable-source-maps --no-warnings --test-force-exit --test-only --test-update-snapshots --expose-gc" ;;
    phpunit)
      valued="--filter --group --exclude-group -c --configuration --bootstrap --log-junit --order-by --random-order-seed -d"
      eq="--colors"
      flags="--testdox --stop-on-failure --stop-on-error --stop-on-defect --colors --no-coverage --no-progress --no-output --do-not-cache-result --display-warnings --display-deprecations --display-notices --display-errors --display-skipped --display-incomplete --fail-on-warning --fail-on-risky -v --verbose --debug --process-isolation" ;;
    pytest)
      valued="-k -m -n --numprocesses --maxfail --tb --timeout --durations -W --color --log-cli-level --junitxml --junit-xml -c"
      eq="--capture"
      flags="-q -qq --quiet -v -vv -vvv --verbose -x --exitfirst -s -l --showlocals -ra -rA -rs -rf --no-cov --no-header --no-summary --lf --last-failed --ff --failed-first --nf --sw --stepwise --disable-warnings --strict-markers --strict-config --cache-clear" ;;
    *) return 1 ;;
  esac
  for a in "$@"; do
    f=${a#"$PWD"/}
    case "$f" in *[Ee]2[Ee]*|*integration_test*|*cypress*|*.cy.*|*[Pp]laywright*) return 1 ;; esac
    name=""
    value=$a
    if [ -n "$want" ]; then
      name=$want
      want=""
    else
      case "$a" in
        --*=*)
          case " $flags " in *" $a "*) continue ;; esac
          name=${a%%=*}
          value=${a#*=}
          case " $valued $eq " in *" $name "*) ;; *) return 1 ;; esac ;;
        -[jnw][0-9]*)
          name=$(printf '%s' "$a" | cut -c1-2)
          case " $valued " in *" $name "*) continue ;; *) return 1 ;; esac ;;
        -*[[:space:]]*) return 1 ;;
        -*)
          case " $flags " in *" $a "*) continue ;; esac
          case " $valued " in *" $a "*) want=$a; continue ;; esac
          return 1 ;;
      esac
    fi
    case "$name" in
      "") ;;
      -c|--config|--configuration) configs+=("$value"); continue ;;
      --env|--environment|--import|--require|--bootstrap)
        case "$value" in *[Bb]rowser*|*[Pp]uppeteer*|*[Ss]elenium*|*[Ww]ebdriver*) return 1 ;; esac
        continue ;;
      *) continue ;;
    esac
    f=${f%%::*}
    [ -f "$f" ] || return 1
    case "${f##*/}" in *[Tt]est*|*[Ss]pec*) ;; *) return 1 ;; esac
    drives_browser "$f" && return 1
    [ "$prog" = pytest ] && conftest_browser "$f" && return 1
    n=$(( n + 1 ))
  done
  [ -z "$want" ] && [ "$n" -ge 1 ] && [ "$n" -le 5 ] || return 1
  ! config_browser "$prog" ${configs[@]+"${configs[@]}"}
}

slot_lock() { if [ "$1" -eq 1 ]; then echo "$lock"; else echo "$lock.$1"; fi; }

if [ "$#" -eq 0 ]; then
  echo "usage: $0 <command> [args...] | --status" >&2
  exit 64
fi

cmdline="$*"
queue="$lock.queue"
wait_log="$lock.log"
fast_dir="$lock.fast"
rejoin_dir="$lock.rejoin"
rejoin_s=300
slot_free() {
  # A slot is free when its lock can be taken right now (the lock is released before the probe returns).
  command -v flock >/dev/null 2>&1 || { [ ! -d "$lock.d" ]; return; }
  # Shared: two probes at the same moment must not take each other for a holder.
  flock -s -n "$(slot_lock "$1")" true 2>/dev/null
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
    else echo "slot $i/$slots: $(owner_line "$i")"; fi
  done
  mem_line
  [ -n "$(io_full)" ] && echo "io: pressure full avg10 $(io_full)% (start gate ${io_max}%)"
  [ -n "$(disk_free_gb)" ] && echo "disk: $(disk_free_gb) GB free here (start gate ${disk_min} GB)"
  hold_line
  wait_line
  return 0
}
mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null || echo 0; }
# A waiter's ticket counts while its process lives and refreshed it in the last 10 s.
ticket_live() { kill -0 "$2" 2>/dev/null && [ $(( $3 - $(mtime "$1") )) -le 10 ]; }
flat() { printf '%s' "$1" | tr '[:cntrl:]' ' '; }
self_line() { printf '%s  [%s, since %s]\n' "$1" "$(flat "$PWD")" "$(date +%H:%M:%S)"; }
# Line 1: command, directory, start time; line 2: the wrapper's pid. The command stays whole: rule-checks.sh disk
# keeps the build output of a worktree whose path it finds there.
write_owner() { ( umask 077; rm -f "$1"; { self_line "$(flat "$cmdline")"; echo $$; } > "$1" ) 2>/dev/null; }
# What holds slot $1; `unknown` when its owner file was left by a process that is gone.
owner_line() {
  local f p
  f="$(slot_lock "$1").owner"
  p=$(sed -n 2p "$f" 2>/dev/null)
  case "$p" in
    ''|*[!0-9]*) ;;
    *) kill -0 "$p" 2>/dev/null || { echo unknown; return; } ;;
  esac
  sed -n 1p "$f" 2>/dev/null | grep . || echo unknown
}
# Slot waits and runs of the last 60 minutes, those still going included, so starvation shows before a wait ends.
# ALARM only while someone waits or just gave up: old waits must not hold back work on an idle machine.
wait_line() {
  local now f t p w i own began
  now=$(date +%s)
  {
    cat "$wait_log" 2>/dev/null
    for f in "$queue"/*; do
      [ -f "$f" ] && read -r t p w 2>/dev/null < "$f" || continue
      case "$t$p" in *[!0-9]*|'') continue ;; esac
      # Line 2 is the start of this attempt: the wait before an exit 75 is in the log already.
      began=$(sed -n 2p "$f" 2>/dev/null)
      case "$began" in ''|*[!0-9]*) began=$t ;; esac
      ticket_live "$f" "$p" "$now" && printf '%s\t%s\t0\t-\twaiting\t%s\t\n' "$now" $(( now - began )) $(( now - t ))
    done
    for i in $(slot_ids); do
      f="$(slot_lock "$i").owner"
      [ -f "$f" ] && ! slot_free "$i" || continue
      own=$(owner_line "$i")
      [ "$own" != unknown ] || continue
      own=${own%, since *}
      printf '%s\t0\t%s\t-\tslot\t%s\t%s\n' "$now" $(( now - $(mtime "$f") )) "${own##*  [}" \
        "$(printf '%s' "${own%  [*}" | cut -c1-80)"
    done
  } | awk -F'\t' -v now="$now" '
    function part(a, b) { if (a < now - 3600) a = now - 3600; if (b > now) b = now; return b > a ? b - a : 0 }
    NF >= 7 && $1 ~ /^[0-9]+$/ && $5 != "fast" {
      waited += part($1 - $3 - $2, $1 - $3)
      if ($5 == "waiting") { waiting++; if ($6 > longest) longest = $6; next }
      if ($4 == 75 && $3 == 0 && $1 >= now - 300) gave_up++
      r = part($1 - $3, $1); ran += r
      k = $7 " [" $6 "]"; held[k] += r; if (held[k] > most) { most = held[k]; top = k }
    }
    END {
      total = waited + ran; share = total ? int(100 * waited / total) : 0
      alarm = gave_up || (waiting && (longest > 600 || (waited > 1200 && 2 * waited > total)))
      printf "last 60 min: %swaited %d min, ran %d min, wait share %d%%, longest current wait %d min", \
        alarm ? "ALARM, callers wait too long for a slot: " : "", waited / 60, ran / 60, share, longest / 60
      if (alarm && gave_up) printf ", %d gave up (exit 75) in the last 5 min", gave_up
      if (alarm && top != "") printf "; slots held longest by %s, %d min", top, most / 60
      print ""
    }'
}
start=""
got_at=""
lane=slot
# Never fails the caller: a log that cannot be written is skipped.
log_run() {
  local now line
  [ -n "$start" ] || return 0
  now=$(date +%s)
  line=$(printf '%s\t%s\t%s\t%s\t%s\t%s\t%s' "$now" $(( ${got_at:-$now} - start )) $(( now - ${got_at:-$now} )) "$1" \
    "$lane" "$(flat "$PWD")" "$(flat "$cmdline" | cut -c1-80)")
  (
    umask 077
    if command -v flock >/dev/null 2>&1; then exec 8>>"$wait_log.lock" && flock -w 5 8; fi
    printf '%s\n' "$line" >> "$wait_log"
    if [ "$(wc -c < "$wait_log")" -gt 262144 ]; then
      tail -n 500 "$wait_log" > "$wait_log.tmp" && mv -f "$wait_log.tmp" "$wait_log"
    fi
  ) >/dev/null 2>&1
  return 0
}
ticket=""
fast_file=""
holding=0
on_exit() {
  local code=$?
  # The owner file goes while the slot is still held, or it would name this run for the next holder.
  if [ "$holding" -eq 1 ]; then rm -f "$(slot_lock "${got:-1}").owner"; release; fi
  [ -n "$ticket" ] && rm -f "$ticket"
  [ -n "$fast_file" ] && rm -f "$fast_file"
  # A caller stopped by a signal while it waits leaves with no code of its own.
  [ -z "$got_at" ] && [ "$code" -ne 75 ] && code=143
  log_run "$code"
}
# Claims a place in the fast lane; refused when CPU threads / 2 of its runs are live (two claiming the last place at
# once may both be refused, and then queue).
fast_room() {
  local f p n=0 max=$(( threads / 2 ))
  [ "$max" -ge 1 ] || max=1
  mkdir -p "$fast_dir" 2>/dev/null
  fast_file="$fast_dir/$$"
  if echo $$ 2>/dev/null > "$fast_file"; then
    for f in "$fast_dir"/*; do
      p=${f##*/}
      if kill -0 "$p" 2>/dev/null; then n=$(( n + 1 )); else rm -f "$f"; fi
    done
    [ "$n" -le "$max" ] && return 0
  fi
  rm -f "$fast_file"
  fast_file=""
  return 1
}
rejoin_key() { printf '%s\n%s' "$PWD" "$cmdline" | cksum | tr ' ' '-'; }
# Arrival time left by an identical caller that got exit 75; the rename lets only one of several reruns take it.
claim_arrival() {
  local f key t
  key=$(rejoin_key)
  for f in "$rejoin_dir"/*; do
    [ -f "$f" ] || continue
    if [ $(( $(date +%s) - $(mtime "$f") )) -gt "$rejoin_s" ]; then rm -f "$f"; continue; fi
    case "${f##*/}" in "$key".*) ;; *) continue ;; esac
    mv "$f" "$rejoin_dir/.claim.$$" 2>/dev/null || continue
    read -r t < "$rejoin_dir/.claim.$$"
    rm -f "$rejoin_dir/.claim.$$"
    case "$t" in ''|*[!0-9]*) continue ;; esac
    echo "$t"
    return
  done
}
join_queue() {
  start=$(date +%s)
  arrived=$(claim_arrival)
  [ -n "$arrived" ] || arrived=$start
  mkdir -p "$queue" 2>/dev/null
  ticket="$queue/$$"
  # Arrival, pid, slot count; the start of this attempt; the command for --status.
  ( umask 077; rm -f "$ticket"
    { echo "$arrived $$ $slots"; echo "$start"; self_line "$(flat "$cmdline" | cut -c1-80)"; } > "$ticket" ) 2>/dev/null \
    || ticket=""
  trap on_exit EXIT
}
give_up() {
  echo "run-heavy: waited ${wait_s}s for a heavy slot" >&2
  mkdir -p "$rejoin_dir" 2>/dev/null
  echo "$arrived" 2>/dev/null > "$rejoin_dir/.new.$$" && mv -f "$rejoin_dir/.new.$$" "$rejoin_dir/$(rejoin_key).$$" 2>/dev/null
  exit 75
}
# Number of slots other than $1 that are held right now, by any project on the machine.
others_busy() {
  local i n=0
  for i in $(slot_ids); do
    if [ "$i" -ne "$1" ] && ! slot_free "$i"; then n=$(( n + 1 )); fi
  done
  echo "$n"
}
aged_s="${AI_DEV_TEAM_AGED:-120}"
printf '%s' "$aged_s" | grep -Eq '^[0-9]+$' || aged_s=120
# "arrival pid slot-count" of every live waiter, first in line first. A ticket not refreshed for 10 s or of a gone
# process does not count.
live_waiters() {
  local f t p w now
  now=$(date +%s)
  for f in "$queue"/*; do
    [ -f "$f" ] && read -r t p w 2>/dev/null < "$f" || continue
    case "$t$p" in *[!0-9]*|'') continue ;; esac
    case "$w" in ''|*[!0-9]*) w=1 ;; esac
    if ! kill -0 "$p" 2>/dev/null; then rm -f "$f"; continue; fi
    ticket_live "$f" "$p" "$now" && echo "$t $p $w"
  done | sort -n -k1,1 -k2,2
}
# Callers that queued before this one and either could start now (their own slot count above the slots in use) or have
# waited $aged_s s: held slots then drain for them, else overlapping commands of a project with more slots starve them.
waiters_ahead() {
  [ -n "$ticket" ] || { echo 0; return; }
  live_waiters | awk -v me=$$ -v since="$arrived" -v busy="$(others_busy 0)" -v old=$(( $(date +%s) - aged_s )) '
    ($1 < since || ($1 == since && $2 < me)) && ($3 > busy || $1 <= old) { n++ }
    END { print n + 0 }'
}
# This caller starts while fewer slots than this are in use: its own count, or after 2 x $aged_s s the highest count of
# the live waiters. One of those would take the free slot next, so going first adds no command to the machine.
start_cap() {
  if [ -z "$ticket" ] || [ $(( $(date +%s) - arrived )) -lt $(( 2 * aged_s )) ]; then echo "$slots"; return; fi
  live_waiters | awk -v cap="$slots" '$3 > cap { cap = $3 } END { print cap }'
}
# Printed while the first waiter has aged and callers behind it could start. No time: its gates have no fixed end, and
# the next waiter may hold them as well. A ticket with no command line is of a version that waits for a low count.
hold_line() {
  local held busy name why="" gate="it waits at its memory or I/O gate, or starts within seconds"
  busy=$(others_busy 0)
  held=$(live_waiters | awk -v busy="$busy" -v old=$(( $(date +%s) - aged_s )) '
    NR == 1 { if ($1 > old) exit; first = $0 }
    NR > 1 && $3 > busy { later++ }
    END { if (later) print first, later }')
  [ -n "$held" ] || return 0
  # shellcheck disable=SC2086
  set -- $held
  name=$(sed -n 3p "$queue/$2" 2>/dev/null)
  [ "$3" -gt "$busy" ] || why="it counts $3 slot(s), $busy in use"
  if [ -z "$why" ]; then why=$gate
  elif [ -n "$name" ] && [ $(( $(date +%s) - $1 )) -ge $(( 2 * aged_s )) ]; then why="$why; $gate"; fi
  echo "queue: ${name:-pid $2} holds $4 later caller(s) back from a free slot: $why"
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

# A chain in `bash -c` holds its slot for the sum of its parts.
case "$1:${2:-}" in
  bash:-c|bash:-lc|bash:-ec|sh:-c|sh:-ec)
    heavy_parts=$(printf '%s\n' "${3:-}" | tr ';&|()' '\n\n\n\n\n' | grep -Ec \
      '(^|[[:space:]/])(flutter (test|build|analyze|drive)|dart (test|analyze)|cargo (build|test|check|clippy|nextest)|gradlew?|mvnw?|xcodebuild|swift (build|test)|go (build|test|vet)|(npm|pnpm|yarn|bun) (run )?(test|build|e2e|ci)|vitest|jest|pytest|phpunit|paratest|playwright|tsc|make|docker (compose )?build)([[:space:]:]|$)|(^|[[:space:]/])(ci|test|tests|build|e2e|check)[A-Za-z0-9_-]*\.sh([[:space:]]|$)')
    if [ "$heavy_parts" -ge 2 ]; then
      echo "run-heavy: this $1 -c chains $heavy_parts heavy commands and holds one slot until the last one ends." >&2
      echo "run-heavy: call run-heavy.sh for each of them instead, so other callers run in between (COST-23)" >&2
    fi ;;
esac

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

conclude() {
  if [ "$oom" -eq 1 ]; then
    echo "run-heavy: killed at the ${max_gb} GB memory cap (heavy_max_gb), exit 137: $*" >&2
    echo "run-heavy: report it; lower the command's workers, or the user raises heavy_max_gb in local.md" >&2
    exit 137
  fi
  [ "$rc" -eq 124 ] && [ -n "$limit" ] && timed_out "$@"
  exit "$rc"
}

if fast_lane "$@" && mem_ok && fast_room; then
  start=$(date +%s)
  got_at=$start
  lane=fast
  trap on_exit EXIT
  trap 'on_signal 130' INT
  trap 'on_signal 143' TERM
  run_command "$@"
  conclude "$@"
fi

if command -v flock >/dev/null 2>&1; then
  # Take the first free slot; check again every 2 s until AI_DEV_TEAM_LOCK_WAIT. Callers queue in arrival order:
  # one that finds an earlier live waiter does not take a freed slot, or an agent calling again right after its own
  # command ended would win every slot back before a waiter polls.
  release() { exec 9>&-; }
  join_queue
  announced=0
  mem_announced=0
  io_announced=0
  queued_announced=0
  got=0
  while [ "$got" -eq 0 ]; do
    [ -n "$ticket" ] && touch "$ticket" 2>/dev/null
    i=1
    cap=$(start_cap)
    ahead=$(waiters_ahead)
    if [ "$ahead" -gt 0 ]; then
      i=$(( cap + 1 ))
      if [ "$queued_announced" -eq 0 ]; then
        echo "run-heavy: queued behind $ahead earlier caller(s)" >&2
        queued_announced=1
      fi
    fi
    while [ "$i" -le "$cap" ]; do
      exec 9>>"$(slot_lock "$i")"
      if flock -n 9; then got=$i; break; fi
      exec 9>&-
      i=$(( i + 1 ))
    done
    # The cap is machine-wide: slots held beyond this caller's own (a project sized for more) count too.
    if [ "$got" -ne 0 ] && [ "$(others_busy "$got")" -ge "$cap" ]; then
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
    [ $(( $(date +%s) - start )) -lt "$wait_s" ] || give_up
    sleep 2
  done
  got_at=$(date +%s)
  [ -n "$ticket" ] && rm -f "$ticket"
  write_owner "$(slot_lock "$got").owner"
  holding=1
  trap 'on_signal 130' INT
  trap 'on_signal 143' TERM
  # 9>&-: the command does not inherit the lock, so daemons it keeps (Gradle, Flutter, test containers)
  # cannot hold the slot after it exits.
  export AI_DEV_TEAM_HEAVY_HELD=1
  run_command "$@" 9>&-
  conclude "$@"
fi

# Fallback for systems without flock (macOS): an atomic mkdir lock. The owner pid is written
# atomically (pid.tmp then mv), so a reader sees either no pid or the whole pid.
dir="$lock.d"
release() {
  # Remove the lock only while it is still ours.
  if [ "$(cat "$dir/pid" 2>/dev/null || true)" = "$$" ]; then rm -rf "$dir"; fi
}
join_queue
nopid_since=""
announced=0
while :; do
  [ -n "$ticket" ] && touch "$ticket" 2>/dev/null
  if [ "$(waiters_ahead)" -eq 0 ] && mkdir "$dir" 2>/dev/null; then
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
  [ $(( $(date +%s) - start )) -lt "$wait_s" ] || give_up
  sleep 2
done
got_at=$(date +%s)
[ -n "$ticket" ] && rm -f "$ticket"
write_owner "$lock.owner"
holding=1
trap 'on_signal 130' INT
trap 'on_signal 143' TERM
export AI_DEV_TEAM_HEAVY_HELD=1
run_command "$@"
conclude "$@"
