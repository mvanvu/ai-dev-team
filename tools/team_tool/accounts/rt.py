"""What the account modules share: strict JSON read and written byte for byte the same everywhere, and the texts of
system errors.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

# Levels of objects and lists a file may nest; one with more counts as unreadable, so nothing read here fails to save.
DEEPEST = 127
# Seconds a rename waits on Windows for a target that another process has open.
BUSY = 1.0


def _parse_float(digits):
    value = float(digits)
    if value in (float("inf"), float("-inf")):
        raise ValueError
    return value


def _parse_int(digits):
    if digits == "-0":
        return -0.0
    value = int(digits)
    return value if -(2 ** 63) <= value < 2 ** 64 else _parse_float(digits)


def _refuse(_word):
    raise ValueError


_DECODER = json.JSONDecoder(parse_float=_parse_float, parse_int=_parse_int, parse_constant=_refuse)


def _items(value):
    if isinstance(value, dict):
        return value.values()
    return value if isinstance(value, list) else ()


def _too_deep(value):
    level = [value]
    for _ in range(DEEPEST):
        level = [item for held in level for item in _items(held)]
        if not level:
            return False
    return any(isinstance(item, (dict, list)) for item in level)


def parse(content):
    """The JSON value of the text; None when it is no standard JSON: NaN, a number out of range and half a surrogate
    pair are none.
    """
    try:
        value = _DECODER.decode(content)
        if "\\ud" in content or "\\uD" in content:
            # as pairs, so one under a key that a later key of the same name replaces is seen too
            json.dumps(json.loads(content, object_pairs_hook=list), ensure_ascii=False).encode("utf-8")
        return None if _too_deep(value) else value
    except (ValueError, RecursionError):
        return None


def load(path):
    """The JSON value of the file; None when it cannot be read or `parse` refuses it."""
    try:
        with open(path, "rb") as file:
            content = file.read().decode("utf-8")
    except (OSError, ValueError):
        return None
    return parse(content)


def load_obj(path):
    """The file's object, or an empty one when it is missing, unreadable or not an object."""
    value = load(path)
    return value if isinstance(value, dict) else {}


def dumps(value, indent, ascii_):
    text = json.dumps(value, indent=indent, ensure_ascii=ascii_)
    if "\\u007f" in text:
        # DEL is ASCII and stays as it is; an escaped backslash before `u007f` is no DEL
        text = re.sub(r"\\(?:u007f|.)", lambda m: "\x7f" if m[0] == "\\u007f" else m[0], text)
    return text


def same(a, b):
    """The same JSON value, whatever the order of the keys: to a plain `==`, true, 1 and 1.0 are one value."""
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(same(value, b[key]) for key, value in a.items())
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(map(same, a, b))
    return type(a) is type(b) and a == b


def obj(value):
    return value if isinstance(value, dict) else None


def text(value):
    """A string that is not empty, else None."""
    return value if isinstance(value, str) and value else None


def number(value):
    """A bool counts as 0 or 1."""
    return float(value) if isinstance(value, (int, float)) else None


def parse_float(digits):
    """`float(digits)`, None where that raises; digits of other scripts are none."""
    digits = digits.strip()
    try:
        return float(digits) if digits.isascii() else None
    except ValueError:
        return None


def float_or_zero(value):
    """`float(value or 0)`, None where that raises."""
    if not value:
        return 0.0
    return parse_float(value) if isinstance(value, str) else number(value)


def canonicalize(path):
    """The real path of what exists there, else None."""
    try:
        return str(Path(path).resolve(strict=True))
    except (OSError, RuntimeError):
        return None


def replace(source, target):
    """`os.replace` that also gets through on Windows, which refuses it for as long as someone has the target open."""
    end = time.monotonic() + BUSY
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= end:
                raise
        time.sleep(0.02)


def why(error):
    """The text of an OSError for the user: a system error without the path, any other one as it was raised."""
    number_ = getattr(error, "winerror", None)
    if number_ is not None:
        return f"{error.strerror}. (os error {number_})"
    if error.errno is not None:
        return f"{error.strerror} (os error {error.errno})"
    return str(error)


def warn(message):
    """A line on stderr; that nobody can read it must not end a change that is under way."""
    if sys.stderr is None:
        # print would take stdout, where the launcher reads the account
        return
    try:
        print(f"ai-dev-team: {message}", file=sys.stderr, flush=True)
    except (OSError, ValueError, AttributeError):
        pass
