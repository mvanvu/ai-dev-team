"""What a Dart or Flutter test file depends on, read from the sources without running anything.

`Package(folder).inputs(test)` gives the files and folders that decide the test's result, or the reason they cannot be
told. It errs towards too many inputs: a text that names an existing path counts as a file the test reads.
"""
import json
import os
import re
from collections import namedtuple
from urllib.parse import unquote, urlparse

# imports: URIs of the directives. texts: the fixed part of each string, up to its first interpolation. variables: the
# environment variables it reads by name. anywhere, in_tests: what its text cannot tell. io: it can read files.
Source = namedtuple("Source", "imports texts variables anywhere in_tests io")

SKIPPED_FOLDERS = {"failures", "build", "node_modules", "__pycache__", ".dart_tool", ".git", ".ai-dev-team"}
ROOT_NOISE = (".md", ".log", ".iml", ".lock.tmp")

CODE_STOP = re.compile(r"//[^\n]*|/\*|r?'''|r?\"\"\"|r?'|r?\"|[{}]")
CURRENT = re.compile(r"\$\{\s*Directory\.current(?:\.absolute)?\.path\s*\}[/\\]")
PATH_TEXT = re.compile(r"[^\n\r\0]{1,200}\Z")
DIRECTIVE = re.compile(r"(import|export|part(?!\s+of\b)|library|part\s+of)\b([^;]*);")
LATE_DIRECTIVE = re.compile(r"^\s*(?:import|export|part)\s+\x00", re.M)
# What could lead a test to a file, a program or a setting that its sources do not name. In product code only the first
# group counts: what it starts or asks the system for does not change with the repository.
ANYWHERE = (
    ("reads Directory.current", re.compile(r"\bDirectory\s*\.\s*current\b")),
    ("reads Platform.script", re.compile(r"\bPlatform\s*\.\s*(?:script|packageConfig)\b")),
    ("loads code at run time", re.compile(r"\bIsolate\s*\.\s*(?:spawnUri|resolvePackageUri\w*|packageConfig\w*)\b")),
)
IN_TESTS = (
    ("reads Platform.executable", re.compile(r"\bPlatform\s*\.\s*(?:executable|resolvedExecutable)\b")),
    ("reads the environment", re.compile(r"\bPlatform\s*\.\s*environment\b")),
    ("starts a program", re.compile(r"\bProcess\s*\.\s*(?:run|runSync|start)\b")),
    ("reads Uri.base", re.compile(r"\bUri\s*\.\s*base\b")),
    ("loads a native library", re.compile(r"\bDynamicLibrary\s*\.\s*open\b")),
)
VARIABLE = re.compile(r"\bPlatform\s*\.\s*environment\s*\[\s*\x00(\d+)\x00\s*\]")
PROGRAM = re.compile(r"\bProcess\s*\.\s*(?:run|runSync|start)\s*\(\s*\x00(\d+)\x00")
# these depend on nothing but the arguments the test gives them
PLAIN = {(name, True) for name in ("chmod", "id", "kill", "ln", "mkfifo", "openssl", "touch")}
FOLDER_CALL = re.compile(r"\b(?:Directory|File|Link|join|joinAll|absolute)\s*\(\s*\[?\s*\x00(\d+)\x00")
# a bare word as a key of a map, not as the first value of `a ? 'x' : 'y'`
MAP_KEY = re.compile(r"(?<!\?)(?<!\?\s)\x00(\d+)\x00\s*:")
LOCAL_SERVER = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\]):\d")


