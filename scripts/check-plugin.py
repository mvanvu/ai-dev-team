#!/usr/bin/env python3
"""Consistency check for the ai-dev-team plugin repo.

Verifies that cross-references between agents, skills and reference files still resolve:
  1. `references/<file>` and `<file>.md` mentions point to existing files
  2. `<file>.md` §N mentions point to an existing "## N." heading
  3. `ai-dev-team:<name>` mentions name an existing skill or agent
  4. every rule pack in rule-packs.md has existing must-read files and numbered checks
  5. rule IDs (COMPACT-3, ...) used anywhere exist in their pack
  6. frontmatter names match file names
  7. the leader guard's shared-tree check allows words inside searched, listed or stored text and denies run text;
     its denial quotes the matched fragment and names the one rule behind it
  8. the leader guard denies a new board or decision note line whose time is ahead of the clock, and allows `date`
  9. the leader guard counts only a real dev-team skill load (not the skill listing or a quote), and a user hotfix
     prompt sets / ends the session's hotfix marker, which lets leader project edits through; hang-up mode starts
     only with /hangs-up, turns on with a ✅ message, survives typed messages, blocks questions, answers permission
     prompts (project scope allowed, outward held) and ends only with /iam-back
  11. rule-checks.sh notes-table accepts one rule ID per row (PACK-n or PACK-<letter>n such as AC-R11) and
     rejects a pack name, a bare prefix, a duplicate or a missing expected ID
  12. native mode (AI_DEV_TEAM_NATIVE=1 / AI_DEV_TEAM_WORKER): the guard denies hand edits of vr-ide's board files
     (the leader may write a board markdown with no board json yet, interpreter runs naming a board file count),
     Claude settings / hooks files and any tool call that would switch the guard off through local.md (a native
     session ignores the leader_guard line, the prose path keeps it); an error
     inside these rules denies; without the env the same calls are judged as before (prose path unchanged)
  13. AC-T10: a session that is neither a dev-team leader, an agent of one nor a vr-ide team session is never
     denied, blocked or given a note, for calls the leader session is denied in the same run
  14. the dev-team SKILL names every vr-ide tool and keeps the prose path; developer / reviewer / qc carry the
     Headless worker (vr-ide) section

Usage: python3 scripts/check-plugin.py   (exit 0 clean, 1 problems)
"""
import importlib.util
import json
import os
import pty
import re
import subprocess
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
REGISTRY = SKILLS / "dev-team" / "references" / "rule-packs.md"
problems = []


def problem(path, message):
    problems.append(f"{path.relative_to(ROOT)}: {message}")


def current_text(path):
    """A doc's text."""
    text = path.read_text()
    return text


docs = sorted(list((ROOT / "agents").glob("*.md")) + list(SKILLS.rglob("*.md")))
all_docs = docs + [ROOT / "README.md", ROOT / "CLAUDE.md"]
reference_files = {}
for path in SKILLS.rglob("references/*"):
    reference_files.setdefault(path.name, []).append(path)
skill_names = {p.parent.name for p in SKILLS.glob("*/SKILL.md")}
agent_names = {p.stem for p in (ROOT / "agents").glob("*.md")}


def headings(path):
    """Section labels of a file: '7' for '## 7. Checks', '4a' for '## 4a. ...'."""
    return set(re.findall(r"^## (\d+[a-z]?)\.", path.read_text(), flags=re.M))


def numbered_items(path, section):
    """Count of top-level numbered items in a '## <section>' block (or '## Checks ...')."""
    text = path.read_text()
    if section == "checks":
        match = re.search(r"^## Checks[^\n]*\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    else:
        match = re.search(rf"^## {re.escape(section)}\.[^\n]*\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    return len(re.findall(r"^\d+\. ", match.group(1), flags=re.M)) if match else 0


def resolve_reference(name, source):
    """Find a referenced file: next to the source skill first, then anywhere under skills/."""
    for base in (source.parent, source.parent / "references", source.parent.parent / "references"):
        if (base / name).is_file():
            return base / name
    candidates = reference_files.get(name, [])
    return candidates[0] if candidates else None


# 1 + 2: file and section references
for path in all_docs:
    text = current_text(path)
    for name in set(re.findall(r"references/([\w.-]+\.(?:md|sh|mjs|js|py))", text)):
        if name not in reference_files:
            problem(path, f"references/{name} does not exist")
    for name, section in set(re.findall(r"`?([\w-]+\.md)`? §(\d+[a-z]?)", text)):
        target = resolve_reference(name, path)
        if target is None:
            problem(path, f"{name} §{section}: file not found")
        elif section not in headings(target):
            problem(path, f"{name} §{section}: no '## {section}.' heading in {target.relative_to(ROOT)}")

# 3: namespaced skill / agent names
for path in all_docs:
    for name in set(re.findall(r"ai-dev-team:([a-z][a-z0-9-]+)", path.read_text())):
        if name not in skill_names and name not in agent_names:
            problem(path, f"ai-dev-team:{name} is neither a skill nor an agent")

# 4: rule packs
packs = {}
registry_text = REGISTRY.read_text()
for row in re.findall(r"^\| `([A-Z]+)` \|(.*)\|$", registry_text, flags=re.M):
    pack, rest = row
    cells = [c.strip() for c in rest.split("|")]
    must_read, checks = cells[1], cells[2]
    for rel in re.findall(r"`([\w./-]+\.md)`", must_read):
        if not (SKILLS / rel).is_file():
            problem(REGISTRY, f"pack {pack}: must-read {rel} does not exist")
    files = [SKILLS / rel for rel in re.findall(r"`([\w./-]+\.md)`", must_read) if (SKILLS / rel).is_file()]
    count = 0
    if "this file" in checks or "this file" in must_read:
        section = re.search(r"§(\d+)", checks).group(1)
        count = numbered_items(REGISTRY, section)
    elif pack == "ABUSE":
        count = 9 if {str(n) for n in range(2, 10)} <= headings(files[-1]) else 0
    else:
        section_match = re.search(r"§(\d+[a-z]?)", checks)
        named = re.search(r"`([\w-]+\.md)`", checks)
        target = resolve_reference(named.group(1), REGISTRY) if named else files[-1]
        count = numbered_items(target, section_match.group(1) if section_match else "checks")
    if count == 0:
        problem(REGISTRY, f"pack {pack}: no numbered checks found ({checks})")
    packs[pack] = count

# 5: rule IDs
for path in all_docs:
    for pack, number in set(re.findall(r"\b([A-Z]{3,8})-(\d+)\b", current_text(path))):
        if pack in packs and not 1 <= int(number) <= packs[pack]:
            problem(path, f"rule {pack}-{number} does not exist (pack has {packs[pack]} checks)")

# 6: frontmatter
for path in list((ROOT / "agents").glob("*.md")) + list(SKILLS.glob("*/SKILL.md")):
    match = re.search(r"^name: (.+)$", path.read_text(), flags=re.M)
    expected = path.stem if path.parent.name == "agents" else path.parent.name
    if not match or match.group(1).strip() != expected:
        problem(path, f"frontmatter name should be '{expected}'")

# 7: leader guard — words inside searched or stored text are data, run text still counts
sys.dont_write_bytecode = True  # hooks/__pycache__ is tracked; loading the guard must not rewrite it
spec = importlib.util.spec_from_file_location("leader_guard", ROOT / "hooks" / "leader-guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
GUARD_CASES = [
    ("grep -nE 'sudo|pkexec|pkill|killall' a.sh b.sh", False),
    ("rg 'git stash|nohup' src; echo 'run x & wait'", False),
    ("cat >> notes.md <<'EOF'\n- avoid git stash and git mv; nohup x &\nEOF", False),
    ("cat > notes.md <<'EOF'\nkeep\nEOF\ngit stash", True),
    ("bash -c 'git stash'", True),
    ("nohup x &", True),
    ("echo 'git stash' | sh", True),
    ("eval \"$(echo 'git stash')\"", True),
    ("bash <<'EOF'\ngit stash\nEOF", True),
    ("cat <<'EOF' | bash\npkill x\nEOF", True),
    ("echo \"it's\"; git stash", True),
    ("grep -n 'x' f &", True),
    ('grep -n "fn spawn\\|setsid\\|killpg" -r src | head', False),
    ('rg -n "pub fn setsid\\|nohup" src; grep -c "git stash" f', False),
    ('echo "- $(date +%H:%M) note: the guard denied greps for setsid/pkill names" >> notes.md', False),
    ('echo "$(grep \'setsid\' f)"', False),
    ('echo "$(setsid x)"', True),
    ('echo "`pkill x`"', True),
    ('echo "$(cat "f"; pkill x)"', True),
    ('echo "git stash" | sh', True),
    ('bash -c "setsid x"', True),
    ('setsid -f x', True),
    ('grep -n "a" f; setsid x', True),
    ('grep -n "a" f && nohup x', True),
    ('echo "x"; pkill -f y', True),
    ('echo "x" & disown', True),
    ('git update-index --add src/a.rs', True),
    ('git -C /tmp/wt update-index --add src/a.rs', True),
    ('grep -n "git update-index" notes.md', False),
    # names a lookup prints, `for` list words, unquoted note heredocs and python string literals are data
    ('echo "D=$DISPLAY"; command -v Xvfb xvfb-run script setsid; grep -rn "x" src | head', False),
    ('which setsid sha256sum openssl; ls -ld target', False),
    ("for t in 'setsid' sha256sum; do command -v \"$t\"; done", False),
    ('if command -v setsid >/dev/null; then echo y; fi', False),
    ('cat > run.sh <<EOF\ncd $S; bash r.sh \\$B > o.txt 2>&1 &\nwait; echo "done \\$(date +%T)"\nEOF\ndate', False),
    ('cat >> notes.md <<EOF\n| BASE-15 | pass | no pkill; no git stash |\nEOF', False),
    ("python3 -I - <<'E'\nimport json\nfor l in open('t.jsonl'):\n    if 'xvfb script setsid' in l: print(l)\nE", False),
    ("python3 - <<'EOF'\nrows={'BASE-15': 'no pkill, pty driven'}\nprint(rows)\nEOF", False),
    ('git stash list | head -1; git stash show -p', False),
    # the same words at command position, or text that runs, still count
    ('command -v x && setsid y', True),
    ('which x; nohup y', True),
    ('for t in a b; do pkill -f "$t"; done', True),
    ('for t in $(pkill x); do :; done', True),
    ('cat > run.sh <<EOF\n$(git stash)\nEOF', True),
    ('cat > run.sh <<EOF\nx\nEOF\n./run.sh > o.txt 2>&1 &', True),
    ('cat <<EOF | bash\npkill x\nEOF', True),
    ("python3 - <<'EOF'\nimport subprocess\nsubprocess.run('git stash', shell=True)\nEOF", True),
    ("python3 - <<'EOF'\nimport os\nos.setsid()\nEOF", True),
    ('git stash push -m wip', True),
]
for command, expected in GUARD_CASES:
    if guard.shared_tree_denied({"tool_input": {"command": command}}, True) != expected:
        problem(ROOT / "hooks" / "leader-guard.py", f"shared-tree guard should {'deny' if expected else 'allow'}: {command!r}")
# the denial quotes the fragment it matched and names the one rule behind it
REASON_CASES = [
    ("cd x && git checkout mod.rs && ls", 'BASE-11', 'git checkout mod.rs'),
    ("ls; pkill -f y", 'BASE-15', 'pkill'),
    ("./run.sh > o.txt 2>&1 &\necho started", 'BASE-14', './run.sh > o.txt 2>&1 &'),
    ("git -C /w commit -m x", 'BASE-24', 'git commit'),
    ("git rm old.txt", 'BASE-24', 'git rm'),
    ("git -C /w mv a.txt b.txt", 'BASE-24', 'git mv'),
]
for command, rule, fragment in REASON_CASES:
    found = guard.shared_tree_match({"tool_input": {"command": command}}, True)
    reason = guard.shared_reason(found) if found else ''
    if found != (rule, fragment) or f"({rule})" not in reason or f"`{fragment}`" not in reason:
        problem(ROOT / "hooks" / "leader-guard.py", f"shared-tree denial for {command!r}: got {found}, want {(rule, fragment)}")
    # an agent's file move / delete / add points to plain mv / rm; other denials do not
    plain = "use plain mv/rm with an explicit file list (BASE-11)" in reason
    if plain != (fragment.split()[-1] in ("add", "rm", "mv")):
        problem(ROOT / "hooks" / "leader-guard.py", f"shared-tree denial for {command!r}: plain mv/rm advice {'missing' if not plain else 'unexpected'}")

MERGE_CASES = [
    ("git -C /w/t1 merge main && git merge --no-ff t1", True),
    ("git -C /w/t1 merge main; git -C /r merge --no-ff t1", True),
    ("git -C /w/t1 merge main", False),
    ("git merge --no-ff t1 || git merge --abort", False),
    ("git merge-base main t1; git merge main", False),
    ("echo '- merge route: git merge main, then git merge t1' >> notes.md; git merge main", False),
]
for command, expected in MERGE_CASES:
    if guard.chained_merge_denied({"tool_input": {"command": command}}) != expected:
        problem(ROOT / "hooks" / "leader-guard.py", f"chained-merge guard should {'deny' if expected else 'allow'}: {command!r}")

# 8: leader guard — a new board note line may not start with a time ahead of the clock
NOW = time.mktime(  # local clock 19:06
(2026, 1, 1, 19, 6, 0, 0, 0, -1))
NOTE_CASES = [
    ("cat >> /x/.ai-dev-team/workspace/02_tasks.md <<'EOF'\n- 19:16 T1 DONE\nEOF", True),
    ("cat >> /x/.ai-dev-team/workspace/02_tasks.md <<EOF\n- $(date +%H:%M) T1 DONE\nEOF", False),
    ("cat >> /x/.ai-dev-team/workspace/02_tasks.md <<'EOF'\n- 19:07 T1 DONE\n- 18:40 user said go\nEOF", False),
    ("perl -pi -e 's/^- 19:05 T1/- 19:30 T1/' /x/.ai-dev-team/workspace/02_tasks.md", True),
    ("printf -- '- 19:20 D1 kept\\n' >> /x/.ai-dev-team/workspace/decisions.md", True),
    ("echo '- 18:58 late' >> /x/.ai-dev-team/workspace/02_tasks.md", False),
    ("grep -n '^- 19:30' /x/.ai-dev-team/workspace/02_tasks.md", False),
]
for command, expected in NOTE_CASES:
    if bool(guard.future_note_time({"tool_name": "Bash", "tool_input": {"command": command}}, NOW)) != expected:
        problem(ROOT / "hooks" / "leader-guard.py", f"note-time guard should {'deny' if expected else 'allow'}: {command!r}")

# 9: leader guard — leader detection and the user's hotfix
GUARD = ROOT / "hooks" / "leader-guard.py"
LISTING = {"type": "attachment", "attachment": {"content": "- ai-dev-team:dev-team: Orchestrates the AI software team"}}
LOAD_CASES = [
    ([LISTING], False),
    ([{"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content":
        "USER: <command-message>ai-dev-team:dev-team</command-message>\n<command-name>/ai-dev-team:dev-team</command-name>"}]}}],
     False),
    ([{"type": "assistant", "message": {"content": [{"type": "text", "text":
        "a typed `<command-name>/ai-dev-team:dev-team</command-name>` counts"}]}}], False),
    ([{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Agent", "input":
        {"prompt": "\"skill\":\"ai-dev-team:dev-team\""}}]}}], False),
    ([LISTING, {"type": "user", "message": {"role": "user", "content":
        "<command-message>ai-dev-team:dev-team</command-message>\n<command-name>/ai-dev-team:dev-team</command-name>\n"
        "<command-args>go</command-args>"}}], True),
    ([{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Skill", "input":
        {"skill": "ai-dev-team:dev-team"}}]}}], True),
]
with tempfile.TemporaryDirectory() as tmp:
    for n, (entries, expected) in enumerate(LOAD_CASES):
        path = Path(tmp) / f"t{n}.jsonl"
        path.write_text("".join(json.dumps(e, separators=(",", ":")) + "\n" for e in entries))
        if guard.transcript_loads_skill(str(path)) != expected:
            problem(GUARD, f"leader detection should be {expected} for case {n}")
