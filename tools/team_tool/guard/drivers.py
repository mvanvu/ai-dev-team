"""Starts of a Playwright MCP server that drives the user's own Chrome (`--extension`, BASE-29), in shell code and in
JS or Python scripts. In a script only a string that reaches a call starting a process counts; one that may or may not
is left to `rule-checks.sh raw-tabs` (`loose`).
"""

import re
from bisect import bisect_right
from itertools import islice
from posixpath import basename

from . import shell
from .rt import Re

# characters read: a script written in one call is far smaller
MAX_READ = 200_000

SERVER = Re(r"(?:\S*/)?(?:playwright-mcp(?:\.(?:js|cmd|exe))?|@playwright/mcp(?:@[^/\s]*)?(?:/\S*)?)")
SERVER_NAME = Re(r"playwright-mcp|@playwright/mcp")
EXTENSION = Re(r"(?<![\w-])--extension(?![\w-])")
# programs that run their first argument, with the subcommands that may or (True) must stand before it
PACKAGE_RUNNERS = {
    "npx": ((), False), "bunx": ((), False), "pnpx": ((), False), "node": ((), False), "nodejs": ((), False),
    "npm": (("exec", "x"), True), "pnpm": (("exec", "dlx"), False), "yarn": (("exec", "dlx", "run"), False),
    "bun": (("x", "run"), False), "deno": (("run",), True),
}
RUNNER_VALUES = ("-p", "--package", "--registry", "--prefix", "--filter", "-F", "-C", "--dir", "--cwd", "-r",
                 "--require", "--import", "--loader", "--workspace")
REDIRECT = Re(r"(?:(?<=\s)\d+)?(?:&>>?|[<>]{1,3}[&|]?)[^\S\n]*[^\s;&|()<>]+")
OPERATORS = Re(r"[;&|()<>]+")

JS_TEXT = Re(
    r"\\.|//[^\n]*|/\*.*?(?:\*/|\Z)|(?P<text>\"[^\"\\\n]*(?:\\.[^\"\\\n]*)*\"|'[^'\\\n]*(?:\\.[^'\\\n]*)*'"
    r"|`[^`\\]*(?:\\.[^`\\]*)*`)", "S")
PY_TEXT = Re(
    r"\\.|#[^\n]*|(?P<text>\"\"\".*?(?:\"\"\"|\Z)|'''.*?(?:'''|\Z)|\"[^\"\\\n]*(?:\\.[^\"\\\n]*)*\""
    r"|'[^'\\\n]*(?:\\.[^'\\\n]*)*')", "S")
BRACKETS = Re(r"[()\[\]{}]")
CALLEE = Re(r"([\w$.]{1,60})\s*$")
STARTS = (r"\w*(?:spawn|exec(?!ut)|fork|popen|subprocess_shell)\w*|Stdio(?:ClientTransport|ServerParameters)"
          r"|stdio_client|\w*MCPClient")
RUN_CALL = Re(STARTS + "|system", "I")
SUBPROCESS_CALLS = ("run", "call", "check_call", "check_output", "getoutput", "getstatusoutput")
RUN_USE = Re(r"\b(?:%s|subprocess|os\.system|Deno\.Command)\b|\$\s*`" % STARTS, "I")
MCP_SETTINGS = Re(r"\bmcp_?servers\b", "I")
# calls that print, search for or import their strings, and words before a bracket that are no call
NAMING_CALLS = frozenset(
    "includes indexOf startsWith endsWith startswith endswith match search test find count log info warn warning error "
    "debug print write Error Exception RuntimeError SystemExit exit import require".split())
KEYWORDS = frozenset("if elif for while switch catch return and or not in is with await typeof case assert".split())
GROWS = ("push", "unshift", "append", "extend", "insert")
SEARCHES = Re(r"\s*\[?\s*[\"'](?:\S*/)?(?:[pef]?grep|rg|pkill|killall|which|echo)[\"']")
OBJECT = Re(r"(?:[(,:\[?|&=]|\b(?:return|default))\s*$")
ARROW = Re(r"=>[^,;]*$")
TAG = Re(r"(?:\$|\b(?:exec|spawn)\w*)(?:\([^()]{0,80}\))?\s*$")
# a line that goes on in the next one; in Python a colon at its end opens a block instead
JS_RUNS_ON = Re(r"(?<=[-+=,?:|&])\s*\n\s*|\s*\n\s*(?=[+?:.|&])")
PY_RUNS_ON = Re(r"(?<=[-+=,|&])\s*\n\s*|\s*\n\s*(?=[+.|&])")
ASSIGNED = Re(r"([\w$]+)(?:\s*:[^=]*)?\s*\+?$")

RUN, NAMED, UNSURE = "run", "named", "unsure"