def scan(text):
    """Splits a source into its code, each string replaced by \\0n\\0, and the strings themselves."""
    text = CURRENT.sub("", text)
    code, strings, at, stack = [], [], 0, []
    while at < len(text):
        stop = CODE_STOP.search(text, at)
        if not stop:
            code.append(text[at:])
            break
        code.append(text[at:stop.start()])
        at, token = stop.end(), stop.group()
        if token.startswith("//"):
            continue
        if token == "/*":
            depth = 1
            while depth:
                edge = re.compile(r"/\*|\*/").search(text, at)
                if not edge:
                    return None
                depth += 1 if edge.group() == "/*" else -1
                at = edge.end()
            code.append(" ")
        elif token == "{":
            stack.append(None)
            code.append(token)
        elif token == "}":
            if not stack:
                return None
            back = stack.pop()
            if back is None:
                code.append(token)
            else:
                code.append(" ")
                at = _string(text, at, back, code, strings, stack, None)
        else:
            at = _string(text, at, token, code, strings, stack, [])
        if at is None:
            return None
    return None if stack else ("".join(code), strings)


def _string(text, at, quote, code, strings, stack, fixed):
    """Reads on from inside a string; `fixed` collects its text, None once an interpolation has ended that part."""
    raw, quote = quote.startswith("r"), quote.lstrip("r")
    edge = re.compile(re.escape(quote) if raw else r"\\.|\$\{|\$|" + re.escape(quote), re.S)
    while True:
        stop = edge.search(text, at)
        if not stop:
            return None
        if fixed is not None:
            fixed.append(text[at:stop.start()])
        at, token = stop.end(), stop.group()
        if token == quote:
            if fixed is not None:
                code.append("\0%d\0" % len(strings))
                strings.append(("".join(fixed), True))
            return at
        if token[0] == "\\":
            if fixed is not None:
                fixed.append(token[1])
            continue
        if fixed is not None:
            code.append("\0%d\0" % len(strings))
            strings.append(("".join(fixed), False))
            fixed = None
        if token == "${":
            code.append(" ")
            stack.append(quote)
            return at


def parse(text):
    """The Source of a file, or None when its text cannot be followed."""
    found = scan(text)
    if not found:
        return None
    code, strings = found
    imports, at = [], 0
    while True:
        at = re.compile(r"\s*").match(code, at).end()
        if code.startswith("@", at):
            at = _annotation(code, at)
            continue
        hit = DIRECTIVE.match(code, at)
        if not hit:
            break
        if hit.group(1) in ("import", "export", "part"):
            # a condition compares with a string of its own: `if (dart.library.io) "x"` or `if (a == "b") "x"`
            body = re.sub(r"==\s*\x00\d+\x00", "", hit.group(2))
            uris = [strings[int(n)] for n in re.findall(r"\x00(\d+)\x00", body)]
            if not uris or not all(whole for _, whole in uris):
                return None
            imports += [uri for uri, _ in uris]
        at = hit.end()
    if LATE_DIRECTIVE.search(code, at):
        return None
    texts = set()
    keys = {int(number) for number in MAP_KEY.findall(code)}
    for number, (fixed, whole) in enumerate(strings):
        if number in keys and "/" not in fixed:
            continue
        if not whole and not fixed.endswith("/"):
            fixed = fixed.rpartition("/")[0]
        if fixed.strip("/. ") and PATH_TEXT.match(fixed):
            texts.add(fixed)
    called = {strings[int(n)][0] for n in FOLDER_CALL.findall(code)}
    variables = sorted({strings[int(n)][0] for n in VARIABLE.findall(code)})
    code = VARIABLE.sub("", code)
    code = PROGRAM.sub(lambda hit: "" if strings[int(hit.group(1))] in PLAIN else hit.group(), code)
    anywhere = [kind for kind, pattern in ANYWHERE if pattern.search(code)]
    in_tests = [kind for kind, pattern in IN_TESTS if pattern.search(code)]
    if "dart:mirrors" in imports:
        anywhere.append("uses reflection")
    if called & {".", "..", "./", "../"} or (("..", True) in strings):
        in_tests.append("names a folder by '.' or '..' alone")
    if any(LOCAL_SERVER.search(fixed) for fixed, _ in strings):
        in_tests.append("names a server on a fixed port")
    io = any(uri in ("dart:io", "package:file/local.dart") for uri in imports)
    return Source(imports, sorted(texts), variables, anywhere, in_tests, io)


