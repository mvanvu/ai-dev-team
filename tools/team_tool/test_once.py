"""`test-once`: runs the test files whose content has not passed on this machine yet and skips the others; see HELP."""
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from .programs import say
from .test_report import read_report
from .test_store import Keys, Store, make_shims

HELP = """\
Never runs the same test on the same code twice.

Usage: $TEAM_BIN/tool test-once [--full | --why] <command> [args...]
  flutter test ... / dart test ...   files, folders or nothing, with the options the runner takes
  any other command (a CI or suite script)   every `flutter test` and `dart test` it starts by name goes through the skip
  --full   runs every file and records the results: sign-off, the merge check, CI
  --why    runs nothing; prints for each file whether it would run, and why

A test file is skipped when its content key passed on this machine within the last 7 days, in any worktree, for any
agent. The key covers the file, its local imports (followed through every package of the repository), the files and
folders its strings name, the package's top-level files, the declared assets and fonts, the lock file, the SDK version,
TZ and the locale, and the options that change a result. A file runs, and is never recorded, when that cannot be told
from its text: Platform.environment without a name, a program it starts, reflection, a folder built from the current
one, a server on a fixed port, an import that does not exist, a package with a build hook. Not seen: the date, and what
product code asks the system for.
Recorded per file, also from a run that was stopped halfway, unless an input changed during the run. A file that failed,
or passed only on a retry, is not skipped for that content any more.
Passed on as given, with nothing skipped or recorded: other runners, options not known here, coverage, golden updates,
a --dart-define that holds an address.
What is left runs through run-heavy.sh, so call test-once without it; a whole script goes the other way round:
run-heavy.sh $TEAM_BIN/tool test-once sh ci.sh. The exit code is the runner's, 0 when nothing was left to run.
"""

SHIM = "AI_DEV_TEAM_TEST_ONCE"
NO_TEST_MATCHED = 79

HARMLESS = {"--no-pub", "--pub", "--color", "--no-color", "-v", "--verbose", "--chain-stack-traces", "--fail-fast"}
HARMLESS_VALUED = {"-j", "--concurrency", "-r", "--reporter"}
KEYED = {"--run-skipped", "--test-assets", "--no-test-assets", "--ignore-timeouts"}
KEYED |= {"--track-widget-creation", "--no-track-widget-creation"}
FILTERS = {"--name", "-n", "--plain-name", "-N", "-t", "--tags", "-x", "--exclude-tags"}
KEYED_VALUED = FILTERS | {"--timeout", "--test-randomize-ordering-seed", "--dart-define", "-P", "--preset"}


class AsGiven(Exception):
    """Why a command runs unchanged."""


def read_options(args):
    """(options, those that are part of the key, files and folders) of the words after `test`."""
    options, keyed, named, left = [], [], [], list(args)
    while left:
        word = left.pop(0)
        if not word.startswith("-"):
            named.append(word)
            continue
        name, equals, value = word.partition("=")
        given = [word]
        if re.match(r"-[jrnNtxP].", word):
            name, equals, value = word[:2], "=", word[2:]
        elif not equals and name in HARMLESS_VALUED | KEYED_VALUED:
            if not left:
                raise AsGiven("%s has no value" % name)
            equals, value = "=", left.pop(0)
            given = [name, value]
        if "://" in value:
            raise AsGiven("%s holds an address" % name)
        if name in (KEYED_VALUED if equals else KEYED):
            keyed.append("%s %s" % (name, value))
        elif name not in (HARMLESS_VALUED if equals else HARMLESS):
            raise AsGiven("option %s" % name)
        options += given
    return options, keyed, named


def test_files(folder, named):
    """The test files the runner would take for these files and folders."""
    if not named:
        config = os.path.join(folder, "dart_test.yaml")
        if os.path.isfile(config) and re.search(rb"^(paths|filename):", Path(config).read_bytes(), re.M):
            raise AsGiven("dart_test.yaml chooses the files")
        named = ["test"]
    found = []
    for name in named:
        path = os.path.normpath(os.path.join(folder, name))
        if not path.startswith(folder + os.sep) or not os.path.exists(path):
            raise AsGiven("%s is no file or folder of the package" % name)
        if os.path.isfile(path):
            found.append(path)
            continue
        for at, folders, files in os.walk(path):
            folders.sort()
            found += [os.path.join(at, file) for file in sorted(files) if file.endswith("_test.dart")]
    if not found:
        raise AsGiven("no test file found")
    return [os.path.relpath(path, folder) for path in dict.fromkeys(found)]


