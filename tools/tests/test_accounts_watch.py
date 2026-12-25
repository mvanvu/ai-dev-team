"""The watcher that switches the account on a usage limit."""
import os
import shutil
import subprocess
import sys
import time
import unittest

from accounts_support import (
    FAR, TIMEOUT, TOOL, TOOL_IS_BINARY, AccountTest, Limit, account_of, append, copy_tool_folder, dumps, hit, iso,
    join, lines, now_ms, now_stamp, read_json, script, signed, write, write_json,
)

WAITS = "Usage limit reached \u00b7 set to continue automatically at 7pm"


def line(extra):
    value = {"isSidechain": False, "timestamp": now_stamp()}
    value.update(extra)
    return dumps(value) + "\n"


def notice(text):
    return line({"type": "system", "subtype": "informational", "level": "notice", "content": text})


def wrap_up():
    return line(
        {
            "type": "user",
            "isMeta": True,
            "turnCompanion": True,
            "usageLimitNote": "wrap_up",
            "message": {"role": "user", "content": "[Usage limit reached; a short grace allowance remains]"},
        }
    )


def turn_end():
    return line({"type": "system", "subtype": "turn_duration", "durationMs": 1})


def said(kind, content):
    return line({"type": kind, "message": {"role": kind, "content": content}})