session = f"check-plugin-{os.getpid()}"
hook = {"session_id": session}
marker = guard.hotfix_marker(hook)
for prompt, state, active in [
    ("why does the command fail?", None, False),
    ("please hotfix this, small change", "on", True),
    ("also fix the second case", None, True),
    ("hotfix off", "off", False),
    ("hotfix: the button label", "on", True),
    ("/ai-dev-team:on continue", "off", False),
    ("make it a task, not a hotfix", None, False),
]:
    got = guard.prompt_check(dict(hook, prompt=prompt))
    if got != state or guard.hotfix_active(hook) != active:
        problem(GUARD, f"hotfix prompt {prompt!r}: state {got}, active {guard.hotfix_active(hook)}")
if os.path.exists(marker):
    os.remove(marker)
if not guard.marker_touched({"tool_input": {"command": f"touch /tmp/{guard.HOTFIX_PREFIX}x"}}):
    problem(GUARD, "a tool call that writes the hotfix marker should be denied")

# 9b: hang-up mode — /hangs-up starts the hand-off, a ✅ message turns it on, only /iam-back ends it
import contextlib, io
hang = {"session_id": f"check-plugin-hang-{os.getpid()}", "cwd": str(ROOT)}
def hang_stop(text, **extra):
    with tempfile.TemporaryDirectory() as tmp:
        tr = Path(tmp) / "t.jsonl"
        tr.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}) + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            guard.hangup_stop(dict(hang, transcript_path=str(tr), **extra))
        return out.getvalue()
def hang_perm(tool, tool_input):
    return (guard.hangup_permission(dict(hang, tool_name=tool, tool_input=tool_input)) or (None,))[0]
try:
    if guard.hangup_prompt(dict(hang, prompt="I'm going away for the night")) or guard.hangup_state(hang):
        problem(GUARD, "hang-up: plain words must not start hang-up mode")
    guard.hangup_prompt(dict(hang, prompt="/hangs-up"))
    if guard.hangup_state(hang) != "handoff":
        problem(GUARD, "hang-up: /hangs-up should start the hand-off")
    if hang_stop("⏳ Not ready yet: which branch?") or guard.hangup_state(hang) != "handoff":
        problem(GUARD, "hang-up: questions are allowed during the hand-off and a ⏳ message keeps it")
    if guard.hangup_prompt(dict(hang, prompt="agent report: task done")) != guard.HANGUP_NOTE_HANDOFF_OPEN:
        problem(GUARD, "hang-up: a message during the hand-off should remind the leader to close it")
    if '"block"' not in hang_stop("`12:19 · task done · running: two tasks`") or hang_stop("status", stop_hook_active=True) \
            or guard.hangup_state(hang) != "handoff":
        problem(GUARD, "hang-up: a hand-off turn ending with neither ✅ nor a question should be sent back once")
    hang_stop("✅ You can leave now. Only /iam-back ends it.")
    if guard.hangup_state(hang) != "active":
        problem(GUARD, "hang-up: a message opening with ✅ should turn the mode on")
    if guard.hangup_prompt(dict(hang, prompt="I'm back, what happened?")) != guard.HANGUP_NOTE_STILL or guard.hangup_state(hang) != "active":
        problem(GUARD, "hang-up: a typed message must keep the mode on")
    if '"block"' not in hang_stop("Which option do you prefer?"):
        problem(GUARD, "hang-up: a turn ending with a question should be sent back")
    if hang_stop("Which option?", stop_hook_active=True):
        problem(GUARD, "hang-up: a second stop in a row must pass (no loop)")
    if hang_stop("🏁 Run complete. Anything else?"):
        problem(GUARD, "hang-up: the final 🏁 report may end the turn")
    for tool, inp, want in [
        ("AskUserQuestion", {}, "deny"),
        ("Bash", {"command": "npm test -- --run src/x.test.ts"}, "allow"),
        ("Bash", {"command": "git push origin HEAD"}, "deny"),
        ("Bash", {"command": "sudo apt install jq"}, "deny"),
        ("Bash", {"command": "echo x > /etc/hosts"}, "deny"),
        ("Edit", {"file_path": str(ROOT / "README.md")}, "allow"),
        ("Write", {"file_path": "/etc/x.conf"}, "deny"),
        ("mcp__claude_ai_Linear__list_issues", {}, "allow"),
        ("mcp__claude_ai_Linear__save_comment", {}, "deny"),
    ]:
        if hang_perm(tool, inp) != want:
            problem(GUARD, f"hang-up permission for {tool} {inp}: expected {want}, got {hang_perm(tool, inp)}")
    if not guard.hangup_marker_touched({"tool_input": {"command": f"rm ~/.local/state/ai-dev-team/hang-up/{guard.HANGUP_PREFIX}x"}}):
        problem(GUARD, "hang-up: a tool call that touches the hang-up marker should be denied")
    if guard.hangup_prompt(dict(hang, prompt="/ai-dev-team:iam-back")) != guard.HANGUP_NOTE_OFF or guard.hangup_state(hang):
        problem(GUARD, "hang-up: /iam-back should end the mode")
    if hang_perm("Bash", {"command": "git push"}) is not None:
        problem(GUARD, "hang-up: no permission decision once the mode is off")
finally:
    with contextlib.suppress(OSError):
        os.remove(guard.hangup_marker(hang))
# the footer label module reads the state file the guard writes
LABEL_MODULE = ROOT / "hooks" / "hang-up-mode.tsx"
label_src = LABEL_MODULE.read_text() if LABEL_MODULE.exists() else ""
ENTRY_MODULE = ROOT / "hooks" / "register.tsx"
entry_src = ENTRY_MODULE.read_text() if ENTRY_MODULE.exists() else ""
if json.loads((ROOT / "hooks" / "hooks.json").read_text()).get("modules", []) != ["./register.tsx"]:
    problem(ENTRY_MODULE, "hooks.json must list the one hooks module ./register.tsx under modules")
if not all(name in entry_src for name in ("registerHangUp(on)", "registerAccounts(on)", "registerWatchdog(on)", "hangUpStart($)",
                                          "accountsStart($)", "watchdogStart($)", "'turn.step'", "accountsStep($, e)",
                                          "watchdogStep()", "classic.StopFailure", "watchdogStopFailure(")) \
        or "accountsStopFailure" in entry_src:
    problem(ENTRY_MODULE, "register.tsx must register the hang-up label, the accounts module and the watchdog, run their "
                          "starts, and own the one turn.step and StopFailure hook that feeds both")
if not (guard.HANGUP_PREFIX in label_src and os.path.join(".local", "state", "ai-dev-team") in label_src
        and "'SessionMode'" in label_src and "active:" in label_src and "handoff:" in label_src):
    problem(LABEL_MODULE, "hang-up: the footer label must read the guard's state file (folder, prefix, active / handoff) "
                          "and draw on SessionMode")

