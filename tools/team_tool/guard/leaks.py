"""Calls that would print a secret (BASE-21): process arguments, environments, secret variables, `gh auth token`, a
session's environment files. The PostToolUse mask cannot help them, as Claude Code keeps the output of a failed command
as it is. Also edits that write a masked value back.
"""

import fnmatch
import re

from . import shell
from .. import mask
from .rt import Re, basename, expanduser

HINT = Re(
    r"\b(?:ps|pgrep|env|printenv|export|set|declare|typeset|auth)\b|/proc/|\.claude\b|session-env|"
    r"CLAUDE_(?:ENV_FILE|CONFIG_DIR)|" + mask.SECRET_NAME, "I")
OPERATORS = Re(r"[;&|()<>]+")
OPERATOR = Re(r"\(\)|&>>?|<<<|<<|[<>]\(|<>|>>|>\||[<>]&|\|\||&&|\|&|[<>|;&()]")
ESCAPED = Re(r"\\.")
EXPANSION = Re(r"\$\{[^{}]*\}")
PLACE = Re(r"__SUBST(\d+)__")
OPENS = ("{", "if", "while", "until", "for", "case", "select")
CLOSES = ("}", "fi", "done", "esac")
LEADS = ("do", "then", "else", "elif", "!", "time")

SCREENS = Re(r"/dev/(?:std(?:out|err)|tty|fd/[12])")
PROC_FILE = Re(r"/proc/\S+/(cmdline|environ)")
SESSION_ENV = Re(r"(?:\S*[/=])?(?:\.claude|\$\{?CLAUDE_CONFIG_DIR\}?)/+(?:\./+)*([^\s/]+)(?:/\S*)?")
CLAUDE_HOME = Re(r"(?:\S*=)?(?:(?:~|\$HOME|\$\{HOME\})/+\.claude|\$\{?CLAUDE_CONFIG_DIR\}?)/\S*")
SESSION_ENV_TOOL = Re(r"/\.claude/+session-env(?:/|\Z)")
SESSION_ENV_VAR = Re(r"\$(?:CLAUDE_ENV_FILE\b|\{CLAUDE_ENV_FILE\})")
SECRET_VAR = Re(r"\$(?:(\w+)|\{(\w+)(?!\w|:?\+)[^}]*\})")
SECRET_WORD = Re(r"\w*" + mask.SECRET_NAME, "I")
# scripts that keep the names of `NAME=value` lines, and the first columns of a process listing, before its arguments
NAMES_ONLY = Re(r"s([/|,#])=\.\*\1\1g?")
FIRST_FIELD = Re(r"\s*\{\s*print\s+\$1\s*;?\s*\}\s*")
FIRST_FIELDS = Re(r"[^{};\n]*\{\s*print\s+\$[1-7](?:\s*,\s*\$[1-7])*\s*;?\s*\}\s*")
MARK = Re(r"<masked:(?:%s)>" % "|".join(mask.KINDS))
OWN_FILES = Re(r".*/tools/(?:team_tool|tests)/(?:.*/)?[^/]*(?:mask|leaks)[^/]*\.py")

SAYS = ("echo", "printf", "print")
# programs that print what they read, whole or in part
SHOWS = (
    "cat", "tac", "tee", "head", "tail", "cut", "sed", "awk", "gawk", "tr", "grep", "egrep", "fgrep", "rg", "rev", "fold",
    "sort", "uniq", "base64", "xxd", "od", "hexdump", "strings", "nl", "column", "jq", "less", "more", "paste")
READS = SHOWS + ("xargs", "perl", "dd", "cp", "bat")
# of these the first argument is a script or pattern, no file
SCRIPT_FIRST = ("sed", "awk", "gawk", "tr", "grep", "egrep", "fgrep", "rg", "jq", "perl")
COUNTS = ("wc", "md5sum", "sha1sum", "sha256sum", "sha512sum", "shasum", "cksum")
NO_READ = ("ls", "stat", "rm", "rmdir", "mkdir", "touch", "chmod", "du", "test", "[", "[[", "git", "tee", *SAYS)

