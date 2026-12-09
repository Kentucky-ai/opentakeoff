# OpenTakeoff desktop app (Tauri shell)

The desktop app is Premium running on the person's own computer: a small Rust shell (Tauri 2) starts the backend
as a single-user local server (`OTP_LOCAL=1`, see `backend/local_mode.py` and `docs/LOCAL_APP_PACKAGING.md`) and
shows it in a window. Windows, macOS and Linux; no hosting.

```
desktop/
  src-tauri/            Rust crate `opentakeoff-desktop`
    src/lib.rs            windowless parts (unit-tested, used by both binaries)
    src/paths.rs          per-user folders, settings, bundled vs development runtime
    src/secrets.rs        per-install secrets in the OS keychain
    src/lock.rs           workspace lock (one app per workspace)
    src/launcher.rs       start the server, read its port, wait for health, stop it and its tree
    src/procs.rs          process groups + descendant sweep (POSIX), Job Object (Windows)
    src/workspace.rs      "Move workspace…"
    src/shell.rs          the Tauri app: window, menu, single instance, start-up, error screen, quit
    src/bin/otp_launcher.rs  headless launcher (smoke tests, troubleshooting)
    tauri.conf.json       app + bundle config (.msi/.exe, .dmg/.app, AppImage/.deb), updater (disabled)
    tauri.bundle.conf.json   adds the assembled resources (used for installer builds)
  python/otp_desktop_entry.py   runs backend/local_server.py unchanged + a stdin "stop" for graceful shutdown
  splash/               loading and error screen (bundled; no IPC)
  scripts/              resource assembly per OS, Python lock, Linux smoke
  requirements.lock     hashed, universal lock of the backend's Python dependencies
```

## What the shell does

1. **Single instance.** A second launch focuses the running window and exits (`tauri-plugin-single-instance`).
2. **Secrets.** `SPLINE_SESSION_SECRET`, `OTP_SECRET_KEY` and `OTP_LOCAL_TOKEN` are created once per install (32
   random bytes each, hex) and kept in the OS keychain under the service `OpenTakeoff` (macOS Keychain, Windows
   Credential Manager, Secret Service on Linux). Never logged; `Debug` output is redacted. Linux without a Secret
   Service still runs: the same secrets go in a key file in the config folder (`~/.config/OpenTakeoff/secrets.env`,
   mode 600, folder 700), with a one-time notice ("No system keyring found — your sign-in key is stored in a
   protected file on this computer."). When a keyring appears the values move into it and the file is removed (a
   value the keyring already has wins). If neither can be used the app stops with an explanation. All checks run
   before any workspace folder is created. `desktop/scripts/test-no-keyring.sh` tests this. An existing
   `OTP_SECRET_KEY` that is too short is an error, never replaced (it encrypts stored AI keys).
3. **Folders.**

   | | Windows | macOS | Linux |
   |---|---|---|---|
   | workspace (`SPLINE_WORKSPACE`) | `%LOCALAPPDATA%\OpenTakeoff\workspace` | `~/Library/Application Support/OpenTakeoff/workspace` | `~/.local/share/OpenTakeoff/workspace` |
   | cache (`OTP_CACHE_DIR`) | `%LOCALAPPDATA%\OpenTakeoff\Cache` | `~/Library/Caches/OpenTakeoff` | `~/.cache/OpenTakeoff` |
   | logs (`backend.log`, previous run `backend.log.1`) | `%LOCALAPPDATA%\OpenTakeoff\logs` | `~/Library/Logs/OpenTakeoff` | `~/.local/state/OpenTakeoff/logs` |
   | settings (`desktop.json`: moved workspace only) | `%APPDATA%\OpenTakeoff` | `~/Library/Application Support/OpenTakeoff` | `~/.config/OpenTakeoff` |

   `OTP_DESKTOP_HOME=<dir>` puts all four under one folder (tests, portable runs).
