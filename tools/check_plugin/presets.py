"""The UI presets: every theme block holds all tokens and its colour pairs reach their contrast ratios."""
import json
import re

from common import lines_of, read

TOKENS = (
    "bg-canvas", "bg-surface", "bg-raised", "text-primary", "text-secondary", "border-subtle", "border-strong",
    "color-primary", "on-primary", "color-accent", "color-success", "color-warning", "color-danger", "on-danger",
    "focus-ring",
)

# (foreground, background, minimum ratio), as the table in presets.md §2 states them
PAIRS = (
    [(fg, bg, 4.5) for fg in ("text-primary", "text-secondary") for bg in ("bg-canvas", "bg-surface", "bg-raised")]
    + [("on-primary", "color-primary", 4.5), ("on-danger", "color-danger", 4.5)]
    + [(fg, bg, 4.5) for fg in ("color-primary", "color-success", "color-warning", "color-danger")
       for bg in ("bg-surface", "bg-raised")]
    + [(fg, bg, 3) for fg in ("border-strong", "focus-ring") for bg in ("bg-canvas", "bg-surface", "bg-raised")]
    + [("color-accent", bg, 3) for bg in ("bg-surface", "bg-raised")]
)


def luminance(colour):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
        return None
    total = 0.0
    for weight, at in ((0.2126, 1), (0.7152, 3), (0.0722, 5)):
        v = int(colour[at:at + 2], 16) / 255.0
        total += weight * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
    return total


def contrast(a, b):
    x, y = luminance(a), luminance(b)
    if x is None or y is None:
        return None
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def declarations(block):
    values = {}
    for declaration in block.split(";"):
        key, colon, value = declaration.partition(":")
        if colon:
            key = key.strip()
            while key.startswith("--"):
                key = key[2:]
            values[key] = value.strip()
    return values


def problems(css):
    out = []
    for theme, selector in (("light", ":root {"), ("dark", '[data-theme="dark"] {')):
        lines = iter(lines_of(css))
        if not any(line.strip() == selector for line in lines):
            out.append("%s: no %s block" % (theme, selector))
            continue
        body = []
        for line in lines:
            if line.strip() == "}":
                break
            body.append(line)
        values = declarations("\n".join(body))
        missing = [t for t in TOKENS if t not in values]
        if missing:
            out.append("%s: missing --%s" % (theme, ", --".join(missing)))
            continue
        for fg, bg, minimum in PAIRS:
            ratio = contrast(values[fg], values[bg])
            if ratio is None:
                out.append("%s: --%s or --%s is not a #rrggbb value" % (theme, fg, bg))
            elif ratio + 1e-9 < minimum:
                out.append("%s: --%s on --%s is %.2f:1, under %s:1" % (theme, fg, bg, ratio, minimum))
    return out


def debug(text):
    return json.dumps(text, ensure_ascii=False)


def check(c):
    path = c.skills() / "ui-ux-design" / "references" / "presets.md"
    found = 0
    for section in read(path).split("\n## ")[1:]:
        heading = section.split("\n", 1)[0].rstrip("\r")
        number = re.match(r"\+?([0-9]+)\.", heading)
        if number is None:
            if heading != "Contents":
                c.problem(path, "section %s: a preset heading reads `## N. Name`" % debug(heading))
            continue
        if int(number.group(1)) < 3:
            continue
        found += 1
        fences = section.split("```")[1::2]
        if len(fences) == 1 and fences[0].startswith("css\n"):
            for p in problems(fences[0]):
                c.problem(path, "preset %s: %s" % (debug(heading), p))
        else:
            c.problem(path, "preset %s: needs exactly one ```css block" % debug(heading))
    if found == 0:
        c.problem(path, "no preset section (## 3. and on) found")