PS_VALUES = "CGUgpqstu"
PS_BSD_VALUES = "Ukpqt"
PS_LONG_VALUES = (
    "--Group", "--User", "--cols", "--columns", "--group", "--lines", "--pid", "--ppid", "--quick-pid", "--rows",
    "--sid", "--sort", "--tty", "--user", "--width")
PS_ARGS = ("args", "cmd", "command")
# clusters whose `-u` finds no user `x`, so that ps reads them as the form without a dash
PS_BSD = Re(r"a?ux[aewx]*")

ARGUMENTS, ENVIRONMENT, VARIABLE, LOGIN, SESSION = "arguments", "environment", "variable", "login", "session"
REASON = "ai-dev-team guard (BASE-21): `{shown}` prints {what}, and a token in it would stay in the transcript. {fix}"
KINDS = {
    ARGUMENTS: (
        "the arguments of processes",
        "Use columns without arguments (`ps -eo pid,etime,comm`; `pgrep -f <pattern>` without `-a`), or send the "
        'listing through the mask: `{shown} | "{bin}/rule-checks.sh" mask`.'),
    ENVIRONMENT: (
        "a whole environment",
        "Print the one variable you need when it is no secret (`echo \"$LANG\"`), or only the names (`compgen -e`); "
        "`[ -n \"$NAME\" ]` tells whether a secret is set."),
    VARIABLE: (
        "a secret variable",
        "Use the variable inside the command that needs it. Evidence is `[ -n \"$NAME\" ]`, its length `${{#NAME}}` or "
        "a hash (`printf %s \"$NAME\" | sha256sum`)."),
    LOGIN: (
        "a login token",
        "Take it where it is used, `GH_TOKEN=$(gh auth token) <command>`, or pipe it into the program that reads it; "
        "`gh auth status` shows who is signed in."),
    SESSION: (
        "a session's environment file",
        "Those files hold tokens and no call reads them; `[ -n \"$NAME\" ]` tells whether a variable is set."),
}
MASKED_REASON = (
    "ai-dev-team guard (BASE-21): this call writes `{mark}` into {file}. That is the mask over a secret in a tool's "
    "output, not the file's text, so the real value would be lost. Leave that line out of the edit (change the lines "
    "around it), or have the command that fetches the value write it: `export NAME=$(…)`.")


class _Part:
    """A simple command, or a group of them; `host` is set on a `$(…)`: the command it stands in, which reads it as a
    file where `fed` is set."""

    def __init__(self, parent=None, group=False, captured=False, host=None, fed=False):
        self.parent, self.group, self.captured, self.host, self.fed = parent, group, captured, host, fed
        # the command or `$(…)` around it, past plain groups
        self.scope = parent.scope if parent and parent.group and not parent.captured else parent
        self.masked = []
        self.words = []
        self.reads = []
        self.here = []
        self.to_file = self.to_null = False
        self.next = None

    def redirect(self, op, fd, target):
        plain = shell._unmasked(target, False)
        if op == "<":
            self.reads.append(plain)
        elif op == "<<<":
            self.here.append(target)
        elif ">" in op and fd in ("", "1") and not (op == ">&" and shell.DESCRIPTOR.fullmatch(plain)):
            self.to_null = plain == "/dev/null"
            self.to_file = not SCREENS.fullmatch(plain)


def _filled(m):
    """An unquoted heredoc as a here-string of the secret variables in its text, which the shell fills in."""
    found = "".join("${%s}" % (var[1] or var[2]) for var in SECRET_VAR.finditer(ESCAPED.sub("", m.group(3))))
    return m.group() if not found else '<<< "%s" %s\n%s' % (found, m.group(2), shell.substitutions(m.group(3), True))


def _line(code):
    """(the command on one line with its quoting masked and `$(…)` numbered, the codes of those), or None."""
    if "<<" in code:
        code = shell.PLAIN_HEREDOC.sub(lambda m: m.group() if shell.SHELL_WORD.search(
            shell._line_head(code, m.start()) + m.group(2)) else _filled(m), code)
    code = shell.code_heredocs(shell.LINE_CONT.sub("", shell.plain_quotes(code, drop_comments=True)))
    flat, bodies = shell.split_substitutions(code)
    pieces = flat.split(" %s " % shell.SUBST)
    flat = pieces[0] + "".join("__SUBST%d__%s" % (i, piece) for i, piece in enumerate(pieces[1:]))
    line = shell._masked_line(flat)
    if line is None:
        return None
    return EXPANSION.sub(lambda m: OPERATORS.sub("_", m.group()), line), bodies


