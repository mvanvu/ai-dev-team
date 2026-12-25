"""The later of two logins, and what `tidy`, a dropped sign-in and `settle` may remove."""
import os
import subprocess
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_swap_world import (  # noqa: E402
    MARK, SwapCase, accounts, after, credential, killed_after, load_obj, mode, put, read_bytes, sign_in, swap,
    write)


def offered(w):
    return [name for name, _reason in w.a.extras()]


def start_rows(w):
    """The ids a fresh start on "work", nearly spent, offers."""
    spent = [{"kind": "five_hour", "pct": 95}]
    put(w.a.at(".quota/work.json"), {"at": 1, "email": "new@example.com", "uuid": "new", "windows": spent})
    offer = accounts.start_offer(w.a, "work", 10.0)
    return [row[0] for row in offer[1]] if offer else []


class TidyTest(SwapCase):
    def refused(self, call, text=None):
        with self.assertRaises(OSError) as caught:
            call()
        if text:
            self.assertIn(text, str(caught.exception))
        return caught.exception

    def test_tidy_offers_what_a_stopped_deletion_left(self):
        w = self.world()
        write(os.path.join(w.a.at("work"), "notes.txt"), "only here")
        w.fresh("account-3", "t-again", {"both": "m-fresh", "late": "m-late"})
        fresh = w.a.at("account-3")
        # the order of a folder's entries is random: with ten that cannot go, one comes before the mark
        stuck = [os.path.join(fresh, f"stuck{n}") for n in range(10)]
        for folder in stuck:
            put(os.path.join(folder, "file"), 1)
            os.chmod(folder, 0o500)
        try:
            w.a.settle("account-3", None)
            failed = False
        except OSError:
            failed = True
        for folder in stuck:
            if os.path.exists(folder):
                os.chmod(folder, 0o700)
        self.assertTrue(failed)
        self.assertIn("work", w.holders("t-again"))
        if os.path.exists(w.a.config("account-3")):
            os.remove(w.a.config("account-3"))
        self.assertEqual(offered(w), ["account-3"])

    def test_tidy_never_offers_the_only_copy(self):
        # the shared folder is signed out, its config still names the login
        w = self.world()
        os.remove(w.a.credential_file("default"))
        put(w.a.credential_file("copy"), credential("old", "t-copy"))
        put(w.a.config("copy"), {"oauthAccount": sign_in("old")})
        self.assertFalse(w.a.extras())
        # two folders of one login: the named one is signed out, the other holds the login
        put(w.a.credential_file("copy"), credential("new", "t-copy"))
        put(w.a.config("copy"), {"oauthAccount": sign_in("new")})
        os.remove(w.a.credential_file("work"))
        self.assertFalse(w.a.extras())
        put(w.a.credential_file("work"), credential("new", "t-new"))
        self.assertEqual(len(w.a.extras()), 1)

    def test_copies_a_killed_save_left_go_unless_their_writer_runs(self):
        ended = subprocess.Popen([sys.executable, "-c", ""])
        ended.wait()
        runs = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(runs.wait)
        self.addCleanup(runs.kill)
        for change in (False, True):
            w = self.world()
            # the shared config is kept elsewhere, so its copies are too
            real = os.path.join(w.roots[0], "dotfiles", "claude.json")
            os.makedirs(os.path.dirname(real))
            os.rename(w.a.shared_global, real)
            os.symlink(real, w.a.shared_global)
            self.sign_in_as(w, "spare", "spare", "t-spare")
            spare, key = w.a.config("spare"), {"primaryApiKey": "k"}

            def copy(of, pid):
                path = f"{os.path.realpath(of)}.team-{pid}"
                put(path, key)
                return path

            dead = str(ended.pid)
            left = [copy(real, dead), copy(spare, dead),
                    os.path.join(w.a.at("spare"), ".credentials.json.team")]
            put(left[2], credential("spare", "t-spare"))
            kept = [copy(spare, str(runs.pid)), copy(spare, "notes")]
            if change:
                w.a.adopt("work")
            else:
                w.a.sweep()
            self.assertFalse([path for path in left if os.path.exists(path)], change)
            self.assertTrue(all(os.path.exists(path) for path in kept), change)
            self.assertEqual(w.holders("t-spare"), ["spare"])

    def test_sign_ins_to_servers_are_no_login_and_are_kept(self):
        w = self.world()
        put(w.a.credential_file("work"), {"mcpOAuth": {"theirs": "m-theirs"}})
        self.assertTrue(not w.a.signed_in("work") and "work" not in w.a.offers("file"))
        self.assertEqual((w.a.default(), w.a.last()), ("default", "default"))
        # with nothing that names the account either, `tidy` does not offer the folder
        put(w.a.config("work"), {})
        os.remove(w.a.note_path("work"))
        self.assertTrue(not w.a.signed_in("work") and not w.a.extras())
        os.remove(w.a.credential_file("work"))
        os.remove(os.path.join(w.a.at("work"), MARK))
        self.assertEqual(len(w.a.extras()), 1)
        put(w.a.config("work"), {"primaryApiKey": "k"})
        self.assertFalse(w.a.extras())

    def test_the_later_of_two_logins_of_one_account_stays(self):
        # without both times nothing tells the later one: the shared login, which plain claude runs on, is kept
        for copy, shared, stays in ((2, 1, "t-copy"), (1, 2, "t-old"), (2, 2, "t-old"), (2, 0, "t-old"),
                                    (0, 2, "t-old"), (0, 0, "t-old")):
            with self.subTest(copy=copy, shared=shared):
                at = f"copy {copy}, shared {shared}"
                w = self.two_logins(copy, shared)
                self.assertEqual(w.a.adopt("work"), "copy", at)
                self.assertEqual(w.holders(stays), ["copy"], at)
                self.assertEqual(w.holders("t-new"), ["default"], at)
                self.assertEqual(w.a.ids(), ["default", "copy"], at)
                self.assertTrue(w.a.signed_in("copy"), at)
                self.assertEqual(w.a.label("copy"), "Old name", at)
                self.assertEqual(w.residue(), [], at)

    def test_a_kill_never_costs_the_later_login(self):
        for steps in range(200):
            w = self.two_logins(2, 1)
            done = killed_after(steps, lambda: w.a.adopt("work"))[1] is None
            at = f"after {steps}"
            self.assertEqual(w.holders("t-copy"), ["copy"], at)
            self.assertTrue(w.holders("t-new"), at)
            w.rerun()
            self.assertEqual(w.holders("t-copy"), ["copy"], at)
            self.assertEqual(w.holders("t-new"), ["default"], at)
            self.assertEqual(w.a.ids(), ["default", "copy"], at)
            self.assertEqual(w.residue(), [], at)
            if done:
                return
        self.fail("the change never ran through")

    def test_a_later_login_of_the_shared_account_is_offered_once(self):
        for copy, shared in ((2, 1), (1, 2), (2, 2), (2, 0), (0, 2), (0, 0)):
            with self.subTest(copy=copy, shared=shared):
                at = f"copy {copy}, shared {shared}"
                w = self.two_logins(copy, shared)
                later = (copy, shared) == (2, 1)
                row, offers = ("copy", ["copy", "work"]) if later else ("default", ["work"])
                self.assertEqual(start_rows(w), [row], at)
                self.assertEqual(w.a.offers("file"), offers, at)
                listed = "\n".join(w.a.show())
                self.assertEqual("ai-dev-team default" in listed, later, f"{at}: {listed}")
                self.assertEqual("ai-dev-team tidy" in listed, not later, f"{at}: {listed}")
        # left within the hour, the folder is not picked again, and the shared login takes its place
        w = self.two_logins(2, 1)
        now = 1e7
        for tried, picked in (({"copy": now}, "default"), ({}, "copy")):
            put(w.a.at(".auto.json"), {"enabled": True, "tried": tried})
            self.assertEqual(accounts.pick(w.a, "work", now, True), picked)
        # of two different API keys the change could keep only one
        w = self.two_logins(2, 1)

        def with_key(path, key):
            put(path, dict(load_obj(path), primaryApiKey=key))

        with_key(w.a.config("copy"), "k-copy")
        self.assertEqual(w.a.offers("file"), ["copy", "work"])
        with_key(w.a.shared_global, "k-shared")
        self.assertEqual(w.a.offers("file"), ["work"])
        self.assertEqual(start_rows(w), ["copy"])
        self.assertNotIn("ai-dev-team default", "\n".join(w.a.show()))

    def test_a_linked_folder_with_the_later_login_is_not_merged(self):
        w = self.two_logins(2, 1)
        elsewhere = os.path.join(w.roots[0], "elsewhere")
        os.rename(w.a.at("copy"), elsewhere)
        os.symlink(elsewhere, w.a.at("copy"))
        self.assertEqual(start_rows(w), ["copy"])
        self.assertEqual(w.a.offers("file"), ["work"])
        self.assertNotIn("ai-dev-team default", "\n".join(w.a.show()))
        self.refused(lambda: w.a.adopt("copy"), "is a link: nothing was moved")
        self.assertEqual(w.holders("t-copy"), ["copy"])
        self.assertEqual(w.holders("t-old"), ["default"])

    def test_a_kill_while_the_later_login_moves_to_the_shared_folder_loses_none(self):
        for steps in range(200):
            at = f"after {steps}"
            w = self.two_logins(2, 1)
            done = killed_after(steps, lambda: w.a.adopt("copy"))[1] is None
            self.assertTrue(w.holders("t-copy"), at)
            self.assertEqual(w.holders("t-new"), ["work"], at)
            w.a.recover()
            if "copy" in w.a.ids():
                self.assertEqual(w.a.offers("file"), ["copy", "work"], at)
                self.assertEqual(w.a.adopt("copy"), "", at)
            self.assertEqual(w.holders("t-copy"), ["default"], at)
            self.assertEqual(w.a.ids(), ["default", "work"], at)
            self.assertEqual(w.a.offers("file"), ["work"], at)
            self.assertEqual([w.a.default(), w.a.last()], ["default", "default"], at)
            self.assertEqual(w.a.label("default"), "Old name", at)
            self.assertEqual(w.servers("default"), {"both": "m-shared", "mine": "m-mine"}, at)
            self.assertEqual(w.residue(), [], at)
            if done:
                return
        self.fail("the change never ran through")

    def test_a_shared_login_renewed_after_the_menu_is_not_replaced_by_an_older_one(self):
        w = self.two_logins(2, 3)
        self.refused(lambda: w.a.adopt("copy"))
        self.assertEqual(w.holders("t-old"), ["default"])
        self.assertEqual(w.holders("t-copy"), ["copy"])
        self.assertEqual(w.residue(), [])
        for steps in range(200):
            at = f"renewed after {steps}"
            w = self.two_logins(2, 1)
            file = w.a.credential_file("default")
            in_time = []

            def act():
                data = load_obj(file)
                old = data["claudeAiOauth"]["accessToken"] == "t-old"
                in_time.append(old)
                if old:
                    data["claudeAiOauth"]["expiresAt"] = 3
                    put(file, data)

            _value, error = after(steps, act, lambda: w.a.adopt("copy"))
            if not in_time:
                break
            if in_time[0]:
                self.assertIsNotNone(error, at)
                self.assertEqual(w.holders("t-old"), ["default"], at)
                self.assertEqual(w.holders("t-copy"), ["copy"], at)
            else:
                self.assertEqual(w.holders("t-copy"), ["default"], at)
            self.assertEqual(w.residue(), [], at)
        # what `login` has just signed in replaces the shared login whatever the times say
        w = self.world()
        self.sign_in_as(w, "account-1", "old", "t-fresh")
        self.runs_out(w, "account-1", 1)
        self.runs_out(w, "default", 2)
        w.a.adopt("account-1")
        self.assertEqual(w.holders("t-fresh"), ["default"])
        self.assertEqual([w.a.default(), w.a.last()], ["work", "work"])

    def test_a_folder_whose_login_is_the_later_one_is_no_copy(self):
        w = self.two_logins(2, 1)
        self.assertEqual(offered(w), [])
        self.assertFalse(w.a.shared_twins())
        w.a.absorb_signed_in()
        self.assertEqual(w.holders("t-copy"), ["copy"])
        for copy, shared in ((1, 2), (2, 2), (2, 0), (0, 2), (0, 0)):
            with self.subTest(copy=copy, shared=shared):
                w = self.two_logins(copy, shared)
                self.assertEqual(offered(w), ["copy"])
                w.a.absorb_signed_in()
                self.assertEqual(w.a.ids(), ["default", "work"])
                self.assertEqual(w.holders("t-old"), ["default"])
        # two team folders of one account: the one `keeper` would drop holds the later login
        w = self.world()
        self.sign_in_as(w, "work-2", "new", "t-two")
        self.assertEqual(offered(w), ["work-2"])
        self.runs_out(w, "work", 1)
        self.runs_out(w, "work-2", 2)
        self.assertEqual(offered(w), [])

    def test_tidy_removes_only_what_still_is_a_copy(self):
        # the user is asked; meanwhile a change of the default account moves the shared login into the listed folder
        w = self.with_twin()
        self.assertEqual(offered(w), ["copy"])
        self.assertEqual(w.a.adopt("work"), "copy")
        before = read_bytes(w.a.credential_file("copy"))
        self.refused(lambda: w.a.remove_extra("copy"), "was not removed")
        self.assertEqual(read_bytes(w.a.credential_file("copy")), before)
        self.assertTrue(w.a.signed_in("copy"))
        for name in ("work", "default", "gone", "../x"):
            with self.subTest(name=name):
                w = self.with_twin()
                self.refused(lambda: w.a.remove_extra(name))
                self.assertEqual(w.a.ids(), ["default", "copy", "work"], name)
                self.assertEqual(w.holders("t-new"), ["work"], name)
        w = self.with_twin()
        self.assertEqual(w.a.remove_extra("copy"), 0)
        self.assertEqual(w.a.ids(), ["default", "work"])
        self.assertEqual(w.holders("t-old"), ["default"])
        self.assertTrue(w.a.label("copy") is None and not w.residue())
        # a folder that never held a login
        w = self.world()
        os.mkdir(w.a.at("account-9"))
        self.assertEqual(offered(w), ["account-9"])
        self.assertEqual(w.a.remove_extra("account-9"), 0)
        self.assertFalse(os.path.exists(w.a.at("account-9")))

    def test_tidy_waits_for_a_change_of_the_default_account(self):
        w = self.with_twin()
        with w.a.swap_lock():
            self.refused(lambda: w.a.remove_extra("copy"), "another change")
            self.assertEqual(w.holders("t-copy"), ["copy"])
        # a change that was stopped names the folder: it may hold the only copy
        seen = 0
        for steps in range(40):
            w = self.with_twin()
            killed_after(steps, lambda: w.a.adopt("work"))
            if w.a.journal() is None:
                continue
            seen += 1
            held = read_bytes(w.a.credential_file("copy"))
            self.refused(lambda: w.a.remove_extra("copy"), "not finished")
            self.assertEqual(read_bytes(w.a.credential_file("copy")), held, f"after {steps}")
        self.assertGreater(seen, 0)

    def test_a_login_made_while_tidy_removes_its_folder_is_kept(self):
        seen = 0
        for steps in range(200):
            w = self.with_twin()
            act, hit = self.by_hand(w, "copy", w.a.credential_file("copy"), "t-copy")
            _value, error = after(steps, act, lambda: w.a.remove_extra("copy"))
            if not hit:
                break
            seen += 1
            self.assertIsNotNone(error, f"after {steps}")
            self.assertEqual(w.holders("t-bob"), ["copy"], f"after {steps}")
            self.assertEqual(w.holders("t-old"), ["default"], f"after {steps}")
        self.assertGreater(seen, 0)
        # a stop between two steps: the shared login stays, and the next run takes the rest away
        for steps in range(200):
            w = self.with_twin()
            done = killed_after(steps, lambda: w.a.remove_extra("copy"))[1] is None
            self.assertEqual(w.holders("t-old"), ["default"], f"after {steps}")
            if done:
                return
            self.assertEqual(w.a.remove_extra("copy"), 0, f"after {steps}")
            self.assertEqual(w.a.ids(), ["default", "work"], f"after {steps}")
            self.assertEqual(w.residue(), [], f"after {steps}")
        self.fail("the removal never ran through")

    def signed_in_twice(self):
        """`login` signed in to the shared login's Claude account again: the new login is in "account-1"."""
        w = self.world()
        self.sign_in_as(w, "account-1", "old", "t-fresh")
        self.runs_out(w, "account-1", 2)
        self.runs_out(w, "default", 1)
        return w

    def keeps_dropped(self, w, place, at):
        """`remove_dropped` leaves the folder and what is in it, and says so."""
        def state():
            return read_bytes(w.a.credential_file("account-1")), load_obj(w.a.config("account-1"))

        before = state()
        self.refused(lambda: w.a.remove_dropped("account-1", place), "was not removed")
        self.assertEqual(state(), before, at)
        self.assertTrue(os.path.isdir(w.a.at("account-1")), at)

    def drops(self, w, place, at):
        self.assertEqual(w.a.remove_dropped("account-1", place), 0, at)
        self.assertEqual(w.a.ids(), ["default", "work"], at)
        self.assertEqual(w.residue(), [], at)

    def test_a_dropped_login_goes_only_while_the_shared_folder_holds_its_account(self):
        w = self.signed_in_twice()
        self.drops(w, "file", "the shared login is there")
        self.assertEqual(w.holders("t-old"), ["default"])

        w = self.signed_in_twice()
        self.assertEqual(w.a.adopt("work"), "account-1")
        self.keeps_dropped(w, "file", "another account is the default now")

        w = self.signed_in_twice()
        self.sign_in_as(w, "default", "tom", "t-tom")
        self.keeps_dropped(w, "file", "plain claude was signed in as another")

        # the config still names the login that is gone; a keychain is where the launcher saw it
        w = self.signed_in_twice()
        os.remove(w.a.credential_file("default"))
        self.keeps_dropped(w, "file", "the shared folder is signed out")
        self.drops(w, "keychain", "the shared login is in a keychain")
        w = self.signed_in_twice()
        self.sign_in_as(w, "account-1", "tom", "t-tom")
        self.keeps_dropped(w, "keychain", "a keychain holds another account")

        # nothing tells the organization: it may be another one with the same e-mail
        w = self.signed_in_twice()
        data = credential("old", "t-old")
        del data["claudeAiOauth"]["organizationUuid"]
        put(w.a.credential_file("default"), data)
        account = sign_in("old")
        del account["organizationUuid"]
        put(w.a.shared_global, {"oauthAccount": account})
        self.keeps_dropped(w, "file", "an unknown organization")

        w = self.signed_in_twice()
        os.remove(w.a.credential_file("default"))
        w.sign_in_with_key("k-shared")
        self.keeps_dropped(w, "key", "an API key of another account")
        self.sign_in_as(w, "account-1", "third", "t-third")
        self.drops(w, "key", "an API key of the same account")
        self.assertEqual(w.key_holders("k-shared"), ["default"])

    def test_a_sign_in_that_left_no_login_leaves_no_folder(self):
        def empty():
            w = self.world()
            os.mkdir(w.a.at("account-1"))
            put(w.a.config("account-1"), {"theme": "dark"})
            return w

        self.drops(empty(), "file", "no credential file")
        w = empty()
        put(w.a.credential_file("account-1"), {"mcpOAuth": {"a": "b"}})
        self.drops(w, "file", "only a sign-in to a server")

        w = empty()
        put(w.a.config("account-1"), {"oauthAccount": sign_in("tom")})
        self.keeps_dropped(w, "file", "a login in a keychain")
        w = empty()
        put(w.a.config("account-1"), {"primaryApiKey": "k-only"})
        self.keeps_dropped(w, "file", "an API key")
        w = empty()
        write(w.a.credential_file("account-1"), '{"claudeAi')
        self.keeps_dropped(w, "file", "a file that cannot be read")
        w = empty()
        elsewhere = os.path.join(w.roots[0], "elsewhere")
        put(elsewhere, credential("tom", "t-tom"))
        os.symlink(elsewhere, w.a.credential_file("account-1"))
        self.keeps_dropped(w, "file", "a linked file")
        self.assertTrue(os.path.islink(w.a.credential_file("account-1")))

        w = self.world()
        for name in ("account-1", "default", "../x", "work"):
            self.refused(lambda: w.a.remove_dropped(name, "file"))
        self.assertEqual((w.holders("t-old"), w.holders("t-new")), (["default"], ["work"]))

    def test_a_login_made_while_a_dropped_one_goes_is_kept(self):
        seen = 0
        for steps in range(200):
            w = self.signed_in_twice()
            file = w.a.credential_file("account-1")
            act, hit = self.by_hand(w, "account-1", file, "t-fresh")
            _value, error = after(steps, act, lambda: w.a.remove_dropped("account-1", "file"))
            if not hit:
                break
            seen += 1
            self.assertIsNotNone(error, f"after {steps}")
            self.assertEqual(w.holders("t-bob"), ["account-1"], f"after {steps}")
            self.assertEqual(w.holders("t-old"), ["default"], f"after {steps}")
        self.assertGreater(seen, 0)
        for steps in range(200):
            w = self.signed_in_twice()
            done = killed_after(steps, lambda: w.a.remove_dropped("account-1", "file"))[1] is None
            self.assertEqual(w.holders("t-old"), ["default"], f"after {steps}")
            if done:
                return
            self.drops(w, "file", "again")
        self.fail("the removal never ran through")

    def test_a_dropped_login_waits_for_a_change_of_the_default_account(self):
        w = self.signed_in_twice()
        with w.a.swap_lock():
            self.keeps_dropped(w, "file", "a change runs")
        # a change stopped at any step, then the "no": the account keeps a login, and the change can still be finished
        opened = 0
        for steps in range(200):
            at = f"after {steps}"
            w = self.signed_in_twice()

            def old():
                return w.holders("t-old") + w.holders("t-fresh")

            def drop():
                try:
                    w.a.remove_dropped("account-1", "file")
                except OSError:
                    pass

            done = killed_after(steps, lambda: w.a.adopt("work"))[1] is None
            if w.a.journal() is not None:
                opened += 1
                self.keeps_dropped(w, "file", at)
            else:
                drop()
            self.assertTrue(old() and w.holders("t-new"), at)
            w.rerun()
            drop()
            self.assertTrue(old(), at)
            self.assertEqual(w.holders("t-new"), ["default"], at)
            if done:
                break
        self.assertGreater(opened, 0)

    def test_a_login_made_while_tidy_removes_a_never_signed_in_folder_is_kept(self):
        seen = 0
        for steps in range(200):
            w = self.world()
            os.mkdir(w.a.at("account-9"))
            act, hit = self.by_hand(w, "account-9", w.a.credential_file("account-9"), "")
            got, error = after(steps, act, lambda: w.a.remove_extra("account-9"))
            if not hit:
                self.assertEqual((got, error), (0, None), f"after {steps}")
                break
            seen += 1
            self.assertIsNotNone(error, f"after {steps}")
            self.assertEqual(w.holders("t-bob"), ["account-9"], f"after {steps}")
        self.assertGreater(seen, 0)
        # an API key, which only the config holds
        w = self.world()
        os.mkdir(w.a.at("account-9"))
        config = w.a.config("account-9")
        _value, error = after(0, lambda: put(config, {"primaryApiKey": "k-9"}),
                              lambda: w.a.remove_extra("account-9"))
        self.assertIsNotNone(error)
        self.assertEqual(w.key_holders("k-9"), ["account-9"])

    def test_removing_a_linked_folder_leaves_what_it_points_to(self):
        ways = (lambda a: a.remove("linked"), lambda a: a.remove_extra("linked"),
                lambda a: a.remove_dropped("linked", "file"))
        for number, remove in enumerate(ways):
            with self.subTest(way=number):
                w = self.world()
                target = os.path.join(w.roots[0], "target")
                put(os.path.join(target, "kept"), {})
                os.symlink(target, w.a.at("linked"))
                self.assertEqual(remove(w.a), 0)
                self.assertFalse(os.path.lexists(w.a.at("linked")))
                self.assertTrue(os.path.exists(os.path.join(target, "kept")))

    def test_each_sign_in_gets_a_folder_of_its_own(self):
        w = self.world()
        # a journal may name an id whose folder is not made yet
        put(w.a.at(swap.JOURNAL), {"picked": "work", "parked": "account-2", "phase": "park", "fresh": True})
        write(w.a.at("account-3"), "a file")
        ids = []
        threads = [threading.Thread(target=lambda: ids.append(w.a.make_id())) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(ids), [f"account-{n}" for n in (1, 10, 4, 5, 6, 7, 8, 9)])
        self.assertEqual(mode(w.a.at("account-1")), 0o700)

    def test_a_login_in_no_file_keeps_its_folder(self):
        for user, named, own in (("tom", "work", "New name"), ("new", None, "New name"), ("tom", None, None)):
            with self.subTest(user=user, named=named):
                w = self.world()
                if named:
                    os.remove(w.a.credential_file("work"))
                # what a keychain holds is only named by the config
                self.sign_in_as(w, "account-3", user, "")
                os.remove(w.a.credential_file("account-3"))

                def state():
                    ids = w.a.ids()
                    configs = [load_obj(w.a.config(name)) for name in ids]
                    return ids, configs, w.a.labels(), w.a.note("work")

                before = state()
                if own is None:
                    self.assertEqual(w.a.settle("account-3", named), "account-3")
                else:
                    self.refused(lambda: w.a.settle("account-3", named), f'--account "{own}", then /login')
                self.assertEqual(state(), before)

    def test_an_open_change_moves_no_login_but_a_new_account_gets_its_id(self):
        w = self.world()
        for steps in range(200):
            killed_after(steps, lambda: w.a.adopt("work"))
            if len(w.holders("t-new")) > 1:
                break
        with open(w.a.shared_global, encoding="utf-8") as file:
            config = file.read()
        write(w.a.shared_global, "{")
        self.sign_in_as(w, "spare", "spare", "t-spare")
        self.sign_in_as(w, "account-3", "spare", "t-fresh")
        self.refused(lambda: w.a.settle("account-3", None), "not finished")
        self.assertEqual(w.holders("t-fresh"), ["account-3"])
        self.sign_in_as(w, "account-4", "tom", "t-tom")
        self.assertEqual(w.a.settle("account-4", None), "tom")
        write(w.a.shared_global, config)
        w.rerun()
        self.assertEqual(w.holders("t-new"), ["default"])

    def test_an_empty_folder_made_while_a_login_is_settled_is_kept(self):
        w = self.world()
        self.sign_in_as(w, "account-5", "ann", "t-ann")
        ann = w.a.at("ann")
        _value, error = after(0, lambda: os.mkdir(ann), lambda: w.a.settle("account-5", None))
        self.assertIsNotNone(error)
        self.assertEqual(w.holders("t-ann"), ["account-5"])
        self.assertTrue(os.path.isdir(ann))


if __name__ == "__main__":
    unittest.main()
