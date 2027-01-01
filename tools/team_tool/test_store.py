"""The content keys of test files and the machine's record of which passed."""
import hashlib
import json
import os
import platform
import stat
import tempfile
import time
from pathlib import Path

from . import dart_inputs

DAY = 86400
KEPT_DAYS = 7
KINDS = ("green", "red", "reports", "parsed")


class Contents:
    """File and folder hashes, each read once, and when the newest file under each changed."""

    def __init__(self):
        self.hashes = {}
        self.changed = {}

    def read(self, path):
        with open(path, "rb") as file:
            return file.read()

    def hash(self, path):
        if path not in self.hashes:
            self.hashes[path] = self._folder(path) if os.path.isdir(path) else self._file(path)
        return self.hashes[path]

    def _file(self, path):
        info = os.stat(path)
        self.changed[path] = max(info.st_ctime, info.st_mtime)
        if not stat.S_ISREG(info.st_mode):
            return "no file"
        return hashlib.sha256(self.read(path)).hexdigest()

    def _folder(self, path):
        whole, newest = hashlib.sha256(), 0
        for at, folders, files in os.walk(path):
            folders[:] = sorted(name for name in folders if name not in dart_inputs.SKIPPED_FOLDERS)
            for name in sorted(files):
                file = os.path.join(at, name)
                try:
                    content = self.hash(file)
                except FileNotFoundError:
                    content = "gone"
                whole.update(json.dumps([os.path.relpath(file, path), content]).encode())
                newest = max(newest, self.changed.get(file, 0))
        self.changed[path] = newest
        return whole.hexdigest()


class Store:
    """One small file per key, shared by every agent of this user."""

    def __init__(self):
        cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        self.folder = os.path.join(cache, "ai-dev-team", "tests")
        self.works = True
        try:
            for name in KINDS:
                os.makedirs(self.path(name), mode=0o700, exist_ok=True)
            self.works = os.access(self.path("green"), os.W_OK)
        except OSError:
            self.works = False

    def path(self, *names):
        return os.path.join(self.folder, *names)

    def put(self, kind, name, body):
        try:
            handle, temporary = tempfile.mkstemp(dir=self.path(kind), prefix=".new-")
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(body, file)
            os.replace(temporary, self.path(kind, name))
        except OSError:
            pass

    def get(self, kind, name):
        try:
            with open(self.path(kind, name), encoding="utf-8") as file:
                found = json.load(file)
        except (OSError, ValueError):
            return None
        return found if isinstance(found, dict) else None

    def failed(self, key):
        return os.path.exists(self.path("red", key))

    def passed(self, key):
        """The record of a run in which this content passed; None when it ever failed."""
        found = None if self.failed(key) else self.get("green", key)
        return found if found and time.time() - found.get("at", 0) < KEPT_DAYS * DAY else None

    def prune(self):
        mark = self.path("pruned")
        try:
            if os.path.exists(mark) and time.time() - os.stat(mark).st_mtime < DAY:
                return
            Path(mark).touch()
            for kind in KINDS:
                for entry in os.scandir(self.path(kind)):
                    if time.time() - entry.stat().st_mtime > KEPT_DAYS * DAY:
                        os.unlink(entry.path)
        except OSError:
            pass

    def report(self, command):
        """A path for the runner's report: the same for the same command, because run-heavy.sh knows a command's RAM
        need by its whole line; another one while that run goes on."""
        name = hashlib.sha256("\0".join([os.getcwd()] + command).encode("utf-8", "surrogateescape")).hexdigest()[:16]
        number = 0
        while True:
            path = self.path("reports", "%s-%d.json" % (name, number))
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                return path
            except FileExistsError:
                number += 1


class Parsed:
    """Sources already parsed, by content."""

    def __init__(self, store):
        self.store = store
        self.rules = hashlib.sha256(Path(dart_inputs.__file__).read_bytes()).hexdigest()
        self.kept = store.get("parsed", self.rules) or {}
        self.used, self.new = {}, False

    def get(self, key):
        found = self.kept.get(key)
        if found is None:
            return None
        self.used[key] = found
        return dart_inputs.Source(*found)

    def put(self, key, source):
        self.kept[key] = self.used[key] = list(source)
        self.new = True

    def save(self):
        if self.new:
            self.store.put("parsed", self.rules, self.kept if len(self.kept) < 20000 else self.used)


class Keys:
    """Content keys of the test files of one package; after `of`, `why` tells why a file has none."""

    def __init__(self, folder, run, store):
        self.folder, self.run, self.store = folder, run, store
        self.why = {}

    def of(self, tests):
        """{test: (key, when its newest input changed)} from the files as they are now."""
        contents, parsed, found = Contents(), Parsed(self.store), {}
        self.why = {}
        try:
            package = dart_inputs.Package(self.folder, contents, parsed)
        except (dart_inputs.Unresolved, OSError, ValueError, KeyError) as error:
            self.why = dict.fromkeys(tests, str(error))
            return {}
        always = {name: os.environ.get(name) for name in ("TZ", "LANG", "LC_ALL", "DART_TEST_CONFIG", "DART_VM_OPTIONS")}
        shared = [parsed.rules, self.run, platform.platform(), package.outside, always]
        for test in tests:
            try:
                inputs, variables = package.inputs(test)
                files = sorted((package.label(path), contents.hash(path)) for path in inputs)
                changed = max(contents.changed[path] for path in inputs if path != package.config)
            except (dart_inputs.Unresolved, OSError) as error:
                self.why[test] = str(error)
                continue
            named = {name: os.environ.get(name) for name in variables}
            whole = json.dumps([shared, test, named, files], sort_keys=True)
            found[test] = (hashlib.sha256(whole.encode("utf-8", "surrogatepass")).hexdigest(), changed)
        parsed.save()
        return found


def make_shims(store):
    """A folder with a `flutter` and a `dart` that call `test-once`."""
    tool = Path(__file__).resolve().parents[2] / "bin/run"
    body = "#!/bin/sh\nexec '%s' test-once --called \"${0##*/}\" \"$@\"\n" % str(tool).replace("'", "'\\''")
    folder = store.path("shims-" + hashlib.sha256(body.encode()).hexdigest()[:12])
    os.makedirs(folder, mode=0o700, exist_ok=True)
    for name in ("flutter", "dart"):
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            handle, temporary = tempfile.mkstemp(dir=folder)
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(body)
            os.chmod(temporary, 0o700)
            os.replace(temporary, path)
    return folder