class _Reader:
    """Splits a command into its parts, each with what it pipes into and the group around it."""

    def __init__(self, assigned):
        self.assigned = assigned
        self.parts = []

    def read(self, code, outer=None, depth=0):
        found = _line(code) if depth < 7 else None
        if found is None:
            return
        line, bodies = found
        first = len(self.parts)
        self._split(shell._empty_arithmetic(line), outer)
        for part in self.parts[first:]:
            for word in part.masked + part.here:
                for i in map(int, PLACE.findall(word)):
                    if i < len(bodies):
                        self.read(bodies[i], _Part(group=True, captured=True, host=part), depth + 1)
                        bodies[i] = ""
            words = part.words = _program(self._words(part))
            if words and basename(words[0]) in shell.CODE_SHELLS:
                for inner in shell._shell_strings(words):
                    self.read(inner, part, depth + 1)
        for body in filter(None, bodies):
            self.read(body, _Part(group=True, captured=True), depth + 1)

    def _words(self, part):
        from .rules import fill_vars
        words = []
        for word in part.masked:
            plain = shell._unmasked(word, False)
            filled = fill_vars(plain, self.assigned) if "$" in word else plain
            words += [plain] if filled == plain else filled.split() or [plain]
        return words

    def _split(self, line, outer):
        groups, now, piped, wait = [(outer, None, "")], None, None, None

        def new(group=False, **more):
            nonlocal piped
            part = _Part(groups[-1][0], group, **more)
            if piped:
                piped.next, piped = part, None
            self.parts.append(part)
            return part

        at = 0
        for op in [*OPERATORS.finditer(line), None]:
            text = line[at:op.start() if op else len(line)]
            words = text.split()
            if wait and words:
                now.redirect(*wait, words.pop(0))
                wait = None
            while now is None and words:
                if words[0] in OPENS:
                    now = new(group=True)
                    groups.append((now, None, "{"))
                    now = new() if words[0] in ("for", "case", "select") else None
                    if now is None:
                        words.pop(0)
                elif words[0] in CLOSES:
                    words.pop(0)
                    now = groups.pop()[0] if len(groups) > 1 else new()
                elif words[0] == "function":
                    words = words[2:]
                elif words[0] in LEADS:
                    words.pop(0)
                else:
                    now = new()
            fd = words.pop() if op and words and text[-1:].isdigit() and words[-1].isdigit() and (
                op.group()[0] in "<>") else ""
            if words:
                now.masked += words
            if op is None:
                return
            at = op.end()
            for sign in OPERATOR.findall(op.group()):
                fed, wait = bool(wait) and wait[0] == "<" and sign == "<(", None
                if sign in ("<(", ">("):
                    now = now or new()
                    groups.append((_Part(group=True, captured=True, host=now, fed=fed), now, "("))
                    now = None
                elif sign == "(":
                    groups.append((new(group=True), None, "("))
                    now = None
                elif sign == ")" and groups[-1][2] == "(":
                    group, host, _ = groups.pop()
                    now = host or group
                elif sign in ("()", ")"):
                    # a function name or a pattern of `case` stands before it
                    now = None
                elif sign in ("|", "|&"):
                    piped, now = now, None
                elif sign in (";", "&", "&&", "||"):
                    if now:
                        piped = None
                    now = None
                else:
                    now = now or new()
                    wait = sign, fd


