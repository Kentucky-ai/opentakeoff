#!/usr/bin/env bash
# Update CHANNELS and REFUSALS on Linux, without GitHub (companion to test-update-e2e.sh, which covers the apply
# + "projects survive" path). An "installed" 0.1.0 checks a local update server in five situations:
#
#   A  beta off     latest.json offers 0.1.1, beta.json offers 0.1.2-beta.1  -> 0.1.1 (Stable); beta.json never fetched
#   B  beta on      same manifests (desktop.json beta_updates:true)           -> 0.1.2-beta.1 (Beta), signature verified
#   C  bad key      0.1.1 signed by ANOTHER key                               -> refused, never "verified", app keeps 0.1.0
#   D  tampered     0.1.1 signed correctly, then one byte of the file changed -> refused, same
#   E  no beta.json beta on, beta.json is a 404                               -> stable still offered; the failure is logged
#
# And the anonymous install ID ("Help improve OpenTakeoff", on by default), with a stand-in for the Kentucky AI
# platform's update endpoint beside the GitHub stand-in; both log every request and its X-OT-Install header:
#
#   F  on, first launch   the ID is made at launch, the platform gets it (uuid4) with target/arch/version filled in
#   G  on, second launch  same home: the same ID is persisted, and the platform is not asked again the same day
#   H  platform down      the check falls back to GitHub, the update still arrives, GitHub never sees the ID
#   I  opted out          no ID on disk, no platform request, no header anywhere; updates still arrive
#   J  opt out after on   the ID that existed is deleted from the settings file
#
# Needs the same tools as test-update-e2e.sh (Xvfb, dbus-run-session, gnome-keyring, secret-tool, cargo tauri, the
# backend venv). Throwaway key pairs live in a temp folder and are deleted at the end; never commit test keys.
# Environment: OTP_DESKTOP_PYTHON, KEEP=1 keeps the temp folder.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TAURI_DIR="$ROOT/desktop/src-tauri"
if [ -d /usr/lib/OpenTakeoff ]; then echo "remove the installed OpenTakeoff package first (its resources would be used)"; exit 2; fi
T="$(mktemp -d)"
cleanup() {
  pkill -f "$T/install/opentakeoff" 2>/dev/null || true
  [ -n "${SERVER_PID:-}" ] && kill "$SERVER_PID" 2>/dev/null || true
  [ -n "${PLATFORM_PID:-}" ] && kill "$PLATFORM_PID" 2>/dev/null || true
  rm -rf "$T/keys"
  [ "${KEEP:-0}" = 1 ] && echo "kept $T" || rm -rf "$T"
}
trap cleanup EXIT
export OTP_DESKTOP_PYTHON="${OTP_DESKTOP_PYTHON:-$ROOT/backend/.venv/bin/python}"
PORT=8932
PPORT=8933   # the stand-in for the platform
DEADPORT=8934  # nothing listens here: a platform that is down
mkdir -p "$T/keys" "$T/install" "$T/serve"
(cd "$TAURI_DIR" && cargo tauri signer generate --ci -p "" -w "$T/keys/good.key" -f >/dev/null)
(cd "$TAURI_DIR" && cargo tauri signer generate --ci -p "" -w "$T/keys/other.key" -f >/dev/null)
PUB="$(cat "$T/keys/good.key.pub")"

build() {  # build <version>
  python3 - "$1" "$PUB" > "$T/overlay-$1.json" <<'PY'
import json, sys
print(json.dumps({"version": sys.argv[1],
                  "plugins": {"updater": {"pubkey": sys.argv[2], "dangerousInsecureTransportProtocol": True}}}))
PY
  (cd "$TAURI_DIR" && cargo tauri build --debug --no-bundle --features updater --config "$T/overlay-$1.json" >"$T/build-$1.log" 2>&1) \
    || { tail -30 "$T/build-$1.log"; exit 1; }
  cp "$TAURI_DIR/target/debug/opentakeoff" "$T/opentakeoff-$1"
}
echo "== build 0.1.0 (installed), 0.1.1 (stable) and 0.1.2-beta.1 (beta)"
build 0.1.0; build 0.1.1; build 0.1.2-beta.1
cp "$T/opentakeoff-0.1.0" "$T/install/opentakeoff"
chmod u+w "$T/install/opentakeoff"

sign() {  # sign <file> <key>
  (cd "$TAURI_DIR" && cargo tauri signer sign -f "$T/keys/$2.key" -p "" "$1" >/dev/null)
}
# stage <name>: a folder with one signed AppImage-named binary and its manifest, for the scenario's channel files
publish() {  # publish <channel-file> <version> <signing-key> [tamper]
  local dir="$T/serve/$2"; mkdir -p "$dir"
  cp "$T/opentakeoff-$2" "$dir/OpenTakeoff_$2_amd64.AppImage"
  sign "$dir/OpenTakeoff_$2_amd64.AppImage" "$3"
  [ "${4:-}" = tamper ] && printf 'x' >> "$dir/OpenTakeoff_$2_amd64.AppImage"
  python3 "$ROOT/desktop/scripts/make_update_manifest.py" --version "$2" --base-url "http://127.0.0.1:$PORT/$2" \
    --notes "channels e2e" --out "$T/serve/$1" "$dir" >/dev/null
}
reset_serve() { rm -rf "$T/serve"; mkdir -p "$T/serve"; : > "$T/serve.log"; }

