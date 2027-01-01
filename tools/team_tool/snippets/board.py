"""`compact-board <board> <log> <keep>` (COST-22): notes of finished work and superseded notes move from the board's
`## Notes` section to the log file, in order, and the board keeps one `- log:` line pointing there. Also `board-open`,
`archive-entry` and the reading of a board that the close and the guard share.
"""
import os
import re
import sys
import time

from . import arg, swap

# What Unicode calls white space; str.strip() would also take the separators \x1c-\x1f, which are text on a board.
SPACE = "\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"

# What to do with a row `Row.doubt` names.
DOUBT_FIX = (
    "set the Status cell of each to `done`, `cancelled`, `dropped` or `merged` when the task is over (a commit may follow, "
    "`done (3ba68cbe)`), else to one that opens with `todo`, `in progress`, `review`, `fix`, `blocked`, `waiting` or "
    "`held`; in a row whose cells do not fit, write a `|` inside a cell as `\\|`"
)

# The first word of a status that says the task is open.
OPEN = frozenset(
    ("todo", "in", "review", "reviewed", "fix", "blocked", "waiting", "held", "pending", "qc", "open", "wip", "doing", "ready")
)

# How the heading of a section begins that a close put on the board for the rows of another one.
CARRIED = "## Carried over from "

# The notes a newer one of the same key replaces.
LATEST = ("eta", "presence", "hand-off", "resume", "running", "TEAM_BIN")

# The columns a long table of open rows keeps.
KEPT = ("id", "task", "title", "owner", "depend", "status", "round", "qp")

# The time a note opens with, a date before it at most: `14:05`, `12-23 14:05`.
STAMP = r"(?:(?:\d{4}-)?\d\d-\d\d )?(?:[01]\d|2[0-3]):[0-5]\d"
TIMED_HEAD = re.compile(rf"- {STAMP}\b")
POINTER = re.compile(r"- log: (\d+) earlier notes in 02_tasks-log\.md")
KEYED = re.compile(
    rf"(?:- )?(?:{STAMP} )?(?:(resume add|eta|presence|hand-off|resume|running)(?: add)?"
    r"(?: \((?:[^()]|\([^()]*\))*\))?:|(TEAM_BIN)=)"
)
PINNED_HEAD = re.compile(
    rf"- (?:{STAMP} )?(phase0:|Needs your decision|waiting on user|held for (?:the )?user)", re.IGNORECASE
)

ID_CELL = re.compile(r"[*`~\[ \t]*([A-Za-z0-9][A-Za-z0-9_.-]*)[*`~]*(.*)", re.DOTALL)
ID_RUN = re.compile(r"[A-Za-z0-9_.-]*")
CHECK_ITEM = re.compile(r"[-*+] \[[ xX]\]")
CLOCK = re.compile(r"[0-9]{2}:[0-9]{2}")
NO_WORD = re.compile(r"[\W_]*")
DIGIT = re.compile(r"[0-9]")
LOWER = re.compile(r"[a-z]")
UPPER = re.compile(r"[A-Z]")
LETTER = re.compile(r"[A-Za-z]")
COMMIT = re.compile(r"[0-9A-Fa-f]{7,40}")

ROLES = "qc|verify|verifier|dev|developer|review|reviewer"
OF_TASK = re.compile(rf"(?:-(?:{ROLES}|r[0-9]+(?:-(?:{ROLES}))?))?")

# Where a task ID begins that stands as a word of its own, and where it ends.
WORD_START = re.compile(r"(?<![\w-])[A-Za-z0-9]")
WORD_END = re.compile(r"(?![\w-])")

IN_USE = re.compile(r"[ \t]*(?:[-*][ \t]*)?(?:\d\d:\d\d )?in use:", re.IGNORECASE)
TIME = re.compile(r"\b([01]\d|2[0-3]):([0-5]\d)\b")

# A box, or a number of a list, at the start of a line; the ID after it, with a time before that at most.
MARK = re.compile(r"[\s>#*+-]*(\(?\d+[.)]\s+)?(?:\[([^\w\]]?)\]\s|\[[xX]\]\s)?")
NAMED_ID = re.compile(r"[\W_]*(?:([01]\d|2[0-3]):[0-5]\d[\W_]+)?([A-Za-z0-9][\w.-]*)(.*)\Z")
OPEN_WORD = re.compile(r"\b(todo|wip|in progress)\b")
OPEN_END = re.compile(r"\b(todo|wip|in progress)\W*\Z")
SAID = re.compile("[:()\\[\\],;\u2014\u2013\u2192]")

HOLD = re.compile(r"\b(held for (the )?user|blocked: needs user|waiting on user|needs your decision)\b", re.IGNORECASE)
# a further line of a note that is a hold of its own
OPENS_HOLD = re.compile(rf"[\W_]*(?:{STAMP}\b)?[\W_]*{HOLD.pattern[2:]}", re.IGNORECASE)
DECISION = re.compile(r"\b(?:USER|REQ)-\d+|\bD\d+\b|\b[Uu]ser (?:has )?(?:chose|decided|approved|wants|said)\b")
MARKER = re.compile(r"\bbug candidate\b|\bworktree route\b|\bmerged unfinished\b", re.IGNORECASE)

# How a line that is no row reads: a task for sure, which refuses the close, or perhaps one, which the close prints.
TASK, MAYBE, TEXT = "task", "maybe", "text"

PINNED, TIMED, NOTE = "pinned", "timed", "note"


def text_lines(text):
    """The lines of a text, ended by `\\n` or `\\r\\n` only: str.splitlines() knows more ends."""
    *lines, last = text.split("\n")
    lines = [line[:-1] if line.endswith("\r") else line for line in lines]
    return lines + [last] if last else lines


