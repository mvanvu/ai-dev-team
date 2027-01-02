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
PART = "read before the first brief:"
REFERENCES = TESTS.parent.parent / "skills/dev-team/references"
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

    def part(self, out):
        return out.partition(PART)[2].partition("\n\n")[0]

    def test_the_printed_commands_give_the_sections_to_read(self):
        out = self.start(self.project()[1])
        export, commands = out.splitlines()[0], [x for x in self.part(out).splitlines() if x.startswith("sed -n ")]
        self.assertEqual(len(commands), 4)
        self.assertIn("the run's route", self.part(out))
        printed = {}
        for command in commands:
            run = cmd("bash").args(["-c", f"{export}\n{command}"]).output()
            self.assertEqual(run.returncode, 0, err(run))
            printed[command.rsplit("/", 1)[1].rstrip('"')] = text(run).splitlines()
        gates = printed["gates.md"]
        self.assertTrue(gates[0].startswith("- **Brief**"), gates[0][:60])
        for head in ("24. **Caps", "25. **Counters", "- **Ledger**", "- **Recurring defect classes**"):
            self.assertTrue(any(x.lstrip().startswith(head) for x in gates), head)
        self.assertFalse(any(x.startswith("- **DONE gate**") or x.lstrip().startswith("26. ") for x in gates))
        budget = printed["leader-budget.md"]
        self.assertEqual(budget[0], "## 1. Leader rules")
        self.assertTrue(any(x.startswith("35. **") for x in budget))
        self.assertFalse(any(x.startswith(("## 2.", "34. ", "36. ")) for x in budget))
        packs = printed["rule-packs.md"]
        self.assertEqual(packs[0], "## 2. Rule packs")
        self.assertFalse(any(x.startswith("## 3.") for x in packs))
        self.assertTrue(packs[-1].startswith("- A check that needs"), packs[-1][:60])
        routing = printed["routing.md"]
        self.assertEqual(len(routing), 1)
        self.assertTrue(routing[0].startswith("| Continue / resume"), routing[0][:60])

    def test_a_missing_heading_is_named_and_gives_no_range(self):
        t = Tmp()
        bin_ = t.path() / "a/project-profiling/references"
        bin_.mkdir(parents=True)
        refs = t.path() / "a/dev-team/references"
        refs.mkdir(parents=True)
        write(refs / "gates.md", "# g\n- **Brief**: x\n  more\n- **Other**\n")
        write(refs / "leader-budget.md", "## 1. Leader rules\nx\n")
        said = start.commands(str(bin_))
        assert_shows("\n".join(said), [
            "sed -n '2,3p' ", "gates.md: not found, read by heading: 24. **, 25. **, - **Ledger**",
            "sed -n '1,2p' ", "leader-budget.md: not found, read by heading: 35. **",
            "rule-packs.md: not found, read by heading: ## 2. Rule packs",
            "routing.md: not found, read by heading: | Continue / resume"], ["rule-packs.md\""])

    def test_brief_files_of_the_note_and_the_open_rows(self):
        note = RESUME + ("  Brief: $TEAM_WS/qa-artifacts/notes dir/brief-a.md, `brief-root.md` "
                         "and qa-artifacts/gone/brief.md\n")
        _, repo = self.project(TWO_TASKS + note)
        ws = repo / ".ai-dev-team/workspace"
        wanted = ["brief-root.md", "qa-artifacts/T1/brief-developer.md", "qa-artifacts/T1/briefs/x.md",
                  "qa-artifacts/x/brief-T1-round1.md"]
        unwanted = ["qa-artifacts/T2/brief-developer.md", "qa-artifacts/T10/brief.md", "qa-artifacts/T1/notes.md",
                    "qa-artifacts/T1/wt/brief.md", "qa-artifacts/T1/build/brief.md",
                    "qa-artifacts/T1/node_modules/brief.md", "qa-artifacts/T1/a/b/c/brief.md"]
        for name in wanted + unwanted:
            (ws / name).parent.mkdir(parents=True, exist_ok=True)
            write(ws / name, name)
        write(ws / "qa-artifacts/T1/wt/.git", "gitdir: x")
        for age, name in enumerate(wanted[1:]):
            os.utime(ws / name, (1000 + age, 1000 + age))
        part = self.part(self.start(repo))
        listed = [x.strip() for x in part.splitlines() if x.startswith("  ")]
        self.assertEqual(listed, ["brief-root.md"] + wanted[:0:-1])
        self.assertIn("brief files, under $TEAM_WS:", part)

    def briefs(self, repo, names):
        """Writes each file under qa-artifacts, a later name a newer one."""
        for age, name in enumerate(names):
            path = repo / ".ai-dev-team/workspace/qa-artifacts" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            write(path, name)
            os.utime(path, (1000 + age, 1000 + age))

    def listed(self, out):
        return [x.strip() for x in self.part(out).splitlines() if x.startswith("  ")]

    def test_a_brief_the_note_names_by_a_short_path_is_listed_first(self):
        note = RESUME + "  Next: briefs/T1-close.md, then `T9/brief-b.md` and briefs/gone.md\n"
        _, repo = self.project(TWO_TASKS + note)
        self.briefs(repo, ["T1/briefs/T1-close.md", "T9/brief-b.md"] + [f"T1/brief-{n}.md" for n in range(6)])
        out = self.start(repo)
        self.assertEqual(self.listed(out)[:3], [
            "qa-artifacts/T1/briefs/T1-close.md", "qa-artifacts/T9/brief-b.md", "qa-artifacts/T1/brief-5.md"])
        self.assertIn("named in the note, not found: briefs/gone.md\n", out)

    def test_only_briefs_of_an_open_row_are_listed(self):
        board = TWO_TASKS.replace("| T2 |", "| T1-B | other | done |\n| T2 |")
        _, repo = self.project(board + RESUME)
        self.briefs(repo, ["T1-B/brief-developer.md", "T1/briefs/run.log", "T1/brief.txt", "T1/brief-a.md"])
        self.assertEqual(self.listed(self.start(repo)), ["qa-artifacts/T1/brief-a.md"])

    def test_a_note_of_permitted_size_is_whole_beside_long_parts(self):
        note = RESUME + "".join(f"  {n} {'x' * 190}\n" for n in range(30))
        self.assertGreater(len(note), 5_800)
        rows = "".join(f"| T{n} | {'z' * 500} | todo |\n" for n in range(1, 40))
        rules = "".join(f"- USER-{n} {'r' * 180}\n" for n in range(40))
        table = "| ID | Task | Status |\n|---|---|---|\n" + rows + "\n## Notes\n"
        _, repo = self.project(table + note, rules)
        self.briefs(repo, [f"T1/brief-{'y' * 150}{n}.md" for n in range(6)])
        assert_shows(self.start(repo), [note.rstrip("\n"), "- USER-0 ", "| T1 | "], [])

    def test_a_note_path_with_a_blank_is_quoted(self):
        _, repo = self.project()
        ws = repo / ".ai-dev-team/workspace"
        (ws / "qa-artifacts/T1/briefs").mkdir(parents=True)
        write(ws / "qa-artifacts/T1/briefs/for dev.md", "x")
        self.assertIn("\n  'qa-artifacts/T1/briefs/for dev.md'", self.start(repo))

    def test_many_briefs_are_capped_and_the_part_is_bounded(self):
        _, repo = self.project()
        folder = repo / ".ai-dev-team/workspace/qa-artifacts/T1"
        folder.mkdir(parents=True)
        for n in range(20):
            write(folder / f"brief-{n}.md", "x")
        part = self.part(self.start(repo))
        self.assertEqual(len([x for x in part.splitlines() if x.startswith("  ")]), start.BRIEFS_MOST)
        self.assertIn(f"({20 - start.BRIEFS_MOST} more brief files not listed)", part)
        for n in range(20):
            write(folder / f"brief-{'y' * 200}{n}.md", "x")
        part = self.part(self.start(repo))
        self.assertLessEqual(len(part.encode("utf-8")), start.BEFORE_MOST)
        self.assertIn("more brief files not listed", part)

    def test_the_part_is_for_a_light_start_only(self):
        for board in (TWO_TASKS, TWO_TASKS + RESUME.replace("hand-off", "pause"),
                      TWO_TASKS + RESUME + "- 10:05 T1 briefed again\n", None):
            with self.subTest(board and board[-30:]):
                self.assertNotIn(PART, self.start(self.project(board)[1]))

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
                                   "02_tasks.md from line 84 on", PART], [])
                self.assertGreater(len(out.encode("utf-8")), 9000, "the room is used")

    def test_a_full_resume_note_is_whole_beside_short_parts(self):
        note = RESUME + "".join(f"  {n} {'x' * 190}\n" for n in range(40))
        out = self.start(self.project(TWO_TASKS + note, "- USER-1 short\n")[1])
        self.assertIn(note.rstrip("\n"), out)

    def test_the_note_gives_way_last(self):
        wants = {name: 9_000 for name, _ in start.SHARES}
        gets = start.shared(wants, 8_800)
        self.assertEqual(gets, {"resume": start.NOTE_MOST, "rows": start.ROWS_LEAST, "rules": 1_300})
        self.assertEqual(
            start.shared(wants, 6_000), {"resume": 3_600, "rows": start.ROWS_LEAST, "rules": start.RULES_LEAST})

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
