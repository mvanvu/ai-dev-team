#!/usr/bin/env bash
# Runs a CPU-heavy command (test suite, build, e2e, dependency audit, browser launch) for the ai-dev-team
# agents. One starts while this machine's CPU and RAM are under AI_DEV_TEAM_MAX_LOAD %, at low CPU priority, so
# parallel agents (of every project on the machine) queue instead of saturating it.
#
# Usage: $TEAM_BIN/run-heavy.sh <command> [args...]
#        $TEAM_BIN/run-heavy.sh --status      print every slot (free, or the command, directory, start time and RAM
#                               need), CPU and RAM against the start gate, the I/O and disk gates, why the first waiter
#                               waits and the waits of the last 60 minutes (ALARM: callers starve); commands are cut
#                               to 120 bytes, --status --whole prints them in full
# Start: at once while no other heavy command runs. Beside others, when all of these hold: the CPU was busy for less
#        than MAX_LOAD % of the last START_GAP s (waiting for I/O counts as idle); RAM in use + this command's need +
#        what each running one may still grow to its own need is at most MAX_LOAD % of the total; and the last start is
#        START_GAP s old. A slot is only the lock file a running command holds: <n>/<m> in --status is no limit unless
#        AI_DEV_TEAM_SLOTS is set.
# Need:  the highest RAM peak of the last 5 runs of the same command in the same directory that ended with 0 (Log
#        below) plus 20 %, at least 256 MB; without one `build_gb` of .ai-dev-team/local.md, else 1.5 GB. A run that
#        failed, was killed or timed out since can only raise it. RAM is what the systemd scope holds without page
#        cache, read every 0.2 s, for the peak and for what a running command uses now, so not what docker or a build
#        daemon does for it; a command without a scope records none and counts its full need.
# Fast lane: a known test runner naming 1-5 test files (fast_lane below) starts at once and takes no slot, under the
# same limits and clean-up, unless the RAM rule above refuses it (at most 1.5 GB until a run is recorded) or CPU
# threads / 2 such runs are live. Compiled stacks, e2e and browser runs, shell strings, scripts and any option not
# listed there queue. So does every `flutter test`; one naming 1-5 such files only keeps the smaller RAM need (at
# most 1.5 GB until a run is recorded).
# Queue: the next start goes to the working directory with the fewest heavy commands running or ahead in the queue;
#        between equal ones to the one that got nothing for longest, counted from its waiter's arrival or the last
#        start or end of a run there, so one command does not wait behind eight of another caller. Inside a directory:
#        arrival order. A directory that got nothing for 20 minutes while it waits goes before all others: less would
#        end the sharing on a busy machine, where waits take minutes, and it leaves 10 of the 30 minutes of LOCK_WAIT.
#        A caller that got exit 75 keeps its arrival time when the same command reruns within 5 minutes.
#        A waiter held back only by its own RAM need or its own AI_DEV_TEAM_SLOTS is passed by callers behind it that
#        fit until it has waited AI_DEV_TEAM_AGED s; then none behind it starts and the running commands drain for it.
# Log:   <lock>.log, one tab-separated line per run: end time, seconds waited, seconds run, exit code, lane, directory,
#        command (first 80 bytes), peak RAM in MB (- when not measured), checksum of directory and whole command.
# Env:   AI_DEV_TEAM_LOCK       lock path (default: $TMPDIR or /tmp + ai-dev-team-heavy.lock; machine-wide; slot N > 1
#                               uses <lock>.N, <lock>.start serialises the starts; without flock one command runs at a
#                               time, the directory <lock>.d holding the pid)
#        AI_DEV_TEAM_MAX_LOAD   the CPU and RAM share in % from which commands wait (default 90)
#        AI_DEV_TEAM_START_GAP  seconds between two starts, and the time the CPU share is averaged over (default 10;
#                               0 = neither the pause nor the CPU rule)
#        AI_DEV_TEAM_SLOTS      most heavy commands at once, this one included (default: none, or online CPU threads / 4
#                               where /proc cannot be read, as on macOS). The host's load counts: set it in a container
#                               limited by a cpuset or a memory limit.
#        AI_DEV_TEAM_LOCK_WAIT  max seconds to wait for a start (default 1800)
#        AI_DEV_TEAM_AGED       seconds for which a waiter that does not fit is passed (default 120; see Queue)
#        AI_DEV_TEAM_TIMEOUT    max seconds the command may run once it has a slot (default 1800; 0 = no limit).
#                               A hung test runner or build is killed instead of holding the slot and its
#                               caller forever; needs `timeout` (coreutils), else the command runs unlimited.
#        AI_DEV_TEAM_JOBS       parallel jobs inside the command (default: the CPUs this caller may use while no other
#                               heavy command runs, else the CPU threads idle at its start; at most memory cap GB / 2,
#                               at least 2). Exported to the command, also as CARGO_BUILD_JOBS,
#                               CMAKE_BUILD_PARALLEL_LEVEL, MAKEFLAGS=-jN and RUST_TEST_THREADS unless the caller set
#                               them; a tool that reads none gets it on its command line: sh -c 'x -j $AI_DEV_TEAM_JOBS'.
#        AI_DEV_TEAM_MAX_GB     hard memory cap of one heavy command's scope (MemoryMax; default: `heavy_max_gb` in
#                               local.md, else the RAM left under MAX_LOAD % at its start, less what running commands
#                               may still take, and at least 4, `build_gb` and its recorded need, runs killed at a cap
#                               left out; 0 = no cap). There a command first gives back its own page cache and, when
#                               that is not enough, is killed (exit 137) instead of pushing the machine into swap.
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
#        AI_DEV_TEAM_PROC_DIR, AI_DEV_TEAM_CGROUP_DIR  folders read in place of /proc and /sys/fs/cgroup (tests)
# Exit:  the command's exit code, 75 when the wait for a start timed out, 76 when the disk stayed too full to start,
#        124 when the command ran past the timeout.
# While waiting it prints to stderr each reason once, and what holds each slot (command, directory = project, start
# time).
# The command runs at low CPU and idle I/O priority (`nice`, `ionice -c3`) in its own systemd user scope with a low
# CPU weight and the MemoryMax above (or its own session without systemd), so the desktop keeps its memory and page
# cache while a build writes gigabytes. The processes it leaves behind (a test fake that ignores SIGTERM, a server a
# failed test never stopped) are found and stopped when it ends, and named on stderr as a leak to report.
set -u

