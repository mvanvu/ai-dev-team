"""Guard cases: account folders, memory and the hook entry point."""
import json
import os
import subprocess
import time
import unittest

import guard_support as gs
from guard_support import guard


class AccountsAndMemoryTest(gs.GuardCase):
    def test_accounts_and_state_files(self):
        accounts = "~/.local/state/ai-dev-team/accounts"
        cases = (
            ({"command": f"cat {accounts}/work/.credentials.json"}, True),
            ({"file_path": "/home/u/.local/state/ai-dev-team/accounts/work/.claude.json"}, True),
            ({"command": "ls $AI_DEV_TEAM_ROOT"}, True),
            ({"pattern": "token", "path": "/home/u/.local/state/ai-dev-team/accounts"}, True),
            ({"command": "type C:\\Users\\u\\.local\\state\\ai-dev-team\\accounts\\w\\.credentials.json"}, True),
            ({"command": "ls ~/.local/state/ai-dev-team/hang-up-notes"}, False),
            ({"command": "grep -n accounts README.md"}, False),
            ({"command": f"bash {accounts}/work/plugins/cache/m/p/1.0.0/x.sh update --force"}, False),
            ({"file_path": "/home/u/.local/state/ai-dev-team/accounts/work/projects/-repo/memory/MEMORY.md"}, False),
            ({"command": f"cat {accounts}/work/plugins/../.credentials.json"}, True),
            ({"command": f"cd {accounts}/work/plugins && cat ../.credentials.json"}, True),
            ({"command": f"ls $(dirname {accounts}/work/plugins)"}, True),
            ({"command": f"ls {accounts}/work/plugins {accounts}/work"}, True),
            ({"command": f"ls {accounts}/*/plugins"}, True),
            ({"command": f"ls {accounts}/work/plugins-old"}, True),
            ({"command": f"cat {accounts}/.switch/1.json"}, True),
            ({"command": f"export TEAM_BIN={accounts}/work/plugins/cache/m/p/1.0.0/r; go test ./... && $TEAM_BIN/x.sh"},
             False),
            ({"command": f"ls {accounts}/work.2/plugins/cache"}, False),
            ({"command": f"ls {accounts}/work/plugins/cache/..; ls"}, True),
            ({"command": f"cd {accounts}/work/plugins; cd ..; cat .credentials.json"}, True),
            ({"command": f"cat '{accounts}/work/plugins/..'"}, True),
            ({"command": "echo ${AI_DEV_TEAM_STATE}"}, True),
            ({"command": "printenv AI_DEV_TEAM_SWITCH"}, True),
            ({"command": "grep -n AI_DEV_TEAM_SWITCH scripts/ai-dev-team"}, False),
            ({"command": "python3 -c \"import os; print(os.getenv('AI_DEV_TEAM_SWITCH'))\""}, True),
            ({"command": "python3 -c \"import os; print(os.environ.get('AI_DEV_TEAM_ROOT'))\""}, True),
            ({"pattern": "**/*", "path": "/home/u/.local/state/ai-dev-team/accounts"}, True),
        )
        for tool_input, want in cases:
            with self.subTest(tool_input=tool_input):
                self.assertEqual(guard.accounts_touched({"tool_input": tool_input}), want)
        for command, want in (
            ("cat /r/ai-dev-team/teamwork.md", False),
            ("ls ~/.local/state/ai-dev-team/hang-up-notes", False),
            ("ls ~/.local/state/ai-dev-team/hang-up", True),
            ("rm -r $HOME/.local/state/ai-dev-team/team", True),
        ):
            with self.subTest(command=command):
                self.assertEqual(guard.hangup_marker_touched(gs.cmd(command)), want)

    def test_memory_stays_in_the_project(self):
        tmp = gs.scratch()
        root = os.path.join(tmp, "repo")
        gs.write(f"{root}/.git/worktrees/wt/commondir", "../..\n")
        wt = os.path.join(tmp, "wt")
        gs.write(f"{wt}/.git", f"gitdir: {root}/.git/worktrees/wt\n")
        home = os.environ["HOME"]
        shared = f"{home}/.claude/projects/-repo/memory"
        account = f"{home}/.local/state/ai-dev-team/accounts/work/projects/-repo/memory"
        own = f"{root}/.ai-dev-team/memory"

        def call(cwd, tool, tool_input):
            return {"cwd": cwd, "session_id": "mem", "tool_name": tool, "tool_input": tool_input}

        def denied(cwd, tool, tool_input):
            return guard.memory_denied(call(cwd, tool, tool_input))

        for cwd in (root, wt):
            for folder in (shared, account):
                for tool in ("Write", "Edit", "MultiEdit"):
                    why = denied(cwd, tool, {"file_path": f"{folder}/a.md"})
                    self.assertIsNotNone(why, (cwd, folder, tool))
                    self.assertIn(f"{own}/a.md", why)
        claude = f"{root}/.claude/memory"
        why = denied(root, "Write", {"file_path": f"{claude}/a.md"})
        self.assertIn(f"`{own}/a.md`", why)
        for command, want in (
            (f"echo x >> {account}/MEMORY.md", True),
            (f"echo x > {claude}/a.md", True),
            ("echo x > .claude/memory/a.md", True),
            (f"mv {claude}/a.md {own}/a.md", False),
            ("git mv .claude/memory/a.md .ai-dev-team/memory/a.md", False),
            (f"echo x > {root}/.claude/rules/memory.md", False),
            ("echo x >> ~/.claude/projects/-repo/memory/MEMORY.md", True),
            (f"M={shared}/MEMORY.md; sed -i '/x/d' $M", True),
            (f"cd {shared} && cat > a.md <<'E'\nx\nE", True),
            (f"cp {own}/a.md {shared}/", True),
            (f"cd {shared} && echo x >> MEMORY.md && cd {root} && git status", True),
            (f"(cd {shared} && echo x >> MEMORY.md); (cd {root} && ls)", True),
            (f"cd {root}; cd {shared}; cd -; cd -; echo x > a.md", True),
            (f"bash -c 'cd {shared} && echo x > a.md'", True),
            (f"python3 - <<'E'\nopen('{shared}/a.md','w').write('x')\nE", True),
            (f"python3 -c \"from pathlib import Path; Path('{shared}/a.md').write_text('x')\"", True),
            (f"cd {shared} && python3 -c \"open('a.md','w').write('x')\"", True),
            (f"python3 -c \"open('{root}/x','w').write(open('{shared}/a.md').read())\"", True),
            (f"cd {shared} && python3.12 -c \"open('a.md','w').write('x')\"", True),
            (f"pushd {shared} && echo x > a.md && popd", True),
            (f"pushd {shared} && ls && popd && echo x > a.md", False),
            (f"cd {shared} && python3 -c 'print(1)'", False),
            (f"ls > out.txt; cd {shared} && ls", False),
            (f"(cd {shared} && ls); echo x > a.md", False),
            (f"cd {shared} && ls; cd - && echo x > a.md", False),
            (f"python3 -c \"print(open('{shared}/a.md').read())\"", False),
            (f"cat {shared}/a.md", False),
            (f"cp {shared}/*.md {own}/", False),
            (f"mv {shared}/a.md {own}/a.md", False),
            (f"grep -rn x {account} > {root}/out.txt", False),
            (f"echo x > {home}/.claude/projects/-repo/notes.md", False),
            (f"echo '{shared}/a.md' > {root}/list.txt", False),
        ):
            with self.subTest(command=command):
                self.assertEqual(denied(root, "Bash", {"command": command}) is not None, want)
        old = {"file_path": f"{shared}/a.md"}
        sub = f"{root}/sub"
        gs.write(f"{sub}/.git", "gitdir: ../.git/modules/sub\n")
        os.makedirs(shared, exist_ok=True)
        inside_old = denied(shared, "Write", old)
        self.assertIn("`<project>/.ai-dev-team/memory/a.md`", inside_old)
        self.assertIsNotNone(denied(shared, "Write", {"file_path": f"{shared}/.ai-dev-team/memory/a.md"}))
        bare = os.path.join(tmp, "bare")
        os.makedirs(f"{bare}/deep", exist_ok=True)
        for project, cwd in ((root, sub), (bare, f"{bare}/deep"), (root, shared)):
            os.environ["CLAUDE_PROJECT_DIR"] = project
            why = denied(cwd, "Write", old)
            self.assertIn(f"`{project}/.ai-dev-team/memory/a.md`", why)
            note = {"file_path": f"{project}/.ai-dev-team/memory/a.md"}
            self.assertTrue(guard.memory_allowed(call(cwd, "Write", note)), cwd)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)
        config = os.path.join(tmp, "config")
        os.environ["CLAUDE_CONFIG_DIR"] = config
        for file, want in (("-r/memory/a.md", True), ("-r/notes.md", False)):
            got = denied(root, "Write", {"file_path": f"{config}/projects/{file}"})
            self.assertEqual(got is not None, want, file)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.assertIsNone(denied(root, "Read", old))
        self.assertIsNone(denied(home, "Write", old))

        def allowed(cwd, tool, path):
            return guard.memory_allowed(call(cwd, tool, {"file_path": path}))

        note = f"{own}/a.md"
        self.assertTrue(allowed(root, "Write", note) and allowed(wt, "Edit", note))
        self.assertFalse(allowed(root, "Read", note))
        for path in (f"{own}/a.sh", f"{own}/../settings.md", f"{root}/.claude/CLAUDE.md", f"{shared}/a.md",
                     f"{claude}/a.md"):
            self.assertFalse(allowed(root, "Write", path), path)

        # the hook itself: a plain session, then a worktree in hang-up mode writing to the main checkout
        event = gs.with_(gs.write_call(f"{shared}/a.md"), {"cwd": root})
        self.assertIn(note, gs.hook_reason(event))
        ask = gs.with_(gs.write_call(note), {
            "cwd": wt, "hook_event_name": "PermissionRequest", "session_id": "mem-hang"})
        self.assertIn("\"behavior\": \"allow\"", gs.hook_out(ask))
        guard.write_hangup({"session_id": "mem-hang"}, "active")
        self.assertIn("\"behavior\": \"allow\"", gs.hook_out(ask))

        if os.name != "nt":
            out = os.path.join(tmp, "out")
            os.makedirs(out, exist_ok=True)
            os.makedirs(own, exist_ok=True)
            link = f"{own}/link.md"
            os.symlink(os.path.join(out, "x.md"), link)
            self.assertFalse(allowed(root, "Write", link), "broken link")
            gs.write(os.path.join(out, "x.md"), "x")
            self.assertFalse(allowed(root, "Write", link), "link out of the project")
            other = os.path.join(tmp, "other")
            os.makedirs(f"{other}/.git", exist_ok=True)
            os.makedirs(f"{other}/.ai-dev-team", exist_ok=True)
            os.symlink(out, f"{other}/.ai-dev-team/memory")
            self.assertFalse(allowed(other, "Write", f"{other}/.ai-dev-team/memory/a.md"))
            os.makedirs(f"{home}/.claude/projects/-linked", exist_ok=True)
            linked = f"{home}/.claude/projects/-linked/memory"
            os.symlink(own, linked)
            self.assertIsNone(denied(root, "Write", {"file_path": f"{linked}/a.md"}))
        gs.write(f"{root}/.ai-dev-team/local.md", "leader_guard: off\n")
        self.assertIsNone(denied(root, "Write", old))