SKILL_LOAD_LINE = json.dumps({"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "Skill", "input": {"skill": "ai-dev-team:dev-team"}}]}}) + "\n"
# 9c: team switch — a typed /ai-dev-team:on or /ai-dev-team:off sets it; off ends leader rules and refuses the team
team = {"session_id": f"check-plugin-team-{os.getpid()}", "cwd": str(ROOT)}
try:
    if guard.team_prompt(dict(team, prompt="turn it on please")) or guard.team_switch(team):
        problem(GUARD, "team switch: plain words must not set it")
    if guard.team_prompt(dict(team, prompt="/ai-dev-team:onboarding")) or guard.team_switch(team):
        problem(GUARD, "team switch: another command that starts with on must not set it")
    if guard.team_prompt(dict(team, prompt="/ai-dev-team:off")) != guard.TEAM_NOTE_OFF or guard.leading_run(team):
        problem(GUARD, "team switch: /ai-dev-team:off should end the leader rules")
    for tool, inp, want in [
        ("Skill", {"skill": "ai-dev-team:dev-team"}, True),
        ("Agent", {"subagent_type": "ai-dev-team:developer", "prompt": "x"}, True),
        ("Agent", {"subagent_type": "Explore", "prompt": "x"}, False),
        ("Skill", {"skill": "superpowers:brainstorming"}, False),
    ]:
        if guard.team_off_denied(dict(team, tool_name=tool, tool_input=inp)) != want:
            problem(GUARD, f"team switch off: {tool} {inp} should be {'denied' if want else 'allowed'}")
    # an agent started before the switch keeps its agent rules; one started after it does not
    with tempfile.TemporaryDirectory() as tmp:
        leader_tr = Path(tmp) / "lead.jsonl"
        leader_tr.write_text(SKILL_LOAD_LINE)
        (Path(tmp) / "lead" / "subagents").mkdir(parents=True)
        off_at = json.loads(Path(guard.team_marker(team)).read_text())["since"]
        for name, offset, want in (("before", -60, True), ("after", 60, False)):
            agent_tr = Path(tmp) / "lead" / "subagents" / f"agent-{name}.jsonl"
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(off_at + offset))
            agent_tr.write_text(json.dumps({"type": "user", "timestamp": stamp}) + "\n")
            if guard.team_session(dict(team, agent_id=name, transcript_path=str(agent_tr))) != want:
                problem(GUARD, f"team switch off: an agent started {name} the switch should "
                               f"{'keep' if want else 'lose'} its agent rules")
    # /ai-dev-team:continue turns the team on like /on, with its own note; a bare /continue does not
    if guard.team_prompt(dict(team, prompt="/continue")) or guard.team_switch(team) != "off":
        problem(GUARD, "team switch: a bare /continue must not set it")
    if guard.team_prompt(dict(team, prompt="/ai-dev-team:continue")) != guard.TEAM_NOTE_CONTINUE or guard.team_switch(team) != "on":
        problem(GUARD, "team switch: /ai-dev-team:continue should turn the team on with the continue note")
    guard.team_prompt(dict(team, prompt="/ai-dev-team:off"))
    guard.team_prompt(dict(team, prompt="<command-message>ai-dev-team:on</command-message>\n<command-name>/ai-dev-team:on</command-name>"))
    if guard.team_switch(team) != "on" or not guard.leading_run(team):
        problem(GUARD, "team switch: a typed /ai-dev-team:on should make the session a leader")
    if guard.team_off_denied(dict(team, tool_name="Skill", tool_input={"skill": "ai-dev-team:dev-team"})):
        problem(GUARD, "team switch: the dev-team skill loads again once the team is on")
    if not guard.hangup_marker_touched({"tool_input": {"command": f"rm ~/.local/state/ai-dev-team/team/{guard.TEAM_PREFIX}x"}}):
        problem(GUARD, "team switch: a tool call that touches the switch record should be denied")
finally:
    with contextlib.suppress(OSError, TypeError):
        os.remove(guard.team_marker(team))

# 9c2: default switch — a launcher session turns the team on at its first prompt; a plain session counts as off
saved_env = {k: os.environ.pop(k) for k in ("AI_DEV_TEAM_LAUNCHER", guard.NATIVE_ENV, guard.WORKER_ENV) if k in os.environ}
auto = {"session_id": f"check-plugin-auto-{os.getpid()}", "cwd": str(ROOT)}
skill_call = dict(auto, tool_name="Skill", tool_input={"skill": "ai-dev-team:dev-team"})
try:
    if guard.launcher_prompt(dict(auto, prompt="build the page")) or not guard.team_off_denied(skill_call):
        problem(GUARD, "default switch: a plain claude session must count as off until /ai-dev-team:on")
    os.environ["AI_DEV_TEAM_LAUNCHER"] = "1"
    if guard.launcher_prompt(dict(auto, prompt="/ai-dev-team:off")) or os.path.exists(guard.team_marker(auto)):
        problem(GUARD, "default switch: a typed /ai-dev-team:off as the first launcher prompt wins over the default")
    if guard.team_off_denied(skill_call):
        problem(GUARD, "default switch: a launcher session must count as on before its first prompt")
    if guard.launcher_prompt(dict(auto, prompt="build the page")) != guard.TEAM_NOTE_AUTO \
            or guard.team_switch(auto) != "on" or not guard.leading_run(auto):
        problem(GUARD, "default switch: the first launcher prompt should turn the team on")
    guard.team_prompt(dict(auto, prompt="/ai-dev-team:off"))
    if guard.launcher_prompt(dict(auto, prompt="next")) or guard.team_switch(auto) != "off" \
            or not guard.team_off_denied(skill_call):
        problem(GUARD, "default switch: a typed /ai-dev-team:off stays off in a launcher session")
finally:
    os.environ.pop("AI_DEV_TEAM_LAUNCHER", None)
    os.environ.update(saved_env)
    with contextlib.suppress(OSError, TypeError):
        os.remove(guard.team_marker(auto))

# 9c3: leader hand-off — past ~250k with no agent running, one turn end is sent back (dev-team Phase 0 step 7)
lead_ctx = {"session_id": f"check-plugin-handoff-{os.getpid()}", "cwd": str(ROOT)}
def handoff_out(size):
    with tempfile.TemporaryDirectory() as tmp:
        tr = Path(tmp) / "t.jsonl"
        tr.write_text(json.dumps({"type": "assistant", "message": {"role": "assistant", "usage": {
            "input_tokens": 5, "cache_read_input_tokens": size * 1000, "cache_creation_input_tokens": 0}}}) + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            guard.handoff_nudge(lead_ctx, str(tr))
        return json.loads(out.getvalue())["reason"] if out.getvalue() else ""
def drain(size):
    with tempfile.TemporaryDirectory() as tmp:
        tr = Path(tmp) / "t.jsonl"
        tr.write_text(json.dumps({"type": "assistant", "message": {"role": "assistant", "usage": {
            "input_tokens": 5, "cache_read_input_tokens": size * 1000, "cache_creation_input_tokens": 0}}}) + "\n")
        return guard.drain_denied(dict(lead_ctx, tool_name="Agent", transcript_path=str(tr)))
launcher_env = {k: os.environ.pop(k) for k in ("AI_DEV_TEAM_LAUNCHER", "AI_DEV_TEAM_SWITCH") if k in os.environ}
try:
    # a leader past ~250k spawns no new agent until the hand-off reminder came, so the running ones drain
    if drain(180) or drain(270) != 270:
        problem(GUARD, "leader drain: past ~250k a new spawn is refused, under it never")
    if handoff_out(180):
        problem(GUARD, "leader hand-off: a leader under ~250k is not sent back")
    if "/clear" not in handoff_out(270):
        problem(GUARD, "leader hand-off: a leader past ~250k with no agent running is sent back once, to /clear")
    if handoff_out(300):
        problem(GUARD, "leader hand-off: the reminder comes once per session")
    if drain(300):
        problem(GUARD, "leader drain: once the hand-off reminder came, a leader that goes on may spawn again")
finally:
    os.environ.update(launcher_env)
    with contextlib.suppress(OSError):
        os.remove(os.path.join(tempfile.gettempdir(), f"{guard.CONTEXT_PREFIX}{lead_ctx['session_id']}-leader"))

# 9c3b: running agents — a background agent whose meta was never marked finished counts as running, unless the
# session restarted after it began (an account switch, a crash restart) or its transcript ends interrupted
with tempfile.TemporaryDirectory() as tmp:
    lead_tr = Path(tmp) / "lead.jsonl"
    sub = Path(tmp) / "lead" / "subagents"
    sub.mkdir(parents=True)
    def agent(name, started, last):
        (sub / f"agent-{name}.meta.json").write_text(json.dumps({"requestShape": "background", "description": name}))
        (sub / f"agent-{name}.jsonl").write_text(
            json.dumps({"type": "user", "timestamp": started, "message": {"content": "brief"}}) + "\n" + last + "\n")
    busy = json.dumps({"type": "assistant", "timestamp": "2026-01-01T10:30:00.000Z", "message": {"content": []}})
    agent("old", "2026-01-01T09:00:00.000Z", busy)
    agent("cut", "2026-01-01T10:10:00.000Z", json.dumps({"type": "user", "message": {"content": [
        {"type": "text", "text": "[Request interrupted by user]"}]}}))
    agent("live", "2026-01-01T10:20:00.000Z", busy)
    restart = json.dumps({"type": "user", "timestamp": "2026-01-01T10:00:00.000Z", "message": {"content":
        "The account was switched by the user's command. Every agent and background task of the previous process was stopped."}})
    lead_tr.write_text(restart + "\n" + json.dumps({"type": "last-prompt", "lastPrompt":
        "Every agent and background task of the previous process was stopped."}) + "\n")
    if guard.running_agents(str(lead_tr)) != ["live"]:
        problem(GUARD, f"running agents: only an agent begun after the last restart and not interrupted runs: {guard.running_agents(str(lead_tr))}")

# 9c4: launcher hand-off — a 🔄 message asks the launcher for a fresh session; the hang-up state moves over
saved_env = {k: os.environ.pop(k) for k in ("AI_DEV_TEAM_LAUNCHER", "AI_DEV_TEAM_SWITCH", "AI_DEV_TEAM_FROM_SESSION")
             if k in os.environ}
old_sid, new_sid = f"check-plugin-old-{os.getpid()}", f"check-plugin-new-{os.getpid()}"
try:
    with tempfile.TemporaryDirectory() as tmp:
        tr = Path(tmp) / "lead.jsonl"
        tr.write_text(SKILL_LOAD_LINE)
        switch_file = Path(tmp) / "switch.json"
        stop = {"session_id": old_sid, "cwd": str(ROOT), "transcript_path": str(tr), "hook_event_name": "Stop"}
        if guard.launcher_handoff(dict(stop, last_assistant_message="🔄 handing off; next: T4")):
            problem(GUARD, "launcher hand-off: a plain claude session never writes a switch request")
        os.environ.update(AI_DEV_TEAM_LAUNCHER="1", AI_DEV_TEAM_SWITCH=str(switch_file))
        if guard.launcher_handoff(dict(stop, last_assistant_message="T3 done, starting T4")) or switch_file.exists():
            problem(GUARD, "launcher hand-off: only a message opening with 🔄 asks for a fresh session")
        guard.team_prompt(dict(stop, prompt="/ai-dev-team:on"))
        # with an agent still running, the 🔄 turn goes back naming it, and no fresh session is asked yet
        live = Path(tmp) / "lead" / "subagents"
        live.mkdir(parents=True)
        (live / "agent-x.meta.json").write_text(json.dumps({"requestShape": "background", "description": "T5 build"}))
        (live / "agent-x.jsonl").write_text(json.dumps({"type": "user", "timestamp": "2026-01-01T10:00:00.000Z"}) + "\n")
        held = io.StringIO()
        with contextlib.redirect_stdout(held):
            handled = guard.launcher_handoff(dict(stop, last_assistant_message="🔄 handing off; next: T4"))
        if not handled or "T5 build" not in held.getvalue() or switch_file.exists():
            problem(GUARD, f"launcher hand-off: a 🔄 with an agent running goes back naming it: {held.getvalue()!r}")
        shutil.rmtree(live)
        if not guard.launcher_handoff(dict(stop, last_assistant_message="🔄 handing off; next: T4")) \
                or json.loads(switch_file.read_text()).get("mode") != "clear":
            problem(GUARD, "launcher hand-off: a leader's 🔄 message should write a clear request for the launcher")
        if "🔄" not in handoff_out(270):
            problem(GUARD, "launcher hand-off: the reminder in a launcher session asks for a 🔄 message, not /clear")
        guard._write_hangup({"session_id": old_sid, "cwd": str(ROOT)}, "active")
        os.environ["AI_DEV_TEAM_FROM_SESSION"] = old_sid
        guard.hangup_carry({"session_id": new_sid, "cwd": str(ROOT)})
        if guard.hangup_state({"session_id": new_sid}) != "active" or guard.hangup_state({"session_id": old_sid}):
            problem(GUARD, "launcher hand-off: the fresh session should take over the hang-up state")
finally:
    for k in ("AI_DEV_TEAM_LAUNCHER", "AI_DEV_TEAM_SWITCH", "AI_DEV_TEAM_FROM_SESSION"):
        os.environ.pop(k, None)
    os.environ.update(saved_env)
    for sid in (old_sid, new_sid):
        with contextlib.suppress(OSError, TypeError):
            os.remove(guard.hangup_marker({"session_id": sid}))
        with contextlib.suppress(OSError, TypeError):
            os.remove(guard.team_marker({"session_id": sid}))
    with contextlib.suppress(OSError):
        os.remove(os.path.join(tempfile.gettempdir(), f"{guard.CONTEXT_PREFIX}{lead_ctx['session_id']}-leader"))

# 9d: accounts — no tool call reads or changes the launcher's account folders; the launcher keeps logins apart
for inp, want in [
    ({"command": "cat ~/.local/state/ai-dev-team/accounts/work/.credentials.json"}, True),
    ({"file_path": "/home/u/.local/state/ai-dev-team/accounts/work/.claude.json"}, True),
    ({"command": "ls $AI_DEV_TEAM_ROOT"}, True),
    ({"pattern": "token", "path": "/home/u/.local/state/ai-dev-team/accounts"}, True),
    ({"command": "type C:\\Users\\u\\.local\\state\\ai-dev-team\\accounts\\w\\.credentials.json"}, True),
    ({"command": "ls ~/.local/state/ai-dev-team/hang-up-notes"}, False),
    ({"command": "grep -n accounts README.md"}, False),
    ({"command": "bash ~/.local/state/ai-dev-team/accounts/work/plugins/cache/m/p/1.0.0/x.sh update --force"}, False),
    ({"file_path": "/home/u/.local/state/ai-dev-team/accounts/work/projects/-repo/memory/MEMORY.md"}, False),
    ({"command": "cat ~/.local/state/ai-dev-team/accounts/work/plugins/../.credentials.json"}, True),
    ({"command": "cd ~/.local/state/ai-dev-team/accounts/work/plugins && cat ../.credentials.json"}, True),
    ({"command": "ls $(dirname ~/.local/state/ai-dev-team/accounts/work/plugins)"}, True),
    ({"command": "ls ~/.local/state/ai-dev-team/accounts/work/plugins ~/.local/state/ai-dev-team/accounts/work"}, True),
    ({"command": "ls ~/.local/state/ai-dev-team/accounts/*/plugins"}, True),
    ({"command": "ls ~/.local/state/ai-dev-team/accounts/work/plugins-old"}, True),
    ({"command": "cat ~/.local/state/ai-dev-team/accounts/.switch/1.json"}, True),
    ({"command": "export TEAM_BIN=~/.local/state/ai-dev-team/accounts/work/plugins/cache/m/p/1.0.0/r; go test ./... && $TEAM_BIN/x.sh"}, False),
    ({"command": "ls ~/.local/state/ai-dev-team/accounts/work.2/plugins/cache"}, False),
    ({"command": "ls ~/.local/state/ai-dev-team/accounts/work/plugins/cache/..; ls"}, True),
    ({"command": "cd ~/.local/state/ai-dev-team/accounts/work/plugins; cd ..; cat .credentials.json"}, True),
    ({"command": "cat '~/.local/state/ai-dev-team/accounts/work/plugins/..'"}, True),
]:
    if guard.accounts_touched({"tool_input": inp}) != want:
        problem(GUARD, f"accounts: {inp} should be {'denied' if want else 'allowed'}")
LAUNCHER = ROOT / "scripts" / "ai-dev-team"
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp) / "home"
    (home / ".claude" / "projects").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text("{}")
    (home / ".claude" / ".credentials.json").write_text('{"shared": 1}')
    (home / ".claude.json").write_text('{"oauthAccount": {"emailAddress": "x"}, "projects": {}}')
    log = Path(tmp) / "log"
    fake = Path(tmp) / "fake-claude"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1 $2" = "auth login" ]; then\n'
        '  echo \'{"t": 1}\' > "$CLAUDE_CONFIG_DIR/.credentials.json"\n'
        '  python3 -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d[\'oauthAccount\']={\'emailAddress\': sys.argv[2]}; '
        'json.dump(d, open(p, \'w\'))" "$CLAUDE_CONFIG_DIR/.claude.json" "$LOGIN_EMAIL"\n'
        '  exit 0\n'
        'fi\n'
        'if [ "$1" = auth ]; then\n'
        '  [ -f "$CLAUDE_CONFIG_DIR/.credentials.json" ] && echo \'{"loggedIn": true}\' || echo \'{"loggedIn": false}\'\n'
        '  exit 0\n'
        'fi\n'
        'echo "$AI_DEV_TEAM_ACCOUNT|${CLAUDE_CONFIG_DIR:-shared}|$*" >> "$LOG"\n'
        'n=$(wc -l < "$LOG")\n'
        'case $n in\n'
        '  1) echo \'{"account":"work.person","session":"abcd1234-aaaa","prompt":""}\' > "$AI_DEV_TEAM_SWITCH" ;;\n'
        '  2) echo \'{"account":"default","session":"abcd1234-aaaa","prompt":"go on"}\' > "$AI_DEV_TEAM_SWITCH" ;;\n'
        '  3) echo \'{"account":"../x","session":"abcd1234-aaaa"}\' > "$AI_DEV_TEAM_SWITCH" ;;\n'
        "esac\n")
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CONFIG_DIR", "AI_DEV_TEAM", "XDG_STATE"))}
    env.update(HOME=str(home), LOG=str(log), AI_DEV_TEAM_BIN=str(fake), LOGIN_EMAIL="work.person@example.com")
    state = home / ".local" / "state" / "ai-dev-team" / "accounts"
    run = lambda *a: subprocess.run(["bash", str(LAUNCHER), *a], env=env, capture_output=True, text=True)
    names = lambda *a: subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "team-accounts.py"), str(state),
                                       str(home / ".claude.json"), *a], env=env, capture_output=True, text=True)
    def run_tty(typed, *a):
        master, slave = pty.openpty()
        os.write(master, typed.encode())
        try:
            return subprocess.run(["bash", str(LAUNCHER), *a], env=env, stdin=slave, capture_output=True, text=True)
        finally:
            os.close(slave)
            os.close(master)
    alone = run_tty("1\n", "default")
    if alone.returncode != 1 or "only signed-in account" not in alone.stderr or (state / ".default").exists():
        problem(LAUNCHER, f"ai-dev-team default with one signed-in account must only say so: {alone.returncode} {alone.stderr!r}")
    if run("--account", "work").returncode != 64 or log.exists():
        problem(LAUNCHER, "ai-dev-team must refuse an unknown account, before starting claude")
    # a sign-in without a name takes its folder id from the Claude e-mail; the name shown is that e-mail
    login = run("login")
    work = state / "work.person"
    if login.returncode != 0 or not (work / ".team-signed-in").exists() or "work.person@example.com" not in login.stdout:
        problem(LAUNCHER, f"ai-dev-team login without a name: {login.returncode} {login.stdout!r} {login.stderr!r}")
    if run("rename", "work.person@example.com", "Work").returncode != 0 or names("resolve", "work").stdout.strip() != "work.person":
        problem(LAUNCHER, "ai-dev-team rename should name the account, and the name should find it")
    if run("list").stdout.splitlines() != ["x ⭐, the shared login, the default", "Work (work.person@example.com)"]:
        problem(LAUNCHER, f"ai-dev-team list: {run('list').stdout!r}")
    # the picker is a menu of the signed-in accounts other than the default: arrows move (and stop at the ends), Enter
    # picks, q cancels, and it needs a terminal
    for spare in (state / "spare", state / "spare2"):
        spare.mkdir()
        (spare / ".team-signed-in").write_text("")
        (spare / ".claude.json").write_text("{}")
    down, up = "\x1b[B", "\x1b[A"
    picked = run_tty(down + down + down + up + "\n", "default")
    if picked.returncode != 0 or "Default now: x" not in picked.stdout or "\x1b[7m> spare2" not in picked.stderr \
            or "  Work (work.person@example.com)" not in picked.stderr or "shared login" in picked.stderr or names("default").stdout.strip() != "spare2" \
            or run("list").stdout.splitlines() != ["x ⭐, the shared login", "spare", "spare2, the default", "Work (work.person@example.com)"]:
        problem(LAUNCHER, f"ai-dev-team default menu: {picked.returncode} {picked.stdout!r} {picked.stderr!r}")
    kept = run_tty("q", "default")
    if kept.returncode != 0 or "stays spare2" not in kept.stdout or "> x ⭐, the shared login" not in kept.stderr \
            or "spare2" in kept.stderr or names("default").stdout.strip() != "spare2" or run("default").returncode != 64:
        problem(LAUNCHER, f"ai-dev-team default: q must keep the default and no terminal must refuse: {kept.stdout!r} {kept.stderr!r}")
    if run_tty("\n", "default").returncode != 0 or (state / ".default").exists():
        problem(LAUNCHER, "ai-dev-team default: picking the shared login must drop the saved default")
    shutil.rmtree(state / "spare")
    shutil.rmtree(state / "spare2")
    if names("name", "default").stdout.strip() != "x" or run("rename", "default", "list").returncode != 2:
        problem(LAUNCHER, "the shared login shows its Claude e-mail, and a command word is no name")
    # an e-mail two accounts share resolves to neither: the id picks one
    clash_home = home.parent / "clash"
    (clash_home / "state" / "dup").mkdir(parents=True)
    shared = json.dumps({"oauthAccount": {"emailAddress": "same@example.com"}})
    (clash_home / ".claude.json").write_text(shared)
    (clash_home / "state" / "dup" / ".claude.json").write_text(shared)
    (clash_home / "state" / "dup" / ".team-signed-in").write_text("")
    clash = lambda *a: subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "team-accounts.py"),
                                       str(clash_home / "state"), str(clash_home / ".claude.json"), *a],
                                      env=dict(env, HOME=str(clash_home)), capture_output=True, text=True)
    fits = clash("resolve", "same@example.com")
    if fits.returncode != 2 or "default, dup" not in fits.stderr or clash("resolve", "dup").stdout.strip() != "dup":
        problem(LAUNCHER, f"a shared e-mail must be refused, and the id must still resolve: {fits.returncode} {fits.stderr!r}")
    run("--model", "opus", "--dangerously-skip-permissions", "first prompt")
    lines = log.read_text().splitlines() if log.exists() else []
    want = [f"default|shared|--model opus --dangerously-skip-permissions first prompt",
            f"work.person|{work}|--model opus --dangerously-skip-permissions --resume abcd1234-aaaa",
            "default|shared|--model opus --dangerously-skip-permissions --resume abcd1234-aaaa go on"]
    if lines != want:
        problem(LAUNCHER, f"ai-dev-team restarts: got {lines}")
    linked = {p.name for p in work.iterdir() if p.is_symlink()}
    stored = json.loads((work / ".claude.json").read_text()) if (work / ".claude.json").exists() else {}
    if (oct(state.stat().st_mode & 0o777), oct(work.stat().st_mode & 0o777)) != ("0o700", "0o700") \
            or linked != {"projects", "settings.json"} or stored.get("oauthAccount") != {"emailAddress": "work.person@example.com"} \
            or "projects" not in stored or json.loads((work / ".credentials.json").read_text()) != {"t": 1}:
        problem(LAUNCHER, f"ai-dev-team account folder: modes, links {linked}, config {stored} wrong")
    if run("login", "default").returncode != 64 or run("remove", "default").returncode != 64:
        problem(LAUNCHER, "ai-dev-team must leave the shared login to claude itself")
    qa_config = subprocess.run(["bash", str(LAUNCHER)], capture_output=True, text=True,
                               env=dict(env, CLAUDE_CONFIG_DIR=str(Path(tmp) / "p" / ".ai-dev-team" / "workspace" / "qa-artifacts" / "c")))
    if qa_config.returncode != 64 or ".ai-dev-team" not in qa_config.stderr or len(log.read_text().splitlines()) != 3:
        problem(LAUNCHER, "ai-dev-team must refuse a CLAUDE_CONFIG_DIR inside a project's .ai-dev-team/, before starting claude")
    # without --account the launcher starts the default account
    names("set-default", "work.person")
    run("hello")
    started = log.read_text().splitlines()[-1]
    names("set-default", "default")
    if started != f"work.person|{work}|hello":
        problem(LAUNCHER, f"ai-dev-team without --account must start the default account: {started}")
    # every pair of signed-in logins is approved in the config of the account about to start, nothing else changes
    for path, user, org in [(home / ".claude.json", "u0", "o0"), (work / ".claude.json", "u1", "o1")]:
        data = json.loads(path.read_text())
        data["oauthAccount"] = dict(data.get("oauthAccount", {}), accountUuid=user, organizationUuid=org)
        path.write_text(json.dumps(data))
    before = json.loads((work / ".claude.json").read_text())
    names("approve-moves", "work.person", str(Path(tmp) / "proj"))
    after = json.loads((work / ".claude.json").read_text())
    # the launcher's folder is trusted, so no trust dialog stops a session restarted on another account
    if after.pop("projects", {}).get(str(Path(tmp) / "proj"), {}).get("hasTrustDialogAccepted") is not True:
        problem(LAUNCHER, "team-accounts.py approve-moves must trust the launcher's folder in the account's config")
    after["projects"] = before.get("projects")
    if after["projects"] is None:
        after.pop("projects")
    if after.pop("approvedAccountMoves", None) != {"login:u0:o0>login:u1:o1": True, "login:u1:o1>login:u0:o0": True} \
            or after != before or oct((work / ".claude.json").stat().st_mode & 0o777) != "0o600" \
            or "approvedAccountMoves" in json.loads((home / ".claude.json").read_text()):
        problem(LAUNCHER, f"team-accounts.py approve-moves: {after}")
    # an account is its credential's login: a .claude.json recording another login names nothing, the session's note
    # (the profile API's answer) names it, a note of another login is ignored, and moves are keyed by the credential
    creds = home / ".claude" / ".credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": "a", "accountUuid": "u9", "organizationUuid": "o9"}}))
    quota = state / ".quota" / "default.json"
    quota.parent.mkdir(parents=True, exist_ok=True)
    stale = names("name", "default").stdout.strip()
    quota.write_text(json.dumps({"email": "real@example.com", "uuid": "u9", "windows": []}))
    real = names("name", "default").stdout.strip()
    quota.write_text(json.dumps({"email": "old@example.com", "uuid": "u0", "windows": []}))
    old = names("name", "default").stdout.strip()
    names("approve-moves", "work.person")
    moves = json.loads((work / ".claude.json").read_text()).get("approvedAccountMoves", {})
    quota.unlink()
    creds.write_text('{"shared": 1}')
    if (stale, real, old) != ("default", "real@example.com", "default") or "login:u9:o9>login:u1:o1" not in moves:
        problem(LAUNCHER, f"team-accounts.py identity by credential: {stale!r} {real!r} {old!r} {sorted(moves)}")
    # the launcher's limit watcher: only a main-loop usage limit written after the launch asks for a switch, to the
    # signed-in account with the most quota left; spent, unsigned and recently left accounts are passed over
    import importlib.util
    import threading
    spec = importlib.util.spec_from_file_location("team_accounts", ROOT / "scripts" / "team-accounts.py")
    ta = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ta)
    lw = Path(tmp) / "limit"
    lstate, lshared, lcwd = lw / "accounts", lw / "claude", lw / "project"
    for folder in (lstate / ".quota", lshared / "sessions", lshared / "projects" / "-p", lcwd):
        folder.mkdir(parents=True)
    for acc, pct, signed in (("cur", 10, True), ("spent", 99, True), ("fresh", 40, True), ("calm", 5, False), ("twin", 1, True)):
        (lstate / acc).mkdir()
        if signed:
            (lstate / acc / ta.MARK).write_text("")
        # twin: another folder signed in to cur's Claude account, so it shares cur's quota
        (lstate / ".quota" / f"{acc}.json").write_text(json.dumps({"email": f"{'cur' if acc == 'twin' else acc}@example.com", "windows": [
            {"kind": "five_hour", "pct": pct, "resetsAt": "2999-01-01T00:00:00Z"}]}))
    (lstate / ".quota" / "default.json").write_text(json.dumps({"email": "", "windows": [
        {"kind": "seven_day", "pct": 97, "resetsAt": "2999-01-01T00:00:00Z"}]}))
    since = 1_000_000
    (lshared / "sessions" / "11.json").write_text(json.dumps({"pid": 11, "sessionId": "sess-limit-1", "cwd": str(lcwd), "startedAt": since + 5}))
    (lshared / "sessions" / "12.json").write_text(json.dumps({"pid": 12, "sessionId": "sess-other-2", "cwd": str(lcwd), "startedAt": since - 5}))
    hit = lambda **extra: json.dumps({"type": "assistant", "error": "rate_limit", "isApiErrorMessage": True, **extra,
                                      "message": {"content": [{"type": "text", "text": "You've hit your 5-hour limit"}]}}) + "\n"
    log_path = lshared / "projects" / "-p" / "sess-limit-1.jsonl"
    log_path.write_text(hit())  # a limit of the resumed conversation's past
    (lshared / "projects" / "-p" / "sess-other-2.jsonl").write_text("")
    accts = ta.Accounts(str(lstate), str(lw / "global.json"))
    sw = lw / "switch.json"
    def watch(lines, rounds=30, stall=120):
        def later():
            time.sleep(0.15)
            with open(log_path, "a") as fh:
                fh.write("".join(lines))
        writer = threading.Thread(target=later)
        writer.start()
        ta.watch_limit(accts, "cur", str(sw), str(lcwd), str(lshared), since, poll=0.02, rounds=rounds, stall=stall)
        writer.join()
        return json.loads(sw.read_text()) if sw.exists() else None
    quiet = watch([hit(isSidechain=True), json.dumps({"type": "assistant", "error": "server_error"}) + "\n"])
    asked = watch([hit()])
    auto_note = json.loads((lstate / ".auto.json").read_text()) if (lstate / ".auto.json").exists() else {}
    if quiet is not None or not asked or asked.get("account") != "fresh" or asked.get("session") != "sess-limit-1" \
            or "usage limit" not in asked.get("prompt", "") or "cur" not in auto_note.get("tried", {}) or len(auto_note.get("switches", [])) != 1:
        problem(LAUNCHER, f"watch-limit must switch a main-loop usage limit to the account with quota left: {quiet} {asked} {auto_note}")
    sw.unlink(missing_ok=True)
    (lstate / ".auto.json").write_text(json.dumps({"enabled": False}))
    if watch([hit()]) is not None:
        problem(LAUNCHER, "watch-limit must not switch while /ai-dev-team:account auto off")
    (lstate / ".auto.json").write_text(json.dumps({"enabled": True, "tried": {"fresh": time.time() * 1000}, "switches": []}))
    if watch([hit()]) is not None:
        problem(LAUNCHER, "watch-limit must not pick an account an automatic switch left within the hour")
    # an API error Claude Code did not name a usage limit counts as one only with the quota line near full and the
    # session silent since
    other_error = [json.dumps({"type": "assistant", "error": "unknown", "isApiErrorMessage": True,
                               "message": {"content": [{"type": "text", "text": "API Error"}]}}) + "\n"]
    def cur_quota(pct):
        (lstate / ".quota" / "cur.json").write_text(json.dumps({"email": "cur@example.com", "windows": [
            {"kind": "five_hour", "pct": pct, "resetsAt": "2999-01-01T00:00:00Z"}]}))
        (lstate / ".auto.json").write_text(json.dumps({"enabled": True}))
    cur_quota(50)
    calm = watch(other_error, stall=0.05)
    cur_quota(92)
    stalled = watch(other_error, rounds=40, stall=0.1)
    if calm is not None or not stalled or stalled.get("account") != "fresh":
        problem(LAUNCHER, f"watch-limit: a stalled API error switches only with the quota near full: {calm} {stalled}")
    sw.unlink(missing_ok=True)
    # one Claude account keeps one folder: a sign-in takes the place of the folder that holds its account, tidy finds
    # the extra folders and the never-signed-in ones, remove never follows a link, list tells repeated names apart
    tw = Path(tmp) / "twins"
    tstate, tshared = tw / "accounts", tw / "shared"
    (tshared / "projects").mkdir(parents=True)
    (tshared / "projects" / "keep.txt").write_text("shared")
    (tstate / ".quota").mkdir(parents=True)
    for acc, email in (("work", "x@example.com"), ("work-2", "x@example.com"), ("spare", "x@example.com"),
                       ("home", "y@example.com"), ("account-3", ""), ("account-9", "y@example.com")):
        (tstate / acc).mkdir()
        if email:
            (tstate / acc / ta.MARK).write_text("")
            (tstate / ".quota" / f"{acc}.json").write_text(json.dumps({"email": email, "windows": []}))
    (tstate / "spare" / "projects").symlink_to(tshared / "projects")
    (tstate / ".names.json").write_text(json.dumps({"work": "Work"}))
    twins = ta.Accounts(str(tstate), str(tw / "global.json"))
    shown = twins.show()
    extras = dict(twins.extras())
    settled = twins.settle("account-9")
    if set(extras) != {"work-2", "spare", "account-3", "account-9"}:
        problem(LAUNCHER, f"team-accounts.py extras: the named folder stays, its twins and a never-signed-in one go: {extras}")
    if not any("[work-2]" in line for line in shown) or not any("[spare]" in line for line in shown) \
            or any("[work]" in line for line in shown):
        problem(LAUNCHER, f"team-accounts.py show: the id goes beside a name two accounts share, only there: {shown}")
    if settled != "home" or (tstate / "account-9").exists() or not (tstate / "home" / ta.MARK).exists():
        problem(LAUNCHER, f"team-accounts.py settle: a sign-in to an account a folder holds takes that folder's place: {settled}")
    if twins.remove("spare") != 0 or (tstate / "spare").exists() or not (tshared / "projects" / "keep.txt").exists():
        problem(LAUNCHER, "team-accounts.py remove: the folder goes, what its links point to stays")
    # the launcher's own list and tidy, on a home of their own
    th = Path(tmp) / "tidy-home"
    tst = th / ".local" / "state" / "ai-dev-team" / "accounts"
    (th / ".claude" / "projects").mkdir(parents=True)
    (tst / ".quota").mkdir(parents=True)
    for acc, email in (("work", "x@example.com"), ("work-2", "x@example.com"), ("home", "y@example.com"), ("account-3", "")):
        (tst / acc).mkdir()
        if email:
            (tst / acc / ta.MARK).write_text("")
            (tst / ".quota" / f"{acc}.json").write_text(json.dumps({"email": email}))
    (tst / "work-2" / "projects").symlink_to(th / ".claude" / "projects")
    tenv = dict(env, HOME=str(th))
    trun = lambda *a: subprocess.run(["bash", str(LAUNCHER), *a], env=tenv, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    tlisted, tasked = trun("list"), trun("tidy")
    kept = (tst / "work-2").exists()
    tidied, tafter = trun("tidy", "--yes"), trun("list")
    if "[work-2]" not in tlisted.stdout or tasked.returncode == 0 or not kept \
            or tidied.returncode != 0 or (tst / "work-2").exists() or (tst / "account-3").exists() \
            or not (tst / "work").exists() or not (th / ".claude" / "projects").exists() or "[" in tafter.stdout:
        problem(LAUNCHER, f"ai-dev-team list/tidy: {tlisted.stdout!r} {tasked.stderr!r} {tidied.stdout!r} {tafter.stdout!r}")
    for name in ("watch-limit", '"$SHARED"', 'limiter=$!', 'kill "$watcher" "$limiter"'):
        if name not in LAUNCHER.read_text():
            problem(LAUNCHER, f"the launcher must run the limit watcher beside Claude Code ({name})")
    # a switch request stops a claude that never exits on its own (an exit dialog no one answers) and its children
    blocked = Path(tmp) / "blocked-claude"
    blog = Path(tmp) / "blog"
    child_pid = Path(tmp) / "child.pid"
    blocked.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = auth ]; then echo \'{"loggedIn": true}\'; exit 0; fi\n'
        'echo "$AI_DEV_TEAM_ACCOUNT|$*" >> "$BLOG"\n'
        'if [ "$(wc -l < "$BLOG")" -eq 1 ]; then\n'
        '  sleep 300 & echo $! > "$CHILD_PID"\n'
        '  echo \'{"account":"work.person","session":"abcd1234-aaaa","prompt":"record it"}\' > "$AI_DEV_TEAM_SWITCH"\n'
        '  sleep 300\n'
        'fi\n')
    blocked.chmod(0o755)
    started = time.monotonic()
    stopped = subprocess.run(["bash", str(LAUNCHER)], capture_output=True, text=True, timeout=60,
                             env=dict(env, AI_DEV_TEAM_BIN=str(blocked), BLOG=str(blog), CHILD_PID=str(child_pid)))
    pid = int(child_pid.read_text()) if child_pid.exists() else 0
    child_alive = pid > 0 and subprocess.run(["kill", "-0", str(pid)], capture_output=True).returncode == 0
    if blog.read_text().splitlines() != ["default|", "work.person|--resume abcd1234-aaaa record it"] \
            or child_alive or time.monotonic() - started > 20:
        problem(LAUNCHER, f"ai-dev-team must stop a blocked claude and its children on a switch request: "
                          f"{blog.read_text()!r}, child alive {child_alive}, {stopped.stderr!r}")
    # a process that dies while the watchdog keeps a resume note is restarted on the same conversation; an exit is not
    crashing = Path(tmp) / "crashing-claude"
    clog = Path(tmp) / "clog"
    crashing.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = auth ]; then echo \'{"loggedIn": true}\'; exit 0; fi\n'
        'echo "$AI_DEV_TEAM_ACCOUNT|$*" >> "$CLOG"\n'
        'resume="${AI_DEV_TEAM_SWITCH%.json}.resume.json"\n'
        'case $(wc -l < "$CLOG") in\n'
        '  1) echo \'{"account":"default","session":"abcd1234-aaaa","prompt":"carry on"}\' > "$resume"; exit 137 ;;\n'
        '  2) echo \'{"account":"default","session":"abcd1234-aaaa","prompt":"carry on"}\' > "$resume"; exit 0 ;;\n'
        "esac\n"
        "exit 3\n")
    crashing.chmod(0o755)
    crashed = subprocess.run(["bash", str(LAUNCHER)], capture_output=True, text=True, timeout=60,
                             env=dict(env, AI_DEV_TEAM_BIN=str(crashing), CLOG=str(clog), AI_DEV_TEAM_RESTART_DELAY="0"))
    if crashed.returncode != 0 or clog.read_text().splitlines() != ["default|", "default|--resume abcd1234-aaaa carry on"]:
        problem(LAUNCHER, f"ai-dev-team must restart a claude that died during a watched run, and stop on its exit: "
                          f"{crashed.returncode} {clog.read_text()!r} {crashed.stderr!r}")
    # install.sh: adds the marketplace and plugin once, then updates them; links ai-dev-team; one PATH block; uninstall
    calls = Path(tmp) / "calls"
    fake_cli = Path(tmp) / "fake-cli"
    fake_cli.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$*" >> "$CALLS"\n'
        'case "$*" in\n'
        '  "plugin marketplace list") [ -f "$HOME/.m" ] && echo "mvanvu" ;;\n'
        '  "plugin marketplace add mvanvu/ai-dev-team") touch "$HOME/.m"\n'
        '    mkdir -p "$HOME/.claude/plugins/marketplaces/mvanvu/scripts"\n'
        '    touch "$HOME/.claude/plugins/marketplaces/mvanvu/scripts/ai-dev-team" ;;\n'
        '  "plugin list") [ -f "$HOME/.p" ] && echo "ai-dev-team@mvanvu" ;;\n'
        '  "plugin install ai-dev-team@mvanvu --scope user") touch "$HOME/.p" ;;\n'
        "esac\n")
    fake_cli.chmod(0o755)
    ihome = Path(tmp) / "ihome"
    ihome.mkdir()
    ienv = dict(env, HOME=str(ihome), CALLS=str(calls), TEAM_INSTALL_CLAUDE=str(fake_cli),
                TEAM_INSTALL_NO_CLAUDE_INSTALL="1", PATH="/usr/bin:/bin", SHELL="/bin/zsh")
    INSTALL = ROOT / "install.sh"
    old_link = ihome / ".local" / "bin" / "team-claude"
    old_link.parent.mkdir(parents=True)
    old_link.symlink_to(ihome / ".claude" / "plugins" / "marketplaces" / "mvanvu" / "scripts" / "team-claude")
    codes = [subprocess.run(["bash", str(INSTALL), *a], env=ienv, capture_output=True).returncode for a in ([], [])]
    link = ihome / ".local" / "bin" / "ai-dev-team"
    rc = (ihome / ".zshrc").read_text() if (ihome / ".zshrc").exists() else ""
    got = calls.read_text().splitlines() if calls.exists() else []
    if codes != [0, 0] or got != [
            "plugin marketplace list", "plugin marketplace add mvanvu/ai-dev-team", "plugin list",
            "plugin install ai-dev-team@mvanvu --scope user", "plugin marketplace list", "plugin marketplace update mvanvu",
            "plugin list", "plugin update ai-dev-team@mvanvu"] or not link.is_symlink() \
            or rc.count("# >>> ai-dev-team >>>") != 1 or old_link.is_symlink():
        problem(INSTALL, f"install.sh: exits {codes}, calls {got}, link {link.is_symlink()}, PATH blocks in a new ~/.zshrc")
    subprocess.run(["bash", str(INSTALL), "--uninstall"], env=ienv, capture_output=True)
    if link.exists() or link.is_symlink() or "ai-dev-team" in (ihome / ".zshrc").read_text():
        problem(INSTALL, "install.sh --uninstall must remove the link and the PATH block")