def _program(words):
    """The words from the program on, past wrappers, run-heavy.sh and xargs; `env` alone keeps its name."""
    if words[:1] == ["command"] and words[1:2] in (["-v"], ["-V"]):
        return []
    if words[:1] == ["builtin"]:
        return _program(words[1:])
    at = shell.command_at(words)
    if at >= len(words) and any(basename(word) == "env" for word in words):
        return ["env"] if not {"--help", "--version"} & set(words) else []
    words = words[at:] if at >= 0 else []
    if words and basename(words[0]) == shell.HEAVY_RUNNER:
        return _program(words[1:])
    if words and basename(words[0]) == "watch":
        at = 1
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in ("-n", "--interval", "-q", "--equexit") else 1
        return _program(" ".join(words[at:]).split())
    if words and basename(words[0]) == "xargs":
        shorts, longs = shell.JOB_RUNNERS["xargs"]
        at = 1
        while at < len(words) and words[at].startswith("-"):
            takes = words[at] in longs or (words[at][1:2] in tuple(shorts) and len(words[at]) == 2)
            at += 2 if takes else 1
        return _program(words[at:]) or words
    return words


def _after(part):
    """The commands that read the output of a part, also those after the groups around it."""
    while part:
        while part.next:
            part = part.next
            yield part
        part = part.parent if not (part.parent and part.parent.captured) else None


def _counts(part):
    """Whether a command prints only a number or nothing of what it reads."""
    name = basename(part.words[0]) if part.words else ""
    return name in COUNTS or (name in ("grep", "egrep", "fgrep", "rg") and any(
        re.fullmatch(r"-[a-zA-Z]*[cq][a-zA-Z]*|--count|--quiet|--silent", word) for word in part.words[1:]))


def _masks(part):
    words = [basename(word) for word in part.words]
    if words and words[0] in shell.CODE_SHELLS:
        words = words[1:]
    return words[:2] in (["rule-checks.sh", "mask"], ["tool", "mask"], ["run", "mask"])


def _cuts(part, kind, columns):
    """Whether a command keeps only the names of an environment, or the `columns` of a process listing before its
    arguments."""
    name, args = (basename(part.words[0]), part.words[1:]) if part.words else ("", [])
    if name in ("awk", "gawk"):
        if kind == ENVIRONMENT:
            return args[:1] == ["-F="] and len(args) == 2 and bool(FIRST_FIELD.fullmatch(args[1]))
        return columns and len(args) == 1 and bool(FIRST_FIELDS.fullmatch(args[0]))
    if kind != ENVIRONMENT:
        return False
    if name == "cut":
        return sorted(_letters(args, "bcdf")) == [("d", "="), ("f", "1")]
    return name == "sed" and len(args) == 1 and bool(NAMES_ONLY.fullmatch(args[0]))


def _hidden(part, kind, columns=False):
    """Whether nothing of a part's output reaches the screen: it is counted, thrown away, cut or masked."""
    return any(at.to_null or _counts(at) or (kind == ARGUMENTS and _masks(at)) or _cuts(at, kind, columns)
               for at in [part, *_after(part)])


def _printed(part):
    """Whether the output of a part reaches the screen as it is, not the program or variable that takes it."""
    while part:
        if part.to_file and "tee" not in part.words[:1]:
            return False
        if part.next:
            part = part.next
            if not part.words or basename(part.words[0]) not in SHOWS or _counts(part):
                return False
        elif part.parent and part.parent.captured:
            fed, part = part.parent.fed, part.parent.host
            if not part or not part.words or basename(part.words[0]) not in (SHOWS if part.here or fed else SAYS):
                return False
            if "-v" in part.words[1:2]:
                return False
        else:
            part = part.parent
    return True


def _letters(args, values):
    """(letter, its value or None) of the options in short clusters."""
    i = 0
    while i < len(args):
        word = args[i]
        i += 1
        if word[:1] != "-" or word[1:2] in ("", "-"):
            continue
        for j, letter in enumerate(word[1:], 2):
            if letter in values:
                yield letter, word[j:] or "".join(args[i:i + 1])
                i += not word[j:]
                break
            yield letter, None


