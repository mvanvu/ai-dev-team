"""Guard cases: steps of the final report, board and archive clean-up, team notes, `rm` paths."""
import os
import unittest

import guard_support as gs
from guard_support import guard
from team_tool.guard import shell

BOARD = gs.BOARD


def stop_out(lead, **stop):
    out = guard.Out()
    guard.handle_bytes(gs.jdump(gs.with_(lead, stop)).encode("utf-8"), out)
    return out.text()


class FinalReportTest(gs.GuardCase):
    def test_a_step_done_for_a_report_stays_done(self):
        def flow(sid, digest_first):
            root, tr, lead = gs.batch_run(sid, "| T1 | a | done | 0 |\n")
            state = os.path.join(root, ".ai-dev-team")
            second = os.path.join(state, "workspace/02_tasks-b.md")
            history = os.path.join(state, "memory/history.md")
            gs.write(second, BOARD + "| B1 | a | done | 0 |\n")
            lines = [gs.skill_load()]

            def report(done):
                lines.append(done)
                lines.append(gs.text_line("🏁 Done"))
                gs.write(tr, "".join(lines))
                return stop_out(lead, hook_event_name="Stop", last_assistant_message="🏁 Done", stop_hook_active=True)

            digest = gs.tool_line("Edit", {"file_path": history})
            cleaned = f"COST-22 end-clean --fix ran for {root}"
            clean = gs.call_lines("c1", "$TEAM_BIN/rule-checks.sh end-clean /r --fix", cleaned)
            if digest_first:
                gs.write(history, "- x\n")
                sent_back = report(digest + clean)
                self.assertIn("02_tasks-b.md", sent_back, sid)
                os.remove(second)
                last = ""
            else:
                sent_back = report("")
                self.assertIn("end-clean", sent_back, sid)
                sent_back = report(clean)
                self.assertIn("02_tasks-b.md", sent_back, sid)
                self.assertNotIn("end-clean", sent_back, sid)
                os.remove(second)
                sent_back = report("")
                self.assertIn("history.md", sent_back, f"{sid}, the clean-up was done")
                self.assertNotIn("end-clean", sent_back, f"{sid}, the clean-up was done")
                gs.write(history, "- x\n")
                last = digest
            self.assertEqual(report(last), "", f"{sid}: every step was done once")
            self.assertIn("end-clean", report(""), f"{sid}, the next report is checked from the start")

        flow("test-steps-1", False)
        flow("test-steps-2", True)

    @unittest.skipIf(os.name == "nt", "a file name of raw bytes")
    def test_a_file_name_that_is_not_utf8_switches_no_check_off(self):
        root, _, lead = gs.batch_run("test-odd-name", "| T1 | a | done | 0 |\n")
        ws = os.path.join(root, ".ai-dev-team/workspace")
        odd = os.path.join(os.fsencode(ws), b"shot-\xff.png")
        with open(odd, "wb") as handle:
            handle.write(b"x")
        out = stop_out(lead, hook_event_name="Stop", last_assistant_message="🏁 Done")
        self.assertIn("end-clean", out, "the report is still checked")
        code, out = gs.close_cmd(os.path.join(root, ".ai-dev-team"), "all")
        self.assertTrue(code == 0 and os.path.exists(odd) and "1 entries stay whose names are not UTF-8" in out, out)

    def test_a_report_is_sent_back_a_bounded_number_of_times(self):
        root, _, lead = gs.batch_run("test-bound", "| T1 | a | done | 0 |\n")
        gs.write(os.path.join(root, ".ai-dev-team/workspace/02_tasks-b.md"), BOARD + "| T2 | a | done | 0 |\n")

        def stop(sid, text, active):
            return stop_out(
                lead, session_id=sid, hook_event_name="Stop", last_assistant_message=text, stop_hook_active=active)

        def until_sent(sid, start):
            return next((n for n in range(60) if not stop(sid, f"🏁 Done, wording {start + n}", n > 0)), None)

        first = until_sent("test-bound", 0)
        self.assertTrue(first is not None and 6 <= first <= 12, f"three open checks, a new wording each time: {first}")
        self.assertEqual(until_sent("test-bound", 100), first, "the next report is checked again")

        guard.write_hangup({"session_id": "test-bound-away"}, "active")
        gs.team_on("test-bound-away")
        left = next((n for n in range(90)
                     if not stop("test-bound-away", f"🏁 Done.\n**Next steps:**\n- item {n}", n > 0)), None)
        self.assertTrue(left is not None and 10 <= left <= 30, left)

    def test_a_final_report_names_a_board_that_stays(self):
        root, tr, lead = gs.batch_run("test-stays", "| T1 | a | todo | 0 |\n")
        clean = gs.tool_line("Bash", {"command": "$TEAM_BIN/rule-checks.sh end-clean /r --fix"})
        gs.write(tr, gs.skill_load() + clean)

        def report(text):
            return stop_out(lead, hook_event_name="Stop", last_assistant_message=text)

        self.assertEqual(report("🏁 Done"), "")
        second = os.path.join(root, ".ai-dev-team/workspace/02_tasks-b.md")
        gs.write(second, BOARD + "| B1 | a | todo | 0 |\n")
        sent_back = report("🏁 Done")
        for part in ("COST-22", "02_tasks-b.md", "--close"):
            self.assertIn(part, sent_back)
        self.assertEqual(report("🏁 Done. 02_tasks-b.md stayed: another session works from it"), "")
        os.remove(second)
        gs.write(os.path.join(root, ".ai-dev-team/closing/02_tasks-b.md"), "x")
        self.assertIn("closing", report("🏁 Done"))

    def test_a_team_command_never_sets_the_test_switches_of_the_clean_up(self):
        _root, _tr, lead = gs.batch_run("test-switch", "| T1 | a | todo | 0 |\n")
        dev = gs.with_(lead, {"agent_id": "a1", "agent_type": "ai-dev-team:developer"})
        plain = gs.with_(lead, {"session_id": "test-switch-plain"})
        for command in (
            "AI_DEV_TEAM_ARCHIVE_SETTLE_MIN=0 $TEAM_BIN/rule-checks.sh prune-archives $TEAM_STATE",
            "export AI_DEV_TEAM_PROC_DIR=/tmp/x; $TEAM_BIN/rule-checks.sh end-clean /r --fix",
            "env AI_DEV_TEAM_PROC_DIR=\"/tmp/x\" $TEAM_BIN/rule-checks.sh end-clean /r --fix",
            "bash -c 'AI_DEV_TEAM_ARCHIVE_SETTLE_MIN=0 ./rule-checks.sh prune-archives x'",
            "AI_DEV_TEAM_CGROUP_DIR=/tmp/x $TEAM_BIN/run-heavy.sh make",
        ):
            with self.subTest(command=command):
                for who in (lead, dev):
                    self.assertIn("COST-22", gs.hook_reason(gs.bash(who, command)))
                self.assertEqual(gs.hook_reason(gs.bash(plain, command)), "")
        for command in ("grep -n AI_DEV_TEAM_PROC_DIR a.sh", "echo $AI_DEV_TEAM_ARCHIVE_SETTLE_MIN",
                        "grep -n AI_DEV_TEAM_CGROUP_DIR a.sh", "AI_DEV_TEAM_LOCK=/tmp/l ls"):
            with self.subTest(command=command):
                self.assertEqual(gs.hook_reason(gs.bash(dev, command)), "")

    def test_an_archive_waits_for_a_prune_after_it_settled(self):
        root, tr, lead = gs.batch_run("test-settle", "| T1 | a | todo | 0 |\n")
        gs.write(os.path.join(root, ".ai-dev-team/workspace_20250101-1000/02_tasks.md"), "x")
        self.assertIn("prune-archives", gs.hook_reason(gs.review_spawn(lead)))
        os.environ.pop("AI_DEV_TEAM_ARCHIVE_SETTLE_MIN", None)
        self.assertEqual(gs.hook_reason(gs.review_spawn(lead)), "", "a prune now would leave it")

        now = guard.rt.now()

        def name(ago):
            return f"workspace_{guard.stamp(now - ago)}"

        prune = "$TEAM_BIN/rule-checks.sh prune-archives $TEAM_STATE"
        dry = f"{prune} --dry-run"
        clean = "rule-checks.sh end-clean /r --fix"
        old = "workspace_20250101-1000"
        # the archives, each with the seconds since it changed, the calls with the seconds since they were made
        for label, archives, calls, waits in (
            ("no run", [(old, 400.0)], [], 0),
            ("just changed", [(old, 200.0)], [], None),
            ("a run while it settled", [(old, 400.0)], [(prune, 390.0)], 0),
            ("a run after that, whatever it kept", [(old, 400.0)], [(prune, 390.0), (prune, 50.0)], None),
            ("end-clean", [(name(600.0), 600.0)], [(clean, 200.0)], None),
            ("a dry run", [(name(600.0), 600.0)], [(dry, 200.0)], 0),
            ("made after the run", [(old, 9000.0), (name(600.0), 600.0)], [(prune, 3600.0)], 1),
            ("a change time the system does not record", [(name(600.0), 9000.0)], [(prune, 3600.0)], 0),
            ("a stamp ahead of the clock", [(name(-86400.0), 600.0)], [(prune, 60.0)], None),
        ):
            with self.subTest(label):
                lines = "".join(gs.bash_line(command, now - ago) for command, ago in calls)
                gs.write(tr, gs.skill_load() + lines)
                made = [(n, now - ago) for n, ago in archives]
                got = guard.unpruned(tr, root, made, 300.0)
                self.assertEqual(got, None if waits is None else made[waits][0])


