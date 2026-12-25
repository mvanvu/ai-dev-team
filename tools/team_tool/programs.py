"""Other programs beside this tool: where one to start is found, and the one that reads what the tool prints."""
import errno
import os
import sys


def program(name):
    """The full path of a program, from the absolute folders of PATH only; a FileNotFoundError when none has it.

    Started by its bare name, one in the current folder could run: Windows looks there first, elsewhere an empty or
    relative PATH entry leads there. The current folder is often a project somebody else wrote.
    """
    windows = os.name == "nt"
    file = name + ".exe" if windows else name
    for folder in os.environ.get("PATH", "/usr/local/bin:/bin:/usr/bin").split(os.pathsep):
        if windows:
            folder = folder.strip('"')
        # `\folder` without a drive depends on the current one
        if not os.path.isabs(folder) or (windows and not os.path.splitdrive(folder)[0]):
            continue
        path = os.path.join(folder, file)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), name)


def say(line):
    """Prints a line whose loss changes nothing: the work goes on when the reader has closed the pipe."""
    try:
        print(line, flush=True)
    except OSError:
        # the line stays in the buffer, so the next flush would fail again
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, sys.stdout.fileno())
        os.close(null)