lock="${AI_DEV_TEAM_LOCK:-${TMPDIR:-/tmp}/ai-dev-team-heavy.lock}"
wait_s="${AI_DEV_TEAM_LOCK_WAIT:-1800}"
run_s="${AI_DEV_TEAM_TIMEOUT:-1800}"
limit=""
if [ "$run_s" != "0" ] && command -v timeout >/dev/null 2>&1; then
  limit="timeout -k 30 $run_s"
fi

local_md=.ai-dev-team/local.md
if [ ! -f "$local_md" ]; then
  # a git worktree has no copy of the git-ignored local.md: read the main worktree's
  common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  [ -n "$common" ] && local_md="$(dirname "$common")/.ai-dev-team/local.md"
fi
local_value() {
  [ -f "$local_md" ] && sed -n "s/^$1:[[:space:]]*\([0-9][0-9]*\).*/\1/p" "$local_md" | head -n 1
}
# $1 when it is a whole number up to six digits, else $2.
whole() { case "$1" in ''|*[!0-9]*|???????*) echo "$2" ;; *) echo "$(( 10#$1 ))" ;; esac; }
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

proc="${AI_DEV_TEAM_PROC_DIR:-/proc}"
cgroups="${AI_DEV_TEAM_CGROUP_DIR:-/sys/fs/cgroup}"
max_load=$(whole "${AI_DEV_TEAM_MAX_LOAD:-}" 90)
[ "$max_load" -ge 1 ] && [ "$max_load" -le 100 ] || max_load=90
gap_s=$(whole "${AI_DEV_TEAM_START_GAP:-}" 10)
live=0
grep -qs '^MemAvailable:' "$proc/meminfo" && grep -qs '^cpu ' "$proc/stat" && live=1

flocks=0
command -v flock >/dev/null 2>&1 && flocks=1
slots="${AI_DEV_TEAM_SLOTS:-}"  # empty: no ceiling
[ -n "$slots" ] || [ "$live" -eq 1 ] || slots=$(( threads / 4 ))
[ "$flocks" -eq 1 ] || slots=1
if [ -n "$slots" ]; then [ "$slots" -ge 1 ] 2>/dev/null || slots=1; fi

# build_gb may have decimals, which awk reads as whole numbers in a locale with a decimal comma.
default_need_mb=1536
build_mb=""
[ -f "$local_md" ] && build_mb=$(sed -n 's/^build_gb:[[:space:]]*\([0-9][0-9.]*\).*/\1/p' "$local_md" | head -n 1 \
  | LC_ALL=C awk '{printf "%d", $1 * 1024}')
[ -n "$build_mb" ] && [ "$build_mb" -gt 0 ] 2>/dev/null || build_mb=0
need_mb=$build_mb
[ "$need_mb" -gt 0 ] || need_mb=$default_need_mb

cpu_pct="${AI_DEV_TEAM_CPU_PCT:-$(local_value heavy_cpu_pct)}"
[ -n "$cpu_pct" ] || cpu_pct=0
keep="${AI_DEV_TEAM_KEEP:-GradleDaemon|KotlinCompileDaemon|kotlin-daemon|sccache|ccache|flutter_tools|dart.*frontend_server}"

io_max="${AI_DEV_TEAM_IO_MAX:-40}"
io_wait_s="${AI_DEV_TEAM_IO_WAIT:-300}"
# Percent of the last 10 s in which every task stalled on I/O; empty without PSI (macOS, old kernels).
io_full() { awk '/^full/ {split($2, a, "="); print int(a[2])}' "$proc/pressure/io" 2>/dev/null; }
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

