"""The launcher's `default`, `login` and `tidy`, and how it starts, stops and restarts; temporary homes only."""

import os
import shutil
import signal
import subprocess
import threading
import time
import unittest

from accounts_support import (
    LAUNCHER, TOOL, AccountTest, account_keys, at_the_question, holds, keeps_the_only_login, lines, read_json,
    runs, script, write, write_json,
)
from test_accounts2_tool import LINUX, Logins, Session, stopped_halfway, with_vars


def launching():
    return Logins().with_launcher()


def under(l, folder):
    start = str(folder) + os.sep
    return {path: text for path, text in l.files().items() if path.startswith(start)}


def fake_tool(l, name, body):
    """A script of this name in the test's folder; `{TOOL}` in it is the tool under test."""
    path = l.base / name
    script(path, body.replace("{TOOL}", TOOL))
    return path


def popen_launcher(args, env, **more):
    return subprocess.Popen(["bash", LAUNCHER] + args, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **more)


def reap(proc):
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def until(done, seconds=20):
    end = time.monotonic() + seconds
    pause = threading.Event()
    while not done() and time.monotonic() < end:
        pause.wait(0.1)
    return done()


class LauncherDefault(AccountTest):
    def test_launcher_default_moves_the_login(self):
        l = launching()
        # an older version stored the pick without moving the login: it is offered all the same
        write(l.state / ".default", "work\n")
        before = l.files()
        holds(l.launch("q", ["default"]), 0,
              ["Default now: wim@example.com",
               "> wim@example.com, the default of ai-dev-team, not of plain claude",
               "stays wim@example.com"])
        holds(l.launch(None, ["default"]), 64, ["run it in a terminal"])
        self.assertEqual(before, l.files())

        holds(l.launch("\n", ["default"]), 0,
              ["wim@example.com is now the default; ai-dev-team and plain claude start on it",
               'an account of its own: ai-dev-team --account "sue@example.com"'])
        self.assertEqual((l.holders("wim"), l.holders("sue"), l.folders()), (["default"], ["sue"], ["sue"]))
        self.assertEqual(l.launch(None, ["hello"]).code, 0)
        self.assertEqual(l.launch(None, ["--account", "sue@example.com", "again"]).code, 0)
        self.assertEqual(l.h.log(), ["default|shared|hello", "sue|%s|again" % str(l.state / "sue")])

        l = launching().signed_out()
        holds(l.launch("\n", ["default"]), 0,
              ["Default now: default (not signed in)", "wim@example.com is now the default"])
        self.assertEqual((l.holders("wim"), l.folders()), (["default"], []))
        (l.home / ".claude/.credentials.json").unlink()
        holds(l.launch("\n", ["default"]), 1, ["no account is signed in"])

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_default_asks_before_sessions_change_account(self):
        l = launching()
        before = l.files()
        with Session({"CLAUDE_CONFIG_DIR": l.state / "work"}) as one:
            holds(l.launch("\ny\n", ["default"]), 1,
                  ["wim@example.com is in use", "Close first", str(one.pid)])
        with Session({"HOME": l.home}) as shared:
            asked = ["they change to wim@example.com", "  Claude Code (process %d)" % shared.pid, "[y/N]"]
            for typed in ("\nn\n", "\n\n"):
                with self.subTest(typed=typed):
                    kept = l.launch(typed, ["default"])
                    holds(kept, 0, asked)
                    holds(kept, 0, ["the default stays sue@example.com"])
                    self.assertEqual(before, l.files())
            holds(l.launch("\ny\n", ["default"]), 0, asked)
            self.assertEqual(l.holders("wim"), ["default"])

    def test_launcher_leaves_a_login_outside_a_file_alone(self):
        l = launching()
        (l.home / ".claude/.credentials.json").unlink()

        def keychain(typed, args, login):
            return l.launch(typed, args, KEYCHAIN="1", AS=login)

        holds(keychain("\n", ["default"], ""), 0,
              ["wim@example.com is now the default", "Plain claude keeps its login", "/login"])
        self.assertEqual((l.holders("wim"), l.said(["default"])), (["work"], "work"))
        back = keychain("\x1b[B\n", ["default"], "")
        holds(back, 0, ["sue@example.com is now the default"])
        self.assertNotIn("/login", back.stdout)
        self.assertEqual(l.said(["default"]), "default")

        before = l.files()
        holds(keychain(None, ["login"], "sue org new"), 1, ["/login in claude"])
        self.assertEqual(before, l.files())
        other = keychain(None, ["login"], "tom org tom")
        holds(other, 0, ["tom@example.com is signed in", "ai-dev-team default"])
        self.assertEqual(l.holders("tom"), ["tom"])

    def test_launcher_never_takes_an_account_folder_for_the_shared_one(self):
        l = launching()
        before = l.files()
        inside = str(l.state / "work")
        for args in (["default"], ["login"]):
            with self.subTest(args=args):
                holds(l.launch("\n", args, CLAUDE_CONFIG_DIR=inside, AS="tom org tom"), 1,
                      ["unset CLAUDE_CONFIG_DIR"])
        self.assertEqual(before, l.files())
        self.assertEqual(l.h.log(), [], "no browser sign-in began")

    def test_launcher_refusals_change_nothing(self):
        l = launching()
        credential = l.home / ".claude/.credentials.json"
        credential.rename(l.home / "elsewhere")
        credential.symlink_to(l.home / "elsewhere")
        before = l.files()
        holds(l.launch("\n", ["default"]), 1, ["is a link: nothing was moved"])
        holds(l.sign_in([], "sue org new"), 1,
              ["is a link: nothing was moved", "keeps the login it had"])
        self.assertEqual(before, l.files())