def read_ignoring(path):
    """The text of a file without what is not UTF-8 in it; empty when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read()
    except OSError:
        return ""


def error_text(error, path):
    if error.errno is None:
        return str(error)
    return f"[Errno {error.errno}] {error.strerror}: {path!r}"


def number(digits):
    """The value of a run of digits; None for one past 64 bits or with digits other than 0 to 9."""
    digits = digits.lstrip("0")
    # int() refuses a text of more than 4300 digits
    if len(digits) > 20 or not digits.isascii():
        return None
    value = int(digits or "0")
    return value if value < 2**64 else None


def strip_marks(text):
    return text.strip("*` ")


def row_counts(text):
    """(finished, unfinished) task rows of a board, wherever they stand on it."""
    finished, open_rows, doubts = row_states(text)
    return finished, open_rows + len(doubts)


def row_states(text):
    """The finished rows and the plainly open ones of a board, and each row that is neither, as `<ID> (<why>)`."""
    board = board_rows(text_lines(text))
    rows = [r for r in board.rows if r.status is not None]
    doubts = [f"{r.id} ({why})" for r, why in ((r, r.doubt()) for r in rows) if why is not None]
    finished = sum(r.finished() for r in rows)
    open_rows = len(rows) - finished - len(doubts)
    return finished, open_rows, doubts + [f"{id_} ({why})" for id_, why in board.split]


def is_second_board(name):
    """A second board file of a workspace, by its name."""
    return name.startswith("02_tasks") and name.endswith(".md") and name not in ("02_tasks.md", "02_tasks-log.md")


def in_use(board):
    """Whether the board holds a note `in use: <session, HH:MM>` of the last 30 minutes."""
    try:
        changed = os.stat(board).st_mtime
    except (OSError, ValueError):
        return False
    clock = time.localtime()

    def recent(line):
        # a time up to 2 minutes ahead is another clock, not yesterday's
        return any(
            (clock.tm_hour * 60 + clock.tm_min - (number(h) or 0) * 60 - (number(m) or 0) + 2) % 1440 <= 32
            for h, m in TIME.findall(line)
        )

    lines = text_lines(read_ignoring(board))
    return time.time() - changed < 1920.0 and any(IN_USE.match(line) and recent(line) for line in lines)


class Row:
    """A row of a table that has an ID column.

    `line`, `id_at` and `header`: the row's line, where the ID stands in it, and the line of its table's header.
    `status`: lower case, empty when the row's cells do not fit the header; None when the table has no Status column.
    """

    __slots__ = ("id", "task", "line", "id_at", "header", "status", "fits")

    def __init__(self, id, task, line, id_at, header, status, fits):
        self.id = id
        self.task = task
        self.line = line
        self.id_at = id_at
        self.header = header
        self.status = status
        self.fits = fits

    def finished(self):
        return is_finished(self.status or "")

    def doubt(self):
        """Why the row counts as open though it may be over: its cells do not fit, or its status opens like a finished one
        and says more, or opens with no word of an open one, or holds no word.
        """
        status = self.status
        if status is None:
            return None
        if not self.fits:
            return "its cells do not fit the table header"
        if not status:
            return "its Status cell is empty"
        first = first_word(status)
        if not first:
            return f"its status `{status}` holds no word"
        if over(first) and not self.finished():
            return f"its status `{status}` says more than that the task is over"
        if not over(first) and first not in OPEN:
            return f"its status `{status}` does not say whether the task is over"
        return None


class Rows:
    """What the tables of a board hold: the rows of those with an ID column, whether one has both ID and Status, and the
    lines that may be tasks no row stands for, each with why.

    `split`: the unread rows that are finished under one table and open under another, each with its ID and why.
    `maybe`: the lines that may be tasks and are too uncertain to be unread.
    """

    def __init__(self):
        self.rows = []
        self.has_status = False
        self.unread = []
        self.split = []
        self.maybe = []


class Loose:
    """A line that is no row: `own` when a table of its own holds it, `hidden` inside an HTML comment."""

    __slots__ = ("line", "own", "hidden")

    def __init__(self, line, own, hidden):
        self.line = line
        self.own = own
        self.hidden = hidden


class Block:
    """A note of the board: its lines, and in `at` where they begin among the lines that were read."""

    __slots__ = ("kind", "key", "body", "at")

    def __init__(self, kind, key, body, at):
        self.kind = kind
        self.key = key
        self.body = body
        self.at = at


def over(word):
    return word in ("done", "dropped", "merged") or word.startswith("cancel")


def words(status):
    return "".join(c if c.isalpha() else " " for c in status).split()


def first_word(status):
    return next(iter(words(status)), "")


def names_commit(bracket):
    """The commits a finished row names in brackets, a branch name before each at most: `3ba68cbe`, `master 3ba68cbe`. Any
    other word there may say the work is not over (`unpushed`), so only a main branch or a name with `/` is one.
    """
    for part in bracket.split(","):
        *branch, commit = part.split() or [""]
        if not COMMIT.fullmatch(commit) or len(branch) > 1:
            return False
        if branch and branch[0] not in ("master", "main", "develop", "trunk") and "/" not in branch[0]:
            return False
    return True


def is_finished(status):
    """The status says nothing but that the task is over, a commit in brackets aside: `done (push held)` and
    `merged unfinished` are open.
    """
    if status.endswith(")"):
        said, opened, bracket = status[:-1].rpartition("(")
        if opened and names_commit(bracket):
            status = said
    said = words(status)
    return bool(said) and all(map(over, said))


def cells_of(line, piped):
    """The cells of a table line, each with where it begins; `piped` says the line opens with `|`."""
    at = 0
    cells = []
    for part in line.split("|"):
        cells.append((at, part))
        at += len(part) + 1
    if piped:
        cells.pop(0)
    if cells and not cells[-1][1].strip(SPACE):
        cells.pop()
    return cells


def task_id(cell):
    """The task ID a cell of an ID column holds and where it begins: marks, a link around it and a remark in brackets after
    it aside. None for a cell that holds anything else, as two IDs do.
    """
    found = ID_CELL.match(cell)
    if not found:
        return None
    after = found[2]
    bare = after.lstrip(SPACE)
    if not bare or after.startswith("](") or bare.startswith("("):
        return found.start(1), found[1]
    return None


def checklist_item(line):
    return CHECK_ITEM.match(line.lstrip(SPACE)) is not None


def notes_of(lines):
    """The lines of the `## Notes` section, where a table line is a task row only when it fits a table of tasks."""
    for start, line in enumerate(lines, 1):
        if line.strip(SPACE) == "## Notes":
            return range(start, next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines)))
    return range(0)


def table_line(line):
    return line.lstrip(SPACE).startswith("|")


def ruler(cells):
    return not any(cell.strip("-: ") for _, cell in cells)


def says_status(cell):
    """A cell that reads as the status of a task."""
    cell = strip_marks(cell).lower()
    first = first_word(cell)
    return over(first) or (first in OPEN and (first != "in" or cell.startswith(("in progress", "in review"))))


def carried_lines(lines):
    """Whether each line stands in a section a close carried over."""
    inside = False
    out = []
    for line in lines:
        if line.startswith("## "):
            inside = line.startswith(CARRIED)
        out.append(inside)
    return out


def names_of(cells):
    return [strip_marks(cell).lower() for _, cell in cells]


def masked(line):
    """The line with each escaped pipe, which is cell text, replaced at the same length."""
    return line.replace("\\|", "\0\0")


def reads_as_task(line, own, heads):
    """Whether a line that is no row may be a task all the same: it opens with an ID, and a cell after that reads as a
    status or stands empty where a table of `heads` has its Status. In a table of its own (`own`) a cell counts only when
    it says an open status and nothing else, so that a pasted list of findings passes.
    """
    line = masked(line)
    piped = table_line(line)
    text = line.lstrip(">-+ \t")
    if text.startswith("* "):
        text = text[2:]
    cells = [cell for _, cell in cells_of(text, table_line(text))]
    cells = cells[next((n for n, cell in enumerate(cells) if cell.strip(SPACE)), len(cells)):]
    if line.count("|") < 2 or len(cells) < 2:
        return False
    id_ = ID_RUN.match(cells[0].lstrip("*`~[( \t"))[0]
    if not id_[:1].isalnum():
        return False
    after = cells[0].partition(id_)[2]
    if after.startswith(":") and DIGIT.match(after, 1):
        return False
    rest = cells[1:]
    digit = bool(DIGIT.search(id_))
    capitals = len(id_) > 1 and bool(UPPER.search(id_)) and not LOWER.search(id_)
    if own:
        return (digit or capitals) and only_open(rest)
    says = any(map(says_status, rest))
    alone = task_id(cells[0]) is not None
    if (digit and (says or (alone and piped))) or (capitals and says):
        return True
    if not (alone and (piped or (digit and LETTER.search(id_)))):
        return False

    def unsaid(head):
        left = head.index("status") if "status" in head else 0
        right = len(cells) + left - len(head)
        return any(0 < at < len(cells) and not cells[at].strip(SPACE) for at in (left, right))

    return (
        says
        or any("\u2192" in cell or "->" in cell for cell in rest)
        or any(map(unsaid, heads))
        or (capitals and ("-" in id_ or "_" in id_))
    )


def unmarked(text):
    return text[NO_WORD.match(text).end():]


def letters_of(id_):
    return DIGIT.split(id_, 1)[0]


def reading(line, at, heads, ids, names_row):
    """Whatever its marks, a line is a task when it opens with an ID of no row and says an open status and nothing else in a
    cell after that, or stands behind an empty checkbox; with any of that missing it may be one.
    """
    text = masked(line).replace("||", "\0\0").replace("\uff5c", "|")
    item = text.lstrip("> \t")
    ticks = checklist_item(item)
    boxed = ticks and item[1:].lstrip(SPACE).startswith("[ ]")
    if ticks and not boxed:
        return TEXT
    bare = unmarked(text)
    clock = CLOCK.match(bare)
    if clock:
        bare = unmarked(bare[5:])
    id_ = ID_RUN.match(bare)[0].rstrip(".-")
    pipes, own_row = text.count("|"), id_ in ids
    digit, upper, lower = DIGIT.search(id_), UPPER.search(id_), LOWER.search(id_)
    capitals = len(id_) > 1 and upper and not lower
    kind = letters_of(id_)
    kin = digit and kind and any(letters_of(known) == kind for known in ids)
    cells = bare.split("|")[1:]

    def an_open_one():
        return any(says_status(cell) and not over(first_word(strip_marks(cell).lower())) for cell in cells)

    fit = None if at.own else fits_open(text, heads)
    if reads_as_task(line, at.own, heads):
        if at.own and own_row:
            read = TEXT
        elif at.own and names_row(line):
            read = MAYBE
        else:
            read = TASK
    elif at.own:
        read = MAYBE if not own_row and an_open_one() else TEXT
    elif (
        not own_row
        and not clock
        and (fit or (boxed and kin) or ((digit or capitals) and (pipes > 1 or upper or lower) and only_open(cells)))
    ):
        read = TASK
    elif (
        boxed
        or fit is not None
        or an_open_one()
        or (pipes > 1 and reads_as_task(f"| {bare}", False, heads))
        or (pipes > 0 and kin and not own_row and not over_in(cells))
        or (pipes == 0 and says_open(line, ids))
    ):
        read = MAYBE
    else:
        read = TEXT
    return MAYBE if at.hidden and read == TASK else read


def says_open(line, ids):
    """Whether a line without a `|` may be an open task: it opens with a box that is not ticked, or with a number or the ID
    of no row and has an open status alone between two marks or at its end. A timeline entry has it at its end only.
    """
    marks = MARK.match(line)
    if marks[2] is not None:
        return True
    parts = NAMED_ID.match(line, marks.end())
    if "x" in marks[0] or "X" in marks[0] or not parts:
        return False
    timed, id_, rest = parts[1], parts[2].rstrip(".-"), parts[3].lower()
    capitals = ("-" in id_ or "_" in id_) and not LOWER.search(id_)
    if not (marks[1] or capitals or DIGIT.search(id_)) or any(belongs(id_, known) for known in ids):
        return False
    rest = rest.replace(" - ", ":").replace("->", ":")
    said = [part for part in SAID.split(rest)[1:] if part.strip(SPACE)]

    def whole(part):
        part = part.strip("*`_~. \t")
        return part in ("in progress", "in review") or (part != "in" and part in OPEN)

    return any(map(whole, said[-1:] if timed else said)) or (OPEN_END if timed else OPEN_WORD).search(rest) is not None


def fits_open(line, heads):
    """Whether a line under no header, read as a row of a table of `heads` wherever that stands, is an open task: true for
    sure, false when its status is no known word, None when it fits none as one.
    """
    if not table_line(line):
        return None
    cells = cells_of(line, True)
    read = None
    for head in heads:
        if len(head) != len(cells) or "id" not in head or "status" not in head:
            continue
        found = task_id(cells[head.index("id")][1])
        status = strip_marks(cells[head.index("status")][1]).lower()
        if found and not is_finished(status):
            named = DIGIT.search(found[1]) or not LOWER.search(found[1])
            read = bool(read or (named and says_status(status)))
    return read


def only_open(cells):
    """Whether a cell says an open status and nothing else."""
    for cell in cells:
        cell = strip_marks(cell).lower()
        first = first_word(cell)
        if says_status(cell) and not over(first):
            if first == "in" or not cell.partition(first)[2].lstrip(SPACE)[:1].isalnum():
                return True
    return False


def over_in(cells):
    return any(over(first_word(strip_marks(cell).lower())) for cell in cells)


def hidden_lines(lines):
    """Whether each line stands in an HTML comment that ends."""
    out = [False] * len(lines)
    start = 0
    while True:
        opened = next((i for i in range(start, len(lines)) if lines[i].lstrip(SPACE).startswith("<!--")), None)
        if opened is None:
            return out
        end = next((i for i in range(opened, len(lines)) if "-->" in lines[i]), None)
        if end is None:
            return out
        out[opened:end + 1] = [True] * (end + 1 - opened)
        start = end + 1


def board_rows(lines):
    """Every table line of a board is a row or unread. One with no header of its own above it is a row of the latest table
    with ID and Status that its cells fit; a carried table takes no line from outside of its section while the board has
    another table, so that a close changes no reading. A line that only reads as a task is unread wherever it stands.
    """
    notes = notes_of(lines)
    carried = carried_lines(lines)

    def tracks(line):
        if not table_line(line):
            return False
        head = names_of(cells_of(line.lstrip(SPACE), True))
        return "id" in head and "status" in head

    apart = any(not inside and tracks(line) for line, inside in zip(lines, carried))
    hidden = hidden_lines(lines)
    # the lines that are no row and that no refusal names yet
    loose = []

    def stray(line, own):
        loose.append(Loose(line, own, hidden[line]))

    told = cut_off = below = owned = False
    header = None
    tables = []
    out = Rows()

    def near(line):
        return (table for table in reversed(tables) if not apart or carried[table[0]] == carried[line])

    def id_in(cells, head):
        column = head.index("id") if "id" in head else len(cells)
        found = task_id(cells[column][1]) if column < len(cells) else None
        return found and (cells[column][0] + found[0], found[1])

    def ends(cells, head):
        column = head.index("status") if "status" in head else len(cells)
        return is_finished(strip_marks(cells[column][1]).lower()) if column < len(cells) else None

    for line, text in enumerate(lines):
        noted = line in notes
        piped = table_line(text)
        cells = cells_of(masked(text), piped)
        # a row that lost its first pipe, right below a line of its table
        bare = False
        if not piped and below and len(cells) > 1:
            for _, head in [header] if header else near(line):
                found = id_in(cells, head)
                if found and (DIGIT.search(found[1]) or len(head) == len(cells)):
                    bare = True
                    break
        below = piped or bare
        if not below:
            header, cut_off, told = None, False, False
            if checklist_item(text) and not noted:
                out.unread.append((line, "a checklist item, not a table row"))
            else:
                stray(line, False)
            continue
        if header is None and not cut_off:
            head = names_of(cells)
            has_id = "id" in head
            following = lines[line + 1] if line + 1 < len(lines) else ""
            ruled = table_line(following) and ruler(cells_of(following, True))
            if has_id or ruled or next(near(line), None) is None:
                if has_id and "status" in head:
                    out.has_status = True
                    tables.append((line, head))
                elif not has_id and not noted:
                    rows = (
                        "table lines under no header; put the header of their table, with the columns ID and Status, above them"
                    )
                    out.unread.append((line, "a table without an ID column" if ruled else rows))
                    told = True
                elif not has_id and not ruled:
                    stray(line, False)
                if noted and not has_id and ruled and head and DIGIT.search(head[0]):
                    stray(line, True)
                owned = has_id or ruled
                header = (line, head)
                continue
            cut_off = True
        table = header or next((t for t in near(line) if len(t[1]) == len(cells) and id_in(cells, t[1])), None)
        table = table or next(near(line), None)
        if table is None:
            continue
        at, head = table
        if ruler(cells):
            continue
        if "id" not in head:
            if not told:
                stray(line, owned)
            continue
        found = id_in(cells, head)
        fits = len(cells) == len(head)
        if not found or (cut_off and not fits):
            why = refusal(cells, head, found, noted, cut_off, fits, at + 1)
            if why:
                out.unread.append((line, why))
            else:
                stray(line, not cut_off)
            continue
        id_at, id_ = found
        if header is None:
            end = ends(cells, head)
            others = (o for _, o in near(line) if len(o) == len(cells) and id_in(cells, o))
            if any(ends(cells, other) != end for other in others):
                why = (
                    "a line under no header that is finished under one table of this board and open under another; repeat the "
                    "header it belongs to above it"
                )
                out.split.append((id_, why))
                out.unread.append((line, why))
                continue

        def cell(name):
            if not fits:
                return ""
            return strip_marks(cells[head.index(name)][1]) if name in head else None

        task = cell("task")
        if task is None:
            task = cell("title")
        status = cell("status")
        if status is not None or not noted:
            out.rows.append(Row(id_, task or text, line, id_at, at, status and status.lower(), fits))
        else:
            stray(line, True)

    heads = [head for _, head in tables]
    ids = [r.id for r in out.rows if r.status is not None]
    known = []

    def names_row(line):
        if not known:
            known.append(naming(ids))
        return names_one(known[0], line)

    why = (
        "a line that reads as a task and is no row of a table with the columns ID and Status; put it into one whose lines "
        "open with `|`, its ID alone in the ID cell and a `|` inside a cell written `\\|`, or delete it when it is no task"
    )
    for at in loose:
        read = reading(lines[at.line], at, heads, ids, names_row)
        if read == TASK:
            out.unread.append((at.line, why))
        elif read == MAYBE:
            out.maybe.append(at.line)
    return out


def refusal(cells, head, found, noted, cut_off, fits, header):
    """Why a line of a table with an ID column is no row; None for one among the notes that is no task for sure."""
    how = "or repeat the header it belongs to above it"
    if noted:
        if not cut_off:
            if "status" in head:
                return "no single task ID in the ID column of a table of tasks among the notes"
        elif found and (DIGIT.search(found[1]) or any(says_status(cell) for _, cell in cells)):
            return (
                f"a line among the notes that reads as a task and fits no table of tasks, with {len(cells)} cells where the "
                f"header of line {header} has {len(head)}; fix its cells (a `|` inside a cell is written `\\|`), {how}, or put "
                "the header and ruler of its own table above a line that is no task"
            )
        return None
    if not cut_off:
        return "no single task ID in the ID column"
    if not fits:
        return (
            f"a line cut off from its table, with {len(cells)} cells where the header of line {header} has {len(head)}; fix "
            f"its cells (a `|` inside a cell is written `\\|`), {how}"
        )
    return (
        f"a line cut off from its table, with no single task ID in the ID cell of the header of line {header}; give it one, "
        f"{how}"
    )


def task_rows(text):
    """The task rows of a board, when every table line and checklist item outside its notes is one for sure and a board with
    other text has a row; else no row and the lines that are not, as `line <n>: <why>: <the line>`.
    """
    lines = text_lines(text)
    board = board_rows(lines)
    tasks = [r for r in board.rows if r.status is not None]
    ids = {r.id for r in tasks}
    why = "a table without a Status column, and no row with a status has this ID"
    unread = board.unread + [(r.line, why) for r in board.rows if r.status is None and r.id not in ids]
    if not tasks and not unread:
        notes = notes_of(lines)
        prose = (
            n
            for n, line in enumerate(lines)
            if not (n in notes or not line.strip(SPACE) or line.startswith("#") or table_line(line))
        )
        why = (
            "no task row can be read on this board, and this line may be a task; write each task as a row of a table with the "
            "columns ID and Status whose lines open with `|` (a file that holds no task is no board: give it a name that does "
            "not open with 02_tasks)"
        )
        for n, _ in zip(prose, range(8)):
            unread.append((n, why))
            why = "another line of that board"
    if unread:
        return [], [f"line {n + 1}: {why}: {lines[n].strip(SPACE)}" for n, why in sorted(unread)]
    return tasks, []


def belongs(name, id_):
    """Whether `name` is the task `id_` itself or one of its rounds and roles (`<id>-r2`, `<id>-r2-qc`, `<id>-qc`), as
    clean-task reads them; a longer number and `<id>-3` are other tasks.
    """
    return name.startswith(id_) and OF_TASK.fullmatch(name, len(id_)) is not None


def names(folder):
    """The sorted entries of a folder, without those whose names are not UTF-8."""
    out = []
    try:
        entries = os.listdir(folder)
    except OSError:
        return out
    for name in entries:
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            continue
        out.append(name)
    return sorted(out)


def archive_entry(args):
    """`archive-entry <archive>`: what the digest says of it: the spec's title, else the first line of its goal, when that is
    plain English, the finished rows of its boards and the IDs of the open ones.
    """
    if len(args) != 1:
        return 64

    def read(name):
        try:
            with open(os.path.join(args[0], name), "rb") as fh:
                return fh.read().decode("utf-8")
        except (OSError, ValueError):
            return ""

    lines = [line.strip(SPACE) for line in text_lines(read("01_spec.md"))]
    title = next((line[2:] for line in lines if line.startswith("# ")), None)
    if title is None:
        goal = lines[lines.index("## Goal") + 1:] if "## Goal" in lines else []
        title = next(filter(None, goal), "")
    while title.startswith("Spec:"):
        title = title[len("Spec:"):]
    title = title.strip(SPACE)
    parts = []
    if title and not any(c < " " or "\x7f" <= c <= "\x9f" or (c.isalpha() and not c.isascii()) for c in title):
        parts.append(title[:120])
    finished = total = 0
    unfinished = []
    for name in names(args[0]):
        if name == "02_tasks.md" or is_second_board(name):
            for row in board_rows(text_lines(read(name))).rows:
                if row.status is None:
                    continue
                total += 1
                if row.finished():
                    finished += 1
                elif row.id not in unfinished:
                    unfinished.append(row.id)
    if total:
        said = f"{finished} of {total} rows finished"
        if unfinished:
            said += ", open: " + ", ".join(unfinished[:12])
        if len(unfinished) > 12:
            said += f" and {len(unfinished) - 12} more"
        parts.append(said)
    print("; ".join(parts))
    return 0


def note_blocks(lines):
    """The notes between the lines of a `## Notes` section, each with its kind and key; the pointer to the log is no note."""
    blocks = []
    i = 0
    while i < len(lines):
        head = lines[i]
        j = i + 1
        pointer = POINTER.match(head)
        # a blank line ends a note only when no indented line follows; the pointer, thrown away below, is one line
        while head.strip(SPACE) and not pointer:
            following = next((n for n in range(j, len(lines)) if lines[n].strip(SPACE)), None)
            if following is None or not lines[following].startswith((" ", "\t")):
                break
            j = following + 1
        keyed = KEYED.match(head)
        if PINNED_HEAD.match(head):
            blocks.append(Block(PINNED, None, lines[i:j], i))
        elif keyed:
            blocks.append(Block(NOTE, keyed[1] or keyed[2], lines[i:j], i))
        elif not pointer:
            blocks.append(Block(TIMED if TIMED_HEAD.match(head) else NOTE, None, lines[i:j], i))
        i = j
    return blocks


def naming(ids):
    """A test whether a text names one of the task IDs as a whole word; None without IDs."""
    ids = sorted(set(ids), key=len, reverse=True)
    if not ids:
        return None
    # a cell of any length may be an ID, and a pattern made of a very long one takes seconds to compile and to search
    long = tuple(id_ for id_ in ids if len(id_) > 100)
    pattern = "|".join(map(re.escape, ids[len(long):]))
    pattern = re.compile(rf"(?<![\w-])({pattern})(?![\w-])") if pattern else None

    def named(text):
        return (pattern is not None and pattern.search(text) is not None) or (
            bool(long) and any(names_long(text, found.start()) for found in WORD_START.finditer(text))
        )

    def names_long(text, at):
        return text.startswith(long, at) and any(
            text.startswith(id_, at) and WORD_END.match(text, at + len(id_)) for id_ in long
        )

    return named


def names_one(named, text):
    return named is not None and named(text)


def compact_board(args):
    return compact(args, lambda: None)


def compact(args, logged):
    """`compact_board`, with `logged` called once the notes are in the log and before the board is replaced."""
    usage = "usage: ai-dev-team-tool snippet compact-board <board> <log> <keep>"
    for _ in range(len(args), 3):
        print(usage, file=sys.stderr)
    if len(args) < 3:
        return 64
    board, log, keep = args[:3]
    keep = number(keep.lstrip("+")) if re.fullmatch(r"\+?[0-9]+", keep) else None
    if keep is None:
        print(usage, file=sys.stderr)
        return 64

    def failed(why):
        print(f"compact-board: {why}", file=sys.stderr)
        return 1

    try:
        with open(board, "rb") as fh:
            read = fh.read()
        text = read.decode("utf-8")
    except OSError as error:
        return failed(error_text(error, board))
    except UnicodeDecodeError:
        return failed(f"{board}: not UTF-8 text")
    lines = text.split("\n")
    start = next((n for n, line in enumerate(lines, 1) if line.strip(SPACE) == "## Notes"), None)
    if start is None:
        print("COST-22 compact-board: no `## Notes` section; nothing moved")
        return 0
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    rows = board_rows(lines)
    blocks = note_blocks(lines[start:end])
    of_open = naming(r.id for r in rows.rows if not r.finished())
    timed = [n for n, block in enumerate(blocks) if block.kind == TIMED]
    recent = set(timed[max(0, len(timed) - keep):])
    last = {block.key: n for n, block in enumerate(blocks) if block.key in LATEST}

    def goes(n, block):
        if not block.body[0].startswith("- "):
            return False
        if block.kind == TIMED:
            # without a readable Status column nothing tells finished work apart, so timeline entries stay
            return rows.has_status and n not in recent and not names_one(of_open, "\n".join(block.body))
        if block.key == "resume add":
            return n < last.get("resume", -1)
        if last.get(block.key, n) == n:
            return False
        return block.key != "running" or not names_one(of_open, "\n".join(block.body))

    moved = {n for n, block in enumerate(blocks) if goes(n, block)}
    if not moved:
        print(f"COST-22 compact-board: {len(blocks)} notes, none to move")
        return 0

    before = 0
    for pointer in filter(None, map(POINTER.match, lines[start:end])):
        before = number(pointer[1]) or 0
    body = [line for n, block in enumerate(blocks) if n not in moved for line in block.body]
    first = next((n for n, line in enumerate(body) if TIMED_HEAD.match(line)), len(body))
    body.insert(
        first,
        f"- log: {before + len(moved)} earlier notes in 02_tasks-log.md (finished work, superseded resume and eta notes; read "
        "it only for the ETA basis or a question about past work)",
    )
    new = "\n".join(lines[:start] + body + lines[end:]).encode("utf-8")
    changed = f"{board} changed while its notes moved; nothing replaced, run it again"
    if read_bytes(board) != read:
        return failed(changed)
    try:
        append(log, ["\n".join(blocks[n].body) for n in sorted(moved)])
    except OSError as error:
        return failed(error_text(error, log))
    logged()

    tmp = board + ".tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(new)
        replaced = swap.put_if(tmp, board, read)
    except OSError as error:
        return failed(error_text(error, board))
    if replaced or read_bytes(tmp) == new:
        try:
            os.remove(tmp)
        except OSError:
            pass
    else:
        failed(f"{tmp} holds what was written to the board between the two exchanges")
    if not replaced:
        return failed(changed)
    print(
        f"COST-22 compact-board: moved {len(moved)} of {len(blocks)} notes to 02_tasks-log.md; board {len(read) // 1024} KB "
        f"-> {len(new) // 1024} KB"
    )
    return 0


def read_bytes(path):
    """The bytes of a file; None when it cannot be read."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def append(log, notes):
    with open(log, "a+b") as fh:
        fh.seek(0)
        was = fh.read().decode("utf-8", "replace")
        ours = "" if was.endswith("\n") else "\n"
        if not was:
            ours = "# Task board log \u2014 notes moved off the board (rule-checks.sh compact-board)\n\n"
        # a run that ended in a conflict has logged its notes, and others may have written to the log since
        there = f"\n{was}\n"
        fh.write((ours + "".join(f"{note}\n" for note in notes if f"\n{note}\n" not in there)).encode("utf-8"))


