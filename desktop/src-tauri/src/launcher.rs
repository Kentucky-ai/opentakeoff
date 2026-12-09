//! Start the local server, learn its port, wait until it is healthy, and stop it with its whole process tree.
//!
//! The server is `python otp_desktop_entry.py --port 0` with cwd = `backend/` (the entry runs
//! `backend/local_server.py` unchanged and adds a stdin stop). It binds 127.0.0.1, prints `OTP_LOCAL_PORT=<n>` once
//! the socket is bound, and answers `/api/health` when the app has started. Its stdout and stderr go to the
//! backend log; secrets are only ever passed as environment variables and never written there by the shell.

use crate::http;
use crate::paths::{DesktopPaths, Runtime};
use crate::procs::{self, Tree};
use crate::secrets::Secrets;
use hmac::{Hmac, Mac};
use sha2::Sha256;
use std::ffi::OsString;
use std::fmt;
use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, ExitStatus, Stdio};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

pub const PORT_PREFIX: &str = "OTP_LOCAL_PORT=";

/// Parse the server's port announcement. Only an exact `OTP_LOCAL_PORT=<1..65535>` line counts.
pub fn parse_port_line(line: &str) -> Option<u16> {
    let value = line.trim().strip_prefix(PORT_PREFIX)?;
    if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    value.parse::<u16>().ok().filter(|&p| p != 0)
}

/// Percent-encode for a query value (RFC 3986 unreserved characters pass through).
pub fn encode_component(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for b in value.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

fn handoff_code(port: u16, key: &str, issued_at: u64, nonce: &str) -> Result<String, String> {
    let key = hex::decode(key).map_err(|_| "invalid local handoff key".to_string())?;
    if key.len() != 32 {
        return Err("invalid local handoff key length".into());
    }
    let mut mac = Hmac::<Sha256>::new_from_slice(&key).map_err(|_| "invalid local handoff key".to_string())?;
    mac.update(format!("otp-local-handoff-v1|{port}|{issued_at}|{nonce}").as_bytes());
    Ok(format!("1.{issued_at}.{nonce}.{}", hex::encode(mac.finalize().into_bytes())))
}

/// Mint a one-use browser URL locally. Only the per-process key, passed to the child at launch, can sign it.
pub fn session_url(port: u16, key: &str, next: &str) -> Result<String, String> {
    let issued_at = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .map_err(|e| format!("invalid system clock: {e}"))?.as_secs();
    let nonce = crate::secrets::random_hex(16).map_err(|e| e.to_string())?;
    let code = handoff_code(port, key, issued_at, &nonce)?;
    Ok(format!(
        "http://127.0.0.1:{port}/api/local/session?code={}&next={}",
        encode_component(&code),
        encode_component(next)
    ))
}

pub fn base_url(port: u16) -> String {
    format!("http://127.0.0.1:{port}")
}

/// How the shell asks the server for a graceful stop (see `desktop/python/otp_desktop_entry.py`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum StopChannel {
    /// POSIX: write `stop` to the server's stdin (EOF also stops it, so a crashed shell takes the server with it).
    Stdin,
    /// Windows: create this file. The server's stdin is the null device: a synchronous read on an inherited pipe
    /// serialises every other call on that handle, which stalled the server's start-up on Windows.
    File(PathBuf),
}

impl StopChannel {
    /// The channel for this OS; `OTP_DESKTOP_STOP_CHANNEL=file|stdin` overrides it (tests on another OS).
    pub fn for_os(logs: &Path) -> StopChannel {
        let file = || StopChannel::File(logs.join("server.stop"));
        match std::env::var("OTP_DESKTOP_STOP_CHANNEL").ok().as_deref() {
            Some("file") => file(),
            Some("stdin") => StopChannel::Stdin,
            _ if cfg!(windows) => file(),
            _ => StopChannel::Stdin,
        }
    }
}

#[derive(Clone)]
pub struct LaunchSpec {
    pub runtime: Runtime,
    pub workspace: PathBuf,
    pub cache: PathBuf,
    pub log_path: PathBuf,
    pub secrets: Secrets,
    /// Fresh per-launch key for signing one-use browser links. The child receives it only in its environment.
    pub handoff_key: String,
    pub stop: StopChannel,
    /// Extra environment (e.g. `OTP_LOCAL_USER_NAME`). Values may be sensitive: never printed.
    pub extra_env: Vec<(String, String)>,
    /// How long to wait for the port line (first start compiles bytecode and can be slow).
    pub port_timeout: Duration,
    /// How long to wait for `/api/health` after the port is known.
    pub health_timeout: Duration,
}