class LauncherLogin(AccountTest):
    def test_launcher_signs_the_signed_out_shared_folder_in(self):
        l = launching().signed_out()
        write_json(l.state / ".quota/default.json", {"email": "old@example.com", "windows": []})
        # a key in the environment is no login of the folder
        out = l.launch(None, ["login", "My", "Work"], AS="wim org new", ANTHROPIC_API_KEY="secret-env")
        holds(out, 0, ["My Work is signed in, for plain claude too", '--account "My Work"'])
        self.assertEqual(l.h.log(), ["login shared"])
        # the account that already held this login is dropped, so it is kept once
        self.assertEqual((l.holders("new"), l.holders("wim"), l.folders()), (["default"], [], []))
        self.assertFalse((l.state / ".quota/default.json").exists())

        l = launching().signed_out()
        before = l.files()
        holds(l.sign_in([], "refused"), 1, ["sign-in failed"])
        self.assertEqual(before, l.files())

    def test_launcher_login_renews_the_shared_login(self):
        l = launching()
        holds(l.sign_in([], "sue org new"), 0,
              ["sue@example.com is signed in, for plain claude too"])
        holds(l.sign_in(["My", "Mail"], "sue org newer"), 0, ['--account "My Mail"'])
        # by the name it has now
        holds(l.sign_in(["my mail"], "sue org newest"), 0,
              ["My Mail is signed in, for plain claude too"])
        self.assertEqual((l.holders("newest"), l.holders("sue"), l.folders()), (["default"], [], ["work"]))
        self.assertEqual(read_json(l.global_)["theme"], "dark")

        # another login under the shared one's name: an account of its own, the name stays where it is
        holds(l.sign_in(["My Mail"], "sue org-2 second"), 0,
              ['"My Mail" is another account', "sue@example.com is signed in", "ai-dev-team default"])
        self.assertEqual((l.holders("newest"), l.holders("second")), (["default"], ["sue"]))
        self.assertEqual(l.said(["name", "default"]), "My Mail")

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_asks_before_it_renews_a_login_in_use(self):
        l = launching()
        with Session({"HOME": l.home}):
            before = l.files()

            def attempt(typed):
                return l.launch(typed, ["login", "Mine"], AS="sue org new")

            for typed in (None, "n\n"):
                with self.subTest(typed=typed):
                    holds(attempt(typed), 1, ["Claude Code (process", "the new login was dropped"])
                    self.assertEqual(before, l.files())
            holds(attempt("y\n"), 0, ["Mine is signed in"])
            self.assertEqual((l.holders("new"), l.holders("sue")), (["default"], []))

    def test_launcher_login_that_fails_leaves_nothing_behind(self):
        l = launching()
        write_json(l.state / ".quota/work.json", {"email": "wim@example.com", "uuid": "wim", "windows": []})
        before = l.files()
        work = l.state / "work"
        for login in ("refused", "cancelled"):
            with self.subTest(login=login):
                holds(l.sign_in([], login), 1, ["sign-in failed"])
                self.assertEqual(before, l.files(), login)
                holds(l.sign_in(["work"], login), 1, ["sign-in failed"])
                self.assertEqual(l.folders(), ["work"], login)
                # the account got its links to the shared folder; its login, mark and quota note are as they were
                after = l.files()
                lost = [(p, t) for p, t in before.items() if after.get(p) != t]
                self.assertTrue(not lost and str(work / ".team-signed-in") in after, lost)
                before = after

    def test_launcher_login_spares_the_login_an_undone_change_put_back(self):
        l = launching()
        (l.home / ".claude/.credentials.json").rename(l.home / "parked")
        undoing = fake_tool(l, "undoing-tool",
                            '#!/bin/sh\nif [ "$4" = recover ]; then\n  '
                            '[ ! -f "$HOME/parked" ] || mv "$HOME/parked" "$HOME/.claude/.credentials.json"\n'
                            "  exit 0\nfi\nexec '{TOOL}' \"$@\"\n")
        out = l.launch(None, ["login"], AI_DEV_TEAM_TOOL=str(undoing), AS="tom org tom")
        holds(out, 0, ["tom@example.com is signed in"])
        self.assertNotIn("cut off", out.stdout)
        self.assertEqual((l.holders("sue"), l.holders("tom")), (["default"], ["tom"]))

    def test_launcher_login_by_name_never_signs_over_another_login(self):
        l = launching()
        l.account("cee", "cid", "org")
        for id, name in (("work", "Work"), ("cee", "Cee"), ("default", "Mine")):
            l.said(["rename", id, name])
        work = l.state / "work"
        before = under(l, work)
        for login, new, holder, name in (("sue org new-s", "new-s", "default", "Mine"),
                                         ("cid org new-c", "new-c", "cee", "Cee"),
                                         ("tom org new-t", "new-t", "tom", "tom@example.com")):
            with self.subTest(login=login):
                holds(l.sign_in(["work"], login), 0,
                      ['"work" is another account and stays as it was', "%s is signed in" % name])
                self.assertEqual(l.holders(new), [holder])
                self.assertEqual(l.said(["name", holder]), name)
                self.assertEqual(before, under(l, work), login)
        self.assertEqual(l.folders(), ["cee", "tom", "work"])

        holds(l.sign_in(["Work"], "wim org new-w"), 0, ["Work is signed in", '--account "Work"'])
        self.assertEqual(l.holders("new-w"), ["work"])
        self.assertEqual(l.holders("wim"), [])
        self.assertEqual(l.folders(), ["cee", "tom", "work"])

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_by_name_drops_only_the_new_login(self):
        l = launching()
        l.said(["rename", "work", "Work"])

        def attempt(typed):
            return l.launch(typed, ["login", "Work"], AS="sue org new")

        dropped = ["the new login was dropped, plain claude keeps"]
        before = l.files()
        with Session({"HOME": l.home}):
            for typed in (None, "n\n"):
                with self.subTest(typed=typed):
                    holds(attempt(typed), 1, dropped)
                    self.assertEqual(before, l.files())
        credential = l.home / ".claude/.credentials.json"
        credential.rename(l.home / "elsewhere")
        credential.symlink_to(l.home / "elsewhere")
        before = l.files()
        holds(attempt(None), 1, dropped)
        self.assertEqual(before, l.files())

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_of_a_signed_out_account_keeps_it_apart_from_the_shared_one(self):
        l = launching()
        l.said(["rename", "work", "Work"])
        l.said(["rename", "default", "Mine"])
        work = l.state / "work"
        servers = {"mcpOAuth": {"tracker": {"accessToken": "kept"}}}
        write_json(work / ".credentials.json", servers)
        write_json(work / ".claude.json", {"theme": "light"})
        (work / ".team-signed-in").unlink()
        before = under(l, work)

        def still_signed_out(holder):
            self.assertEqual(l.holders(holder), ["default"])
            self.assertEqual(l.folders(), ["work"])
            self.assertEqual(l.said(["name", "work"]), "Work")
            self.assertEqual(l.said(["name", "default"]), "Mine")
            self.assertEqual(before, under(l, work))

        for login in ("refused", "cancelled"):
            with self.subTest(login=login):
                holds(l.sign_in(["Work"], login), 1, ["sign-in failed"])
                still_signed_out("sue")
        with Session({"HOME": l.home}):
            out = l.sign_in(["Work"], "sue org new")
            holds(out, 1, ["the new login was dropped"])
            still_signed_out("sue")
            self.assertEqual(l.holders("new"), [])
        holds(l.sign_in(["Work"], "sue org new"), 0,
              ['"Work" is another account', "Mine is signed in"])
        still_signed_out("new")

        out = l.sign_in(["Work"], "tom org tom")
        holds(out, 0, ["Work is signed in"])
        self.assertEqual((l.holders("tom"), l.folders()), (l.folders(), ["work"]))
        credential = read_json(work / ".credentials.json")
        self.assertEqual(credential["mcpOAuth"], servers["mcpOAuth"])
        config = read_json(work / ".claude.json")
        self.assertEqual(config["theme"], "light")
        self.assertEqual(config["oauthAccount"]["accountUuid"], "tom")

    def test_launcher_login_of_a_signed_out_account_in_a_keychain_stays_in_its_folder(self):
        # a keychain keeps a login by its folder, so it is signed in where it stays
        l = launching().signed_out()
        l.said(["rename", "work", "Work"])
        work = l.state / "work"
        (work / ".credentials.json").unlink()
        keys = l.base / "keys"
        write(keys, "%s\n" % str(l.home / ".claude"))
        write_json(l.global_, {"oauthAccount": account_keys("sue", "org")})

        def attempt(login):
            return l.launch(None, ["login", "Work"], AS=login, KEYS=str(keys))

        holds(attempt("tom org tom"), 0, ["Work is signed in"])
        self.assertEqual(l.folders(), ["work"])
        self.assertEqual(lines(keys)[1:], [str(work)])

        write(keys, "%s\n" % str(l.home / ".claude"))
        out = attempt("sue org sue")
        holds(out, 1, ["now signed in to the Claude account of plain"])
        self.assertEqual(l.folders(), ["work"])
        self.assertEqual(lines(keys)[1:], [str(work)])

    def test_launcher_login_by_name_leaves_a_login_outside_a_file_alone(self):
        l = launching()
        (l.state / "work/.credentials.json").unlink()
        before = l.files()
        out = l.launch(None, ["login", "work"], KEYCHAIN="1", AS="sue org new")
        holds(out, 1, ["not in a credential file", '--account "', "/login"])
        self.assertEqual(before, l.files())
        self.assertEqual(l.h.log(), [], "no browser sign-in began")

    def test_launcher_login_that_ends_early_drops_only_a_login_that_is_held_elsewhere(self):
        # the browser gave a login back, and the sign-in ends before `settle`
        for user, stays in (("tom", True), ("wim", True), ("sue", False)):
            with self.subTest(user=user):
                l = launching()
                ending = l.base / "ending-claude"
                script(ending, "#!/bin/sh\n'%s' \"$@\"\ncode=$?\n[ \"$1 $2\" != 'auth login' ] || exit 1\n"
                               "exit $code\n" % l.env["AI_DEV_TEAM_BIN"])
                before = l.files()
                out = l.launch(None, ["login"], AS="%s org new" % user, AI_DEV_TEAM_BIN=str(ending))
                holds(out, 1, ["sign-in failed"])
                dropped = "the new login was dropped, plain claude keeps the login it had"
                self.assertEqual(dropped in out.stderr, not stays, out)
                if stays:
                    holds(out, 1, ["account-1 was not removed", "account-1 stays"])
                    self.assertEqual(l.holders("new"), ["account-1"], out)
                    self.assertEqual(l.holders("sue"), ["default"])
                else:
                    self.assertEqual(before, l.files(), out)

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_with_a_tool_that_cannot_drop_deletes_nothing(self):
        l = launching()
        with Session({"HOME": l.home}):
            old = fake_tool(l, "old-tool",
                            '#!/bin/sh\nif [ "$4" = remove ] && [ $# -gt 5 ]; then echo \'usage: old\' >&2; '
                            "exit 64; fi\nexec '{TOOL}' \"$@\"\n")
            out = l.launch("n\n", ["login"], AS="sue org new", AI_DEV_TEAM_TOOL=str(old))
            holds(out, 1, ["ai-dev-team update", "the folder account-1 stays"])
            self.assertTrue("was dropped" not in out.stderr and "usage: old" not in out.stderr, out)
            self.assertEqual(l.holders("new"), ["account-1"])
            self.assertEqual(l.holders("sue"), ["default"])

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_tells_which_dropped_login_stays(self):
        l = launching()
        stuck = l.state / "account-1/stuck"
        self.addCleanup(lambda: stuck.is_dir() and stuck.chmod(0o700))
        told = ["the folder account-1 stays, with the login it may hold",
                "ai-dev-team tidy removes it once no login is lost with it"]
        for login, said in (("refused", "sign-in failed"), ("sue org new", "Claude Code (process")):
            with self.subTest(login=login):
                before = l.files()
                with Session({"HOME": l.home}):
                    out = l.launch(None, ["login"], AS=login, STUCK="1")
                holds(out, 1, [said])
                self.assertTrue(all(t in out.stderr for t in told), out)
                self.assertEqual(l.folders(), ["account-1", "work"])
                stuck.chmod(0o700)
                out = l.launch(None, ["tidy", "--yes"])
                holds(out, 0, ["removed account-1"])
                self.assertEqual((before, l.folders()), (l.files(), ["work"]))

    def test_launcher_login_stopped_while_its_folder_is_made_leaves_none(self):
        # `new-id` makes the folder: a stop that comes while it does so still finds nobody to remove it
        l = launching()
        stopped = fake_tool(l, "stopped-tool",
                            '#!/bin/bash\n[ "$4" = new-id ] || exec \'{TOOL}\' "$@"\nmkdir -p "$2/account-1"\n'
                            "over=$(ps -o ppid= -p $PPID | tr -d ' ')\n"
                            '[ "$(ps -o comm= -p $over)" != bash ] || kill -s $STOP $over\n'
                            "kill -s $STOP $PPID $$\necho account-1\n")
        before = l.files()
        for stop in ("INT", "TERM", "HUP"):
            with self.subTest(stop=stop):
                out = l.launch(None, ["login"], AI_DEV_TEAM_TOOL=str(stopped), AS="tom org tom", STOP=stop)
                self.assertNotEqual(out.code, 0, "%s %r" % (stop, out))
                self.assertEqual(l.h.log(), [], "no browser sign-in began")
                self.assertEqual((before, l.folders()), (l.files(), ["work"]))

    def test_launcher_login_that_the_tool_does_not_settle_is_no_success(self):
        l = launching()
        refusing = fake_tool(l, "refusing-tool",
                             '#!/bin/sh\nif [ "$4" = settle ]; then\n  echo \'ai-dev-team: it cannot move\' >&2\n'
                             "  exit 1\nfi\nexec '{TOOL}' \"$@\"\n")
        out = l.launch(None, ["login", "Tom"], AI_DEV_TEAM_TOOL=str(refusing), AS="tom org tom")
        holds(out, 1, ["it cannot move", "the login stays in the folder account-1"])
        self.assertEqual(out.stdout, "")
        self.assertEqual(l.holders("tom"), ["account-1"])
        self.assertFalse((l.state / ".names.json").exists())

    def test_launcher_login_that_lands_in_a_keychain_stays_in_the_new_folder(self):
        # a keychain keeps a login by its folder: moving or removing the folder would lose it
        l = launching()
        l.said(["rename", "work", "Work"])
        work = l.state / "work"
        (work / ".credentials.json").unlink()
        (work / ".team-signed-in").unlink()
        keys = l.base / "keys"

        def attempt(name, login):
            return l.launch(None, ["login", name], AS=login, KEYS=str(keys))

        new = l.state / "account-1"
        holds(attempt("Tom", "tom org tom"), 0, ["Tom is signed in"])
        self.assertEqual(l.folders(), ["account-1", "work"])
        self.assertEqual(l.said(["name", "account-1"]), "Tom")

        for name, login in (("Work", "ann org ann"), ("Again", "tom org tom")):
            with self.subTest(name=name):
                out = attempt(name, login)
                holds(out, 1, ["the login stays in the folder account-"])
                self.assertNotIn("is signed in", out.stdout)
        self.assertEqual(l.folders(), ["account-1", "account-2", "account-3", "work"])
        self.assertEqual(lines(keys)[0], str(new))


