"""Reading shell commands: the text a command only stores or searches (dropped before the shared-tree patterns),
the files it writes or removes, and the inline scripts that write files.

A pattern whose failed starts could each read on to the end of a long command is a small scanner here instead.
"""

import re
from bisect import bisect_left
from collections import Counter

from . import shlex_
from .rt import Fail, Re, basename

COMMAND_SPLIT = Re(r"[;&|(`\n]")
ASSIGN_WORD = Re(r"\w+=")
SPACES = Re(r"\s*")
SPACE = Re(r"\s")
# newlines are left out of the blanks after a separator: each is a separator of its own
RUNS_TEXT = Re(
    r"\|\s*(?:sudo\s+)?(?:[^\s|]*/)?(?:(?:ba|z|da|k)?sh|python3?|perl|node|ruby|xargs|ssh|eval|source)\b"
    r"|(?:^|[;&|(\n])[^\S\n]*(?:eval|source|\.)\s"
)
PY_RUNS = Re(r"\b(subprocess|Popen|pty|pexpect|commands)\b|\bos\.(system|popen|exec|spawn|posix_spawn|fork)")
# a heredoc body handed to a program that is not a shell is no shell code (an interpreter's own writes are not read)
SHELL_WORD = Re(r"(?:^|[\s/|;&(])(?:ba|z|da|k)?sh\b|\beval\b|\bsource\b")
LINE_CONT = Re(r"\\\r?\n")
DESCRIPTOR = Re(r"\d+-?|-")
REMOTE = Re(r"://|^[\w.-]+@|^[\w.-]+:")
HAS_SPACE = SPACE
ENV_ASSIGN = Re(r"[A-Za-z_]\w*=\S*")

DATA_SINKS = ("cat", "tee")
DATA_COMMANDS = ("cat", "tee", "grep", "egrep", "fgrep", "rg", "echo", "printf")
COPY_PROGRAMS = ("cp", "mv", "ln", "install", "rsync")
REMOVE_PROGRAMS = ("rm", "rmdir", "unlink", "shred")
RUNNERS = ("rm", "rmdir", "unlink", "shred", "mv", "sh", "bash")
CODE_SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "eval", "su", "watch")
SHELL_LEAD = ("do", "then", "else", "elif", "if", "while", "until", "!", "{", "time", "nohup")
FIND_RUNS = ("-exec", "-execdir", "-ok", "-okdir")
PUNCT = frozenset(";&|()<>")

# programs that run the next word as the command, with their options that take a value
WRAPPER_OPTIONS = {
    "env": ("-u", "-C", "--unset", "--chdir"),
    "command": (),
    "busybox": (),
    "setsid": (),
    "exec": ("-a",),
    "sudo": ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "--user", "--group"),
    "doas": ("-u", "-C"),
    "nice": ("-n", "--adjustment"),
    "timeout": ("-s", "-k", "--signal", "--kill-after"),
    "ionice": ("-c", "-n", "-p"),
    "stdbuf": ("-i", "-o", "-e"),
}

# programs whose options name the file or folder they write: (short letters, long options) taking a value
OUTPUT_OPTIONS = {
    "curl": ("o", ("--output", "--output-dir")),
    "wget": ("OPoa", ("--output-document", "--directory-prefix", "--output-file", "--append-output")),
    "tar": ("C", ("--directory",)),
    "bsdtar": ("C", ("--directory",)),
    "unzip": ("d", ()),
}


# heredocs

class Heredoc:
    """One match of `Heredocs`, read like a `re.Match`."""

    def __init__(self, text, spans):
        self._text = text
        self._spans = spans

    def group(self, i=0):
        start, end = self._spans[i]
        return self._text[start:end]

    __getitem__ = group

    def start(self, i=0):
        return self._spans[i][0]

    def end(self, i=0):
        return self._spans[i][1]


class Heredocs:
    """Finds the heredocs whose last line stands in the text. `groups` names what `group(1)`, `group(2)`… give: the
    opener (`<<'EOF'`), quote, word, rest of the first line, body and last line; with `dashes` a word may hold `-`."""

    def __init__(self, opener, groups, dashes=False):
        self._opener = Re(opener)
        self._dashes = dashes
        self._groups = groups

    def search(self, text):
        return next(self.finditer(text), None)

    def sub(self, repl, text):
        out, last = [], 0
        for m in self.finditer(text):
            out += text[last:m.start()], repl(m) if callable(repl) else repl
            last = m.end()
        return "".join(out) + text[last:]

    def finditer(self, text):
        at, line_end, lines = 0, -1, None
        while True:
            m = self._opener.search(text, at)
            if not m:
                return
            if m.end() > line_end:
                line_end = text.find("\n", m.end())
                if line_end < 0:
                    return
            if lines is None:
                lines = _Lines(text)
            for start, end in self._words(text, m, lines.lengths):
                last = lines.find(text[start:end], line_end + 1)
                if last:
                    parts = {
                        "opener": (m.start(), end + len(m.group("quote"))),
                        "quote": m.span("quote"),
                        "word": (start, end),
                        "rest": (end + len(m.group("quote")), line_end),
                        "body": (line_end + 1, last[0]),
                        "last": last,
                    }
                    yield Heredoc(text, [(m.start(), last[1])] + [parts[name] for name in self._groups])
                    at = last[1]
                    break
            else:
                at = m.start() + 1

    def _words(self, text, m, lengths):
        """The words that may end the heredoc, best first: an unquoted one is also tried shortened, as a pattern
        that backtracks would, and with the `-` of `<<-` where the word may hold one."""
        start, end = m.span("word")
        if m.group("quote"):
            yield start, end
        else:
            for length in lengths:
                if length <= end - start:
                    yield start, start + length
        dashed = m.start() + 2
        if self._dashes and text.startswith("-", dashed) and start > dashed:
            end = re.compile(r"[\w-]+").match(text, dashed).end()
            for length in lengths:
                if length <= end - dashed:
                    yield dashed, dashed + length


class _Lines:
    """Where each line of a text stands, by what it holds between blanks."""

    def __init__(self, text):
        self._starts = {}
        self._size = {}
        at = 0
        for line in text.split("\n"):
            word = line.strip(" \t")
            if word:
                self._starts.setdefault(word, []).append(at)
                self._size[at] = len(line)
            at += len(line) + 1
        self.lengths = sorted({len(word) for word in self._starts}, reverse=True)

    def find(self, word, at):
        """The span of the first line from `at` on that holds only `word`, or None."""
        starts = self._starts.get(word, ())
        i = bisect_left(starts, at)
        return (starts[i], starts[i] + self._size[starts[i]]) if i < len(starts) else None


DATA_HEREDOC = Heredocs(
    r"<<-?[ \t]*(?P<quote>['\"])(?P<word>\w+)(?P=quote)", ("quote", "word", "rest", "body")
)
PLAIN_HEREDOC = Heredocs(r"(?<!<)<<-?[ \t]*(?P<quote>)(?P<word>\w+)", ("word", "rest", "body"))
ANY_HEREDOC = Heredocs(
    r"(?<!<)<<-?[ \t]*(?P<quote>['\"]?)(?P<word>[\w-]+)(?P=quote)", (), dashes=True
)
SUBST_HEREDOC = Heredocs(
    r"(?<!<)<<-?[ \t]*(?P<quote>['\"]?)(?P<word>\w+)(?P=quote)", ("opener", "quote", "word", "rest", "body", "last")
)


def _line_head(text, at):
    return text[text.rfind("\n", 0, at) + 1:at]


# words and quotes

def _is_punct(tok):
    return bool(tok) and PUNCT.issuperset(tok)


