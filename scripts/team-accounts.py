"""Account names for the team-claude launchers (scripts/team-claude, scripts/team-claude.ps1).

An account is a folder under the accounts state folder; its id is the folder name, `default` is the shared login.
What the user sees and types is its name: the label set with `rename`, else the e-mail of the Claude account signed
in there (`oauthAccount.emailAddress` of its `.claude.json`, which holds no token), else the id. Every command takes an
id, a name or an e-mail. Labels live in `<state>/.names.json`.

usage: team-accounts.py <state> <shared global config> <command> [args]
  resolve <query>             print the id, exit 1 when none matches
  list                        one line per account: id, name, e-mail, signed-in (separated by \x1f: a tab would
                              fold an empty field away in a shell read)
  name <id>                   print the name
  rename <query> <new name>   set the label (exit 1: no such account, 2: name taken or not allowed)
  new-id                      a free id for an account being signed in
  settle <id>                 after a sign-in: move the folder to an id made from the e-mail; print the final id
  copy-config <src> <dst>     write the global config without its sign-in
  read-switch <file>          print the switch request's account, session and prompt, one per line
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

    def ids(self):
        found = ['default']
        try:
            entries = sorted(os.listdir(self.state))
        except OSError:
            entries = []
        found += [e for e in entries if ID_RE.match(e) and e != 'default' and os.path.isdir(os.path.join(self.state, e))]
        return found

    def labels(self):
        return {k: v for k, v in load_json(self.names_path, {}).items() if isinstance(v, str)}

    def email(self, account):
        path = self.shared_global if account == 'default' else os.path.join(self.state, account, '.claude.json')
        value = (load_json(path, {}).get('oauthAccount') or {}).get('emailAddress')
        return value if isinstance(value, str) else ''

    def signed_in(self, account):
        return account == 'default' or os.path.exists(os.path.join(self.state, account, MARK))

    def name(self, account):
        return self.labels().get(account) or self.email(account) or account

    def resolve(self, query):
        query = ' '.join(query.split()).casefold()
        if not query:
            return None
        for account in self.ids():
            if query in {account.casefold(), self.name(account).casefold(), self.email(account).casefold()}:
                return account
        return None

    def rename(self, query, new):
        account = self.resolve(query)
        if not account:
            return 1, f'no account {query}'
        new = ' '.join(new.split())
        if not new or len(new) > 40 or new.casefold() in RESERVED or any(ord(c) < 32 for c in new):
            return 2, f'"{new}" cannot be a name (1-40 characters, not a command word)'
        other = self.resolve(new)
        if other and other != account:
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
    for key in ('account', 'session', 'prompt'):
        print(' '.join(str(data.get(key) or '').split()))


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 64
    state, shared_global, command, args = argv[0], argv[1], argv[2], argv[3:]
    accounts = Accounts(state, shared_global)
    if command == 'resolve':
        found = accounts.resolve(' '.join(args))
        if found:
            print(found)
        return 0 if found else 1
    if command == 'list':
        for account in accounts.ids():
            print('\x1f'.join((account, accounts.name(account), accounts.email(account),
                             'yes' if accounts.signed_in(account) else 'no')))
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
    if command == 'copy-config' and len(args) == 2:
        copy_config(args[0], args[1])
        return 0
    if command == 'read-switch' and args:
        read_switch(args[0])
        return 0
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
