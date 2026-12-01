#!/usr/bin/env bash
# End-to-end test of the in-app updater on Linux, without GitHub: an "installed" 0.1.0 finds 0.1.1 on a local
# update server, shows "Update available", installs it when "Restart to update" is clicked, restarts into 0.1.1,
# and the workspace keeps its data.
#
#   desktop/scripts/test-update-e2e.sh            (needs: Xvfb, xdotool, ImageMagick import, dbus-run-session,
#                                                  gnome-keyring, secret-tool, cargo tauri, the backend venv)
#
# * A THROWAWAY updater key pair is generated in a temp folder and deleted at the end. Never commit test keys.
# * The builds use a test-only config overlay: the throwaway public key and dangerousInsecureTransportProtocol
#   (the local server is plain http). Release builds never get either.
# * The "installed app" is the raw release binary, and the update is the raw 0.1.1 binary named like an AppImage:
#   on Linux the updater replaces the running executable (its AppImage path), the same code path an AppImage
#   update takes. Building a real AppImage needs linuxdeploy from github.com.
#
# The loose binaries find their backend through the repository checkout; an installed OpenTakeoff .deb
# (/usr/lib/OpenTakeoff) would be used instead, so the script refuses to run next to one.
# Environment: OTP_DESKTOP_PYTHON (backend Python, default backend/.venv), KEEP=1 keeps the temp folder.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TAURI_DIR="$ROOT/desktop/src-tauri"
if [ -d /usr/lib/OpenTakeoff ]; then echo "remove the installed OpenTakeoff package first (its resources would be used)"; exit 2; fi
T="$(mktemp -d)"
cleanup() {
  pkill -f "$T/install/opentakeoff" 2>/dev/null || true
  [ -n "${SERVER_PID:-}" ] && kill "$SERVER_PID" 2>/dev/null || true
  rm -rf "$T/keys"
  [ "${KEEP:-0}" = 1 ] && echo "kept $T" || rm -rf "$T"
}
trap cleanup EXIT
export OTP_DESKTOP_PYTHON="${OTP_DESKTOP_PYTHON:-$ROOT/backend/.venv/bin/python}"
PORT=8931

echo "== throwaway updater key pair (in $T/keys, deleted at exit)"
mkdir -p "$T/keys" "$T/install" "$T/serve"
(cd "$TAURI_DIR" && cargo tauri signer generate --ci -p "" -w "$T/keys/test.key" -f >/dev/null)
PUB="$(cat "$T/keys/test.key.pub")"

build() {  # build <version> -> $T/opentakeoff-<version>
  python3 - "$1" "$PUB" > "$T/overlay-$1.json" <<'PY'
import json, sys
print(json.dumps({"version": sys.argv[1],
                  "plugins": {"updater": {"pubkey": sys.argv[2], "dangerousInsecureTransportProtocol": True}}}))
PY
  (cd "$TAURI_DIR" && cargo tauri build --debug --no-bundle --features updater --config "$T/overlay-$1.json" >"$T/build-$1.log" 2>&1) \
    || { tail -30 "$T/build-$1.log"; exit 1; }
  cp "$TAURI_DIR/target/debug/opentakeoff" "$T/opentakeoff-$1"
}
echo "== build 0.1.0 (installed) and 0.1.1 (the update)"
build 0.1.0
build 0.1.1
cp "$T/opentakeoff-0.1.0" "$T/install/opentakeoff"

echo "== sign 0.1.1 and publish latest.json on http://127.0.0.1:$PORT"
cp "$T/opentakeoff-0.1.1" "$T/serve/OpenTakeoff_0.1.1_amd64.AppImage"
(cd "$TAURI_DIR" && cargo tauri signer sign -f "$T/keys/test.key" -p "" "$T/serve/OpenTakeoff_0.1.1_amd64.AppImage" >/dev/null)
python3 "$ROOT/desktop/scripts/make_update_manifest.py" --version 0.1.1 --base-url "http://127.0.0.1:$PORT" \
  --notes "local e2e" --out "$T/serve/latest.json" "$T/serve"
if curl -s -o /dev/null "http://127.0.0.1:$PORT/"; then echo "port $PORT is already in use"; exit 1; fi
python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$T/serve" >"$T/serve.log" 2>&1 &
SERVER_PID=$!

