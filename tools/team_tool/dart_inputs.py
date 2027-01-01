"""What a Dart or Flutter test file depends on, read from the sources without running anything.

`Package(folder).inputs(test)` gives the files and folders that decide the test's result, or the reason they cannot be
told. Dart code leaves its imports only through a few names, those of `dart:io` above all. Each use of one, in any
source the test reaches, either names its path as one whole string, which becomes an input, or stands for every file of
the repository, or makes the test run.
"""
import json
import os
import re
from collections import namedtuple
from urllib.parse import unquote, urlparse

FIELDS = "imports files reaches texts variables clock parents lists"


class Source(namedtuple("Source", FIELDS)):
    """What one file tells.

    imports: URIs of the directives. files: [base, path] for each use of a file or folder. `base` tells where a relative
    path starts: "package", or "test" for a golden. The path is empty unless it is written as one whole string. reaches:
    what else it reaches. texts: strings that matter when a path is unknown. variables: the environment variables it
    reads by name. clock: it reads the date. parents, lists: it asks for the folder above something, or for the content
    of a folder.
    """

    __slots__ = ()


# what tools write here while tests run
RUN_FOLDERS = {"node_modules", ".dart_tool", ".git", ".ai-dev-team", "ephemeral"}
RUN_FILES = (".flutter-plugins", ".flutter-plugins-dependencies")
ROOT_NOISE = (".md", ".log", ".iml", ".lock.tmp")

CODE_STOP = re.compile(r"//[^\n]*|/\*|r?'''|r?\"\"\"|r?'|r?\"|[{}]")
CURRENT = re.compile(r"\$\{\s*Directory\.current(?:\.absolute)?\.path\s*\}[/\\]")
SEPARATOR = re.compile(r"\$\{\s*(?:Platform\s*\.\s*pathSeparator|\w+\s*\.\s*separator)\s*\}|\$separator\b")
DIRECTIVE = re.compile(r"(import|export|part(?!\s+of\b)|library|part\s+of)\b([^;]*);")
# the other files of a directive, and what is known of their conditions where tests run
CONDITION = re.compile(r"\bif\s*\(([^)]*)\)\s*\x00(\d+)\x00")
TRUE = re.compile(r"\s*dart\.library\.(?:io|ffi|isolate)\s*\Z")
FALSE = re.compile(r"\s*dart\.library\.(?:html|js\w*)\s*\Z")
LATE_DIRECTIVE = re.compile(r"^[ \t]*(?:import|export|part)\s+\x00", re.M)
CLOCK = re.compile(r"\bDateTime\s*\.\s*(?:now|timestamp)\b|\bclock\s*\.\s*now\b")
VARIABLE = re.compile(r"\bPlatform\s*\.\s*environment\s*\[\s*\x00(\d+)\x00\s*\]")
PROGRAM = re.compile(r"\bProcess\s*\.\s*(?:run|runSync|start)\s*\(\s*\x00(\d+)\x00")
# these depend on nothing but the arguments the test gives them
PLAIN = {"chmod", "kill", "ln", "mkfifo", "touch"}

