#!/usr/bin/env bash
# Assemble the desktop app's bundled resources for Linux or macOS into desktop/build/resources/:
#
#   python/   python-build-standalone CPython (install_only_stripped) + the locked backend dependencies
#   node/     the Node.js runtime (OTP_NODE) for the plan-index and trace readers
#   app/      backend/ (with the built frontend in backend/static), rules/, mcp/ (+ production node_modules),
#             frontend/ (src + production node_modules: the Node readers import them), desktop/otp_desktop_entry.py
#   mcp-server/  the self-contained opentakeoff-mcp package (OTP_MCP_BUNDLE_DIR), when mcp/ can build it
#
# Then:  cd desktop/src-tauri && cargo tauri build --config tauri.bundle.conf.json
#
# Usage: desktop/scripts/assemble-resources.sh [--target <rust triple>] [--skip-frontend-build] [--clean]
#
# Incremental: each slow stage records a key (a hash of its inputs) in desktop/build/stamps/ and is skipped while the
# key is unchanged; app files are mirrored into place (build_cache.py sync), so unchanged files keep their mtimes and
# Cargo/Tauri see nothing new. --clean rebuilds everything from scratch; the output is the same either way. From a
# fresh checkout (CI) every stage runs, as before. The keys:
#   python runtime    PBS release/version/target + this script                     -> re-extracted
#   site-packages     the runtime key + requirements.lock + wheel platform          -> re-installed (uv)
#   node runtime      NODE_VERSION/platform + this script                           -> re-extracted
#   frontend npm ci   frontend/package.json + package-lock.json + node_modules/.package-lock.json + host node
#   frontend build    the npm key + every file under frontend/ (not node_modules) + backend/reading/defaults.json
#                     (imported by src) + VITE_* variables + the current backend/static (rebuilt if it was touched)
#   app node_modules  app/{mcp,frontend}/package.json + package-lock.json + NODE_VERSION/platform + this script
#   mcp-server        mcp/{index.js,app,README.md,MIGRATION.md,package.json,server.json,scripts/build-package.mjs}
# Downloads are verified against the publisher's SHA-256 sums. Nothing here reads or writes secrets.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DESKTOP="$ROOT/desktop"
BUILD="$DESKTOP/build"
OUT="$BUILD/resources"
CACHE="$BUILD/downloads"
STAMPS="$BUILD/stamps"
# shellcheck disable=SC1091
source "$DESKTOP/scripts/versions.env"

TARGET=""
BUILD_FRONTEND=1
CLEAN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --skip-frontend-build) BUILD_FRONTEND=0; shift ;;
    --clean) CLEAN=1; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [ -z "$TARGET" ]; then
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) TARGET=x86_64-unknown-linux-gnu ;;
    Linux-aarch64) TARGET=aarch64-unknown-linux-gnu ;;
    Darwin-arm64) TARGET=aarch64-apple-darwin ;;
    Darwin-x86_64) TARGET=x86_64-apple-darwin ;;
    *) echo "unsupported host $(uname -s)-$(uname -m); pass --target" >&2; exit 2 ;;
  esac
fi
case "$TARGET" in
  x86_64-unknown-linux-gnu) NODE_PLATFORM=linux-x64 ;;
  aarch64-unknown-linux-gnu) NODE_PLATFORM=linux-arm64 ;;
  aarch64-apple-darwin) NODE_PLATFORM=darwin-arm64 ;;
  x86_64-apple-darwin) NODE_PLATFORM=darwin-x64 ;;
  *) echo "unsupported target $TARGET (Windows: use assemble-resources.ps1)" >&2; exit 2 ;;
esac

need() { command -v "$1" >/dev/null 2>&1 || { echo "missing tool: $1" >&2; exit 2; }; }
need curl; need tar; need uv; need npm; need git; need python3
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
bc() { python3 "$DESKTOP/scripts/build_cache.py" "$@"; }
fresh() { bc fresh "$STAMPS" "$@"; }          # fresh <stage> <key> [<output that must exist>]...

