//! Paths, folders and processes as the account helper needs them on every platform.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

pub fn cwd() -> String {
    std::env::current_dir()
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_else(|_| ".".into())
}

/// Python's `os.path.abspath`: absolute and normalized, symbolic links left as they are.
#[cfg(not(windows))]
pub fn abspath(path: &str) -> String {
    let joined = if path.starts_with('/') {
        path.to_string()
    } else {
        format!("{}/{}", cwd(), path)
    };
    normpath(&joined)
}

#[cfg(windows)]
pub fn abspath(path: &str) -> String {
    let p = if path.is_empty() {
        cwd()
    } else {
        path.to_string()
    };
    std::path::absolute(&p)
        .map(|a| a.to_string_lossy().into_owned())
        .unwrap_or(p)
}

/// posixpath.normpath
#[cfg(not(windows))]
pub fn normpath(path: &str) -> String {
    if path.is_empty() {
        return ".".into();
    }
    let lead = if path.starts_with("//") && !path.starts_with("///") {
        2
    } else if path.starts_with('/') {
        1
    } else {
        0
    };
    let mut parts: Vec<&str> = Vec::new();
    for part in path.split('/') {
        if part.is_empty() || part == "." {
            continue;
        }
        if part != ".." || (lead == 0 && parts.is_empty()) || parts.last() == Some(&"..") {
            parts.push(part);
        } else if !parts.is_empty() {
            parts.pop();
        }
    }
    let joined = format!("{}{}", "/".repeat(lead), parts.join("/"));
    if joined.is_empty() {
        ".".into()
    } else {
        joined
    }
}

/// Python's `os.path.realpath`: symbolic links resolved where the path exists, the rest kept as written.
pub fn realpath(path: &str) -> String {
    let abs = abspath(path);
    if let Ok(real) = fs::canonicalize(&abs) {
        return strip_verbatim(real);
    }
    let mut tail: Vec<String> = Vec::new();
    let mut head = PathBuf::from(&abs);
    loop {
        let Some(name) = head.file_name().map(|n| n.to_string_lossy().into_owned()) else {
            return abs;
        };
        tail.push(name);
        if !head.pop() {
            return abs;
        }
        if let Ok(real) = fs::canonicalize(&head) {
            let mut out = PathBuf::from(strip_verbatim(real));
            for part in tail.iter().rev() {
                out.push(part);
            }
            return out.to_string_lossy().into_owned();
        }
    }
}

fn strip_verbatim(p: PathBuf) -> String {
    plain_path(p.to_string_lossy().into_owned())
}

/// a Windows path without the `\\?\` that canonicalize puts before it
fn plain_path(s: String) -> String {
    match s.strip_prefix(r"\\?\") {
        Some(rest) => match rest.strip_prefix(r"UNC\") {
            Some(share) => format!(r"\\{share}"),
            None => rest.to_string(),
        },
        None => s,
    }
}

pub fn lexists(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok()
}

/// a symbolic link or, on Windows, a junction: removed itself, never followed
pub fn is_link(path: &Path) -> bool {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return false;
    };
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        meta.file_type().is_symlink() || meta.file_attributes() & 0x400 != 0
    }
    #[cfg(not(windows))]
    meta.file_type().is_symlink()
}

fn is_real_dir(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| m.is_dir())
}

pub fn unlink_link(path: &Path) -> io::Result<()> {
    fs::remove_file(path).or_else(|_| fs::remove_dir(path))
}

fn entries(path: &Path) -> io::Result<Vec<PathBuf>> {
    fs::read_dir(path)?.map(|e| e.map(|e| e.path())).collect()
}

/// an account folder holds links to the shared Claude folder (folders by junction on Windows): a link is removed
/// itself, never followed, so nothing shared is deleted
pub fn remove_folder(path: &Path) -> io::Result<()> {
    let list = match entries(path) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(()),
        other => other?,
    };
    for entry in list {
        if is_link(&entry) {
            unlink_link(&entry)?;
        } else if is_real_dir(&entry) {
            remove_folder(&entry)?;
        } else if let Err(e) = fs::remove_file(&entry) {
            if e.kind() != io::ErrorKind::PermissionDenied {
                return Err(e);
            }
            // a read-only file on Windows
            let mut perms = fs::metadata(&entry)?.permissions();
            #[allow(clippy::permissions_set_readonly_false)]
            perms.set_readonly(false);
            fs::set_permissions(&entry, perms)?;
            fs::remove_file(&entry)?;
        }
    }
    fs::remove_dir(path)
}

fn same_content(a: &Path, b: &Path) -> bool {
    let (Ok(ma), Ok(mb)) = (fs::metadata(a), fs::metadata(b)) else {
        return false;
    };
    if !ma.is_file() || !mb.is_file() || ma.len() != mb.len() {
        return false;
    }
    matches!((fs::read(a), fs::read(b)), (Ok(x), Ok(y)) if x == y)
}

