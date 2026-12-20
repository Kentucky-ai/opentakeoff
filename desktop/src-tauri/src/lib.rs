//! OpenTakeoff desktop shell.
//!
//! The windowless parts live here so they can be unit-tested and reused by the headless `otp-launcher` binary:
//!
//! * [`paths`] — where the workspace, cache, logs and settings live, and where the bundled runtime is.
//! * [`secrets`] — per-install secrets in the OS keychain (never in files).
//! * [`lock`] — the workspace lock that keeps two copies of the app off one workspace.
//! * [`launcher`] — start the local server, read its port, wait for health, stop it and its whole process tree.
//! * [`workspace`] — moving the workspace to another folder.
//! * [`close`] — the page's waiting saves are sent before the window closes.
//!
//! The Tauri window, menu and single-instance handling are in `shell` (feature `shell`).

pub mod close;
pub mod http;
pub mod launcher;
pub mod lock;
pub mod paths;
pub mod portal;
pub mod procs;
pub mod secrets;
pub mod updates;
pub mod workspace;

#[cfg(all(feature = "shell", target_os = "linux"))]
pub mod portal_gtk;
#[cfg(feature = "shell")]
pub mod shell;
