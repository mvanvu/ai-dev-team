---
name: account
description: "Claude account of this session: list, switch, rename, auto switch on a usage limit, install line. Typed by the user only."
argument-hint: "[list | <account> | rename [<account> =] <name> | auto on|off | cancel | setup]"
disable-model-invocation: true
---

# /account — the session's Claude account

The plugin's hooks module (`hooks/accounts.tsx`) answers this command itself, without a model turn. When you read this text instead, that module did not load in this session (an older Claude Code, or hooks modules turned off): tell the user in their language that `/ai-dev-team:account` needs a Claude Code version with plugin hooks modules, and that `team-claude list` and `team-claude login <name>` work in a terminal meanwhile. Do nothing else.
