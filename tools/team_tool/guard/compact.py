"""The context size at which Claude Code compacts a conversation, and the hand-over point derived from it (COST-16).

Claude Code names the limit nowhere: it is what Claude Code is told (variables, settings), else the newest automatic
compaction recorded on this machine, else the documented default (https://code.claude.com/docs/en/model-config).
"""
import zlib
from posixpath import dirname

from . import rt
from .rt import Fail, Re

# Notes and hand-back of 95 % of 325 agents asked to hand over took under 32k tokens, and the turn that passes the
# point adds up to 8k (90 %) before a hook sees it.
HAND_OVER_ROOM = 40_000
# The real work begins under 200k for 90 % of 851 developers (first project edit) and 96 % of 184 leaders (first team
# spawn), and half of those developers then needed 53k more: an earlier point would end a task before it is done.
FIRST_POINT = 250_000
# What a leader may read between the skill load and its first brief: hand-off.md §2 asks for ~30k. Of 181 real sessions
# half stayed under 42k, a tenth passed 72k.
START_ROOM = 40_000
# documented: a 400K window compacts at about 367K, a 1M window at about 967K
MARGIN = 33_000
TUNED = 400_000
SMALLEST = 100_000
LARGE = 1_000_000
SMALL = 200_000

NATIVE_1M = Re(
    r"claude-(?:fable-|sonnet-(?:[5-9]|\d\d)(?!\d)|haiku-(?:5-(?:[5-9]|\d\d)(?!\d)|[6-9]|\d\d(?!\d))"
    r"|opus-(?:4-(?:[7-9]|\d\d)(?!\d)|[5-9]|\d\d(?!\d)))")
# these compact before their context limit too, without the 1M window
AT_200K = Re(r"claude-(?:sonnet|opus)-4-6(?!\d)")
CANONICAL = Re(r"claude-[a-z]+-\d{1,2}(?:-\d{1,2})?(?!\d)")
SIZE = Re(r"\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*")
VERSION = Re(rb'"version":\s?"([^"]+)"')

MANAGED = (
    "/etc/claude-code/managed-settings.json", "/Library/Application Support/ClaudeCode/managed-settings.json",
    "C:/Program Files/ClaudeCode/managed-settings.json")

RECORD_PREFIX = "ai-dev-team-compact-"
RECORD_AGE = 15 * 60
RECORD_FILES = 12
RECORD_TAIL = 8 << 20
# idle compaction runs after about an hour of silence and is recorded with the same trigger
IDLE = 45 * 60


def _dict(value):
    return value if isinstance(value, dict) else {}


def _on(name):
    return (rt.env(name) or "").strip().lower() in ("1", "true", "yes", "on")


def _canonical(model):
    found = CANONICAL.search(model)
    return found[0] if found else model.partition("[")[0]


def _told_size(text):
    """The tokens a variable such as `200000`, `200k` or `1M` gives, or None."""
    found = SIZE.fullmatch(text or "")
    if not found:
        return None
    try:
        size = rt.py_int(float(found[1]) * {"": 1, "k": 1_000, "m": LARGE}[found[2].lower()])
    except Fail:
        return None
    return max(size, SMALLEST) if size else None


def _settings(project):
    """The settings files that exist and can be read, the one that decides first."""
    home = rt.env_path("CLAUDE_CONFIG_DIR") or rt.join(rt.expanduser("~"), ".claude")
    files = MANAGED + tuple(rt.join(project, ".claude", name) for name in (
        "settings.local.json", "settings.json") if project) + (rt.join(home, "settings.json"),)
    found = []
    for path in files:
        try:
            value = rt.loads(rt.read_text(path))
        except Fail:
            continue
        if isinstance(value, dict):
            found.append((path, value))
    return found


def _set_window(model, settings):
    """The window the settings give `model`, or None: none is set, or the deciding file says `auto`."""
    for _, value in settings:
        entries = _dict(value.get("modelSettings"))
        for size in (_dict(entries.get(model)).get("autoCompactWindow"), value.get("autoCompactWindow")):
            if size == "auto":
                return None
            if isinstance(size, int) and not isinstance(size, bool) and size >= SMALLEST:
                return size
    return None


def _switched_off(settings):
    if _on("DISABLE_AUTO_COMPACT") or _on("DISABLE_COMPACT"):
        return True
    return next((value["autoCompactEnabled"] is False for _, value in settings if "autoCompactEnabled" in value), False)


def _replies_before(tail, end):
    """The assistant entries with their token use before `end` in a transcript's tail, the newest first."""
    at = tail.rfind(b'"usage"', 0, end)
    while at >= 0:
        start = tail.rfind(b"\n", 0, at) + 1
        try:
            entry = rt.loads_bytes(tail[start:tail.find(b"\n", at)])
        except Fail:
            entry = None
        message = _dict(_dict(entry).get("message"))
        if message.get("usage") and message.get("role") == "assistant" and message.get("model") != "<synthetic>":
            yield entry, message
        at = tail.rfind(b'"usage"', 0, start)


def _seconds(entry):
    try:
        return rt.ts(entry.get("timestamp"))
    except (Fail, ValueError, TypeError, AttributeError):
        return None


