//! Headless launcher: the desktop shell's backend start/stop without a window.
//!
//!     otp-launcher [--smoke] [--ephemeral-secrets] [--home <dir>] [--print-url]
//!
//! * default: start the server with the app's real paths, secrets (OS keychain) and workspace lock, and run until
//!   stdin closes or reads `stop` (Ctrl-D), then stop the server and its tree.
//! * `--smoke`: start, check `/api/health` and `/api/me` (with and without the local token), stop, verify that no
//!   process of the server's tree survived, and exit 0 only if all of that held.
//! * `--ephemeral-secrets`: generate secrets in memory instead of the keychain (CI, containers without a keyring).
//! * `--home <dir>`: keep workspace, cache, logs and settings under one folder (`OTP_DESKTOP_HOME`).
//!
//! It never prints secret values; `--print-url` prints a short-lived, one-use browser handoff URL.

use otp_desktop::launcher::{self, Backend, LaunchSpec};
use otp_desktop::lock::WorkspaceLock;
use otp_desktop::paths::{DesktopPaths, Runtime};
use otp_desktop::secrets::{self, FileStore, KeySource, KeychainStore, MemoryStore};
use otp_desktop::{http, procs};
use std::io::BufRead;
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::Duration;

struct Options {
    smoke: bool,
    ephemeral: bool,
    print_url: bool,
    home: Option<PathBuf>,
    resources: Option<PathBuf>,
}

fn parse_args() -> Result<Options, String> {
    let mut o = Options { smoke: false, ephemeral: false, print_url: false, home: None, resources: None };
    let mut args = std::env::args().skip(1);
    while let Some(a) = args.next() {
        match a.as_str() {
            "--smoke" => o.smoke = true,
            "--ephemeral-secrets" => o.ephemeral = true,
            "--print-url" => o.print_url = true,
            "--home" => o.home = Some(args.next().ok_or("--home needs a folder")?.into()),
            "--resources" => o.resources = Some(args.next().ok_or("--resources needs a folder")?.into()),
            "-h" | "--help" => {
                println!("usage: otp-launcher [--smoke] [--ephemeral-secrets] [--home DIR] [--resources DIR] [--print-url]");
                std::process::exit(0);
            }
            other => return Err(format!("unknown argument {other}")),
        }
    }
    Ok(o)
}

fn check(ok: bool, what: &str, failures: &mut Vec<String>) {
    println!("{} {what}", if ok { "ok  " } else { "FAIL" });
    if !ok {
        failures.push(what.to_string());
    }
}