4. **Workspace lock.** An OS file lock on `<workspace>.opentakeoff-lock`, *next to* the workspace (the backend
   treats a non-empty workspace as data, so nothing is added inside it). The OS releases it if the app crashes.
5. **Server.** `python otp_desktop_entry.py --port 0` with cwd = `backend/`, `OTP_LOCAL=1`, the secrets, workspace
   and cache in the environment (plus `OTP_NODE` for the bundled Node). The entry runs `backend/local_server.py`
   unchanged; the shell reads `OTP_LOCAL_PORT=<n>` from stdout, waits for `/api/health`, then navigates the window to
   a one-use `http://127.0.0.1:<n>/api/local/session?code=…`, which sets the HttpOnly cookie and redirects into the app. The
   UI always comes from the local server, never from `tauri://`. Links to other sites open in the default browser.
   New windows (`target="_blank"`, `window.open`): app pages (estimate PDFs, spec sources, "Open the original") and
   the page's own print previews (blob URLs) open in an app popup with the same session and the same guards; other
   sites, `mailto:` and webmail drafts open in the default browser. Downloads (exports, `.otk` jobs, CSV/XLSX/PDF)
   are saved to the Downloads folder (`~/Downloads` when the OS names none) under a free name, and a system
   notification says "Saved <file> to Downloads"; clicking it shows the file in its folder. Without a notification
   service the same message comes as a dialog with *Show in folder*. On Linux (WebKitGTK has no PDF viewer), app PDFs
   opened for viewing go to a temporary file and the default PDF viewer instead, and the empty popup closes; Windows
   and macOS show them inline. The page's own "Download …" buttons always save a file.
6. **Menu.** *Open in browser* (same session URL in the default browser), *Show workspace folder*, *Show downloads
   folder*, *Check for updates…*, *Restart to update*, *Beta updates* (release builds), *Move
   workspace…* (pick a folder → confirm → stop the server → move (rename, or copy + verify + delete across disks) →
   save the setting → restart), *Show logs folder*, *Quit*. Plus a standard *Edit* menu (clipboard shortcuts on macOS).
