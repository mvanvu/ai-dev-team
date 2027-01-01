"""agent-context, end-clean, plugin-update, prune-archives and the team browser with no browser."""
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest

from scripts_support import (
    ROWS, TESTS, TOOL, Tmp, archive_repo, cmd, err, fake_plugin, generated, git, hold_slot, prune, put, read, refs,
    script, text, write,
)

LINUX = sys.platform.startswith("linux")
DEVNULL = subprocess.DEVNULL


def quiet_sleeper():
    return cmd("sleep").arg("60").stdin(DEVNULL).stdout(DEVNULL).stderr(DEVNULL)


def stop(children):
    for child in children:
        child.kill()
        child.wait()


def history_of(state):
    return read(state / "memory/history.md")


class AgentContextTests(unittest.TestCase):
    def test_agent_context_finds_a_project_path_with_underscore_and_space(self):
        t = Tmp()
        proj = t.path() / "my_app v2"
        proj.mkdir()
        slug = "".join(c if c.isascii() and c.isalnum() else "-" for c in str(proj))
        sub = t.path() / "cfg/projects" / slug / "s1/subagents"
        sub.mkdir(parents=True)
        write(sub / "agent-a1.jsonl",
              '{"message": {"role": "assistant", "usage": {"input_tokens": 1, "cache_read_input_tokens": 330000}}}\n')
        write(sub / "agent-a1.meta.json", '{"description": "Build T4"}')
        write(t.path() / "cfg/projects" / slug / "s1.jsonl", "{}\n")

        def run(mode, *more):
            return (script("rule-checks.sh").arg(mode).arg(proj).args(more)
                    .env("CLAUDE_CONFIG_DIR", t.path() / "cfg").output())

        got = run("agent-context")
        so = text(got)
        self.assertEqual(got.returncode, 0, so)
        self.assertTrue(so.startswith("agent-context a1 330k turns=1 idle=0m Build T4 HANDOVER\n"), so)
        self.assertTrue(so.endswith("agent-context summary: 1 agent(s) active in the last 30 min\n"), so)
        older = "claude-sonnet-4-6"
        for name, folder, kind, size, flag, model in (
            ("d1", "", "ai-dev-team:developer", 320, "", ""),
            ("d3", "", "ai-dev-team:developer", 330, " HANDOVER", ""), ("q1", "", "ai-dev-team:qc", 320, "", ""),
            ("q3", "", "ai-dev-team:qc", 330, " HANDOVER", ""),
            ("p1", "", "web-developer", 330, " HANDOVER", ""),
            ("w1", "workflows/wf_1", "ai-dev-team:developer", 330, " HANDOVER", ""),
            ("s1", "", "ai-dev-team:qc", 160, "", older), ("s2", "", "ai-dev-team:qc", 340, "", older),
            ("s3", "", "ai-dev-team:qc", 930, " HANDOVER", older),
        ):
            with self.subTest(agent=name):
                (sub / folder).mkdir(parents=True, exist_ok=True)
                log = sub / folder / f"agent-{name}.jsonl"
                write(log, '{"message": {"role": "assistant", "model": "%s", "usage": {"input_tokens": %d}}}\n' % (
                    model, size * 1000))
                write(sub / folder / f"agent-{name}.meta.json", '{"description": "x", "agentType": "%s"}' % kind)
                line = next(row for row in text(run("agent-context")).splitlines() if f"agent-context {name} " in row)
                self.assertTrue(line.endswith(f" x{flag}"), line)
                log.unlink()
        so = text(run("run-cost"))
        self.assertTrue("run-cost agent agent T4 Build T4" in so and "in=0k cache_w=0k cache_r=330k" in so, so)
        self.assertTrue("run-cost task T4" in so and "run-cost total (1 session(s))" in so, so)
        bad = run("run-cost", "someday")
        self.assertEqual(
            (bad.returncode, text(bad)), (64, "run-cost: since must be an ISO date-time, got 'someday'\n"))