mem_line() {
  [ -r "$proc/meminfo" ] || return 0
  LC_ALL=C awk '/^MemAvailable:/ {a=$2} /^SwapTotal:/ {t=$2} /^SwapFree:/ {f=$2}
       END {printf "memory: %.1f GB available, swap %.1f/%.1f GB used", a/1048576, (t-f)/1048576, t/1048576}' "$proc/meminfo"
  if [ -r "$proc/pressure/memory" ]; then
    awk '/^some/ {split($2, a, "="); printf ", pressure avg10 %s%%", a[2]}' "$proc/pressure/memory"
  fi
  echo
}
mem_used=0
mem_total=0
mem_limit=0
read_mem() {
  [ "$live" -eq 1 ] || return 0
  # shellcheck disable=SC2046
  set -- $(awk '/^MemTotal:/ {t=$2} /^MemAvailable:/ {a=$2} END {printf "%d %d", (t-a)/1024, t/1024}' "$proc/meminfo")
  mem_used=$1
  mem_total=$2
  mem_limit=$(( mem_total * max_load / 100 ))
}
# Whether $1 MB more fit beside what is in use and what the running commands may still take.
ram_fits() { [ "$live" -eq 0 ] || [ $(( mem_used + reserved + $1 )) -le "$mem_limit" ]; }

