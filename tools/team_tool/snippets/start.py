"""`light-start <repo> <team bin>`: what a session that goes on after a hand-off needs before its first brief, in one
output of bounded size (dev-team references/hand-off.md §2)."""
import contextlib
import io
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import time
from collections import namedtuple

from . import arg
from .board import SPACE, TIMED, board_rows, holds_of, notes_read, places, print_rows, text_lines, unsure_lines

MOST = 12_000
# a `resume:` note of the size hand-off.md allows is cut only after the rows and the rules are down to their floors
NOTE_MOST = 6_100
RULES_LEAST = 1_000
# what each part gets when all are long; a part that needs less leaves the rest to the others
SHARES = (("resume", 5_600), ("rows", 2_600), ("rules", 2_000))
# the least the rows keep when the holds for the user need room
ROWS_LEAST = 1_400
WIDTHS = (3000, 2000, 1400, 1000, 700, 500, 350, 250, 180, 120)
FETCH_SECONDS = 20
VERSION_SECONDS = 10
END_SECONDS = 2
GB = 1 << 30

# the most the part `read before the first brief` takes, the brief files in it at most
BEFORE_MOST = 1_500
BRIEFS_MOST = 6
# what a start reads before its first brief (hand-off.md §2 item 3): per file, the headings and items of its sections
BEFORE = (
    ("gates.md", (r"- \*\*Brief\*\*", r" *24\. \*\*", r" *25\. \*\*", r"- \*\*Ledger\*\*",
                  r"- \*\*Recurring defect classes\*\*")),
    ("leader-budget.md", (r"## 1\. Leader rules", r"35\. \*\*")),
    ("rule-packs.md", (r"## 2\. Rule packs",)),
    ("routing.md", (r"\| Continue / resume",)),
)
# how deep under qa-artifacts a brief file is looked for, and the folders never walked into
BRIEF_DEPTH = 3
SKIPPED = ("node_modules", "build", ".dart_tool")

HAND_OFF = re.compile(r"\bresume:\s*(hand-off|pause)\s+on\s+([\w.-]+)", re.IGNORECASE)
FLOOR = re.compile(r"^disk_floor_gb:\s*(\d+)", re.MULTILINE)
RECORDED = re.compile(r"^(max_agents|max_verifiers):\s*(\d+)", re.MULTILINE)


def size_of(text):
    return len(text.encode("utf-8"))


def read_text(path):
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


class Started:
    """A command that runs beside others and ends, with all it started, when its time is up."""

    def __init__(self, args, seconds):
        self.seconds = seconds
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
        try:
            # a session of its own has no terminal, so no program in it can wait for a password
            self.child = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                start_new_session=True)
        except OSError:
            self.child = None

    def text(self):
        """Its output, or None when it failed or took too long."""
        if self.child is None:
            return None
        try:
            out = self.child.communicate(timeout=self.seconds)[0]
        except subprocess.TimeoutExpired:
            self.end()
            self.child.wait()
            self.child.stdout.close()
            return None
        return out.decode("utf-8", "replace").strip() if self.child.returncode == 0 else None

    def end(self):
        """Ends it with all it started, by a signal git removes its lock files on, and after a while by one that no
        program can ignore."""
        if hasattr(os, "killpg"):
            with contextlib.suppress(OSError):
                os.killpg(self.child.pid, signal.SIGTERM)
                last = time.monotonic() + END_SECONDS
                while time.monotonic() < last:
                    self.child.poll()
                    os.killpg(self.child.pid, 0)
                    time.sleep(0.02)
                os.killpg(self.child.pid, signal.SIGKILL)
        self.child.kill()


def git(root, *args, seconds=VERSION_SECONDS):
    return Started(["git", "-C", root, *args], seconds)


def main_root(repo):
    """The main repository root, for a worktree too; the folder itself outside git."""
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").text()
    return os.path.dirname(common) if common else os.path.abspath(repo)


