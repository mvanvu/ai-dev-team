"""Lints over the added lines of a unified diff read from stdin: E2E-7 (`e2e-lint`) and BASE-6 (`comments`).

`e2e-lint` prints `path:line: text` per hit; `comments` prints `path:line: [tag] text` for every added comment.
"""
import re
import sys
from collections import namedtuple
from functools import lru_cache

from ..programs import say

# BASE-6: a comment that tells history. The guard's edit check uses this same pattern; keep one copy.
HISTORY_COMMENT = (
    r"(?i)\b(previously|used to|no longer|anymore|bug ?fix(es)?|hotfix|workaround for (the )?(old|previous)"
    r"|fixed (a |the |this )?(bug|issue|crash|regression)"
    r"|was (changed|renamed|moved|removed|replaced|broken|wrong)"
    r"|(changed|switched|migrated|renamed|moved) from"
    r"|now (uses|returns|calls|handles|checks|supports|reads|writes)"
    r"|(old|earlier|previous) (code|version|implementation|behaviou?r|logic)"
    r"|(fix |review |qc )?round \d+|quick pass|T\d{1,3})\b"
)

# Unlike the guard's comment-line check, this also takes an inline ` # ` comment.
COMMENT = r"^\s*(//|#(?![!\[{]|include\b|define\b|if|endif|else|pragma\b)|/\*|\*\s|--|<!--)|\s(//|#|--)\s"
PROSE = (
    ".md", ".mdx", ".txt", ".rst", ".json", ".lock", ".csv", ".svg", ".snap", ".golden", ".log", ".patch", ".diff",
)

SPEC = r"(^|/)(e2e|playwright|cypress|integration_test)(/|$)|[._-](spec|test|e2e|cy)\.[cm]?[jt]sx?$|_test\.dart$"
ACTION = r"\.(click|dblclick|check|uncheck|fill|tap|hover|selectOption|press)\s*\("
# The patterns up to `force` are the guard's E2E-7 edit check; keep the two in step. Between an action and its `force`
# no other action begins: each of many unclosed ones would be read to the end of the line.
BAD = (
    r"\bwaitForTimeout\s*\(|\bpage\.waitFor\s*\(\s*\d|\bcy\.wait\s*\(\s*\d"
    r"|\b(test|it|describe|context|suite)\.only\s*\(|(^|[^\w.])f(it|describe)\s*\(|\bsolo\s*:\s*true"
    rf"|{ACTION}(?:(?!{ACTION})[^)\n])*\bforce\s*:\s*true"
    r"|\bsleep\s*\(|Future\.delayed\s*\(|setTimeout\s*\(\s*\w+\s*,\s*\d|\.pump\s*\(\s*(const\s+)?Duration\("
    r"|xpath=|locator\(\s*[\x27\x22`]//|\.nth\s*\("
)