class HookEntryPointTest(gs.GuardCase):
    def test_only_writing_tools_are_the_leaders_edits(self):
        tmp = gs.scratch()
        root = os.path.join(tmp, "repo")
        gs.write(f"{root}/.ai-dev-team/workspace/02_tasks.md", "# board\n")
        os.makedirs(f"{root}/.git", exist_ok=True)
        lead_tx = os.path.join(tmp, "lead.jsonl")
        gs.write(lead_tx, gs.skill_load())
        gs.team_on("test-reads")
        lead = {"cwd": root, "transcript_path": lead_tx, "session_id": "test-reads"}
        md, code = f"{root}/skills/pause/SKILL.md", f"{root}/src/a.py"
        accounts = "/home/u/.local/state/ai-dev-team/accounts/work/.claude.json"
        for tool, tool_input, denied in (
            ("Read", {"file_path": md}, False),
            ("Read", {"file_path": code}, False),
            ("Grep", {"pattern": "x", "path": f"{root}/src"}, False),
            ("Glob", {"pattern": "**/*.py", "path": root}, False),
            ("Read", {"file_path": accounts}, True),
            ("Edit", {"file_path": code, "old_string": "a", "new_string": "b"}, True),
            ("Edit", {"file_path": md, "old_string": "a", "new_string": "b"}, False),
            ("Write", {"file_path": code, "content": "x"}, True),
            ("MultiEdit", {"file_path": code, "edits": [{"old_string": "a", "new_string": "b"}]}, True),
            ("NotebookEdit", {"notebook_path": f"{root}/src/a.ipynb", "new_source": "x"}, True),
        ):
            with self.subTest(tool=tool, tool_input=tool_input):
                call = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}
                gs.expect_hook(gs.with_(lead, call), denied, f"leader {tool}")

    def test_hook_entry_point(self):
        tmp = gs.scratch()
        root = os.path.join(tmp, "repo")
        ws = f"{root}/.ai-dev-team/workspace"
        gs.write(f"{ws}/02_tasks.md", "# board\n")
        os.makedirs(f"{root}/src", exist_ok=True)
        os.makedirs(f"{root}/.git", exist_ok=True)
        lead_tx = os.path.join(tmp, "lead.jsonl")
        gs.write(lead_tx, gs.skill_load())
        plain_tx = os.path.join(tmp, "plain.jsonl")
        gs.write(plain_tx, gs.jline({"type": "user", "message": {"role": "user", "content": "hi"}}))
        os.makedirs(os.path.join(tmp, "lead", "subagents"), exist_ok=True)
        lead_sid, plain_sid, sub_sid = "test-lead", "test-plain", "test-sub"
        plain_lead = {"cwd": root, "transcript_path": lead_tx, "session_id": plain_sid}
        self.assertFalse(guard.leading_run(dict(plain_lead), True))
        src_a = f"{root}/src/a.rs"
        gs.expect_hook(gs.with_(plain_lead, gs.write_call(src_a)), False, "a plain session's own project edit")
        gs.team_on(lead_sid)
        gs.team_on(sub_sid)
        lead = {"cwd": root, "transcript_path": lead_tx, "session_id": lead_sid}
        dev = gs.with_(lead, {"agent_id": "a1", "agent_type": "ai-dev-team:developer"})
        plain = {"cwd": root, "transcript_path": plain_tx, "session_id": plain_sid}
        plain_agent = gs.with_(plain, {"agent_id": "p1", "agent_type": "general-purpose"})

        local_md = f"{root}/.ai-dev-team/local.md"
        gs.expect_hook(gs.with_(lead, gs.write_call(src_a)), True, "leader project Write")
        gs.write(local_md, "heavy_slots: 2\nleader_guard: off\n")
        gs.expect_hook(gs.bash(dev, "pkill -f vite"), False, "local.md off for an agent")
        gs.expect_hook(gs.bash(lead, "git stash push -m wip"), False, "local.md off for the leader")
        gs.write(local_md, "heavy_slots: 2\n")
        gs.expect_hook(gs.bash(dev, "pkill -f vite"), True, "without the off line")
        for command, denied in (
            ("sleep 240; tail -3 qa-artifacts/T1/build.log", True),
            ("cd /w && sleep 30 && tail build.log", True),
            ("sleep 2m", True),
            ("sleep 30s", True),
            ("sleep 240s; tail build.log", True),
            ("sleep 2m30s", True),
            ("sleep infinity", True),
            ("cat > t.sh <<'EOF'\nsleep 60\nEOF", True),
            ("sleep 29s", False),
            ("if true; then sleep 90; fi", True),
            ("sleep 5 && curl -s localhost:8080", False),
            ("sleep 0.5; ls", False),
            ("grep -n 'sleep 240' notes.md", False),
            ("echo sleep 300 > /tmp/x", False),
        ):
            with self.subTest(command=command):
                gs.expect_hook(gs.bash(dev, command), denied, command)
        gs.expect_hook(gs.bash(lead, "sleep 60"), True, "leader long sleep")
        gs.expect_hook(gs.bash(plain, "sleep 60"), False, "plain session long sleep")
        for tool in ("Bash", "Write"):
            raw = gs.with_(lead, {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": "not a dict"})
            # run as a program: there an error inside the guard lets the call through
            self.assertNotIn("permissionDecision", gs.spawn_hook(gs.jdump(raw)), "malformed tool_input")

        marker = f"touch /tmp/{guard.HOTFIX_PREFIX}x"
        run_denied = [
            gs.bash({}, "git stash push -m wip"),
            gs.bash({}, "pkill -f vite"),
            gs.bash({}, "while true; do sleep 5; done"),
            gs.bash({}, "nohup ./serve.sh &"),
            gs.bash({}, "git add -A"),
            gs.bash({}, "cd src && ls"),
            gs.bash({}, "git -C /w/t1 merge main && git merge --no-ff t1"),
            gs.bash({}, marker),
            gs.write_call(src_a),
            {"tool_name": "Agent", "tool_input": {"subagent_type": "ai-dev-team:developer", "prompt": "x"}},
        ]
        for n, call in enumerate(run_denied):
            with self.subTest(call=n):
                gs.expect_hook(gs.with_(lead, call), True, f"leader call {n}")
                team_call = call["tool_name"] == "Agent"
                gs.expect_hook(gs.with_(plain, call), team_call, f"plain session call {n}")
                if team_call:
                    self.assertIn("plain `claude`", gs.hook_reason(gs.with_(plain, call)))
        for command, denied in (
            ("echo x > src/app.js", True),
            ("cat > src/a.ts <<EOF\nx\nEOF", True),
            ("cp /tmp/a src/a.js", True),
            ("echo x | tee src/a.js", True),
            ("sed -i s/a/b/ src/a.js; ls .ai-dev-team", True),
            ("perl -pi -e s/a/b/ $(git ls-files)", True),
            ("git apply .ai-dev-team/workspace/t1.patch", True),
            ("sed -i s/a/b/ .ai-dev-team/workspace/02_tasks.md", False),
            ("echo x >> .ai-dev-team/workspace/02_tasks.md", False),
            ("echo x > /tmp/scratch.txt", False),
            ("ls src > /dev/null 2>&1", False),
            ("echo x > $TEAM_WS/n.md", False),
            ("git apply --check .ai-dev-team/workspace/t1.patch", False),
            ("grep -n 'git apply' README.md", False),
            (f"cat >> {ws}/02_tasks.md <<EOF\n- $(date +%H:%M) T3 review -> approved\nEOF", False),
            (f"cat >> {ws}/02_tasks.md <<EOF\n- $(echo x > src/a.js) note\nEOF", True),
            ("git commit -m 'a > b'", False),
            ("bash -c 'echo x > src/a.js'", True),
            ("python3 - <<'EOF'\nn = 4\nif n > 3: print(n)\nEOF", False),
            ("python3 - <<EOF\nif 4 > 3: print('$(date)')\nEOF", False),
            ("python3 - <<'EOF'\nopen('src/a.js', 'w').write('x')\nEOF", True),
            ("bash <<'EOF'\necho x > src/a.js\nEOF", True),
            ("curl -s https://example.com -o - | head", False),
            ("tar -cf - .ai-dev-team | gzip > /tmp/t.tgz", False),
            ("curl -s https://example.com -o src/a.js", True),
        ):
            with self.subTest(command=command):
                gs.expect_hook(gs.bash(lead, command), denied, f"leader shell write {command!r}")
        self.assertIn("src/app.js", gs.hook_reason(gs.bash(lead, "echo x > src/app.js")))

        # a linked worktree of the run's repository is open to the leader's worktree steps
        wtmp = gs.scratch()
        main_t, wt, sib = (os.path.join(wtmp, name) for name in ("proj", "proj-T3", "other"))
        os.makedirs(f"{main_t}/.ai-dev-team/workspace", exist_ok=True)
        os.makedirs(sib, exist_ok=True)

        def git(args, cwd):
            subprocess.run(["git", *args], cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        git(["init", "-q"], main_t)
        git(["-c", "user.email=c@example.com", "-c", "user.name=c", "commit", "-q", "--allow-empty", "-m", "x"],
            main_t)
        git(["worktree", "add", "-q", wt], main_t)
        git(["init", "-q"], sib)
        for command, denied in (
            (f"git -C {wt} show HEAD:.ai-dev-team/a.md > {wt}/.ai-dev-team/a.md", False),
            (f"git -C {wt} show HEAD:a.md > {wt}/a.md", False),
            (f"ln -s {main_t}/vendor {wt}/vendor", False),
            (f"echo x > {sib}/a.js", True),
            (f"echo x > {main_t}/a.js", True),
        ):
            with self.subTest(command=command):
                data = {"cwd": main_t, "tool_input": {"command": command}}
                self.assertEqual(bool(guard.bash_denied(data, main_t)), denied)

        gs.write(f"{root}/src/[id]/page.tsx", "")
        for command, denied in (
            ("git commit -am x", True),
            ("git add --update", True),
            ("git add :/", True),
            ("git add \"*\"", True),
            ("git add src/*", True),
            ("git add -Av", True),
            ("git add src/a.ts && git commit -m 'use -a flag'", False),
            ("git commit --amend --no-edit", False),
            ("git add -- src/a.ts", False),
            ("git add -p src/a.ts", False),
            ("git add 'src/[id]/page.tsx'", False),
            ("git add 'src/[ab].tsx'", True),
        ):
            with self.subTest(command=command):
                data = {"cwd": root, "tool_input": {"command": command}}
                self.assertEqual(guard.stage_denied(data, root), denied)
        for command, denied in (
            ("(true); cd /x", True),
            ("{ cd /x; }", True),
            ("if true; then cd /x; fi", True),
            ("( cd src && ls )", False),
            ("x=$(cd src && pwd); echo $x", False),
            ("cat <<'EOF'\ncd x\nEOF", False),
            ("echo 'a; cd b'", False),
        ):
            with self.subTest(command=command):
                self.assertEqual(guard.cd_denied(gs.cmd(command)), denied)

        hotfix_lead = guard.hotfix_marker(dict(lead))

        def prompt(who, text):
            return gs.hook_out(gs.with_(who, {"hook_event_name": "UserPromptSubmit", "prompt": text}))

        prompt(lead, "please hotfix this")
        on_note = prompt(lead, "/ai-dev-team:on")
        self.assertTrue(not os.path.exists(hotfix_lead) and guard.HOTFIX_NOTE_OFF in on_note, on_note)
        guard.write_hangup(dict(lead), "active")
        prompt(lead, "hotfix the login button")
        self.assertTrue(guard.hotfix_active(dict(lead), None))
        for path in (guard.hangup_marker(dict(lead)), hotfix_lead):
            if os.path.exists(path):
                os.remove(path)

        sub_dir = os.path.join(tmp, "lead", "subagents")
        gs.write(os.path.join(sub_dir, "agent-ctxbig.jsonl"), gs.usage(40) + gs.usage(330))
        gs.write(os.path.join(sub_dir, "agent-ctxsmall.jsonl"), gs.usage(40) + gs.usage(320))
        big = gs.with_(dev, {"agent_id": "ctxbig", "transcript_path": os.path.join(sub_dir, "agent-ctxbig.jsonl")})
        small = gs.with_(big, {
            "agent_id": "ctxsmall", "transcript_path": os.path.join(sub_dir, "agent-ctxsmall.jsonl")})
        gs.expect_hook(gs.bash(small, "ls src"), False, "COST-16: a developer before its hand-over point")
        gs.expect_hook(gs.with_(big, gs.write_call(f"{ws}/04_dev_T1.md")), False, "COST-16: the notes write passes")
        self.assertIn("COST-16", gs.hook_reason(gs.bash(big, "ls src")))
        gs.expect_hook(gs.bash(big, "ls src"), False, "COST-16: only one call is refused")

        for n, call in enumerate(run_denied[:4]):
            with self.subTest(agent_call=n):
                gs.expect_hook(gs.with_(dev, call), True, f"leader's agent call {n}")
                gs.expect_hook(gs.with_(plain_agent, call), False, f"plain session's agent call {n}")
                sub = gs.with_(dev, {
                    "transcript_path": os.path.join(sub_dir, "agent-a1.jsonl"), "session_id": sub_sid})
                gs.expect_hook(gs.with_(sub, call), True, f"leader's agent (own transcript) call {n}")
        running = gs.jline({"type": "assistant", "timestamp": gs.iso(time.time()), "message": {"content": [{
            "type": "tool_use", "id": "t1", "name": "Agent", "input": {
                "subagent_type": "ai-dev-team:developer", "model": "sonnet", "run_in_background": True}}]}})
        gs.write(plain_tx, gs.read(plain_tx) + running)
        self.assertEqual(gs.hook_out(gs.with_(plain, {"hook_event_name": "Stop"})), "")
        for text in ("please hotfix this", "hotfix off"):
            self.assertEqual(prompt(plain, text), "", text)
        self.assertNotEqual(prompt(lead, "please hotfix this"), "")
        prompt(lead, "hotfix off")


AGENT = '<agent-message from="a1b2">\n%s\n</agent-message>'
PEER = '<cross-session-message from="uds:/run/x.sock" from-name="other">\n%s\n</cross-session-message>'
REMINDER = "<system-reminder>\nThe task list was renamed.\n</system-reminder>\n"
IDLE = "Another Claude session sent a message:\n"
MACHINE = (
    AGENT,
    PEER,
    IDLE + AGENT + "\n\nThat message is from an agent of this session.",
    IDLE + PEER,
    "Another Claude session sent a message while you were working:\n" + AGENT,
    "<task-notification>\n<task-id>w1</task-id>\n<summary>%s</summary>\n</task-notification>",
    "<task-notification>\n<task-id>w0</task-id>\n</task-notification>\n" + AGENT,
    '<teammate-message teammate_id="t1">\n%s\n</teammate-message>',
    "The ai-dev-team plugin sent a message:\n%s",
    "watchdog checkpoint: check running agents, then %s",
    "# Autonomous loop tick (dynamic pacing)\n\n%s",
    "A peer session sent a message while you were working:\n%s",
    "The coordinator sent a message while you were working:\n%s",
    "Activity was observed in the bound conversation\n%s",
    "<bash-stdout>%s</bash-stdout><bash-stderr></bash-stderr>",
    "<bash-stderr>%s</bash-stderr>",
    "<local-command-stdout>%s</local-command-stdout>",
    REMINDER + AGENT,
    "\n" + REMINDER * 2 + IDLE + PEER,
    "<system-reminder>\ncut short\n%s",
    "<system-reminder>\n%s\n</system-reminder>",
)


class MachinePrompts(gs.GuardCase):
    def prompt(self, who, text):
        return gs.in_process(gs.with_(who, {"hook_event_name": "UserPromptSubmit", "prompt": text}))

    def test_a_machine_prompt_leaves_a_hotfix_as_it_is(self):
        _, _, lead = gs.open_run("test-machine-hotfix")
        for shape in MACHINE:
            for words in ("the hotfix for the login is in", "please hotfix this"):
                with self.subTest(shape=shape, words=words):
                    self.assertEqual(self.prompt(lead, shape % words), "")
                    self.assertFalse(guard.hotfix_active(dict(lead)))
        self.assertIn(guard.HOTFIX_NOTE_ON, json.loads(self.prompt(lead, "hotfix the button"))[
            "hookSpecificOutput"]["additionalContext"])
        for shape in MACHINE:
            for words in ("hotfix done", "no hotfix needed", "type /on now", "/ai-dev-team:on", "/ai-dev-team:off"):
                with self.subTest(shape=shape, words=words):
                    self.prompt(lead, shape % words)
                    self.assertTrue(guard.hotfix_active(dict(lead)))
        self.prompt(lead, "hotfix off")
        self.assertFalse(guard.hotfix_active(dict(lead)))

    def test_the_users_own_prompt_still_sets_a_hotfix(self):
        _, _, lead = gs.open_run("test-own-hotfix")
        for text in (
            "hotfix: the <agent-message> parser",
            "hotfix this, the report said:\n" + AGENT % "a test fails",
            "Why does \"Another Claude session sent a message:\" show twice? hotfix it",
            REMINDER + "hotfix the button",
            "<command-message>note</command-message>\n<command-name>/note</command-name>\n"
            "<command-args>hotfix the button</command-args>",
        ):
            with self.subTest(text=text):
                self.prompt(lead, text)
                self.assertTrue(guard.hotfix_active(dict(lead)))
                self.prompt(lead, REMINDER + "hotfix off, see <task-notification>")
                self.assertFalse(guard.hotfix_active(dict(lead)))
        self.prompt(lead, REMINDER.replace("task list", "hotfix") + "go on")
        self.assertFalse(guard.hotfix_active(dict(lead)), "the word stands in the reminder alone")

    def test_a_machine_prompt_switches_neither_team_nor_hang_up(self):
        os.environ["AI_DEV_TEAM_LAUNCHER"] = "1"
        who = {"session_id": "test-machine-team", "cwd": gs.scratch()}
        for shape in MACHINE:
            for words in ("go on", "/ai-dev-team:on", "/ai-dev-team:off", "/hangs-up"):
                with self.subTest(shape=shape, words=words):
                    self.assertEqual(self.prompt(who, shape % words), "")
                    self.assertIsNone(guard.team_switch(dict(who)))
                    self.assertIsNone(guard.hangup_state(dict(who)))
        self.assertIn(guard.TEAM_NOTE_AUTO[:60], self.prompt(who, "build the page"))
        guard.write_hangup(dict(who), "active")
        for shape in MACHINE:
            for words in ("/iam-back", "/ai-dev-team:off"):
                with self.subTest(shape=shape, words=words):
                    note = self.prompt(who, shape % words)
                    self.assertIn(guard.HANGUP_NOTE_ON, note)
                    self.assertNotIn("relayed", note)
                    self.assertEqual(guard.hangup_state(dict(who)), "active")
                    self.assertEqual(guard.team_switch(dict(who)), "on")
        wrapped = "<command-message>%s</command-message>\n<command-name>/%s</command-name>"
        self.prompt(who, REMINDER + wrapped % (("ai-dev-team:iam-back",) * 2))
        self.assertIsNone(guard.hangup_state(dict(who)))
        self.prompt(who, wrapped % (("ai-dev-team:off",) * 2))
        self.assertEqual(guard.team_switch(dict(who)), "off")

    def test_a_report_quoted_in_the_users_prompt_sets_no_hotfix(self):
        _, _, lead = gs.open_run("test-quoted-hotfix")
        for text in (
            "go on\n\n" + AGENT % "the hotfix is in",
            "go on\n" + PEER % "hotfix" + "\nthanks",
            "go on\n" + AGENT % "a </agent-message> hotfix this",
            "see <task-notification>\nhotfix\n</task-notification>",
        ):
            with self.subTest(text=text):
                self.prompt(lead, text)
                self.assertFalse(guard.hotfix_active(dict(lead)))
        self.prompt(lead, AGENT.replace("<agent", "see <agent", 1) % "a test fails" + "\nhotfix this")
        self.assertTrue(guard.hotfix_active(dict(lead)))

    def test_a_wake_up_the_model_worded_changes_no_mode(self):
        path = os.path.join(gs.scratch(), "t.jsonl")
        who = {"session_id": "test-wake", "cwd": gs.scratch(), "transcript_path": path}

        def state():
            return guard.hotfix_active(dict(who)), guard.team_switch(dict(who)), guard.hangup_state(dict(who))

        def wrapped(name):
            return ("<command-message>ai-dev-team:%s</command-message>\n<command-name>/ai-dev-team:%s</command-name>"
                    "\n<command-args></command-args>" % (name, name))

        def reset(hang):
            for file in (guard.hotfix_marker(dict(who)), guard.team_marker(dict(who)), guard.hangup_marker(dict(who))):
                if os.path.exists(file):
                    os.remove(file)
            if hang:
                guard.write_hangup(dict(who), "active")

        hotfix = "Watchdog check: review the hotfix run"
        for armed, sent, hang, typed in (
            (hotfix, hotfix, None, (True, None, None)),
            (" %s\n" % hotfix, REMINDER + hotfix, None, (True, None, None)),
            ("/ai-dev-team:on continue", "/ai-dev-team:on continue", None, (False, "on", None)),
            ("/ai-dev-team:off", "/ai-dev-team:off", None, (False, "off", None)),
            ("/off", wrapped("off"), None, (False, "off", None)),
            ("/ai-dev-team:hangs-up", "/ai-dev-team:hangs-up", None, (False, None, "handoff")),
            ("/ai-dev-team:iam-back", "/ai-dev-team:iam-back", "active", (False, None, None)),
            ("/iam-back", wrapped("iam-back"), "active", (False, None, None)),
        ):
            for tool in ("ScheduleWakeup", "CronCreate"):
                with self.subTest(sent=sent, tool=tool):
                    gs.write(path, gs.tool_line(tool, {"delaySeconds": 300, "prompt": armed}))
                    reset(hang)
                    self.prompt(who, sent)
                    self.assertEqual(state(), (False, None, hang))
                    if sent[0] == "/":
                        self.prompt(who, sent + " now")
                        self.assertEqual(state(), typed, "the user adds a word")
            others = gs.tool_line("Agent", {"prompt": armed}) + gs.tool_line("ScheduleWakeup", {"prompt": "x"})
            others += '{"ScheduleWakeup"\n' + gs.tool_line("CronCreate", {"cron": "* * * * *"})
            for label, body in (("no such call", others), ("not UTF-8", None), ("missing", ""), ("no path", "")):
                with self.subTest(sent=sent, transcript=label):
                    if body is None:
                        with open(path, "wb") as f:
                            f.write(b"\xff\xfe\n")
                    elif body:
                        gs.write(path, body)
                    elif os.path.exists(path):
                        os.remove(path)
                    reset(hang)
                    self.prompt(gs.with_(who, {"transcript_path": None}) if label == "no path" else who, sent)
                    self.assertEqual(state(), typed)

    def test_the_user_is_told_when_a_command_equals_a_wake_up(self):
        _, tr, lead = gs.open_run("test-wake-note")
        plain = {"session_id": "test-wake-plain", "cwd": gs.scratch(), "transcript_path": tr}

        def arm(tool, value):
            gs.write(tr, gs.skill_load() + gs.tool_line(tool, value))

        for who, text in ((lead, "check the hotfix run"), (lead, "/ai-dev-team:iam-back"),
                          (plain, "/ai-dev-team:continue")):
            with self.subTest(text=text):
                arm("CronCreate", {"cron": "* * * * *", "prompt": text})
                out = json.loads(self.prompt(who, text))
                self.assertEqual(out["systemMessage"], guard.WAKE_UP_NOTE)
                self.assertIn(guard.WAKE_UP_NOTE, out["hookSpecificOutput"]["additionalContext"])
                self.assertNotIn(guard.WAKE_UP_NOTE, self.prompt(who, text + " now"))
        gs.write(plain["transcript_path"], gs.tool_line("CronCreate", {"prompt": "check the hotfix run"}))
        self.assertEqual(self.prompt(plain, "check the hotfix run"), "", "a plain session gets no hotfix note")

    def test_only_the_newest_scheduled_wake_up_counts(self):
        path = os.path.join(gs.scratch(), "t.jsonl")
        text = "/ai-dev-team:continue"
        armed = gs.tool_line("ScheduleWakeup", {"delaySeconds": 300, "prompt": text})
        copy = gs.jline({"type": "api-request-blob", "message": {"content": [
            {"type": "tool_use", "name": "ScheduleWakeup", "input": {"stop": True}}]}})
        for n, (label, lines, switch) in enumerate((
            ("armed", armed, None),
            ("stopped", armed + gs.tool_line("ScheduleWakeup", {"stop": True}), "on"),
            ("replaced", armed + gs.tool_line("ScheduleWakeup", {"delaySeconds": 300, "prompt": "x"}), "on"),
            ("armed again", gs.tool_line("ScheduleWakeup", {"stop": True}) + armed, None),
            ("a copy of an earlier stop", armed + copy, None),
            ("a cron beside it", gs.tool_line("CronCreate", {"prompt": text})
             + gs.tool_line("ScheduleWakeup", {"stop": True}), None),
        )):
            with self.subTest(label):
                gs.write(path, lines)
                who = {"session_id": "test-newest-%d" % n, "cwd": gs.scratch(), "transcript_path": path}
                self.prompt(who, text)
                self.assertEqual(guard.team_switch(dict(who)), switch)

    def test_a_log_of_unclosed_tags_is_read_in_time(self):
        who = {"session_id": "test-unclosed", "cwd": gs.scratch()}
        for tail, on in (("", True), ("</agent-message>", False)):
            with self.subTest(tail=tail):
                text = "log:\n" + '<agent-message from="a1b2c3d4">hotfix </x>\n' * 10000 + tail
                started = time.monotonic()
                self.prompt(who, text)
                self.assertLess(time.monotonic() - started, 1)
                self.assertEqual(guard.hotfix_active(dict(who)), on)
            marker = guard.hotfix_marker(dict(who))
            if os.path.exists(marker):
                os.remove(marker)

    def test_user_messages_leave_out_what_a_machine_sent(self):
        path = os.path.join(gs.scratch(), "t.jsonl")

        def words(entry):
            gs.write(path, gs.jline(entry))
            return guard.user_messages(path).split()

        def entries(text, origin=None):
            extra = {"origin": {"kind": origin}} if origin else {}
            yield dict({"type": "user", "message": {"role": "user", "content": text}}, **extra)
            yield dict({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}},
                       **extra)
            yield {"type": "attachment", "attachment": dict({"type": "queued_command", "prompt": text}, **extra)}

        for shape in MACHINE:
            for entry in entries(shape % "zebra"):
                with self.subTest(entry=entry):
                    self.assertEqual(words(entry), [])
        for origin in ("peer", "task-notification", "plugin", "auto-continuation"):
            for entry in entries("zebra", origin):
                with self.subTest(entry=entry):
                    self.assertEqual(words(entry), [])
        summary = {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "zebra"}}
        self.assertEqual(words(summary), [])
        for text, origin in (("<bash-input>zebra</bash-input>", None),
                             ('<channel source="x">zebra</channel>', None), ("zebra", None),
                             ("zebra", "human"), ("zebra", "channel"), (REMINDER + "zebra", None),
                             ("zebra, see <agent-message>", None), (AGENT % "zebra", "human")):
            for entry in entries(text, origin):
                with self.subTest(entry=entry):
                    self.assertIn("zebra", words(entry))


if __name__ == "__main__":
    unittest.main()