cat > "$T/session.sh" <<'EOF'
#!/bin/bash
set -u
T="$1"; PORT="$2"
export DISPLAY=:97
Xvfb :97 -screen 0 1600x1000x24 >/dev/null 2>&1 &
XV=$!
# A fresh keyring for this run (an existing one would have another password).
export XDG_DATA_HOME="$T/xdg-data" XDG_CONFIG_HOME="$T/xdg-config"
mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME"
printf 'pw' | gnome-keyring-daemon --unlock --components=secrets > "$T/keyring.env" 2>/dev/null
eval "$(sed 's/^/export /' "$T/keyring.env")"
sleep 1
export OTP_DESKTOP_HOME="$T/home" OTP_UPDATE_BASE_URL="http://127.0.0.1:$PORT" OTP_UPDATE_FIRST_CHECK_S=8 WEBKIT_DISABLE_COMPOSITING_MODE=1
LOG="$T/home/logs/desktop.log"
"$T/install/opentakeoff" > "$T/app.log" 2>&1 &
for i in $(seq 90); do grep -q "Application startup complete" "$T/home/logs/backend.log" 2>/dev/null && break; sleep 1; done
APIPORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$T/home/logs/backend.log" | tail -1 | cut -d= -f2)
TOKEN=$(secret-tool lookup service OpenTakeoff username OTP_LOCAL_TOKEN)
PID=$(curl -s -X POST -H "X-OTP-Local-Token: $TOKEN" -H 'content-type: application/json' \
  -d '{"name":"Kept across the update"}' "http://127.0.0.1:$APIPORT/api/projects" | python3 -c 'import json,sys;print(json.load(sys.stdin)["id"])')
echo "project=$PID"
for i in $(seq 90); do grep -q "waiting for Restart to update" "$LOG" 2>/dev/null && break; sleep 1; done
sleep 4
import -window root "$T/1-update-available.png"
sha256sum "$T/home/workspace/projects/$PID/project.json" | cut -d' ' -f1 > "$T/before.sha"
# The banner sits at the bottom right of the 1440x900 window: click its "Restart to update" link.
xdotool mousemove "${CLICK_X:-1262}" "${CLICK_Y:-871}" click 1
for i in $(seq 120); do grep -q "OpenTakeoff 0.1.1 starting" "$LOG" 2>/dev/null && break; sleep 1; done
for i in $(seq 90); do [ "$(grep -c 'Application startup complete' "$T/home/logs/backend.log" 2>/dev/null)" -ge 1 ] && break; sleep 1; done
sleep 8
import -window root "$T/2-after-update.png"
APIPORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$T/home/logs/backend.log" | tail -1 | cut -d= -f2)
echo "projects after: $(curl -s -H "X-OTP-Local-Token: $TOKEN" "http://127.0.0.1:$APIPORT/api/projects" | python3 -c 'import json,sys;d=json.load(sys.stdin);d=d if isinstance(d,list) else d.get("projects",[]);print([p.get("name") for p in d])')"
sha256sum "$T/home/workspace/projects/$PID/project.json" | cut -d' ' -f1 > "$T/after.sha"
unset TOKEN
xdotool mousemove 48 12 click 1; sleep 1
pkill -TERM -f "$T/install/opentakeoff"; sleep 3
pkill -f otp_desktop_entry 2>/dev/null
kill $XV
EOF
chmod +x "$T/session.sh"

echo "== run the installed 0.1.0, wait for the update, click Restart to update"
CLICK_X="${CLICK_X:-}" CLICK_Y="${CLICK_Y:-}" timeout 400 dbus-run-session -- "$T/session.sh" "$T" "$PORT" 2>/dev/null | grep -v '^$' || true

echo "== results"
cat "$T/home/logs/desktop.log"
fail=0
check() { if eval "$1"; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }
check 'grep -q "OpenTakeoff 0.1.0 starting" "$T/home/logs/desktop.log"' "0.1.0 started"
check 'grep -q "update 0.1.1 downloaded and verified" "$T/home/logs/desktop.log"' "0.1.1 found, downloaded and signature-verified"
check 'grep -q "installing update 0.1.1" "$T/home/logs/desktop.log"' "installed only after Restart to update was clicked"
check 'cmp -s "$T/install/opentakeoff" "$T/opentakeoff-0.1.1"' "the installed binary is now 0.1.1"
check 'grep -q "OpenTakeoff 0.1.1 starting" "$T/home/logs/desktop.log"' "0.1.1 started after the restart"
check '[ -s "$T/before.sha" ] && cmp -s "$T/before.sha" "$T/after.sha"' "the workspace project is unchanged"
check 'grep -q "Kept across the update" <(grep -h "" "$T"/home/workspace/projects/*/project.json)' "the project is still in the workspace"
check 'grep -q "server stopped (graceful)" "$T/home/logs/backend.log.1"' "the old server stopped gracefully before the install"
mkdir -p "${EVIDENCE_DIR:-$T}"
cp "$T"/*.png "${EVIDENCE_DIR:-$T}/" 2>/dev/null || true
[ "$fail" = 0 ] && echo "update e2e passed" || { echo "update e2e FAILED"; tail -20 "$T/app.log"; exit 1; }
