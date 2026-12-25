"""The account tool on configs, names, listings and quota notes."""
import json
import os
import re
import shutil
import threading
import time
import unittest

from accounts_support import (
    BAR, FAR, STAR, AccountTest, Home, base_env, is_link, iso, join, mode, now_ms, read, read_json, signed, tmp, tool,
    write, write_json,
)


class ApproveMovesTest(AccountTest):
    def test_approve_moves_always_trusts_the_started_folder(self):
        h = Home()

        def folder(name):
            path = join(h.base, name)
            os.makedirs(path, exist_ok=True)
            return path

        parent, repo = folder("ws"), folder("ws/repo")

        def started(config, args):
            write_json(h.global_, config)
            h.names(["approve-moves", "default"] + args)
            return read_json(h.global_)

        trust = {"hasTrustDialogAccepted": True}

        # a trusted parent does not cover a repository under it, and the entry keeps its other fields
        def config(entry):
            return {"theme": "dark", "projects": {parent: trust, repo: entry}}

        kept = config({"allowedTools": ["x"], "hasTrustDialogAccepted": True})
        for entry in ({"allowedTools": ["x"]}, {"allowedTools": ["x"], "hasTrustDialogAccepted": False}):
            with self.subTest(entry=entry):
                self.assertEqual(started(config(entry), [repo]), kept)
        # a launcher that started before an update still names the account it left
        self.assertEqual(
            started({"theme": "dark"}, [repo, "work"]), {"theme": "dark", "projects": {repo: trust}}
        )

        # Claude Code looks a linked folder up by its real path
        link = join(h.base, "link")
        os.symlink(repo, link)
        self.assertEqual(started({"projects": {}}, [link]), {"projects": {repo: trust}})

        # an entry that is already there leaves the file as it is, byte for byte
        text = '{ "projects" : %s }' % json.dumps({repo: trust})
        write(h.global_, text)
        h.names(["approve-moves", "default", repo])
        self.assertEqual(read(h.global_), text)

        # the home folder, a link to it included, gets no entry
        home_link = join(h.base, "home-link")
        os.symlink(h.home, home_link)
        for path in (h.home, home_link):
            with self.subTest(path=path):
                untouched = {"projects": {}}
                self.assertEqual(started(untouched, [path]), untouched)

        # an empty config or none yet is a first start too; one that does not parse is left for Claude Code to restore
        only = {"projects": {repo: trust}}
        self.assertEqual(started({}, [repo]), only)
        os.remove(h.global_)
        h.names(["approve-moves", "default", repo])
        self.assertEqual(read_json(h.global_), only)
        self.assertEqual(mode(h.global_), 0o600)
        write(h.global_, '{"projects": ')
        h.names(["approve-moves", "default", repo])
        self.assertEqual(read(h.global_), '{"projects": ')

    def test_approve_moves_keeps_what_a_locked_writer_saves(self):
        h = Home()
        write_json(h.global_, {"count": 0})
        lock = join(h.home, ".claude.json.lock")
        stop = threading.Event()
        repos = [join(h.base, "r%d" % i) for i in range(60)]
        saved = [0]
        failed = []

        def writer():
            try:
                save_until_stopped()
            except BaseException as error:
                failed.append(error)

        def save_until_stopped():
            while not stop.is_set():
                try:
                    os.mkdir(lock)
                except OSError:
                    time.sleep(0.0002)
                    continue
                data = read_json(h.global_)
                time.sleep(0.003)
                saved[0] += 1
                data["count"] = saved[0]
                data["k%d" % saved[0]] = 1
                upcoming = join(h.home, "next.json")
                write_json(upcoming, data)
                os.replace(upcoming, h.global_)
                os.rmdir(lock)
                time.sleep(0.001)

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            for repo in repos:
                h.names(["approve-moves", "default", repo])
        finally:
            stop.set()
            thread.join()
        self.assertEqual(failed, [], "the writer failed")
        data = read_json(h.global_)
        lost = [i for i in range(1, saved[0] + 1) if "k%d" % i not in data]
        untrusted = [r for r in repos if data["projects"].get(r, {}).get("hasTrustDialogAccepted") is not True]
        self.assertGreater(saved[0], 20, "the writer hardly ran")
        self.assertTrue(
            not lost and not untrusted, "of %d saves lost %r, untrusted %r" % (saved[0], lost, untrusted)
        )
        self.assertFalse(os.path.exists(lock))

    def test_approve_moves_locks_as_claude_code_does(self):
        h = Home()
        lock = join(h.home, ".claude.json.lock")
        repo = join(h.base, "repo")

        def trusted():
            return read_json(h.global_).get("projects", {}).get(repo, {}).get("hasTrustDialogAccepted") is True

        def locked(age):
            write_json(h.global_, {})
            os.mkdir(lock)
            stamp = time.time() - age
            os.utime(lock, (stamp, stamp))
            started = time.monotonic()
            h.names(["approve-moves", "default", repo])
            return time.monotonic() - started

        took = locked(11)
        self.assertTrue(
            took < 1.0 and trusted() and not os.path.exists(lock), "a lock a dead process left: %r" % took
        )
        took = locked(0)
        self.assertTrue(
            1.0 <= took < 5.0 and trusted() and os.path.exists(lock),
            "a held lock is waited for, never taken: %r" % took,
        )
        # nothing to write: no wait
        started = time.monotonic()
        h.names(["approve-moves", "default", repo])
        self.assertLess(time.monotonic() - started, 1.0)

    def test_approve_moves_writes_through_a_link_and_leaves_a_lost_config_to_its_backup(self):
        h = Home()
        repo = join(h.base, "repo")
        real = join(h.base, "dotfiles/claude.json")
        write_json(real, {"theme": "dark"})
        os.remove(h.global_)
        os.symlink(real, h.global_)
        h.names(["approve-moves", "default", repo])
        self.assertTrue(is_link(h.global_))
        self.assertEqual(
            read_json(real), {"theme": "dark", "projects": {repo: {"hasTrustDialogAccepted": True}}}
        )
        os.remove(h.global_)
        write(join(h.home, ".claude/backups/.claude.json.backup.1700000000000"), "{}")
        h.names(["approve-moves", "default", repo])
        self.assertFalse(
            os.path.exists(h.global_), "Claude Code shows how to restore it only while it is missing"
        )