# Busy and all ticks since boot. %.0f: mawk prints a large number as 1.6e+10. Idle and iowait are not busy.
cpu_ticks() {
  LC_ALL=C awk '/^cpu / { for (i = 2; i <= 9; i++) t += $i; printf "%.0f %.0f\n", t - $5 - $6, t; exit }' "$proc/stat"
}
cpu_busy=""
# Sets cpu_busy from the ticks $1 $2 and the later ones $3 $4; iowait can fall, so the share is clamped.
cpu_share() {
  cpu_busy=0
  [ "$4" -gt "$2" ] && cpu_busy=$(( ($3 - $1) * 100 / ($4 - $2) ))
  if [ "$cpu_busy" -lt 0 ]; then cpu_busy=0; elif [ "$cpu_busy" -gt 100 ]; then cpu_busy=100; fi
}
cpu_seen=()
# Called at every poll: cpu_busy is the share since the newest reading at least $gap_s old, empty until there is one.
cpu_poll() {
  [ "$live" -eq 1 ] || return 0
  local now
  now=$(date +%s)
  cpu_seen+=("$now $(cpu_ticks)")
  while [ "${#cpu_seen[@]}" -gt 1 ] && [ $(( now - ${cpu_seen[1]%% *} )) -ge "$gap_s" ]; do
    cpu_seen=("${cpu_seen[@]:1}")
  done
  [ $(( now - ${cpu_seen[0]%% *} )) -ge "$gap_s" ] || return 0
  # shellcheck disable=SC2086
  cpu_share ${cpu_seen[0]#* } ${cpu_seen[${#cpu_seen[@]} - 1]#* }
}
# The share of the next half second, for callers that cannot wait for an average.
cpu_glance() {
  [ "$live" -eq 1 ] || return 0
  local before
  before=$(cpu_ticks)
  [ "$gap_s" -eq 0 ] || sleep 0.5
  # shellcheck disable=SC2046,SC2086
  cpu_share $before $(cpu_ticks)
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
      [ "$prog" = dart ] || queues=1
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
# Reads stdin; without the tool nothing of it is shown.
masked() { "$(dirname "$0")/tool" mask 2>/dev/null || echo "(command not shown: the mask of secrets did not run)"; }
queue="$lock.queue"
wait_log="$lock.log"
fast_dir="$lock.fast"
rejoin_dir="$lock.rejoin"
rejoin_s=300
slot_free() {
  # A slot is free when its lock can be taken right now (the lock is released before the probe returns).
  [ "$flocks" -eq 1 ] || { [ ! -d "$lock.d" ]; return; }
  # Shared: two probes at the same moment must not take each other for a holder.
  flock -s -n "$(slot_lock "$1")" true 2>/dev/null
}
# Every slot number that any project on this machine has used: 1 and the <lock>.N files.
slot_ids() {
  local f n
  echo 1
  [ "$flocks" -eq 1 ] || return 0
  for f in "$lock".[0-9]*; do
    n=${f#"$lock".}
    case $n in *[!0-9]*|'') continue ;; esac
    [ "$n" -gt 1 ] && echo "$n"
  done | sort -n
}
# RAM in MB that the scope of wrapper $1 uses now, page cache left out: MemAvailable counts that as free. Empty when it
# cannot be read. The scope is found by the wrapper's pid, which every version puts in its name.
scope_used_mb() {
  local d
  for d in "$cgroups"/user.slice/user-*.slice/user@*.service/{,*/}"ai-dev-team-heavy-$1"-*.scope; do
    [ -r "$d/memory.stat" ] || continue
    awk '$1 == "anon" || $1 == "shmem" { b += $2 } END { if (NR) printf "%d", (b + 1048575) / 1048576 }' \
      "$d/memory.stat" 2>/dev/null
    return
  done
}
# The RAM need in MB at the end of $1, a line of self_line; one of a version without it counts the default.
need_of() {
  local n=${1##*, needs }
  whole "${n% MB]}" "$default_need_mb"
}
# Sets `place` to the directory in $1, a line of self_line; empty when it names none.
place_of() {
  place=""
  case "$1" in *"  ["*", since "*) place=${1%, since *} place=${place##*  [} ;; esac
}
# The need of this command (see Need above) from the runs in the log, $need_mb while none ended with 0, and the need
# without the runs that were killed: a kill at the cap must not raise the cap of the rerun.
recorded_need() {
  cat "$wait_log" 2>/dev/null | LC_ALL=C awk -F'\t' -v key="$(run_key)" -v other="$need_mb" '
    NF >= 9 && $9 == key && $8 ~ /^[0-9]+$/ && length($8) <= 6 && $8 > 0 {
      if ($4 == "0") ran[n++] = $8 + 0
      else if ($4 == "137") { if ($8 + 0 > killed[n + 0]) killed[n + 0] = $8 + 0 }
      else if ($8 + 0 > failed[n + 0]) failed[n + 0] = $8 + 0
    }
    function need(mb) { mb *= 1.2; if (mb < 256) mb = 256; return !n && mb < other ? other : mb }
    END {
      for (i = n - 5; i < n; i++) if (ran[i] > peak) peak = ran[i]
      for (i = n - 4; i <= n; i++) if (failed[i + 0] > peak) peak = failed[i + 0]
      proven = peak
      for (i = n - 4; i <= n; i++) if (killed[i + 0] > peak) peak = killed[i + 0]
      printf "%d %d", need(peak), need(proven)
    }'
}
busy=0
reserved=0
last_start=0
held=" "
running_in=""
# Adds to `reserved` what a running command that needs $1 MB may take beyond the $2 MB it uses (empty: unknown).
reserve() { [ "${2:-0}" -ge "$1" ] || reserved=$(( reserved + $1 - ${2:-0} )); }
# Counts the slots held right now, by any project on the machine: `busy`, their numbers in `held`, `reserved` MB that
# the holders and the other fast-lane runs may still take, `last_start`, and in `running_in` a line with the directory
# and start of each holder. A holder that died holds no lock and a fast run that died has no process, so nothing of them counts.
survey() {
  local i f p n u t own place
  busy=0 reserved=0 last_start=0 held=" " running_in=""
  for f in "$fast_dir"/*; do
    p=${f##*/}
    case $p in "$$"|*[!0-9]*) continue ;; esac
    kill -0 "$p" 2>/dev/null || continue
    n=""
    read -r u n 2>/dev/null < "$f"
    reserve "$(whole "$n" "$default_need_mb")" "$(scope_used_mb "$p")"
  done
  for i in $(slot_ids); do
    slot_free "$i" && continue
    busy=$(( busy + 1 ))
    held="$held$i "
    f="$(slot_lock "$i").owner"
    n=$default_need_mb
    u=0
    own=$(owner_line "$i")
    if [ "$own" != unknown ]; then
      p=$(sed -n 2p "$f" 2>/dev/null)
      n=$(need_of "$own")
      u=$(scope_used_mb "$p")
      t=$(mtime "$f")
      [ "$t" -le "$last_start" ] || last_start=$t
      place_of "$own"
      running_in+="running"$'\t'"$place"$'\t'"$t"$'\n'
    fi
    reserve "$n" "$u"
  done
}
whole_lines=0
# A line of self_line with its command cut, so that a list of test files does not fill the reader's context.
shown_line() {
  local command=${1%  [*}
  if [ "$whole_lines" -eq 1 ] || [ "$command" = "$1" ]; then printf '%s\n' "$1"; return; fi
  printf '%s  [%s\n' "$(cut_to 120 "$command" ' ...')" "${1##*  [}"
}
slot_lines() {
  local i=1 n=1 last
  for last in $held; do n=$last; done
  # Without a ceiling one number past the highest held one is shown, for the next start.
  last=${slots:-$n}
  [ -n "$slots" ] || [ "$busy" -eq 0 ] || last=$(( n + 1 ))
  while [ "$i" -le "$last" ] || [ "$i" -le "$n" ]; do
    case "$held" in
      *" $i "*) echo "slot $i/$last: $(shown_line "$(owner_line "$i")")" ;;
      *) [ "$i" -le "$last" ] && echo "slot $i/$last: free" ;;
    esac
    i=$(( i + 1 ))
  done
}
load_line() {
  [ "$live" -eq 1 ] && [ "$mem_total" -gt 0 ] || return 0
  echo "load: CPU ${cpu_busy}% busy, RAM $(( mem_used * 100 / mem_total ))% in use," \
    "$(( (mem_used + reserved) * 100 / mem_total ))% with what running commands may still take (start gate ${max_load}%)"
}
status() {
  survey
  read_mem
  cpu_glance
  slot_lines
  load_line
  mem_line
  [ -n "$(io_full)" ] && echo "io: pressure full avg10 $(io_full)% (start gate ${io_max}%)"
  [ -n "$(disk_free_gb)" ] && echo "disk: $(disk_free_gb) GB free here (start gate ${disk_min} GB)"
  queue_line
  wait_line
  return 0
}
mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null || echo 0; }
# A waiter's ticket counts while its process lives and refreshed it in the last 10 s.
ticket_live() { kill -0 "$2" 2>/dev/null && [ $(( $3 - $(mtime "$1") )) -le 10 ]; }
flat() { printf '%s' "$1" | tr '[:cntrl:]' ' '; }
# At most $1 bytes of $2 on one line, then $3 when it was cut. The last character goes when the cut may have split it:
# half of one makes tools in a UTF-8 locale take the whole output for binary.
cut_to() {
  flat "$2" | LC_ALL=C sed -e "s/^\(.\{$1\}\)..*\$/\1/" -e 't cut' -e b -e ':cut' -e $'s/[\300-\377][\200-\277]*$//' \
    -e "s/\$/${3:-}/"
}
short() { cut_to 80 "$1"; }
self_line() { printf '%s  [%s, since %s, needs %s MB]\n' "$1" "$(flat "$PWD")" "$(date +%H:%M:%S)" "$need_mb"; }
# Line 1: command, directory, start time, RAM need; line 2: the wrapper's pid. The command stays whole: rule-checks.sh disk
# keeps the build output of a worktree whose path it finds there.
write_owner() { ( umask 077; rm -f "$1"; { self_line "$(flat "$shown")"; echo $$; } > "$1" ) 2>/dev/null; }
# What holds slot $1; `unknown` when its owner file was left by a process that is gone.
owner_line() {
  local f p
  f="$(slot_lock "$1").owner"
  p=$(sed -n 2p "$f" 2>/dev/null)
  case "$p" in
    ''|*[!0-9]*) ;;
    *) kill -0 "$p" 2>/dev/null || { echo unknown; return; } ;;
  esac
  LC_ALL=C sed -n 1p "$f" 2>/dev/null | LC_ALL=C grep . || echo unknown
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
        "$(short "${own%  [*}")"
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
  line=$(printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s' "$now" $(( ${got_at:-$now} - start )) $(( now - ${got_at:-$now} )) \
    "$1" "$lane" "$(flat "$PWD")" "$(short "$shown")" "${peak_mb:--}" "$(run_key)")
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
  [ -n "$ticket" ] && rm -f "$ticket"
  [ -n "$fast_file" ] && rm -f "$fast_file"
  # A caller stopped by a signal while it waits leaves with no code of its own.
  [ -z "$got_at" ] && [ "$code" -ne 75 ] && code=143
  # Both while the slot is still held: the log decides who starts next, and the owner file would name this run for the
  # next holder.
  log_run "$code"
  if [ "$holding" -eq 1 ]; then rm -f "$(slot_lock "${got:-1}").owner"; release; fi
}
# Claims a place in the fast lane; refused when CPU threads / 2 of its runs are live or its RAM need does not fit (two
# claiming the last place at once may both be refused, and then queue).
fast_room() {
  local f p n=0 max=$(( threads / 2 ))
  [ "$max" -ge 1 ] || max=1
  mkdir -p "$fast_dir" 2>/dev/null
  fast_file="$fast_dir/$$"
  if echo "$$ $need_mb" 2>/dev/null > "$fast_file"; then
    for f in "$fast_dir"/*; do
      p=${f##*/}
      if kill -0 "$p" 2>/dev/null; then n=$(( n + 1 )); else rm -f "$f"; fi
    done
    # Claimed before the RAM is counted, so that runs starting together count each other.
    survey
    read_mem
    [ "$n" -le "$max" ] && ram_fits "$need_mb" && return 0
  fi
  rm -f "$fast_file"
  fast_file=""
  return 1
}
# The same for every run of one command in one directory, however long the command is.
run_key() { printf '%s\n%s' "$PWD" "$cmdline" | cksum | tr ' ' '-'; }
# Arrival time left by an identical caller that got exit 75; the rename lets only one of several reruns take it.
claim_arrival() {
  local f key t
  key=$(run_key)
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
write_ticket() {
  mkdir -p "$queue" 2>/dev/null
  ticket="$queue/$$"
  # Arrival, pid, ceiling (0: none; the third field must stay a number, older versions read it as a slot count); the
  # start of this attempt; the command with its directory and RAM need; `fair`: its caller follows live_waiters, where
  # older versions, which write no such line, follow arrival alone.
  ( umask 077; rm -f "$ticket"
    { echo "$arrived $$ ${slots:-0}"; echo "$start"; self_line "$(short "$shown")"; echo fair; } > "$ticket" ) 2>/dev/null \
    || ticket=""
}
# Called at every poll. A clean-up of the temp folder may have taken the ticket, and a caller without one has no turn.
keep_ticket() {
  [ -n "$ticket" ] || return 0
  if [ -s "$ticket" ]; then touch "$ticket" 2>/dev/null; else write_ticket; fi
}
join_queue() {
  start=$(date +%s)
  arrived=$(claim_arrival)
  [ -n "$arrived" ] || arrived=$start
  write_ticket
  trap on_exit EXIT
}
give_up() {
  echo "run-heavy: waited ${wait_s}s for a heavy slot${why:+: $why}" >&2
  mkdir -p "$rejoin_dir" 2>/dev/null
  echo "$arrived" 2>/dev/null > "$rejoin_dir/.new.$$" && mv -f "$rejoin_dir/.new.$$" "$rejoin_dir/$(run_key).$$" 2>/dev/null
  exit 75
}
aged_s=$(whole "${AI_DEV_TEAM_AGED:-}" 120)
# A directory that waits and got nothing for this long goes first; see Queue above.
starved_s=1200
# "arrival pid ceiling need turn since" of every live waiter, the next to start first (see Queue), after a `survey`. A
# ticket not refreshed for 10 s or of a gone process does not count. A caller of an older version starts only after all
# that arrived before it: it is never put before them, or it would wait for them while they wait for it.
live_waiters() {
  local f t p w line knows now place
  now=$(date +%s)
  {
    printf '%s' "$running_in"
    tail -n 200 "$wait_log" 2>/dev/null
    for f in "$queue"/*; do
      t="" p="" w="" line="" knows=""
      [ -f "$f" ] && { read -r t p w; read -r line; line=""; read -r line; read -r knows; } 2>/dev/null < "$f"
      case "$t$p" in *[!0-9]*|'') continue ;; esac
      case "$w" in ''|*[!0-9]*) w=1 ;; esac
      if ! kill -0 "$p" 2>/dev/null; then rm -f "$f"; continue; fi
      ticket_live "$f" "$p" "$now" || continue
      [ "$knows" = fair ] || knows=old
      place_of "$line"
      printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$t" "$p" "$w" "$(need_of "$line")" "$knows" "${place:-pid $p}"
    done | sort -n -k1,1 -k2,2
  } | LC_ALL=C awk -F'\t' -v old=$(( now - starved_s )) '
    function served(place, at) { if (at > last[place] + 0) last[place] = at + 0 }
    $1 == "running" { n[$2]++; served($2, $3); next }
    NF > 6 {
      sub(/.*  \[/, "", $6)
      if ($5 == "slot" && $3 > 0) served($6, $1)
      next
    }
    # Not a torn line of the log.
    $5 == "fair" || $5 == "old" {
      turn = n[$6]++
      since = last[$6] > $1 + 0 ? last[$6] : $1
      if ($5 == "fair" && since <= old) turn = -1
      later = turn > top || (turn == top && since > top_since)
      if ($5 == "old" && !later) { turn = top; since = top_since }
      if (later) { top = turn; top_since = since }
      print $1, $2, $3, $4, turn, since
    }' | sort -n -k5,5 -k6,6 -k1,1 -k2,2
}
# The callers that go before this one: all but those that their own ceiling or RAM need keeps from starting now and that
# have waited less than $aged_s s.
waiters_ahead() {
  local free_mb=-1
  [ -n "$ticket" ] || { echo 0; return; }
  if [ "$live" -eq 1 ]; then
    free_mb=$(( mem_limit - mem_used - reserved ))
    [ "$free_mb" -ge 0 ] || free_mb=0
  fi
  live_waiters | awk -v me=$$ -v busy="$busy" -v free="$free_mb" -v old=$(( $(date +%s) - aged_s )) '
    $2 == me { found = 1 }
    !found {
      kept = busy > 0 && (($3 > 0 && busy >= $3) || (free >= 0 && $4 > free))
      if (!kept || $1 <= old) n++
    }
    END { print n + 0 }'
}
why=""
kind=""
# Fails while a command that needs $1 MB, allows $2 running commands (0: any number) and waits since $3 may not start;
# `why` is the reason, `kind` its name.
gates_open() {
  why="" kind=""
  if [ "$busy" -gt 0 ]; then
    if [ "$2" -gt 0 ] && [ "$busy" -ge "$2" ]; then
      kind=slots why="$busy heavy command(s) running, at most $2 allowed for it"
    elif [ "$live" -eq 1 ]; then
      if ! ram_fits "$1"; then
        kind=ram why="RAM would reach $(( (mem_used + reserved + $1) * 100 / mem_total ))% with the $1 MB it needs (start gate ${max_load}%)"
      elif [ $(( $(date +%s) - last_start )) -lt "$gap_s" ]; then
        kind=gap why="another heavy command started less than ${gap_s}s ago"
      elif [ -z "$cpu_busy" ]; then
        kind=sample why="measuring the CPU load"
      elif [ "$cpu_busy" -ge "$max_load" ] && [ "$gap_s" -gt 0 ]; then
        kind=cpu why="CPU ${cpu_busy}% busy (start gate ${max_load}%)"
      fi
    fi
  fi
  # The disk is already saturated (another build, a swap storm): starting now would stall the desktop too.
  if [ -z "$kind" ] && io_busy && [ $(( $(date +%s) - $3 )) -lt "$io_wait_s" ]; then
    kind=io why="I/O pressure is $(io_full)% (over ${io_max}%), waiting up to ${io_wait_s}s"
  fi
  [ -z "$kind" ]
}
my_turn() {
  local ahead
  survey
  read_mem
  ahead=$(waiters_ahead)
  if [ "$ahead" -gt 0 ]; then
    kind=queue why="queued behind $ahead caller(s) that go first"
    return 1
  fi
  gates_open "$need_mb" "${slots:-0}" "$start"
}
queue_line() {
  local waiters began name
  waiters=$(live_waiters)
  [ -n "$waiters" ] || return 0
  # shellcheck disable=SC2086
  set -- $waiters
  began=$(sed -n 2p "$queue/$2" 2>/dev/null)
  case "$began" in ''|*[!0-9]*) began=$1 ;; esac
  name=$(sed -n 3p "$queue/$2" 2>/dev/null)
  gates_open "$4" "$3" "$began" && why="it starts within seconds"
  echo "queue: ${name:-pid $2} waits first: $why; $(( $# / 6 - 1 )) caller(s) behind it"
}
told=" "
# Each reason once; the pause after another start and the first CPU reading last seconds and are not worth a line.
say_waiting() {
  case "$kind" in ''|gap|sample) return 0 ;; esac
  case "$told" in *" $kind "*) return 0 ;; esac
  echo "run-heavy: waiting: $why" >&2
  if [ "$told" = " " ]; then
    echo "run-heavy: held by:" >&2
    slot_lines | sed 's/^/  /' >&2
  fi
  told="$told$kind "
}
max_gb=0
# Sets the memory cap and the jobs from what is free now, before this command counts itself as running.
size_run() {
  local floor idle
  max_gb="${AI_DEV_TEAM_MAX_GB:-$(local_value heavy_max_gb)}"
  if [ -z "$max_gb" ] && [ "$live" -eq 1 ]; then
    max_gb=$(( (mem_limit - mem_used - reserved) / 1024 ))
    floor=$proven_mb
    [ "$floor" -ge "$build_mb" ] || floor=$build_mb
    floor=$(( (floor + 1023) / 1024 ))
    [ "$floor" -ge 4 ] || floor=4
    [ "$max_gb" -ge "$floor" ] || max_gb=$floor
  fi
  [ "$max_gb" -ge 0 ] 2>/dev/null || max_gb=0
  jobs="${AI_DEV_TEAM_JOBS:-}"
  if [ -z "$jobs" ]; then
    if [ "$live" -eq 0 ]; then idle=$(( threads / slots ))
    elif [ "$busy" -eq 0 ]; then idle=$cpus
    else idle=$(( threads * (100 - ${cpu_busy:-0}) / 100 )); fi
    jobs=$idle
    [ "$cpus" -lt "$jobs" ] && jobs=$cpus
    [ "$max_gb" -gt 0 ] && [ $(( max_gb / 2 )) -lt "$jobs" ] && jobs=$(( max_gb / 2 ))
    [ "$jobs" -ge 2 ] || jobs=2
  fi
  export AI_DEV_TEAM_JOBS="$jobs"
  export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-$jobs}"
  export CMAKE_BUILD_PARALLEL_LEVEL="${CMAKE_BUILD_PARALLEL_LEVEL:-$jobs}"
  export RUST_TEST_THREADS="${RUST_TEST_THREADS:-$jobs}"
  [ -n "${MAKEFLAGS:-}" ] || export MAKEFLAGS="-j$jobs"
}

if [ "$1" = "--status" ]; then
  [ "${2:-}" != --whole ] || whole_lines=1
  status
  exit 0
fi
shown=$(printf '%s' "$cmdline" | masked)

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
      echo "run-heavy: disk still under ${disk_min} GB free, not started: $(cut_to 120 "$shown" " ...")" >&2
      echo "run-heavy: report BLOCKED with reason \`disk\` and delete nothing yourself (COST-22)" >&2
      exit 76
    fi
    sleep 10
  done
fi

prio=""
command -v nice >/dev/null 2>&1 && prio="nice -n 10"
command -v ionice >/dev/null 2>&1 && ionice -c3 true 2>/dev/null && prio="$prio ionice -c3"

# Run the command in its own systemd user scope (every descendant stays in its cgroup, also one that called
# setsid), else in its own session; stop what it leaves behind when it ends or when this wrapper is stopped.
scope=""
if [ "${AI_DEV_TEAM_KEEP_CHILDREN:-0}" != "1" ] && command -v systemd-run >/dev/null 2>&1 \
  && systemd-run --user --scope --quiet true >/dev/null 2>&1; then
  scope="ai-dev-team-heavy-$$-$(date +%s)"
fi
# Scope limits, kept only where the user manager accepts them. MemoryMax without swap (a capped command that swaps is
# the thrash itself), and no MemoryHigh: below what the command needs, the kernel slows it to a standstill without
# ever killing it.
scope_props=""
limit_scope() {
  local quota
  [ -n "$scope" ] || return 0
  systemd-run --user --scope --quiet -p CPUWeight=20 true >/dev/null 2>&1 || return 0
  scope_props="-p CPUWeight=20"
  if [ "$max_gb" -gt 0 ] \
    && systemd-run --user --scope --quiet -p MemoryMax="${max_gb}G" -p MemorySwapMax=0 true >/dev/null 2>&1; then
    scope_props="$scope_props -p MemoryMax=${max_gb}G -p MemorySwapMax=0"
  fi
  if [ "$cpu_pct" -gt 0 ] 2>/dev/null && [ "$cpu_pct" -lt 100 ]; then
    quota=$(( threads * cpu_pct ))
    [ "$quota" -ge 100 ] || quota=100
    systemd-run --user --scope --quiet -p CPUQuota="${quota}%" true >/dev/null 2>&1 \
      && scope_props="$scope_props -p CPUQuota=${quota}%"
  fi
}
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
    name=$(tr '\0\n' '  ' < "/proc/$p/cmdline" 2>/dev/null)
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
  printf '%s\n' "$names" | sed '/^$/d' | masked | cut -c1-120 | sort | uniq -c | sort -rn | head -n 10 >&2
}
peak_mb=""
nap=""
# Reads what the scope uses until the command ends, at first every 0.1 s so that a short one is measured too. The
# scope is gone with its last process, so its peak cannot be read afterwards; memory.peak would count page cache.
watch_peak() {
  local pause=0.1 used
  while kill -0 "$child" 2>/dev/null; do
    sleep "$pause" >/dev/null 2>&1 &
    nap=$!
    wait -n "$child" "$nap"
    used=$(scope_used_mb $$)
    # A reading of 0 is a run that needs next to nothing, not one that was not measured.
    [ -z "$used" ] || [ "$used" -le "${peak_mb:-0}" ] || peak_mb=$used
    [ -z "$used" ] || [ -n "$peak_mb" ] || peak_mb=1
    pause=0.2
  done
  stop_nap
}
stop_nap() { [ -z "$nap" ] || { kill "$nap"; wait "$nap"; } 2>/dev/null; }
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
    # exec: a shell left waiting for the command would keep the slot lock when this wrapper is killed.
    ( exec $limit $prio "$@" ) <&0 &
  fi
  child=$!
  # bash 4 and older cannot wait for the first of two processes.
  [ -z "$scope" ] || [ "${BASH_VERSINFO[0]}" -lt 5 ] || watch_peak
  wait "$child"
  rc=$?
  stop_leftovers
  if [ -n "$scope" ] && [ "$rc" -ne 0 ]; then
    [ "$(systemctl --user show -p Result --value "$scope.scope" 2>/dev/null)" = "oom-kill" ] && oom=1
    systemctl --user reset-failed "$scope.scope" >/dev/null 2>&1
    # The last reading before the kill may be far under the cap the command ran into.
    [ "$oom" -eq 0 ] || [ "${peak_mb:-0}" -ge $(( max_gb * 1024 )) ] || peak_mb=$(( max_gb * 1024 ))
  fi
}
on_signal() {
  [ -n "$child" ] && kill -TERM "$child" 2>/dev/null
  stop_nap
  stop_leftovers
  exit "$1"
}

timed_out() {
  echo "run-heavy: timed out after ${run_s}s and was stopped: $(cut_to 120 "$shown" " ...")" >&2
  echo "run-heavy: report it as hung (which test or step was running), do not rerun it unchanged" >&2
}

conclude() {
  if [ "$oom" -eq 1 ]; then
    echo "run-heavy: killed at the ${max_gb} GB memory cap (heavy_max_gb), exit 137: $(cut_to 120 "$shown" " ...")" >&2
    echo "run-heavy: report it; lower the command's workers, or the user sets heavy_max_gb in local.md (else the cap is the RAM free at the start)" >&2
    exit 137
  fi
  [ "$rc" -eq 124 ] && [ -n "$limit" ] && timed_out "$@"
  exit "$rc"
}

small=0
queues=0
if fast_lane "$@"; then
  small=1
  # One small test run needs less than a build of the project.
  [ "$need_mb" -le 1536 ] || need_mb=1536
fi
proven_mb=$(recorded_need)
need_mb=${proven_mb% *}
proven_mb=${proven_mb#* }
if [ "$small" -eq 1 ] && [ "$queues" -eq 0 ] && fast_room; then
  start=$(date +%s)
  got_at=$start
  lane=fast
  trap on_exit EXIT
  trap 'on_signal 130' INT
  trap 'on_signal 143' TERM
  [ "$busy" -eq 0 ] || cpu_glance
  size_run
  limit_scope
  run_command "$@"
  conclude "$@"
fi

if [ "$flocks" -eq 1 ]; then
  release() { exec 9>&-; }
  # The first free lock file; bounded, since a file system without locks refuses every one.
  take_slot() {
    local i=1
    while [ "$i" -le $(( busy + 64 )) ]; do
      exec 9>>"$(slot_lock "$i")"
      if flock -n 9; then got=$i; return 0; fi
      exec 9>&-
      i=$(( i + 1 ))
    done
    return 1
  }
  join_queue
  got=0
  while :; do
    keep_ticket
    cpu_poll
    if my_turn; then
      # Asked again under the start lock, so no two waiters count the same free capacity. The kernel frees that lock
      # with its holder; the command must not inherit it.
      exec 7>>"$lock.start"
      if flock -w 5 7 && my_turn && take_slot; then
        holding=1
        got_at=$(date +%s)
        size_run
        write_owner "$(slot_lock "$got").owner"
        exec 7>&-
        break
      fi
      exec 7>&-
    fi
    say_waiting
    [ $(( $(date +%s) - start )) -lt "$wait_s" ] || give_up
    sleep 2
  done
  [ -n "$ticket" ] && rm -f "$ticket"
  trap 'on_signal 130' INT
  trap 'on_signal 143' TERM
  limit_scope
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
while :; do
  keep_ticket
  if my_turn && mkdir "$dir" 2>/dev/null; then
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
  say_waiting
  [ $(( $(date +%s) - start )) -lt "$wait_s" ] || give_up
  sleep 2
done
got_at=$(date +%s)
[ -n "$ticket" ] && rm -f "$ticket"
size_run
write_owner "$lock.owner"
holding=1
trap 'on_signal 130' INT
trap 'on_signal 143' TERM
limit_scope
export AI_DEV_TEAM_HEAVY_HELD=1
run_command "$@"
conclude "$@"
