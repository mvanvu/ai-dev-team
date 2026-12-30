"""team-browser.sh, team-tab.mjs and overflow-check.mjs, on a temporary tools folder and local servers."""

import json
import os
import struct
import threading
import time
import unittest

try:
    import pwd
except ImportError:
    pwd = None

import scripts_support as support
from test_scripts2_common import Case, REFS, out_of, err_of, put

TAB = os.path.join(REFS, "team-tab.mjs")
# not from HOME: in a run of the whole suite the guard tests have pointed it at a scratch folder
HOME = pwd.getpwuid(os.getuid()).pw_dir if pwd else os.path.expanduser("~")
PLAYWRIGHT = os.environ.get("PLAYWRIGHT_DIR") or os.path.join(HOME, ".local/state/ai-dev-team/qa-tools")

ENDS_MJS = r"""
import { createRequire } from 'node:module'
import os from 'node:os'
const { openTab, openCopy } = await import(process.env.TAB)
let chromium
for (const base of [process.env.PLAYWRIGHT_DIR, `${os.homedir()}/.local/state/ai-dev-team/qa-tools`].filter(Boolean)) {
  for (const name of ['playwright', '@playwright/test', 'playwright-core']) {
    try { chromium ??= createRequire(`${base}/package.json`)(name).chromium } catch {}
  }
}
if (!chromium) process.exit(77)
const [how, endpoint, url] = process.argv.slice(2)
const browser = await chromium.connectOverCDP(endpoint)
const size = { width: 390, height: 844 }
if (how === 'keep') {
  const tab = await openTab(browser, { keep: true })
  await tab.page.goto(`${url}/keep`)
  process.exit(0)
}
const tab = await openTab(browser, size)
await tab.page.goto(`${url}/${how}`)
if (how === 'many') {
  for (let i = 0; i < 15; i++) await (await openTab(browser)).close()
  await openTab(browser)
  await openCopy(browser, [url])
  if (process.listenerCount('exit') > 3) throw Error('exit listeners leak')
  process.exit(5)
}
if (how === 'close') { await tab.close(); await browser.close(); process.exit(0) }
if (how.startsWith('own-')) {
  // a script's own handler that takes its time decides how the script ends
  const own = () => setTimeout(() => process.exit(7), 300)
  if (how === 'own-once') process.once('SIGTERM', own)
  else process.on('SIGTERM', own)
}
if (how === 'lib') {
  // signal-exit's way: it ends the process by the signal itself, once every listener left is its own
  const lib = () => {
    if (process.listeners('SIGTERM').length > 1) return
    process.off('SIGTERM', lib)
    process.kill(process.pid, 'SIGTERM')
  }
  process.on('SIGTERM', lib)
}
if (/^SIG|^own-|^lib/.test(how)) {
  setTimeout(() => process.exit(9), 10_000)
  process.kill(process.pid, how.startsWith('SIG') ? how : 'SIGTERM')
  await new Promise(() => {})
}
if (how === 'released') {
  await tab.close()
  if (['exit', 'SIGTERM', 'SIGINT', 'SIGHUP'].some((e) => process.listeners(e).some((l) => /closeLeft|exitOn/.test(l.name)))) throw Error('handler left')
  process.exit(0)
}
if (how === 'disconnected') { await browser.close(); throw Error('late') }
if (how === 'rejected') Promise.reject(Error('nobody waits'))
else if (how === 'uncaught') setTimeout(() => { throw Error('uncaught') })
else process.exit(3)
await new Promise(() => {})
"""


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def shown(done):
    return "exit %s\n%s%s" % (done.returncode, out_of(done), err_of(done))


