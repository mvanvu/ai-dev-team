"""Paths, folders and processes as the account helper needs them on every platform."""
import os
import shutil
import stat

from .rt import canonicalize, warn

# FILE_ATTRIBUTE_REPARSE_POINT, and the bit of a reparse tag that says it stands for another place (symbolic link,
# junction): `os.path.islink` is false for a junction
REPARSE_POINT = 0x400
NAME_SURROGATE = 0x2000_0000


def lossy(path):
    """The path as text that JSON and a UTF-8 stream can hold."""
    return os.fsencode(path).decode("utf-8", "replace")


def cwd():
    try:
        return lossy(os.getcwd())
    except OSError:
        return "."


def abspath(path):
    """`os.path.abspath`, also when the current folder is gone."""
    try:
        return os.path.abspath(path)
    except OSError:
        return os.path.normpath(os.path.join(".", path))


def realpath(path):
    """Symbolic links resolved where the path exists, the rest kept as written: `os.path.realpath` would follow a link
    whose target is missing.
    """
    whole = lossy(abspath(path))
    head, tail = whole, []
    while True:
        try:
            real = canonicalize(head)
        except ValueError:
            real = None
        if real is not None:
            return os.path.join(lossy(real), *tail)
        head, name = os.path.split(head)
        if not name:
            return whole
        tail.insert(0, name)


def _lstat(path):
    try:
        return os.lstat(path)
    except OSError:
        return None


def _stands_for_another(meta):
    return stat.S_ISLNK(meta.st_mode) or bool(getattr(meta, "st_reparse_tag", 0) & NAME_SURROGATE)


def is_link(path):
    """A symbolic link or, on Windows, a junction: removed itself, never followed."""
    meta = _lstat(path)
    return meta is not None and (
        stat.S_ISLNK(meta.st_mode) or bool(getattr(meta, "st_file_attributes", 0) & REPARSE_POINT)
    )


def _is_real_dir(path):
    meta = _lstat(path)
    return meta is not None and stat.S_ISDIR(meta.st_mode) and not _stands_for_another(meta)


def unlink_link(path):
    try:
        os.remove(path)
    except OSError:
        os.rmdir(path)


def _entries(path):
    return [os.path.join(path, name) for name in os.listdir(path)]


def remove_folder(path):
    """An account folder holds links to the shared Claude folder (folders by junction on Windows): a link is removed
    itself, never followed, so nothing shared is deleted.
    """
    try:
        entries = _entries(path)
    except FileNotFoundError:
        return
    for entry in entries:
        if is_link(entry):
            unlink_link(entry)
        elif _is_real_dir(entry):
            remove_folder(entry)
        else:
            try:
                os.remove(entry)
            except PermissionError:
                # a read-only file on Windows
                os.chmod(entry, stat.S_IMODE(os.stat(entry).st_mode) | 0o222)
                os.remove(entry)
    os.rmdir(path)


def _same_content(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as one, open(b, "rb") as other:
            while True:
                part = one.read(1 << 20)
                if part != other.read(1 << 20):
                    return False
                if not part:
                    return True
    except OSError:
        return False


def _copy_file(source, target):
    meta = os.stat(source)
    if not stat.S_ISREG(meta.st_mode):
        raise OSError("the source path is neither a regular file nor a symlink to a regular file")
    mode = stat.S_IMODE(meta.st_mode)
    # the mode from the first byte on: a private file must not be readable to others while it is written
    with open(source, "rb") as read, open(target, "wb", opener=lambda p, flags: os.open(p, flags, mode)) as written:
        shutil.copyfileobj(read, written)
    os.chmod(target, mode)


def _copy_tree(source, target):
    meta = os.lstat(source)
    if _stands_for_another(meta):
        os.symlink(os.readlink(source), target, target_is_directory=os.path.isdir(source))
    elif stat.S_ISDIR(meta.st_mode):
        os.mkdir(target)
        for entry in _entries(source):
            _copy_tree(entry, os.path.join(target, os.path.basename(entry)))
    else:
        _copy_file(source, target)


def _move(source, target):
    """A rename, else (another file system) a copy and a delete."""
    try:
        os.replace(source, target)
        return
    except OSError:
        pass
    _copy_tree(source, target)
    if is_link(source) or not _is_real_dir(source):
        os.remove(source)
    else:
        shutil.rmtree(source)


def merge_into(source, target):
    """What <target> lacks moves over, the same content twice is dropped, a different file of the same name stays in
    <source> (named on stderr); true when <source> ended empty and was removed.
    """
    whole = True
    for entry in _entries(source):
        place = os.path.join(target, os.path.basename(entry))
        own, there = _lstat(entry), _lstat(place)
        if (
            not is_link(entry)
            and _is_real_dir(entry)
            and os.path.isdir(place)
            and not (there is not None and _stands_for_another(there))
        ):
            whole = merge_into(entry, place) and whole
        elif there is None:
            _move(entry, place)
        elif (
            own is not None
            and stat.S_ISREG(own.st_mode)
            and not _stands_for_another(own)
            and os.path.isfile(place)
            and _same_content(entry, place)
        ):
            os.remove(entry)
        else:
            warn(f"{lossy(entry)} differs from {lossy(place)}; left in place")
            whole = False
    if whole:
        os.rmdir(source)
    return whole


def alive(pid):
    """The process runs, or ended and was not reaped yet."""
    if not 0 < pid < 2 ** 31:
        return False
    if os.name == "nt":
        # os.kill would end it there, whatever the signal
        return _alive_windows(pid)
    try:
        os.kill(pid, 0)
    except OSError as error:
        return isinstance(error, PermissionError)
    return True


def _alive_windows(pid):
    import ctypes
    from ctypes import wintypes

    synchronize, query_limited, access_denied, wait_timeout = 0x0010_0000, 0x1000, 5, 0x102
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(synchronize | query_limited, False, pid)
    if not handle:
        return ctypes.get_last_error() == access_denied
    running = kernel32.WaitForSingleObject(handle, 0) == wait_timeout
    kernel32.CloseHandle(handle)
    return running


def parent_pid():
    """None on Windows, which keeps no parent link: a dead parent's pid stays there."""
    return None if os.name == "nt" else os.getppid()


def write_private(path, text, exclusive):
    """Writes a file with mode 0600 (before the umask); `exclusive` fails when it exists."""
    content = text.encode("utf-8")
    with open(path, "xb" if exclusive else "wb", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
        file.write(content)
