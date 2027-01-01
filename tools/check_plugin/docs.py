"""Skill, agent and reference files: references, rule packs and IDs, frontmatter, budgets, repeated sentences."""
import re

from common import read, walk

BUDGETS = {
    "skills/dev-team/SKILL.md": 33_000,
    "skills/dev-team/references/rule-packs.md": 38_500,
    "skills/dev-team/references/resource-budget.md": 27_500,
    "skills/dev-team/references/leader-budget.md": 10_600,
}
BUDGET_AGENT = 8_000
BUDGET_SKILL = 20_000
BUDGET_REFERENCE = 35_000
DESCRIPTION_MAX = 260
SHARED_OK = (
    "applies only when the tools",
    "without them nothing in this section applies",
    "team files go only there",
)


def headings(path):
    """Section labels of a file: '7' for '## 7. Checks', '4a' for '## 4a. ...'."""
    return set(re.findall(r"(?m)^## (\d+[a-z]?)\.", read(path)))


def item_numbers(path, section):
    """Numbers of the top-level items in a '## <section>.' block, or in '## Checks ...' for "checks"."""
    start = "## Checks" if section == "checks" else "## %s." % section
    lines = read(path).split("\n")
    at = next((i for i, line in enumerate(lines) if line.startswith(start)), None)
    if at is None:
        return []
    numbers = []
    for line in lines[at + 1:]:
        if line.startswith("## "):
            break
        numbers += [int(n) for n in re.findall(r"^(\d+)\. ", line)]
    return numbers


def resolve(by_name, name, source):
    """A referenced file: next to the source skill first, then anywhere under skills/."""
    parent = source.parent
    for base in (parent, parent / "references", parent.parent / "references"):
        if (base / name).is_file():
            return base / name
    found = by_name.get(name)
    return found[0] if found else None


def check(c):
    """Checks the docs; returns the doc count and the rule packs with their check counts, in registry order."""
    root = c.root
    skills = c.skills()
    registry = skills / "dev-team" / "references" / "rule-packs.md"
    agents_dir = root / "agents"

    agent_files = sorted(p for p in walk(agents_dir) if p.parent == agents_dir and p.suffix == ".md")
    skill_files = sorted(walk(skills))
    docs = sorted(agent_files + [p for p in skill_files if p.suffix == ".md"])
    all_docs = docs + [root / "README.md", root / ".claude" / "CLAUDE.md"]

    by_name = {}
    for p in skill_files:
        if p.parent.name == "references":
            by_name.setdefault(p.name, []).append(p)
    skill_names = sorted({p.parent.name for p in skill_files if p.name == "SKILL.md" and p.parent.parent == skills})
    agent_names = {p.stem for p in agent_files}

    check_references(c, all_docs, by_name)
    check_names(c, all_docs, set(skill_names) | agent_names)
    packs = check_packs(c, registry, by_name)
    check_ids(c, all_docs, packs)
    check_frontmatter(c, agent_files + [skills / n / "SKILL.md" for n in skill_names], agents_dir)
    check_budgets(c, docs)
    check_sentences(c, docs)
    return len(docs), packs


def check_references(c, paths, by_name):
    for path in paths:
        text = read(path)
        for name in sorted(set(re.findall(r"references/([\w.-]+\.(?:md|sh|mjs|js|py))", text))):
            if name not in by_name:
                c.problem(path, "references/%s does not exist" % name)
        for name in sorted(set(re.findall(r"\$TEAM_BIN/([\w.-]+\.(?:sh|mjs|js|py))", text))):
            if not (c.tools_dir() / name).is_file():
                c.problem(path, "$TEAM_BIN/%s does not exist in skills/project-profiling/references" % name)
        for name, section in sorted(set(re.findall(r"`?([\w-]+\.md)`? §(\d+[a-z]?)", text))):
            target = resolve(by_name, name, path)
            if target is None:
                c.problem(path, "%s §%s: file not found" % (name, section))
            elif section not in headings(target):
                c.problem(path, "%s §%s: no '## %s.' heading in %s" % (name, section, section, c.rel(target)))


def check_names(c, paths, names):
    for path in paths:
        for name in sorted(set(re.findall(r"ai-dev-team:([a-z][a-z0-9-]+)", read(path)))):
            if name not in names:
                c.problem(path, "ai-dev-team:%s is neither a skill nor an agent" % name)


