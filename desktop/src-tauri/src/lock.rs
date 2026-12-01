//! The workspace lock: one running app per workspace.
//!
//! The lock is an OS file lock (`File::try_lock`, LockFileEx / flock) on a file next to the workspace,
//! `<workspace>.opentakeoff-lock`, not inside it: the backend treats a non-empty workspace as real data (restore
//! refuses one), so the workspace folder itself stays untouched. The OS drops the lock when the holder exits or
//! crashes, so a stale lock file never blocks a later start. The holder writes its process id into the file for the
//! error message only; the lock, not the file's content, is what counts.

use std::fs::{self, File, OpenOptions, TryLockError};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

#[derive(Debug)]
pub struct WorkspaceLock {
    file: File,
    path: PathBuf,
}

#[derive(Debug)]
pub enum LockError {
    /// Another process holds the lock. `holder` is its process id when it could be read.
    Busy { lock_file: PathBuf, holder: Option<u32> },
    Io(io::Error),
}

impl std::fmt::Display for LockError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            LockError::Busy { lock_file, holder } => {
                write!(f, "this workspace is already open in another copy of OpenTakeoff")?;
                if let Some(pid) = holder {
                    write!(f, " (process {pid})")?;
                }
                write!(f, "; close it first. Lock: {}", lock_file.display())
            }
            LockError::Io(e) => write!(f, "could not lock the workspace: {e}"),
        }
    }
}

impl std::error::Error for LockError {}

impl From<io::Error> for LockError {
    fn from(e: io::Error) -> Self {
        LockError::Io(e)
    }
}

/// `<parent>/<workspace name>.opentakeoff-lock`.
pub fn lock_path(workspace: &Path) -> PathBuf {
    let name = workspace.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "workspace".into());
    workspace.with_file_name(format!("{name}.opentakeoff-lock"))
}

fn read_holder(path: &Path) -> Option<u32> {
    let mut text = String::new();
    File::open(path).ok()?.read_to_string(&mut text).ok()?;
    text.lines().find_map(|l| l.strip_prefix("pid=")).and_then(|v| v.trim().parse().ok())
}

impl WorkspaceLock {
    /// Take the lock for `workspace` (created if missing), or report who has it.
    pub fn acquire(workspace: &Path) -> Result<WorkspaceLock, LockError> {
        fs::create_dir_all(workspace)?;
        let path = lock_path(workspace);
        let mut file = OpenOptions::new().read(true).write(true).create(true).truncate(false).open(&path)?;
        match file.try_lock() {
            Ok(()) => {}
            Err(TryLockError::WouldBlock) => {
                return Err(LockError::Busy { holder: read_holder(&path), lock_file: path });
            }
            Err(TryLockError::Error(e)) => return Err(LockError::Io(e)),
        }
        file.set_len(0)?;
        file.seek(SeekFrom::Start(0))?;
        writeln!(file, "pid={}", std::process::id())?;
        writeln!(file, "workspace={}", workspace.display())?;
        file.flush()?;
        Ok(WorkspaceLock { file, path })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Release the lock and remove the lock file (best effort: another process may already be waiting on it).
    pub fn release(self) {
        let WorkspaceLock { file, path } = self;
        let _ = file.unlock();
        drop(file);
        let _ = fs::remove_file(path);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lock_file_sits_next_to_the_workspace_not_inside() {
        let p = lock_path(Path::new("/data/OpenTakeoff/workspace"));
        assert_eq!(p, Path::new("/data/OpenTakeoff/workspace.opentakeoff-lock"));
    }

    #[test]
    fn second_acquire_is_refused_until_released() {
        let dir = tempfile::tempdir().unwrap();
        let ws = dir.path().join("workspace");
        let held = WorkspaceLock::acquire(&ws).unwrap();
        assert!(ws.is_dir());
        assert_eq!(fs::read_dir(&ws).unwrap().count(), 0, "workspace stays empty");
        match WorkspaceLock::acquire(&ws) {
            Err(LockError::Busy { lock_file, .. }) => assert_eq!(lock_file, held.path()),
            other => panic!("expected Busy, got {other:?}"),
        }
        held.release();
        let again = WorkspaceLock::acquire(&ws).expect("free after release");
        drop(again);
        // Dropping (or a crash) releases the OS lock even though the file is left behind.
        assert!(lock_path(&ws).exists());
        WorkspaceLock::acquire(&ws).expect("stale lock file does not block");
    }

    #[test]
    fn busy_error_names_the_holder() {
        let dir = tempfile::tempdir().unwrap();
        let ws = dir.path().join("w");
        let _held = WorkspaceLock::acquire(&ws).unwrap();
        let err = WorkspaceLock::acquire(&ws).unwrap_err();
        let text = err.to_string();
        assert!(text.contains("already open"), "{text}");
        // Windows' byte-range lock keeps others from reading the file, so the pid is best effort there.
        if cfg!(unix) {
            assert!(text.contains(&std::process::id().to_string()), "{text}");
        }
    }

    #[test]
    fn different_workspaces_lock_independently() {
        let dir = tempfile::tempdir().unwrap();
        let _a = WorkspaceLock::acquire(&dir.path().join("a")).unwrap();
        let _b = WorkspaceLock::acquire(&dir.path().join("b")).unwrap();
    }
}
