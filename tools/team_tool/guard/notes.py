"""Text in a team note that is not the writer's own: a string of the product's language files and captured output."""

import os
import time
from collections import deque

from .rt import Re, basename
from .session import plain_words

LANGUAGE_NAMES = frozenset((
    "locale", "locales", "lang", "langs", "language", "languages", "i18n", "l10n", "translation", "translations",
    "intl", "messages",
))
LANGUAGE_FILES = frozenset(("arb", "po", "pot", "xlf", "xliff", "strings", "xcstrings", "resx", "ftl"))
TEXT_FILES = frozenset((
    "json", "json5", "js", "ts", "mjs", "cjs", "php", "yml", "yaml", "ini", "properties", "xml", "toml", "py", "rb",
    "neon", "csv",
))
SKIPPED = frozenset(("node_modules", "vendor", "target", "dist", "build", "out", "coverage"))
MAX_ENTRIES = 20_000
MAX_FILE = 2 << 20
MAX_BYTES = 32 << 20
MAX_TIME = 0.8

_ESCAPES = Re(r"(?:\\u[0-9a-fA-F]{4})+")


def _is_language_name(name):
    return name in LANGUAGE_NAMES or name.startswith("values-") or name.endswith(".lproj")


def _unescaped(text):
    """`text` with its `\\uXXXX` escapes, pairs included, as the characters they stand for."""
    return _ESCAPES.sub(
        lambda m: bytes.fromhex(m.group().replace("\\u", "")).decode("utf-16-be", "replace"), text
    )


def _is_language_file(name, in_language_folder):
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if ext in LANGUAGE_FILES:
        return True
    # Android keeps the default language in a plain `values/strings.xml`
    named = in_language_folder or name == "strings.xml" or _is_language_name(stem.partition(".")[0])
    return named and ext in TEXT_FILES


def _entries(folder):
    """The entries of a folder up to the first that cannot be read; none when the folder itself cannot be."""
    try:
        with os.scandir(folder) as found:
            yield from found
    except (OSError, ValueError):
        return


def language_texts(roots):
    """The text of the language files under `roots`, as many as the budget allows, shallow folders first."""
    until = time.monotonic() + MAX_TIME
    seen = read = 0
    out = []
    folders = deque((root, False) for root in roots)
    while folders:
        folder, language = folders.popleft()
        for entry in _entries(folder):
            seen += 1
            if seen > MAX_ENTRIES or time.monotonic() > until:
                return out
            name = entry.name.lower()
            try:
                if entry.is_dir(follow_symlinks=False):
                    if not name.startswith(".") and name not in SKIPPED:
                        folders.append((entry.path, language or _is_language_name(name)))
                    continue
                if not entry.is_file(follow_symlinks=False) or not _is_language_file(name, language):
                    continue
                size = entry.stat(follow_symlinks=False).st_size
                if size > MAX_FILE or read + size > MAX_BYTES:
                    continue
                read += size
                with open(entry.path, "rb") as fh:
                    out.append(_unescaped(fh.read().decode("utf-8", "replace")))
            except OSError:
                continue
    return out


# developer and verifier notes; never a board, spec, decision or memory file
ROLE_NOTE = Re(r"(?:04_dev_|05_|(?:\d\d_)?(?:verify|review|qc)[_.-])[^/]*\.md$")


def is_role_note(path):
    return "/memory/" not in path and bool(ROLE_NOTE.match(basename(path)))


def output_lines(lines):
    """For each line in a closed ```output block, the line above the block; None for the others."""
    out = [None] * len(lines)
    start = None
    header = above = ""
    for i, line in enumerate(lines):
        text = line.strip()
        if start is not None and text == "```":
            out[start + 1:i] = [header] * (i - start - 1)
            start = None
        elif start is None and text == "```output":
            start, header = i, above
        above = text or above
    return out


# words given to the user as said or written, up to the `:` or quote before them; a bare `user:` is also a log line
SAID_BY_USER = Re(
    r"(?:\b(?:user|người dùng)\s+(?:(?:has|had|just|đã|vừa)\s+)?"
    r"(?:said|says|asked|asks|wrote|writes|typed|replied|answered|nói|viết|gõ|hỏi|nhắn|trả lời|yêu cầu)"
    r"|\buser['’]s\s+(?:(?:own|exact|first|last)\s+)?(?:words|message|request|prompt|reply|answer)"
    r"|\b(?:said|asked|written|typed)\s+by\s+the\s+user|(?:REQ|USER)-\d+\s*\(user\)|\(user,[^)]*\))"
    r"[\s*_,]*(?:\([^)]*\)[\s*_]*)?[:\"“«`]",
    "I",
)

# a heading that gives the words under it to the user; as captured output the same line can be a log
USER_HEADING = Re(
    r"^[\s\-*>#_]*(?:(?:the\s+)?user\s+(?:request|message|prompt|\(verbatim\)"
    r"|(?:said|wrote|asked|told)\s+(?:this|that|us|me))"
    r"|(?:request|message|prompt|relayed)\s+from\s+the\s+user|USER-\d+)[\s*_]*:",
    "I",
)


def _said_by_user(line):
    # past the last `)` every `(` would read on to the end
    end = line.rfind(")") + 1
    return SAID_BY_USER.search(line[:end] + line[end:].replace("(", "\0"))


def users_words(line, above, typed):
    """Why a captured line is still refused as the user's words, else None: the line, or the one above its block, says
    so, or four words in a row (all of a shorter line), a non-English one among them, stand in what the user typed."""
    from .rules import USER_ENTRY

    heading = above + ":"
    if (USER_ENTRY.match(line) or _said_by_user(line) or _said_by_user(heading) or USER_HEADING.search(heading)):
        return "the note gives these words to the user"
    if typed is None:
        return "captured output, but the session's transcript cannot be read to check the user did not type it"
    words = plain_words(line)
    typed = f" {typed} "
    size = min(max(len(words), 1), 4)
    for at in range(len(words) - size + 1):
        run = " ".join(words[at:at + size])
        if not run.isascii() and f" {run} " in typed:
            return "the user typed these words in this session"
    return None