impl fmt::Debug for LaunchSpec {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("LaunchSpec")
            .field("runtime", &self.runtime)
            .field("workspace", &self.workspace)
            .field("cache", &self.cache)
            .field("log_path", &self.log_path)
            .field("secrets", &self.secrets)
            .field("extra_env", &self.extra_env.iter().map(|(k, _)| k.as_str()).collect::<Vec<_>>())
            .finish()
    }
}

/// `OTP_MARKETPLACE_OPEN` for the server: "1" (open), unless the shell asked for it closed ("0", "false", "no", "off").
pub fn marketplace_open_value(inherited: Option<&str>) -> &'static str {
    match inherited.map(|v| v.trim().to_ascii_lowercase()) {
        Some(v) if matches!(v.as_str(), "0" | "false" | "no" | "off") => "0",
        _ => "1",
    }
}

impl LaunchSpec {
    pub fn new(runtime: Runtime, paths: &DesktopPaths, secrets: Secrets) -> LaunchSpec {
        LaunchSpec {
            runtime,
            workspace: paths.workspace.clone(),
            cache: paths.cache.clone(),
            log_path: paths.backend_log(),
            secrets,
            handoff_key: crate::secrets::random_hex(32).expect("no secure random source for local handoff"),
            stop: StopChannel::for_os(&paths.logs),
            extra_env: Vec::new(),
            port_timeout: Duration::from_secs(180),
            health_timeout: Duration::from_secs(180),
        }
    }

    /// The environment the server gets on top of the shell's own (minus variables that would point the bundled
    /// Python elsewhere or turn on hosted-only behaviour).
    pub fn environment(&self) -> Vec<(OsString, OsString)> {
        let mut env: Vec<(OsString, OsString)> = vec![
            ("OTP_LOCAL".into(), "1".into()),
            ("SPLINE_WORKSPACE".into(), self.workspace.clone().into_os_string()),
            ("OTP_CACHE_DIR".into(), self.cache.clone().into_os_string()),
            ("OTP_BACKEND_DIR".into(), self.runtime.backend_dir.clone().into_os_string()),
            ("OTP_DESKTOP".into(), "1".into()),
            ("OTP_LOCAL_HANDOFF_KEY".into(), self.handoff_key.clone().into()),
            ("PYTHONUNBUFFERED".into(), "1".into()),
            ("PYTHONUTF8".into(), "1".into()),
            ("PYTHONDONTWRITEBYTECODE".into(), if self.runtime.bundled { "1" } else { "0" }.into()),
            // The Marketplace opened Dec 1 (owner decision): the Plan Indexer, the Assistant and the Marketplace are on in the
            // desktop app (backend kentucky_ai.marketplace_open). OTP_MARKETPLACE_OPEN=0 in the shell still closes it.
            ("OTP_MARKETPLACE_OPEN".into(), marketplace_open_value(std::env::var("OTP_MARKETPLACE_OPEN").ok().as_deref()).into()),
        ];
        for (name, value) in self.secrets.env() {
            env.push((name.into(), value.into()));
        }
        if let Some(node) = &self.runtime.node {
            env.push(("OTP_NODE".into(), node.clone().into_os_string()));
        }
        if let Some(mcp) = &self.runtime.mcp_bundle {
            // Settings → Connect your own AI agent offers `node <this>/index.js`; it updates with the app.
            env.push(("OTP_MCP_BUNDLE_DIR".into(), mcp.clone().into_os_string()));
        }
        if self.runtime.bundled {
            env.push(("PYTHONNOUSERSITE".into(), "1".into()));
        }
        for (k, v) in &self.extra_env {
            env.push((k.into(), v.into()));
        }
        env
    }