def _annotation(code, at):
    at = re.compile(r"@\w*(?:\.\w+)*\s*").match(code, at).end()
    if code.startswith("(", at):
        depth = 0
        for hit in re.compile(r"[()]").finditer(code, at):
            depth += 1 if hit.group() == "(" else -1
            if not depth:
                return hit.end()
        return len(code)
    return at


class Unresolved(Exception):
    """Why the inputs of a test cannot be told."""


def _path_of(uri, base):
    parts = urlparse(uri)
    if parts.scheme == "file":
        return unquote(parts.path)
    return os.path.join(base, unquote(uri))


class Package:
    """The package in `folder`, with every source and folder read once. `parsed` keeps the sources between runs:
    `parsed.get(hash)` and `parsed.put(hash, source)`."""

    def __init__(self, folder, contents, parsed):
        self.folder = os.path.realpath(folder)
        self.contents, self.parsed = contents, parsed
        self.config = self._config()
        self.locals, self.outside = self._packages()
        self.graph = {}
        self.named = {}
        self.labels = {}
        self.common = self._common()

    def _config(self):
        at = self.folder
        while True:
            path = os.path.join(at, ".dart_tool/package_config.json")
            if os.path.isfile(path):
                return path
            if os.path.dirname(at) == at:
                raise Unresolved("no .dart_tool/package_config.json: run pub get first")
            at = os.path.dirname(at)

    def _packages(self):
        with open(self.config, encoding="utf-8") as file:
            config = json.load(file)
        base = os.path.dirname(self.config)
        cache = os.environ.get("PUB_CACHE") or os.path.join(os.path.expanduser("~"), ".pub-cache")
        stores = [cache] + [_path_of(config[key], base) for key in ("pubCache", "flutterRoot") if config.get(key)]
        stores = [os.path.realpath(store) + os.sep for store in stores]
        found, outside = {}, []
        for package in config["packages"]:
            root = os.path.realpath(_path_of(package["rootUri"], base))
            if any((root + os.sep).startswith(store) for store in stores):
                outside.append("%s %s" % (package["name"], os.path.basename(root)))
            else:
                found[package["name"]] = (root, os.path.join(root, unquote(package.get("packageUri", "lib/"))))
        return found, sorted(outside)

    def _common(self):
        """What every test of the package depends on."""
        lock, at = None, self.folder
        while not lock:
            path = os.path.join(at, "pubspec.lock")
            if os.path.isfile(path):
                lock = path
            elif os.path.dirname(at) == at:
                raise Unresolved("no pubspec.lock")
            at = os.path.dirname(at)
        files = {lock}
        for name in os.listdir(self.folder):
            path = os.path.join(self.folder, name)
            if not name.startswith(".") and not name.endswith(ROOT_NOISE) and os.path.isfile(path):
                files.add(path)
        for name, (root, _) in self.locals.items():
            if os.path.isdir(os.path.join(root, "hook")):
                raise Unresolved("package %s builds code with a hook" % name)
            spec = os.path.join(root, "pubspec.yaml")
            if os.path.isfile(spec):
                files.add(spec)
                files.update(self._assets(root, spec))
        return files

    @staticmethod
    def _assets(root, spec):
        with open(spec, encoding="utf-8") as file:
            section = re.search(r"^flutter:[ \t]*\n((?:[ \t#].*\n|\n)*)", file.read() + "\n", re.M)
        lines = section and re.findall(r"^\s*(?:-\s+)?(?:(?:asset|path):\s*)?[\"']?([\w.@+\-/ ]+?)[\"']?\s*(?:#.*)?$", section.group(1), re.M)
        for line in lines or ():
            path = os.path.join(root, line)
            if "/" in line and not line.startswith(("..", "/")) and os.path.exists(path):
                yield path

    def source(self, path):
        if path not in self.graph:
            data = self.contents.read(path)
            key = self.contents.hash(path)
            kept = self.parsed.get(key)
            if kept is None:
                kept = parse(data.decode("utf-8", "replace"))
                if kept is None:
                    raise Unresolved("%s cannot be read as Dart" % self.label(path))
                self.parsed.put(key, kept)
            self.graph[path] = (kept, [self._import(uri, path) for uri in kept.imports if not uri.startswith("dart:")])
        return self.graph[path]

    def _import(self, uri, path):
        """The file an import names, or None for one of a package that the lock file or the SDK pins."""
        if uri.startswith("package:"):
            name, _, rest = uri[len("package:"):].partition("/")
            if name not in self.locals:
                if any(line.split(" ", 1)[0] == name for line in self.outside):
                    return None
                raise Unresolved("%s imports %s, which no package has" % (self.label(path), uri))
            target = os.path.join(self.locals[name][1], unquote(rest))
        elif ":" in uri:
            raise Unresolved("%s imports %s" % (self.label(path), uri))
        else:
            target = os.path.join(os.path.dirname(path), unquote(uri))
        target = os.path.normpath(target)
        if not os.path.isfile(target):
            raise Unresolved("%s imports %s, which does not exist" % (self.label(path), uri))
        return target

    def label(self, path):
        if path not in self.labels:
            self.labels[path] = os.path.relpath(path, self.folder).replace(os.sep, "/")
        return self.labels[path]

    def closure(self, test):
        seen, left = {test}, [test]
        while left:
            for target in self.source(left.pop())[1]:
                if target and target not in seen:
                    seen.add(target)
                    left.append(target)
        return seen

    def _product(self, path):
        return any(path.startswith(lib) for _, lib in self.locals.values())

    def inputs(self, test):
        """(files and folders that decide the result, names of environment variables); raises Unresolved."""
        test = os.path.join(self.folder, test)
        code = self.closure(test)
        at = os.path.dirname(test)
        while at.startswith(self.folder):
            path = os.path.join(at, "flutter_test_config.dart")
            if os.path.isfile(path):
                code |= self.closure(path)
                break
            at = os.path.dirname(at)
        tests = {path for path in code if not self._product(path)}
        reads_files = any(self.source(path)[0].io for path in tests)
        found, variables = set(self.common) | code, set()
        for path in code:
            source = self.source(path)[0]
            stops = source.anywhere + (source.in_tests if path in tests else [])
            if stops:
                raise Unresolved("%s %s" % (self.label(path), stops[0]))
            variables.update(source.variables)
            found |= self._named(path, test, path not in tests, reads_files)
        return found, variables

    def _named(self, path, test, product, reads_files):
        """The existing files and folders that the strings of a source name."""
        bases = (self.folder,) if product else (self.folder, os.path.dirname(path), os.path.dirname(test))
        key = (path, bases, reads_files)
        top = os.path.dirname(os.path.dirname(self.config)) + os.sep
        if key not in self.named:
            found = set()
            for text in self.source(path)[0].texts:
                if "/" not in text and "." not in text and (product or not reads_files):
                    continue
                targets = [os.path.normpath(os.path.join(base, text)) for base in bases]
                targets = [target for target in targets if target.startswith(top)]
                there = [target for target in targets if os.path.exists(target)]
                if not there and reads_files and not product and "/" in text:
                    # the start of a name that is put together, or a file another change adds
                    there = [os.path.dirname(target) for target in targets if os.path.isdir(os.path.dirname(target))]
                for target in there:
                    if target != self.config and SKIPPED_FOLDERS & set(self.label(target).split("/")):
                        raise Unresolved("%s names %s, which runs change" % (self.label(path), text))
                    if target not in bases:
                        found.add(target)
            self.named[key] = found
        return self.named[key]

