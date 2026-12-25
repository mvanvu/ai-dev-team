"""What the guard's modules share: `Fail`, patterns compiled on first use, strict JSON, and paths, files and times
read the same way on every system.

Paths are written with `/` everywhere: on Windows the event's paths are turned first (`to_slashes`), so one set of
rules serves both, with `X:/` also counted as absolute. The `_in` forms take the style, for the tests.
"""

import json
import os
import posixpath
import re
import time
from os.path import exists, isdir, isfile
from posixpath import basename, dirname

__all__ = [
    "Fail", "ReadError", "Re", "Style", "STYLE", "Tm", "abspath", "abspath_in", "basename", "decode_ignore",
    "dirname", "dumps", "env", "env_path", "exists", "expand", "expanduser", "get", "getcwd",
    "getmtime", "getsize", "gettempdir", "isabs", "isabs_in", "isdir", "isfile", "iter_items", "join",
    "join_in", "listdir", "loads", "loads_bytes", "localtime", "makedirs", "normpath", "normpath_in",
    "now", "or_dict", "py_float", "py_int", "read_bytes", "read_tail", "read_text",
    "read_text_ignore", "relpath", "relpath_abs_in", "remove", "str_of_or_empty", "str_or", "to_slashes", "ts",
    "write_text",
]


class Fail(Exception):
    """Ends the hook call silently: whatever could not be read or decided lets the call through."""


class ReadError(Fail):
    """The file could not be read at all, as opposed to one that holds no UTF-8."""


class Re:
    """A pattern compiled on first use; `flags` holds the letters I, M and S. Every method is `re.Pattern`'s."""

    def __init__(self, pattern, flags=""):
        self.pattern = pattern
        self.flags = flags

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        flags = 0
        for letter in self.flags:
            flags |= getattr(re, letter)
        compiled = re.compile(self.pattern, flags)
        for method in ("search", "match", "fullmatch", "finditer", "findall", "sub", "split"):
            setattr(self, method, getattr(compiled, method))
        return getattr(compiled, name)


# JSON

def _parse_float(text):
    value = float(text)
    if value in (float("inf"), float("-inf")):
        raise ValueError(text)
    return value


def _parse_int(text):
    value = int(text)
    return value if -(2 ** 63) <= value < 2 ** 64 else _parse_float(text)


def _refuse(text):
    raise ValueError(text)


_DECODER = json.JSONDecoder(parse_float=_parse_float, parse_int=_parse_int, parse_constant=_refuse)


def loads(text):
    """Standard JSON only: NaN, a number too large and half a surrogate pair are a `Fail`, as is a syntax error."""
    try:
        value = _DECODER.decode(text)
        if "\\ud" in text or "\\uD" in text:
            json.dumps(value, ensure_ascii=False).encode("utf-8")
        return value
    except (ValueError, RecursionError):
        raise Fail from None


def loads_bytes(raw):
    """The value of one line of bytes, or `Fail` when it is no UTF-8 or does not parse."""
    try:
        return loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise Fail from None


def dumps(value):
    return json.dumps(value)


def get(value, key):
    """`value.get(key)`; a `Fail` when `value` is no dict."""
    if not isinstance(value, dict):
        raise Fail
    return value.get(key)


def or_dict(value):
    return value or {}


def str_or(value, default):
    """`value or default` where a string is needed: another truthy type is a `Fail`."""
    if not value:
        return default
    if not isinstance(value, str):
        raise Fail
    return value


def str_of_or_empty(value):
    return str(value) if value else ""


def iter_items(value):
    """The items of a list; none for a string, a dict or an empty value, a `Fail` for a number."""
    if not value or isinstance(value, (str, dict)):
        return []
    if not isinstance(value, list):
        raise Fail
    return value


