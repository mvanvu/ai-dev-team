"""Account names for the ai-dev-team launchers (scripts/ai-dev-team, scripts/ai-dev-team.ps1).

An account is a folder under the accounts state folder; its id is the folder name, `default` is the shared login.
What the user sees and types is its name: the label set with `rename`, else the e-mail of the Claude account its
credential belongs to, else the id. Every command takes an id, a name or an e-mail. Labels live in
`<state>/.names.json`. The account the launcher starts when no `--account` is given is the last one it ran (the id in
`<state>/.last`), else the default one (`<state>/.default`), else the shared login.

An account's identity is its credential's, never the `oauthAccount` its `.claude.json` records: that record is only
written at a sign-in, so a credential replaced later (another `/login`, a session that saved an older copy of the
config) leaves it naming another account. The credential file carries the account and organization ids (only those
are read here); the e-mail comes from the account's quota note, which the hooks module writes from the profile API
with the session's own credential. `oauthAccount` is used only while its account id is the credential's, or when the
credential cannot be read (a keychain).

usage: team-accounts.py <state> <shared global config> <command> [args]
  resolve <query>             print the id, exit 1 when none matches, 2 when the name or e-mail fits several
  list                        one line per account: id, name, e-mail, signed-in, default (separated by \x1f: a tab
                              would fold an empty field away in a shell read); a folder of the shared login's Claude
                              account is left out
  default                     print the id of the default account
  set-default <id>            make <id> the default account (`default`: the shared login) and the one started next
  last                        print the id of the account started when no --account is given: the last one run while
                              its folder is there and signed in, else the default one
  set-last <id>               record <id> as the account run last
  start-offer <id>            at a fresh start: when a 5h or 7d window of <id> runs at NEAR or past it and other
                              signed-in accounts have room, print <id>'s quota, then one line per such account, best
                              first: id, name, quota (\x1f-separated); nothing otherwise
  name <id>                   print the name
  rename <query> <new name>   set the label (exit 1: no such account, 2: name taken or not allowed)
  new-id                      a free id for an account being signed in
  settle <id>                 after a sign-in: move the folder to an id made from the e-mail, or into the place of
                              the folder that already holds that Claude account; print the final id (`default`, the
                              folder removed, when it is the shared login's Claude account)
  show                        the lines `ai-dev-team list` prints
  extras                      folders to tidy away (another folder of the same Claude account, the shared login's
                              included, or never signed in): id, name, reason
  remove <id>                 delete an account folder (links removed, never followed), its quota note and name
  copy-config <src> <dst>     write the global config without its sign-in
  merge-shared <folder> <shared Claude folder>
                              make the shared folders Claude Code fills, and merge a real folder of the account folder
                              into the shared one of the same name, so the launcher links it
  read-switch <file>          print the switch request's account, session, prompt and mode, one per line
  approve-moves <id> [folder] [<left id>]
                              let a session another of the accounts started go on in <id> without Claude Code asking;
                              on a restart from <left id>, copy that account's trust of the folder (default: the
                              current one), so no dialog stops it; a first start (no <left id>) never grants trust
  watch-limit <id> <switch file> <cwd> <shared Claude folder> <since ms> [<launcher pid>]
                              run beside the session the launcher started (until it is stopped or the launcher is
                              gone): when a turn of that
                              session ends on a usage limit or a failed sign-in, pick the signed-in account with the
                              most quota left (the same company's first, a current quota note before a stale one) and write the
                              switch request; the launcher then resumes the conversation on it
"""
import glob
import json
import math
import os
import re
import sys
import time

ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$')
MARK = '.team-signed-in'
RESERVED = {'list', 'auto', 'cancel', 'setup', 'rename', 'login', 'remove', 'help'}
SIGN_IN_KEYS = ('oauthAccount', 'primaryApiKey', 'customApiKeyResponses')
SPENT = 95  # a quota window at or past this percent counts as spent
AUTO_MAX = 4  # automatic switches per hour
RETRY_MS = 60 * 60 * 1000  # an account an automatic switch left is not picked again within this
LIMIT_TEXT = re.compile(r'limit', re.I)
NEAR = 90  # with a stalled API error, a quota window this full counts as the limit
STALL_S = 120  # how long a session stays silent after an API error before that error counts as the limit
SCRIPT = os.path.abspath(__file__)  # a watcher restarts itself on this file's new code after a plugin update
FRESH_MS = 30 * 60 * 1000  # a quota note older than this (no session of the account refreshes it) is a guess
# API errors that end every turn of the account until someone signs in again: the account cannot go on
SIGN_IN_ERRORS = {'authentication_failed', 'oauth_org_not_allowed', 'account_on_hold', 'verification_required',
                  'billing_error'}
STOPPED = ('Every agent and background task of the previous process was stopped. If any was running, first record '
           'where it stood (in an open dev-team run: one line in decisions.md and the board rows of the interrupted '
           'tasks), then start it again.')