def _ps_shows(args):
    """What `ps` with these arguments prints of a process beside its name: ARGUMENTS, ENVIRONMENT or None."""
    columns, full, env = [], False, False
    dashed = any(word.startswith("-") for word in args)
    i = 0
    while i < len(args):
        word = args[i]
        following = args[i + 1] if i + 1 < len(args) else ""
        i += 1
        if word.startswith("--"):
            name, given, value = word.partition("=")
            if name in ("--help", "--version"):
                return None
            if name == "--format":
                columns.append(value if given else following)
            i += not given and (name == "--format" or name in PS_LONG_VALUES)
            continue
        letters = word.lstrip("-")
        bsd = not word.startswith("-") or bool(PS_BSD.fullmatch(letters))
        if not letters[:1].isalpha():
            # `ps <pid>`
            full = full or not dashed
            continue
        full = full or bsd
        for j, letter in enumerate(letters, 1):
            rest = letters[j:]
            if letter in "oO" or letter in (PS_BSD_VALUES if bsd else PS_VALUES):
                if letter == "o" or letter == "O":
                    columns.append(rest or following)
                i += not rest
                break
            full = full or letter in "fFx"
            env = env or letter == ("e" if bsd else "E")
    if columns:
        named = re.split(r"[\s,]+", ",".join(columns).lower())
        full = any(re.split("[=:]", column)[0] in PS_ARGS + ("%a",) for column in named)
    return (ENVIRONMENT if env else ARGUMENTS) if full or (env and not columns) else None


def _files(name, args):
    """The arguments of a program that can be files: without the script or pattern of a `sed` or `grep`."""
    if name not in SCRIPT_FIRST:
        return args
    plain, given, skip = [], False, False
    for arg in args:
        if skip or re.match(r"--(?:regexp|file|expression)=", arg):
            given, skip = True, False
        elif re.fullmatch(r"-[a-zA-Z]*[ef]|--(?:regexp|file|expression)", arg):
            skip = True
        elif not arg.startswith("-"):
            plain.append(arg)
    return plain[not given:]


def _session_file(word, folder):
    """Whether a path leads into the session environments; `folder`: the one the command changed to."""
    if folder and word[:1] not in tuple("~/$"):
        word = folder.rstrip("/") + "/" + word
    home = expanduser("~").rstrip("/")
    word = word.replace(home + "/", "~/") if home else word
    found = SESSION_ENV.fullmatch(word)
    # a pattern in a project's own `.claude` means other files
    named = found and (found[1] == "session-env" or (
        CLAUDE_HOME.fullmatch(word) and fnmatch.fnmatchcase("session-env", found[1])))
    return bool(named or SESSION_ENV_VAR.search(word))


def _with_folders(parts):
    """(command, the folder the last `cd` before it changed to); a nested command starts in the folder of its host."""
    now, folders = {}, {}
    for part in parts:
        scope = part.scope
        if scope not in now:
            now[scope] = folders.get(scope and (scope.host if scope.captured else scope), "")
        folders[part] = now[scope]
        yield part, now[scope]
        if part.words[:1] in (["cd"], ["pushd"]):
            now[scope] = part.words[-1] if len(part.words) > 1 else "~"


def _secret_in(word):
    """The secret variable a masked word expands, else None."""
    for m in SECRET_VAR.finditer(word):
        if SECRET_WORD.fullmatch(m[1] or m[2]):
            return "$" + (m[1] or m[2])
    return None


def _listing(name, args):
    """(what a command that lists processes or variables prints, how it is shown) or None."""
    plain = [arg for arg in args if not arg.startswith("-")]
    if name == "ps":
        kind = _ps_shows(args)
        return (kind, " ".join(["ps", *args])) if kind else None
    if name == "pgrep":
        full = "--list-full" in args or any(letter == "a" for letter, _ in _letters(args, "FGOPUdgrstu"))
        shown = [arg for arg in args if arg.startswith("-")]
        return (ARGUMENTS, " ".join(["pgrep", *shown, "…"])) if full else None
    if name == "env" or (name == "printenv" and not plain and not {"--help", "--version"} & set(args)):
        return ENVIRONMENT, name
    if (name == "set" and not args) or (name in ("export", "declare", "typeset") and not plain and not any(
            re.fullmatch(r"-[a-zA-Z]*[aAfF][a-zA-Z]*", arg) for arg in args)):
        return ENVIRONMENT, " ".join([name, *args])
    return None


