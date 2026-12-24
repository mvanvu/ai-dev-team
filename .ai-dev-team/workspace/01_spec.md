# Spec: the default account is the login of the shared Claude folder

REQ-1: picking an account with `ai-dev-team default` replaces the login in the shared Claude folder (`~/.claude`), so plain `claude` uses it too.
REQ-2: `ai-dev-team login` also signs the shared Claude folder in when it holds no login.
REQ-3: with no team account, the login plain `claude` already has is the team's default.
REQ-4: signing in to the account the shared folder already holds renews that login instead of dropping the new one.

"Shared folder" = `CLAUDE_CONFIG_DIR` or `~/.claude`; its global config is `CLAUDE_CONFIG_DIR/.claude.json` or `~/.claude.json`.

## Decisions
- D1: the login is moved, never copied: a credential lives in one folder only (two copies may sign each other out when a token is refreshed, and the tool treats a second folder of one login as a duplicate).
- D2: the login that was in the shared folder is kept: it becomes a team account with its own folder.
- D3: the browser is not needed for a change of default.

## Acceptance criteria
- AC-1: Given account X signed in as a team account and account S in the shared folder, when the user picks X in `ai-dev-team default`, then the shared folder holds X's credential and sign-in keys, S has its own signed-in team folder, X's old folder is gone, and `.default` and `.last` name `default`.
- AC-2: Labels and quota notes follow the login they belong to; the tried-list and signed-in marks name no wrong login. `list` shows X as the shared login and S as its own account.
- AC-3: Given the shared folder is not signed in, picking X moves X there and creates no folder for an empty login. An API-key-only shared login is not lost.
- AC-4: The menu offers every signed-in account except the one in the shared folder, including one that an older version stored as `.default`.
- AC-5: A failure or kill at any step loses no credential; running the command again finishes or undoes the change. All other keys of the global config stay as they are.
- AC-6: While a live launcher or session uses X's folder, the change is refused with a message that says which to close. While sessions use the shared folder, the user is told that they change account and asked y/N.
- AC-7: When a login is not in a credential file (macOS keychain), nothing is moved: the launcher default is set as before and the message says that plain `claude` keeps its login and how to change it (`/login`).
- AC-8: Run with `CLAUDE_CONFIG_DIR` pointing into the accounts state folder (a shell inside a launcher session), the command moves nothing in that account folder: it refuses with the fix, or resolves the real shared folder.
- AC-9: `ai-dev-team login` with a signed-out shared folder ends with the new login in the shared folder and says so. With a login there, it adds a team account as today and names `ai-dev-team default` as the way to make it the login of plain `claude`.
- AC-10: Linux/macOS and Windows launchers behave the same; usage texts and README match.
- AC-11 (REQ-3): Given no team account (or none signed in) and a signed-in shared folder, the shared login is the team's default with no copy and no extra step: `ai-dev-team` starts on it and `list` shows it as the default, also when `.default` or `.last` names a folder that is gone or signed out.
- AC-12 (REQ-4): Given the shared folder holds account S, when `ai-dev-team login [<name>]` signs in to the same account and organization, then the new login replaces the old one in the shared folder, no team folder is left, a given name becomes its label, and the command reports success (exit 0). Live sessions on the shared folder: y/N first, as in AC-6; on "no" the shared login stays as it was, the new login is dropped and the message says so. Keychain login: nothing is moved, and the message names `/login`. The same e-mail in another organization stays a separate account.

## Security
- SEC-1: no token is printed, logged or passed as an argument; files that hold one are created private (0600, 0700 folders) from the first byte.
- SEC-2: links are never followed when removing or replacing; a linked credential file is handled on purpose, not by accident.
- SEC-3: global config writes happen under the lock `approve_moves` uses.
