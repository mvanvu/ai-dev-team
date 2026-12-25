"""The lock Claude Code (2.1.358, seen with inotify) holds while it saves its config: a folder `<config>.lock` beside
the path it opens, also when that is a link to another place. One older than STALE belongs to a dead process and is
taken over; Claude Code waits about 1.5 s for a younger one, then saves without it.
"""
import os
import time

STALE = 10.0
WAIT = 2.0
POLL = 0.005


def mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


class Lock:
    """Held from `Lock.of` until its `with` block ends or `release`."""

    def __init__(self, path, taken):
        self.path = path
        self.taken = taken

    @classmethod
    def of(cls, config):
        """None when another process kept it for WAIT, or the folder cannot be written."""
        path = f"{config}.lock"
        started = time.monotonic()
        while True:
            try:
                os.mkdir(path)
                return cls(path, mtime(path))
            except FileExistsError:
                pass
            except OSError:
                return None
            made = mtime(path)
            if made is not None and time.time_ns() - made > STALE * 1e9:
                try:
                    os.rmdir(path)
                    continue
                except OSError:
                    pass
            if time.monotonic() - started >= WAIT:
                return None
            time.sleep(POLL)

    def held(self):
        """False once another process took it over: this one slept for longer than STALE."""
        return self.taken is not None and mtime(self.path) == self.taken

    def release(self):
        if self.held():
            try:
                os.rmdir(self.path)
            except OSError:
                pass
        self.taken = None

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        self.release()
