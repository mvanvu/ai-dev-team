"""The tool's switch, version and config commands, the folder marketplace and the move of the shared login."""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import accounts_support as support
from accounts_support import (
    ROOT, STAR, TOOL, AccountTest, account_keys, base_env, bash, login, mode, place_launcher, read_json,
    script, tool, with_env, write, write_json,
)

LINUX = sys.platform.startswith("linux")


def root():
    return Path(ROOT)


def with_vars(env, **pairs):
    return with_env(env, pairs)


class Logins(support.Logins):
    """The shared helper with its folders as paths."""

    base = property(lambda self: Path(self.h.base))
    home = property(lambda self: Path(self.h.home))
    state = property(lambda self: Path(self.h.state))
    global_ = property(lambda self: Path(self.h.global_))

    def run(self, args, env=None):
        return self.run_in(args, self.env if env is None else env)

    def refused(self, args, text, env=None):
        self.refused_in(args, text, self.env if env is None else env)


class Session(support.Session):
    def __init__(self, env):
        super().__init__(env.items())
        self.pid = self.child.pid


def stopped_halfway():
    """A change stopped after the shared login was parked: the shared folder holds none."""
    l = Logins()
    l.account("sue", "sue", "org")
    (l.home / ".claude/.credentials.json").unlink()
    write_json(l.state / ".swap.json", {"picked": "work", "parked": "sue", "login": "login:wim:org",
                                        "phase": "take", "fresh": True, "renew": False})
    return l


class ToolCommands(AccountTest):
    def test_folder_marketplace_is_linked_and_updated_in_place(self):
        t = Path(support.tmp())
        home = t / "home"
        folder = t / "src"
        launcher = place_launcher(folder)
        refs = folder / "skills/project-profiling/references"
        refs.mkdir(parents=True)
        for name in ("plugin-update.sh", "tool"):
            shutil.copy(str(root() / "skills/project-profiling/references" / name), str(refs / name))
        write(folder / ".claude-plugin/plugin.json", '{"version": "1.0.1"}')
        plugins = home / ".claude/plugins"
        write_json(plugins / "known_marketplaces.json",
                   {"mvanvu": {"source": {"source": "directory", "path": str(folder)},
                               "installLocation": str(folder)}})
        write_json(plugins / "installed_plugins.json",
                   {"plugins": {"ai-dev-team@mvanvu": [{"version": "1.0.1"}]}})
        write(home / ".claude.json", "{}")
        log = t / "log"
        fake = t / "fake-claude"
        script(fake, '#!/usr/bin/env bash\necho "$*" >> "$LOG"\ncase "$*" in "plugin marketplace list") '
                     'echo mvanvu ;; "plugin list") echo ai-dev-team@mvanvu ;; esac\n')
        bindir = t / "bin"
        bindir.mkdir()
        (bindir / "claude").symlink_to(fake)
        env = with_vars(base_env(home), LOG=str(log), PATH="%s:/usr/bin:/bin" % bindir)
        inst = bash(root() / "install.sh", [], with_vars(env, TEAM_INSTALL_CLAUDE=str(fake)))
        self.assertEqual(inst.code, 0, inst)
        self.assertEqual(os.readlink(str(home / ".local/bin/ai-dev-team")), str(launcher),
                         "install.sh links a folder marketplace's launcher")
        up = bash(launcher, ["update"], with_vars(env, AI_DEV_TEAM_BIN=str(fake)))
        self.assertTrue(up.code == 0 and "checkout" not in up.stdout
                        and "plugin update ai-dev-team@mvanvu -y" in log.read_text(encoding="utf-8"), up)
        pu = bash(refs / "plugin-update.sh", ["update", "--force"], env)
        self.assertTrue(pu.code == 0 and "checkout" not in pu.stdout,
                        "plugin-update.sh updates a folder marketplace: %r" % (pu,))

    def test_tool_reads_switch_requests_versions_and_copies_configs(self):
        t = Path(support.tmp())
        env = base_env(t)
        s, g = t / "state", t / "g.json"
        sw = t / "sw.json"
        write_json(sw, {"account": "work", "session": "abcd1234-aaaa", "prompt": "go\n  on", "mode": "clear"})
        self.assertEqual(tool(s, g, ["read-switch", str(sw)], env).stdout,
                         "work\nabcd1234-aaaa\ngo on\nclear\n")
        self.assertEqual(tool(s, g, ["read-switch", str(t / "none.json")], env).stdout, "\n\n\n\n")
        installed = t / "installed.json"
        write_json(installed, {"plugins": {"ai-dev-team@mk": [{"version": "1.0.1"}]}})

        def version(key):
            return tool(s, g, ["plugin-version", str(installed), key], env).stdout

        self.assertEqual((version("ai-dev-team@mk"), version("other@mk")), ("1.0.1\n", ""))
        self.assertEqual(tool(s, g, ["bogus"], env).code, 64)
        copied = t / "copy.json"
        write_json(g, {"oauthAccount": {"a": 1}, "primaryApiKey": "k", "theme": "dark", "note": "\u00e9"})
        self.assertEqual(tool(s, g, ["copy-config", str(g), str(copied)], env).code, 0)
        self.assertEqual(copied.read_bytes().decode("utf-8"),
                         '{\n  "theme": "dark",\n  "note": "\\u00e9"\n}')
        self.assertEqual(mode(copied), 0o600)
        self.assertEqual(tool(s, g, ["copy-config", str(g), str(copied)], env).code, 1, "never overwritten")