class NamesAndQuotaTest(AccountTest):
    def test_shared_email_is_ambiguous(self):
        top = tmp()
        shared = {"oauthAccount": {"emailAddress": "same@example.com"}}
        write_json(join(top, ".claude.json"), shared)
        write_json(join(top, "state/dup/.claude.json"), shared)
        signed(join(top, "state/dup"))
        env = base_env(top)
        fits = tool(join(top, "state"), join(top, ".claude.json"), ["resolve", "same@example.com"], env)
        self.assertTrue(fits.code == 2 and "default, dup" in fits.stderr, fits)
        picked = tool(join(top, "state"), join(top, ".claude.json"), ["resolve", "dup"], env)
        self.assertEqual(picked.stdout.strip(), "dup")

    def test_start_offer_and_last_account(self):
        top = tmp()
        so = join(top, "start")
        g = join(so, "global.json")
        env = base_env(top)
        # calm ranks before roomy (less used); roomy2 is another folder of roomy's Claude account, so only one shows
        for account, kind, pct in (
            ("near", "five_hour", 93),
            ("roomy", "seven_day", 20),
            ("full", "seven_day", 91),
            ("fab", "fable", 99),
            ("calm", "seven_day", 10),
            ("roomy2", "seven_day", 30),
        ):
            signed(join(so, account))
            write_json(
                join(so, ".quota", account + ".json"),
                {
                    "email": "%s@example.com" % account.rstrip("2"),
                    "at": now_ms(),
                    "windows": [{"kind": kind, "pct": pct, "resetsAt": FAR}],
                },
            )

        def offer(account):
            return tool(so, g, ["start-offer", account], env).stdout

        near = offer("near")
        found = near.rstrip("\n").split("\n")
        rows = [line.split("\x1f") for line in found[1:]]
        self.assertIn("5h 93%", found[0], near)
        self.assertEqual([r[0] for r in rows], ["calm", "roomy", "default"])
        self.assertIn("7d 10%", rows[0][2])
        self.assertEqual((offer("roomy"), offer("fab")), ("", ""))
        write_json(
            join(so, ".quota/near.json"),
            {
                "email": "near@example.com",
                "windows": [{"kind": "five_hour", "pct": 99, "resetsAt": "2000-01-01T00:00:00Z"}],
            },
        )
        self.assertEqual(offer("near"), "", "a window that reset weighs nothing")

        def last():
            return tool(so, g, ["last"], env).stdout.strip()

        lasts = [last()]
        tool(so, g, ["set-last", "near"], env)
        lasts.append(last())
        os.remove(join(so, "near/.team-signed-in"))
        lasts.append(last())
        tool(so, g, ["set-default", "roomy"], env)
        lasts.append(last())
        self.assertEqual(lasts, ["default", "near", "default", "roomy"])

    def test_folders_of_one_login_settle_tidy_show_and_rename(self):
        top = tmp()
        tw = join(top, "twins")
        state, shared = join(tw, "accounts"), join(tw, "shared")
        g = join(tw, "global.json")
        write(join(shared, "projects/keep.txt"), "shared")
        env = base_env(top)
        for account, email in (
            ("work", "x@example.com"),
            ("work-2", "x@example.com"),
            ("spare", "x@example.com"),
            ("home", "y@example.com"),
            ("account-3", ""),
            ("account-9", "y@example.com"),
        ):
            os.makedirs(join(state, account))
            if email:
                signed(join(state, account))
                write_json(join(state, ".quota", account + ".json"), {"email": email, "windows": []})
        os.symlink(join(shared, "projects"), join(state, "spare/projects"))
        write_json(join(state, ".names.json"), {"work": "Work"})
        # mine: a folder of the shared login's Claude account; account-5: a new sign-in to it
        write_json(join(state, ".quota/default.json"), {"email": "z@example.com", "windows": []})
        for account in ("mine", "account-5"):
            signed(join(state, account))
            write_json(join(state, ".quota", account + ".json"), {"email": "z@example.com", "windows": []})

        def run(args):
            return tool(state, g, args, env)

        def rows(args):
            return run(args).stdout.split("\n")

        settled_shared = run(["settle", "account-5"]).stdout
        # the new login is only there until `adopt` moves it to the shared folder
        self.assertTrue(settled_shared.strip() == "default" and os.path.exists(join(state, "account-5")))
        self.assertEqual(run(["remove", "account-5"]).code, 0)
        listing = run(["show"]).stdout
        shown = listing.split("\n")
        extras = {}
        for line in rows(["extras"]):
            if line:
                fields = line.split("\x1f")
                extras[fields[0]] = fields[2]
        signed_in = {"claudeAiOauth": {"accessToken": "secret-new"}}
        write_json(join(state, "account-9/.credentials.json"), signed_in)
        settled = run(["settle", "account-9"]).stdout
        self.assertEqual(read_json(join(state, "home/.credentials.json")), signed_in)
        self.assertEqual(sorted(extras), ["account-3", "account-9", "mine", "spare", "work-2"])
        self.assertEqual(extras["mine"], "same Claude account as the shared login")
        self.assertFalse(any(l.startswith("mine") for l in shown))
        self.assertTrue(
            any(l.startswith("z@example.com %s, the shared login, also in folder mine" % STAR) for l in shown),
            listing,
        )
        write_json(join(state, ".names.json"), {"work": "Work", "mine": "Personal"})
        renamed = run(["rename", "mine", "Personal"])
        labels = read_json(join(state, ".names.json"))
        self.assertTrue(
            renamed.code == 0 and labels.get("default") == "Personal" and "mine" not in labels,
            "%r %r" % (renamed, labels),
        )
        # one e-mail in two organizations is two logins with two quotas: neither folded, removed nor merged
        write_json(
            join(state, "mine/.credentials.json"),
            {"claudeAiOauth": {"accountUuid": "u", "organizationUuid": "team"}},
        )
        write_json(
            join(tw, "shared-login/.credentials.json"),
            {"claudeAiOauth": {"accountUuid": "u", "organizationUuid": "personal"}},
        )
        env["CLAUDE_CONFIG_DIR"] = join(tw, "shared-login")
        self.assertTrue(any(l.startswith("mine\x1f") for l in rows(["list"])))
        self.assertFalse(any(l.startswith("mine\x1f") for l in rows(["extras"])))
        self.assertFalse(
            any(l.startswith("Personal %s" % STAR) and "also in" in l for l in rows(["show"]))
        )
        # nearly spent, the shared login is offered the same e-mail's other organization, which has room
        write_json(
            join(state, ".quota/default.json"),
            {
                "email": "z@example.com",
                "at": now_ms(),
                "windows": [{"kind": "five_hour", "pct": 95, "resetsAt": FAR}],
            },
        )
        offer = run(["start-offer", "default"]).stdout
        self.assertTrue(any(l.startswith("mine\x1f") for l in offer.split("\n")[1:]), repr(offer))
        del env["CLAUDE_CONFIG_DIR"]
        self.assertTrue(
            "[work-2]" in listing and "[spare]" in listing and "[work]" not in listing, listing
        )
        self.assertTrue(any(l.startswith("Work") and "quota unknown" in l for l in shown), listing)
        self.assertTrue(
            settled.strip() == "home"
            and not os.path.exists(join(state, "account-9"))
            and os.path.exists(join(state, "home/.team-signed-in"))
        )
        self.assertEqual(run(["remove", "spare"]).code, 0)
        self.assertTrue(
            not os.path.exists(join(state, "spare")) and os.path.exists(join(shared, "projects/keep.txt"))
        )

    def test_quota_text_in_the_list(self):
        top = tmp()
        state = join(top, "state")
        g = join(top, "global.json")
        env = base_env(top)
        now = now_ms()
        hour = 3600000.0

        def fresh(at):
            return {
                "email": "X@example.com",
                "at": at,
                "windows": [
                    {"kind": "fable", "pct": 30, "resetsAt": iso(now + 3.0 * hour)},
                    {"kind": "five_hour", "pct": 42, "resetsAt": iso(now + 30.0 * 60000.0)},
                    {"kind": "seven_day", "pct": 12, "resetsAt": iso(now - 1000.0)},
                ],
            }

        def quota_of(note):
            shutil.rmtree(state, ignore_errors=True)
            signed(join(state, "q"))
            write_json(join(state, ".quota/q.json"), note)
            out = tool(state, g, ["show"], env).stdout
            line = next((l for l in out.split("\n") if STAR not in l), "")
            _head, found, tail = line.partition(BAR)
            return BAR + tail if found else line

        qfresh = quota_of(fresh(now - 60000.0))
        prefix = " \u2502 5h 42% \u23f3"
        self.assertTrue(qfresh.startswith(prefix), repr(qfresh))
        clock, found, rest = qfresh[len(prefix):].partition(" \u00b7 ")
        self.assertTrue(found and re.search(r" [AP]M\Z", clock), repr(qfresh))
        self.assertTrue(
            rest.startswith("7d 0% \u00b7 Fable 30% \u23f3") and "as of" not in qfresh, repr(qfresh)
        )
        self.assertEqual(
            quota_of({"email": "x@example.com", "at": now, "windows": [{"kind": "five_hour", "pct": 42.5}]}),
            " \u2502 5h 43%",
        )
        self.assertTrue(quota_of(fresh(now - 3.0 * hour)).endswith(" (as of 3h ago)"))
        self.assertTrue(quota_of(fresh(now - 72.0 * hour)).endswith(" (as of 3d ago)"))
        self.assertEqual(quota_of({}), " \u2502 quota unknown")
        self.assertEqual(quota_of({"email": "x@example.com", "windows": []}), " \u2502 quota unknown")
        # a note of another login than the credential's: the e-mail is the config's, so the note is not this
        # account's
        write_json(
            join(state, "q/.credentials.json"),
            {"claudeAiOauth": {"accountUuid": "u1", "organizationUuid": "o1"}},
        )
        write_json(
            join(state, "q/.claude.json"),
            {"oauthAccount": {"emailAddress": "x@example.com", "accountUuid": "u1"}},
        )
        write_json(
            join(state, ".quota/q.json"),
            {"email": "other@example.com", "uuid": "u2", "windows": [{"kind": "five_hour", "pct": 3}]},
        )
        out = tool(state, g, ["show"], env).stdout
        self.assertIn("x@example.com \u2502 quota unknown", out.split("\n"), repr(out))


if __name__ == "__main__":
    unittest.main()
