//! Per-install secrets, created on first start and kept in the OS keychain (macOS Keychain, Windows Credential
//! Manager, Secret Service on Linux). They are not written to files (except the Linux fallback below) and never logged: [`Secrets`] redacts
//! itself in `Debug`, and the values only leave this module as child-process environment variables.
//!
//! * `SPLINE_SESSION_SECRET` — signs session cookies (backend needs >= 32 chars).
//! * `OTP_SECRET_KEY` — encrypts stored AI keys (>= 16 chars). Losing it makes stored keys unreadable, so an
//!   existing value that is too short is an error, never silently replaced.
//! * `OTP_LOCAL_TOKEN` — the local seat's token, so other local users' processes cannot drive the app.
//!
//! **No keyring (Linux without a Secret Service):** the app still runs. [`ensure_with_fallback`] keeps the same
//! secrets in a protected key file in the user's config folder (file mode 600, folder 700) and says so once. When a
//! keyring appears later the values are moved into it and the file is removed (an existing keyring value wins).

use std::collections::HashMap;
use std::fmt;
use std::sync::Mutex;

/// Keychain service name. Each secret is one entry under it, keyed by its variable name.
pub const SERVICE: &str = "OpenTakeoff";
/// Random bytes per secret (hex-encoded: 64 chars).
const SECRET_BYTES: usize = 32;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SecretSpec {
    pub name: &'static str,
    pub min_len: usize,
    /// Safe to replace when the stored value is unusable (it only signs sessions / gates the local seat).
    pub replaceable: bool,
}

pub const SPECS: [SecretSpec; 3] = [
    SecretSpec { name: "SPLINE_SESSION_SECRET", min_len: 32, replaceable: true },
    SecretSpec { name: "OTP_SECRET_KEY", min_len: 16, replaceable: false },
    SecretSpec { name: "OTP_LOCAL_TOKEN", min_len: 32, replaceable: true },
];

#[derive(Debug)]
pub enum SecretError {
    /// The keychain could not be reached (no Secret Service on Linux, locked keychain, …).
    Store(String),
    /// A stored secret is unusable and replacing it would lose data.
    Invalid(&'static str),
    Random(String),
}

impl fmt::Display for SecretError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SecretError::Store(e) => write!(
                f,
                "the system keychain is not available ({e}). OpenTakeoff keeps its secrets there and never in files; \
                 on Linux, install and unlock a Secret Service keyring (GNOME Keyring or KWallet)"
            ),
            SecretError::Invalid(name) => write!(
                f,
                "the keychain entry {SERVICE}/{name} is too short to use. It protects stored AI keys, so it was not \
                 replaced; remove the entry yourself to start over (stored AI keys then have to be entered again)"
            ),
            SecretError::Random(e) => write!(f, "no secure random source: {e}"),
        }
    }
}

impl std::error::Error for SecretError {}

/// Where secrets are kept. The OS keychain in the app; memory in tests and in the headless smoke run.
pub trait SecretStore: Send + Sync {
    fn get(&self, name: &str) -> Result<Option<String>, SecretError>;
    fn set(&self, name: &str, value: &str) -> Result<(), SecretError>;
}

/// The OS keychain via the `keyring` crate.
pub struct KeychainStore {
    service: String,
}

impl KeychainStore {
    pub fn new() -> KeychainStore {
        KeychainStore { service: SERVICE.to_string() }
    }

    /// A separate keychain service (tests against a real keychain, side-by-side installs).
    pub fn with_service(service: impl Into<String>) -> KeychainStore {
        KeychainStore { service: service.into() }
    }

    fn entry(&self, name: &str) -> Result<keyring::Entry, SecretError> {
        keyring::Entry::new(&self.service, name).map_err(|e| SecretError::Store(e.to_string()))
    }
}

impl Default for KeychainStore {
    fn default() -> Self {
        KeychainStore::new()
    }
}

impl SecretStore for KeychainStore {
    fn get(&self, name: &str) -> Result<Option<String>, SecretError> {
        match self.entry(name)?.get_password() {
            Ok(value) => Ok(Some(value)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(e) => Err(SecretError::Store(e.to_string())),
        }
    }

    fn set(&self, name: &str, value: &str) -> Result<(), SecretError> {
        self.entry(name)?.set_password(value).map_err(|e| SecretError::Store(e.to_string()))
    }
}

/// In-memory store: tests and `otp-launcher --ephemeral-secrets`. Nothing survives the process.
#[derive(Default)]
pub struct MemoryStore {
    values: Mutex<HashMap<String, String>>,
}

impl SecretStore for MemoryStore {
    fn get(&self, name: &str) -> Result<Option<String>, SecretError> {
        Ok(self.values.lock().unwrap().get(name).cloned())
    }