def _judged(part, folder):
    """(kind, what to show) of a simple command that prints a secret, else None."""
    words = part.words
    name, args = (basename(words[0]), words[1:]) if words else ("", [])
    listing = _listing(name, args)
    for path in part.reads + (_files(name, args) if name in READS else []):
        found = PROC_FILE.fullmatch(path.partition("=")[2] if name == "dd" else path)
        if found:
            listing = (ARGUMENTS if found[1] == "cmdline" else ENVIRONMENT), "%s %s" % (name, path)
    if listing:
        columns = name == "ps" and not any(re.match(r"-?[a-zA-Z]*[oO]|--format", arg) for arg in args)
        return None if _hidden(part, listing[0], columns) else listing
    if name not in NO_READ and not (name == "find" and not set(shell.FIND_RUNS) & set(args)):
        for word in part.reads + _files(name, args):
            if _session_file(word, folder):
                return SESSION, "%s %s" % (name, word)
    secret = None
    if name in SAYS and args[:1] != ["-v"]:
        secret = next(filter(None, map(_secret_in, part.masked)), None)
    elif name in SHOWS and part.here:
        secret = next(filter(None, map(_secret_in, part.here)), None)
    elif name == "printenv" or (name in ("declare", "typeset") and "-p" in args):
        secret = next((arg for arg in args if SECRET_WORD.fullmatch(arg)), None)
    if secret and _printed(part):
        return VARIABLE, "%s %s" % (name, secret)
    if name == "gh" and "--help" not in args and (
            args[:2] == ["auth", "token"] or (args[:2] == ["auth", "status"] and any(
                arg == "--show-token" or re.fullmatch("-[a-z]*t[a-z]*", arg) for arg in args))) and _printed(part):
        return LOGIN, " ".join(["gh", *args[:2]])
    return None


def shell_leak(command):
    """(kind, what to show) of the first part of a Bash command that prints a secret, else None."""
    from .rules import assignments
    if not HINT.search(command):
        return None
    reader = _Reader(assignments(shell.code_heredocs(command)))
    reader.read(command)
    return next(filter(None, (_judged(part, folder) for part, folder in _with_folders(reader.parts))), None)


def leak_reason(found, team_bin):
    kind, shown = found
    what, fix = KINDS[kind]
    shown = mask.text(shown).replace("`", "'")[:120]
    return REASON.format(shown=shown, what=what, fix=fix.format(shown=shown, bin=team_bin))


def leak_denied(data, team_bin):
    """The deny text for a call that would print a secret, else None."""
    from .rules import command_of, joined_fields, tool_input
    tool = data.get("tool_name")
    if tool == "Bash":
        found = shell_leak(command_of(data))
        return leak_reason(found, team_bin) if found else None
    path = joined_fields(tool_input(data), "file_path", "path")
    return leak_reason((SESSION, tool), team_bin) if tool in ("Read", "Grep") and SESSION_ENV_TOOL.search(path) else None


def masked_write_denied(data):
    """The deny text for a call that writes a masked value into a file that is no Markdown, else None."""
    from . import rules
    tool = data.get("tool_name")
    if tool == "Bash":
        command = rules.command_of(data)
        mark = MARK.search(command)
        if not mark:
            return None
        files = rules.command_writes(command, rules.cwd_or(data), rules.assignments(command))
        if rules.inline_code_writes(command):
            files += rules.CODE_PATH.findall(command) or ["a file"]
    else:
        target = rules.tool_target(data)
        if not target:
            return None
        if tool == "Write":
            pairs = [(rules.current_text(target), str(rules.tool_input(data).get("content") or ""))]
        elif tool == "NotebookEdit":
            pairs = [("", str(rules.tool_input(data).get("new_source") or ""))]
        else:
            pairs = [(str(edit.get("old_string") or ""), str(edit.get("new_string") or ""))
                     for edit in rules.edits_of(data)]
        mark = next((MARK.search(new) for old, new in pairs if len(MARK.findall(new)) > len(MARK.findall(old))), None)
        files = [target]
    files = [file for file in files if not (
        file.endswith((".md", ".mdx")) or file.startswith("/dev/") or OWN_FILES.fullmatch(file))]
    return MASKED_REASON.format(mark=mark.group(), file=files[0]) if mark and files else None
