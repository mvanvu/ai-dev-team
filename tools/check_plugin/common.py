"""What the checks share: the problem list, file reading, program runs and scratch folders."""
import contextlib
import os
import shutil
import subprocess
import tempfile
from collections import namedtuple
from pathlib import Path

from team_tool.programs import program

Out = namedtuple("Out", "code stdout stderr")


class Checker:
    def __init__(self, root):
        self.root = root
        self.problems = []

    def rel(self, path):
        text = str(path)
        prefix = str(self.root) + os.sep
        return text[len(prefix):] if text.startswith(prefix) else text

    def problem(self, path, message):
        self.problems.append("%s: %s" % (self.rel(path), message))

    def skills(self):
        return self.root / "skills"

    def tools_dir(self):
        return self.skills() / "project-profiling" / "references"


def read(path):
    """The text of a file, empty for one that is missing or not UTF-8."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return ""


def walk(folder):
    """Every file under `folder`, at any depth, in no particular order; linked folders are not entered."""
    out = []
    for base, _, names in os.walk(str(folder)):
        out.extend(folder.__class__(base) / name for name in names if os.path.isfile(os.path.join(base, name)))
    return out


def text_of(data):
    return (data or b"").decode("utf-8", "replace")


def output(args, cwd=None, env=None, timeout=None):
    """Runs a program named by args[0]; a program that cannot start or outlives `timeout` seconds gives exit -1."""
    try:
        args = [str(a) for a in args]
        if not os.path.isabs(args[0]):
            args[0] = program(args[0])
        done = subprocess.run(args, cwd=None if cwd is None else str(cwd), env=env, timeout=timeout,
                              stdin=subprocess.DEVNULL, capture_output=True)
    except subprocess.TimeoutExpired as late:
        return Out(-1, text_of(late.stdout), text_of(late.stderr))
    except OSError as error:
        return Out(-1, "", str(error))
    return Out(done.returncode if done.returncode >= 0 else -1, text_of(done.stdout), text_of(done.stderr))


@contextlib.contextmanager
def temp_dir():
    folder = tempfile.mkdtemp(prefix="check-plugin-")
    try:
        yield Path(os.path.realpath(folder))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def lines_of(text):
    """Lines split at newlines only, without the carriage return before one."""
    parts = text.split("\n")
    if parts[-1] == "":
        parts.pop()
    return [p[:-1] if p.endswith("\r") else p for p in parts]