# A constructor or a static member is the only way to a file, a server, a program or the system; a bare type is none.
OWN_TEMPORARY = r"systemTemp\s*\)?\s*\.\s*(?:createTemp|path\b)"
FILE = re.compile(r"\b(?:Directory|File|Link)\s*(?:\(|\.(?!\s*%s))" % OWN_TEMPORARY)
GOLDEN = re.compile(r"\bmatchesGoldenFile\b\s*\(?")
UNKNOWN_FILE = re.compile(
    r"\b(?:FileSystemEntity|FileStat)\s*\.|\bIOOverrides\b|\bfromFilePath\b|FileComparator\b"
    r"|\b(?:useCertificateChain|usePrivateKey|setTrustedCertificates|setClientAuthorities)\b"
    r"|\btypedef\b[^;]*=\s*(?:\w+\s*\.\s*)?(?:Directory|File|Link|FileSystemEntity|FileStat)\s*;"
)
REACHES = (
    ("connects to a server or starts one", re.compile(
        r"\b[A-Z]\w*Socket\s*\.(?!\s*fromUpgradedSocket)|\bSocket\s*\.|\bHttpServer\s*\.|\bHttpClient\s*[(.]"
        r"|\bHttpOverrides\b|\boverrideHttpClient\b|\bLiveTestWidgetsFlutterBinding\b|\bInternetAddress\s*\.\s*lookup"
        r"|\bNetworkInterface\s*\."
    )),
    ("starts a program", re.compile(r"\bProcess\s*\.")),
    ("reads the environment", re.compile(r"\bPlatform\s*\.\s*environment\b")),
    ("asks the system", re.compile(
        r"\bPlatform\s*\.(?!\s*(?:is[A-Z]|pathSeparator|lineTerminator|operatingSystem\b|environment))"
        r"|\b(?:stdin|stdioType)\b|\bstdout\s*\.\s*(?:hasTerminal|terminal|supports)"
        r"|\bProcessInfo\s*\.|\b(?!%s)systemTemp\b" % OWN_TEMPORARY
    )),
    ("loads native code", re.compile(r"\bDynamicLibrary\s*\.|\bNative\s*[<(]")),
    ("loads code at run time", re.compile(
        r"\bIsolate\s*\.\s*(?:spawnUri|resolvePackageUri|packageConfig)|\bspawnHybrid(?:Uri|Code)\b"
        r"|\bDartPluginRegistrant\b"
    )),
    ("changes the current folder", re.compile(r"\bDirectory\s*\.\s*current\s*=(?!=)")),
    ("gives a class of dart:io another name", re.compile(
        r"\btypedef\b[^;]*=\s*(?:\w+\s*\.\s*)?(?:\w*Socket|HttpServer|HttpClient|Process|Platform|DynamicLibrary)\s*;"
    )),
)
PARENT = re.compile(r"\.\s*parent\b")
LISTS = re.compile(r"\.\s*list(?:Sync)?\s*\(")

# These come with the SDK and reach nothing that a test does not hand them; the sources of other packages are read.
FRAMEWORK = set(
    "flutter flutter_test flutter_localizations flutter_web_plugins material_ui cupertino_ui sky_engine test test_api"
    " test_core matcher".split()
)


def scan(text):
    """Splits a source into its code, each string replaced by \\0n\\0, and the strings themselves: the fixed parts of
    each, between its interpolations. Strings side by side are one."""
    text = SEPARATOR.sub("/", CURRENT.sub("", text))
    code, strings, at, stack = [], [], 0, []
    ended = None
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
            continue
        if token == "{":
            stack.append(None)
            code.append(token)
            continue
        if token == "}":
            if not stack:
                return None
            back = stack.pop()
            if back is None:
                code.append(token)
                continue
            code.append(" ")
            quote, number = back
        elif ended and not "".join(code[ended[1]:]).strip():
            quote, number = token, ended[0]
        else:
            quote, number = token, len(strings)
            code.append("\0%d\0" % number)
            strings.append([""])
        at, open_ = _string(text, at, quote, strings[number])
        ended = None if open_ else (number, len(code))
        if at is None:
            return None
        if open_:
            code.append(" ")
            stack.append((quote, number))
    return None if stack else ("".join(code), strings)


def _string(text, at, quote, parts):
    """Reads on from inside a string, adding to its parts: (where it stopped, whether at the code of a `${`)."""
    raw, quote = quote.startswith("r"), quote.lstrip("r")
    edge = re.compile(re.escape(quote) if raw else r"\\.|\$\{|\$[A-Za-z_]\w*|" + re.escape(quote), re.S)
    piece = [parts.pop()]
    for stop in edge.finditer(text, at):
        piece.append(text[at:stop.start()])
        at, token = stop.end(), stop.group()
        if token[0] == "\\":
            piece.append(token[1])
            continue
        parts.append("".join(piece))
        if token == quote:
            return at, False
        piece = []
        if token == "${":
            parts.append("")
            return at, True
    return None, False