def unsure_lines(board):
    """The lines that may be tasks and are no row."""
    ids = {r.id for r in board.rows if r.status is not None}
    return {n for n, _ in board.unread}.union(board.maybe, (r.line for r in board.rows if r.id not in ids))


def notes_read(lines, board, unsure):
    """The line numbers of the `## Notes` section, and the blocks of every note of the board."""
    notes = notes_of(lines)
    row_lines = {r.line for r in board.rows}
    # notes stand in other sections too, so every line that is no heading, table or row is read as one
    noted = [
        ""
        if n in row_lines or n in unsure or (n not in notes and (line.startswith("#") or table_line(line)))
        else line
        for n, line in enumerate(lines)
    ]
    return notes, [b for b in note_blocks(noted) if any(line.strip(SPACE) for line in b.body)]


def board_open(args):
    """`board-open <board>`: what a session that takes the run over acts on. Prints to stdout and changes nothing; the last
    lines name what was left out and the board lines where it stands.
    """
    path = arg(args, 0, "board-open <board>")
    try:
        with open(path, "rb") as fh:
            lines = text_lines(fh.read().decode("utf-8", "replace"))
    except OSError as error:
        print(f"board-open: {error_text(error, path)}", file=sys.stderr)
        return 1
    board = board_rows(lines)
    rows = [r for r in board.rows if r.status is not None]
    finished_rows = [r for r in rows if r.finished()]
    open_rows = [r for r in rows if not r.finished()]
    if board.has_status:
        print("open rows:")
    else:
        print("no task table found (one with the columns ID and Status)")
    print_rows(lines, open_rows)

    unsure = unsure_lines(board)
    section(
        "lines that may be tasks and are no row",
        [(n, f"line {n + 1}: {short(lines[n].strip(SPACE), n, 200)}") for n in sorted(unsure)],
        20,
    )
    notes, blocks = notes_read(lines, board, unsure)
    prose, blocks = split_by(blocks, lambda b: b.key is None and not b.body[0].startswith("- ") and b.at not in notes)
    other = [(at, short(line, at, 200)) for b in prose for at, line in enumerate(b.body, b.at) if line.strip(SPACE)]
    # the head of the board says what it is, so this section keeps its first lines
    section("other text of the board", other, 8, first=True)
    headings = [
        (n, f"line {n + 1}: {short(line, n, 80)}")
        for n, line in enumerate(lines)
        if line.startswith("## ") and line.strip(SPACE) != "## Notes"
    ]
    section("sections of the board", headings, 12)
    print_notes(blocks, open_rows, finished_rows)
    if board.has_status:
        print(f"board-open: {len(open_rows)} open rows, {len(finished_rows)} finished rows left out")
    return 0