# No Go: its linters want a doc comment to open with the name it documents.
SOURCE_EXT = (
    ".rs", ".py", ".sh", ".bash", ".zsh", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".dart",
    ".kt", ".kts", ".java", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".php", ".rb", ".ps1", ".scala",
    ".lua",
)
HASH_EXT = (".py", ".sh", ".bash", ".zsh", ".rb", ".ps1")
SLASH_LINE = r"^\s*(///?(?!!)|/\*+|\*/|\*(\s|$))"
HASH_LINE = r"^\s*#(?![!\[])"
# Linters and type checkers read these, so they never count as prose.
DIRECTIVE = (
    r"(?i)eslint-|noqa|type:\s*ignore|@ts-|shellcheck\s|prettier-ignore|istanbul\s|nolint|rubocop:|pylint:|"
    r"biome-ignore|safety:|clippy::|isort:|mypy:|pyright:|nosonar|-\*-|"
    r"^\s*(?:///?|#|/?\*+)\s*(?:#?(?:end)?region\b|fmt:\s*(?:off|on)\b|"
    r"@(?:param|returns?|var|type|template|throws|deprecated|see|link|property|typedef)\b)"
)
DEFINES = (
    r"(?:^|\s)(?:fn|def|function|class|struct|enum|trait|interface|type|const|let|var|val|func|mod)\s+"
    r"([A-Za-z_$][\w$]*)"
)
# Only shell defines a function as `name()`; elsewhere that line is a call.
SHELL_DEFINES = r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*(?:[{(]|$)"
PREAMBLE = r"""^(?:import|use|from|package|require)\b|^<\?php|^\s*['"]use (?:strict|client|server)['"]"""
DELIMITER_ONLY = r"^\s*(?:(?:/\*+|\*+/|///?|\*|#)\s*)?$"
HEREDOC = r"""(?<!<)<<(?!<)-?\s*['"]?([A-Za-z_]\w*)['"]?"""
ARITHMETIC = r"\$\(\(.*?\)\)"
OPENER = r"^\s*(?:/\*+|///?|\*|#)\s*`?([A-Za-z_$][\w$-]*)`?\s*([:<(\[])?"
IDENTIFIER_LIKE = r"[-_0-9]|(?<=.)[A-Z]"

SHOWN = 160

# `line` is 0-based, as `lines_of` numbers them.
Restating = namedtuple("Restating", "line tag text")


# Symbols that count as letters: Ⓐ to ⓩ and three rows of A to Z in circles and squares.
LETTER_SYMBOLS = (
    ("\u24b6", "\u24e9"), ("\U0001f130", "\U0001f149"), ("\U0001f150", "\U0001f169"), ("\U0001f170", "\U0001f189"),
)


@lru_cache(maxsize=None)
def is_word(char):
    """Whether Unicode counts a character to a word. `\\w` leaves out marks (accents, Thai vowels) and takes `²`."""
    from unicodedata import category

    kind = category(char)
    return (
        kind[0] in "LM" or kind in ("Nd", "Nl", "Pc") or char in "\u200c\u200d"
        or any(first <= char <= last for first, last in LETTER_SYMBOLS)
    )


class WordTable(dict):
    """For `str.translate`: replaces the characters that `\\w` and `is_word` judge differently."""

    def __missing__(self, code):
        char = chr(code)
        word = is_word(char)
        if word == (char.isalnum() or char == "_"):
            self[code] = code
        else:
            # a rare letter of its own for each, so that two names stay different
            self[code] = 0x20000 + len(self) if word else ord("\u00a4")
        return self[code]


WORD_TABLE = WordTable()


def as_words(text):
    """The text for a pattern with `\\w` or `\\b`, every character at its place; only the original is ever shown."""
    return text if text.isascii() else text.translate(WORD_TABLE)


# Compiled on first use: the guard loads this module on every edit and needs a few of the patterns at most.
@lru_cache(maxsize=None)
def searcher(pattern):
    return re.compile(pattern).search


def comment_syntax(path, text):
    """The pattern of a line that is a comment in this file, or None when its comments are not checked."""
    lower = path.lower()
    name = re.split(r"[/\\]", lower)[-1]
    if lower.endswith(HASH_EXT) or ("." not in name and text.startswith("#!")):
        return HASH_LINE
    return SLASH_LINE if lower.endswith(SOURCE_EXT) else None


def lines_of(text):
    """Lines as git numbers them: split on `\\n` only."""
    return [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]


def is_shell(path, lines):
    lower = path.lower()
    return not lower.endswith(".py") and (
        lower.endswith((".sh", ".bash", ".zsh")) or (lines[0].startswith("#!") and "sh" in lines[0])
    )


def without_arithmetic(line):
    """Without `$((...))`. Nothing closes after the last `))`: each `$((` there would be read to the end of the line."""
    closed, end, tail = line.rpartition("))")
    return re.sub(ARITHMETIC, "", closed + end) + tail


def quoted_lines(path, lines, marker):
    """Whether each line is data: a shell heredoc body or a Python triple-quoted string, whose `#` is no comment."""
    python = path.lower().endswith(".py")
    shell = is_shell(path, lines)
    masked = []
    until, triple = None, False
    for line in lines:
        if until is not None:
            masked.append(True)
            if line.strip() == until:
                until = None
            continue
        masked.append(triple)
        if python and (line.count('"""') + line.count("'''")) % 2 and not marker(line):
            triple = not triple
            masked[-1] = True
        if shell and "<<" in line and not marker(line):
            opened = searcher(HEREDOC)(without_arithmetic(line))
            until = opened and opened.group(1)
    return masked


def restating(path, text, is_new):
    """The comment blocks that are too long or open with the name they document, where one of the lines is new.

    `text` is the file as the edit leaves it; `is_new` takes 0-based line numbers of `lines_of`.
    """
    syntax = comment_syntax(path, text)
    if syntax is None:
        return []
    marker, directive, preamble, delimiter = map(searcher, (syntax, DIRECTIVE, PREAMBLE, DELIMITER_ONLY))
    original, lines = lines_of(text), lines_of(as_words(text))
    defines = searcher(SHELL_DEFINES if is_shell(path, lines) else DEFINES)
    keyword = searcher(DEFINES)
    comment = [not data and bool(marker(line)) for data, line in zip(quoted_lines(path, lines, marker), lines)]
    out = []
    i, leading = 0, True
    while i < len(lines):
        if not comment[i]:
            line = lines[i]
            if leading and line.strip() and not (i == 0 and line.startswith("#!")) and not preamble(line):
                leading = False
            i += 1
            continue
        start = i
        while i < len(lines) and comment[i]:
            i += 1
        prose = [n for n in range(start, i) if not delimiter(lines[n]) and not directive(lines[n])]
        if not prose:
            continue
        after = lines[i] if i < len(lines) else ""
        header = leading and (
            not after.strip() or bool(preamble(after)) or not (defines(after) or keyword(after))
        )
        leading = False
        if header or not any(is_new(n) for n in range(start, i)):
            continue
        first = next((n for n in prose if is_new(n)), prose[0])
        shown = original[first].strip()[:SHOWN]
        if len(prose) > 3:
            out.append(Restating(first, "long-block", shown))
            continue
        below = map(lines.__getitem__, range(i, len(lines)))
        code = next((l for l in below if l.strip() and not l.lstrip().startswith(("#[", "@"))), None)
        opener = searcher(OPENER)(lines[prose[0]])
        if code is None or not opener:
            continue
        name = opener.group(1)
        defined = defines(code) or keyword(code)
        if defined and defined.group(1) == name and (opener.group(2) or searcher(IDENTIFIER_LIKE)(name)):
            out.append(Restating(first, "names-next-line", shown))
    return out


def added_lines(keep):
    """(path, 1-based line number, text) of each added line of the diff on stdin, in the files `keep` takes."""
    path, line = None, 0
    for raw in sys.stdin.buffer.read().decode("utf-8", "replace").splitlines():
        if raw.startswith("+++ "):
            name = raw[4:].strip()
            path = name[2:] if name.startswith(("a/", "b/")) else name
            if name == "/dev/null" or not keep(path):
                path = None
        elif raw.startswith("@@"):
            start = searcher(r"\+([0-9]+)")(raw)
            line = int(start.group(1)) if start else 0
        elif raw.startswith("+") and path is not None:
            yield path, line, raw[1:]
            line += 1


def e2e_lint():
    spec, bad, comment = map(searcher, (SPEC, BAD, r"^\s*(//|\*|/\*|#)"))

    def keep(path):
        return spec(path) and (".ai-dev-team/" not in path or "/qa-artifacts/" in path)

    for path, line, text in added_lines(keep):
        if bad(as_words(text)) and not comment(text):
            say(f"{path}:{line}: {text.strip()[:SHOWN]}")
    return 0


def read_or_empty(path):
    try:
        with open(path, encoding="utf-8", newline="") as file:
            return file.read()
    except (OSError, ValueError):
        return ""


def comments():
    """Reads each file from the working tree, relative to the current directory."""
    history, comment, directive = map(searcher, (HISTORY_COMMENT, COMMENT, DIRECTIVE))
    files = {}
    for path, line, text in added_lines(lambda p: not p.lower().endswith(PROSE) and not p.startswith(".ai-dev-team/")):
        files.setdefault(path, {})[line] = text
    for path, added in sorted(files.items()):
        current = read_or_empty(path)
        tags = {hit.line + 1: hit.tag for hit in restating(path, current, lambda n: n + 1 in added)}
        syntax = comment_syntax(path, current)
        for line, text in added.items():
            plain = as_words(text)
            mark = comment(plain)
            if not mark:
                continue
            if history(plain[mark.start():]):
                tags[line] = "history"
            elif line not in tags and syntax and searcher(syntax)(plain) and not directive(plain):
                tags[line] = "other"
        for line, tag in sorted(tags.items()):
            say(f"{path}:{line}: [{tag}] {added.get(line, '').strip()[:SHOWN]}")
    return 0