class _CommandWord:
    """The first word of the last simple command in the text fed so far, past `VAR=value` prefixes."""

    def __init__(self):
        self._word = None
        self._part = ""

    def feed(self, text):
        parts = COMMAND_SPLIT.split(text)
        if len(parts) > 1:
            self._word, self._part = None, ""
            text = parts[-1]
        while self._word is None:
            if not self._part:
                text = text.lstrip()
            blank = SPACE.search(text)
            if not blank:
                self._part += text
                return
            word = self._part + text[:blank.start()]
            self._part, text = "", text[blank.end():]
            if not ASSIGN_WORD.match(word):
                self._word = basename(word)

    def get(self):
        if self._word is not None:
            return self._word
        return "" if "=" in self._part and ASSIGN_WORD.match(self._part) else basename(self._part)


def command_word(text):
    """First word of the last simple command in `text`, skipping `VAR=value` prefixes."""
    word = _CommandWord()
    word.feed(text)
    return word.get()


_IN_SUBST = Re(r"[\\'\"()]")
_IN_QUOTES = Re(r"[\\\"`]|\$\(")
_QUOTE = None


class _Ends(dict):
    """Where each construct that closes ends, by where it opens, for a text and the parts of it read by themselves:
    `at` is where such a part starts. A nested one is found once, not again for each construct around it."""

    def __init__(self):
        self.at = 0

    def within(self, at, size):
        """The known end of what opens at `at` of a part of `size` characters. One past the part gives None: read by
        itself, the part leaves that construct open."""
        end = self.get(self.at + at)
        return end - self.at if end is not None and end - self.at < size else None