CONTINUE = f'The account was switched after a usage limit. {STOPPED} Then continue the work where it stopped.'
SIGNED_OUT = (f'The account was switched because its sign-in failed. {STOPPED} Then continue the work where it '
              'stopped, and tell the user in one line that the left account needs /login.')


def load_json(path, fallback):
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, type(fallback)) else fallback
    except (OSError, ValueError):
        return fallback


class Accounts:
    def __init__(self, state, shared_global):
        self.state = state
        self.shared_global = shared_global
        self.names_path = os.path.join(state, '.names.json')
        self.default_path = os.path.join(state, '.default')
        self.last_path = os.path.join(state, '.last')

    def ids(self):
        found = ['default']
        try:
            entries = sorted(os.listdir(self.state))
        except OSError:
            entries = []
        found += [e for e in entries if ID_RE.match(e) and e != 'default' and os.path.isdir(os.path.join(self.state, e))]
        return found

    # a default whose folder was removed falls back to the shared login
    def default(self):
        try:
            with open(self.default_path, encoding='utf-8') as fh:
                account = fh.read().strip()
        except OSError:
            return 'default'
        return account if account in self.ids() else 'default'

    # the account run last; the default one when none was recorded, or its folder was removed or signed out
    def last(self):
        try:
            with open(self.last_path, encoding='utf-8') as fh:
                account = fh.read().strip()
        except OSError:
            return self.default()
        return account if account in self.ids() and self.signed_in(account) else self.default()

    def set_last(self, account):
        if account not in self.ids():
            return 1
        os.makedirs(self.state, exist_ok=True)
        tmp = f'{self.last_path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(account + '\n')
        os.replace(tmp, self.last_path)
        return 0

    def set_default(self, account):
        if account not in self.ids():
            return 1
        # a newly picked default is the account the next start runs
        self.set_last(account)
        if account == 'default':
            try:
                os.remove(self.default_path)
            except FileNotFoundError:
                pass
            return 0
        os.makedirs(self.state, exist_ok=True)
        tmp = self.default_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(account + '\n')
        os.replace(tmp, self.default_path)
        return 0

    def labels(self):
        return {k: v for k, v in load_json(self.names_path, {}).items() if isinstance(v, str)}

    def config(self, account):
        return self.shared_global if account == 'default' else os.path.join(self.state, account, '.claude.json')

    def credential_dir(self, account):
        if account != 'default':
            return os.path.join(self.state, account)
        return os.environ.get('CLAUDE_CONFIG_DIR') or os.path.join(os.path.expanduser('~'), '.claude')

    # (account id, organization id) of the login the account's credential holds; ('', '') when it cannot be read
    def credential(self, account):
        oauth = load_json(os.path.join(self.credential_dir(account), '.credentials.json'), {}).get('claudeAiOauth')
        oauth = oauth if isinstance(oauth, dict) else {}
        user, org = oauth.get('accountUuid'), oauth.get('organizationUuid')
        return (user, org) if isinstance(user, str) and isinstance(org, str) and user and org else ('', '')

    # the company the login works for: its organization id, else the domain of its e-mail; '' when neither is known
    def company(self, account):
        org = self.credential(account)[1] or self.recorded(account).get('organizationUuid')
        if isinstance(org, str) and org:
            return f'org:{org}'
        email = self.email(account)
        return f'domain:{email.rsplit("@", 1)[1].lower()}' if '@' in email else ''

    def recorded(self, account):
        found = load_json(self.config(account), {}).get('oauthAccount')
        return found if isinstance(found, dict) else {}

    def note(self, account):
        return load_json(os.path.join(self.state, '.quota', f'{account}.json'), {})

    def email(self, account):
        user = self.credential(account)[0]
        note, recorded = self.note(account), self.recorded(account)
        # a note is the profile API's answer for the credential; a note from before notes carried an id is kept
        email = note.get('email')
        if isinstance(email, str) and email and (not user or note.get('uuid') in (None, user)):
            return email
        email = recorded.get('emailAddress')
        if isinstance(email, str) and email and (not user or recorded.get('accountUuid') == user):
            return email
        return ''

    # Claude Code's own name for a login, as its `approvedAccountMoves` keys spell it
    def login_key(self, account):
        user, org = self.credential(account)
        if not user:
            recorded = self.recorded(account)
            user, org = recorded.get('accountUuid'), recorded.get('organizationUuid')
        return f'login:{user}:{org}' if isinstance(user, str) and isinstance(org, str) and user and org else ''

    # a switch resumes a session another of the user's logins started, and Claude Code asks before it goes on under
    # the new login; no one answers while the user is away, so the "don't ask again" choice is recorded for every pair
    # of the accounts the user signed in (the user chose this, knowing each organization's admins may read what moves)
    def approve_moves(self, account, folder=None, left=None):
        """Before the launcher starts Claude Code on the account: no account-move question may stop a switched session
        that no one watches. On a restart from the account `left`, the folder's trust is copied from that account's
        config when it trusted the folder (or a parent), so no trust dialog stops it either; a first start never grants
        trust: Claude Code asks then, as it always does."""
        path = self.config(account)
        keys = sorted({key for key in map(self.login_key, self.ids()) if key})
        wanted = {f'{src}>{dst}' for src in keys for dst in keys if src != dst}
        folder = os.path.abspath(folder or os.getcwd())
        trusted = bool(left) and left != account and trusts(load_json(self.config(left), {}), folder)
        # Claude Code rewrites this config while it runs: write only when nothing changed it since it was read
        for _ in range(5):
            try:
                before = os.stat(path)
            except OSError:
                return
            data = load_json(path, {})
            if not data:
                return
            changed = False
            moves = data.get('approvedAccountMoves')
            moves = dict(moves) if isinstance(moves, dict) else {}
            if not all(moves.get(key) is True for key in wanted):
                moves.update({key: True for key in wanted})
                data['approvedAccountMoves'] = moves
                changed = True
            if trusted and not trusts(data, folder):
                projects = data.get('projects') if isinstance(data.get('projects'), dict) else {}
                key = config_key(folder)
                entry = projects.get(key) if isinstance(projects.get(key), dict) else {}
                projects[key] = dict(entry, hasTrustDialogAccepted=True)
                data['projects'] = projects
                changed = True
            if not changed:
                return
            tmp = f'{path}.team-{os.getpid()}'
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                json.dump(data, fh, indent=2)
            try:
                now = os.stat(path)
            except OSError:
                now = None
            if now is not None and (now.st_mtime_ns, now.st_size) == (before.st_mtime_ns, before.st_size):
                os.replace(tmp, path)
                return
            os.remove(tmp)
            time.sleep(0.2)

    def signed_in(self, account):
        return account == 'default' or os.path.exists(os.path.join(self.state, account, MARK))

    def name(self, account):
        return self.labels().get(account) or self.email(account) or account

    def matches(self, query):
        query = ' '.join(query.split()).casefold()
        if not query:
            return []
        ids = self.ids()
        exact = [account for account in ids if account.casefold() == query]
        if exact:
            return exact
        return [account for account in ids if query in {self.name(account).casefold(), self.email(account).casefold()}]

    def resolve(self, query):
        found = self.matches(query)
        return found[0] if len(found) == 1 else None

    def ambiguous(self, query):
        found = self.matches(query)
        if len(found) < 2:
            return ''
        return f'"{query}" fits more than one account: {", ".join(found)}; give the id'

    def rename(self, query, new):
        account = self.resolve(query)
        if not account:
            return 1, self.ambiguous(query) or f'no account {query}'
        # a folder of the shared login's Claude account has no row of its own: the star row carries the name, and the
        # folder's own label goes
        asked, twins = account, self.shared_twins()
        if account in twins:
            account = 'default'
        new = ' '.join(new.split())
        if not new or len(new) > 40 or new.casefold() in RESERVED or any(ord(c) < 32 for c in new):
            return 2, f'"{new}" cannot be a name (1-40 characters, not a command word)'
        if any(other not in (account, asked) and not (account == 'default' and other in twins) for other in self.matches(new)):
            return 2, f'"{new}" already names another account'
        labels = self.labels()
        labels.pop(asked, None)
        labels[account] = new
        os.makedirs(self.state, exist_ok=True)
        tmp = self.names_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(labels, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, self.names_path)
        return 0, new

    def new_id(self):
        taken = set(self.ids())
        n = 1
        while f'account-{n}' in taken:
            n += 1
        return f'account-{n}'

    # a folder signed in again to the Claude account another folder already holds takes that folder's place (its id,
    # name and default), so one Claude account keeps one folder; the shared login's account keeps none: the folder goes
    # and `default` is returned
    def settle(self, account):
        if self.same_login(account, 'default'):
            self.remove(account)
            return 'default'
        twins = [other for other in self.ids() if other not in ('default', account) and self.same_login(other, account)]
        if twins:
            keep = self.keeper(twins)
            remove_folder(os.path.join(self.state, keep))
            os.rename(os.path.join(self.state, account), os.path.join(self.state, keep))
            return keep
        local = self.email(account).split('@', 1)[0]
        base = re.sub(r'[^A-Za-z0-9_.-]+', '-', local).strip('.-_')[:28] or account
        if not ID_RE.match(base) or base == account:
            return account
        candidate, n = base, 2
        while candidate in self.ids():
            candidate, n = f'{base}-{n}', n + 1
        os.rename(os.path.join(self.state, account), os.path.join(self.state, candidate))
        labels = self.labels()
        if account in labels:
            labels[candidate] = labels.pop(account)
            with open(self.names_path, 'w', encoding='utf-8') as fh:
                json.dump(labels, fh, indent=2, ensure_ascii=False)
        return candidate


    # of several folders of one Claude account, the one to keep: the default, then a named one, a signed-in one, an id
    # without a -<n> suffix, then the one a session used last
    def keeper(self, ids):
        labels, default = self.labels(), self.default()
        def rank(account):
            at = self.note(account).get('at')
            return (account == default, account in labels, self.signed_in(account),
                    not re.search(r'-\d+$', account), at if isinstance(at, (int, float)) else 0)
        return max(ids, key=rank)

    # what tells one login from another: its account and organization when known, else its e-mail; '' when neither is
    # (one e-mail can sign in to two organizations, each with its own quota)
    def identity(self, account):
        key = self.login_key(account)
        if key:
            return key
        email = self.email(account).lower()
        return f'mail:{email}' if email else ''

    # whether two accounts hold the same login: by account and organization when both are known, else by e-mail
    def same_login(self, a, b):
        ka, kb = self.login_key(a), self.login_key(b)
        if ka and kb:
            return ka == kb
        email = self.email(a).lower()
        return bool(email) and email == self.email(b).lower()

    # folders signed in to the login of the shared login: they only repeat it
    def shared_twins(self):
        return [account for account in self.ids()[1:] if self.same_login(account, 'default')]

    # folders that only repeat another (same Claude account, the shared login's included) or were never signed in:
    # (id, reason)
    def extras(self):
        twins = self.shared_twins()
        found, groups = [(account, 'same Claude account as the shared login') for account in twins], {}
        for account in self.ids()[1:]:
            email = self.email(account).lower()
            if account in twins:
                continue
            if not self.signed_in(account) and not email:
                found.append((account, 'never signed in'))
            elif email:
                groups.setdefault(self.identity(account), []).append(account)
        for ids in groups.values():
            if len(ids) > 1:
                keep = self.keeper(ids)
                found += [(other, f'same Claude account as {keep}') for other in ids if other != keep]
        return found

    def remove(self, account):
        if account == 'default' or account not in self.ids():
            return 1
        if self.default() == account:
            self.set_default('default')
        remove_folder(os.path.join(self.state, account))
        try:
            os.remove(os.path.join(self.state, '.quota', f'{account}.json'))
        except FileNotFoundError:
            pass
        labels = self.labels()
        if labels.pop(account, None) is not None:
            write_json(self.names_path, labels)
        return 0

    # what `ai-dev-team list` shows: the id beside a name more than one account carries; a folder of the shared login's
    # Claude account is no row of its own, the star row names it
    def show(self):
        twins = self.shared_twins()
        ids = [account for account in self.ids() if account not in twins]
        names = {account: self.name(account) for account in ids}
        default = self.default()
        lines = []
        for account in ids:
            email = self.email(account)
            line = names[account]
            if email and email != line:
                line += f' ({email})'
            if list(names.values()).count(names[account]) > 1:
                line += f' [{account}]'
            if account == 'default':
                line += ' \u2b50, the shared login'
                if twins:
                    line += (f', also in folder {twins[0]} (ai-dev-team tidy removes it)' if len(twins) == 1
                             else f', also in folders {", ".join(twins)} (ai-dev-team tidy removes them)')
            if account == default or (account == 'default' and default in twins):
                line += ', the default'
            if not self.signed_in(account):
                line += ', not signed in'
            # the star row shows the newest note of the shared login and its folders: they share one quota
            note = max((self.note(a) for a in ([account] + twins if account == 'default' else [account])),
                       key=lambda n: n.get('at') if isinstance(n.get('at'), (int, float)) else 0)
            line += quota_text(note, email, time.time() * 1000)
            lines.append(line)
        return lines


