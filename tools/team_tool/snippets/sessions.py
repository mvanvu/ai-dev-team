"""Readers of Claude Code's session transcripts: `agent-context <dir> <minutes>` (each recent agent's context size)
and `run-cost <dir> <since>` (token use per session, agent, task and model).
"""
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

from . import arg
from ..guard.session import CONTEXT_LIMIT, DEVELOPER, DEVELOPER_LIMIT
from ..programs import say
from .lint import as_words

ISO_TIME = re.compile(
    r"(?P<year>\d{4})(?P<dash>-?)(?P<month>\d\d)(?P=dash)(?P<day>\d\d)"
    r"(?:\D(?P<hour>\d\d)(?:(?P<colon>:?)(?P<minute>\d\d)(?:(?P=colon)(?P<second>\d\d)(?:[.,](?P<fraction>\d+))?)?)?"
    r"(?P<zone>Z|[-+Z](?P<off_h>\d\d)(?:(?P<off_colon>:?)(?P<off_m>\d\d)(?:(?P=off_colon)(?P<off_s>\d\d))?)?)?)?",
    re.ASCII | re.DOTALL,
)
TASK = re.compile(r"\b([A-Z]{1,4}-\d+[a-z]?|[A-Z]?T\d+[a-z]?)\b")

NOTES_AT = 200_000
DEVELOPER_NOTES_AT = 240_000


def refuse(constant):
    raise ValueError(constant)


STRICT = json.JSONDecoder(parse_constant=refuse)


def strict_json(text):
    """Standard JSON only: NaN and half a surrogate pair are a ValueError, as is a syntax error."""
    try:
        value = STRICT.decode(text)
    except RecursionError:
        raise ValueError("nested too deep") from None
    if "\\ud" in text or "\\uD" in text:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    return value


def get(value, key, default=None):
    return value.get(key, default) if isinstance(value, dict) else default


def as_text(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def whole(value):
    """A token count as an integer; anything but a number counts as 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0
    return int(value)


def epoch(text):
    """The seconds since the epoch of an ISO date-time, a naive one in local time; None when it is none.

    `datetime.fromisoformat` reads the short forms, a `Z` and long fractions only from Python 3.11 on.
    """
    found = ISO_TIME.fullmatch(text)
    if not found:
        return None
    part = {name: int(value) for name, value in found.groupdict("0").items() if value.isdigit()}
    micros = int((found["fraction"] or "0")[:6].ljust(6, "0"))
    try:
        when = datetime(
            part["year"], part["month"], part["day"], part["hour"], part["minute"], part["second"], micros
        )
        if found["zone"]:
            if part["off_h"] > 23 or part["off_m"] > 59 or part["off_s"] > 59:
                return None
            shift = timedelta(hours=part["off_h"], minutes=part["off_m"], seconds=part["off_s"])
            when = when.replace(tzinfo=timezone(-shift if found["zone"][0] == "-" else shift))
        return when.timestamp()
    except (OSError, OverflowError, ValueError):
        return None


def project_dir(folder):
    """Claude Code names a project's folder after its path, every character but a letter or digit turned into `-`."""
    base = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
    return os.path.join(base, "projects", re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(folder)))


def mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0.0


