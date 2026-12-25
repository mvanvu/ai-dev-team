"""Tabs a Playwright script opens in the team Chrome's own profile without openTab (COST-5): `newPage()` on the first
context of a browser connected over CDP, directly or through a name. A name that held that context anywhere in the
script counts everywhere, so reusing it for a context of the script's own is reported too. What this reader does
not see is left to `rule-checks.sh raw-tabs`.
"""

from .rt import Re

# characters read: a script written in one call is far smaller
MAX_READ = 200_000

_SKIPPED_START = Re(r"//|/\*|['\"`]")
# the most units (a character, or a backslash and the one after it) a string literal is read for, and its body
_STRINGS = {
    "'": (2000, Re(r"[^'\\\n]*(?:\\.[^'\\\n]*)*", "S")),
    '"': (2000, Re(r"[^\"\\\n]*(?:\\.[^\"\\\n]*)*", "S")),
    "`": (9000, Re(r"[^`\\]*(?:\\.[^`\\]*)*", "S")),
}
_ESCAPE = Re(r"\\.", "S")
CONNECTS = Re(r"\bconnect\w*\s*\(")
LAUNCHES = Re(r"\blaunch\w*\s*\(")
LIGHTPANDA = Re(r"^.wss?://|lightpanda", "I")
HOLDS = Re(
    r"(?<![\w$.])([\w$][\w$.]{0,80})(?:\s*:\s*[\w$.]{1,80})?\s*(?:\?\?|\|\|)?=(?![=>])[^;\n=]{0,200}?"
    r"\bcontexts\(\)(?:(?:\?\.)?\[0\]|\??\.at\(0\))(?!\s*[?!]?\.)"
)
TAKES_FIRST = Re(r"\[\s*([\w$]{1,80})[^\]\[\n=]{0,80}\]\s*=[^;\n=]{0,200}?\bcontexts\(\)(?!\s*[.\[?])")
ALIAS = Re(r"(?<![\w$.])([\w$][\w$.]{0,80})\s*=\s*([\w$][\w$.]{0,80})\s*(?=[;,\n]|$)")
ON_NAME = Re(r"(?<![\w$.])([\w$][\w$.]{0,80}?)[?!]?\.newPage\s*\(")
DIRECT = Re(
    r"(?:[\w$]{1,80}\.)?\bcontexts\(\)(?:(?:\?\.)?\[0\]|\??\.at\(0\))\s*"
    r"(?:(?:\|\||\?\?)[^;\n=]{0,200})?\)?[?!]?\.newPage\s*\("
)


class _Literal:
    """The string literals opened by one quote. A literal too long to be read is tried again from each escaped quote
    in it; `_left` keeps the units still to come, so the text is counted once."""

    def __init__(self, text, quote):
        self._text = text
        self._quote = quote
        self._most, self._body = _STRINGS[quote]
        self._at = self._stop = self._left = 0

    def _units(self, start, end):
        return end - start - len(_ESCAPE.findall(self._text, start, end))

    def end(self, start):
        """Where the literal opened at `start` ends, or None."""
        start += 1
        if start > self._stop:
            self._stop = self._body.match(self._text, start).end()
            self._left = self._units(start, self._stop)
        else:
            self._left -= self._units(self._at, start)
        self._at = start
        closed = self._text.startswith(self._quote, self._stop)
        return self._stop + 1 if closed and self._left <= self._most else None


def _without_text(script):
    """`script` with its comments as a blank and its string literals empty; one that names a lightpanda browser or a
    web socket (lightpanda's address) becomes that word."""
    out = []
    last = at = 0
    literals = {quote: _Literal(script, quote) for quote in _STRINGS}
    while True:
        m = _SKIPPED_START.search(script, at)
        if not m:
            return "".join(out) + script[last:]
        start, opens = m.start(), m.group()
        if opens == "//":
            end, kept = script.find("\n", start), " "
            if end < 0:
                end = len(script)
        elif opens == "/*":
            end, kept = script.find("*/", start + 2) + 2, " "
            if end < 2:
                end = len(script) - script.endswith("\n")
        else:
            end = literals[opens].end(start)
            if end is None:
                at = start + 1
                continue
            kept = "lightpanda" if LIGHTPANDA.search(script[start:end]) else "''"
        out += script[last:start], kept
        last = at = end


def raw_tabs(script):
    """The `newPage()` calls that open a tab in the profile of a connected browser."""
    if "newPage" not in script or "contexts" not in script:
        return []
    code = _without_text(script[:MAX_READ])
    # a helper's connect() counts, but beside a launch() it is as likely a database's
    connects = "connectOverCDP" in code or (CONNECTS.search(code) and not LAUNCHES.search(code))
    if not connects or "lightpanda" in code.lower():
        return []
    code = _joined(code)
    names = set()
    for m in [*HOLDS.finditer(code), *TAKES_FIRST.finditer(code)]:
        # the context goes into the options of one of the script's own
        options = m.group().rpartition("newContext(")
        if options[1] and options[2].count("(") + 1 > options[2].count(")"):
            continue
        names.add(m.group(1))
    for m in ALIAS.finditer(code):
        if m.group(2) in names:
            names.add(m.group(1))
    found = [m.group() + ")" for m in DIRECT.finditer(code)]
    return found + [m.group() + ")" for m in ON_NAME.finditer(code) if m.group(1) in names]


def _joined(code):
    """One statement per line and single spaces, so no pattern above meets a long run of blanks."""
    out = []
    end = ""
    for line in code.split("\n"):
        line = " ".join(line.split())
        if not line:
            continue
        if line[0] not in ".?:|&" and end not in ("=", "("):
            out.append("\n")
        out.append(line)
        end = line[-1]
    return "".join(out)
