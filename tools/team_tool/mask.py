"""Replaces tokens and other secret values in text by `<masked:KIND>` (BASE-21).

`tool.py mask` filters stdin to stdout; `tool.py guard mask` is the PostToolUse hook, which hands Claude Code the
tool's output with its strings masked and prints nothing when there is nothing to mask.
"""
import base64
import json
import re
import sys

# the last words of a name whose value is a secret; the guard reads variable names with it too
SECRET_NAME = r"(?:TOKEN|SECRET(?:[_-](?:ACCESS[_-])?KEY)?|PASSWORD|API[_-]?KEY|PRIVATE[_-]?KEY)"


def _starting(prefix):
    """The prefix where no word runs into it; the letter of an escape in quoted text (`\\nsk-…`) is no word."""
    return r"%s(?:(?<![\w-]%s)|(?<=\\[nrt]%s))" % (prefix, prefix, prefix)


# (kind, texts one of which every match holds, pattern)
SHAPES = (
    ("github", ("ghp_", "gho_", "ghu_", "ghs_", "ghr_"),
     r"gh[opusr]_(?:[A-Za-z0-9]{16,}|\d{1,20}_eyJ[\w.-]{16,})"),
    ("github", ("github_pat_",), r"github_pat_\w{16,}"),
    ("gitlab", ("glpat-", "glrt-"), r"gl(?:pat|rt)-[\w-]{16,}(?:\.[\w-]+)*"),
    ("anthropic", ("sk-ant-",), r"sk-ant-[\w-]{16,}"),
    # letters alone are a word, such as a class name
    ("openai", ("sk-",),
     _starting("sk-") + r"(?:(?:proj|svcacct|admin)-[\w-]{16,}|(?=[A-Za-z]{0,60}\d)[A-Za-z0-9]{20,})"),
    ("slack", ("xox", "xapp-"), r"(?:xox[a-z]|xapp-\d)-[A-Za-z0-9-]{10,}"),
    ("aws", ("AKIA", "ASIA"), r"A[KS]IA(?<![A-Z0-9]A[KS]IA)[A-Z0-9]{16}(?![A-Z0-9])"),
    # the exact length and both ends, as the letters also come up in encoded files
    ("google", ("AIza",), _starting("AIza") + r"[\w-]{35}(?![\w-])"),
    ("linear", ("lin_api_",), r"lin_api_[A-Za-z0-9]{16,}"),
    ("stripe", ("k_live_", "k_test_"), r"[sr]k_(?:live|test)_[A-Za-z0-9]{10,}"),
    ("npm", ("npm_",), r"npm_[A-Za-z0-9]{30,}"),
    ("huggingface", ("hf_",), _starting("hf_") + r"[A-Za-z0-9]{30,}"),
    ("pypi", ("pypi-",), r"pypi-[\w-]{50,}"),
    ("sendgrid", ("SG.",), _starting(r"SG\.") + r"[\w-]{16,}\.[\w-]{30,}"),
    ("jwt", ("eyJ",), _starting("eyJ") + r"[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,}"),
)
KINDS = sorted({kind for kind, _, _ in SHAPES} | {"private-key", "secret"})
_KEY_HEAD =r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
_KEY_TAIL = r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
_KEY_DATA = r"[A-Za-z0-9+/=]{40,}"
# lines an encrypted key has between its head and its data, the rest of the head's own line included
_KEY_INTRO = 5

_NAMED = (
    SECRET_NAME + r"(?P<sign>(?:\\?[\"'])?(?:=|:[ \t]?)|[ \t]+)"
    r"(?:(?P<quote>\\?[\"'])(?P<quoted>(?:(?!(?P=quote))(?:[^\n\\]|\\[\\\"]|\\(?![\\\"])))+)(?P=quote)"
    r"|(?P<bare>[^\s\0\"'`;&|<>()\\]+))")
# what stands before those last words of the name
_BEFORE = (
    r"(?:(?P<export>\b(?:export|(?:declare|typeset)[ \t]+-\w+)[ \t]+)|(?P<option>(?<![\w-])--)|(?<![\w$.-])-?)"
    r"(?P<name>[A-Za-z0-9_-]*)\Z")
