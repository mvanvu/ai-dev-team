"""Moves an account's login into the shared Claude folder, so plain `claude` and the default account use it.

Only the Claude login moves: the other sign-ins of a credential file (MCP servers, plugins) stay where they are, and
the shared folder gets those only the picked account has. A login has two parts: its keys in the credential file, and
the sign-in keys of the folder's config (an API key lives only there). Each is copied to its new place by one rename
before the old one goes, and a journal in the state folder names the phase:
  park   the shared login is copied to a folder of its own, with its sign-in keys, name and quota note
  take   the picked login replaces the shared one in one write, then its sign-in keys, name, quota note and the
         default follow
  clean  the picked folder, which only repeats the shared login now, goes
A run that finds the journal of a killed one looks where the picked login is: in the shared folder, then the change
is finished, else the copies go and nothing has changed. A folder goes only when all it holds is held elsewhere, and a
login someone made by hand in between is never overwritten.

An `OSError` refuses with its text, an `InterruptedError` stops the run where it stands with nothing undone: the next
run goes on from the journal.
"""
import os
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from team_tool import accounts

from . import clock, sys_
from .lock import Lock
from .rt import canonicalize, dumps, load, load_obj, number, obj, replace, same, text, warn, why

JOURNAL = ".swap.json"
CREDENTIAL = ".credentials.json"
# the keys of a credential file that belong to the Claude account; every other one is a sign-in of its own
LOGIN_KEYS = ("claudeAiOauth", "organizationUuid", "trustedDeviceToken")

PARK, TAKE, CLEAN = PHASES = ("park", "take", "clean")


class Change:
    def __init__(self, picked, parked, fresh, made, renew, phase):
        self.picked = picked
        # the folder the shared login moves to; empty when there is none to keep
        self.parked = parked
        # that id was free: its folder is made by this change
        self.fresh = fresh
        # it is made and ours; before that, what stands there may be someone else's
        self.made = made
        # the picked login is the shared one, signed in again
        self.renew = renew
        self.phase = phase


class Locks:
    """The locks Claude Code takes to renew a login and to save its config, in this order."""

    def __init__(self, login, config):
        self.login = login
        self.config = config

    def __enter__(self):
        return self.config

    def __exit__(self, *_error):
        try:
            self.config.release()
        finally:
            self.login.release()


def go_on(lock):
    if not lock.held():
        raise InterruptedError("another change of the default account took over; run the command again")


@contextmanager
def told():
    """An error of the clean-up is told, but the login has moved: it never keeps the change open."""
    try:
        yield
    except InterruptedError:
        raise
    except OSError as error:
        warn(why(error))


def make_dir(path):
    # Python gives a folder made with mode 0700 on Windows an access list of its own
    if os.name == "nt":
        os.mkdir(path)
    else:
        os.mkdir(path, 0o700)


def private_folder(path):
    """The folder and every parent it lacks are private; `os.makedirs` gives the mode only to the last one."""
    try:
        make_dir(path)
        return
    except FileNotFoundError:
        parent = os.path.dirname(path)
        if not parent or parent == os.fspath(path):
            raise
    except OSError:
        if os.path.isdir(path):
            return
        raise
    private_folder(parent)
    try:
        make_dir(path)
    except OSError:
        if not os.path.isdir(path):
            raise


def new_folder(path):
    """A private folder that did not exist before."""
    make_dir(path)


