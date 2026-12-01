#!/usr/bin/env bash
# The Kentucky AI portal inside the desktop window, on Linux, against the stub portal (backend/tests/fake_ka_platform.py):
#
#   1. Marketplace (signed out, opened at the sign-in): the pane runs the app's OAuth page, one login signs the portal AND
#      the app in (no system browser), then the pane reopens already signed in through a one-time portal login link;
#   2. the page there adds an extension: the app asks Kentucky AI again and the feature unlocks, with no restart;
#   3. a Google sign-in link in the portal opens in the system browser, not in the pane, and the pane says
#      "Finish in your browser, then come back";
#   4. payments stay in the app: the billing page with a 3-D Secure challenge in a frame renders and completes in the pane.
#
#   desktop/scripts/test-portal-pane.sh     (needs Xvfb, dbus-run-session, gnome-keyring, secret-tool, the backend venv)
# The stub clicks its own buttons (--auto-click) so the run needs no pointer. Screenshots go to $EVIDENCE_DIR.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -d /usr/lib/OpenTakeoff ]; then echo "remove the installed OpenTakeoff package first"; exit 2; fi
export OTP_DESKTOP_PYTHON="${OTP_DESKTOP_PYTHON:-$ROOT/backend/.venv/bin/python}"
(cd "$ROOT/desktop/src-tauri" && cargo build --quiet)
BIN="$ROOT/desktop/src-tauri/target/debug/opentakeoff"
T="$(mktemp -d)"
FAKE_PORT="${FAKE_PORT:-8767}"
cleanup() { pkill -f "fake_ka_platform.py --port $FAKE_PORT" 2>/dev/null || true; pkill -f "$T" 2>/dev/null || true
  [ "${KEEP:-0}" = 1 ] && echo "kept $T" || rm -rf "$T"; }
trap cleanup EXIT

cat > "$T/session.sh" <<'INNER'
#!/bin/bash
set -u
T="$1"; BIN="$2"; ROOT="$3"; FAKE_PORT="$4"
export DISPLAY=:92 WEBKIT_DISABLE_COMPOSITING_MODE=1 OTP_DESKTOP_HOME="$T/home"
pgrep -f "Xvfb :92" >/dev/null || { Xvfb :92 -screen 0 1440x900x24 >/dev/null 2>&1 & sleep 1; }
export XDG_DATA_HOME="$T/xdg-data" XDG_CONFIG_HOME="$T/xdg-config"; mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME"
printf 'pw' | gnome-keyring-daemon --unlock --components=secrets > "$T/keyring.env" 2>/dev/null
eval "$(sed 's/^/export /' "$T/keyring.env")"
"$OTP_DESKTOP_PYTHON" "$ROOT/backend/tests/fake_ka_platform.py" --port "$FAKE_PORT" --user olive --portal-session --auto-click --no-extensions > "$T/fake.log" 2>&1 &
sleep 2
export KENTUCKY_AI_URL="http://127.0.0.1:$FAKE_PORT" NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
LOG="$T/home/logs"
shot() { import -window root "$T/$1.png" 2>/dev/null || true; }
get() { curl -s -H "X-OTP-Local-Token: $TOKEN" "http://127.0.0.1:$PORT$1"; }
OTP_DESKTOP_START_PATH="/marketplace?intent=signin" "$BIN" > "$T/app.log" 2>&1 &
APP=$!
for i in $(seq 120); do grep -q "Application startup complete" "$LOG/backend.log" 2>/dev/null && break; sleep 1; done
sleep 4
PORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$LOG/backend.log" | tail -1 | cut -d= -f2)
TOKEN=$(secret-tool lookup service OpenTakeoff username OTP_LOCAL_TOKEN)
echo "before: $(get /api/account | python3 -c 'import sys,json;print(json.load(sys.stdin)["state"])')" > "$T/result"
sleep 3; shot 1-pane-signing-in
for i in $(seq 60); do
  S=$(get /api/account | python3 -c 'import sys,json;print(json.load(sys.stdin)["state"])'); [ "$S" = signed_in ] && break; sleep 1; done
echo "signed_in_after_s=$i state=$S" >> "$T/result"
for i in $(seq 60); do
  curl -s "http://127.0.0.1:$FAKE_PORT/__test/portal" | grep -q '"plan-indexer"' && break; sleep 1; done
curl -s "http://127.0.0.1:$FAKE_PORT/__test/portal" > "$T/portal.json"
shot 2-pane-signed-in
for i in $(seq 90); do
  ON=$(get /api/kentucky/extensions | python3 -c 'import sys,json;d=json.load(sys.stdin);print(bool((d.get("features") or {}).get("plan_indexer") or d.get("plan_indexer")))' 2>/dev/null)
  [ "$ON" = True ] && break; sleep 1; done