    /// Variables removed from the inherited environment before the server starts.
    pub fn removed_env(&self) -> Vec<&'static str> {
        let mut removed = vec!["OTP_COLLAB_STORE", "OTP_MULTI_REPLICA", "OTP_LOCAL_PORT", "DATABASE_URL", "OTP_DESKTOP_STOP_FILE"];
        if self.runtime.bundled {
            removed.extend(["PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"]);
        }
        removed
    }

    pub fn command(&self) -> Command {
        let mut command = Command::new(&self.runtime.python);
        command
            .arg("-u")
            .arg(&self.runtime.entry)
            .args(["--port", "0"])
            .current_dir(&self.runtime.backend_dir)
            .stdin(if self.stop == StopChannel::Stdin { Stdio::piped() } else { Stdio::null() })
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        for name in self.removed_env() {
            command.env_remove(name);
        }
        command.envs(self.environment());
        if let StopChannel::File(path) = &self.stop {
            command.env("OTP_DESKTOP_STOP_FILE", path);
        }
        procs::prepare(&mut command);
        command
    }
}

#[derive(Debug)]
pub enum LaunchError {
    Spawn { python: PathBuf, error: io::Error, log: PathBuf },
    Exited { status: Option<ExitStatus>, log: PathBuf, tail: String },
    PortTimeout { log: PathBuf, tail: String },
    HealthTimeout { port: u16, log: PathBuf, tail: String },
    Log(io::Error, PathBuf),
}

impl LaunchError {
    pub fn log_path(&self) -> &Path {
        match self {
            LaunchError::Spawn { log, .. }
            | LaunchError::Exited { log, .. }
            | LaunchError::PortTimeout { log, .. }
            | LaunchError::HealthTimeout { log, .. }
            | LaunchError::Log(_, log) => log,
        }
    }

    /// The last lines of the backend log, for the error screen.
    pub fn tail(&self) -> &str {
        match self {
            LaunchError::Exited { tail, .. } | LaunchError::PortTimeout { tail, .. } | LaunchError::HealthTimeout { tail, .. } => tail,
            _ => "",
        }
    }
}

impl fmt::Display for LaunchError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            LaunchError::Spawn { python, error, .. } => write!(f, "could not start Python ({}): {error}", python.display()),
            LaunchError::Exited { status, .. } => match status {
                Some(s) => write!(f, "the OpenTakeoff server stopped during start-up ({s})"),
                None => write!(f, "the OpenTakeoff server stopped during start-up"),
            },
            LaunchError::PortTimeout { .. } => write!(f, "the OpenTakeoff server did not report its port in time"),
            LaunchError::HealthTimeout { port, .. } => write!(f, "the OpenTakeoff server on port {port} did not become healthy in time"),
            LaunchError::Log(e, path) => write!(f, "could not write the server log {}: {e}", path.display()),
        }
    }
}

impl std::error::Error for LaunchError {}

/// Keep the previous run's log as `backend.log.1`, start a fresh one.
fn open_log(path: &Path) -> io::Result<File> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    if path.exists() {
        let _ = fs::rename(path, path.with_extension("log.1"));
    }
    OpenOptions::new().create(true).write(true).truncate(true).open(path)
}

/// Last `lines` lines of a log file (lossy UTF-8).
pub fn log_tail(path: &Path, lines: usize) -> String {
    let mut text = String::new();
    if let Ok(mut f) = File::open(path) {
        let mut raw = Vec::new();
        let _ = f.read_to_end(&mut raw);
        text = String::from_utf8_lossy(&raw).into_owned();
    }
    let all: Vec<&str> = text.lines().collect();
    all[all.len().saturating_sub(lines)..].join("\n")
}

/// How often the shell checks that the server it started is still running.
pub const WATCH_EVERY: Duration = Duration::from_secs(2);

/// Decides whether the shell may start the server again after it died by itself: a one-off crash is restarted
/// (the window reloads, the data on disk is untouched), but a server that keeps dying shows the error screen with
/// its log instead of restarting in a loop.
#[derive(Debug, Default)]
pub struct CrashBudget {
    crashes: Vec<Instant>,
}

impl CrashBudget {
    pub const MAX_RESTARTS: usize = 3;
    pub const WINDOW: Duration = Duration::from_secs(5 * 60);

    /// Record a crash at `now`; true when the server may be started again.
    pub fn allow_restart(&mut self, now: Instant) -> bool {
        self.crashes.retain(|t| now.saturating_duration_since(*t) < Self::WINDOW);
        self.crashes.push(now);
        self.crashes.len() <= Self::MAX_RESTARTS
    }
}