# a variable, placeholder, path, digest or `docker build --secret` spec in the place of a value
_NO_LITERAL = (
    r"[$%{\[<`]|(?:[A-Z_]+|true|false|null|none|\d{1,7}|.{1,3})\Z|\.{1,2}/|~/|/[a-z.][\w.-]*(?:/|\Z)|"
    r"[\w./-]+\.(?:pem|key|crt|p8|p12|json|txt|env)\Z|sha\d+[:-]|(?:id|type|src|source|env)=|"
    r"(?i:your[\w-]*|string|text|value|token|secret|password|key|name|file|stdin|prompt)\Z")
_CODE = r"[${}\[\]\s]|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+\Z"
# plain words and numbers (`test-key-1`) or a code such as `E1234567`
_WORDS = r"(?:[A-Za-z]+|\d+)(?:[-_.](?:[A-Za-z]+|\d+))*|[A-Z]{1,3}\d+"

_CREDENTIAL = (
    r"(?:authorization(?:\\?[\"'])?\]?[ \t]?[:=][ \t]?(?:\\?[\"'])?(?:(?P<basic>basic)|bearer|token)[ \t]+"
    r"|(?<!\w)_auth(?:token)?[ \t]?=[ \t]?\"?"
    r"|(?P<aws>aws_(?:secret_access_key|session_token))(?:\\?[\"'])?[ \t]*[:=][ \t]*(?:\\?[\"'])?)"
    r"(?P<value>[\w.~+/=-]{8,})")
_CREDENTIAL_HINTS = ("authorization", "_auth", "aws_se")
_IN_URL = (
    r"://(?:[^\s/:@\"'<>]{0,100}:(?P<password>[^\s/:@\"'<>${}]{12,200})|(?P<user>[\w.~%+=-]{20,300}))@")

_COLOUR = r"\x1b\[[0-9;]*[mK]"
_DATA_URI = r"((?i:data:[\w/+.;=-]{0,100};base64,)[A-Za-z0-9+/=]+)"
_ENCODED = r"(?:data:[^,]{0,200},)?[A-Za-z0-9+/=\s]*"
_FILE_TYPE = r"image|audio|video|pdf|base64"

_NAME_HINTS = ("token", "secret", "password", "api", "private")
_HINT_BYTES = tuple(hint.encode() for hint in (*(hint for _, hints, _ in SHAPES for hint in hints), "://", "\\u001b["))
_LOWER_HINT_BYTES = tuple(hint.encode() for hint in _NAME_HINTS + _CREDENTIAL_HINTS)


def text(value):
    """`value` with each secret in it replaced; its other characters stay as they are, but for the colours of a text
    with a secret, which can cut a token in two."""
    if "\x1b[" in value:
        plain = re.sub(_COLOUR, "", value)
        found = _text(plain)
        return value if found == plain else found
    return _text(value)


def _text(value):
    if "base64," in value.lower():
        return "".join(part if i % 2 else _outside_files(part) for i, part in enumerate(re.split(_DATA_URI, value)))
    return _outside_files(value)


def _outside_files(value):
    for kind, hints, pattern in SHAPES:
        if any(hint in value for hint in hints):
            value = re.sub(pattern, "<masked:%s>" % kind, value)
    if "PRIVATE KEY" in value:
        value = _keys(value)
    if "://" in value and "@" in value:
        value = re.sub(_IN_URL, _in_url, value)
    lower = value.lower()
    if any(hint in lower for hint in _CREDENTIAL_HINTS):
        value = re.sub(_CREDENTIAL, _credential, value, flags=re.I)
    if any(hint in lower for hint in _NAME_HINTS):
        value = re.sub(_NAMED, _named, value, flags=re.I)
    return value


def _replaced(m, group, value=None):
    """The match with the group's text replaced, or only its first part `value`."""
    start = m.start(group)
    end = m.end(group) if value is None else start + len(value)
    return m.string[m.start():start] + "<masked:secret>" + m.string[end:m.end()]


def _random(value, least):
    """Whether a value nothing else vouches for looks like a secret: letters and digits that are no words."""
    return len(value) >= least and bool(re.search(r"\d", value) and re.search(r"[A-Za-z]", value)) and not (
        re.match(_NO_LITERAL, value) or re.fullmatch(_WORDS, value))


def _in_url(m):
    group = "password" if m["user"] is None else "user"
    return _replaced(m, group) if _random(m[group], 12) else m.group()