def split_by(items, test):
    yes, no = [], []
    for item in items:
        (yes if test(item) else no).append(item)
    return yes, no


def print_rows(lines, open_rows):
    long = sum(len(lines[r.line].encode("utf-8")) for r in open_rows) > 3000
    many = long and len(open_rows) > 20

    def kept(name):
        return not many or name.startswith(KEPT)

    header = None
    for row in open_rows:
        above = lines[row.header]
        head = names_of(cells_of(above, table_line(above)))
        if header != row.header:
            header = row.header
            print(narrow(above, head, kept) if many else above.strip(SPACE))
            left_out = [name for name in head if not kept(name)]
            if left_out:
                print(f"(columns left out: {', '.join(left_out)})")
        line = lines[row.line]
        line = narrow(line, head, kept) if long and row.fits else line.strip(SPACE)
        doubt = ""
        if row.doubt() is not None:
            doubt = "  (status unclear, read as open)" if row.fits else "  (cells do not fit the header)"
        print(line + doubt)


def newest_notes(blocks, resume):
    """The timeline notes after the `resume:` note, or without one the last ten: what no later note sums up."""
    timed = [n for n, b in enumerate(blocks) if b.kind == TIMED]
    return set(timed[-10:] if resume is None else (n for n in timed if n > resume))


