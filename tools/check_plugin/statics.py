"""Fixed contracts: the manifests, the hooks, the Windows scripts, pause and continue, the tool's Python sources."""
import ast
import importlib.util
import json
import os
import re
import sys
import sysconfig

from common import lines_of, output, read, walk

SKIPPED = {".git", ".ai-dev-team", "node_modules", "__pycache__"}
OLDEST = (3, 9)
WINDOWS_ONLY = {"_winapi", "msvcrt", "winreg"}
# importing runs module level code only: no command of the tool is started; what a module writes may lack its line end
LOAD = """
import importlib, sys
sys.path.insert(0, sys.argv[1])
for name in sys.argv[2:]:
    try:
        importlib.import_module(name)
    except BaseException as error:
        print("\\nLOAD %s: %s: %s" % (name, type(error).__name__, " ".join(str(error).split())))
"""


def strict_constant(text):
    raise ValueError("%s is not JSON" % text)


def load_json(c, path):
    try:
        return json.loads(read(path), parse_constant=strict_constant)
    except ValueError as error:
        c.problem(path, "not valid JSON: %s" % error)
        return None


def field(value, key):
    """value[key] of an object or a list, None for anything else."""
    if isinstance(value, dict):
        return value.get(key)
    if isinstance(value, list) and isinstance(key, int) and key < len(value):
        return value[key]
    return None


def keeps(c, path, names, message):
    text = read(path)
    if not all(n in text for n in names):
        c.problem(path, message)


def hangup_prefix(root):
    """The guard's hang-up state-file prefix, read from its source under tools/team_tool/guard."""
    for path in sorted(walk(root / "tools" / "team_tool" / "guard")):
        found = re.search(r"""(?m)^HANGUP_PREFIX\s*=\s*["']([^"'\n]+)["']""", read(path))
        if found:
            return found.group(1)
    return None


def python_files(root):
    out = []
    for base, folders, names in os.walk(str(root)):
        folders[:] = [f for f in folders if f not in SKIPPED]
        out.extend(root.__class__(base) / n for n in names if n.endswith(".py"))
    return sorted(out)


def standard(name):
    """Whether a top-level module comes with Python."""
    if name in getattr(sys, "stdlib_module_names", ()) or name in sys.builtin_module_names or name in WINDOWS_ONLY:
        return True
    if hasattr(sys, "stdlib_module_names"):
        return False
    spec = importlib.util.find_spec(name)
    origin = (spec and spec.origin) or ""
    paths = sysconfig.get_paths()
    folders = (paths["stdlib"], paths["platstdlib"], os.path.join(sys.base_prefix, "DLLs"))
    return origin in ("built-in", "frozen") or (
        "-packages" not in origin and origin.startswith(tuple(f + os.sep for f in folders)))


