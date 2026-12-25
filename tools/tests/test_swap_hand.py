"""A login someone makes by hand while a change runs, or signs in again, is never lost."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_swap_world import (  # noqa: E402
    CREDENTIAL, SwapCase, after, credential, killed_after, load_obj, mode, put, read_bytes, read_text, sign_in,
    write)


class HandTest(SwapCase):
    def test_a_login_made_meanwhile_is_not_overwritten(self):
        before_move = after_move = 0
        for steps in range(40):
            w = self.world()
            if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                break
            # before its copy is made the old login is the user's to replace
            if "old" not in w.holders("t-old"):
                continue
            x_moved = "work" not in w.holders("t-new")
            at = f"after {steps}"
            put(w.a.credential_file("default"), credential("third", "t-third"))
            put(w.a.shared_global, dict(w.global_config(), oauthAccount=sign_in("third")))
            self.assertTrue(not w.a.recover() or x_moved, at)
            self.assertEqual(w.holders("t-third"), ["default"], at)
            self.assertEqual(w.holders("t-old"), ["old"], at)
            self.assertFalse(w.a.unfinished())
            self.assertEqual(w.residue(), [], at)
            if x_moved:
                after_move += 1
            else:
                before_move += 1
                self.assertEqual(w.holders("t-new"), ["work"], at)
                self.assertEqual(w.global_config()["oauthAccount"], sign_in("third"))
                # picked again: three logins, three places
                w.a.adopt("work")
                self.assertEqual(w.holders("t-new"), ["default"])
                self.assertEqual(w.holders("t-third"), ["third"])
                self.assertEqual(w.holders("t-old"), ["old"])
        self.assertTrue(before_move > 0 and after_move > 0, f"{before_move} {after_move}")

    def test_a_login_made_during_the_change_is_told(self):
        told = 0
        for steps in range(200):
            w = self.world()
            signed = []

            def act():
                put(w.a.credential_file("default"), credential("third", "t-third"))
                signed.append(True)

            _value, error = after(steps, act, lambda: w.a.adopt("work"))
            if not signed:
                self.assertGreaterEqual(steps, 10)
                break
            at = f"after {steps}"
            self.assertEqual(len(w.holders("t-third")), 1, at)
            self.assertFalse(w.a.unfinished(), at)
            if error is not None:
                told += 1
                self.assertIn("Run the command again", str(error))
                self.assertEqual(w.holders("t-new"), ["work"], at)
                self.assertEqual(w.holders("t-old"), ["old"], at)
            else:
                self.assertNotEqual(w.holders("t-new"), ["work"], at)
            self.assertEqual(w.residue(), [], at)
        self.assertGreater(told, 0)

    def test_a_login_made_during_a_renewal_or_into_an_empty_folder_is_kept(self):
        for renew in (True, False):
            for steps in range(200):
                w = self.world()
                if renew:
                    put(w.a.credential_file("work"), credential("old", "t-again"))
                    put(w.a.config("work"), {"oauthAccount": sign_in("old")})
                else:
                    os.remove(w.a.credential_file("default"))
                signed = []

                def act():
                    put(w.a.credential_file("default"), credential("third", "t-third"))
                    signed.append(True)

                after(steps, act, lambda: w.a.adopt("work"))
                if not signed:
                    self.assertGreaterEqual(steps, 10)
                    break
                self.assertEqual(w.holders("t-third"), ["default"], f"after {steps} {renew}")

    def test_the_picked_login_signed_in_by_hand_after_a_kill_keeps_the_former_one(self):
        for steps in range(200):
            w = self.world()
            if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                break
            if "old" not in w.holders("t-old"):
                continue
            put(w.a.credential_file("default"), credential("new", "t-hand"))
            w.a.recover()
            self.assertEqual(w.holders("t-old"), ["old"], f"after {steps}")
            self.assertTrue(w.holders("t-new") or w.holders("t-hand"))

    def test_an_api_key_signed_in_during_the_change_is_kept(self):
        for steps in range(200):
            w = self.world()
            signed = []

            def act():
                put(w.a.shared_global, dict(load_obj(w.a.shared_global), primaryApiKey="k-third"))
                signed.append(True)

            after(steps, act, lambda: w.a.adopt("work"))
            if not signed:
                self.assertGreaterEqual(steps, 15)
                break
            self.assertTrue(w.key_holders("k-third"), f"after {steps}")
            self.nothing_lost(w, f"after {steps}")
            self.assertFalse(w.a.unfinished(), f"after {steps}")

    def test_a_server_sign_in_saved_during_the_change_is_kept(self):
        for steps in range(200):
            w = self.world()
            signed = []

            def act():
                data = load_obj(w.a.credential_file("default"))
                data["mcpOAuth"]["late"] = "m-late"
                put(w.a.credential_file("default"), data)
                signed.append(True)

            _value, error = after(steps, act, lambda: w.a.adopt("work"))
            if not signed:
                self.assertGreaterEqual(steps, 15)
                break
            self.assertIsNone(error)
            self.assertEqual(w.servers("default")["late"], "m-late", f"after {steps}")

    def signed_in_again(self):
        """"work" holds a login of its own, "account-3" a new one of the same Claude account."""
        w = self.world()
        write(os.path.join(w.a.at("work"), "notes.txt"), "only here")
        w.fresh("account-3", "t-again", {"both": "m-fresh", "late": "m-late"})
        return w

    def test_a_new_sign_in_keeps_what_its_folder_held(self):
        for signed_out in (False, True):
            for steps in range(200):
                w = self.signed_in_again()
                if signed_out:
                    os.remove(w.a.credential_file("work"))
                    os.remove(w.a.names_path())

                def own(at):
                    self.assertEqual(read_text(os.path.join(w.a.at("work"), "notes.txt")), "only here", at)
                    self.assertTrue(os.path.isdir(os.path.join(w.a.shared, "projects")), at)
                    config = load_obj(w.a.config("work"))
                    self.assertEqual(config["theme"], "light", at)
                    self.assertEqual(config["customApiKeyResponses"], {"approved": ["a"]})
                    if not signed_out:
                        self.assertEqual(w.servers("work")["both"], "m-work", at)
                        self.assertEqual(w.servers("work")["theirs"], "m-theirs", at)

                def whole(token, at):
                    own(at)
                    self.assertEqual(w.holders(token), ["work"], at)
                    self.assertEqual(w.servers("work")["late"], "m-late", at)
                    self.assertEqual(load_obj(w.a.config("work"))["oauthAccount"]["displayName"], token, at)
                    if not signed_out:
                        self.assertEqual(w.a.name("work"), "New name", at)
                    self.assertEqual(w.a.ids(), ["default", "work"], at)
                    self.assertEqual(w.residue(), [], at)

                at = f"killed after {steps} steps, {signed_out}"
                got, error = killed_after(steps, lambda: w.a.settle("account-3", None))
                if error is None:
                    self.assertTrue(got == "work" and steps >= 4, f"{got} {steps}")
                    whole("t-again", "never killed")
                    self.assertEqual(mode(w.a.credential_file("work")), 0o600)
                    break
                own(at)
                self.assertTrue(w.holders("t-again"), at)
                # the user signs in once more, then tidies what the stopped run left
                w.fresh("account-4", "t-last", {"late": "m-late"})
                self.assertEqual(w.a.settle("account-4", None), "work", at)
                for name, _reason in w.a.extras():
                    self.assertEqual(name, "account-3", at)
                    w.a.remove(name)
                whole("t-last", at)

    def signed_out_work(self):
        w = self.world()
        put(w.a.credential_file("work"), {"mcpOAuth": {"theirs": "m-theirs"}})
        put(w.a.at(".auto.json"), {"enabled": True, "tried": {"work": 7.0}, "switches": []})
        return w

    def test_a_login_of_no_folder_goes_into_the_named_signed_out_account(self):
        def own(w, at):
            self.assertEqual(w.a.name("work"), "New name", at)
            self.assertEqual(read_text(w.a.at(".default")), "work\n", at)
            self.assertEqual(w.servers("work")["theirs"], "m-theirs", at)
            self.assertEqual(load_obj(w.a.config("work"))["theme"], "light", at)

        def whole(w):
            self.assertEqual(w.a.default(), "work")
            self.assertEqual(w.a.email("work"), "tom@example.com")
            self.assertEqual(w.a.recorded("work")["accountUuid"], "tom")
            self.assertFalse(os.path.exists(w.a.note_path("work")))
            self.assertEqual(load_obj(w.a.at(".auto.json"))["tried"], {})

        for steps in range(200):
            w = self.signed_out_work()
            self.sign_in_as(w, "account-3", "tom", "t-tom")
            at = f"killed after {steps} steps"
            got, error = killed_after(steps, lambda: w.a.settle("account-3", "work"))
            own(w, at)
            holders = w.holders("t-tom")
            self.assertTrue(holders, at)
            if "work" in holders:
                whole(w)
            if error is None:
                self.assertTrue(got == "work" and steps >= 4, f"{got} {steps}")
                self.assertEqual(w.a.ids(), ["default", "work"])
                self.assertEqual(w.residue(), [])
                break
            self.sign_in_as(w, "account-4", "tom", "t-last")
            self.assertEqual(w.a.settle("account-4", "work"), "work")
            for name, _reason in w.a.extras():
                self.assertEqual(name, "account-3", at)
                w.a.remove(name)
            own(w, at)
            whole(w)
            self.assertEqual(w.holders("t-last"), ["work"], at)
            self.assertEqual(w.a.ids(), ["default", "work"], at)
            self.assertEqual(w.residue(), [], at)

        # the account of the shared login or of another folder leaves the named one alone, and so does a named one
        # that holds a login
        def state(w):
            return [read_bytes(w.a.credential_file("work")), read_bytes(w.a.config("work"))]

        for user, settled in (("old", "default"), ("cid", "cee"), ("tom", "tom")):
            with self.subTest(user=user):
                w = self.signed_out_work()
                self.sign_in_as(w, "cee", "cid", "t-cid")
                if user == "tom":
                    put(w.a.credential_file("work"), credential("new", "t-new"))
                self.sign_in_as(w, "account-3", user, "t-again")
                before = state(w)
                self.assertEqual(w.a.settle("account-3", "work"), settled)
                self.assertEqual(state(w), before, user)
                self.assertEqual(w.a.name("work"), "New name")
        for wrong in ("", "gone", "../work", "default", "account-3"):
            with self.subTest(wrong=wrong):
                w = self.signed_out_work()
                self.sign_in_as(w, "account-3", "tom", "t-tom")
                with self.assertRaises(OSError) as caught:
                    w.a.settle("account-3", wrong)
                self.assertIn("no account", str(caught.exception))
                self.assertEqual(w.holders("t-tom"), ["account-3"])
        # without the argument the login gets a folder of its own
        w = self.signed_out_work()
        self.sign_in_as(w, "account-3", "tom", "t-tom")
        self.assertEqual(w.a.settle("account-3", None), "tom")
        self.assertEqual(w.holders("t-tom"), ["tom"])

    def test_a_new_sign_in_writes_through_no_link(self):
        w = self.signed_in_again()
        real = os.path.join(w.roots[0], "elsewhere.json")
        os.rename(w.a.credential_file("work"), real)
        os.symlink(real, w.a.credential_file("work"))
        before = read_bytes(real)
        with self.assertRaises(OSError) as caught:
            w.a.settle("account-3", None)
        self.assertIn("is a link", str(caught.exception))
        self.assertEqual(read_bytes(real), before)
        self.assertEqual(w.holders("t-again"), ["account-3"])
        # the lock beside a folder is no account
        os.mkdir(w.a.at("work.lock"))
        self.assertEqual(w.a.ids(), ["default", "account-3", "work"])

    def direct(self):
        w = self.world()
        # the former login signed out; the new one is the login of the folder "work"
        put(w.a.credential_file("default"),
            {"mcpOAuth": {"both": "m-shared"}, "claudeAiOauth": credential("new", "t-direct")["claudeAiOauth"]})
        put(w.a.shared_global, {"oauthAccount": sign_in("new")})
        return w

    def test_a_direct_sign_in_takes_the_name_of_its_folder(self):
        w = self.direct()
        w.a.absorb_signed_in()
        self.assertEqual(w.a.ids(), ["default"])
        self.assertEqual(w.a.name("default"), "New name")
        self.assertEqual(w.servers("default"), {"both": "m-shared", "theirs": "m-theirs"})
        self.assertEqual(w.holders("t-direct"), ["default"])
        self.assertEqual(w.residue(), [])
        # a folder without a name takes none away
        w = self.direct()
        put(w.a.at(".names.json"), {"default": "Mine"})
        w.a.absorb_signed_in()
        self.assertEqual(w.a.name("default"), "Mine")

    def test_a_signed_out_account_is_not_signed_in(self):
        w = self.world()
        self.assertTrue(w.a.signed_in("work") and w.a.default() == "work")
        # as `claude auth logout` leaves the folder
        os.remove(w.a.credential_file("work"))
        put(w.a.config("work"), {"theme": "light"})
        self.assertFalse(w.a.signed_in("work"))
        self.assertEqual(w.a.default(), "default")
        self.assertEqual(w.a.last(), "default")
        self.assertFalse(w.a.offers("file"))
        put(w.a.config("work"), {"primaryApiKey": "k"})
        self.assertTrue(w.a.signed_in("work"))

    def test_an_account_that_takes_the_same_id_meanwhile_is_kept(self):
        took = 0
        for steps in range(200):
            w = self.world()
            self.sign_in_as(w, "account-3", "other", "t-other")
            source, target = w.a.at("account-3"), w.a.at("old")
            hit = []

            def act():
                try:
                    os.rename(source, target)
                    hit.append(True)
                except OSError:
                    hit.append(False)

            got, error = after(steps, act, lambda: w.a.adopt("work"))
            if not hit:
                self.assertTrue(steps >= 10 and took > 0, f"{steps} {took}")
                break
            renamed = hit[0]
            at = f"after {steps} steps, renamed {renamed}: {got} {error}"
            place = "old" if renamed else "account-3"
            self.assertEqual(w.holders("t-other"), [place], at)
            self.assertEqual(w.a.recorded(place)["accountUuid"], "other", at)
            self.assertEqual(w.residue(), [], at)
            if renamed:
                took += 1
                self.assertIsNotNone(error, at)
                self.assertEqual(w.holders("t-old"), ["default"], at)
                self.assertEqual(w.holders("t-new"), ["work"], at)
                self.assertEqual(w.a.adopt("work"), "old-2", at)
            self.assertEqual(w.holders("t-new"), ["default"], at)
            self.assertEqual(len(w.holders("t-old")), 1, at)
            self.assertEqual(w.holders("t-other"), [place], at)

    def test_an_empty_folder_made_under_the_id_of_the_former_login_is_kept(self):
        took = 0
        for steps in range(200):
            w = self.world()
            made = []
            folder = w.a.at("old")

            def act():
                try:
                    os.mkdir(folder)
                    made.append(True)
                except OSError:
                    made.append(False)

            _value, error = after(steps, act, lambda: w.a.adopt("work"))
            if not made:
                break
            if not made[0]:
                continue
            took += 1
            self.assertIsNotNone(error, f"after {steps}")
            self.assertEqual(os.listdir(folder), [])
            self.assertEqual(w.holders("t-old"), ["default"], f"after {steps}")
        self.assertGreater(took, 0)

    def test_a_folder_made_after_a_kill_is_not_taken_for_ours(self):
        took = 0
        for steps in range(200):
            w = self.world()
            if killed_after(steps, lambda: w.a.adopt("work"))[1] is None:
                self.assertGreater(took, 0)
                break
            # it repeats the shared login, so only its maker tells it from the copy
            self.sign_in_as(w, "account-3", "old", "t-twin")
            write(os.path.join(w.a.at("account-3"), "notes.txt"), "theirs")
            try:
                os.rename(w.a.at("account-3"), w.a.at("old"))
            except OSError:
                continue
            # without a journal nothing is taken for a copy
            took += bool(w.a.unfinished())
            try:
                w.a.recover()
            except OSError:
                pass
            self.assertEqual(w.holders("t-twin"), ["old"], f"killed after {steps} steps")
            self.assertTrue(os.path.exists(os.path.join(w.a.at("old"), "notes.txt")), f"after {steps}")

    def test_a_login_made_by_hand_while_another_is_settled_is_kept(self):
        for named in (True, False):
            refused, user = 0, "tom" if named else "new"
            for steps in range(200):
                w = self.world()
                file = w.a.credential_file("work")
                if named:
                    os.remove(file)
                else:
                    put(file, credential("new", "t-new"))
                self.sign_in_as(w, "account-3", user, "t-fresh")
                former = w.a.recorded("work")
                signed = []

                def act():
                    # of the same size and, as within one clock tick, of the same time
                    try:
                        found = os.stat(file)
                    except OSError:
                        found = None
                    put(file, credential("bob", "t-bob"))
                    if found:
                        os.utime(file, ns=(found.st_atime_ns, found.st_mtime_ns))
                    signed.append(True)

                into = "work" if named else None
                got, error = after(steps, act, lambda: w.a.settle("account-3", into))
                if not signed:
                    self.assertEqual((got, error), ("work", None))
                    self.assertTrue(steps >= 5 and refused >= 2, f"{steps} {refused}")
                    break
                at = f"after {steps} steps, named {named}: {got} {error}"
                self.assertEqual(w.holders("t-bob"), ["work"], at)
                self.assertEqual(w.residue(), [], at)
                if error is not None:
                    self.assertIn("stays in", str(error), at)
                    self.assertEqual(w.holders("t-fresh"), ["account-3"], at)
                    if "signed in meanwhile" in str(error):
                        refused += 1
                        self.assertEqual(w.a.recorded("work"), former, at)

    def test_a_login_made_by_hand_in_the_fresh_folder_is_kept(self):
        for user, named, expected in (("new", None, "work"), ("tom", "work", "work"), ("tom", None, "tom")):
            for steps in range(200):
                w = self.world()
                if named:
                    os.remove(w.a.credential_file("work"))
                self.sign_in_as(w, "account-3", user, "t-fresh")
                act, hit = self.by_hand(w, "account-3", None, "")
                got, error = after(steps, act, lambda: w.a.settle("account-3", named))
                if not hit:
                    self.assertEqual((got, error), (expected, None))
                    break
                self.assertEqual(len(w.holders("t-bob")), 1, f"after {steps}: {got} {error}")

    def test_a_login_made_by_hand_in_a_folder_of_the_change_is_kept(self):
        for name, twin in (("work", True), ("copy", True), ("old", False)):
            def make():
                return self.with_twin() if twin else self.world()

            def check(w, moved, at):
                # a folder whose deletion had begun is set aside whole
                kept = any(
                    entry.startswith(".left-")
                    and "t-bob" in read_text(os.path.join(w.a.state, entry, CREDENTIAL))
                    for entry in os.listdir(w.a.state))
                self.assertTrue(kept or w.holders("t-bob"), at)
                # moved: the folder signed in by hand held the only copy by then
                self.assertTrue(moved or w.holders("t-old"), at)
                self.assertTrue(name == "work" or w.holders("t-new"), at)

            for steps in range(200):
                w = make()
                act, hit = self.by_hand(w, name, w.a.credential_file("default"), "t-new")
                got, error = after(steps, act, lambda: w.a.adopt("work"))
                if not hit:
                    break
                check(w, hit[0], f"{name} after {steps} steps: {got} {error}")
            for first in range(0, 200, 2):
                over = False
                for second in range(200):
                    w = make()
                    if killed_after(first, lambda: w.a.adopt("work"))[1] is None:
                        over = True
                        break
                    act, hit = self.by_hand(w, name, w.a.credential_file("default"), "t-new")
                    got, error = after(second, act, w.a.recover)
                    if not hit:
                        break
                    check(w, hit[0], f"{name}, killed after {first}, {second} more: {got} {error}")
                if over:
                    break
            self.assertTrue(over, name)

    def test_a_shared_login_made_while_a_stopped_change_is_finished_is_kept(self):
        for first in range(200):
            for second in range(200):
                w = self.world()
                if killed_after(first, lambda: w.a.adopt("work"))[1] is None:
                    return
                act, hit = self.by_hand(w, "default", w.a.credential_file("default"), "t-new")
                got, error = after(second, act, w.a.recover)
                if not hit:
                    break
                at = f"killed after {first}, {second} more: {got} {error}"
                self.assertEqual(w.holders("t-bob"), ["default"], at)
                self.assertTrue(hit[0] or w.holders("t-new"), at)
        self.fail("the change never ran through")

    def test_an_api_key_made_by_hand_in_the_folder_of_the_former_login_is_kept(self):
        for shared_key in (False, True):
            for steps in range(200):
                w = self.with_twin()
                if shared_key:
                    put(w.a.shared_global, dict(load_obj(w.a.shared_global), primaryApiKey="k-shared"))
                config = w.a.config("copy")
                hit = []

                def act():
                    put(config, dict(load_obj(config), primaryApiKey="k-hand"))
                    hit.append(True)

                got, error = after(steps, act, lambda: w.a.adopt("work"))
                if not hit:
                    break
                at = f"{shared_key} after {steps}: {got} {error}"
                self.assertEqual(w.key_holders("k-hand"), ["copy"], at)
                self.assertTrue(w.holders("t-old"), at)

    def test_a_shared_login_replaced_during_a_clean_up_deletes_no_other(self):
        for steps in range(200):
            w = self.world()
            self.sign_in_as(w, "default", "new", "t-direct")
            act, hit = self.by_hand(w, "default", w.a.credential_file("work"), "t-new")
            got, error = after(steps, act, w.a.absorb_signed_in)
            if not hit:
                self.assertGreaterEqual(steps, 2)
                break
            at = f"after {steps}: {got} {error}"
            self.assertEqual(w.holders("t-bob"), ["default"], at)
            self.assertEqual(w.holders("t-new") == ["work"], hit[0], at)


if __name__ == "__main__":
    unittest.main()