# Per-stage wall time, printed as each stage finishes and again at the end, so a slow stage is easy to spot.
T_LAST="$(date +%s)"; T_START="$T_LAST"; TIMES=""
took() {
  local now; now="$(date +%s)"
  TIMES="$TIMES$(printf '   %-24s %4ss' "$1" "$((now - T_LAST))")"$'\n'
  echo "   ($1: $((now - T_LAST))s)"
  T_LAST="$now"
}

fetch() {  # fetch <url> <file>
  mkdir -p "$CACHE"
  if [ ! -s "$CACHE/$2" ]; then
    curl -fsSL --retry 3 -o "$CACHE/$2.part" "$1"
    mv "$CACHE/$2.part" "$CACHE/$2"
  fi
}

verify() {  # verify <file> <expected sha256>
  local got; got="$(sha256 "$CACHE/$1")"
  if [ "$got" != "$2" ]; then echo "checksum mismatch for $1: $got != $2" >&2; rm -f "${CACHE:?}/$1"; exit 1; fi
}

echo "== target $TARGET; output $OUT"
if [ "$CLEAN" = 1 ]; then
  echo "== --clean: removing the previous output and stage stamps"
  rm -rf "${BUILD:?}/resources" "${BUILD:?}/stamps" "${BUILD:?}/app-stage" "${BUILD:?}/native-libs"
fi
mkdir -p "$OUT/app" "$STAMPS"
# Anything else at the top of the output (an older layout, a stray file) would be bundled: drop it.
find "$OUT" -mindepth 1 -maxdepth 1 ! -name python ! -name node ! -name app ! -name mcp-server ! -name BUILD-INFO.json \
  -exec rm -rf {} +
# Stages whose result depends on how this script builds them are redone when it (or the helper) changes.
SCRIPT_KEY="$(bc key --file "$DESKTOP/scripts/assemble-resources.sh" --file "$DESKTOP/scripts/build_cache.py")"

# ---- Python (python-build-standalone) -------------------------------------------------------------------
PBS_FILE="cpython-${PYTHON_VERSION}+${PBS_RELEASE}-${TARGET}-install_only_stripped.tar.gz"
PBS_BASE="${PBS_BASE_URL:-https://github.com/astral-sh/python-build-standalone/releases/download}/${PBS_RELEASE}"
fetch "$PBS_BASE/SHA256SUMS" "pbs-${PBS_RELEASE}-SHA256SUMS"
fetch "$PBS_BASE/$PBS_FILE" "$PBS_FILE"
PBS_SHA="$(grep " $PBS_FILE\$" "$CACHE/pbs-${PBS_RELEASE}-SHA256SUMS" | cut -d' ' -f1)"
verify "$PBS_FILE" "$PBS_SHA"
PY="$OUT/python/bin/python3"
PY_KEY="$(bc key --str "$PBS_FILE" --str "$PBS_SHA" --str "$(uname -s)" --str "$SCRIPT_KEY")"
if fresh python "$PY_KEY" "$PY"; then
  echo "== python runtime unchanged ($PYTHON_VERSION+$PBS_RELEASE)"
else
  bc clear "$STAMPS" python; bc clear "$STAMPS" site-packages
  rm -rf "${OUT:?}/python"
  tar -xzf "$CACHE/$PBS_FILE" -C "$OUT"          # -> $OUT/python
  "$PY" -c 'import sys; assert sys.version_info[:2] == (3, 12), sys.version'
  # The backend never uses Tk. On Linux _tkinter links Tcl/Tk libraries that are not on the library path, which makes
  # linuxdeploy's ldd step abort the AppImage build ("Failed to run ldd"), so leave the GUI toolkit out.
  if [ "$(uname -s)" = Linux ]; then
    PYLIB="$OUT/python/lib"
    rm -rf "$PYLIB"/python3.12/tkinter "$PYLIB"/python3.12/idlelib "$PYLIB"/python3.12/turtledemo \
           "$PYLIB"/python3.12/lib-dynload/_tkinter*.so "$PYLIB"/libtcl*.so "$PYLIB"/tcl* "$PYLIB"/tk* \
           "$PYLIB"/itcl* "$PYLIB"/thread* "$PYLIB"/python3.12/turtle.py
  fi
  bc done "$STAMPS" python "$PY_KEY"
