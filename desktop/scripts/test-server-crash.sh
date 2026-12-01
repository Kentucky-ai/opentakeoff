#!/usr/bin/env bash
# The server dies under a running window (kill -9, out of memory): the shell must notice, say so in desktop.log,
# restart it (window reloads, workspace untouched), and give up with the error screen when it keeps dying.
#
#   desktop/scripts/test-server-crash.sh     (needs Xvfb, dbus-run-session, gnome-keyring, secret-tool, the backend venv)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -d /usr/lib/OpenTakeoff ]; then echo "remove the installed OpenTakeoff package first (its resources would be used)"; exit 2; fi
export OTP_DESKTOP_PYTHON="${OTP_DESKTOP_PYTHON:-$ROOT/backend/.venv/bin/python}"
(cd "$ROOT/desktop/src-tauri" && cargo build --quiet)
BIN="$ROOT/desktop/src-tauri/target/debug/opentakeoff"
T="$(mktemp -d)"
trap '[ "${KEEP:-0}" = 1 ] && echo "kept $T" || rm -rf "$T"; pkill -f "$T" 2>/dev/null || true' EXIT
cat > "$T/session.sh" <<'INNER'
#!/bin/bash
set -u
T="$1"; BIN="$2"
export DISPLAY=:95 WEBKIT_DISABLE_COMPOSITING_MODE=1 OTP_DESKTOP_HOME="$T/home"
Xvfb :95 -screen 0 1400x900x24 >/dev/null 2>&1 & XV=$!
export XDG_DATA_HOME="$T/xdg-data" XDG_CONFIG_HOME="$T/xdg-config"; mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME"
printf 'pw' | gnome-keyring-daemon --unlock --components=secrets > "$T/keyring.env" 2>/dev/null
eval "$(sed 's/^/export /' "$T/keyring.env")"
LOG="$T/home/logs"
"$BIN" > "$T/app.log" 2>&1 &
APP=$!
# up: the server logged "startup complete"; then give the shell time to see /api/health and load the window, so
# the next kill hits a running app rather than one still starting (which is a different, already handled case).
up() { for i in $(seq 120); do [ "$(grep -c 'Application startup complete' "$LOG/backend.log" 2>/dev/null || true)" -ge 1 ] && { sleep 4; return 0; }; sleep 1; done; return 1; }
server() { pgrep -f "otp_desktop_entry.py --port 0" | head -1; }
up; echo "first=$(server)" > "$T/result"
for n in 1 2 3; do
  S=$(server); kill -9 "$S"
  for i in $(seq 40); do N=$(server || true); [ -n "$N" ] && [ "$N" != "$S" ] && break; sleep 1; done
  up; PORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$LOG/backend.log" | tail -1 | cut -d= -f2)
  echo "restart$n=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/health")" >> "$T/result"
done
S=$(server); kill -9 "$S"; sleep 8                      # the fourth crash in a few minutes: no restart
echo "after4=$(server)" >> "$T/result"
import -window root "$T/error-screen.png" 2>/dev/null || true
kill "$APP"; sleep 3; pkill -f otp_desktop_entry 2>/dev/null; kill $XV
INNER
chmod +x "$T/session.sh"
timeout 600 dbus-run-session -- "$T/session.sh" "$T" "$BIN" >/dev/null 2>&1 || true
cat "$T/result"; echo "-- desktop.log"; cat "$T/home/logs/desktop.log"
fail=0
check() { if eval "$1"; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }
check '[ "$(grep -c "stopped unexpectedly" "$T/home/logs/desktop.log")" = 4 ]' "every crash is noticed and logged"
check '[ "$(grep -c "restart[123]=200" "$T/result")" = 3 ]' "the first three crashes are restarted and healthy"
check 'grep -qx "after4=" "$T/result"' "the fourth crash is not restarted"
[ -n "${EVIDENCE_DIR:-}" ] && { mkdir -p "$EVIDENCE_DIR"; cp "$T/error-screen.png" "$EVIDENCE_DIR/" 2>/dev/null || true; }
[ "$fail" = 0 ] && echo "server crash test passed" || { echo "server crash test FAILED"; tail -20 "$T/app.log"; exit 1; }
