"""The launcher: names, menus, switches, restarts, trust, tidy and updates."""
import contextlib
import os
import shutil
import signal
import subprocess
import time
import unittest

from accounts_support import (
    FAR, LAUNCHER, STAR, TIMEOUT, AccountTest, Home, base_env, bash, execute, heads, is_link, join, lines, mode,
    now_ms, place_launcher, read, read_json, read_or_empty, script, signed, tmp, tty, with_env, write, write_json,
)

UPDATE_CLAUDE = r"""#!/usr/bin/env bash
echo "$*" >> "$LOG"
if [ "$1 $2" = "plugin update" ]; then
  v=$(cat "$NEXT"); echo "{\"plugins\": {\"ai-dev-team@mk\": [{\"version\": \"$v\"}]}}" > "$INSTALLED"
fi
if [ -n "${FAIL:-}" ] && [ "$1 $2" = "plugin marketplace" ]; then echo "fetch refused" >&2; exit 1; fi
if [ -n "${CLEAR:-}" ] && [ "$1" != plugin ]; then
  echo "from=${AI_DEV_TEAM_FROM_SESSION:-}" >> "$LOG"
  if [ ! -e "$CLEAR" ]; then : > "$CLEAR"
    printf '{"account": "default", "session": "sess-0001-old", "prompt": "/ai-dev-team:on continue", "mode": "clear"}' > "$AI_DEV_TEAM_SWITCH"
    [ -n "${UPDATE:-}" ] && printf "\n# updated\n" >> "$UPDATE"
  fi
fi
exit 0
"""