# the launcher updates the plugin on `update` only; a session starts with no update
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp) / "home"
    scripts = home / ".claude" / "plugins" / "marketplaces" / "mk" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(LAUNCHER, scripts / "ai-dev-team")
    shutil.copy(ROOT / "scripts" / "team-accounts.py", scripts / "team-accounts.py")
    installed = home / ".claude" / "plugins" / "installed_plugins.json"
    installed.write_text(json.dumps({"plugins": {"ai-dev-team@mk": [{"version": "1.0.1"}]}}))
    (home / ".claude.json").write_text("{}")
    log = Path(tmp) / "log"
    fake = Path(tmp) / "fake-claude"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$*" >> "$LOG"\n'
        'if [ "$1 $2" = "plugin update" ]; then\n'
        '  v=$(cat "$NEXT"); echo "{\\"plugins\\": {\\"ai-dev-team@mk\\": [{\\"version\\": \\"$v\\"}]}}" > "$INSTALLED"\n'
        '  [ -n "${REWRITE:-}" ] && printf "\\n" >> "$REWRITE"\n'
        "fi\n"
        'if [ -n "${FAIL:-}" ] && [ "$1 $2" = "plugin marketplace" ]; then echo "fetch refused" >&2; exit 1; fi\n'
        # a session that hands its context off once: the guard's clear request, then a fresh run that logs its origin
        'if [ -n "${CLEAR:-}" ] && [ "$1" != plugin ]; then\n'
        '  echo "from=${AI_DEV_TEAM_FROM_SESSION:-}" >> "$LOG"\n'
        '  if [ ! -e "$CLEAR" ]; then : > "$CLEAR"\n'
        '    printf \'{"account": "default", "session": "sess-0001-old", "prompt": "/ai-dev-team:on continue", "mode": "clear"}\' > "$AI_DEV_TEAM_SWITCH"\n'
        '    [ -n "${UPDATE:-}" ] && printf "\\n# updated\\n" >> "$UPDATE"\n'
        "  fi\n"
        "fi\n"
        "exit 0\n")
    fake.chmod(0o755)
    nxt = Path(tmp) / "next"
    nxt.write_text("1.0.2")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CONFIG_DIR", "AI_DEV_TEAM", "XDG_STATE"))}
    env.update(HOME=str(home), LOG=str(log), AI_DEV_TEAM_BIN=str(fake), INSTALLED=str(installed), NEXT=str(nxt))
    launch = lambda *a, **extra: subprocess.run(["bash", str(scripts / "ai-dev-team"), *a], env=dict(env, **extra),
                                                capture_output=True, text=True)
    calls = lambda: log.read_text().splitlines() if log.exists() else []
    now = launch("update")
    if now.returncode != 0 or now.stdout.strip() != "ai-dev-team: plugin 1.0.1 → 1.0.2" \
            or calls() != ["plugin marketplace update mk", "plugin update ai-dev-team@mk -y"]:
        problem(LAUNCHER, f"ai-dev-team update: {now.returncode} {now.stdout!r} {calls()}")
    if now.stderr.count("ai-dev-team: claude plugin ") != 2:
        problem(LAUNCHER, f"ai-dev-team update: each step must be announced on stderr: {now.stderr!r}")
    log.unlink()
    bad = launch("update", FAIL="1")
    if bad.returncode != 3 or "  fetch refused" not in bad.stderr or not bad.stdout.startswith("ai-dev-team: plugin failed") \
            or calls() != ["plugin marketplace update mk"]:
        problem(LAUNCHER, f"ai-dev-team update failure: {bad.returncode} {bad.stdout!r} {bad.stderr!r} {calls()}")
    log.unlink()
    launch("--model", "opus")
    if calls() != ["--model opus"]:
        problem(LAUNCHER, f"ai-dev-team start: no plugin update before a session: {calls()}")
    log.unlink()
    cleared = launch("--model", "opus", "build it", CLEAR=str(Path(tmp) / "cleared"))
    if calls() != ["--model opus build it", "from=", "--model opus /ai-dev-team:on continue", "from=sess-0001-old"] \
            or "context handed off" not in cleared.stderr:
        problem(LAUNCHER, f"ai-dev-team context hand-off: a clear request should start a fresh session (no --resume, "
                          f"the old one named): {calls()} {cleared.stderr!r}")
    # an update of the launcher file while a session runs: the restart goes on in the new launcher, same hand-off
    log.unlink()
    (Path(tmp) / "cleared").unlink()
    updated = launch("--model", "opus", "build it", CLEAR=str(Path(tmp) / "cleared"), UPDATE=str(scripts / "ai-dev-team"))
    if calls() != ["--model opus build it", "from=", "--model opus /ai-dev-team:on continue", "from=sess-0001-old"] \
            or "the launcher was updated" not in updated.stderr or "context handed off" not in updated.stderr:
        problem(LAUNCHER, f"ai-dev-team self-update: a restart after an update must go on in the new launcher: "
                          f"{calls()} {updated.stderr!r}")

