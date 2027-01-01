"""`close-batch <TEAM_STATE> [<running board> | all]` (COST-22): the finished tasks of the other boards go to an archive,
their open rows to the running board, which ends as `02_tasks.md`; `all` closes every board and leaves only open rows.

Nothing moves on a guess: a board is read whole or the close is refused with the lines it cannot read, the leader names
the running board among several, and an entry leaves the workspace only when its name is that of a finished task which no
board left there names. What stays is printed.

It may be killed between any two changes, and the next run goes on from what `closing/` holds: `running.<board | all>` is
what the first run closed, `next` the new board with `new` as its twin, the other boards copies. The turning point is the
step in which `next` and `02_tasks.md` change places: before it nothing has moved and a run starts over, after it no open
row is only on an old board, so there is no moment without a board and none with a row missing from the workspace. What the
board was comes out at `next` and is then called `before`.

No version of the board is destroyed unread. One that a writer left there up to the turn, or wrote through a handle it
held, stays in the workspace as a second board, whose open rows the same command carries. An older copy written over the
new board takes the carried rows off it: the close then stops with `closing/` kept and prints the rows, and `lost-rows`
keeps the archive from a prune for as long as such a row is on no board.
"""
import os
import re
import stat
import sys
import time

from . import swap
from .board import (
    CARRIED,
    DOUBT_FIX,
    LATEST,
    PINNED,
    ROLES,
    SPACE,
    belongs,
    board_rows,
    in_use,
    is_second_board,
    names,
    names_one,
    naming,
    note_blocks,
    number,
    read_bytes,
    read_ignoring,
    row_states,
    task_rows,
    text_lines,
)

BOARD = "02_tasks.md"
ALL = "all"
RUNNING = "running."
# The board the turn replaced, in `closing/`.
BEFORE = "before"
# The new board in `closing/` until the turn, and its twin: `next` differs from it once the turn is made.
NEXT = "next"
TWIN = "new"
# The twin once the turn is settled: the board as the close made it, which `missing` compares with the boards there are.
KEPT = "board-at-close.md"
LOG = "02_tasks-log.md"
# How the name of a board begins that a writer left while the close replaced it.
WRITTEN = "02_tasks-before-close_"
# How the note of a row that took a new ID goes on; it keeps the files of the old ID in the workspace.
EITHER = ": a note or file that says"
# The code of a run that a test stopped as a kill would, `closing/` left as it is.
STOPPED = 75

NUMBERED = re.compile(r"[0-9]{2}_(?=.)", re.DOTALL)