# a folder as Claude Code keys it in its config: forward slashes on Windows too
def config_key(path):
    return path.replace('\\', '/') if os.name == 'nt' else path


# the config trusts the folder: Claude Code's trust of a folder covers the folders under it
def trusts(data, folder):
    projects = data.get('projects') if isinstance(data.get('projects'), dict) else {}
    path = os.path.abspath(folder)
    while True:
        for key in (path, config_key(path)):
            entry = projects.get(key)
            if isinstance(entry, dict) and entry.get('hasTrustDialogAccepted') is True:
                return True
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent


# a symbolic link or, on Windows, a junction (Python before 3.12 has no os.path.isjunction, and a junction is no
# symlink to it): such an entry is removed itself, never followed
def is_link(entry):
    if entry.is_symlink():
        return True
    if os.name != 'nt':
        return False
    import stat
    try:
        attributes = entry.stat(follow_symlinks=False).st_file_attributes
    except (OSError, AttributeError):
        return False
    return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def unlink_link(path):
    try:
        os.unlink(path)
    except (IsADirectoryError, PermissionError):
        os.rmdir(path)  # a junction, or a directory symlink on Windows


# an account folder holds links to the shared Claude folder (folders by junction on Windows): a link is removed
# itself, never followed, so nothing shared is deleted
def remove_folder(path):
    import shutil
    try:
        entries = list(os.scandir(path))
    except FileNotFoundError:
        return
    for entry in entries:
        if is_link(entry):
            unlink_link(entry.path)
        elif entry.is_dir(follow_symlinks=False):
            remove_folder(entry.path)
        else:
            try:
                os.remove(entry.path)
            except PermissionError:
                os.chmod(entry.path, 0o600)  # a read-only file on Windows
                os.remove(entry.path)
    os.rmdir(path)


