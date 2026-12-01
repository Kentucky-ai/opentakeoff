//! End-to-end: the headless launcher against the real backend. Needs a Python with backend/requirements.txt
//! installed, so it only runs when OTP_DESKTOP_E2E=1 (and OTP_DESKTOP_PYTHON or an active venv points at it):
//!
//!     OTP_DESKTOP_E2E=1 OTP_DESKTOP_PYTHON=~/venv/bin/python cargo test --no-default-features --test e2e_backend

use std::process::Command;

#[test]
fn launcher_smoke_against_the_real_backend() {
    if std::env::var("OTP_DESKTOP_E2E").ok().as_deref() != Some("1") {
        eprintln!("skipped: set OTP_DESKTOP_E2E=1 to run against the real backend");
        return;
    }
    let home = tempfile::tempdir().unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_otp-launcher"))
        .args(["--smoke", "--ephemeral-secrets", "--home"])
        .arg(home.path())
        .output()
        .expect("run otp-launcher");
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(output.status.success(), "smoke failed\n{stdout}\n{stderr}");
    assert!(stdout.contains("smoke passed"), "{stdout}");
    assert!(stdout.contains("ok   no orphan processes"), "{stdout}");
}