fn copy_tree(src: &Path, dst: &Path) -> io::Result<()> {
    let meta = fs::symlink_metadata(src)?;
    if meta.file_type().is_symlink() {
        let target = fs::read_link(src)?;
        #[cfg(unix)]
        return std::os::unix::fs::symlink(target, dst);
        #[cfg(windows)]
        return if fs::metadata(src).is_ok_and(|m| m.is_dir()) {
            std::os::windows::fs::symlink_dir(target, dst)
        } else {
            std::os::windows::fs::symlink_file(target, dst)
        };
    }
    if meta.is_dir() {
        fs::create_dir(dst)?;
        for entry in entries(src)? {
            copy_tree(&entry, &dst.join(entry.file_name().unwrap_or_default()))?;
        }
        Ok(())
    } else {
        fs::copy(src, dst).map(|_| ())
    }
}

/// shutil.move: a rename, else (another file system) a copy and a delete
fn move_entry(src: &Path, dst: &Path) -> io::Result<()> {
    if fs::rename(src, dst).is_ok() {
        return Ok(());
    }
    copy_tree(src, dst)?;
    if is_link(src) || !is_real_dir(src) {
        fs::remove_file(src)
    } else {
        fs::remove_dir_all(src)
    }
}

/// merge <src> into <dst>: what <dst> lacks moves over, the same content twice is dropped, a different file of the
/// same name stays in <src> (named on stderr); true when <src> ended empty and was removed
pub fn merge_into(src: &Path, dst: &Path) -> io::Result<bool> {
    let mut whole = true;
    for entry in entries(src)? {
        let target = dst.join(entry.file_name().unwrap_or_default());
        let entry_file = fs::symlink_metadata(&entry).is_ok_and(|m| m.is_file());
        if !is_link(&entry)
            && is_real_dir(&entry)
            && target.is_dir()
            && !fs::symlink_metadata(&target).is_ok_and(|m| m.file_type().is_symlink())
        {
            whole = merge_into(&entry, &target)? && whole;
        } else if !lexists(&target) {
            move_entry(&entry, &target)?;
        } else if entry_file && target.is_file() && same_content(&entry, &target) {
            fs::remove_file(&entry)?;
        } else {
            eprintln!(
                "ai-dev-team: {} differs from {}; left in place",
                entry.display(),
                target.display()
            );
            whole = false;
        }
    }
    if whole {
        fs::remove_dir(src)?;
    }
    Ok(whole)
}

/// the process runs: on POSIX a signal 0 tells; on Windows the process is opened
pub fn alive(pid: i64) -> bool {
    if pid <= 0 || pid > i64::from(i32::MAX) {
        return false;
    }
    #[cfg(unix)]
    {
        // SAFETY: signal 0 only checks that the process exists
        if unsafe { libc::kill(pid as libc::pid_t, 0) } == 0 {
            return true;
        }
        io::Error::last_os_error().raw_os_error() == Some(libc::EPERM)
    }
    #[cfg(windows)]
    {
        win::alive(pid as u32)
    }
}

/// the parent process; None where the platform keeps no parent link (Windows)
pub fn parent_pid() -> Option<i64> {
    #[cfg(unix)]
    {
        // SAFETY: getppid has no preconditions
        Some(i64::from(unsafe { libc::getppid() }))
    }
    #[cfg(windows)]
    {
        None
    }
}

#[cfg(windows)]
mod win {
    #[link(name = "kernel32")]
    extern "system" {
        fn OpenProcess(access: u32, inherit: i32, pid: u32) -> isize;
        fn WaitForSingleObject(handle: isize, millis: u32) -> u32;
        fn CloseHandle(handle: isize) -> i32;
        fn GetLastError() -> u32;
    }
    const SYNCHRONIZE: u32 = 0x0010_0000;
    const QUERY_LIMITED: u32 = 0x1000;
    const ACCESS_DENIED: u32 = 5;
    const WAIT_TIMEOUT: u32 = 0x102;

    pub fn alive(pid: u32) -> bool {
        // SAFETY: the handle is checked and closed; the calls touch no memory of ours
        unsafe {
            let handle = OpenProcess(SYNCHRONIZE | QUERY_LIMITED, 0, pid);
            if handle == 0 {
                return GetLastError() == ACCESS_DENIED;
            }
            let running = WaitForSingleObject(handle, 0) == WAIT_TIMEOUT;
            CloseHandle(handle);
            running
        }
    }
}

/// write `text` to a new file with mode 0600 (before the umask); `exclusive` fails when it exists
pub fn write_private(path: &Path, text: &str, exclusive: bool) -> io::Result<()> {
    use std::io::Write;
    let mut options = fs::OpenOptions::new();
    options.write(true);
    if exclusive {
        options.create_new(true);
    } else {
        options.create(true).truncate(true);
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options.open(path)?.write_all(text.as_bytes())
}

pub fn pid() -> u32 {
    std::process::id()
}

#[cfg(test)]
mod tests {
    #[test]
    fn plain_path_drops_the_verbatim_prefix() {
        for (path, plain) in [
            (r"\\?\C:\work\x", r"C:\work\x"),
            (r"\\?\UNC\server\share\x", r"\\server\share\x"),
            (r"\\server\share\x", r"\\server\share\x"),
            ("/home/x", "/home/x"),
        ] {
            assert_eq!(super::plain_path(path.into()), plain);
        }
    }
}
