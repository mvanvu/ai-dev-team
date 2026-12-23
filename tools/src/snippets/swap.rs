//! Puts a new file in a board's place without destroying a version of the board that nobody read: the two change
//! places in one step, so what a writer left there up to that step comes out whole.

use std::io;
use std::path::Path;

#[cfg(any(target_os = "linux", target_os = "android", target_os = "macos"))]
fn renamed(from: &Path, to: &Path, exchange: bool) -> io::Result<()> {
    use std::os::unix::ffi::OsStrExt;
    let c = |p: &Path| std::ffi::CString::new(p.as_os_str().as_bytes()).map_err(|_| io::Error::from(io::ErrorKind::InvalidInput));
    let (from, to) = (c(from)?, c(to)?);
    // RENAME_NOREPLACE and RENAME_EXCHANGE, by number: not every libc names the call
    #[cfg(not(target_os = "macos"))]
    let done = unsafe {
        let flags: libc::c_uint = if exchange { 2 } else { 1 };
        libc::syscall(libc::SYS_renameat2, libc::AT_FDCWD, from.as_ptr(), libc::AT_FDCWD, to.as_ptr(), flags)
    };
    #[cfg(target_os = "macos")]
    let done = unsafe { libc::renamex_np(from.as_ptr(), to.as_ptr(), if exchange { libc::RENAME_SWAP } else { libc::RENAME_EXCL }) };
    if done == 0 {
        Ok(())
    } else {
        Err(io::Error::last_os_error())
    }
}

#[cfg(not(any(target_os = "linux", target_os = "android", target_os = "macos")))]
fn renamed(_: &Path, _: &Path, _: bool) -> io::Result<()> {
    Err(io::ErrorKind::Unsupported.into())
}

/// The system or the file system has no such rename.
fn unsupported(e: &io::Error) -> bool {
    #[cfg(unix)]
    if e.raw_os_error().is_some_and(|code| [libc::ENOSYS, libc::EINVAL, libc::ENOTSUP].contains(&code)) {
        return true;
    }
    e.kind() == io::ErrorKind::Unsupported
}

/// Moves `new` to `at`, where nothing may stand.
pub fn place(new: &Path, at: &Path) -> io::Result<()> {
    match renamed(new, at, false) {
        Err(e) if unsupported(&e) && at.symlink_metadata().is_ok() => Err(io::ErrorKind::AlreadyExists.into()),
        Err(e) if unsupported(&e) => std::fs::rename(new, at),
        done => done,
    }
}

/// Puts `new` in the board's place. What the board was stays: at `new` after an exchange, else as the link `spare`,
/// which misses a board that a writer renamed there between the link and the rename.
pub fn put(new: &Path, board: &Path, spare: &Path) -> io::Result<()> {
    match renamed(new, board, true) {
        Err(e) if unsupported(&e) => {
            let _ = std::fs::hard_link(board, spare);
            std::fs::rename(new, board)
        }
        done => done,
    }
}

/// Puts `new` in the board's place when the board holds `read`, and what the board was is then at `new`. False: the
/// board holds other text and stands as it is, with `new` back at its own place.
pub fn put_if(new: &Path, board: &Path, read: &[u8]) -> io::Result<bool> {
    match renamed(new, board, true) {
        Ok(()) => {
            if std::fs::read(new).is_ok_and(|was| was == read) {
                return Ok(true);
            }
            renamed(new, board, true).map(|()| false)
        }
        Err(e) if unsupported(&e) => {
            if std::fs::read(board)? != read {
                return Ok(false);
            }
            std::fs::rename(new, board).map(|()| true)
        }
        Err(e) => Err(e),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dir(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("ai-dev-team-swap-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn a_board_written_since_it_was_read_is_never_replaced() {
        let dir = dir("put-if");
        let (new, board) = (dir.join("new"), dir.join("board"));
        let text = |p: &Path| std::fs::read_to_string(p).unwrap();
        std::fs::write(&board, "read").unwrap();
        std::fs::write(&new, "compacted").unwrap();
        assert!(put_if(&new, &board, b"read").unwrap());
        assert_eq!((text(&board).as_str(), text(&new).as_str()), ("compacted", "read"));

        std::fs::write(&board, "written since").unwrap();
        std::fs::write(&new, "compacted").unwrap();
        assert!(!put_if(&new, &board, b"read").unwrap());
        assert_eq!((text(&board).as_str(), text(&new).as_str()), ("written since", "compacted"));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn what_the_board_was_comes_out_whole_and_nothing_is_placed_over_a_file() {
        let dir = dir("put");
        let (new, board, spare) = (dir.join("new"), dir.join("board"), dir.join("spare"));
        std::fs::write(&board, "old").unwrap();
        std::fs::write(&new, "merged").unwrap();
        put(&new, &board, &spare).unwrap();
        assert_eq!(std::fs::read_to_string(&board).unwrap(), "merged");
        let was = if new.exists() { &new } else { &spare };
        assert_eq!(std::fs::read_to_string(was).unwrap(), "old");

        std::fs::write(&new, "other").unwrap();
        let refused = place(&new, &board).unwrap_err();
        assert_eq!(refused.kind(), io::ErrorKind::AlreadyExists);
        assert_eq!(std::fs::read_to_string(&board).unwrap(), "merged");
        place(&new, &dir.join("free")).unwrap();
        assert_eq!(std::fs::read_to_string(dir.join("free")).unwrap(), "other");
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
