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


class UserChromeTest(gs.GuardCase):
    START = "playwright-mcp --extension"
    SHARED = " --port 8931 --shared-browser-context"

    def setUp(self):
        super().setUp()
        tmp = gs.scratch()
        self.root = os.path.join(tmp, "repo")
        self.ws = f"{self.root}/.ai-dev-team/workspace/qa-artifacts/T1"
        gs.write(f"{self.root}/.ai-dev-team/workspace/02_tasks.md", "# board\n")
        os.makedirs(f"{self.root}/.git", exist_ok=True)
        os.makedirs(self.ws, exist_ok=True)
        lead_tx, plain_tx = os.path.join(tmp, "lead.jsonl"), os.path.join(tmp, "plain.jsonl")
        gs.write(lead_tx, gs.skill_load())
        gs.write(plain_tx, "{}\n")
        gs.team_on("lead")
        self.lead = {"session_id": "lead", "cwd": self.root, "transcript_path": lead_tx,
                     "hook_event_name": "PreToolUse"}
        self.qc = {**self.lead, "agent_id": "a1", "agent_type": "ai-dev-team:qc"}
        self.plain = {**self.lead, "session_id": "plain", "transcript_path": plain_tx}

    def wr(self, name, text, by=None):
        path = name if name.startswith("/") else f"{self.ws}/{name}"
        return gs.with_(by or self.qc, {"tool_name": "Write", "tool_input": {"file_path": path, "content": text}})

    def test_a_command_starts_the_users_chrome_only_as_one_shared_server(self):
        start, shared = self.START, self.SHARED
        for command in (
            start,
            f"{start} --port 8931",
            f"{start} --shared-browser-context",
            "npx -y @playwright/mcp@latest --extension",
            "A=1 timeout 60 node /x/node_modules/@playwright/mcp/cli.js --extension > /tmp/a.log 2>&1",
            "/x/.bin/playwright-mcp 2>&1 --extension | tee /tmp/a.log",
            "cat /tmp/a.json | playwright-mcp \\\n  --extension",
            f"bash -c '{start}'",
            f"bash <<'EOF'\n{start}\nEOF",
            f"mkdir -p x && (cd x; {start})",
            f"out=$({start})",
            "MCP=/x/playwright-mcp; \"$MCP\" --extension",
            "MCP=$(command -v playwright-mcp)\n$MCP --extension",
            "npx --registry http://r -p @playwright/mcp playwright-mcp --extension",
            "npm --prefix /x exec -- @playwright/mcp --extension",
            "pnpm --filter web dlx @playwright/mcp --extension",
            "yarn playwright-mcp --extension",
            "node --import tsx node_modules/@playwright/mcp/cli.js --extension",
            f"npx -c '{start}'",
            f"npx -y -p @playwright/mcp --call='{start}'",
            f"npm exec -c '{start}'",
        ):
            for by in (self.qc, self.lead):
                with self.subTest(command, agent="agent_id" in by):
                    reason = gs.hook_reason(gs.bash(by, command))
                    for part in ("BASE-29", "--extension", "--shared-browser-context", "run_in_background", "TaskStop"):
                        self.assertIn(part, reason)
        for command in (
            f"{start} --browser extension://chrome/Default --session-name \"T1\"{shared}",
            f"npx @playwright/mcp --shared-browser-context --port=8931 --extension > {self.ws}/mcp.log 2>&1",
            f"{start} --help",
            "playwright-mcp --help | grep -A2 -e --extension",
            "playwright-mcp --headless --port 8931",
            f"grep -rn '{start}' .",
            "rg playwright-mcp . | grep -e --extension",
            f"echo \"{start}\"",
            f"pgrep -af '{start}'",
            f"ls  # {start}",
            f"cat > .ai-dev-team/workspace/n.md <<'EOF'\n{start}\nEOF",
            "npm ls @playwright/mcp; other --extension",
            "npm ls playwright-mcp --extension",
            "npm view @playwright/mcp --extension",
            f"npx -c 'echo {start}'",
            "node client.mjs --server playwright-mcp --extension",
            "node .ai-dev-team/workspace/qa-artifacts/T1/client.mjs http://localhost:8931/mcp",
        ):
            with self.subTest(command):
                gs.expect_hook(gs.bash(self.qc, command), False, command)
        gs.expect_hook(gs.bash(self.plain, start), False, "not a team session")

    def test_no_script_starts_a_server_of_its_own(self):
        start, shared = self.START, self.SHARED
        bad = f"import {{ spawn }} from 'node:child_process'\nspawn('playwright-mcp', ['--extension'])\n"
        block = "    cmd = ['playwright-mcp', '--extension']\n    subprocess.run(cmd)\n"
        for name, text in (
            ("a.mjs", bad),
            ("a.mjs", bad.replace("'--extension'", "'--extension', '--port', p, '--shared-browser-context'")),
            ("a.mjs", "const t = new StdioClientTransport({ command: 'npx',\n"
                      "  args: ['-y', '@playwright/mcp@latest', '--extension'] })"),
            ("a.mjs", "const MCP = `${home}/.bin/playwright-mcp`\nexecSync(`${MCP} --extension`)"),
            ("a.ts", "spawn(process.execPath, [require.resolve('@playwright/mcp/cli.js'), '--extension'])"),
            ("a.cjs", f"exec(`{start}{shared}`)"),
            ("a.py", "subprocess.Popen(['playwright-mcp', '--extension'])"),
            ("a.py", "os.system('npx @playwright/mcp --extension')"),
            ("a.py", f"CMD = (\n    '{start} '\n    '--port 1')\nsubprocess.run(\n    shlex.split(CMD))"),
            ("a.py", "MCP = 'playwright-mcp'\ncmd = [MCP]\ncmd.append('--extension')\nsubprocess.run(cmd)"),
            ("a.py", "MCP = 'playwright-mcp'\nos.system(f'{MCP} --extension')"),
            ("a.py", f"from subprocess import run\nrun('{start}', shell=True)"),
            ("a.mjs", f"const run = promisify(exec)\nawait run('{start}')"),
            ("a.mjs", f"function start(cmd) {{\n  return spawn('sh', ['-c', cmd])\n}}\nstart('{start}')"),
            ("a.mjs", "const cfg = {\n  command: 'npx',\n  args: ['@playwright/mcp', '--extension'],\n}\n"
                      "const t = new StdioClientTransport(cfg)"),
            ("a.mjs", f"await $`{start}`"),
            ("a.mjs", "const bin = path.join(home, 'node_modules/.bin/playwright-mcp')\nconst args =\n"
                      "  ['--extension']\nspawn(bin, args)"),
            ("a.mjs", f"const cmd = up ? 'ls' :\n  '{start}'\nexecSync(cmd)"),
            ("a.py", f"import subprocess\ntry:\n{block}except OSError:\n    pass\n"),
            ("a.py", f"import subprocess\nif not up:  # down\n{block}"),
            ("a.py", f"import subprocess\ndef main() -> None:\n{block}main()\n"),
            ("a.py", f"await asyncio.create_subprocess_shell('{start}')"),
            ("a.py", "await asyncio.create_subprocess_exec('playwright-mcp', '--extension')"),
            ("a.py", "cfg = {'command': 'playwright-mcp', 'args': ['--extension']}\n"
                     "async with stdio_client(StdioServerParameters(**cfg)) as io:\n    pass"),
            ("a.mjs", "const open = (c) => new StdioClientTransport(c)\n"
                      "open({ command: 'playwright-mcp', args: ['--extension'] })"),
            ("a.mjs", "new MultiServerMCPClient({ mcpServers: { pw: { command: 'playwright-mcp',\n"
                      "  args: ['--extension'] } } })"),
            ("a.cjs", "const {spawn: run} = require('child_process'); run('playwright-mcp', ['--extension'])"),
            ("a.mjs", f"execSync(\"npx -c '{start}'\")"),
            ("a.py", f"os.system(\"\"\"npx -c '{start}'\"\"\")"),
            ("a.sh", f"#!/bin/sh\n{start} &\nnode step.mjs\n"),
            ("a.sh", f"{start}{shared}\n"),
            ("/tmp/elsewhere/a.mjs", bad),
        ):
            with self.subTest(name, text=text):
                self.assertIn("BASE-29", gs.hook_reason(self.wr(name, text)))
                self.assertTrue(guard.drivers.starts_in(name, text, loose=True), "raw-tabs")
                gs.expect_hook(gs.bash(self.qc, f"cat > {self.ws}/x{name[-4:]} <<'EOF'\n{text}\nEOF"), True, "heredoc")
        gs.expect_hook(self.wr("a.mjs", bad, self.lead), True, "the leader")
        gs.expect_hook(gs.bash(self.qc, f"node --input-type=module - <<'EOF'\n{bad}EOF"), True, "heredoc into node")
        gs.expect_hook(gs.bash(self.qc, "node -e 'spawn(\"playwright-mcp\", [\"--extension\"])'"), True, "node -e")
        popen = "import subprocess\nsubprocess.Popen(['playwright-mcp', '--extension'])\n"
        for command in (
            f"python3 - <<'EOF'\n{popen}EOF",
            f"python3 - <<'EOF'\nimport subprocess\ntry:\n{block}except OSError:\n    pass\nEOF",
            f".venv/bin/python <<EOF\n{popen}EOF",
            f"cat <<'EOF' | python3\n{popen}EOF",
            "python3 -c \"import subprocess; subprocess.run(['playwright-mcp', '--extension'])\"",
            f"npx tsx - <<'EOF'\n{bad}EOF",
            "bun -e 'Bun.spawn([\"playwright-mcp\", \"--extension\"])'",
            "deno eval 'new Deno.Command(\"playwright-mcp\", { args: [\"--extension\"] }).spawn()'",
        ):
            with self.subTest(command):
                self.assertIn("BASE-29", gs.hook_reason(gs.bash(self.qc, command)))
        gs.expect_hook(gs.bash(self.qc, f"python3 - <<'EOF'\nimport subprocess\nprint('{start}')\nEOF"), False, "print")
        for name, text in (
            ("client.py", f"\"\"\"Client.\n\nStart it first:\n    {start}{shared}\n\"\"\"\nimport subprocess\n"
                          "subprocess.run(['ls'])\n"),
            ("client.py", f"\"\"\"Executes steps.\n\n    {start}{shared}\n\"\"\"\n"),
            ("client.mjs", f"const USAGE = `Start it first:\n  {start}{shared}\n`\nconst m = /a/.exec(b)\n"
                           "if (!m) console.log(USAGE)\n"),
            ("client.mjs", f"console.error('server is down, start:', '{start}{shared}'); execSync('ls')"),
            ("client.py", f"import subprocess\nraise SystemExit('server down:\\n' '{start}{shared}')"),
            ("client.mjs", f"exec('ls', (e) => {{\n  if (e) throw new Error('down: ' +\n    '{start}')\n}})"),
            ("client.mjs", f"exec('ls', () => {{\n  help = '{start}'\n}})\n"),
            ("client.mjs", f"function die(m) {{\n  console.error(m)\n  process.exit(1)\n}}\ndie('{start}')\nspawn('ls')"),
            ("a.md", f"{start}\n"),
            ("client.mjs", f"// server: {start}{shared}\nawait fetch('http://localhost:8931/mcp')\n"),
            ("client.mjs", f"if (!up) throw new Error('{start} is not running'); const m = /x/.exec(y)"),
            ("client.mjs", f"const HELP = 'first start {start}'; execSync('ls')"),
            ("client.mjs", f"execFileSync('pgrep', ['-f', '{start}'])"),
            ("client.mjs", f"execSync(\"grep -rn '{start}' .\")"),
            ("client.mjs", "execSync('ps ax').includes('playwright-mcp') && line.includes('--extension')"),
            ("client.mjs", "spawn('playwright-mcp', ['--headless'])  // not --extension"),
            ("client.py", f"\"\"\"Client of {start}\"\"\"\nimport subprocess  # {start}\n"),
            ("a.sh", f"# {start}\necho '{start}'\nnode client.mjs\n"),
            (f"{self.root}/e2e/server.mjs", bad),
            ("client.mjs", "console.log({ command: 'npx', args: ['@playwright/mcp', '--extension'] })\nspawn('ls')"),
            ("client.py", "import json, subprocess\ncfg = {'mcpServers': {'pw': {'command': 'playwright-mcp',\n"
                          "    'args': ['--extension']}}}\nprint(json.dumps(cfg))\nsubprocess.run(['ls'])\n"),
            ("client.mjs", f"results.push({{ step: 'server', command: '{start}{shared}', pass: true }})\n"
                           "writeFileSync(f, JSON.stringify(results)); execSync('ls')"),
        ):
            with self.subTest(name, text=text):
                gs.expect_hook(self.wr(name, text), False, name)
        gs.expect_hook(self.wr("a.mjs", bad, self.plain), False, "not a team session")
        settings = "query({ options: { mcpServers: { pw: { command: 'playwright-mcp', args: ['--extension'] } } } })"
        self.assertTrue(guard.drivers.starts_in("a.mjs", settings, loose=True), "raw-tabs lists what is not sure")

        gs.write(f"{self.ws}/old.mjs", bad)

        def edit(old, new):
            return gs.with_(self.qc, {"tool_name": "Edit", "tool_input": {
                "file_path": f"{self.ws}/old.mjs", "old_string": old, "new_string": new}})

        gs.expect_hook(edit("import {", "import { exec,"), False, "an edit beside the start that stands")
        gs.expect_hook(edit(bad, "await fetch(url)\n"), False, "an edit that removes it")
        gs.expect_hook(edit("])\n", f"])\nexec('{start}')\n"), True, "an edit that adds a second one")

    def test_a_failing_reader_leaves_the_other_checks(self):
        def fail(*_):
            raise ValueError

        for name in ("shell_starts", "starts_in"):
            real = getattr(guard.drivers, name)
            self.addCleanup(setattr, guard.drivers, name, real)
            setattr(guard.drivers, name, fail)
        gs.expect_hook(gs.bash(self.qc, self.START), False, "unread")
        raw = ("const browser = await chromium.connectOverCDP(e)\nawait browser.contexts()[0].newPage()\n"
               "spawn('playwright-mcp', ['--extension'])")
        self.assertIn("COST-5", gs.hook_reason(self.wr("a.mjs", raw)))


class InputAndPathTest(gs.GuardCase):
    def test_a_server_start_among_odd_text_is_read_fast(self):
        for odd in ("'a", "`${", "/* ", "\\'", "\\`", "\"", "$(", "a=$b ", "#", "'''", "\n", "<", "(", "x=y;", " >a",
                    "playwright-mcp ", "'playwright-mcp' ", "a='playwright-mcp';", "f('playwright-mcp',", "[", "{",
                    "a='--extension'+", "a(a='playwright-mcp');"):
            text = odd * (45_000 // len(odd)) + "\nspawn('playwright-mcp', ['--extension'])"
            for name in ("a.sh", "a.mjs", "a.py"):
                with self.subTest(odd=odd, name=name):
                    start = time.monotonic()
                    guard.drivers.starts_in(name, text)
                    self.assertLess(time.monotonic() - start, 2)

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