def _newest_record(tail, model, version, since):
    """The size of the newest compaction in a transcript's tail that tells the limit of `model`, or None."""
    at = tail.rfind(b'"compactMetadata"')
    while at >= 0:
        start = tail.rfind(b"\n", 0, at) + 1
        end = tail.find(b"\n", at)
        try:
            entry = _dict(rt.loads_bytes(tail[start:end if end >= 0 else len(tail)]))
        except Fail:
            entry = {}
        told, when = _dict(entry.get("compactMetadata")), _seconds(entry)
        size = told.get("preTokens")
        if told.get("trigger") == "auto" and isinstance(size, int) and size > 0 and when is not None:
            if when < since:
                return None
            reply, message = next(_replies_before(tail, start), ({}, {}))
            last = _seconds(reply)
            if (last is not None and when - last < IDLE and _canonical(str(message.get("model"))) == model
                    and version in (None, entry.get("version"))):
                return when, size
        at = tail.rfind(b'"compactMetadata"', 0, start)
    return None


def _transcripts(folder):
    try:
        return [rt.join(folder, name) for name in rt.listdir(folder) if name.endswith(".jsonl")]
    except Fail:
        return []


def _recorded(model, leader, log, settings):
    """The size at which Claude Code last compacted `model` by itself: in this agent, else in a main session of this
    project, else of this machine. Only by the running version and since the last change of a settings file, as both
    can move the limit. An agent can have a window of its own, so its record counts for no other conversation."""
    if not model or not leader:
        return None
    try:
        versions = VERSION.findall(rt.read_tail(log, 262_144))
    except Fail:
        versions = []
    version = versions[-1].decode("utf-8", "replace") if versions else None
    since = max([_changed(path) for path, _ in settings], default=0)
    if log != leader:
        try:
            own = _newest_record(rt.read_tail(log, RECORD_TAIL), model, version, since)
        except Fail:
            own = None
        if own:
            return own[1]
    project = dirname(leader)
    cache = rt.join(rt.gettempdir(), "%s%s-%08x" % (
        RECORD_PREFIX, "".join(c if c.isalnum() else "-" for c in model)[:60], zlib.crc32(project.encode("utf-8"))))
    try:
        if 0 <= rt.now() - rt.getmtime(cache) < RECORD_AGE:
            size = rt.loads(rt.read_text(cache))
            if size is None or isinstance(size, int) and not isinstance(size, bool) and size > 0:
                return size
    except Fail:
        pass
    projects = dirname(project)
    try:
        others = [rt.join(projects, name) for name in rt.listdir(projects) if rt.join(projects, name) != project]
    except Fail:
        others = []
    size = None
    for paths in ([leader] + _transcripts(project), [path for folder in others for path in _transcripts(folder)]):
        found = []
        for path in sorted(set(paths), key=_changed, reverse=True)[:RECORD_FILES]:
            if _changed(path) < since:
                break
            try:
                found.append(_newest_record(rt.read_tail(path, RECORD_TAIL), model, version, since))
            except Fail:
                continue
        found = [one for one in found if one]
        if found:
            size = max(found)[1]
            break
    try:
        rt.write_text(cache, rt.dumps(size))
    except Fail:
        pass
    return size


def _changed(path):
    try:
        return rt.getmtime(path)
    except Fail:
        return 0


def compact_limit(model, window, project, leader, log):
    """The tokens of context at which Claude Code compacts a conversation on `model`; without automatic compaction the
    model's context window, where the conversation stops. `window`: that window as the hook input gives it, or None."""
    native = not model or bool(NATIVE_1M.search(model))
    held_at_200k = _on("CLAUDE_CODE_DISABLE_1M_CONTEXT")
    if not isinstance(window, int) or isinstance(window, bool) or window <= 0:
        window = LARGE if not held_at_200k and (native or "[1m]" in model.lower()) else SMALL
    compacts_early = window <= SMALL and bool(native and held_at_200k or AT_200K.search(model))
    native = native and window >= LARGE
    name = _canonical(model)
    settings = _settings(project)
    if _switched_off(settings):
        return window
    told = _told_size(rt.env("CLAUDE_CODE_AUTO_COMPACT_WINDOW")) or _set_window(name, settings)
    share = SIZE.fullmatch(rt.env("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE") or "")
    share = float(share[1]) if share and not share[2] and 1 <= float(share[1]) <= 100 else None
    if not told and not native and not compacts_early:
        share = None
    if not told and not share:
        seen = _recorded(name, leader, log, settings)
        if seen and seen <= window:
            return seen
    size = min(told or (TUNED if native and not share else window), window)
    return min(size - MARGIN, int(size * share / 100)) if share else size - MARGIN


def hand_over_at(model, window, project, leader, log):
    """The context size at which a conversation hands over: the room for it before the compact limit. None where that
    is under `FIRST_POINT` (a 200K window): there the conversation goes on through its compactions. Without automatic
    compaction it would stop, so there an early point counts too, once it leaves two such rooms to work in."""
    at = compact_limit(model, window, project, leader, log) - HAND_OVER_ROOM
    least = 2 * HAND_OVER_ROOM if _switched_off(_settings(project)) else FIRST_POINT
    return at if at >= least else None
