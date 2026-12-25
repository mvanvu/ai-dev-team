"""Guard cases: browser scripts of the team Chrome, odd input, path styles."""
import copy
import json
import os
import time
import unittest

import guard_support as gs
from guard_support import guard


class TeamChromeScriptTest(gs.GuardCase):
    def test_a_script_opens_tabs_of_the_team_chrome_only_through_open_tab(self):
        tmp = gs.scratch()
        root = os.path.join(tmp, "repo")
        gs.write(f"{root}/.ai-dev-team/workspace/02_tasks.md", "# board\n")
        os.makedirs(f"{root}/.git", exist_ok=True)
        lead_tx, plain_tx = os.path.join(tmp, "lead.jsonl"), os.path.join(tmp, "plain.jsonl")
        gs.write(lead_tx, gs.skill_load())
        gs.write(plain_tx, "{}\n")

        def who(sid, tx, agent):
            w = {"session_id": sid, "cwd": root, "transcript_path": tx, "hook_event_name": "PreToolUse"}
            if agent:
                w["agent_id"] = "a1"
                w["agent_type"] = "ai-dev-team:qc"
            return w

        gs.team_on("lead")
        qc, plain = who("lead", lead_tx, True), who("plain", plain_tx, False)

        def call(by, tool, tool_input):
            return gs.with_(by, {"tool_name": tool, "tool_input": tool_input})

        ws = f"{root}/.ai-dev-team/workspace/qa-artifacts/T1"

        os.makedirs(ws, exist_ok=True)
        file = f"{ws}/check.mjs"

        def wr(text):
            return call(qc, "Write", {"file_path": file, "content": text})

        on_cdp = "const browser = await chromium.connectOverCDP(endpoint)\n"
        launched = "const browser = await chromium.launch({ headless: true })\n"

        def cdp(rest):
            return f"import {{ chromium }} from 'playwright'\n{on_cdp}{rest}"

        own = "const own = await browser.newContext({ ...devices['Pixel 7'] })\nconst p = await own.newPage()\n"
        raw = "const page = await browser.contexts()[0].newPage()\n"

        for text, label in (
            (cdp(raw), "direct"),
            (cdp("const ctx = browser.contexts()[0]\nconst url = 'x'\nconst page = await ctx.newPage()\n"), "alias"),
            (cdp("const ctx = browser.contexts()[0]; const page = await ctx.newPage(); await page.goto(u)"),
             "alias on one line"),
            ("const client = await chromium.connectOverCDP(CDP);\n"
             "const page = await client.contexts()[0].newPage();\n", "other name"),
            ("const page = await (await chromium.connectOverCDP(e)).contexts()[0].newPage()", "no browser name"),
            (cdp("const [ctx] = browser.contexts()\nawait ctx.newPage()"), "destructured"),
            (cdp("const p = await browser.contexts().at(0).newPage()"), "at(0)"),
            (cdp("const a = browser.contexts()[0]\nconst b = a\nawait b.newPage()"), "alias of an alias"),
            (cdp("const ctx = browser.contexts()[0] ?? await browser.newContext()\nawait ctx.newPage()"), "fallback"),
            (cdp("const p = await (browser.contexts()[0] || await browser.newContext()).newPage()"),
             "fallback, direct"),
            (cdp("const ctx = browser\n  .contexts()[0]\nconst p = await ctx\n  .newPage()"), "over two lines"),
            ("let browser, ctx\ntry {\n  browser = await chromium.connectOverCDP(e)\n  ctx = browser.contexts()[0]\n"
             "  const p = await ctx.newPage()\n} finally { await browser?.close() }", "assigned later"),
            ("let ctx\nconst tab = async () => { return ctx.newPage() }\n"
             "const b = await chromium.connectOverCDP(e)\nctx = b.contexts()[0]\n", "used above its value"),
            (cdp("const run = async () => {\n  const ctx = browser.contexts()[0]\n  return await ctx.newPage()\n}\n"),
             "in a function"),
            ("import { connect } from './lib.mjs'\nconst browser = await connect()\n"
             "const p = await browser.contexts()[0].newPage()", "connected by a helper"),
            ("const browser = cdp ? await chromium.connectOverCDP(cdp) : await chromium.launch()\n"
             "const p = await browser.contexts()[0].newPage()", "either browser"),
            (cdp(f"{own}{raw}"), "beside an own context"),
            (cdp("{ const ctx = await browser.newContext(); await ctx.newPage() }\n"
                 "const ctx = browser.contexts()[0]\nawait ctx.newPage()"), "own context of the same name in a block"),
            (cdp(f"import {{ openTab }} from './team-tab.mjs'\nconst t = await openTab(browser)\n{raw}"),
             "beside openTab"),
            (cdp("const ctx = own ? await browser.newContext({ x: f(1) }) : browser.contexts()[0]\n"
                 "await ctx.newPage()"), "either context"),
            (cdp("let ctx = browser.contexts()[0]; if (!ctx) ctx = await browser.newContext(); await ctx.newPage()"),
             "own when missing"),
            (cdp("let ctx = browser.contexts()[0]\nif (!ctx) {\n  ctx = await browser.newContext()\n}\n"
                 "await ctx.newPage()"), "own when missing, in a block"),
            (cdp("let ctx = browser.contexts()[0]\nctx ??= await browser.newContext()\nawait ctx.newPage()"),
             "own when nullish"),
            (cdp("{ const ctx = browser.contexts()[0]; await ctx.cookies() }\n"
                 "{ const ctx = await browser.newContext(); await ctx.newPage() }"), "same name in two blocks"),
            (cdp("const ctx = browser.contexts()[0]\nawait ctx.cookies()\n"
                 "async function flow(ctx) { return ctx.newPage() }\nawait flow(await browser.newContext())"),
             "a parameter of the same name"),
            (cdp("const ctx = browser.contexts()[0]\nconst flow = (ctx) => ctx.newPage()\n"
                 "const two = async ctx => { await ctx.newPage() }"), "an arrow parameter"),
            (cdp("let ctx = browser.contexts()[0]\nawait ctx.cookies()\nctx = await browser.newContext()\n"
                 "await ctx.newPage()"), "assigned an own context"),
            (f"const team = await chromium.connectOverCDP(e)\n{launched}{raw}", "both, the launched one used"),
            (cdp("const re = /['\"]/; const ctx = browser.contexts()[0]\nconst p = await ctx.newPage()"),
             "after a pattern with a quote"),
        ):
            with self.subTest(label):
                reason = gs.hook_reason(wr(text))
                for part in ("COST-5", "openTab", "newPage", "under a name"):
                    self.assertIn(part, reason)
                name = ".ai-dev-team/workspace/" + label.replace(" ", "-").replace(",", "-") + ".mjs"
                gs.expect_hook(gs.bash(qc, f"mkdir -p x && cat > {name} <<'EOF'\n{text}\nEOF\nnode {name}"), True, label)
        for text, label in (
            (cdp("import { openTab, openCopy } from 'x/team-tab.mjs'\n"
                 "const tab = await openTab(browser, { width: 390 })\nconst c = await openCopy(browser, [u])"),
             "openTab"),
            (cdp(own), "own context"),
            (cdp("const p = await (await browser.newContext()).newPage()"), "own context, direct"),
            (cdp("const p = await browser.newPage()"), "a page with a context of its own"),
            (cdp("const ctx = browser.contexts()[0]\nconst c = await ctx.cookies()\n"
                 "for (const p of ctx.pages()) console.log(p.url())"), "profile read only"),
            (cdp("const main = browser.contexts()[0]\n"
                 "const ctx = await browser.newContext({ storageState: await main.storageState() })\n"
                 "await ctx.newPage()"), "own context from the profile's state"),
            (cdp("const ctx = await browser.newContext({ storageState: await browser.contexts()[0].storageState() })\n"
                 "await ctx.newPage()"), "the same in one line"),
            (cdp("const own = await browser.newContext({ storageState: await st(browser.contexts()[0]) }); "
                 "own.newPage()"), "own context from a helper given the profile's"),
            (f"{launched}await db.connect()\nawait browser.newContext()\nawait browser.contexts()[0].newPage()",
             "engine P beside another connect()"),
            (cdp("// never browser.contexts()[0].newPage()\nconsole.log('browser.contexts()[0].newPage()')"),
             "comment and string"),
            (cdp("const page = browser.contexts()[0].pages()[0]\nawait page.bringToFront()"), "bringToFront"),
            (cdp("const second = browser.contexts()[1]\nawait second.newPage()"), "another context"),
            (f"{launched}const ctx = await browser.newContext()\nawait ctx.newPage()", "engine P"),
            (f"{launched}await browser.newContext()\nconst p = await browser.contexts()[0].newPage()",
             "engine P, its first context"),
            ("const browser = await chromium.launch({ headless: false })\nawait browser.newPage()", "headless: false"),
            ("const browser = await chromium.connectOverCDP('ws://127.0.0.1:9333')\n"
             "const p = await browser.contexts()[0].newPage()", "engine L"),
            ("const lightpanda = await chromium.connectOverCDP(url)\n"
             "const p = await lightpanda.contexts()[0].newPage()", "engine L by name"),
            ("import { test } from '@playwright/test'\n"
             "test('x', async ({ context }) => { const p = await context.newPage() })", "a draft e2e spec"),
            ("import { test } from '@playwright/test'\n"
             "test('x', async ({ browser }) => { await browser.contexts()[0].newPage() })",
             "a draft e2e spec, first context"),
        ):
            with self.subTest(label):
                gs.expect_hook(wr(text), False, label)

        bad = cdp(raw)
        gs.write(file, bad)

        def ed(old, new):
            return call(qc, "Edit", {"file_path": file, "old_string": old, "new_string": new})

        def node(command):
            return gs.bash(qc, command)

        named = "const ctx = browser.contexts()[0]\n"
        split = f"{ws}/split.mjs"
        gs.write(split, cdp(named))

        def ed_split(new):
            return call(qc, "Edit", {"file_path": split, "old_string": named, "new_string": named + new})

        inline = bad.replace("\"", "\\\"")
        single = bad.replace("'", "\"")
        own_single = cdp(own).replace("'", "\"")
        for event, denied, label in (
            (ed("const page", "const tab"), False, "an edit beside the raw tab that stands"),
            (ed(raw, f"{raw}const two = await browser.contexts()[0].newPage()\n"), True, "an edit adding a second one"),
            (ed(raw, "const tab = await openTab(browser)\n"), False, "an edit that repairs it"),
            (ed_split("const p = await ctx.newPage()\n"), True, "an edit whose name is set elsewhere in the file"),
            (ed_split("const p = await openTab(browser)\n"), False, "an edit with openTab"),
            (call(qc, "MultiEdit", {"file_path": split, "edits": [
                {"old_string": named, "new_string": f"{named}await ctx.newPage()\n"}]}), True, "MultiEdit"),
            (call(qc, "Write", {"file_path": f"{root}/e2e/a.spec.ts", "content": bad}), False, "a project e2e spec"),
            (call(qc, "Write", {"file_path": f"{ws}/notes.md", "content": bad}), False, "not a script"),
            (call(qc, "Write", {"file_path": os.path.join(tmp, "x.mjs"), "content": bad}), True,
             "a script outside the project"),
            (call(plain, "Write", {"file_path": file, "content": f"{bad}{raw}"}), False, "not a team session"),
            (node(f"cat > \"$TEAM_WS/qa-artifacts/T2/a.mjs\" <<'EOF'\n{bad}\nEOF"), True,
             "heredoc, a team variable in quotes"),
            (node(f"cat <<'EOF' > ${{TEAM_WS}}/a.mjs\n{bad}\nEOF"), True, "heredoc before its target"),
            (node(f"cd .ai-dev-team/workspace && cat > a.mjs <<EOF\n{bad}\nEOF"), True, "heredoc after a cd"),
            (node(f"D={ws}; mkdir -p $D; cat > $D/a.mjs <<'EOF'\n{bad}\nEOF"), True, "heredoc, a folder variable"),
            (node("cat > .ai-dev-team/workspace/lib.mjs <<'EOF'\nexport const x = 'a'\nEOF\n"
                  f"tee .ai-dev-team/workspace/b.mjs <<'EOF'\n{bad}\nEOF"), True, "the second heredoc"),
            (node(f"cat >> {split} <<'EOF'\nawait ctx.newPage()\nEOF"), True, "appended to the file that sets the name"),
            (node(f"cat > e2e/a.spec.ts <<'EOF'\n{bad}\nEOF"), False, "heredoc into the project"),
            (node(f"cat > /tmp/a.mjs <<'EOF'\n{bad}\nEOF"), True, "heredoc outside the project"),
            (node(f"cat > \"$SCRATCH_X/a.mjs\" <<'EOF'\n{bad}\nEOF"), True,
             "heredoc into a folder only the shell knows"),
            (node(f"cd $PLAYWRIGHT_DIR && timeout 60 node --input-type=module - <<'EOF'\n{bad}\nEOF"), True,
             "heredoc fed to node"),
            (node(f"cat <<'EOF' | node\n{bad}\nEOF"), True, "heredoc piped into node"),
            (node(f"node --input-type=module -e \"{inline}\""), True, "node -e in double quotes"),
            (node(f"A=1 node -e '{single}'"), True, "node -e"),
            (node(f"node -e '{own_single}'"), False, "node -e with an own context"),
            (node(f"python3 - <<'EOF'\nprint({json.dumps(bad)})\nEOF"), False, "heredoc fed to another program"),
            (node(f"cat > $TEAM_WS/a.mjs <<'EOF'\n{cdp(own)}\nEOF"), False, "heredoc with an own context"),
            (node("$TEAM_BIN/run-heavy.sh node $TEAM_BIN/overflow-check.mjs --cdp http://127.0.0.1:9222 --widths 390 "
                  "http://a > $TEAM_WS/a.log"), False, "overflow-check"),
            (node(f"grep -n 'contexts()\\[0\\].newPage' {file}"), False, "a search"),
        ):
            with self.subTest(label):
                gs.expect_hook(event, denied, label)