fi
SITE="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
took "python runtime"

# Pick wheels for the oldest system the app supports, not for the build machine: macOS from tauri.conf.json
# (bundle.macOS.minimumSystemVersion), glibc 2.31 on Linux (Ubuntu 20.04, Debian 11). check_lock_wheels.py checks
# the lock against the same floors.
case "$TARGET" in
  *-apple-darwin)
    MACOSX_DEPLOYMENT_TARGET="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["bundle"]["macOS"]["minimumSystemVersion"])' "$DESKTOP/src-tauri/tauri.conf.json")"
    export MACOSX_DEPLOYMENT_TARGET
    UV_PLATFORM="$TARGET" ;;
  x86_64-unknown-linux-gnu) UV_PLATFORM=x86_64-manylinux_2_31 ;;
  aarch64-unknown-linux-gnu) UV_PLATFORM=aarch64-manylinux_2_31 ;;
esac
SITE_KEY="$(bc key --str "$PY_KEY" --file "$DESKTOP/requirements.lock" --str "$UV_PLATFORM" --str "${MACOSX_DEPLOYMENT_TARGET:-}")"
if fresh site-packages "$SITE_KEY" "$SITE"; then
  echo "== locked dependencies unchanged (requirements.lock): uv install skipped"
else
  bc clear "$STAMPS" site-packages
  # Back to the runtime's own site-packages (from the archive), then install the lock into it.
  SITE_REL="python/$("$PY" -c 'import os,sys,sysconfig; print(os.path.relpath(sysconfig.get_paths()["purelib"], sys.prefix))')"
  rm -rf "${SITE:?}"
  tar -xzf "$CACHE/$PBS_FILE" -C "$OUT" "$SITE_REL"
  echo "== installing the locked dependencies into $SITE"
  uv pip install --python "$PY" --target "$SITE" --python-platform "$UV_PLATFORM" --require-hashes --no-deps --only-binary :all: \
    -r "$DESKTOP/requirements.lock"
  # Bytecode here, inside the stage, so it is part of what the stamp records (the app runs with
  # PYTHONDONTWRITEBYTECODE=1). Best effort: a file that does not compile is compiled at first import.
  "$PY" -m compileall -q -j 0 --invalidation-mode unchecked-hash "$SITE" >/dev/null || true
  bc done "$STAMPS" site-packages "$SITE_KEY"
fi
took "site-packages"

# ---- Node.js ---------------------------------------------------------------------------------------------
NODE_DIR="node-v${NODE_VERSION}-${NODE_PLATFORM}"
fetch "https://nodejs.org/dist/v${NODE_VERSION}/SHASUMS256.txt" "node-v${NODE_VERSION}-SHASUMS256.txt"
fetch "https://nodejs.org/dist/v${NODE_VERSION}/${NODE_DIR}.tar.gz" "${NODE_DIR}.tar.gz"
NODE_SHA="$(grep " ${NODE_DIR}.tar.gz\$" "$CACHE/node-v${NODE_VERSION}-SHASUMS256.txt" | cut -d' ' -f1)"
verify "${NODE_DIR}.tar.gz" "$NODE_SHA"
NODE="$OUT/node/bin/node"
NODE_KEY="$(bc key --str "$NODE_DIR" --str "$NODE_SHA" --str "$SCRIPT_KEY")"
if fresh node "$NODE_KEY" "$NODE"; then
  echo "== node runtime unchanged (v$NODE_VERSION)"
else
  bc clear "$STAMPS" node
  rm -rf "${OUT:?}/node"; mkdir -p "$OUT/node"
  tar -xzf "$CACHE/${NODE_DIR}.tar.gz" -C "$OUT/node" --strip-components=1 "${NODE_DIR}/bin/node" "${NODE_DIR}/LICENSE"
  bc done "$STAMPS" node "$NODE_KEY"
fi
"$NODE" --version
took "node runtime"

