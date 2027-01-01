"""team-browser.sh with stand-in browsers: the watchdog, and the hidden or shown window."""
import subprocess
import sys
import time
import unittest

from scripts_support import (
    StopBrowser, Tmp, err, fake_browser, launchable_browser, read, script, text, wait_until, web_server,
)

LINUX = sys.platform.startswith("linux")


def ps(*args):
    return subprocess.run(["ps", *args], stdout=subprocess.PIPE, universal_newlines=True).stdout


def sleeps_of(parent):
    """The `sleep` processes a process has started and that still run."""
    rows = [line.split() for line in ps("-eo", "pid=,ppid=,comm=").splitlines()]
    return [row[0] for row in rows if row[1] == parent and row[2].endswith("sleep")]


def alive(pid):
    return ps("-o", "stat=", "-p", pid).strip()[:1] not in ("", "Z")


class TeamBrowserTests(unittest.TestCase):
    def test_team_browser_watch_stops_only_this_profiles_idle_or_hung_browser(self):
        t = Tmp()

        def watch(key, idle_s):
            c = (script("team-browser.sh").arg("watch").env("TEAM_TOOLS", t.path())
                 .env("AI_DEV_TEAM_BROWSER_KEY", key).env("AI_DEV_TEAM_BROWSER_POLL_S", "1")
                 .env("AI_DEV_TEAM_BROWSER_HANG_POLLS", "2").env_remove("AI_DEV_TEAM_CDP_PORT"))
            if idle_s is not None:
                c.env("AI_DEV_TEAM_BROWSER_IDLE_S", idle_s)
            return c.output(timeout=60)

        def stopped(child):
            started = time.monotonic()
            while time.monotonic() - started < 10:
                if child.poll() is not None:
                    return True
                time.sleep(0.05)
            return False

        children = []
        try:
            # bystanders: another project's browser, and one whose profile path only starts like the idle one's
            children.append(fake_browser(t.path(), "other", True))
            children.append(fake_browser(t.path(), "idle2", True))
            bystanders = list(children)
            idle_one = fake_browser(t.path(), "idle", True)
            children.append(idle_one)
            hung_one = fake_browser(t.path(), "hung", False)
            children.append(hung_one)
            idle_out = watch("idle", "2")
            hung_out = watch("hung", None)
            gone = [stopped(idle_one), stopped(hung_one)]
            still = [b.poll() is None for b in bystanders]
            running = (script("team-browser.sh").arg("running").env("TEAM_TOOLS", t.path())
                       .env("AI_DEV_TEAM_BROWSER_KEY", "other").output())
        finally:
            for child in children:
                child.kill()
                child.wait()
        idle_err, hung_err = err(idle_out), err(hung_out)
        self.assertEqual(gone, [True, True], "%s %s" % (idle_err, hung_err))
        self.assertEqual(still, [True, True], "bystanders must stay")
        self.assertIn("no use for 2 s", idle_err)
        self.assertIn("has not answered for 2 polls", hung_err)
        self.assertEqual(running.returncode, 0)
        self.assertFalse((t.path() / "chrome-profiles/other.used").exists(), "running records no use")

    def test_team_browser_starts_hidden_and_shows_a_window_only_for_open(self):
        t = Tmp()
        port, seen = web_server("Content-Type: application/json", "[]")
        chrome, launches = launchable_browser(t.path(), port)

        def call(args, display, headless):
            c = (script("team-browser.sh").args(args).current_dir(t.path()).env("TEAM_TOOLS", t.path() / "tools")
                 .env("AI_DEV_TEAM_CHROME", chrome).env("AI_DEV_TEAM_BROWSER_KEY", "k"))
            for key in ["DISPLAY", "WAYLAND_DISPLAY", "AI_DEV_TEAM_HEADLESS", "AI_DEV_TEAM_CDP_PORT", "TEAM_STATE"]:
                c.env_remove(key)
            if display:
                c.env("DISPLAY", ":none")
            if headless:
                c.env("AI_DEV_TEAM_HEADLESS", "1")
            return c.output(timeout=60)

        def run(args):
            return call(args, True, False)

        def launched():
            return read(launches).splitlines() if launches.exists() else []

        def last_launch():
            return launched()[-1] if launched() else ""

        def count():
            return len(launched())

        def tabs():
            return sum(1 for r in list(seen) if r.startswith("PUT "))

        endpoint = "endpoint: http://127.0.0.1:%d" % port

        def told(output, before):
            out = text(output)
            self.assertTrue(out.startswith(before), out)
            note = out[len(before):]
            self.assertTrue(len(note.splitlines()) == 1 and "the leader" in note and "stop" in note, note)

        with StopBrowser(lambda _tools, args, _extra: run(args), t.path()):
            for headless in [False, True]:
                with self.subTest(headless=headless):
                    hidden = call(["start"], True, headless)
                    self.assertEqual(text(hidden), endpoint + "\nmode: headless\n", err(hidden))
                    flags = last_launch()
                    self.assertTrue("--headless=new" in flags and "--window-size=1280,800" in flags, flags)
                    self.assertIn("--no-startup-window", flags)
                    if not headless:
                        self.assertEqual(run(["stop"]).returncode, 0)
            refused = run(["open", "http://app/signin"])
            self.assertEqual(refused.returncode, 4)
            self.assertTrue("no agent uses it" in err(refused) and "open again" in err(refused), err(refused))
            self.assertEqual((tabs(), count()), (0, 2), "the hidden browser stays as it is")
            if LINUX:
                blind = call(["open", "http://app/signin"], False, False)
                self.assertTrue(blind.returncode == 4 and "no display" in err(blind), err(blind))
                self.assertEqual(run(["running"]).returncode, 0)
            self.assertEqual(run(["stop"]).returncode, 0)
            if LINUX:
                blind = call(["open", "http://app/signin"], False, False)
                self.assertTrue(blind.returncode == 4 and "no display" in err(blind), err(blind))
                self.assertEqual(count(), 2, "nothing starts without a display")

            shown = run(["open", "http://app/signin"])
            self.assertEqual(text(shown), endpoint + "\nmode: window\n", err(shown))
            told(run(["status"]), endpoint + "\nmode: window\n")
            flags = last_launch()
            self.assertTrue("headless" not in flags and "--window-size" not in flags, flags)
            self.assertTrue(flags.endswith(" http://app/signin") and "--no-startup-window" not in flags, flags)
            self.assertEqual(tabs(), 0, "the start itself opens the page")
            told(run(["start"]), endpoint + " (already running, window)\n")
            more = run(["open", "http://app/other"])
            self.assertEqual((more.returncode, tabs(), count()), (0, 1, 3), err(more))
            # the window is there already, whatever this session's display
            self.assertEqual(call(["open", "http://app/third"], False, False).returncode, 0)
            self.assertEqual(run(["stop"]).returncode, 0)
            self.assertIn("mode: headless", text(run(["start"])))
            watcher = read(t.path() / "tools/chrome-profiles/k.watch.pid").strip()
            wait_until("the watcher sleeps", lambda: sleeps_of(watcher))
            sleeps = sleeps_of(watcher)
            self.assertEqual(run(["stop"]).returncode, 0)
            wait_until("the watcher ends", lambda: not alive(watcher))
            self.assertEqual([pid for pid in sleeps if alive(pid)], [], "the watcher leaves no sleep behind")


if __name__ == "__main__":
    unittest.main()
