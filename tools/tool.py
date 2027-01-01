"""Entry of the plugin's tool: `python3 -I -S tool.py <guard | mask | accounts | golden-diff | snippet | test-once> [args...]`.

`-I` keeps the caller's folder and PYTHONPATH out of the import path; `bin/run` starts it that way.
"""
import os
import sys

# Up to the version check this file must also run on an older Python 3.
USAGE = "usage: ai-dev-team-tool <guard | mask | accounts | golden-diff | snippet | test-once> [args...]"
OLDEST = (3, 9)


def dispatch(args):
    command = args[0] if args else None
    if args[:2] == ["guard", "mask"]:
        from team_tool import mask
        return mask.hook()
    if command == "guard":
        from team_tool import guard as module
    elif command == "mask":
        from team_tool import mask as module
    elif command == "accounts":
        from team_tool import accounts as module
    elif command == "golden-diff":
        from team_tool import golden as module
    elif command == "snippet":
        from team_tool import snippets as module
    elif command == "test-once":
        from team_tool import test_once as module
    else:
        print(USAGE, file=sys.stderr)
        return 64
    return module.run(args[1:])


def failed(error):
    """Names only the kind and place of an error: its message can hold file content or a token."""
    place = error.__traceback__
    while place.tb_next:
        place = place.tb_next
    name = os.path.basename(place.tb_frame.f_code.co_filename)
    print("ai-dev-team-tool: %s at %s:%d" % (type(error).__name__, name, place.tb_lineno), file=sys.stderr)
    return 101


def main(args):
    guard = args[:1] == ["guard"]
    if sys.version_info < OLDEST:
        if guard:
            return 0
        sys.stderr.write("ai-dev-team: Python 3.9 or later is needed, this one is %d.%d\n" % sys.version_info[:2])
        return 69
    if sys.platform in ("cygwin", "msys"):
        # there abspath makes a C:\... path relative to the caller's folder, which would go on the import path
        if guard:
            return 0
        sys.stderr.write("ai-dev-team: a Python for Windows is needed, this one is for %s\n" % sys.platform)
        return 69
    try:
        for stream, errors in (
            (sys.stdin, "surrogateescape"),
            (sys.stdout, "surrogateescape"),
            (sys.stderr, "backslashreplace"),
        ):
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors=errors, newline="\n")
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        code = dispatch(args)
        if sys.stdout is not None:
            sys.stdout.flush()
        return code
    except KeyboardInterrupt:
        return 130
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 0
    except BaseException as error:
        return 0 if guard else failed(error)


if __name__ == "__main__":
    status = main(sys.argv[1:])
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError, AttributeError):
            pass
    # The normal exit would print an error of its own for a stream the reader closed.
    os._exit(status or 0)
