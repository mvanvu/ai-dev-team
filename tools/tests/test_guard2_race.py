"""Closes raced by a writer of the running board: no row is lost."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor

from guard_support import (
    CARRIED, RUN, Figures, GuardCase, Sequence, close_times, lead_on, pause, race_ws, read, rename_over, try_close,
    wait_near, write,
)

RACES = 400


class RaceCloseTests(GuardCase):
    def race(self, state, writer, rows, at, pool, figures):
        future = pool.submit(writer)
        got = try_close(state, "02_tasks.md")
        future.result()
        ws = os.path.join(state, "workspace")
        figures.add(got, lead_on(state, ws, got, rows, at))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_closes_beside_a_writer_that_renames_the_board_lose_no_row(self):
        turn, end = close_times()
        random = Sequence(11)
        figures = Figures()
        with ThreadPoolExecutor(1) as pool:
            for run in range(RACES):
                state, ws = race_ws()
                board = os.path.join(ws, "02_tasks.md")
                wait = wait_near(random, run, turn, end)
                row = "| W%d | written beside the close | todo |" % run

                def writer():
                    pause(wait)
                    rename_over(board, read(board).replace("\n\n## ", "\n%s\n\n## " % row, 1))

                rows = [row, CARRIED, "| R1 | sync | in progress |"]
                self.race(state, writer, rows, "seed 11, run %d, renamed after %d µs" % (run, wait), pool, figures)
        print("rename writer, the turn %d µs and the end %d µs after the start: %s" % (turn, end, figures))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_closes_before_an_older_board_is_written_back_lose_no_row(self):
        turn, end = close_times()
        random = Sequence(23)
        figures = Figures()
        with ThreadPoolExecutor(1) as pool:
            for run in range(RACES):
                state, ws = race_ws()
                board = os.path.join(ws, "02_tasks.md")
                row = "| W%d | written back | todo |" % run
                stale = RUN.replace("\n\n## ", "\n%s\n\n## " % row, 1)
                wait, renames = wait_near(random, run, turn, end), random.below(2) == 0

                def writer():
                    pause(wait)
                    if renames:
                        rename_over(board, stale)
                    else:
                        write(board, stale)

                rows = [row, CARRIED, "| R1 | sync | in progress |"]
                how = "renamed" if renames else "written in place"
                self.race(state, writer, rows, "seed 23, run %d, %s after %d µs" % (run, how, wait), pool, figures)
        print("stale write-back, the turn %d µs and the end %d µs after the start: %s" % (turn, end, figures))


if __name__ == "__main__":
    unittest.main()
