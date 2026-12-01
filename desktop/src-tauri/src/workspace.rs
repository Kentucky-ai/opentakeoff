//! "Move workspace…": move the workspace folder somewhere else (another disk, a synced folder).
//!
//! The server must be stopped and the workspace lock released before [`move_workspace`] runs; the shell restarts the
//! server on the new location afterwards. A rename is used when source and target are on one volume; otherwise the
//! tree is copied, verified by file count and size, and only then is the source removed.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

pub const MOVED_FOLDER_NAME: &str = "OpenTakeoff workspace";

/// The folder the workspace ends up in when the person picks `picked`: the picked folder itself when it is empty,
/// else a new `OpenTakeoff workspace` folder inside it.
pub fn target_for(picked: &Path) -> PathBuf {
    let empty = fs::read_dir(picked).map(|mut d| d.next().is_none()).unwrap_or(false);
    if empty { picked.to_path_buf() } else { picked.join(MOVED_FOLDER_NAME) }
}

fn canonical_or_self(p: &Path) -> PathBuf {
    // Canonicalise the nearest existing ancestor, so a not-yet-created target still compares correctly.
    let mut existing = p.to_path_buf();
    let mut rest = Vec::new();
    while !existing.exists() {
        match (existing.file_name().map(|n| n.to_owned()), existing.parent()) {
            (Some(name), Some(parent)) => {
                rest.push(name);
                existing = parent.to_path_buf();
            }
            _ => return p.to_path_buf(),
        }
    }
    let mut out = fs::canonicalize(&existing).unwrap_or(existing);
    for name in rest.into_iter().rev() {
        out.push(name);
    }
    out
}

/// Why a move is refused before anything is touched.
pub fn check_move(from: &Path, to: &Path) -> Result<(), String> {
    let (a, b) = (canonical_or_self(from), canonical_or_self(to));
    if a == b {
        return Err("that is already the workspace folder".into());
    }
    if b.starts_with(&a) {
        return Err("the new location is inside the current workspace".into());
    }
    if a.starts_with(&b) {
        return Err("the new location contains the current workspace".into());
    }
    if to.exists() && fs::read_dir(to).map(|mut d| d.next().is_some()).unwrap_or(true) {
        return Err(format!("{} is not empty", to.display()));
    }
    Ok(())
}

fn copy_tree(from: &Path, to: &Path) -> io::Result<(u64, u64)> {
    let (mut files, mut bytes) = (0u64, 0u64);
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        let dest = to.join(entry.file_name());
        if kind.is_dir() {
            let (f, b) = copy_tree(&entry.path(), &dest)?;
            files += f;
            bytes += b;
        } else if kind.is_symlink() {
            let target = fs::read_link(entry.path())?;
            #[cfg(unix)]
            std::os::unix::fs::symlink(&target, &dest)?;
            #[cfg(windows)]
            {
                if entry.path().is_dir() {
                    std::os::windows::fs::symlink_dir(&target, &dest)?;
                } else {
                    std::os::windows::fs::symlink_file(&target, &dest)?;
                }
            }
            files += 1;
        } else {
            bytes += fs::copy(entry.path(), &dest)?;
            files += 1;
        }
    }
    Ok((files, bytes))
}

fn measure(dir: &Path) -> io::Result<(u64, u64)> {
    let (mut files, mut bytes) = (0u64, 0u64);
    for entry in fs::read_dir(dir)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        if kind.is_dir() {
            let (f, b) = measure(&entry.path())?;
            files += f;
            bytes += b;
        } else {
            files += 1;
            if !kind.is_symlink() {
                bytes += entry.metadata()?.len();
            }
        }
    }
    Ok((files, bytes))
}

/// Move `from` to `to` (which must not exist or be empty). Returns the final location.
pub fn move_workspace(from: &Path, to: &Path) -> io::Result<PathBuf> {
    check_move(from, to).map_err(|m| io::Error::new(io::ErrorKind::InvalidInput, m))?;
    if !from.exists() {
        fs::create_dir_all(to)?;
        return Ok(to.to_path_buf());
    }
    if to.exists() {
        fs::remove_dir(to)?; // empty (checked): rename needs the target name free
    }
    if let Some(parent) = to.parent() {
        fs::create_dir_all(parent)?;
    }
    match fs::rename(from, to) {
        Ok(()) => return Ok(to.to_path_buf()),
        Err(_) => {} // different volume (or a platform that refuses): copy instead
    }
    let expected = measure(from)?;
    let copied = match copy_tree(from, to) {
        Ok(c) => c,
        Err(e) => {
            let _ = fs::remove_dir_all(to);
            return Err(e);
        }
    };
    if copied != expected || measure(to)? != expected {
        let _ = fs::remove_dir_all(to);
        return Err(io::Error::other("copy verification failed; the workspace was left where it was"));
    }
    fs::remove_dir_all(from)?;
    Ok(to.to_path_buf())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn populate(dir: &Path) {
        fs::create_dir_all(dir.join("projects/p1")).unwrap();
        fs::write(dir.join("projects/p1/model.json"), b"{\"a\":1}").unwrap();
        fs::write(dir.join("users.json"), b"[]").unwrap();
    }

    #[test]
    fn moves_into_a_new_folder_and_keeps_content() {
        let root = tempfile::tempdir().unwrap();
        let from = root.path().join("workspace");
        populate(&from);
        let to = root.path().join("disk2/ws");
        assert_eq!(move_workspace(&from, &to).unwrap(), to);
        assert!(!from.exists());
        assert_eq!(fs::read(to.join("projects/p1/model.json")).unwrap(), b"{\"a\":1}");
    }

    #[test]
    fn copy_fallback_matches_the_source() {
        let root = tempfile::tempdir().unwrap();
        let from = root.path().join("a");
        populate(&from);
        let to = root.path().join("b");
        assert_eq!(copy_tree(&from, &to).unwrap(), measure(&from).unwrap());
        assert_eq!(measure(&to).unwrap(), (2, 7 + 2));
    }

    #[test]
    fn refuses_nested_same_and_non_empty_targets() {
        let root = tempfile::tempdir().unwrap();
        let from = root.path().join("workspace");
        populate(&from);
        assert!(check_move(&from, &from).is_err());
        assert!(check_move(&from, &from.join("inner")).is_err());
        assert!(check_move(&from, root.path()).is_err());
        let full = root.path().join("full");
        fs::create_dir_all(&full).unwrap();
        fs::write(full.join("x"), b"x").unwrap();
        assert!(check_move(&from, &full).unwrap_err().contains("not empty"));
        assert!(from.join("users.json").exists(), "nothing touched");
    }

    #[test]
    fn picked_folder_is_used_when_empty_else_a_subfolder() {
        let root = tempfile::tempdir().unwrap();
        let empty = root.path().join("empty");
        fs::create_dir_all(&empty).unwrap();
        assert_eq!(target_for(&empty), empty);
        fs::write(root.path().join("file"), b"").unwrap();
        assert_eq!(target_for(root.path()), root.path().join(MOVED_FOLDER_NAME));
    }
}