class LauncherTest(AccountTest):
    def test_launcher_names_menus_restarts_and_moves(self):
        h = Home()
        state, home = h.state, h.home
        alone = tty("1\n", ["default"], h.env)
        self.assertTrue(
            alone.code == 1
            and "only signed-in account" in alone.stderr
            and not os.path.exists(join(state, ".default")),
            alone,
        )
        self.assertTrue(
            h.run(["--account", "work"]).code == 64 and not os.path.exists(join(h.base, "log")),
            "an unknown account is refused first",
        )
        # a sign-in without a name takes its folder id from the Claude e-mail; the name shown is that e-mail
        signed_in = h.run(["login"])
        work = join(state, "work.person")
        self.assertTrue(
            signed_in.code == 0
            and os.path.exists(join(work, ".team-signed-in"))
            and "work.person@example.com" in signed_in.stdout,
            signed_in,
        )
        self.assertEqual(h.run(["rename", "work.person@example.com", "Work"]).code, 0)
        self.assertEqual(h.names(["resolve", "work"]).stdout.strip(), "work.person")
        self.assertEqual(
            heads(h.run(["list"]).stdout),
            ["x %s, the shared login, the default" % STAR, "Work (work.person@example.com)"],
        )
        # the picker is a menu of the signed-in accounts other than the default: arrows move (and stop at the ends),
        # Enter picks, q cancels, and it needs a terminal
        for spare in ("spare", "spare2"):
            signed(join(state, spare))
            write(join(state, spare, ".claude.json"), "{}")
        down, up = "\x1b[B", "\x1b[A"
        picked = tty(down + down + down + up + "\n", ["default"], h.env)
        self.assertTrue(
            picked.code == 0
            and "Default now: x" in picked.stdout
            and "\x1b[7m> spare2" in picked.stderr
            and "  Work (work.person@example.com)" in picked.stderr
            and "shared login" not in picked.stderr,
            picked,
        )
        self.assertEqual(h.names(["default"]).stdout.strip(), "spare2")
        self.assertEqual(
            heads(h.run(["list"]).stdout),
            ["x %s, the shared login" % STAR, "spare", "spare2, the default", "Work (work.person@example.com)"],
        )
        kept = tty("q", ["default"], h.env)
        self.assertTrue(
            kept.code == 0
            and "stays spare2" in kept.stdout
            and "  spare2, the default of ai-dev-team, not of plain claude" in kept.stderr
            and "  x %s, the shared login" % STAR in kept.stderr,
            kept,
        )
        self.assertEqual(h.names(["default"]).stdout.strip(), "spare2")
        self.assertEqual(h.run(["default"]).code, 64, "no terminal: refused")
        back = tty(down + down + down + "\n", ["default"], h.env)
        self.assertEqual(back.code, 0, back)
        self.assertFalse(
            os.path.exists(join(state, ".default")), "picking the shared login drops the saved default"
        )
        shutil.rmtree(join(state, "spare"))
        shutil.rmtree(join(state, "spare2"))
        self.assertEqual(h.names(["name", "default"]).stdout.strip(), "x")
        self.assertEqual(h.run(["rename", "default", "list"]).code, 2, "a command word is no name")

        h.run(["--model", "opus", "--dangerously-skip-permissions", "first prompt"])
        self.assertEqual(
            h.log(),
            [
                "default|shared|--model opus --dangerously-skip-permissions first prompt",
                "work.person|%s|--model opus --dangerously-skip-permissions --resume abcd1234-aaaa" % work,
                "default|shared|--model opus --dangerously-skip-permissions --resume abcd1234-aaaa go on",
            ],
        )
        linked = {name for name in os.listdir(work) if is_link(join(work, name))}
        want = {"projects", "settings.json", "sessions", "todos", "file-history", "plans", "shell-snapshots"}
        stored = read_json(join(work, ".claude.json"))
        self.assertEqual((mode(state), mode(work)), (0o700, 0o700))
        self.assertEqual(linked, want)
        self.assertEqual(stored["oauthAccount"], {"emailAddress": "work.person@example.com"})
        self.assertIn("projects", stored)
        self.assertEqual(read_json(join(work, ".credentials.json")), {"claudeAiOauth": {"t": 1}})
        self.assertEqual(h.run(["remove", "default"]).code, 64)
        qa_dir = join(h.base, "p/.ai-dev-team/workspace/qa-artifacts/c")
        qa = bash(LAUNCHER, [], with_env(h.env, {"CLAUDE_CONFIG_DIR": qa_dir}))
        self.assertTrue(qa.code == 64 and ".ai-dev-team" in qa.stderr and len(h.log()) == 3, qa)

        # without --account the launcher starts the default account, then the account run last
        h.names(["set-default", "work.person"])
        h.run(["hello"])
        self.assertEqual(h.log()[-1], "work.person|%s|hello" % work)
        h.names(["set-default", "default"])
        h.run(["--account", "work.person", "x"])
        h.run(["hi"])
        self.assertEqual(h.log()[-1], "work.person|%s|hi" % work)

        # in a terminal, an account at 90% or more of its 5h or 7d quota offers a signed-in account with room (Enter
        # switches, Esc keeps), and a print run or --account never asks
        quota = join(state, ".quota")
        for account, mail, pct in (("default", "x", 10), ("work.person", "work.person@example.com", 95)):
            write_json(
                join(quota, account + ".json"),
                {"email": mail, "at": now_ms(), "windows": [{"kind": "five_hour", "pct": pct, "resetsAt": FAR}]},
            )
        signed(join(state, "roomy"))
        write_json(
            join(quota, "roomy.json"),
            {
                "email": "roomy@example.com",
                "at": now_ms(),
                "windows": [{"kind": "five_hour", "pct": 50, "resetsAt": FAR}],
            },
        )
        switched = tty("\x1b[B\n", ["one"], h.env)
        h.names(["set-last", "work.person"])
        kept = tty("\x1b", ["two"], h.env)
        printed = tty("\n", ["-p", "three"], h.env)
        h.names(["set-last", "work.person"])
        kept_row = tty("\x1b[B\x1b[B\n", ["four"], h.env)
        self.assertEqual(
            h.log()[-4:],
            [
                "default|shared|one",
                "work.person|%s|two" % work,
                "work.person|%s|-p three" % work,
                "work.person|%s|four" % work,
            ],
        )
        self.assertTrue(
            "Work is at 90% or more" in switched.stderr
            and "90% or more" in kept.stderr
            and "90% or more" not in printed.stderr
        )
        shown = switched.stderr
        self.assertTrue(
            "\x1b[7m> Switch to x %s" % STAR in shown
            and "  Switch to roomy@example.com \u2502 5h 50%" in shown
            and 0 <= shown.find("Switch to roomy") < shown.find("Switch to x")
            and "Keep Work" in shown
            and "5h 95%" in shown
            and "\x1b[7m> Keep Work" in kept_row.stderr,
            repr(shown),
        )
        shutil.rmtree(join(state, "roomy"))
        for account in ("default", "work.person", "roomy"):
            os.remove(join(quota, account + ".json"))
        h.names(["set-last", "default"])

        # every pair of signed-in logins is approved in the config of the account about to start and the folder
        # trusted, nothing else changes
        for path, user, org in ((h.global_, "u0", "o0"), (join(work, ".claude.json"), "u1", "o1")):
            data = read_json(path)
            data["oauthAccount"]["accountUuid"] = user
            data["oauthAccount"]["organizationUuid"] = org
            write_json(path, data)
        before = read_json(join(work, ".claude.json"))
        proj = join(h.base, "proj")
        h.names(["approve-moves", "work.person", proj])
        after = read_json(join(work, ".claude.json"))
        self.assertEqual(after["projects"][proj], {"hasTrustDialogAccepted": True})
        after["projects"] = before["projects"]
        self.assertEqual(
            after.pop("approvedAccountMoves", None),
            {"login:u0:o0>login:u1:o1": True, "login:u1:o1>login:u0:o0": True},
        )
        self.assertEqual(after, before)
        self.assertEqual(mode(join(work, ".claude.json")), 0o600)
        self.assertNotIn("approvedAccountMoves", read_json(h.global_))

        # an account is its credential's login: a .claude.json recording another login names nothing, the session's
        # note (the profile API's answer) names it, a note of another login is ignored, and moves are keyed by the
        # credential
        write_json(
            join(home, ".claude/.credentials.json"),
            {"claudeAiOauth": {"accessToken": "a", "accountUuid": "u9", "organizationUuid": "o9"}},
        )
        note = join(quota, "default.json")
        stale = h.names(["name", "default"]).stdout
        write_json(note, {"email": "real@example.com", "uuid": "u9", "windows": []})
        real = h.names(["name", "default"]).stdout
        write_json(note, {"email": "old@example.com", "uuid": "u0", "windows": []})
        old = h.names(["name", "default"]).stdout
        h.names(["approve-moves", "work.person"])
        moves = read_json(join(work, ".claude.json"))["approvedAccountMoves"]
        self.assertEqual(
            (stale.strip(), real.strip(), old.strip()), ("default", "real@example.com", "default")
        )
        self.assertIn("login:u9:o9>login:u1:o1", moves)

    def test_launcher_trusts_its_folder_and_drops_an_older_launchers_variable(self):
        h = Home()
        repo = join(h.base, "repo")
        os.makedirs(repo)
        link = join(h.base, "repo-link")
        os.symlink(repo, link)
        seen = join(h.base, "seen")
        fake = join(h.base, "env-claude")
        script(fake, "#!/bin/sh\nenv | grep RELAUNCH > '%s'\nexit 0\n" % seen)
        command = ["bash", "-c", 'cd "$1" && exec bash "$2" --account default', "-", link, LAUNCHER]
        env = with_env(h.env, {"AI_DEV_TEAM_BIN": fake, "AI_DEV_TEAM_RELAUNCH_LEFT": "work"})
        out = execute(command, env)
        self.assertEqual(out.code, 0, out)
        self.assertEqual(read(seen), "")
        self.assertEqual(read_json(h.global_)["projects"], {repo: {"hasTrustDialogAccepted": True}})

    def test_launcher_list_and_tidy(self):
        th = join(tmp(), "tidy-home")
        tst = join(th, ".local", "state", "ai-dev-team", "accounts")
        os.makedirs(join(th, ".claude/projects"))
        for account, email in (
            ("work", "x@example.com"),
            ("work-2", "x@example.com"),
            ("home", "y@example.com"),
            ("account-3", ""),
        ):
            os.makedirs(join(tst, account))
            if email:
                signed(join(tst, account))
                write_json(join(tst, ".quota", account + ".json"), {"email": email})
        os.symlink(join(th, ".claude/projects"), join(tst, "work-2/projects"))
        env = base_env(th)

        def run(args):
            return bash(LAUNCHER, args, env)

        listed, asked = run(["list"]), run(["tidy"])
        kept = os.path.exists(join(tst, "work-2"))
        tidied, after = run(["tidy", "--yes"]), run(["list"])
        self.assertTrue("[work-2]" in listed.stdout and asked.code != 0 and kept, "%r %r" % (listed, asked))
        self.assertTrue(
            tidied.code == 0
            and not os.path.exists(join(tst, "work-2"))
            and not os.path.exists(join(tst, "account-3")),
            tidied,
        )
        self.assertTrue(
            os.path.exists(join(tst, "work"))
            and os.path.exists(join(th, ".claude/projects"))
            and "[" not in after.stdout,
            after,
        )

    def test_launcher_stops_a_blocked_claude_on_a_switch(self):
        h = Home()
        blocked = join(h.base, "blocked-claude")
        script(
            blocked,
            r"""#!/usr/bin/env bash
if [ "$1" = auth ]; then echo '{"loggedIn": true}'; exit 0; fi
echo "$AI_DEV_TEAM_ACCOUNT|$*" >> "$BLOG"
if [ "$(wc -l < "$BLOG")" -eq 1 ]; then
  sleep 300 & echo $! > "$CHILD_PID"
  echo '{"account":"work.person","session":"abcd1234-aaaa","prompt":"record it"}' > "$AI_DEV_TEAM_SWITCH"
  sleep 300
fi
""",
        )
        os.makedirs(join(h.state, "work.person"))
        blog, child_pid = join(h.base, "blog"), join(h.base, "child.pid")
        started = time.monotonic()
        env = with_env(h.env, {"AI_DEV_TEAM_BIN": blocked, "BLOG": blog, "CHILD_PID": child_pid})
        out = bash(LAUNCHER, [], env)
        text = read_or_empty(child_pid).strip()
        pid = int(text) if text.isdigit() else 0
        alive = False
        if pid > 0:
            with contextlib.suppress(OSError):
                os.kill(pid, 0)
                alive = True
        if alive:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        self.assertEqual(lines(blog), ["default|", "work.person|--resume abcd1234-aaaa record it"], out)
        self.assertTrue(not alive and time.monotonic() - started < 20)

    def test_launcher_restarts_a_crashed_claude_and_caps_it(self):
        h = Home()
        crashing = join(h.base, "crashing-claude")
        script(
            crashing,
            r"""#!/usr/bin/env bash
if [ "$1" = auth ]; then echo '{"loggedIn": true}'; exit 0; fi
echo "$AI_DEV_TEAM_ACCOUNT|$*" >> "$CLOG"
resume="${AI_DEV_TEAM_SWITCH%.json}.resume.json"
case $(wc -l < "$CLOG") in
  1) echo '{"account":"default","session":"abcd1234-aaaa","prompt":"carry on"}' > "$resume"; exit 137 ;;
  2) echo '{"account":"default","session":"abcd1234-aaaa","prompt":"carry on"}' > "$resume"; exit 0 ;;
esac
exit 3
""",
        )
        clog = join(h.base, "clog")
        out = bash(
            LAUNCHER,
            [],
            with_env(h.env, {"AI_DEV_TEAM_BIN": crashing, "CLOG": clog, "AI_DEV_TEAM_RESTART_DELAY": "0"}),
        )
        self.assertEqual(out.code, 0, out)
        self.assertEqual(lines(clog), ["default|", "default|--resume abcd1234-aaaa carry on"])

        # a print run is never restarted; a process that keeps dying is restarted at most 5 times in a row of short
        # runs
        dying = join(h.base, "dying-claude")

        def body(extra):
            return (
                "#!/usr/bin/env bash\nif [ \"$1\" = auth ]; then echo '{\"loggedIn\": true}'; exit 0; fi\n"
                'echo "$*" >> "$DLOG"\n'
                'echo \'{"account":"default","session":"abcd1234-aaaa","prompt":""}\' > '
                '"${AI_DEV_TEAM_SWITCH%.json}.resume.json"\n'
            ) + extra + "exit 137\n"

        script(
            dying,
            body('echo \'{"account":"default","session":"abcd1234-aaaa","prompt":""}\' > "$AI_DEV_TEAM_SWITCH"\n'),
        )
        plog = join(h.base, "plog")
        printed = bash(
            LAUNCHER,
            ["-p", "hi"],
            with_env(h.env, {"AI_DEV_TEAM_BIN": dying, "DLOG": plog, "AI_DEV_TEAM_RESTART_DELAY": "0"}),
        )
        self.assertTrue(printed.code == 137 and lines(plog) == ["-p hi"], printed)
        # waits are not run time: a fake sleep makes every wait longer than AI_DEV_TEAM_CRASH_RUN; the 3rd run is
        # long and starts the count again, so the launcher stops at the 8th start
        real_sleep = subprocess.run(
            ["sh", "-c", "command -v sleep"], stdout=subprocess.PIPE, timeout=TIMEOUT
        ).stdout.decode().strip()
        script(dying, body('[ "$(wc -l < "$DLOG")" -eq 3 ] && %s 2.5\n' % real_sleep))
        sbin = join(h.base, "slow-sleep")
        script(join(sbin, "sleep"), '#!/bin/sh\n[ "$1" = 0 ] && exit 0\nexec %s 2.1\n' % real_sleep)
        dlog = join(h.base, "dlog")
        capped = bash(
            LAUNCHER,
            [],
            with_env(
                h.env,
                {
                    "AI_DEV_TEAM_BIN": dying,
                    "DLOG": dlog,
                    "AI_DEV_TEAM_RESTART_DELAY": "1",
                    "AI_DEV_TEAM_CRASH_RUN": "2",
                    "PATH": "%s:%s" % (sbin, h.env["PATH"]),
                },
            ),
        )
        self.assertTrue(
            capped.code == 137 and len(lines(dlog)) == 8 and "died 6 times in a row" in capped.stderr,
            "%r %r" % (capped, lines(dlog)),
        )

    def test_launcher_keeps_list_options_removes_names_and_merges_shared_folders(self):
        h = Home()
        once = join(h.base, "once-claude")
        script(
            once,
            r"""#!/usr/bin/env bash
if [ "$1" = auth ]; then echo '{"loggedIn": true}'; exit 0; fi
echo "$*" >> "$OLOG"
if [ "$(wc -l < "$OLOG")" -eq 1 ]; then echo '{"account":"default","session":"abcd1234-aaaa","prompt":""}' > "$AI_DEV_TEAM_SWITCH"; fi
exit 0
""",
        )
        olog = join(h.base, "olog")
        bash(
            LAUNCHER,
            ["--add-dir", "a", "b", "--mcp-config", "c.json", "d.json", "--model", "m"],
            with_env(h.env, {"AI_DEV_TEAM_BIN": once, "OLOG": olog}),
        )
        opts = "--add-dir a b --mcp-config c.json d.json --model m"
        self.assertEqual(lines(olog), [opts, opts + " --resume abcd1234-aaaa"])
        # remove also drops the account's name, so a later folder of that id inherits none
        signed(join(h.state, "gone"))
        h.names(["rename", "gone", "Gone"])
        removed = h.run(["remove", "Gone"])
        self.assertTrue(removed.code == 0 and not os.path.exists(join(h.state, "gone")), removed)
        self.assertNotIn("gone", read_json(join(h.state, ".names.json")) or {})
        # a real folder Claude Code made in an account folder while the shared one was missing joins the shared one
        # and becomes a link; a file of the same name with other content stays where it was
        merge = join(h.state, "merge")
        for rel, text in (("projects/-q/x.jsonl", "x"), ("todos/t.json", "t"), ("plans/p.md", "mine")):
            write(join(merge, rel), text)
        signed(merge)
        write(join(merge, ".claude.json"), "{}")
        shared = join(h.home, ".claude")
        write(join(shared, "plans/p.md"), "shared")
        merged = bash(LAUNCHER, ["--account", "merge", "x"], with_env(h.env, {"NO_SWITCH": "1"}))
        self.assertEqual(read_or_empty(join(shared, "projects/-q/x.jsonl")), "x")
        self.assertTrue(
            is_link(join(merge, "projects"))
            and is_link(join(merge, "todos"))
            and not is_link(join(merge, "plans"))
        )
        self.assertEqual(read_or_empty(join(shared, "todos/t.json")), "t")
        self.assertEqual(
            (read_or_empty(join(merge, "plans/p.md")), read_or_empty(join(shared, "plans/p.md"))),
            ("mine", "shared"),
        )
        self.assertIn("differs", merged.stderr, merged)

    def test_launcher_updates_the_plugin_only_on_update_and_hands_off(self):
        top = tmp()
        home = join(top, "home")
        launcher = place_launcher(join(home, ".claude/plugins/marketplaces/mk"))
        installed = join(home, ".claude/plugins/installed_plugins.json")
        write_json(installed, {"plugins": {"ai-dev-team@mk": [{"version": "1.0.1"}]}})
        write(join(home, ".claude.json"), "{}")
        log = join(top, "log")
        fake = join(top, "fake-claude")
        script(fake, UPDATE_CLAUDE)
        upcoming = join(top, "next")
        write(upcoming, "1.0.2")
        env = with_env(
            base_env(home), {"LOG": log, "AI_DEV_TEAM_BIN": fake, "INSTALLED": installed, "NEXT": upcoming}
        )

        def launch(args, extra=()):
            return bash(launcher, args, with_env(env, extra))

        def calls():
            return lines(log)

        now = launch(["update"])
        self.assertTrue(
            now.code == 0 and now.stdout.strip() == "ai-dev-team: plugin 1.0.1 \u2192 1.0.2", now
        )
        self.assertEqual(calls(), ["plugin marketplace update mk", "plugin update ai-dev-team@mk -y"])
        self.assertEqual(now.stderr.count("ai-dev-team: claude plugin "), 2, "each step is announced")
        os.remove(log)
        bad = launch(["update"], {"FAIL": "1"})
        self.assertTrue(
            bad.code == 3
            and "  fetch refused" in bad.stderr
            and bad.stdout.startswith("ai-dev-team: plugin failed"),
            bad,
        )
        self.assertEqual(calls(), ["plugin marketplace update mk"])
        os.remove(log)
        launch(["--model", "opus"])
        self.assertEqual(calls(), ["--model opus"], "no plugin update before a session")
        os.remove(log)
        cleared_mark = join(top, "cleared")
        cleared = launch(["--model", "opus", "build it"], {"CLEAR": cleared_mark})
        want = [
            "--model opus build it",
            "from=",
            "--model opus /ai-dev-team:on continue",
            "from=sess-0001-old",
        ]
        self.assertEqual(calls(), want)
        self.assertIn("context handed off", cleared.stderr, cleared)
        # an update of the launcher file while a session runs: the restart goes on in the new launcher, same hand-off
        os.remove(log)
        os.remove(cleared_mark)
        updated = launch(["--model", "opus", "build it"], {"CLEAR": cleared_mark, "UPDATE": launcher})
        self.assertEqual(calls(), want)
        self.assertTrue(
            "the launcher was updated" in updated.stderr and "context handed off" in updated.stderr, updated
        )


if __name__ == "__main__":
    unittest.main()