def remove_if_there(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def sync(file):
    if sys.platform == "darwin":
        # fsync leaves the data in the drive's cache on macOS
        import fcntl

        fcntl.fcntl(file.fileno(), fcntl.F_FULLFSYNC)
    else:
        os.fsync(file.fileno())


def write_new(path, content):
    """A private file that did not exist before: nothing planted under the name is written through."""
    remove_if_there(path)
    sys_.write_private(path, content, True)
    with open(path, "ab") as file:
        sync(file)


def touch(path):
    with open(path, "wb"):
        pass


def content_of(path):
    try:
        with open(path, "rb") as file:
            return file.read()
    except OSError:
        return None


def part(data, keys):
    return {key: data[key] for key in keys if key in data}


def without(data, keys):
    return {key: value for key, value in data.items() if key not in keys}


def is_login(data):
    return bool(obj(data.get("claudeAiOauth")))


def expires(login):
    """A renewed login runs out later than the one it replaces."""
    return number((obj(login.get("claudeAiOauth")) or {}).get("expiresAt")) or 0.0


def outlives(a, b):
    """Of two logins of one Claude account <a> is the one to keep: both name the time they run out, and its own is the
    later. A file that names none says nothing: 0 would make the login it holds the older one.
    """
    a, b = expires(a), expires(b)
    return b > 0.0 and a > b


def key_of(config):
    return text(config.get("primaryApiKey"))


def add_missing(data, more):
    """Adds what <data> lacks of <more>, also inside a key both have (`mcpOAuth` holds one entry per server). Such an
    inner object is replaced, not changed: other copies of the file's content share it.
    """
    for key, value in more.items():
        if key not in data:
            data[key] = value
        elif isinstance(data[key], dict) and isinstance(value, dict):
            data[key] = {**data[key], **without(value, data[key])}


class Swap:
    """The part of `Accounts` that moves logins."""

    def credential_file(self, account):
        return os.path.join(self.credential_dir(account), CREDENTIAL)

    def credentials(self, account):
        """Refuses when the file is a link or cannot be read: whose login it is, or what else uses it, is unknown."""
        path = self.credential_file(account)
        if not os.path.lexists(path):
            return {}
        if sys_.is_link(path):
            raise OSError(
                f"{path} is a link: nothing was moved. Put the file itself there, then run the command again"
            )
        data = load(path)
        if not isinstance(data, dict):
            raise OSError(f"cannot read {path}: nothing was moved")
        return data

    def login(self, account):
        data = self.credentials(account)
        return part(data, LOGIN_KEYS) if is_login(data) else None

    def read_login(self, account):
        """(whether it can be told, the login)"""
        try:
            return True, self.login(account)
        except OSError:
            return False, None

    def in_file(self, account):
        return is_login(load_obj(self.credential_file(account)))

    def api_key(self, account):
        return key_of(load_obj(self.config(account)))

    def repeats(self, account, other):
        """Every login in <account>'s files is held by <other> too, so the folder can go without losing one. Another
        login of the same Claude account stands for it only while <account>'s own is not the later of the two.
        """
        (known, own), (_, others) = self.read_login(account), self.read_login(other)
        if not known:
            return False
        if own is not None:
            if others is None:
                return False
            if not same(own["claudeAiOauth"], others["claudeAiOauth"]) and (
                not self.one_login(account, other) or outlives(own, others)
            ):
                return False
        key = self.api_key(account)
        return key is None or key == self.api_key(other)

    def one_login(self, a, b):
        """Both credential files name their account, and it is the same one."""
        a, b = self.credential(a), self.credential(b)
        return bool(a[0]) and a == b

    def holds_later(self, account):
        """<account> is signed in to the shared login's Claude account, and its own login is the later one, so of
        the two the shared folder's is the one to give up.
        """
        if not self.one_login(account, "default"):
            return False
        (_, own), (_, shared) = self.read_login(account), self.read_login("default")
        return own is not None and shared is not None and outlives(own, shared)

    def merges(self, account):
        """`holds_later`, and `adopt` can put that login in the shared folder without costing one: of two API keys
        only one would stay.
        """
        own, shared = self.api_key(account), self.api_key("default")
        return (
            self.holds_later(account)
            and not sys_.is_link(self.at(account))
            and (own is None or shared is None or own == shared)
        )

    def just_signed_in(self, account):
        """`settle` has just sent <account>, a sign-in of `login`, to replace the shared login; every other folder of
        that Claude account was one before.
        """
        return account.startswith("account-") and self.renews(account)

    def outside(self):
        """Refuses when the shared folder lies in the accounts folder: in a shell inside a launcher session
        CLAUDE_CONFIG_DIR names the account's folder.
        """
        shared = Path(sys_.realpath(str(self.shared))).parts
        state = Path(sys_.realpath(str(self.state))).parts
        if shared[: len(state)] == state:
            raise OSError(
                f"CLAUDE_CONFIG_DIR is {self.shared}, the folder of a team account (a shell inside a session has it "
                "set): run this in a new terminal, or unset CLAUDE_CONFIG_DIR first"
            )

    def shared_login(self):
        """Where the shared folder keeps its login: "file", "key" (an API key in the config), "keychain" or "none". A
        keychain is only told from none on macOS; the launcher also asks `claude auth status` when this says "none".
        """
        if self.in_file("default"):
            return "file"
        if key_of(load_obj(self.shared_global)) is not None:
            return "key"
        if sys.platform == "darwin" and self.recorded("default"):
            return "keychain"
        return "none"

    def offers(self, kind):
        """The accounts the user can make the default: every signed-in one but the shared login, which is offered only
        as the way back from a default that was set without moving a login. A folder with a later login of the shared
        login's account is offered too: picked, that login replaces the shared one.
        """
        current = self.default()
        found = [
            a
            for a in self.ids()[1:]
            if self.signed_in(a) and (kind == "none" or not self.same_login(a, "default") or self.merges(a))
        ]
        if current != "default" and (kind == "keychain" or not self.in_file(current)):
            found.append("default")
        return found

    def global_(self):
        path = self.shared_global
        data = load(path)
        if isinstance(data, dict):
            return data
        if not os.path.lexists(path) and not self.config_backed_up("default"):
            return {}
        raise OSError(
            f"cannot read {path}: nothing was moved. Start claude once, which restores it from its backup"
        )

    def picked_config(self, account):
        path = self.config(account)
        data = load(path)
        if not isinstance(data, dict):
            raise OSError(
                f"cannot read {path}: nothing was moved. Sign the account in again: ai-dev-team login "
                f'"{self.name(account)}"'
            )
        return data

    def can_adopt(self, picked, kind):
        """Whether the login can move into the shared folder (False: it is not kept in a credential file), and the
        live sessions of the shared folder; refuses when nothing may be moved now.
        """
        self.outside()
        if picked == "default" or picked not in self.ids():
            raise OSError(f"no account {picked}")
        if kind == "keychain" or self.login(picked) is None:
            return False, []
        if sys_.is_link(self.at(picked)):
            raise OSError(f"{self.at(picked)} is a link: nothing was moved")
        self.credentials("default")
        self.picked_config(picked)
        self.global_()
        new = self.just_signed_in(picked)
        block, shared = [], []
        for user in self.users():
            if user.account == "default":
                shared.append(user.text())
            elif user.account == picked:
                block.append(user.text())
            elif user.account is None:
                if new:
                    # a login just signed in again is in use nowhere yet
                    shared.append(user.text())
                else:
                    block.append(f"{user.text()}, its account cannot be told")
        if block:
            raise OSError(
                f"{self.name(picked)} is in use: nothing was moved. Close first: {'; '.join(block)}"
            )
        return True, shared

    def renews(self, picked):
        login = self.login_key("default")
        return self.in_file("default") and bool(login) and login == self.login_key(picked)

    def swap_lock(self):
        private_folder(self.state)
        lock = Lock.of(self.at(".swap"))
        if lock is None:
            raise OSError(
                "another change of the default account runs, or was just stopped: try again in 10 seconds"
            )
        return lock

    def shared_locks(self):
        private_folder(self.shared)
        return self.claude_locks("default")

    def claude_locks(self, account):
        def locked(path):
            lock = Lock.of(path)
            if lock is None:
                raise OSError(f"Claude Code is saving {path}: try again")
            return lock

        # Claude Code (2.1.358, seen with strace) holds a lock beside its folder while it renews a login;
        # Path drops the slash a folder may end with, which would put the lock inside it
        login = locked(Path(self.credential_dir(account)))
        try:
            return Locks(login, locked(self.config(account)))
        except BaseException:
            login.release()
            raise

    def journal(self):
        data = load_obj(self.at(JOURNAL))

        def word(key):
            return text(data.get(key)) or ""

        picked, parked, phase = word("picked"), word("parked"), word("phase")
        if phase not in PHASES or not accounts.id_ok(picked) or (parked and not accounts.id_ok(parked)):
            return None
        return Change(
            picked,
            parked,
            data.get("fresh") is True,
            data.get("made") is True,
            data.get("renew") is True,
            phase,
        )

    def save_journal(self, change, lock):
        go_on(lock)
        data = {
            "picked": change.picked,
            "parked": change.parked,
            "phase": change.phase,
            "fresh": change.fresh,
            "made": change.made,
            "renew": change.renew,
        }
        accounts.write_json(self.at(JOURNAL), data)

    def drop_journal(self, lock):
        go_on(lock)
        self.clear_left()
        remove_if_there(self.at(JOURNAL))

    def clear_left(self):
        """The copies a killed write left behind go: they hold a login or an API key. The swap lock is held, so no
        other run writes one now; a config is saved without it too, under a name with its writer's process id.
        """
        for account in self.ids():
            if account == "default" or not sys_.is_link(self.at(account)):
                for file in (CREDENTIAL, ".claude.json"):
                    with told():
                        remove_if_there(os.path.join(self.credential_dir(account), f"{file}.team"))
            config = self.config(account)
            folder, name = os.path.split(canonicalize(config) or config)
            start = f"{name}.team-"
            try:
                entries = os.listdir(folder)
            except OSError:
                continue
            for entry in entries:
                if not entry.startswith(start) or not re.fullmatch(r"[+-]?[0-9]+", entry[len(start):]):
                    continue
                writer = int(entry[len(start):])
                if -(2 ** 63) <= writer < 2 ** 63 and (writer == os.getpid() or not sys_.alive(writer)):
                    with told():
                        remove_if_there(os.path.join(folder, entry))

    def sweep(self):
        """`clear_left` for `tidy`, which may find no change to finish; while another change runs that one clears."""
        if os.path.isdir(self.state):
            try:
                with self.swap_lock():
                    self.clear_left()
            except OSError:
                pass

    def unfinished(self):
        """The folders of a change that was not finished: one of them may hold the only copy of a login."""
        change = self.journal()
        return [change.picked, change.parked] if change else []

    def recover(self):
        """Finishes or undoes a change that was stopped halfway: True when its account is the shared login now."""
        if self.journal() is None:
            return False
        self.outside()
        with self.swap_lock() as lock:
            return self.finish(lock) is not None

    def finish(self, lock):
        """The account whose login the change moved to the shared folder; None when there was no change, or it is
        undone.
        """
        self.clear_left()
        change = self.journal()
        if change is None:
            return None
        # no session was asked about a change that moved nothing yet
        if change.phase == PARK:
            forward = False
        elif change.phase == TAKE:
            forward = self.placed(change) or self.shared_login() == "none"
        else:
            forward = True
        if not forward:
            self.undo(change, lock)
            return None
        busy = [u.text() for u in self.users() if u.account is None or u.account == change.picked]
        if busy:
            raise OSError(
                f"a change of the default account to {self.name(change.picked)} was not finished, and that account is "
                f"in use. Close first: {'; '.join(busy)}"
            )
        locks = None if change.phase == CLEAN else self.shared_locks()
        return change.picked if self.go(change, lock, locks) else None

    def placed(self, change):
        """The picked login is in the shared folder."""
        (_, new), (_, now) = self.read_login(change.picked), self.read_login("default")
        if new is None or now is None:
            return False
        # a renewal has one account on both sides: only a later login than the picked one came after it
        return same(new, now) or (
            self.one_login(change.picked, "default") and (not change.renew or expires(now) > expires(new))
        )

    def hold(self, account, launcher):
        """The launcher <pid> starts the account: refused while a login moves, so none is taken from under the start.
        An unfinished change is finished first; the id to run is the shared login's when it moved the account there.
        """
        with self.swap_lock() as lock:
            self.drop_run(launcher)
            change = self.journal()
            if change is not None:
                inside = None
                try:
                    self.outside()
                except OSError as error:
                    inside = error
                # in a shell inside a session the real shared folder is unknown, so this cannot be ruled out
                copy = inside is not None or self.repeats(change.parked, "default")
                try:
                    if inside is not None:
                        raise inside
                    if self.finish(lock) == account:
                        account = "default"
                except InterruptedError:
                    raise
                except OSError as error:
                    # these may hold one login now, which two sessions would sign out of each other
                    if account in ("default", change.picked) or (account == change.parked and copy):
                        raise
                    warn(why(error))
            if account not in self.ids():
                raise OSError(f"no account {account} (ai-dev-team list)")
            self.note_run(account, launcher)
            return account

    def adopt(self, picked):
        """Makes the picked account's login the one of the shared folder; the id of the folder the former login moved
        to, empty when there was none to keep.
        """
        self.outside()
        with self.swap_lock() as lock:
            self.finish(lock)
            if not self.can_adopt(picked, self.shared_login())[0]:
                raise OSError(
                    f"the login of {self.name(picked)} is not kept in a credential file: nothing was moved"
                )
            locks = self.shared_locks()
            with locks:
                renew = self.renews(picked)
                keep = not renew and self.shared_login() in ("file", "key")
                # a folder that already repeats the shared login takes it back, so the login ends in one folder
                key = self.api_key("default")
                twins = [
                    a
                    for a in self.ids()[1:]
                    if self.one_login(a, "default")
                    and not sys_.is_link(self.at(a))
                    and self.api_key(a) in (None, key)
                ]
                if not keep:
                    parked, fresh = "", False
                elif not twins:
                    parked, fresh = self.free_id(self.email("default"), "default") or self.new_id(), True
                else:
                    parked, fresh = self.keeper(twins), False
                change = Change(picked, parked, fresh, False, renew, PARK)
                self.save_journal(change, lock)
                if not self.go(change, lock, locks):
                    raise OSError(
                        "someone signed the shared folder in meanwhile: that login was left alone. Run the command "
                        "again"
                    )
            return change.parked

    def go(self, change, lock, locks):
        """Takes over <locks> and gives them back before the clean-up. False: a login turned up that this change does
        not know; nothing was overwritten and the change is undone.
        """
        if locks is not None:
            with locks as config:
                resumed = change.phase != PARK
                try:
                    placed = self.place(change, lock, resumed)
                except InterruptedError:
                    raise
                except OSError as error:
                    if resumed and self.placed(change):
                        raise self.not_finished(error) from None
                    self.undo(change, lock)
                    raise
                if not placed:
                    self.undo(change, lock)
                    return False
                try:
                    self.follow(change, lock, config)
                except InterruptedError:
                    raise
                except OSError as error:
                    raise self.not_finished(error) from None
        whole = self.clean(change, lock)
        self.drop_journal(lock)
        return whole

    @staticmethod
    def not_finished(error):
        return OSError(
            f"{why(error)}. The change is not finished: run ai-dev-team default again to finish it"
        )

    def place(self, change, lock, resumed):
        """The picked login takes the place of the shared one, which is copied to its own folder first; its last write
        is the one that counts, so after an error of a first run the shared login is still there.
        """
        go_on(lock)
        old = self.login("default")
        if resumed:
            # signed in since `finish` looked
            if old is not None and not self.placed(change):
                return False
        else:
            if change.renew:
                planned = self.renews(change.picked) and not self.passed(old, change.picked)
            else:
                planned = old is None or bool(change.parked)
            if not planned:
                return False
            if change.parked:
                self.park(change, old, lock)
            # a folder that cannot be written would keep its login beside the shared one
            probe = os.path.join(self.at(change.picked), f"{CREDENTIAL}.team")
            write_new(probe, "")
            remove_if_there(probe)
            change.phase = TAKE
            self.save_journal(change, lock)
        go_on(lock)
        new = self.login(change.picked)
        if new is None:
            return False
        # a session renewed the shared copy after the run that was stopped: it is the one that still works
        if resumed and old is not None and expires(old) > expires(new):
            new = old

        def known(now):
            if now is not None and not same(now, old):
                return False
            # the copy may have been signed in to another account since it was made
            return resumed or not change.parked or self.repeats("default", change.parked)

        more = self.credentials(change.picked)
        return self.save_credential("default", new, more, known, lock)

    def passed(self, shared, picked):
        """The shared login may have been renewed past the picked one since the menu was shown."""
        _, own = self.read_login(picked)
        return shared is not None and own is not None and outlives(shared, own) and not self.just_signed_in(picked)

    def follow(self, change, lock, config):
        picked = change.picked
        go_on(lock)
        self.write_sign_in(change, config)
        go_on(lock)
        self.relabel(picked, "default", not change.renew)
        go_on(lock)
        notes = [self.note(picked)]
        if change.renew:
            notes.append(self.note("default"))
        note = accounts.newest(notes)
        if note:
            accounts.write_json(self.note_path("default"), note)
        else:
            remove_if_there(self.note_path("default"))
        go_on(lock)
        self.retry(picked, "default")
        # `login` changes no default, a pick from the menu does
        if not change.renew or not self.just_signed_in(picked):
            self.set_default("default")
        change.phase = CLEAN
        self.save_journal(change, lock)

    def park(self, change, login, lock):
        """A copy of the shared login in its own folder; the shared one stays until the picked login replaces it."""
        go_on(lock)
        if change.fresh:
            self.make_parked(change, lock)
            held = None
        else:
            held = self.sign_twin_in(change.parked)
        parked = change.parked
        go_on(lock)
        # the folder's own login of this account is the later one: it stays, and only the rest follows
        later = held is not None and login is not None and outlives(held, login)
        if login is not None and not later:
            if not self.save_credential(parked, login, {}, lambda now: same(now, held), lock):
                raise self.taken(parked)
            go_on(lock)
        touch(os.path.join(self.at(parked), accounts.MARK))
        go_on(lock)
        self.relabel("default", parked, False)
        note = accounts.newest([self.note(parked), self.note("default")])
        if note:
            accounts.write_json(self.note_path(parked), note)
        go_on(lock)
        self.retry("default", parked)

    def taken(self, account):
        return OSError(
            f"{self.name(account)} was signed in meanwhile: that login was left alone. Run the command again"
        )

    def make_parked(self, change, lock):
        """The new folder of the shared login, with its config. Only once a file of this run is all it holds is it
        ours: a rename replaces an empty folder, so an account may have taken the id until then.
        """
        folder = self.at(change.parked)
        taken = f"{folder} was made by someone else meanwhile. Run the command again"
        try:
            new_folder(folder)
        except FileExistsError:
            change.parked = ""
            raise OSError(taken) from None
        go_on(lock)
        tmp = os.path.join(folder, ".claude.json.team")
        write_new(tmp, dumps(self.global_(), 2, True))
        if len(os.listdir(folder)) != 1:
            raise OSError(taken)
        change.made = True
        self.save_journal(change, lock)
        go_on(lock)
        replace(tmp, os.path.join(folder, ".claude.json"))

    def sign_twin_in(self, twin):
        """The folder that repeats the shared login gets its sign-in keys; the login it holds, which its copy may
        replace.
        """
        with self.claude_locks(twin) as config:
            held = self.login(twin)
            if not self.one_login(twin, "default"):
                raise self.taken(twin)

            def edit():
                shared = self.global_()
                old = load_obj(self.config(twin))
                if key_of(old) not in (None, key_of(shared)):
                    raise self.taken(twin)
                data = {**(old or shared), **part(shared, accounts.SIGN_IN_KEYS)}
                return None if same(data, old) else data

            self.edit_config(twin, config, edit)
            return held

    def undo(self, change, lock):
        """The shared folder still has its own login: the copies go. One that holds more than the shared folder does
        now (someone signed it in to another account since) stays as an account of its own.
        """
        go_on(lock)
        if change.fresh and not change.made and change.parked:
            folder = self.at(change.parked)
            with told():
                remove_if_there(os.path.join(folder, ".claude.json.team"))
            try:
                os.rmdir(folder)
            except OSError:
                pass
            change.parked = ""
        parked = change.parked
        if parked:
            (copy_read, copy), (shared_read, shared) = self.read_login(parked), self.read_login("default")
            renewed = copy is not None and shared is not None and expires(copy) > expires(shared)
            stays = (
                not self.repeats(parked, "default") or renewed or any(u.account == parked for u in self.users())
            )
            if not stays and change.fresh:
                stays = not self.discard(parked, "default", lock, lambda a: sys_.remove_folder(self.at(a)))
            elif not stays and copy_read and shared_read:
                if (
                    same(copy, shared)
                    and self.save_credential(parked, {}, {}, lambda now: same(now, copy), lock)
                    and self.api_key(parked) is None
                ):
                    with told():
                        remove_if_there(os.path.join(self.at(parked), accounts.MARK))
            if stays:
                with told():
                    touch(os.path.join(self.at(parked), accounts.MARK))
            go_on(lock)
        self.drop_journal(lock)

    def clean(self, change, lock):
        """False: the shared folder does not hold the picked login any more, so its folder stays."""
        if not self.discard(change.picked, "default", lock, lambda a: self.drop_folder(a, lock)):
            return False
        go_on(lock)
        with told():
            self.absorb(False, lock)
        return True

    def emptied(self, account, other, lock):
        """Takes the credential file out of a folder that goes, looking right before it and once more after it; False:
        the folder holds a login or an API key <other> does not, so it stays.
        """
        return self.emptied_while(account, lock, lambda: self.repeats(account, other))

    def emptied_while(self, account, lock, goes):
        """`emptied` with the rule that lets the folder go."""
        go_on(lock)
        if not goes():
            return False
        remove_if_there(self.credential_file(account))
        go_on(lock)
        return goes()

    def discard(self, account, other, lock, remove):
        """A folder whose logins <other> holds too goes, with what is kept beside it; what cannot be deleted is set
        aside, so it is no account any more. False: it holds more, so it stays.
        """
        try:
            if not self.emptied(account, other, lock):
                return False
            remove(account)
        except InterruptedError:
            raise
        except OSError as error:
            warn(f"cannot delete {self.at(account)}: {why(error)}")
            with told():
                self.set_aside(account)
        go_on(lock)
        with told():
            self.forget(account)
        return True

    def set_aside(self, account):
        aside = self.at(f".left-{account}-{int(clock.now_ms())}")
        replace(self.at(account), aside)
        warn(f"what is left of it is in {aside}")

    def save_credential(self, account, login, more, known, lock):
        """One write replaces the file: `login` becomes its Claude login (None: it stays), every other sign-in stays,
        and those of `more` it lacks are added. False when `known` does not know the login that is there.
        """
        path = self.credential_file(account)
        tmp = os.path.join(self.credential_dir(account), f"{CREDENTIAL}.team")
        more = without(more, LOGIN_KEYS)
        for _ in range(5):
            busy = None
            # by content: two writes within one clock tick of the file system carry one time
            before = content_of(path)
            now = self.credentials(account)
            held = part(now, LOGIN_KEYS) if is_login(now) else None
            if not known(held):
                return False
            data = dict(now) if login is None else {**without(now, LOGIN_KEYS), **login}
            add_missing(data, more)
            if same(data, now):
                return True
            try:
                write_new(tmp, dumps(data, None, True))
                go_on(lock)
                # a login or a sign-in to an MCP server saved since the read would be lost
                if not known(held) or content_of(path) != before:
                    remove_if_there(tmp)
                    continue
                if before is None:
                    # where no file was, a link fails on one made since; a rename would replace it
                    linked = self.link_new(tmp, path)
                    if linked is not None:
                        if linked:
                            return True
                        continue
                try:
                    os.replace(tmp, path)
                    return True
                except PermissionError as error:
                    if os.name != "nt":
                        raise
                    # someone has the file open: after the wait every look at it comes again
                    busy = error
                remove_if_there(tmp)
                time.sleep(0.05)
            except InterruptedError:
                raise
            except OSError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
        raise busy or OSError(f"Claude Code is saving {path}: try again")

    @staticmethod
    def link_new(tmp, path):
        """Puts <tmp> at <path> where no file stands: False when one does, None where links do not work."""
        try:
            os.link(tmp, path)
            linked = True
        except FileExistsError:
            linked = False
        except OSError:
            return None
        try:
            os.remove(tmp)
        except OSError:
            pass
        return linked

    def write_sign_in(self, change, lock):
        """The shared config gets the sign-in keys of the picked one; every other key stays."""
        new = part(self.picked_config(change.picked), accounts.SIGN_IN_KEYS)
        parked = load_obj(os.path.join(self.at(change.parked), ".claude.json"))

        def edit():
            shared = self.global_()
            keys = dict(new)
            if change.renew:
                add_missing(keys, part(shared, accounts.SIGN_IN_KEYS))
            elif key_of(shared) not in (None, key_of(new), key_of(parked)):
                warn(
                    "someone signed the shared folder in with an API key meanwhile: it stays in "
                    f"{self.shared_global}"
                )
                return None
            if same(part(shared, accounts.SIGN_IN_KEYS), keys):
                return None
            return {**without(shared, accounts.SIGN_IN_KEYS), **keys}

        self.edit_config("default", lock, edit)

    def edit_config(self, account, lock, edit):
        """Saves what `edit` makes of the account's config, and asks it again when someone else saved one meanwhile."""
        path = self.config(account)
        for _ in range(5):
            before = accounts.stamp(path)
            data = edit()
            if data is None or accounts.save_config(path, data, before, lock):
                return
            time.sleep(0.05)
        raise OSError(f"cannot save {path}")

    def renew_folder(self, fresh, keep, lock):
        """The login just made in the folder `fresh` replaces the one of the same Claude account in `keep`, or goes in
        there when it holds none; its other sign-ins and files stay, and `fresh` goes last: a run stopped halfway loses
        no login. What `keep` holds is read once: a login saved there since is not written over.
        """
        folder = self.at(keep)
        if sys_.is_link(folder) or not os.path.isdir(folder) or not os.path.isdir(self.at(fresh)):
            raise OSError(f"{folder} is no folder of its own (a link, or gone): nothing was moved")
        with self.claude_locks(keep) as config:
            new = self.login(fresh)
            more = self.credentials(fresh)
            signed = load_obj(self.config(fresh))
            held = self.login(keep)
            former = part(load_obj(self.config(keep)), accounts.SIGN_IN_KEYS)

            def late():
                return OSError(
                    f"{self.name(keep)} was signed in meanwhile: the new login stays in {self.at(fresh)}"
                )

            other = not self.same_login(fresh, keep)
            if other:
                if held is not None or key_of(former) is not None:
                    raise late()
                # both belong to the login the account had before
                remove_if_there(self.note_path(keep))
                self.retry(fresh, keep)
            # before the login: a folder that has one but no mark counts as signed out, and `tidy` offers it
            touch(os.path.join(folder, accounts.MARK))
            go_on(lock)
            # the config names the account, so it goes in before the login: a stop in between leaves no login under
            # the name of another one
            keys = part(signed, accounts.SIGN_IN_KEYS)
            add_missing(keys, without(former, ("oauthAccount",)) if other else former)

            def edit():
                old = load_obj(self.config(keep))
                if not same(part(old, accounts.SIGN_IN_KEYS), former) or not same(self.login(keep), held):
                    raise late()
                data = {**(without(old, accounts.SIGN_IN_KEYS) if old else signed), **keys}
                return None if same(data, old) else data

            self.edit_config(keep, config, edit)
            go_on(lock)
            refused = None
            try:
                saved = self.save_credential(keep, new, more, lambda now: same(now, held), lock)
            except InterruptedError:
                raise
            except OSError as error:
                saved, refused = False, error
            if not saved:

                def put_back():
                    now = load_obj(self.config(keep))
                    if not same(part(now, accounts.SIGN_IN_KEYS), keys):
                        return None
                    return {**without(now, accounts.SIGN_IN_KEYS), **former}

                # the config names the new login by now, and the one that is there is another
                with told():
                    self.edit_config(keep, config, put_back)
                raise refused or late()
            if not self.emptied(fresh, keep, lock):
                raise OSError(f"the new login stays in {self.at(fresh)}")
            self.remove(fresh)

    def relabel(self, from_, to, clear):
        """The name follows its login; `clear`: a login with no name leaves none on <to>."""
        old = self.labels()
        label = self.label(from_)
        if label is None and not clear:
            return
        labels = [(account, name) for account, name in old if account != to]
        if label is not None:
            labels.append((to, label))
        if labels == old:
            return
        tmp = self.at(".names.json.tmp")
        accounts.write_labels(tmp, labels)
        replace(tmp, self.names_path())

    def retry(self, from_, to):
        """The time an automatic switch left <from_>, which keeps its login from being picked again, counts for <to>
        now.
        """

        def edit(tried):
            if from_ in tried:
                tried[to] = tried[from_]
            else:
                tried.pop(to, None)

        self.edit_tried(edit)

    def edit_tried(self, edit):
        path = self.at(".auto.json")
        auto = load_obj(path)
        tried = auto.get("tried")
        if not isinstance(tried, dict):
            return
        before = dict(tried)
        edit(tried)
        if not same(tried, before):
            accounts.write_json(path, auto)

    def drop_folder(self, account, lock):
        """The folder of a login that moved away goes; what only it holds moves to the shared folder, and what differs
        there is kept aside.
        """
        folder = self.at(account)
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            return
        for name in names:
            path = os.path.join(folder, name)
            own = name.startswith(tuple(accounts.KEEP_APART)) or name.endswith(".lock")
            if sys_.is_link(path):
                sys_.unlink_link(path)
            elif own and os.path.isdir(path):
                sys_.remove_folder(path)
            elif own:
                os.remove(path)
        go_on(lock)
        if not sys_.merge_into(folder, self.shared):
            self.set_aside(account)

    def absorb_signed_in(self):
        """`absorb` as a command, after someone signed the shared folder in directly."""
        self.outside()
        with self.swap_lock() as lock:
            self.finish(lock)
            self.absorb(True, lock)

    def absorb(self, signed_in, lock):
        """The folders that only repeat the shared login go, their other sign-ins and name kept. `signed_in`: the
        shared folder has just got this login, so the name it carried was the former one's.
        """
        login = self.login_key("default")
        if not login:
            return
        twins = [
            a
            for a in self.ids()[1:]
            if self.login_key(a) == login and not sys_.is_link(self.at(a)) and self.repeats(a, "default")
        ]
        if not twins:
            return
        used = {user.account for user in self.users()}
        twins = [] if None in used else [a for a in twins if a not in used]
        go_on(lock)
        if signed_in or self.label("default") is None:
            named = next((a for a in twins if self.label(a) is not None), None)
            if named is not None:
                self.relabel(named, "default", False)
        for twin in twins:
            go_on(lock)
            more = without(self.credentials(twin), LOGIN_KEYS)
            if more:
                with self.shared_locks():
                    held = self.login("default")
                    self.save_credential("default", None, more, lambda now, held=held: same(now, held), lock)
            # the shared folder may have been signed in to another account since
            if self.emptied(twin, "default", lock):
                self.remove(twin)