echo "plan_indexer_on=$ON after_s=$i" >> "$T/result"
get /api/kentucky/extensions | head -c 400 > "$T/ext.json"
shot 3-feature-unlocked
kill "$APP"; sleep 4; pkill -f otp_desktop_entry 2>/dev/null
# phase 2: the portal's Team page has a Google sign-in link: single sign-on refuses embedded browsers, so it leaves the app
OTP_DESKTOP_START_PATH="/marketplace?next=%2Fka%2Fteam%2F" "$BIN" > "$T/app2.log" 2>&1 &
APP=$!
for i in $(seq 120); do [ "$(grep -c 'Application startup complete' "$LOG/backend.log" 2>/dev/null || true)" -ge 1 ] && grep -q "stopped\|startup complete" "$LOG/backend.log" && break; sleep 1; done
for i in $(seq 40); do grep -q "opens in the system browser" "$T/home/logs/desktop.log" 2>/dev/null && break; sleep 1; done
sleep 3; shot 4-external-link-note
kill "$APP"; sleep 3; pkill -f otp_desktop_entry 2>/dev/null
# phase 2b: payments stay in the app: the billing page, with Stripe's 3-D Secure challenge in a frame of the page (a stand-in
# bank on another origin), renders and completes INSIDE the pane; nothing of it goes to the system browser
mv "$T/home/logs/desktop.log" "$T/home/logs/desktop.before-billing.log"
OTP_DESKTOP_START_PATH="/marketplace?next=%2Fka%2Fbilling%2F" "$BIN" > "$T/app2b.log" 2>&1 &
APP=$!
for i in $(seq 60); do curl -s "http://127.0.0.1:$FAKE_PORT/__test/portal" | grep -q '3ds_completed' && break; sleep 1; done
curl -s "http://127.0.0.1:$FAKE_PORT/__test/portal" > "$T/portal-billing.json"
sleep 2; shot 4b-billing-3ds-in-pane
cp "$T/home/logs/desktop.log" "$T/desktop-billing.log" 2>/dev/null || true
kill "$APP"; sleep 3; pkill -f otp_desktop_entry 2>/dev/null
# phase 3: dark (the portal gets ?theme=dark; the window follows the system theme)
GTK_THEME=Adwaita:dark OTP_DESKTOP_START_PATH="/marketplace" "$BIN" > "$T/app3.log" 2>&1 &
APP=$!
sleep 25; shot 5-dark
kill "$APP"; sleep 3; pkill -f otp_desktop_entry 2>/dev/null
# phase 4: the platform is gone (offline): a message and Retry, never a blank pane; the free app still answers
pkill -f "fake_ka_platform.py --port $FAKE_PORT" 2>/dev/null; sleep 1
OTP_DESKTOP_START_PATH="/marketplace" "$BIN" > "$T/app4.log" 2>&1 &
APP=$!
sleep 25
PORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$LOG/backend.log" | tail -1 | cut -d= -f2)
TOKEN=$(secret-tool lookup service OpenTakeoff username OTP_LOCAL_TOKEN)
curl -s -H "X-OTP-Local-Token: $TOKEN" "http://127.0.0.1:$PORT/api/portal/info?fresh=true" > "$T/offline-info.json"
curl -s -o /dev/null -w '%{http_code}' -H "X-OTP-Local-Token: $TOKEN" "http://127.0.0.1:$PORT/api/projects" > "$T/offline-projects"
shot 6-offline
kill "$APP"; sleep 3; pkill -f otp_desktop_entry 2>/dev/null
INNER
chmod +x "$T/session.sh"
timeout 600 dbus-run-session -- "$T/session.sh" "$T" "$BIN" "$ROOT" "$FAKE_PORT" >/dev/null 2>&1 || true

echo "-- result"; cat "$T/result" 2>/dev/null; echo "-- portal saw: $(cat "$T/portal.json" 2>/dev/null)"; echo "-- desktop.log"; cat "$T/home/logs/desktop.log" 2>/dev/null | tail -8
fail=0
check() { if eval "$1"; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }
check 'grep -q "state=signed_in" "$T/result"' "signing in inside the pane signed the app in (one login)"
check 'grep -q "portal_session" "$T/portal.json"' "the pane reopened signed in through a one-time portal login link"
check 'grep -q "plan-indexer" "$T/portal.json"' "the portal page added the extension"
check 'grep -q "plan_indexer_on=True" "$T/result"' "the app refreshed its stack: the feature unlocked without a restart"
check 'grep -q "portal: accounts.google.com opens in the system browser" "$T/home/logs/desktop.before-billing.log"' "a Google sign-in link opened in the system browser"
check 'grep -q "3ds_completed" "$T/portal-billing.json"' "the 3-D Secure challenge (a frame of the billing page, another origin) rendered and completed inside the pane"
check '! grep -q "opens in the system browser" "$T/desktop-billing.log"' "nothing on the billing page went to the system browser"
check 'grep -q "\"reachable\": *false\|\"reachable\":false" "$T/offline-info.json"' "offline: the app knows the portal is unreachable (the pane shows the message and Retry)"
check '[ "$(cat "$T/offline-projects")" = 200 ]' "offline: everything free still answers"
[ -n "${EVIDENCE_DIR:-}" ] && { mkdir -p "$EVIDENCE_DIR"; cp "$T"/*.png "$EVIDENCE_DIR/" 2>/dev/null || true; }
[ "$fail" = 0 ] && echo "portal pane test passed" || { echo "portal pane test FAILED"; tail -15 "$T/app.log"; exit 1; }
