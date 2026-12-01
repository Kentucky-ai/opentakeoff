# Releasing the desktop app

Releases are built by `.github/workflows/release.yml` in the **public** repository (`Kentucky-ai/opentakeoff`,
where Actions minutes are free; in any other repository every job is skipped). Installers and the updater
manifests are published on GitHub Releases. No paid certificates are needed: builds are unsigned on macOS, and on
Windows until SignPath Foundation signs them; updates are always signed with the updater key.

| Channel | Built from | Version | Release | Manifest the app reads |
|---|---|---|---|---|
| stable | tag `vX.Y.Z` | `X.Y.Z` (= `tauri.conf.json` `version`) | `vX.Y.Z` (marked latest) | `…/releases/latest/download/latest.json` |
| auto | every push to `main` that changes code (not docs) | `X.Y.(Z+N)` (N = run number) | `vX.Y.(Z+N)` (marked latest) | `…/releases/latest/download/latest.json` |
| beta | *Run workflow → beta* | `X.Y.(Z+1)-beta.N` (N = run number) | `vX.Y.(Z+1)-beta.N` (pre-release; the last 10 are kept) | `…/releases/download/updater-beta/beta.json` |

Each build produces Windows `.msi` + NSIS `-setup.exe`, macOS `.dmg` + `.app.tar.gz` for Apple silicon (`aarch64`)
and Intel (`x86_64`), and Linux `.AppImage` + `.deb`. Each updater artifact gets a `.sig` signature.
Supported: Windows 10/11 x64, macOS 14+ (both architectures), Linux with glibc 2.31+. The release refuses to build if
`desktop/requirements.lock` lacks a wheel for one of them (`desktop/scripts/check_lock_wheels.py`).

## What goes into an artifact (the macOS app ships as its DMG)

