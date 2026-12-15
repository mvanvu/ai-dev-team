//! Times as the helper reads and shows them: ISO stamps (Python's `datetime.fromisoformat`) and reset clocks on the
//! local clock.

use std::time::{SystemTime, UNIX_EPOCH};

pub fn now_ms() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64() * 1000.0)
        .unwrap_or(0.0)
}

/// Days since 1970-01-01 of a proleptic Gregorian date.
pub fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = y.div_euclid(400);
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe - 719_468
}

fn days_in_month(y: i64, m: i64) -> i64 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        _ if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 => 29,
        _ => 28,
    }
}

struct Cursor<'a> {
    b: &'a [u8],
    at: usize,
}

impl Cursor<'_> {
    fn digits(&mut self, n: usize) -> Option<i64> {
        let part = self.b.get(self.at..self.at + n)?;
        if !part.iter().all(u8::is_ascii_digit) {
            return None;
        }
        self.at += n;
        Some(part.iter().fold(0, |acc, d| acc * 10 + i64::from(d - b'0')))
    }
    fn eat(&mut self, c: u8) -> bool {
        if self.b.get(self.at) == Some(&c) {
            self.at += 1;
            true
        } else {
            false
        }
    }
    fn done(&self) -> bool {
        self.at >= self.b.len()
    }
}

/// HH[:MM[:SS[.f]]] (or without colons): (seconds, microseconds)
fn clock_part(c: &mut Cursor, limit_hours: i64) -> Option<(i64, i64)> {
    let h = c.digits(2)?;
    let mut secs = h * 3600;
    let mut micro = 0;
    if h >= limit_hours {
        return None;
    }
    if c.done() || matches!(c.b[c.at], b'+' | b'-') {
        return Some((secs, 0));
    }
    let colons = c.eat(b':');
    let m = c.digits(2)?;
    if m > 59 {
        return None;
    }
    secs += m * 60;
    if c.done() || matches!(c.b[c.at], b'+' | b'-') {
        return Some((secs, 0));
    }
    if colons && !c.eat(b':') {
        return None;
    }
    let s = c.digits(2)?;
    if s > 59 {
        return None;
    }
    secs += s;
    if c.eat(b'.') || c.eat(b',') {
        let start = c.at;
        while c.at < c.b.len() && c.b[c.at].is_ascii_digit() {
            c.at += 1;
        }
        let frac = &c.b[start..c.at];
        if frac.is_empty() {
            return None;
        }
        let mut six = 0;
        for i in 0..6 {
            six = six * 10 + frac.get(i).map_or(0, |d| i64::from(d - b'0'));
        }
        micro = six;
    }
    Some((secs, micro))
}

/// Python's `datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() * 1000`; None where it raises.
pub fn parse_ms(stamp: &str) -> Option<f64> {
    let s = stamp.replace('Z', "+00:00");
    let b = s.as_bytes();
    let mut c = Cursor { b, at: 0 };
    let y = c.digits(4)?;
    let extended = c.eat(b'-');
    let m = c.digits(2)?;
    if extended && !c.eat(b'-') {
        return None;
    }
    let d = c.digits(2)?;
    if y < 1 || !(1..=12).contains(&m) || d < 1 || d > days_in_month(y, m) {
        return None;
    }
    let days = days_from_civil(y, m, d);
    let (mut secs, mut micro, mut offset) = (0, 0, None);
    if !c.done() {
        let sep_len = s[c.at..].chars().next()?.len_utf8();
        c.at += sep_len;
        let (t, us) = clock_part(&mut c, 24)?;
        secs = t;
        micro = us;
        if !c.done() {
            let sign = match c.b[c.at] {
                b'+' => 1,
                b'-' => -1,
                _ => return None,
            };
            c.at += 1;
            let (off, off_us) = clock_part(&mut c, 24)?;
            offset = Some(sign * (off * 1_000_000 + off_us));
        }
        if !c.done() {
            return None;
        }
    }
    let wall = (days * 86_400 + secs) * 1_000_000 + micro;
    match offset {
        Some(off) => Some((wall - off) as f64 / 1e6 * 1000.0),
        None => {
            let local = local_to_utc(days * 86_400 + secs)?;
            Some((local as f64 + micro as f64 / 1e6) * 1000.0)
        }
    }
}

pub struct Local {
    pub year: i64,
    pub month: i64,
    pub day: i64,
    pub hour: i64,
    pub minute: i64,
    /// 0 is Sunday
    pub wday: i64,
}

/// `datetime.fromtimestamp(ms / 1000)` on the local clock.
pub fn local_time(ms: f64) -> Option<Local> {
    let micro = (ms * 1000.0).round();
    let secs = (micro / 1e6).floor();
    if !secs.is_finite() || secs.abs() > 1e14 {
        return None;
    }
    sys_local(secs as i64)
}

#[cfg(unix)]
fn sys_local(secs: i64) -> Option<Local> {
    let t = secs as libc::time_t;
    // SAFETY: localtime_r writes only into the zeroed struct it is given
    let mut tm: libc::tm = unsafe { std::mem::zeroed() };
    if unsafe { libc::localtime_r(&t, &mut tm) }.is_null() {
        return None;
    }
    Some(Local {
        year: i64::from(tm.tm_year) + 1900,
        month: i64::from(tm.tm_mon) + 1,
        day: i64::from(tm.tm_mday),
        hour: i64::from(tm.tm_hour),
        minute: i64::from(tm.tm_min),
        wday: i64::from(tm.tm_wday),
    })
}