class LauncherStops(AccountTest):
    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_keeps_the_only_login_of_its_account_at_a_no(self):
        for typed in ("n\n", None):
            with self.subTest(typed=typed):
                l, shared, tool = at_the_question()
                self.addCleanup(shared.stop)
                out = l.launch(typed, ["login"], AS="sue org new", AI_DEV_TEAM_TOOL=tool)
                holds(out, 1, ["Claude Code (process"])
                keeps_the_only_login(l, out.stderr)

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_keeps_the_only_login_of_its_account_at_a_stop(self):
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=int(signum)):
                l, shared, tool = at_the_question()
                self.addCleanup(shared.stop)
                said = l.stop_at_the_question(signum, None, {"AS": "sue org new", "AI_DEV_TEAM_TOOL": tool})
                keeps_the_only_login(l, said)

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_launcher_login_stopped_at_the_question_leaves_nothing_behind(self):
        l = launching()
        with Session({"HOME": l.home}):
            tool, armed = l.tool_stopped_again()
            masks = l.base / "masks"
            before = l.files()
            for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                for again in ("", "INT", "TERM", "HUP"):
                    with self.subTest(signal=int(signum), again=again):
                        said = l.stop_at_the_question(
                            signum, armed if again else None,
                            {"AS": "sue org new", "AI_DEV_TEAM_TOOL": tool, "ARMED": armed, "AT": "remove",
                             "AGAIN": again, "MASKS": str(masks)})
                        self.assertIn("the new login was dropped", said)
                        if os.path.exists(armed):
                            os.unlink(armed)
                        self.assertEqual(before, l.files())

        def stops(status):
            return [int(line[len("SigIgn:"):].strip(), 16) & 0x4003
                    for line in status.splitlines() if line.startswith("SigIgn:")]

        with open("/proc/self/status", encoding="utf-8") as status:
            own = stops(status.read())
        seen = stops(masks.read_text(encoding="utf-8"))
        self.assertTrue(len(seen) >= 24 and all(m == own[0] for m in seen),
                        "Claude Code started with HUP, INT or TERM ignored: %r" % seen)

    def test_launcher_that_is_stopped_twice_leaves_no_run_note(self):
        l = launching()
        claude = fake_tool(l, "slow-claude", '#!/bin/bash\necho up >> "$LOG"\nexec sleep 5\n')
        tool, armed = l.tool_stopped_again()
        for name in ("INT", "TERM", "HUP"):
            with self.subTest(signal=name):
                env = with_vars(l.env, AI_DEV_TEAM_BIN=str(claude), AI_DEV_TEAM_TOOL=str(tool),
                               ARMED=str(armed), AT="release", AGAIN=name)
                launcher = popen_launcher(["--account", "default", "x"], env, preexec_fn=os.setpgrp)
                try:
                    until(lambda: l.h.log())
                    note = l.state / (".switch/%d.run.json" % launcher.pid)
                    self.assertTrue(note.exists(), "%s: the launcher runs" % name)
                    write(armed, str(launcher.pid))
                    os.killpg(launcher.pid, getattr(signal, "SIG" + name))
                    launcher.wait(timeout=30)
                    self.assertFalse(note.exists(), "%s: the run note stays" % name)
                    os.unlink(armed)
                    (l.base / "log").unlink()
                finally:
                    if launcher.poll() is None:
                        os.killpg(launcher.pid, signal.SIGKILL)
                    launcher.wait()