def _closing(text, at, quoted, ends=None):
    """Index of the `"` closing the double quote at `at` (-1 if none), or of the `)` closing the `$(` there (the last
    character if none); each may hold the other. An unclosed `"` inside a `$(` sends the scan back to the start of
    the text, which can loop for ever: past a budget that is a `Fail`."""
    ends = _Ends() if ends is None else ends
    base = ends.at
    n = len(text)
    known = ends.within(at, n)
    if known is not None:
        return known
    # one entry per open construct: the depth of the brackets of a `$(`, or _QUOTE; `starts` holds where it opened
    stack = [_QUOTE if quoted else 0]
    starts = [at]
    went_back = False
    j = at + 1
    budget = 2_000_000
    while True:
        budget -= 1
        if budget < 0:
            raise Fail
        in_quotes = stack[-1] is _QUOTE
        m = (_IN_QUOTES if in_quotes else _IN_SUBST).search(text, j)
        if m:
            j = m.start()
            ch = text[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "'" or ch == "`":
                j = text.find(ch, j + 1) + 1 or n
                continue
            if ch == "$" or (ch == '"' and not in_quotes):
                known = ends.within(j, n)
                if known is not None:
                    j = known + 1
                    continue
                stack.append(0 if in_quotes else _QUOTE)
                starts.append(j)
                j += 1
                continue
            if ch != '"':
                stack[-1] += 1 if ch == "(" else -1
                if stack[-1]:
                    j += 1
                    continue
            end = j
            if not went_back:
                ends[base + starts[-1]] = base + end
        else:
            end = -1 if in_quotes else n - 1
        stack.pop()
        starts.pop()
        if not stack:
            return end
        if end < 0:
            went_back = True
            budget -= 10_000
        j = end + 1


class _Forward:
    """Notes where a scan jumps back (see `_closing`): the same jump twice never ends."""

    def __init__(self):
        self._seen = set()

    def check(self, state, start, end):
        if end < start:
            if state in self._seen:
                raise Fail
            self._seen.add(state)


def _nested(work):
    """The result of a generator that yields another one where it needs that one's result, at any depth."""
    waiting, value = [work], None
    while waiting:
        try:
            waiting.append(waiting[-1].send(value))
            value = None
        except StopIteration as done:
            waiting.pop()
            value = done.value
    return value


_SUBST_START = Re(r"[\\`]|\$\(")


def substitutions(text, strip):
    """Only the `$(...)` and backtick parts of double-quoted text: the shell runs them, the rest is plain data."""
    return _nested(_substitutions(text, strip, _Ends(), 0))


def _substitutions(text, strip, ends, base):
    kept = []
    forward = _Forward()
    j = 0
    while True:
        m = _SUBST_START.search(text, j)
        if not m:
            return " ".join(kept)
        j = m.start()
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "`":
            end = text.find("`", j + 1)
            if end < 0:
                end = len(text) - 1
            kept.append(text[j:end + 1])
        else:
            ends.at = base
            end = _closing(text, j, False, ends)
            forward.check(j, j, end)
            kept.append((yield _quoted_args(text[j:end + 1], strip, ends, base + j)))
        j = end + 1


_QUOTING = Re(r"[\\\"']")


def quoted_args(command, strip):
    """`command` with quoted arguments of DATA_COMMANDS emptied (all of them when strip is None).

    A double-quoted argument keeps its `$(...)` and backtick substitutions, which the shell runs.
    """
    return _nested(_quoted_args(command, strip, _Ends(), 0))


def _quoted_args(command, strip, ends, base):
    out = []
    word = _CommandWord()
    forward = _Forward()
    i = 0
    while True:
        m = _QUOTING.search(command, i)
        plain = command[i:m.start()] if m else command[i:]
        out.append(plain)
        if not m:
            return "".join(out)
        word.feed(plain)
        i, ch = m.start(), m.group()
        if ch == "\\":
            out.append(command[i:i + 2])
            word.feed("xx")
            i += 2
            continue
        ends.at = base
        end = _closing(command, i, True, ends) if ch == '"' else command.find("'", i + 1)
        if end < 0:
            out.append(command[i:])
            return "".join(out)
        forward.check(i, i, end)
        if strip is None or word.get() in DATA_COMMANDS:
            kept = (yield _substitutions(command[i + 1:end], strip, ends, base + i + 1)) if ch == '"' else ""
            out += ch, kept, ch
        else:
            out.append(command[i:end + 1])
        word.feed(ch + ch)
        i = end + 1


_ESCAPED_QUOTE = "\\'"
_ANSI_QUOTED = Re(
    r"\\.|(?<![^\s;&|()])#(?P<note>[^\n]*)|\"[^\"\\]*(?:\\.[^\"\\]*)*\"|'[^']*'"
    r"|\$'(?P<body>[^'\\]*(?:\\.[^'\\]*)*)'", "S")
_ESCAPE = Re(r"\\.", "S")


def plain_quotes(text, drop_comments=False):
    """`text` with each `$'it\\'s'` written as `'it'\\''s'`, so that every quote pairs the way the scanners here read
    it; its other escapes stay as they are. `drop_comments` drops those that hold a `$(…)` or backtick part."""
    drop_comments = drop_comments and "#" in text and bool(_SUBST_START.search(text))
    if not drop_comments and (_ESCAPED_QUOTE not in text or "$'" not in text):
        return text

    def rewritten(m):
        if drop_comments and m["note"] and _SUBST_START.search(m["note"]):
            return "#"
        if m["body"] is None:
            return m.group()
        return "'%s'" % _ESCAPE.sub(lambda e: "'\\''" if e.group() == _ESCAPED_QUOTE else e.group(), m["body"])

    return _ANSI_QUOTED.sub(rewritten, text)


_PY_QUOTE = Re(r"['\"]")
_PY_BODY = {
    "'": Re(r"[^'\\\n]*(?:\\.[^'\\\n]*)*", "S"),
    '"': Re(r"[^\"\\\n]*(?:\\.[^\"\\\n]*)*", "S"),
}


def _empty_py_strings(text):
    """`text` with each string literal of its python code emptied."""
    out = []
    last = at = 0
    # up to here a literal opened by that quote does not close on its line
    open_to = {"'": 0, '"': 0}
    while True:
        m = _PY_QUOTE.search(text, at)
        if not m:
            return "".join(out) + text[last:]
        start, quote = m.start(), m.group()
        end = text.find(quote * 3, start + 3) + 3 if text.startswith(quote * 3, start) else 2
        if end < 3:
            if start < open_to[quote]:
                at = start + 1
                continue
            stop = _PY_BODY[quote].match(text, start + 1).end()
            if not text.startswith(quote, stop):
                open_to[quote] = stop
                at = start + 1
                continue
            end = stop + 1
        out += text[last:start], "''"
        last = at = end


def strip_data(command):
    """Drop text a command only stores or searches and never runs, so the shared-tree patterns do not match words
    inside it: the body of a heredoc fed to `cat` / `tee` (an unquoted one keeps its `$(...)` / backtick parts),
    the string literals of a `python3 -` heredoc that starts no process, quoted arguments of cat, tee, grep, rg,
    echo and printf (single- or double-quoted; a double-quoted one keeps its `$(...)` / backtick parts), the names
    after `command -v` / `which` / `type` / `whereis` and the words of a `for` list. Nothing is dropped when that
    text is piped into a shell or interpreter, or eval'd.
    """

    def quoted(m):
        head = _line_head(command, m.start())
        word = command_word(head)
        mark, rest = m.group(2), m.group(3)
        if RUNS_TEXT.search(head + rest):
            return m.group()
        body = _empty_py_strings(m.group(4))
        if word in ("python", "python3") and not PY_RUNS.search(body):
            return f"<<'{mark}'{rest}\n{body}{mark}"
        return f"<<'{mark}'{rest}\n{mark}" if word in DATA_SINKS else m.group()

    def plain(m):
        head = _line_head(command, m.start())
        mark, rest = m.group(1), m.group(2)
        if command_word(head) not in DATA_SINKS or RUNS_TEXT.search(head + rest):
            return m.group()
        return f"<<{mark}{rest}\n{substitutions(m.group(3), True)}\n{mark}"

    command = DATA_HEREDOC.sub(quoted, command)
    command = plain_quotes(PLAIN_HEREDOC.sub(plain, command))
    if RUNS_TEXT.search(quoted_args(command, None)):
        return command
    return _strip_lists(quoted_args(command, True))


_LIST_START = Re(r"[;&|(\n]")
_LOOKUP = (
    Re(r"(?:(?:if|elif|while|until|do|then|else|!)\s+)*"),
    Re(r"(?:command\s+-[vV]|which|type|whereis)\b"),
    # the `&` of `2>&1` or `&>` ends no command
    Re(r"[^;&|\n)`<>]*(?:(?:[<>]&?|&>)[^;&|\n)`<>]*)*"),
)
_FOR_LIST = (Re(""), Re(r"for\s+\w+\s+in\b"), Re(r"[^;\n]*"))


def _empty_list(text, lead, key, rest):
    """`text` with what follows each `key` at the start of a simple command (past `lead`) emptied."""
    out = []
    last = done = 0
    for start in [-1] + [m.start() for m in _LIST_START.finditer(text)]:
        if -1 < start < done:
            continue
        # a newline among these blanks or words starts nothing this start does not
        done = lead.match(text, SPACES.match(text, start + 1).end()).end()
        found = key.match(text, done)
        if found:
            done = rest.match(text, found.end()).end()
            out += text[last:found.end()], " ", substitutions(text[found.end():done], True)
            last = done
    return "".join(out) + text[last:]


def _strip_lists(command):
    """Empty the names of a lookup and the words of a `for` list outside heredoc bodies; substitutions stay."""

    def lists(text):
        return _empty_list(_empty_list(text, *_LOOKUP), *_FOR_LIST)

    out, last = [], 0
    for m in ANY_HEREDOC.finditer(command):
        out += lists(command[last:m.start()]), m.group()
        last = m.end()
    return "".join(out) + lists(command[last:])


def _drop_note_heredocs(command):
    """Drop the body of a heredoc that only `cat` / `tee` store (a note appended to a file). A body the line runs
    (piped into a shell or interpreter) or an unquoted one holding a substitution stays and is checked."""

    def drop(m):
        head = _line_head(command, m.start())
        if command_word(head) not in DATA_SINKS or RUNS_TEXT.search(head + m.group(4)):
            return m.group()
        kept = "" if m.group(2) else substitutions(m.group(5), True)
        return m.group(1) + m.group(4) + "\n" + (kept + "\n" if kept else "") + m.group(6)

    return SUBST_HEREDOC.sub(drop, command)


def code_heredocs(command):
    """`command` with the body of a heredoc fed to a program that is not a shell dropped: a quoted body whole, an
    unquoted one down to its `$(…)` / backtick parts, which the shell still runs (python writes stay judged by
    py_write_denied)."""

    def quoted(m):
        mark, rest = m.group(2), m.group(3)
        if SHELL_WORD.search(_line_head(command, m.start()) + rest):
            return m.group()
        return f"<<'{mark}'{rest}\n{mark}"

    def plain(m):
        mark, rest = m.group(1), m.group(2)
        if SHELL_WORD.search(_line_head(command, m.start()) + rest):
            return m.group()
        return f"<<{mark}{rest}\n{substitutions(m.group(3), True)}\n{mark}"

    command = DATA_HEREDOC.sub(quoted, command)
    return PLAIN_HEREDOC.sub(plain, command)


_SPLIT_AT = Re(r"[\\\"'`]|\$\(")


def split_substitutions(text):
    """`text` with each `$(...)` and backtick part replaced by __SUBST__, plus the bodies (the shell runs them).
    Single-quoted text holds no substitution; inside double quotes a `'` is a plain character."""
    bodies = []
    out = []
    forward = _Forward()
    in_dq = False
    last = j = 0
    while True:
        m = _SPLIT_AT.search(text, j)
        if not m:
            return "".join(out) + text[last:], bodies
        j, ch = m.start(), m.group()
        if ch == "\\":
            j += 2
        elif ch == '"':
            in_dq = not in_dq
            j += 1
        elif ch == "'":
            j = text.find("'", j + 1) + 1 or len(text) if not in_dq else j + 1
        else:
            if ch == "`":
                end = text.find("`", j + 1)
                if end < 0:
                    end = len(text) - 1
            else:
                end = _closing(text, j, False)
                forward.check((j, in_dq), j, end)
            bodies.append(text[j + len(ch):end])
            out += text[last:j], " __SUBST__ "
            last = j = end + 1


_LINE_OR_QUOTE = Re(r"['\"\n]")


def _newlines_as_separators(text):
    """`text` with each newline outside quotes turned into `;`, or unchanged when its quotes do not close."""
    out = []
    last = 0
    quote = None
    for m in _LINE_OR_QUOTE.finditer(text):
        i, ch = m.start(), m.group()
        escaped = i > 0 and text[i - 1] == "\\"
        if quote:
            if ch == quote and not (quote == '"' and escaped):
                quote = None
        elif ch == "\n":
            out += text[last:i], " ; "
            last = i + 1
        elif not escaped:
            quote = ch
    return text if quote else "".join(out) + text[last:]


_STEP = Re(
    r"\\.|(?<![^\s;&|()])#[^\n]*|\$'[^'\\]*(?:\\.[^'\\]*)*'|'[^']*'|\"|\n"
    r"|(?<!<)<<(?P<tabs>-?)[ \t]*['\"\\]?(?P<word>[\w-]+)['\"]?", "S")


def statements(text):
    """(line number, text) of each line of a script, joined where a quote, a backslash or a string runs on. The body of
    a heredoc is left out unless a shell on that line runs it."""
    ends = _Ends()
    heredocs = []
    start = at = 0
    line = 1
    while True:
        m = _STEP.search(text, at)
        if m and m.group() == '"':
            closing = _closing(text, m.start(), True, ends)
            at = closing + 1 if closing >= 0 else m.end()
            continue
        if m and m.group() != "\n":
            at = m.end()
            if m["word"]:
                heredocs.append(m)
            continue
        end = m.start() if m else len(text)
        yield line, text[start:end]
        if not m:
            return
        at = m.end()
        if heredocs and not SHELL_WORD.search(text[start:end]):
            for opened in heredocs:
                last = re.compile(r"(?m)^%s%s$\n?" % ("\t*" if opened["tabs"] else "", opened["word"])).search(text, at)
                at = last.end() if last else at
        heredocs = []
        line += text.count("\n", start, at)
        start = at


def line_tokens(line):
    return shlex_.split(line)


# simple commands

def segments(tokens):
    """The simple commands of a token list, split at every operator; a redirect's file descriptor is dropped."""
    return [seg for _, seg in _joined_segments(tokens)]


def _joined_segments(tokens):
    """`segments`, each with the operators right before it."""
    out = []
    joint, seg = "", []
    for tok in [*tokens, ";"]:
        if not _is_punct(tok):
            seg.append(tok)
            continue
        if seg and seg[-1].isdigit() and ("<" in tok or ">" in tok):
            seg.pop()
        if seg:
            out.append((joint, seg))
            joint, seg = "", []
        joint += tok
    return out


READERS = frozenset("cat sed head tail less awk grep egrep fgrep rg find ls jq wc".split())
GIT_READERS = ("log", "show", "diff", "status", "blame", "grep")
# commands that print little and change nothing
NEUTRAL = frozenset(
    ": [ [[ basename cd column cut date df dirname done du echo export false fi for free hostname id nl nproc pgrep "
    "printf ps pwd read realpath set sort stat test tr true uname uniq uptime which }".split())
GIT_NEUTRAL = ("rev-parse", "merge-base", "rev-list", "ls-files")
GIT_LISTS = (["worktree", "list"], ["branch", "--show-current"], ["branch", "--list"])
GIT_VALUES = ("-C", "-c", "--git-dir", "--work-tree")
XARGS_VALUES = ("-n", "-I", "-P", "-L", "-d")
FIND_ACTS = frozenset(("-delete", "-fprint", "-fprint0", "-fprintf", "-fls"))
# one that never closes is matched to the end, and kept: a search that fails there is tried again at each quote
AWK_TEXT = Re(r'"[^"\\]*(?:\\.[^"\\]*)*("|\\?\Z)', "S")
AWK_ACTS = Re(r"system\(|\bprintf?\b[^;}\n]{0,400}?(?:>|(?<!\|)\|(?!\|))|\|\s*getline")
SED_ACTS = Re(r"(?:^|[;{}\n\d$/,!|#])[ \t]*[gpiIemM\d]{0,8}[wW][ \t]+\S")
SORT_ACTS = Re(r"^(?:-[bcCdfghimMnRrsuVz]*o|--output(?:=|\Z))")
GIT_ACTS = Re(r"^--output(?:=|\Z)")
# by program that else only reads: an argument with which it writes a file or runs a command
ACTS = {"awk": AWK_ACTS, "sed": SED_ACTS, "sort": SORT_ACTS, "git": GIT_ACTS}


def _after_options(args, with_value):
    """`args` from the first one on that is no option, nor the value of one."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in with_value else 1
    return args[i:]


def _acts(name, args):
    acts = ACTS.get(name)
    if not acts:
        return False
    if name == "awk":
        args = [AWK_TEXT.sub(lambda m: '""' if m[1] == '"' else m[0], arg) for arg in args]
    return any(acts.search(arg) for arg in args)


def _reads(words):
    """True for a simple command that prints what files hold, False for one that does nothing much, None for one that
    may act."""
    at = command_at(words)
    if not 0 <= at < len(words):
        return None if at < 0 else False
    name, args = basename(words[at]), words[at + 1:]
    if name == "git":
        args = _after_options(args, GIT_VALUES) or [""]
        if args[0] in GIT_NEUTRAL or args[:2] in GIT_LISTS:
            return False
        return True if args[0] in GIT_READERS and not _acts(name, args) else None
    if name == "rule-checks.sh":
        return True if args[:1] == ["board-open"] else None
    if name == "run-heavy.sh":
        return False if args == ["--status"] else None
    if name == "xargs":
        return _reads(_after_options(args, XARGS_VALUES))
    if name == "find":
        runs = {basename(run) for arg, run in zip(args, args[1:]) if arg in FIND_RUNS}
        return True if FIND_ACTS.isdisjoint(args) and runs <= READERS else None
    if _acts(name, args):
        return None
    return True if name in READERS else False if name in NEUTRAL else None


def reads_only(command, depth=0):
    """True for a command that prints what files hold and does nothing else, False for one that does not even that, None
    for one that may act or cannot be read. What a pipe or a substitution takes in is not printed by it."""
    reads = False
    for _, line in statements(command):
        text, inner = split_substitutions(line)
        if inner and (depth > 3 or any(reads_only(body, depth + 1) is None for body in inner)):
            return None
        tokens = line_tokens(text.replace("= __SUBST__ ", "=x "))
        if tokens is None:
            return None
        for joint, words in _joined_segments(tokens):
            if joint.rstrip("&").endswith(("<", ">")):
                continue
            kind = _reads(words)
            if kind is None:
                return None
            reads = reads or kind and not (joint.endswith(("|", "|&")) and not joint.endswith("||"))
    return reads


def command_at(tokens):
    """Index of the program word of one simple command, past `VAR=x`, shell keywords and wrappers such as `env`,
    `sudo`, `nice`, `timeout <time>` (any path) with their options; -1 when it cannot be read (`env -S`, whose
    program sits inside one string)."""
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        base = basename(tok)
        if tok in SHELL_LEAD or ENV_ASSIGN.fullmatch(tok):
            i += 1
            continue
        options = WRAPPER_OPTIONS.get(base)
        if options is None:
            return i
        i += 1
        while i < len(tokens) and tokens[i].startswith("-") and tokens[i] != "-":
            if base == "env" and (tokens[i].startswith("-S") or tokens[i].partition("=")[0] == "--split-string"):
                return -1
            i += 2 if tokens[i] in options else 1
        if base == "timeout" and i < len(tokens):
            i += 1
    # an option cut off from its value counts past the end
    return min(i, len(tokens))


def option_values(args, shorts, longs):
    """The values of the options of `args` named by short letters (a cluster ending in one) or long names."""
    out = []
    for a, following in zip(args, [*args[1:], None]):
        name, assigned, value = a.partition("=")
        if a in longs and following is not None:
            out.append(following)
        elif assigned and name in longs:
            out.append(value)
        elif a[:1] == "-" and a[1:2] not in ("", "-") and a[-1] in shorts and following is not None:
            out.append(following)
    return [value for value in out if value != "-"]


def _in_place_files(words):
    """Files an in-place `sed` / `perl` call rewrites (the script itself left out), else []."""
    base = basename(words[0]) if words else ""
    if base == "sed":
        return sed_files(words[1:]) or []
    if base != "perl":
        return []
    in_place = script = False
    files = []
    rest = iter(words[1:])
    for tok in rest:
        if not tok.startswith("-"):
            files.append(tok)
        elif not tok.startswith("--") and len(tok) > 1:
            in_place = in_place or "i" in tok
            if tok.endswith(("e", "E")):
                script = True
                next(rest, None)
    if not in_place:
        return []
    return files if script else files[1:]


def sed_files(tokens):
    """Files named by one `sed` call (tokens after `sed`), or None when it is not in-place."""
    in_place = script_given = False
    files = []
    rest = iter(tokens)
    for tok in rest:
        if tok == "--":
            files += rest
        elif tok.startswith("--"):
            if tok.startswith("--in-place"):
                in_place = True
            elif tok in ("--expression", "--file"):
                script_given = True
                next(rest, None)
            elif tok.startswith(("--expression=", "--file=")):
                script_given = True
        elif tok.startswith("-") and len(tok) > 1:
            flags, suffix, _ = tok[1:].partition("i")
            in_place = in_place or bool(suffix)
            if "e" in flags or "f" in flags:
                script_given = True
                if flags.endswith(("e", "f")):
                    next(rest, None)
        else:
            files.append(tok)
    if not in_place:
        return None
    return files if script_given else files[1:]


def _runs_removal(args):
    return any(
        a == "-delete" or (a in FIND_RUNS and following is not None and basename(following) in RUNNERS)
        for a, following in zip(args, [*args[1:], None])
    )


def _segment_targets(words, removes):
    base, args = basename(words[0]), words[1:]
    plain = [a for a in args if not a.startswith("-")]
    if base in ("tee", "truncate"):
        return plain
    if removes and base in (*REMOVE_PROGRAMS, "mkdir", "touch", "chmod", "chown", "chgrp"):
        return plain
    if removes and base == "find" and _runs_removal(args):
        roots = []
        for a in args:
            if a.startswith("-") or a in ("(", "!"):
                break
            roots.append(a)
        return roots or ["."]
    if removes and base == "xargs" and any(basename(a) in RUNNERS for a in args):
        return ["__SUBST__"]
    if base in COPY_PROGRAMS:
        sources = plain[:-1] if removes and base == "mv" else []
        named = [folder for a, folder in zip(args, args[1:]) if a in ("-t", "--target-directory")]
        named += [a.partition("=")[2] for a in args if a.startswith("--target-directory=")]
        return sources + (named or plain[-1:])
    if base == "dd":
        return [a[3:] for a in args if a.startswith("of=")]
    if base == "git" and "clone" in args:
        rest = [a for a in args[args.index("clone") + 1:] if not a.startswith("-")]
        return rest[-1:] if len(rest) >= 2 and not REMOTE.search(rest[-1]) else []
    if base in OUTPUT_OPTIONS:
        targets = option_values(args, *OUTPUT_OPTIONS[base])
        mode = args[0].lstrip("-") if args and not args[0].startswith("--") else ""
        if (base in ("tar", "bsdtar") and any(c in mode for c in "cru") and mode.endswith("f")
                and len(args) > 1 and args[1] != "-"):
            targets.append(args[1])
        return targets
    return _in_place_files(words)


def _line_write_targets(tokens, removes):
    targets = []
    for tok, following in zip(tokens, tokens[1:]):
        if ">" in tok and _is_punct(tok) and not _is_punct(following):
            if not (tok.endswith("&") and DESCRIPTOR.fullmatch(following)):
                targets.append(following)
    for seg in segments(tokens):
        at = command_at(seg)
        if 0 <= at < len(seg):
            targets += _segment_targets(seg[at:], removes)
    return targets


def _shell_code(seg):
    """The arguments of a shell among the words of a simple command that may hold code (`bash -c '…'`)."""
    for i, tok in enumerate(seg):
        if basename(tok) in CODE_SHELLS:
            return [code for code in seg[i + 1:] if HAS_SPACE.search(code)]
    return []


def _flattened(command):
    return split_substitutions(_drop_note_heredocs(code_heredocs(LINE_CONT.sub("", command))))


def bash_write_targets(command, depth, removes):
    """(targets, unread): the files a Bash command writes by the forms above, also inside `$(...)`, backticks and
    code strings (`bash -c '…'`); `unread` is True when a line cannot be read. With `removes`, the files rm / rmdir /
    unlink / shred delete and the sources of mv count too."""
    if depth > 6:
        return [], True
    flat, codes = _flattened(command)
    targets = []
    unread = False

    def read(code):
        nonlocal unread
        more, bad = bash_write_targets(code, depth + 1, removes)
        targets.extend(more)
        unread = unread or bad

    for body in codes:
        read(body)
    # the whole command at once, a newline outside quotes being a separator (a quoted message may span lines);
    # line by line only when the whole cannot be read
    whole = line_tokens(_newlines_as_separators(flat))
    lines = [line_tokens(line) for line in flat.split("\n") if line.strip()] if whole is None else [whole]
    for tokens in lines:
        if tokens is None:
            unread = True
            continue
        targets += _line_write_targets(tokens, removes)
        for seg in segments(tokens):
            for code in _shell_code(seg):
                read(code)
    return targets, unread


# removals whose target nobody can read before the command runs

GUARDED_VAR = Re(r"\$\{\w+:\?[^}]*\}")
ANY_VAR = Re(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|[0-9@*?!$-]|\{[^}]*\})")
_BARE_VAR = Re(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|[0-9@*?!$-])")
NAMED_VAR = Re(r"\$(?:([A-Za-z_][A-Za-z0-9_]*|[0-9])|\{(\w+)\})")
# private characters: one of these plus a character's code is that character as plain text, or as quoting
LITERAL = 0xE000
QUOTING = 0xE100
# a part of a path whose value is not known
LOOSE = "\ue200"
SUBST = "__SUBST__"
_MASKED = {ord(c): chr(LITERAL + ord(c)) for c in "$'\"\\# \t\r\n;&|()<>"}
_AS_READ = {**{LITERAL + n: n for n in range(128)}, **{QUOTING + n: None for n in range(128)}}
_AS_WRITTEN = {**_AS_READ, **{QUOTING + n: n for n in range(128)}}


def _sub_guarded(repl, text):
    # past the last `}` every `${` would read on to the end
    end = text.rfind("}") + 1
    return GUARDED_VAR.sub(repl, text[:end]) + text[end:]


def _sub_any(repl, text):
    end = text.rfind("}") + 1
    return ANY_VAR.sub(repl, text[:end]) + _BARE_VAR.sub(repl, text[end:])


def _masked_line(text):
    """`text` on one line for `line_tokens`, its comments dropped and its quoting masked, so a token keeps how it was
    quoted and a `$` left in it is a live one; None when a quote does not close."""
    out = []
    quote = None
    prev = " "
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        i += 1
        following = text[i:i + 1]
        if ch == "\\" and (quote is None or (quote == '"' and following and following in "$`\"\\")):
            out += chr(QUOTING + ord(ch)), following.translate(_MASKED)
            i += 1
        elif ch == quote or (quote is None and ch in "'\""):
            quote = None if quote else ch
            out.append(chr(QUOTING + ord(ch)))
        elif ch == "$" and quote != "'" and following not in ("'", '"'):
            out.append(ch)
        elif ch == "#" and quote is None and (prev.isspace() or prev in PUNCT):
            i = text.find("\n", i)
            if i < 0:
                break
        elif quote or ch in "$#":
            out.append(ch.translate(_MASKED))
        else:
            out.append(" ; " if ch == "\n" else ch)
        prev = ch
    return None if quote else "".join(out)


def _unmasked(token, quoting):
    """A token of `_masked_line` as the shell reads it, or as it was written (`quoting`)."""
    return token.translate(_AS_WRITTEN if quoting else _AS_READ)


def _rm_args(words):
    """Where the arguments of the `rm` that a simple command runs start, itself or through `xargs` or `find -exec`."""
    program = basename(words[0]) if words else ""
    if program == "rm":
        return 1
    if program == "xargs":
        at = 1
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in ("-n", "-I", "-P", "-L", "-d", "-s", "-a", "-E") else 1
    elif program == "find":
        at = next((i for i, word in enumerate(words) if word in FIND_RUNS), len(words)) + 1
    else:
        return None
    return at + 1 if at < len(words) and basename(words[at]) == "rm" else None


COMPOUND = ("if", "for", "while", "until", "case", "select", "function", "{")
LITERAL_PATH = "the literal absolute path"


def _rm_rewrite(target):
    """What to write in place of an `rm` target (a masked token): the same word with each variable guarded, or only
    the literal path where a guard would change the meaning or not help."""
    if SUBST in target:
        return f"{LITERAL_PATH} (run the `$(…)` on its own first)"
    names = [a + b for a, b in NAMED_VAR.findall(target)]
    fix = NAMED_VAR.sub(lambda m: f"${{{m.group(1) or m.group(2)}:?}}", target)
    if "HOME" in names or "PWD" in names or "$" in _sub_guarded("", fix):
        return LITERAL_PATH
    return f"`{_unmasked(fix, True)}`, or {LITERAL_PATH}"


def _is_literal_path(value):
    """Whether `value` (a masked token) is a literal absolute path other than `/`."""
    path = _unmasked(value, False)
    return (
        path.startswith("/")
        and bool(path.strip("/"))
        and not any(part in (".", "..") for part in path.split("/"))
        and not any(c in value for c in "$*?[{")
        and SUBST not in value
    )


def _set_name(tok):
    """The variable a word sets, reads into or names: `X=1`, `X+=1`, `X[0]=1`, `-vX` or a bare `X`."""
    return re.split(r"[=+\[]", tok[2:] if tok.startswith("-v") else tok, maxsplit=1)[0]


def unguarded_rm(command, depth):
    """The first `rm` target that a value nobody can read before the command runs could turn into `/` or a top folder,
    and what to write instead. A bare `"$file"` (empty, it removes nothing) passes, a `$(…)` alone if not recursive,
    and a variable set once to a literal absolute path before it, outside and ahead of any loop, branch, group or
    function."""
    if depth > 6 or "rm" not in command:
        return None
    scripts = []

    def first_line(m):
        first, _, body = m.group().partition("\n")
        if command_word(_line_head(command, m.start())) in CODE_SHELLS:
            scripts.append(body)
        return first

    flat, bodies = split_substitutions(LINE_CONT.sub("", ANY_HEREDOC.sub(first_line, command)))
    for script in scripts + bodies:
        found = unguarded_rm(script, depth + 1)
        if found:
            return found
    line = _masked_line(flat.replace(" __SUBST__ ", SUBST))
    tokens = (line_tokens(line) if line is not None else None) or []
    times_set = Counter(_set_name(_unmasked(tok, False)) for tok in tokens)
    known = {}
    # values that hold only up to the end of their `&&` chain
    chained = {}
    compound = False

    def ends(joint):
        return not joint.strip(";")

    def chains(joint):
        return joint.rstrip(";") == "&&"

    segs = _joined_segments(tokens)
    for i, (joint, seg) in enumerate(segs):
        if not chains(joint) and "<" not in joint and ">" not in joint:
            chained.clear()
        compound = compound or "(" in joint or seg[0] in COMPOUND
        at = max(command_at(seg), 0)
        words = [_unmasked(word, False) for word in seg[at:]]
        base = basename(words[0]) if words else ""
        if seg[0] == "export" or (not base and "=" in seg[0]):
            after = segs[i + 1][0] if i + 1 < len(segs) else ";"
            sure = ends(joint) and after.startswith(";")
            if (sure or ((ends(joint) or chains(joint)) and chains(after))) and not compound:
                for name, assigned, value in (word.partition("=") for word in seg):
                    if assigned and times_set[name] == 1 and _is_literal_path(value):
                        (known if sure else chained)[name] = value
            continue
        if base in ("eval", "source", "."):
            known.clear()
            chained.clear()
        if base == "trap" or base in CODE_SHELLS:
            args = seg[at + 1:]
            if base == "eval":
                codes = [" ".join(args)]
            elif base == "trap":
                codes = [a for a in args if not a.startswith("-")][:1]
            else:
                codes = option_values(args, "c", ("--command",))
            for code in codes:
                found = unguarded_rm(_unmasked(code, False), depth + 1)
                if found:
                    # escaped code reads differently where it stands, so a fixed word would not fit there
                    escaped = chr(QUOTING + ord("\\")) in code
                    return found[0], LITERAL_PATH if escaped else found[1]
        first = _rm_args(words)
        if first is None:
            continue
        recursive = any(
            word == "--recursive" or (word[:1] == "-" and word[:2] != "--" and ("r" in word or "R" in word))
            for word in words[first:]
        )

        def value_of(m):
            name = m.group(1) or m.group(2)
            return known.get(name) or chained.get(name) or LOOSE

        for target in seg[at + first:]:
            shape = NAMED_VAR.sub(value_of, _sub_guarded("x", target))
            shape = _unmasked(_sub_any(LOOSE, shape).replace(SUBST, LOOSE), False)
            if shape.startswith("~/"):
                shape = shape[1:]
            top = shape.lstrip("/").partition("/")[0]
            parts = sum(1 for part in shape.replace(LOOSE, "").split("/") if part)
            if (
                (shape.startswith(LOOSE) and "/" in shape)
                or (shape.startswith("/") and LOOSE in top and parts <= 1)
                or (recursive and _unmasked(target, False).startswith(SUBST))
            ):
                return _unmasked(target, True).replace(SUBST, "$(…)"), _rm_rewrite(target)
    return None


# jobs started side by side

_OPERATORS = Re(r"[;&|()<>]+")
_BACKGROUND = Re(r"(?<![&|<>;])&(?![&>])")
_BRACKET = Re(r"[()]")
_EXPANSION = Re(r"\$\{[^{}]*\}")
_REDIRECT = Re(r"&>>?|[<>]{1,3}[&|]?")
_JOB_PROGRAM = Re(
    r"(?:ba|z|da|k)?sh|python[\d.]*|node|deno|bun|perl|ruby|php|.*\.(?:sh|bash|py|js|mjs|cjs|ts|pl|rb)")
# where installed programs stand, besides any `bin` or `.bin` folder; other paths count as scripts
_SYSTEM_FOLDER = Re(r"/(?:usr|bin|sbin|opt|snap|nix)/")
# an interpreter asked only for the syntax of a file: too light to queue
_SYNTAX_CHECK = Re(
    r"(?:ba|z|da|k)?sh (?:-[a-zA-Z]+ )*-(?=[a-zA-Z]*n)[a-zA-Z]+(?: .*)?|node (?:-\S+ )*(?:-c|--check)(?: .*)?"
    r"|python[\d.]* (?:-[a-zA-Z]+ )*-m ?py_compile(?: .*)?|php (?:-\S+ )*-l(?: .*)?"
    r"|(?:perl|ruby) (?:-\S+ )*-w?c(?: .*)?", "S")
_ARG_LIST = Re(r"::::?\+?")
JOB_COUNT = ("-P", "--max-procs", "-j", "--jobs")
HEAVY_RUNNER = "run-heavy.sh"
# options with which `parallel` starts no job
TELLS_ONLY = ("--version", "-V", "--help", "-h", "--citation", "--bibtex", "--dry-run", "--dryrun")
# programs that run a command once per input, with their options that take a value
JOB_RUNNERS = {
    "xargs": ("adEILnPsJRS", (
        "--max-procs", "--arg-file", "--delimiter", "--max-args", "--max-chars", "--process-slot-var")),
    "parallel": ("aCdEIjLnNPsSW", (
        "--max-procs", "--jobs", "--arg-file", "--arg-sep", "--delimiter", "--max-args", "--max-replace-args",
        "--max-chars", "--results", "--joblog", "--timeout", "--retries", "--delay", "--tmpdir", "--colsep", "--load",
        "--memfree", "--nice", "--sshlogin", "--sshloginfile", "--workdir", "--wd", "--basefile", "--return", "--env",
        "--halt", "--tagstring", "--block", "--recstart", "--recend", "--profile")),
}


def _empty_arithmetic(line):
    """A masked line with each `((…))` emptied: both brackets of a pair open and close side by side."""
    opened, spans = [], []
    inner = None
    for m in _BRACKET.finditer(line):
        at = m.start()
        if m.group() == "(":
            opened.append(at)
        elif opened:
            pair = opened.pop(), at
            if inner == (pair[0] + 1, at - 1):
                while spans and spans[-1][0] > pair[0]:
                    spans.pop()
                spans.append(pair)
            inner = pair
    out, last = [], 0
    for start, end in spans:
        out += line[last:start], " "
        last = end + 1
    return "".join(out) + line[last:]


def _simple_commands(code):
    """The words of each simple command of the code `parallel` hands to a shell, a substitution's included."""
    line = _masked_line(plain_quotes(code))
    if line is None:
        return [code.split()]
    return [[_unmasked(word, False) for word in part.split()] for part in _OPERATORS.split(line)]


def _runs_script(words):
    """Whether a simple command is a script or an interpreter, not just a syntax check of one; `{}` is any command."""
    at = command_at(words)
    if not 0 <= at < len(words):
        return False
    program = basename(words[at])
    if _JOB_PROGRAM.fullmatch(program) and _SYNTAX_CHECK.fullmatch(" ".join([program, *words[at + 1:]])):
        return False
    installed = _SYSTEM_FOLDER.match(words[at]) or words[at].split("/")[-2:-1] in (["bin"], [".bin"])
    outside = "/" in words[at] and not installed
    return outside or words[at] == "{}" or bool(_JOB_PROGRAM.fullmatch(program))


def _runs_many_jobs(program, args, any_program):
    """Whether `xargs` or `parallel` with these arguments runs scripts or interpreters (or `any_program`) in more than
    one job at a time, not each through run-heavy.sh. Jobs `parallel` reads from stdin or a file count as scripts."""
    if any(HEAVY_RUNNER in word for word in args):
        return False
    shorts, longs = JOB_RUNNERS[program]
    jobs = "1" if program == "xargs" else ""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        word = args[i]
        i += 1
        if word == "--":
            break
        if program == "parallel" and word in TELLS_ONLY:
            return False
        name, assigned, value = word.partition("=")
        if not word.startswith("--"):
            letter = next((k for k, c in enumerate(word) if k and c in shorts), 0)
            if not letter:
                continue
            name, value = "-" + word[letter], word[letter + 1:]
            takes = not value
        else:
            takes = not assigned and name in longs
        if takes:
            value = "".join(args[i:i + 1])
            i += 1
        if name in JOB_COUNT:
            jobs = value
    if jobs == "1":
        return False
    words = args[i:]
    if any_program:
        return True
    if program == "xargs":
        return _runs_script(words)
    end = next((k for k, word in enumerate(words) if _ARG_LIST.fullmatch(word)), len(words))
    if not end and not (words and words[0].startswith(":::") and not words[0].startswith("::::")):
        return True
    codes = [" ".join(words[:end])] if end else words[1:]
    return any(_runs_script(command) for code in codes for command in _simple_commands(code))


def _shell_strings(words):
    """The code a simple command hands to a shell in its arguments: `bash -c '…'`, `eval '…'`."""
    for i, word in enumerate(words):
        base = basename(word)
        if base == "eval":
            return [" ".join(words[i + 1:])]
        if base in CODE_SHELLS:
            return option_values(words[i + 1:], "c", ("--command",))
    return []


def side_by_side(command, any_program=False, depth=0):
    """The first place where a command (its data heredocs dropped) starts jobs that run at the same time, as text for
    the reason: `&` after a command, `coproc`, or `xargs -P` / `parallel` over scripts (with `any_program`, over
    anything). None when there is none; a command whose quotes do not close is not read."""
    if depth > 6 or not any(sign in command for sign in ("&", "xargs", "parallel", "coproc")):
        return None
    flat, bodies = split_substitutions(LINE_CONT.sub("", plain_quotes(command, drop_comments=True)))
    for body in bodies:
        # `$((…))` leaves one of its two brackets on each side
        found = side_by_side("(%s)" % body if body.startswith("(") else body, any_program, depth + 1)
        if found:
            return found
    line = _masked_line(flat.replace(" __SUBST__ ", SUBST))
    if line is None:
        return None
    line = _empty_arithmetic(_EXPANSION.sub(lambda m: m.group().replace("&", "_"), line))
    at, words, to_file = 0, [], False
    for op in [*_OPERATORS.finditer(line), None]:
        part = line[at:op.start() if op else len(line)]
        read = [_unmasked(word, False) for word in part.split()]
        # the command goes on after the file of a redirect
        words += read[1:] if to_file else read
        to_file = bool(op and _REDIRECT.fullmatch(op.group()))
        if to_file:
            if part[-1:].isdigit() and words and words[-1].isdigit():
                words.pop()
            at = op.end()
            continue
        first = command_at(words)
        if 0 <= first < len(words) and basename(words[first]) == HEAVY_RUNNER:
            first += 1 + max(command_at(words[first + 1:]), 0)
        # `command -v parallel` only looks it up
        if 0 <= first < len(words) and words[first - 1:first] not in (["-v"], ["-V"]):
            program = basename(words[first])
            if program == "coproc" or (
                    program in JOB_RUNNERS and _runs_many_jobs(program, words[first + 1:], any_program)):
                return " ".join(words[first:]).replace(SUBST, "$(…)")[:60].strip()
            for code in _shell_strings(words[first:]) if program not in DATA_COMMANDS else ():
                found = side_by_side(code, any_program, depth + 1)
                if found:
                    return found
        if op is None:
            return None
        at, words = op.end(), []
        background = _BACKGROUND.search(op.group())
        if background:
            before = line[:op.start() + background.end()].rpartition(" ; ")[2]
            return _unmasked(before, True).replace(SUBST, "$(…)")[-60:].strip()


def placed_write_targets(command, folders, depth):
    """The write targets of a Bash command, each with the `cd` arguments in force where it is written (each one
    relative to those before it); a subshell's `cd` ends with it. An interpreter (python, node, perl) adds an empty
    target: the folder its script runs in."""
    out = []
    if depth > 6:
        return out
    flat, bodies = _flattened(command)
    for body in bodies:
        out += placed_write_targets(body, folders, depth + 1)
    tokens = line_tokens(_newlines_as_separators(flat))
    if tokens is None:
        tokens = []
        for line in flat.split("\n"):
            line = line_tokens(line)
            if line is not None:
                tokens += [*line, ";"]
    here = list(folders)
    before = here
    outer, pushed, part = [], [], []
    for tok in [*tokens, ";"]:
        if not _is_punct(tok) or (("<" in tok or ">" in tok) and "(" not in tok and ")" not in tok):
            part.append(tok)
            continue
        out += [(list(here), target) for target in _line_write_targets(part, False)]
        for seg in segments(part):
            for code in _shell_code(seg):
                out += placed_write_targets(code, here, depth + 1)
            at = command_at(seg)
            if not 0 <= at < len(seg):
                continue
            program = seg[at]
            if basename(program).startswith(("python", "node", "perl")):
                out.append((list(here), ""))
            elif program == "popd":
                before = here
                here = pushed.pop() if pushed else here
            elif program in ("cd", "pushd"):
                if program == "pushd":
                    pushed.append(here)
                to = next((a for a in seg[at + 1:] if a == "-" or not a.startswith("-")), "~")
                before, here = here, before if to == "-" else [*here, to]
        part = []
        for c in tok:
            if c == "(":
                outer.append(here)
            elif c == ")" and outer:
                here = outer.pop()
    return out


# inline scripts

class InlineScript:
    """Finds an interpreter that is given its code inline: `start`, any options (`link`), then the option or heredoc
    that brings the code (`tail`)."""

    def __init__(self, start, link, tail):
        self._start = Re(start)
        self._link = Re(link)
        self._tail = Re(tail)

    def search(self, text):
        m = self._start.search(text)
        while m:
            at = m.end()
            while True:
                found = self._tail.match(text, at)
                if found:
                    return found
                link = self._link.match(text, at)
                if not link:
                    break
                at = link.end()
            # a start among the options just read would meet the same ones
            m = self._start.search(text, at)
        return None


NODE_EVAL = InlineScript(r"\bnode\s+", r"-[A-Za-z-]+\s+", r"-e\b|--eval\b|-p\b|--print\b|-\s*<<|<<")
NODE_WRITES = Re(r"\b(writeFileSync|writeFile|appendFileSync|appendFile)\s*\(")
PY_INLINE = InlineScript(r"\bpython3?(?:\.\d+)?\s+", r"-[A-Za-z]+\s+", r"-\s*<<|-c\b")
PY_OPEN_WRITE = Re(
    r"(?<![\w.])open\((?P<path>[^,()]+(?:\([^()]*\)[^,()]*)?),\s*"
    r"(?:mode\s*=\s*)?[rbf]?['\"](?P<mode>[rwaxbt+]+)['\"]"
)
# a name is tried once per word, from its first letter
_RECEIVER = (
    r"(?:((?:pathlib\.)?Path\([^()]*\))|(?<![\w.])(?:[^\WA-Za-z_]|\.)*([A-Za-z_][\w.]*))"
)
PY_METHOD_WRITE = Re(_RECEIVER + r"\.(?:write_text|write_bytes)\(")
PY_METHOD_OPEN = Re(_RECEIVER + r"\.open\(\s*(?:mode\s*=\s*)?['\"](?P<mode>[rwaxbt+]+)['\"]")
PY_ANY_METHOD_WRITE = Re(r"\.(?:write_text|write_bytes)\(")
SCRATCH_PATH = Re(r"\.ai-dev-team/|\.ai-dev-team['\"]|TEAM_WS|TEAM_STATE|['\"/]tmp/|^['\"]?/tmp/")
IDENT = Re(r"[A-Za-z_]\w*")
SED_WORD = Re(r"\bsed\b")
SIMPLE_SUBST = Re(r"\$\([^()]*\)|`[^`]*`")
GLOB_CHARS = Re(r"[*?\[]")


def _writes_mode(mode):
    return any(c in mode for c in "wax+")


def _resolve(expr, script):
    """The text of a written path: the expression, or the right side of a simple `name = ...` assignment."""
    if not IDENT.fullmatch(expr):
        return expr
    found = re.search(r"(?:^|[;\s])" + re.escape(expr) + r"\s*=\s*([^\n;]+)", script, re.M)
    return found.group(1) if found else ""


def py_write_denied(command):
    """A python heredoc or `python3 -c` that writes a file outside the team and scratch folders."""
    if not PY_INLINE.search(command):
        return False
    targets = [m.group("path") for m in PY_OPEN_WRITE.finditer(command) if _writes_mode(m.group("mode"))]
    targets += [m.group(1) or m.group(2) for m in PY_METHOD_OPEN.finditer(command) if _writes_mode(m.group("mode"))]
    receivers = [m.group(1) or m.group(2) for m in PY_METHOD_WRITE.finditer(command)]
    if len(receivers) < len(PY_ANY_METHOD_WRITE.findall(command)):
        return True
    return any(
        not SCRATCH_PATH.search(_resolve(target, command))
        for target in dict.fromkeys(target.strip() for target in targets + receivers)
    )


_SED_CALL = Re(r"\bsed\s")
_IN_PLACE_FLAG = Re(r"-[A-Za-z]*i")
_PIPE_END = Re(r"[|;&\n]")
_EXEC_SED = Re(r"-exec(?:dir)?\s+sed\s")
_EXEC_END = Re(r"[;\n]")
_XARGS = Re(r"\bxargs\b")
_FOR_IN = Re(r"\bfor(?=(\s+\w+\s+in\b))")
_DO = Re(r"do\b")
_LINE_END = Re(r"\n")


def _end_of(stop, text, at):
    m = stop.search(text, at)
    return m.start() if m else len(text)


def _flag_after(calls, stop, text):
    """Whether an in-place flag stands between the end of one of `calls` and the next `stop`."""
    read_to = -1
    for m in calls:
        # what follows a second call before the same stop was read with the first one's
        if m.end() > read_to:
            read_to = _end_of(stop, text, m.end())
            if _IN_PLACE_FLAG.search(text, m.end(), read_to):
                return True
    return False


def _sed_in_place(text, start, end):
    """Whether a `sed` between `start` and the line's or command's end `end` edits in place."""
    return _flag_after(_SED_CALL.finditer(text, start, end + 1), _PIPE_END, text)


def _sed_over_many(command):
    """`xargs … sed -i`, `find -exec sed -i` or `for … do … sed -i`."""
    if _flag_after(_EXEC_SED.finditer(command), _EXEC_END, command):
        return True
    read_to = -1
    for m in _XARGS.finditer(command):
        if m.end() > read_to:
            read_to = _end_of(_PIPE_END, command, m.end())
            if _sed_in_place(command, m.end(), read_to):
                return True
    line_end = -1
    for m in _FOR_IN.finditer(command):
        if m.end(1) <= line_end:
            continue
        line_end = _end_of(_LINE_END, command, m.end(1))
        # `do` stands on the line itself or opens the next one that is not blank
        opens = _DO.search(command, m.end(1), line_end)
        if opens and _sed_in_place(command, opens.end(), line_end):
            return True
        opens = _DO.match(command, SPACES.match(command, line_end).end())
        if opens and _sed_in_place(command, opens.end(), _end_of(_LINE_END, command, opens.end())):
            return True
    return False


def sed_fanout_denied(command):
    """`sed -i` over two or more files, a glob, a command substitution, xargs, find -exec or a loop."""
    if _sed_over_many(command):
        return True
    for line in command.split("\n"):
        if not SED_WORD.search(line):
            continue
        for seg in segments(line_tokens(SIMPLE_SUBST.sub(" __SUBST__ ", line)) or []):
            files = sed_files(seg[1:]) if basename(seg[0]) == "sed" else None
            if files and (len(files) >= 2 or "__SUBST__" in files[0] or GLOB_CHARS.search(files[0])):
                return True
    return False