if curl -s -o /dev/null "http://127.0.0.1:$PORT/"; then echo "port $PORT is already in use"; exit 1; fi
cat > "$T/session.sh" <<'EOF'
#!/bin/bash
# usage: session.sh <T> <run-name> <beta-on:0|1>; one throwaway home + keyring per run
set -u
T="$1"; RUN="$2"; BETA="$3"; PORT="$4"
export DISPLAY=:96
pgrep -f "Xvfb :96" >/dev/null || { Xvfb :96 -screen 0 1440x900x24 >/dev/null 2>&1 & sleep 1; }
export XDG_DATA_HOME="$T/xdg-data-$RUN" XDG_CONFIG_HOME="$T/xdg-config-$RUN"
mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME" "$T/home-$RUN"
printf 'pw' | gnome-keyring-daemon --unlock --components=secrets > "$T/keyring-$RUN.env" 2>/dev/null
eval "$(sed 's/^/export /' "$T/keyring-$RUN.env")"
[ "$BETA" = 1 ] && echo '{"beta_updates": true}' > "$T/home-$RUN/desktop.json"
[ -n "${SETTINGS_JSON:-}" ] && echo "$SETTINGS_JSON" > "$T/home-$RUN/desktop.json"
export OTP_DESKTOP_HOME="$T/home-$RUN" OTP_UPDATE_BASE_URL="http://127.0.0.1:$PORT" OTP_UPDATE_FIRST_CHECK_S=5 WEBKIT_DISABLE_COMPOSITING_MODE=1
[ -n "${PLATFORM_URL:-}" ] && export OTP_UPDATE_PLATFORM_URL="$PLATFORM_URL"
"$T/install/opentakeoff" > "$T/app-$RUN.log" 2>&1 &
LOG="$T/home-$RUN/logs/desktop.log"
for i in $(seq 90); do grep -qE "update (check|[0-9])|is up to date|could not be downloaded" "$LOG" 2>/dev/null && break; sleep 1; done
sleep 25   # a download, if one starts, finishes in this time
APIPORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$T/home-$RUN/logs/backend.log" | tail -1 | cut -d= -f2)
curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$APIPORT/api/health" > "$T/health-$RUN"
pkill -TERM -f "$T/install/opentakeoff"; sleep 3
pkill -f otp_desktop_entry 2>/dev/null
EOF
chmod +x "$T/session.sh"
run() {  # run <name> <beta 0|1>   (env: PLATFORM_URL, SETTINGS_JSON, KEEP_HOME=1 to run again in the same home)
  [ "${KEEP_HOME:-0}" = 1 ] || rm -rf "$T/home-$1"
  : > "$T/serve.log"; : > "$T/platform.log"
  timeout 200 dbus-run-session -- "$T/session.sh" "$T" "$1" "$2" "$PORT" >/dev/null 2>&1 || true
  echo "---- run $1 (desktop.log)"; cat "$T/home-$1/logs/desktop.log" || true
}
STUB="$ROOT/desktop/scripts/update_stub_server.py"
: > "$T/serve.log"; : > "$T/platform.log"
python3 "$STUB" --port "$PORT" --dir "$T/serve" --log "$T/serve.log" &
SERVER_PID=$!
python3 "$STUB" --port "$PPORT" --dir "$T/serve" --log "$T/platform.log" --alias stable.json=latest.json --alias beta.json=beta.json &
PLATFORM_PID=$!
sleep 1

fail=0
check() { if eval "$1"; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }
L() { echo "$T/home-$1/logs/desktop.log"; }

reset_serve; publish latest.json 0.1.1 good; publish beta.json 0.1.2-beta.1 good
run A 0
check 'grep -q "update 0.1.1 available (Stable)" "$(L A)"' "A beta off: the stable 0.1.1 is offered"
check 'grep -q "update 0.1.1 downloaded and verified" "$(L A)"' "A beta off: 0.1.1 downloaded and verified"
check '! grep -q "beta.json" "$T/serve.log"' "A beta off: beta.json is never requested"

: > "$T/serve.log"
run B 1
check 'grep -q "update 0.1.2-beta.1 available (Beta)" "$(L B)"' "B beta on: the newer beta is offered"
check 'grep -q "update 0.1.2-beta.1 downloaded and verified" "$(L B)"' "B beta on: the beta is downloaded and verified"

reset_serve; publish latest.json 0.1.1 other
run C 0
check 'grep -q "could not be downloaded" "$(L C)" || grep -qi "signature" "$(L C)"' "C wrong key: the update is refused (logged)"
check '! grep -q "downloaded and verified" "$(L C)"' "C wrong key: never reported as verified"
check '! grep -q "installing update" "$(L C)"' "C wrong key: nothing installed"
check 'cmp -s "$T/install/opentakeoff" "$T/opentakeoff-0.1.0"' "C wrong key: the installed binary is still 0.1.0"
check '[ "$(cat "$T/health-C")" = 200 ]' "C wrong key: the app kept running (server healthy)"