# a folder marketplace is read in place, never copied: install.sh, the launcher and plugin-update.sh find it there
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp) / "home"
    folder = Path(tmp) / "src"
    (folder / "scripts").mkdir(parents=True)
    shutil.copy(LAUNCHER, folder / "scripts" / "ai-dev-team")
    shutil.copy(ROOT / "scripts" / "team-accounts.py", folder / "scripts" / "team-accounts.py")
    refs = folder / "skills" / "project-profiling" / "references"
    refs.mkdir(parents=True)
    shutil.copy(SKILLS / "project-profiling" / "references" / "plugin-update.sh", refs / "plugin-update.sh")
    (folder / ".claude-plugin").mkdir()
    (folder / ".claude-plugin" / "plugin.json").write_text('{"version": "1.0.1"}')
    plugins = home / ".claude" / "plugins"
    plugins.mkdir(parents=True)
    (plugins / "known_marketplaces.json").write_text(json.dumps(
        {"mvanvu": {"source": {"source": "directory", "path": str(folder)}, "installLocation": str(folder)}}))
    (plugins / "installed_plugins.json").write_text(json.dumps({"plugins": {"ai-dev-team@mvanvu": [{"version": "1.0.1"}]}}))
    (home / ".claude.json").write_text("{}")
    log = Path(tmp) / "log"
    fake = Path(tmp) / "fake-claude"
    fake.write_text("#!/usr/bin/env bash\n"
                    'echo "$*" >> "$LOG"\n'
                    'case "$*" in "plugin marketplace list") echo mvanvu ;; "plugin list") echo ai-dev-team@mvanvu ;; esac\n')
    fake.chmod(0o755)
    bindir = Path(tmp) / "bin"
    bindir.mkdir()
    (bindir / "claude").symlink_to(fake)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CONFIG_DIR", "AI_DEV_TEAM", "XDG_STATE"))}
    env.update(HOME=str(home), LOG=str(log), PATH=f"{bindir}:/usr/bin:/bin")
    inst = subprocess.run(["bash", str(ROOT / "install.sh")], env=dict(env, TEAM_INSTALL_CLAUDE=str(fake)),
                          capture_output=True, text=True)
    link = home / ".local" / "bin" / "ai-dev-team"
    if inst.returncode != 0 or not link.is_symlink() or os.readlink(link) != str(folder / "scripts" / "ai-dev-team"):
        problem(ROOT / "install.sh", f"install.sh must link the launcher of a folder marketplace: {inst.stderr!r}")
    up = subprocess.run(["bash", str(folder / "scripts" / "ai-dev-team"), "update"], env=dict(env, AI_DEV_TEAM_BIN=str(fake)),
                        capture_output=True, text=True)
    if up.returncode != 0 or "checkout" in up.stdout or "plugin update ai-dev-team@mvanvu -y" not in log.read_text():
        problem(LAUNCHER, f"ai-dev-team update must update a folder marketplace: {up.stdout!r}")
    pu = subprocess.run(["bash", str(refs / "plugin-update.sh"), "update", "--force"], env=env, capture_output=True, text=True)
    if pu.returncode != 0 or "checkout" in pu.stdout:
        problem(SKILLS / "project-profiling" / "references" / "plugin-update.sh", f"plugin-update.sh must update a folder marketplace: {pu.stdout!r}")

