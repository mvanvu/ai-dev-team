"""Account names for the ai-dev-team launchers (scripts/ai-dev-team, scripts/ai-dev-team.ps1).

An account is a folder under the accounts state folder; its id is the folder name, `default` is the shared login.
What the user sees and types is its name: the label set with `rename`, else the e-mail of the Claude account its
credential belongs to, else the id. Every command takes an id, a name or an e-mail. Labels live in
`<state>/.names.json`. The account the launcher starts when no `--account` is given is the id in `<state>/.default`,
else the shared login.

An account's identity is its credential's, never the `oauthAccount` its `.claude.json` records: that record is only
written at a sign-in, so a credential replaced later (another `/login`, a session that saved an older copy of the
config) leaves it naming another account. The credential file carries the account and organization ids (only those
are read here); the e-mail comes from the account's quota note, which the hooks module writes from the profile API
with the session's own credential. `oauthAccount` is used only while its account id is the credential's, or when the
credential cannot be read (a keychain).

usage: team-accounts.py <state> <shared global config> <command> [args]
  resolve <query>             print the id, exit 1 when none matches, 2 when the name or e-mail fits several
  list                        one line per account: id, name, e-mail, signed-in, default (separated by \x1f: a tab
                              would fold an empty field away in a shell read)
  default                     print the id of the account started when no --account is given
  set-default <id>            make <id> that account (`default`: the shared login)
  name <id>                   print the name
  rename <query> <new name>   set the label (exit 1: no such account, 2: name taken or not allowed)
  new-id                      a free id for an account being signed in
  settle <id>                 after a sign-in: move the folder to an id made from the e-mail; print the final id
  copy-config <src> <dst>     write the global config without its sign-in
  read-switch <file>          print the switch request's account, session, prompt and mode, one per line
  approve-moves <id>          let a session another of the accounts started go on in <id> without Claude Code asking
"""
import json
import os
import re
import sys

ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$')
MARK = '.team-signed-in'
RESERVED = {'list', 'auto', 'cancel', 'setup', 'rename', 'login', 'remove', 'help'}
SIGN_IN_KEYS = ('oauthAccount', 'primaryApiKey', 'customApiKeyResponses')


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

    def set_default(self, account):
        if account not in self.ids():
            return 1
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
    def approve_moves(self, account):
        path = self.config(account)
        data = load_json(path, {})
        if not data:
            return
        keys = sorted({key for key in map(self.login_key, self.ids()) if key})
        moves = data.get('approvedAccountMoves')
        moves = dict(moves) if isinstance(moves, dict) else {}
        wanted = {f'{src}>{dst}' for src in keys for dst in keys if src != dst}
        if all(moves.get(key) is True for key in wanted):
            return
        moves.update({key: True for key in wanted})
        data['approvedAccountMoves'] = moves
        tmp = f'{path}.team-{os.getpid()}'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)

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
        new = ' '.join(new.split())
        if not new or len(new) > 40 or new.casefold() in RESERVED or any(ord(c) < 32 for c in new):
            return 2, f'"{new}" cannot be a name (1-40 characters, not a command word)'
        if any(other != account for other in self.matches(new)):
            return 2, f'"{new}" already names another account'
        labels = self.labels()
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

    def settle(self, account):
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


def copy_config(src, dst):
    data = load_json(src, {})
    for key in SIGN_IN_KEYS:
        data.pop(key, None)
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2)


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
        default = accounts.default()
        for account in accounts.ids():
            print('\x1f'.join((account, accounts.name(account), accounts.email(account),
                             'yes' if accounts.signed_in(account) else 'no', 'yes' if account == default else 'no')))
        return 0
    if command == 'default':
        print(accounts.default())
        return 0
    if command == 'set-default' and len(args) == 1:
        return accounts.set_default(args[0])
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
    if command == 'copy-config' and len(args) == 2:
        copy_config(args[0], args[1])
        return 0
    if command == 'approve-moves' and args:
        accounts.approve_moves(args[0])
        return 0
    if command == 'read-switch' and args:
        read_switch(args[0])
        return 0
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