def listdir(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def transcripts(folder, prefix=""):
    """The transcripts of a folder, the last changed one last."""
    names = [n for n in listdir(folder) if n.endswith(".jsonl") and n.startswith(prefix) and not n.startswith(".")]
    return sorted((f"{folder}/{name}" for name in names), key=mtime)


def stem(path):
    return path[:-len(".jsonl")]


def agent_logs(session):
    """The transcripts of a session's agents, those of its Workflow runs (`subagents/workflows/<run>/`) last."""
    sub = f"{stem(session)}/subagents"
    found = transcripts(sub, "agent-")
    for run in listdir(f"{sub}/workflows"):
        found += transcripts(f"{sub}/workflows/{run}", "agent-")
    return found


def newest_leader(sessions):
    """The newest session that spawned agents (a later one without agents is not the run), else the newest one."""
    spawned = [path for path in sessions if os.path.isdir(f"{stem(path)}/subagents")]
    return (spawned or sessions)[-1]


def read_meta(log):
    """What Claude Code noted about an agent beside its transcript."""
    try:
        with open(f"{stem(log)}.meta.json", encoding="utf-8") as file:
            return strict_json(file.read())
    except (OSError, ValueError):
        return None


def replies(log):
    """(line, message) of each reply that carries its token use; a line that does not parse is passed over."""
    try:
        with open(log, "rb") as file:
            for raw in file:
                # most of a transcript is tool output, and parsing it takes most of the time
                if b'"usage"' not in raw:
                    continue
                try:
                    line = strict_json(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                message = get(line, "message")
                if get(message, "role") == "assistant" and message.get("usage"):
                    yield line, message
    except OSError:
        return


def read_minutes(text):
    text = text.strip()
    if "_" in text or not text.isascii():
        raise ValueError(text)
    return float(text)


def agent_context(args):
    usage = "agent-context <project dir> <minutes>"
    folder, minutes_text = arg(args, 0, usage), arg(args, 1, usage)
    try:
        minutes = read_minutes(minutes_text)
    except ValueError:
        print(f"agent-context: minutes must be a number, got {minutes_text!r}", file=sys.stderr)
        return 64
    project = project_dir(folder)
    sessions = transcripts(project)
    if not sessions:
        print(f"agent-context: no sessions under {project}")
        return 64
    now = time.time()
    rows = 0
    for log in agent_logs(newest_leader(sessions)):
        age = now - mtime(log)
        if age > minutes * 60:
            continue
        meta = read_meta(log)
        about = as_text(get(meta, "description", ""))
        handover_at, notes_at = CONTEXT_LIMIT, NOTES_AT
        if "/subagents/workflows/" in log:
            about = f"workflow {about}"
        elif get(meta, "agentType") == DEVELOPER:
            handover_at, notes_at = DEVELOPER_LIMIT, DEVELOPER_NOTES_AT
        context = turns = 0
        for _, message in replies(log):
            turns += 1
            tokens = message["usage"]
            context = sum(
                whole(get(tokens, key))
                for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
            )
        flag = " HANDOVER" if context >= handover_at else " NOTES" if context >= notes_at else ""
        name = os.path.basename(stem(log))[len("agent-"):]
        say(f"agent-context {name} {context // 1000}k turns={turns} idle={int(age / 60)}m {about}{flag}")
        rows += 1
    say(f"agent-context summary: {rows} agent(s) active in the last {whole(minutes)} min")
    return 0


class Tally:
    def __init__(self):
        self.input = self.cache_write = self.cache_read = self.output = self.turns = 0
        self.models = set()
        self.times = []

    def add(self, other):
        self.input += other.input
        self.cache_write += other.cache_write
        self.cache_read += other.cache_read
        self.output += other.output
        self.turns += other.turns
        self.models |= other.models
        self.times = span(self.times + other.times)

    def row(self, label):
        wall = math.floor((self.times[1] - self.times[0]) / 60) if self.times else 0
        return (
            f"{label:<48} in={amount(self.input)} cache_w={amount(self.cache_write)} "
            f"cache_r={amount(self.cache_read)} out={amount(self.output)} turns={self.turns} wall={wall}m"
        )

    def model_names(self):
        return ",".join(sorted(self.models))


def span(times):
    return [min(times), max(times)] if times else []


def amount(tokens):
    return f"{tokens / 1000:.0f}k" if tokens < 10_000_000 else f"{tokens / 1_000_000:.1f}M"


def stamp(line):
    text = line.get("timestamp", "")
    return epoch(text.replace("Z", "+00:00")) if isinstance(text, str) else None


def tally(log, since):
    """Streamed replies repeat one message id per content block with the same usage: each id counts once."""
    seen = {}
    for line, message in replies(log):
        if message.get("model") == "<synthetic>":
            continue
        at = stamp(line)
        if since is not None and at is not None and at < since:
            continue
        seen[json.dumps(message.get("id") or line.get("uuid"))] = (message, at)
    result = Tally()
    for message, _ in seen.values():
        tokens = message["usage"]
        result.input += whole(get(tokens, "input_tokens"))
        result.cache_write += whole(get(tokens, "cache_creation_input_tokens"))
        result.cache_read += whole(get(tokens, "cache_read_input_tokens"))
        result.output += whole(get(tokens, "output_tokens"))
        result.models.add(as_text(message.get("model", "?")))
    result.turns = len(seen)
    result.times = span([at for _, at in seen.values() if at is not None])
    return result


def run_cost(args):
    folder = arg(args, 0, "run-cost <project dir> [since]")
    since_text = args[1] if len(args) > 1 else ""
    project = project_dir(folder)
    sessions = transcripts(project)
    if not sessions:
        print(f"run-cost: no sessions under {project}")
        return 64
    since = None
    if since_text:
        since = epoch(since_text)
        if since is None:
            print(f"run-cost: since must be an ISO date-time, got {since_text!r}")
            return 64
        sessions = [path for path in sessions if mtime(path) >= since]
    else:
        sessions = [newest_leader(sessions)]
    per_task, per_model, total = {}, {}, Tally()

    def count(found):
        total.add(found)
        per_model.setdefault(found.model_names(), Tally()).add(found)

    for session in sessions:
        found = tally(session, since)
        if found.turns:
            say(found.row(f"run-cost leader {os.path.basename(session)[:8]}"))
            count(found)
        for log in agent_logs(session):
            found = tally(log, since)
            if not found.turns:
                continue
            meta = read_meta(log)
            about = as_text(get(meta, "description", ""))
            kind = as_text(get(meta, "agentType", "agent")).rpartition(":")[2]
            named = TASK.search(as_words(about))
            task = named.group(1) if named else "-"
            say(found.row(f"run-cost agent {kind} {task} {about[:20]}"))
            count(found)
            per_task.setdefault(task, Tally()).add(found)
    for task, found in sorted(per_task.items()):
        say(found.row(f"run-cost task {task}"))
    for models, found in sorted(per_model.items()):
        say(found.row(f"run-cost model {models}"))
    say(total.row(f"run-cost total ({len(sessions)} session(s))"))
    return 0
