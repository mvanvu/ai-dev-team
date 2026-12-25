"""`golden-diff`: compares changed golden / snapshot images with their base version (GOLDEN-1), or built screenshots
with their design-source references (`--pair`). Reads and writes PNG itself; see `HELP` for the contract.

An image is kept as rows of RGBA bytes, and the work is done on whole rows: a loop over the pixels of a screenshot
takes seconds.
"""
import argparse
import fnmatch
import os
import re
import struct
import subprocess
import sys
import zlib
from collections import namedtuple
from functools import lru_cache
from itertools import zip_longest

from .programs import program, say
from .snippets.lint import is_word

USAGE = """golden-diff [-h] [--base BASE] [--out OUT] [--expect-unchanged EXPECT_UNCHANGED]
                   [--pair REFERENCE_DIR] [--pair-map FILE] [paths ...]"""

HELP = """\
Compare changed golden / snapshot images with their base version (GOLDEN-1).

Usage (from the project root):
  $TEAM_BIN/tool golden-diff --base <rev> [--out <dir>] [--expect-unchanged <glob>]... [--] [paths...]
  $TEAM_BIN/tool golden-diff --pair <reference_dir> [--pair-map <file>] [--out <dir>] <build_dir>

Without paths, every changed *.png between <rev> and the working tree is compared. For each image it
prints the share of changed pixels, whether the size changed, and the bounding box of the change. Images
are grouped by screen (the file name without its size / theme / scale suffixes); each group gets one
contact sheet in <out> (default .ai-dev-team/workspace/qa-artifacts/golden-diff/) with one row per image:
old | new | changed pixels in red. The reviewer opens every sheet and the full-size pair of each image
the summary flags.

Flags in the summary:
  UNEXPECTED  an image matching --expect-unchanged changed (print layouts, other apps' screens)
  SIZE        the image size changed (layout moved, not only colour or shape)
  OUTLIER     its changed share is far above the median of its group (one state differs from its siblings)
  NEW / GONE  the image did not exist at <rev> / no longer exists
  SKIP        the image could not be read (interlaced, below 8 bits per channel, a broken file); counts as flagged

Reads 8-bit and 16-bit non-interlaced PNGs (16-bit compared on the high byte).
Exit: 0 nothing flagged, 1 flags found, 2 bad arguments, 64 usage error.

Pair mode (--pair): compares built screenshots (<build_dir>) with reference images (<reference_dir>: the
approved design-source screenshots). Files are matched by file-name stem, or by a --pair-map file
with one `build_stem reference_stem` per line (blank lines and # comments ignored; unmapped stems still match
by name). Each pair gets one row on its screen's contact sheet in <out> (default
.ai-dev-team/workspace/qa-artifacts/golden-pair/): reference left, build right, both scaled to the same
height (nearest neighbour). For each pair it prints both names, both sizes and a coarse difference score (mean
absolute difference in percent after scaling both to 64 px high, greyscale; 0 = same, a high score means look
first), then the unmatched files of both sides. Pair mode never decides pass or fail: the reviewer opens the
sheets. PNG only: JPEG and WebP files are listed as SKIP.
Exit: 0, or 64 when a directory is missing or empty or the map cannot be read.
"""

THUMB = 220
PAIR_HEIGHT = 640
PAIR_MAX_WIDTH = 900
SCORE_HEIGHT = 64
GAP = 6

WHITE = b"\xff\xff\xff"
NO_IMAGE = b"\xeb\xeb\xeb"
CHANGED = b"\xdc\x1e\x1e"
UNCHANGED = b"\xfa\xfa\xfa"
NO_MASK = b"\xc8\x00\x00"

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}

# The two filters that need a loop over the bytes are the slow part. Grey parts have equal channels, and a new image
# repeats most rows of the old one: this keeps every channel row of one large screenshot for the next.
ROWS_KEPT = 8192

# What stands between two of the separators `_`, `.` and `-`; a number in a suffix can hold dots itself.
SUFFIX = re.compile(r"light|dark|\d+x\d+|\d{3,4}|x?\dx?|(scale|ts)\d+|phone|tablet|desktop", re.IGNORECASE)
WHOLE = re.compile(r"x?\d", re.IGNORECASE)
FRACTION = re.compile(r"\d+x?", re.IGNORECASE)
DOTTED = re.compile(r"(scale|ts)\d*", re.IGNORECASE)
DIGITS = re.compile(r"\d*")