class Refused(Exception):
    """Ends the close with an exit code and why."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code
        self.why = why


def close_batch(args):
    if len(args) not in (1, 2):
        return 64
    try:
        lines = close(args[0], args[1] if len(args) == 2 else None)
    except Refused as refused:
        print(f"COST-22 close: {refused.why}", file=sys.stderr)
        return refused.code
    for line in lines:
        print(f"COST-22 close: {line}")
    return 0


def system_text(error):
    if error.errno is None:
        return str(error)
    return f"{error.strerror} (os error {getattr(error, 'winerror', None) or error.errno})"


def failed(path, error):
    return Refused(1, f"{path}: {system_text(error)}; run it again once this is solved")


def is_board(name):
    return name == BOARD or is_second_board(name)


def read_boards(folder, lossy):
    """The boards of `folder` with their text; one that is not UTF-8 is an error, or read as far as it is with `lossy`."""
    boards = {}
    for name in filter(is_board, names(folder)):
        path = os.path.join(folder, name)
        try:
            with open(path, "rb") as fh:
                boards[name] = fh.read().decode("utf-8", "replace" if lossy else "strict")
        except OSError as error:
            raise failed(path, error) from None
        except UnicodeDecodeError:
            raise Refused(1, f"nothing moved: {path} is not UTF-8 text") from None
    return boards


def unread_of(name, text):
    return "".join(f"\n  {name} {line}" for line in task_rows(text)[1])


def rows_of(name, text):
    rows, unread = task_rows(text)
    if unread:
        raise Refused(1, f"nothing moved:{unread_of(name, text)}")
    return rows


def task_part(name):
    """What an entry's name says of its task: `<id>-r2` for `04_dev_<id>-r2.md` and `review_<id>-r2.md`, a folder's whole
    name.
    """
    numbered = NUMBERED.match(name)
    role, found, rest = (name[3:] if numbered else name).partition("_")
    if found and (numbered or role in ROLES.split("|")):
        return rest.rpartition(".")[0] if "." in rest else rest
    return name


def owner(name, finished, unfinished):
    """The finished task an entry belongs to, or None. Of two verifiers on one task each writes
    `05_verify_<id>-<group>.md`, which an unfinished task `<id>-<group>` keeps."""
    part = task_part(name)
    found = next((id_ for id_ in sorted(finished) if belongs(part, id_)), None)
    if found is None and name.startswith("05_verify_"):
        near = [id_ for id_ in finished | unfinished if part == id_ or part.startswith(id_ + "-")]
        found = max(near, key=len, default=None)
    return found if found in finished else None


def close(state, which, steps=None):
    """Closes as the module text says, making at most `steps` changes on disk, so that a test can stop it like a kill.
    Returns what to print, or raises Refused with the exit code and why.
    """
    left = [steps]

    def before(_):
        if left[0] is None:
            return True
        left[0] -= 1
        return left[0] >= 0

    return close_with(state, which, before)


def close_with(state, which, before):
    """The same, with `before` called ahead of each change with the path it makes; false stops the run there."""
    state = os.fspath(state)
    run = Close(state, before)
    said = []
    left = names(run.closing)
    begun = next((n[len(RUNNING):] for n in left if n.startswith(RUNNING)), None)
    turned = False
    if any(map(is_board, left)):
        # `next` is gone or holds what the board was; a file that cannot be read is never taken for a copy
        staged, twin = (read_bytes(os.path.join(run.closing, name)) for name in (NEXT, TWIN))
        turned = staged is None or twin is None or staged != twin
    if turned:
        run.finish(state, said)
        if which is None or which == begun:
            return said
        begun = None
    else:
        run.drop_copies(left)
    boards = read_boards(run.ws, False)
    running = run.running(begun if which is None else which, boards, said)
    if running is not None:
        run.begin(running, boards, said)
        # the board is replaced, so no later run says again what the close did to its rows
        try:
            run.finish(state, said)
        except Refused as refused:
            raise Refused(refused.code, "\nCOST-22 close: ".join([refused.why, *said])) from None
    return said


class Close:
    def __init__(self, state, before):
        self.ws = os.path.join(state, "workspace")
        self.closing = os.path.join(state, "closing")
        self.before = before

    def change(self, path, act):
        if not self.before(path):
            raise Refused(STOPPED, "stopped")
        try:
            return act(path)
        except OSError as error:
            raise failed(path, error) from None

    def drop_copies(self, left):
        """Removes what a run left before its turning point: copies only."""
        for name in left:
            if not (is_board(name) or name in (BEFORE, NEXT, TWIN) or name.startswith(RUNNING)):
                raise Refused(1, f"nothing moved: closing/{name} is not from this command; move it out of closing/")
        # the boards first: with one of them and no `next`, or no twin of it, the turn counts as made
        for name in sorted(left, key=lambda n: not is_board(n)):
            self.change(os.path.join(self.closing, name), os.remove)
        if os.path.isdir(self.closing):
            self.change(self.closing, os.rmdir)

    def running(self, which, boards, said):
        """The board that goes on, or `all`; None when no board closes. Refuses what the close cannot be sure of."""
        there = ", ".join(boards)
        if not boards:
            raise Refused(64, f"no board in {self.ws}")
        if which is None:
            if len(boards) > 1:
                how = "name the board this session works from as the last argument, or `all` when none of them runs"
                raise Refused(64, f"nothing moved: {how}: {there}")
            which = next(iter(boards))
        elif which != ALL and which not in boards:
            raise Refused(64, f"nothing moved: no board {which}; there are {there}")
        for name in boards:
            if in_use(os.path.join(self.ws, name)):
                raise Refused(1, f"nothing moved: {name} has an `in use` note of another session")
        unread = "".join(unread_of(name, text) for name, text in boards.items())
        if len(boards) == 1:
            ((only, text),) = boards.items()
            if which != ALL or not (unread or any(row.finished() for row in task_rows(text)[0])):
                self.alone(only, text, which, said)
                return None
        if unread:
            how = "make each a row of a table with the columns ID and Status"
            raise Refused(1, f"nothing moved: these lines may be tasks that no row stands for; {how}:{unread}")
        return which

    def alone(self, only, text, which, said):
        if only != BOARD:
            self.change(os.path.join(self.ws, BOARD), lambda path: os.replace(os.path.join(self.ws, only), path))
            said.append(f"{only} goes on as {BOARD}")
            return
        said.append("nothing to close: one board, and `all` was not asked or no row of it is finished")
        doubts = row_states(text)[2]
        if which == ALL and doubts:
            said.append(f"these rows count as open, though they may be over: {', '.join(doubts)}; {DOUBT_FIX}")

    def begin(self, which, boards, said):
        """Stages the new board and the copies, then turns: `next` and the board change places unless a board changed
        meanwhile. A failure before the turn leaves no `closing/`.
        """
        running = boards.get(which)
        old = {name: text for name, text in boards.items() if name != which}
        merged = self.merged(which, running, old, said)
        try:
            turned = self.stage(which, running or "", boards, old, merged)
            why = Refused(1, "nothing moved: a board changed while the close read it; run it again")
        except Refused as refused:
            if refused.code == STOPPED:
                raise
            turned, why = False, refused
        if not turned:
            try:
                self.drop_copies(names(self.closing))
            except Refused:
                pass
            raise why
        if running is not None and which != BOARD:
            said.append(f"{which} goes on as {BOARD}")

    def stage(self, which, running, boards, old, merged):
        def first(path):
            os.makedirs(self.closing, exist_ok=True)
            write(path, running)

        self.change(os.path.join(self.closing, RUNNING + which), first)
        for name in (TWIN, NEXT):
            self.change(os.path.join(self.closing, name), lambda path: write(path, merged))
        for name, text in old.items():
            self.change(os.path.join(self.closing, name), lambda path: write(path, text))
        try:
            if read_boards(self.ws, False) != boards:
                return False
        except Refused:
            return False
        staged = os.path.join(self.closing, NEXT)

        def turn(path):
            if BOARD in boards:
                swap.put(staged, path, os.path.join(self.closing, BEFORE))
                return True
            try:
                swap.place(staged, path)
            except FileExistsError:
                return False
            return True

        return self.change(os.path.join(self.ws, BOARD), turn)

    def settle(self):
        """After the turn: what the board was, left at `next` by the exchange, is called `before`, and the twin takes its
        last name.
        """
        for name, last in ((NEXT, BEFORE), (TWIN, KEPT)):
            path = os.path.join(self.closing, name)
            if os.path.lexists(path):
                self.change(os.path.join(self.closing, last), lambda target: os.replace(path, target))

    def carried(self):
        """Stops the close while an open row of a board it closed, or of the board that went on, is not on the board: an older
        copy written over the new board leaves such a row in `closing/` alone.
        """
        board = os.path.join(self.ws, BOARD)
        lost = missing(self.closing, [read_ignoring(board), read_ignoring(os.path.join(self.ws, LOG))])
        if not lost.rows and not lost.held:
            return
        why = (
            "lacks open rows or notes held for the user that this close left on it, as after an older copy of the board is "
            "written over it"
        )
        how = []
        if lost.rows:
            how.append(
                f"add these rows to it above its `## Notes` ({self.closing} holds their boards), with the status `dropped` for "
                "one taken off by hand"
            )
        if lost.held:
            how.append(f"put these notes back as printed, one the user answered or reworded into {LOG} instead")
        raise Refused(1, f"{board} {why}; {'; '.join(how)}; then run this again:{lost.text()}")

    def merged(self, which, running, old, said):
        """The running board's text with the open rows of each old board in a section above its first table, so that a row
        added below a table or at the end is read as before, and the notes of those rows at the top of its notes.
        """
        base = "# Task board\n" if running is None else running
        ran = text_lines(running or "")
        taken = {row.id: Taken(row, ran[row.line], which) for row in rows_of(which, running or "")}
        used = "\n".join([*old.values(), base]) + read_ignoring(os.path.join(self.ws, LOG))
        for folder in ("", "qa-artifacts", ".task-base"):
            used += "\n".join(names(os.path.join(self.ws, folder)))
        tables = notes = ""
        doubted = False
        for name, text in old.items():
            lines = text_lines(text)
            rows = rows_of(name, text)
            open_rows = [row for row in rows if not row.finished()]
            # the board itself as a writer left it: only what differs from the board that goes on is said or carried
            written = name.startswith(WRITTEN)
            for row in rows if written else ():
                line = lines[row.line].strip(SPACE)
                there = on_board(taken, row)
                if there and there.line.strip(SPACE) != line:
                    said.append(
                        f"{row.id} of {name} was written as `{line}` while the close replaced the board; {which} holds the row "
                        "as the close read it: set there what changed"
                    )
            section = Section()
            for row in open_rows:
                line = lines[row.line]
                there = on_board(taken, row)
                if there and written:
                    continue
                why = row.doubt()
                if why is not None:
                    said.append(f"{row.id} of {name} goes on as an open row: {why}")
                    doubted = True
                if there:
                    other = there.other(row)
                    said.append(
                        f"{row.id} of {name} is already on {there.source} with the same text: the row is not added again, its "
                        f"notes are{f'; {other}' if other else ''}"
                    )
                    continue
                id_ = row.id
                if id_ in taken:
                    id_ = free_id(row.id, used)
                    used += f"\n{id_}"
                    line = line[:row.id_at] + id_ + line[row.id_at + len(row.id):]
                    notes += f"- {id_} was {row.id} on {name}{EITHER} {row.id} may be of either task\n"
                    said.append(f"{row.id} of {name} is now {id_} on {BOARD}")
                taken[id_] = Taken(row, line, name)
                section.add(lines, row, line)
            tables += section.under(name)
            notes += self.carried_notes(name, note_blocks(lines), naming(row.id for row in open_rows), base, said)
        for name, text in old.items() if which == ALL else ():
            for row in rows_of(name, text):
                there = on_board(taken, row) if row.finished() else None
                why = there and there.other(row)
                if why:
                    said.append(f"{row.id} of {there.source} goes on as an open row, and {name} has it with the same text; {why}")
        if doubted:
            said.append(f"for the rows that go on as open though they may be over: {DOUBT_FIX}")
        if not tables and not notes:
            return base
        return placed(base, tables, notes)

    @staticmethod
    def carried_notes(name, blocks, theirs, base, said):
        last = {block.key: n for n, block in enumerate(blocks) if block.key in ("resume", "hand-off")}
        notes = ""
        for n, block in enumerate(blocks):
            body = "\n".join(block.body)
            if not body.startswith("- "):
                continue
            text = body[2:]
            passing = block.key in LATEST or "phase0:" in body
            named = names_one(theirs, body)
            held = held_for_user(body)
            newest = last.get(block.key) == n
            # a newer note of the running board would pass for the one that replaces it, so the key is not at its head
            if newest and (named or held):
                note = f"- from {name}, {text}"
            elif not passing and (block.kind == PINNED or named or (held and text.startswith("from 02_tasks"))):
                note = body
            else:
                if newest:
                    said.append(f"not carried, as it names no open row and holds nothing for the user: {name}: {text}")
                continue
            if note not in base:
                notes += f"{note}\n"
                if newest:
                    said.append(f"the last {block.key} note of {name} goes on in the notes of {BOARD}")
        return notes

    def finish(self, state, said):
        """After the turning point: the boards `closing/` holds leave the workspace, then the entries named after their
        finished tasks, then `closing/` becomes the archive. An entry that cannot move stays and is named.
        """
        left = names(self.closing)
        self.carried()
        closed = []
        for name in left:
            original = name[len(RUNNING):] if name.startswith(RUNNING) else name
            board = os.path.join(self.ws, original)
            if not is_second_board(original) or not os.path.exists(board):
                continue
            if read_bytes(os.path.join(self.closing, name)) != read_bytes(board):
                why = "changed after its rows moved to 02_tasks.md; copy its new lines there, delete it, then run this again"
                raise Refused(1, f"{board} {why}")
            closed.append(board)
        self.settle()
        for board in closed:
            self.change(board, os.remove)
        staying = self.staying(left)
        finished, unfinished, open_count, doubtful = set(), set(), 0, []
        now = read_ignoring(os.path.join(self.ws, BOARD))
        for name, text in read_boards(self.closing, True).items():
            lines = text_lines(text)
            for at in board_rows(lines).maybe:
                line = lines[at].strip(SPACE)
                if line in now:
                    continue
                cut = f"{line[:160]}\u2026" if len(line) > 160 else line
                doubtful.append(
                    f"{name} line {at + 1}: not carried, as it is no task row for sure; put it on {BOARD} when it is an open "
                    f"task: {cut}"
                )
            rows, unread = task_rows(text)
            if unread:
                said.append(f"nothing of closing/{name} moves: its rows cannot be read any more")
                open_count += 1
                continue
            open_count += sum(not row.finished() for row in rows)
            finished.update(row.id for row in rows if row.finished())
            unfinished.update(row.id for row in rows if not row.finished())
        # first, so that the lines the leader has to act on stand last
        said[:0] = doubtful
        everything = open_count == 0 and RUNNING + ALL in left
        begun = 0.0
        if left:
            first = next((n for n in left if n.startswith(RUNNING)), left[0])
            try:
                begun = os.stat(os.path.join(self.closing, first)).st_mtime
            except OSError:
                pass
        shared = ("qa-artifacts", ".task-base")
        moves, stay, others = [], [], 0
        for path, name in self.entries(shared):
            id_ = owner(name, finished, unfinished)
            if id_ is not None and names_one(naming([id_, task_part(name)]), staying):
                stay.append(f"{path} (a board there names {id_})")
            elif id_ is None and not everything:
                others += 1
            else:
                moves.append(path)
        unnamed = count_unnamed(self.ws)
        for path in moves:
            self.take(os.path.join(self.ws, path), os.path.join(self.closing, path), begun, path, stay)
        self.late(stay)
        self.carried()
        history = read_ignoring(os.path.join(state, "memory/history.md"))
        archive = free_stamp(
            "workspace_{}", lambda name: os.path.lexists(os.path.join(state, name)) or name in history
        )
        self.change(self.closing, lambda path: os.replace(path, os.path.join(state, archive)))
        try:
            for name in shared:
                os.rmdir(os.path.join(self.ws, name))
        except OSError:
            pass
        said.append(
            f"{len(finished)} finished tasks went to {archive}, {open_count} open rows are on {BOARD}; name {archive} in the "
            "batch's entry in memory/history.md now (dev-team references/team-paths.md §6): a later prune-archives deletes it"
        )
        if stay:
            said.append(f"left in the workspace: {', '.join(stay)}")
        if others:
            rule = "an entry moves only when its name is that of a finished task of a closed board"
            said.append(f"{others} more entries stay: {rule}; the rest goes with `all` once no row is open")
        if unnamed:
            said.append(f"{unnamed} entries stay whose names are not UTF-8")

    def entries(self, shared):
        """The path in the workspace and the name of each entry that is no board; of a shared folder those inside it."""
        for name in names(self.ws):
            if name in shared:
                for inside in names(os.path.join(self.ws, name)):
                    yield f"{name}/{inside}", inside
            elif not is_board(name):
                yield name, name

    def late(self, stay):
        """What the turn took out of the board's place goes when it is the text the close read. Any other text was written up
        to the turn, or later through a handle opened before it: that board stays in the workspace as a second board and is
        named.
        """
        before = os.path.join(self.closing, BEFORE)
        if not os.path.lexists(before):
            return
        copies = (os.path.join(self.closing, name) for name in (BOARD, RUNNING + BOARD))
        copy = next(filter(os.path.exists, copies), None)
        if copy is not None and read_bytes(copy) == read_bytes(before):
            self.change(before, os.remove)
            return
        name = free_stamp(f"{WRITTEN}{{}}.md", lambda name: os.path.lexists(os.path.join(self.ws, name)))
        self.change(os.path.join(self.ws, name), lambda path: swap.place(before, path))
        stay.append(
            f"{name} (the board as it was written while the close replaced it: run this again with {BOARD} as the last "
            f"argument, which puts its open rows on {BOARD})"
        )

    def staying(self, left):
        """What the workspace still says of tasks: the board that went on as it was before the close, the rows of the board
        now with the notes of IDs that changed, and any other board whole. Another note carried over keeps no task there.
        """
        was = (read_bytes(os.path.join(self.closing, name)) for name in left if name.startswith(RUNNING))
        staying = [text.decode("utf-8", "replace") for text in was if text is not None]
        for name, text in read_boards(self.ws, True).items():
            if name == BOARD and not task_rows(text)[1]:
                lines = text_lines(text)
                staying.extend(lines[row.line] for row in board_rows(lines).rows)
                staying.extend(line for line in lines if line.startswith("- ") and EITHER in line)
            else:
                staying.append(text)
        return "\n".join(staying)

    def take(self, source, target, begun, name, stay):
        """Moves `source` to `target`, but for the files changed after the close began, which are the new batch's, and for what
        the system refuses to move: both stay and are named.
        """
        try:
            meta = os.lstat(source)
        except OSError:
            return
        if not stat.S_ISDIR(meta.st_mode):
            if os.path.lexists(target):
                stay.append(f"{name} (the archive has a file of that name)")
                return
            if meta.st_mtime > begun:
                stay.append(f"{name} (changed since the close began)")
                return
        elif os.path.exists(target) or newer_inside(source, begun):
            for child in names(source):
                self.take(os.path.join(source, child), os.path.join(target, child), begun, f"{name}/{child}", stay)
            try:
                os.rmdir(source)
            except OSError:
                pass
            return

        def move(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                os.replace(source, path)
            except OSError as error:
                stay.append(f"{name} ({system_text(error)})")

        self.change(target, move)


def write(path, text):
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8"))


def free_stamp(form, taken):
    """`form` with the local time in it, or with the first minute after it that is not taken."""
    at = time.time()
    while True:
        name = form.format(time.strftime("%Y%m%d-%H%M", time.localtime(at)))
        if not taken(name):
            return name
        at += 60.0


def count_unnamed(folder):
    try:
        return len(os.listdir(folder)) - len(names(folder))
    except OSError:
        return 0


def newer_inside(folder, begun):
    try:
        entries = os.listdir(folder)
    except OSError:
        return False
    for entry in entries:
        path = os.path.join(folder, entry)
        try:
            meta = os.lstat(path)
        except OSError:
            continue
        if newer_inside(path, begun) if stat.S_ISDIR(meta.st_mode) else meta.st_mtime > begun:
            return True
    return False


def placed(base, tables, notes):
    """`base` with the carried sections above its first table and the carried notes at the top of its notes."""
    lines = re.findall(r"[^\n]*\n|[^\n]+", base)
    noted = next((n for n, line in enumerate(lines) if line.strip(SPACE) == "## Notes"), None)
    if noted is not None:
        notes = f"{lines[noted].rstrip(SPACE)}\n{notes}{''.join(lines[noted + 1:])}"
        if not tables:
            return "".join(lines[:noted]) + notes
    first = next((n for n, line in enumerate(lines) if line.lstrip(SPACE).startswith("|") or n == noted), len(lines))
    headings = [n for n, line in enumerate(lines[: first + 1]) if line.startswith("## ")]
    at = headings[-1] if headings else first
    above, below = "".join(lines[:at]).rstrip(SPACE), "".join(lines[at:noted])
    # a heading ends the carried sections, or the notes that stand above a board's rows when it had none
    batch = "\n## This batch\n\n" if below and not headings else ""
    blank = "\n"
    if noted is not None:
        return f"{above}\n{tables}{batch or blank}{below}{notes}"
    return f"{above}\n{tables}\n## Notes\n{notes}{batch}{below}"


class Taken:
    """A row of the board that goes on, and the board it is from."""

    def __init__(self, row, line, source):
        self.task = row.task
        self.line = line
        self.status = row.status or ""
        self.source = source

    def other(self, row):
        """What to say of the status of the same `row` on another board when it is not the one that stays."""
        status = row.status or ""
        if status == self.status:
            return None
        return f"its status there is `{status}`, the one that stays is `{self.status}`: set it if that is wrong"


def on_board(taken, row):
    """The row with the ID and the task text of `row` on the board that goes on."""
    there = taken.get(row.id)
    return there if there and there.task == row.task else None


class Section:
    """The rows of one board for the board that goes on, each under the header of its table."""

    def __init__(self):
        self.text = ""
        self.header = None

    def add(self, lines, row, line):
        if self.header != row.header:
            self.header = row.header
            head = lines[row.header]
            columns = head.strip(SPACE).strip("|").count("|") + 1
            self.text += f"\n{head}\n|{'---|' * columns}\n"
        self.text += f"{line}\n"

    def under(self, name):
        return f"\n{CARRIED}{name}\n{self.text}" if self.text else ""


def wording(row, line):
    """What a row says apart from its ID: its task text, or its whole line without the ID in a table with no such column."""
    if row.task != line:
        return row.task
    return line[:row.id_at] + line[row.id_at + len(row.id):]


class Missing:
    """What a close left on the board that is on no board now, to paste back; `held`: one of the notes is held for the user."""

    def __init__(self):
        self.rows = ""
        self.notes = ""
        self.held = False

    def text(self):
        """The rows as sections, and the notes apart, since a checklist item above the notes is no task row."""
        how = "\nCarried notes that are gone too, for its `## Notes`:\n" if self.notes else ""
        return self.rows + how + self.notes


def wordings(text):
    lines = text_lines(text)
    return [(row.id, wording(row, lines[row.line])) for row in board_rows(lines).rows if row.status is not None]


def missing(folder, live):
    """A row is there when `live` has its ID, its wording or an ID that adds a letter or a dash to its own; a row the close
    knew under that ID is another task, as is one with a new ID whose note is gone. An archive without `KEPT` is read from
    its copies: there a row took a new ID when another task had its own first, and only a note on the board names it.
    """

    def read(name):
        text = read_bytes(os.path.join(folder, name))
        return None if text is None else text.decode("utf-8", "replace")

    left = names(folder)
    copies = []
    for name in left:
        original = name[len(RUNNING):] if name.startswith(RUNNING) else name
        text = read(name) if is_board(original) else None
        if text is not None:
            copies.append((original, text))
    ran = next((name[len(RUNNING):] for name in left if name.startswith(RUNNING)), None)
    was = (read(RUNNING + ran) if ran is not None else None) or ""
    made = read(KEPT)
    if made is None:
        made = read(TWIN)
    boards = copies if made is None else [(BOARD if ran is None else ran, made)]
    here = [row for text in live for row in wordings(text)]
    held_here = {row for _, text in boards for row in wordings(text)}
    knew = {id_ for _, text in copies for id_, _ in wordings(text)}.union(id_ for id_, _ in held_here)
    live_lines = {line.rstrip(SPACE) for text in live for line in text_lines(text)}
    out = Missing()
    taken = wordings(was) if made is None else []
    for name, text in boards:
        lines = text_lines(text)
        closed = made is None and ran != name
        sections = []
        for row in board_rows(lines).rows:
            if row.status is None or row.finished():
                continue
            said = wording(row, lines[row.line])
            origin = next((line for line in lines if line.startswith(f"- {row.id} was ") and EITHER in line), None)
            renamed = closed and any(id_ == row.id and text != said for id_, text in taken)
            if closed:
                taken.append((row.id, said))

            def there(id_, text):
                if id_ == row.id:
                    return text == said or (not renamed and (origin is None or origin.rstrip(SPACE) in live_lines))
                if renamed and any(f"- {id_} was {row.id} on {name}{EITHER}" in text for text in live):
                    return True
                if text == said and (id_, said) not in held_here:
                    return True
                more = id_[len(row.id):]
                return id_.startswith(row.id) and more[:1] not in tuple("0123456789") and id_ not in knew

            if any(there(id_, text) for id_, text in here):
                continue
            above = next((line for line in reversed(lines[:row.line]) if line.startswith("## ")), "")
            source = above[len(CARRIED):] if above.startswith(CARRIED) else name
            if not sections or sections[-1][0] != source:
                sections.append((source, Section()))
            sections[-1][1].add(lines, row, lines[row.line])
        out.rows += "".join(section.under(source) for source, section in sections)
        for block in note_blocks(lines) if made is not None else ():
            note = "\n".join(block.body)
            if note.startswith("- ") and note not in was and block.body[0].rstrip(SPACE) not in live_lines:
                out.held = out.held or block.kind == PINNED or held_for_user(note)
                out.notes += f"{note}\n"
    return out


def held_for_user(note):
    note = note.lower()
    return "held for user" in note or "held for the user" in note


def lost_rows(args):
    """`lost-rows <archive> <TEAM_STATE>`: prints the open rows a close left on the board that are on no board of the
    workspace, of an unfinished close or of another archive, with the notes that went with them, and fails then: a prune keeps
    that archive. Where only notes are gone it prints them when one is held for the user, and does not fail.
    """
    if len(args) != 2:
        return 64
    archive, state = args
    if not any(name.startswith(RUNNING) for name in names(archive)):
        return 0
    live = []
    for folder in names(state):
        path = os.path.join(state, folder)
        if not (folder in ("workspace", "closing") or folder.startswith("workspace_")) or same_path(path, archive):
            continue
        for name in names(path):
            if name == LOG or is_board(name[len(RUNNING):] if name.startswith(RUNNING) else name):
                live.append((read_bytes(os.path.join(path, name)) or b"").decode("utf-8", "replace"))
    lost = missing(archive, live)
    if lost.rows or lost.held:
        print(lost.text(), end="")
    return 1 if lost.rows else 0


def same_path(one, other):
    from pathlib import PurePath

    return PurePath(one) == PurePath(other)


def free_id(id_, used):
    """The next ID with the letters of `id_` whose number nothing in `used` has."""
    letters = id_.rstrip("0123456789")
    if letters == id_:
        letters += "-"
    numbers = []
    run = re.compile(r"[0-9]+")
    for found in re.finditer(re.escape(letters), used):
        start = found.start()
        before = used[max(0, start - 1):start]
        if before.isascii() and before.isalnum():
            continue
        digits = run.match(used, found.end())
        value = number(digits[0]) if digits else None
        if value is not None:
            numbers.append(value)
    return f"{letters}{max(numbers, default=1) + 1}"
