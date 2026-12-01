#!/usr/bin/env bash
# The AppImage must export a proposal PDF on a machine that has none of WeasyPrint's native libraries (pango,
# harfbuzz, fontconfig, freetype, cairo, glib/gobject, ...). The check hides the system copies in a private mount
# namespace (an overlay of /usr/lib/<multiarch> without them), runs the AppImage there, and exports a proposal PDF.
#
#   desktop/scripts/test-appimage-pdf.sh [path/to/OpenTakeoff_x.y.z_amd64.AppImage]
#   (needs root or unshare -m, Xvfb, dbus-run-session, gnome-keyring, secret-tool, the backend venv; no FUSE needed)
# Exit 0 = a valid PDF came out of the AppImage with the system copies hidden.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
AI="${1:-$(ls "$ROOT"/desktop/src-tauri/target/release/bundle/appimage/*.AppImage | head -1)}"
[ -x "$AI" ] || { echo "no AppImage at $AI"; exit 2; }
if [ -d /usr/lib/OpenTakeoff ]; then echo "remove the installed OpenTakeoff package first"; exit 2; fi
MULTIARCH="$(dpkg-architecture -qDEB_HOST_MULTIARCH 2>/dev/null || echo x86_64-linux-gnu)"
T="$(mktemp -d)"
trap '[ "${KEEP:-0}" = 1 ] && echo "kept $T" || rm -rf "$T"; pkill -f "$T" 2>/dev/null || true' EXIT
export OTP_PY="${OTP_PY:-$ROOT/backend/.venv/bin/python}" ROOT

cat > "$T/hide.sh" <<'INNER'
#!/bin/bash
# hide.sh <multiarch> <command...>: in this (private) mount namespace the system copies of the libraries vanish
# (HIDE_ONLY=<regex> narrows the list, e.g. to show what a missing libharfbuzz-subset does)
set -e
LIBDIR=/usr/lib/$1
REAL=$(mktemp -d); NEW=$(mktemp -d)
mount --bind "$LIBDIR" "$REAL"
HIDE="${HIDE_ONLY:-}"
[ -n "$HIDE" ] || HIDE='libpango|libpangoft2|libpangocairo|libcairo|libgobject-2|libglib-2|libgio-2|libgmodule-2|libthai|libdatrie|libpixman|libgdk|libgtk|libwebkit|libjavascriptcore|libsoup|libharfbuzz|libfontconfig|libfreetype|libfribidi'
for f in "$REAL"/*; do
  b=$(basename "$f")
  if printf '%s' "$b" | grep -Eq "^($HIDE)"; then continue; fi
  ln -s "$f" "$NEW/$b"
done
mount --bind "$NEW" "$LIBDIR"
shift
exec "$@"
INNER
chmod +x "$T/hide.sh"

cat > "$T/session.sh" <<'INNER'
#!/bin/bash
set -u
T="$1"; AI="$2"; MULTIARCH="$3"
export HOME="$T/home" DISPLAY=:93 WEBKIT_DISABLE_COMPOSITING_MODE=1 APPIMAGE_EXTRACT_AND_RUN=1
mkdir -p "$HOME"
pgrep -f "Xvfb :93" >/dev/null || { Xvfb :93 -screen 0 1400x900x24 >/dev/null 2>&1 & sleep 1; }
eval "$(printf 'pw' | gnome-keyring-daemon --unlock --components=secrets 2>/dev/null | sed 's/^/export /')"
LOG="$HOME/.local/state/OpenTakeoff/logs"
unshare -m "$T/hide.sh" "$MULTIARCH" "$AI" > "$T/app.log" 2>&1 &
for i in $(seq 180); do grep -q "Application startup complete" "$LOG/backend.log" 2>/dev/null && break; sleep 1; done
sleep 4
PORT=$(grep -o 'OTP_LOCAL_PORT=[0-9]*' "$LOG/backend.log" | tail -1 | cut -d= -f2)
TOK=$(secret-tool lookup service OpenTakeoff username OTP_LOCAL_TOKEN)
H="X-OTP-Local-Token: $TOK"
PID=$(curl -s -XPOST -H "$H" -H 'content-type: application/json' -d '{"name":"Fictional proposal job"}' "localhost:$PORT/api/projects" | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
(cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" SPLINE_WORKSPACE="$HOME/.local/share/OpenTakeoff/workspace" "$OTP_PY" "$ROOT/desktop/scripts/seed_proposal_model.py" "$PID") > "$T/seed.log" 2>&1
curl -s -H "$H" -D "$T/pdf.headers" -o "$T/proposal.pdf" "localhost:$PORT/api/projects/$PID/proposal?format=pdf"
curl -s -H "$H" -o "$T/proposal.html" "localhost:$PORT/api/projects/$PID/proposal?format=html"
SRV=$(pgrep -f "otp_desktop_entry.py --port 0" | head -1)
# every pango/harfbuzz/fontconfig/freetype/cairo file the server process had mapped, to see where they came from
{ cat /proc/$SRV/maps; for c in /proc/$SRV/task/*/children; do for k in $(cat $c 2>/dev/null); do cat /proc/$k/maps 2>/dev/null; done; done; } | grep -oE '/[^ ]*lib(pango|pangoft2|harfbuzz|fontconfig|freetype|cairo|gobject)[^ ]*\.so[^ ]*' | sort -u > "$T/maps"
pkill -f "$T/hide.sh" 2>/dev/null; pkill -f otp_desktop_entry 2>/dev/null; sleep 2
INNER
chmod +x "$T/session.sh"
timeout 400 dbus-run-session -- "$T/session.sh" "$T" "$AI" "$MULTIARCH" >/dev/null 2>&1 || true

fail=0
check() { if eval "$1"; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }
echo "-- libraries the server had mapped:"; sed "s/^/   /" "$T/maps" 2>/dev/null
echo "-- response: $(head -1 "$T/pdf.headers" 2>/dev/null) $(grep -i '^content-type' "$T/pdf.headers" 2>/dev/null | tr -d '\r')"
check '[ "$(unshare -m "$T/hide.sh" "$MULTIARCH" sh -c "ls /usr/lib/$MULTIARCH | grep -c -E \"^lib(pango|cairo|gobject-2)\"" || true)" = 0 ]' "the system copies of pango, cairo and gobject are hidden in the test namespace"
check '[ -s "$T/maps" ] && ! grep -q "^/usr/lib\|^/lib" "$T/maps" || grep -vq "^/usr/lib/$MULTIARCH/lib\(pango\|cairo\|gobject\)" "$T/maps"' "the server loaded its pango/cairo/gobject from inside the AppImage"
check '[ -s "$T/proposal.pdf" ] && head -c 5 "$T/proposal.pdf" | grep -q "%PDF-"' "the AppImage exported a PDF with the system libraries hidden"
check 'grep -qi "fictional material\|Fictional proposal job" "$T/proposal.html"' "the proposal content is the model's (HTML)"
[ -n "${EVIDENCE_DIR:-}" ] && { mkdir -p "$EVIDENCE_DIR"; cp "$T/proposal.pdf" "$EVIDENCE_DIR/appimage-proposal.pdf" 2>/dev/null || true; }
if [ "$fail" != 0 ]; then
  echo "appimage pdf FAILED"; grep -iE "weasyprint|pango|cannot load|OSError|Traceback" "$T/home/.local/state/OpenTakeoff/logs/backend.log" 2>/dev/null | head -8; tail -5 "$T/proposal.pdf" 2>/dev/null | head -c 300; exit 1
fi
echo "appimage pdf passed"