# `rows` holds the RGBA bytes of each row.
Image = namedtuple("Image", "width height rows")


class Unfilter:
    """Undoes the filters of PNG rows of `stride` bytes, whose pixels are `bpp` bytes wide."""

    def __init__(self, stride, bpp):
        self.stride = stride
        self.bpp = bpp
        self.low = int.from_bytes(b"\x7f" * stride, "little")
        self.high = int.from_bytes(b"\x80" * stride, "little")
        self.all = self.low | self.high

    def row(self, kind, line, above):
        if kind == 1:
            return self.sub(line)
        # without a rest, Paeth takes the byte above all along the row
        if kind == 2 or (kind == 4 and line.count(0) == self.stride):
            return self.up(line, above)
        if kind == 3:
            return self.by_channel(self.average, line, above)
        if kind == 4:
            return self.by_channel(self.paeth, line, above)
        return line

    def add(self, a, b):
        """The sums of the byte pairs of two rows, without a carry into the next byte."""
        return ((a & self.low) + (b & self.low)) ^ ((a ^ b) & self.high)

    def up(self, line, above):
        total = self.add(int.from_bytes(line, "little"), int.from_bytes(above, "little"))
        return total.to_bytes(self.stride, "little")

    def sub(self, line):
        """Each pixel is the sum of all up to it: adding the row to itself, moved by 1, 2, 4... pixels, gives that."""
        total = int.from_bytes(line, "little")
        moved = self.bpp
        while moved < self.stride:
            total = self.add(total, (total << (8 * moved)) & self.all)
            moved *= 2
        return total.to_bytes(self.stride, "little")

    def by_channel(self, undo, line, above):
        out = bytearray(self.stride)
        for k in range(self.bpp):
            out[k::self.bpp] = undo(line[k::self.bpp], above[k::self.bpp])
        return bytes(out)

    @staticmethod
    @lru_cache(maxsize=ROWS_KEPT)
    def average(line, above):
        left = 0
        return bytes([left := (value + ((left + up) >> 1)) & 255 for value, up in zip(line, above)])

    @staticmethod
    @lru_cache(maxsize=ROWS_KEPT)
    def paeth(line, above):
        """Adds the neighbour nearest to `left + up - corner`; on a tie left goes before up, up before the corner."""
        out = []
        left = corner = 0
        for value, up in zip(line, above):
            if up == corner:
                near = left
            elif left == corner:
                near = up
            elif up > corner:
                if left > corner:
                    near = left if left > up else up
                else:
                    near = left if 2 * up + left <= 3 * corner else up if up + 2 * left >= 3 * corner else corner
            elif left < corner:
                near = left if left < up else up
            else:
                near = left if 2 * up + left >= 3 * corner else up if up + 2 * left <= 3 * corner else corner
            corner = up
            left = (value + near) & 255
            out.append(left)
        return bytes(out)


def to_rgba(line, width, color, sample, palette):
    """The RGBA bytes of an unfiltered row; `sample` is the bytes of a sample, of which the first one counts."""
    if color == 6 and sample == 1:
        return line
    step = CHANNELS[color] * sample
    out = bytearray(b"\xff" * (4 * width))
    if color == 3:
        index = line[::step]
        used, tables = palette
        if index.translate(None, used):
            raise ValueError("palette index out of range")
        for k, table in enumerate(tables):
            out[k::4] = index.translate(table)
    else:
        for k, channel in enumerate({0: (0, 0, 0), 2: (0, 1, 2), 4: (0, 0, 0, 1), 6: (0, 1, 2, 3)}[color]):
            out[k::4] = line[channel * sample::step]
    return bytes(out)


