"""BASE-6 on the plugin itself, through the shipped `rule-checks.sh comments`; its `[other]` lines are the
reviewer's to rule on, not failures."""
from common import lines_of, output, temp_dir

CODE_EXT = (".py", ".sh", ".tsx", ".ts", ".ps1", ".mjs", ".js")
# files whose pattern lists and test cases quote history words inside string literals
QUOTES_PATTERNS = ("tools/team_tool/guard", "tools/team_tool/snippets", "tools/tests/", "tools/check_plugin")


def git(root, *args):
    return output(["git", "-C", root] + list(args)).stdout


def is_code(root, rel):
    path = root / rel
    if not path.is_file():
        return False
    if rel.endswith(CODE_EXT):
        return True
    try:
        with open(path, "rb") as handle:
            return handle.read(2) == b"#!"
    except OSError:
        return False


def quoted(hit):
    """A hit inside a string literal of a file that quotes the pattern words (`path:line: text`)."""
    path = hit.split(":", 1)[0]
    text = hit.partition(": ")[2]
    if "] " in text:
        text = text.partition("] ")[2]
    code = text.split("#", 1)[0]
    return path.startswith(QUOTES_PATTERNS) and ('"' in code or "'" in code)


def scan_works(c, rule_checks):
    """rule-checks.sh prints ok whatever becomes of the tool behind it, so a planted comment has to be reported."""
    with temp_dir() as tmp:
        (tmp / "probe.sh").write_bytes(b"#!/bin/sh\n" + b"# previously " + b"this called the old helper\n")
        res = output(["bash", rule_checks, "comments", "--", "probe.sh"], cwd=tmp)
    if "BASE-6 probe.sh:2: [history]" in res.stdout:
        return True
    scan_failed(c, rule_checks, res)
    return False


def scan_failed(c, rule_checks, res):
    last = (lines_of(res.stderr) or [""])[-1]
    c.problem(rule_checks, "BASE-6: the comments check failed: exit %d %r" % (res.code, last))


def check(c):
    root = c.root
    rule_checks = c.tools_dir() / "rule-checks.sh"
    changed = lines_of(git(root, "diff", "--name-only", "HEAD"))
    changed += lines_of(git(root, "ls-files", "--others", "--exclude-standard"))
    code = [f for f in changed if is_code(root, f)]
    if not code or not scan_works(c, rule_checks):
        return
    res = output(["bash", rule_checks, "comments", "--"] + code, cwd=root)
    hits = [h for h in lines_of(res.stdout)
            if h.startswith("BASE-6 ") and ": [other] " not in h and ": [" in h and not quoted(h[len("BASE-6 "):])]
    if hits:
        c.problem(rule_checks, "BASE-6: comments that tell history or restate the code added to the plugin's code "
                               "(before commit):\n%s" % "\n".join(hits))
    elif res.stderr.strip() or (res.code != 0 and "BASE-6 " not in res.stdout):
        scan_failed(c, rule_checks, res)
