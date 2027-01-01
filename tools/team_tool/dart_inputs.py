"""What a Dart or Flutter test file depends on, read from the sources without running anything.

`Package(folder).inputs(test)` gives the files and folders that decide the test's result, or the reason they cannot be
told. It errs towards too many inputs: a text that names an existing path counts as a file the test reads.
"""
import json
import os
import re
import subprocess
import tempfile
from collections import namedtuple
from urllib.parse import unquote, urlparse

FIELDS = "imports texts variables anywhere in_tests io goldens clock roots package_roots tails network binds"


class Source(namedtuple("Source", FIELDS)):
    """What one file tells.

    imports: URIs of the directives. texts: the fixed part of each string, up to its first interpolation. tails: the
    later fixed parts. variables: the environment variables it reads by name. anywhere, in_tests: what its text cannot
    tell. io: it can read files. goldens: it compares images. clock: it reads the date. roots: folders it names by dots
    alone. package_roots: those it names from where the package configuration says a package is. network: it connects to
    a server or names this machine. binds: it starts a server.
    """

    __slots__ = ()


# what tools write here while tests run
RUN_FOLDERS = {"node_modules", ".dart_tool", ".git", ".ai-dev-team"}
ROOT_NOISE = (".md", ".log", ".iml", ".lock.tmp")

CODE_STOP = re.compile(r"//[^\n]*|/\*|r?'''|r?\"\"\"|r?'|r?\"|[{}]")
CURRENT = re.compile(r"\$\{\s*Directory\.current(?:\.absolute)?\.path\s*\}[/\\]")
SEPARATOR = re.compile(r"\$\{\s*(?:Platform\s*\.\s*pathSeparator|\w+\s*\.\s*separator)\s*\}|\$separator\b")
PATH_TEXT = re.compile(r"[^\n\r\0]{1,200}\Z")
DIRECTIVE = re.compile(r"(import|export|part(?!\s+of\b)|library|part\s+of)\b([^;]*);")
LATE_DIRECTIVE = re.compile(r"^\s*(?:import|export|part)\s+\x00", re.M)
# What could lead a test to a file, a program, a server or a setting that its sources do not name. In product code only
# the first group counts.
ANYWHERE = (
    ("reads Directory.current", re.compile(r"\bDirectory\s*\.\s*current\b|\bcurrentDirectory\b")),
    ("reads the environment", re.compile(r"\bPlatform\s*\.\s*environment\b")),
    ("reads Platform.script", re.compile(r"\bPlatform\s*\.\s*(?:script|packageConfig)\b")),
    ("loads code at run time", re.compile(r"\bIsolate\s*\.\s*(?:spawnUri|resolvePackageUri\w*|packageConfig\w*)\b")),
)
IN_TESTS = (
    ("reads Platform.executable", re.compile(r"\bPlatform\s*\.\s*(?:executable|resolvedExecutable)\b")),
    ("starts a program", re.compile(r"\bProcess\s*\.\s*(?:run|runSync|start)\b")),
    ("reads Uri.base", re.compile(r"\bUri\s*\.\s*base\b")),
    ("loads a native library", re.compile(r"\bDynamicLibrary\s*\.\s*open\b")),
    ("looks at the network", re.compile(r"\bInternetAddress\s*\.\s*lookup\b|\bNetworkInterface\s*\.\s*list\b")),
)
CONNECTS = re.compile(
    r"Socket\w*\s*\.\s*(?:connect|startConnect)\b|\bRawDatagramSocket\b|\bHttpClient\s*(?:\(|\.\s*new\b)"
    r"|\b(?:IOClient|Dio)\s*\("
)
BINDS = re.compile(r"Socket\s*\.\s*(?:bind|secureServer)\b|\bHttpServer\s*\.\s*\w|\bserve\s*\(")
# a port that is written down, or one that a database or a broker is known by
PORT = re.compile(
    r"port\w*\s*[:=]\s*[1-9]\d+\b|\bloopbackIPv[46](?:\.\w+)*\s*,\s*[1-9]\d+\b"
    r"|\b(?:1433|3306|5432|5672|6379|9092|9200|11211|27017)\b", re.I
)
HTTP_CALL = r"(?:Client\s*\(|(?:get|post|put|patch|delete|head|read|readBytes)\s*\()"
CLIMBS = re.compile(r"\.\s*parent\b(?!\s*\.\s*create)|\bdirname\s*\(|\b(?:Stack)?Trace\s*\.\s*current\b")
CLOCK = re.compile(r"\bDateTime\s*\.\s*(?:now|timestamp)\b|\bclock\s*\.\s*now\b")
GOLDENS = re.compile(r"matchesGoldenFile|GoldenFileComparator", re.I)
VARIABLE = re.compile(r"\bPlatform\s*\.\s*environment\s*\[\s*\x00(\d+)\x00\s*\]")
PROGRAM = re.compile(r"\bProcess\s*\.\s*(?:run|runSync|start)\s*\(\s*\x00(\d+)\x00")
# these depend on nothing but the arguments the test gives them
PLAIN = {"chmod", "id", "kill", "ln", "mkfifo", "openssl", "touch"}
FOLDER_CALL = re.compile(r"\b(?:Directory|File|Link|join|joinAll|absolute)\s*\(\s*\[?\s*\x00(\d+)\x00")
HOST_AND_PORT = re.compile(r"\x00(\d+)\x00\s*,\s*[1-9]\d+\b")
RESOLVES = re.compile(r"\.\s*resolve\s*\(\s*\x00(\d+)\x00")
# not the first value of `a ? 'x' : 'y'`
MAP_KEY = re.compile(r"(?<!\?)(?<!\?\s)\x00(\d+)\x00\s*:")
TEXT_CALL = re.compile(r"\.\s*(?:split|join|contains|\w+With|\w*[iI]ndexOf|replace\w+)\s*\(\s*\x00(\d+)\x00")
CUT = re.compile(r"\x00(\d+)\x00\s*\+")