class InputAndPathTest(gs.GuardCase):
    def test_a_script_with_odd_text_is_read_fast(self):
        tail = "\nconst b = await connectOverCDP(e); b.contexts()[0].newPage()"
        for odd in ("[a ", "a.", "/* ", "'a", "`${", "(", "a = ", "a: b ", "\\", "\n", "x=y,", "contexts()",
                    "contexts()[0] = ", "a=contexts()[0]||"):
            with self.subTest(odd=odd):
                text = odd * (45_000 // len(odd)) + tail
                start = time.monotonic()
                guard.tabs.raw_tabs(text)
                self.assertLess(time.monotonic() - start, 8, repr(odd))

    def test_malformed_input_passes(self):
        for raw in ("", "null", "[]", "\"x\"", "{", "{\"hook_event_name\": 5}", "\ufeff{}"):
            with self.subTest(raw=raw):
                self.assertEqual(guard.hook_output(raw), "")

    def test_every_pattern_compiles(self):
        broken = []
        for name, pattern in guard.patterns():
            try:
                pattern.groups
            except Exception:
                broken.append(name)
        self.assertEqual(broken, [], "patterns that do not compile")

    def test_windows_style_paths(self):
        rt = guard.rt
        posix_style, windows = rt.Style.Posix, rt.Style.Windows
        self.assertTrue(rt.isabs_in("C:/x", windows) and rt.isabs_in("/x", windows))
        self.assertTrue(not rt.isabs_in("C:/x", posix_style) and not rt.isabs_in("x/C:", windows))
        self.assertEqual(rt.to_slashes("C:\\a\\b", windows), "C:/a/b")
        self.assertEqual(rt.to_slashes("a\\b", posix_style), "a\\b")
        temp = rt.to_slashes("c:\\Users\\u\\AppData\\Local\\Temp", windows)
        self.assertEqual(temp, "C:/Users/u/AppData/Local/Temp")
        self.assertTrue(rt.isabs_in(temp, windows))
        self.assertEqual(rt.abspath_in(temp, "D:/proj", windows), temp)
        self.assertEqual(rt.to_slashes("c:\\x", posix_style), "c:\\x")
        self.assertEqual(rt.normpath_in("C:/a/../b/./c/", windows), "C:/b/c")
        self.assertEqual(rt.normpath_in("C:/..", windows), "C:/")
        self.assertEqual(rt.normpath_in("C:/a/../b", posix_style), "C:/b")
        self.assertEqual(rt.normpath_in("//a/../b", posix_style), "//b")
        self.assertEqual(rt.abspath_in("x/../y", "C:/p", windows), "C:/p/y")
        self.assertEqual(rt.abspath_in("D:/q", "C:/p", windows), "D:/q")
        self.assertEqual(rt.abspath_in("D:/q", "/p", posix_style), "/p/D:/q")
        self.assertEqual(rt.join_in("C:/p", "D:/q", windows), "D:/q")
        self.assertEqual(rt.relpath_abs_in("C:/p/a/b", "c:/p/x", windows), "../a/b")
        with self.assertRaises(rt.Fail):
            rt.relpath_abs_in("D:/p", "C:/p", windows)
        self.assertEqual(rt.relpath_abs_in("/p/a", "/p", posix_style), "a")
        data = {
            "cwd": "C:\\proj",
            "transcript_path": "C:\\Users\\u\\t.jsonl",
            "tool_input": {"file_path": "C:\\proj\\src\\a.rs", "command": "echo a\\b"},
        }
        posix = copy.deepcopy(data)
        guard.to_slashes(posix, posix_style)
        self.assertEqual(posix, data)
        guard.to_slashes(data, windows)
        self.assertEqual(data["cwd"], "C:/proj")
        self.assertEqual(data["transcript_path"], "C:/Users/u/t.jsonl")
        self.assertEqual(data["tool_input"]["file_path"], "C:/proj/src/a.rs")
        self.assertEqual(data["tool_input"]["command"], "echo a\\b")


if __name__ == "__main__":
    unittest.main()
