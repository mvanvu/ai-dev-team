"""install.sh, and what the launchers and installers say without a usable Python."""
import os
import unittest

from accounts_support import (
    LAUNCHER, ROOT, AccountTest, Home, base_env, bash, is_link, join, lines, read, read_or_empty, script, tmp,
    with_env, write,
)

FAKE_CLI = r"""#!/usr/bin/env bash
echo "$*" >> "$CALLS"
case "$*" in
  "plugin marketplace list") [ -f "$HOME/.m" ] && echo "mvanvu" ;;
  "plugin marketplace add mvanvu/ai-dev-team") touch "$HOME/.m"
    mkdir -p "$HOME/.claude/plugins/marketplaces/mvanvu/scripts"
    touch "$HOME/.claude/plugins/marketplaces/mvanvu/scripts/ai-dev-team" ;;
  "plugin list") [ -f "$HOME/.p" ] && echo "ai-dev-team@mvanvu" ;;
  "plugin install ai-dev-team@mvanvu --scope user") touch "$HOME/.p" ;;
esac
"""

BLOCK = "# >>> ai-dev-team >>>"
NEEDED = "Python 3.9 or later is needed"


def path_without_python(folder):
    """A PATH folder with every program of the system but Python."""
    os.makedirs(folder)
    for source in ("/usr/bin", "/bin"):
        for name in os.listdir(source):
            if name != "py" and not name.startswith("python") and not os.path.lexists(join(folder, name)):
                os.symlink(join(source, name), join(folder, name))
    return folder


class InstallerTest(AccountTest):
    def installer_env(self, home, top, extra):
        fake_cli = join(top, "fake-cli")
        script(fake_cli, FAKE_CLI)
        settings = {
            "CALLS": join(top, "calls"),
            "TEAM_INSTALL_CLAUDE": fake_cli,
            "TEAM_INSTALL_NO_CLAUDE_INSTALL": "1",
            "PATH": "/usr/bin:/bin",
            "SHELL": "/bin/zsh",
        }
        settings.update(extra)
        return with_env(base_env(home), settings)

    def test_installer_adds_updates_links_and_uninstalls(self):
        top = tmp()
        calls = join(top, "calls")
        ihome = join(top, "ihome")
        install = join(ROOT, "install.sh")
        ienv = self.installer_env(ihome, top, {})
        fake_cli = ienv["TEAM_INSTALL_CLAUDE"]
        old_link = join(ihome, ".local/bin/team-claude")
        os.makedirs(os.path.dirname(old_link))
        os.symlink(join(ihome, ".claude/plugins/marketplaces/mvanvu/scripts/team-claude"), old_link)
        codes = [bash(install, [], ienv).code, bash(install, [], ienv).code]
        link = join(ihome, ".local/bin/ai-dev-team")
        rc = read_or_empty(join(ihome, ".zshrc"))
        self.assertEqual(codes, [0, 0])
        self.assertEqual(
            lines(calls),
            [
                "plugin marketplace list",
                "plugin marketplace add mvanvu/ai-dev-team",
                "plugin list",
                "plugin install ai-dev-team@mvanvu --scope user",
                "plugin marketplace list",
                "plugin marketplace update mvanvu",
                "plugin list",
                "plugin update ai-dev-team@mvanvu",
            ],
        )
        self.assertTrue(is_link(link) and rc.count(BLOCK) == 1 and not is_link(old_link))
        bash(install, ["--uninstall"], ienv)
        self.assertTrue(
            not os.path.lexists(link) and "ai-dev-team" not in read(join(ihome, ".zshrc"))
        )
        # a fresh machine: Claude Code's installer puts claude in ~/.local/bin, which the user's shells do not have on
        # PATH yet, so the block is written all the same; a zsh user with only an old ~/.bashrc gets a ~/.zshrc too
        fhome, fbin = join(top, "fresh-home"), join(top, "fresh-bin")
        write(join(fhome, ".bashrc"), "# old\n")
        script(
            join(fbin, "curl"),
            "#!/usr/bin/env bash\nprintf 'mkdir -p \"$HOME/.local/bin\" && cp %s \"$HOME/.local/bin/claude\"\\n'\n"
            % fake_cli,
        )
        fenv = dict(ienv)
        del fenv["TEAM_INSTALL_CLAUDE"]
        del fenv["TEAM_INSTALL_NO_CLAUDE_INSTALL"]
        fenv = with_env(
            fenv, {"HOME": fhome, "CALLS": join(top, "fresh-calls"), "PATH": "%s:/usr/bin:/bin" % fbin}
        )
        fresh = bash(install, [], fenv)
        zrc = read_or_empty(join(fhome, ".zshrc"))
        self.assertTrue(fresh.code == 0 and BLOCK in zrc, fresh)
        self.assertIn(BLOCK, read(join(fhome, ".bashrc")))

    def test_launchers_and_installers_run_without_python(self):
        text = read(LAUNCHER)
        for needle in ("watch-limit", '"$SHARED"', "limiter=$!", 'kill -KILL "$watcher" "$limiter"'):
            self.assertIn(needle, text, "the launcher must run the limit watcher beside Claude Code")
        h = Home()
        none = path_without_python(join(h.base, "no-python"))
        old = join(h.base, "old-python")
        for name in ("python3", "python"):
            script(join(old, name), "#!/bin/sh\nexit 0\n")
        for case, path in (("none", none), ("too old", "%s:%s" % (old, none))):
            with self.subTest(case):
                env = with_env(h.env, {"PATH": path})
                del env["AI_DEV_TEAM_TOOL"]
                out = bash(LAUNCHER, ["list"], env)
                self.assertEqual(out.code, 69, out)
                self.assertEqual(out.stderr.count(NEEDED), 1, out)
                self.assertEqual(len(out.stderr.strip().split("\n")), 1, out)

                top = tmp()
                ihome = join(top, "ihome")
                os.makedirs(ihome)
                out = bash(join(ROOT, "install.sh"), [], self.installer_env(ihome, top, {"PATH": path}))
                self.assertEqual(out.code, 1, out)
                self.assertEqual(out.stderr.strip(), "ai-dev-team: %s; install it first" % NEEDED, out)
                self.assertEqual(lines(join(top, "calls")), [])
                self.assertFalse(os.path.lexists(join(ihome, ".local/bin/ai-dev-team")))
        for name in ("scripts/ai-dev-team", "scripts/ai-dev-team.ps1", "install.sh", "install.ps1"):
            self.assertNotIn("team-accounts", read(join(ROOT, name)).lower(), name)
        # no PowerShell runs here: their sentence is read from the source
        for name in ("scripts/ai-dev-team.ps1", "install.ps1"):
            self.assertIn(NEEDED, read(join(ROOT, name)), name)


if __name__ == "__main__":
    unittest.main()