def holds_of(lines, blocks, board, unsure):
    """([(line number, text)], line numbers): what waits for the user, in the order of the board and shortened to the part
    that says so, and the holds that name finished tasks only. Those of the task rows and of the `resume:` note, which are
    printed whole, are left out."""
    last = {b.key: n for n, b in enumerate(blocks) if b.key is not None}
    newest = newest_notes(blocks, last.get("resume"))
    rows = [r for r in board.rows if r.status is not None]
    of_over = naming(r.id for r in rows if r.finished())
    of_open = naming(r.id for r in rows if not r.finished())
    headings = [(n, line) for n, line in enumerate(lines) if line.startswith("#")]
    held, settled = [(n, told(lines[n])) for n in unsure if HOLD.search(lines[n])], []
    for n, block in enumerate(blocks):
        if (block.key or "").startswith("resume") or last.get(block.key, n) != n or "phase0:" in block.body[0]:
            continue
        heading = next((line for at, line in reversed(headings) if at < block.at), "")
        found = [at for at, line in enumerate(block.body)
                 if (OPENS_HOLD.match if at else HOLD.search)(line) or not at and HOLD.search(heading)]
        if not found:
            continue
        whole = "\n".join(block.body)
        if n not in newest and names_one(of_over, whole) and not names_one(of_open, whole):
            settled.append(block.at)
        else:
            held.append((block.at, told(*(line for at, line in enumerate(block.body) if at >= found[0] or not at))))
    return sorted(held), settled


