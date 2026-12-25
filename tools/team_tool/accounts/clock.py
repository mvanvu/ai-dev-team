"""Times as the helper reads and shows them: ISO stamps, and reset clocks on the local clock.

`datetime.fromisoformat` takes other stamps on each Python version, so they are read here.
"""
import math
import os
import re
import time
from datetime import date

DAY = 86_400
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# Seconds between 1601, where the file times of Windows start, and 1970.
FILE_TIME_START = 11_644_473_600

_CLOCK = (
    r"(?P<{0}h>[0-9]{{2}})(?:(?P<{0}c>:?)(?P<{0}m>[0-9]{{2}})"
    r"(?:(?P={0}c)(?P<{0}s>[0-9]{{2}})(?:[.,](?P<{0}f>[0-9]+))?)?)?"
)
_STAMP = re.compile(
    r"(?P<year>[0-9]{4})(?P<dash>-?)(?P<month>[0-9]{2})(?P=dash)(?P<day>[0-9]{2})"
    "(?:." + _CLOCK.format("t") + "(?:(?P<sign>[+-])" + _CLOCK.format("o") + ")?)?",
    re.DOTALL,
)


def now_ms():
    return time.time() * 1000.0


def _clock_part(match, part):
    """(seconds, microseconds) of a clock in the stamp, None when there is no such time."""
    hours, minutes, seconds = (int(match[part + unit] or 0) for unit in "hms")
    if hours > 23 or minutes > 59 or seconds > 59:
        return None
    return hours * 3600 + minutes * 60 + seconds, int((match[part + "f"] or "")[:6].ljust(6, "0"))


def parse_ms(stamp):
    """The stamp in ms since 1970, one without an offset on the local clock; None when it is no stamp."""
    match = _STAMP.fullmatch(stamp.replace("Z", "+00:00"))
    if not match:
        return None
    try:
        day = date(int(match["year"]), int(match["month"]), int(match["day"]))
    except ValueError:
        return None
    clock, offset = _clock_part(match, "t"), _clock_part(match, "o")
    if clock is None or offset is None:
        return None
    seconds, micro = clock
    if match["sign"] is None:
        local = _local_to_utc(day, seconds)
        return None if local is None else (local + micro / 1e6) * 1000.0
    wall = ((day.toordinal() - date(1970, 1, 1).toordinal()) * DAY + seconds) * 1_000_000 + micro
    ahead = offset[0] * 1_000_000 + offset[1]
    return (wall - ahead if match["sign"] == "+" else wall + ahead) / 1e6 * 1000.0


def _local_to_utc(day, seconds):
    clock = (seconds // 3600, seconds % 3600 // 60, seconds % 60)
    if os.name == "nt":
        return _local_to_utc_windows(day, clock)
    try:
        return time.mktime((day.year, day.month, day.day, *clock, 0, 0, -1))
    except (OverflowError, ValueError):
        return None


def local_time(ms):
    """The local time as a `time.struct_time`, None when it is out of range."""
    if not abs(ms) <= 1e17:
        return None
    seconds = math.floor(round(ms * 1000.0) / 1e6)
    if os.name == "nt":
        return _local_time_windows(seconds)
    try:
        return time.localtime(seconds)
    except (OSError, OverflowError, ValueError):
        return None


def _windows():
    """(ctypes, kernel32, SYSTEMTIME): the C library's clock would follow a TZ variable that Git Bash sets in its own
    form. A SYSTEMTIME is year, month, weekday from Sunday, day, hour, minute, second, ms.
    """
    import ctypes

    SystemTime = ctypes.c_uint16 * 8
    kernel32 = ctypes.WinDLL("kernel32")
    system_time, file_time = ctypes.POINTER(SystemTime), ctypes.POINTER(ctypes.c_uint64)
    kernel32.FileTimeToSystemTime.argtypes = (file_time, system_time)
    kernel32.SystemTimeToFileTime.argtypes = (system_time, file_time)
    kernel32.SystemTimeToTzSpecificLocalTime.argtypes = (ctypes.c_void_p, system_time, system_time)
    kernel32.TzSpecificLocalTimeToSystemTime.argtypes = (ctypes.c_void_p, system_time, system_time)
    return ctypes, kernel32, SystemTime


def _local_to_utc_windows(day, clock):
    ctypes, kernel32, SystemTime = _windows()
    local, utc = SystemTime(day.year, day.month, 0, day.day, *clock, 0), SystemTime()
    made = ctypes.c_uint64()
    if not kernel32.TzSpecificLocalTimeToSystemTime(None, ctypes.byref(local), ctypes.byref(utc)):
        return None
    if not kernel32.SystemTimeToFileTime(ctypes.byref(utc), ctypes.byref(made)):
        return None
    return made.value // 10_000_000 - FILE_TIME_START


def _local_time_windows(seconds):
    ctypes, kernel32, SystemTime = _windows()
    utc, local = SystemTime(), SystemTime()
    made = ctypes.c_uint64((seconds + FILE_TIME_START) * 10_000_000)
    if not kernel32.FileTimeToSystemTime(ctypes.byref(made), ctypes.byref(utc)):
        return None
    if not kernel32.SystemTimeToTzSpecificLocalTime(None, ctypes.byref(utc), ctypes.byref(local)):
        return None
    year, month, weekday, day, hour, minute, second, _ = local
    return time.struct_time((year, month, day, hour, minute, second, (weekday - 1) % 7, 0, -1))


def _ordinal(at):
    # a stamp of the last day of 9999 can be in 10000 on the local clock, which `date` refuses
    return date(min(at.tm_year, 9999), at.tm_mon, at.tm_mday).toordinal()


def reset_clock(resets_ms, now):
    """When a window resets, on the local clock: "3:40 PM", "tomorrow 9:00 AM", "Mon 9:00 AM", "Dec 17 9:00 AM"."""
    if resets_ms is None or not resets_ms > now:
        return ""
    at, today = local_time(resets_ms), local_time(now)
    if at is None or today is None:
        return ""
    clock = f"{at.tm_hour % 12 or 12}:{at.tm_min:02} {'AM' if at.tm_hour < 12 else 'PM'}"
    days = _ordinal(at) - _ordinal(today)
    if days <= 0:
        return clock
    if days == 1:
        return f"tomorrow {clock}"
    if days < 7:
        return f"{WEEKDAYS[at.tm_wday]} {clock}"
    return f"{MONTHS[at.tm_mon - 1]} {at.tm_mday} {clock}"
