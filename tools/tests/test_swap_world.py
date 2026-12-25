"""A temporary world for the tests of the move of a login: no file outside temporary folders is touched."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from team_tool import accounts  # noqa: E402
from team_tool.accounts import live, swap  # noqa: E402
from team_tool.accounts.rt import load_obj  # noqa: E402

CREDENTIAL = swap.CREDENTIAL
MARK = accounts.MARK

_go_on = swap.go_on
_steps = None


def _tick():
    global _steps
    if _steps is None:
        return
    left, act = _steps
    _steps = None
    if left:
        _steps = (left - 1, act)
    elif act is not None:
        act()
    else:
        _steps = (0, None)
        raise InterruptedError("killed")


def _ticking(lock):
    _tick()
    _go_on(lock)


def after(steps, act, run):
    """After this many steps `act` happens; with none the run stops where it is, which stands for a kill."""
    global _steps
    _steps = (steps, act)
    try:
        with mock.patch.object(swap, "go_on", _ticking):
            try:
                return run(), None
            except OSError as error:
                return None, error
    finally:
        _steps = None


def killed_after(steps, run):
    return after(steps, None, run)


def read_bytes(path):
    try:
        with open(path, "rb") as file:
            return file.read()
    except OSError:
        return None


def read_text(path):
    data = read_bytes(path)
    return "" if data is None else data.decode("utf-8")


def write(path, content):
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.write(content)


def put(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write(path, json.dumps(value, separators=(",", ":")))


def mode(path):
    return os.stat(path).st_mode & 0o777


def credential(user, token):
    return {"claudeAiOauth": {"accessToken": token, "refreshToken": f"r-{token}",
                              "accountUuid": user, "organizationUuid": f"org-{user}"}}


def sign_in(user):
    return {"accountUuid": user, "organizationUuid": f"org-{user}", "emailAddress": f"{user}@example.com"}


class World:
    """`old` in the shared folder, `new` in the account folder "work"."""

    def __init__(self, state_base):
        home = tempfile.mkdtemp(prefix="adt-swap-")
        state_root = tempfile.mkdtemp(prefix="adt-swap-s-", dir=state_base)
        self.roots = [home, state_root]
        state = os.path.join(state_root, "accounts")
        shared = os.path.join(home, ".claude")
        os.makedirs(os.path.join(shared, "projects"))
        put(os.path.join(shared, CREDENTIAL),
            dict(credential("old", "t-old"), mcpOAuth={"both": "m-shared", "mine": "m-mine"}))
        put(os.path.join(home, ".claude.json"),
            {"theme": "dark", "oauthAccount": sign_in("old"), "projects": {"/x": {"n": 1}}})
        work = os.path.join(state, "work")
        put(os.path.join(work, CREDENTIAL),
            dict(credential("new", "t-new"), mcpOAuth={"both": "m-work", "theirs": "m-theirs"}))
        put(os.path.join(work, ".claude.json"),
            {"theme": "light", "oauthAccount": sign_in("new"), "customApiKeyResponses": {"approved": ["a"]}})
        write(os.path.join(work, MARK), "")
        os.symlink(os.path.join(shared, "projects"), os.path.join(work, "projects"))
        put(os.path.join(state, ".names.json"), {"default": "Old name", "work": "New name"})
        for name, user in (("default", "old"), ("work", "new")):
            put(os.path.join(state, ".quota", f"{name}.json"),
                {"at": 1, "email": f"{user}@example.com", "uuid": user, "windows": []})
        put(os.path.join(state, ".auto.json"), {"enabled": True, "tried": {"default": 7.0}, "switches": []})
        write(os.path.join(state, ".default"), "work\n")
        write(os.path.join(state, ".last"), "work\n")
        self.a = accounts.Accounts(state, os.path.join(home, ".claude.json"), shared)

    def remove(self):
        for root in self.roots:
            for folder, names, _files in os.walk(root):
                for name in names:
                    path = os.path.join(folder, name)
                    if not os.path.islink(path):
                        os.chmod(path, 0o700)
            shutil.rmtree(root, ignore_errors=True)

    def holders(self, token):
        """Every credential file that holds this access token."""
        found = []
        for name in self.a.ids():
            oauth = load_obj(self.a.credential_file(name)).get("claudeAiOauth")
            if oauth and oauth.get("accessToken") == token:
                found.append(name)
        return found

    def fresh(self, name, token, servers):
        """A folder where the Claude account of "work" has just signed in."""
        login = dict(credential("new", token), mcpOAuth=servers)
        put(self.a.credential_file(name), login)
        put(self.a.config(name), {"theme": "new", "oauthAccount": dict(sign_in("new"), displayName=token)})
        write(os.path.join(self.a.at(name), MARK), "")

    def global_config(self):
        return load_obj(self.a.shared_global)

    def servers(self, name):
        return load_obj(self.a.credential_file(name)).get("mcpOAuth")

    def key_holders(self, key):
        return [name for name in self.a.ids() if self.a.api_key(name) == key]

    def sign_in_with_key(self, key):
        """Signs the shared folder in with an API key, which only its config holds."""
        put(self.a.shared_global, dict(self.global_config(), primaryApiKey=key, oauthAccount=sign_in("third")))

    def residue(self):
        found = []
        for root in self.roots:
            for _folder, folders, files in os.walk(root):
                for name in folders + files:
                    if (name.endswith((".team", ".lock", ".swap.json"))
                            or (".team-" in name and name != MARK) or name.startswith(".left")):
                        found.append(name)
        return found

    def rerun(self):
        self.a.recover()
        if "work" in self.a.ids():
            self.a.adopt("work")


class SwapCase(unittest.TestCase):
    def setUp(self):
        # the Claude Code sessions of this machine are no part of the temporary world
        patch = mock.patch.object(live, "table", lambda: [live.Proc(os.getpid(), 1, "python")])
        patch.start()
        self.addCleanup(patch.stop)

    def world(self, state_base=None):
        made = World(state_base or tempfile.gettempdir())
        self.addCleanup(made.remove)
        return made

    def sign_in_as(self, w, name, user, token):
        """Signs the folder in, as the launcher and `claude auth login` do."""
        put(w.a.credential_file(name), credential(user, token))
        put(w.a.config(name), {"oauthAccount": sign_in(user)})
        if name != "default":
            write(os.path.join(w.a.at(name), MARK), "")

    def by_hand(self, w, name, file, token):
        """Signs the folder in as bob when it runs, and tells whether `file` held `token` at that moment."""
        own = w.a.credential_file(name)
        hit = []

        def act():
            hit.append(f'"{token}"' in (read_text(file) if file else ""))
            put(own, credential("bob", "t-bob"))

        return act, hit

    def with_twin(self):
        """"copy" repeats the shared login, so the shared one moves there."""
        w = self.world()
        self.sign_in_as(w, "copy", "old", "t-copy")
        return w

    def runs_out(self, w, name, at):
        data = load_obj(w.a.credential_file(name))
        data["claudeAiOauth"]["expiresAt"] = at
        put(w.a.credential_file(name), data)

    def two_logins(self, copy, shared):
        """`with_twin`, the logins of "copy" and of the shared folder running out at these times; 0: none named."""
        w = self.with_twin()
        for name, at in (("copy", copy), ("default", shared)):
            if at > 0:
                self.runs_out(w, name, at)
        return w

    def moved(self, w, at):
        self.assertEqual(w.holders("t-new"), ["default"], at)
        self.assertEqual(w.holders("t-old"), ["old"], at)
        self.assertEqual(w.a.ids(), ["default", "old"], at)
        self.assertEqual(w.servers("default"), {"both": "m-shared", "mine": "m-mine", "theirs": "m-theirs"}, at)
        self.assertIsNone(w.servers("old"), at)
        config = w.global_config()
        self.assertEqual(config["oauthAccount"], sign_in("new"), at)
        self.assertEqual(config["customApiKeyResponses"], {"approved": ["a"]})
        self.assertEqual(config["theme"], "dark", at)
        self.assertEqual(config["projects"], {"/x": {"n": 1}}, at)
        own = load_obj(w.a.config("old"))
        self.assertEqual(own["oauthAccount"], sign_in("old"), at)
        self.assertNotIn("customApiKeyResponses", own, at)
        self.assertTrue(w.a.signed_in("old"), at)
        self.assertEqual(dict(w.a.labels()), {"default": "New name", "old": "Old name"}, at)
        self.assertEqual(w.a.note("default")["uuid"], "new", at)
        self.assertEqual(w.a.note("old")["uuid"], "old", at)
        self.assertFalse(w.a.note("work"), at)
        self.assertEqual(load_obj(w.a.at(".auto.json"))["tried"], {"old": 7.0}, at)
        self.assertEqual((w.a.default(), w.a.last()), ("default", "default"))
        self.assertFalse(os.path.exists(w.a.at(".default")), at)
        self.assertTrue(os.path.isdir(os.path.join(w.a.shared, "projects")), at)
        self.assertEqual(w.residue(), [], at)
        for name in ("default", "old"):
            self.assertEqual(mode(w.a.credential_file(name)), 0o600, f"{at} {name}")
        self.assertEqual(mode(w.a.at("old")), 0o700)
        self.assertEqual(mode(w.a.config("old")), 0o600)

    def nothing_lost(self, w, at):
        for token in ("t-old", "t-new"):
            self.assertTrue(w.holders(token), f"{at} {token}")
        self.assertEqual(w.servers("default")["mine"], "m-mine", at)
        self.assertTrue(any((w.servers(name) or {}).get("theirs") == "m-theirs" for name in ("default", "work")), at)

    def untouched(self, w, at):
        self.assertEqual(w.holders("t-old"), ["default"], at)
        self.assertEqual(w.holders("t-new"), ["work"], at)
        self.assertEqual(w.a.ids(), ["default", "work"], at)
        self.assertEqual(w.global_config()["oauthAccount"], sign_in("old"), at)
        self.assertEqual((w.a.name("default"), w.a.name("work")), ("Old name", "New name"), at)
        self.assertEqual(w.a.default(), "work", at)
        self.assertFalse(w.a.note("old"), at)
        self.assertEqual(w.residue(), [], at)

    def killed_everywhere(self, make, safe, done):
        """Kill the change after every step it takes, check that no login is lost or offered for deletion, rerun."""
        for steps in range(200):
            w = make()
            at = f"killed after {steps} steps"
            _value, error = killed_after(steps, lambda: w.a.adopt("work"))
            if error is None:
                done(w, "never killed")
                return steps
            self.assertIsInstance(error, InterruptedError, f"{at}: {error}")
            safe(w, at)
            for name, _reason in w.a.extras():
                self.assertTrue(
                    not w.a.in_file(name) or name in w.a.unfinished() or w.a.repeats(name, "default"),
                    f"{at}: tidy would delete {name}")
            w.rerun()
            done(w, at)
        self.fail("the change never ran through")