# An address that something may answer; the names and numbers reserved for examples never do.
SCHEME = re.compile(
    r"\b(?:https?|wss?|s?ftp|postgres(?:ql)?|mysql|mariadb|rediss?|amqps?|mongodb(?:\+srv)?|nats|grpc|tcp|udp|mqtts?"
    r"|ldaps?|smtps?|ssh)://([^/?#\s]*)", re.I
)
EXAMPLES = r"(?:192\.0\.2|198\.51\.100|203\.0\.113)\."
NUMBERS = re.compile(
    r"(?<![\w.])(?!%s)\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\w)|(?<![\w:])(?!2001:db8)[0-9a-f:]*::[0-9a-f]" % EXAMPLES, re.I
)
LOCAL = re.compile(
    r"(?<![\w.-])(?:localhost|127(?:\.\d{1,3}){3}|0\.0\.0\.0|\[?::1\]?)(?:(:\d)|(?![\w.-]*\w))", re.I
)
HOST_NAME = re.compile(
    r"(?!(?:com|org|net|io|dev|app)\.)(?:(?:[\w-]+\.)+(?:com|net|org|io|dev|app|cloud|internal|local|lan|corp|intranet)"
    r"|(?:[\w-]+\.){2,}[a-z]{2})(?::\d+)?(?:/.*)?\Z", re.I
)
HOST_PORT = re.compile(r"(?!rsa:)[a-z][\w.-]*:\d{4,5}\Z", re.I)
RESERVED = re.compile(r"(?:(?:.*[.@])?[\w*-]+\.(?:test|invalid|example)\.?|%s\d+)(?::[\d*]*)?\Z" % EXAMPLES, re.I)
HOST_ARGUMENT = re.compile(r"(?:\b\w*[hH]ost\s*[:=]|\bUri\s*\.\s*https?\s*\()\s*\x00(\d+)\x00")
ENTRY = re.compile(r"\x00(\d+)\x00\s*:\s*(?:\x00(\d+)\x00|[1-9]\d+\b)")