def caps(threads, ram_gb, disk_gb, floor_gb):
    """(max_agents, max_verifiers) as `caps` of phase0-identity.md sizes them; a begun 8 GB of missing RAM counts."""
    if threads is None or ram_gb is None or disk_gb is None:
        return 5, 6
    agents = max(3, min(8, threads // 2))
    agents = max(2, agents - max(0, int(-((ram_gb - 16) // 8))))
    if disk_gb < 2 * floor_gb:
        agents = 2
    return agents, max(3, min(6, agents + 1))


def available_ram():
    found = re.search(r"^MemAvailable:\s*(\d+)", read_text("/proc/meminfo"), re.MULTILINE)
    return int(found[1]) / (1 << 20) if found else None


def caps_line(root, state):
    threads = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    ram = available_ram()
    try:
        disk = shutil.disk_usage(root).free / GB
    except OSError:
        disk = None
    local = read_text(f"{state}/local.md")
    floor = FLOOR.search(read_text(f"{state}/project-profile.md")) or FLOOR.search(local)
    agents, verifiers = caps(threads, ram, disk, int(floor[1]) if floor else 20)
    inputs = ", ".join(
        "%s not measurable" % what if value is None else "%d %s" % (value, unit)
        for value, unit, what in (
            (threads, "threads", "CPU"), (ram, "GB RAM available", "RAM"), (disk, "GB disk free", "disk")))
    line = f"caps: max_agents {agents}, max_verifiers {verifiers} ({inputs})"
    now = {"max_agents": str(agents), "max_verifiers": str(verifiers)}
    if dict(RECORDED.findall(local)) != now:
        line += f" \u00b7 local.md records other values: write max_agents: {agents} and max_verifiers: {verifiers} there"
    return line


def upstream_line(root):
    """(line, whether the branch must take commits in first)."""
    name = git(root, "rev-parse", "--abbrev-ref", "@{u}").text()
    if not name:
        return "upstream: none", False
    fetched = git(root, "fetch", "--quiet", seconds=FETCH_SECONDS).text() is not None
    counts = (git(root, "rev-list", "--left-right", "--count", "HEAD...@{u}").text() or "").split()
    if len(counts) != 2:
        return f"upstream: {name}, not compared (git rev-list failed)", False
    ahead, behind = map(int, counts)
    changed = (git(root, "status", "--porcelain").text() or "").splitlines()
    # the first line of the output lost its leading blank, so the path is what follows the state letters
    own = [line for line in changed if not line.strip().partition(" ")[2].strip().strip('"').startswith(".ai-dev-team/")]
    said = f"{ahead} ahead, {behind} behind {name}" if ahead or behind else f"up to date with {name}"
    if not fetched:
        said += " as of the last fetch (git fetch failed now)"
    if behind and ahead:
        said += " \u00b7 diverged: tell the user what each side holds and wait"
    elif behind and own:
        said += " \u00b7 uncommitted project files: tell the user what each side holds and wait"
    elif behind:
        said += f" \u00b7 first `git -C {shlex.quote(root)} pull --ff-only`, then run light-start again"
    return f"upstream: {said}", bool(behind)


def fit(lines, most, rest):
    """`lines` in at most `most` bytes: long lines cut first, then the last lines left out; `rest` says where to read
    what is missing."""
    lines = [line for line in lines if line.strip()]
    if sum(size_of(line) + 1 for line in lines) <= most:
        return lines
    room = most - size_of(rest) - 40
    out = []
    for width in WIDTHS:
        out = [line if len(line) <= width else line[:width] + "\u2026" for line in lines]
        if sum(size_of(line) + 1 for line in out) <= room:
            return out + [f"(long lines cut: {rest})"]
    kept = []
    for line in out:
        room -= size_of(line) + 1
        if room < 0:
            break
        kept.append(line)
    return kept + [f"({len(lines) - len(kept)} more lines left out: {rest})"]


def section_of(lines, pattern):
    """(first, last) line number of the heading or item `pattern` opens, up to the next one of its level, or None."""
    for at, line in enumerate(lines):
        if re.match(pattern, line):
            break
    else:
        return None
    heading = len(line) - len(line.lstrip("#"))
    indent = len(line) - len(line.lstrip(" "))
    end = at + 1
    while end < len(lines):
        other = lines[end]
        if heading:
            if re.match(r"#{1,%d} " % heading, other):
                break
        elif other.strip() and len(other) - len(other.lstrip(" ")) <= indent:
            break
        end += 1
    while end > at + 1 and not lines[end - 1].strip():
        end -= 1
    return at + 1, end


def commands(team_bin):
    """One `sed` line per reference file for the sections of `BEFORE`, and a line per heading it does not have."""
    out = []
    for name, patterns in BEFORE:
        lines = read_text(f"{team_bin}/../../dev-team/references/{name}").split("\n")
        ranges, missing = [], []
        for pattern in patterns:
            found = section_of(lines, pattern)
            if found is None:
                missing.append(pattern.lstrip(" *").replace("\\", ""))
            elif ranges and found[0] <= ranges[-1][1] + 1:
                ranges[-1][1] = found[1]
            else:
                ranges.append(list(found))
        if ranges:
            said = ";".join(f"{a}p" if a == b else f"{a},{b}p" for a, b in ranges)
            out.append(f"sed -n '{said}' \"$TEAM_BIN/../../dev-team/references/{name}\"")
        if missing:
            out.append(f"{name}: not found, read by heading: {', '.join(missing)}")
    return out


def walk_briefs(ws):
    """Every `.md` file under qa-artifacts with `brief` in its path there, as (path, path there), newest first."""
    top = f"{ws}/qa-artifacts"
    found, folders = [], [(top, 0)]
    while folders:
        folder, depth = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        # a folder with a .git entry is a worktree or a clone
                        if (depth < BRIEF_DEPTH and entry.name not in SKIPPED
                                and not os.path.lexists(f"{entry.path}/.git")):
                            folders.append((entry.path, depth + 1))
                    elif entry.name.endswith(".md"):
                        inside = os.path.relpath(entry.path, top)
                        if "brief" in inside:
                            with contextlib.suppress(OSError):
                                found.append((entry.stat().st_mtime, os.path.normpath(entry.path), inside))
        except OSError:
            continue
    return [(path, inside) for _, path, inside in sorted(found, reverse=True)]


def named_briefs(ws, resume, walked):
    """(the brief files the resume note names, in its order, the names that fit no file). A short path is one a file
    under qa-artifacts ends with."""
    found, lost = [], []
    for said in re.findall(r"[^\s`'\"()<>,;]*brief[^\s`'\"()<>,;]*\.md", "\n".join(resume)):
        said = re.sub(r"^\$\{?TEAM_WS\}?/", "", said)
        path = os.path.normpath(os.path.join(ws, said))
        if not os.path.isfile(path):
            path = next((file for file, _ in walked if file.endswith(os.sep + os.path.normpath(said))), None)
        if path is None:
            if said not in lost:
                lost.append(said)
        elif path not in found:
            found.append(path)
    return found, lost


def row_briefs(walked, open_ids, done_ids):
    """The walked brief files of an open row: of the row IDs in a file's path the longest count."""
    ids = [*open_ids, *done_ids]
    if not open_ids:
        return []
    patterns = [(id_, re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(id_))) for id_ in ids]
    out = []
    for path, inside in walked:
        if not (os.path.basename(path).startswith("brief") or os.path.basename(os.path.dirname(path)) == "briefs"):
            continue
        carried = [id_ for id_, pattern in patterns if pattern.search(inside)]
        longest = max(map(len, carried), default=0)
        if any(id_ in open_ids for id_ in carried if len(id_) == longest):
            out.append(path)
    return out


def before_brief(team_bin, ws, found):
    """The part `read before the first brief`: pointers only."""
    out = ["read before the first brief:", *commands(team_bin),
           "then the check lines of the brief's rule IDs and routing.md's row of the run's route; "
           "the Brief skeleton is in the dev-team skill already loaded"]
    walked = walk_briefs(ws)
    named, lost = named_briefs(ws, found.resume, walked)
    briefs = named + [path for path in row_briefs(walked, found.ids, found.done) if path not in named]
    unfound = []
    if lost:
        said = ", ".join(name if len(name) <= 60 else "\u2026" + name[-60:] for name in lost[:3])
        unfound = [f"named in the note, not found: {said}" + (f" (+{len(lost) - 3} more)" if len(lost) > 3 else "")]
    room = BEFORE_MOST - sum(size_of(line) + 1 for line in (*out, *unfound)) - 70
    listed = []
    for path in briefs[:BRIEFS_MOST]:
        inside = os.path.relpath(path, ws)
        line = "  " + shlex.quote(path if inside.startswith("..") else inside)
        room -= size_of(line) + 1
        if room < 0:
            break
        listed.append(line)
    more = len(briefs) - len(listed)
    if listed:
        out += ["brief files, under $TEAM_WS:", *listed]
    if more:
        out.append(f"({more} more brief files not listed)")
    return out + unfound


def shared(wants, room):
    """The bytes each part gets: its share, and of what the others leave as much as it needs, in the order given."""
    gets = {name: min(wants[name], share) for name, share in SHARES}
    gets["resume"] = min(wants["resume"], NOTE_MOST)
    over = sum(gets.values()) - room
    # the rows and the rules give way before the note
    for name, least in (("rows", ROWS_LEAST), ("rules", RULES_LEAST), ("resume", 0)):
        cut = min(max(0, over), max(0, gets[name] - least))
        gets[name] -= cut
        over -= cut
    spare = room - sum(gets.values())
    for name, _ in SHARES:
        more = min(spare, wants[name] - gets[name])
        gets[name] += more
        spare -= more
    return gets


# the lines of the open rows, those of the newest `resume:` note with its additions and the line numbers of these notes,
# those of timeline notes written after it, the two results of `holds_of` and the IDs of the open and finished rows
Found = namedtuple("Found", "rows resume at newer held settled ids done")


def read_board(path):
    """What the board holds for the start, or None without a board."""
    try:
        with open(path, "rb") as fh:
            lines = text_lines(fh.read().decode("utf-8", "replace"))
    except OSError:
        return None
    board = board_rows(lines)
    unsure = unsure_lines(board)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        unfinished = [r for r in board.rows if r.status is not None and not r.finished()]
        print_rows(lines, unfinished)
    ids = [r.id for r in unfinished]
    done = [r.id for r in board.rows if r.status is not None and r.finished()]
    rows = printed.getvalue().splitlines() if board.has_status else ["no task table with the columns ID and Status"]
    if unsure:
        rows.append(f"may be tasks and are no row: board {places(sorted(unsure)[-12:])}")
    _, blocks = notes_read(lines, board, unsure)
    held, settled = holds_of(lines, blocks, board, unsure)
    newest = max((n for n, b in enumerate(blocks) if b.key == "resume"), default=None)
    if newest is None:
        return Found(rows, [], [], [], held, settled, ids, done)
    notes = [blocks[newest]] + [b for b in blocks[newest + 1:] if b.key == "resume add"]
    return Found(rows, [line for b in notes for line in b.body], [b.at for b in notes],
                 [b.at for b in blocks[newest + 1:] if b.kind == TIMED], held, settled, ids, done)


def same_host(name):
    return name.rstrip(".").partition(".")[0].lower() == socket.gethostname().partition(".")[0].lower()


def next_step(found, pull):
    """(line, whether it is a light start, going on with what the `resume:` note names)."""
    if found is None:
        return "no board here, so no run to go on with: Phase 0 as written, then the user's request", False
    resume, newer = found.resume, found.newer
    first = "what the upstream line says, then " if pull else ""
    told = HAND_OFF.search(resume[0]) if resume else None
    if not resume:
        why = "the board has no `resume:` note"
    elif not told:
        why = "the `resume:` note names no hand-off and machine"
    elif told[1].lower() == "pause":
        why = "the run was paused"
    elif not same_host(told[2]):
        why = "the hand-off was on another machine"
    elif newer:
        why = f"newer notes follow the `resume:` note: board {places(newer)}"
    else:
        return first + ("the one the `resume:` note names, its first brief within about 30k tokens of here; before it "
                        "only the sections it needs (references/hand-off.md \u00a72)"), True
    return f"{first}Phase 0 as written ({why}), then the one the `resume:` note names", False


def left_out(found):
    """The last line: what the board holds besides, and where the holds for the user are."""
    if found is None:
        return "nothing else: no board"
    held, settled = len(found.held), found.settled
    said = [f"besides the {held} hold{'s' if held > 1 else ''} above"] if held else []
    if settled:
        said.append(f"holds for the user on finished tasks only: board {places(settled)}")
    return "not shown: the board's other notes ({}): rule-checks.sh board-open \"$TEAM_WS\"".format(
        "; ".join(said) or "no hold for the user among them")


def light_start(args):
    usage = "light-start <repo> <team bin>"
    repo, team_bin = arg(args, 0, usage), arg(args, 1, usage)
    root = main_root(repo)
    state = f"{root}/.ai-dev-team"
    home = os.environ.get("XDG_STATE_HOME") or f"{os.path.expanduser('~')}/.local/state"
    paths = (("TEAM_BIN", team_bin), ("TEAM_STATE", state), ("TEAM_WS", f"{state}/workspace"),
             ("TEAM_TOOLS", f"{home}/ai-dev-team/qa-tools"))
    version = Started([f"{team_bin}/plugin-update.sh", "version"], VERSION_SECONDS)
    upstream, pull = upstream_line(root)
    found = read_board(f"{state}/workspace/02_tasks.md")
    step, light = next_step(found, pull)
    head = [
        "export " + " ".join(f"{name}={shlex.quote(value)}" for name, value in paths),
        caps_line(root, state), upstream, version.text() or "plugin: version not read (plugin-update.sh version failed)",
        "next step: " + step,
    ]
    rows, resume, at, _, held, *_ = found or Found([], [], [], [], [], [], [], [])
    before = before_brief(team_bin, f"{state}/workspace", found) if light else []
    rules = [line.rstrip(SPACE) for line in read_text(f"{state}/user-rules.md").splitlines()]
    parts = {"rows": rows or ["none"], "resume": resume or ["none"], "rules": rules if any(rules) else ["none"]}
    # the newest first, as the last lines are the ones left out
    holds = [f"line {n + 1}: {text}" for n, text in reversed(held)] or ["none"]
    tail = left_out(found)
    titles = {"rows": "open rows:", "held": "held for the user, still open:", "resume": "the newest `resume:` note:",
              "rules": "user rules:"}
    rest = {"rows": "rule-checks.sh board-open \"$TEAM_WS\"", "held": "board " + places([n for n, _ in held] or [0]),
            "resume": f"02_tasks.md from {places(at)} on" if at else "",
            "rules": "$TEAM_STATE/user-rules.md, before a brief it touches"}
    wants = {name: sum(size_of(line) + 1 for line in lines) for name, lines in parts.items()}
    # the holds take what the note and the rules leave, then room of the rows; their line numbers always fit
    wanted = sum(size_of(line) + 1 for line in holds)
    least = min(wanted, size_of(rest["held"]) + 40)
    fixed = (*head, *before, tail, *titles.values())
    room = MOST - least - sum(size_of(line) + 2 for line in fixed)
    gets = shared(wants, room)
    spare = room - sum(gets.values())
    taken = min(max(0, wanted - least - spare), max(0, gets["rows"] - ROWS_LEAST))
    gets["rows"] -= taken
    gets["held"] = least + spare + taken
    parts["held"] = holds
    print("\n".join(head))
    if before:
        print("\n" + "\n".join(before))
    for name in titles:
        print(f"\n{titles[name]}")
        print("\n".join(fit(parts[name], gets[name], rest[name])))
    print(f"\n{tail}")
    return 0