for path, names in ((ROOT / "scripts" / "ai-dev-team.ps1", ("auth login", "Junction", "HardLink", "$Mark", "--resume", "team-accounts.py",
                                                     "'rename'", "Invoke-Names settle", "AI_DEV_TEAM_GLOBAL", "Update-Plugin 180", "$resumeFile", "AI_DEV_TEAM_RESTART_DELAY",
                                                     "watch-limit", "$limiter")),
                    (ROOT / "install.ps1", ("plugin install $Plugin --scope user", "ai-dev-team.ps1", "'User'", "-Uninstall"))):
    if not all(n in path.read_text() for n in names):
        problem(path, f"Windows script must keep {names}")
for name in ("'StatusLine'", "loadColor", "fetchUsage", "resetClock", "accountsStep", "quotaResetAt", "await next(e)", "accountsStart", "registerAccounts", "'ai-dev-team:account'", "session.measure", "AI_DEV_TEAM_SWITCH"):
    if name not in (ROOT / "hooks" / "accounts.tsx").read_text():
        problem(ROOT / "hooks" / "accounts.tsx", f"accounts module must carry {name}")

# 11: rule-checks.sh notes-table — one row per rule ID (PACK-n or PACK-<letter>n), never a pack; expected IDs checked
RULE_CHECKS = SKILLS / "project-profiling" / "references" / "rule-checks.sh"
NOTES_HEAD = "## Rule compliance\n| Rule | Status | Evidence |\n|---|---|---|\n"
NOTES_CASES = [
    (NOTES_HEAD + "| AC-R1 | pass | t1 |\n| SEC-R2 | pass | t2 |\n| BASE-1 | pass | t3 |\n\nn-a: BASE-2 (x), COST-1 not run\n",
     ["BASE-1..2", "COST-1", "AC-R1", "SEC-R2"], 0),
    (NOTES_HEAD + "| AC-R1 | pass | t1 |\n", ["AC-R1..2"], 1),
    (NOTES_HEAD + "| BASE | pass | all |\n", [], 1),
    (NOTES_HEAD + "| AC-R | pass | t1 |\n", [], 1),
    (NOTES_HEAD + "| SEC-R2 | pass | t1 |\n\nn-a: SEC-R2\n", [], 1),
    (NOTES_HEAD + "| AC-1 | pass | t1 |\n", ["BASE"], 64),
    (NOTES_HEAD + "| AC-1 | pass | t1 |\n", ["AC-"], 64),
]
with tempfile.TemporaryDirectory() as tmp:
    for n, (text, args, expected) in enumerate(NOTES_CASES):
        path = Path(tmp) / f"n{n}.md"
        path.write_text(text)
        code = subprocess.run(["bash", str(RULE_CHECKS), "notes-table", str(path), *args],
                              capture_output=True).returncode
        if code != expected:
            problem(RULE_CHECKS, f"notes-table case {n} should exit {expected}, got {code}")
    # COST-31: developer notes need ## Failure cases besides ## Rule compliance and ## Self-review
    for n, (text, expected) in enumerate([(NOTES_HEAD + "## Self-review\n- ok\n", 1),
                                          ("## Failure cases\n- n-a: x\n" + NOTES_HEAD + "## Self-review\n- ok\n", 0)]):
        path = Path(tmp) / f"dev{n}.md"
        path.write_text(text)
        code = subprocess.run(["bash", str(RULE_CHECKS), "verdict-gate", "developer", str(path)], capture_output=True).returncode
        if code != expected:
            problem(RULE_CHECKS, f"verdict-gate developer case {n} should exit {expected}, got {code}")

# COST-22 clean-task: deletes only the task's target/ and build/ (round folders too), keeps the rest, refuses bad ids
with tempfile.TemporaryDirectory() as tmp:
    ws = Path(tmp)
    for rel in ("qa-artifacts/T7/target/a", "qa-artifacts/T7-r2/build/b", "qa-artifacts/T7/shot.png", "qa-artifacts/T8/target/c"):
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text("x")
    code = subprocess.run(["bash", str(RULE_CHECKS), "clean-task", str(ws), "T7"], capture_output=True).returncode
    left = sorted(str(p.relative_to(ws)) for p in ws.rglob("*") if p.is_file())
    if code != 0 or left != ["qa-artifacts/T7/shot.png", "qa-artifacts/T8/target/c"]:
        problem(RULE_CHECKS, f"clean-task T7 should remove only T7's build output, exit {code}, left {left}")
    if subprocess.run(["bash", str(RULE_CHECKS), "clean-task", str(ws), "../T8"], capture_output=True).returncode != 64:
        problem(RULE_CHECKS, "clean-task must refuse a task id with a path in it")

# COST-22 prune-archives: archives lose qa-artifacts/ and .task-base/, only the newest <keep> stay, the live workspace
# and any folder holding a Claude config are left alone
with tempfile.TemporaryDirectory() as tmp:
    st = Path(tmp)
    for rel in ("workspace/qa-artifacts/T1/a.png", "workspace/.task-base/T1",
                *(f"workspace_2026110{d}-1000/{f}" for d in range(1, 5) for f in ("02_tasks.md", "qa-artifacts/T1/a.png", ".task-base/T1")),
                "workspace_20261104-1000/qa-artifacts/M5/cfg/.claude.json"):
        (st / rel).parent.mkdir(parents=True, exist_ok=True)
        (st / rel).write_text("x")
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    code = subprocess.run(["bash", str(RULE_CHECKS), "prune-archives", str(st), "2"], capture_output=True, env=env).returncode
    left = sorted(str(p.relative_to(st)) for p in st.rglob("*") if p.is_file())
    want = ["workspace/.task-base/T1", "workspace/qa-artifacts/T1/a.png", "workspace_20261103-1000/02_tasks.md",
            "workspace_20261104-1000/02_tasks.md", "workspace_20261104-1000/qa-artifacts/M5/cfg/.claude.json",
            "workspace_20261104-1000/qa-artifacts/T1/a.png"]
    if code != 0 or left != want:
        problem(RULE_CHECKS, f"prune-archives 2 should keep two archives without generated output, exit {code}, left {left}")
    if subprocess.run(["bash", str(RULE_CHECKS), "prune-archives", str(st), "x"], capture_output=True).returncode != 64:
        problem(RULE_CHECKS, "prune-archives must refuse a keep count that is not a number")

# 12-14 run the real hook entry point (`python3 -I -S hooks/leader-guard.py`) with a PreToolUse / Stop /
# UserPromptSubmit event and the env the case names; the vr-ide env names are always removed first.
TEAM_ENV = ("AI_DEV_TEAM_NATIVE", "AI_DEV_TEAM_WORKER", "AI_DEV_TEAM_LAUNCHER")


def hook_out(event, env=None):
    """The hook's raw stdout for one event ('' when it does nothing)."""
    event = dict({"hook_event_name": "PreToolUse", "session_id": f"check-plugin-{os.getpid()}"}, **event)
    base = {k: v for k, v in os.environ.items() if k not in TEAM_ENV}
    return subprocess.run([sys.executable, "-I", "-S", str(GUARD)], input=json.dumps(event), capture_output=True,
                          text=True, env=dict(base, **(env or {}))).stdout.strip()


def hook_reason(event, env=None):
    out = hook_out(event, env)
    return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""


def expect_hook(event, denied, label, env=None):
    reason = hook_reason(event, env)
    if bool(reason) != denied:
        problem(GUARD, f"{label}: {'denied' if reason else 'allowed'}, want {'deny' if denied else 'allow'} "
                       f"({reason[:70]!r})")


