"""Helpers of the test_scripts2_*.py files, over scripts_support."""
import os
import unittest

import scripts_support as support
from scripts_support import epoch, put, wait_until  # noqa: F401

REFS = str(support.refs())
out_of = support.text
err_of = support.err


def executable(path, body):
    put(path, body)
    os.chmod(path, 0o755)


def with_env(command, env):
    """Applies {name: value}; None takes the variable away."""
    for key, value in (env or {}).items():
        if value is None:
            command.env_remove(key)
        else:
            command.env(key, value)
    return command


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = support.Tmp()
        self.t = str(self.tmp.path())

    def script(self, name, args, cwd=None, env=None, timeout=600):
        command = support.script(name).args(args)
        if cwd:
            command.current_dir(cwd)
        return with_env(command, env).output(timeout=timeout)

    def run_cmd(self, argv, cwd=None, env=None, timeout=600):
        command = support.cmd(argv[0]).args(argv[1:])
        if cwd:
            command.current_dir(cwd)
        return with_env(command, env).output(timeout=timeout)

    def popen(self, argv, cwd=None, env=None, **streams):
        command = support.cmd(argv[0]).args(argv[1:])
        if cwd:
            command.current_dir(cwd)
        return with_env(command, env).spawn(**streams)

    def git(self, folder, *args):
        support.git(folder, list(args))