7. **Quit.** The shell asks the server to stop: on macOS/Linux by writing `stop` to its stdin, on Windows by creating a stop
   file (`logs/server.stop`; the server's stdin is the null device, because a blocked read on an inherited pipe
   stalled the server's start-up there). Uvicorn shuts down gracefully; open streams are cut
   after 3 s, sends SIGTERM to the process group halfway through the 5 s grace period (POSIX), then kills what is
   left of the tree: the process group and every descendant seen while it ran (POSIX — reading sidecars start their
   own sessions), or the Job Object (Windows, `KILL_ON_JOB_CLOSE`, so a crashed shell also takes the tree down).
   If the shell crashes on macOS/Linux the server's stdin closes and it stops by itself.
8. **Server watch.** While the app runs the shell checks every 2 s that the server is still alive (and refreshes the
   process-tree snapshot used by the sweep on quit). If it dies by itself (crash, killed for memory) the shell logs
   it in `desktop.log`, sweeps what it left, and starts it again (the window reloads; the workspace is untouched). A
   server that dies four times within five minutes is not restarted: the error screen shows its log instead.
   `desktop/scripts/test-server-crash.sh` tests this on Linux.
9. **The Kentucky AI portal in the window.** *Marketplace* (and every Add, Manage, Billing, Models and sign-in link) shows
   the real Kentucky AI portal inside the window, in a pane over the content area; the sidebar stays and a slim bar gives
   Back, Reload and Open in browser. There is no marketplace UI of our own (`frontend/src/pages/Marketplace.jsx` is the pane).
   The app's page is a child webview of a plain window, and the pane is a second child webview that the page places by
   navigating to `/__otp_desktop/portal?op=show|bounds|hide|back|reload|external` (the same cancelled-navigation channel as the
   update banner; the page has no IPC). `src/portal.rs` holds the rules (unit-tested): the portal origin (`KENTUCKY_AI_URL`)
   stays in the pane, the app's own `/auth/callback` is allowed (one login signs the app and the portal in), every other
   http(s) link (Stripe checkout, billing portal, docs, Google or Microsoft sign-in, which refuse embedded browsers)
   opens in the system browser with a "Finish in your browser, then come back" note, and anything else is refused. On Linux
   Tauri lays child webviews out in a vertical box and ignores their position, so `src/portal_gtk.rs` puts the app and the
   pane in a `gtk::Overlay` and places the pane with margins. In a browser the pane is an iframe (the local server's CSP allows
   the portal origin as a frame source, and its OAuth callback to be framed by the app); a portal that refuses framing
   gets an "Open the portal" button. `desktop/scripts/test-portal-pane.sh` and `e2e/account-marketplace.mjs` test both.
   `OTP_DESKTOP_START_PATH=/marketplace?intent=signin` opens the window at a page of the app (tests, screenshots).
10. **Errors.** If the keychain, the lock or the server fails, the window shows what happened, the backend log path
   and the last lines of the log.

Screenshots from the Linux build: the [app after start-up](docs/app-loaded-linux.png) (signed in as the local seat),
[company settings](docs/company-settings-linux.png), the [menu](docs/menu-linux.png) and the
[error screen](docs/error-screen-linux.png), the [download notification](docs/download-notification-linux.png)
and its [dialog fallback](docs/download-complete-linux.png), the [update banner](docs/update-available-linux.png), the app
[after the update](docs/after-update-linux.png) and the [update menu items](docs/menu-updates-linux.png). `docs/first-run-linux-billing-404.png` shows the earlier billing-gate failure
that the local-mode backend fix (a2efd66) removed.

## Development (`cargo tauri dev`)

Prerequisites: Rust (stable, ≥ 1.89), the Tauri CLI (`cargo install tauri-cli --version "^2" --locked`), Python 3.12,
Node (version in `.nvmrc`), and on Linux the webview libraries:
`sudo apt install libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev librsvg2-dev libssl-dev libdbus-1-dev`.

```bash
# once: backend venv and the built frontend (served by the backend from backend/static)
python3.12 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt        # Windows: backend\.venv\Scripts\pip
(cd frontend && npm ci && npm run build)

# run the app
cd desktop/src-tauri
cargo tauri dev
```

In development the shell runs the repository checkout: `backend/` and `desktop/python/otp_desktop_entry.py` from
this repo, and the first Python found among `OTP_DESKTOP_PYTHON`, the active `VIRTUAL_ENV`, `backend/.venv`, `.venv`,
then `python3`/`python` on PATH. `OTP_DESKTOP_REPO` points it at another checkout. Rebuild the frontend
(`npm run build`) to see UI changes; Python changes need a restart (menu → Quit, run again). The dev app uses the
real per-user folders and keychain unless you set `OTP_DESKTOP_HOME`.

Headless, without a window (also useful when the app will not start):

```bash
cd desktop/src-tauri
cargo run --no-default-features --bin otp-launcher -- --print-url          # real folders + keychain; Ctrl-D stops
cargo run --no-default-features --bin otp-launcher -- --smoke --ephemeral-secrets --home /tmp/otp-try
```

## Tests

```bash
cd desktop/src-tauri
cargo test --no-default-features          # unit tests: port parsing, secrets, lock, paths, move, process tree, HTTP
cargo test                                # + the shell's navigation guard (needs the webview libraries)
cargo test --no-default-features -- --ignored   # + a real OS-keychain round trip (desktop session only)
OTP_DESKTOP_E2E=1 OTP_DESKTOP_PYTHON=$PWD/../../backend/.venv/bin/python cargo test --no-default-features --test e2e_backend
../scripts/smoke-linux.sh                 # launcher smoke + "shell killed" case (Linux/macOS)
```

The smoke starts the real backend, checks `/api/health`, `/api/me` with and without the local token, a one-use session
redirect, replay and wrong-code refusals, the foreign-Host guard and the workspace lock, stops it, and fails if any process of the
server's tree survives.

## Packaging (scaffolding; not signed yet)

```bash
desktop/scripts/assemble-resources.sh                 # Linux / macOS (per architecture)
pwsh desktop/scripts/assemble-resources.ps1           # Windows x64
cd desktop/src-tauri && cargo tauri build --config tauri.bundle.conf.json [--bundles deb,appimage | msi,nsis | app,dmg]
# Linux AppImage: also  --config ../build/tauri.appimage-libs.conf.json  (written by the assembly: bundles fontconfig,
#   freetype, harfbuzz(+subset) and fribidi, which linuxdeploy leaves to the host; and set APPIMAGE_EXTRACT_AND_RUN=1
#   where there is no FUSE)
```

The assembly writes `desktop/build/resources/` (ignored by git), which `tauri.bundle.conf.json` bundles as
`resources/`. On Linux and macOS it is incremental: each slow stage (runtimes, site-packages, `npm ci`, the vite build,
production `node_modules`, the MCP bundle) is skipped while a hash of its inputs, kept in `desktop/build/stamps/`, is
unchanged, and app files are mirrored in place so unchanged files keep their mtimes (Cargo then has nothing to
redo). A rerun with no change takes seconds; `--clean` rebuilds everything (same output). The script's header lists
each stage's key. The Windows script still rebuilds everything each run.

- `python/` — python-build-standalone CPython (`scripts/versions.env` pins the release; SHA-256 checked against the
  release's `SHA256SUMS`), with the backend dependencies installed by `uv pip install --target <site-packages>
  --require-hashes --only-binary :all:` from `requirements.lock`, bytecode precompiled.
- `node/` — the Node.js binary (SHA-256 checked against `SHASUMS256.txt`), passed to the backend as `OTP_NODE`.
- `app/` — tracked `backend/` (without tests) with the built frontend in `backend/static/`, `rules/`, `mcp/` and
  `frontend/src` with production `node_modules` (the Node readers import them), and `otp_desktop_entry.py`.
- `mcp-server/` — the self-contained `opentakeoff-mcp` server built by `mcp/scripts/build-package.mjs --with-deps`
  (when `mcp/` has it; `OTP_MCP_SOURCE` points at another checkout). The shell passes its path to the backend as
  `OTP_MCP_BUNDLE_DIR`, and Settings → Connect your own AI agent then offers the bundled command next to `npx`.
  It is part of the app's resources, so the app's auto-update carries it.
  `desktop/scripts/smoke-mcp-bundle.sh` checks it offline: an MCP client lists its tools using the bundled Node,
  inside a network namespace with no network. `smoke-mcp-bundle.mjs --live` also asks `connection_status` with the
  app running.
- `BUILD-INFO.json` — commit, target, runtime versions, lock hash, MCP server version.

`requirements.lock` covers `backend/requirements.txt`, `requirements-reading.txt` and `requirements-agent-v2.txt`
(without stripe/psycopg, which local mode never imports), plus the platform pins in `requirements-desktop.in`.
Regenerate it with `desktop/scripts/lock-python.sh`, which keeps the existing pins where it can and then runs
`check_lock_wheels.py`. That script proves every target installs from wheels:
- Windows x64;
- macOS 14+ on Apple silicon and Intel;
- Linux x86_64 and aarch64 (glibc 2.31+).
The assembly script installs wheels for those same floors, not for the build machine.

Supported systems: Windows 10/11 x64, macOS 14 (Sonoma) or later (Apple silicon and Intel), and Linux with glibc 2.31+
(Ubuntu 20.04, Debian 11 or newer). On macOS a few current wheels need macOS 15 or have dropped Intel builds.
`requirements-desktop.in` therefore pins, on macOS only:
- onnxruntime 1.23.2 on Intel (OCR);
- cryptography 48.0.1 on Intel;
- opencv-python 5.0.0.93 on both architectures.

Installed apps find the runtime in `<resource dir>/resources/`; without it they fall back to the development
checkout, so a plain `cargo build` binary still works on a developer machine.

### What OpenTakeoff sends

The desktop app checks for updates about once a day. It asks the Kentucky AI platform first and GitHub as the fallback, and it sends
this, and nothing else, so we can count how many installs are in use:

- an **anonymous install ID**: a random UUID made on first launch, kept in the app's settings file (`desktop.json` in
  the app's config folder). It is not tied to your account, your company, your workspace or anything you made;
- the **app version**, your **operating system and CPU architecture**, and the **update channel** (stable or beta) —
  these are part of the update request itself, as for any updater.

With the same choice on, the app also sends a few anonymous **product events** so we can see which steps people reach:
`first_launch`, `signed_in`, `project_created`, `plan_set_indexed`, `first_takeoff`, `measured`, `estimate_exported` and
`assistant_used`. Each is just the event's name and the day (first launch and first takeoff once per install, the others
at most once a day), with the same install ID and, when you are signed in, the app's usual Kentucky AI token (so the
platform counts the account and company that token already belongs to). They are queued in `app-events.json` next to
`desktop.json` and sent in batches; while offline they wait (up to 7 days) and go with the next batch.

Nothing from your plans, projects, estimates or prices is sent: no project or file names, no text. GitHub never receives
the ID (it is not sent on the installer download either).

**Turn it off:** *Settings → Account & AI → What OpenTakeoff sends* (also offered once on first run). Turning it off
deletes the ID and the queue of unsent events, no event is sent from then on, and the app asks GitHub only for updates. Updates work the same either way. A browser or server install of
OpenTakeoff has no update check and sends nothing.

How it works: `src-tauri/src/updates.rs` (`endpoints`, `platform_due`) and `shell.rs` (`check`); the choice and the ID live in
`desktop.json` (`send_install_id`, `install_id`, `usage_notice_seen`, `last_platform_check`) and the page reaches them through
`backend/desktop_usage_api.py`; the product events are `backend/app_events.py` (`POST {platform}/api/ka/v1/app/events`,
header `X-OT-Install`). The platform URL is `https://app.kentucky-ai.com/api/ka/v1/updates/{stable|beta}.json?target=…&arch=…&version=…`
with the header `X-OT-Install`. `desktop/scripts/test-update-channels.sh` tests it (header sent when on, absent when off, GitHub
fallback when the platform is down, ID persisted across launches and deleted on opt-out).

### Releases and updates

Releases and in-app updates are described in [RELEASING.md](RELEASING.md): the release workflow
(`.github/workflows/release.yml`, public repository only), stable and beta channels on GitHub Releases, the updater
key pair, first-launch notes for unsigned builds, and the local end-to-end update test. The updater is compiled in
with `--features updater` (release builds); development builds leave it out.

### Still to do

- Code signing: Windows via SignPath Foundation (hook in the release workflow), macOS Developer ID + notarisation
  (hook; needs the paid program and the hardened-runtime entitlements Python needs), Linux package signing.
- Real installers per OS from CI (the `desktop.yml` dispatch job builds them unsigned), and a smoke of each
  installed app on a clean machine.
- WeasyPrint native libraries: Windows needs the GTK/Pango DLLs, macOS bundled dylibs; Linux: the `.deb` depends on the system packages; the AppImage carries pango/cairo/gobject (from the GTK
  bundle) plus fontconfig, freetype, harfbuzz and fribidi (staged by the assembly; `scripts/test-appimage-pdf.sh` exports
  a proposal PDF with the system copies hidden). Java runtime for the specification
  reader and `dwg2dxf` for DWG import are not bundled yet (see `docs/LOCAL_APP_PACKAGING.md`).
- Size: the Python runtime with dependencies is about 1.2 GB unpacked; trimming unused wheels is worth a pass.
