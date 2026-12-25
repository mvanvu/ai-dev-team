"""plugin-update.sh's readers of Claude Code's plugin files, and team-browser.sh's URL quoting and profile setting."""
import json
import os
import sys
from urllib.parse import quote

from . import arg
from .sessions import as_text, get, strict_json


class Unreadable(Exception):
    pass


def load(path):
    try:
        with open(path, encoding="utf-8") as file:
            return strict_json(file.read())
    except OSError as error:
        raise Unreadable(str(error)) from None
    except UnicodeDecodeError:
        raise Unreadable("stream did not contain valid UTF-8") from None
    except ValueError as error:
        raise Unreadable(str(error)) from None


def fail(message):
    print(message, file=sys.stderr)
    return 1


def real(path):
    return os.path.realpath(os.path.abspath(path))


def marketplace(args):
    """`marketplace <known_marketplaces.json> <plugin root>`: the marketplace whose install location is the plugin root
    (a folder marketplace, read in place). Prints nothing when none is.
    """
    usage = "marketplace <known_marketplaces.json> <plugin root>"
    file, root = arg(args, 0, usage), arg(args, 1, usage)
    try:
        known = load(file)
    except Unreadable:
        return 0
    root = real(root)
    for name, entry in known.items() if isinstance(known, dict) else ():
        location = entry.get("installLocation", "") if isinstance(entry, dict) else None
        if not isinstance(location, str):
            break
        if real(location) == root:
            print(name)
            break
    return 0


def repo_url(args):
    """`repo-url <known_marketplaces.json> <marketplace>`: the clone URL (or folder) the marketplace was added from."""
    usage = "repo-url <known_marketplaces.json> <marketplace>"
    file, name = arg(args, 0, usage), arg(args, 1, usage)
    try:
        known = load(file)
    except Unreadable as error:
        return fail(error)
    if not isinstance(known, dict):
        return fail("AttributeError: not a JSON object")
    source = get(known.get(name), "source")
    if get(source, "source") == "github":
        if "repo" not in source:
            return fail("KeyError: 'repo'")
        print(f"https://github.com/{as_text(source['repo'])}.git")
    else:
        place = get(source, "url") or get(source, "path")
        if place:
            print(as_text(place))
    return 0


def installed_version(args):
    """`installed-version <installed_plugins.json> <plugin@marketplace> <project dir>`: the version of this project's
    install, else the user-scope one, else the first.
    """
    usage = "installed-version <installed_plugins.json> <plugin@marketplace> <project dir>"
    file, key, here = arg(args, 0, usage), arg(args, 1, usage), arg(args, 2, usage)
    try:
        entries = get(get(load(file), "plugins"), key)
    except Unreadable as error:
        return fail(error)
    if not isinstance(entries, list):
        return fail(f"KeyError: {key!r}")
    here = real(here)

    def of_project(entry):
        path = get(entry, "projectPath")
        return isinstance(path, str) and path != "" and real(path) == here

    picked = (
        [entry for entry in entries if of_project(entry)]
        or [entry for entry in entries if get(entry, "scope") == "user"]
        or entries
    )
    if not picked or "version" not in (picked[0] if isinstance(picked[0], dict) else ()):
        return fail("no version recorded")
    print(as_text(picked[0]["version"]))
    return 0


def url_quote(args):
    """`url-quote <url>`: percent-encodes what a DevTools `json/new?<url>` request cannot carry, keeping `:/?=&%@+,;~`."""
    print(quote(os.fsencode(arg(args, 0, "url-quote <url>")), safe=":/?=&%@+,;~"))
    return 0


def keep_session(args):
    """`keep-session <Preferences>`: sets "Continue where you left off" in a stopped Chrome profile, the setting under
    which Chrome keeps session cookies. A file it cannot read as that JSON is left as it is.
    """
    path = arg(args, 0, "keep-session <Preferences>")
    try:
        prefs = load(path) if os.path.exists(path) else {}
    except Unreadable as error:
        return fail(error)
    session = prefs.setdefault("session", {}) if isinstance(prefs, dict) else None
    if not isinstance(session, dict):
        return fail("not a Chrome Preferences file")
    if type(session.get("restore_on_startup")) is int and session["restore_on_startup"] == 1:
        return 0
    session["restore_on_startup"] = 1
    temporary = f"{path}.{os.getpid()}.tmp"
    try:
        text = json.dumps(prefs, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        with open(temporary, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        os.replace(temporary, path)
    except (OSError, ValueError) as error:
        try:
            os.remove(temporary)
        except OSError:
            pass
        return fail(f"[Errno {error.errno}] {error.strerror}: {path!r}" if isinstance(error, OSError) else error)
    return 0