/// a naive local wall time (seconds as if UTC) to seconds since the epoch
#[cfg(unix)]
fn local_to_utc(wall: i64) -> Option<i64> {
    let days = wall.div_euclid(86_400);
    let rest = wall.rem_euclid(86_400);
    let (y, m, d) = civil_from_days(days);
    // SAFETY: mktime reads and normalizes the zeroed struct it is given
    let mut tm: libc::tm = unsafe { std::mem::zeroed() };
    tm.tm_year = (y - 1900) as libc::c_int;
    tm.tm_mon = (m - 1) as libc::c_int;
    tm.tm_mday = d as libc::c_int;
    tm.tm_hour = (rest / 3600) as libc::c_int;
    tm.tm_min = (rest % 3600 / 60) as libc::c_int;
    tm.tm_sec = (rest % 60) as libc::c_int;
    tm.tm_isdst = -1;
    let t = unsafe { libc::mktime(&mut tm) };
    Some(t as i64)
}

#[cfg(windows)]
mod win {
    #[repr(C)]
    #[derive(Default, Clone, Copy)]
    pub struct SystemTime {
        pub year: u16,
        pub month: u16,
        pub wday: u16,
        pub day: u16,
        pub hour: u16,
        pub minute: u16,
        pub second: u16,
        pub millis: u16,
    }
    #[link(name = "kernel32")]
    extern "system" {
        pub fn FileTimeToSystemTime(ft: *const u64, st: *mut SystemTime) -> i32;
        pub fn SystemTimeToFileTime(st: *const SystemTime, ft: *mut u64) -> i32;
        pub fn SystemTimeToTzSpecificLocalTime(
            tz: *const u8,
            utc: *const SystemTime,
            local: *mut SystemTime,
        ) -> i32;
        pub fn TzSpecificLocalTimeToSystemTime(
            tz: *const u8,
            local: *const SystemTime,
            utc: *mut SystemTime,
        ) -> i32;
    }
    pub const EPOCH_DIFF: i64 = 11_644_473_600;
}

#[cfg(windows)]
fn sys_local(secs: i64) -> Option<Local> {
    let ft = ((secs + win::EPOCH_DIFF) * 10_000_000) as u64;
    let (mut utc, mut local) = (win::SystemTime::default(), win::SystemTime::default());
    // SAFETY: the calls read and write only the structs passed by pointer
    unsafe {
        if win::FileTimeToSystemTime(&ft, &mut utc) == 0
            || win::SystemTimeToTzSpecificLocalTime(std::ptr::null(), &utc, &mut local) == 0
        {
            return None;
        }
    }
    Some(Local {
        year: i64::from(local.year),
        month: i64::from(local.month),
        day: i64::from(local.day),
        hour: i64::from(local.hour),
        minute: i64::from(local.minute),
        wday: i64::from(local.wday),
    })
}

#[cfg(windows)]
fn local_to_utc(wall: i64) -> Option<i64> {
    let days = wall.div_euclid(86_400);
    let rest = wall.rem_euclid(86_400);
    let (y, m, d) = civil_from_days(days);
    let local = win::SystemTime {
        year: y as u16,
        month: m as u16,
        wday: 0,
        day: d as u16,
        hour: (rest / 3600) as u16,
        minute: (rest % 3600 / 60) as u16,
        second: (rest % 60) as u16,
        millis: 0,
    };
    let mut utc = win::SystemTime::default();
    let mut ft = 0u64;
    // SAFETY: the calls read and write only the structs passed by pointer
    unsafe {
        if win::TzSpecificLocalTimeToSystemTime(std::ptr::null(), &local, &mut utc) == 0
            || win::SystemTimeToFileTime(&utc, &mut ft) == 0
        {
            return None;
        }
    }
    Some(ft as i64 / 10_000_000 - win::EPOCH_DIFF)
}

pub fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (yoe + era * 400 + i64::from(m <= 2), m, d)
}

const WEEKDAYS: [&str; 7] = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS: [&str; 12] = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/// when a window resets, on the local clock: "3:40 PM", "tomorrow 9:00 AM", "Mon 9:00 AM", "Dec 17 9:00 AM"
pub fn reset_clock(resets_ms: Option<f64>, now: f64) -> String {
    let Some(resets) = resets_ms.filter(|r| *r > now) else {
        return String::new();
    };
    let (Some(at), Some(cur)) = (local_time(resets), local_time(now)) else {
        return String::new();
    };
    let hour12 = if at.hour % 12 == 0 { 12 } else { at.hour % 12 };
    let clock = format!(
        "{}:{:02} {}",
        hour12,
        at.minute,
        if at.hour < 12 { "AM" } else { "PM" }
    );
    let days =
        days_from_civil(at.year, at.month, at.day) - days_from_civil(cur.year, cur.month, cur.day);
    if days <= 0 {
        clock
    } else if days == 1 {
        format!("tomorrow {clock}")
    } else if days < 7 {
        format!("{} {clock}", WEEKDAYS[at.wday.rem_euclid(7) as usize])
    } else {
        format!("{} {} {clock}", MONTHS[(at.month - 1) as usize], at.day)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stamps_parse_as_python() {
        assert_eq!(parse_ms("1970-01-01T00:00:00Z"), Some(0.0));
        assert_eq!(parse_ms("2999-01-01T00:00:00Z"), Some(32_472_144_000_000.0));
        assert_eq!(
            parse_ms("2025-12-17T09:00:00.5+01:00"),
            Some(1_765_958_400_500.0)
        );
        assert_eq!(parse_ms("None"), None);
        assert_eq!(parse_ms("2025-02-30T00:00:00Z"), None);
        assert_eq!(parse_ms("20251217T090000Z"), Some(1_765_962_000_000.0));
    }
}