class NotesTest(gs.GuardCase):
    def test_product_text_and_captured_output_in_notes(self):
        root, tr, lead = gs.open_run("test-literal")
        typed = "Cho tôi xem báo cáo doanh thu theo từng chi nhánh trước đã"
        queued = gs.jdump({"type": "attachment", "attachment": {
            "type": "queued_command", "prompt": "Nhớ làm thêm phần xuất hoá đơn điện tử"}})
        report = "<task-notification>Trạng thái: đang đồng bộ dữ liệu với máy chủ</task-notification>"
        gs.write(tr, f"{gs.skill_load()}{gs.user_line(typed)}{queued}\n{gs.user_line(report)}")
        dev = gs.with_(lead, {"agent_id": "a1", "agent_type": "ai-dev-team:qc"})

        def put(path, body):
            file = os.path.join(root, ".ai-dev-team", path)
            return gs.hook_reason(gs.with_(dev, {"tool_name": "Write",
                                                 "tool_input": {"file_path": file, "content": body}}))

        review, qc = "workspace/03_review_T1.md", "workspace/05_qc_report.md"

        hint = "Mật khẩu mới phải dài hơn mật khẩu cũ ít nhất hai ký tự"
        line = f"- Scenario: \"{hint}\" does not say longer than what.\n"
        self.assertIn("BASE-52", put(review, line), "no language file holds it")
        for hidden in ("docs/vi.md", "node_modules/x/locales/vi.json", ".cache/locales/vi.json", "src/seed.json"):
            gs.write(os.path.join(root, hidden), f"{{\"a\": \"{hint}\"}}")
        self.assertIn("BASE-52", put(review, line), "only a language file of the project counts")
        for file in ("web/src/locales/vi.json", "lib/l10n/app_vi.arb", "res/values-vi/strings.xml",
                     "app/src/main/res/values/strings.xml", "messages.vi.yaml"):
            with self.subTest(file=file):
                path = os.path.join(root, file)
                gs.write(path, f"x: \"{hint}.\"\n")
                self.assertEqual(put(review, line), "")
                self.assertEqual(put(review, line.replace("\"", "`")), "", "in backticks")
                for own in (
                    f"- the user said: \"{hint}\"\n",
                    f"- REQ-3 (user): \"{hint}\"\n",
                    f"- {hint}\n",
                    "- Scenario: \"Mật khẩu mới phải dài hơn mật khẩu cũ một chút thôi nhé\" is unclear\n",
                ):
                    self.assertIn("BASE-52", put(review, own), own)
                os.remove(path)

        parent = os.path.dirname(root)
        tree = os.path.join(parent, "tree")
        gs.write(os.path.join(root, ".git/worktrees/tree/commondir"), "../..\n")
        gs.write(os.path.join(tree, ".git"), f"gitdir: {root}/.git/worktrees/tree\n")
        gs.write(os.path.join(tree, "src/locales/vi.json"), f"{{\"a\": \"{hint}\"}}")

        def from_(cwd):
            file = os.path.join(root, ".ai-dev-team", review)
            return gs.hook_reason(gs.with_(dev, {
                "cwd": cwd, "tool_name": "Write", "tool_input": {"file_path": file, "content": line}}))

        self.assertIn("BASE-52", from_(root), "a text only another worktree holds")
        self.assertEqual(from_(os.path.join(tree, "src")), "", "the caller's worktree holds the text")
        other = os.path.join(parent, "other")
        gs.write(os.path.join(other, ".git/HEAD"), "")
        gs.write(os.path.join(other, "locales/vi.json"), f"{{\"a\": \"{hint}\"}}")
        self.assertIn("BASE-52", from_(other), "another repository's text")

        units = hint.encode("utf-16-be")
        codes = [int.from_bytes(units[i:i + 2], "big") for i in range(0, len(units), 2)]
        escaped = "".join(chr(u) if u < 128 else f"\\u{u:04X}" for u in codes)
        vi = os.path.join(root, "web/src/locales/vi.json")
        gs.write(vi, f"{{\"a\": \"\\ud83d\\udd11 {escaped}\", \"b\": \"\\ud83d \\u12\"}}")
        self.assertEqual(put(review, line), "", "a JSON file with \\u escapes")
        self.assertEqual(put(review, line.replace(hint, f"🔑 {hint}")), "", "a pair of escapes")
        os.remove(vi)
        self.assertIn("language files", put(review, line), "the deny text names the way that passes")

        screen = "Trạng thái: đang đồng bộ dữ liệu với máy chủ\n  Còn lại 3 mục chưa tải lên"

        def fenced(text):
            return f"## T1\nThe terminal after the run:\n```output\n{text}\n```\nPass.\n"

        for path in (qc, review, "workspace/04_dev_T1.md"):
            self.assertEqual(put(path, fenced(screen)), "", path)
        for shown in (
            "Mật khẩu chưa đáp ứng đủ yêu cầu",
            "Yêu cầu: tối thiểu tám ký tự và một chữ số",
            "Người dùng: Nguyễn Văn Bình đã đăng nhập",
            "Trạng thái đơn: đã gửi cho người dùng",
            "[12:00] user: Nguyễn Văn Bình đã đăng nhập thành công",
            "user: đang đồng bộ dữ liệu với máy chủ",
            "[INFO] (user): Nguyễn Văn Bình đã đăng nhập thành công",
            "User request: đang đồng bộ dữ liệu với máy chủ",
            "Thao tác đã huỷ vì người dùng yêu cầu",
        ):
            with self.subTest(shown=shown):
                self.assertEqual(put(qc, fenced(shown)), "")

        def under(above):
            return put(qc, fenced(screen).replace("The terminal after the run:", above))

        for above in ("Screen shown to the user:", "Error the API returned to the user:", "- REQ-3 check:",
                      "As the user:", "Answer to the user request:"):
            with self.subTest(above=above):
                self.assertEqual(under(above), "")
        for above in (
            "The user wrote:",
            "**The user said**:",
            "The user's own words:",
            "Typed by the user (15:40):",
            "- REQ-3 (user):",
            "Request (user, 15:40):",
            "User request:",
            "- **User message:**",
            "User prompt:",
            "User (verbatim):",
            "Request from the user:",
            "Relayed from the user:",
            "The user said this:",
            "The user told us:",
            "USER-2:",
        ):
            with self.subTest(above=above):
                self.assertIn("the note gives these words to the user", under(above))
        refused = put(qc, fenced(typed))
        self.assertIn("the user typed these words in this session", refused)
        self.assertIn("unless the user typed it", refused, "the deny text says what passes")
        refused = put(qc, f"Screen:\n{screen}\n")
        self.assertIn("BASE-52", refused)
        self.assertIn("```output", refused)
        for path in ("workspace/02_tasks.md", "workspace/decisions.md", "workspace/01_spec.md", "memory/qc-notes.md"):
            self.assertIn("BASE-52", put(path, fenced(screen)), path)
        for label, body in (
            ("no output tag", fenced(screen).replace("```output", "```")),
            ("never closed", f"```output\n{screen}\n"),
            ("after the block", f"{fenced('ok')}{screen}\n"),
            ("the user's message", fenced(typed)),
            ("part of it", fenced("> xem báo cáo doanh thu theo từng")),
            ("typed while agents ran", fenced("nhớ làm thêm phần xuất hoá đơn")),
            ("typed, behind a name", fenced("user: xem báo cáo doanh thu theo từng chi nhánh")),
            ("quoted as the user's", fenced("the user said \"đang đồng bộ dữ liệu\" here")),
            ("quoted in Vietnamese", fenced("Người dùng nói: đang đồng bộ dữ liệu với máy chủ")),
            ("a request entry", fenced("REQ-4: đang đồng bộ dữ liệu với máy chủ")),
        ):
            with self.subTest(label):
                self.assertIn("BASE-52", put(qc, body))
        gs.write(os.path.join(root, ".ai-dev-team", qc), fenced("ok"))

        def edit(new):
            return gs.hook_reason(gs.with_(dev, {"tool_name": "Edit", "tool_input": {
                "file_path": os.path.join(root, ".ai-dev-team", qc), "old_string": "ok", "new_string": new}}))

        self.assertEqual(edit(screen), "", "an edit inside the block")
        self.assertIn("BASE-52", edit(typed))

        def append(file, text):
            return gs.hook_reason(gs.bash(dev, f"cat >> \"$TEAM_WS/{file}\" <<'EOF'\n{fenced(text)}EOF"))

        self.assertEqual(append("05_qc_report.md", screen), "")
        self.assertIn("BASE-52", append("05_qc_report.md", typed))
        self.assertIn("BASE-52", append("02_tasks.md", screen))
        os.remove(tr)
        self.assertIn("transcript cannot be read", put(qc, fenced(screen)), "no transcript to compare with")


