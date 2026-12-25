"""Guard cases: comments and team notes added by an edit, e2e specs."""
import os
import unittest

import guard_support as gs

# the fixtures hold comment markers that the live guard would read as comments of this file
PY, SL = "#", "//"
BOARD_HEAD = PY + " board"


class CommentsAndSpecsTest(gs.GuardCase):
    def test_history_comments_and_e2e_specs(self):
        tmp = gs.scratch()
        root = os.path.join(tmp, "repo")
        gs.write(f"{root}/.ai-dev-team/workspace/02_tasks.md", f"{BOARD_HEAD}\n")
        os.makedirs(f"{root}/.git", exist_ok=True)
        gs.write(f"{root}/a.py", f"x = 1\n{PY} previously kept\n")
        tx = os.path.join(tmp, "lead.jsonl")
        gs.write(tx, gs.skill_load())
        gs.team_on("test-c")
        dev = {"cwd": root, "transcript_path": tx, "session_id": "test-c", "agent_id": "a1",
               "agent_type": "ai-dev-team:developer"}
        plain = {"cwd": root, "transcript_path": os.path.join(tmp, "none.jsonl"), "session_id": "test-cp",
                 "agent_id": "p1", "agent_type": "general-purpose"}

        def ed(who, path, old, new):
            return gs.with_(who, {"tool_name": "Edit", "tool_input": {
                "file_path": f"{root}/{path}", "old_string": old, "new_string": new}})

        def wr(who, path, body):
            return gs.with_(who, {"tool_name": "Write", "tool_input": {
                "file_path": f"{root}/{path}", "content": body}})

        for event, denied, label in (
            (ed(dev, "a.py", "x = 1", f"x = 1  {PY} previously 0"), True, "previously"),
            (ed(dev, "a.py", "x = 1", f"{SL} fixed a bug in T12\nx = 1"), True, "fixed a bug, task id"),
            (ed(dev, "a.py", "x = 1", f"x = 1  {PY} now uses the pool"), True, "now uses"),
            (ed(dev, "a.py", "x = 1", f"x = 1  {PY} cache key is per user; order matters"), False,
             "plain trap comment"),
            (ed(dev, "a.py", "x = 1", "x = 2"), False, "kept history comment untouched"),
            (ed(dev, "a.py", "x = 1", f"x = previously_set  {PY} count"), False, "history word outside the comment"),
            (ed(dev, "notes.md", "a", f"{PY} previously"), False, "markdown file"),
            (wr(dev, "b.ts", f"{SL} no longer cached\n"), True, "Write new file"),
            (ed(plain, "a.py", "x = 1", f"x = 1  {PY} previously 0"), False, "not a team session"),
        ):
            with self.subTest(label):
                gs.expect_hook(event, denied, f"BASE-6 {label}")
        self.assertIn("BASE-6", gs.hook_reason(ed(dev, "a.py", "x = 1", f"x = 1  {PY} previously 0")))
        board = ".ai-dev-team/workspace/02_tasks.md"

        def on_board(tail):
            return ed(dev, board, BOARD_HEAD, f"{BOARD_HEAD}\n{tail}")

        quoted = "- REQ-2 (user): \"Giới hạn phải từ media APIs dùng chung cho tất cả các tools gọi tới\""
        guessed = "- REQ-3 (user): shared limits → reading: one window per person"
        plain_req = "- REQ-4 (user): show the frame while \"Đang tạo ảnh xem trước\" is gone"
        self.assertIn("the user's message quoted", gs.hook_reason(on_board(quoted)))
        self.assertIn("a guessed reading", gs.hook_reason(on_board(guessed)))
        gs.expect_hook(on_board(plain_req), False, "BASE-52 English line, short UI literal")
        pasted = "- REQ-5 (user): Giới hạn phải từ media APIs dùng chung cho tất cả các tools"
        self.assertIn("not in English", gs.hook_reason(on_board(pasted)))
        for body, why in (
            (f"{PY}## REQ-7 (15:40)\nGoal: Giới hạn phải từ media APIs dùng chung cho tất cả các tools",
             "not in English"),
            ("1. REQ-8 (user): `Giới hạn phải từ media APIs dùng chung cho tất cả các tools gọi tới`", "quoted"),
            ("- REQ-8: `Giới hạn phải từ media APIs dùng chung cho tất cả các tools gọi tới.`", "not in English"),
            ("- REQ-9 the user's message: \"Làm cho hết rồi push\"", "quoted"),
        ):
            with self.subTest(body=body):
                self.assertIn(why, gs.hook_reason(on_board(body)))
        self.assertIn("BASE-52", gs.hook_reason(on_board("`15:36 · đang chạy REQ-2 và REQ-3 · chờ duyệt`")))
        self.assertIn("not in English", gs.hook_reason(on_board("\nGhi chú: đang chạy các bước còn lại")))

        def note(line):
            return gs.bash(dev, f"cat >> {root}/{board} <<'EOF'\n{line}\nEOF")

        for line in (
            "- $(date +%H:%M) user: \"Làm cho hết rồi push chờ CI\" → plan unchanged",
            "source: user 10:02 (multi-tab request dropped by the user: \"Bỏ chế độ nhiều tab\")",
            "REQ-3 (user, verbatim): \"Giới hạn được ghi trong cài đặt admin\"",
        ):
            with self.subTest(line=line):
                self.assertIn("BASE-52", gs.hook_reason(note(line)))
        for line in (
            "- the \"Đang tạo ảnh xem trước\" placeholder stays for ever on short videos",
            "- AC-21: letters with two marks (ấ ầ ẩ ẫ ậ) compose in one keystroke",
            "- the command \"treo máy\" turns hang-up on",
            "- AC-4: a request without a name returns error \"Tên không được để trống\"",
            "- T5 asked qc to check toast \"Đã lưu thay đổi\"",
            "- the `Đang tạo ảnh xem trước` placeholder stays for ever",
            "- AC-3: `getByText('Thêm vào giỏ hàng')` finds the button",
        ):
            with self.subTest(literal=line):
                gs.expect_hook(note(line), False, f"BASE-52 literal: {line}")
        prefix = f"export TEAM_STATE={root}/.ai-dev-team TEAM_WS={root}/.ai-dev-team/workspace; "
        for command in (
            f"{prefix}grep -rn 'Không tìm thấy món ăn nào' src >/dev/null && echo ok",
            f"{prefix}cat > $TEAM_WS/qa-artifacts/T3/probe.mjs <<EOF\n"
            "await page.getByText('Thêm vào giỏ hàng ngay').click()\nEOF",
            f"{prefix}sed -i 's/Đặt bàn ngay bây giờ/Đặt bàn/' src/i18n/vi.json",
            f"{prefix}sed -i 's/Đặt bàn ngay bây giờ/Đặt bàn/' src/i18n/vi.json && echo \"T3 done\" >> "
            "\"$TEAM_WS/notes/T3.md\"",
            f"{prefix}sed -i 's/Làm cho hết rồi push/Finish everything, then push/' \"$TEAM_WS/board.md\"",
            f"{prefix}psql -c \"INSERT INTO dish VALUES ('Phở bò tái chín đặc biệt nhất của quán hôm nay')\" > "
            "$TEAM_WS/qa-artifacts/T3/seed.log",
        ):
            with self.subTest(command=command):
                gs.expect_hook(gs.bash(dev, command), False, f"BASE-52 not a note: {command}")
        echoed = gs.bash(dev, f"{prefix}echo \"- 16:18 user: 'Làm cho hết rồi push chờ CI'\" >> $TEAM_WS/02_tasks.md")
        self.assertIn("BASE-52", gs.hook_reason(echoed))
        for command in (
            f"{prefix}echo \"- user: \\\"Làm cho hết rồi push\\\"\" >> \"$TEAM_WS/board.md\"",
            f"{prefix}echo a >> $TEAM_WS/board.md; echo '- Làm cho hết rồi push chờ CI' >> $TEAM_WS/board.md",
            f"{prefix}sed -i 's/x/Làm cho hết rồi push chờ CI/' \"$TEAM_WS/board.md\"",
            f"{prefix}sed -E -i 's/x/Làm cho hết rồi push chờ CI/' \"$TEAM_WS/board.md\"",
            f"{prefix}echo \"- user: \\\"Làm cho hết rồi push\\\" -> plan\" >> \"$TEAM_WS/board.md\"",
        ):
            with self.subTest(command=command):
                self.assertIn("BASE-52", gs.hook_reason(gs.bash(dev, command)))
        gs.expect_hook(
            on_board("- REQ-10 user profile title \"Thông tin tài khoản của bạn và các thiết lập riêng\""),
            False, "BASE-52 user as a feature word")
        heading = f"{PY}## REQ-11 (15:40)"
        gs.write(f"{root}/{board}", f"{BOARD_HEAD}\n{heading}\n")
        later = ed(dev, board, heading, f"{heading}\nGoal: Giới hạn phải dùng chung cho tất cả các tools")
        self.assertIn("not in English", gs.hook_reason(later))
        gs.write(f"{root}/{board}", f"{BOARD_HEAD}\n")
        for body, label in (
            ("- REQ-6.1 error message \"Số điện thoại không hợp lệ, vui lòng nhập lại ngay\"", "named literal"),
            ("- REQ-6.2 import must not assume UTF-8", "assume as a constraint"),
            ("- REQ-6.3 title `Dự đoán doanh thu theo tháng của cửa hàng này`", "backtick literal"),
        ):
            with self.subTest(label):
                gs.expect_hook(on_board(body), False, f"BASE-52 {label}")
        echo = gs.bash(dev, "echo '- USER-7 (user): \"Phải bắt buộc hỏi cho thực sự hiểu rõ ý user không tự đoán\"' "
                            f">> {root}/.ai-dev-team/user-rules.md")
        self.assertIn("BASE-52", gs.hook_reason(echo))
        spawn = gs.with_(dev, {"tool_name": "Agent", "tool_input": {"description": "fork", "prompt": "x"}})
        self.assertIn("BASE-18", gs.hook_reason(spawn))
        abc = f"{PY} a\n{PY} b\n{PY} c"
        abcd = f"{abc}\n{PY} d"
        indented = "    " + abcd.replace("\n", "\n    ")
        gs.write(f"{root}/c.py", f"x = 1\n{abc}\ny = 2\n")
        gs.write(f"{root}/d.py", f"def f():\n    pass\n{abcd}\nz = 1\n")
        named = f"x = 1\n\n{PY} make_key <user>: the key.\ndef make_key(user):\n    pass"
        directives = "\n".join(f"{PY} {text}" for text in ("noqa: E501", "type: ignore", "pylint: disable=x",
                                                           "fmt: off"))
        for event, denied, label in (
            (ed(dev, "a.py", "x = 1", named), True, "opens with the defined name"),
            (ed(dev, "a.py", "x = 1", f"x = 1\n{abcd}\ny = 2"), True, "block over 3 lines"),
            (ed(dev, "c.py", f"{PY} c\n", f"{PY} c\n{PY} d\n"), True, "block grown past 3 lines over two edits"),
            (ed(dev, "a.py", "x = 1", f"x = 1\n{PY} key is per user, or users share an entry\nkey = make(user)"),
             False, "trap comment whose first word is a plain name"),
            (wr(dev, "m.go", f"package m\n\n{SL} FooBar returns x.\nfunc FooBar() {{}}\n"), False, "Go doc comment"),
            (ed(dev, "a.py", "x = 1", f"x = 1\n{directives}\ny = 2"), False, "directive comments"),
            (wr(dev, "s.sh", f"{PY}!/bin/bash\n{PY} usage: s\n{abc}\nset -u\n"), False, "leading header of a file"),
            (ed(dev, "d.py", abcd, indented), False, "re-indented existing block"),
            (wr(dev, "c.yaml", f"a: 1\n{abcd}\nb: 2\n"), False, "not a source file"),
            (ed(plain, "a.py", "x = 1", named), False, "restating, not a team session"),
        ):
            with self.subTest(restating=label):
                gs.expect_hook(event, denied, f"BASE-6 restating: {label}")
        self.assertIn("breaks the comment rule", gs.hook_reason(ed(dev, "a.py", "x = 1", named)))
        gs.write(f"{root}/e2e/a.spec.ts", "test('a', async () => {\n  await page.waitForTimeout(100);\n});\n")
        for event, denied, label in (
            (ed(dev, "e2e/a.spec.ts", "});", "  await page.waitForTimeout(500);\n});"), True, "fixed wait"),
            (wr(dev, "tests/order.spec.ts", "test.only('x', () => {});\n"), True, "focused test"),
            (wr(dev, "e2e/b.spec.ts", "await save.click({ force: true });\n"), True, "forced click"),
            (wr(dev, "integration_test/app_test.dart", "testWidgets('x', (t) async {}, solo: true);\n"), True,
             "solo test"),
            (wr(dev, ".ai-dev-team/workspace/qa-artifacts/T3/orders.spec.ts", "test.only('x', () => {});\n"), True,
             "draft spec"),
            (wr(dev, ".ai-dev-team/workspace/notes.spec.ts", "test.only('x', () => {});\n"), False,
             "team file outside qa-artifacts"),
            (ed(dev, "e2e/a.spec.ts", "});", "  await expect(page.getByText('Saved')).toBeVisible();\n});"), False,
             "condition wait"),
            (ed(dev, "e2e/a.spec.ts", "test('a'", "test('b'"), False, "existing fixed wait kept"),
            (wr(dev, "e2e/c.spec.ts", f"{SL} never use waitForTimeout\n"), False, "comment line"),
            (wr(dev, "src/clean.ts", "fs.rmSync(dir, { force: true }); const outfit = fit(x);\n"), False,
             "not a spec file"),
            (wr(plain, "e2e/d.spec.ts", "test.only('x', () => {});\n"), False, "not a team session"),
        ):
            with self.subTest(e2e=label):
                gs.expect_hook(event, denied, f"E2E-7 {label}")
        self.assertIn("E2E-7", gs.hook_reason(wr(dev, "e2e/b.spec.ts", "await save.click({ force: true });\n")))


if __name__ == "__main__":
    unittest.main()