def py_int(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        raise Fail from None


def py_float(value):
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        raise Fail from None


# paths

class Style:
    Posix = "posix"
    Windows = "windows"


STYLE = Style.Windows if os.name == "nt" else Style.Posix


def _drive_len(path, style):
    return 2 if style == Style.Windows and path[1:2] == ":" and path[0].isascii() and path[0].isalpha() else 0


def to_slashes(path, style=STYLE):
    if style == Style.Posix:
        return path
    path = path.replace("\\", "/")
    # a drive letter's case varies by source, and the guard compares paths as strings
    return path[0].upper() + path[1:] if _drive_len(path, style) else path


def env(name):
    """An environment variable, or None when it is unset or holds bytes that are no text."""
    value = os.environ.get(name)
    if value is not None and not value.isascii():
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return None
    return value


def env_path(name):
    value = env(name)
    return None if value is None else to_slashes(value)


def isabs_in(path, style):
    return path.startswith("/", _drive_len(path, style))


def isabs(path):
    return isabs_in(path, STYLE)


def getcwd():
    try:
        cwd = os.getcwd()
        cwd.encode("utf-8")
    except (OSError, UnicodeEncodeError):
        raise Fail from None
    return to_slashes(cwd)


def join_in(a, b, style):
    if isabs_in(b, style):
        return b
    return a + b if not a or a.endswith("/") else f"{a}/{b}"


def join(path, *parts):
    for part in parts:
        path = join_in(path, part, STYLE)
    return path


def normpath_in(path, style):
    at = _drive_len(path, style)
    if not at:
        return posixpath.normpath(path)
    root = "/" if path.startswith("/", at) else ""
    rest = posixpath.normpath(root + path[at:].lstrip("/"))
    return path[:at] + ("" if rest == "." else rest)


def normpath(path):
    return normpath_in(path, STYLE)


def abspath_in(path, cwd, style):
    return normpath_in(path if isabs_in(path, style) else join_in(cwd, path, style), style)


def abspath(path):
    return normpath(path) if isabs(path) else abspath_in(path, getcwd(), STYLE)


def relpath_abs_in(path_abs, start_abs, style):
    """`relpath` of two absolute paths; one on another drive is a `Fail`."""
    path_at, start_at = _drive_len(path_abs, style), _drive_len(start_abs, style)
    if path_abs[:path_at].upper() != start_abs[:start_at].upper():
        raise Fail
    path = [part for part in path_abs[path_at:].split("/") if part]
    start = [part for part in start_abs[start_at:].split("/") if part]
    common = 0
    for a, b in zip(start, path):
        if a != b:
            break
        common += 1
    return "/".join([".."] * (len(start) - common) + path[common:]) or "."


def relpath(path, start):
    if not path:
        raise Fail
    return relpath_abs_in(abspath(path), abspath(start), STYLE)


def expanduser(path):
    if STYLE == Style.Posix:
        return posixpath.expanduser(path)
    end = path.find("/") if "/" in path else len(path)
    if path[:end] != "~":
        return path
    home = env_path("HOME")
    if home is None:
        home = env_path("USERPROFILE")
    if home is None:
        return path
    return home.rstrip("/") + path[end:] or "/"


def expand(target):
    return posixpath.expandvars(expanduser(target))


_TEMPDIR = []


def gettempdir():
    """The folder of the guard's markers: the first of the usual ones a file can be made in, never the project."""
    if not _TEMPDIR:
        _TEMPDIR.append(_find_tempdir())
    if _TEMPDIR[0] is None:
        raise Fail
    return _TEMPDIR[0]


def _find_tempdir():
    dirs = [env_path(name) for name in ("TMPDIR", "TEMP", "TMP")] + ["/tmp", "/var/tmp", "/usr/tmp"]
    if STYLE == Style.Windows:
        dirs += [env_path("USERPROFILE"), env_path("SYSTEMROOT")]
    for folder in filter(None, dirs):
        try:
            folder = abspath(folder)
            probe = join(folder, f".ai-dev-team-probe-{os.getpid()}")
            with open(probe, "xb") as fh:
                fh.write(b"blat")
        except (Fail, OSError, ValueError):
            continue
        try:
            os.remove(probe)
        except OSError:
            pass
        return folder
    return None


# files

def _universal(text):
    return text.replace("\r\n", "\n").replace("\r", "\n") if "\r" in text else text


def read_bytes(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except (OSError, ValueError):
        raise ReadError from None


def read_text(path):
    """The text of a UTF-8 file with `\\n` line ends: `ReadError` when it cannot be read, `Fail` when it is no UTF-8."""
    try:
        return _universal(read_bytes(path).decode("utf-8"))
    except UnicodeDecodeError:
        raise Fail from None


def decode_ignore(raw):
    return _universal(raw.decode("utf-8", "ignore"))


def read_text_ignore(path):
    return decode_ignore(read_bytes(path))


def read_tail(path, n):
    """The last `n` bytes of a file."""
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, fh.seek(0, os.SEEK_END) - n))
            return fh.read()
    except (OSError, ValueError):
        raise ReadError from None


def write_text(path, text):
    try:
        raw = text.encode("utf-8")
        with open(path, "wb") as fh:
            fh.write(raw)
    except (OSError, ValueError):
        raise Fail from None


def makedirs(path):
    try:
        os.makedirs(path, exist_ok=True)
    except (OSError, ValueError):
        raise Fail from None


def remove(path):
    try:
        os.remove(path)
    except (OSError, ValueError):
        raise Fail from None


def getmtime(path):
    try:
        return os.stat(path).st_mtime
    except (OSError, ValueError):
        raise Fail from None


def getsize(path):
    try:
        return os.stat(path).st_size
    except (OSError, ValueError):
        raise Fail from None


def listdir(path):
    """The entries of `path`; a name that is not UTF-8 is left out, as no rule can spell it."""
    try:
        names = os.listdir(path)
    except (OSError, ValueError):
        raise Fail from None
    if all(name.isascii() for name in names):
        return names
    return [name for name in names if name.encode("utf-8", "ignore").decode("utf-8") == name]


# time

def now():
    return time.time()


class Tm:
    """The local time fields the guard reads; `wday` counts from Monday = 0."""

    __slots__ = ("year", "mon", "mday", "hour", "min", "wday")

    def __init__(self, t):
        self.year, self.mon, self.mday, self.hour, self.min, _, self.wday = t[:7]


def localtime(t):
    try:
        return Tm(time.localtime(t // 1))
    except (OverflowError, ValueError, OSError):
        raise Fail from None


_TIMESTAMP = Re(
    r"([0-9]{4})-(1[0-2]|0[1-9]|[1-9])-(3[01]|[12][0-9]|0[1-9]|[1-9]| [1-9])"
    r"T(2[0-3]|[01][0-9]|[0-9]):([0-5][0-9]|[0-9]):(6[01]|[0-5][0-9]|[0-9])",
    "I",
)


def ts(value):
    """Epoch seconds of `2026-01-31T12:00:00…` read as UTC (the first 19 characters), or None."""
    found = _TIMESTAMP.fullmatch(value[:19])
    if not found:
        return None
    from datetime import date

    year, month, day, hour, minute, second = map(int, found.groups())
    try:
        days = date(year, month, day).toordinal() - 719163
    except ValueError:
        return None
    return days * 86400 + hour * 3600 + minute * 60 + second