def check_split(c, registry, pack, parts, by_name):
    """A pack split over the agents' file, first, and the leader's: together they hold each number once, and the
    agents' file names its own numbers. Returns the count.
    """
    held = []
    for name, section in parts:
        target = resolve(by_name, name, registry)
        held.append(item_numbers(target, section) if target else [])
    numbers = sorted(n for part in held for n in part)
    count = max(numbers, default=0)
    if numbers != list(range(1, count + 1)):
        c.problem(registry, "pack %s: its files together do not hold each of 1..%d once: %s" % (pack, count, numbers))
    agents = resolve(by_name, parts[0][0], registry)
    line = re.search(r"an agent's `%s` range is (.*)" % pack, read(agents)) if agents else None
    named = []
    for low, high in re.findall(r"`%s-(\d+)(?:\.\.(\d+))?`" % pack, line.group(1)) if line else []:
        named += range(int(low), int(high or low) + 1)
    if named != held[0]:
        c.problem(agents or registry, "pack %s: the agent range named is %s, the file holds %s" % (pack, named, held[0]))
    return count


def check_packs(c, registry, by_name):
    packs = {}
    for pack, rest in re.findall(r"(?m)^\| `([A-Z][A-Z0-9]*)` \|(.*)\|$", read(registry)):
        cells = [cell.strip() for cell in rest.split("|")]
        if len(cells) < 3:
            c.problem(registry, "pack %s: the row needs applies-when, must-read and checks cells" % pack)
            packs[pack] = 0
            continue
        must_read, checks = cells[1], cells[2]
        listed = re.findall(r"`([\w./-]+\.md)`", must_read)
        for r in listed:
            if not (c.skills() / r).is_file():
                c.problem(registry, "pack %s: must-read %s does not exist" % (pack, r))
        files = [c.skills() / r for r in listed if (c.skills() / r).is_file()]
        count = 0
        whole = re.search(r"§(\d+)–§(\d+)", checks)
        parts = re.findall(r"`([\w-]+\.md)` §(\d+[a-z]?)", checks)
        if len(parts) > 1:
            count = check_split(c, registry, pack, parts, by_name)
        elif "this file" in checks or "this file" in must_read:
            number = re.search(r"§(\d+)", checks)
            if number:
                count = len(item_numbers(registry, number.group(1)))
        elif whole:
            # a pack of whole sections (`ABUSE-3` = §3): the range in the registry, every heading in it present
            low, high = int(whole.group(1)), int(whole.group(2))
            if files:
                have = headings(files[-1])
                if all(str(n) in have for n in range(low, high + 1)):
                    count = high
        else:
            found = re.search(r"§(\d+[a-z]?)", checks)
            section = found.group(1) if found else "checks"
            named = re.search(r"`([\w-]+\.md)`", checks)
            if named:
                target = resolve(by_name, named.group(1), registry)
            else:
                target = files[-1] if files else None
            count = len(item_numbers(target, section)) if target else 0
        if count == 0:
            c.problem(registry, "pack %s: no numbered checks found (%s)" % (pack, checks))
        packs[pack] = count
    return packs


def check_ids(c, paths, packs):
    for path in paths:
        for pack, number in sorted(set(re.findall(r"\b([A-Z][A-Z0-9]{2,7})-(\d+)\b", read(path)))):
            if pack in packs and not 1 <= int(number) <= packs[pack]:
                c.problem(path, "rule %s-%s does not exist (pack has %d checks)" % (pack, number, packs[pack]))


def check_frontmatter(c, paths, agents_dir):
    for path in paths:
        expected = path.stem if path.parent == agents_dir else path.parent.name
        got = re.search(r"(?m)^name: (.+)$", read(path))
        if got is None or got.group(1).strip() != expected:
            c.problem(path, "frontmatter name should be '%s'" % expected)


def check_budgets(c, docs):
    """Compact context: size budgets and short descriptions."""
    for path in docs:
        rel = c.rel(path)
        if rel in BUDGETS:
            limit = BUDGETS[rel]
        elif rel.startswith("agents/"):
            limit = BUDGET_AGENT
        else:
            limit = BUDGET_SKILL if path.name == "SKILL.md" else BUDGET_REFERENCE
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        if size > limit:
            c.problem(path, "%d bytes, over the %d-byte budget: move trigger-only text to a reference or replace "
                            "restated rules with their check ID" % (size, limit))
        front = re.match(r"(?s)---\n(.*?)\n---", read(path))
        desc = re.search(r"(?m)^description:\s*(.*)$", front.group(1)) if front else None
        if desc and len(desc.group(1)) > DESCRIPTION_MAX:
            c.problem(path, "description is %d chars, over %d (loaded in every session)"
                      % (len(desc.group(1)), DESCRIPTION_MAX))


def check_sentences(c, docs):
    """No sentence is stated in two files."""
    seen = {}
    for path in docs:
        text = re.sub(r"`[^`]*`", "x", read(path))
        for sentence in re.split(r"(?<=[.;:])\s+|\n", text):
            words = re.sub(r"[^a-z0-9 ]", "", sentence.lower()).split()
            key = " ".join(words)
            if len(words) < 12 or any(s in key for s in SHARED_OK):
                continue
            first = seen.setdefault(key, path)
            if first != path:
                c.problem(path, "sentence also in %s — keep one copy, point to it: %r" % (c.rel(first), key[:80]))