def _server_args(words):
    """What follows the server's name in a simple command that starts it, else None."""
    at = shell.command_at(words)
    if 0 <= at < len(words) and basename(words[at]) == shell.HEAVY_RUNNER:
        words = words[at + 1:]
        at = shell.command_at(words)
    if not 0 <= at < len(words):
        return None
    runner = PACKAGE_RUNNERS.get(basename(words[at]))
    if runner:
        at = _argument(words, at + 1)
        if at < len(words) and words[at] in runner[0]:
            at = _argument(words, at + 1)
        elif runner[1]:
            return None
        if at >= len(words):
            return None
    if not SERVER.fullmatch(words[at]) or any(word in shell.TELLS_ONLY for word in words[at + 1:]):
        return None
    return words[at + 1:]


def _argument(words, at):
    """The index of the first word from `at` on that is no option of a package runner."""
    while at < len(words) and words[at].startswith("-"):
        at += 2 if words[at] in RUNNER_VALUES else 1
    return at


def _commands(code, assigned, depth=0):
    """The words of each simple command of shell code, those of its substitutions and `bash -c` strings included."""
    from .rules import assignments, fill_vars
    if depth > 6:
        return
    code = shell.LINE_CONT.sub(" ", shell.plain_quotes(code, drop_comments=True))
    flat, bodies = shell.split_substitutions(code)
    parts = flat.split(" %s " % shell.SUBST)
    flat = parts[0]
    for i, part in enumerate(parts[1:]):
        body = bodies[i] if i < len(bodies) else ""
        # `$(command -v <server>)` stands for the server
        flat += next((word for word in body.split() if SERVER.fullmatch(word)), shell.SUBST) + part
    assigned = {**assigned, **assignments(flat)}
    for body in bodies:
        yield from _commands(body, assigned, depth + 1)
    line = shell._masked_line(flat)
    if line is None:
        return
    for part in OPERATORS.split(REDIRECT.sub(" ", line)):
        words = []
        for word in part.split():
            word = shell._unmasked(word, False)
            filled = fill_vars(word, assigned) if "$" in word else word
            words += [word] if filled == word else filled.split()
        yield words
        at = shell.command_at(words)
        if 0 <= at < len(words) and basename(words[at]) in (*shell.CODE_SHELLS, shell.HEAVY_RUNNER, "npx", "npm"):
            strings = shell._shell_strings(words[at:])
            if {"npx", "npm"} & {basename(word) for word in words}:
                strings += shell.option_values(words[at + 1:], "c", ("--call",))
            for inner in strings:
                yield from _commands(inner, assigned, depth + 1)


def shell_starts(code):
    """(command, whether it is one process that later scripts can share) of each start in shell code."""
    code = code[:MAX_READ]
    if not (SERVER_NAME.search(code) and EXTENSION.search(code)):
        return []
    found = []
    for words in _commands(shell.code_heredocs(code), {}):
        args = _server_args(words)
        if args is None or not any(EXTENSION.match(word) for word in args):
            continue
        names = {word.partition("=")[0] for word in args}
        found.append((" ".join(words), {"--port", "--shared-browser-context"} <= names))
    return found