class WatchLimitTest(AccountTest):
    def limit(self):
        found = Limit()
        self.addCleanup(found.stop)
        return found

    def test_watch_limit_switches_on_limits_only(self):
        l = self.limit()
        # only a main-loop usage limit written after the launch asks for a switch, to the signed-in account with the
        # most quota left; spent, unsigned and recently left accounts are passed over
        quiet = l.watch(
            [hit({"isSidechain": True}), '{"type": "assistant", "error": "server_error"}\n'], 30, 120.0
        )
        self.assertIsNone(quiet)
        asked = l.watch([hit({})], 30, 120.0)
        self.assertIsNotNone(asked, "a switch")
        auto = read_json(join(l.state, ".auto.json"))
        self.assertEqual((asked.get("account"), asked.get("session")), ("fresh", "sess-limit-1"))
        self.assertIn("usage limit", asked["prompt"])
        self.assertTrue("cur" in auto["tried"] and len(auto["switches"]) == 1, auto)
        l.take()
        l.auto({"enabled": False})
        self.assertIsNone(l.watch([hit({})], 30, 120.0), "auto off")
        l.auto({"enabled": True, "tried": {"fresh": now_ms(), "idle": now_ms()}, "switches": []})
        self.assertIsNone(l.watch([hit({})], 30, 120.0), "an account left within the hour is not picked")
        # an API error Claude Code did not name a usage limit counts as one only with the quota line near full and the
        # session silent since
        other = [
            dumps(
                {
                    "type": "assistant",
                    "error": "unknown",
                    "isApiErrorMessage": True,
                    "message": {"content": [{"type": "text", "text": "API Error"}]},
                }
            )
            + "\n"
        ]
        l.cur_quota(50)
        self.assertIsNone(l.watch(other, 30, 0.05))
        l.cur_quota(92)
        self.assertEqual(account_of(l.watch(other, 40, 0.1)), "fresh")
        l.take()
        # a failed sign-in switches too, also when the turn failed before the watcher found the session; a stale
        # note's low figure never wins over a current one
        l.cur_quota(10)
        failed = {
            "type": "assistant",
            "error": "authentication_failed",
            "isApiErrorMessage": True,
            "timestamp": now_stamp(),
            "message": {"content": [{"type": "text", "text": "Please run /login"}]},
        }
        append(l.log, dumps(failed) + "\n")
        out = l.watch([], 30, 120.0)
        self.assertIsNotNone(out, "a switch")
        self.assertTrue(out["account"] == "fresh" and "sign-in failed" in out["prompt"], out)
        l.take()
        # an account of the same company (here: the e-mail's domain) comes before another company's fresher, emptier
        # one
        signed(join(l.state, "mate"))
        write_json(
            join(l.state, ".quota/mate.json"),
            {"email": "mate@corp.test", "windows": [{"kind": "five_hour", "pct": 70, "resetsAt": FAR}]},
        )
        write_json(join(l.state, ".quota/cur.json"), {"email": "cur@corp.test", "windows": []})
        l.auto({"enabled": True})
        self.assertEqual(account_of(l.watch([hit({"timestamp": now_stamp()})], 30, 120.0)), "mate")

    def test_watch_limit_switches_after_a_grace_turn(self):
        l = self.limit()

        def asks(case, appended):
            l.auto({"enabled": True})
            l.take()
            # every case reads its own lines only
            write(l.log, "")
            asked = l.watch(appended, 20, 120.0)
            if asked is not None:
                self.assertEqual(asked["account"], "fresh", case)
                self.assertIn("usage limit", asked["prompt"], case)
                auto = read_json(join(l.state, ".auto.json"))
                self.assertEqual(len(auto["switches"]), 1, case)
            return asked is not None

        def work():
            return said("assistant", [{"type": "text", "text": "saving"}]) + said(
                "user", [{"type": "tool_result", "content": "ok"}]
            )

        again = "Usage limit reached again \u00b7 set to continue automatically at 7pm"
        reset = "Usage limit reset \u00b7 Continuing automatically"
        old = {"type": "system", "subtype": "informational", "content": WAITS, "timestamp": "1970-01-01T00:00:00Z"}
        side = {"type": "system", "subtype": "informational", "content": WAITS, "isSidechain": True}

        def limited():
            return hit({"timestamp": now_stamp()})

        hook = line({"type": "user", "isMeta": True, "message": {"role": "user", "content": "Stop hook feedback"}})
        placeholder = line(
            {
                "type": "assistant",
                "message": {
                    "model": "<synthetic>",
                    "role": "assistant",
                    "content": [{"type": "text", "text": "No response requested."}],
                },
            }
        )
        for case, appended, switches in (
            ("the notice", [wrap_up(), work(), notice(WAITS), turn_end()], True),
            ("the notice alone", [notice(WAITS)], True),
            ("a later notice", [notice(again)], True),
            ("a limit error and its notice", [limited(), notice(WAITS)], True),
            ("no notice, the turn ended", [wrap_up(), work(), turn_end()], True),
            ("the turn still saves its state", [wrap_up(), work()], False),
            (
                "the wrapping-up line",
                [wrap_up(), notice("Usage limit reached \u00b7 wrapping up"), work()],
                False,
            ),
            ("a normal turn", [work(), turn_end()], False),
            ("a reset", [notice(reset), work(), turn_end()], False),
            (
                "a reset during the grace turn",
                [wrap_up(), notice("Usage limit available again \u00b7 continuing now"), work(), turn_end()],
                False,
            ),
            ("a limit already over when it is read", [notice(WAITS), notice(reset), work(), turn_end()], False),
            (
                "a notice, then a turn that went well",
                [notice(WAITS), turn_end(), said("user", "go on"), work(), turn_end()],
                False,
            ),
            (
                "a limit error, then a turn that went well",
                [limited(), notice(WAITS), said("user", "go on"), work(), turn_end()],
                False,
            ),
            (
                "a limit after a turn that went well",
                [limited(), said("user", "go on"), work(), turn_end(), limited()],
                True,
            ),
            ("a prompt no turn answered", [limited(), said("user", "go on")], True),
            ("hook feedback and a placeholder answer after the limit", [limited(), hook, placeholder], True),
            (
                "an interrupted grace turn, then a new one",
                [wrap_up(), said("user", "go on"), work(), turn_end()],
                False,
            ),
            ("another notice", [notice("Compacted while idle \u00b7 set to continue automatically")], False),
            ("a notice before the launch", [dumps(old) + "\n"], False),
            ("a subagent's", [line(side)], False),
        ):
            with self.subTest(case):
                self.assertEqual(asks(case, appended), switches, case)

    def test_watch_limit_waits_for_the_grace_turn_to_end(self):
        l = self.limit()
        l.auto({"enabled": True})
        child = l.spawn(l.cwd, 60, 120.0, None)
        time.sleep(0.15)
        append(l.log, wrap_up() + said("assistant", [{"type": "text", "text": "saving"}]))
        time.sleep(0.3)
        self.assertFalse(os.path.exists(l.sw))
        append(l.log, turn_end())
        child.wait(TIMEOUT)
        self.assertTrue(os.path.exists(l.sw))

    def test_watch_limit_tries_again_while_the_limit_holds(self):
        l = self.limit()

        # `free` makes an account available after the limit was read; the request the watcher writes within `wait`
        # seconds
        def later(auto, appended, wait, free):
            l.take()
            l.auto(auto)
            write(l.log, "")
            child = l.popen(l.command(TOOL, l.cwd, None), {"AI_DEV_TEAM_LIMIT_RETRY": "0.1"})
            time.sleep(0.15)
            append(l.log, appended)
            time.sleep(0.2)
            self.assertFalse(os.path.exists(l.sw))
            free()
            started = time.monotonic()
            while not os.path.exists(l.sw) and time.monotonic() - started < wait:
                time.sleep(0.02)
            child.kill()
            child.wait()
            return l.request()

        limited = hit({"timestamp": now_stamp()}) + notice(WAITS) + turn_end()

        def on():
            l.auto({"enabled": True})

        asked = later({"enabled": False}, limited, 20, on)
        self.assertEqual(account_of(asked), "fresh", "auto turned on")

        failed = line(
            {
                "type": "assistant",
                "error": "authentication_failed",
                "message": {"content": [{"type": "text", "text": "Please run /login"}]},
            }
        )
        asked = later({"enabled": False}, failed + turn_end(), 20, on)
        self.assertIsNotNone(asked, "a switch")
        self.assertIn("sign-in failed", asked["prompt"], asked)

        # a try that finds nothing writes nothing after the first
        auto, note = join(l.state, ".auto.json"), join(l.state, ".quota/cur.json")

        def changed(path):
            return os.stat(path).st_mtime_ns

        left = {"enabled": True, "tried": {"fresh": now_ms(), "idle": now_ms()}, "switches": []}

        def sign_calm_in():
            self.assertIn("cur", read_json(auto)["tried"])
            before = (changed(auto), changed(note))
            time.sleep(0.35)
            self.assertEqual((changed(auto), changed(note)), before)
            signed(join(l.state, "calm"))

        asked = later(left, limited, 20, sign_calm_in)
        self.assertEqual(account_of(asked), "calm", "an account signed in")

        # the user went on after the reset: nothing to switch for any more
        def went_on():
            append(l.log, said("user", "go on") + said("assistant", [{"type": "text", "text": "done"}]))
            time.sleep(0.1)
            on()

        self.assertIsNone(later({"enabled": False}, limited, 2, went_on))

    def test_watch_limit_switches_when_a_grace_turn_fails(self):
        l = self.limit()

        def failed(error):
            return line(
                {
                    "type": "assistant",
                    "error": error,
                    "isApiErrorMessage": True,
                    "message": {"content": [{"type": "text", "text": "API Error"}]},
                }
            )

        for error, says in (("authentication_failed", "sign-in failed"), ("unknown", "usage limit")):
            with self.subTest(error):
                l.take()
                l.auto({"enabled": True})
                write(l.log, "")
                asked = l.watch([wrap_up(), failed(error)], 60, 0.1)
                self.assertTrue(asked is not None and says in asked["prompt"], "%s: %r" % (error, asked))

    def test_watch_limit_ignores_the_limit_that_caused_the_restart(self):
        l = self.limit()
        l.auto({"enabled": True})
        write_json(
            join(l.shared, "sessions/11.json"),
            {"pid": 11, "sessionId": "sess-limit-1", "cwd": l.cwd, "startedAt": now_ms()},
        )
        stamp = iso(now_ms() - 2000.0)
        append(l.log, hit({"timestamp": stamp}))
        append(l.log, line({"type": "system", "subtype": "informational", "content": WAITS, "timestamp": stamp}))
        self.assertIsNone(l.watch([], 20, 120.0))

    def test_watch_limit_late_transcript_and_gone_launcher(self):
        l = self.limit()
        late_cwd = join(l.lw, "late")
        os.makedirs(late_cwd)
        write_json(
            join(l.shared, "sessions/13.json"),
            {"pid": 13, "sessionId": "sess-late-3", "cwd": late_cwd, "startedAt": 1000005},
        )
        late_log = join(l.shared, "projects/-p/sess-late-3.jsonl")

        def late(text, launcher):
            l.auto({"enabled": True})
            if os.path.exists(late_log):
                os.remove(late_log)
            child = l.spawn(late_cwd, 30, 120.0, launcher)
            time.sleep(0.1)
            write(late_log, text)
            child.wait(TIMEOUT)
            found = os.path.exists(l.sw)
            l.take()
            return found

        gone = subprocess.Popen(["true"])
        gone.wait()
        self.assertFalse(late(hit({"timestamp": "1970-01-01T00:00:00Z"}), None), "a late transcript's old limit")
        self.assertTrue(late(hit({"timestamp": now_stamp()}), os.getpid()), "a new one")
        self.assertFalse(
            late(hit({"timestamp": now_stamp()}), gone.pid), "a watcher whose launcher is gone stops"
        )

    def test_watch_limit_reruns_itself_on_a_new_binary(self):
        l = self.limit()
        args_out = join(l.lw, "args")
        # a folder with no session, so nothing switches first
        if TOOL_IS_BINARY:
            copy = join(l.lw, "tool-copy")
            shutil.copy(TOOL, copy)
            command = l.command(copy, l.lw, None)
            replacement = "#!/bin/sh\nprintf '%%s\\n' \"$@\" > '%s'\n" % args_out
        else:
            copy = copy_tool_folder(join(l.lw, "plugin", "tools"))
            command = [sys.executable, "-I", "-S"] + l.command(copy, l.lw, None)
            replacement = "import sys\nopen(%r, 'w').write(''.join(a + '\\n' for a in sys.argv[1:]))\n" % args_out
        child = l.popen(command)
        time.sleep(0.2)
        fresh = join(l.lw, "tool-new")
        script(fresh, replacement)
        os.replace(fresh, copy)
        started = time.monotonic()
        while not lines(args_out) and time.monotonic() - started < 10:
            time.sleep(0.02)
        child.wait(TIMEOUT)
        want = [
            "accounts",
            l.state,
            join(l.lw, "global.json"),
            "watch-limit",
            "cur",
            l.sw,
            l.lw,
            l.shared,
            "1000000.0",
        ]
        self.assertEqual(lines(args_out), want)


if __name__ == "__main__":
    unittest.main()