def parse(text):
    """The Source of a file, or None when its text cannot be followed."""
    found = scan(text)
    if not found:
        return None
    code, strings = found
    imports, directives, at = [], set(), 0
    while True:
        at = re.compile(r"\s*").match(code, at).end()
        if code.startswith("@", at):
            at = _annotation(code, at)
            continue
        hit = DIRECTIVE.match(code, at)
        if not hit:
            break
        if hit.group(1) in ("import", "export", "part"):
            numbers = [int(number) for number in re.findall(r"\x00(\d+)\x00", hit.group(2))]
            directives.update(numbers)
            if not numbers or any(len(strings[number]) > 1 for number in numbers):
                return None
            imports += [strings[number][0] for number in _compiled(hit.group(2), numbers[0])]
        at = hit.end()
    if LATE_DIRECTIVE.search(code, at):
        return None
    code = code[at:]
    texts = {"*".join(parts) for number, parts in enumerate(strings) if number not in directives}
    files = [["package", _path(code, hit.end(), strings)] for hit in FILE.finditer(code)]
    files += [["test", _path(code, hit.end(), strings)] for hit in GOLDEN.finditer(code)]
    if UNKNOWN_FILE.search(code):
        files.append(["package", ""])
    variables = sorted({strings[int(number)][0] for number in VARIABLE.findall(code)})
    named = VARIABLE.sub("", code)
    named = PROGRAM.sub(lambda hit: "" if strings[int(hit.group(1))][0] in PLAIN else hit.group(), named)
    reaches = [kind for kind, pattern in REACHES if pattern.search(named)]
    if "dart:mirrors" in imports:
        reaches.append("uses reflection")
    return Source(
        imports, sorted(files), reaches, sorted(text for text in texts if _leads_away(text)), variables,
        bool(CLOCK.search(code)), bool(PARENT.search(code)), bool(LISTS.search(code)),
    )


def _compiled(directive, number):
    """The numbers of the files a directive can name where tests run: the first whose condition holds, else `number`."""
    for condition, other in CONDITION.findall(directive):
        if not FALSE.match(condition):
            yield int(other)
        if TRUE.match(condition):
            return
    yield number


def _leads_away(text):
    """Whether a string can lead a path that is put together away from the files of the repository. `build` alone is too
    common a word to tell."""
    words = set(text.split("/"))
    changing = RUN_FOLDERS | ({"build"} if "/" in text else set())
    return text.startswith(("/", "file:/")) or ".." in words or not words.isdisjoint(changing)


def _path(code, at, strings):
    """The argument that starts at `at` when it is one whole string, else nothing."""
    whole = re.compile(r"\s*\x00(\d+)\x00\s*,?\s*\)").match(code, at) if code[at - 1] == "(" else None
    parts = strings[int(whole.group(1))] if whole else []
    return parts[0] if len(parts) == 1 else ""


def _closing(code, at):
    """The place behind the bracket that closes the one at `at`."""
    depth = 0
    for hit in re.compile(r"[()]").finditer(code, at):
        depth += 1 if hit.group() == "(" else -1
        if not depth:
            return hit.end()
    return len(code)


def _annotation(code, at):
    at = re.compile(r"@\w*(?:\.\w+)*\s*").match(code, at).end()
    return _closing(code, at) if code.startswith("(", at) else at


class Unresolved(Exception):
    """Why the inputs of a test cannot be told."""


def _path_of(uri, base):
    parts = urlparse(uri)
    if parts.scheme == "file":
        return unquote(parts.path)
    return os.path.join(base, unquote(uri))


def _text(path):
    with open(path, encoding="utf-8") as file:
        return file.read()


def _above(folder, name):
    """The nearest path of this name in the folder or one above it."""
    while True:
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return path
        if os.path.dirname(folder) == folder:
            return None
        folder = os.path.dirname(folder)


def runner_settings(folder):
    """The configuration files of `package:test` for a package, those they include too."""
    own = os.path.join(folder, "dart_test.yaml")
    user = os.environ.get("DART_TEST_CONFIG") or os.path.join(os.path.expanduser("~"), ".dart_test.yaml")
    left, found = [path for path in (own, user) if os.path.exists(path)], []
    while left:
        path = left.pop()
        if path in found:
            continue
        if not os.path.isfile(path):
            raise Unresolved("the test configuration %s is no file" % path)
        found.append(path)
        for name in re.findall(r"(?:^|[{,])\s*[\"']?include[\"']?\s*:\s*[\"']?([^\"'#\n,}]+)", _text(path), re.M):
            left.append(os.path.normpath(os.path.join(os.path.dirname(path), name.strip())))
    return found


