"""COST-23 (`fan-out`): shell scripts that start jobs side by side, read the way the guard's BASE-14 check reads a
command, but with every program after `xargs -P` / `parallel` counted, not scripts alone. BASE-29 (`user-chrome`):
scripts that start a server on the user's own Chrome.
"""
import os
import re
import sys

from ..guard import shell
from ..guard.rt import Fail
from ..programs import say
from . import Exit

SKIPPED = re.compile(r"node_modules|\.git|target|target-.*")
SHELL_SHEBANG = re.compile(rb"#!.*[/ ](?:ba|z|da|k)?sh(?:\s|$)")
# an extensionless file larger than this is a program, not a script
SCRIPT_MAX = 200_000


def hits(text):
    for line, statement in shell.statements(text.replace("\r\n", "\n")):
        # the newline keeps the `&&` a statement ends with whole where its `$(` closes only later
        found = shell.side_by_side(shell.code_heredocs(shell.strip_data(statement + "\n")), any_program=True)
        if found:
            yield line, " ".join(statement.split())[:160]


def _scripts(folder):
    for at, folders, names in os.walk(folder):
        folders[:] = sorted(name for name in folders if not SKIPPED.fullmatch(name))
        for name in sorted(names):
            path = os.path.join(at, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            if name.endswith((".sh", ".bash")) or ("." not in name and os.path.getsize(path) <= SCRIPT_MAX):
                yield path


def fan_out(args):
    """Prints `COST-23 <file>:<line>: <text>` per place; a file given by name is read whatever it is called."""
    unread = found = False
    for given in args:
        if not os.path.exists(given):
            print("fan-out: no such file or folder: " + given, file=sys.stderr)
            unread = True
            continue
        whole = os.path.isfile(given)
        for path in [given] if whole else _scripts(given):
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:
                print("fan-out: cannot read " + path, file=sys.stderr)
                unread = True
                continue
            if not whole and "." not in os.path.basename(path) and not SHELL_SHEBANG.match(data):
                continue
            try:
                for line, text in hits(data.decode("utf-8", "surrogateescape")):
                    found = True
                    say("COST-23 %s:%d: %s" % (path, line, text))
            except Fail:
                print("fan-out: the quotes of %s do not pair; read it by eye" % path, file=sys.stderr)
                unread = True
    if found or unread:
        raise Exit(1 if found else 64)
    say("COST-23 ok")


def user_chrome(folders):
    """Prints `BASE-29 <file>: <start>` per script in the folders that starts, or may start, such a server."""
    from ..guard import drivers
    found = unread = False
    for folder in folders:
        for at, inner, names in os.walk(folder):
            inner[:] = sorted(name for name in inner if not SKIPPED.fullmatch(name))
            for name in sorted(names):
                path = os.path.join(at, name)
                if not name.endswith((".mjs", ".cjs", ".js", ".ts", ".py", ".sh", ".bash")) or not os.path.isfile(path):
                    continue
                try:
                    with open(path, encoding="utf-8", errors="surrogateescape") as f:
                        starts = drivers.starts_in(name, f.read(drivers.MAX_READ), loose=True)
                except (OSError, Fail):
                    print("raw-tabs: cannot read %s; read it by eye" % path, file=sys.stderr)
                    unread = True
                    continue
                for start in starts:
                    found = True
                    say("BASE-29 %s: %s" % (path, " ".join(start.split())[:160]))
    if found or unread:
        raise Exit(1 if found else 64)
    say("BASE-29 ok")
