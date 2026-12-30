# T36 round 1 of 3 (security)
Repository /home/vu-dev/DEV/ai-dev-team; conventions in .claude/CLAUDE.md, "Working on the plugin". Requirements: brief-T36.md; first developer's notes: 04_dev_T36.md (add "Round 1"). The change is uncommitted in the tree: build on it, do not commit. Red case first for each finding. Suggested fixes are suggestions.

MAJOR
1. mask.py:31, 121-132: images are corrupted. `AIza…` has no left boundary and base64 fields are rewritten (7 of 300 random 1.5 MB images). Skip base64 payloads (`base64`, or `data` beside an image, PDF or audio type; Bash `isImage`; `data:…;base64,`), give AIza boundaries on both sides, test an image event.
2. The write-back refusal (SEC-4) must run wherever the masking runs, plain sessions too (leader's ruling): today a plain session can overwrite a real token in .env with the marker. Only that one refusal; everything else stays team-only. Name it in the masking exception of .claude/CLAUDE.md and in README.
3. guard/leaks.py:170, 195-199: `< <(…)` raises AttributeError and turns the refusals off: `while read l; do echo $l; done < <(ps -ef)`, `sort < <(env)`, `ps aux; cat < <(ls)`. Also give the leak check and the masked-write check their own try.
4. mask.py:20-36, unmasked: `Authorization: Basic|Bearer|token <value>` in any letter case (also `git config --list` form), `_authToken=<value>`, passwords in URLs `scheme://user:<password>@host` and `https://<token>@host` when long and mixing letters and digits (`postgres:postgres@` stays).
5. mask.py:43-84, false masking: `--color-token: 12px1234`, `--input-token: 0.5rem12a;`, `docker build --secret id=npm1,src=x`, `--private-key ./keys/id_rsa1`, `--password=/run/secrets/db1`, `--token=string`, `ERROR_TOKEN: E1234567`, `SECRET: sha256:abc1`. When unsure, a value with no known prefix stays unmasked in source text; `export NAME=value` and `NAME=value cmd` stay masked.
6. tools/tests/test_guard3_final.py, test_an_rm_path_is_guarded fails for `env -u | rm -rf $D/y` and `env D=/tmp/x; rm -rf "$D/y"`: the new refusal answers before the rm one. The BASE-13 answer must win there (order of the checks), test unchanged.

MINOR, fix those that take a few lines, name the others in the notes
- `export GH_TOKEN=\"v\"` loses its closing backslash.
- Unmasked: `"GH_TOKEN": "<value>"` in JSON or Python dumps, `aws_secret_access_key = …`, quoted .env values, a trailing comma; prefixes hf_, glrt-, xapp-, pypi-, SG., sk_test_; tokens split by grep colour codes.
- Wrongly refused: `env | cut -d= -f1`, `env | sed 's/=.*//'`, `ps aux | awk '{print $2}'`, `declare -a`.
- Wrongly passed: `cat ~/.claude/*/a/b.sh` and `cd ~/.claude && cat session-env/a/b`, `cat <<EOF` with `$GH_TOKEN`, `done < /proc/1/environ`, `watch ps aux`, `builtin set`, `ps -eo "%p %a"`.
- README.md:76 stray comma; say that the masking stays on when `leader_guard: off`.
- hooks.json matcher: add PowerShell, WebFetch and Monitor when their result shape allows it, else name the gap.

Stay with this list. Prefer less code where it keeps the cases. Speed as before (5 MB under 3 s).
Never print a real token: processes only with `ps -eo pid,etime,comm`; never read ~/.claude/session-env or settings.local.json files. No further live sessions but one for the image case, at most.
Tests: test_mask.py, the test_guard*.py files and test_scripts2_heavy.py, each group as its own Bash call in one message; the leader runs the whole suite after. check_plugin and claude plugin validate at the end. Scratch only in qa-artifacts/T36/.
Report under 20 lines: each finding with its state, test numbers, gaps left, DONE T36 or BLOCKED T36.