class RemovePathTest(gs.GuardCase):
    def test_an_rm_path_is_guarded(self):
        _root, _tr, lead = gs.open_run("test-rm")
        dev = gs.with_(lead, {"agent_id": "a1", "agent_type": "ai-dev-team:developer"})
        plain = gs.with_(lead, {"session_id": "test-rm-plain"})
        for command in (
            "rm $S/$N/file",
            "L=$TEAM_WS/qa-artifacts/x; rm $L/*.php",
            "rm -rf \"$DIR\"/x",
            "rm -rf \"$DIR/\"",
            "rm -rf ${DIR}/*",
            "rm -rf \"${DIR:-/tmp/x}/y\"",
            "rm -rf \"${DIR?}/y\"",
            "rm -rf \"$1/build\"",
            "rm -rf /$A/$B",
            "rm -rf \"/$A\"",
            "D=$(mktemp -d); rm -f $D/*.x",
            "D=/tmp/$N; rm -rf \"$D/y\"",
            "D=/; rm -rf \"$D/y\"",
            "D=/.; rm -rf \"$D/y\"",
            "D=/tmp/..; rm -rf \"$D/y\"",
            "sudo -u; rm -rf $D/y",
            "nice -n; rm -rf $D/y",
            "env -u | rm -rf $D/y",
            "exec -a; rm -rf $D/y",
            "timeout -s; rm -rf $D/y",
            "false && D=/tmp/x; rm -rf \"$D/y\"",
            "[ -d a ] || D=/tmp/x; rm -rf \"$D/y\"",
            "a || D=/tmp/x && rm -rf \"$D/y\"",
            "a && D=/tmp/x || rm -rf \"$D/y\"",
            "if [ -d a ]; then D=/tmp/x; fi; rm -rf \"$D/y\"",
            "if [ -d a ]; then ls; D=/tmp/x; fi; rm -rf \"$D/y\"",
            "(D=/tmp/x); rm -rf \"$D/y\"",
            "(ls; D=/tmp/x; ls); rm -rf \"$D/y\"",
            "f() { D=/tmp/x; }; rm -rf \"$D/y\"",
            "f() { ls; D=/tmp/x; }; rm -rf \"$D/y\"",
            "D=/tmp/x | cat; rm -rf \"$D/y\"",
            "ls | D=/tmp/x; rm -rf \"$D/y\"",
            "env D=/tmp/x; rm -rf \"$D/y\"",
            "D=/tmp/x; read \"D\" < f; rm -rf \"$D/y\"",
            "D=/tmp/x; printf -vD ''; rm -rf \"$D/y\"",
            "D=/tmp/x; declare \"D=\"; rm -rf \"$D/y\"",
            "D=/tmp/x; eval 'D='; rm -rf \"$D/y\"",
            "D=/tmp/x; source env; rm -rf \"$D/y\"",
            "D=/tmp/x; . ./env; rm -rf \"$D/y\"",
            "D='/tmp/x'; D=$1; rm -rf \"$D/y\"",
            "D=/tmp/x; for f in a b; do rm -rf \"$D/$f\"; D=$f; done",
            "D=/tmp/x; read -r D < f; rm -rf \"$D/y\"",
            "D=/tmp/x rm -rf \"$D/y\"",
            "rm -rf \"$D/y\"; D=/tmp/x",
            "D=/tmp/x; bash -c 'rm -rf $D/y'",
            "rm -rf $(echo /tmp/a)",
            "rm --recursive \"$(echo /tmp/a)\"",
            "rm -f -r `echo /tmp/a`",
            "bash <<'EOF'\nrm -rf $D/y\nEOF",
            "ls && sh -s <<EOF\nrm -rf $D/y\nEOF",
            "rm -f /tmp/a \"$D/y\"",
            "# don't keep it\nrm -rf $D/y",
            "ls && sudo rm -f -- $D/y 2>/dev/null",
            "for f in a b; do rm -f \"$D/$f\"; done",
            "echo \"$(rm -rf $D/y)\"",
            "bash -c 'rm -rf $D/y'",
            "bash -lc \"rm -rf \\$D/y\"",
            "trap 'rm -rf \"$T/x\"' EXIT",
            "T=/tmp/x; trap \"rm -rf \\$T/x\" EXIT INT; ls",
            "trap -- 'ls; rm -rf $T/x' EXIT",
            "cat <<'EOF' > /tmp/a && rm -rf $D/y\nx\nEOF",
            "rm -rf ~/$X",
            "rm -rf ~/\"$X\"/y",
            "rm -rf $(cat f)/x",
            "rm -rf \"$(cat f)/x\"",
            "rm -rf `cat f`/x",
            "ls | xargs -n 1 rm -rf $D/y",
            "ls | xargs -I{} rm -f \"$D/{}\"",
            "find . -name a -exec rm -rf $D/y \\;",
        ):
            with self.subTest(command=command):
                for who in (lead, dev):
                    reason = gs.hook_reason(gs.bash(who, command))
                    self.assertIn("BASE-13", reason)
                    self.assertIn("literal absolute path", reason)
                self.assertEqual(gs.hook_reason(gs.bash(plain, command)), "")
        for command, fix in (
            ("rm $S/$N/file", "${S:?}/${N:?}/file"),
            ("rm -rf \"${D}\"/*", "\"${D:?}\"/*"),
            ("L=$TEAM_WS/qa-artifacts/x; rm $L/*.php", "${L:?}/*.php"),
            ("rm -rf \"$D/my dir\"/*", "\"${D:?}/my dir\"/*"),
            ("rm -rf $D/my\\ dir", "${D:?}/my\\ dir"),
            ("rm -f \"$W/app/[id]/page.tsx\"", "\"${W:?}/app/[id]/page.tsx\""),
            ("rm -f \"$D/a*\"", "\"${D:?}/a*\""),
            ("rm \"$D\"/'$x'", "\"${D:?}\"/'$x'"),
            ("rm -rf $10/x", "${1:?}0/x"),
            ("rm -rf $D/{a,b}", "${D:?}/{a,b}"),
            ("rm -rf ~/$X", "~/${X:?}"),
            ("rm -rf \"$D\"y/z", "\"${D:?}\"y/z"),
            ("rm -rf $D\"\"y/z", "${D:?}\"\"y/z"),
            ("trap 'rm -rf \"$T/x\"' EXIT", "\"${T:?}/x\""),
        ):
            with self.subTest(command=command):
                self.assertIn(f"`{fix}`", gs.hook_reason(gs.bash(dev, command)))
        for command in (
            "rm -rf \"${DIR:-/tmp/x}/y\"",
            "rm -rf ${D%/}/x",
            "rm -rf $HOME/x",
            "rm -rf \"$PWD/x\"",
            "rm -rf $(cat f)/x",
            "rm -rf \"$@/x\"",
            "bash -lc \"rm -rf \\$D/y\"",
        ):
            with self.subTest(command=command):
                reason = gs.hook_reason(gs.bash(dev, command))
                self.assertIn("Write the literal absolute path", reason)
                self.assertNotIn(":?}", reason)
        self.assertIn("`$(…)/x`", gs.hook_reason(gs.bash(dev, "rm -rf $(cat f)/x")))
        for command in (
            "rm -rf \"${S:?}/${N:?}/file\"",
            "rm -rf \"${S:?no scratch folder}/x\"",
            "rm -rf \"${D:?}\"/*",
            "rm -rf /tmp/work/x build/x ./y",
            "rm -rf \"/tmp/work/$N/x\" /tmp/$N",
            "rm -f build/$N/x",
            "rm -f \"$file\"",
            "D=/tmp/x; rm -rf \"$D/y\"",
            "D=/tmp/x; rm -f \"$D/y\" \"$D\"/*.log",
            "mkdir -p /tmp/x && D=/tmp/x && rm -rf \"$D/y\"",
            "mkdir -p /tmp/x 2>/dev/null && D=/tmp/x &&\n ls >/dev/null 2>&1 && rm -rf \"$D/y\"",
            "source env; D=/tmp/x; rm -rf \"$D/y\"",
            "export D=\"/tmp/my dir\"; cd /tmp && rm -rf \"$D/y\"",
            "D=/tmp/x\nfor f in a b; do rm -f \"$D/$f\"; done",
            "D=$(mktemp -d); rm -rf \"${D:?}/x\"",
            "rm -f $(echo /tmp/a)",
            "cat > /tmp/t.sh <<'END-X'\nrm -rf $S/x\nEND-X",
            "for f in /tmp/a /tmp/b; do rm -f $f; done",
            "rm -rf '$S/x'",
            "trap 'rm -rf \"${T:?}/x\"' EXIT",
            "trap 'rm -f \"$T\"' EXIT",
            "trap - EXIT; trap",
            "rm -rf \\$S/x",
            "echo 'rm -rf $S/x'",
            "git log --grep \"rm -rf $S/x\"",
            "grep -rn 'rm $S/x' src",
            "grep -n bash \"rm $S/x\"",
            "ls # rm -rf $S/x",
            "# rm -rf $S/x\nls",
            "cat > /tmp/t.sh <<'EOF'\nrm -rf $S/x\nEOF",
            "cat > /tmp/t.sh <<EOF\nrm -rf $S/x\nEOF",
            "ls $S/x && cp $S/x /tmp/y",
            "rm -f /tmp/a > $S/log",
            "docker run --rm $S/x",
            "rm -rf ~/.cache/$X ~/old",
            "rm -f $(ls /tmp/a/*.log)",
            "rm -rf /tmp/work/$(date +%s)",
            "ls /tmp/a | xargs -n 1 rm -f",
            "ls | xargs grep -l rm $S/x",
            "find $S/x -name a -exec rm -f {} +",
        ):
            with self.subTest(command=command):
                self.assertEqual(gs.hook_reason(gs.bash(dev, command)), "")

    def test_an_rm_path_set_beside_a_background_job(self):
        """BASE-14 answers for these commands first, so the reading of the path is asked for itself."""
        _root, _tr, lead = gs.open_run("test-rm-beside")
        dev = gs.with_(lead, {"agent_id": "a1", "agent_type": "ai-dev-team:developer"})
        fix = ("\"$D/y\"", "`\"${D:?}/y\"`, or the literal absolute path")
        for command, want in (
            ("D=/tmp/x & rm -rf \"$D/y\"", fix),
            ("D=/tmp/x && sleep 1 & rm -rf \"$D/y\"", fix),
            ("ls;\n\nD=/tmp/x.d\n\n(cat a & wait)\nrm -rf \"$D/y\"", None),
        ):
            with self.subTest(command=command):
                self.assertEqual(shell.unguarded_rm(command, 0), want)
                self.assertIn("BASE-14", gs.hook_reason(gs.bash(dev, command)))