def imported(tree):
    """(line, top-level module) of every absolute import."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.lineno, node.module.split(".")[0]


def check_loads(c):
    """Every module of the tool imports in a fresh isolated interpreter."""
    tools = c.root / "tools"
    modules = []
    for path in sorted(walk(tools / "team_tool")):
        if path.suffix == ".py":
            parts = list(path.relative_to(tools).with_suffix("").parts)
            modules.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    res = output([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", LOAD, tools] + modules, timeout=60)
    for line in lines_of(res.stdout):
        if line.startswith("LOAD "):
            name, _, error = line[len("LOAD "):].partition(": ")
            c.problem(tools / "team_tool", "module %s does not load: %s" % (name, error))
    if res.code != 0:
        last = (lines_of(res.stderr) or [""])[-1]
        c.problem(tools / "team_tool", "the load check did not run: exit %d %s" % (res.code, last))


def check_python(c):
    """Every .py file parses as Python 3.9 grammar; the tool imports the standard library and itself only."""
    tool = c.root / "tools" / "team_tool"
    entry = c.root / "tools" / "tool.py"
    for path in (entry, tool / "__init__.py"):
        if not path.is_file():
            c.problem(path, "the tool's source is missing")
    for path in python_files(c.root):
        try:
            tree = ast.parse(path.read_bytes(), feature_version=OLDEST)
        except (OSError, ValueError, SyntaxError) as error:
            line = getattr(error, "lineno", None)
            c.problem(path, "does not parse as Python 3.9%s: %s"
                      % (" (line %d)" % line if line else "", getattr(error, "msg", error)))
            continue
        if path != entry and tool not in path.parents:
            continue
        for line, name in sorted(set(imported(tree))):
            if name != "team_tool" and not standard(name):
                c.problem(path, "line %d imports %s, which is not in the standard library" % (line, name))


def check(c):
    root = c.root
    hooks = root / "hooks"

    # the plugin manifests
    manifest = root / ".claude-plugin" / "plugin.json"
    v = load_json(c, manifest)
    if v is not None:
        version = field(v, "version")
        ok = isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
        if field(v, "name") != "ai-dev-team" or not ok:
            c.problem(manifest, "needs name ai-dev-team and a MAJOR.MINOR.PATCH version")
    market = root / ".claude-plugin" / "marketplace.json"
    v = load_json(c, market)
    if v is not None:
        plugins = field(v, "plugins")
        if not (isinstance(plugins, list) and any(field(p, "name") == "ai-dev-team" for p in plugins)):
            c.problem(market, "the marketplace must list the ai-dev-team plugin")

    check_python(c)
    check_loads(c)

    # the hooks: one module, and a guard matcher that reaches Read, Grep and Glob
    hooks_json = hooks / "hooks.json"
    entry = hooks / "register.tsx"
    v = load_json(c, hooks_json)
    if v is not None:
        if field(v, "modules") != ["./register.tsx"]:
            c.problem(entry, "hooks.json must list the one hooks module ./register.tsx under modules")
        matcher = field(field(field(field(v, "hooks"), "PreToolUse"), 0), "matcher")
        names = matcher.split("|") if isinstance(matcher, str) else []
        if not all(n in names for n in ("Read", "Grep", "Glob")):
            c.problem(hooks_json, "the guard's PreToolUse matcher must include Read, Grep and Glob")
    entry_src = read(entry)
    entry_names = (
        "registerHangUp(on)",
        "registerAccounts(on)",
        "registerWatchdog(on)",
        "hangUpStart($)",
        "accountsStart($)",
        "watchdogStart($)",
        "'turn.step'",
        "accountsStep($, e)",
        "watchdogStep()",
        "classic.StopFailure",
        "watchdogStopFailure(",
    )
    if not all(n in entry_src for n in entry_names) or "accountsStopFailure" in entry_src:
        c.problem(entry, "register.tsx must register the hang-up label, the accounts module and the watchdog, run their "
                         "starts, and own the one turn.step and StopFailure hook that feeds both")
    label = hooks / "hang-up-mode.tsx"
    label_src = read(label)
    prefix = hangup_prefix(root)
    needed = (".local/state/ai-dev-team", "'SessionMode'", "active:", "handoff:")
    if prefix is None or prefix not in label_src or not all(n in label_src for n in needed):
        c.problem(label, "hang-up: the footer label must read the guard's state file (folder, prefix, active / handoff) "
                         "and draw on SessionMode")
    accounts = hooks / "accounts.tsx"
    accounts_src = read(accounts)
    for name in ("'StatusLine'", "loadColor", "fetchUsage", "resetClock", "accountsStep", "quotaResetAt",
                 "await next(e)", "accountsStart", "registerAccounts", "'ai-dev-team:account'", "session.measure",
                 "AI_DEV_TEAM_SWITCH"):
        if name not in accounts_src:
            c.problem(accounts, "accounts module must carry %s" % name)

    # the Windows scripts keep the steps the shell launcher and installer have
    ps1 = ("auth login", "Junction", "HardLink", "$Mark", "--resume", "tool.py", "'rename'",
           "Invoke-Names settle", "AI_DEV_TEAM_GLOBAL", "Update-Plugin 180", "$resumeFile",
           "AI_DEV_TEAM_RESTART_DELAY", "watch-limit", "$limiter")
    install = ("plugin install $Plugin --scope user", "ai-dev-team.ps1", "'User'", "-Uninstall")
    for path, names in ((root / "scripts" / "ai-dev-team.ps1", ps1), (root / "install.ps1", install)):
        keeps(c, path, names, "Windows script must keep %r" % (names,))

    # pause and continue keep the paused-run contract
    skills = c.skills()
    pause = ("pause.sh commit", "pause.sh push", "--commit", "--push", "## Paused", "resume:", "merged unfinished:")
    resumed = ("## Paused", "resume:", "ai-dev-team:dev-team", "merged unfinished:")
    leader = ("## Paused", "merged unfinished:")
    for skill, names in (("pause", pause), ("continue", resumed), ("dev-team", leader)):
        keeps(c, skills / skill / "SKILL.md", names, "must keep %r" % (names,))