def read_palette(colors, alphas):
    """The indexes that name a color, and for R, G, B and A the table from index to value."""
    if colors is None:
        raise ValueError("missing palette")
    count = min(len(colors) // 3, 256)
    tables = [colors[k:3 * count:3].ljust(256, b"\0") for k in range(3)]
    return bytes(range(count)), tables + [(alphas or b"")[:256].ljust(256, b"\xff")]


def read_png(data):
    """The image, or a ValueError or zlib.error."""
    if data[:8] != SIGNATURE:
        raise ValueError("not a PNG")
    at = 8
    chunks, header, colors, alphas = [], None, None, None
    while at < len(data):
        if at + 8 > len(data):
            raise ValueError("truncated PNG")
        length, kind = struct.unpack_from(">I4s", data, at)
        chunk = data[at + 8:at + 8 + length]
        at += length + 12
        if kind == b"IHDR":
            if len(chunk) != 13:
                raise ValueError("bad IHDR chunk")
            header = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"PLTE":
            colors = chunk
        elif kind == b"tRNS":
            alphas = chunk
        elif kind == b"IDAT":
            chunks.append(chunk)
        elif kind == b"IEND":
            break
    if header is None:
        raise ValueError("None")
    width, height, depth, color, _, _, interlace = header
    if interlace:
        raise ValueError("interlaced PNG")
    if color not in CHANNELS:
        raise ValueError(str(color))
    if depth not in (8, 16):
        raise ValueError(f"unsupported bit depth {depth}")
    if not width or not height:
        raise ValueError("empty image")
    bpp = CHANNELS[color] * depth // 8
    stride = width * bpp
    raw = zlib.decompress(b"".join(chunks))
    if len(raw) < height * (stride + 1):
        raise ValueError("truncated image data")
    palette = read_palette(colors, alphas) if color == 3 else None
    unfilter = Unfilter(stride, bpp)
    rows = []
    above = bytes(stride)
    for start in range(0, height * (stride + 1), stride + 1):
        above = unfilter.row(raw[start], raw[start + 1:start + 1 + stride], above)
        rows.append(to_rgba(above, width, color, depth // 8, palette))
    return Image(width, height, rows)


def write_png(path, width, rows):
    """Writes rows of RGB bytes."""

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    data = (
        SIGNATURE
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join([b"\0" + row for row in rows]), 6))
        + chunk(b"IEND", b"")
    )
    with open(path, "wb") as file:
        file.write(data)


class OnWhite(dict):
    """The RGB bytes of RGBA pixels laid on white, each color worked out once."""

    def __missing__(self, pixel):
        alpha = pixel[3]
        self[pixel] = flat = bytes([(value * alpha + 255 * (255 - alpha)) // 255 for value in pixel[:3]])
        return flat


def pick(image, xs, ys):
    """Rows of the RGB bytes of the pixels at the columns `xs` of the rows `ys`."""
    flat = OnWhite()
    cuts = [slice(4 * x, 4 * x + 4) for x in xs]
    done = {}
    for y in ys:
        if y not in done:
            row = image.rows[y]
            done[y] = b"".join([flat[row[cut]] for cut in cuts])
    return [done[y] for y in ys]


def scaled(image, width, height):
    """Nearest neighbour."""
    xs = [min(image.width - 1, x * image.width // width) for x in range(width)]
    ys = [min(image.height - 1, y * image.height // height) for y in range(height)]
    return pick(image, xs, ys)


def spans(size, longest):
    """The (start, end) in an image side of `size` that each pixel of a tile stands for, the longest side filling it."""
    scale = longest / THUMB
    starts = [int(i * scale) for i in range(THUMB + 1)]
    return [(a, max(b, a + 1)) for a, b in zip(starts, starts[1:]) if a < size]


def tile(rows, filler):
    rows = [row + filler * (THUMB - len(row) // 3) for row in rows]
    return rows + [filler * THUMB] * (THUMB - len(rows))


def thumb(image):
    if image is None:
        return tile([], NO_IMAGE)
    longest = max(image.width, image.height)
    xs, ys = ([start for start, _ in spans(size, longest)] for size in (image.width, image.height))
    return tile(pick(image, xs, ys), NO_IMAGE)


class Difference:
    """The changed pixels of two images laid on each other at the top left.

    A pixel only one of them has is changed, one that neither has is not. `mask` holds per row a byte for each pixel,
    not 0 where it changed, or None for a row without a change.
    """

    def __init__(self, old, new):
        self.width = max(old.width, new.width)
        self.height = max(old.height, new.height)
        self.mask = [self.row(a, b) for a, b in zip_longest(old.rows, new.rows, fillvalue=b"")]
        touched = [(y, row) for y, row in enumerate(self.mask) if row]
        changed = sum(self.width - row.count(0) for _, row in touched)
        self.share = changed / (self.width * self.height)
        self.box = None
        if touched:
            left = min(self.width - len(row.lstrip(b"\0")) for _, row in touched)
            right = max(len(row.rstrip(b"\0")) for _, row in touched) - 1
            self.box = (left, touched[0][0], right, touched[-1][0])

    def row(self, a, b):
        if a == b:
            return None
        both = min(len(a), len(b))
        changed = int.from_bytes(a[:both], "little") ^ int.from_bytes(b[:both], "little")
        changed = changed.to_bytes(both, "little")
        pixels = 0
        for k in range(4):
            pixels |= int.from_bytes(changed[k::4], "little")
        row = pixels.to_bytes(both // 4, "little") + b"\1" * (abs(len(a) - len(b)) // 4)
        return row.ljust(self.width, b"\0")

    def thumb(self):
        longest = max(self.width, self.height)
        columns = spans(self.width, longest)
        rows = []
        for top, bottom in spans(self.height, longest):
            hits = 0
            for row in filter(None, self.mask[top:bottom]):
                hits |= int.from_bytes(row, "little")
            hits = hits.to_bytes(self.width, "little")
            rows.append(b"".join([CHANGED if hits[a:b].strip(b"\0") else UNCHANGED for a, b in columns]))
        return tile(rows, UNCHANGED)


def without_suffixes(name):
    """Worked out from the end: one pattern for a whole row of suffixes takes exponential time on `-0.1-0.1-0.1...`."""
    parts = re.split(r"([_.-])", name)
    marks, words = parts[1::2] + [""], parts[2::2] + [""]
    count = len(words) - 1
    # whether the name from this separator on is all suffixes, and whether it is the rest of a dotted number before them
    suffixes = [False] * count + [True]
    rest = [False] * (count + 1)
    for i in reversed(range(count)):
        word, dot = words[i], marks[i + 1] == "."
        suffixes[i] = bool(
            (suffixes[i + 1] and SUFFIX.fullmatch(word))
            or (dot and suffixes[i + 2] and WHOLE.fullmatch(word) and FRACTION.fullmatch(words[i + 1]))
            or (rest[i + 1] and DOTTED.fullmatch(word))
        )
        rest[i] = marks[i] == "." and (suffixes[i + 1] or rest[i + 1]) and bool(DIGITS.fullmatch(word))
    return "".join(parts[:2 * suffixes.index(True) + 1])


def group_of(path):
    """The screen an image shows: its path without the size, theme and scale suffixes."""
    folder, name = os.path.split(path)
    return os.path.join(folder, without_suffixes(os.path.splitext(name)[0]))


def sheet_path(out, group, ending):
    name = "".join([char if char in ".-" or is_word(char) else " " for char in group.strip("/")])
    return os.path.join(out, re.sub(" +", "_", name) + ending)


def git(*args):
    """What git prints, or None when it fails."""
    try:
        done = subprocess.run([program("git"), *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    except OSError:
        return None
    return None if done.returncode else done.stdout


UNREADABLE = (OSError, ValueError, zlib.error)


def load(path):
    with open(path, "rb") as file:
        return read_png(file.read())


def complain(message):
    print(f"golden-diff: {message}", file=sys.stderr)


def make_folder(path):
    try:
        os.makedirs(path, exist_ok=True)
        return True
    except OSError as error:
        complain(f"cannot create [Errno {error.errno}] {error.strerror}: {path!r}")
        return False


def write_sheet(path, width, rows):
    try:
        write_png(path, width, rows)
        return True
    except OSError as error:
        complain(f"cannot write {error}")
        return False


def changed_images(base, paths):
    """The changed and the untracked images, relative to the current folder."""
    names = set()
    for command in (["diff", "--name-only", "--relative", base], ["ls-files", "--others", "--exclude-standard"]):
        listed = git(*command, "-z", "--", *(paths or ["."])) or b""
        names.update(listed.decode("utf-8", "replace").split("\0"))
    return sorted(n for n in names if n.lower().endswith(".png") and "/.ai-dev-team/" not in f"/{n}")


class Compared:
    """An image with its row on the sheet; the pixels themselves are let go, a run can have hundreds of images."""

    def __init__(self, path, old, new):
        self.path = path
        self.share, self.box, mask = 1.0, None, [NO_MASK * THUMB] * THUMB
        self.flags = ["NEW"] if old is None else []
        self.flags += ["GONE"] if new is None else []
        self.resized = False
        if old and new:
            difference = Difference(old, new)
            self.share, self.box, mask = difference.share, difference.box, difference.thumb()
            self.resized = (old.width, old.height) != (new.width, new.height)
        gap = WHITE * GAP
        self.rows = [a + gap + b + gap + c + gap for a, b, c in zip(thumb(old), thumb(new), mask)]


def base_mode(args):
    if git("rev-parse", "--verify", "--quiet", args.base) is None:
        complain(f"unknown base {args.base}")
        return 64
    files = changed_images(args.base, args.paths)
    if not make_folder(args.out):
        return 1
    groups = {}
    flagged = 0
    for path in files:
        try:
            blob = git("show", f"{args.base}:./{path}")
            old = None if blob is None else read_png(blob)
            new = load(path) if os.path.exists(path) else None
        except UNREADABLE as error:
            say(f"SKIP {path}: cannot read ({error}); flagged: compare this image by hand")
            flagged += 1
            continue
        groups.setdefault(group_of(path), []).append(Compared(path, old, new))
    width = 3 * (THUMB + GAP)
    for group, images in sorted(groups.items()):
        median = sorted(image.share for image in images)[len(images) // 2]
        rows = []
        for image in images:
            flags = image.flags
            if any(fnmatch.fnmatchcase(image.path, pattern) for pattern in args.expect_unchanged):
                flags.append("UNEXPECTED")
            if image.resized:
                flags.append("SIZE")
            if len(images) >= 3 and image.share > max(3 * median, median + 0.05):
                flags.append("OUTLIER")
            flagged += bool(flags)
            box = f"  box={image.box}" if image.box else ""
            say(f"{image.share * 100:6.2f}%  {' '.join(flags) or '-':<18} {image.path}{box}")
            rows += image.rows + [WHITE * width] * GAP
        sheet = sheet_path(args.out, group, ".png")
        if not write_sheet(sheet, width, rows):
            return 1
        say(f"sheet {sheet} ({len(images)} images, median {median * 100:.2f}%)")
    total = sum(map(len, groups.values()))
    say(f"summary: {total} images, {len(groups)} sheets, {flagged} flagged (built-in PNG reader)")
    return int(flagged > 0)


def pair_size(a, b):
    """The common height of two images side by side and the width of each at it."""

    def widths(height):
        return [max(1, round(image.width * height / image.height)) for image in (a, b)]

    height = min(PAIR_HEIGHT, max(a.height, b.height))
    widest = max(widths(height))
    if widest > PAIR_MAX_WIDTH:
        height = max(1, height * PAIR_MAX_WIDTH // widest)
    return height, widths(height)


def pair_score(reference, build):
    """The mean difference in percent, both in grey at a height of 64 and the build's width there."""
    width = max(1, round(build.width * SCORE_HEIGHT / build.height))

    def grey(image):
        flat = b"".join(scaled(image, width, SCORE_HEIGHT))
        return [(299 * r + 587 * g + 114 * b) // 1000 for r, g, b in zip(flat[::3], flat[1::3], flat[2::3])]

    total = sum(abs(a - b) for a, b in zip(grey(reference), grey(build)))
    return total * 100 / (255 * width * SCORE_HEIGHT)


def listing(folder):
    """The images of a folder by stem, in name order; the first name of a stem wins."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        names = []
    found = {}
    for name in names:
        stem, extension = os.path.splitext(name)
        path = os.path.join(folder, name)
        if extension.lower() == ".png" and os.path.isfile(path):
            found.setdefault(stem, path)
        elif extension.lower() in (".jpg", ".jpeg", ".webp"):
            say(f"SKIP {path}: not a PNG (only PNG is read)")
    return found


class BadMap(Exception):
    pass


def read_map(path):
    try:
        with open(path, encoding="utf-8") as file:
            lines = file.readlines()
    except OSError as error:
        raise BadMap(f"cannot read --pair-map: {error}") from None
    except UnicodeDecodeError:
        raise BadMap("cannot read --pair-map: not UTF-8 text") from None
    mapping = {}
    for line in lines:
        names = line.partition("#")[0].split()
        if len(names) == 2:
            mapping[names[0]] = names[1]
        elif names:
            raise BadMap(f"bad --pair-map line: {line.rstrip()}")
    return mapping


def pair_sheet(pairs):
    """The width and the rows of a sheet: per pair the reference left, the build right."""
    sizes = [pair_size(reference, build) for reference, build in pairs]
    width = max(sum(widths) for _, widths in sizes) + 3 * GAP
    rows = [WHITE * width] * GAP
    for (reference, build), (height, widths) in zip(pairs, sizes):
        end = WHITE * (width - 2 * GAP - sum(widths))
        for left, right in zip(scaled(reference, widths[0], height), scaled(build, widths[1], height)):
            rows.append(WHITE * GAP + left + WHITE * GAP + right + end)
        rows += [WHITE * width] * GAP
    return width, rows


def pair_mode(args):
    if len(args.paths) != 1 or not os.path.isdir(args.paths[0]) or not os.path.isdir(args.pair):
        complain("--pair needs an existing <reference_dir> and exactly one existing <build_dir>")
        return 64
    build_dir = args.paths[0]
    builds, references = listing(build_dir), listing(args.pair)
    if not builds or not references:
        complain(f"no images in {args.pair if builds else build_dir}")
        return 64
    try:
        mapping = read_map(args.pair_map) if args.pair_map else {}
    except BadMap as error:
        complain(error)
        return 64
    matched = {stem: mapping.get(stem, stem) for stem in builds if mapping.get(stem, stem) in references}
    if not make_folder(args.out):
        return 1
    groups = {}
    for stem, reference_stem in matched.items():
        build_path, reference_path = builds[stem], references[reference_stem]
        try:
            reference, build = load(reference_path), load(build_path)
        except UNREADABLE as error:
            say(f"SKIP {build_path} / {reference_path}: {error}")
            continue
        aspect = abs(reference.width / reference.height - build.width / build.height) > 0.02
        say(
            f"{pair_score(reference, build):6.2f}  ref {reference_path} {reference.width}x{reference.height}  "
            f"build {build_path} {build.width}x{build.height}{'  ASPECT' if aspect else ''}"
        )
        groups.setdefault(group_of(stem), []).append((reference, build))
    for group, pairs in sorted(groups.items()):
        sheet = sheet_path(args.out, group, "-pair.png")
        if not write_sheet(sheet, *pair_sheet(pairs)):
            return 1
        say(f"sheet {sheet} ({len(pairs)} pairs, reference left, build right)")
    lone_builds = [path for stem, path in builds.items() if stem not in matched]
    used = set(matched.values())
    lone_references = [path for stem, path in references.items() if stem not in used]
    for path in lone_builds:
        say(f"unmatched build {path}")
    for path in lone_references:
        say(f"unmatched reference {path}")
    say(
        f"summary: {len(matched)} pairs, {len(groups)} sheets, {len(lone_builds)} unmatched build, "
        f"{len(lone_references)} unmatched reference (built-in PNG reader)"
    )
    return 0


class Parser(argparse.ArgumentParser):
    def format_help(self):
        return f"{self.format_usage()}\n{HELP}"

    def print_help(self, file=None):
        """Help that reached nobody is an error; argparse drops that error."""
        print(self.format_help(), end="", file=file, flush=True)


def run(argv):
    parser = Parser(prog="golden-diff", usage=USAGE)
    parser.add_argument("--base")
    parser.add_argument("--out")
    parser.add_argument("--expect-unchanged", action="append", default=[])
    parser.add_argument("--pair")
    parser.add_argument("--pair-map")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args(argv)
    if not args.pair and not args.base:
        complain("--base <rev> or --pair <reference_dir> is required")
        return 64
    args.out = args.out or f".ai-dev-team/workspace/qa-artifacts/golden-{'pair' if args.pair else 'diff'}"
    return pair_mode(args) if args.pair else base_mode(args)