class SecondBoardTest(gs.GuardCase):
    def test_a_spawn_waits_until_an_old_second_board_is_closed(self):
        root, tr, lead = gs.batch_run("test-leftover", "| T9 | a | in progress | 0 |\n")
        ws = os.path.join(root, ".ai-dev-team/workspace")

        def spawn(who, kind):
            return gs.hook_reason(gs.with_(who, {"tool_name": "Agent", "tool_input": {
                "subagent_type": kind, "model": "sonnet", "description": "Review T9", "prompt": "x"}}))

        team = "ai-dev-team:reviewer"
        old, log = os.path.join(ws, "02_tasks-polish.md"), os.path.join(ws, "02_tasks-log.md")
        note, own_note = os.path.join(ws, "04_dev_P1.md"), os.path.join(ws, "04_dev_T9.md")
        gs.write(log, "- old notes\n")
        gs.ago(log, 600)
        self.assertEqual(spawn(lead, team), "", "the log is no board")
        rows = BOARD + "| P1 | a | done | 0 |\n| P2 | b | todo | 0 |\n| T9 | c | done | 0 |\n\n## Notes\n"
        gs.write(old, rows)
        gs.write(note, "x")
        gs.write(own_note, "x")
        self.assertEqual(spawn(lead, team), "", "a task of that board just worked on")
        gs.ago(note, 60)
        reason = spawn(lead, team)
        for part in ("COST-22", "02_tasks-polish.md", "--close", "prune-archives"):
            self.assertIn(part, reason)
        for line, lifts in (
            ("- in use: session b, NOW", True),
            ("- NOW in use: session b", True),
            ("- in use: session b", False),
            (f"- in use: session b, {gs.clock(45)}", False),
            ("- NOW session b put it in use", False),
        ):
            with self.subTest(line=line):
                gs.write(old, rows + line.replace("NOW", gs.clock(20)) + "\n")
                self.assertEqual(spawn(lead, team) == "", lifts)
                gs.ago(old, 60)
                self.assertNotEqual(spawn(lead, team), "", "a note of another day")
        gs.write(old, rows)
        self.assertTrue(os.path.exists(old) and os.path.exists(note), "the guard moves nothing")
        self.assertEqual(spawn(lead, "general-purpose"), "")
        plain = gs.with_(lead, {"session_id": "test-leftover-plain"})
        self.assertEqual(gs.hook_reason(gs.bash(plain, "ls")), "")

        other = os.path.join(os.path.dirname(tr), "other-session.jsonl")
        gs.write(other, "{}\n")
        self.assertEqual(spawn(lead, team), "", "another live session of the project")
        gs.ago(other, 60)
        self.assertIn("02_tasks-polish.md", spawn(lead, team))
        its_agent = os.path.join(os.path.dirname(tr), "other-session", "subagents/agent-b1.jsonl")
        gs.write(its_agent, "{}\n")
        self.assertEqual(spawn(lead, team), "", "an agent of another session works")
        gs.ago(its_agent, 60)
        self.assertIn("02_tasks-polish.md", spawn(lead, team))

        sub = os.path.join(os.path.splitext(tr)[0], "subagents")

        def meta(done):
            return gs.jdump({"requestShape": "background", "finished": done, "description": "Fix T9"})

        gs.write(os.path.join(sub, "agent-a1.jsonl"), gs.jdump({"timestamp": gs.iso(guard.rt.now())}) + "\n")
        gs.write(os.path.join(sub, "agent-a1.meta.json"), meta(False))
        self.assertEqual(spawn(lead, team), "", "an agent of this session runs")
        gs.write(os.path.join(sub, "agent-a1.meta.json"), meta(True))
        self.assertIn("02_tasks-polish.md", spawn(lead, team))

        state = os.path.join(root, ".ai-dev-team")
        os.rename(ws, os.path.join(state, "workspace_20250101-1000"))
        gs.write(os.path.join(ws, "02_tasks.md"), BOARD + "| T9 | a | in progress | 0 |\n| P2 | b | todo | 0 |\n")
        self.assertIn("prune-archives", spawn(lead, team), "the archive goes next")
        prune = "$TEAM_BIN/rule-checks.sh prune-archives $TEAM_STATE"
        gs.write(tr, gs.skill_load() + gs.bash_line(prune, guard.rt.now()))
        self.assertEqual(spawn(lead, team), "", "closed and pruned")

    def test_a_workspace_has_one_board(self):
        root, _tr, lead = gs.batch_run("test-board", "| T1 | a | todo | 0 |\n")
        ws = os.path.join(root, ".ai-dev-team/workspace")
        dev = gs.with_(lead, {"agent_id": "a1", "agent_type": "ai-dev-team:developer"})
        plain = gs.with_(lead, {"session_id": "test-board-plain"})

        def put(who, path):
            return gs.hook_reason(gs.with_(who, gs.write_call(path)))

        second = f"{ws}/02_tasks-polish.md"
        reason = put(lead, second)
        for part in ("COST-22", second, f"{ws}/02_tasks.md"):
            self.assertIn(part, reason)
        self.assertIn("COST-22", put(dev, second))
        self.assertIn("COST-22", put(lead, ".ai-dev-team/workspace/02_tasks-polish.md"))
        self.assertEqual(put(plain, second), "")
        for path in ("02_tasks_b.md", "02_tasks2.md", "02_tasks.old.md"):
            self.assertIn("COST-22", put(lead, f"{ws}/{path}"), path)
        for path in ("02_tasks-log.md", "02_tasks.md", "04_dev_T1.md", "qa-artifacts/02_tasks-x.md"):
            self.assertEqual(put(lead, f"{ws}/{path}"), "", path)
        for command, denied in (
            ("cat > \"$TEAM_WS/02_tasks-b.md\" <<'EOF'\n| ID |\nEOF", True),
            ("cp \"$TEAM_STATE/workspace/02_tasks.md\" \"$TEAM_STATE/workspace/02_tasks-b.md\"", True),
            ("TEAM_STATE=\"$r/.ai-dev-team\"; TEAM_WS=\"$TEAM_STATE/workspace\"; echo x | tee ${TEAM_WS}/02_tasks-b.md",
             True),
            ("(cd .ai-dev-team/workspace && echo x > 02_tasks-b.md)", True),
            ("touch \"$TEAM_WS/02_tasks_b.md\"", True),
            ("cd .ai-dev-team/workspace && touch -c a.md 02_tasks-b.md", True),
            ("touch \"$TEAM_WS/02_tasks.md\" \"$TEAM_WS/02_tasks-log.md\"", False),
            ("echo '- old' >> \"$TEAM_WS/02_tasks-log.md\"", False),
            ("cat \"$TEAM_WS/02_tasks-b.md\" > /tmp/b.md", False),
            ("echo 'see 02_tasks-b.md' >> \"$TEAM_WS/02_tasks.md\"", False),
            ("mv \"$TEAM_WS/02_tasks-b.md\" /tmp/02_tasks-b.md", False),
        ):
            with self.subTest(command=command):
                self.assertEqual("COST-22" in gs.hook_reason(gs.bash(lead, command)), denied)
                self.assertEqual(gs.hook_reason(gs.bash(plain, command)), "")
        gs.write(second, "| ID |\n")
        self.assertEqual(put(lead, second), "", "an existing one stays editable")
        self.assertEqual(gs.hook_reason(gs.bash(lead, "echo x >> \"$TEAM_WS/02_tasks-polish.md\"")), "")


if __name__ == "__main__":
    unittest.main()
