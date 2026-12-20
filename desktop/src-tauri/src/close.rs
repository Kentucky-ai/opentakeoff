//! Closing the window without losing the last edit (W1).
//!
//! The canvas saves 700 ms after the last edit. Closing the window (or Quit) inside that wait lost the edit: the webview
//! went, and the server was stopped right after. Before it closes, the shell now asks the page to send every waiting save
//! (`window.__otpFlushSaves`, frontend/src/lib/unloadFlush.js) and waits until the page says they have landed, or a
//! timeout. The page has no IPC: it says so by navigating to [`FLUSHED_PATH`], which the navigation guard turns into
//! [`FlushWait::signal`] and never loads.

use std::sync::{Condvar, Mutex};
use std::time::{Duration, Instant};

/// The path the page navigates to once its saves are flushed (a signal, never a page).
pub const FLUSHED_PATH: &str = "/__otp_desktop/saves-flushed";

/// How long the close waits for the page at most: a save that cannot land in this time is not going to (the page keeps
/// retrying while it is open, and says so).
pub const FLUSH_TIMEOUT: Duration = Duration::from_secs(8);

/// The script the shell runs in the page before it closes the window. A page without the hook (the splash, an old build)
/// answers at once; the page's own timer answers if the flush hangs.
pub fn flush_js(timeout: Duration) -> String {
    let ms = timeout.as_millis().saturating_sub(500).max(100);
    format!(
        r#"(function(){{
  var said = false;
  var done = function(){{ if (said) return; said = true; try {{ location.href = '{FLUSHED_PATH}'; }} catch (e) {{}} }};
  try {{
    var p = window.__otpFlushSaves && window.__otpFlushSaves();
    if (p && typeof p.then === 'function') {{ p.then(done, done); setTimeout(done, {ms}); }} else {{ done(); }}
  }} catch (e) {{ done(); }}
}})();"#
    )
}

/// One close at a time waits for the page's answer.
#[derive(Default)]
pub struct FlushWait {
    done: Mutex<bool>,
    changed: Condvar,
}

impl FlushWait {
    /// Before asking the page: forget an earlier answer.
    pub fn arm(&self) {
        *self.done.lock().unwrap_or_else(|e| e.into_inner()) = false;
    }

    /// The page answered (the navigation guard saw [`FLUSHED_PATH`]).
    pub fn signal(&self) {
        *self.done.lock().unwrap_or_else(|e| e.into_inner()) = true;
        self.changed.notify_all();
    }

    /// Wait for the answer; true when it came before `timeout`.
    pub fn wait(&self, timeout: Duration) -> bool {
        let deadline = Instant::now() + timeout;
        let mut done = self.done.lock().unwrap_or_else(|e| e.into_inner());
        while !*done {
            let now = Instant::now();
            if now >= deadline {
                return false;
            }
            done = match self.changed.wait_timeout(done, deadline - now) {
                Ok((guard, _)) => guard,
                Err(e) => e.into_inner().0,
            };
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    #[test]
    fn the_script_flushes_and_answers_on_the_signal_path() {
        let js = flush_js(FLUSH_TIMEOUT);
        assert!(js.contains("window.__otpFlushSaves"));
        assert!(js.contains(FLUSHED_PATH));
        assert!(js.contains("setTimeout(done, 7500)"), "the page answers before the shell gives up");
        assert!(flush_js(Duration::from_millis(10)).contains("setTimeout(done, 100)"));
    }

    #[test]
    fn the_close_waits_for_the_answer() {
        let wait = Arc::new(FlushWait::default());
        wait.arm();
        let page = wait.clone();
        let t = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(50));
            page.signal();
        });
        let started = Instant::now();
        assert!(wait.wait(Duration::from_secs(5)));
        assert!(started.elapsed() >= Duration::from_millis(40));
        t.join().unwrap();
    }

    #[test]
    fn no_answer_gives_up_at_the_timeout_and_arm_forgets_an_old_answer() {
        let wait = FlushWait::default();
        wait.signal();
        wait.arm();
        let started = Instant::now();
        assert!(!wait.wait(Duration::from_millis(60)));
        assert!(started.elapsed() >= Duration::from_millis(60));
    }
}