    fn set(&self, name: &str, value: &str) -> Result<(), SecretError> {
        self.values.lock().unwrap().insert(name.to_string(), value.to_string());
        Ok(())
    }
}

/// The three secrets, ready to hand to the server as environment variables.
#[derive(Clone, PartialEq, Eq)]
pub struct Secrets {
    pub session_secret: String,
    pub secret_key: String,
    pub local_token: String,
}

impl fmt::Debug for Secrets {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Secrets { <redacted> }")
    }
}

impl Secrets {
    pub fn env(&self) -> [(&'static str, &str); 3] {
        [
            ("SPLINE_SESSION_SECRET", self.session_secret.as_str()),
            ("OTP_SECRET_KEY", self.secret_key.as_str()),
            ("OTP_LOCAL_TOKEN", self.local_token.as_str()),
        ]
    }
}

pub fn random_hex(bytes: usize) -> Result<String, SecretError> {
    let mut buf = vec![0u8; bytes];
    getrandom::getrandom(&mut buf).map_err(|e| SecretError::Random(e.to_string()))?;
    Ok(buf.iter().map(|b| format!("{b:02x}")).collect())
}

fn usable(value: &str, spec: &SecretSpec) -> bool {
    let trimmed = value.trim();
    trimmed.len() >= spec.min_len && trimmed == value
}

/// The key file used when there is no keyring: `NAME=value` lines, written atomically, mode 600 in a 700 folder.
pub struct FileStore {
    path: std::path::PathBuf,
}

impl FileStore {
    pub fn new(path: impl Into<std::path::PathBuf>) -> FileStore {
        FileStore { path: path.into() }
    }

    pub fn path(&self) -> &std::path::Path {
        &self.path
    }

    pub fn exists(&self) -> bool {
        self.path.exists()
    }

    fn load(&self) -> Result<HashMap<String, String>, SecretError> {
        let text = match std::fs::read_to_string(&self.path) {
            Ok(t) => t,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(HashMap::new()),
            Err(e) => return Err(SecretError::Store(format!("{}: {e}", self.path.display()))),
        };
        Ok(text
            .lines()
            .filter_map(|l| l.split_once('='))
            .map(|(k, v)| (k.trim().to_string(), v.trim().to_string()))
            .collect())
    }

    fn save(&self, values: &HashMap<String, String>) -> Result<(), SecretError> {
        use std::io::Write;
        let fail = |e: std::io::Error| SecretError::Store(format!("{}: {e}", self.path.display()));
        let dir = self.path.parent().ok_or_else(|| SecretError::Store("no folder for the key file".into()))?;
        std::fs::create_dir_all(dir).map_err(fail)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(dir, std::fs::Permissions::from_mode(0o700)).map_err(fail)?;
        }
        let mut names: Vec<&String> = values.keys().collect();
        names.sort();
        let body: String = names.iter().map(|k| format!("{k}={}\n", values[*k])).collect();
        let tmp = dir.join(".keyfile.tmp");
        let _ = std::fs::remove_file(&tmp);
        let mut options = std::fs::OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600); // never readable by others, not even for an instant
        }
        let mut file = options.open(&tmp).map_err(fail)?;
        file.write_all(body.as_bytes()).map_err(fail)?;
        file.sync_all().map_err(fail)?;
        drop(file);
        std::fs::rename(&tmp, &self.path).map_err(fail)
    }

    pub fn remove(&self) {
        let _ = std::fs::remove_file(&self.path);
    }
}

impl SecretStore for FileStore {
    fn get(&self, name: &str) -> Result<Option<String>, SecretError> {
        Ok(self.load()?.get(name).cloned())
    }

    fn set(&self, name: &str, value: &str) -> Result<(), SecretError> {
        let mut values = self.load()?;
        values.insert(name.to_string(), value.to_string());
        self.save(&values)
    }
}

/// Where the secrets ended up on this start.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum KeySource {
    /// The OS keychain (the normal case).
    Keychain,
    /// The keychain is back after a period without one: the key file's values were moved into it and the file removed.
    Migrated,
    /// No keychain: the protected key file. `first_time` is true when this start created it (say so once).
    File { first_time: bool },
}