/// Redact both older token URLs and one-use codes in log lines.
pub fn redact_line(line: &[u8]) -> std::borrow::Cow<'_, [u8]> {
    const KEYS: [&[u8]; 2] = [b"token=", b"code="];
    if !KEYS.iter().any(|key| line.windows(key.len()).any(|w| w == *key)) {
        return std::borrow::Cow::Borrowed(line);
    }
    let mut out = Vec::with_capacity(line.len());
    let mut i = 0;
    while i < line.len() {
        if let Some(key) = KEYS.iter().find(|key| line[i..].starts_with(**key)) {
            out.extend_from_slice(key);
            i += key.len();
            let start = i;
            while i < line.len() && !matches!(line[i], b'&' | b' ' | b'"' | b'\'' | b'\n' | b'\r' | b'#') {
                i += 1;
            }
            if i > start {
                out.extend_from_slice(b"<redacted>");
            }
        } else {
            out.push(line[i]);
            i += 1;
        }
    }
    std::borrow::Cow::Owned(out)
}

fn pump<R: Read + Send + 'static>(source: R, log: Arc<Mutex<File>>, port_tx: Option<mpsc::Sender<u16>>) {
    thread::spawn(move || {
        let mut reader = BufReader::new(source);
        let mut line = Vec::new();
        let mut port_tx = port_tx;
        loop {
            line.clear();
            match reader.read_until(b'\n', &mut line) {
                Ok(0) | Err(_) => break,
                Ok(_) => {
                    if let Some(tx) = &port_tx {
                        if let Some(port) = parse_port_line(&String::from_utf8_lossy(&line)) {
                            let _ = tx.send(port);
                            port_tx = None;
                        }
                    }
                    if let Ok(mut f) = log.lock() {
                        let _ = f.write_all(&redact_line(&line));
                        let _ = f.flush();
                    }
                }
            }
        }
    });
}

/// A running server.
pub struct Backend {
    child: Child,
    stdin: Option<ChildStdin>,
    stop_file: Option<PathBuf>,
    tree: Tree,
    port: u16,
    log_path: PathBuf,
    stopped: bool,
}

/// What [`Backend::stop`] had to do.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StopReport {
    /// The server exited by itself after the stop request.
    pub graceful: bool,
    /// Processes of the tree that were still alive afterwards (should be empty).
    pub survivors: Vec<u32>,
}