# the shared folders Claude Code fills; made in the shared Claude folder before an account folder links to it, so a
# new machine (no ~/.claude/projects yet) never leaves Claude Code making a real one in the account folder
SHARED_FOLDERS = ('projects', 'sessions', 'todos', 'file-history', 'plans', 'shell-snapshots')
KEEP_APART = {'.credentials.json', '.claude.json', MARK}


# merge <src> into <dst>: what <dst> lacks moves over, the same content twice is dropped, a different file of the same
# name stays in <src> (named on stderr); True when <src> ended empty and was removed
def merge_into(src, dst):
    import filecmp
    import shutil
    whole = True
    for entry in list(os.scandir(src)):
        target = os.path.join(dst, entry.name)
        if not is_link(entry) and entry.is_dir(follow_symlinks=False) and os.path.isdir(target) \
                and not os.path.islink(target):
            whole = merge_into(entry.path, target) and whole
        elif not os.path.lexists(target):
            shutil.move(entry.path, target)
        elif entry.is_file(follow_symlinks=False) and os.path.isfile(target) and filecmp.cmp(entry.path, target, shallow=False):
            os.remove(entry.path)
        else:
            print(f'ai-dev-team: {entry.path} differs from {target}; left in place', file=sys.stderr)
            whole = False
    if whole:
        os.rmdir(src)
    return whole