class EndCleanTests(unittest.TestCase):
    @unittest.skipUnless(LINUX, "linux only")
    def test_end_clean_stops_only_this_sessions_orphans_in_the_repository(self):
        if shutil.which("setsid") is None:
            return
        t = Tmp()
        repo, sib = t.path() / "proj", t.path() / "proj-api"
        for folder in (repo, sib):
            folder.mkdir()
            git(folder, ["init", "-q"])
        other = subprocess.Popen(["sleep", "60"])
        me = str(os.getpid())
        pids = []

        def orphan(cwd, extra=()):
            c = (cmd("setsid").args(["-f", "sh", "-c", "echo $$ > pid; exec sleep 60"]).current_dir(cwd)
                 .env("CLAUDECODE", "1").env("CLAUDE_PID", me).stdout(DEVNULL).stderr(DEVNULL))
            for key, value in extra:
                c.env(key, value)
            c.spawn().wait()
            pid_file = cwd / "pid"
            for _ in range(100):
                if pid_file.exists() and read(pid_file).strip():
                    break
                time.sleep(0.05)
            pid = int(read(pid_file).strip())
            pid_file.unlink()
            return pid

        def running(pid):
            try:
                stat = read("/proc/%d/stat" % pid)
            except OSError:
                return False
            head, sep, rest = stat.rpartition(")")
            return bool(sep) and "Z" not in rest[:3]

        try:
            for name, cwd, extra in [
                ("own", repo, ()),
                ("sibling", sib, ()),
                ("kept", repo, [("AI_DEV_TEAM_KEEP_CHILDREN", "1")]),
                ("other session", repo, [("CLAUDE_PID", str(other.pid))]),
            ]:
                pids.append((name, orphan(cwd, extra)))
            run = (script("rule-checks.sh").arg("end-clean").arg(repo).arg("--fix").env("AI_DEV_TEAM_SSH_AGENTS", "0")
                   .env("CLAUDE_PID", me).env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock").output())
            alive = [(name, running(pid)) for name, pid in pids]
        finally:
            for _, pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            stop([other])
        self.assertEqual(
            alive, [("own", False), ("sibling", True), ("kept", True), ("other session", True)], text(run))
        self.assertIn("COST-39 end-clean: stopped 1 leaked process(es)", text(run))

    def test_end_clean_fix_deletes_ignored_build_output_and_big_qa_artifacts_only(self):
        t = Tmp()
        repo = t.path() / "r"
        for rel in ["src/a.txt", "target/debug/x", "node_modules/m/y",
                    ".ai-dev-team/workspace/qa-artifacts/T1/home/z"]:
            put(repo / rel, "x" * 2048)
        write(repo / ".gitignore", "target/\nnode_modules/\n.ai-dev-team/workspace/qa-artifacts/\n")
        git(repo, ["init", "-q"])
        git(repo, ["add", "src", ".gitignore"])

        def run(fix):
            c = script("rule-checks.sh").arg("end-clean").arg(repo)
            if fix:
                c.arg("--fix")
            return (c.env("AI_DEV_TEAM_DISK_MIN_MB", "0").env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock")
                    .env("AI_DEV_TEAM_PROC_SCAN", "0").output())

        dry = run(False)
        self.assertEqual(dry.returncode, 1, text(dry))
        self.assertTrue((repo / "target/debug/x").exists(), "a dry run deletes nothing")
        fix = run(True)
        self.assertIn("end-clean: ok", text(fix))
        for gone in ["target", ".ai-dev-team/workspace/qa-artifacts/T1/home"]:
            with self.subTest(gone=gone):
                self.assertFalse((repo / gone).exists())
        for kept in ["src/a.txt", "node_modules/m/y"]:
            with self.subTest(kept=kept):
                self.assertTrue((repo / kept).exists())

    def test_end_clean_does_every_step_while_a_heavy_command_runs(self):
        t = Tmp()
        repo, state = archive_repo(t)
        archive = state / "workspace_20261101-1000"
        linked = state / "workspace_20261102-1000"
        outside = t.path() / "outside"
        put(outside / "f", "x")
        put(archive / "02_tasks.md", "board\n")
        git(repo, ["add", "."])
        git(repo, ["commit", "-qm", "archive"])
        generated(archive)
        linked.mkdir()
        os.symlink(str(outside), str(linked / "qa-artifacts"))
        live = state / "workspace/qa-artifacts/T9"
        put(live / "home/.claude.json", "{}")
        put(live / "old/b.bin", "x")
        put(repo / ".gitignore", "target/\n")
        put(repo / "target/debug/x", "x")

        def end_clean(fix):
            return (script("rule-checks.sh").arg("end-clean").arg(repo).args(["--fix"] if fix else [])
                    .env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock").env("AI_DEV_TEAM_SLOTS", "1")
                    .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0").env("AI_DEV_TEAM_DISK_MIN_MB", "0")
                    .env("AI_DEV_TEAM_PROC_SCAN", "0").output())

        dry = end_clean(False)
        self.assertEqual(dry.returncode, 1, text(dry))
        self.assertIn("prune-archives", text(dry))
        self.assertTrue((archive / "shots/a b.png").exists() and not (state / "memory").exists())

        slot = hold_slot(t.path())
        try:
            busy = end_clean(True)
        finally:
            slot.close()
        out = text(busy)
        self.assertNotIn("a heavy command is running", out)
        proof = "COST-22 end-clean --fix ran for %s" % repo.resolve()
        self.assertEqual(out.splitlines()[-1], proof, "the line the guard reads: " + out)
        self.assertTrue(not archive.exists() and not linked.exists(), out)
        self.assertTrue((outside / "f").exists(), out)
        self.assertTrue((live / "home/.claude.json").exists(), out)
        self.assertFalse((live / "old").exists() or (repo / "target").exists(), out)

    def test_end_clean_removes_fresh_output_of_a_merged_worktree_that_disk_keeps(self):
        t = Tmp()
        repo, _ = archive_repo(t)
        put(repo / ".gitignore", "target/\n")
        git(repo, ["add", "."])
        git(repo, ["commit", "-qm", "ignore"])
        merged, dirty, unmerged = [t.path() / name for name in ("wt merged", "wt dirty", "wt unmerged")]
        for n, tree in enumerate([merged, dirty, unmerged]):
            git(repo, ["worktree", "add", "-q", "-b", "b%d" % n, tree])
            put(tree / ("f%d" % n), "x")
            git(tree, ["add", "."])
            git(tree, ["commit", "-qm", "work"])
            put(tree / "target/debug/x", "x")
            if tree != unmerged:
                git(repo, ["merge", "-q", "--no-ff", "-m", "merge", "b%d" % n])
        put(dirty / "f1", "changed")

        def run(*args):
            return text(script("rule-checks.sh").args(list(args)).env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock")
                        .env("AI_DEV_TEAM_SLOTS", "1").env("AI_DEV_TEAM_DISK_MIN_MB", "0")
                        .env("DISK_AT_ONCE", "1").env("AI_DEV_TEAM_PROC_SCAN", "0").output())

        out = run("disk", repo, "0", "--fix")
        self.assertTrue((merged / "target").exists(), "touched a moment ago: " + out)
        old = time.time() - 3600
        for path in [merged / "target/debug/x", merged / "target/debug", merged / "target"]:
            os.utime(str(path), (old, old))
        slot = hold_slot(t.path())
        try:
            put(t.path() / "heavy.lock.owner", "make [%s, since 01:00:00]\n%d\n" % (merged, os.getpid()))
            out = run("disk", repo, "0", "--fix")
            self.assertTrue((merged / "target").exists(), "a heavy command names it: " + out)
            put(merged / "target/debug/x", "y")
            out = run("end-clean", repo, "--fix")
        finally:
            slot.close()
        self.assertFalse((merged / "target").exists(), out)
        self.assertTrue((dirty / "target").exists() and (unmerged / "target").exists(), out)
        self.assertEqual(out.splitlines()[-1], "COST-22 end-clean --fix ran for %s" % repo.resolve(), out)

    def test_end_clean_and_disk_leave_what_prune_archives_kept(self):
        t = Tmp()
        repo, state = archive_repo(t)
        archive = state / "workspace_20250101-1000"
        big, built = archive / "qa-artifacts/T1/big.bin", archive / "qa-artifacts/T1/target/a"
        put(big, "x")
        put(built, "x")
        (state / "memory/history.md").mkdir(parents=True)
        for mode, floor in [("end-clean", []), ("disk", ["0"])]:
            with self.subTest(mode=mode):
                run = (script("rule-checks.sh").arg(mode).arg(repo).args(floor).arg("--fix")
                       .env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock").env("AI_DEV_TEAM_DISK_MIN_MB", "0")
                       .env("AI_DEV_TEAM_PROC_SCAN", "0").env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0").output())
                self.assertTrue(big.exists() and built.exists(), "%s: %s" % (mode, text(run)))

    def test_end_clean_runs_where_the_project_root_is_no_work_tree(self):
        t = Tmp()
        plain, bare = t.path() / "no repo", t.path() / "bare one"
        plain.mkdir()
        bare.mkdir()
        git(bare, ["init", "-q", "--bare", ".bare"])
        write(bare / ".git", "gitdir: ./.bare\n")
        outer = t.path() / "outer"
        inner = outer / "project"
        put(outer / "build/a", "x")
        put(outer / ".gitignore", "build/\n")
        git(t.path(), ["init", "-q", "outer"])
        inner.mkdir()
        for repo in [plain, bare, inner]:
            with self.subTest(repo=repo.name):
                state = repo / ".ai-dev-team"
                archive = state / "workspace_20250101-1000"
                put(archive / "02_tasks.md", ROWS)
                put(state / "workspace/02_tasks.md", ROWS)
                put(state / "workspace/qa-artifacts/T1/big", "x")
                put(repo / "build/a", "x")

                def end_clean(fix):
                    return (script("rule-checks.sh").arg("end-clean").arg(repo).args(fix)
                            .env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock").env("AI_DEV_TEAM_PROC_SCAN", "0")
                            .env("AI_DEV_TEAM_DISK_MIN_MB", "0").env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0").output())

                dry = end_clean([])
                self.assertEqual(dry.returncode, 1, text(dry))
                self.assertTrue(archive.exists() and " ran for " not in text(dry), text(dry))
                run = end_clean(["--fix"])
                out = text(run)
                self.assertTrue(out.endswith("COST-22 end-clean --fix ran for %s\n" % repo), out)
                self.assertTrue(not archive.exists() and not (state / "workspace/qa-artifacts/T1/big").exists(), out)
                self.assertTrue((state / "workspace/02_tasks.md").exists() and (outer / "build/a").exists(), out)
                self.assertEqual((repo / "build/a").exists(), repo != inner,
                                 "without git nothing tells what is ignored: " + out)
                self.assertEqual(run.returncode, 0, out)
                if repo != inner:
                    disk = script("rule-checks.sh").arg("disk").arg(repo).arg("--fix").output()
                    self.assertEqual(disk.returncode, 64, "never on /: " + text(disk))
        none = prune(t, ["end-clean", t.path() / "gone", "--fix"])
        self.assertEqual(none.returncode, 64, text(none))


class PluginAndBrowserTests(unittest.TestCase):
    def test_plugin_update_reads_a_folder_marketplace_in_place(self):
        t = Tmp()
        refs_copy, home, bin_dir = fake_plugin(t)
        log = t.path() / "log"

        def run(args):
            return (cmd("bash").arg(refs_copy / "plugin-update.sh").args(args).env("HOME", home).env("LOG", log)
                    .env("PATH", "%s:/usr/bin:/bin" % bin_dir).env_remove("XDG_STATE_HOME")
                    .current_dir(t.path()).output())

        up = run(["update", "--force"])
        self.assertEqual(up.returncode, 0)
        self.assertEqual(
            text(up), "plugin update: downloaded 1.0.1 → 1.0.2 · /reload-plugins (or a new session) loads it\n")
        self.assertIn("plugin update ai-dev-team@mvanvu -y", read(log))
        version = run(["version"])
        self.assertEqual(text(version), "plugin: installed 1.0.1 · upstream 1.0.1 · up to date\n")

    def test_team_browser_without_a_browser_and_url_quoting(self):
        t = Tmp()

        def run(args):
            return (script("team-browser.sh").args(args).env("TEAM_TOOLS", t.path())
                    .env("AI_DEV_TEAM_CDP_PORT", "1").env("AI_DEV_TEAM_CHROME", "/nonexistent/chrome")
                    .env("DISPLAY", ":none").output())

        for action in ["status", "stop"]:
            with self.subTest(action=action):
                got = run([action])
                self.assertEqual(got.returncode, 1)
                self.assertIn("not running", text(got))
        self.assertEqual(run(["open"]).returncode, 64)
        for args in [["start"], ["open", "http://x"]]:
            with self.subTest(args=args):
                started = run(args)
                self.assertEqual(started.returncode, 2)
                self.assertIn("no Chrome", err(started))
        bogus = run(["bogus"])
        self.assertEqual(bogus.returncode, 64)
        self.assertIn("Usage", text(bogus))
        quoted = cmd(refs() / "tool").args(["snippet", "url-quote", "http://h:1/a b?x=é&y=[1]#top;~+,@%20"]).output()
        self.assertEqual(text(quoted), "http://h:1/a%20b?x=%C3%A9&y=%5B1%5D%23top;~+,@%20\n")


class PruneArchivesTests(unittest.TestCase):
    def test_prune_archives_clears_every_closed_batch_in_one_run(self):
        t = Tmp()
        repo, state = archive_repo(t)

        def archive(n):
            return state / ("workspace_2025010%d-1000" % n)

        for n in range(1, 9):
            put(archive(n) / "02_tasks.md", "board %d\n" % n)
        put(archive(1) / "01_spec.md", "# Spec: Order list — filters\n\n## Goal\nx\n")
        put(archive(1) / "02_tasks.md", ROWS)
        put(archive(1) / "02_tasks-polish.md", ROWS)
        put(archive(2) / "01_spec.md", "# Danh sách đơn hàng\n\n## Goal\nFilter orders\n")
        put(archive(3) / "01_spec.md", "\n## Goal\n\nExport the monthly report\n")
        live = state / "workspace"
        put(live / "02_tasks.md", ROWS)
        generated(live)
        put(state / "memory/history.md", "- 2025-01-04 batch four: `workspace_20250104-1000`.")
        git(repo, ["add", "."])
        git(repo, ["commit", "-qm", "archives"])
        put(archive(4) / "02_tasks.md", "changed after the commit\n")
        put(archive(5) / "notes/04 dev.md", "never committed\n")
        put(archive(6) / "staged.md", "x")
        git(repo, ["add", "."])
        put(archive(9) / "a\nb", "x")
        for n in range(1, 9):
            generated(archive(n))
        outside = t.path() / "outside"
        put(outside / "f", "x")
        os.symlink(str(outside), str(archive(7) / "link"))
        os.symlink(str(outside), str(state / "workspace_20250110-1000"))
        alike = [
            "workspace_old/a", "workspace_20250101-1000-2/a", "workspace_20250101-1000.bak/a",
            "workspace_2025010-1000/a", "workspace_20250111-1000", "xworkspace_20250101-1000/a",
        ]
        for name in alike:
            put(state / name, "x")
        run = prune(t, ["prune-archives", state])
        out = text(run)
        self.assertEqual(run.returncode, 0, out)
        for n in range(1, 10):
            with self.subTest(archive=n):
                self.assertFalse(archive(n).exists(), out)
        for name in alike + ["workspace/02_tasks.md", "workspace/qa-artifacts/T1/big one.bin"]:
            with self.subTest(kept=name):
                self.assertTrue((state / name).exists(), out)
        self.assertTrue((outside / "f").exists() and (state / "workspace_20250110-1000").is_symlink(), out)
        history = history_of(state)
        lines = history.splitlines()
        self.assertEqual(len(lines), 9, history)
        for want in [
            "- 2025-01-04 batch four: `workspace_20250104-1000`.",
            "- workspace_20250101-1000: Order list — filters; 2 of 4 rows finished, open: T2",
            "- workspace_20250102-1000",
            "- workspace_20250103-1000: Export the monthly report",
            "- workspace_20250105-1000",
        ]:
            with self.subTest(want=want):
                self.assertIn(want, lines, history)
        tracked = next((l for l in out.splitlines() if "commit the removal of tracked files" in l), "")
        self.assertTrue("workspace_20250101-1000" in tracked and "workspace_20250109-1000" not in tracked, out)
        self.assertNotIn("at most 5", out)
        long = "- 2025-01-09 five lines\n  a\n  b\n  c\n  d\n- 2025-01-10 six lines\n  a\n\n  b\n  c\n  d\n  e\n"
        history += long
        write(state / "memory/history.md", history)
        again = prune(t, ["prune-archives", state])
        self.assertEqual(again.returncode, 0, text(again))
        self.assertIn("an entry of 6 lines (at most 5): - 2025-01-10 six", text(again))
        self.assertEqual(text(again).count("at most 5"), 1, text(again))
        self.assertEqual(history_of(state), history)
        keep = prune(t, ["prune-archives", state, "1"])
        self.assertEqual(keep.returncode, 64, "a count of archives to keep is no longer read")

    def test_prune_archives_keeps_an_archive_it_cannot_name_or_that_just_changed(self):
        t = Tmp()
        state = t.path() / "no repo/.ai-dev-team"
        archive = state / "workspace_20250101-1000"
        put(archive / "02_tasks.md", ROWS)
        generated(archive)

        def run():
            return prune(t, ["prune-archives", state])

        (state / "memory/history.md").mkdir(parents=True)
        kept = run()
        self.assertEqual(kept.returncode, 1, text(kept))
        self.assertTrue("workspace_20250101-1000: " in text(kept) and "cannot be written" in text(kept), text(kept))
        self.assertTrue((archive / "qa-artifacts/T1/big one.bin").exists(), text(kept))
        shutil.rmtree(str(state / "memory"))

        put(archive / "notes.md", "x")
        recent = script("rule-checks.sh").arg("prune-archives").arg(state).output()
        self.assertEqual(recent.returncode, 0, text(recent))
        self.assertTrue("next run" in text(recent) and (archive / "02_tasks.md").exists(), text(recent))
        self.assertFalse((state / "memory/history.md").exists(), "no entry before the archive goes")
        done = run()
        self.assertFalse(archive.exists(), text(done))
        self.assertEqual(history_of(state), "- workspace_20250101-1000: 1 of 2 rows finished, open: T2\n")

    @unittest.skipUnless(LINUX, "linux only")
    def test_prune_archives_keeps_only_a_claude_config_a_process_uses(self):
        t = Tmp()
        _repo, state = archive_repo(t)
        archive = state / "workspace_20250101-1000"
        qa = archive / "qa-artifacts/M5"
        env, cwd, opened, idle = qa / "env [1]", qa / "cwd", qa / "open", qa / "idle"
        for folder in (env, cwd, opened, idle):
            put(folder / ".credentials.json", "secret-value")
            put(folder / "logs/a.log", "x")
        put(archive / "02_tasks.md", ROWS)
        generated(archive)

        def run():
            return prune(t, ["prune-archives", state])

        users = []
        log = open(str(opened / "logs/a.log"), "rb")
        try:
            users.append(quiet_sleeper().env("CLAUDE_CONFIG_DIR", env).spawn())
            users.append(quiet_sleeper().current_dir(cwd).spawn())
            users.append(quiet_sleeper().stdin(log).spawn())
            users.append(quiet_sleeper().env("CLAUDE_CONFIG_DIR", t.path()).spawn())
            busy = run()
        finally:
            log.close()
            stop(users)
        out = text(busy)
        for folder, name in [(env, "env [1]"), (cwd, "cwd"), (opened, "open")]:
            with self.subTest(name=name):
                self.assertTrue((folder / ".credentials.json").exists() and (folder / "logs/a.log").exists(), out)
                self.assertIn("M5/%s: " % name, out)
        for gone in ["qa-artifacts/M5/idle", "qa-artifacts/T1", "02_tasks.md", ".task-base", "shots"]:
            with self.subTest(gone=gone):
                self.assertFalse((archive / gone).exists(), out)
        self.assertTrue("secret-value" not in out and busy.returncode == 0, out)
        free = run()
        self.assertFalse(archive.exists(), text(free))
        history = history_of(state)
        self.assertEqual(len(history.splitlines()), 1, history)

    def test_prune_archives_leaves_an_archive_whose_close_step_just_ran(self):
        t = Tmp()
        repo, state = archive_repo(t)
        live, archive = state / "workspace", state / "workspace_20250101-1000"
        put(live / "02_tasks.md", ROWS)
        put(live / "04_dev_T2.md", "notes of an open row\n")
        put(live / ".task-base/T2", "x")
        for name in ["02_tasks.md", "04_dev_T2.md", ".task-base/T2"]:
            old = time.time() - 3600
            os.utime(str(live / name), (old, old))
        os.rename(str(live), str(archive))

        def at(mode, path, minutes):
            c = script("rule-checks.sh").arg(mode).arg(path)
            if mode == "end-clean":
                c.arg("--fix")
            return (c.env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock").env("AI_DEV_TEAM_DISK_MIN_MB", "0")
                    .env("AI_DEV_TEAM_PROC_SCAN", "0").env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", minutes).output())

        run = at("prune-archives", state, "5")
        self.assertEqual(run.returncode, 0, "the close step goes on: " + text(run))
        self.assertIn("next run", text(run))
        for name in ["02_tasks.md", "04_dev_T2.md", ".task-base/T2"]:
            with self.subTest(file=name):
                self.assertTrue((archive / name).exists(), text(run))
        at("end-clean", repo, "5")
        self.assertTrue((archive / "04_dev_T2.md").exists(), "end-clean of another session")
        later = at("prune-archives", state, "0")
        self.assertFalse(archive.exists(), text(later))

    @unittest.skipUnless(LINUX, "linux only")
    def test_prune_archives_keeps_a_config_a_process_names_by_its_old_path(self):
        t = Tmp()
        _repo, state = archive_repo(t)
        live, archive = state / "workspace", state / "workspace_20250101-1000"
        for name in ["used", "idle"]:
            put(live / "qa-artifacts/M5" / name / ".credentials.json", "x")
        user = quiet_sleeper().env("CLAUDE_CONFIG_DIR", live / "qa-artifacts/M5/used").spawn()
        try:
            os.rename(str(live), str(archive))
            moved = prune(t, ["prune-archives", state])
            put(live / "qa-artifacts/M5/used/.credentials.json", "x")
            twin = prune(t, ["prune-archives", state])
        finally:
            stop([user])
        for run in (moved, twin):
            self.assertEqual(run.returncode, 0, text(run))
            self.assertIn("M5/used: ", text(run))
        self.assertTrue((archive / "qa-artifacts/M5/used/.credentials.json").exists(), text(twin))
        self.assertFalse((archive / "qa-artifacts/M5/idle").exists(), text(moved))
        prune(t, ["prune-archives", state])
        self.assertFalse(archive.exists())

    def test_two_prunes_at_once_write_one_digest_line(self):
        t = Tmp()
        _repo, state = archive_repo(t)
        put(state / "workspace_20250101-1000/02_tasks.md", ROWS)
        slow = t.path() / "slow-tool"
        tool = "'%s'" % TOOL if TOOL else "python3 -I -S -X utf8 '%s'" % (TESTS.parent / "tool.py")
        write(slow, "#!/bin/sh\nsleep 0.7\nexec %s \"$@\"\n" % tool)
        slow.chmod(0o755)

        def start():
            return (script("rule-checks.sh").arg("prune-archives").arg(state).env("AI_DEV_TEAM_TOOL", slow)
                    .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0").stdout(DEVNULL).stderr(DEVNULL).spawn())

        for run in [start(), start()]:
            run.wait(timeout=120)
        history = history_of(state)
        self.assertEqual(history, "- workspace_20250101-1000: 1 of 2 rows finished, open: T2\n")
        left = os.listdir(str(state / "memory"))
        self.assertEqual(len(left), 2, left)

        index = read(state / "memory/MEMORY.md")
        self.assertEqual(index.count("](history.md)"), 1, index)
        write(state / "memory/MEMORY.md", "- [Batches](history.md) — mine")
        put(state / "workspace_20250102-1000/02_tasks.md", ROWS)
        start().wait(timeout=120)
        self.assertEqual(read(state / "memory/MEMORY.md"), "- [Batches](history.md) — mine")
        put(state / "workspace_20250103-1000/02_tasks.md", ROWS)
        write(state / "memory/history.md.lock", "")
        start().wait(timeout=120)
        self.assertFalse((state / "workspace_20250103-1000").exists(), "the lock of a killed run does not hold for ever")

    def test_prune_archives_names_its_state_folder_and_what_the_user_must_delete(self):
        t = Tmp()
        repo, state = archive_repo(t)
        archive = state / "workspace_20250101-1000"
        put(archive / "qa-artifacts/M5/cfg/.claude.json", "{}")
        put(archive / "02_tasks.md", ROWS)
        put(state / "workspace/02_tasks.md", ROWS)
        put(state / "workspace/02_tasks_b.md", ROWS)
        put(state / "workspace/02_tasks-log.md", "- old\n")

        def end_clean(fix):
            return (script("rule-checks.sh").arg("end-clean").arg(repo).args(fix)
                    .env("AI_DEV_TEAM_LOCK", t.path() / "heavy.lock").env("AI_DEV_TEAM_PROC_SCAN", "0")
                    .env("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", "0").env("AI_DEV_TEAM_PROC_DIR", t.path() / "no proc")
                    .output())

        pruned = "COST-22 prune-archives: %s: " % state
        ran = "COST-22 end-clean --fix ran for %s\n" % repo
        dry = text(end_clean([]))
        self.assertTrue(pruned not in dry and ran not in dry, "a dry run is no clean-up: " + dry)
        out = text(end_clean(["--fix"]))
        self.assertTrue(pruned in out and out.endswith(ran), out)
        self.assertTrue(
            (archive / "qa-artifacts/M5/cfg/.claude.json").exists() and not (archive / "02_tasks.md").exists(), out)
        kept = next((l for l in out.splitlines() if "M5/cfg: " in l), "")
        self.assertIn("the user deletes it", kept, "no /proc, so no later run can tell: " + out)
        boards = [l for l in out.splitlines() if "second board" in l]
        self.assertEqual(len(boards), 1, out)
        self.assertTrue("02_tasks_b.md" in boards[0] and "team-paths.md" in boards[0], out)


if __name__ == "__main__":
    unittest.main()