class SharedLogin(AccountTest):
    def test_a_picked_account_becomes_the_shared_login(self):
        l = Logins()
        state = l.state
        l.account("other", "ola", "org")
        (state / "empty").mkdir(parents=True)
        write_json(state / ".names.json", {"work": "Work", "default": "Mine"})
        for id, user in (("default", "sue"), ("work", "wim")):
            write_json(state / (".quota/%s.json" % id),
                       {"at": 1, "email": "%s@example.com" % user, "uuid": user, "windows": []})
        write_json(state / ".auto.json", {"enabled": False, "tried": {"work": 5.0}})
        # an older version stored the picked account as the launcher's default only
        write(state / ".default", "work\n")
        self.assertEqual(l.said(["shared-login"]), "file")
        self.assertEqual(l.said(["default-offers", "file"]).splitlines(),
                         ["other\x1fola@example.com\x1fola@example.com", "work\x1fWork\x1fwim@example.com"])
        self.assertEqual(l.said(["default-check", "work", "file"]), "move")
        self.assertEqual(l.said(["adopt", "work"]), "sue")

        self.assertEqual((l.holders("wim"), l.holders("sue")), (["default"], ["sue"]))
        self.assertEqual(read_json(l.global_), {"theme": "dark", "projects": {"/x": {"n": 1}},
                                                "oauthAccount": account_keys("wim", "org")})
        self.assertEqual(read_json(state / "sue/.claude.json")["oauthAccount"], account_keys("sue", "org"))
        self.assertTrue((state / "sue/.team-signed-in").exists() and not (state / "work").exists())
        self.assertEqual((l.said(["default"]), l.said(["last"])), ("default", "default"))
        self.assertEqual(read_json(state / ".names.json"), {"default": "Work", "sue": "Mine"})
        self.assertEqual(read_json(state / ".quota/default.json")["uuid"], "wim")
        self.assertEqual(read_json(state / ".quota/sue.json")["uuid"], "sue")
        self.assertFalse((state / ".quota/work.json").exists())
        self.assertEqual(read_json(state / ".auto.json"), {"enabled": False, "tried": {"default": 5.0}})
        rows = l.said(["show"])
        self.assertTrue(
            "Work (wim@example.com) %s, the shared login, the default" % STAR in rows
            and any(x.startswith("Mine (sue@example.com)") and "not signed in" not in x
                    for x in rows.splitlines()), rows)
        self.assertEqual((mode(state / "sue"), mode(state / "sue/.claude.json")), (0o700, 0o600))

        # and back
        self.assertEqual(l.said(["adopt", "sue"]), "wim")
        self.assertEqual((l.holders("sue"), l.holders("wim")), (["default"], ["wim"]))
        self.assertEqual(read_json(state / ".names.json"), {"default": "Mine", "wim": "Work"})

    def test_a_signed_out_shared_folder_takes_the_login(self):
        l = Logins()
        (l.home / ".claude/.credentials.json").unlink()
        l.global_.unlink()
        self.assertEqual(l.said(["shared-login"]), "none")
        self.assertEqual(l.said(["adopt", "work"]), "")
        self.assertEqual(l.holders("wim"), ["default"])
        self.assertEqual(read_json(l.global_)["oauthAccount"], account_keys("wim", "org"))
        self.assertEqual(len(l.said(["list"]).splitlines()), 1)
        self.assertEqual(mode(l.global_), 0o600)

        # an API key is a login too: it gets a folder, also when the credential file is gone
        l = Logins()
        (l.home / ".claude/.credentials.json").unlink()
        write_json(l.global_, {"primaryApiKey": "secret-key", "theme": "dark"})
        self.assertEqual(l.said(["shared-login"]), "key")
        parked = l.said(["adopt", "work"])
        self.assertEqual(read_json(l.state / parked / ".claude.json")["primaryApiKey"], "secret-key")
        self.assertTrue((l.state / parked / ".team-signed-in").exists())
        self.assertIsNone(read_json(l.global_).get("primaryApiKey"))
        self.assertEqual(l.holders("wim"), ["default"])

    def test_what_cannot_be_read_or_is_a_link_moves_nothing(self):
        def aside(path, l):
            real = l.home / "elsewhere"
            path.rename(real)
            path.symlink_to(real)

        def lost(l):
            l.global_.unlink()
            write(l.home / ".claude/backups/.claude.json.backup.1", "{}")

        table = [
            (".claude/.credentials.json is a link", lambda l: aside(l.home / ".claude/.credentials.json", l)),
            ("work/.credentials.json is a link", lambda l: aside(l.state / "work/.credentials.json", l)),
            ("work is a link", lambda l: aside(l.state / "work", l)),
            ("cannot read", lambda l: write(l.global_, '{"theme": ')),
            ("cannot read", lambda l: write(l.home / ".claude/.credentials.json", "{")),
            ("cannot read", lambda l: write(l.state / "work/.credentials.json", "")),
            ("Sign the account in again", lambda l: write(l.state / "work/.claude.json", "[]")),
            ("cannot read", lost),
            ("no account work", lambda l: shutil.rmtree(str(l.state / "work"))),
        ]
        for row, (text, spoil) in enumerate(table):
            with self.subTest(row=row, text=text):
                l = Logins()
                spoil(l)
                l.refused(["default-check", "work", "file"], text)
                l.refused(["adopt", "work"], text)

    def test_a_login_outside_a_credential_file_is_not_moved(self):
        l = Logins()
        state = l.state
        before = l.files()
        self.assertEqual(l.said(["default-check", "work", "keychain"]), "keep")
        (state / "work/.credentials.json").unlink()
        self.assertEqual(l.said(["default-check", "work", "file"]), "keep")
        l.refused(["adopt", "work"], "not kept in a credential file")
        write(state / "work/.credentials.json", before[str(state / "work/.credentials.json")])
        self.assertEqual(before, l.files())
        # the launcher's own default, as before, and the way back from it
        self.assertEqual(l.run(["set-default", "work"]).code, 0)
        self.assertEqual(l.said(["default"]), "work")
        self.assertEqual([r.split("\x1f")[0] for r in l.said(["default-offers", "keychain"]).splitlines()],
                         ["work", "default"])

    def test_an_account_folder_is_never_taken_for_the_shared_one(self):
        l = Logins()
        link = l.base / "link"
        link.symlink_to(l.state / "work")
        for folder in (l.state / "work", l.state / "gone", link):
            env = with_vars(l.env, CLAUDE_CONFIG_DIR=str(folder))
            for args in (["shared-login"], ["default-check", "work", "file"], ["adopt", "work"]):
                with self.subTest(folder=folder.name, args=args):
                    l.refused(args, "unset CLAUDE_CONFIG_DIR", env)
        # a shared folder chosen by the user is no account's
        own = l.home / "own"
        own.mkdir(parents=True)
        env = with_vars(l.env, CLAUDE_CONFIG_DIR=str(own))
        self.assertEqual(l.run(["adopt", "work"], env).code, 0)
        self.assertEqual(l.holders("wim"), ["own"])

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_a_login_in_use_stays_where_it_is(self):
        l = Logins()
        home, state = l.home, l.state
        work = state / "work"
        l.account("other", "ola", "org")
        with Session({"CLAUDE_CONFIG_DIR": work, "HOME": home}) as one:
            l.refused(["default-check", "work", "file"], "Close first: Claude Code (process")
            l.refused(["adopt", "work"], str(one.pid))
            self.assertEqual(l.said(["default-check", "other", "file"]), "move")
        # a launcher that waits to restart its session, and one that is gone
        self.assertEqual(l.said(["hold", "work", str(os.getpid())]), "work")
        note = state / (".switch/%d.run.json" % os.getpid())
        shutil.copy(str(note), str(state / ".switch/2147483646.run.json"))
        with subprocess.Popen(["/bin/bash", "-c", "read line"], stdin=subprocess.PIPE) as launcher:
            note.rename(state / (".switch/%d.run.json" % launcher.pid))
            out = l.run(["adopt", "work"])
            self.assertTrue(out.code == 1
                            and "the ai-dev-team launcher (process %d)" % launcher.pid in out.stderr, out)
            self.assertEqual(l.holders("wim"), ["work"])
            self.assertFalse((state / ".switch/2147483646.run.json").exists())
            self.assertEqual(l.run(["release", str(launcher.pid)]).code, 0)

            # sessions of the shared folder are only told
            with Session({"HOME": home}) as shared, Session({"HOME": l.base}):
                write_json(home / (".claude/sessions/%d.json" % shared.pid),
                           {"pid": shared.pid, "cwd": "/some/place"})
                self.assertEqual(l.said(["default-check", "work", "file"]),
                                 "move\nClaude Code in /some/place (process %d)" % shared.pid)
                self.assertEqual(l.said(["adopt", "work"]), "sue")

    def test_a_direct_sign_in_of_the_shared_folder_keeps_one_folder_per_login(self):
        l = Logins()
        state = l.state
        write_json(state / ".names.json", {"work": "Work"})
        # the same person in another organization, and an API key of the same account, are other logins
        l.account("team", "wim", "org-2")
        l.account("key", "wim", "org")
        (state / "key/.credentials.json").unlink()
        write_json(state / "key/.claude.json",
                   {"primaryApiKey": "secret-key", "oauthAccount": account_keys("wim", "org")})
        write_json(l.home / ".claude/.credentials.json", login("wim", "org", "new"))
        write_json(l.global_, {"oauthAccount": account_keys("wim", "org")})
        offers = l.said(["default-offers", "file"])
        self.assertTrue(offers.startswith("team\x1f") and len(offers.splitlines()) == 1, offers)
        self.assertEqual(l.run(["absorb"]).code, 0)
        self.assertEqual((l.holders("new"), l.holders("wim")), (["default"], ["team"]))
        self.assertTrue(not (state / "work").exists() and (state / "key/.claude.json").exists())
        self.assertEqual(l.said(["name", "default"]), "Work")

    def test_the_shared_login_is_the_default_without_a_usable_account(self):
        l = Logins()
        state = l.state

        def started():
            return (l.said(["default"]), l.said(["last"]))

        def store(id):
            for file in (".default", ".last"):
                write(state / file, "%s\n" % id)

        shared = ("default", "default")
        store("gone")
        self.assertEqual(started(), shared)
        # a sign-in that failed halfway took the mark, the login still works
        store("work")
        (state / "work/.team-signed-in").unlink()
        self.assertEqual(started(), ("work", "work"))
        (state / "work/.credentials.json").unlink()
        self.assertEqual(started(), shared)
        rows = l.said(["show"]).splitlines()
        self.assertTrue(rows and "the shared login, the default" in rows[0], rows)
        shutil.rmtree(str(state))
        self.assertEqual(started(), shared)
        self.assertIn("the shared login, the default", l.said(["show"]))

    def test_signing_in_to_the_shared_login_again_renews_it(self):
        l = Logins()
        state = l.state
        write_json(state / ".names.json", {"default": "Mine"})

        def sign_in(org):
            l.account("account-7", "sue", org)
            write_json(state / "account-7/.credentials.json", login("sue", org, "fresh"))
            return l.said(["settle", "account-7"])

        self.assertEqual(sign_in("org"), "default")
        self.assertEqual((l.holders("sue"), l.holders("fresh")), (["default"], ["account-7"]))
        self.assertEqual(l.said(["default-check", "account-7", "file"]), "move")
        self.assertEqual(l.said(["adopt", "account-7"]), "")
        self.assertEqual((l.holders("sue"), l.holders("fresh")), ([], ["default"]))
        self.assertFalse((state / "account-7").exists())
        self.assertEqual(l.said(["name", "default"]), "Mine")
        self.assertEqual(read_json(l.global_)["theme"], "dark")

        # not wanted after all: the shared login stays as it was
        before = l.files()
        self.assertEqual(sign_in("org"), "default")
        self.assertEqual(l.run(["remove", "account-7"]).code, 0)
        self.assertEqual(before, l.files())

        # the same e-mail in another organization is another login
        self.assertEqual(sign_in("org-2"), "sue")
        self.assertEqual(len(l.said(["list"]).splitlines()), 3)
        # a folder signed in under a chosen id keeps it
        self.assertEqual(l.said(["settle", "work"]), "work")

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_a_session_whose_account_is_unknown_counts_as_in_use(self):
        l = Logins()
        l.account("account-7", "sue", "org")
        with Session({}) as one:
            self.assertEqual(l.said(["default-check", "account-7", "file"]),
                             "move\nClaude Code (process %d)" % one.pid)
            # it may be the picked account
            l.refused(["adopt", "work"], "its account cannot be told")
            # so it may be for a folder with a later login of the shared account, which was there before
            l.account("copy", "sue", "org")
            for file, at in ((l.home / ".claude/.credentials.json", 1),
                             (l.state / "copy/.credentials.json", 2)):
                later = login("sue", "org", "sue")
                later["claudeAiOauth"]["expiresAt"] = at
                write_json(file, later)
            for args in (["default-check", "copy", "file"], ["adopt", "copy"]):
                l.refused(args, "its account cannot be told")
        inside = l.state / "copy"
        with Session({"CLAUDE_CONFIG_DIR": inside, "HOME": l.home}) as two:
            l.refused(["adopt", "copy"], str(two.pid))
        self.assertEqual(l.said(["default-check", "copy", "file"]), "move")

    def test_the_former_login_gets_an_id_no_account_has(self):
        l = Logins()
        state = l.state
        l.account("Sue", "ola", "org")
        l.account("third", "tom", "org")
        write_json(state / ".names.json", {"third": "sue-2"})
        self.assertEqual(l.said(["adopt", "work"]), "sue-3")
        self.assertEqual(l.holders("ola"), ["Sue"])
        self.assertEqual(l.said(["resolve", "sue-2"]), "third")

    def test_runs_at_the_same_time_lose_no_login(self):
        l = Logins()
        (l.state / ".swap.lock").mkdir()
        l.refused(["adopt", "work"], "another change of the default account runs")
        l.refused(["hold", "work", "1"], "another change of the default account runs")
        for round_ in range(5):
            with self.subTest(round=round_):
                l = Logins()
                l.account("other", "ola", "org")

                def spawn(args):
                    return subprocess.Popen([TOOL, "accounts", str(l.state), str(l.global_)] + args,
                                            env=l.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

                runs = [spawn(["adopt", "work"]), spawn(["adopt", "other"]),
                        spawn(["adopt", "work"]), spawn(["recover"])]
                for run in runs:
                    run.wait(timeout=60)
                holders = [l.holders(u) for u in ("sue", "wim", "ola")]
                self.assertTrue(all(len(h) == 1 for h in holders), holders)
                self.assertEqual(len({x for h in holders for x in h}), 3, holders)
                self.assertNotIn("default", holders[0], holders)
                self.assertFalse((l.state / ".swap.json").exists())

    def test_a_stopped_change_is_finished_by_the_next_command(self):
        def done(l):
            self.assertEqual((l.holders("wim"), l.holders("sue")), (["default"], ["sue"]))
            self.assertTrue(not (l.state / "work").exists() and not (l.state / ".swap.json").exists())

        l = stopped_halfway()
        self.assertEqual(l.said(["recover"]), "wim@example.com")
        done(l)
        self.assertEqual(l.said(["recover"]), "")

        # a launcher that starts the moved account runs it where it is now
        l = stopped_halfway()
        self.assertEqual(l.said(["hold", "work", "1"]), "default")
        done(l)

        # the parked folder looks like a copy of the shared login while it holds the only one
        l = stopped_halfway()
        self.assertEqual(l.said(["extras"]), "")
        done(l)

    @unittest.skipUnless(LINUX, "needs /proc")
    def test_a_stopped_change_keeps_its_folders_while_the_account_runs(self):
        l = stopped_halfway()
        with Session({"CLAUDE_CONFIG_DIR": l.state / "work"}) as one:
            l.refused(["recover"], "in use. Close first")
            l.refused(["adopt", "work"], str(one.pid))
            self.assertEqual(l.said(["extras"]), "")
            l.refused(["remove", "sue"], "not finished")
            self.assertEqual(l.said(["hold", "sue", "1"]), "sue")


if __name__ == "__main__":
    unittest.main()
