//! The lock Claude Code (2.1.358, seen with inotify) holds while it saves its config: a folder `<config>.lock` beside
//! the path it opens, also when that is a link to another place. One older than STALE belongs to a dead process and is
//! taken over; Claude Code waits about 1.5 s for a younger one, then saves without it.

use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime};

const STALE: Duration = Duration::from_secs(10);
const WAIT: Duration = Duration::from_secs(2);
const POLL: Duration = Duration::from_millis(5);

pub struct Lock {
    path: PathBuf,
    taken: Option<SystemTime>,
}

fn mtime(path: &Path) -> Option<SystemTime> {
    fs::metadata(path).and_then(|m| m.modified()).ok()
}

impl Lock {
    /// None when another process kept it for WAIT, or the folder cannot be written
    pub fn of(config: &Path) -> Option<Lock> {
        let path = PathBuf::from(format!("{}.lock", config.display()));
        let started = Instant::now();
        loop {
            match fs::create_dir(&path) {
                Ok(()) => {
                    let taken = mtime(&path);
                    return Some(Lock { path, taken });
                }
                Err(e) if e.kind() == ErrorKind::AlreadyExists => {}
                Err(_) => return None,
            }
            let stale = mtime(&path)
                .and_then(|m| m.elapsed().ok())
                .is_some_and(|age| age > STALE);
            if stale && fs::remove_dir(&path).is_ok() {
                continue;
            }
            if started.elapsed() >= WAIT {
                return None;
            }
            std::thread::sleep(POLL);
        }
    }

    /// false once another process took it over: this one slept for longer than STALE
    pub fn held(&self) -> bool {
        self.taken.is_some() && mtime(&self.path) == self.taken
    }
}

impl Drop for Lock {
    fn drop(&mut self) {
        if self.held() {
            let _ = fs::remove_dir(&self.path);
        }
    }
}