class LauncherRuns(AccountTest):
    def test_launcher_notes_the_account_it_runs(self):
        l = launching()

        def notes():
            return len([p for p in (l.state / ".switch").iterdir() if p.name.endswith(".run.json")])

        for printed in (["x"], ["-p", "x"]):
            with self.subTest(args=printed):
                out = l.launch(None, ["--account", "work"] + printed)
                self.assertEqual(out.code, 0, out)
                note = l.base / "log.note"
                self.assertEqual(read_json(note), {"account": "work"})
                note.unlink()
                self.assertEqual(notes(), 0)
        # the account a switch names may be gone by the time its session ended
        holds(l.launch(None, ["x"], SWITCH_TO="gone"), 1,
              ["no account gone", "ai-dev-team --resume abcd1234-aaaa"])
        self.assertTrue(not (l.state / "gone").exists() and notes() == 0)

    def test_launcher_goes_on_after_a_stopped_change(self):
        l = stopped_halfway().with_launcher()
        self.assertEqual(l.launch(None, ["--account", "work", "x"]).code, 0)
        self.assertEqual(l.h.log(), ["default|shared|x"])

        l = stopped_halfway().with_launcher()
        holds(l.launch("q", ["default"]), 0,
              ["finished: wim@example.com is now the login of plain claude",
               "Default now: wim@example.com", "> sue@example.com"])
        self.assertEqual((l.holders("wim"), l.holders("sue")), (["default"], ["sue"]))

    def test_launcher_tidy_stops_when_the_tool_refuses(self):
        l = launching()
        refusing = fake_tool(l, "refusing-tool",
                             "#!/bin/sh\necho 'ai-dev-team: unset CLAUDE_CONFIG_DIR first' >&2\nexit 1\n")
        for args in (["tidy"], ["tidy", "--yes"]):
            with self.subTest(args=args):
                out = l.launch("y\n", args, AI_DEV_TEAM_TOOL=str(refusing))
                holds(out, 1, ["unset CLAUDE_CONFIG_DIR"])
                self.assertEqual(out.stdout, "")

    def test_launcher_tidy_keeps_a_folder_that_got_a_login_after_its_question(self):
        def world():
            l = launching()
            l.account("copy", "sue", "org")
            (l.state / "account-9").mkdir(parents=True)
            return l

        for typed in ("y\n", None):
            with self.subTest(typed=typed):
                l = world()
                tool = l.changed_meanwhile("adopt work")
                args = ["tidy"] if typed is not None else ["tidy", "--yes"]
                out = l.launch(typed, args, AI_DEV_TEAM_TOOL=str(tool))
                holds(out, 1, ["[copy]: same Claude account as the shared login", "copy was not removed",
                               "ai-dev-team: removed account-9"])
                self.assertNotIn("ai-dev-team: removed copy", out.stdout)
                self.assertEqual((l.holders("sue"), l.holders("wim"), l.folders()),
                                 (["copy"], ["default"], ["copy"]), out)
        l = world()
        out = l.launch(None, ["tidy", "--yes"])
        holds(out, 0, ["ai-dev-team: removed copy", "ai-dev-team: removed account-9"])
        self.assertEqual((l.holders("sue"), l.folders()), (["default"], ["work"]))
        # an older tool does not know the second argument: it removes nothing, and the launcher says so by its exit code
        l = world()
        old = fake_tool(l, "old-tool",
                        '#!/bin/sh\nif [ "$4" = remove ] && [ $# -ne 5 ]; then echo \'usage: old\' >&2; exit 64; fi\n'
                        "exec '{TOOL}' \"$@\"\n")
        out = l.launch(None, ["tidy", "--yes"], AI_DEV_TEAM_TOOL=str(old))
        self.assertTrue(out.code == 1 and "removed" not in out.stdout, out)
        self.assertEqual(l.holders("sue"), ["copy", "default"])
        self.assertEqual(l.folders(), ["account-9", "copy", "work"])

    def test_launcher_tidy_takes_its_exit_code_from_no_variable_of_the_caller(self):
        l = launching()
        l.account("copy", "sue", "org")
        (l.state / "account-9").mkdir(parents=True)
        out = l.launch(None, ["tidy", "--yes"], stays="7")
        holds(out, 0, ["ai-dev-team: removed copy", "ai-dev-team: removed account-9"])
        self.assertEqual(l.folders(), ["work"])

    def test_launcher_runs_with_an_older_tool(self):
        l = launching()
        old = str(fake_tool(
            l, "old-tool",
            "#!/bin/sh\ncase $4 in\n  hold | release | recover | absorb | adopt | shared-login | default-offers | "
            "default-check)\n    echo 'usage: old' >&2; exit 64 ;;\nesac\nexec '{TOOL}' \"$@\"\n"))
        extra = {"AI_DEV_TEAM_TOOL": old, "AS": "tom org tom"}
        started = l.launch(None, ["--account", "work", "x"], **extra)
        self.assertTrue(started.code == 0 and "usage: old" not in started.stderr, started)
        before = l.files()
        for args in (["default"], ["login"]):
            with self.subTest(args=args):
                out = l.launch("\n", args, **extra)
                holds(out, 1, ["ai-dev-team update"])
                self.assertNotIn("usage: old", out.stderr)
        self.assertEqual(before, l.files())

    def test_launcher_starts_on_the_shared_login_without_an_account(self):
        l = launching()
        (l.state / "work/.credentials.json").unlink()
        (l.state / "work/.team-signed-in").unlink()
        for stored in ("gone", "work"):
            for file in (".default", ".last"):
                write(l.state / file, stored)
            self.assertEqual(l.launch(None, [stored]).code, 0)
        shutil.rmtree(str(l.state))
        self.assertEqual(l.launch(None, ["none"]).code, 0)
        self.assertEqual(l.h.log(), ["default|shared|gone", "default|shared|work", "default|shared|none"])
        holds(l.launch(None, ["list"]), 0, ["the shared login, the default"])

    def test_launcher_ends_with_claude_when_its_limit_watcher_misses_a_term(self):
        # bash can lose a TERM to a child it has just forked, so the launcher may not count on it
        l = launching()
        deaf = fake_tool(l, "deaf-tool",
                         '#!/bin/bash\nif [ "$4" = watch-limit ]; then\n  trap \'\' TERM\n  echo $$ > "$LOG.watcher"\n'
                         "  exec sleep 20\nfi\nexec '{TOOL}' \"$@\"\n")
        claude = fake_tool(l, "brief-claude", '#!/bin/bash\nuntil [ -s "$LOG.watcher" ]; do sleep 0.1; done\n')
        began = time.monotonic()
        out = l.launch(None, ["--account", "default", "x"], AI_DEV_TEAM_TOOL=str(deaf),
                       AI_DEV_TEAM_BIN=str(claude))
        self.assertEqual(out.code, 0, out)
        self.assertLess(time.monotonic() - began, 15, "it waited")
        watcher = lines(l.base / "log.watcher")[0]
        self.assertFalse(runs(watcher), "the watcher is left behind")

    def test_launcher_that_is_killed_leaves_no_switch_watcher(self):
        l = launching()
        claude = fake_tool(l, "slow-claude", '#!/bin/bash\necho up >> "$LOG"\nexec sleep 5\n')
        launcher = popen_launcher(["--account", "default", "x"], with_vars(l.env, AI_DEV_TEAM_BIN=str(claude)))
        self.addCleanup(reap, launcher)
        self.assertTrue(until(lambda: l.h.log()))
        found = subprocess.run(["pgrep", "-P", str(launcher.pid), "-f", "scripts/ai-dev-team"],
                               stdout=subprocess.PIPE)
        watcher = found.stdout.decode().strip()
        self.assertTrue(runs(watcher), "one watcher: %r" % watcher)
        launcher.kill()
        launcher.wait()
        self.assertTrue(until(lambda: not runs(watcher)), "%s is left behind" % watcher)

    def test_launcher_restart_waits_for_a_busy_change(self):
        l = launching()
        # the second `hold` meets a change that runs; each one notes what it was asked and the run note it found
        busy = fake_tool(l, "busy-tool",
                         '#!/bin/bash\nif [ "$4" = hold ]; then\n  '
                         'echo "$5 $(cat "$2"/.switch/*.run.json 2>/dev/null | tr -d \' \\n\')" >> "$LOG.holds"\n  '
                         'if [ "$(wc -l < "$LOG.holds")" = 2 ]; then echo \'ai-dev-team: another change runs\' >&2; '
                         "exit 1; fi\nfi\nexec '{TOOL}' \"$@\"\n")
        out = l.launch(None, ["--account", "work", "x"], AI_DEV_TEAM_TOOL=str(busy), SWITCH_TO="default",
                       SWITCH_ONCE="1")
        holds(out, 0, ["another change runs", "trying again"])
        work = str(l.state / "work")
        self.assertEqual(l.h.log(), ["work|%s|x" % work, "default|shared|--resume abcd1234-aaaa"])
        # the restart keeps the note of the account it ran until the new one takes its place
        kept = 'default {"account":"work"}'
        self.assertEqual(lines(l.base / "log.holds"), ["work ", kept, kept])


if __name__ == "__main__":
    unittest.main()