# ---- Application files ----------------------------------------------------------------------------------
if [ "$BUILD_FRONTEND" = 1 ]; then
  FE="$ROOT/frontend"
  fe_npm_key() { bc key --file "$FE/package.json" --file "$FE/package-lock.json" --file "$FE/node_modules/.package-lock.json" \
    --str "$(node --version) $(uname -s)-$(uname -m)"; }
  FE_NPM_KEY="$(fe_npm_key)"
  if fresh frontend-npm "$FE_NPM_KEY" "$FE/node_modules"; then
    echo "== frontend dependencies unchanged (frontend/package-lock.json): npm ci skipped"
  else
    bc clear "$STAMPS" frontend-npm; bc clear "$STAMPS" frontend-build
    (cd "$FE" && npm ci --no-audit --no-fund)
    FE_NPM_KEY="$(fe_npm_key)"
    bc done "$STAMPS" frontend-npm "$FE_NPM_KEY"
  fi
  took "frontend npm ci"
  # src/lib/reading/settings.mjs imports backend/reading/defaults.json (test_build_cache.py keeps this list complete).
  FE_BUILD_KEY="$(bc key --str "$FE_NPM_KEY" --tree "$FE" --skip node_modules --skip .DS_Store --file "$ROOT/backend/reading/defaults.json" \
    --str "$(env | grep '^VITE_' | LC_ALL=C sort || true)")"
  if fresh frontend-build "$FE_BUILD_KEY $(bc key --tree "$ROOT/backend/static")" "$ROOT/backend/static/index.html"; then
    echo "== frontend sources unchanged: backend/static is current (vite build skipped)"
  else
    echo "== building the frontend (into backend/static)"
    bc clear "$STAMPS" frontend-build
    (cd "$FE" && npm run build)
    bc done "$STAMPS" frontend-build "$FE_BUILD_KEY $(bc key --tree "$ROOT/backend/static")"
  fi
  took "frontend build"
fi
[ -f "$ROOT/backend/static/index.html" ] || { echo "backend/static has no built frontend" >&2; exit 1; }

echo "== the door detector model (free, runs on this computer; backend/door_detect.py reads app/models/door-detector)"
# Never in git: fetched from the public Hugging Face release at the revision pinned in door_detect_settings.json and
# checked against its sha256, so the installed app finds doors offline from the first launch.
read -r DM_URL DM_FILE DM_SHA < <("$PY" -c 'import json,sys;m=json.load(open(sys.argv[1]))["model"];print("https://huggingface.co/%s/resolve/%s/%s" % (m["repo"], m["revision"], m["file"]), m["file"].split("/")[-1], m["sha256"])' "$ROOT/backend/door_detect_settings.json")
fetch "${OTP_DOOR_MODEL_URL:-$DM_URL}" "$DM_FILE"
[ "$(sha256 "$CACHE/$DM_FILE")" = "$DM_SHA" ] || { echo "door model sha256 mismatch: $CACHE/$DM_FILE" >&2; rm -f "${CACHE:?}/$DM_FILE"; exit 1; }

echo "== copying tracked app files"
# Staged first (tar keeps the working tree's mtimes), then mirrored into app/: only what changed is copied, what is
# gone is deleted, and the production node_modules below and the compiled __pycache__ are left in place.
STAGE="$BUILD/app-stage"
rm -rf "${BUILD:?}/app-stage"; mkdir -p "$STAGE/desktop" "$STAGE/models/door-detector"
(cd "$ROOT" && git ls-files -z backend rules mcp frontend/src frontend/package.json frontend/package-lock.json \
  | grep -zv -E '^(backend/tests/|mcp/test/|backend/.*\.env$)' \
  | tar --null -T - -cf -) | tar -xf - -C "$STAGE"
