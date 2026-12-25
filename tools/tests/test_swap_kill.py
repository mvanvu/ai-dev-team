"""A change of the default account cut short at every step and finished or undone by the next command."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_swap_world import (  # noqa: E402
    MARK, SwapCase, accounts, after, credential, killed_after, load_obj, mode, put, sign_in, swap, write)


class KillTest(SwapCase):
    def test_a_kill_at_any_step_loses_no_login(self):
        steps = self.killed_everywhere(self.world, self.nothing_lost, self.moved)
        self.assertGreaterEqual(steps, 15)

    def test_a_kill_while_a_change_is_finished_or_undone_loses_no_login(self):
        undone = finished = 0
        for first in range(200):
            for second in range(200):
                w = self.world()
                if killed_after(first, lambda: w.a.adopt("work"))[1] is None:
                    self.assertTrue(undone > 5 and finished > 5, f"{undone} {finished}")
                    return
                at = f"killed after {first} steps, then after {second}"
                error = killed_after(second, w.a.recover)[1]
                self.nothing_lost(w, at)
                if error is None:
                    break
                # whether the picked login had moved decides, and one more run ends it
                if w.a.recover() or w.holders("t-new") == ["default"]:
                    finished += 1
                    self.moved(w, at)
                else:
                    undone += 1
                    self.untouched(w, at)
        self.fail("the change never ran through")

    def test_a_kill_loses_nothing_across_file_systems(self):
        def device(path):
            try:
                return os.stat(path).st_dev
            except OSError:
                return None

        other = "/dev/shm"
        if device(other) is None or device(other) == device(tempfile.gettempdir()):
            self.skipTest("/dev/shm is no second file system here")
        self.killed_everywhere(lambda: self.world(other), self.nothing_lost, self.moved)

    def test_a_kill_loses_no_api_key_and_keeps_other_sign_ins(self):
        def make():
            w = self.world()
            # an API key is the shared login; the credential file holds only an MCP server's sign-in
            put(w.a.credential_file("default"), {"mcpOAuth": {"server": {"accessToken": "t-mcp"}}})
            put(w.a.shared_global, dict(w.global_config(), primaryApiKey="k-old"))
            return w

        def safe(w, at):
            self.assertTrue(w.key_holders("k-old"), at)
            self.assertTrue(w.holders("t-new"), at)

        def done(w, at):
            self.assertEqual(w.key_holders("k-old"), ["old"], at)
            self.assertTrue(w.a.signed_in("old") and not w.a.in_file("old"), at)
            self.assertEqual(w.holders("t-new"), ["default"], at)
            kept = load_obj(w.a.credential_file("default"))
            self.assertEqual(kept["mcpOAuth"]["server"]["accessToken"], "t-mcp", at)
            self.assertEqual(mode(w.a.credential_file("default")), 0o600, at)
            self.assertNotIn("primaryApiKey", w.global_config(), at)
            self.assertEqual(w.residue(), [], at)

        self.killed_everywhere(make, safe, done)

    def test_signing_in_again_replaces_the_shared_login(self):
        def make():
            w = self.world()
            put(w.a.credential_file("work"), credential("old", "t-again"))
            config = {"oauthAccount": sign_in("old")}
            put(w.a.config("work"), config)
            # another folder that already repeated the shared login goes with the change
            put(w.a.credential_file("copy"), credential("old", "t-copy"))
            put(w.a.config("copy"), config)
            write(os.path.join(w.a.at("copy"), MARK), "")
            put(w.a.at(".names.json"), {"default": "Old name"})
            write(w.a.at(".default"), "other\n")
            put(w.a.shared_global, dict(w.global_config(), primaryApiKey="k-mine",
                                        customApiKeyResponses={"approved": ["b"]}))
            return w

        def safe(w, at):
            self.assertTrue(w.holders("t-again"), at)
            self.assertEqual(w.servers("default")["mine"], "m-mine", at)

        def done(w, at):
            self.assertEqual(w.holders("t-again"), ["default"], at)
            self.assertEqual(w.a.ids(), ["default"], at)
            self.assertEqual(w.a.name("default"), "Old name", at)
            self.assertEqual(w.servers("default"), {"both": "m-shared", "mine": "m-mine"}, at)
            config = w.global_config()
            self.assertEqual(config["theme"], "dark", at)
            self.assertEqual(config["primaryApiKey"], "k-mine", at)
            self.assertEqual(config["customApiKeyResponses"], {"approved": ["b"]})
            self.assertEqual(w.residue(), [], at)

        self.killed_everywhere(make, safe, done)

    def test_a_failed_move_is_undone(self):
        # the picked folder cannot be written: its credential file cannot leave it
        w = self.world()
        work = w.a.at("work")
        os.chmod(work, 0o500)
        names = load_obj(w.a.at(".names.json"))
        with self.assertRaises(OSError) as caught:
            w.a.adopt("work")
        os.chmod(work, 0o700)
        error = caught.exception
        self.assertNotIsInstance(error, InterruptedError)
        self.assertEqual(w.holders("t-old"), ["default"], str(error))
        self.assertEqual(w.holders("t-new"), ["work"])
        self.assertEqual(w.a.ids(), ["default", "work"])
        self.assertEqual(w.global_config()["oauthAccount"], sign_in("old"))
        self.assertEqual(names, load_obj(w.a.at(".names.json")))
        self.assertEqual(w.residue(), [])
        # the config is locked by another process for longer than the wait
        lock = f"{w.a.shared_global}.lock"
        os.mkdir(lock)
        with self.assertRaises(OSError) as caught:
            w.a.adopt("work")
        self.assertIn("try again", str(caught.exception))
        self.assertEqual(w.holders("t-old"), ["default"])
        self.assertEqual(w.a.ids(), ["default", "work"])
        os.rmdir(lock)
        w.a.adopt("work")
        self.moved(w, "after both failures")

    def test_the_newer_of_two_copies_stays(self):
        # stopped between the copy and the end of the move, then the shared copy was renewed
        w = self.world()
        for steps in range(40):
            killed_after(steps, lambda: w.a.adopt("work"))
            change = w.a.journal()
            if change is not None and change.phase == swap.TAKE:
                break
        renewed = credential("new", "t-renewed")
        renewed["claudeAiOauth"]["expiresAt"] = 2
        put(w.a.credential_file("default"), renewed)
        self.assertTrue(w.a.recover())
        self.assertEqual(w.holders("t-renewed"), ["default"])
        self.assertEqual(w.a.ids(), ["default", "old"])

    def test_what_only_the_old_folder_holds_is_kept(self):
        w = self.world()
        write(os.path.join(w.a.at("work"), "notes.txt"), "only here")
        write(os.path.join(w.a.at("work"), "history.jsonl"), "theirs")
        write(os.path.join(w.a.shared, "history.jsonl"), "ours")
        w.a.adopt("work")

        def read(path):
            with open(path, encoding="utf-8") as file:
                return file.read()

        self.assertEqual(read(os.path.join(w.a.shared, "notes.txt")), "only here")
        self.assertEqual(read(os.path.join(w.a.shared, "history.jsonl")), "ours")
        self.assertFalse(os.path.exists(w.a.at("work")))
        aside = w.a.at(next(name for name in os.listdir(w.a.state) if name.startswith(".left-work")))
        self.assertEqual(read(os.path.join(aside, "history.jsonl")), "theirs")
        self.assertEqual(len(os.listdir(aside)), 1)

    def test_an_api_key_signed_in_after_a_kill_is_kept(self):
        for out_of_file in (True, False):
            for steps in range(200):
                with self.subTest(out_of_file=out_of_file, steps=steps):
                    w = self.world()
                    if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                        self.assertGreaterEqual(steps, 15)
                        break
                    at = f"after {steps}, {out_of_file}"
                    w.sign_in_with_key("k-third")
                    if out_of_file:
                        # the sign-in took the Claude login out of the file
                        data = {k: v for k, v in w.a.credentials("default").items() if k not in swap.LOGIN_KEYS}
                        put(w.a.credential_file("default"), data)
                    else:
                        self.nothing_lost(w, at)
                    w.a.recover()
                    self.assertEqual(w.key_holders("k-third"), ["default"], at)
                    self.assertEqual(w.residue(), [], at)
                    if not out_of_file:
                        self.nothing_lost(w, at)
                    if "work" in w.a.ids():
                        w.a.adopt("work")
                        self.assertEqual(len(w.key_holders("k-third")), 1, at)
                        self.assertNotEqual(w.key_holders("k-third"), ["default"], at)
                        self.assertEqual(w.holders("t-new"), ["default"], at)

    def test_a_folder_of_the_shared_login_keeps_its_own_sign_ins(self):
        def make():
            w = self.world()
            copy = dict(credential("old", "t-copy"), mcpOAuth={"own": "m-own"})
            put(w.a.credential_file("copy"), copy)
            put(w.a.config("copy"),
                {"oauthAccount": sign_in("old"), "customApiKeyResponses": {"approved": ["c"]}})
            write(os.path.join(w.a.at("copy"), MARK), "")
            return w

        w = make()
        self.assertEqual(w.a.adopt("work"), "copy")
        self.assertEqual(w.holders("t-old"), ["copy"])
        self.assertEqual(w.servers("copy"), {"own": "m-own"})
        self.assertEqual(load_obj(w.a.config("copy"))["customApiKeyResponses"], {"approved": ["c"]})
        # with an API key of its own it is not written over
        w = make()
        put(w.a.config("copy"), {"oauthAccount": sign_in("old"), "primaryApiKey": "k-copy"})
        put(w.a.shared_global, dict(w.global_config(), primaryApiKey="k-old"))
        self.assertEqual(w.a.adopt("work"), "old")
        self.assertEqual(w.key_holders("k-copy"), ["copy"])
        self.assertEqual(w.key_holders("k-old"), ["old"])
        # undone, the login is in one place again
        for steps in range(200):
            w = make()
            if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                break
            if not w.a.recover() and w.holders("t-new") == ["work"]:
                self.assertEqual(w.holders("t-old"), ["default"], f"after {steps}")
                self.assertEqual(w.servers("copy"), {"own": "m-own"})
            w.rerun()
            self.assertEqual(len(w.holders("t-old")), 1, f"after {steps}")
            self.assertEqual(w.holders("t-new"), ["default"], f"after {steps}")

    def test_a_login_of_an_unknown_organization_is_no_renewal(self):
        w = self.world()

        def token(value):
            return {"claudeAiOauth": {"accessToken": value}}

        person = {"accountUuid": "old", "emailAddress": "old@example.com"}
        put(w.a.credential_file("default"), token("t-old"))
        put(w.a.shared_global, {"theme": "dark", "oauthAccount": person})
        put(w.a.credential_file("work"), token("t-new"))
        put(w.a.config("work"), {"oauthAccount": sign_in("old")})
        shutil.rmtree(w.a.at(".quota"), ignore_errors=True)
        self.assertEqual(w.a.settle("work", None), "default")
        parked = w.a.adopt("work")
        self.assertEqual(w.holders("t-new"), ["default"])
        self.assertEqual(w.holders("t-old"), [parked])
        self.assertTrue(not w.a.extras() and not w.a.shared_twins())

    def test_a_taken_over_lock_stops_the_run(self):
        other = {"picked": "x", "parked": "y", "phase": "park"}
        for steps in range(200):
            w = self.world()
            state = w.a.state
            taken = []

            def act():
                lock = os.path.join(state, ".swap.lock")
                os.rmdir(lock)
                time.sleep(0.005)
                os.mkdir(lock)
                put(os.path.join(state, swap.JOURNAL), other)
                taken.append(True)

            _value, error = after(steps, act, lambda: w.a.adopt("work"))
            if not taken:
                self.assertGreaterEqual(steps, 15)
                break
            self.assertIsInstance(error, InterruptedError)
            self.assertEqual(load_obj(w.a.at(swap.JOURNAL)), other, f"after {steps}")
            self.nothing_lost(w, f"after {steps}")

    def test_a_clean_up_that_keeps_failing_ends_the_change(self):
        w = self.world()
        # a folder that cannot be written neither moves nor goes
        stuck = os.path.join(w.a.at("work"), "stuck")
        put(os.path.join(stuck, "file"), 1)
        os.chmod(stuck, 0o500)
        self.assertEqual(w.a.adopt("work"), "old")
        self.assertFalse(w.a.unfinished())
        self.assertEqual(w.a.ids(), ["default", "old"])
        self.assertEqual(w.holders("t-new"), ["default"])
        self.assertEqual(w.a.hold("default", 1), "default")
        self.assertIsNone(w.a.label("work"))
        for name in os.listdir(w.a.state):
            left = os.path.join(w.a.state, name, "stuck")
            if os.path.exists(left):
                self.assertFalse(os.path.exists(os.path.join(w.a.state, name, swap.CREDENTIAL)))
                os.chmod(left, 0o700)
        if os.path.exists(os.path.join(w.a.shared, "stuck")):
            os.chmod(os.path.join(w.a.shared, "stuck"), 0o700)

    def test_an_account_that_may_be_in_two_places_is_not_started(self):
        for steps in range(200):
            w = self.world()
            if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                break
            change = w.a.journal()
            if change is None or change.phase == swap.CLEAN or not w.a.placed(change):
                continue
            put(w.a.credential_file("other"), credential("other", "t-x"))
            # the config is broken: the change cannot be finished
            with open(w.a.shared_global, encoding="utf-8") as file:
                config = file.read()
            write(w.a.shared_global, "{")
            for name in ("work", "default"):
                with self.assertRaises(OSError) as caught:
                    w.a.hold(name, 1)
                self.assertIn("cannot read", str(caught.exception), name)
            self.assertEqual(w.a.hold("other", 1), "other")
            write(w.a.shared_global, config)
            self.assertEqual(w.a.hold("work", 1), "default")
            return
        self.fail("no run stopped with the login in two places")

    def test_a_lock_left_by_a_killed_run_is_no_account(self):
        w = self.world()
        os.mkdir(w.a.at("gone.lock"))
        self.assertEqual(w.a.ids(), ["default", "work"])
        # a folder that only has such a name holds something
        write(os.path.join(w.a.at("gone.lock"), "file"), "")
        self.assertEqual(w.a.ids(), ["default", "gone.lock", "work"])

    def test_a_copy_of_the_shared_login_is_not_started(self):
        nested = copies = 0
        for steps in range(200):
            w = self.with_twin()
            if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                break
            self.sign_in_as(w, "other", "other", "t-x")
            if len(w.holders("t-old")) < 2:
                continue
            # a shell inside a session of that account
            shell = accounts.Accounts(w.a.state, w.a.config("copy"), w.a.at("copy"))
            with self.assertRaises(OSError) as caught:
                shell.hold("copy", 1)
            self.assertIn("CLAUDE_CONFIG_DIR", str(caught.exception))
            self.assertEqual(shell.hold("other", 1), "other")
            nested += 1
            # the change cannot be undone, as the copy cannot be written
            folder = w.a.at("copy")
            os.chmod(folder, 0o500)
            try:
                w.a.hold("copy", 1)
                held = None
            except OSError as error:
                held = error
            os.chmod(folder, 0o700)
            copies += held is not None
            self.assertEqual(held is not None, len(w.holders("t-old")) > 1, str(held))
        self.assertTrue(nested > 0 and copies > 0, f"{nested} {copies}")

    def test_a_copy_renewed_after_a_kill_is_not_dropped(self):
        seen = 0
        for steps in range(200):
            w = self.world()
            if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                break
            if len(w.holders("t-old")) < 2:
                continue
            seen += 1
            renewed = credential("old", "t-renewed")
            renewed["claudeAiOauth"]["expiresAt"] = 2
            put(w.a.credential_file("old"), renewed)
            shared = credential("old", "t-old")
            shared["claudeAiOauth"]["expiresAt"] = 1
            put(w.a.credential_file("default"), shared)
            at = f"after {steps}"
            self.assertFalse(w.a.recover())
            self.assertEqual(w.holders("t-renewed"), ["old"], at)
            self.assertTrue(w.a.signed_in("old") and not w.a.unfinished())
            # the change is run again, as the user is told: the renewed copy is the one that still works
            self.assertEqual(w.a.adopt("work"), "old", at)
            self.assertEqual(w.holders("t-renewed"), ["old"], at)
            self.assertEqual(w.holders("t-new"), ["default"], at)
            self.assertEqual(w.a.ids(), ["default", "old"], at)
        self.assertGreater(seen, 0)


if __name__ == "__main__":
    unittest.main()
