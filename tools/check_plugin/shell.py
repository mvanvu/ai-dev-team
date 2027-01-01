"""Behaviour of the pure-shell team scripts, run in scratch folders: rule-checks.sh shell modes, pause.sh,
run-heavy.sh, and a parse of every script."""
import os
import re
import time
from urllib.parse import quote

from common import lines_of, output, read, temp_dir, walk
from team_tool.programs import program

GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@e",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@e",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def write(path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    except OSError:
        pass


def sh(cmd, cwd):
    """A shell command with git's identity fixed and the user's git settings and GIT_* variables left out."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_IDENTITY)
    return output(["sh", "-c", cmd], cwd=cwd, env=env)


def q(path):
    """A path as one single-quoted shell word."""
    return "'%s'" % str(path).replace("'", "'\\''")


def bash(script, *args, env=None, cwd=None, timeout=None):
    full = None if env is None else dict(os.environ, **env)
    return output(["bash", script] + list(args), cwd=cwd, env=full, timeout=timeout)


def files_under(folder):
    """Files under `folder`, relative and sorted."""
    return sorted(str(p.relative_to(folder)) for p in walk(folder))


def check(c):
    for case in (notes_and_verdicts, clean_task, disk_fix, prune_caches, prune_archives, pause, pause_push,
                 review_coverage, run_heavy, team_tools):
        case(c)


# rule-checks.sh notes-table — one row per rule ID (PACK-n or PACK-<letter>n), never a pack; expected IDs checked
def notes_and_verdicts(c):
    rule_checks = c.tools_dir() / "rule-checks.sh"
    head = "## Rule compliance\n| Rule | Status | Evidence |\n|---|---|---|\n"
    cases = [
        (head + "| AC-R1 | pass | t1 |\n| SEC-R2 | pass | t2 |\n| BASE-1 | pass | t3 |\n\n"
                "n-a: BASE-2 (x), COST-1 not run\n", ["BASE-1..2", "COST-1", "AC-R1", "SEC-R2"], 0),
        (head + "| AC-R1 | pass | t1 |\n", ["AC-R1..2"], 1),
        (head + "| BASE | pass | all |\n", [], 1),
        (head + "| AC-R | pass | t1 |\n", [], 1),
        (head + "| SEC-R2 | pass | t1 |\n\nn-a: SEC-R2\n", [], 1),
        (head + "| AC-1 | pass | t1 |\n", ["BASE"], 64),
        (head + "| AC-1 | pass | t1 |\n", ["AC-"], 64),
        ("## Rule compliance\n\n## Self-review\n- ok\n", [], 1),
    ]
    # COST-31: developer notes need ## Failure cases besides ## Rule compliance and ## Self-review
    developer = [
        (head + "## Self-review\n- ok\n", 1),
        ("## Failure cases\n- n-a: x\n" + head + "## Self-review\n- ok\n", 0),
    ]
    # a reviewer verdict: the checklist's own `[major] file:line` finding format counts, and a Files read table
    # holding only its header row is no list
    files = "## Files read\n| File | Status |\n|---|---|\n"
    reviewer = [
        ("APPROVED\n[major] src/a.ts:12 — x\n" + files + "| src/a.ts | read |\n## Rule check\n| a | b |\n", 1),
        ("APPROVED\n" + files + "## Rule check\n| a | b |\n", 1),
        ("APPROVED\n[minor] src/a.ts:3 — x\n" + files + "| src/a.ts | read |\n## Rule check\n| a | b |\n", 0),
    ]
    with temp_dir() as tmp:
        for n, (text, args, expected) in enumerate(cases):
            path = tmp / ("n%d.md" % n)
            write(path, text)
            code = bash(rule_checks, "notes-table", path, *args).code
            if code != expected:
                c.problem(rule_checks, "notes-table case %d should exit %d, got %d" % (n, expected, code))
        for role, name, table in (("developer", "dev", developer), ("reviewer", "rev", reviewer)):
            for n, (text, expected) in enumerate(table):
                path = tmp / ("%s%d.md" % (name, n))
                write(path, text)
                code = bash(rule_checks, "verdict-gate", role, path).code
                if code != expected:
                    c.problem(rule_checks,
                              "verdict-gate %s case %d should exit %d, got %d" % (role, n, expected, code))


# COST-22 clean-task: deletes only the task's build output, refuses bad ids and a repository root
def clean_task(c):
    rule_checks = c.tools_dir() / "rule-checks.sh"
    with temp_dir() as ws:
        for rel in (
            "02_tasks.md",
            "qa-artifacts/T7/target/a",
            "qa-artifacts/T7/target-qc/a",
            "qa-artifacts/T7/CACHEDIR.TAG",
            "qa-artifacts/T7/debug/.fingerprint/a",
            "qa-artifacts/T7/tmp/harness.sh",
            "qa-artifacts/T7/qc/target/CACHEDIR.TAG",
            "qa-artifacts/T7/qc/run.log",
            "qa-artifacts/T7/debuglogs/a",
            "qa-artifacts/T7-r2/build/b",
            "qa-artifacts/T7-qc/target/b",
            "qa-artifacts/T7/shot.png",
            "qa-artifacts/T7-3/target/c",
            "qa-artifacts/T8/target/c",
        ):
            write(ws / rel, "x")
        code = bash(rule_checks, "clean-task", ws, "T7").code
        left = files_under(ws)
        expected = [
            "02_tasks.md",
            "qa-artifacts/T7-3/target/c",
            "qa-artifacts/T7/debuglogs/a",
            "qa-artifacts/T7/qc/run.log",
            "qa-artifacts/T7/shot.png",
            "qa-artifacts/T7/tmp/harness.sh",
            "qa-artifacts/T8/target/c",
        ]
        if code != 0 or left != expected:
            c.problem(rule_checks, "clean-task T7 should remove only T7's build output, exit %d, left %r" % (code, left))
        if bash(rule_checks, "clean-task", ws, "../T8").code != 64:
            c.problem(rule_checks, "clean-task must refuse a task id with a path in it")
    with temp_dir() as repo:
        write(repo / ".ai-dev-team/workspace/02_tasks.md", "x")
        if bash(rule_checks, "clean-task", repo, "T7").code != 64:
            c.problem(rule_checks, "clean-task must refuse a repository root given in place of $TEAM_WS")


def set_age(path, minutes):
    old = time.time() - minutes * 60
    try:
        os.utime(path, (old, old))
    except OSError:
        pass


# COST-22 disk --fix: frees only idle output of --no-ff merged worktrees and archived tasks
def disk_fix(c):
    rule_checks = c.tools_dir() / "rule-checks.sh"

    def git(cwd, *args):
        return output(["git", "-c", "user.email=t@t", "-c", "user.name=t"] + list(args), cwd=cwd).code == 0

    def big(path, age_min):
        write(path, b"x" * (2 * 1024 * 1024))
        for p in [path] + list(path.parents)[:3]:
            set_age(p, age_min)

    with temp_dir() as tmp:
        repo = tmp / "workspace_x" / "main"
        parent = repo.parent
        write(repo / ".gitignore", "target/\nnode_modules/\n")
        ok = git(repo, "init", "-q", "-b", "main") and git(repo, "add", ".") and git(repo, "commit", "-qm", "init")
        for name in ("done", "fresh", "new"):
            ok = ok and git(repo, "worktree", "add", "-q", "../" + name, "-b", name)
        for name in ("done", "fresh"):
            wt = parent / name
            write(wt / (name + ".txt"), name)
            ok = (ok and git(wt, "add", name + ".txt") and git(wt, "commit", "-qm", name)
                  and git(repo, "merge", "-q", "--no-ff", "-m", "merge " + name, name))
        if not ok:
            c.problem(rule_checks, "disk --fix: could not set up the test repository")
            return
        lock = tmp / "lock"

        def run(*args):
            env = {"AI_DEV_TEAM_LOCK": str(lock), "AI_DEV_TEAM_DISK_MIN_MB": "1"}
            return bash(rule_checks, "disk", repo, *args, env=env)

        for rel, age in (("done/target/a", 120), ("fresh/target/a", 1), ("new/node_modules/a", 120)):
            big(parent / rel, age)
        if os.name == "posix":
            try:
                os.symlink(parent / "new" / "node_modules", parent / "done" / "node_modules")
            except OSError:
                pass
        big(repo / ".ai-dev-team/workspace/qa-artifacts/T1/target/a", 120)
        big(repo / ".ai-dev-team/workspace_old/qa-artifacts/T1/target/a", 120)
        res = run("1", "--fix")
        want = {
            "done/target": False,
            "fresh/target": True,
            "new/node_modules": True,
            "done/node_modules": True,
            "main/.ai-dev-team/workspace/qa-artifacts/T1/target": True,
            "main/.ai-dev-team/workspace_old/qa-artifacts/T1/target": False,
        }
        exists = {rel: (parent / rel).exists() for rel in want}
        if exists != want or res.code != 1:
            c.problem(rule_checks, "disk --fix should free only merged, idle output and report the kept folders "
                                   "(exit 1): exit %d, %r\n%s" % (res.code, exists, res.stdout))
        ws = repo / ".ai-dev-team/workspace"
        write(ws / "02_tasks.md", "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n| T2 | b | fix |\n\n"
                                  "## Notes\n| T2 | part | done |\n")
        big(ws / "qa-artifacts/T1/target-qc/a", 120)
        big(ws / "qa-artifacts/T2/target-qc/a", 120)
        res = run("999999", "--fix")
        kept = [(ws / "qa-artifacts" / rel).exists() for rel in ("T1/target", "T1/target-qc", "T2/target-qc")]
        if kept != [False, False, True] or res.code != 1:
            c.problem(rule_checks, "disk --fix below the floor should delete only done tasks' build output: exit %d, "
                                   "kept %s\n%s" % (res.code, str(kept).lower(), res.stdout))
        if run("abc").code != 64:
            c.problem(rule_checks, "disk must refuse a floor that is not a number")


# COST-22 prune-caches: runs only the package managers' own prune commands (stubs, so no real cache is touched)
def prune_caches(c):
    rule_checks = c.tools_dir() / "rule-checks.sh"
    with temp_dir() as tmp:
        log = tmp / "calls"
        for tool in ("pnpm", "uv", "npm"):
            stub = tmp / tool
            write(stub, '#!/bin/sh\necho "%s $*" >> %s\n' % (tool, log))
            try:
                stub.chmod(0o755)
            except OSError:
                pass
        env = {"PATH": "%s:/usr/bin:/bin" % tmp, "AI_DEV_TEAM_LOCK": str(tmp / "lock")}
        res = bash(rule_checks, "prune-caches", env=env)
        calls = lines_of(read(log))
        if res.code != 0 or calls != ["pnpm store prune", "uv cache prune", "npm cache verify"]:
            c.problem(rule_checks, "prune-caches should run only the package managers' own prune: exit %d, %r"
                      % (res.code, calls))


# COST-22 prune-archives: every archive goes whole once the digest names it, and the live workspace is left alone
def prune_archives(c):
    rule_checks = c.tools_dir() / "rule-checks.sh"
    with temp_dir() as st:
        rels = ["workspace/qa-artifacts/T1/a.png", "workspace/.task-base/T1"]
        for day in (1, 2):
            rels += ["workspace_2026110%d-1000/%s" % (day, f)
                     for f in ("02_tasks.md", "qa-artifacts/T1/a.png", ".task-base/T1")]
        for rel in rels:
            write(st / rel, "x")
        code = bash(rule_checks, "prune-archives", st, env={"AI_DEV_TEAM_ARCHIVE_SETTLE_MIN": "0"}).code
        left = files_under(st)
        want = ["memory/MEMORY.md", "memory/history.md", "workspace/.task-base/T1", "workspace/qa-artifacts/T1/a.png"]
        if code != 0 or left != want:
            c.problem(rule_checks, "prune-archives should leave the live workspace and the digest only, exit %d, "
                                   "left %r" % (code, left))
        if bash(rule_checks, "prune-archives", st, "x").code != 64:
            c.problem(rule_checks, "prune-archives must refuse an argument it does not know")


# pause.sh: `commit` commits each checkout's work on its own branch and pushes nothing; `push` commits and pushes
# the current branch (its unpushed commits too); a secret file is refused; nothing to do exits 1; a nested
# worktree or repository is never committed as a submodule link
def pause(c):
    script = c.tools_dir() / "pause.sh"

    def run_pause(action, cwd):
        return sh("bash %s %s" % (q(script), action), cwd)

    with temp_dir() as t:
        sh("git init -q --bare remote.git && git clone -q remote.git a", t)
        a = t / "a"
        sh("git checkout -q -b dev && echo one > f.txt && git add f.txt && git commit -qm init "
           "&& git push -q -u origin dev && git worktree add -q -b task-1 ../wt/t1 && echo w > ../wt/t1/n.txt "
           "&& echo two >> f.txt && echo u > u.txt", a)
        sh("git worktree add -q -b t2 ../wt/t2 && rm -rf ../wt/t2", a)
        sh("echo K=1 > .env", a)
        secret = run_pause("commit", a)
        sh("rm .env", a)
        remote_before = sh("git ls-remote --heads origin", a).stdout
        committed = run_pause("commit", a)
        if secret.code != 2 or ".env" not in secret.stderr:
            c.problem(script, "pause.sh commit must refuse a secret file: %d %r" % (secret.code, secret.stderr))
        if (committed.code != 0
                or sh("git status --porcelain", a).stdout
                or sh("git status --porcelain", t / "wt" / "t1").stdout
                or not sh("git log -1 --format=%s", a).stdout.startswith("ai-dev-team pause: WIP dev")
                or sh("git ls-remote --heads origin", a).stdout != remote_before
                or "t2" not in committed.stderr):
            c.problem(script, "pause.sh commit must commit every checkout locally, push nothing and skip a gone "
                              "worktree: %d %r" % (committed.code, committed.stderr))
        if run_pause("commit", a).code != 1:
            c.problem(script, "pause.sh commit with nothing uncommitted must exit 1")
        pushed = run_pause("push", a)
        heads = sh("git ls-remote --heads origin", a).stdout
        head = sh("git rev-parse HEAD", a).stdout.strip()
        if pushed.code != 0 or head not in heads or "task-1" in heads:
            c.problem(script, "pause.sh push must push the current branch's unpushed commits and no worktree branch: "
                              "%d %r %r" % (pushed.code, pushed.stderr, heads))
        sh("echo three >> f.txt", a)
        pushed = run_pause("push", a)
        head = sh("git rev-parse HEAD", a).stdout.strip()
        if (pushed.code != 0
                or sh("git status --porcelain", a).stdout
                or head not in sh("git ls-remote --heads origin dev", a).stdout):
            c.problem(script, "pause.sh push must commit the work and push it: %d %r" % (pushed.code, pushed.stderr))
        sh("git clone -q remote.git n && cd n && git checkout -q dev && git worktree add -q -b task-3 .worktrees/t3 "
           "&& git init -q inner && git -C inner commit -q --allow-empty -m x && echo n > n.txt", t)
        n = t / "n"
        run = run_pause("commit", n)
        links = [line for line in lines_of(sh("git ls-tree -r HEAD", n).stdout) if line.startswith("160000")]
        if run.code != 0 or links:
            c.problem(script, "pause.sh must not commit a nested worktree or repository as a submodule link: %r %r"
                      % (run.stderr, links))


# `push` merges the named branches into the active one, pushes it, then deletes what the pushed commit holds; every
# refusal, conflict or failed push leaves branches, worktrees and local files where they are
def pause_push(c):
    with temp_dir() as t:
        PausePush(c, t).run()


class PausePush:
    def __init__(self, c, t):
        self.c = c
        self.t = t
        self.script = c.tools_dir() / "pause.sh"

    def push(self, cwd, names):
        return sh("bash %s push %s" % (q(self.script), names), cwd)

    def commit(self, cwd):
        return sh("bash %s commit" % q(self.script), cwd)

    def repo(self, name, tasks):
        """A clone `<name>` on dev with a worktree `<name>-<task>` per task, each holding one uncommitted file."""
        cmd = ("git init -q --bare {0}.git && git clone -q {0}.git {0} 2>/dev/null && cd {0} "
               "&& git checkout -q -b dev && printf '.env\\nnotes.txt\\ntarget/\\n' > .gitignore && echo one > f.txt "
               "&& git add . && git commit -qm init && git push -q -u origin dev").format(name)
        for task in tasks:
            cmd += " && git worktree add -q -b {1} ../{0}-{1} && echo {1} > ../{0}-{1}/{1}.txt".format(name, task)
        made = sh(cmd, self.t)
        if made.code != 0:
            raise RuntimeError("pause.sh test repository %s: %s" % (name, made.stderr))
        return self.t / name

    def state(self, cwd):
        return sh("git for-each-ref refs/heads; git ls-remote --heads origin; git worktree list; "
                  "git status --porcelain", cwd).stdout

    def expect(self, ok, what, run):
        if not ok:
            self.c.problem(self.script, "pause.sh push must %s: %d %r %r" % (what, run.code, run.stdout, run.stderr))

    def has(self, cwd, branch):
        return sh("git rev-parse -q --verify refs/heads/" + branch, cwd).code == 0

    def on_remote(self, cwd, branch):
        return bool(sh("git ls-remote origin refs/heads/" + branch, cwd).stdout)

    def synced(self, cwd):
        return sh('test "$(git rev-parse HEAD)" = "$(git ls-remote origin refs/heads/dev | cut -f1)"', cwd).code == 0

    def run(self):
        for case in (self.merges, self.conflict, self.remote_ahead, self.rejected, self.ignored, self.cleanup_failed,
                     self.unfinished, self.secrets, self.links, self.own_paths, self.submodule_links,
                     self.relative_links, self.old_secret, self.submodule_commits):
            case()

    def merges(self):
        t, push, expect, has, on_remote = self.t, self.push, self.expect, self.has, self.on_remote
        a = self.repo("a", ["t1", "t2", "t3", "t4", "t9"])
        sh("git push -q origin t1 && git push -q origin t3 && git clone -q -b t3 ../a.git ../other && cd ../other "
           "&& git commit -q --allow-empty -m extra && git push -q origin t3", a)
        sh('mkdir ../a-t1/target && echo o > ../a-t1/target/o && echo K=1 > ../a-t4/.env && ln -s "$PWD/f.txt" '
           "../a-t3/dep && git -C ../a-t2 add . && git -C ../a-t2 commit -qm t2 && git worktree remove ../a-t2 "
           "&& echo two >> f.txt && mkdir hooks && printf '#!/bin/sh\\nexit 1\\n' | tee hooks/pre-merge-commit "
           "hooks/commit-msg hooks/pre-commit >/dev/null && chmod +x hooks/* && git config core.hooksPath "
           '"$PWD/hooks" && echo hooks >> .git/info/exclude', a)
        run = push(a, "t1 t2 t3 t4")
        subjects = sh("git log --first-parent --merges --format=%s", a).stdout
        expect(run.code == 0 and self.synced(a) and len(lines_of(subjects)) == 4
               and all((a / f).is_file() for f in ("t1.txt", "t2.txt", "t3.txt", "t4.txt")),
               "merge every named branch with its uncommitted work, one merge commit each, and push, whatever the "
               "hooks say", run)
        merge = sh("git log -1 --merges --format=%h --grep=t1", a).stdout.strip()
        expect(any("t1" in line and merge in line for line in lines_of(run.stdout)),
               "print each branch with its merge commit", run)
        expect(all(not has(a, b) for b in ("t1", "t2", "t3", "t4")) and not (t / "a-t1").exists()
               and not (t / "a-t3").exists(),
               "delete the merged branches and their worktrees, build output and links into the main checkout included",
               run)
        expect((t / "a-t4/.env").is_file() and "a-t4" in run.stdout and ".env" in run.stdout,
               "keep and name a worktree folder that holds an ignored .env", run)
        expect(not on_remote(a, "t1") and on_remote(a, "t3") and not (a / "dep").exists(),
               "delete a remote copy only when the pushed commit holds it, and commit no link into the main checkout",
               run)
        expect(has(a, "t9") and (t / "a-t9").is_dir() and not (a / "t9.txt").exists()
               and "t9.txt" in sh("git status --porcelain", t / "a-t9").stdout
               and any("left local: t9" in line and "uncommitted" in line for line in lines_of(run.stdout)),
               "commit nothing in an unnamed worktree and name it with its uncommitted changes", run)
        run = push(a, "")
        expect(run.code == 1, "exit 1 with nothing left to do", run)
        sh("git branch late HEAD", a)
        run = push(a, "late")
        expect(run.code == 0 and not has(a, "late"), "clean up a branch that is already merged and pushed", run)
        run = push(a, "late t1")
        expect(run.code == 2 and "late" in run.stderr, "still refuse a deleted name no pause merged", run)
        run = push(a, "t1")
        expect(run.code == 0 and merge in run.stdout,
               "take a name an earlier push merged and deleted as done, with its merge commit", run)
        sh("git branch t1 HEAD", a)
        run = push(a, "t1")
        expect(run.code == 0 and merge in run.stdout and not has(a, "t1"),
               "print the merge commit of a merged branch that took the active branch in since", run)
        before = self.state(a)
        for bad in ("nope", "dev", "t9 --all"):
            run = push(a, bad)
            expect(run.code == 2 and self.state(a) == before,
                   "refuse a name that is no local branch or the active one", run)

    def conflict(self):
        t, push, expect, has = self.t, self.push, self.expect, self.has
        b = self.repo("b", ["t1", "t2"])
        sh("echo mine > ../b-t2/f.txt && echo main > f.txt", b)
        run = push(b, "t1 t2")
        expect(run.code == 3 and "t2" in run.stderr and "f.txt" in run.stderr and not self.synced(b) and has(b, "t1")
               and (t / "b-t1").is_dir() and (t / "b-t2").is_dir()
               and not sh("git status --porcelain; git rev-parse -q --verify MERGE_HEAD", b).stdout,
               "abort a conflict with exit 3 naming branch and files, pushing and deleting nothing", run)
        sh("git merge -q dev", t / "b-t2")
        before = self.state(b)
        run = push(b, "t1 t2")
        expect(run.code == 2 and self.state(b) == before,
               "refuse while a named worktree is in the middle of a merge", run)
        sh("echo both > f.txt && git add f.txt && git commit -q --no-edit", t / "b-t2")
        run = push(b, "t1 t2")
        expect(run.code == 0 and self.synced(b) and not has(b, "t1") and not has(b, "t2")
               and not (t / "b-t2").exists(), "carry on after the conflict is resolved in the worktree", run)

    def remote_ahead(self):
        d = self.repo("d", ["t1"])
        sh("git clone -q -b dev ../d.git ../ahead && cd ../ahead && git commit -q --allow-empty -m x && git push -q", d)
        before = self.state(d)
        run = self.push(d, "t1")
        self.expect(run.code == 2 and self.state(d) == before,
                    "refuse when the remote branch is ahead, changing nothing", run)

    def rejected(self):
        t, push, expect, has = self.t, self.push, self.expect, self.has
        e = self.repo("e", ["t1"])
        hook = t / "e.git/hooks/pre-receive"
        write(hook, "#!/bin/sh\nexit 1\n")
        sh("chmod +x e.git/hooks/pre-receive", t)
        run = push(e, "t1")
        expect(run.code == 4 and has(e, "t1") and (t / "e-t1").is_dir() and (e / "t1.txt").is_file(),
               "delete nothing and keep the local merge when the push is rejected", run)
        hook.unlink()
        merged = sh("git log -1 --merges --format=%h", e).stdout.strip()
        # the remote's hook stands in for a process that still writes in the worktree while the push runs
        write(t / "e.git/hooks/post-receive", "#!/bin/sh\necho late > %s\n" % q(t / "e-t1/late.txt"))
        sh("chmod +x e.git/hooks/post-receive", t)
        run = push(e, "t1")
        expect(run.code == 0 and self.synced(e) and has(e, "t1") and (t / "e-t1/late.txt").is_file()
               and "late.txt" in run.stdout and merged in run.stdout,
               "print the merge commit on a rerun too, and keep a worktree and its branch when a file was written "
               "there late", run)
        (t / "e.git/hooks/post-receive").unlink()
        run = push(e, "t1")
        expect(run.code == 0 and self.synced(e) and not has(e, "t1") and (e / "late.txt").is_file(),
               "take the late file along on the next run", run)

    def ignored(self):
        t = self.t
        g = self.repo("g", ["t1", "t2"])
        sh("echo team > ../g-t1/notes.txt && git -C ../g-t1 add -f notes.txt && git -C ../g-t1 commit -qm x "
           "&& echo private > notes.txt && mkdir ../g-t2/target && echo x > ../g-t2/target/x "
           "&& git -C ../g-t2 add -f target/x && git -C ../g-t2 commit -qm x && echo local > target", g)
        sh("echo target >> .git/info/exclude", g)
        for task, file, text in (("t1", "notes.txt", "private"), ("t2", "target", "local")):
            run = self.push(g, task)
            self.expect(run.code == 2 and file in run.stderr and read(g / file).strip() == text and self.has(g, task)
                        and (t / ("g-" + task)).is_dir(),
                        "refuse a merge that would write over an ignored file of the main checkout", run)

    def cleanup_failed(self):
        h = self.repo("h", ["t1"])
        write(self.t / "h.git/hooks/pre-receive",
              "#!/bin/sh\nwhile read old new ref; do case $new in *[!0]*) ;; *) exit 1 ;; esac; done\n")
        sh("chmod +x ../h.git/hooks/pre-receive && git push -q origin t1", h)
        run = self.push(h, "t1")
        self.expect(run.code == 5 and self.synced(h) and self.has(h, "t1"),
                    "exit 5 when the branch is pushed but a clean-up step failed", run)

    def unfinished(self):
        t, push, expect = self.t, self.push, self.expect
        k = self.repo("k", ["t1", "t2", "t9"])
        sh("git worktree add -q --detach ../k-loose && echo l > ../k-loose/l.txt && echo base > g.txt "
           "&& git add g.txt && git commit -qm g && for w in t1 t9; do echo $w > ../k-$w/g.txt "
           "&& git -C ../k-$w add . && git -C ../k-$w commit -qm $w; done; git -C ../k-t1 rebase dev; "
           "git -C ../k-t9 merge dev", k)
        before = self.state(k)
        run = push(k, "t1")
        expect(run.code == 2 and "t1" in run.stderr and self.state(k) == before,
               "refuse a branch whose rebase is in progress, changing nothing", run)
        marked = "git log -1 --format=%h; git rev-parse MERGE_HEAD; git status --porcelain"
        before = sh(marked, t / "k-t9").stdout
        run = push(k, "t2")
        expect(run.code == 0 and sh(marked, t / "k-t9").stdout == before and "left local: t9" in run.stdout
               and any("left local" in line and "k-loose" in line for line in lines_of(run.stdout)),
               "leave an unnamed worktree in the middle of a merge as it is, and name a detached one with changes", run)
        sh("echo more > more.txt", k)
        run = push(k, "")
        expect(run.code == 0 and "k-loose" in run.stdout,
               "name a detached worktree with changes when no branch is given", run)

    def secrets(self):
        m = self.repo("m", ["t1", "t2", "t3"])
        sh("echo K=1 > ../m-t1/.env && git -C ../m-t1 add -f . && git -C ../m-t1 commit -qm env "
           "&& git -C ../m-t1 rm -q --cached .env && git -C ../m-t1 commit -qm gone "
           "&& mkdir ../m-t2/café && echo k > ../m-t2/café/prod.pem "
           "&& echo K=some-long-value-to-keep-the-rename > ../m-t3/.env.example && git -C ../m-t3 add . "
           "&& git -C ../m-t3 commit -qm example && mv ../m-t3/.env.example ../m-t3/.env.local && git branch bare t1", m)
        before = self.state(m)
        for names, file in (("t1", ".env"), ("bare", ".env"), ("t2", "prod.pem"), ("t3", ".env.local")):
            run = self.push(m, names)
            self.expect(run.code == 2 and file in run.stderr and self.state(m) == before,
                        "refuse a secret file in a renamed or non-ASCII path or in an unpushed commit, changing "
                        "nothing", run)
        sh("git config --add ai-dev-team.pauseAllow café/prod.pem", m)
        run = self.push(m, "t2")
        self.expect(run.code == 0 and (m / "café/prod.pem").is_file(),
                    "let a file through that the repository's pauseAllow setting names", run)

    def links(self):
        t, push, expect = self.t, self.push, self.expect
        n = self.repo("n", ["t1", "t2"])
        sh('ln -s "$PWD/f.txt" ../n-t1/dep && ln -s "$PWD/f.txt" ../n-t2/dep', n)
        self.commit(n)
        sh("git worktree remove ../n-t2", n)
        before = self.state(n)
        run = push(n, "t2")
        expect(run.code == 2 and "dep" in run.stderr and self.state(n) == before,
               "refuse a branch without a worktree that holds a link into the main checkout", run)
        run = push(n, "t1")
        expect(run.code == 0 and (n / "t1.txt").is_file() and not (n / "dep").exists() and not (t / "n-t1").exists(),
               "take a link into the main checkout out of a branch that already committed it", run)

    def own_paths(self):
        t, push, expect, has = self.t, self.push, self.expect, self.has
        p = self.repo("p", ["t1", "t2", "t3"])
        sh("for w in t1 t2 t3; do echo own-$w > ../p-$w/dep-$w; done; "
           "cd ../p-t2 && mkdir dir && echo own > dir/x && cd ../p && for w in t1 t2 t3; do git -C ../p-$w add . "
           "&& git -C ../p-$w commit -qm own; done; for f in p-t1/dep-t1 p-t2/dir p-t3/dep-t3; do rm -r ../$f "
           '&& ln -s "$PWD/f.txt" ../$f; done; git -C ../p-t3 commit -qam link && echo more > ../p-t3/more.txt', p)

        def own(files):
            return all(not (p / f).is_symlink() and (p / f).is_file() and read(p / f).strip() == text
                       for f, text in files)

        run = push(p, "t1 t2")
        expect(run.code == 0 and self.synced(p) and all(not has(p, w) and not (t / ("p-" + w)).exists()
                                                       for w in ("t1", "t2"))
               and own([("dep-t1", "own-t1"), ("dir/x", "own")]),
               "keep what a branch committed itself at a path that is now a link into the main checkout", run)
        before = self.state(p)
        run = push(p, "t3")
        expect(run.code == 2 and "dep-t3" in run.stderr and self.state(p) == before,
               "refuse a committed link into the main checkout over a path the branch changed itself, changing nothing",
               run)
        sh("rm ../p-t3/dep-t3 && echo own-t3 > ../p-t3/dep-t3", p)
        run = push(p, "t3")
        expect(run.code == 0 and self.synced(p) and not has(p, "t3") and own([("dep-t3", "own-t3")]),
               "take the branch once the link is replaced as the refusal says", run)

    def submodule_links(self):
        t, push, expect, has = self.t, self.push, self.expect, self.has
        u = self.repo("u", [])
        sh("git init -q -b main ../ulib && git -C ../ulib commit -q --allow-empty -m l1 "
           "&& git config protocol.file.allow always "
           "&& git -c protocol.file.allow=always submodule --quiet add ../ulib lib && mkdir cfg && echo one > cfg/a "
           "&& git add . && git commit -qm base && git push -q && for w in t1 t2 t3; do git worktree add -q -b $w "
           "../u-$w && echo $w > ../u-$w/$w.txt; done; git -C ../u-t1 add . && git -C ../u-t1 commit -qm work "
           '&& rm -r ../u-t1/cfg ../u-t1/lib && ln -s "$PWD/cfg" "$PWD/lib" ../u-t1 '
           "&& git -C ../u-t1 add . && git -C ../u-t1 commit -qm links "
           "&& git -C ../ulib commit -q --allow-empty -m l2 && git -C lib pull -q origin main && echo two > cfg/a "
           "&& git commit -qam two && git -C ../u-t1 merge -q -s ours dev", u)

        def current():
            return sh('test "$(git show HEAD:cfg/a)" = two && test "$(git rev-parse HEAD:lib)" = '
                      '"$(git -C ../ulib rev-parse main)"', u).code == 0

        def gone(run, task):
            folder = t / ("u-" + task)
            return (not has(u, task) and (u / (task + ".txt")).is_file()
                    and (not folder.exists() or "kept folder %s" % folder in run.stdout))

        run = push(u, "t1")
        expect(run.code == 0 and self.synced(u) and current() and gone(run, "t1"),
               "keep the active branch's folder and submodule commit where a merged branch committed only a link to "
               "them", run)
        sh('rm -r ../u-t2/lib && ln -s "$PWD/lib" ../u-t2 && cd ../u-t3 '
           "&& git -c protocol.file.allow=always submodule --quiet update --init && echo edit > lib/edit.txt", u)
        run = push(u, "t2")
        expect(run.code == 0 and self.synced(u) and current() and gone(run, "t2"),
               "delete a branch whose worktree links a submodule into the main checkout", run)
        run = push(u, "t3")
        expect(run.code == 0 and has(u, "t3") and (t / "u-t3/lib/edit.txt").is_file() and "lib" in run.stdout,
               "keep a branch whose worktree has edits inside a submodule folder", run)

    def relative_links(self):
        push, expect, has = self.push, self.expect, self.has
        v = self.repo("v", [])
        sh("git init -q -b main ../vlib && git -C ../vlib commit -q --allow-empty -m l1 "
           "&& git -c protocol.file.allow=always submodule --quiet add ../vlib lib && mkdir -p cfg pkg/sub "
           "&& echo one > cfg/a && echo x > pkg/sub/x && git add . && git commit -qm base && git push -q "
           "&& echo .worktrees >> .git/info/exclude && ln -s . ../via && for w in t1 t3 t4; do git worktree add -q "
           "-b $w ../v-$w; done && git worktree add -q -b t2 .worktrees/t2", v)

        def mode(path):
            return sh("git ls-tree HEAD " + path, v).stdout[:6]

        def kept():
            return mode("lib") == "160000" and mode("cfg") == "040000" and mode("pkg/sub") == "040000"

        sh("cd ../v-t1 && rm -r lib cfg pkg/sub && ln -s ../v/lib lib && ln -s ../v/cfg cfg "
           "&& ln -s ../../v/pkg/sub pkg/sub && ln -s ../../v/node_modules pkg/dead "
           '&& ln -s "$PWD/../via/v/cfg" abs && ln -s pkg/new own1 && echo n > pkg/new', v)
        self.commit(v)
        run = push(v, "t1")
        expect(run.code == 0 and self.synced(v) and kept() and all(not mode(f) for f in ("pkg/dead", "abs"))
               and mode("own1") == "120000" and not has(v, "t1"),
               "leave out a link into the main checkout that is relative or goes through a linked folder, as an "
               "absolute one", run)
        sh("cd .worktrees/t2 && ln -s cfg/a own2 && ln -s ../cfg/a pkg/up && ln -s . top && ln -s ../../cfg main", v)
        run = push(v, "t2")
        expect(run.code == 0 and self.synced(v) and kept()
               and all(mode(f) == "120000" for f in ("own2", "pkg/up", "top")) and not mode("main")
               and not has(v, "t2"),
               "keep a link that stays inside its own worktree, one nested in the main checkout included", run)
        sh("ln -s ../v/cfg ../v-t3/out && ln -s ../cfg/a ../v-t4/pkg/in && for w in t3 t4; do git -C ../v-$w add . "
           "&& git -C ../v-$w commit -qm $w; rm -rf ../v-$w; done; git worktree prune", v)
        before = self.state(v)
        run = push(v, "t3")
        expect(run.code == 2 and "out" in run.stderr and self.state(v) == before,
               "refuse a relative link into the main checkout on a branch without a worktree, changing nothing", run)
        run = push(v, "t4")
        expect(run.code == 0 and self.synced(v) and mode("pkg/in") == "120000" and not has(v, "t4"),
               "take a branch without a worktree whose link stays inside the repository", run)

    def old_secret(self):
        push, expect = self.push, self.expect
        o = self.repo("o", ["t1"])
        sh("cd ../o-t1 && echo K=1 > .env && git add -f .env && git commit -qm env && git push -q origin t1:old "
           "&& git rm -q .env && git commit -qm gone && git -C ../o.git update-ref -d refs/heads/old", o)
        before = self.state(o)
        run = push(o, "t1")
        expect(run.code == 2 and ".env" in run.stderr and "rewrite" in run.stderr and self.state(o) == before,
               "refuse a secret commit that only a deleted remote branch held, and say the commits must be rewritten",
               run)
        sh("git push -q origin t1~1:refs/heads/old && git update-ref -d refs/remotes/origin/old", o)
        run = push(o, "t1")
        expect(run.code == 0 and self.synced(o) and not self.has(o, "t1"),
               "not refuse for a commit that a branch on the remote holds", run)

    def submodule_commits(self):
        t, push, expect, has, synced = self.t, self.push, self.expect, self.has, self.synced
        s = self.repo("s", [])
        sh("git init -q -b main ../lib && git -C ../lib commit -q --allow-empty -m l1 "
           "&& git config protocol.file.allow always "
           "&& git -c protocol.file.allow=always submodule --quiet add ../lib lib && git commit -qm lib && git push -q "
           "&& for w in t1 t2 t3; do git worktree add -q -b $w ../s-$w "
           "&& git -C ../s-$w -c protocol.file.allow=always submodule --quiet update --init; done "
           "&& git -C ../lib commit -q --allow-empty -m l2 && git -C ../s-t1/lib fetch -q "
           "&& git -C ../s-t1/lib checkout -q origin/main && echo t2 > ../s-t2/f.txt && echo main > f.txt", s)

        def bumped():
            return sh('test "$(git rev-parse HEAD:lib)" = "$(git -C ../lib rev-parse main)"', s).code == 0

        run = push(s, "t1 t2")
        merged = bumped()
        sh("git merge -q dev; echo both > f.txt && git add f.txt && git commit -q --no-edit", t / "s-t2")
        rerun = push(s, "t1 t2")
        expect(run.code == 3 and merged and rerun.code == 0 and bumped() and synced(s) and not has(s, "t2"),
               "keep a merged submodule commit on the rerun after a conflict, and still delete the branch", rerun)
        sh("echo record > r.txt", s)
        run = push(s, "")
        expect(run.code == 0 and bumped() and synced(s) and "lib" in run.stderr,
               "keep a merged submodule commit on the next push and name the folder that is behind", run)
        sh("echo record2 > r2.txt", s)
        run = self.commit(s)
        expect(run.code == 0 and (s / "lib/.git").exists() and bumped() and "lib" in run.stderr,
               "leave a merged submodule commit to a later `commit` too, which names the folder that is behind", run)
        sh("git -C ../s-t3/lib fetch -q && git -C ../s-t3/lib checkout -q origin/main "
           "&& git -C ../s-t3/lib commit -q --allow-empty -m unpushed && git -C ../s-t3/lib tag local", s)
        before = self.state(s)
        run = push(s, "t3")
        expect(run.code == 2 and "lib" in run.stderr and self.state(s) == before,
               "refuse a submodule commit that is on no remote of the submodule", run)
        sh("git -C ../s-t3/lib push -q origin local && git -C lib fetch -q origin tag local", s)
        run = push(s, "t3")
        expect(run.code == 0 and synced(s), "take a submodule commit that only a tag on its remote holds", run)
        # commits of others that no remote-tracking branch of the submodule holds
        for fetch in (
            "git -C ../lib tag rel && git -C lib fetch -q origin tag rel",
            "git -C ../lib update-ref refs/pull/1/head HEAD && git -C lib fetch -q --depth=1 origin refs/pull/1/head",
        ):
            sh("git -C ../lib checkout -q --detach && git -C ../lib commit -q --allow-empty -m far && %s "
               "&& git -C lib checkout -q FETCH_HEAD" % fetch, s)
            run = push(s, "")
            expect(run.code == 0 and synced(s) and "submodule" in run.stderr
                   and sh('test "$(git rev-parse HEAD:lib)" = "$(git -C ../lib rev-parse HEAD)"', s).code == 0,
                   "warn and go on for a submodule commit fetched by a tag or by id, which it cannot prove unpushed",
                   run)


# review-coverage lists only the task's files: team files committed meanwhile and files outside the given
# `-- <task files>` stay out; tracked-media --fix removes a non-ASCII name from the index
def review_coverage(c):
    rule_checks = c.tools_dir() / "rule-checks.sh"
    rc = q(rule_checks)
    with temp_dir() as t:
        sh("git init -q && mkdir -p src .ai-dev-team && echo a > src/a.ts && echo n > .ai-dev-team/b.md "
           "&& git add -A && git commit -qm init && bash %s task-base T1 && echo b >> src/a.ts && echo c > src/c.ts "
           "&& echo m >> .ai-dev-team/b.md && git add .ai-dev-team/b.md && git commit -qm team" % rc, t)
        write(t / "rev.md", "## Files read\n| File | Status |\n|---|---|\n| src/a.ts | read |\n")
        whole = sh("bash %s review-coverage T1 rev.md" % rc, t)
        scoped = sh("bash %s review-coverage T1 rev.md -- src/a.ts" % rc, t)
        if ".ai-dev-team" in whole.stdout or "src/c.ts" not in whole.stdout or scoped.code != 0:
            c.problem(rule_checks,
                      "review-coverage must list only the task's files: %r %r" % (whole.stdout, scoped.stdout))
        rest = "## Files read\n| File | Status |\n|---|---|\n| src/c.ts | %s |\n"
        write(t / ".ai-dev-team/web.md", rest % "read")
        write(t / ".ai-dev-team/part.md", rest % "part")
        sh("mv rev.md .ai-dev-team", t)
        for args, expected in (("rev.md web.md", 0), ("web.md rev.md", 0), ("web.md", 1), ("rev.md part.md", 1),
                               ("part.md web.md -- src/c.ts", 0), ("rev.md none.md", 64), ("-- src/a.ts", 64)):
            args = re.sub(r"(\w+\.md)", r".ai-dev-team/\1", args)
            got = sh("bash %s review-coverage T1 %s" % (rc, args), t)
            if got.code != expected:
                c.problem(rule_checks, "review-coverage T1 %s should exit %d, got %d: %r"
                          % (args, expected, got.code, got.stdout))
        sh("echo x > '.ai-dev-team/ảnh.png' && git add -f .ai-dev-team", t)
        fixed = sh("bash %s tracked-media --fix" % rc, t)
        if fixed.code != 0 or ".png" in sh("git ls-files .ai-dev-team", t).stdout:
            c.problem(rule_checks,
                      "tracked-media --fix must untrack a non-ASCII name: %r %r" % (fixed.stdout, fixed.stderr))


# run-heavy.sh: the slot cap is machine-wide, so slots another project holds beyond the caller's own count
def run_heavy(c):
    if os.name != "posix":
        return
    import fcntl

    script = c.tools_dir() / "run-heavy.sh"
    with temp_dir() as tmp:
        env = {"AI_DEV_TEAM_LOCK": str(tmp / "d.lock"), "AI_DEV_TEAM_MIN_DISK_GB": "999999",
               "AI_DEV_TEAM_DISK_WAIT": "0"}
        run = bash(script, "true", env=env, cwd=tmp, timeout=60)
        if run.code != 76 or "BLOCKED" not in run.stderr:
            c.problem(script, "run-heavy.sh must refuse to start on a full disk with exit 76: %d %r"
                      % (run.code, run.stderr))
        if found("flock") is None:
            return
        lock = tmp / "h.lock"
        try:
            with open("%s.2" % lock, "wb") as holder:
                fcntl.flock(holder, fcntl.LOCK_EX)
                env = {"AI_DEV_TEAM_LOCK": str(lock), "AI_DEV_TEAM_SLOTS": "1", "AI_DEV_TEAM_LOCK_WAIT": "2",
                       "AI_DEV_TEAM_MIN_DISK_GB": "0"}
                run = bash(script, "true", env=env, cwd=tmp, timeout=60)
                if run.code != 75 or "slot 2/1" not in run.stderr:
                    c.problem(script, "run-heavy.sh must count slots held beyond its own: %d %r"
                              % (run.code, run.stderr))
        except OSError:
            return


def reference_scripts(c, suffix):
    return sorted(p for p in walk(c.skills()) if p.suffix == suffix and p.parent.name == "references")


def found(name):
    """The program's path from PATH, None when there is none."""
    try:
        return program(name)
    except FileNotFoundError:
        return None


def file_url(path):
    return "file://" + quote(str(path))


# team tools: every script parses; overflow-check catches clipped text and touch targets below the fold
def team_tools(c):
    node = found("node")
    if node is None:
        return
    # a Workflow script: an async function body with top-level await and return
    body = ("const AsyncFunction = (async () => {}).constructor; new AsyncFunction('args', 'agent', 'pipeline', "
            "'parallel', 'log', require('fs').readFileSync(process.argv[1], 'utf8').replace(/^export const meta/m, "
            "'const meta'))")
    for script in reference_scripts(c, ".mjs") + reference_scripts(c, ".js"):
        flags = ["--check"] if script.suffix == ".mjs" else ["-e", body]
        got = output([node] + flags + [script], timeout=60)
        if got.code != 0:
            c.problem(script, "does not parse: %s" % got.stderr.strip()[:300])
    with temp_dir() as tmp:
        overflow_check(c, node, tmp)


def overflow_check(c, node, tmp):
    overflow = c.tools_dir() / "overflow-check.mjs"
    head = ('<!doctype html><meta name="viewport" content="width=device-width">'
            '<body style="margin:0;font:16px sans-serif">')
    bad = head + "".join((
        '<div id="nowrap" style="width:200px;overflow:hidden"><span style="white-space:nowrap">A very long label '
        'that never fits in two hundred pixels</span></div>',
        '<div id="card" style="height:40px;overflow:hidden;width:300px"><p style="margin:0">Card text that runs over '
        'several lines so the card cuts off the rest of it at the bottom edge.</p></div>',
        '<div id="wrapped" style="width:200px;height:40px;overflow:hidden;text-overflow:ellipsis">Wrapping text with '
        'an ellipsis that never shows because it wraps and is cut at the bottom instead.</div>',
        '<div style="height:1200px"></div><button id="tiny" style="width:20px;height:20px;padding:0;'
        'margin-left:100px">x</button>',
    ))
    good = head + "".join((
        '<div style="width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">A very long label '
        'truncated with an ellipsis the right way</div>',
        '<p style="width:200px;margin:0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;'
        'overflow:hidden">Clamped text over many lines that goes on and on and on and on and on and on.</p>',
        '<div style="width:300px;overflow:hidden"><div style="display:flex;width:900px"><div style="width:300px">'
        'Slide one</div><div style="width:300px">Slide two</div></div></div>',
        '<a href="#main" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;'
        'clip:rect(0,0,0,0);white-space:nowrap;border:0">Skip to content</a>',
        '<span style="position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);'
        'white-space:nowrap">Screen reader only label</span>',
        '<div style="height:1200px"></div><button style="width:48px;height:48px;margin-left:100px">ok</button>',
    ))
    bad_path, good_path = tmp / "bad.html", tmp / "good.html"
    write(bad_path, bad)
    write(good_path, good)
    bad_url, good_url = file_url(bad_path), file_url(good_path)
    got = output([node, overflow, "--widths", "360", "--scale", "1", "--touch", "44", "--verbose", bad_url, good_url],
                 cwd=tmp, timeout=180)
    # exit 2: Playwright is not installed on this machine, nothing to test
    if got.code == 2:
        return
    lines = lines_of(got.stdout)
    bad_lines = [line for line in lines if bad_url in line]
    for needle in ("clipped-horizontally div#nowrap", "clipped-vertically div#card",
                   "clipped-vertically div#wrapped", "touch-target-under-44px button#tiny"):
        if not any(needle in line for line in bad_lines):
            c.problem(overflow, "overflow-check must report %r: %d %r %r"
                      % (needle, got.code, got.stdout[-600:], got.stderr[-300:]))
    if got.code != 1 or any(good_url in line and " ok " not in line for line in lines):
        c.problem(overflow, "overflow-check must pass ellipsis, line-clamp, hidden slides and a big target below the "
                            "fold, and exit 1 for the bad page: %d %r" % (got.code, got.stdout[-600:]))
