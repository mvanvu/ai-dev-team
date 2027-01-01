"""`review-groups` (dev-team Phase 5): reads a `git diff -M` on stdin and splits one too large for a single verifier into
groups of paths, each a run of neighbouring modules.
"""
import json
import re
import sys

# Bytes of diff in one group (~70k tokens): with callers and contracts, a much larger one takes its verifier past the
# hand-over point of COST-16 before it is done.
LIMIT = 250_000
WARN_AT = 300_000
MAX_GROUPS = 12
# A rough model of a verifier's input-equivalent tokens (a cache read counts a tenth) over ~65 turns: a share for the
# skill, brief and spec, and one per byte of diff (3.6 bytes a token, written once, then re-read).
COST_PER_AGENT = 230_000.0
COST_PER_BYTE = 1.25

LOCKS = (".lock", "-lock.json", "-lock.yaml", ".lockb", "go.sum")
LINE = re.compile(rb"[^\n]*\n|[^\n]+")
ESCAPE = re.compile(rb"\\([0-7]{1,3}|.|\Z)", re.DOTALL)
ESCAPED = {b"a": b"\a", b"b": b"\b", b"t": b"\t", b"n": b"\n", b"v": b"\v", b"f": b"\f", b"r": b"\r", b"": b"\\"}


class Change:
    def __init__(self, path):
        self.path = path
        self.old = None
        self.bytes = 0


class Unit:
    """Neighbouring files that stay in one group."""

    def __init__(self, files, size):
        self.files = files
        self.bytes = size


def is_lock(path):
    return path.rsplit("/", 1)[-1].endswith(LOCKS)


def unquote(name):
    """A path as git prints it: one with a quote, backslash or control character is quoted with C escapes."""

    def plain(match):
        said = match.group(1)
        if said[:1].isdigit() and said[:1] < b"8":
            return bytes([int(said, 8) & 255])
        return ESCAPED.get(said, said)

    if len(name) > 1 and name.startswith(b'"') and name.endswith(b'"'):
        name = ESCAPE.sub(plain, name[1:-1])
    return name.decode("utf-8", "replace")


def changes(diff):
    """The changed files with their bytes of diff; a lock file counts as nothing, since nobody reads it line by line."""
    out = []
    for line in LINE.findall(diff.encode("utf-8")):
        text = line.rstrip(b"\n")
        if text.startswith(b"diff --git "):
            # `a/<path> b/<path>`; the two differ only in a rename, whose own lines follow
            names = text[len(b"diff --git "):]
            half = names[: len(names) // 2]
            try:
                half.decode("utf-8")
            except UnicodeDecodeError:
                half = names
            path = unquote(half)
            out.append(Change(path[2:] if path.startswith("a/") else path))
        if not out:
            continue
        change = out[-1]
        if text.startswith(b"rename from "):
            change.old = unquote(text[len(b"rename from "):])
        elif text.startswith(b"rename to "):
            change.path = unquote(text[len(b"rename to "):])
        change.bytes += len(line)
    for change in out:
        if is_lock(change.path):
            change.bytes = 0
    return out


def first_entry(folder, files):
    """The entry of `folder` that holds the first of `files` (sorted, all inside it), and how many of them it holds."""
    path = files[0][0]
    end = path.find("/", len(folder) + 1 if folder else 0)
    if end < 0:
        return path, 1
    inside = path[: end + 1]
    count = next((n for n, (name, _) in enumerate(files) if not name.startswith(inside)), len(files))
    return path[:end], count


def units(folder, files, out):
    """Each directory whole when it fits one verifier, else its parts."""
    while files:
        entry, count = first_entry(folder, files)
        own, files = files[:count], files[count:]
        size = sum(size for _, size in own)
        if size > LIMIT and entry != own[0][0]:
            units(entry, own, out)
        else:
            out.append(Unit(count, size))


def pack(parts, cap):
    """The group number of each unit."""
    group = used = 0
    numbers = []
    for unit in parts:
        if used > 0 and used + unit.bytes > cap:
            group += 1
            used = 0
        used += unit.bytes
        numbers.append(group)
    return numbers


def cover(folder, files, out):
    """The shortest paths that hold every changed file of a group and none of another group."""
    while files:
        entry, count = first_entry(folder, files)
        own, files = files[:count], files[count:]
        if all(group == own[0][1] for _, group in own):
            out[own[0][1]].append(entry)
        else:
            cover(entry, own, out)


def review_groups():
    try:
        raw = sys.stdin.buffer.read()
    except OSError:
        return 2
    changed = changes(raw.decode("utf-8", "replace"))
    sizes = {}
    for change in changed:
        sizes[change.path] = sizes.get(change.path, 0) + change.bytes
    files = sorted(sizes.items())
    total = sum(sizes.values())
    parts = []
    units("", files, parts)
    cap = LIMIT
    numbers = pack(parts, cap)
    while numbers and numbers[-1] >= MAX_GROUPS:
        cap += cap // 20
        numbers = pack(parts, cap)
    count = numbers[-1] + 1 if numbers else 1
    size = [0] * count
    held = [0] * count
    owner = {}
    names = iter(files)
    for unit, group in zip(parts, numbers):
        size[group] += unit.bytes
        held[group] += unit.files
        for _ in range(unit.files):
            owner[next(names)[0]] = group
    about = f"{total // 1000} KB of diff in {len(files)} file(s)"
    if count < 2:
        print(f"review-groups: 1 group, {about}: pass no `groups`")
    else:
        # git shows a rename as one only to a reader whose paths hold both names
        for change in changed:
            if change.old is not None:
                owner.setdefault(change.old, owner[change.path])
        paths = [[] for _ in range(count)]
        cover("", sorted(owner.items()), paths)
        rows = [{"paths": paths[i], "files": held[i], "kb": size[i] // 1000} for i in range(count)]
        print(f"review-groups: {count} groups, {about}")
        print(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    largest = max(size)
    if largest > WARN_AT:
        print(
            f"review-groups: WARNING: up to {largest // 1000} KB for one verifier, meant for about {LIMIT // 1000} KB: name "
            "generated and data files in the scope as not to be read, and expect files in `notReviewed`"
        )
    cost = count * COST_PER_AGENT + total * COST_PER_BYTE
    print(
        f"cost: an estimate of {cost / 1e6:.1f}M input-equivalent tokens per dimension ({count} "
        f"verifier{'' if count == 1 else 's'}), before follow-ups and the checks of its findings"
    )
    return 0
