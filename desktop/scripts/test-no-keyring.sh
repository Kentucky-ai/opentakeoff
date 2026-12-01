#!/usr/bin/env bash
# Linux without a Secret Service: the app must still run (protected key file, one notice), keep the same secrets
# across starts, hand them to a keyring that appears later, and never create the workspace before the checks pass.
#
#   desktop/scripts/test-no-keyring.sh     (needs Xvfb, dbus-run-session, gnome-keyring, secret-tool, the backend venv)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -d /usr/lib/OpenTakeoff ]; then echo "remove the installed OpenTakeoff package first (its resources would be used)"; exit 2; fi
export OTP_DESKTOP_PYTHON="${OTP_DESKTOP_PYTHON:-$ROOT/backend/.venv/bin/python}"
(cd "$ROOT/desktop/src-tauri" && cargo build --quiet)
BIN="$ROOT/desktop/src-tauri/target/debug/opentakeoff"
LAUNCHER="$ROOT/desktop/src-tauri/target/debug/otp-launcher"
T="$(mktemp -d)"
trap '[ "${KEEP:-0}" = 1 ] && echo "kept $T" || rm -rf "$T"; pkill -f "$T" 2>/dev/null || true' EXIT
fail=0
check() { if eval "$1"; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }

echo "== 0. a start that cannot go on (config folder unusable) creates no workspace"
H0="$T/h0"; mkdir -p "$H0"; : > "$H0/not-a-folder"
set +e
out0="$(env -i PATH="$PATH" HOME="$H0" XDG_CONFIG_HOME="$H0/not-a-folder" XDG_DATA_HOME="$H0/data" XDG_CACHE_HOME="$H0/cache" \
  XDG_STATE_HOME="$H0/state" OTP_DESKTOP_PYTHON="$OTP_DESKTOP_PYTHON" DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
  timeout 60 "$LAUNCHER" --smoke 2>&1)"
set -e
check '[ ! -e "$H0/data/OpenTakeoff/workspace" ] && [ ! -e "$H0/data/OpenTakeoff" ]' "0. no workspace folder after a failed start ($(echo "$out0" | tail -1 | cut -c1-80))"

cat > "$T/session.sh" <<'INNER'
#!/bin/bash
# session.sh <T> <phase>: phase "nokeyring" runs without any Secret Service, "keyring" with a fresh unlocked one
set -u
T="$1"; PHASE="$2"
export HOME="$T/home" DISPLAY=:94 WEBKIT_DISABLE_COMPOSITING_MODE=1
mkdir -p "$HOME"
pgrep -f "Xvfb :94" >/dev/null || { Xvfb :94 -screen 0 1400x900x24 >/dev/null 2>&1 & sleep 1; }
if [ "$PHASE" = keyring ]; then
  export XDG_DATA_HOME="$T/kr-data"; mkdir -p "$XDG_DATA_HOME"   # a keyring of its own (also empty)
  eval "$(printf 'pw' | gnome-keyring-daemon --unlock --components=secrets 2>/dev/null | sed 's/^/export /')"
fi
LOG="$HOME/.local/state/OpenTakeoff/logs"
rm -f "$LOG/backend.log"
"$T/bin" > "$T/app-$PHASE.log" 2>&1 &
APP=$!
for i in $(seq 120); do grep -q "Application startup complete" "$LOG/backend.log" 2>/dev/null && break; sleep 1; done
sleep 6
import -window root "$T/$PHASE.png" 2>/dev/null || true
PORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$LOG/backend.log" | tail -1 | cut -d= -f2)
curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/health" > "$T/health-$PHASE"
[ "$PHASE" = keyring ] && secret-tool lookup service OpenTakeoff username OTP_SECRET_KEY > "$T/kr-key" || true
kill "$APP"; sleep 4; pkill -f otp_desktop_entry 2>/dev/null || true
INNER
chmod +x "$T/session.sh"; cp "$BIN" "$T/bin"

echo "== 1. no Secret Service, first start"
timeout 200 dbus-run-session -- "$T/session.sh" "$T" nokeyring >/dev/null 2>&1 || true
KF="$T/home/.config/OpenTakeoff/secrets.env"
check '[ "$(cat "$T/health-nokeyring")" = 200 ]' "1. the app runs (server healthy)"
check '[ -f "$KF" ] && [ "$(stat -c %a "$KF")" = 600 ] && [ "$(stat -c %a "$(dirname "$KF")")" = 700 ]' "1. key file mode 600 in a 700 folder"
check 'grep -q "^OTP_SECRET_KEY=" "$KF" && grep -q "^OTP_LOCAL_TOKEN=" "$KF" && grep -q "^SPLINE_SESSION_SECRET=" "$KF"' "1. all three secrets are in it"
check '! grep -rqF "$(sed -n s/^OTP_SECRET_KEY=//p "$KF")" "$T/home/.local/state" "$T/app-nokeyring.log"' "1. no secret value in any log"
check 'grep -q "no system keyring" "$T/home/.local/state/OpenTakeoff/logs/desktop.log"' "1. logged in desktop.log"
KEY1="$(sed -n 's/^OTP_SECRET_KEY=//p' "$KF")"
mkdir -p "$T/evidence"; cp "$T/nokeyring.png" "$T/evidence/first-start-no-keyring.png" 2>/dev/null || true

echo "== 2. second start, still no Secret Service: same secrets, no notice"
timeout 200 dbus-run-session -- "$T/session.sh" "$T" nokeyring >/dev/null 2>&1 || true
check '[ "$(sed -n "s/^OTP_SECRET_KEY=//p" "$KF")" = "$KEY1" ]' "2. the same key"
check '[ "$(grep -c "no system keyring" "$T/home/.local/state/OpenTakeoff/logs/desktop.log")" = 2 ]' "2. still on the file (logged each start)"
cp "$T/nokeyring.png" "$T/evidence/second-start-no-notice.png" 2>/dev/null || true

echo "== 3. a keyring appears: the key moves into it and the file is removed"
timeout 200 dbus-run-session -- "$T/session.sh" "$T" keyring >/dev/null 2>&1 || true
check '[ "$(cat "$T/health-keyring")" = 200 ]' "3. the app runs on the keyring"
check '[ "$(cat "$T/kr-key")" = "$KEY1" ]' "3. the keyring holds the same key (what it sealed still opens)"
check '[ ! -e "$KF" ]' "3. the key file is gone"
check 'grep -q "keyring is back" "$T/home/.local/state/OpenTakeoff/logs/desktop.log"' "3. logged"
[ -n "${EVIDENCE_DIR:-}" ] && { mkdir -p "$EVIDENCE_DIR"; cp "$T"/evidence/*.png "$EVIDENCE_DIR/" 2>/dev/null || true; }
[ "$fail" = 0 ] && echo "no-keyring test passed" || { echo "no-keyring test FAILED"; tail -15 "$T/app-nokeyring.log"; exit 1; }