impl Backend {
    /// Start the server and wait until `/api/health` answers 200.
    pub fn start(spec: &LaunchSpec) -> Result<Backend, LaunchError> {
        let log_file = open_log(&spec.log_path).map_err(|e| LaunchError::Log(e, spec.log_path.clone()))?;
        let log = Arc::new(Mutex::new(log_file));
        if let Ok(mut f) = log.lock() {
            let _ = writeln!(
                f,
                "[desktop] starting {} {} --port 0 (cwd {}), workspace {}",
                spec.runtime.python.display(),
                spec.runtime.entry.display(),
                spec.runtime.backend_dir.display(),
                spec.workspace.display()
            );
        }
        let _ = fs::create_dir_all(&spec.workspace);
        let _ = fs::create_dir_all(&spec.cache);
        let stop_file = match &spec.stop {
            StopChannel::File(path) => {
                let _ = fs::remove_file(path); // a leftover from an earlier run would stop the new server at once
                Some(path.clone())
            }
            StopChannel::Stdin => None,
        };
        let mut child = spec.command().spawn().map_err(|error| LaunchError::Spawn {
            python: spec.runtime.python.clone(),
            error,
            log: spec.log_path.clone(),
        })?;
        let tree = Tree::adopt(&child);
        let (tx, rx) = mpsc::channel();
        pump(child.stdout.take().expect("piped stdout"), log.clone(), Some(tx));
        pump(child.stderr.take().expect("piped stderr"), log.clone(), None);
        let stdin = child.stdin.take();
        let mut backend = Backend { child, stdin, stop_file, tree, port: 0, log_path: spec.log_path.clone(), stopped: false };

        let fail = |backend: &mut Backend, make: &dyn Fn(String) -> LaunchError| -> LaunchError {
            backend.stop(Duration::from_secs(2));
            make(log_tail(&backend.log_path, 40))
        };

        let deadline = Instant::now() + spec.port_timeout;
        let port = loop {
            match rx.recv_timeout(Duration::from_millis(100)) {
                Ok(port) => break port,
                Err(mpsc::RecvTimeoutError::Disconnected) | Err(mpsc::RecvTimeoutError::Timeout) => {
                    if let Ok(Some(status)) = backend.child.try_wait() {
                        thread::sleep(Duration::from_millis(200)); // let the pumps flush the last lines
                        let log = backend.log_path.clone();
                        return Err(fail(&mut backend, &|tail| LaunchError::Exited { status: Some(status), log: log.clone(), tail }));
                    }
                    if Instant::now() >= deadline {
                        let log = backend.log_path.clone();
                        return Err(fail(&mut backend, &|tail| LaunchError::PortTimeout { log: log.clone(), tail }));
                    }
                }
            }
        };
        backend.port = port;

        let deadline = Instant::now() + spec.health_timeout;
        loop {
            if let Ok(r) = http::get(port, "/api/health", &[], Duration::from_secs(5)) {
                if r.status == 200 {
                    break;
                }
            }
            if let Ok(Some(status)) = backend.child.try_wait() {
                thread::sleep(Duration::from_millis(200));
                let log = backend.log_path.clone();
                return Err(fail(&mut backend, &|tail| LaunchError::Exited { status: Some(status), log: log.clone(), tail }));
            }
            if Instant::now() >= deadline {
                let log = backend.log_path.clone();
                return Err(fail(&mut backend, &|tail| LaunchError::HealthTimeout { port, log: log.clone(), tail }));
            }
            thread::sleep(Duration::from_millis(150));
        }
        backend.tree.snapshot();
        Ok(backend)
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    pub fn pid(&self) -> u32 {
        self.tree.root()
    }

    pub fn log_path(&self) -> &Path {
        &self.log_path
    }

    pub fn base_url(&self) -> String {
        base_url(self.port)
    }

    /// Is the server process still running?
    pub fn is_running(&mut self) -> bool {
        !self.stopped && matches!(self.child.try_wait(), Ok(None))
    }

    /// Refresh the known process tree (POSIX); the shell calls this now and then while the server runs.
    pub fn snapshot_tree(&mut self) {
        if self.is_running() {
            self.tree.snapshot();
        }
    }

    /// Stop gracefully (stdin `stop`, then SIGTERM on POSIX) and, after `grace`, kill whatever is left of the tree.
    pub fn stop(&mut self, grace: Duration) -> StopReport {
        if self.stopped {
            return StopReport { graceful: true, survivors: Vec::new() };
        }
        self.stopped = true;
        self.tree.snapshot();
        if let Some(mut stdin) = self.stdin.take() {
            let _ = stdin.write_all(b"stop\n");
            let _ = stdin.flush();
            drop(stdin); // EOF also means stop
        }
        if let Some(path) = &self.stop_file {
            let _ = fs::write(path, b"stop");
        }
        let deadline = Instant::now() + grace;
        let mut sent_term = false;
        let mut graceful = false;
        while Instant::now() < deadline {
            if let Ok(Some(_)) = self.child.try_wait() {
                graceful = true;
                break;
            }
            if !sent_term && Instant::now() + grace / 2 >= deadline {
                self.tree.terminate();
                sent_term = true;
            }
            thread::sleep(Duration::from_millis(50));
        }
        // Always sweep the tree: sidecars must not outlive the server even when it exited cleanly.
        self.tree.kill_all();
        let _ = self.child.kill();
        let _ = self.child.wait();
        let watch: Vec<u32> = self.tree.known_descendants().iter().copied().collect();
        let until = Instant::now() + Duration::from_secs(2);
        while watch.iter().any(|&p| procs::alive(p)) && Instant::now() < until {
            thread::sleep(Duration::from_millis(25));
        }
        if let Some(path) = &self.stop_file {
            let _ = fs::remove_file(path);
        }
        let survivors = watch.into_iter().filter(|&p| procs::alive(p)).collect();
        if let Ok(mut f) = OpenOptions::new().append(true).open(&self.log_path) {
            let _ = writeln!(f, "[desktop] server stopped ({})", if graceful { "graceful" } else { "killed" });
        }
        StopReport { graceful, survivors }
    }
}

impl Drop for Backend {
    fn drop(&mut self) {
        self.stop(Duration::from_secs(3));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn port_line_parsing() {
        assert_eq!(parse_port_line("OTP_LOCAL_PORT=8765"), Some(8765));
        assert_eq!(parse_port_line("OTP_LOCAL_PORT=40123\r\n"), Some(40123));
        assert_eq!(parse_port_line("  OTP_LOCAL_PORT=1\n"), Some(1));
        assert_eq!(parse_port_line("OTP_LOCAL_PORT=0"), None);
        assert_eq!(parse_port_line("OTP_LOCAL_PORT=65536"), None);
        assert_eq!(parse_port_line("OTP_LOCAL_PORT="), None);
        assert_eq!(parse_port_line("OTP_LOCAL_PORT=+80"), None);
        assert_eq!(parse_port_line("OTP_LOCAL_PORT=80 extra"), None);
        assert_eq!(parse_port_line("INFO: OTP_LOCAL_PORT=80"), None);
        assert_eq!(parse_port_line("otp_local_port=80"), None);
        assert_eq!(parse_port_line(""), None);
    }

    #[test]
    fn session_url_encodes_code_and_next() {
        let url = session_url(4321, &"11".repeat(32), "/projects?x=1").unwrap();
        let parsed = url::Url::parse(&url).unwrap();
        assert_eq!(parsed.host_str(), Some("127.0.0.1"));
        assert_eq!(parsed.port(), Some(4321));
        assert_eq!(parsed.path(), "/api/local/session");
        let params: std::collections::HashMap<_, _> = parsed.query_pairs().collect();
        assert!(params["code"].starts_with("1."));
        assert_eq!(params["next"], "/projects?x=1");
        assert!(!url.contains(&"11".repeat(32)));
    }

    #[test]
    fn handoff_signature_matches_backend_vector() {
        assert_eq!(handoff_code(4321, &"11".repeat(32), 1_700_000_000, &"22".repeat(16)).unwrap(),
            format!("1.1700000000.{}.6991e3ba8e23619f2b8c93d7a596941656ab15bcb3099e402442e319cbcd6970", "22".repeat(16)));
    }

    fn fake_spec(dir: &Path, script: &str) -> LaunchSpec {
        let paths = DesktopPaths::under(dir);
        let entry = dir.join("entry.py");
        fs::write(&entry, script).unwrap();
        let python = std::env::var_os("OTP_DESKTOP_PYTHON").map(PathBuf::from).unwrap_or_else(|| PathBuf::from(if cfg!(windows) { "python" } else { "python3" }));
        let runtime = Runtime { python, backend_dir: dir.to_path_buf(), entry, node: None, mcp_bundle: None, bundled: false };
        let secrets = crate::secrets::ensure(&crate::secrets::MemoryStore::default()).unwrap();
        let mut spec = LaunchSpec::new(runtime, &paths, secrets);
        spec.port_timeout = Duration::from_secs(20);
        spec.health_timeout = Duration::from_secs(20);
        spec
    }

    fn have_python() -> bool {
        Command::new(if cfg!(windows) { "python" } else { "python3" }).arg("-V").output().is_ok()
    }

    #[test]
    fn environment_carries_secrets_and_paths_and_debug_hides_them() {
        let dir = tempfile::tempdir().unwrap();
        let spec = fake_spec(dir.path(), "");
        let env: std::collections::HashMap<_, _> = spec.environment().into_iter().collect();
        assert_eq!(env[&OsString::from("OTP_LOCAL")], OsString::from("1"));
        assert_eq!(env[&OsString::from("SPLINE_WORKSPACE")], dir.path().join("workspace").into_os_string());
        assert_eq!(env[&OsString::from("OTP_SECRET_KEY")], OsString::from(&spec.secrets.secret_key));
        assert_eq!(env[&OsString::from("OTP_LOCAL_HANDOFF_KEY")], OsString::from(&spec.handoff_key));
        let shown = format!("{spec:?}");
        assert!(!shown.contains(&spec.secrets.secret_key) && !shown.contains(&spec.secrets.local_token)
                && !shown.contains(&spec.handoff_key));
        assert!(!env.contains_key(&OsString::from("OTP_MCP_BUNDLE_DIR")), "no bundled MCP server, no variable");
        let mut with_mcp = spec.clone();
        with_mcp.runtime.mcp_bundle = Some(dir.path().join("mcp-server"));
        let env: std::collections::HashMap<_, _> = with_mcp.environment().into_iter().collect();
        assert_eq!(env[&OsString::from("OTP_MCP_BUNDLE_DIR")], dir.path().join("mcp-server").into_os_string());
    }

    #[test]
    fn environment_opens_the_marketplace_unless_the_shell_closes_it() {
        let dir = tempfile::tempdir().unwrap();
        let spec = fake_spec(dir.path(), "");
        let env: std::collections::HashMap<_, _> = spec.environment().into_iter().collect();
        let expected = marketplace_open_value(std::env::var("OTP_MARKETPLACE_OPEN").ok().as_deref());
        assert_eq!(env[&OsString::from("OTP_MARKETPLACE_OPEN")], OsString::from(expected));
        assert_eq!(marketplace_open_value(None), "1");
        assert_eq!(marketplace_open_value(Some("")), "1");
        assert_eq!(marketplace_open_value(Some("1")), "1");
        assert_eq!(marketplace_open_value(Some("yes")), "1");
        assert_eq!(marketplace_open_value(Some("0")), "0");
        assert_eq!(marketplace_open_value(Some(" Off ")), "0");
        assert_eq!(marketplace_open_value(Some("false")), "0");
    }

    #[test]
    fn early_exit_is_reported_with_the_log_tail() {
        if !have_python() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        let spec = fake_spec(dir.path(), "import sys\nprint('boom: missing SPLINE thing', file=sys.stderr)\nsys.exit(3)\n");
        let error = Backend::start(&spec).err().expect("must fail");
        assert!(matches!(error, LaunchError::Exited { .. }), "{error:?}");
        assert!(error.tail().contains("boom"), "tail: {}", error.tail());
        assert_eq!(error.log_path(), spec.log_path);
    }

    #[test]
    fn fake_server_starts_answers_health_and_stops_gracefully() {
        if !have_python() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        let script = r#"
import http.server, socket, socketserver, sys, threading, os
assert os.environ["OTP_LOCAL"] == "1"
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
class S(http.server.HTTPServer):
    def server_bind(self):  # no socket.getfqdn(): a reverse DNS lookup that can stall for >20 s on macOS runners
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]
srv = S(("127.0.0.1", 0), H)
print("some noise first", flush=True)
print("OTP_LOCAL_PORT=%d" % srv.server_address[1], flush=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
stop_file = os.environ.get("OTP_DESKTOP_STOP_FILE")
if stop_file:
    import time
    while not os.path.exists(stop_file):
        time.sleep(0.05)
else:
    for line in sys.stdin:
        if line.strip() == "stop":
            break
print("bye", flush=True)
"#;
        let spec = fake_spec(dir.path(), script);
        let mut backend = Backend::start(&spec).expect("starts");
        assert!(backend.port() > 0);
        assert_eq!(http::get(backend.port(), "/api/health", &[], Duration::from_secs(5)).unwrap().status, 200);
        let report = backend.stop(Duration::from_secs(5));
        assert!(report.graceful, "{report:?}");
        assert!(report.survivors.is_empty());
        let log = fs::read_to_string(&spec.log_path).unwrap();
        assert!(log.contains("OTP_LOCAL_PORT=") && log.contains("bye"), "{log}");
        assert!(!log.contains(&spec.secrets.secret_key), "secrets never reach the log");
    }

    #[test]
    fn the_stop_file_channel_stops_gracefully_and_leaves_the_server_no_stdin_pipe() {
        if !have_python() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        // The server must find its stdin at EOF at once (the null device), never a pipe someone may be blocked on.
        let script = r#"
import http.server, os, socketserver, sys, threading, time
assert sys.stdin.read() == "", "stdin must be the null device"
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
class S(http.server.HTTPServer):
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]
srv = S(("127.0.0.1", 0), H)
print("OTP_LOCAL_PORT=%d" % srv.server_address[1], flush=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
stop_file = os.environ["OTP_DESKTOP_STOP_FILE"]
while not os.path.exists(stop_file):
    time.sleep(0.05)
print("bye", flush=True)
"#;
        let mut spec = fake_spec(dir.path(), script);
        spec.stop = StopChannel::File(dir.path().join("logs").join("server.stop"));
        let stop_path = dir.path().join("logs").join("server.stop");
        fs::create_dir_all(stop_path.parent().unwrap()).unwrap();
        fs::write(&stop_path, b"left over from a crash").unwrap(); // must not stop the NEW server
        let mut backend = Backend::start(&spec).expect("starts despite a stale stop file");
        assert_eq!(http::get(backend.port(), "/api/health", &[], Duration::from_secs(5)).unwrap().status, 200);
        let report = backend.stop(Duration::from_secs(5));
        assert!(report.graceful, "{report:?}");
        assert!(!stop_path.exists(), "the stop file is removed afterwards");
        assert!(fs::read_to_string(&spec.log_path).unwrap().contains("bye"));
    }

    #[test]
    fn the_stop_channel_follows_the_os_and_can_be_overridden() {
        let logs = Path::new("/l");
        let default = StopChannel::for_os(logs);
        if std::env::var("OTP_DESKTOP_STOP_CHANNEL").is_err() {
            assert_eq!(default, if cfg!(windows) { StopChannel::File(logs.join("server.stop")) } else { StopChannel::Stdin });
        }
    }

    #[test]
    fn a_server_that_ignores_stop_is_killed() {
        if !have_python() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        let script = r#"
import http.server, signal, socketserver, sys, os
if os.name != "nt":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
    def log_message(self, *a): pass
class S(http.server.HTTPServer):
    def server_bind(self):  # see above: skip the reverse DNS lookup
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]
srv = S(("127.0.0.1", 0), H)
print("OTP_LOCAL_PORT=%d" % srv.server_address[1], flush=True)
srv.serve_forever()
"#;
        let spec = fake_spec(dir.path(), script);
        let mut backend = Backend::start(&spec).expect("starts");
        let pid = backend.pid();
        let started = Instant::now();
        let report = backend.stop(Duration::from_millis(800));
        assert!(!report.graceful);
        assert!(started.elapsed() < Duration::from_secs(6));
        assert!(!procs::alive(pid));
    }