Release and CI artifacts carry the installers only: `.dmg` on macOS (and the updater's `.app.tar.gz`, a single archive),
`.msi` / `-setup.exe` on Windows, `.AppImage` / `.deb` on Linux. **Never upload the loose `OpenTakeoff.app` folder.**
`actions/upload-artifact` zips it without hidden folders, symlinks or permissions, so the downloaded app crashed on
start (the bundled Python keeps `PIL/.dylibs` in a hidden folder: "libtiff missing", founder retest 2026-11-28). The DMG
keeps everything. If an app ever has to travel as a zip, archive it the way Finder does:

```bash
ditto -c -k --keepParent OpenTakeoff.app OpenTakeoff.app.zip     # not zip -r, not an artifact of the bare folder
```

`desktop/scripts/check_artifacts.py` fails the build when a folder about to be uploaded holds a loose `.app`
(`desktop.yml` and `release.yml` run it on `dist/` before the upload; its test is `desktop/scripts/test_check_artifacts.py`).
`scripts/build-mac.sh` copies the built app into `/Applications` with `ditto`, which keeps hidden folders.

## One-time setup: the updater key pair

The app installs only updates signed with the private key whose public half is compiled into it. The owner
generates the pair once, on their own computer, and keeps the private key private:

```bash
npx @tauri-apps/cli signer generate -w ~/.tauri/opentakeoff-updater.key
# asks for a password (use one; store it in your password manager)
# writes  ~/.tauri/opentakeoff-updater.key      <- PRIVATE key (never commit, never paste anywhere else)
#         ~/.tauri/opentakeoff-updater.key.pub  <- public key
```

Where each half goes:

1. **Public key**: paste the contents of `opentakeoff-updater.key.pub` (one long base64 line) into
   `desktop/src-tauri/tauri.conf.json` → `plugins.updater.pubkey`, replacing `REPLACE_WITH_UPDATER_PUBLIC_KEY`,
   and commit it. It is public by design.
2. **Private key**: in the public repository go to *Settings → Secrets and variables → Actions → New repository
   secret*:
   - `TAURI_SIGNING_PRIVATE_KEY`: the full contents of `opentakeoff-updater.key`;
   - `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`: its password.
3. Back up the private key file and its password offline (password manager). If it is lost, installed apps can no
   longer be updated: everyone has to download a new version by hand once, built with a new key pair.

**Done (2026-11-23):** the pair in use is minisign key id `1205C35E688031C9`. Its public half is in
`tauri.conf.json`; the private key and its password are the repository secrets above, and the owner keeps the
backup. Releases before `v1.0.0-beta.4` shipped the placeholder and never check for updates, so those installs
need one manual download of beta.4 or later. Apps check the stable channel by default; beta releases reach only
people who turn on *Settings → Beta updates*.

Until both halves are in place:

- the workflow still builds and publishes installers, but without `.sig` files or manifests (it warns);
- an app built with the placeholder key never checks for updates;
- the workflow fails early if the secret is set but `tauri.conf.json` still has the placeholder.

## Cutting a stable release

1. Set the new version in `desktop/src-tauri/tauri.conf.json` (`"version": "0.2.0"`), and in
   `desktop/src-tauri/Cargo.toml` to keep them aligned. Merge to `main`; that push publishes a beta of the next
   patch (`0.2.1-beta.N`).
2. Tag that commit and push the tag:
   ```bash
   git tag v0.2.0 && git push origin v0.2.0
   ```
   The tag must match the version exactly. Tags with a suffix (`v0.2.0-rc.1`) are refused.
3. The workflow builds all platforms, creates release `v0.2.0` with the installers, `.sig` files and
   `latest.json`, and marks it latest. Installed apps on the stable channel offer the update within 6 hours, or
   right away through *Check for updates…*.

A manual run (*Actions → Desktop release → Run workflow*) with `stable` releases the current `tauri.conf.json`
version; with `beta` it publishes a beta from the chosen branch.

## What the app does

- It checks 30 seconds after start and every 6 hours, plus on *OpenTakeoff → Check for updates…*.
- *OpenTakeoff → Beta updates* (saved in `desktop.json`) adds the beta channel. Beta users get whichever of the
  newest stable and newest beta is higher.
- An update is downloaded and verified in the background. Then the app shows a banner at the bottom right
  ("Update available — OpenTakeoff X [Restart to update] [Later]"), enables the menu item *Restart to update to X*,
  and shows a system notification. It never restarts by itself.
- *Restart to update* does this, in order:
  1. leaves the current page inside the app (the canvas flushes a pending save);
  2. closes popups;
  3. stops the local server gracefully;
  4. installs the update (the signature is checked again);
  5. restarts.
  If the install fails, the old version keeps running and the server is restarted.
- Shell events go to `desktop.log` in the logs folder.

## First launch of unsigned builds

**macOS** (no Apple Developer ID yet):

- The first time, Control-click (right-click) OpenTakeoff in Applications → *Open* → *Open*.
- On macOS 15 and later (or if that is not offered): open the app once, then *System Settings → Privacy & Security*,
  scroll to "OpenTakeoff was blocked…", choose *Open Anyway*, and confirm.
- Updates installed by the app itself are not quarantined, so this is needed only once per manual download.

**Windows** (until SignPath signs the installers):

- SmartScreen shows "Windows protected your PC". Choose *More info → Run anyway*.
- Downloads of a new unsigned build can show this again until it builds reputation.

**Linux**:

- AppImage: `chmod +x OpenTakeoff_*.AppImage` and run it.
- .deb: `sudo apt install ./OpenTakeoff_*.deb`.
- The app needs a Secret Service keyring (GNOME Keyring or KWallet).

## Optional signing hooks (off until configured)

**Windows: SignPath Foundation** (free code signing for open-source projects).

1. Apply at signpath.org/foundation with the public repository.
2. Once approved, create in SignPath a project, an artifact configuration (zip with `*.msi` and `*-setup.exe`) and
   a release signing policy.
3. In the repository, add secret `SIGNPATH_API_TOKEN` and variables `SIGNPATH_ORGANIZATION_ID`,
   `SIGNPATH_PROJECT_SLUG`, `SIGNPATH_SIGNING_POLICY_SLUG`, `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG`.

The workflow then uploads the installers to SignPath and waits for the signed files. It replaces the unsigned ones
and signs them again for the updater, because the updater verifies the exact bytes it downloads.

**macOS: Developer ID + notarisation** (paid Apple Developer Program). Add the secrets `APPLE_CERTIFICATE`
(base64 of the .p12), `APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, `APPLE_ID`, `APPLE_PASSWORD`
(app-specific password) and `APPLE_TEAM_ID`. `tauri build` signs and notarises when they are set.

## Testing without spending Actions minutes

```bash
actionlint .github/workflows/release.yml                    # workflow lint (pip install actionlint-py; shellcheck too)
python3 -m unittest desktop/scripts/test_release_plan.py desktop/scripts/test_make_update_manifest.py
cd desktop/src-tauri && cargo test --features updater       # channels, version choice, banner, settings
desktop/scripts/test-update-e2e.sh                          # Linux: a full local update, see below
```

`test-update-e2e.sh` runs the whole loop locally with a **throwaway** key pair, created in a temp folder and
deleted afterwards:

1. builds 0.1.0 and 0.1.1;
2. signs 0.1.1 and serves `latest.json` from `http://127.0.0.1:8931`;
3. starts the "installed" 0.1.0 under Xvfb and creates a project;
4. waits for "Update available" and clicks *Restart to update*;
5. checks that 0.1.0 found and verified 0.1.1, installed it only after the click, stopped the server gracefully,
   and restarted as 0.1.1 with the project unchanged.

It uses a test-only config overlay (the throwaway public key and `dangerousInsecureTransportProtocol` for plain http).
Release builds never contain either. On Linux the updater replaces the running executable (the AppImage path). The
test does this with the raw binary, because building a real AppImage needs linuxdeploy from github.com.