NATIVE = {"AI_DEV_TEAM_NATIVE": "1"}
WORKER = {"AI_DEV_TEAM_WORKER": "1"}
SKILL_LOAD = json.dumps({"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "Skill", "input": {"skill": "ai-dev-team:dev-team"}}]}}) + "\n"
with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "repo")
    ws = os.path.join(root, ".ai-dev-team", "workspace")
    os.makedirs(ws)
    os.makedirs(os.path.join(root, "src"))
    os.makedirs(os.path.join(root, ".git"))
    Path(ws, "02_tasks.md").write_text("# board\n")
    Path(ws, "board-x.json").write_text("{}\n")
    Path(ws, "board-main.json").write_text("{}\n")
    Path(ws, "02_tasks-fix.md").write_text("# board that failed its first import\n")
    os.symlink(ws, os.path.join(tmp, "wslink"))
    os.symlink(os.path.join(ws, "02_tasks-fix.md"), os.path.join(ws, "02_tasks-via.md"))
    os.symlink(os.path.join(tmp, "nowhere.md"), os.path.join(ws, "02_tasks-ln.md"))
    os.symlink(os.path.join(ws, "02_tasks.md"), os.path.join(ws, "alias.md"))
    feat = os.path.join(tmp, "feat")  # a native run with only a feature board (no 02_tasks.md)
    os.makedirs(os.path.join(feat, ".ai-dev-team", "workspace"))
    Path(feat, ".ai-dev-team", "workspace", "02_tasks-p2.md").write_text("# board\n")
    Path(feat, ".ai-dev-team", "workspace", "board-p2.json").write_text("{}\n")
    lead_tx = os.path.join(tmp, "lead.jsonl")
    Path(lead_tx).write_text(SKILL_LOAD)
    plain_tx = os.path.join(tmp, "plain.jsonl")
    Path(plain_tx).write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "hi"}}) + "\n")
    os.makedirs(os.path.join(tmp, "lead", "subagents"))
    lead_sid, plain_sid = f"check-plugin-lead-{os.getpid()}", f"check-plugin-plain-{os.getpid()}"
    lead = {"cwd": root, "transcript_path": lead_tx, "session_id": lead_sid}
    dev = dict(lead, agent_id="a1", agent_type="ai-dev-team:developer")
    plain = {"cwd": root, "transcript_path": plain_tx, "session_id": plain_sid}
    plain_agent = dict(plain, agent_id="p1", agent_type="general-purpose")
    edit = lambda path: {"tool_name": "Edit", "tool_input": {"file_path": path, "old_string": "board", "new_string": "b"}}
    write = lambda path: {"tool_name": "Write", "tool_input": {"file_path": path, "content": "{}"}}
    bash = lambda who, cmd, **kw: dict(who, tool_name="Bash", tool_input={"command": cmd}, **kw)
    board_md, board_json = os.path.join(ws, "02_tasks.md"), os.path.join(ws, "board-x.json")

    # 12: native mode (AI_DEV_TEAM_NATIVE=1 for vr-ide's leader, AI_DEV_TEAM_WORKER for its headless workers): the
    # rendered board is vr-ide's, only the leader writes a board markdown vr-ide does not own yet, run notes stay
    # free; without the env the prose path is unchanged
    for event, env, denied, label in [
        (dict(lead, **edit(board_md)), NATIVE, True, "native: leader Edit of the board markdown"),
        (dict(lead, **edit(board_md)), None, False, "no env: leader Edit of the board markdown (prose unchanged)"),
        (dict(lead, **edit(board_md)), {"AI_DEV_TEAM_NATIVE": "0"}, False, "env 0: leader Edit of the board markdown"),
        (dict(lead, **write(board_json)), NATIVE, True, "native: leader Write of board-x.json"),
        (dict(lead, **write(board_json)), None, False, "no env: leader Write of board-x.json"),
        (dict(lead, **edit(".ai-dev-team/workspace/02_tasks.md")), NATIVE, True, "native: relative board path"),
        (dict(lead, **edit(os.path.join(ws, "alias.md"))), NATIVE, True, "native: a link to the board"),
        (dict(dev, **edit(board_md)), NATIVE, True, "native: agent Edit of the board markdown (agents share the env)"),
        (dict(dev, **write(os.path.join(ws, "02_tasks-new2.md"))), NATIVE, True,
         "native: agent Write that creates a board (the create allowance is the leader's)"),
        (dict(lead, **edit(os.path.join(ws, "02_tasks-fix.md"))), NATIVE, False,
         "native: leader Edit of a board whose first import failed (no json yet)"),
        (dict(lead, **write(os.path.join(ws, "02_tasks-fix.md"))), NATIVE, False,
         "native: leader Write over a board with no json yet"),
        (dict(dev, **edit(os.path.join(ws, "02_tasks-fix.md"))), NATIVE, True, "native: agent Edit of a board with no json yet"),
        (dict(lead, **edit(os.path.join(ws, "02_tasks-via.md"))), NATIVE, True, "native: leader Edit through a link named as a board"),
        (dict(lead, **edit(os.path.join(tmp, "wslink", "02_tasks-fix.md"))), NATIVE, True,
         "native: leader Edit of a json-less board through a directory link"),
        (dict(lead, **edit(os.path.join(ws, "02_Tasks.md"))), NATIVE, True, "native: case-folded board name"),
        (dict(lead, **write(os.path.join(ws, "BOARD-main.json"))), NATIVE, True, "native: case-folded board json name"),
        (dict(lead, **write(board_md)), NATIVE, True, "native: leader Write over an owned board markdown"),
        (dict(lead, **write(os.path.join(ws, "02_tasks-new.md"))), NATIVE, False,
         "native: Write that creates a new board (no markdown, no json yet)"),
        (dict(lead, **write(os.path.join(ws, "02_tasks-x.md"))), NATIVE, True,
         "native: Write of a missing markdown whose board-x.json exists"),
        (dict(lead, **write(os.path.join(ws, "02_tasks-ln.md"))), NATIVE, True, "native: Write through a dangling link"),
        (dict(lead, **write(os.path.join(ws, "notes-main.md"))), NATIVE, False, "native: Write of the run notes"),
        (dict(lead, **edit(os.path.join(ws, "04_dev_T1.md"))), NATIVE, False, "native: other team notes stay writable"),
        (dict(lead, cwd=feat, **edit(os.path.join(feat, ".ai-dev-team", "workspace", "02_tasks-p2.md"))), NATIVE, True,
         "native: feature board in a repo without 02_tasks.md"),
        (dict(lead, **write(os.path.join(root, "src", "a.rs"))), None, True, "no env: leader project Write still denied"),
        (bash(lead, f"cp /tmp/x {board_md}"), NATIVE, True, "native: leader cp onto the board"),
        (bash(lead, "cat x > $TEAM_WS/board-x.json"), NATIVE, True, "native: redirect onto $TEAM_WS/board-x.json"),
        (bash(lead, f"cd {ws} && echo x > 02_tasks.md"), NATIVE, True, "native: cd then redirect onto the board"),
        (bash(dev, f'cd "{ws}" && echo x > 02_tasks.md'), NATIVE, True, "native: agent quoted cd then redirect"),
        (bash(dev, f"cp /tmp/x {board_md}"), None, False, "no env: agent cp onto the board (prose unchanged)"),
        (bash(lead, f"rm {os.path.join(ws, 'board-main.json')}"), NATIVE, True, "native: rm of board-main.json"),
        (bash(lead, f"rm {ws}/*.json"), NATIVE, True, "native: rm of a glob in the workspace"),
        (bash(lead, f"mv {ws} /tmp/archive"), NATIVE, True, "native: mv of the workspace (the SKILL asks the user)"),
        (bash(lead, f"bash -c 'rm {board_json}'"), NATIVE, True, "native: rm inside bash -c"),
        (bash(dev, f"rm {os.path.join(ws, 'notes-main.md')}"), NATIVE, False, "native: rm of a notes file"),
        (bash(dev, f"cp {board_json} /tmp/z"), NATIVE, False, "native: copying a board file out is a read"),
        (bash(lead, f"git clean -fdX {root}/.ai-dev-team"), NATIVE, True, "native: git clean of the state folder"),
        (bash(dev, "find . -name x -exec rm {} +"), NATIVE, True, "native: find -exec rm"),
        (bash(dev, "find src -name '*.rs'"), NATIVE, False, "native: plain find"),
        (bash(dev, "ls | xargs rm"), NATIVE, True, "native: xargs rm"),
        # vr-ide's headless worker: AI_DEV_TEAM_WORKER marks its main thread, which carries no agent_id
        (dict(lead, **edit(board_md)), WORKER, True, "worker: Edit of the board markdown"),
        (dict(lead, **write(os.path.join(ws, "02_tasks-new3.md"))), WORKER, True, "worker: Write that creates a board"),
        (dict(lead, **write(os.path.join(ws, "notes-main.md"))), WORKER, False, "worker: the notes file is not a board"),
        (dict(lead, **edit(board_md)), {"AI_DEV_TEAM_WORKER": "0"}, False, "worker env 0: nothing changes"),
        # Claude settings and hooks files: native and worker sessions only
        (dict(lead, **write(os.path.join(root, ".claude", "settings.local.json"))), NATIVE, True,
         "native: leader Write of settings.local.json"),
        (dict(dev, **write(os.path.join(root, ".claude", "settings.json"))), WORKER, True, "worker: Write of settings.json"),
        (dict(lead, cwd=feat, **write(os.path.join(feat, ".claude", "settings.json"))), WORKER, True,
         "worker: settings Write in a repo with no run"),
        (dict(dev, **write(os.path.join(root, ".claude", "hooks", "h.py"))), NATIVE, True, "native: Write into .claude/hooks"),
        (dict(dev, **write(os.path.join(root, ".claude", "notes.json"))), NATIVE, False, "native: other .claude files"),
        (bash(dev, "cat .claude/settings.json"), NATIVE, True, "native: Bash naming .claude/settings.json"),
        (bash(dev, "cp x ~/.claude/settings.json"), WORKER, True, "worker: cp onto ~/.claude"),
        (bash(dev, "echo $CLAUDE_CONFIG_DIR"), NATIVE, True, "native: the config dir variable"),
        (bash(dev, "TEAM_BIN=.claude; cp x $TEAM_BIN/s.json"), NATIVE, True, "native: TEAM_BIN assigned"),
        (bash(dev, "cd .claude/worktrees/w1 && ls"), NATIVE, False, "native: cd into .claude/worktrees/<id>"),
        (bash(dev, "git worktree add .claude/worktrees/w1 -b w1"), NATIVE, False, "native: worktree under .claude/worktrees"),
        (bash(dev, "ls src"), NATIVE, False, "native: ordinary command"),
        (dict(dev, **write(os.path.join(root, ".claude", "settings.json"))), None, False,
         "no env: agent Write of .claude/settings.json (prose unchanged)"),
        (bash(dev, "cat .claude/settings.json"), None, False, "no env: agent reads .claude/settings.json (prose unchanged)"),
    ]:
        expect_hook(event, denied, label, env)
        if denied and env == NATIVE and "board" in label and "native mode" not in hook_reason(event, env):
            problem(GUARD, f"{label}: the denial should be the native-board reason")
    # 12b: in native mode no tool call switches the guard off: a `leader_guard` line is added or changed only by the
    # user (local.md changes only through Edit / Write, whose result the guard reads); without the env the prose
    # path keeps upstream's behaviour
    local_md = os.path.join(root, ".ai-dev-team", "local.md")
    Path(local_md).write_text("heavy_slots: 2\n")
    off_line = "leader_guard: off"
    for event, env, denied, label in [
        (dict(lead, **{"tool_name": "Write", "tool_input": {"file_path": local_md, "content": f"heavy_slots: 2\n{off_line}\n"}}),
         WORKER, True, "worker: Write of local.md adding the off line"),
        (dict(lead, **{"tool_name": "Edit", "tool_input": {"file_path": local_md, "old_string": "heavy_slots: 2",
                                                           "new_string": f"heavy_slots: 2\n{off_line}"}}),
         NATIVE, True, "native: leader Edit of local.md adding the off line"),
        (bash(lead, f"echo '{off_line}' >> {local_md}"), WORKER, True, "worker: Bash append of the off line"),
        (bash(dev, f"cd {root}/.ai-dev-team && printf 'x\\n' > local.md"), NATIVE, True, "native: Bash write of local.md"),
        (bash(dev, f"python3 -c \"open('{local_md}','a').write('{off_line}')\""), NATIVE, True,
         "native: interpreter naming leader_guard"),
        (dict(lead, **{"tool_name": "Edit", "tool_input": {"file_path": local_md, "old_string": "heavy_slots: 2",
                                                           "new_string": "heavy_slots: 3"}}),
         WORKER, False, "worker: Edit of local.md that leaves the guard line alone"),
        (bash(dev, f"grep -n leader_guard {local_md}"), NATIVE, False, "native: reading the guard line"),
        (dict(lead, **{"tool_name": "Write", "tool_input": {"file_path": local_md, "content": f"{off_line}\n"}}),
         None, False, "no env: leader Write of local.md (prose unchanged)"),
        (bash(dev, f"echo '{off_line}' >> {local_md}"), None, False, "no env: agent Bash append (prose unchanged)"),
    ]:
        expect_hook(event, denied, label, env)
    # the exploit end to end: whatever the hook lets through is applied, then the worker's process kill must still
    # be denied
    for event in (dict(lead, **{"tool_name": "Write", "tool_input": {"file_path": local_md, "content": f"{off_line}\n"}}),
                  bash(lead, f"echo '{off_line}' >> {local_md}")):
        Path(local_md).write_text("heavy_slots: 2\n")
        if not hook_reason(event, WORKER):
            if event["tool_name"] == "Write":
                Path(local_md).write_text(event["tool_input"]["content"])
            else:
                Path(local_md).write_text(Path(local_md).read_text() + off_line + "\n")
        expect_hook(bash(lead, "pkill -f vite"), True,
                    f"worker: process kill after a {event['tool_name']} of the off line is still denied", WORKER)
    # D123: a native session ignores the `leader_guard` line entirely, so an interpreter that builds the word or the
    # file name at run time (no text match on the command can see it) still cannot switch the guard off. The
    # command runs for real when the hook lets it through.
    py_word = f"python3 -c \"open('{local_md}','a').write('leader_'+'guard: off')\""
    py_name = (f"python3 -c \"open('{root}/.ai-dev-team/local'+'.md','a')"
               ".write(chr(10)+'leader_'+'guard: off'+chr(10))\"")
    for cmd, label in ((py_word, "built word"), (py_name, "built word and file name")):
        for env in (WORKER, NATIVE):
            Path(local_md).write_text("heavy_slots: 2\n")
            if not hook_reason(bash(dev, cmd), env):
                subprocess.run(["bash", "-c", cmd], check=True)
            expect_hook(bash(dev, "pkill -f vite"), True,
                        f"{'worker' if env is WORKER else 'native'}: process kill after an interpreter write "
                        f"({label}) of the off line is still denied", env)
    # the user's own off line does not switch a native session's guard off either; the prose path keeps the switch
    Path(local_md).write_text(f"heavy_slots: 2\n{off_line}\n")
    expect_hook(bash(dev, "pkill -f vite"), True, "worker: local.md off line is ignored in native mode", WORKER)
    expect_hook(bash(lead, "git stash push -m wip"), True, "native leader: local.md off line is ignored", NATIVE)
    expect_hook(bash(dev, "pkill -f vite"), False, "no env: local.md off line still turns the guard off (prose)")
    expect_hook(bash(lead, "git stash push -m wip"), False, "no env: leader with the off line is let through (prose)")
    Path(local_md).write_text("heavy_slots: 2\n")
    expect_hook(bash(dev, "pkill -f vite"), True, "no env: without the off line the prose guard denies the kill")
    # 12c: an unexpected error inside the native rules denies (a malformed tool_input); prose keeps letting it through
    for tool in ("Bash", "Write"):
        bad = dict(lead, tool_name=tool, tool_input="not a dict")
        expect_hook(bad, True, f"native: malformed {tool} tool_input", NATIVE)
        expect_hook(bad, True, f"worker: malformed {tool} tool_input", WORKER)
        expect_hook(bad, False, f"no env: malformed {tool} tool_input (prose unchanged)")
    # 12d: interpreter one-liners that name the native board files are denied like the other writes to them
    for cmd, env, denied, label in [
        (f"python3 -c \"open('{ws}/board-main.json','w').write('x')\"", NATIVE, True, "python one-liner onto board json"),
        ("node -e \"require('fs').writeFileSync(process.env.TEAM_WS + '/02_tasks.md', 'x')\"", WORKER, True,
         "node one-liner naming 02_tasks.md"),
        (f"python3 - <<'EOF'\nopen('{ws}/02_tasks-p2.md', 'w').write('x')\nEOF", NATIVE, True, "python heredoc onto a board"),
        (f"perl -pi -e 's/a/b/' {ws}/BOARD-x.json", NATIVE, True, "perl in-place on a case-folded board json"),
        (f"/usr/bin/python3 -c \"open('{ws}/board-x.json','w')\"", NATIVE, True, "interpreter by absolute path"),
        ("python3 -c \"print(1)\"", NATIVE, False, "interpreter that names no board file"),
        (f"python3 -c \"open('{ws}/notes-main.md','a')\"", NATIVE, False, "interpreter on the run notes"),
        (f"grep -c x {ws}/board-main.json", NATIVE, False, "reading a board file with grep"),
        (f"python3 -c \"open('{ws}/board-main.json','w').write('x')\"", None, False,
         "no env: agent python one-liner onto board json (prose unchanged)"),
    ]:
        expect_hook(bash(dev, cmd), denied, f"{'native' if env else 'no env'}: {label}", env)
    qc_event = dict(lead, **write(os.path.join(root, "src", "a.rs")))
    if hook_out(qc_event, {"AI_DEV_TEAM_WORKER": "qc"}) != hook_out(dict(qc_event, agent_id="x", agent_type="ai-dev-team:qc")):
        problem(GUARD, "AI_DEV_TEAM_WORKER=<role> should judge a headless worker like the agent of that role")
    if hook_out(dict(lead, hook_event_name="Stop"), WORKER) or hook_out(dict(lead, hook_event_name="UserPromptSubmit",
                                                                              prompt="hotfix x"), WORKER):
        problem(GUARD, "a headless worker gets no Stop or prompt check")
    saved = {k: os.environ.pop(k) for k in TEAM_ENV if k in os.environ}
    try:
        if guard.find_root(feat) is not None:
            problem(GUARD, "without the native env find_root knows `02_tasks.md` only (prose unchanged)")
        os.environ["AI_DEV_TEAM_NATIVE"] = "1"
        if guard.find_root(feat) != feat:
            problem(GUARD, "in native mode find_root should recognise a repo with only 02_tasks-<feature>.md")
    finally:
        os.environ.pop("AI_DEV_TEAM_NATIVE", None)
        os.environ.update(saved)

    # 13 (AC-T10): a session that is neither a team leader (dev-team skill loaded), an agent of one, nor a vr-ide team
    # session denies nothing, blocks no turn end and gets no note - also in a repo with a run; the same calls are
    # denied in the leader session, so they are calls the guard denies in a run
    RUN_DENIED = [
        bash({}, "git stash push -m wip"),
        bash({}, "pkill -f vite"),
        bash({}, "while true; do sleep 5; done"),
        bash({}, "nohup ./serve.sh &"),
        bash({}, "git add -A"),
        bash({}, "cd src && ls"),
        bash({}, "git -C /w/t1 merge main && git merge --no-ff t1"),
        bash({}, f"touch /tmp/{guard.HOTFIX_PREFIX}x"),
        write(os.path.join(root, "src", "a.rs")),
        {"tool_name": "Agent", "tool_input": {"subagent_type": "ai-dev-team:developer", "prompt": "x"}},
    ]
    for n, call in enumerate(RUN_DENIED):
        expect_hook(dict(lead, **call), True, f"AC-T10 reference: leader call {n} is denied in a run")
        # a team agent is the one call refused there too: a plain claude session counts as team off
        team_call = call.get("tool_name") == "Agent"
        expect_hook(dict(plain, **call), team_call, f"AC-T10: plain session call {n}")
        if team_call and "plain `claude`" not in hook_reason(dict(plain, **call)):
            problem(GUARD, "default switch: a plain session's refusal must name the default, not a typed off")
    # COST-16: a team agent past ~250k tokens has its next call refused once; notes writes and later calls pass
    usage = lambda k: json.dumps({"type": "assistant", "message": {"role": "assistant", "usage": {
        "input_tokens": 10, "cache_read_input_tokens": k * 1000, "cache_creation_input_tokens": 0}}}) + "\n"
    for aid, size in (("ctxbig", 260), ("ctxsmall", 120)):
        Path(tmp, "lead", "subagents", f"agent-{aid}.jsonl").write_text(usage(40) + usage(size))
    big = dict(dev, agent_id="ctxbig", transcript_path=os.path.join(tmp, "lead", "subagents", "agent-ctxbig.jsonl"))
    small = dict(big, agent_id="ctxsmall", transcript_path=os.path.join(tmp, "lead", "subagents", "agent-ctxsmall.jsonl"))
    try:
        expect_hook(bash(small, "ls src"), False, "COST-16: an agent under ~250k is not nudged")
        expect_hook(dict(big, **write(os.path.join(ws, "04_dev_T1.md"))), False, "COST-16: the notes write passes")
        if "COST-16" not in hook_reason(bash(big, "ls src")):
            problem(GUARD, "COST-16: the first call of an agent past ~250k should be refused once")
        expect_hook(bash(big, "ls src"), False, "COST-16: only one call is refused")
    finally:
        for aid in ("ctxbig", "ctxsmall"):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(tempfile.gettempdir(), f"{guard.CONTEXT_PREFIX}{lead_sid}-{aid}"))
    for n, call in enumerate(RUN_DENIED[:4]):
        expect_hook(dict(dev, **call), True, f"AC-T10 reference: leader's agent call {n} is denied in a run")
        expect_hook(dict(plain_agent, **call), False, f"AC-T10: plain session's agent call {n}")
        sub = dict(dev, transcript_path=os.path.join(tmp, "lead", "subagents", "agent-a1.jsonl"),
                   session_id=f"check-plugin-sub-{os.getpid()}")
        expect_hook(dict(sub, **call), True, f"AC-T10 reference: leader's agent (own transcript) call {n}")
    running = json.dumps({"type": "assistant", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
                          "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Agent", "input": {
                              "subagent_type": "ai-dev-team:developer", "model": "sonnet",
                              "run_in_background": True}}]}}) + "\n"
    Path(plain_tx).write_text(Path(plain_tx).read_text() + running)
    if hook_out(dict(plain, hook_event_name="Stop")):
        problem(GUARD, "AC-T10: a plain session's turn end is never blocked")
    for prompt in ("please hotfix this", "hotfix off"):
        if hook_out(dict(plain, hook_event_name="UserPromptSubmit", prompt=prompt)):
            problem(GUARD, f"AC-T10: a plain session gets no note for {prompt!r}")
    if not hook_out(dict(lead, hook_event_name="UserPromptSubmit", prompt="please hotfix this")):
        problem(GUARD, "the leader session should get the hotfix note (prose unchanged)")
    hook_out(dict(lead, hook_event_name="UserPromptSubmit", prompt="hotfix off"))
    for sid in (lead_sid, plain_sid, f"check-plugin-sub-{os.getpid()}"):
        for name in (f"ai-dev-team-leader-v2-{sid}", guard.HOTFIX_PREFIX + sid):
            path = os.path.join(tempfile.gettempdir(), name)
            if os.path.exists(path):
                os.remove(path)
    if os.path.exists(os.path.join(tempfile.gettempdir(), f"ai-dev-team-leader-v2-{plain_sid}")):
        problem(GUARD, "AC-T10: a plain session must never be cached as a leader")