def toolchain(runner):
    """The version of the SDK a `flutter` or `dart` belongs to."""
    folder = os.path.dirname(os.path.realpath(runner))
    for name in ("cache/flutter.version.json", "../version"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return Path(path).read_text(encoding="utf-8")
    raise AsGiven("the SDK of %s does not tell its version" % runner)


def start(command, environment):
    """Runs a command and returns its exit code; a signal is passed on, so what finished before it is still recorded."""
    child = subprocess.Popen(command, env=environment)
    stopped = []

    def stop(number, _):
        stopped.append(number)
        try:
            child.send_signal(number)
        except OSError:
            pass

    before = {}
    for name in ("SIGTERM", "SIGHUP", "SIGINT"):
        if hasattr(signal, name):
            before[getattr(signal, name)] = signal.signal(getattr(signal, name), stop)
    try:
        code = child.wait()
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if stopped:
        return 128 + stopped[0]
    return 128 - code if code < 0 else code


def heavy(command, environment):
    script = Path(__file__).resolve().parents[2] / "skills/project-profiling/references/run-heavy.sh"
    return start(["bash", str(script)] + command, environment)


def clean_environment(shims):
    """The caller's environment without what run_script added."""
    environment = {name: value for name, value in os.environ.items() if name != SHIM}
    if shims:
        for name in ("BASH_FUNC_flutter%%", "BASH_FUNC_dart%%"):
            if shims in environment.get(name, ""):
                del environment[name]
        folders = environment.get("PATH", "").split(os.pathsep)
        environment["PATH"] = os.pathsep.join(folder for folder in folders if folder != shims)
    return environment


def find(name, environment):
    """The file of a runner, `name` as typed."""
    if os.path.dirname(name):
        return name if os.access(name, os.X_OK) else None
    for folder in environment.get("PATH", "").split(os.pathsep):
        path = os.path.join(folder, name)
        if folder and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def names(tests, most):
    more = len(tests) - most
    return " ".join(tests[:most]) + (" and %d more" % more if more > 0 else "")


def where(found):
    return "in run %s [%s]" % (found.get("run"), found.get("folder"))


def run_tests(name, args, environment, store, full, why):
    """`flutter test` or `dart test` with what is left to run."""
    runner = find(name, environment)
    if not runner:
        raise AsGiven("no %s on the PATH" % name)
    if not store.works:
        raise AsGiven("%s cannot be written" % store.folder)
    folder = os.getcwd()
    options, keyed, named = read_options(args)
    tests = test_files(folder, named)
    began = time.time()
    keys = Keys(folder, [toolchain(runner), os.path.basename(name)] + keyed, store)
    before, unknown = keys.of(tests), keys.why
    passed = {} if full else {test: found for test in before for found in [store.passed(before[test][0])] if found}
    left = [test for test in tests if test not in passed]
    if why:
        for test in tests:
            if test in passed:
                say("skip %s: passed %s" % (test, where(passed[test])))
            else:
                known = test in before
                failed = known and store.failed(before[test][0])
                new = "this content failed before" if failed else "this content has not passed yet"
                say("run  %s: %s" % (test, new if known else unknown[test]))
        say("test-once: %d of %d files would run" % (len(left), len(tests)))
        return 0
    tell_skipped(passed, tests)
    if not left:
        return 0
    say("test-once: running %d of %d files" % (len(left), len(tests)))
    command = [runner, "test"] + options
    report = store.report(command + left)
    try:
        code = heavy(command + ["--file-reporter", "json:" + report] + left, environment)
        suites, ended = read_report(report, folder)
    finally:
        os.unlink(report)
    filtered = ended and any(option.split(" ", 1)[0] in FILTERS for option in keyed)
    good = [test for test in left if test in suites and suites[test].settled(filtered)]
    failed = [test for test in left if test in suites and suites[test].failed]
    if ended and code and not failed:
        if code == NO_TEST_MATCHED and passed:
            code = 0
        else:
            good = []
    after = keys.of([test for test in left if test in before])
    same = {test for test in after if after[test][0] == before[test][0] and after[test][1] < began}
    record = {
        "run": "%s-%d" % (time.strftime("%Y%m%d-%H%M%S", time.localtime(began)), os.getpid()),
        "folder": folder,
        "at": time.time(),
    }
    for test in failed:
        if test in same:
            store.put("red", before[test][0], dict(record, test=test))
    recorded = [test for test in good if test in same and not store.failed(before[test][0])]
    for test in recorded:
        store.put("green", before[test][0], dict(record, test=test, tests=suites[test].tests))
    store.prune()
    say("test-once: run %s, exit %d: %d passed, %d failed, %d without a full result; %d recorded"
        % (record["run"], code, len(good), len(failed), len(left) - len(good) - len(failed), len(recorded)))
    tell_always({test: unknown[test] for test in left if test in unknown})
    tell_time({test: suites[test] for test in left if test in suites})
    return code


def tell_skipped(passed, tests):
    if not passed:
        return
    say("test-once: skipped %d of %d files, the same content passed before:" % (len(passed), len(tests)))
    runs = {}
    for test, found in passed.items():
        runs.setdefault(where(found), []).append(test)
    ordered = sorted(runs.items(), key=lambda item: -len(item[1]))
    for run_id, files in ordered[:4]:
        say("  %d %s: %s" % (len(files), run_id, names(files, 3)))
    if len(ordered) > 4:
        say("  %d in %d other runs (--why lists them)" % (sum(len(files) for _, files in ordered[4:]), len(ordered) - 4))


def tell_always(unknown):
    reasons = {}
    for test, reason in unknown.items():
        reasons.setdefault(reason, []).append(test)
    for reason, files in sorted(reasons.items(), key=lambda item: -len(item[1]))[:3]:
        say("  always runs: %s (%s)" % (names(files, 2), reason))


def tell_time(suites):
    seconds = {test: (suite.load_ms + suite.test_ms) / 1000 for test, suite in suites.items()}
    total = sum(seconds.values())
    if total > 60:
        load = sum(suite.load_ms for suite in suites.values()) / 1000
        slow = sorted(seconds, key=seconds.get, reverse=True)[:3]
        say("  time: %d%% loading (compile, start), the rest tests; slowest: %s"
            % (100 * load / total, ", ".join("%s %d s" % (test, seconds[test]) for test in slow)))


def run_script(command, store, full):
    """A script with the shims first on its PATH, and as functions for a bash script that puts an SDK before them."""
    shims = make_shims(store)
    environment = dict(os.environ)
    environment["PATH"] = shims + os.pathsep + environment.get("PATH", "")
    environment[SHIM] = ("full " if full else "skip ") + shims
    for name in ("flutter", "dart"):
        environment["BASH_FUNC_%s%%%%" % name] = "() {  '%s/%s' \"$@\"\n}" % (shims, name)
    os.execvpe(command[0], command, environment)


def run(args):
    args = list(args)
    why = False
    mode, _, shims = os.environ.get(SHIM, "").partition(" ")
    full = mode == "full"
    called = args[:1] == ["--called"]
    if called:
        args.pop(0)
    while args and args[0] in ("--full", "--why"):
        full |= args[0] == "--full"
        why |= args.pop(0) == "--why"
    if not args or args[0] in ("-h", "--help"):
        print(HELP, end="")
        return 0 if args else 64
    store = Store()
    if os.path.basename(args[0]) in ("flutter", "dart") and (called or args[1:2] == ["test"]):
        environment = clean_environment(shims)
        if args[1:2] != ["test"]:
            runner = find(args[0], environment)
            if not runner:
                print("test-once: no %s on the PATH" % args[0], file=sys.stderr)
                return 127
            os.execve(runner, [runner] + args[1:], environment)
        try:
            return run_tests(args[0], args[2:], environment, store, full, why)
        except AsGiven as reason:
            say("test-once: runs as given, nothing skipped or recorded: %s" % reason)
            return 0 if why else heavy(args, environment)
    if why:
        print("test-once: --why takes `flutter test` or `dart test`", file=sys.stderr)
        return 64
    if not store.works:
        say("test-once: nothing skipped or recorded: %s cannot be written" % store.folder)
        os.execvp(args[0], args)
    return run_script(args, store, full)
