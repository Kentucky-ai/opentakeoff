#!/usr/bin/env bash
# Sign every Mach-O file under desktop/build/resources with the Developer ID identity, hardened runtime and a secure
# timestamp, so Apple's notary service accepts the bundled runtimes (python-build-standalone, Node add-ons, ONNX
# Runtime, Tcl/Tk). `tauri build` signs only the app's own executable; without this step notarisation returns
# "Invalid" ("not signed with a valid Developer ID certificate" / "does not include a secure timestamp").
#
# Files already signed with a Developer ID certificate and a secure timestamp (the official Node.js binary) are left
# as they are, so they keep their own entitlements.
#
# Usage: desktop/scripts/macos-sign-resources.sh "<signing identity>" [resources dir]
#   Set KEYCHAIN to sign from a specific keychain (CI uses a temporary one).
set -euo pipefail

IDENTITY="${1:?usage: macos-sign-resources.sh \"Developer ID Application: ...\" [dir]}"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${2:-$HERE/../build/resources}"
ENT_PY="$HERE/../src-tauri/entitlements/python.plist"
KC=()
[ -n "${KEYCHAIN:-}" ] && KC=(--keychain "$KEYCHAIN")

signed=0 kept=0 exe=0
list="$(mktemp)"
trap 'rm -f "$list"' EXIT
# Mach-O = executables, dylibs, .so/.node bundles. `file` is slow on 1.7 GB, so test only regular files that are
# executable or have a native-library suffix.
find "$DIR" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' -o -name '*.node' \) -print0 |
  while IFS= read -r -d '' f; do
    case "$(file -b "$f")" in *Mach-O*) printf '%s\0' "$f" ;; esac
  done > "$list"

while IFS= read -r -d '' f; do
  info="$(codesign -dvv "$f" 2>&1 || true)"
  if grep -q '^Authority=Developer ID Application' <<<"$info" && grep -q '^Timestamp=' <<<"$info"; then
    kept=$((kept + 1)); continue
  fi
  args=(--force --options runtime --timestamp --sign "$IDENTITY" ${KC[@]+"${KC[@]}"})
  # Executables (the Python interpreters) get the entitlements CPython needs under the hardened runtime.
  if file -b "$f" | grep -q 'Mach-O.*executable'; then
    args+=(--entitlements "$ENT_PY"); exe=$((exe + 1))
  fi
  codesign "${args[@]}" "$f"
  signed=$((signed + 1))
done < "$list"

echo "macos-sign-resources: signed $signed (executables $exe), kept $kept already Developer ID signed"