fn run() -> Result<bool, String> {
    let o = parse_args()?;
    let paths = match &o.home {
        Some(home) => DesktopPaths::under(home),
        None => DesktopPaths::for_current_user().map_err(|e| e.to_string())?,
    };
    let runtime = Runtime::resolve(o.resources.as_deref())?;
    // Checks first, folders after: a start that cannot go on leaves no workspace behind.
    let secrets = if o.ephemeral {
        secrets::ensure(&MemoryStore::default()).map_err(|e| e.to_string())?
    } else {
        let key_file = FileStore::new(paths.settings_file.with_file_name("secrets.env"));
        let (found, source) =
            secrets::ensure_with_fallback(&KeychainStore::new(), &key_file).map_err(|e| e.to_string())?;
        if let KeySource::File { first_time } = source {
            println!("keyring   none: secrets are in {}{}", key_file.path().display(), if first_time { " (created now)" } else { "" });
            if first_time {
                println!("notice    {}", secrets::NO_KEYRING_NOTICE);
            }
        }
        found
    };
    paths.create_dirs().map_err(|e| format!("cannot create app folders: {e}"))?;
    let lock = WorkspaceLock::acquire(&paths.workspace).map_err(|e| e.to_string())?;

    println!("python    {}", runtime.python.display());
    println!("backend   {}", runtime.backend_dir.display());
    println!("workspace {}", paths.workspace.display());
    println!("log       {}", paths.backend_log().display());

    let spec = LaunchSpec::new(runtime, &paths, secrets.clone());
    let mut backend = Backend::start(&spec).map_err(|e| {
        let tail = e.tail();
        format!("{e}\nlog: {}{}", e.log_path().display(), if tail.is_empty() { String::new() } else { format!("\n--- last lines ---\n{tail}") })
    })?;
    let port = backend.port();
    println!("server    {} (pid {})", backend.base_url(), backend.pid());
    if o.print_url {
        let url = match launcher::session_url(port, &spec.handoff_key, "/") {
            Ok(url) => url,
            Err(error) => {
                backend.stop(Duration::from_secs(6));
                lock.release();
                return Err(error);
            }
        };
        println!("open      {url}");
    }

    if !o.smoke {
        println!("running; press Ctrl-D (or type stop) to quit");
        let stdin = std::io::stdin();
        for line in stdin.lock().lines() {
            match line {
                Ok(l) if l.trim() == "stop" => break,
                Ok(_) => continue,
                Err(_) => break,
            }
        }
        let report = backend.stop(Duration::from_secs(6));
        lock.release();
        println!("stopped ({})", if report.graceful { "graceful" } else { "killed" });
        return Ok(report.survivors.is_empty());
    }

    let mut failures = Vec::new();
    let t = Duration::from_secs(10);
    let health = http::get(port, "/api/health", &[], t).map_err(|e| e.to_string())?;
    check(health.status == 200 && health.body.contains("\"workspace\":\"ok\""), "GET /api/health is 200 with workspace ok", &mut failures);
    let anon = http::get(port, "/api/me", &[], t).map_err(|e| e.to_string())?;
    check(anon.status == 401, "GET /api/me without the local token is refused (401)", &mut failures);
    let me = http::get(port, "/api/me", &[("X-OTP-Local-Token", &secrets.local_token)], t).map_err(|e| e.to_string())?;
    check(me.status == 200 && me.body.contains("\"role\""), "GET /api/me with the local token is the local seat", &mut failures);
    let session_url = launcher::session_url(port, &spec.handoff_key, "/")?;
    let session_path = session_url.strip_prefix(&format!("http://127.0.0.1:{port}")).ok_or("invalid handoff URL")?;
    let session = http::get(port, session_path, &[], t).map_err(|e| e.to_string())?;
    check(session.status == 303, "a one-use session code redirects into the app (303)", &mut failures);
    let replay = http::get(port, session_path, &[], t).map_err(|e| e.to_string())?;
    check(replay.status == 403, "the same session code cannot be replayed (403)", &mut failures);
    let wrong = http::get(port, "/api/local/session?code=wrong&next=/", &[], t).map_err(|e| e.to_string())?;
    check(wrong.status == 403, "a wrong session code is refused (403)", &mut failures);
    let foreign = http::get(port, "/api/health", &[("Host", "evil.example")], t).map_err(|e| e.to_string())?;
    check(foreign.status == 403, "a foreign Host header is refused (DNS-rebinding guard, 403)", &mut failures);
    match WorkspaceLock::acquire(&paths.workspace) {
        Err(otp_desktop::lock::LockError::Busy { .. }) => check(true, "a second copy cannot take the workspace lock", &mut failures),
        _ => check(false, "a second copy cannot take the workspace lock", &mut failures),
    }

    backend.snapshot_tree();
    let pid = backend.pid();
    let report = backend.stop(Duration::from_secs(8));
    check(report.graceful, "server stopped gracefully on request", &mut failures);
    check(!procs::alive(pid), "server process is gone", &mut failures);
    check(report.survivors.is_empty(), "no orphan processes from the server's tree", &mut failures);
    #[cfg(unix)]
    {
        let leftover = procs::descendants(std::process::id());
        check(leftover.iter().all(|&p| !procs::alive(p)), "the launcher has no live child processes left", &mut failures);
    }
    check(http::get(port, "/api/health", &[], Duration::from_secs(2)).is_err(), "the port is closed", &mut failures);
    let log = std::fs::read_to_string(paths.backend_log()).unwrap_or_default();
    check(!log.contains(&secrets.local_token) && !log.contains(&secrets.secret_key) && !log.contains(&secrets.session_secret),
          "no secret value in the server log", &mut failures);
    lock.release();
    if failures.is_empty() {
        println!("smoke passed");
    } else {
        println!("smoke FAILED: {}", failures.join("; "));
    }
    Ok(failures.is_empty())
}

fn main() -> ExitCode {
    match run() {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::from(1),
        Err(e) => {
            eprintln!("otp-launcher: {e}");
            ExitCode::from(2)
        }
    }
}
