"""The content keys of test files and the machine's record of which passed."""
import hashlib
import json
import os
import platform
import re
import stat
import tempfile
import time
from pathlib import Path

from . import dart_inputs

DAY = 86400
KEPT_DAYS = 7
KINDS = ("green", "red", "reports", "parsed")
# settings of the runner, the time zone and the language
RUN_VARIABLES = re.compile(r"(?:TZ|LANG|LANGUAGE|LC_\w+|(?:DART|FLUTTER|PUB)_\w+)\Z")


class Contents:
    """File and folder hashes, each read once, and when the newest file under each changed."""

    def __init__(self):
        self.hashes = {}
        self.changed = {}
        self.refused = {}
        self.pinned = ()

    def read(self, path):
        with open(path, "rb") as file:
            return file.read()

    def hash(self, path):
        if path in self.refused:
            raise dart_inputs.Unresolved(self.refused[path])
        if path not in self.hashes:
            try:
                self.hashes[path] = self._folder(path) if os.path.isdir(path) else self._file(path)
            except dart_inputs.Unresolved as reason:
                self.refused[path] = str(reason)
                raise
        return self.hashes[path]

    def _file(self, path):
        self.changed[path] = 0
        try:
            info = os.stat(path)
        except FileNotFoundError:
            return "gone"
        self.changed[path] = max(info.st_ctime, info.st_mtime)
        if not stat.S_ISREG(info.st_mode):
            return "no file"
        return hashlib.sha256(self.read(path)).hexdigest() + ("x" if info.st_mode & 0o100 else "")

    def whole(self, top):
        """The name of one hash for every file below `top`, but for what tools write there while tests run."""
        name = top + "*"
        if name in self.refused:
            raise dart_inputs.Unresolved(self.refused[name])
        if name not in self.hashes:
            try:
                self.hashes[name] = self._folder(top, name)
            except dart_inputs.Unresolved as reason:
                self.refused[name] = str(reason)
                raise
        return name

    def _folder(self, path, every=None):
        """The hash of a folder. What runs change in it is left out for `every`, the name of a whole repository, and
        refused otherwise."""
        whole, newest = hashlib.sha256(), 0
        followed = self.pinned + ((path,) if every else ())

        def refuse(what):
            raise dart_inputs.Unresolved("the folder %s holds %s" % (path, what))

        for at, folders, files in os.walk(path, onerror=lambda error: refuse("what cannot be read: %s" % error)):
            changing = {name for name in folders if name in dart_inputs.RUN_FOLDERS}
            if "pubspec.yaml" in files:
                changing |= {"build"}.intersection(folders)
            if every:
                changing |= {name for name in folders if _is_worktree(os.path.join(at, name))}
                files = [name for name in files if name != ".git" and name not in dart_inputs.RUN_FILES]
            elif changing:
                refuse("%s, which runs change" % min(changing))
            folders[:] = sorted(set(folders) - changing)
            paths = [os.path.join(at, name) for name in folders]
            links = [os.path.realpath(each) for each in paths if os.path.islink(each)]
            if any(not (link + os.sep).startswith(followed) for link in links):
                refuse("a link to a folder")
            labels = [os.path.relpath(link, path) if link.startswith(path) else link for link in links]
            whole.update(json.dumps([os.path.relpath(at, path), folders, labels]).encode("utf-8", "surrogatepass"))
            for name in sorted(files):
                file = os.path.join(at, name)
                whole.update(json.dumps([name, self.hash(file)]).encode("utf-8", "surrogatepass"))
                newest = max(newest, self.changed[file])
        self.changed[every or path] = newest
        return whole.hexdigest()


def _is_worktree(folder):
    """Whether a folder is another checkout of a repository, which git marks by a file."""
    try:
        with open(os.path.join(folder, ".git"), encoding="utf-8") as file:
            return "/worktrees/" in file.read()
    except (OSError, ValueError):
        return False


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
        always = {name: value for name, value in os.environ.items() if RUN_VARIABLES.match(name)}
        zone = [time.tzname, os.path.realpath("/etc/localtime")]
        shared = [parsed.rules, self.run, platform.platform(), package.outside, always, zone]
        for test in tests:
            try:
                inputs, variables, dated = package.inputs(test)
                files = sorted((package.label(path), contents.hash(path)) for path in inputs)
                changed = max(contents.changed[path] for path in inputs if path != package.config)
            except (dart_inputs.Unresolved, OSError) as error:
                self.why[test] = str(error)
                continue
            named = {name: os.environ.get(name) for name in variables}
            day = time.strftime("%Y-%m-%d") if dated else ""
            whole = json.dumps([shared, test, named, day, files], sort_keys=True)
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
