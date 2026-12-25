"""Guard cases: shared tree, chained merges, note times, leader detection and the hotfix."""
import json
import os
import time
import unittest

from guard_support import (GuardCase, bash, cmd, d, guard, jdump, jline, local_time, open_run, scratch, spawn_hook,
                           with_, write)


class SharedTree(GuardCase):
    def test_shared_tree_cases(self):
        cases = [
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
            ("grep -n \"fn spawn\\|setsid\\|killpg\" -r src | head", False),
            ("rg -n \"pub fn setsid\\|nohup\" src; grep -c \"git stash\" f", False),
            ("echo \"- $(date +%H:%M) note: the guard denied greps for setsid/pkill names\" >> notes.md", False),
            ("echo \"$(grep 'setsid' f)\"", False),
            ("echo \"$(setsid x)\"", True),
            ("echo \"`pkill x`\"", True),
            ("echo \"$(cat \"f\"; pkill x)\"", True),
            ("echo \"git stash\" | sh", True),
            ("bash -c \"setsid x\"", True),
            ("setsid -f x", True),
            ("grep -n \"a\" f; setsid x", True),
            ("grep -n \"a\" f && nohup x", True),
            ("echo \"x\"; pkill -f y", True),
            ("echo \"x\" & disown", True),
            ("git update-index --add src/a.rs", True),
            ("git -C /tmp/wt update-index --add src/a.rs", True),
            ("grep -n \"git update-index\" notes.md", False),
            ("echo \"D=$DISPLAY\"; command -v Xvfb xvfb-run script setsid; grep -rn \"x\" src | head", False),
            ("which setsid sha256sum openssl; ls -ld target", False),
            ("for t in 'setsid' sha256sum; do command -v \"$t\"; done", False),
            ("if command -v setsid >/dev/null; then echo y; fi", False),
            ("cat > run.sh <<EOF\ncd $S; bash r.sh \\$B > o.txt 2>&1 &\nwait; echo \"done \\$(date +%T)\"\nEOF\ndate",
             False),
            ("cat >> notes.md <<EOF\n| BASE-15 | pass | no pkill; no git stash |\nEOF", False),
            ("python3 -I - <<'E'\nimport json\nfor l in open('t.jsonl'):\n"
             "    if 'xvfb script setsid' in l: print(l)\nE", False),
            ("python3 - <<'EOF'\nrows={'BASE-15': 'no pkill, pty driven'}\nprint(rows)\nEOF", False),
            ("git stash list | head -1; git stash show -p", False),
            ("command -v x && setsid y", True),
            ("which x; nohup y", True),
            ("for t in a b; do pkill -f \"$t\"; done", True),
            ("for t in $(pkill x); do :; done", True),
            ("cat > run.sh <<EOF\n$(git stash)\nEOF", True),
            ("cat > run.sh <<EOF\nx\nEOF\n./run.sh > o.txt 2>&1 &", True),
            ("cat <<EOF | bash\npkill x\nEOF", True),
            ("python3 - <<'EOF'\nimport subprocess\nsubprocess.run('git stash', shell=True)\nEOF", True),
            ("python3 - <<'EOF'\nimport os\nos.setsid()\nEOF", True),
            ("git stash push -m wip", True),
            ("export TEAM_BIN=/b; $TEAM_BIN/team-browser.sh start http://localhost:5173", False),
        ]
        for command, want in cases:
            with self.subTest(command=command):
                self.assertIs(guard.shared_tree_denied(cmd(command), True), want)

    def test_a_quote_that_ends_past_its_part_hides_nothing(self):
        for command in (
            "cat <<EOF\nit's $(echo \"a'; git reset --hard ) \" \"c\nEOF",
            "cat > /tmp/x.md <<EOF\nit's $(echo \"a'; git reset --hard ) \" \"c\nEOF",
        ):
            with self.subTest(command=command):
                self.assertIs(guard.shared_tree_denied(cmd(command), True), True)

    def test_shared_tree_reasons(self):
        for command, rule, fragment in (
            ("cd x && git checkout mod.rs && ls", "BASE-11", "git checkout mod.rs"),
            ("ls; pkill -f y", "BASE-15", "pkill"),
            ("./run.sh > o.txt 2>&1 &\necho started", "BASE-14", "./run.sh > o.txt 2>&1 &"),
            ("git -C /w commit -m x", "BASE-24", "git commit"),
            ("git rm old.txt", "BASE-24", "git rm"),
            ("git -C /w mv a.txt b.txt", "BASE-24", "git mv"),
        ):
            with self.subTest(command=command):
                found = guard.shared_tree_match(cmd(command), True)
                self.assertIsNotNone(found)
                self.assertEqual(tuple(found), (rule, fragment))
                reason = guard.shared_reason(found)
                self.assertIn("(%s)" % rule, reason)
                self.assertIn("`%s`" % fragment, reason)
                plain = "use plain mv/rm with an explicit file list (BASE-11)" in reason
                self.assertEqual(plain, fragment.split()[-1] in ("add", "rm", "mv"))

    def test_jobs_started_side_by_side(self):
        heavy = "$TEAM_BIN/run-heavy.sh"
        denied = (
            "for k in 1 2; do ./g.sh $k & done; wait",
            "for k in 1 2\ndo\n  ./g.sh $k & pids=\"$pids $!\"\ndone",
            "(a.sh & b.sh & wait)",
            "./serve & curl localhost",
            "./serve >o.txt 2>&1 & curl localhost",
            "{ ./a; } & ./b",
            "(./a)& ./b",
            "./a & # the server\n./b",
            "echo it\\'s; ./a & ./b",
            "# don't wait\n./a & ./b",
            "x=$(./a & ./b)",
            "echo \"$(./a & ./b)\"",
            "bash -c 'for k in 1 2; do ./g.sh $k & done; wait'",
            heavy + " bash -c './a & ./b; wait'",
            "bash <<'EOF'\n./a & ./b\nEOF",
            "curl http://localhost/x?a=1&b=2",
            "ls *.sh | xargs -P4 -n1 bash",
            "seq 9 | xargs -P 4 -I{} ./g.sh {}",
            "seq 9 | xargs -0rP 4 ./g.sh",
            "seq 9 | xargs -n 1 --max-procs=4 python3 g.py",
            "seq 9 | xargs --max-procs 4 g.py",
            "seq 9 | xargs -P $(nproc) sh -c './x $0'",
            "seq 9 | xargs -P\"$N\" env A=1 timeout 60 node g.mjs",
            "find . -name '*.sh' -print0 | xargs -0 -P0 -n1 sh",
            "parallel ./g.sh ::: 1 2",
            "parallel -j 4 'bash {}' ::: a b",
            "parallel ::: ./a.sh ./b.sh",
            "seq 9 | parallel --jobs=4 --results out python3 g.py {}",
            "echo $'it\\'s' & ./x",
            "bash -c \"echo $'it\\'s' & ./x\"",
            "coproc ./serve; ./b",
            "command -v x >/dev/null 2>&1 & ./b",
            "ls # it's `a\n./a & ./b",
            "seq 9 | xargs -P4 $TEAM_WS/qa-artifacts/T1/run",
            "seq 9 | xargs -P4 -n1 /tmp/work/run --all",
            "seq 9 | xargs -P4 ./bin/x.sh",
            "seq 9 | xargs -P4 ./x",
            "seq 9 | xargs -P4 timeout 60 ~/work/run",
            "ls | xargs -P4 -I{} {}",
            "xargs -P 4 -n1 < jobs.txt ./g.sh",
            "seq 9 | xargs -P4 bash g.sh -n",
            "seq 9 | xargs -P4 node g.mjs --check",
            "parallel $TEAM_WS/qa-artifacts/T1/run ::: 1 2",
            "parallel < jobs.txt",
            "parallel -j 4 <<'EOF'\n./a\n./b\nEOF",
            "cat jobs | parallel",
            "cat jobs | parallel -j4 2>/dev/null",
            "parallel -j4 :::: jobs.txt",
            "parallel -a jobs.txt",
            "parallel 'cd x && ./x.sh {}' ::: 1 2",
            "parallel ::: 'cd a && ./x.sh' 'gzip b'",
        )
        allowed = (
            "a && b",
            "a 2>&1 | tee f",
            "a &> f; b",
            "a &>> f; b",
            "a >& f; b",
            "a |& tail",
            "echo $((a & 1)) x",
            "y=${x//&/and} ls; echo ${z:-a & b}",
            "if (( a & b )); then x; fi",
            "(( (a & 1) & b )) || x",
            "# a & b\nls",
            "ls # a & b",
            "git commit -m \"a & b\"",
            "git commit -m 'it is a & b' && ls",
            "git commit -F - <<'EOF'\nfix a & b\nEOF",
            "curl \"http://x?a=1&b=2\"",
            "rg 'a & b'",
            "rg -n 'x' f | xargs -n1 echo 'a & b'",
            "sed 's/x/&y/; s/a/& b/' f",
            "sed s/x/\\&y/ f",
            "case $x in a) ls ;& b) ls ;;& c) ls ;; esac",
            "cat > run.sh <<'EOF'\nfor k in 1 2; do ./g.sh $k & done; wait\nEOF",
            "cat > run.sh <<EOF\n./a & ./b\nEOF",
            "python3 - <<'EOF'\nx = a & b\nEOF",
            "node -e 'x = a & b'",
            "bash -c 'x=$((1 & 2)); a && b'",
            "rg -l x | xargs -P4 grep y",
            "rg -l x | xargs -P 4 grep y g.sh",
            "seq 9 | xargs -P1 ./g.sh",
            "seq 9 | xargs -P 1 -n1 bash",
            "seq 9 | xargs --max-procs=1 ./g.sh",
            "seq 9 | xargs -n 4 ./g.sh",
            "seq 9 | xargs -P4 -n1 " + heavy + " ./g.sh",
            "seq 9 | xargs -P 4 -I{} sh -c '" + heavy + " ./g.sh {}'",
            "parallel -j1 ./g.sh ::: 1 2",
            "parallel " + heavy + " ./g.sh ::: 1 2",
            "parallel gzip ::: a.py b.sh",
            "parallel --version",
            "rg parallel g.sh",
            "command -v flock >/dev/null 2>&1 || ls",
            "if type ip &>/dev/null; then ls; fi",
            "ls # or `a & b`\nls",
            "ls # or $(a & b)",
            "echo $'it\\'s & x'",
            "echo $'it\\'s' && ./x",
            "echo $'a\\\\' '& b'",
            "ls *.sh | xargs -P4 -n1 bash -n",
            "ls *.sh | xargs -P4 -I{} sh -n {}",
            "ls *.js | xargs -P4 -n1 node --check",
            "ls *.js | xargs -P4 -n1 node -c",
            "ls *.py | xargs -P4 python3 -m py_compile",
            "ls *.php | xargs -P4 -n1 php -l",
            "parallel bash -n ::: a.sh b.sh",
            "ls | xargs -P4 /usr/bin/gzip",
            "ls | xargs -P4 ./node_modules/.bin/prettier --check",
            "ls | xargs -P8 ~/.cargo/bin/rustfmt",
            "ls | xargs -P8 /home/u/.local/bin/ruff check",
            "ls | xargs -P4 -n1 pytest",
            "parallel 'cd {} && gzip x' ::: a b",
            "parallel 'cd {} && " + heavy + " ./x.sh' ::: a b",
            "parallel < list gzip",
            "parallel --dry-run < jobs.txt",
            "command -v parallel; bash -c 'command -v parallel'",
            "npx playwright test --workers 2",
        )
        for command, want in [(c, True) for c in denied] + [(c, False) for c in allowed]:
            with self.subTest(command=command):
                self.assertIs(guard.shared_tree_denied(cmd(command), False), want)

    def test_the_reason_for_side_by_side_jobs_names_the_way_out(self):
        for command, fragment in (
            ("ls\nfor k in 1 2; do ./g.sh $k & done; wait", "do ./g.sh $k &"),
            ("seq 9 | xargs -P4 ./g.sh x", "xargs -P4 ./g.sh x"),
        ):
            with self.subTest(command=command):
                found = guard.shared_tree_match(cmd(command), True)
                self.assertEqual(tuple(found), ("BASE-14", fragment))
                for text in ("(BASE-14)", "one after another", "run-heavy.sh", "worker option"):
                    self.assertIn(text, guard.shared_reason(found))

    def test_the_search_for_side_by_side_jobs_stays_linear(self):
        for text in ("a && ", "x=$(b) && ", "$(", "((", "# & '\n", "xargs -P1 a | ", "& ' ", "a \\\n",
                     "cat <<E\n&", "sh -c 'a && b'; ", "sh ", "$'a\\'", "$'a\\'b' & ' ", "<a ",
                     "parallel 'a;", "parallel ::: 'gzip a' "):
            with self.subTest(text=text):
                command = "ls && " + text * (200_000 // len(text))
                started = time.process_time()
                guard.shared_tree_match(cmd(command), True)
                self.assertLess(time.process_time() - started, 3)

    def test_chained_merges(self):
        for command, want in (
            ("git -C /w/t1 merge main && git merge --no-ff t1", True),
            ("git -C /w/t1 merge main; git -C /r merge --no-ff t1", True),
            ("git -C /w/t1 merge main", False),
            ("git merge --no-ff t1 || git merge --abort", False),
            ("git merge-base main t1; git merge main", False),
            ("echo '- merge route: git merge main, then git merge t1' >> notes.md; git merge main", False),
        ):
            with self.subTest(command=command):
                self.assertEqual(guard.chained_merge_denied(cmd(command)), want)


@unittest.skipIf(os.name == "nt", "a Unix only case")
class NoteTimes(GuardCase):
    def test_note_times(self):
        now = local_time(2026, 1, 1, 19, 6)
        for command, want in (
            ("cat >> /x/.ai-dev-team/workspace/02_tasks.md <<'EOF'\n- 19:16 T1 DONE\nEOF", True),
            ("cat >> /x/.ai-dev-team/workspace/02_tasks.md <<EOF\n- $(date +%H:%M) T1 DONE\nEOF", False),
            ("cat >> /x/.ai-dev-team/workspace/02_tasks.md <<'EOF'\n- 19:07 T1 DONE\n- 18:40 user said go\nEOF", False),
            ("perl -pi -e 's/^- 19:05 T1/- 19:30 T1/' /x/.ai-dev-team/workspace/02_tasks.md", True),
            ("printf -- '- 19:20 D1 kept\\n' >> /x/.ai-dev-team/workspace/decisions.md", True),
            ("echo '- 18:58 late' >> /x/.ai-dev-team/workspace/02_tasks.md", False),
            ("grep -n '^- 19:30' /x/.ai-dev-team/workspace/02_tasks.md", False),
        ):
            with self.subTest(command=command):
                data = {"tool_name": "Bash", "tool_input": {"command": command}}
                self.assertEqual(guard.future_note_time(data, now) is not None, want)


class Leader(GuardCase):
    def test_leader_detection(self):
        listing = {"type": "attachment", "attachment": {
            "content": "- ai-dev-team:dev-team: Orchestrates the AI software team"}}
        cases = [
            ([listing], False),
            ([{"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content":
               "USER: <command-message>ai-dev-team:dev-team</command-message>\n"
               "<command-name>/ai-dev-team:dev-team</command-name>"}]}}], False),
            ([{"type": "assistant", "message": {"content": [{"type": "text", "text":
               "a typed `<command-name>/ai-dev-team:dev-team</command-name>` counts"}]}}], False),
            ([{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Agent", "input":
               {"prompt": "\"skill\":\"ai-dev-team:dev-team\""}}]}}], False),
            ([listing, {"type": "user", "message": {"role": "user", "content":
               "<command-message>ai-dev-team:dev-team</command-message>\n"
               "<command-name>/ai-dev-team:dev-team</command-name>\n<command-args>go</command-args>"}}], True),
            ([{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Skill", "input":
               {"skill": "ai-dev-team:dev-team"}}]}}], True),
        ]
        tmp = scratch()
        for n, (entries, want) in enumerate(cases):
            with self.subTest(case=n):
                path = os.path.join(tmp, "t%d.jsonl" % n)
                write(path, "".join(jline(e) for e in entries))
                self.assertEqual(guard.transcript_loads_skill(path), want)

    def test_hotfix_prompts(self):
        hook = {"session_id": "test-hotfix"}
        for prompt, state, active in (
            ("why does the command fail?", None, False),
            ("please hotfix this, small change", "on", True),
            ("also fix the second case", None, True),
            ("hotfix off", "off", False),
            ("hotfix: the button label", "on", True),
            ("/ai-dev-team:on continue", "off", False),
            ("make it a task, not a hotfix", None, False),
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(guard.prompt_check(with_(hook, {"prompt": prompt})), state)
                self.assertEqual(guard.hotfix_active(d(hook), None), active)
        marker = "touch /tmp/%sx" % guard.HOTFIX_PREFIX
        self.assertTrue(guard.marker_touched(cmd(marker)))


class Program(GuardCase):
    def test_the_program_exits_zero_and_silent_on_stderr(self):
        lead = open_run("test-program")[2]

        def event(command):
            return jdump(with_(bash(lead, command), {"hook_event_name": "PreToolUse"}))

        self.assertEqual(spawn_hook(event("ls")), "")
        denied = json.loads(spawn_hook(event("git stash")))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn("(BASE-11)", denied["permissionDecisionReason"])
        for raw in ("{not json", "", "[]"):
            with self.subTest(raw=raw):
                self.assertEqual(spawn_hook(raw), "")

    def test_a_long_line_of_loops_is_denied_before_the_time_limit(self):
        lead = open_run("test-program-long")[2]
        for name, loops in (("one loop word", "for " + "do done " * 12500), ("many", "for x do done " * 7000)):
            with self.subTest(name):
                command = "echo " + "a " * 50000 + loops + " do sleep 1"
                out = spawn_hook(jdump(with_(bash(lead, command), {"hook_event_name": "PreToolUse"})))
                self.assertTrue(out, "out of time: the call passes")
                denied = json.loads(out)["hookSpecificOutput"]
                self.assertEqual(denied["permissionDecision"], "deny")
                self.assertIn("(BASE-14, COST-3)", denied["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