/// What to tell the person when the key file was just created.
pub const NO_KEYRING_NOTICE: &str =
    "No system keyring found \u{2014} your sign-in key is stored in a protected file on this computer.";

/// Like [`ensure`] on the keychain, but a missing keychain falls back to `file` instead of stopping the app, and a
/// keychain that has come back takes over the file's values.
pub fn ensure_with_fallback(keychain: &dyn SecretStore, file: &FileStore) -> Result<(Secrets, KeySource), SecretError> {
    // Is the keychain reachable at all? (A value that is merely absent is fine: ensure() creates it.)
    if keychain.get(SPECS[0].name).is_err() {
        let first_time = !file.exists();
        let secrets = ensure(file)?;
        return Ok((secrets, KeySource::File { first_time }));
    }
    if !file.exists() {
        return Ok((ensure(keychain)?, KeySource::Keychain));
    }
    // Migrate: the file's value goes into the keychain unless the keychain already has a usable one (it wins).
    let mut all_moved = true;
    for spec in SPECS.iter() {
        let from_file = file.get(spec.name)?.filter(|v| usable(v, spec));
        let in_keychain = keychain.get(spec.name)?.filter(|v| usable(v, spec));
        match (from_file, in_keychain) {
            (Some(v), None) => keychain.set(spec.name, &v)?,
            (Some(v), Some(k)) if v != k => all_moved = false,
            _ => {}
        }
    }
    let secrets = ensure(keychain)?;
    if all_moved {
        file.remove();
    }
    Ok((secrets, KeySource::Migrated))
}

