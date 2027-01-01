"""light-start of rule-checks.sh: one bounded output for a session that goes on after a hand-off."""
import os
import socket
import sys
import time
import unittest
from unittest import mock

from scripts_support import TESTS, TWO_TASKS, Tmp, assert_shows, cmd, err, git, read, script, text, write

sys.path.insert(0, str(TESTS.parent))
from team_tool.snippets import start  # noqa: E402

HOST = socket.gethostname()
RESUME = f"- 10:00 resume: hand-off on {HOST}, leader past its limit.\n  Run: next T1, its brief is written.\n"


class LightStartTests(unittest.TestCase):
    def project(self, board=TWO_TASKS + RESUME, rules=None, local=None):
        """A clone with an upstream, a team folder and the board."""
        t = Tmp()
        self.addCleanup(lambda: t)
        origin, repo = t.path() / "origin", t.path() / "my repo"
        origin.mkdir()
        git(origin, ["init", "-q", "-b", "main"])
        self.commit(origin, "a")
        git(t.path(), ["clone", "-q", str(origin), str(repo)])
        ws = repo / ".ai-dev-team/workspace"
        ws.mkdir(parents=True)
        for path, body in ((ws / "02_tasks.md", board), (repo / ".ai-dev-team/user-rules.md", rules),
                           (repo / ".ai-dev-team/local.md", local)):
            if body is not None:
                write(path, body)
        return origin, repo

    @staticmethod
    def commit(repo, name):
        write(repo / name, name)
        git(repo, ["add", name])
        git(repo, ["-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-q", "-m", name])

    def start(self, repo):
        out = script("rule-checks.sh").arg("light-start").arg(repo).output()
        self.assertEqual(out.returncode, 0, err(out))
        self.assertLessEqual(len(out.stdout), start.MOST)
        return text(out)

    def test_it_prints_all_a_light_start_needs(self):
        _, repo = self.project(rules="# User rules\n\n- USER-1 panel lines at most 44 px\n")
        out = self.start(repo)
        assert_shows(out, [
            "export TEAM_BIN=/", f"TEAM_WS='{repo}/.ai-dev-team/workspace'", "/ai-dev-team/qa-tools\n",
            "caps: max_agents ", "upstream: up to date with origin/main\n", "plugin: installed 1.",
            "next step: the one the `resume:` note names", "| T1 | one | todo |", "its brief is written",
            "- USER-1 panel lines at most 44 px", "board-open"], ["| T2 |", "left out:", "Phase 0 as written"])
        shell = cmd("bash").args(["-c", out.splitlines()[0] + '; cd "$TEAM_WS" && ls']).output()
        self.assertEqual(text(shell), "02_tasks.md\n")

    def test_a_worktree_and_a_folder_inside_give_the_main_repository(self):
        _, repo = self.project()
        tree = repo.parent / "tree"
        git(repo, ["worktree", "add", "-q", "-b", "task/t1", str(tree)])
        for folder in (tree, repo / ".ai-dev-team"):
            self.assertIn(f"TEAM_STATE='{repo}/.ai-dev-team' ", self.start(folder))

    HOLDS = "held for the user, still open:"
    NONE = "no hold for the user among them"

    def test_open_holds_are_shown_with_their_lines(self):
        before = "- 09:00 Needs your decision: delete the old table?\n- waiting on user: which colour\n"
        out = self.start(self.project(TWO_TASKS + before + RESUME + "- 10:05 held for user: the push\n")[1])
        assert_shows(out, [
            f"{self.HOLDS}\nline 11: 10:05 held for user: the push\nline 8: waiting on user: which colour\n"
            "line 7: 09:00 Needs your decision: delete the old table?\n", "besides the 3 holds above"], [self.NONE])
        out = self.start(self.project()[1])
        assert_shows(out, [f"{self.HOLDS}\nnone\n", self.NONE], [])

    def test_a_hold_is_found_wherever_it_stands(self):
        for note, shown in (
                ("- 09:00 T1 verified\n  Held for user: the deploy\n", "line 7: 09:00 T1 verified \u2026 Held for user: the deploy"),
                (f"- 09:00 T1 {'x' * 900}; held for user: the key\n", "\u2026 held for user: the key"),
                ("- hand-off: ready; waiting on user: the key\n", "waiting on user: the key"),
                ("- [ ] T9 todo, needs your decision: a or b\n", "needs your decision: a or b"),
                ("\n## Held for user\n- the deploy of T1\n", "the deploy of T1")):
            with self.subTest(note[:30]):
                holds = self.start(self.project(TWO_TASKS + note)[1]).partition(self.HOLDS)[2].partition("\n\n")[0]
                self.assertIn(shown, holds)

    def test_a_settled_hold_is_named_and_not_shown(self):
        out = self.start(self.project(TWO_TASKS + "- held for user: the colour of T2\n" + RESUME)[1])
        assert_shows(out, [f"{self.HOLDS}\nnone\n", "on finished tasks only: board line 7"],
                     ["the colour of T2", self.NONE])

    def test_many_holds_take_nothing_from_the_note_and_the_rules(self):
        rows = "".join(f"| T{n} | {'z' * 500} | todo |\n" for n in range(1, 40))
        note = RESUME + "".join(f"  {n} {'x' * 190}\n" for n in range(28))
        rules = "".join(f"- USER-{n} {'r' * 180}\n" for n in range(9))
        holds = "".join(f"- 09:00 held for user: Q{n} {'y' * 700}\n" for n in range(40))
        table = "| ID | Task | Status |\n|---|---|---|\n" + rows + "\n## Notes\n"
        out = self.start(self.project(table + holds + note + "- held for user: last\n", rules)[1])
        assert_shows(out, [note.rstrip("\n"), rules.rstrip("\n"), "held for user: last\n", "held for user: Q39 ",
                           "| T1 | ", "more lines left out: board lines 29 from 44 on, then ", "the 41 holds above"], [])
        # a note past its usual size leaves the holds their line numbers
        long = RESUME + "".join(f"  {n} {'x' * 190}\n" for n in range(90))
        out = self.start(self.project(TWO_TASKS + holds + long, rules)[1])
        assert_shows(out, [rules.rstrip("\n"), "more lines left out: board lines 28 from 7 on, then ", "  40 xxx"], [])

    def test_when_phase_0_runs_as_written(self):
        newer = "- 10:05 T1 briefed again\n"
        for board, why in (
                (TWO_TASKS, "no `resume:` note"), (TWO_TASKS + RESUME.replace("hand-off", "pause"), "was paused"),
                (TWO_TASKS + RESUME.replace(HOST, "other-box"), "on another machine"),
                (TWO_TASKS + RESUME + newer, "newer notes follow the `resume:` note: board line 9"),
                (TWO_TASKS + "- 10:00 resume: T1 next\n", "names no hand-off")):
            with self.subTest(why):
                line = next(line for line in self.start(self.project(board)[1]).splitlines() if "next step" in line)
                self.assertIn("Phase 0 as written", line)
                self.assertIn(why, line)
        out = self.start(self.project(TWO_TASKS + newer + RESUME + "- eta: ~14:00 (set 10:00)\n- resume add: then T9\n")[1])
        assert_shows(out, ["next step: the one the", "then T9"], ["Phase 0 as written"])
        out = self.start(self.project(TWO_TASKS + RESUME.replace("T1", "OLD") + RESUME)[1])
        assert_shows(out, ["next T1"], ["OLD"])

    def test_no_board_no_git_and_wrong_calls(self):
        _, repo = self.project(board=None)
        assert_shows(self.start(repo), ["no board here", "user rules:\nnone"], [])
        bare = Tmp()
        assert_shows(self.start(bare.path()), [f"TEAM_STATE={bare.path()}/.ai-dev-team", "upstream: none"], [])
        for args in (["/no/such/folder"], [str(repo), "x"]):
            out = script("rule-checks.sh").arg("light-start").args(args).output()
            self.assertEqual(out.returncode, 64)
            self.assertIn("usage:", err(out))

    def test_upstream_says_what_to_do(self):
        origin, repo = self.project()
        self.commit(origin, "b")
        pull = "1 behind origin/main \u00b7 first `git -C "
        assert_shows(self.start(repo), ["0 ahead, " + pull, "pull --ff-only`", "next step: what the upstream line says"], [])
        write(repo / "a", "changed")
        assert_shows(self.start(repo), ["uncommitted project files: tell the user"], ["pull --ff-only"])
        self.assertEqual(read(repo / "a"), "changed")
        self.commit(repo, "c")
        assert_shows(self.start(repo), ["1 ahead, 1 behind origin/main \u00b7 diverged: tell the user"], ["pull --ff-only"])
        git(repo, ["remote", "set-url", "origin", str(origin) + "-gone"])
        assert_shows(self.start(repo), ["as of the last fetch (git fetch failed now)"], ["-gone"])

    def test_a_long_run_stays_bounded_and_names_what_is_left(self):
        rows = "".join(f"| T{n} | {'z' * 500} | todo |\n" for n in range(1, 80))
        for resume_lines, width in ((60, 300), (1, 30_000), (3000, 20)):
            board = ("| ID | Task | Status |\n|---|---|---|\n" + rows + "\n## Notes\n" + RESUME
                     + "".join(f"  \u2192 fact {n} {'\u1ec7' * width}\n" for n in range(resume_lines)))
            rules = "".join(f"- USER-{n} {'r' * 400}\n" for n in range(1, 60))
            with self.subTest(lines=resume_lines):
                out = self.start(self.project(board, rules)[1])
                assert_shows(out, ["| T1 | ", "next T1, its brief", "fact 0 ", "- USER-1 ", "$TEAM_STATE/user-rules.md",
                                   "02_tasks.md from line 84 on"], [])
                self.assertGreater(len(out.encode("utf-8")), 9000, "the room is used")

    def test_a_full_resume_note_is_whole_beside_short_parts(self):
        note = RESUME + "".join(f"  {n} {'x' * 190}\n" for n in range(30))
        out = self.start(self.project(TWO_TASKS + note, "- USER-1 short\n")[1])
        self.assertIn(note.rstrip("\n"), out)

    def test_caps(self):
        for given, wanted in (
                ((8, 15.2, 93, 20), (3, 4)), ((8, 16, 93, 20), (4, 5)), ((8, 7.9, 93, 20), (2, 3)),
                ((32, 64, 500, 20), (8, 6)), ((2, 64, 500, 20), (3, 4)), ((32, 64, 39, 20), (2, 3)),
                ((32, 64, 100, 60), (2, 3)), ((8, None, 93, 20), (5, 6))):
            with self.subTest(given):
                self.assertEqual(start.caps(*given), wanted)

    def test_a_record_that_differs_is_named(self):
        said = "local.md records other values"
        t = Tmp()
        state = t.path()
        with mock.patch.object(start, "caps", return_value=(3, 4)):
            self.assertIn(said, start.caps_line(str(state), str(state)))
            write(state / "local.md", "max_agents: 3\nmax_verifiers: 4\n")
            self.assertNotIn(said, start.caps_line(str(state), str(state)))
            write(state / "local.md", "max_agents: 5   # record\nmax_verifiers: 4\n")
            self.assertIn(said, start.caps_line(str(state), str(state)))

    def test_a_hung_command_is_ended_with_its_children(self):
        t = Tmp()
        began = time.time()
        self.assertIsNone(start.Started(
            ["sh", "-c", f"sleep 61 & echo $! > '{t.path()}/pid'; wait"], 0.5).text())
        self.assertLess(time.time() - began, 5)
        pid = int(read(t.path() / "pid"))
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail("the child still runs")

    def test_a_slow_fetch_leaves_no_lock_file(self):
        origin, repo = self.project()
        self.commit(origin, "b")
        # git runs this hook while it holds the lock files of the refs it is about to write
        hook = repo / ".git/hooks/reference-transaction"
        write(hook, "#!/bin/sh\n[ \"$1\" != prepared ] || { touch .git/held; sleep 20; }\n")
        hook.chmod(0o755)
        self.assertIsNone(start.git(str(repo), "fetch", "--quiet", seconds=2).text())
        self.assertTrue((repo / ".git/held").exists(), "the locks were held")
        self.assertEqual([str(p) for p in (repo / ".git").rglob("*.lock")], [])

    def test_a_command_that_ignores_the_first_signal_is_ended_too(self):
        began = time.time()
        self.assertIsNone(start.Started(["sh", "-c", "trap '' TERM; while :; do sleep 1; done"], 0.3).text())
        self.assertLess(time.time() - began, 6)


if __name__ == "__main__":
    unittest.main()