cp -Rp "$ROOT/backend/static" "$STAGE/backend/static"
cp -p "$DESKTOP/python/otp_desktop_entry.py" "$STAGE/desktop/"
cp -p "$ROOT/LICENSE" "$ROOT/NOTICE" "$ROOT/THIRD-PARTY-NOTICES.md" "$STAGE/"
cp -p "$CACHE/$DM_FILE" "$STAGE/models/door-detector/"
bc sync "$STAGE" "$OUT/app" --keep mcp/node_modules --keep frontend/node_modules --keep-name __pycache__
rm -rf "${BUILD:?}/app-stage"
bc prune-pyc "$OUT/app"
took "app files"

echo "== production node_modules for mcp/ and frontend/ (the Node readers import them)"
for pkg in mcp frontend; do
  NM_KEY="$(bc key --file "$OUT/app/$pkg/package.json" --file "$OUT/app/$pkg/package-lock.json" \
    --str "$NODE_VERSION $NODE_PLATFORM" --str "$SCRIPT_KEY")"
  if fresh "npm-$pkg" "$NM_KEY" "$OUT/app/$pkg/node_modules"; then
    echo "   app/$pkg/node_modules unchanged ($pkg/package-lock.json): npm ci skipped"
    continue
  fi
  bc clear "$STAMPS" "npm-$pkg"
  rm -rf "${OUT:?}/app/$pkg/node_modules"
  if [ "$pkg" = mcp ]; then
    PATH="$OUT/node/bin:$PATH" npm --prefix "$OUT/app/mcp" ci --omit=dev --no-audit --no-fund
  else
    PATH="$OUT/node/bin:$PATH" npm --prefix "$OUT/app/frontend" ci --omit=dev --ignore-scripts --no-audit --no-fund
  fi
  # npm installs both libc flavours of native add-ons on Linux. The musl one cannot run here, and linuxdeploy (the
  # AppImage step) runs ldd on every ELF it finds and aborts on it ("Failed to run ldd"), so ship only what can load.
  if [ "$(uname -s)" = Linux ]; then
    find "$OUT/app/$pkg/node_modules" -type d -name '*-musl' -prune -exec rm -rf {} +
  fi
  bc done "$STAMPS" "npm-$pkg" "$NM_KEY"
done
took "app node_modules"

echo "== the opentakeoff-mcp server: self-contained copy for offline use (backend gets OTP_MCP_BUNDLE_DIR)"
# Built by mcp/scripts/build-package.mjs (its runtime dependencies installed, pure JavaScript, so one build serves
# every platform). It sits in the app's resources, so the app's own auto-update carries it. OTP_MCP_SOURCE points
# at another mcp/ checkout.
MCP_SRC="${OTP_MCP_SOURCE:-$ROOT/mcp}"
if [ -f "$MCP_SRC/scripts/build-package.mjs" ]; then
  MCP_KEY="$(bc key --str "$MCP_SRC" --tree "$MCP_SRC/app" --skip node_modules --file "$MCP_SRC/index.js" \
    --file "$MCP_SRC/README.md" --file "$MCP_SRC/MIGRATION.md" --file "$MCP_SRC/package.json" \
    --file "$MCP_SRC/server.json" --file "$MCP_SRC/scripts/build-package.mjs" --str "$(node --version)" --str "$SCRIPT_KEY")"
  if fresh mcp-server "$MCP_KEY" "$OUT/mcp-server/index.js"; then
    echo "   mcp-server unchanged"
  else
    bc clear "$STAMPS" mcp-server
    node "$MCP_SRC/scripts/build-package.mjs" --out "$OUT/mcp-server" --with-deps
    bc done "$STAMPS" mcp-server "$MCP_KEY"
  fi
  "$NODE" --check "$OUT/mcp-server/index.js"
else
  echo "warning: $MCP_SRC/scripts/build-package.mjs not found: no bundled MCP server (Settings offers npx only)" >&2
  rm -rf "${OUT:?}/mcp-server"; bc clear "$STAMPS" mcp-server
fi
took "mcp-server"

echo "== precompiling bytecode (the app runs with PYTHONDONTWRITEBYTECODE=1; site-packages was compiled above)"
# Up-to-date .pyc files (same source mtime and size) are left as they are, so this is quick when little changed.
"$PY" -m compileall -q -j 0 --invalidation-mode unchecked-hash "$OUT/app/backend" >/dev/null || true
took "bytecode"