# Hosted packages a test may import: they read and reach nothing but what the test hands them. Any other one may look
# for files, images or servers on its own.
KNOWN = set("""
    flutter flutter_test flutter_localizations flutter_web_plugins sky_engine test test_api test_core matcher checks
    meta collection async path intl clock fake_async mockito mocktail mocktail_image_network http http_parser dio
    http_mock_adapter bloc flutter_bloc bloc_test hydrated_bloc riverpod flutter_riverpod hooks_riverpod
    riverpod_annotation flutter_hooks provider get_it injectable go_router auto_route equatable freezed_annotation
    json_annotation built_value built_collection crypto cryptography pointycastle convert typed_data vector_math uuid
    mobile_scanner flutter_foreground_task connectivity_plus
    timezone decimal rational rxdart stream_channel stream_transform shelf shelf_router shelf_web_socket
    web_socket_channel drift sqlite3 sqflite_common sqflite_common_ffi sembast hive shared_preferences
    shared_preferences_platform_interface plugin_platform_interface path_provider_platform_interface
    url_launcher_platform_interface flutter_svg leak_tracker leak_tracker_flutter_testing xml yaml csv html image pdf
    barcode qr ffi petitparser fixnum protobuf logging characters material_color_utilities dartz fpdart
""".split())
TEST_PACKAGE = re.compile(r"(?:^|_)tests?(?:_|$)|golden|^(?:matcher|checks|mockito|mocktail|alchemist|patrol)")
DATABASES = re.compile(r"(?:postgres|mysql|mariadb|mssql|redis|mongo|amqp|kafka|elastic)")


def names_address(text):
    """Whether a text holds the address of another machine; `*` stands for what an interpolation puts there."""
    text = LOCAL.sub("x.test", text)
    for host in SCHEME.findall(text):
        if host and not RESERVED.match(host):
            return True
    return bool(NUMBERS.search(text) or HOST_NAME.match(text) or HOST_PORT.match(text))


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
    while True:
        stop = edge.search(text, at)
        if not stop:
            return None, False
        parts[-1] += text[at:stop.start()]
        at, token = stop.end(), stop.group()
        if token == quote:
            return at, False
        if token[0] == "\\":
            parts[-1] += token[1]
            continue
        parts.append("")
        if token == "${":
            return at, True


def parse(text):
    """The Source of a file, or None when its text cannot be followed."""
    found = scan(text)
    if not found:
        return None
    code, strings = found
    imports, prefixes, directives, at = [], {}, set(), 0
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
            numbers = [int(number) for number in re.findall(r"\x00(\d+)\x00", body)]
            if not numbers or any(len(strings[number]) > 1 for number in numbers):
                return None
            directives.update(numbers)
            prefix = re.search(r"\bas\s+(\w+)", body)
            for number in numbers:
                imports.append(strings[number][0])
                prefixes[strings[number][0].partition("/")[0]] = prefix and prefix.group(1)
        at = hit.end()
    if LATE_DIRECTIVE.search(code, at):
        return None
    code = code[at:]
    texts, tails, doubts, roots, package_roots = set(), set(), set(), set(), set()
    resolved = set()
    for statement in code.split(";"):
        _, key, rest = statement.partition("\0%d\0" % strings.index(["rootUri"]) if ["rootUri"] in strings else ";")
        resolved.update(int(number) for number in RESOLVES.findall(rest))
    cut = {int(number) for number in CUT.findall(code)}
    keys = {int(key) for key in MAP_KEY.findall(code)}
    for number, parts in enumerate(strings):
        if number not in directives and not (number in keys and parts == ["build"]):
            texts.update(_names(parts, number in cut, doubts, package_roots if number in resolved else roots))
            tails.update(part.strip("/") for part in parts[1:] if part.strip("/. ") and PATH_TEXT.match(part))
    called = {strings[int(number)][0] for number in FOLDER_CALL.findall(code) if len(strings[int(number)]) == 1}
    hosts = [strings[int(number)][0] for number in HOST_ARGUMENT.findall(code)]
    entries = [(strings[int(key)][0].lower(), value) for key, value in ENTRY.findall(code)]
    hosts += [strings[int(value)][0] for key, value in entries if value and key.endswith("host")]
    variables = sorted({strings[int(number)][0] for number in VARIABLE.findall(code)})
    code = VARIABLE.sub("", code)
    code = PROGRAM.sub(lambda hit: "" if strings[int(hit.group(1))][0] in PLAIN else hit.group(), code)
    io = any(uri in ("dart:io", "package:file/local.dart") for uri in imports)
    anywhere = [kind for kind, pattern in ANYWHERE if pattern.search(code)]
    if "dart:mirrors" in imports:
        anywhere.append("uses reflection")
    if _calls(code, prefixes, "package:path", r"(?:\w+\s*\.\s*)?current\b"):
        anywhere.append("reads the current folder")
    in_tests = [kind for kind, pattern in IN_TESTS if pattern.search(code)]
    shapes = ["*".join(parts) for number, parts in enumerate(strings) if number not in directives]
    hits = [hit for shape in shapes for hit in LOCAL.finditer(shape)]
    connects = bool(CONNECTS.search(code) or _calls(code, prefixes, "package:http", HTTP_CALL))
    network = bool(hits or connects)
    fixed = any(hit.group(1) for hit in hits) or any(
        LOCAL.search(strings[int(number)][0]) for number in HOST_AND_PORT.findall(code)
    ) or any(key.endswith("port") and not value for key, value in entries)
    fixed = network and bool(fixed or PORT.search(code))
    if fixed:
        in_tests.append("names a server on a fixed port")
    alone = {number for number, parts in enumerate(strings) if parts in (["."], ["./"])}
    if io and alone - {int(number) for number in TEXT_CALL.findall(code)}:
        roots.add(".")
    roots.update(name or "." for name in called if re.fullmatch(r"(?:\./?)?|/[^/]+/?", name))
    if io and CLIMBS.search(re.sub(r"\bget parent\s*=>\s*\w+\.parent\b", "", code)):
        in_tests.append("walks up from a file or folder")
    if any(host and not RESERVED.match(host) and not LOCAL.fullmatch(host) for host in hosts):
        doubts.add("names a server")
    if connects and (fixed or "names a server" in doubts):
        anywhere.append("connects to a server it names")
    return Source(
        imports, sorted(texts), variables, anywhere, in_tests + sorted(doubts), io, bool(GOLDENS.search(code)),
        bool(CLOCK.search(code)), sorted(roots), sorted(package_roots), sorted(tails), network,
        bool(BINDS.search(code)),
    )


