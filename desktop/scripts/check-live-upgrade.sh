set -euo pipefail
[[ "$GITHUB_ACTIONS" == true ]]
if [ "$FROM54" = true ]; then
  old=1.0.54
  sha=686f01e448535a6ed335a149bf41f420883c8f4e0c446c1831b2e511b72f51a3
else
  old=1.0.53
  sha=364409114b373e0dc85ce5d857cbf047d9203b0d1e8cc179dff123f5f76c885f
fi
cd "$(mktemp -d)"
export DISPLAY=:97 XDG_DATA_HOME="$PWD/xdg-data" XDG_CONFIG_HOME="$PWD/xdg-config" OTP_DESKTOP_HOME="$PWD/home" OTP_REQUIRE_SIGN_IN=0 OTP_UPDATE_FIRST_CHECK_S=12 WEBKIT_DISABLE_COMPOSITING_MODE=1
mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME"
Xvfb :97 -screen 0 1600x1000x24 >/dev/null 2>&1 &
printf 'temporary' | gnome-keyring-daemon --unlock --components=secrets > keyring.env
eval "$(sed 's/^/export /' keyring.env)"
base=https://github.com/Kentucky-ai/opentakeoff/releases
curl -fsSL --retry 4 "$base/latest/download/latest.json" > manifest.json
new=$(jq -er '.version' manifest.json)
test "$new" != "$old"
echo "Checking $old to $new"
curl -fsSL --retry 4 "$base/download/v$old/OpenTakeoff_${old}_amd64.AppImage" -o installed.AppImage
echo "$sha  installed.AppImage" | sha256sum -c -
chmod +x installed.AppImage
LOG="$OTP_DESKTOP_HOME/logs/desktop.log"
BACK="$OTP_DESKTOP_HOME/logs/backend.log"
diagnose() {
  grep -Eh 'starting|download|updat|install|stopping|restart' "$LOG"* 2>/dev/null | cut -c1-160 | tail -15 || true
  grep -iE 'error|fuse|not found|failed to' app.log 2>/dev/null | cut -c1-155 | tail -6 || true
}
trap diagnose EXIT
wait_log() {
  for i in $(seq "$3"); do
    if grep -Fq "$2" "$1" 2>/dev/null; then return 0; fi
    sleep 1
  done
  echo "Timed out waiting for $2"
  exit 1
}
./installed.AppImage >app.log 2>&1 &
wait_log "$LOG" "OpenTakeoff $old starting" 45
wait_log "$BACK" 'Application startup complete' 90
port() { grep -o 'OTP_LOCAL_PORT=[0-9]*' "$BACK" | tail -1 | cut -d= -f2; }
token="$(secret-tool lookup service OpenTakeoff username OTP_LOCAL_TOKEN)"
test -n "$token"
api() { curl -fsS -H "X-OTP-Local-Token: $token" -H 'content-type: application/json' "http://127.0.0.1:$(port)/api/$1" "${@:2}"; }
api account/skip -X POST >/dev/null
project=$(api projects -X POST -d '{"name":"Fictional upgrade check"}' | jq -er '.id')
file="$OTP_DESKTOP_HOME/workspace/projects/$project/project.json"
before=$(sha256sum "$file")
wait_log "$LOG" "update $new downloaded and verified" 240
sleep 4
import -window root before.png
coords=$(/usr/bin/python3 - <<'PY'
from PIL import Image
im=Image.open("before.png").convert("RGB")
pts=[(x,y) for y in range(500,1000) for x in range(550,1600) if sum(abs(a-b) for a,b in zip(im.getpixel((x,y)),(98,212,220)))<12]
assert len(pts)>500,len(pts)
print(*(sorted(vals)[len(pts)//2] for vals in zip(*pts)))
PY
)
xdotool mousemove $coords click 1
wait_log "$LOG" "OpenTakeoff $new starting" 150
sleep 8
wait_log "$BACK" 'Application startup complete' 90
api health | jq -e '.components.workspace=="ok"' >/dev/null
api projects | jq -e --arg pid "$project" 'if type=="array" then . else .projects end | any(.id==$pid)' >/dev/null
test "$before" = "$(sha256sum "$file")"
grep -Fq 'server stopped (graceful)' "$BACK.1"
echo "PASS $old to $new. Verified signature, clicked Restart to update, verified graceful shutdown, restart, workspace health, project list and identical project file."