# ---- Linux: the native libraries WeasyPrint and the window need that linuxdeploy never bundles ---------------
# linuxdeploy's exclude list keeps fontconfig, freetype and harfbuzz out of an AppImage (it assumes the host has
# them) and fribidi is not carried either. On a machine without them the AppImage does not start (the window and
# WeasyPrint both need them), so they are staged here (libharfbuzz-subset too when the build machine has it: WeasyPrint uses it when present) and listed for the AppImage in an extra Tauri config (the release build passes it with
# --config; the .deb depends on the packages instead). linuxdeploy then bundles THEIR dependencies as usual.
# Files are replaced only when their contents change, so a rebuild leaves them (and their mtimes) alone.
case "$TARGET" in
  *-linux-gnu)
    NATIVE="$BUILD/native-libs"
    mkdir -p "$NATIVE"
    LIBS=""
    # libharfbuzz-subset is optional: Ubuntu 22.04 (harfbuzz 2.7.4) has no package for it, and without it WeasyPrint
    # subsets the embedded fonts with fontTools instead (same PDF, a little slower).
    for soname in libharfbuzz.so.0 libharfbuzz-subset.so.0 libfontconfig.so.1 libfreetype.so.6 libfribidi.so.0; do
      src="$(ldconfig -p | awk -v n="$soname" '$1 == n { print $NF; exit }')"
      if [ -z "$src" ] || [ ! -e "$src" ]; then
        if [ "$soname" = libharfbuzz-subset.so.0 ]; then
          echo "== note: $soname not on the build machine (none on Ubuntu 22.04); not bundled, WeasyPrint subsets fonts with fontTools"
          continue
        fi
        echo "missing $soname on the build machine (apt install libharfbuzz0b libfontconfig1 libfreetype6 libfribidi0; libharfbuzz-subset0 too where it exists)" >&2; exit 1
      fi
      cp -L "$src" "$NATIVE/$soname.new"
      bc replace-if-changed "$NATIVE/$soname.new" "$NATIVE/$soname"
      LIBS="$LIBS $soname"
    done
    for f in "$NATIVE"/*; do
      case " $LIBS " in *" $(basename "$f") "*) ;; *) rm -f "$f" ;; esac
    done
    python3 - "$NATIVE" $LIBS > "$BUILD/tauri.appimage-libs.conf.json.new" <<'PY'
import json, sys
native, names = sys.argv[1], sys.argv[2:]
print(json.dumps({"bundle": {"linux": {"appimage": {"files": {f"usr/lib/{n}": f"{native}/{n}" for n in names}}}}}, indent=1))
PY
    bc replace-if-changed "$BUILD/tauri.appimage-libs.conf.json.new" "$BUILD/tauri.appimage-libs.conf.json"
    echo "== AppImage native libraries staged in $NATIVE (config: desktop/build/tauri.appimage-libs.conf.json)" ;;
esac

# Rewritten only when it changes (the commit does on every new commit), so an unchanged tree stays untouched.
COMMIT="$(cd "$ROOT" && git rev-parse HEAD)"
cat > "$OUT/BUILD-INFO.json.new" <<JSON
{"commit": "$COMMIT", "target": "$TARGET", "python": "$PYTHON_VERSION+$PBS_RELEASE", "node": "$NODE_VERSION",
 "mcp_server": "$( [ -f "$OUT/mcp-server/package.json" ] && "$NODE" -p 'require(process.argv[1]).version' "$OUT/mcp-server/package.json" || echo none)",
 "lock_sha256": "$(sha256 "$DESKTOP/requirements.lock")"}
JSON
bc replace-if-changed "$OUT/BUILD-INFO.json.new" "$OUT/BUILD-INFO.json"
took "native libs, build info"
du -sh "$OUT"/* | sed 's/^/   /'
echo "== stage times"
printf '%s' "$TIMES"
printf '   %-24s %4ss\n' total "$(( $(date +%s) - T_START ))"
echo "== done. Next: cd desktop/src-tauri && cargo tauri build --config tauri.bundle.conf.json"
