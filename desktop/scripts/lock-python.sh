#!/usr/bin/env bash
# Regenerate desktop/requirements.lock (universal, hashed) from the backend requirement files.
set -euo pipefail
cd "$(dirname "$0")/../.."
# Start from the current lock so uv keeps every existing pin it can (no drive-by upgrades); delete the lock file
# first to re-resolve everything at the newest versions.
work="$(mktemp)"; trap 'rm -f "$work"' EXIT
if [ -f desktop/requirements.lock ]; then grep -v '^#' desktop/requirements.lock > "$work" || true; fi
# The backend files open with a guard that stops a plain `pip install` on Python 3.13+ (a file:// URL that never exists,
# marked python_version >= "3.13"). The bundle is CPython 3.12, but a universal resolve still visits that branch: leave
# the guard line out of the copies uv reads.
inputs="$(mktemp -d)"; trap 'rm -f "$work"; rm -rf "$inputs"' EXIT
for f in requirements.txt requirements-reading.txt; do
  grep -v '^opentakeoff-backend-needs-python-3-12 @' "backend/$f" > "$inputs/$f"
done
uv pip compile "$inputs/requirements.txt" "$inputs/requirements-reading.txt" \
  desktop/requirements-desktop.in \
  --universal --python-version 3.12 --generate-hashes --no-header --annotation-style line \
  --no-emit-package stripe --no-emit-package psycopg --no-emit-package psycopg-binary --no-emit-package psycopg-pool \
  -o "$work" >/dev/null
body="$(sed "s|$inputs/|backend/|g" "$work")"
{
  echo "# Desktop app Python lock (universal: Windows, macOS, Linux; CPython 3.12), with hashes."
  echo "# Inputs: backend/requirements.txt + requirements-reading.txt + desktop/requirements-desktop.in."
  echo "# Hosted-only packages are left out (stripe, psycopg*); local mode never imports them."
  echo "# Regenerate after changing any input:  desktop/scripts/lock-python.sh (keeps existing pins where it can)"
  echo
  echo "$body"
} > desktop/requirements.lock
echo "wrote desktop/requirements.lock"
echo "== checking that every bundle target installs from wheels"
python3 desktop/scripts/check_lock_wheels.py
