---
name: update
description: "Downloads the newest ai-dev-team plugin version now. Typed by the user only."
disable-model-invocation: true
---

# /update — download the newest plugin version

Run this command with Bash, exactly as written, and nothing else:

```bash
bash "${CLAUDE_PLUGIN_ROOT}/skills/project-profiling/references/plugin-update.sh" update --force
```

Reply in the user's language with its one result line:
- `downloaded <old> → <new>`: the new version is on disk; this session keeps running `<old>` until the user types `/reload-plugins` (only the user can run it), and every new session starts on `<new>`.
- `<version> is the newest`: nothing to do.
- `n-a (running from a checkout)`: the plugin is loaded with `--plugin-dir`; update that checkout with git instead.
- `failed (…)`: give the two commands the line names, to run with `!` in front.

Every new session and the end of every session also run this update by themselves (plugin hooks), unless the user wrote `off` in `~/.local/state/ai-dev-team/plugin-update`; this command ignores that `off`.
