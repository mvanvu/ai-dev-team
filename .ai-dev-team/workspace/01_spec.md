# Move the plugin's tool from Rust back to Python

has_ui: false · security_sensitive: true · decided by the user (D31)

## Goal
The whole `tools/` crate (guard, accounts, snippets, golden-diff, check-plugin, their tests) becomes Python, so the
plugin ships source only: no compiler, no prebuilt binaries. Behaviour does not change.

## Scope
In: `tools/`, `bin/`, `scripts/build-tools.sh`, how the launchers and installers find the tool, docs that name them.
Out: any new feature or rule; the shell and PowerShell scripts stay shell; behaviour fixes (write a found defect of the
Rust code in the notes and port it as it is, unless it loses a login or deletes a user's file: then report it).

## Acceptance criteria
- AC-1 Every command of the Rust tool (`guard`, `accounts`, `golden-diff`, `snippet`) takes the same arguments and gives
  the same stdout, stderr, exit code and files on disk.
- AC-2 Python 3.9 or later, standard library only, on Linux, macOS and Windows (Python 3.9 syntax and APIs).
- AC-3 `bin/run` finds `python3`, `python`, then `py -3` (3.9 or later; the Windows Store stub does not count). With
  none, `guard` lets the call through silently, exit 0; other commands name what is missing, exit 69.
- AC-4 The guard stays quick: median of 20 runs of a plain Bash event at most 150 ms on this machine; no input makes a
  pattern run past the hook's 10 s limit.
- AC-5 Any error inside the guard lets the call through with exit 0 and nothing on stderr.
- AC-6 The Rust tests exist as Python `unittest` tests with every case kept, and pass.
- AC-7 The Rust source, `bin/<target>/`, `bin/SOURCE_HASH` and `scripts/build-tools.sh` are gone; README, CLAUDE.md,
  skills and hooks name the Python files; `check-plugin` passes.
- AC-8 The PowerShell launcher and the installers find Python and say plainly when it is missing.
- SEC-1 No token, credential content or environment value is printed, logged or put in an error text; a traceback never
  shows one.
- SEC-2 A login is never lost or overwritten: the order of writes, the renames, the locks, the fsyncs, the journal and
  the file modes (0600, 0700) of the Rust code are kept step by step.
- SEC-3 The tool never imports a module from the caller's folder or from PYTHONPATH (`python3 -I`).
- SEC-4 `end-clean-procs` and `live` select processes by exactly the same conditions as the Rust code.