class _Script:
    """Where the strings of a JS or Python script go: into a call that starts a process, or not."""

    def __init__(self, code, python):
        self.code = code
        self.runs_on = PY_RUNS_ON if python else JS_RUNS_ON
        self.texts, self.starts = [], []
        # the code with comments blank and strings filled, every position kept
        bare, last = [], 0
        for m in (PY_TEXT if python else JS_TEXT).finditer(code):
            start, end = m.span()
            bare.append(code[last:start])
            if m["text"]:
                bare += code[start], "_" * (end - start - 2), code[start]
                self.texts.append((start, end))
                self.starts.append(start)
            else:
                bare.append(" " * (end - start))
            last = end
        self.bare = "".join(bare) + code[last:]
        self.brackets, self.inner, self.outer = [], [], {}
        opened = -1
        for m in BRACKETS.finditer(self.bare):
            if m.group() in "([{":
                self.outer[m.start()] = opened
                opened = m.start()
            elif opened >= 0:
                opened = self.outer[opened]
            self.brackets.append(m.start())
            self.inner.append(opened)
        self.names, self.starters = {}, {}
        # by bracket, as every string inside the same ones asks for them again
        self.openings, self.arrows = {}, {}

    def _opening(self, at):
        """(whether an object literal may open at this bracket, the callee before it or None)."""
        if at not in self.openings:
            before = self.bare[max(0, at - 80):at]
            callee = CALLEE.search(before)
            self.openings[at] = bool(OBJECT.search(before)), callee and callee[1]
        return self.openings[at]

    def _after_arrow(self, at, top):
        """Whether `top` stands in the body of an arrow function inside the bracket at `at`."""
        if top not in self.arrows:
            self.arrows[top] = bool(ARROW.search(self.bare[max(at, top - 200):top]))
        return self.arrows[top]

    def goes(self, pos, depth=0):
        """RUN when the string or name at `pos` reaches a call that starts a process, NAMED when it is printed,
        searched for or a statement of its own, else UNSURE."""
        bare = self.bare
        if bare[pos] == "`" and TAG.search(bare[max(0, pos - 100):pos]):
            return RUN
        i = bisect_right(self.brackets, pos - 1) - 1
        at, top = self.inner[i] if i >= 0 else -1, pos
        for _ in range(40):
            if at < 0:
                break
            opens_object, callee = self._opening(at)
            if bare[at] == "{":
                if not opens_object:
                    break
            elif bare[at] == "(":
                if self._after_arrow(at, top):
                    break
                verdict = self._call(callee, at, depth) if callee else None
                if verdict:
                    return verdict
            at, top = self.outer[at], at
        before = self.runs_on.sub(" ", bare[max(0, top - 400):top])
        statement = before[max(before.rfind(";"), before.rfind("\n")) + 1:]
        name, sign, rest = statement.rpartition("=")
        if sign and rest[:1] != ">" and name[-1:] not in ("=", "!", "<", ">"):
            found = ASSIGNED.search(name[-120:])
            return self._name(found[1], depth + 1) if found else UNSURE
        return UNSURE if statement.strip() else NAMED

    def _call(self, callee, at, depth):
        holder, _, last = callee.rpartition(".")
        if last in NAMING_CALLS:
            return NAMED
        if RUN_CALL.fullmatch(last) or callee.endswith("Deno.Command") or (
                last in SUBPROCESS_CALLS and "subprocess" in self.bare):
            return NAMED if SEARCHES.match(self.code, at + 1) else RUN
        if last in GROWS and holder:
            return self._name(holder.rpartition(".")[2], depth + 1)
        return RUN if last and last not in KEYWORDS and self._starts_processes(last) else None

    def _name(self, name, depth):
        """Where a variable goes: RUN when one of its uses does."""
        if name in self.names or depth > 20 or len(self.names) > 60:
            return self.names.get(name, UNSURE)
        self.names[name] = UNSURE
        for m in islice(re.finditer(r"(?<![\w$])%s(?![\w$])" % re.escape(name), self.code), 200):
            pos = m.start()
            i = bisect_right(self.starts, pos) - 1
            if i >= 0 and pos < self.texts[i][1]:
                pos = self.starts[i]
                if "{" not in self.code[pos:self.texts[i][1]]:
                    continue
            elif self.bare[pos] == " ":
                continue
            if self.goes(pos, depth) == RUN:
                self.names[name] = RUN
                break
        return self.names[name]

    def _starts_processes(self, name):
        """Whether the script defines (or imports under) this name a function whose body starts a process."""
        if name not in self.starters and len(self.starters) < 60:
            own = re.escape(name)
            defined = re.search(
                r"\b(?:function|def)\s+%s\b|(?<![\w$.])%s\s*=(?![=>])|\bas\s+%s\b"
                r"|(?<![\w$.])%s\s*\([^()\n]*\)\s*\{|\w\s*:\s*%s\s*(?:,[^{}]{0,200})?\}\s*=(?![=>])" % ((own,) * 5),
                self.bare)
            body = ""
            if defined:
                end = re.compile(r"\n(?=[^\s})\]])").search(self.bare, defined.end())
                body = self.bare[self.bare.rfind("\n", 0, defined.start()) + 1:end.start() if end else None]
            self.starters[name] = bool(RUN_USE.search(body))
        return self.starters.get(name, False)


def script_starts(code, python=False, loose=False):
    """The strings of a JS or Python script that name the server it starts with `--extension`."""
    code = code[:MAX_READ]
    if not (SERVER_NAME.search(code) and EXTENSION.search(code)):
        return []
    script = _Script(code, python)
    if loose and not (RUN_USE.search(script.bare) or MCP_SETTINGS.search(script.bare)):
        return []
    counted = (RUN, UNSURE) if loose else (RUN,)
    servers, extension = [], False
    for start, end in script.texts:
        quotes = 3 if end - start > 5 and code[start:start + 3] in ("'''", '"""') else 1
        text = code[start + quotes:end - quotes]
        flagged = bool(EXTENSION.search(text))
        server = SERVER_NAME.search(text) and any(_server_args(words) is not None for words in _commands(text, {}))
        if not (server or (flagged and text.lstrip()[:1] in ("-", "$", "{"))) or script.goes(start) not in counted:
            continue
        if server:
            servers.append(text)
        extension = extension or flagged
    return servers if extension else []


def starts_in(name, code, loose=False):
    """The starts in a script, read by the ending of its name; `loose` adds those that are not sure."""
    if name.endswith((".sh", ".bash")):
        return [command for command, _ in shell_starts(code)]
    return script_starts(code, name.endswith(".py"), loose)