# before the launcher links an account folder: the shared folders exist, and a real folder Claude Code made in the
# account folder while the shared one was missing is merged into the shared one, so the launcher links it now
def merge_shared(folder, shared):
    for name in SHARED_FOLDERS:
        try:
            os.makedirs(os.path.join(shared, name), exist_ok=True)
        except OSError:
            pass
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return 0
    for entry in entries:
        target = os.path.join(shared, entry.name)
        if entry.name in KEEP_APART or entry.name.startswith('.claude.json') or is_link(entry) \
                or not entry.is_dir(follow_symlinks=False) or not os.path.isdir(target):
            continue
        try:
            merge_into(entry.path, target)
        except OSError as error:
            print(f'ai-dev-team: could not merge {entry.path} into {target}: {error}', file=sys.stderr)
    return 0


def copy_config(src, dst):
    data = load_json(src, {})
    for key in SIGN_IN_KEYS:
        data.pop(key, None)
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2)


def write_json(path, data):
    tmp = f'{path}.team-{os.getpid()}'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def parse_ms(stamp):
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp() * 1000
    except (TypeError, ValueError):
        return None


QUOTA_SHORT = (('five_hour', '5h'), ('seven_day', '7d'), ('fable', 'Fable'))
WEEKDAYS = ('Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat')
MONTH_NAMES = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


# when a window resets, on the local clock: "3:40 PM", "tomorrow 9:00 AM", "Mon 9:00 AM", "Dec 17 9:00 AM"
def reset_clock(resets_ms, now):
    from datetime import datetime
    if resets_ms is None or resets_ms <= now:
        return ''
    at, cur = datetime.fromtimestamp(resets_ms / 1000), datetime.fromtimestamp(now / 1000)
    clock = f'{at.hour % 12 or 12}:{at.minute:02d} {"AM" if at.hour < 12 else "PM"}'
    days = (at.date() - cur.date()).days
    if days <= 0:
        return clock
    if days == 1:
        return f'tomorrow {clock}'
    if days < 7:
        return f'{WEEKDAYS[(at.weekday() + 1) % 7]} {clock}'
    return f'{MONTH_NAMES[at.month - 1]} {at.day} {clock}'