def told(head, *more):
    """A hold in one line: its beginning, and all from the sentence on that says it waits for the user."""
    head = head.strip(SPACE).removeprefix("- ")
    says = HOLD.search(head)
    if says and says.start() > 60:
        begins = max(head.rfind(end, 0, says.start()) + 2 for end in (". ", "; ", ": "))
        begins = max(begins, says.start() - 100)
        head = f"{head[:40]} \u2026 {head[begins:]}" if begins > 60 else head
    elif not says and more and len(head) > 60:
        head = head[:60]
    return " \u2026 ".join([head, *(line.strip(SPACE) for line in more if line.strip(SPACE))])


def print_notes(blocks, open_rows, finished_rows):
    last = {b.key: n for n, b in enumerate(blocks) if b.key is not None}
    resume = last.get("resume")
    texts = ["\n".join(b.body).rstrip(SPACE) for b in blocks]
    timed = [n for n, b in enumerate(blocks) if b.kind == TIMED]
    newest = newest_notes(blocks, resume)
    of_over = naming(r.id for r in finished_rows)
    of_open = naming(r.id for r in open_rows)

    def after(n):
        return n in newest

    past = []
    for row in open_rows:
        id_ = naming([row.id])
        past.append((row.id, [n for n in timed if not after(n) and names_one(id_, texts[n])]))
    latest = {of[-1] for _, of in past if of}
    held, decided, standing, newer, plan = [], [], [], [], []
    superseded, finished, older, settled = [], [], [], []
    shown = set()

    def cut(block):
        kept = "\n".join(short(line, at, 200) for at, line in enumerate(block.body[:4], block.at)).rstrip(SPACE)
        more = f"\n  \u2026 (to line {block.at + len(block.body)})" if len(block.body) > 4 else ""
        return block.at, kept + more

    for n, block in enumerate(blocks):
        at, key, whole = block.at, block.key, texts[n]
        is_timed = block.kind == TIMED
        holds = HOLD.search(block.body[0])
        if key == "resume add":
            current = resume is None or n > resume
        else:
            current = key is None or last[key] == n
        if not current:
            superseded.append(at)
        elif key and key.startswith("resume"):
            plan.append(whole)
        elif key or "phase0:" in block.body[0]:
            standing.append(cut(block))
        elif is_timed and after(n):
            newer.append((at, whole))
        elif names_one(of_over, whole) and not names_one(of_open, whole):
            finished.append(at)
            if holds:
                settled.append(at)
        elif holds:
            held.append((at, whole))
        elif is_timed and DECISION.search(whole):
            decided.append(cut(block))
        elif not is_timed or n in latest or MARKER.search(whole):
            standing.append(cut(block))
        else:
            older.append(at)
            continue
        shown.add(n)
    section("held for the user", held, len(held))
    section("standing notes, and the newest older note of each open task", standing, 12)
    section("older notes with a decision of the user", decided, 15)
    plan = "\n".join(plan)
    if resume is not None:
        print(f"\nthe `resume:` note:\n{plan}")
        section("newer than the `resume:` note, which may be stale", newer, 12)
    else:
        print(f"\nno `resume:` note, only an addition to one:\n{plan}" if plan else "\nno `resume:` note")
        section("the newest timeline notes", newer, 12)

    print("\nleft out (the rest of a task: grep -n <task> 02_tasks.md):")
    for id_, of in past:
        left = [blocks[n].at for n in of if n not in shown]
        if left:
            print(f"{id_}: {places(left)}")
    counts = [
        f"{len(at)} {what} (lines {at[0] + 1}-{at[-1] + 1})" if at else f"0 {what}"
        for at, what in ((superseded, "superseded"), (finished, "of finished tasks"), (older, "older timeline"))
    ]
    print(f"notes: {', '.join(counts)}")
    if settled:
        print(f"holds for the user among them: {places(settled)}")


