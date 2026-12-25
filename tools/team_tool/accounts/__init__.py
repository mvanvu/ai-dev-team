"""Account names for the ai-dev-team launchers (scripts/ai-dev-team, scripts/ai-dev-team.ps1).

An account is a folder under the accounts state folder; its id is the folder name, `default` is the shared login.
What the user sees and types is its name: the label set with `rename`, else the e-mail of the Claude account its
credential belongs to, else the id. Every command takes an id, a name or an e-mail. Labels live in
`<state>/.names.json`. The account the launcher starts when no `--account` is given is the last one it ran (the id
in `<state>/.last`), else the default one (`<state>/.default`), else the shared login.

An account's identity is its credential's, never the `oauthAccount` its `.claude.json` records: that record is only
written at a sign-in, so a credential replaced later (another `/login`, a session that saved an older copy of the
config) leaves it naming another account. The credential file carries the account and organization ids (only those
are read here); the e-mail comes from the account's quota note, which the hooks module writes from the profile API
with the session's own credential. `oauthAccount` is used only while its account id is the credential's, or when
the credential cannot be read (a keychain).
"""
import contextlib
import math
import os
import re
import sys
import time

from . import clock, live, rt, swap, sys_, watch
from .lock import Lock
from .rt import canonicalize, dumps, float_or_zero, load, load_obj, number, obj, text, warn, why

USAGE = """\
usage: ai-dev-team-tool accounts <state> <shared global config> <command> [args]
  resolve <query>             print the id, exit 1 when none matches, 2 when the name or e-mail fits several
  list                        one line per account: id, name, e-mail, signed-in, default (separated by \\x1f: a tab
                              would fold an empty field away in a shell read); a folder of the shared login's Claude
                              account is left out
  default                     print the id of the default account
  set-default <id>            make <id> the default account (`default`: the shared login) and the one started next
  shared-login                where the shared Claude folder keeps its login: file, key (an API key in its config),
                              keychain or none; exit 1 when that folder is an account's (a shell inside a session)
  default-offers <where>      the accounts `ai-dev-team default` offers: id, name, e-mail (<where>: what shared-login
                              said, `keychain` when it said none and Claude Code is signed in there)
  default-check <id> <where>  before `adopt`: `move`, then one line per live session of the shared folder; `keep`
                              when a login is not in a credential file, so it cannot move; exit 1 when nothing may move
                              (the account is in use, a file is a link or cannot be read)
  adopt <id>                  move the login of <id> into the shared folder; the login that was there gets an account
                              folder, whose id is printed. For the shared login's own Claude account: the new login
                              replaces the old one. An unfinished change is finished first
  recover                     finish a change `adopt` left unfinished, and print the shared login's name; one that had
                              not moved the login yet is undone, and nothing printed
  absorb                      after a sign-in of the shared folder: drop the account folders of the same login, whose
                              name it takes
  hold <id> <launcher pid>    before the launcher starts <id>: note that it runs there (`adopt` refuses to move an
                              account in use) and print the id to run; exit 1 while a login moves
  release <launcher pid>      the launcher ends
  last                        print the id of the account started when no --account is given: the last one run while
                              its folder is there and signed in, else the default one
  set-last <id>               record <id> as the account run last
  start-offer <id>            at a fresh start: when a 5h or 7d window of <id> runs at NEAR or past it and other
                              signed-in accounts have room, print <id>'s quota, then one line per such account, best
                              first: id, name, quota (\\x1f-separated); nothing otherwise
  name <id>                   print the name
  rename <query> <new name>   set the label (exit 1: no such account, 2: name taken or not allowed)
  new-id                      make the folder of an account being signed in, and print its free id
  settle <id> [<named>]       after a sign-in: move the folder to an id made from the e-mail; when a folder already
                              holds that Claude account, the new login moves there instead; when none does and the
                              account <named> holds no login, it moves into that one; print the final id (`default`
                              when it is the shared login's Claude account: `adopt` then moves the login). A login in
                              no credential file (a keychain) keeps its folder; exit 1 when it had to move
  show                        the lines `ai-dev-team list` prints
  extras                      folders to tidy away (another folder of the same Claude account, the shared login's
                              included, or never signed in): id, name, reason
  remove <id> [extra]         delete an account folder (links removed, never followed), its quota note and name;
                              `extra`, as `tidy` asks: only while `extras` still lists it, else exit 1, nothing deleted
  remove <id> dropped <where> the folder of a sign-in that `login` gave up; <where> as for `default-check`. Only while
                              the shared folder holds a login of the same Claude account, or when it holds none itself;
                              else exit 1, and the login stays there
  copy-config <src> <dst>     write the global config without its sign-in
  merge-shared <folder> <shared Claude folder>
                              make the shared folders Claude Code fills, and merge a real folder of the account folder
                              into the shared one of the same name, so the launcher links it
  read-switch <file>          print the switch request's account, session, prompt and mode, one per line
  approve-moves <id> [folder]
                              before a start on <id>: let it go on with a session another of the accounts started and
                              trust the folder (default: the current one; never the home folder), so Claude Code asks
                              about neither
  watch-limit <id> <switch file> <cwd> <shared Claude folder> <since ms> [<launcher pid>]
                              run beside the session the launcher started (until it is stopped or the launcher is
                              gone): when a turn of that session ends on a usage limit or a failed sign-in, pick the
                              signed-in account with the most quota left (the same company's first, a current quota
                              note before a stale one) and write the switch request (while the limit holds and no
                              account is free, again every minute); the launcher then resumes the conversation on it
  plugin-version <installed_plugins.json> <plugin@marketplace>
                              print the installed version of the plugin
"""

