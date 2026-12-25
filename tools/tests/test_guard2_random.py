"""Closing boards of random shapes: no open row is lost."""
import os
import re
import unittest

from guard_support import (
    GuardCase, Refused, Sequence, close, plain_rows, random_board, read, row_counts, row_states, scratch, tree, write,
)

NOT_WORD = re.compile(r"[\W_]+")
RUNS = 250
SEED = 41


def words_of(line):
    return NOT_WORD.split(line)


def lines_of(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


class RandomCloseTests(GuardCase):
    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_random_boards_close_without_losing_an_open_row(self):
        random = Sequence(SEED)
        count = {"refusals": 0, "edits": 0, "printed": 0, "carried": 0}
        for run in range(RUNS):
            self.random_run(random, run, count)
        print("%d random runs: %d refusals settled by %d edits, %d rows carried, %d doubtful lines printed"
              % (RUNS, count["refusals"], count["edits"], count["carried"], count["printed"]))
        self.assertTrue(count["refusals"] > 20 and count["printed"] > 20 and count["carried"] > 200, count)

    def random_run(self, random, run, count):
        state = os.path.join(scratch(), ".ai-dev-team")
        ws = os.path.join(state, "workspace")
        words = [0]
        open_, loose, said, laid = [], [], "", ""
        for name in ["02_tasks.md", "02_tasks-a.md", "02_tasks-b.md"][:2 + random.below(2)]:
            text, more, lines = random_board(random, words, name != "02_tasks.md")
            write(os.path.join(ws, name), text)
            laid += "===== %s\n%s" % (name, text)
            open_ += more
            loose += [(name, line, word) for line, word in lines]
        board = os.path.join(ws, "02_tasks.md")

        def close_all(which, at):
            told = ""
            for _ in range(8):
                before = tree(state)
                try:
                    return told + "\n".join(close(state, which))
                except Refused as refused:
                    why = refused.why
                self.assertEqual(tree(state), before, "%s: a refusal moves nothing: %s" % (at, why))
                count["refusals"] += 1
                # what a leader does: a refused line becomes a row of a table of its own
                refused_line = next((x[2:] for x in lines_of(why) if x.startswith("  ")), None)
                self.assertIsNotNone(refused_line, "%s: %s" % (at, why))
                name, found, rest = refused_line.partition(" line ")
                self.assertTrue(found, "%s: %s" % (at, why))
                number = int(rest.split(":")[0])
                path = os.path.join(ws, name)
                text = read(path)
                lines = lines_of(text)
                word = next((w for w in words_of(lines[number - 1]) if w.startswith("word")), None)
                self.assertIsNotNone(word, "%s: a line that is no task is refused: %s\n%s" % (at, why, text))
                over = "| done |" in lines[number - 1]
                row = "| Z%d | %s | %s |" % (number, word, "done" if over else "todo")
                lines[number - 1] = "\n| ID | Task | Status |\n|---|---|---|\n%s\n" % row
                write(path, "\n".join(lines) + "\n")
                count["edits"] += 1
            self.fail("%s: no way on: %s" % (at, told))

        at = "seed %d, run %d" % (SEED, run)
        # the leader's edits of a refused board come first, so what the running board says is read after them
        first = close_all("02_tasks.md", at)
        copies = [os.path.join(state, n, "running.02_tasks.md") for n in os.listdir(state)]
        before = read(next(p for p in copies if os.path.exists(p)))
        after = read(board)
        said += first
        running = [w for w in words_of(before) if w.startswith("word")]

        def own(text):
            lines = [x for x in lines_of(text)
                     if not x.startswith("|") or "word" not in x or any(w + " " in x for w in running)]
            return plain_rows("\n".join(lines))

        self.assertEqual(own(after), own(before),
                         "%s: the running board's rows read as before\n%s\n=====\n%s" % (at, before, after))
        was, now = row_states(before), row_states(after)
        self.assertEqual(now[0], was[0], "%s: finished rows\n%s\n=====\n%s" % (at, before, after))
        unfinished, had = now[1] + len(now[2]), was[1] + len(was[2])
        self.assertGreaterEqual(unfinished, had, "%s: rows are gone\n%s\n=====\n%s" % (at, before, after))
        count["carried"] += unfinished - had

        def check(board_text, told, at):
            rows = [line for _, status, line in plain_rows(board_text) if status != "done"]
            kept = {w for line in rows + lines_of(told) for w in words_of(line)}
            for word in open_ + [word for _, _, word in loose]:
                self.assertIn(word, kept, "%s: %s is lost\n%s\n=====\n%s\n=====\n%s"
                              % (at, word, laid, board_text, told))

        check(after, said, at)
        count["printed"] += sum(word in said and word not in after for _, _, word in loose)
        write(os.path.join(ws, "02_tasks-c.md"), random_board(random, words, False)[0])
        at = "seed %d, run %d, all" % (SEED, run)
        said += close_all("all", at)
        last = read(board)
        check(last, said, at)
        self.assertEqual(row_counts(last)[0], 0, "%s: no finished row stays\n%s" % (at, last))


if __name__ == "__main__":
    unittest.main()