def _scalars(text):
    """The keys and values of a piece of simple YAML."""
    for line in text.splitlines():
        line = re.sub(r"(?:^|\s)#.*", "", line)
        for part in re.split(r"[\[\]{},]|:(?=\s|$)|(?:^|(?<=\s))-(?=\s)", line):
            if part.strip("\"' \t"):
                yield part.strip("\"' \t")


def _section(text, name):
    """The body of a top-level key of a YAML file."""
    found = re.search(r"^[\"']?%s[\"']?[ \t]*:(.*(?:\n(?:[ \t#-].*|[ \t\r]*(?=\n)))*)" % name, text, re.M)
    return found.group(1) if found else ""


class Package:
    """The package in `folder`, with every source and folder read once. `parsed` keeps the sources between runs:
    `parsed.get(hash)` and `parsed.put(hash, source)`."""

    def __init__(self, folder, contents, parsed):
        self.folder = os.path.realpath(folder)
        self.contents, self.parsed = contents, parsed
        self.config = _above(self.folder, ".dart_tool/package_config.json")
        if not self.config:
            raise Unresolved("no .dart_tool/package_config.json: run pub get first")
        # names relative to the package are the same in every worktree, as far as the repository goes
        self.top = os.path.dirname(_above(self.folder, ".git") or os.path.dirname(self.config)) + os.sep
        self.locals, self.pinned, self.outside = self._packages()
        self.graph = {}
        self.labels = {}
        self.hosted = {}
        self.registers = {}
        self.mentions = {}
        self.common = self._common()

    def _packages(self):
        """({name: (folder, sources)} of the packages that can change, {name: sources} of those the lock file or the
        SDK pins, what tells the versions of these)."""
        config = json.loads(_text(self.config))
        base = os.path.dirname(self.config)
        cache = os.environ.get("PUB_CACHE") or os.path.join(os.path.expanduser("~"), ".pub-cache")
        stores = [cache] + [_path_of(config[key], base) for key in ("pubCache", "flutterRoot") if config.get(key)]
        stores = self.contents.pinned = tuple(os.path.realpath(store) + os.sep for store in stores)
        found, pinned, outside = {}, {}, []
        for package in config["packages"]:
            root = os.path.realpath(_path_of(package["rootUri"], base))
            sources = os.path.join(root, unquote(package.get("packageUri", "lib/")))
            if (root + os.sep).startswith(stores):
                pinned[package["name"]] = sources
                outside.append("%s %s" % (package["name"], os.path.basename(root)))
            else:
                found[package["name"]] = (root, sources)
        return found, pinned, sorted(outside)

    def _common(self):
        """What every test of the package depends on."""
        lock = _above(self.folder, "pubspec.lock")
        if not lock:
            raise Unresolved("no pubspec.lock")
        files = {lock}
        files.update(runner_settings(self.folder))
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
                files.update(self._assets(name, root, _text(spec)))
        return files

    def _assets(self, name, root, spec):
        section = _section(spec, "flutter")
        if re.search(r":\s*[&*|>]|\\", section) or (not section and re.search(r"\b(?:assets|fonts)[\"']?\s*:", spec)):
            raise Unresolved("the assets of package %s cannot be read" % name)
        if re.search(r"\bgenerate\s*:\s*true\b", section):
            settings = os.path.join(root, "l10n.yaml")
            section += "\n" + (_text(settings) if os.path.isfile(settings) else "")
            section += "\n- lib/l10n/" if os.path.isdir(os.path.join(root, "lib/l10n")) else ""
        if "transformers" in section and not self.locals.keys().isdisjoint(_scalars(section)):
            raise Unresolved("package %s changes its assets with a package of the repository" % name)
        for text in _scalars(section):
            path = os.path.normpath(os.path.join(root, text))
            if path != root and os.path.exists(path):
                yield path
                folder, file = os.path.split(path)
                for scale in os.listdir(folder):
                    if re.fullmatch(r"\d+(?:\.\d+)?x", scale) and os.path.exists(os.path.join(folder, scale, file)):
                        yield os.path.join(folder, scale, file)
            elif "/" in text and not text.startswith("packages/") and "://" not in text:
                raise Unresolved("package %s declares %s, which does not exist" % (name, text))

    def source(self, path):
        """(the Source of a file, the local files it imports, the files of pinned packages it imports)."""
        if path not in self.graph:
            kept = self._parsed(self.contents.hash(path), path)
            local, hosted = set(), set()
            for uri in kept.imports:
                if not uri.startswith("dart:"):
                    target, pinned = self._import(uri, path)
                    (hosted if pinned else local).add(target)
            self.graph[path] = (kept, local, sorted(hosted))
        return self.graph[path]

    def _parsed(self, key, path):
        kept = self.parsed.get(key)
        if kept is None:
            kept = parse(self.contents.read(path).decode("utf-8", "replace"))
            if kept is None:
                raise Unresolved("%s cannot be read as Dart" % self.label(path))
            self.parsed.put(key, kept)
        return kept

    def _import(self, uri, path):
        """(the file an import names, whether it lies in a pinned package)."""
        pinned = False
        if uri.startswith("package:"):
            name, _, rest = uri[len("package:"):].partition("/")
            pinned = name in self.pinned
            if not pinned and name not in self.locals:
                raise Unresolved("%s imports %s, which no package has" % (self.label(path), uri))
            target = os.path.join(self.pinned[name] if pinned else self.locals[name][1], unquote(rest))
        elif ":" in uri:
            raise Unresolved("%s imports %s" % (self.label(path), uri))
        else:
            target = os.path.join(os.path.dirname(path), unquote(uri))
        target = os.path.normpath(target)
        if not pinned and not os.path.isfile(target):
            raise Unresolved("%s imports %s, which does not exist" % (self.label(path), uri))
        return target, pinned

    def label(self, path):
        if path not in self.labels:
            inside = path.startswith(self.top)
            self.labels[path] = (os.path.relpath(path, self.folder) if inside else path).replace(os.sep, "/")
        return self.labels[path]

    def closure(self, test):
        seen, left = {test}, [test]
        while left:
            new = self.source(left.pop())[1] - seen
            seen |= new
            left += new
        return seen

    def _package_of(self, path):
        return next((name for name, sources in self.pinned.items() if path.startswith(sources)), "")

    def _leads_out(self, entry):
        """(how a file of a pinned package, or one it imports, leaves the sources, empty when none does; the classes of
        a plugin for one system, which nobody registers in a test, so they matter only where a source names them;
        whether one reads the date)."""
        if entry not in self.hosted:
            seen, left, why, classes, clock = {entry}, [entry], "", set(), False
            while left and not why:
                path = left.pop()
                package = self._package_of(path)
                if package in FRAMEWORK:
                    continue
                own = self._system_classes(package, path) if path != entry else set()
                if own:
                    classes |= own
                    continue
                try:
                    info = os.stat(path)
                    source = self._parsed("%s %d %d" % (path, info.st_size, info.st_mtime_ns), path)
                    new = {self._import(uri, path)[0] for uri in source.imports if not uri.startswith("dart:")} - seen
                except (OSError, Unresolved):
                    why = "cannot be read"
                    break
                if source.reaches or source.files or source.variables:
                    why = (source.reaches + ["reads files or the environment"])[0]
                clock |= source.clock
                seen |= new
                left += sorted(new)
            self.hosted[entry] = (why, classes, clock)
        return self.hosted[entry]

    def _system_classes(self, package, path):
        """The classes of a file that holds a class its package registers as a plugin for one system."""
        if package not in self.registers:
            spec = os.path.join(os.path.dirname(self.pinned.get(package, "").rstrip("/")), "pubspec.yaml")
            text = _text(spec) if os.path.isfile(spec) else ""
            self.registers[package] = set(re.findall(r"\bdartPluginClass\s*:\s*[\"']?(\w+)", text))
        if not self.registers[package]:
            return set()
        classes = set(re.findall(r"\bclass\s+([A-Z]\w*)", self.contents.read(path).decode("utf-8", "replace")))
        return classes if classes & self.registers[package] else set()

    def inputs(self, test):
        """(files and folders that decide the result, names of environment variables, whether the date does too);
        raises Unresolved."""
        test = os.path.join(self.folder, test)
        code = self.closure(test)
        at = os.path.dirname(test)
        while at.startswith(self.folder):
            path = os.path.join(at, "flutter_test_config.dart")
            if os.path.isfile(path):
                code |= self.closure(path)
                break
            at = os.path.dirname(at)
        pinned = [self._leads_out(target) for path in code for target in self.source(path)[2]]
        classes = {name for _, names, _ in pinned for name in names}
        for path in sorted(code):
            self._stop(path, classes)
        sources = [self.source(path)[0] for path in code]
        texts = {text for source in sources for text in source.texts}
        uses = {tuple(use) for source in sources for use in source.files}
        found = set(self.common) | code
        if uses:
            found |= self._files(uses, texts, os.path.dirname(test))
        if any(source.parents for source in sources) and any(source.lists for source in sources):
            found.add(self._repository(texts))
        variables = {name for source in sources for name in source.variables}
        return found, variables, any(source.clock for source in sources) or any(clock for _, _, clock in pinned)

    def _stop(self, path, classes):
        source, _, hosted = self.source(path)
        for reason in source.reaches:
            raise Unresolved("%s %s" % (self.label(path), reason))
        for target in hosted:
            why = self._leads_out(target)[0]
            if why:
                raise Unresolved("%s uses package:%s, which %s" % (self.label(path), self._package_of(target), why))
        if classes and self._mentions(path, r"\b(?:%s)\b" % "|".join(sorted(classes))):
            raise Unresolved("%s uses the side of a plugin for one system" % self.label(path))
        for name in source.variables:
            if re.search(r"[/\\:]", os.environ.get(name, "")):
                raise Unresolved("%s reads %s, which names a path or a server" % (self.label(path), name))

    def _files(self, uses, texts, folder):
        """What the sources can read by these uses; `folder` is that of the test."""
        found = set(self._of_the_machine(texts))
        for base, text in uses:
            named = self._named(folder if base == "test" else self.folder, text)
            found.add(named or self._repository(texts))
        return found

    def _mentions(self, path, pattern):
        if (path, pattern) not in self.mentions:
            text = self.contents.read(path).decode("utf-8", "replace")
            self.mentions[path, pattern] = bool(re.search(pattern, text))
        return self.mentions[path, pattern]

    def _named(self, base, text):
        """The file or folder a path leads to, or None when that can be any."""
        if not text:
            return None
        target = os.path.normpath(os.path.join(base, text))
        if (self.folder + os.sep).startswith(target.rstrip(os.sep) + os.sep):
            return None
        if target == self.config:
            return target
        if os.path.isdir(target) and not target.startswith(self.top):
            raise Unresolved("it names %s, a folder outside the repository" % text)
        if not RUN_FOLDERS.isdisjoint(self.label(target).split("/")) or self._builds(target):
            raise Unresolved("it names %s, which runs change" % text)
        return target

    @staticmethod
    def _of_the_machine(texts):
        """The files of the machine that strings name."""
        for text in texts:
            if text.startswith(("/", "file:/")):
                fixed = text.partition("*")[0]
                target = os.path.normpath("/" + re.sub(r"^(?:file:)?/+", "", fixed))
                if os.path.dirname(target) != "/" and os.path.exists(target):
                    if os.path.isdir(target):
                        raise Unresolved("it names %s, a folder of the machine" % text)
                    yield target

    def _repository(self, texts):
        """What stands for every file of the repository, for a test that can read any."""
        for text in texts:
            words = text.split("/")
            target = os.path.normpath(os.path.join(self.folder, text.partition("*")[0]))
            if ".." in words and not (target + os.sep).startswith(self.top):
                raise Unresolved("it names %s, outside the repository" % text)
            changing = (RUN_FOLDERS | {"build"}).intersection(words)
            if changing and target != self.config:
                raise Unresolved("it reads files and names %s, which runs change" % min(changing))
        return self.contents.whole(self.top)

    def _builds(self, path):
        return any((path + os.sep).startswith(os.path.join(root, "build") + os.sep) for root, _ in self.locals.values())