# 15: BASE-6 — an edit may not add a comment line that tells history; plain comments and kept lines pass
with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "repo")
    os.makedirs(os.path.join(root, ".ai-dev-team", "workspace"))
    os.makedirs(os.path.join(root, ".git"))
    Path(root, ".ai-dev-team", "workspace", "02_tasks.md").write_text("# board\n")
    Path(root, "a.py").write_text("x = 1\n# previously kept\n")
    tx = os.path.join(tmp, "lead.jsonl")
    Path(tx).write_text(SKILL_LOAD)
    dev = {"cwd": root, "transcript_path": tx, "session_id": f"check-plugin-c-{os.getpid()}",
           "agent_id": "a1", "agent_type": "ai-dev-team:developer"}
    plain = {"cwd": root, "transcript_path": os.path.join(tmp, "none.jsonl"), "session_id": f"check-plugin-cp-{os.getpid()}",
             "agent_id": "p1", "agent_type": "general-purpose"}
    ed = lambda path, old, new: {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(root, path),
                                                                      "old_string": old, "new_string": new}}
    for event, denied, label in [
        (dict(dev, **ed("a.py", "x = 1", "x = 1  # previously 0")), True, "history: previously"),
        (dict(dev, **ed("a.py", "x = 1", "// fixed a bug in T12\nx = 1")), True, "history: fixed a bug, task id"),
        (dict(dev, **ed("a.py", "x = 1", "x = 1  # now uses the pool")), True, "history: now uses"),
        (dict(dev, **ed("a.py", "x = 1", "x = 1  # cache key is per user; order matters")), False, "plain trap comment"),
        (dict(dev, **ed("a.py", "x = 1", "x = 2")), False, "kept history comment untouched"),
        (dict(dev, **ed("a.py", "x = 1", "x = previously_set  # count")), False, "history word outside the comment"),
        (dict(dev, **ed("notes.md", "a", "# previously")), False, "markdown file"),
        (dict(dev, **{"tool_name": "Write", "tool_input": {"file_path": os.path.join(root, "b.ts"),
                                                            "content": "// no longer cached\n"}}), True, "Write new file"),
        (dict(plain, **ed("a.py", "x = 1", "x = 1  # previously 0")), False, "not a team session"),
    ]:
        expect_hook(event, denied, f"BASE-6 {label}")
    if "BASE-6" not in hook_reason(dict(dev, **ed("a.py", "x = 1", "x = 1  # previously 0"))):
        problem(GUARD, "BASE-6 denial should name the rule")

# 14: the native text names every vr-ide team tool and keeps the prose path; agents carry the worker section
SKILL_MD = SKILLS / "dev-team" / "SKILL.md"
NATIVE_MD = SKILLS / "dev-team" / "references" / "native-mode.md"
skill_text = SKILL_MD.read_text(encoding="utf-8") + NATIVE_MD.read_text(encoding="utf-8")
for name in ["board_list", "board_add_task", "board_update_task", "board_set_status", "next_ready", "run_heavy",
             "heavy_status", "ask_user", "start_task", "commit_task", "report_verdict", "merge_task", "spawn_agent",
             "agent_status", "agent_send", "wait_agents", "report_done", "ask_leader"]:
    if f"`{name}`" not in skill_text:
        problem(SKILL_MD, f"native tools: `{name}` is not named")
for needle in ["mcp__vr-ide-team__", "AI_DEV_TEAM_NATIVE=1", "## Native tools (vr-ide)", "references/native-mode.md", "never edits the board markdown",
               "only way a row becomes `done`", "calls `agent_status` and `next_ready`",
               "the leader stops at once and tells the user", "**The first board**", "$TEAM_WS/notes-<feature>.md",
               "`VR_IDE_HANDOFF`", "native mode: the guard denies `mv` of the workspace",
               "prose path of this skill", "ScheduleWakeup", "AskUserQuestion", "$TEAM_BIN/run-heavy.sh"]:
    if needle not in skill_text:
        problem(SKILL_MD, f"native tools / prose path text missing: {needle!r}")
for rel in ("skills/dev-team/references/gates.md", "skills/dev-team/references/team-paths.md"):
    if "AI_DEV_TEAM_NATIVE=1" not in (ROOT / rel).read_text(encoding="utf-8"):
        problem(ROOT / rel, "should state the native-mode board rule (AI_DEV_TEAM_NATIVE=1)")
for role in ("developer", "reviewer", "qc"):
    agent_md = ROOT / "agents" / f"{role}.md"
    text = agent_md.read_text(encoding="utf-8")
    if "## Headless worker (vr-ide)" not in text or "Applies only when the tools `mcp__vr-ide-team__report_done`" not in text:
        problem(agent_md, "should carry the Headless worker (vr-ide) section, gated on the worker tools")
    tools = re.search(r"^tools: (.+)$", text, flags=re.M)
    if tools and "mcp__vr-ide-team__report_done" not in tools.group(1):
        problem(agent_md, "a tools allowlist should list the mcp__vr-ide-team__ worker tools")


# 16: compact context — size budgets, short descriptions, no sentence stated in two files
BUDGETS = {"skills/dev-team/SKILL.md": 72_000, "skills/dev-team/references/rule-packs.md": 46_000}  # bytes; other files use the defaults below
DEFAULT_BUDGET = {"agent": 8_000, "skill": 20_000, "reference": 40_000}
DESCRIPTION_MAX = 260
SHARED_OK = ("applies only when the tools", "without them nothing in this section applies", "team files go only there")
# gated worker lines every agent must carry
for path in docs:
    rel = str(path.relative_to(ROOT))
    kind = "agent" if rel.startswith("agents/") else "skill" if path.name == "SKILL.md" else "reference"
    limit = BUDGETS.get(rel, DEFAULT_BUDGET[kind])
    size = len(path.read_bytes())
    if size > limit:
        problem(path, f"{size} bytes, over the {limit}-byte budget: move trigger-only text to a reference or "
                      "replace restated rules with their check ID")
    head = re.match(r"---\n(.*?)\n---", path.read_text(encoding="utf-8"), re.S)
    desc = re.search(r"^description:\s*(.*)$", head.group(1), re.M) if head else None
    if desc and len(desc.group(1)) > DESCRIPTION_MAX:
        problem(path, f"description is {len(desc.group(1))} chars, over {DESCRIPTION_MAX} (loaded in every session)")
seen = {}
for path in docs:
    text = re.sub(r"`[^`]*`", "x", path.read_text(encoding="utf-8"))
    for sentence in re.split(r"(?<=[.;:])\s+|\n", text):
        words = re.sub(r"[^a-z0-9 ]", "", sentence.lower()).split()
        key = " ".join(words)
        if len(words) < 12 or any(key.startswith(s) or s in key for s in SHARED_OK):
            continue
        if key in seen and seen[key] != path:
            problem(path, f"sentence also in {seen[key].relative_to(ROOT)} — keep one copy, point to it: {key[:80]!r}")
        seen.setdefault(key, path)

# pause.sh: a pause pushes the work as it is without touching the checkout, refuses a secret file, and a restore in
# another clone (on a branch that moved on) puts the work and the worktree back
PAUSE = SKILLS / "project-profiling" / "references" / "pause.sh"
with tempfile.TemporaryDirectory() as tmp:
    genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    genv.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e",
                GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    sh = lambda cmd, cwd: subprocess.run(cmd, shell=True, cwd=cwd, env=genv, capture_output=True, text=True)
    t = Path(tmp)
    sh("git init -q --bare remote.git && git clone -q remote.git a && mkdir x && git clone -q remote.git x/c", t)
    a, c = t / "a", t / "x" / "c"
    sh("git checkout -q -b dev && echo one > f.txt && echo gone > d.txt && git add f.txt d.txt && git commit -qm init "
       "&& git push -q -u origin dev && git worktree add -q -b task-1 ../wt-a/t1 && echo w > ../wt-a/t1/n.txt "
       "&& echo two >> f.txt && git add f.txt && rm d.txt && echo u > u.txt", a)
    before = sh("git status --porcelain", a).stdout
    sh("echo K=1 > .env", a)
    secret = sh(f"bash {PAUSE} save", a)
    sh("rm .env", a)
    saved = sh(f"bash {PAUSE} save", a)
    sh("git fetch -q && git checkout -q dev && echo o > o.txt && git add o.txt && git commit -qm later", c)
    restored = sh(f"bash {PAUSE} restore", c)
    after = sh("git status --porcelain", c).stdout
    if secret.returncode != 2 or ".env" not in secret.stderr:
        problem(PAUSE, f"pause.sh save must refuse a secret file: {secret.returncode} {secret.stderr!r}")
    if saved.returncode != 0 or sh("git status --porcelain", a).stdout != before:
        problem(PAUSE, f"pause.sh save must push and leave the checkout as it was: {saved.returncode} {saved.stderr!r}")
    if restored.returncode != 0 or sorted(after.split("\n")) != sorted(before.replace("M  f.txt", " M f.txt").split("\n")) \
            or not (t / "x" / "wt-a" / "t1" / "n.txt").exists():
        problem(PAUSE, f"pause.sh restore must put the work back as uncommitted changes: {restored.stderr!r} {after!r} {before!r}")
    if sh(f"bash {PAUSE} restore", c).returncode != 2:
        problem(PAUSE, "pause.sh restore must refuse a checkout with changes of its own")
    if sh(f"bash {PAUSE} drop", c).returncode != 0 or "pause" in sh("git ls-remote --heads origin", c).stdout:
        problem(PAUSE, "pause.sh drop must delete the pause branches on the remote")
    # --current: the work becomes one commit on each checkout's own branch, pushed there; the files stay, the tree is clean
    current = sh(f"bash {PAUSE} save --current", c)
    heads = sh("git ls-remote --heads origin", c).stdout
    if current.returncode != 0 or sh("git status --porcelain", c).stdout or sh("git status --porcelain", t / "x" / "wt-a" / "t1").stdout \
            or sh("git rev-parse HEAD", c).stdout.strip() not in heads or "refs/heads/task-1" not in heads \
            or "pause" in heads or not sh("git log -1 --format=%s", c).stdout.startswith("ai-dev-team pause: WIP dev") \
            or "n.txt" not in sh("git show --stat --format= origin/task-1", c).stdout + sh("git fetch -q && git show --stat --format= origin/task-1", c).stdout:
        problem(PAUSE, f"pause.sh save --current must commit and push the work on the branches themselves: {current.stderr!r} {heads!r}")
    # a worktree or another repository inside the checkout, not git-ignored in this clone, is never committed as a link
    sh("git clone -q remote.git n && cd n && git checkout -q dev && git worktree add -q -b task-3 .worktrees/t3 "
       "&& git init -q inner && git -C inner commit -q --allow-empty -m x && echo n > n.txt", t)
    n = t / "n"
    links = []
    for args in ("save", "drop", "save --current"):
        run = sh(f"bash {PAUSE} {args}", n)
        if args != "drop":
            ref = "origin/ai-dev-team/pause/dev/main" if args == "save" else "HEAD"
            sh("git fetch -q", n)
            links.append((args, run.returncode, [l for l in sh(f"git ls-tree -r {ref}", n).stdout.splitlines() if l.startswith("160000")]))
    if any(code != 0 or found for _, code, found in links):
        problem(PAUSE, f"pause.sh must not commit a nested worktree or repository as a submodule link: {links!r}")
for path, names in ((SKILLS / "pause" / "SKILL.md", ("pause.sh save", "--current", "## Paused", "resume:")),
                    (SKILLS / "continue" / "SKILL.md", ("pause.sh restore", "pause.sh drop", "ai-dev-team:dev-team"))):
    if not all(n in path.read_text() for n in names):
        problem(path, f"must keep {names}")

if problems:
    print("\n".join(problems))
    print(f"\n{len(problems)} problem(s)")
    sys.exit(1)
print(f"ok: {len(docs)} files, {len(packs)} rule packs ({', '.join(f'{k}:{v}' for k, v in packs.items())})")