    #[test]
    fn tokens_never_reach_the_log() {
        let line = b"INFO: 127.0.0.1:5 - \"GET /api/local/session?token=abc123&next=%2F HTTP/1.1\" 303\n";
        assert_eq!(
            redact_line(line).as_ref(),
            b"INFO: 127.0.0.1:5 - \"GET /api/local/session?token=<redacted>&next=%2F HTTP/1.1\" 303\n".as_slice()
        );
        assert_eq!(redact_line(b"x?token=abc").as_ref(), b"x?token=<redacted>".as_slice());
        assert_eq!(redact_line(b"x?code=abc&next=%2F").as_ref(), b"x?code=<redacted>&next=%2F".as_slice());
        assert_eq!(redact_line(b"token= empty").as_ref(), b"token= empty".as_slice());
        assert!(matches!(redact_line(b"no secrets here\n"), std::borrow::Cow::Borrowed(_)));
    }

    #[test]
    fn rotates_the_previous_log() {
        let dir = tempfile::tempdir().unwrap();
        let log = dir.path().join("logs/backend.log");
        fs::create_dir_all(log.parent().unwrap()).unwrap();
        fs::write(&log, "old run\n").unwrap();
        let _f = open_log(&log).unwrap();
        assert_eq!(fs::read_to_string(log.with_extension("log.1")).unwrap(), "old run\n");
        assert_eq!(fs::read_to_string(&log).unwrap(), "");
    }

    #[test]
    fn log_tail_keeps_the_last_lines() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("x.log");
        fs::write(&p, "1\n2\n3\n4\n").unwrap();
        assert_eq!(log_tail(&p, 2), "3\n4");
        assert_eq!(log_tail(&dir.path().join("missing"), 5), "");
    }

    #[test]
    fn a_server_that_keeps_crashing_is_not_restarted_forever() {
        let mut budget = CrashBudget::default();
        let t0 = Instant::now();
        for i in 0..CrashBudget::MAX_RESTARTS {
            assert!(budget.allow_restart(t0 + Duration::from_secs(i as u64)), "crash {i} is restarted");
        }
        assert!(!budget.allow_restart(t0 + Duration::from_secs(10)), "the fourth crash in minutes shows the error");
        // Long after, the count starts again.
        assert!(budget.allow_restart(t0 + CrashBudget::WINDOW + Duration::from_secs(60)));
    }
}
