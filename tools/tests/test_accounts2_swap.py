"""The account commands that could delete a login, run in a shell inside a launcher session; temporary homes only."""

import json
import os
import subprocess
import unittest

from pathlib import Path

import accounts_support as support
from accounts_support import TOOL, AccountTest


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(value, separators=(",", ":")).encode("utf-8"))


class Folders:
    def __init__(self, _case):
        self.path = Path(support.tmp())
        self.sign_in(self.path / ".claude", self.path / ".claude.json", "sue")
        work = self.state() / "work"
        self.sign_in(work, work / ".claude.json", "wim")
        (work / ".team-signed-in").write_bytes(b"")

    def state(self):
        return self.path / "state"

    def sign_in(self, folder, config, user):
        ids = {"accountUuid": user, "organizationUuid": "org"}
        login = dict(ids, accessToken="secret-%s" % user)
        put(folder / ".credentials.json", {"claudeAiOauth": login})
        put(config, {"oauthAccount": ids})

    def run(self, folder, args):
        """As the launchers call it: the global config they pass follows CLAUDE_CONFIG_DIR."""
        env = {"HOME": str(self.path)}
        if folder is None:
            config = self.path / ".claude.json"
        else:
            env["CLAUDE_CONFIG_DIR"] = str(folder)
            config = folder / ".claude.json"
        done = subprocess.run([TOOL, "accounts", str(self.state()), str(config)] + args, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        done.stdout = done.stdout.decode("utf-8")
        done.stderr = done.stderr.decode("utf-8")
        return done

    def with_copy(self, token, runs_out):
        """The folder "copy", signed in to the shared login's Claude account with this token."""
        copy = self.state() / "copy"
        self.sign_in(copy, copy / ".claude.json", "sue")
        ids = {"accountUuid": "sue", "organizationUuid": "org"}
        for folder, tok, at in ((self.path / ".claude", "secret-sue", 1), (copy, token, runs_out)):
            login = dict(ids, accessToken=tok)
            if runs_out > 0:
                login["expiresAt"] = at
            put(folder / ".credentials.json", {"claudeAiOauth": login})
        (copy / ".team-signed-in").write_bytes(b"")
        return self

    def holds(self, folder, token):
        place = self.path / ".claude" if folder == "default" else self.state() / folder
        try:
            text = (place / ".credentials.json").read_bytes().decode("utf-8")
        except OSError:
            text = ""
        return '"%s"' % token in text


class LoginDeletion(AccountTest):
    def test_a_shell_inside_a_session_deletes_no_login(self):
        home = Folders(self)
        work = home.state() / "work"
        kept = (work / ".credentials.json").read_bytes()
        for args in (["extras"], ["remove", "work"], ["absorb"], ["settle", "work"]):
            with self.subTest(args=args):
                out = home.run(work, args)
                self.assertEqual(out.returncode, 1, out.stderr)
                self.assertEqual(out.stdout, "")
                self.assertIn("unset CLAUDE_CONFIG_DIR", out.stderr)
                self.assertEqual((work / ".credentials.json").read_bytes(), kept)
        # a killed save of the config left its copy, with the API key in it; this test itself still runs
        ended = subprocess.Popen(["true"])
        ended.wait()

        def copy(pid):
            return home.path / (".claude.json.team-%d" % pid)

        left, alive = copy(ended.pid), copy(os.getpid())
        for file in (left, alive):
            put(file, {"primaryApiKey": "secret-key"})
        out = home.run(None, ["extras"])
        self.assertTrue(out.returncode == 0 and out.stdout == "", out)
        self.assertTrue(not left.exists() and alive.exists())
        self.assertEqual(home.run(None, ["remove", "work"]).returncode, 0)
        self.assertFalse(work.exists())

    def test_tidy_looks_again_before_it_removes(self):
        # `tidy` listed "copy" and asks; meanwhile `default` in another terminal moves the shared login into it
        home = Folders(self).with_copy("secret-sue", 0)
        listed = home.run(None, ["extras"]).stdout
        self.assertTrue(listed.startswith("copy\x1f"), listed)
        self.assertEqual(home.run(None, ["adopt", "work"]).returncode, 0)
        self.assertTrue(home.holds("default", "secret-wim") and home.holds("copy", "secret-sue"))
        out = home.run(None, ["remove", "copy", "extra"])
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertTrue(out.stdout == "" and "copy was not removed" in out.stderr, out.stderr)
        self.assertNotIn("secret-", out.stderr)
        self.assertTrue(home.holds("copy", "secret-sue"))
        # no other word stands for it, and `remove <id>` stays the user's own order
        self.assertEqual(home.run(None, ["remove", "copy", "all"]).returncode, 64)
        self.assertTrue(home.holds("copy", "secret-sue"))
        self.assertEqual(home.run(None, ["remove", "copy"]).returncode, 0)
        self.assertFalse((home.state() / "copy").exists())

        home = Folders(self).with_copy("secret-sue", 0)
        out = home.run(None, ["remove", "copy", "extra"])
        self.assertEqual(out.returncode, 0, out)
        self.assertTrue(not (home.state() / "copy").exists() and home.holds("default", "secret-sue"))
        for id in ("work", "default", "gone"):
            with self.subTest(id=id):
                out = home.run(None, ["remove", id, "extra"])
                self.assertEqual(out.returncode, 1, out)
                self.assertTrue(home.holds("work", "secret-wim") and home.holds("default", "secret-sue"))

    def test_a_dropped_login_goes_only_while_plain_claude_holds_its_account(self):
        kept = "the new login was dropped, plain claude keeps the login it had"

        def drop(home):
            out = home.run(None, ["remove", "copy", "dropped", "file"])
            return out.returncode, out.stdout, out.stderr

        # the new login runs out later than the shared one
        home = Folders(self).with_copy("secret-later", 2)
        code, said, told = drop(home)
        self.assertEqual((code, told), (0, ""))
        self.assertEqual(said, "ai-dev-team: %s\n" % kept)
        self.assertTrue(not (home.state() / "copy").exists() and home.holds("default", "secret-sue"))

        home = Folders(self).with_copy("secret-later", 2)
        self.assertEqual(home.run(None, ["adopt", "work"]).returncode, 0)
        code, said, told = drop(home)
        self.assertEqual((code, said), (1, ""), told)
        self.assertTrue("copy was not removed" in told and "secret-" not in told)
        self.assertTrue(home.holds("copy", "secret-later") and home.holds("default", "secret-wim"))
        # a folder that is gone is an error, not a success
        self.assertEqual(home.run(None, ["remove", "copy"]).returncode, 0)
        code, said, told = drop(home)
        self.assertEqual((code, said), (1, ""))
        self.assertIn("no such account folder", told)

        # a failed sign-in left no login: nothing is said about one
        home = Folders(self)
        (home.state() / "copy").mkdir()
        self.assertEqual(drop(home), (0, "", ""))
        # without the place of the shared login it is no order at all
        home = Folders(self).with_copy("secret-sue", 0)
        out = home.run(None, ["remove", "copy", "dropped"])
        self.assertEqual(out.returncode, 64)
        inside = home.state() / "copy"
        out = home.run(inside, ["remove", "copy", "dropped", "file"])
        self.assertEqual(out.returncode, 1)
        self.assertTrue(home.holds("copy", "secret-sue"))

    def test_a_change_of_default_keeps_the_later_login_of_the_former_account(self):
        # the shared folder holds a login of sue left unused, "copy" the one in use, which runs out later
        home = Folders(self).with_copy("secret-later", 2)
        out = home.run(None, ["adopt", "work"])
        self.assertEqual(out.stdout, "copy\n")
        self.assertTrue(home.holds("copy", "secret-later") and home.holds("default", "secret-wim"))
        self.assertFalse((home.state() / "work").exists())
        # the later one is no folder to tidy away either
        home = Folders(self).with_copy("secret-later", 2)
        self.assertEqual(home.run(None, ["extras"]).stdout, "")
        self.assertEqual(home.run(None, ["remove", "copy", "extra"]).returncode, 1)
        self.assertTrue(home.holds("copy", "secret-later"))

    def test_the_later_login_of_the_shared_account_becomes_the_shared_login(self):
        def said(home, args):
            out = home.run(None, args)
            self.assertEqual(out.returncode, 0, "%r %r" % (args, out))
            return out.stdout

        def ids(text):
            return [line.split("\x1f")[0] for line in text.splitlines()]

        home = Folders(self).with_copy("secret-later", 2)
        (home.state() / ".default").write_bytes(b"copy\n")
        put(home.state() / ".quota/work.json",
            {"email": "wim@example.com", "uuid": "wim", "windows": [{"kind": "five_hour", "pct": 95}]})
        menu = said(home, ["start-offer", "work"])
        self.assertEqual(ids(menu)[1:], ["copy"], menu)
        self.assertEqual(ids(said(home, ["default-offers", "file"])), ["copy", "work"])
        rows = said(home, ["show"])
        row = next(line for line in rows.splitlines() if line.startswith("copy"))
        self.assertIn("ai-dev-team default moves it", row, rows)
        self.assertNotIn("tidy", rows)

        self.assertEqual(said(home, ["default-check", "copy", "file"]), "move\n")
        self.assertEqual(said(home, ["adopt", "copy"]), "\n")
        self.assertTrue(home.holds("default", "secret-later") and home.holds("work", "secret-wim"))
        self.assertFalse((home.state() / "copy").exists())
        self.assertEqual(said(home, ["default"]), "default\n")
        self.assertEqual(ids(said(home, ["default-offers", "file"])), ["work"])
        menu = said(home, ["start-offer", "work"])
        self.assertEqual(ids(menu)[1:], ["default"], menu)
        # the picked account is the default and starts next, whichever account was either before
        for files in ([".last"], [".default", ".last"]):
            with self.subTest(files=files):
                home = Folders(self).with_copy("secret-later", 2)
                for file in files:
                    (home.state() / file).write_bytes(b"work\n")
                said(home, ["adopt", "copy"])
                self.assertEqual(said(home, ["default"]), "default\n")
                self.assertEqual(said(home, ["last"]), "default\n")


if __name__ == "__main__":
    unittest.main()