def places(at):
    """`line 3`, or the numbers of several board lines; a long list by its newest ones and where the others begin."""
    old, new = at[:-12], at[-12:]
    first = f"{len(old)} from {old[0] + 1} on, then " if old else ""
    return f"line{'s' if len(at) > 1 else ''} {first}{', '.join(str(n + 1) for n in new)}"


def section(title, items, cap, first=False):
    """Prints the newest `cap` items under the title, or the first ones, and names the board lines of the others."""
    if not items:
        return
    more = max(0, len(items) - cap)
    if first:
        items, rest = items[: len(items) - more], items[len(items) - more:]
    else:
        items, rest = items[more:], items[:more]
    print(f"\n{title}:")
    for _, text in items:
        print(text)
    if more:
        print(f"{more} more: board {places([at for at, _ in rest])}")


def short(line, at, most):
    """A line of the board, cut at `most` characters with its number."""
    return f"{line[:most]}\u2026 (line {at + 1})" if len(line) > most else line


def narrow(line, head, kept):
    """The `kept` cells of a row, its ID and Status whole, its Task cut at 60 characters and each other one at 40."""
    out = []
    for i, (at, cell) in enumerate(cells_of(masked(line), table_line(line))):
        name = head[i] if i < len(head) else ""
        if not kept(name):
            continue
        text = line[at:at + len(cell)].strip(SPACE)
        most = 60 if name in ("task", "title") else 40
        out.append(text if name in ("id", "status") or len(text) <= most else f"{text[:most]}\u2026")
    return f"| {' | '.join(out)} |"