# the quota shown after an account in a list: " | 5h 42% (reset clock) | 7d 12% | Fable 30%", with the note's age past
# an hour, or "quota unknown" when the note is missing, empty or belongs to another e-mail
def quota_text(note, email, now):
    unknown = ' │ quota unknown'
    if not isinstance(note, dict) or not note.get('email') or str(note['email']).lower() != (email or '').lower():
        return unknown
    by_kind = {w.get('kind'): w for w in note.get('windows') or [] if isinstance(w, dict)}
    parts = []
    for kind, short in QUOTA_SHORT:
        window = by_kind.get(kind)
        if not window:
            continue
        resets = parse_ms(window.get('resetsAt'))
        if resets is not None and resets <= now:
            parts.append(f'{short} 0%')
            continue
        try:
            pct = max(0, min(100, math.floor(float(window.get("pct") or 0) + 0.5)))
        except (TypeError, ValueError):
            continue
        clock = reset_clock(resets, now)
        parts.append(f'{short} {pct}%' + (f' ⏳{clock}' if clock else ''))
    if not parts:
        return unknown
    text = ' │ ' + ' · '.join(parts)
    at = note.get('at')
    if isinstance(at, (int, float)) and now - at > 60 * 60 * 1000:
        hours = int((now - at) // (60 * 60 * 1000))
        text += f' (as of {hours // 24}d ago)' if hours > 48 else f' (as of {hours}h ago)'
    return text


# the highest share of a quota window still running on the account's note; None while one is spent
def spent(accounts, account, now):
    note = accounts.note(account)
    email = accounts.email(account)
    if note.get('email') and email and str(note['email']).lower() != email.lower():
        return 0
    worst = 0
    for window in note.get('windows') or []:
        if not isinstance(window, dict):
            continue
        resets = parse_ms(window.get('resetsAt'))
        running = resets is None or resets > now
        pct = float(window.get('pct') or 0)
        if pct >= SPENT and running:
            return None
        if running:
            worst = max(worst, pct)
    return worst


# the automatic switch after a usage limit or a failed sign-in: the signed-in account (not this one, not left within
# RETRY_MS) of the same company first, then the one whose quota note is current, then the one with the most quota left; None when switching is off, AUTO_MAX switches this hour are done, or every other account is spent
def pick(accounts, account, now):
    path = os.path.join(accounts.state, '.auto.json')
    auto = load_json(path, {})
    if auto.get('enabled') is False:
        return None
    tried = auto.get('tried') if isinstance(auto.get('tried'), dict) else {}
    switches = [t for t in auto.get('switches') or [] if isinstance(t, (int, float)) and now - t < 3_600_000]
    if len(switches) >= AUTO_MAX:
        return None
    tried[account] = now
    note_path = os.path.join(accounts.state, '.quota', f'{account}.json')
    note = load_json(note_path, {})
    if note:
        windows = [w for w in note.get('windows') or [] if isinstance(w, dict)]
        note['windows'] = [dict(w, pct=max(float(w.get('pct') or 0), 100)) if w.get('kind') == 'five_hour' else w
                           for w in windows]
        try:
            write_json(note_path, note)
        except OSError:
            pass
    best = best_other(accounts, account, now, lambda other: now - float(tried.get(other) or 0) < RETRY_MS)
    if best:
        switches.append(now)
    try:
        write_json(path, {'enabled': True, 'tried': tried, 'switches': switches})
    except OSError:
        pass
    return best


# the signed-in accounts to move to from <account>, best first: the same company's first, then one whose quota note is
# current, then the one with the most quota left; skip(other) and a load at or past `limit` rule one out, and of
# several folders of one Claude account only the best ranked is kept (they share one quota)
def ranked_others(accounts, account, now, skip=lambda other: False, limit=None):
    found, seen = [], set()
    # another folder signed in to the same login shares its quota: moving there gains nothing (one e-mail in another
    # organization has a quota of its own)
    company = accounts.company(account)
    twins = accounts.shared_twins()
    for other in accounts.ids():
        if other == account or not accounts.signed_in(other) or skip(other):
            continue
        if accounts.same_login(other, account):
            continue
        # the shared login and its folders are one login
        identity = 'shared' if other == 'default' or other in twins else accounts.identity(other)
        load = spent(accounts, other, now)
        if load is None or (limit is not None and window_load(accounts, other, now) >= limit):
            continue
        # a note no session refreshed lately (a signed-out or unused login) shows an old or no figure: it ranks after
        # every account whose figure is current, so a working login is never passed over for a guess
        at = accounts.note(other).get('at')
        # an account of the same company comes first; another company's only when none of those can take over
        rank = (0 if company and accounts.company(other) == company else 1,
                0 if isinstance(at, (int, float)) and now - at < FRESH_MS else 1, load)
        found.append((rank, other, identity))
    ranked = []
    for _, other, identity in sorted(found, key=lambda item: item[0]):
        if identity and identity in seen:
            continue
        seen.add(identity)
        ranked.append(other)
    return ranked


# the signed-in account to move to from <account>, or None (see ranked_others)
def best_other(accounts, account, now, skip=lambda other: False, limit=None):
    ranked = ranked_others(accounts, account, now, skip, limit)
    return ranked[0] if ranked else None


START_KINDS = ('five_hour', 'seven_day')  # the windows a fresh start weighs (the Fable one only matters on Fable)


# the highest share of the account's 5h and 7d windows still running; 0 when its note is another login's or missing
def window_load(accounts, account, now):
    note = accounts.note(account)
    email = accounts.email(account)
    if not note.get('email') or not email or str(note['email']).lower() != email.lower():
        return 0
    worst = 0
    for window in note.get('windows') or []:
        if not isinstance(window, dict) or window.get('kind') not in START_KINDS:
            continue
        resets = parse_ms(window.get('resetsAt'))
        if resets is None or resets > now:
            try:
                worst = max(worst, float(window.get('pct') or 0))
            except (TypeError, ValueError):
                continue
    return worst


# what a fresh start offers when the account it would run is nearly spent: (own quota, [(id, name, quota), ...] best
# first), or None when the account has room or no other one does
def start_offer(accounts, account, now):
    if window_load(accounts, account, now) < NEAR:
        return None
    others = ranked_others(accounts, account, now, limit=NEAR)
    if not others:
        return None
    twins = accounts.shared_twins()
    rows = []
    for other in others:
        if other == 'default' or other in twins:
            # a folder of the shared login is offered as the shared login, with the newest note of the two
            note = max((accounts.note(a) for a in ['default'] + twins),
                       key=lambda n: n.get('at') if isinstance(n.get('at'), (int, float)) else 0)
            rows.append(('default', accounts.name('default') + ' \u2b50', quota_text(note, accounts.email('default'), now)))
        else:
            rows.append((other, accounts.name(other), quota_text(accounts.note(other), accounts.email(other), now)))
    return quota_text(accounts.note(account), accounts.email(account), now), rows


# the conversation the launcher's Claude Code process runs: the session note of the first process started in cwd
# since the launch (Claude Code keeps one per process under sessions/, and updates its id on /clear)
def own_session(shared, cwd, since):
    found = None
    for path in glob.glob(os.path.join(shared, 'sessions', '*.json')):
        note = load_json(path, {})
        started = note.get('startedAt')
        if not isinstance(started, (int, float)) or started < since or not note.get('sessionId'):
            continue
        if os.path.realpath(str(note.get('cwd') or '')) != cwd:
            continue
        if found is None or started < found[0]:
            found = (started, str(note['sessionId']))
    return found[1] if found else ''


# a main-loop line (a subagent's lines live in their own files): 'limit' for a usage limit, 'signin' for a failed
# sign-in, 'error' for another API error, 'ok' for anything else, '' for a line of no turn (a subagent's, an
# unreadable one, or with since given one stamped before it, or one with no stamp unless unstamped)
def classify(line, since=None, unstamped=True):
    try:
        entry = json.loads(line)
    except ValueError:
        return ''
    if not isinstance(entry, dict) or entry.get('isSidechain') or entry.get('type') not in ('assistant', 'user'):
        return ''
    stamp = parse_ms(entry.get('timestamp'))
    if since is not None and (stamp < since if stamp is not None else not unstamped):
        return ''
    if not (entry.get('error') or entry.get('isApiErrorMessage')):
        return 'ok'
    if entry.get('error') in SIGN_IN_ERRORS:
        return 'signin'
    content = (entry.get('message') or {}).get('content') if isinstance(entry.get('message'), dict) else None
    text = ' '.join(c.get('text', '') for c in content if isinstance(c, dict)) if isinstance(content, list) else str(content or '')
    return 'limit' if entry.get('error') == 'rate_limit' and LIMIT_TEXT.search(text) else 'error'


# the account's own quota note shows a window at NEAR or past it that has not reset yet
def near_limit(accounts, account, now):
    for window in accounts.note(account).get('windows') or []:
        if isinstance(window, dict) and float(window.get('pct') or 0) >= NEAR:
            resets = parse_ms(window.get('resetsAt'))
            if resets is None or resets > now:
                return True
    return False


# the process is gone: on POSIX a signal 0 tells; on Windows a pid keeps no parent link, so the process is opened
def alive(pid):
    if not pid or pid <= 0:
        return False
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False
        return True
    import ctypes
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.GetLastError() == 5  # access denied: it runs, under another user
    try:
        return kernel.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
    finally:
        kernel.CloseHandle(handle)


def watch_limit(accounts, account, switch, cwd, shared, since, poll=2.0, rounds=None, stall=STALL_S, launcher=None):
    cwd = os.path.realpath(cwd)
    session, transcript, offset, partial = '', '', 0, b''
    last, judged = '', False  # the kind of the last main-loop line, and whether its stall was weighed
    parent = os.getppid()
    try:
        code = os.path.getmtime(SCRIPT)
    except OSError:
        code = None
    while rounds is None or rounds > 0:
        if rounds is not None:
            rounds -= 1
        # the launcher is gone (its watcher outlives a killed launcher otherwise; on Windows a parent's death leaves
        # getppid() unchanged, so the launcher's and the parent's pids are checked), or a switch is already asked
        if os.getppid() != parent or (os.name == 'nt' and not alive(parent)) \
                or (launcher is not None and not alive(launcher)) or os.path.exists(switch):
            return 0
        # a plugin update brought new code: run it with the same arguments (same launch time), so a session the old
        # code left stuck is read again from its launch and switched without the launcher restarting; on POSIX in this
        # process, on Windows (where exec starts a process the launcher does not track) as a child this one waits for:
        # the launcher stops this one's tree, and the child sees its parent gone
        try:
            changed = code is not None and os.path.getmtime(SCRIPT) != code
        except OSError:
            changed = False
        if changed:
            argv = [sys.executable, '-I', SCRIPT, accounts.state, accounts.shared_global, 'watch-limit', account, switch,
                    cwd, shared, str(since)] + ([str(launcher)] if launcher is not None else [])
            if os.name != 'nt':
                os.execv(sys.executable, argv)
            import subprocess
            return subprocess.call(argv)
        current = own_session(shared, cwd, since)
        if current and current != session:
            session = current
            found = glob.glob(os.path.join(shared, 'projects', '*', f'{session}.jsonl'))
            transcript, offset, partial = (found[0] if found else ''), 0, b''
        elif session and not transcript:
            found = glob.glob(os.path.join(shared, 'projects', '*', f'{session}.jsonl'))
            transcript, offset, partial = (found[0] if found else ''), 0, b''
        hit, why = False, ''
        if transcript:
            first = offset == 0  # a line with no stamp counts only once it is written while the watcher reads
            try:
                with open(transcript, 'rb') as fh:
                    fh.seek(offset)
                    data = fh.read()
            except OSError:
                data = b''
            offset += len(data)
            lines = (partial + data).split(b'\n')
            partial = lines.pop()
            # only lines stamped since the launch count, however late the transcript is found: a resumed conversation
            # keeps its old limits, and a turn that failed before the session was found still counts
            for line in lines:
                kind = classify(line.decode('utf-8', 'replace'), since, not first) if line.strip() else ''
                if kind:
                    if kind in ('limit', 'signin') and not hit:
                        hit, why = True, kind
                    last, judged = kind, False
            # an error Claude Code did not name a usage limit: the quota line near full and the session silent since
            if not hit and last == 'error' and not judged:
                try:
                    silent = time.time() - os.path.getmtime(transcript)
                except OSError:
                    silent = 0
                if silent >= stall:
                    judged = True
                    hit = near_limit(accounts, account, time.time() * 1000)
        if hit and not os.path.exists(switch):
            target = pick(accounts, account, time.time() * 1000)
            if target:
                text = SIGNED_OUT if why == 'signin' else CONTINUE
                prompt = f'{text} ({accounts.name(account)} → {accounts.name(target)})'
                write_json(switch, {'account': target, 'session': session, 'prompt': prompt})
                return 0
        if rounds is None or rounds > 0:
            time.sleep(poll)
    return 0


def read_switch(path):
    data = load_json(path, {})
    for key in ('account', 'session', 'prompt', 'mode'):
        print(' '.join(str(data.get(key) or '').split()))


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 64
    state, shared_global, command, args = argv[0], argv[1], argv[2], argv[3:]
    accounts = Accounts(state, shared_global)
    if command == 'resolve':
        query = ' '.join(args)
        found = accounts.resolve(query)
        if found:
            print(found)
            return 0
        clash = accounts.ambiguous(query)
        if clash:
            print(f'ai-dev-team: {clash}', file=sys.stderr)
            return 2
        return 1
    if command == 'list':
        default, twins = accounts.default(), accounts.shared_twins()
        for account in accounts.ids():
            if account in twins:
                continue
            print('\x1f'.join((account, accounts.name(account), accounts.email(account),
                             'yes' if accounts.signed_in(account) else 'no', 'yes' if account == default else 'no')))
        return 0
    if command == 'default':
        print(accounts.default())
        return 0
    if command == 'set-default' and len(args) == 1:
        return accounts.set_default(args[0])
    if command == 'last':
        print(accounts.last())
        return 0
    if command == 'set-last' and len(args) == 1:
        return accounts.set_last(args[0])
    if command == 'start-offer' and len(args) == 1:
        offer = start_offer(accounts, args[0], time.time() * 1000)
        if offer:
            flat = lambda part: ' '.join(str(part).split())
            print(flat(offer[0]))
            for row in offer[1]:
                print('\x1f'.join(flat(part) for part in row))
        return 0
    if command == 'name' and args:
        print(accounts.name(args[0]))
        return 0
    if command == 'rename' and len(args) >= 2:
        code, text = accounts.rename(args[0], ' '.join(args[1:]))
        print(text, file=sys.stderr if code else sys.stdout)
        return code
    if command == 'new-id':
        print(accounts.new_id())
        return 0
    if command == 'settle' and args:
        print(accounts.settle(args[0]))
        return 0
    if command == 'merge-shared' and len(args) == 2:
        return merge_shared(args[0], args[1])
    if command == 'copy-config' and len(args) == 2:
        copy_config(args[0], args[1])
        return 0
    if command == 'approve-moves' and args:
        accounts.approve_moves(args[0], args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else None)
        return 0
    if command == 'show':
        print('\n'.join(accounts.show()))
        return 0
    if command == 'extras':
        for account, why in accounts.extras():
            print(f'{account}\x1f{accounts.name(account)}\x1f{why}')
        return 0
    if command == 'remove' and len(args) == 1:
        return accounts.remove(args[0])
    if command == 'watch-limit' and len(args) in (5, 6):
        try:
            launcher = int(args[5]) if len(args) == 6 and args[5].isdigit() else None
            return watch_limit(accounts, args[0], args[1], args[2], args[3], float(args[4]), launcher=launcher)
        except KeyboardInterrupt:
            return 0
    if command == 'read-switch' and args:
        read_switch(args[0])
        return 0
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