MARK = ".team-signed-in"
RESERVED = ("list", "auto", "cancel", "setup", "rename", "login", "remove", "help")
SIGN_IN_KEYS = ("oauthAccount", "primaryApiKey", "customApiKeyResponses")
# a quota window at or past this percent counts as spent
SPENT = 95.0
# automatic switches per hour
AUTO_MAX = 4
HOUR_MS = 3_600_000.0
# an account an automatic switch left is not picked again within this
RETRY_MS = HOUR_MS
# with a stalled API error, a quota window this full counts as the limit
NEAR = 90.0
# a quota note older than this (no session of the account refreshes it) is a guess
FRESH_MS = 30 * 60 * 1000.0
SHARED_FOLDERS = ("projects", "sessions", "todos", "file-history", "plans", "shell-snapshots")
KEEP_APART = (".credentials.json", ".claude.json", MARK)
QUOTA_SHORT = (("five_hour", "5h"), ("seven_day", "7d"), ("fable", "Fable"))
# the windows a fresh start weighs (the Fable one only matters on Fable)
START_KINDS = ("five_hour", "seven_day")
UNFINISHED = "a change of the default account is not finished: run ai-dev-team default first"


def id_ok(name):
    return re.match(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$", name) is not None


def numbered(name):
    return re.search(r"-[0-9]+$", name) is not None


def squash(words):
    return " ".join(words.split())


def at_of(note):
    return number(note.get("at")) or 0.0


def windows(note):
    found = note.get("windows")
    return [window for window in found if isinstance(window, dict)] if isinstance(found, list) else []


def resets_of(window):
    return clock.parse_ms(str(window.get("resetsAt")))


def newest(notes):
    """The first of equals."""
    return max(notes, key=at_of, default={})


def write_text(path, content):
    # encoded first: a name that has no UTF-8 form must not leave the file empty
    content = content.encode("utf-8")
    with open(path, "wb") as file:
        file.write(content)


def write_json(path, data):
    tmp = f"{path}.team-{os.getpid()}"
    sys_.write_private(tmp, dumps(data, None, True), False)
    rt.replace(tmp, path)


def write_labels(path, labels):
    write_text(path, dumps(dict(labels), 2, False))


def stamp(path):
    """Time, size and, on Unix, the file's own number: a save by rename within one clock tick changes only that."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size, 0 if os.name == "nt" else found.st_ino


def save_config(path, data, before, lock):
    """Puts a changed config in place; False when another process saved it since `before`, or took the lock over."""
    # Claude Code also saves through a link, so a config kept elsewhere stays linked
    target = canonicalize(path) or str(path)
    tmp = f"{target}.team-{os.getpid()}"
    saved = False
    try:
        swap.write_new(tmp, dumps(data, 2, True))
        end = time.monotonic() + rt.BUSY
        while not saved and stamp(path) == before and (lock is None or lock.held()):
            try:
                os.replace(tmp, target)
                saved = True
            except PermissionError:
                # on Windows someone has it open; what is there now is looked at again before the next try
                if os.name != "nt" or time.monotonic() >= end:
                    raise
                time.sleep(0.02)
    except OSError:
        pass
    finally:
        if not saved:
            with contextlib.suppress(OSError):
                os.remove(tmp)
    return saved


class Accounts(live.Live, swap.Swap):
    def __init__(self, state, shared_global, shared):
        self.state = state
        self.shared_global = shared_global
        self.shared = shared

    def at(self, name):
        return os.path.join(self.state, name)

    def ids(self):
        try:
            entries = sorted(os.listdir(self.state))
        except OSError:
            entries = []

        def lock(entry):
            # Claude Code and `settle` lock an account with a folder `<id>.lock` beside it, which a kill leaves there
            if not entry.endswith(".lock"):
                return False
            if entry[: -len(".lock")] in entries:
                return True
            try:
                return not os.listdir(self.at(entry))
            except OSError:
                return False

        return ["default"] + [
            entry
            for entry in entries
            if id_ok(entry) and entry != "default" and not lock(entry) and os.path.isdir(self.at(entry))
        ]

    def read_trimmed(self, file):
        try:
            with open(self.at(file), "rb") as opened:
                return opened.read().decode("utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return None

    def usable(self, account):
        """Signed in, also when a sign-in that failed halfway left the login without its mark."""
        return account in self.ids() and (self.signed_in(account) or self.in_file(account))

    def default(self):
        """A default without a folder or a login falls back to the shared login."""
        account = self.read_trimmed(".default")
        return account if account is not None and self.usable(account) else "default"

    def last(self):
        """The account run last; the default one when none was recorded, or its folder was removed or signed out."""
        account = self.read_trimmed(".last")
        return account if account is not None and self.usable(account) else self.default()

    def write_small(self, file, tmp, content):
        os.makedirs(self.state, exist_ok=True)
        tmp = self.at(tmp)
        write_text(tmp, content)
        rt.replace(tmp, self.at(file))

    def set_last(self, account):
        if account not in self.ids():
            return 1
        self.write_small(".last", f".last.{os.getpid()}.tmp", f"{account}\n")
        return 0

    def set_default(self, account):
        if account not in self.ids():
            return 1
        # a newly picked default is the account the next start runs
        self.set_last(account)
        if account == "default":
            swap.remove_if_there(self.at(".default"))
        else:
            self.write_small(".default", ".default.tmp", f"{account}\n")
        return 0

    def names_path(self):
        return self.at(".names.json")

    def labels(self):
        return [(account, name) for account, name in load_obj(self.names_path()).items() if isinstance(name, str)]

    def label(self, account):
        return dict(self.labels()).get(account)

    def config(self, account):
        return self.shared_global if account == "default" else os.path.join(self.at(account), ".claude.json")

    def credential_dir(self, account):
        return self.shared if account == "default" else self.at(account)

    def credential(self, account):
        """(account id, organization id) of the login the account's credential holds; empty when it cannot be read"""
        oauth = obj(load_obj(self.credential_file(account)).get("claudeAiOauth")) or {}
        user, org = text(oauth.get("accountUuid")), text(oauth.get("organizationUuid"))
        return (user, org) if user and org else ("", "")

    def company(self, account):
        """The company the login works for: its organization id, else the domain of its e-mail; '' when neither is
        known.
        """
        org = self.credential(account)[1] or text(self.recorded(account).get("organizationUuid"))
        if org:
            return f"org:{org}"
        _, at, domain = self.email(account).rpartition("@")
        return f"domain:{domain.lower()}" if at else ""

    def recorded(self, account):
        return obj(load_obj(self.config(account)).get("oauthAccount")) or {}

    def note_path(self, account):
        return os.path.join(self.at(".quota"), f"{account}.json")

    def note(self, account):
        return load_obj(self.note_path(account))

    def email(self, account):
        user = self.credential(account)[0]
        note, recorded = self.note(account), self.recorded(account)
        # a note is the profile API's answer for the credential; a note from before notes carried an id is kept
        email = text(note.get("email"))
        if email and (not user or note.get("uuid") in (None, user)):
            return email
        email = text(recorded.get("emailAddress"))
        if email and (not user or recorded.get("accountUuid") == user):
            return email
        return ""

    def login_key(self, account):
        """Claude Code's own name for a login, as its `approvedAccountMoves` keys spell it"""
        user, org = self.credential(account)
        if not user:
            recorded = self.recorded(account)
            user, org = text(recorded.get("accountUuid")), text(recorded.get("organizationUuid"))
        return f"login:{user}:{org}" if user and org else ""

    def approve_moves(self, account, folder=None):
        """Before the launcher starts Claude Code on the account, the answers it would wait for while no one is there:
        the user chose to move sessions between all signed-in accounts (each organization's admins may read what
        moves) and to trust every folder the launcher is started in.
        """
        path = self.config(account)
        keys = {key for key in map(self.login_key, self.ids()) if key}
        wanted = sorted(f"{source}>{target}" for source in keys for target in keys if source != target)
        # a trusted parent does not cover a git repository inside it, Claude Code looks a linked folder up by its real
        # path, and it keeps the home folder's trust for one session only
        folder = folder or sys_.cwd()
        real = sys_.realpath(folder)
        folders = []
        if real != sys_.realpath(home_dir()):
            folders.append(config_key(real))
            # a mapped drive's real path is its network path, and Claude Code may keep the drive letter
            typed = config_key(sys_.lossy(sys_.abspath(folder)))
            if os.name == "nt" and typed != folders[0]:
                folders.append(typed)

        def completed():
            """The config with what it lacks, None when it lacks nothing or is not ours to write."""
            data = load(path)
            if not isinstance(data, dict):
                # Claude Code restores a config that does not parse from its backup
                if os.path.lexists(path) or self.config_backed_up(account):
                    return None
                data = {}
            changed = False
            moves = obj(data.get("approvedAccountMoves")) or {}
            if not all(moves.get(key) is True for key in wanted):
                data["approvedAccountMoves"] = {**moves, **dict.fromkeys(wanted, True)}
                changed = True
            for key in folders:
                projects = obj(data.get("projects")) or {}
                entry = obj(projects.get(key)) or {}
                if entry.get("hasTrustDialogAccepted") is not True:
                    data["projects"] = {**projects, key: {**entry, "hasTrustDialogAccepted": True}}
                    changed = True
            return data if changed else None

        # each round starts by reading what the one before left: a writer without the lock may have undone it
        for _ in range(5):
            if completed() is None:
                return
            lock = Lock.of(path)
            with lock or contextlib.nullcontext():
                before = stamp(path)
                data = completed()
                if data is None:
                    return
                saved = save_config(path, data, before, lock)
            if not saved:
                time.sleep(0.05)

    def config_backed_up(self, account):
        """Claude Code keeps copies of an account's config, and names the newest while the config is missing."""
        try:
            names = os.listdir(os.path.join(self.credential_dir(account), "backups"))
        except OSError:
            return False
        return any(name.startswith(".claude.json.backup.") for name in names)

    def signed_in(self, account):
        """The mark stays when Claude Code signs the account out, which deletes the credential file and the config's
        sign-in keys, or leaves only the sign-ins to MCP servers in that file; a config with nothing in it tells
        nothing.
        """
        if account == "default":
            return True
        if not os.path.exists(os.path.join(self.at(account), MARK)):
            return False
        return (
            (not load_obj(self.config(account)) and not os.path.lexists(self.credential_file(account)))
            or self.in_file(account)
            or self.api_key(account) is not None
            or (sys.platform == "darwin" and bool(self.recorded(account)))
        )

    def name(self, account):
        return self.label(account) or self.email(account) or account

    def matches(self, query):
        query = squash(query).casefold()
        if not query:
            return []
        ids = self.ids()
        return [account for account in ids if account.casefold() == query] or [
            account for account in ids if query in (self.name(account).casefold(), self.email(account).casefold())
        ]

    def resolve(self, query):
        found = self.matches(query)
        return found[0] if len(found) == 1 else None

    def ambiguous(self, query):
        found = self.matches(query)
        if len(found) < 2:
            return ""
        return f'"{query}" fits more than one account: {", ".join(found)}; give the id'

    def rename(self, query, new):
        """(exit code, the new name or why it was refused)"""
        asked = self.resolve(query)
        if asked is None:
            return 1, self.ambiguous(query) or f"no account {query}"
        # a folder of the shared login's Claude account has no row of its own: the star row carries the name, and the
        # folder's own label goes
        twins = self.shared_twins()
        account = "default" if asked in twins else asked
        new = squash(new)
        if not new or len(new) > 40 or new.casefold() in RESERVED or any(ord(c) < 32 for c in new):
            return 2, f'"{new}" cannot be a name (1-40 characters, not a command word)'
        if any(
            other not in (account, asked) and not (account == "default" and other in twins)
            for other in self.matches(new)
        ):
            return 2, f'"{new}" already names another account'
        labels = dict(self.labels())
        labels.pop(asked, None)
        labels[account] = new
        os.makedirs(self.state, exist_ok=True)
        tmp = self.at(".names.json.tmp")
        write_labels(tmp, labels.items())
        rt.replace(tmp, self.names_path())
        return 0, new

    def new_id(self):
        unfinished = self.unfinished()
        n = 1
        while os.path.lexists(self.at(f"account-{n}")) or f"account-{n}" in unfinished:
            n += 1
        return f"account-{n}"

    def make_id(self):
        """`new_id` with its folder: two sign-ins at the same time never share one."""
        swap.private_folder(self.state)
        while True:
            account = self.new_id()
            try:
                swap.new_folder(self.at(account))
                return account
            except FileExistsError:
                pass

    def settle(self, account, named=None):
        """One Claude account keeps one folder: a login just made for the account of another folder moves there. For the
        shared login's account the answer is `default`, and the folder stays until `adopt` moves its login. A login of
        no other folder goes into the account `named` when that one holds none.
        """
        self.outside()
        if named is not None and (named in ("default", account) or named not in self.ids()):
            raise OSError(f"no account {named}")
        with self.swap_lock() as lock:
            return self.settled(account, named, lock)

    def settled(self, account, named, lock):
        # while a change stays unfinished no login moves, but a new account still gets its id
        blocked = None
        try:
            self.finish(lock)
        except OSError as error:
            blocked = error

        def renew(keep):
            if blocked is not None:
                raise blocked
            self.renew_folder(account, keep, lock)
            return keep

        def holds(one):
            return self.in_file(one) or self.api_key(one) is not None

        if named is not None and holds(named):
            named = None
        if self.same_login(account, "default"):
            return "default"
        if not account.startswith("account-"):
            return account
        if blocked is not None and account in self.unfinished():
            raise blocked
        twins = [o for o in self.ids() if o not in ("default", account) and self.same_login(o, account)]
        # a keychain keeps a login for the path of its folder: moved or deleted, the folder leaves it out of reach
        if not holds(account):
            own = self.keeper(twins) if twins else named
            if not own:
                warn(f"the login is in no credential file, so the account keeps the folder {account}")
                return account
            name = self.name(own)
            raise OSError(
                f"the login in {account} is in no credential file (a keychain keeps it for that folder), so it cannot "
                f"move to {name}. Nothing was changed. Sign {name} in inside it: ai-dev-team --account \"{name}\", "
                "then /login"
            )
        # an earlier sign-in that was stopped halfway may have left an `account-<n>` beside the real folder
        left = [
            t for t in twins if t.startswith("account-") and self.label(t) is None and self.default() != t
        ]
        own = [t for t in twins if t not in left]
        if named is not None and not any(t != named and (named not in own or holds(t)) for t in own):
            return renew(named)
        if twins:
            return renew(self.keeper(own or left))
        candidate = self.free_id(self.email(account), account)
        if candidate is None:
            return account
        swap.go_on(lock)
        folder = self.at(candidate)
        # on Unix a rename replaces an empty folder; made here first, the one replaced is ours
        unix = os.name != "nt"
        if unix:
            swap.new_folder(folder)
        try:
            os.rename(self.at(account), folder)
        except OSError:
            if unix:
                with contextlib.suppress(OSError):
                    os.rmdir(folder)
            raise
        labels = dict(self.labels())
        if account in labels:
            labels[candidate] = labels.pop(account)
            write_labels(self.names_path(), labels.items())
        return candidate

    def free_id(self, email, account):
        """A folder id for the account made from its e-mail, which no other account has as id or name; None when the
        e-mail makes none.
        """
        base = re.sub(r"[^A-Za-z0-9_.-]+", "-", email.partition("@")[0]).strip(".-_")[:28]
        if not id_ok(base) or base == account:
            return None
        # an id wins over a name in `resolve`, and macOS and Windows take two ids that differ in case for one folder
        taken = {one.casefold() for one in self.ids()}
        taken |= {label.casefold() for one, label in self.labels() if one != account}
        candidate, n = base, 2
        while candidate.casefold() in taken or os.path.lexists(self.at(candidate)):
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    def keeper(self, ids):
        """Of several folders of one Claude account, the one to keep: the default, then a named one, a signed-in one, an
        id without a -<n> suffix, then the one a session used last.
        """
        labels, default = dict(self.labels()), self.default()
        return max(
            ids,
            key=lambda a: (a == default, a in labels, self.signed_in(a), not numbered(a), at_of(self.note(a))),
            default="",
        )

    def identity(self, account):
        """What tells one login from another: its account and organization when known, else its e-mail; '' when neither
        is (one e-mail can sign in to two organizations, each with its own quota).
        """
        key = self.login_key(account)
        if key:
            return key
        email = self.email(account).lower()
        return f"mail:{email}" if email else ""

    def same_login(self, a, b):
        """By account and organization when both are known, else by e-mail."""
        key, other = self.login_key(a), self.login_key(b)
        if key and other:
            return key == other
        email = self.email(a).lower()
        return bool(email) and email == self.email(b).lower()

    def shared_twins(self):
        """Folders signed in to the login of the shared login: they only repeat it. The config still names a login the
        shared folder signed out of, and then such a folder holds the only copy.
        """
        return [a for a in self.ids()[1:] if self.same_login(a, "default") and self.repeats(a, "default")]

    def shared_group(self):
        """The shared login and the folders of its Claude account, which share one quota: those that only repeat it and
        those with a later login of it. A folder whose login the shared one cannot stand for is not among them.
        """
        return ["default", *self.shared_twins(), *(a for a in self.ids() if self.holds_later(a))]

    def extras(self):
        """What `tidy` lists: (id, reason)"""

        def reason(keep):
            if keep is None:
                return "never signed in"
            return f"same Claude account as {'the shared login' if keep == 'default' else keep}"

        return [(account, reason(keep)) for account, keep in self.doubles()]

    def doubles(self):
        """Folders that only repeat another (same Claude account, the shared login's included) or were never signed in:
        (id, the folder that holds its login too; None: it never held one)
        """
        twins = self.shared_twins()
        found = [(account, "default") for account in twins]
        groups = {}
        for account in self.ids()[1:]:
            if account in twins:
                continue
            if self.never_signed_in(account):
                found.append((account, None))
            elif self.email(account):
                groups.setdefault(self.identity(account), []).append(account)
        for ids in groups.values():
            if len(ids) > 1:
                keep = self.keeper(ids)
                found.extend((o, keep) for o in ids if o != keep and self.repeats(o, keep))
        return found

    def never_signed_in(self, account):
        """No mark, no account named, and no file of a sign-in that lost its mark or of one to an MCP server."""
        return (
            not self.signed_in(account)
            and not self.email(account)
            and not os.path.lexists(self.credential_file(account))
            and self.api_key(account) is None
        )

    def remove_extra(self, account):
        """What `tidy` calls once its question is answered, which may be long after its list was made: the folder goes
        only while it is still on that list.
        """

        def rule():
            doubles = dict(self.doubles())
            if account not in doubles:
                return None
            keep = doubles[account]
            if keep is None:
                return lambda: self.never_signed_in(account)
            return lambda: self.repeats(account, keep)

        other = "its folder no longer only repeats another login (ai-dev-team list shows what it holds)"
        return self.remove_while(account, other, rule)

    def remove_dropped(self, account, place):
        """What `login` calls at a "no" or a stop, which may be long after its sign-in: the new folder goes only while
        the shared folder holds a login of the same Claude account, or when it holds none itself. `place` is where the
        launcher found the shared login, since a keychain is nothing to see here.
        """
        spare = False

        def goes():
            nonlocal spare
            key = self.login_key("default")
            shared = place == "keychain" or self.shared_login() in ("file", "key")
            if shared and key and key == self.login_key(account):
                spare = True
                return True
            # a config that names an account may stand for a login in a keychain
            return (
                self.read_login(account) == (True, None)
                and self.api_key(account) is None
                and not self.recorded(account)
            )

        done = self.remove_while(account, "it may hold the only login of its Claude account", lambda: goes)
        if done == 0 and spare:
            print("ai-dev-team: the new login was dropped, plain claude keeps the login it had")
        return done

    def remove_while(self, account, other, rule):
        """Removes the folder under the swap lock, so no change of the default account moves a login into it meanwhile.
        `rule` gives what must hold right before, asked again once the credential file is out; None: the folder stays.
        """

        def kept(reason):
            return OSError(f"{account} was not removed: {reason}")

        try:
            lock = self.swap_lock()
        except OSError as error:
            raise kept(why(error)) from None
        with lock:
            if account in self.unfinished():
                raise kept(UNFINISHED)
            if account == "default" or account not in self.ids():
                raise kept("there is no such account folder (ai-dev-team list shows the accounts)")
            goes = rule()
            if goes is None:
                raise kept(other)
            try:
                # a linked folder is unlinked whole: its credential file is never taken out through the link
                if sys_.is_link(self.at(account)):
                    swap.go_on(lock)
                    gone = goes()
                else:
                    gone = self.emptied_while(account, lock, goes)
            except OSError as error:
                raise kept(why(error)) from None
            if not gone:
                raise kept(other)
            return self.remove(account)

    def remove(self, account):
        if account == "default" or account not in self.ids():
            return 1
        folder = self.at(account)
        if sys_.is_link(folder):
            sys_.unlink_link(folder)
        else:
            # the mark first: `tidy` offers what a stopped deletion leaves only when it does not count as signed in
            swap.remove_if_there(os.path.join(folder, MARK))
            sys_.remove_folder(folder)
        self.forget(account)
        return 0

    def forget(self, account):
        """What is kept beside a folder that is gone: its quota note, name, last switch and default mark."""
        if self.read_trimmed(".default") == account:
            self.set_default("default")
        self.edit_tried(lambda tried: tried.pop(account, None))
        swap.remove_if_there(self.note_path(account))
        labels = dict(self.labels())
        if labels.pop(account, None) is not None:
            write_json(self.names_path(), labels)

    def show(self):
        """What `ai-dev-team list` shows: the id beside a name more than one account carries; a folder of the shared
        login's Claude account is no row of its own, the star row names it.
        """
        twins = self.shared_twins()
        ids = [account for account in self.ids() if account not in twins]
        names = [self.name(account) for account in ids]
        default, now = self.default(), clock.now_ms()
        lines = []
        for account, name in zip(ids, names):
            email = self.email(account)
            line = name
            if email and email != name:
                line += f" ({email})"
            if names.count(name) > 1:
                line += f" [{account}]"
            if account == "default":
                line += " \u2b50, the shared login"
                if len(twins) == 1:
                    line += f", also in folder {twins[0]} (ai-dev-team tidy removes it)"
                elif twins:
                    line += f", also in folders {', '.join(twins)} (ai-dev-team tidy removes them)"
            if account == default or (account == "default" and default in twins):
                line += ", the default"
            if not self.signed_in(account):
                line += ", not signed in"
            elif self.merges(account):
                line += ", a later login of the shared login's account (ai-dev-team default moves it there)"
            # the star row shows the newest note of the shared login and its folders: they share one quota
            sources = [account, *twins] if account == "default" else [account]
            lines.append(line + quota_text(newest(map(self.note, sources)), email, now))
        return lines


def home_dir():
    return os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", "~")


def config_key(path):
    """A folder as Claude Code keys it in its config: forward slashes on Windows too."""
    return path.replace("\\", "/") if os.name == "nt" else path


def merge_shared(folder, shared):
    """Before the launcher links an account folder: the shared folders exist, and a real folder Claude Code made in the
    account folder while the shared one was missing is merged into the shared one, so the launcher links it now.
    """
    for name in SHARED_FOLDERS:
        with contextlib.suppress(OSError):
            os.makedirs(os.path.join(shared, name), exist_ok=True)
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        source, target = os.path.join(folder, name), os.path.join(shared, name)
        if (
            name in KEEP_APART
            or name.startswith(".claude.json")
            or sys_.is_link(source)
            or not os.path.isdir(source)
            or not os.path.isdir(target)
        ):
            continue
        try:
            sys_.merge_into(source, target)
        except OSError as error:
            warn(f"could not merge {source} into {target}: {why(error)}")


def copy_config(src, dst):
    data = load_obj(src)
    for key in SIGN_IN_KEYS:
        data.pop(key, None)
    sys_.write_private(dst, dumps(data, 2, True), True)


def other_login(note, email):
    """The note names another e-mail than the account's."""
    return str(note.get("email")).lower() != email.lower()


def quota_text(note, email, now):
    """The quota shown after an account in a list: " | 5h 42% (reset clock) | 7d 12% | Fable 30%", with the note's age
    past an hour, or "quota unknown" when the note is missing, empty or belongs to another e-mail.
    """
    unknown = " \u2502 quota unknown"
    if not note.get("email") or other_login(note, email):
        return unknown
    by_kind = {window["kind"]: window for window in windows(note) if isinstance(window.get("kind"), str)}
    parts = []
    for kind, short in QUOTA_SHORT:
        window = by_kind.get(kind)
        if window is None:
            continue
        resets = resets_of(window)
        if resets is not None and resets <= now:
            parts.append(f"{short} 0%")
            continue
        raw = float_or_zero(window.get("pct"))
        if raw is None or not math.isfinite(raw):
            continue
        percent = min(max(math.floor(raw + 0.5), 0), 100)
        reset = clock.reset_clock(resets, now)
        parts.append(f"{short} {percent}% \u23f3{reset}" if reset else f"{short} {percent}%")
    if not parts:
        return unknown
    line = " \u2502 " + " \u00b7 ".join(parts)
    at = number(note.get("at"))
    if at is not None and now - at > HOUR_MS:
        hours = math.floor((now - at) / HOUR_MS)
        line += f" (as of {hours // 24}d ago)" if hours > 48 else f" (as of {hours}h ago)"
    return line


def running(window, now):
    resets = resets_of(window)
    return resets is None or resets > now


def spent(accounts, account, now):
    """The highest share of a quota window still running on the account's note; None while one is spent."""
    note, email = accounts.note(account), accounts.email(account)
    if note.get("email") and email and other_login(note, email):
        return 0.0
    worst = 0.0
    for window in windows(note):
        if running(window, now):
            percent = float_or_zero(window.get("pct")) or 0.0
            if percent >= SPENT:
                return None
            worst = max(worst, percent)
    return worst


def window_load(accounts, account, now):
    """The highest share of the account's 5h and 7d windows still running; 0 when its note is another login's or
    missing.
    """
    note, email = accounts.note(account), accounts.email(account)
    if not note.get("email") or not email or other_login(note, email):
        return 0.0
    worst = 0.0
    for window in windows(note):
        if window.get("kind") in START_KINDS and running(window, now):
            worst = max(worst, float_or_zero(window.get("pct")) or 0.0)
    return worst


def ranked_others(accounts, account, now, skip, limit):
    """The signed-in accounts to move to from <account>, best first: the same company, a current quota note, the most
    quota left; skip(other) and a load at or past `limit` rule one out. Folders of one Claude account share one quota,
    so only the best ranked is kept, and one with a later login than the shared one stands for both.
    """
    found = []
    company, shared = accounts.company(account), accounts.shared_group()
    for other in accounts.ids():
        # another folder signed in to the same login shares its quota: moving there gains nothing (one e-mail in
        # another organization has a quota of its own)
        if (
            other == account
            or not accounts.signed_in(other)
            or skip(other)
            or accounts.same_login(other, account)
        ):
            continue
        # the shared login and its folders are one login
        identity = "shared" if other in shared else accounts.identity(other)
        used = spent(accounts, other, now)
        if used is None or (limit is not None and window_load(accounts, other, now) >= limit):
            continue
        # a note no session refreshed lately (a signed-out or unused login) shows an old or no figure: it ranks after
        # every account whose figure is current, so a working login is never passed over for a guess
        at = number(accounts.note(other).get("at"))
        stale = at is None or not now - at < FRESH_MS
        # an account of the same company comes first; another company's only when none of those can take over
        foreign = not company or accounts.company(other) != company
        found.append(((foreign, stale, used), other, identity))
    found.sort(key=lambda row: row[0])
    later = next((other for _, other, _ in found if accounts.holds_later(other)), None)
    seen, ranked = set(), []
    for _, other, identity in found:
        if identity and identity in seen:
            continue
        seen.add(identity)
        ranked.append(later if later is not None and identity == "shared" else other)
    return ranked


def pick(accounts, account, now, first):
    """The automatic switch after a usage limit or a failed sign-in: the best of `ranked_others` not left within
    RETRY_MS; None when switching is off, AUTO_MAX switches this hour are done, or every other account is spent.
    """
    path = accounts.at(".auto.json")
    auto = load_obj(path)
    if auto.get("enabled") is False:
        return None
    tried = obj(auto.get("tried")) or {}
    switches = auto.get("switches")
    switches = [
        at
        for at in (switches if isinstance(switches, list) else [])
        if number(at) is not None and now - number(at) < HOUR_MS
    ]
    if len(switches) >= AUTO_MAX:
        return None

    def skip(other):
        return now - (float_or_zero(tried.get(other)) or 0.0) < RETRY_MS

    best = next(iter(ranked_others(accounts, account, now, skip, None)), None)
    # the watcher asks again every minute: a stamp or note renewed each time would never age
    if best is None and not first:
        return None
    tried[account] = float(now)
    note = accounts.note(account)
    if note:
        note["windows"] = windows(note)
        for window in note["windows"]:
            if window.get("kind") == "five_hour":
                percent = float_or_zero(window.get("pct")) or 0.0
                # JSON has no infinity
                window["pct"] = None if percent == math.inf else percent if percent >= 100 else 100
        with contextlib.suppress(OSError):
            write_json(accounts.note_path(account), note)
    if best is not None:
        switches.append(float(now))
    with contextlib.suppress(OSError):
        write_json(path, {"enabled": True, "tried": tried, "switches": switches})
    return best


def start_offer(accounts, account, now):
    """What a fresh start offers when the account it would run is nearly spent: (own quota, [(id, name, quota), ...]
    best first), or None when the account has room or no other one does.
    """
    if window_load(accounts, account, now) < NEAR:
        return None
    others = ranked_others(accounts, account, now, lambda _other: False, NEAR)
    if not others:
        return None
    shared = accounts.shared_group()
    rows = []
    for other in others:
        note, star = accounts.note(other), ""
        if other in shared:
            # a folder that only repeats the shared login is offered as the shared login; either way the newest note
            # of them all is shown
            note = newest(map(accounts.note, shared))
            if not accounts.holds_later(other):
                other, star = "default", " \u2b50"
        rows.append((other, accounts.name(other) + star, quota_text(note, accounts.email(other), now)))
    return quota_text(accounts.note(account), accounts.email(account), now), rows


def near_limit(accounts, account, now):
    """The account's own quota note shows a window at NEAR or past it that has not reset yet."""
    return any(
        (float_or_zero(window.get("pct")) or 0.0) >= NEAR and running(window, now)
        for window in windows(accounts.note(account))
    )


def read_switch(path):
    data = load_obj(path)
    values = (data.get(key) for key in ("account", "session", "prompt", "mode"))
    return [squash(str(value)) if value else "" for value in values]


def plugin_version(installed, key):
    plugins = obj(load_obj(installed).get("plugins")) or {}
    entries = plugins.get(key)
    first = entries[0] if isinstance(entries, list) and entries else None
    return [str(first["version"])] if isinstance(first, dict) and "version" in first else []


def fields(*values):
    return "\x1f".join(values)


def tell(message):
    """A text of its own on stderr, without the prefix of `warn`."""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        sys.stderr.write(message)


def usage():
    tell(USAGE)
    return 64


def process_id(digits):
    return int(digits) if re.fullmatch(r"[+-]?[0-9]{1,18}", digits) else 0


# What a command gives back: its exit code, or the lines it prints with exit code 0.


def _shared_login(accounts, _args):
    accounts.outside()
    return [accounts.shared_login()]


def _default_offers(accounts, args):
    return [fields(a, accounts.name(a), accounts.email(a)) for a in accounts.offers(args[0])]


def _default_check(accounts, args):
    moves, sessions = accounts.can_adopt(args[0], args[1])
    return ["move" if moves else "keep", *sessions]


def _recover(accounts, _args):
    return [accounts.name("default")] if accounts.recover() else []


def _absorb(accounts, _args):
    accounts.absorb_signed_in()
    return 0


def _release(accounts, args):
    accounts.drop_run(process_id(args[0]))
    return 0


def _resolve(accounts, args):
    query = " ".join(args)
    found = accounts.resolve(query)
    if found is not None:
        return [found]
    clash = accounts.ambiguous(query)
    if not clash:
        return 1
    warn(clash)
    return 2


def _list(accounts, _args):
    default, twins = accounts.default(), accounts.shared_twins()

    def yes(value):
        return "yes" if value else "no"

    return [
        fields(a, accounts.name(a), accounts.email(a), yes(accounts.signed_in(a)), yes(a == default))
        for a in accounts.ids()
        if a not in twins
    ]


def _start_offer(accounts, args):
    offer = start_offer(accounts, args[0], clock.now_ms())
    if offer is None:
        return []
    own, rows = offer
    return [squash(own), *(fields(*map(squash, row)) for row in rows)]


def _rename(accounts, args):
    code, message = accounts.rename(args[0], " ".join(args[1:]))
    if code == 0:
        return [message]
    tell(f"{message}\n")
    return code


def _merge_shared(_accounts, args):
    merge_shared(args[0], args[1])
    return 0


def _copy_config(_accounts, args):
    copy_config(args[0], args[1])
    return 0


def _approve_moves(accounts, args):
    accounts.approve_moves(args[0], args[1] if len(args) > 1 else None)
    return 0


def _extras(accounts, _args):
    unfinished = accounts.unfinished()
    return [fields(a, accounts.name(a), reason) for a, reason in accounts.extras() if a not in unfinished]


def _remove(accounts, args):
    if len(args) == 2 and args[1] == "extra":
        return accounts.remove_extra(args[0])
    if len(args) == 3 and args[1] == "dropped":
        return accounts.remove_dropped(args[0], args[2])
    if len(args) != 1:
        return usage()
    if args[0] in accounts.unfinished():
        raise OSError(UNFINISHED)
    return accounts.remove(args[0])


def _watch_limit(accounts, args):
    account, switch, cwd, shared, since = args[:5]
    launcher = args[5] if len(args) > 5 else ""
    started = rt.parse_float(since)
    if started is None:
        warn(f"could not convert string to float: '{since}'")
        return 1
    return watch.watch_limit(
        accounts,
        watch.Watch(
            account=account,
            switch=switch,
            cwd=cwd,
            shared=shared,
            since=started,
            launcher=process_id(launcher) if re.fullmatch(r"[0-9]+", launcher) else None,
        ),
    )


ANY = math.inf
# command: (the least and the most arguments it takes, what it does)
COMMANDS = {
    "shared-login": (0, ANY, _shared_login),
    "default-offers": (1, 1, _default_offers),
    "default-check": (2, 2, _default_check),
    "adopt": (1, 1, lambda accounts, args: [accounts.adopt(args[0])]),
    "recover": (0, ANY, _recover),
    "absorb": (0, ANY, _absorb),
    "hold": (2, 2, lambda accounts, args: [accounts.hold(args[0], process_id(args[1]))]),
    "release": (1, 1, _release),
    "resolve": (0, ANY, _resolve),
    "list": (0, ANY, _list),
    "default": (0, ANY, lambda accounts, _args: [accounts.default()]),
    "set-default": (1, 1, lambda accounts, args: accounts.set_default(args[0])),
    "last": (0, ANY, lambda accounts, _args: [accounts.last()]),
    "set-last": (1, 1, lambda accounts, args: accounts.set_last(args[0])),
    "start-offer": (1, 1, _start_offer),
    "name": (1, ANY, lambda accounts, args: [accounts.name(args[0])]),
    "rename": (2, ANY, _rename),
    "new-id": (0, ANY, lambda accounts, _args: [accounts.make_id()]),
    "settle": (1, ANY, lambda accounts, args: [accounts.settle(*args[:2])]),
    "merge-shared": (2, 2, _merge_shared),
    "copy-config": (2, 2, _copy_config),
    # a launcher started before an update passes a third argument
    "approve-moves": (1, ANY, _approve_moves),
    "show": (0, ANY, lambda accounts, _args: accounts.show()),
    "extras": (0, ANY, _extras),
    "remove": (0, ANY, _remove),
    "watch-limit": (5, 6, _watch_limit),
    "read-switch": (1, ANY, lambda _accounts, args: read_switch(args[0])),
    "plugin-version": (2, 2, lambda _accounts, args: plugin_version(args[0], args[1])),
}


def answer(accounts, command, args):
    # in a shell inside a session the account's own folder counts as the shared one, and its login as repeated there
    if command in ("extras", "remove"):
        accounts.outside()
    # these name or delete account folders: one of an unfinished change may hold the only copy of a login
    if command in ("extras", "remove", "rename"):
        with contextlib.suppress(OSError):
            accounts.recover()
    if command == "extras":
        accounts.sweep()
    least, most, act = COMMANDS.get(command, (0, -1, None))
    return act(accounts, args) if least <= len(args) <= most else usage()


def run(argv):
    if len(argv) < 3:
        return usage()
    state, shared_global, command, *args = argv
    shared = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home_dir(), ".claude")
    try:
        result = answer(Accounts(state, shared_global, shared), command, args)
    except OSError as error:
        warn(why(error))
        return 1
    if isinstance(result, int):
        return result
    for line in result:
        print(line)
    return 0