reset_serve; publish latest.json 0.1.1 good tamper
run D 0
check '! grep -q "downloaded and verified" "$(L D)"' "D tampered file: never reported as verified"
check 'grep -q "could not be downloaded" "$(L D)" || grep -qi "signature" "$(L D)"' "D tampered file: refused (logged)"
check 'cmp -s "$T/install/opentakeoff" "$T/opentakeoff-0.1.0"' "D tampered file: the installed binary is still 0.1.0"

reset_serve; publish latest.json 0.1.1 good   # no beta.json at all (404)
run E 1
check 'grep -q "update check (beta.json) failed" "$(L E)"' "E beta.json 404: the failure is logged, not hidden"
check 'grep -q "update 0.1.1 downloaded and verified" "$(L E)"' "E beta.json 404: the stable update still arrives"

# ---- the anonymous install ID -------------------------------------------------------------------------------
UUID4='[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'
idof() { sed -n 's/.*"install_id": *"\([^"]*\)".*/\1/p' "$T/home-$1/desktop.json" 2>/dev/null | head -1; }
header_ids() { python3 -c 'import json,sys;print(" ".join(sorted({json.loads(l)["install"] for l in open(sys.argv[1]) if l.strip() and json.loads(l)["install"]})))' "$1"; }
PLAT="http://127.0.0.1:$PPORT"

reset_serve; publish latest.json 0.1.1 good
PLATFORM_URL="$PLAT" run F 0
IDF="$(idof F)"
check '[[ "$IDF" =~ ^'"$UUID4"'$ ]]' "F first launch: a random uuid4 install ID was made and saved ($IDF)"
check '[ "$(header_ids "$T/platform.log")" = "$IDF" ]' "F the platform got that ID in X-OT-Install"
check 'grep -q "stable.json?target=linux&arch=x86_64&version=0.1.0" "$T/platform.log"' "F target, arch and version are filled in on the platform URL"
check '[ -z "$(header_ids "$T/serve.log")" ] && grep -q "OpenTakeoff_0.1.1_amd64.AppImage" "$T/serve.log"' "F the installer download (GitHub) happened, and never carried the ID"
check 'grep -q "update 0.1.1 downloaded and verified" "$(L F)"' "F the update came through the platform's manifest, verified"
check 'grep -q "\"last_platform_check\"" "$T/home-F/desktop.json"' "F the day's platform check is recorded"

# second launch in the same home as F (copied, so the run keeps the settings and F stays for inspection)
rm -rf "$T/home-G"; cp -r "$T/home-F" "$T/home-G"; rm -f "$T/home-G/logs/desktop.log" "$T/home-G/logs/backend.log"* 
KEEP_HOME=1 PLATFORM_URL="$PLAT" run G 0
check '[ "$(idof G)" = "$IDF" ]' "G second launch: the same ID is still there (persisted across launches)"
check '[ ! -s "$T/platform.log" ]' "G the platform is not asked again the same day"
check '[ -z "$(header_ids "$T/serve.log")" ]' "G and GitHub still never gets the ID"
check 'grep -q "update 0.1.1 downloaded and verified" "$(L G)"' "G updates still arrive (from GitHub)"

PLATFORM_URL="http://127.0.0.1:$DEADPORT" run H 0
check 'grep -q "via the platform failed" "$(L H)"' "H platform down: logged"
check 'grep -q "update 0.1.1 downloaded and verified" "$(L H)"' "H platform down: the update still arrives, from GitHub"
check '[ -z "$(header_ids "$T/serve.log")" ]' "H GitHub never gets the ID, even as the fallback"
check '! grep -q "last_platform_check" "$T/home-H/desktop.json"' "H a failed platform check is not recorded as done"

SETTINGS_JSON='{"send_install_id": false}' PLATFORM_URL="$PLAT" run I 0
check '! grep -q "\"install_id\"" "$T/home-I/desktop.json"' "I opted out: no install ID on disk"
check '[ ! -s "$T/platform.log" ]' "I opted out: the platform is never asked"
check '[ -z "$(header_ids "$T/serve.log")" ] && [ -z "$(header_ids "$T/platform.log")" ]' "I opted out: the header is sent nowhere"
check 'grep -q "update 0.1.1 downloaded and verified" "$(L I)"' "I opted out: updates still work"

SETTINGS_JSON='{"send_install_id": false, "install_id": "11111111-2222-4333-8444-555555555555"}' PLATFORM_URL="$PLAT" run J 0
check '! grep -q "11111111-2222" "$T/home-J/desktop.json"' "J opting out deletes an existing ID from the settings file"
check '[ ! -s "$T/platform.log" ]' "J and it is not sent"

[ "$fail" = 0 ] && echo "update channels passed" || { echo "update channels FAILED"; exit 1; }