def _credential(m):
    value = m["value"]
    if _random(value, 40 if m["aws"] else 8) or (m["basic"] and _is_login(value)):
        return _replaced(m, "value")
    return m.group()


def _is_login(value):
    """Whether a Basic value holds `user:password`."""
    try:
        login = base64.b64decode(value + "=" * (-len(value) % 4), validate=True).decode("ascii")
    except ValueError:
        return False
    return ":" in login and login.isprintable()


def _named(m):
    """The value after a secret's name where it is an exported variable or a word of a command line; in source code it
    stays."""
    group = "bare" if m["quote"] is None else "quoted"
    value = m[group].rstrip(",") if group == "bare" else m[group]
    if not value or re.match(_NO_LITERAL, value):
        return m.group()
    before = re.search(_BEFORE, m.string[max(0, m.start() - 100):m.start()])
    if not before or (before["option"] and ":" in m["sign"]):
        return m.group()
    if m["sign"] != "=" or not (before["export"] or before["option"]):
        name = before["name"] + m.string[m.start():m.start("sign")]
        if not before["option"] and (not name.isupper() or m["sign"].isspace()):
            return m.group()
        if not _random(value, 8 if value == m["bare"] else 10) or re.search(_CODE, value):
            return m.group()
    return _replaced(m, group, value)


def _keys(value):
    """`value` with each private key replaced, also one that is cut off or whose lines carry a prefix."""
    out, at = [], 0
    data, tail = re.compile(_KEY_DATA), re.compile(_KEY_TAIL)
    for head in re.finditer(_KEY_HEAD, value):
        end = value.find("-----", head.end())
        closing = tail.match(value, end) if end >= 0 else None
        if closing:
            stop = closing.end() if data.search(value, head.end(), end) else None
        else:
            stop = _cut_off(value, head.end(), end if end >= 0 else len(value))
        if stop is not None:
            out += value[at:head.start()], "<masked:private-key>"
            at = stop
    return "".join(out) + value[at:]


def _cut_off(value, start, end):
    """Where the data of a key without its last line ends, or None when none follows its head."""
    data = re.compile(_KEY_DATA)
    stop, intro, at = None, 0, start
    while at < end:
        after = value.find("\n", at, end) + 1 or end
        line = value[at:after].rstrip()
        if data.search(line) or (stop is not None and re.fullmatch(r"\s*[A-Za-z0-9+/=]+", line)):
            stop = at + len(line)
        elif stop is not None or intro == _KEY_INTRO:
            break
        else:
            intro += 1
        at = after
    return stop


def masked(value):
    """A JSON value of the same shape with its strings masked; the very same object when nothing changed."""
    if isinstance(value, str):
        found = text(value)
        return value if found == value else found
    if isinstance(value, dict):
        new = {key: item if _is_file(value, key, item) else masked(item) for key, item in value.items()}
        return new if any(new[key] is not value[key] for key in value) else value
    if isinstance(value, list):
        new = [masked(item) for item in value]
        return new if any(a is not b for a, b in zip(new, value)) else value
    return value


def _is_file(holder, key, item):
    """Whether a field holds an encoded image, sound or document, which a replaced part would break."""
    if key == "data":
        found = any(re.search(_FILE_TYPE, str(holder.get(name))) for name in ("type", "mimeType", "media_type"))
    else:
        found = key in ("base64", "blob") or (key == "stdout" and holder.get("isImage") is True)
    return found and isinstance(item, str) and bool(re.fullmatch(_ENCODED, item))


def hook():
    """Answers one PostToolUse event; any error leaves the output as it is, with nothing printed."""
    try:
        raw = sys.stdin.buffer.read()
        if not any(hint in raw for hint in _HINT_BYTES):
            lower = raw.lower()
            if not any(hint in lower for hint in _LOWER_HINT_BYTES):
                return 0
        output = json.loads(raw).get("tool_response")
        new = masked(output)
        if new is not output:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": new}}))
    except Exception:
        pass
    return 0


def run(_args):
    """The filter: stdin to stdout. An error prints none of the input."""
    try:
        sys.stdout.write(text(sys.stdin.read()))
        sys.stdout.flush()
    except BrokenPipeError:
        pass
    return 0