/// Read each secret from the store, creating (and saving) the ones that do not exist yet.
pub fn ensure(store: &dyn SecretStore) -> Result<Secrets, SecretError> {
    let mut values = Vec::with_capacity(SPECS.len());
    for spec in SPECS.iter() {
        let value = match store.get(spec.name)? {
            Some(v) if usable(&v, spec) => v,
            Some(_) if !spec.replaceable => return Err(SecretError::Invalid(spec.name)),
            _ => {
                let fresh = random_hex(SECRET_BYTES)?;
                store.set(spec.name, &fresh)?;
                // Read back: a keychain that accepts writes but returns something else is not usable.
                match store.get(spec.name)? {
                    Some(v) if v == fresh => v,
                    _ => return Err(SecretError::Store(format!("{} did not persist", spec.name))),
                }
            }
        };
        values.push(value);
    }
    let mut it = values.into_iter();
    Ok(Secrets {
        session_secret: it.next().unwrap(),
        secret_key: it.next().unwrap(),
        local_token: it.next().unwrap(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn creates_all_secrets_once_and_reuses_them() {
        let store = MemoryStore::default();
        let first = ensure(&store).unwrap();
        assert_eq!(first.session_secret.len(), 64);
        assert_eq!(first.secret_key.len(), 64);
        assert_eq!(first.local_token.len(), 64);
        assert!(first.local_token.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(first.session_secret, first.secret_key);
        assert_ne!(first.secret_key, first.local_token);
        let second = ensure(&store).unwrap();
        assert_eq!(first, second, "secrets persist per install");
    }

    #[test]
    fn replaces_unusable_session_secret_but_never_the_ai_key_secret() {
        let store = MemoryStore::default();
        store.set("SPLINE_SESSION_SECRET", "short").unwrap();
        let secrets = ensure(&store).unwrap();
        assert_eq!(secrets.session_secret.len(), 64);

        let store = MemoryStore::default();
        store.set("OTP_SECRET_KEY", "tooshort").unwrap();
        match ensure(&store) {
            Err(SecretError::Invalid("OTP_SECRET_KEY")) => {}
            other => panic!("expected Invalid(OTP_SECRET_KEY), got {other:?}"),
        }
        assert_eq!(store.get("OTP_SECRET_KEY").unwrap().as_deref(), Some("tooshort"), "left untouched");
    }

    #[test]
    fn keeps_an_existing_valid_ai_key_secret() {
        let store = MemoryStore::default();
        store.set("OTP_SECRET_KEY", "0123456789abcdef0123").unwrap();
        assert_eq!(ensure(&store).unwrap().secret_key, "0123456789abcdef0123");
    }

    #[test]
    fn debug_output_never_contains_secret_values() {
        let secrets = ensure(&MemoryStore::default()).unwrap();
        let shown = format!("{secrets:?}");
        assert!(!shown.contains(&secrets.session_secret));
        assert!(!shown.contains(&secrets.secret_key));
        assert!(!shown.contains(&secrets.local_token));
    }

    struct BrokenStore;
    impl SecretStore for BrokenStore {
        fn get(&self, _: &str) -> Result<Option<String>, SecretError> {
            Err(SecretError::Store("no secret service".into()))
        }
        fn set(&self, _: &str, _: &str) -> Result<(), SecretError> {
            Err(SecretError::Store("no secret service".into()))
        }
    }

    #[test]
    fn unavailable_keychain_is_an_error_with_guidance() {
        let error = ensure(&BrokenStore).unwrap_err();
        assert!(error.to_string().contains("never in files"));
    }

    fn key_file(dir: &tempfile::TempDir) -> FileStore {
        FileStore::new(dir.path().join("config").join("secrets.env"))
    }

    #[test]
    fn without_a_keyring_the_app_runs_on_a_protected_file_and_says_so_once() {
        let dir = tempfile::tempdir().unwrap();
        let file = key_file(&dir);
        let (first, source) = ensure_with_fallback(&BrokenStore, &file).unwrap();
        assert_eq!(source, KeySource::File { first_time: true });
        assert_eq!(first.secret_key.len(), 64);
        let (again, source) = ensure_with_fallback(&BrokenStore, &file).unwrap();
        assert_eq!(source, KeySource::File { first_time: false }, "the notice is for the first start only");
        assert_eq!(first, again, "the same secrets every start");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = |p: &std::path::Path| std::fs::metadata(p).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode(file.path()), 0o600, "file mode");
            assert_eq!(mode(file.path().parent().unwrap()), 0o700, "folder mode");
        }
        assert!(!NO_KEYRING_NOTICE.is_empty() && NO_KEYRING_NOTICE.contains("No system keyring found"));
    }

    #[test]
    fn a_keyring_that_appears_later_takes_the_key_over_and_the_file_goes() {
        let dir = tempfile::tempdir().unwrap();
        let file = key_file(&dir);
        let (from_file, _) = ensure_with_fallback(&BrokenStore, &file).unwrap();
        let keychain = MemoryStore::default();
        let (migrated, source) = ensure_with_fallback(&keychain, &file).unwrap();
        assert_eq!(source, KeySource::Migrated);
        assert_eq!(migrated, from_file, "the same key, so what it sealed still opens");
        assert_eq!(keychain.get("OTP_SECRET_KEY").unwrap().as_deref(), Some(from_file.secret_key.as_str()));
        assert!(!file.exists(), "the file is removed once the keyring holds the values");
        let (_, source) = ensure_with_fallback(&keychain, &file).unwrap();
        assert_eq!(source, KeySource::Keychain);
    }

    #[test]
    fn an_existing_keyring_value_wins_over_the_file() {
        let dir = tempfile::tempdir().unwrap();
        let file = key_file(&dir);
        ensure_with_fallback(&BrokenStore, &file).unwrap();
        let keychain = MemoryStore::default();
        keychain.set("OTP_SECRET_KEY", "keychain-value-0123456789").unwrap();
        let (secrets, _) = ensure_with_fallback(&keychain, &file).unwrap();
        assert_eq!(secrets.secret_key, "keychain-value-0123456789");
        assert!(file.exists(), "a file that could not be fully moved is kept, not lost");
    }

    #[test]
    fn a_working_keyring_never_creates_the_file() {
        let dir = tempfile::tempdir().unwrap();
        let file = key_file(&dir);
        let (_, source) = ensure_with_fallback(&MemoryStore::default(), &file).unwrap();
        assert_eq!(source, KeySource::Keychain);
        assert!(!file.exists() && !file.path().parent().unwrap().exists());
    }

    /// Against the real OS keychain; run with `cargo test -- --ignored` on a desktop session.
    #[test]
    #[ignore]
    fn real_keychain_round_trip() {
        let store = KeychainStore::with_service(format!("OpenTakeoff-test-{}", random_hex(4).unwrap()));
        let first = ensure(&store).unwrap();
        assert_eq!(ensure(&store).unwrap(), first);
        for spec in SPECS.iter() {
            let _ = store.entry(spec.name).unwrap().delete_credential();
        }
    }
}
