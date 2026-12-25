"""The tokens of a shell line, operators as tokens of their own."""

import shlex

from .rt import Re

_QUOTED = Re(r"['\"\\#]")
_WORD = Re(r"[;&|()<>]+|[^ \t\r\n;&|()<>]+")


def split(line):
    """The tokens of `line`, or None on an unclosed quote or a trailing backslash."""
    # `shlex` takes 0.1 ms to start: too much for a script of many short lines
    if not _QUOTED.search(line):
        return _WORD.findall(line)
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return None
