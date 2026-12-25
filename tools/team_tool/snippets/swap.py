"""Puts a new file in a board's place without destroying a version of the board that nobody read: the two change places
in one step, so what a writer left there up to that step comes out whole.
"""
import errno
import os
import sys

# (exchange, only where nothing stands), as each system's call numbers them
LINUX_FLAGS = (2, 1)
MACOS_FLAGS = (2, 4)
AT_FDCWD = -100
# for a libc that does not name renameat2
RENAMEAT2 = {"x86_64": 316, "aarch64": 276, "riscv64": 276}

UNSUPPORTED = (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP)


def renamed(source, target, exchange):
    linux = sys.platform in ("linux", "android")
    if not linux and sys.platform != "darwin":
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
    except (ImportError, OSError):
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS)) from None
    source, target = ctypes.c_char_p(os.fsencode(source)), ctypes.c_char_p(os.fsencode(target))
    here = ctypes.c_int(AT_FDCWD)
    flags = ctypes.c_uint((LINUX_FLAGS if linux else MACOS_FLAGS)[0 if exchange else 1])
    if not linux:
        done = libc.renamex_np(source, target, flags)
    elif hasattr(libc, "renameat2"):
        done = libc.renameat2(here, source, here, target, flags)
    else:
        number = RENAMEAT2.get(os.uname().machine) if sys.maxsize > 2**32 else None
        if number is None:
            raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
        libc.syscall.restype = ctypes.c_long
        done = libc.syscall(ctypes.c_long(number), here, source, here, target, flags)
    if done != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def unsupported(error):
    """The system or the file system has no such rename."""
    return error.errno in UNSUPPORTED


def place(new, at):
    """Moves `new` to `at`, where nothing may stand."""
    try:
        renamed(new, at, False)
    except OSError as error:
        if not unsupported(error):
            raise
        if os.path.lexists(at):
            raise FileExistsError("entity already exists") from None
        os.replace(new, at)


def put(new, board, spare):
    """Puts `new` in the board's place. What the board was stays: at `new` after an exchange, else as the link `spare`,
    which misses a board that a writer renamed there between the link and the rename.
    """
    try:
        renamed(new, board, True)
    except OSError as error:
        if not unsupported(error):
            raise
        try:
            os.link(board, spare)
        except OSError:
            pass
        os.replace(new, board)


def put_if(new, board, read):
    """Puts `new` in the board's place when the board holds the bytes `read`, and what the board was is then at `new`.
    False: the board holds other text and stands as it is, with `new` back at its own place.
    """
    try:
        renamed(new, board, True)
    except OSError as error:
        if not unsupported(error):
            raise
        with open(board, "rb") as fh:
            if fh.read() != read:
                return False
        os.replace(new, board)
        return True
    try:
        with open(new, "rb") as fh:
            if fh.read() == read:
                return True
    except OSError:
        pass
    renamed(new, board, True)
    return False