def _names(parts, cut, doubts, roots):
    """The paths one string may start; adds to `doubts` what it names that cannot be followed, to `roots` a folder
    that other names may start from."""
    shape = "*".join(parts)
    if names_address(shape):
        doubts.add("names a server")
    fixed = parts[0]
    whole = len(parts) == 1 and not cut
    folder = fixed if whole else fixed.rpartition("/")[0]
    if re.search(r"(?:^|/)\.\.(?:\*|\Z)", fixed + "*"[whole:]):
        folder = fixed
    if ".." in shape[len(fixed):].split("/"):
        doubts.add("walks up from a folder it does not name")
    if ".." in folder.split("/") and not folder.strip("/."):
        roots.add(folder)
    elif re.match(r"(?:\./)?\*.*[./]", fixed):
        roots.add(".")
    if fixed.startswith("file:///"):
        fixed, folder = fixed[7:], folder[7:]
    return {text for text in (folder, fixed) if text.strip("/. ") and PATH_TEXT.match(text)}


def _calls(code, prefixes, package, name):
    """Whether the code uses a member of an imported package, with the prefix of the import or without one."""
    if package not in prefixes:
        return False
    prefix = prefixes[package]
    return bool(re.search((r"\b%s\s*\.\s*" % prefix if prefix else r"(?<![.\w])") + name, code))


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
        self.locals, self.outside = self._packages()
        self.shipped = self._shipped()
        self.graph = {}
        self.named = {}
        self.labels = {}
        self.pictures = {}
        self.rooted = {}
        self.common = self._common()

    def _packages(self):
        config = json.loads(_text(self.config))
        base = os.path.dirname(self.config)
        cache = os.environ.get("PUB_CACHE") or os.path.join(os.path.expanduser("~"), ".pub-cache")
        stores = [cache] + [_path_of(config[key], base) for key in ("pubCache", "flutterRoot") if config.get(key)]
        stores = self.contents.pinned = tuple(os.path.realpath(store) + os.sep for store in stores)
        found, outside = {}, []
        for package in config["packages"]:
            root = os.path.realpath(_path_of(package["rootUri"], base))
            if (root + os.sep).startswith(stores):
                outside.append("%s %s" % (package["name"], os.path.basename(root)))
            else:
                found[package["name"]] = (root, os.path.join(root, unquote(package.get("packageUri", "lib/"))))
        return found, sorted(outside)

    def _shipped(self):
        """The local packages that the product uses; the others only help its tests."""
        left = [name for name, (root, _) in self.locals.items() if root == self.folder]
        found = set()
        while left:
            name = left.pop()
            spec = os.path.join(self.locals[name][0], "pubspec.yaml")
            if name not in found and os.path.isfile(spec):
                found.add(name)
                left += [other for other in _scalars(_section(_text(spec), "dependencies")) if other in self.locals]
        return found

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

    @staticmethod
    def _assets(name, root, spec):
        section = _section(spec, "flutter")
        if re.search(r":\s*[&*|>]|\\", section) or (not section and re.search(r"\b(?:assets|fonts)[\"']?\s*:", spec)):
            raise Unresolved("the assets of package %s cannot be read" % name)
        if re.search(r"\bgenerate\s*:\s*true\b", section):
            settings = os.path.join(root, "l10n.yaml")
            section += "\n" + (_text(settings) if os.path.isfile(settings) else "")
            section += "\n- lib/l10n/" if os.path.isdir(os.path.join(root, "lib/l10n")) else ""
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
            inside = path.startswith(self.top)
            self.labels[path] = (os.path.relpath(path, self.folder) if inside else path).replace(os.sep, "/")
        return self.labels[path]

    def closure(self, test):
        seen, left = {test}, [test]
        while left:
            for target in self.source(left.pop())[1]:
                if target and target not in seen:
                    seen.add(target)
                    left.append(target)
        return seen

    def _hosted(self, path):
        """The hosted packages a source imports."""
        packages = [uri.partition("/")[0] for uri in self.source(path)[0].imports if uri.startswith("package:")]
        return sorted({package[len("package:"):] for package in packages} - set(self.locals))

    def _helps_tests(self, path):
        """Whether a source is test code by itself: outside `lib`, in a package only tests use, or built on a test
        package."""
        if not any(path.startswith(self.locals[name][1]) for name in self.shipped):
            return True
        return self.source(path)[0].goldens or any(TEST_PACKAGE.search(name) for name in self._hosted(path))

    def _test_code(self, code):
        """The sources of these that are test code; one in `lib` makes those that import it test code too, because it
        can hand a test package on."""
        found = {path for path in code if self._helps_tests(path)}
        new = {path for path in found if any(path.startswith(lib) for _, lib in self.locals.values())}
        while new:
            new = {path for path in code - found if not new.isdisjoint(self.source(path)[1])}
            found |= new
        return found

    def _stops(self, path, in_test):
        source = self.source(path)[0]
        yield from source.anywhere
        for name in self._hosted(path):
            if DATABASES.search(name):
                yield "uses the database client %s" % name
            elif in_test and name not in KNOWN:
                yield "uses package:%s, which may read or reach anything" % name
        if in_test:
            yield from source.in_tests
            for name in source.variables:
                value = os.environ.get(name, "")
                if "/" in value or "\\" in value or names_address(value):
                    yield "reads %s, which names a path or a server" % name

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
        tests = self._test_code(code)
        sources = {path: self.source(path)[0] for path in code}
        reads = any(source.io or source.goldens for source in sources.values())
        for path in tests:
            if sources[path].network and not any(source.binds for source in sources.values()):
                raise Unresolved("%s names or connects to a server that no source starts" % self.label(path))
        found, variables = set(self.common) | code, set()
        for path in code:
            for reason in self._stops(path, path in tests):
                raise Unresolved("%s %s" % (self.label(path), reason))
            variables.update(sources[path].variables)
            found |= self._named(path, test, path in tests, reads)
        words = {text for path in tests for text in sources[path].texts}
        pinned = not words & set(self.locals) and words & {line.split(" ", 1)[0] for line in self.outside}
        kinds = ("roots",) if pinned else ("roots", "package_roots")
        names = {name for path in tests for kind in kinds for name in getattr(sources[path], kind)}
        roots = {os.path.normpath(os.path.join(self.folder, name)) for name in names}
        if roots:
            found.update(self._repository(root) for root in roots)
            for path in tests:
                found |= self._from_roots(path, frozenset(roots))
        if any(sources[path].goldens for path in tests):
            found |= self._pictures(os.path.dirname(test))
        return found, variables, any(source.clock for source in sources.values())

    def _pictures(self, folder):
        """The images below a test's folder, where a golden has its place however its name is put together. Those of a
        failed comparison are written there by the run itself."""
        if folder not in self.pictures:
            self.pictures[folder] = {
                os.path.join(at, name)
                for at, _, names in os.walk(folder)
                for name in names
                if name.endswith(".png") and "failures" not in at.split(os.sep)
            }
        return self.pictures[folder]

    def _repository(self, root):
        """What stands for every file of the repository, for a test that builds names from a folder above it."""
        if not os.path.exists(root):
            return root
        whole = self.top + "*"
        if not (root + os.sep).startswith(self.top):
            raise Unresolved("it names %s, a folder outside the repository" % self.label(root))
        if whole not in self.contents.hashes:
            listed = ["git", "-C", self.top, "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
            try:
                names = subprocess.run(listed, check=True, capture_output=True).stdout
            except (OSError, subprocess.CalledProcessError):
                raise Unresolved("it names %s, a folder that holds the package" % self.label(root)) from None
            names = {name for name in os.fsdecode(names).split("\0") if name and not RUN_FOLDERS & set(name.split("/"))}
            self.contents.gather(whole, self.top, sorted(names))
        return whole

    def _from_roots(self, path, roots):
        """The files a source names from those folders, for what git ignores."""
        key = (path, roots)
        if key not in self.rooted:
            source = self.source(path)[0]
            names = {os.path.join(root, text.lstrip("/")) for root in roots for text in source.texts + source.tails}
            self.rooted[key] = {os.path.normpath(name) for name in names if os.path.isfile(name)} - {self.config}
        return self.rooted[key]

    def _named(self, path, test, in_test, reads):
        """The existing files and folders that the strings of a source name."""
        bases = (self.folder, os.path.dirname(path), os.path.dirname(test)) if in_test else (self.folder,)
        key = (path, bases, reads)
        if key not in self.named:
            source = self.source(path)[0]
            guess = reads if in_test else source.io
            found = set()
            for text in source.texts:
                if "/" in text or "." in text or guess:
                    try:
                        found.update(self._follow(text, bases, in_test, guess))
                    except Unresolved as reason:
                        raise Unresolved("%s names %s, %s" % (self.label(path), text, reason)) from None
            self.named[key] = found
        return self.named[key]

    def _follow(self, text, bases, in_test, guess):
        parts = text.split("/")
        fixed = next((at for at, part in enumerate(parts) if re.search(r"[*?\[{]", part)), len(parts))
        text = "/".join(parts[:fixed])
        if not text.strip("/"):
            return
        if text.startswith("/"):
            if in_test and guess:
                yield from self._of_the_machine(text)
            return
        targets = {os.path.normpath(os.path.join(base, text)) for base in bases}
        there = [target for target in targets if os.path.exists(target)]
        for target in there:
            if (self.folder + os.sep).startswith(target + os.sep):
                if in_test and guess:
                    yield self._repository(target)
                continue
            if not in_test and "/" not in text and self.builds(target):
                continue
            yield self._settled(target)
            folder, name = os.path.split(target)
            if "/" in text and "." not in name:
                for other in os.listdir(folder):
                    if other.startswith(name + "."):
                        yield os.path.join(folder, other)
        if there or "/" not in text or not guess:
            return
        if text.startswith("../") and in_test:
            raise Unresolved("which does not exist")
        for target in targets:
            # the start of a name that is put together, or a file another change adds
            while not os.path.exists(os.path.dirname(target)):
                target = os.path.dirname(target)
            above = os.path.dirname(target)
            yield target if any((base + os.sep).startswith(above + os.sep) for base in bases) else self._settled(above)

    @staticmethod
    def _of_the_machine(text):
        target = os.path.normpath(text)
        folder = os.path.dirname(target)
        if folder == "/" or (target + "/").startswith(tempfile.gettempdir() + "/"):
            return
        if os.path.isdir(target):
            raise Unresolved("a folder of the machine")
        if os.path.exists(folder):
            yield target

    def _settled(self, target):
        """The target, unless tools write into it while tests run."""
        if target == self.config:
            return target
        if RUN_FOLDERS & set(self.label(target).split("/")) or self.builds(target):
            raise Unresolved("which runs change")
        return target

    def builds(self, path):
        return any((path + os.sep).startswith(os.path.join(root, "build") + os.sep) for root, _ in self.locals.values())