class BrowserCase(Case):
    def wait(self, what, done, seconds=20, pause=0.1):
        start = time.monotonic()
        while not done():
            self.assertLess(time.monotonic() - start, seconds, what)
            time.sleep(pause)

    def curl(self, url):
        return out_of(self.run_cmd(["curl", "-fsS", url], timeout=60))

    def start_real(self, tools):
        """A headless team browser on `tools`, stopped when the test ends; skips without Chrome."""
        started = support.real_chrome(tools, ["start"])
        if started.returncode == 2:
            self.skipTest("no Chrome here: " + err_of(started))
        self.addCleanup(support.real_chrome, tools, ["stop"])
        self.assertEqual(started.returncode, 0, err_of(started))
        return out_of(started).split("\n")[0].replace("endpoint: ", "", 1)


class TeamBrowser(BrowserCase):
    def test_team_browser_is_one_per_repository_and_later_calls_add_tabs_to_it(self):
        main, wt, link = (os.path.join(self.t, n) for n in ("main", "wt", "link"))
        os.makedirs(os.path.join(main, "sub"))
        self.git(main, "init", "-q")
        self.git(main, "commit", "-q", "--allow-empty", "-m", "a")
        self.git(main, "worktree", "add", "-q", wt)
        os.symlink(main, link)
        for folder in (main, wt):
            os.makedirs(os.path.join(folder, ".ai-dev-team"), exist_ok=True)
        port, seen = support.web_server("Content-Type: application/json", "[]")
        chrome, launches = support.launchable_browser(self.t, port)

        def run(folder, args, state=None):
            env = {
                "TEAM_TOOLS": os.path.join(self.t, "tools"),
                "AI_DEV_TEAM_CHROME": str(chrome),
                "DISPLAY": ":none",
                "AI_DEV_TEAM_HEADLESS": None,
                "AI_DEV_TEAM_BROWSER_KEY": None,
                "AI_DEV_TEAM_CDP_PORT": None,
                "TEAM_STATE": None,
            }
            if state is not None:
                env["TEAM_STATE"] = state
            return self.script("team-browser.sh", args, cwd=folder, env=env)

        # a submodule's git folder and a bare repository lie beside those of others
        sub, bare = os.path.join(self.t, "super"), os.path.join(self.t, "bare")
        for name in ("a", "b"):
            os.makedirs(os.path.join(sub, name, ".ai-dev-team"))
            os.makedirs(os.path.join(sub, ".git/modules"), exist_ok=True)
            self.git(os.path.join(sub, name), "init", "-q", "--separate-git-dir", os.path.join(sub, ".git/modules", name))
            os.makedirs(os.path.join(bare, name))
            self.git(os.path.join(bare, name), "init", "-q", "--bare")
        for one, other, state in [
            (os.path.join(sub, "a"), os.path.join(sub, "b"), os.path.join(sub, "b/.ai-dev-team")),
            (os.path.join(bare, "a"), os.path.join(bare, "b"), None),
        ]:
            with self.subTest(other):
                self.assertEqual(run(one, ["start"]).returncode, 0)
                try:
                    self.assertEqual(out_of(run(other, ["status"], state)), "not running\n")
                finally:
                    run(one, ["stop"])
        os.remove(launches)
        first = run(main, ["start"])
        self.addCleanup(run, main, ["stop"])
        self.assertEqual(first.returncode, 0, err_of(first))
        states = [os.path.join(d, ".ai-dev-team") for d in (main, wt, link)]
        for folder, state in [
            (wt, None),
            (os.path.join(main, "sub"), None),
            (wt, states[0]),
            (main, states[1]),
            (main, states[2]),
            (wt, ".ai-dev-team"),
        ]:
            with self.subTest(folder=folder, state=state):
                got = run(folder, ["status"], state)
                self.assertEqual(out_of(got), "endpoint: http://127.0.0.1:%d\nmode: headless\n" % port)
        again = run(wt, ["start", "http://app/one"], states[0])
        self.assertIn("already running", out_of(again))
        self.assertEqual(run(main, ["start", "http://app/two"]).returncode, 0)
        tabs = [r.split(" ")[1] for r in list(seen) if r.startswith("PUT ")]
        self.assertEqual(tabs, ["/json/new?http://app/one", "/json/new?http://app/two"])
        self.assertEqual(len(read(launches).splitlines()), 1, "one browser")
        # a new start keeps the profile's session cookies and forgets its old tabs
        profile = read(os.path.join(states[0], "team-chrome")).strip()
        put(os.path.join(profile, "Default/Sessions/Tabs_1"), "old tabs")
        put(os.path.join(profile, "Default/Preferences"), '{"session":{"restore_on_startup":5}}')
        self.assertEqual(run(main, ["stop"]).returncode, 0)
        self.assertEqual(run(main, ["start"]).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(profile, "Default/Sessions")))
        prefs = read(os.path.join(profile, "Default/Preferences"))
        self.assertEqual(prefs, '{"session":{"restore_on_startup":1}}')

    def test_keep_session_changes_one_setting_and_leaves_what_it_cannot_read(self):
        file = os.path.join(self.t, "Preferences")

        def keep():
            return self.run_cmd([os.path.join(REFS, "tool"), "snippet", "keep-session", file]).returncode

        self.assertEqual(keep(), 0)
        self.assertEqual(read(file), '{"session":{"restore_on_startup":1}}')
        before = '{"z":{"big":"13442491873910388"},"session":{"startup_urls":["a"],"restore_on_startup":5},"a":1.5}'
        put(file, before)
        self.assertEqual(keep(), 0)
        self.assertEqual(read(file), before.replace(":5}", ":1}"))
        for bad in ['{"session":', "[1]", '{"session":3}']:
            with self.subTest(bad):
                put(file, bad)
                self.assertEqual(keep(), 1)
                self.assertEqual(read(file), bad)
        self.assertEqual(len(os.listdir(self.t)), 1, "no temp file left")

    def test_team_browser_keeps_a_session_sign_in_after_the_last_tab_and_a_restart(self):
        """A sign-in held by a session cookie outlives the last tab, a stop and a new start. Needs a real Chrome."""
        port, seen = support.web_server(
            "Content-Type: text/html\r\nSet-Cookie: sess=1; Path=/login", "<title>x</title>"
        )
        self.start_real(self.t)

        def run(args):
            return support.real_chrome(self.t, args)

        def endpoint():
            return out_of(run(["status"])).split("\n")[0].replace("endpoint: ", "", 1)

        def pages():
            listed = json.loads(self.curl(endpoint() + "/json/list"))
            return [p["id"] for p in listed if "/login/" in p.get("url", "")]

        def visit(name):
            """Opens the page in a tab, closes the tab, and tells whether the request carried the sign-in."""
            path = "/login/" + name
            run(["start", "http://127.0.0.1:%d%s" % (port, path)])

            def request():
                return next((r for r in list(seen) if r.startswith("GET %s " % path)), None)

            self.wait("the page is asked for", lambda: request() is not None)
            self.wait("its tab is listed", lambda: bool(pages()))
            for page in pages():
                self.curl("%s/json/close/%s" % (endpoint(), page))
            self.wait("its tab closes", lambda: not pages())
            time.sleep(1)
            return "sess=1" in request()

        first = visit("first")
        after_last_tab = visit("second")
        self.assertEqual(run(["stop"]).returncode, 0)
        self.assertEqual(run(["start"]).returncode, 0)
        after_restart = visit("third")
        self.assertEqual([first, after_last_tab, after_restart], [False, True, True])

    def test_team_tab_closes_its_tab_however_the_script_ends(self):
        """A script that dies leaves no tab of openTab behind, except one it asked to keep. Needs Chrome, Playwright."""
        # a space in the profile's path, which the browser reports unquoted
        tools = os.path.join(self.t, "qa tools")
        os.makedirs(tools)
        port, _ = support.web_server("Content-Type: text/html", "<title>x</title>")
        endpoint = self.start_real(tools)
        js = os.path.join(self.t, "ends.mjs")
        put(js, ENDS_MJS)

        def pages():
            listed = json.loads(self.curl(endpoint + "/json/list"))
            return [p["url"] for p in listed if p["type"] == "page" and not p["url"].startswith("chrome:")]

        url = "http://127.0.0.1:%d" % port
        kept = pages()
        env = {"TAB": TAB, "PLAYWRIGHT_DIR": PLAYWRIGHT}
        for how, code in [
            ("exit", 3), ("uncaught", 1), ("rejected", 1), ("disconnected", 1), ("many", 5), ("close", 0),
            ("released", 0), ("keep", 0), ("exit", 3), ("SIGTERM", 143), ("SIGINT", 130), ("SIGHUP", 129),
            ("own-on", 7), ("own-once", 7),
            # ended by the signal, so there is no exit code
            ("lib", -15),
        ]:
            try:
                out = self.run_cmd(["node", js, how, endpoint, url], env=env, timeout=120)
            except OSError:
                out = None
            if out is None or out.returncode == 77:
                self.skipTest("no Node or Playwright here")
            self.assertEqual(out.returncode, code, "%s: %s" % (how, err_of(out)))
            if how == "keep":
                kept.insert(0, url + "/keep")
            self.wait("%s: tabs other than %s" % (how, kept), lambda: sorted(pages()) == sorted(kept), 5, 0.05)

    def test_team_tab_says_when_a_tab_gets_no_close_at_exit(self):
        """Only a tab that gets no close at exit is worth a line, and one asked to stay is not."""

        def run(keep):
            flag = "true" if keep else "false"
            js = (
                "const { openTab } = await import(process.env.TAB)\n"
                "const page = { close: async () => {} }\n"
                "const context = { newPage: async () => page, newCDPSession: async () => ({ send: async () => ({}) }) }\n"
                "const browser = { contexts: () => [context], newBrowserCDPSession: async () => { throw Error('no') } }\n"
                "await openTab(browser, { keep: %s }); await openTab(browser, { keep: %s })" % (flag, flag)
            )
            return self.run_cmd(["node", "--input-type=module", "-e", js], env={"TAB": TAB}, timeout=120)

        try:
            plain = run(False)
        except OSError:
            self.skipTest("no Node here")
        err = err_of(plain)
        self.assertEqual(plain.returncode, 0, err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("DevTools port", err)
        keep = run(True)
        self.assertEqual((keep.returncode, keep.stderr), (0, b""), shown(keep))

    def test_raw_tabs_lists_the_profile_tabs_the_guard_does_not_see(self):
        ws = os.path.join(self.t, "work space")

        def check(*args):
            return self.script("rule-checks.sh", ["raw-tabs"] + list(args), cwd=self.t, env={"TEAM_WS": ws})

        self.assertIn("n-a", out_of(check()))
        folder = os.path.join(ws, "qa-artifacts/T1")
        js = "const browser = await chromium.connectOverCDP(e)\n"
        py = "browser = p.chromium.connect_over_cdp(e)\n"
        own = (
            "const own = await browser.newContext({ x: 1 })\nawait own.newPage()\n"
            "await (await browser.newContext()).newPage()\nawait browser.newPage()\n"
        )
        for name, body in [
            ("own.mjs", js + own + "const t = await openTab(browser)\n// ctx.newPage()\n"),
            ("state.mjs", js + own + "await browser.contexts()[0].storageState()\nconst f = (c) => c.newPage()\n"),
            ("own.py", py + "own = browser.new_context()\npage = own.new_page()\n"),
            ("launched.mjs", "const b = await chromium.launch()\nfor (const c of b.contexts()) await c.newPage()\n"),
            ("light.mjs", "// lightpanda\nconst b = await chromium.connectOverCDP('ws://x')\n"
                          "await b.contexts()[0].newPage()\n"),
        ]:
            put(os.path.join(folder, name), body)
        clean = check()
        self.assertEqual(clean.returncode, 0, out_of(clean))
        self.assertIn("ok", out_of(clean))
        for name, body, line in [
            ("function.mjs", js + own + "const profile = () => browser.contexts()[0]\n"
                                        "const p = await profile().newPage()\n", 7),
            ("tab.mjs", js + "const t = await openTab(browser)\nawait t.page.context().newPage()\n", 3),
            ("loop.mjs", js + "for (const c of browser.contexts()) {\n  await c.newPage()\n}\n", 3),
            ("object.mjs", js + "const s = { ctx: browser.contexts()[0] }\nawait s.ctx.newPage()\n", 3),
            ("list.mjs", js + "const all = browser.contexts()\nawait all[0].newPage()\n", 3),
            ("direct.py", py + "page = browser.contexts[0].new_page()\n", 2),
            ("alias.py", py + "ctx = browser.contexts[0]\npage = ctx.new_page()\n", 3),
        ]:
            with self.subTest(name):
                path = os.path.join(folder, name)
                put(path, body)
                got = check()
                self.assertEqual(got.returncode, 1)
                self.assertEqual(out_of(got).splitlines()[1:], ["BASE-29 ok"])
                self.assertTrue(out_of(got).startswith("COST-5 %s:%d:" % (path, line)), out_of(got))
                self.assertEqual(out_of(check(folder)), out_of(got), "a folder given")
                # a folder that is gone hides nothing of the one beside it
                self.assertEqual(out_of(check("gone", folder)), out_of(got), "a missing folder given too")
                os.remove(path)
        self.assertEqual([line.split(":")[0] for line in out_of(check("gone", "gone too")).splitlines()],
                         ["COST-5 raw-tabs n-a", "BASE-29 raw-tabs n-a"])
        # the context comes from a module beside the script, which connects
        put(
            os.path.join(folder, "lib.mjs"),
            "export async function connect() {\n  %s  return { browser, ctx: browser.contexts()[0] }\n}\n" % js,
        )
        put(os.path.join(folder, "lib.py"), "def connect():\n    %s    return browser.contexts[0]\n" % py)
        used = "const { browser, ctx } = await connect()\n"
        for name, body in [
            ("tab.mjs", "import { connect } from './lib.mjs'\n%sconst t = await openTab(browser)\n%s" % (used, own)),
            ("alone.mjs", "const ctx = await own()\nawait ctx.newPage()\n"),
        ]:
            put(os.path.join(folder, name), body)
        clean = check()
        self.assertEqual(clean.returncode, 0, out_of(clean))
        for name, body in [
            ("check.mjs", "import { connect } from './lib.mjs'\n%sawait ctx.newPage()\n" % used),
            ("load.mjs", "const { connect } = await import('./lib.mjs')\n%sawait ctx.newPage()\n" % used),
            ("need.cjs", 'const { connect } = require("../T1/lib.mjs")\n%sawait ctx.newPage()\n' % used),
            ("check.py", "from lib import connect\nctx = connect()\nctx.new_page()\n"),
            ("near.py", "from .lib import connect\nctx = connect()\nctx.new_page()\n"),
        ]:
            with self.subTest(name):
                path = os.path.join(folder, name)
                put(path, body)
                got = check()
                self.assertEqual(got.returncode, 1, out_of(got))
                self.assertEqual(out_of(got).splitlines()[1:], ["BASE-29 ok"])
                self.assertTrue(out_of(got).startswith("COST-5 %s:3:" % path), out_of(got))
                os.remove(path)

    def test_raw_tabs_lists_the_scripts_that_start_a_server_on_the_users_chrome(self):
        folder = os.path.join(self.t, "work space/qa-artifacts/T1")

        def check():
            return self.script("rule-checks.sh", ["raw-tabs", folder], cwd=self.t)

        put(os.path.join(folder, "client.mjs"), "// playwright-mcp --extension\nawait fetch('http://localhost:1/mcp')\n")
        put(os.path.join(folder, "notes.md"), "playwright-mcp --extension\n")
        put(os.path.join(folder, "node_modules/x.sh"), "playwright-mcp --extension\n")
        clean = check()
        self.assertEqual((clean.returncode, out_of(clean).strip()), (0, "COST-5 ok\nBASE-29 ok"), err_of(clean))
        if os.name == "posix" and os.getuid():
            locked = os.path.join(folder, "locked.sh")
            put(locked, "true\n")
            os.chmod(locked, 0)
            unread = check()
            os.remove(locked)
            self.assertEqual((unread.returncode, out_of(unread).strip()), (64, "COST-5 ok"))
            self.assertIn("locked.sh", err_of(unread))
        put(os.path.join(folder, "help.mjs"), "say(`playwright-mcp --extension`)\nspawn('ls')\n")
        self.assertIn("help.mjs", out_of(check()), "a string the guard lets pass is a candidate")
        os.remove(os.path.join(folder, "help.mjs"))
        put(os.path.join(folder, "step.mjs"), "spawn('playwright-mcp', ['--extension'])\n")
        put(os.path.join(folder, "run.sh"), "npx @playwright/mcp --extension\n")
        got = check()
        self.assertEqual(got.returncode, 1)
        self.assertEqual(out_of(got).splitlines(), [
            "COST-5 ok",
            "BASE-29 %s/run.sh: npx @playwright/mcp --extension" % folder,
            "BASE-29 %s/step.mjs: playwright-mcp" % folder,
        ])

    def test_overflow_check_over_cdp_keeps_a_rotating_sign_in_and_leaves_no_test_data(self):
        """Sweeps of an app that replaces its cookie and its stored token on each load and ends the session when an old
        one comes back. Needs a real Chrome and Playwright (`PLAYWRIGHT_DIR` or the shared QA tools folder)."""
        session = {"cookie": 0, "token": 0, "ended": False}
        lock = threading.Lock()

        def page(script):
            return support.answer(
                "200 OK\r\nContent-Type: text/html\r\nSet-Cookie: seen=1",
                "<!doctype html><meta name=viewport content='width=device-width'><title>x</title><p>x</p>"
                "<script>%s</script>" % script,
            )

        def answer_of(request):
            with lock:
                s = session
                words = request.split(" ")
                path = words[1] if len(words) > 1 else ""
                sent = [
                    c[4:]
                    for line in request.splitlines() if line.startswith("Cookie: ")
                    for c in line[8:].split("; ") if c.startswith("sid=")
                ]
                if path.startswith("/login"):
                    n = max(s["cookie"], s["token"]) + 10
                    s.update(cookie=n, token=n, ended=False)
                    body = "localStorage.token = %d; localStorage.theme = 'light'; localStorage.cart = 'mine'" % n
                    return page(body).replace("seen=1", "sid=%d; Path=/; HttpOnly" % n, 1)
                if path.startswith("/app"):
                    if s["ended"] or sent != [str(s["cookie"])]:
                        s["ended"] = True
                        return support.answer("302 Found\r\nLocation: /signin", "")
                    s["cookie"] += 1
                    body = (
                        "localStorage.size = innerWidth; "
                        "fetch('/renew?' + localStorage.token).then((r) => r.text()).then((t) => { "
                        "if (t) { localStorage.token = t; document.title = 'app' } else location = '/signin' })"
                    )
                    return page(body).replace(
                        "seen=1", "sid=%d; Path=/; HttpOnly; Max-Age=86400" % s["cookie"], 1
                    )
                if path.startswith("/renew?"):
                    s["ended"] = s["ended"] or path[7:] != str(s["token"])
                    s["token"] += 1
                    return support.answer("200 OK", "" if s["ended"] else str(s["token"]))
                if path == "/state":
                    return page(
                        "fetch('/kept?' + ['theme', 'cart', 'size', 'seed'].map((k) => localStorage[k]) + '&' "
                        "+ document.cookie)"
                    )
                return page("")

        port, seen = support.serve(answer_of)
        endpoint = self.start_real(self.t)

        def url(path):
            return "http://127.0.0.1:%d%s" % (port, path)

        def last(start):
            return next((r for r in reversed(list(seen)) if r.startswith(start)), None)

        def visit(path, wanted):
            """Opens a tab of the profile and returns the request `wanted` it leads to."""
            del seen[:]
            support.real_chrome(self.t, ["start", url(path)])
            self.wait("%s: %s is never asked for" % (path, wanted), lambda: last(wanted) is not None)
            return last(wanted).split(" ")[1]

        init = os.path.join(self.t, "init.js")
        put(init, "localStorage.cart = 'worst case'; localStorage.seed = 'x'; document.cookie = 'seeded=1' // end")
        theme = "setTimeout(() => { localStorage.theme = theme; document.cookie = 'mode=' + theme })"

        def sweep(path, extra):
            argv = [
                "node", os.path.join(REFS, "overflow-check.mjs"), "--cdp", endpoint, "--widths", "360,390,1024",
                "--scale", "1",
            ] + list(extra) + [url(path)]
            try:
                out = self.run_cmd(argv, cwd=self.t, env={"PLAYWRIGHT_DIR": PLAYWRIGHT}, timeout=240)
            except OSError:
                return None
            return None if out.returncode == 2 else out

        probe = sweep("/plain", [])
        if probe is None:
            self.skipTest("no Node or Playwright here")
        self.assertIn("summary: 3 clean cell(s)", out_of(probe), shown(probe))
        shots = os.path.join(self.t, "shots")
        for extra, size in [
            (["--shots", shots, "--sheet"], "1024"),
            (["--theme-set", theme, "--themes", "light,dark"], "1024"),
            (["--init", init, "--theme-set", theme, "--themes", "dark", "--shots", shots], "1024"),
            # a sweep that fails halfway
            (["--init", init, "--theme-set", "if (innerWidth === 390) throw Error('halfway')"], "390"),
        ]:
            visit("/login", "GET /login")
            # the token is stored once the page asks for its state
            visit("/state", "GET /kept?")
            out = sweep("/app", extra)
            said = "%s\n%s%s" % (extra, out_of(out), err_of(out))
            cells = 6 if "light,dark" in extra else 3
            if size == "1024":
                self.assertIn("summary: %d clean cell(s), 0 " % cells, said)
                self.assertNotIn("/signin", said)
            else:
                self.assertEqual(out.returncode, 70, said)
            self.assertEqual(visit("/state", "GET /kept?"), "/kept?light,mine,%s,&seen=1" % size, said)
            visit("/app", "GET /renew?")
            time.sleep(0.5)
            self.assertIsNone(last("GET /signin"), "the profile is signed out: " + said)
        self.assertTrue(os.path.isfile(os.path.join(shots, "app-sheet.png")))
        visit("/app", "GET /renew?")

        def width(name):
            with open(os.path.join(shots, name), "rb") as f:
                return struct.unpack(">I", f.read()[16:20])[0]

        self.assertEqual([width("app-360-light-x1.png"), width("app-1024-light-x1.png")], [720, 1024])
        # a new sign-in in a tab of the profile while a sweep runs stays the profile's
        visit("/login", "GET /login")
        visit("/state", "GET /kept?")
        del seen[:]
        swept = []
        running = threading.Thread(
            target=lambda: swept.append(sweep("/app", ["--theme-set", theme, "--widths", "360,390", "--wait", "3000"]))
        )
        running.start()
        try:
            self.wait("the sweep never loads the app", lambda: last("GET /renew?") is not None, pause=0.05)
            visit("/login", "GET /login")
        finally:
            running.join()
        out = out_of(swept[0])
        self.assertIn("summary: 2 clean cell(s), 0 ", out)
        visit("/app", "GET /renew?")
        time.sleep(0.5)
        self.assertIsNone(last("GET /signin"), "the new sign-in is overwritten")
        # signed out: the sign-in page is no clean cell of the app
        visit("/login", "GET /login")
        visit("/renew?0", "GET /renew?0")
        out = out_of(sweep("/app", []))
        self.assertIn("/app: ended on /signin", out)
        self.assertIn("summary: 0 clean cell(s)", out)


if __name__ == "__main__":
    unittest.main()
