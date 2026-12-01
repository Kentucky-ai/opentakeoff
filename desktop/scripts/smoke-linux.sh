#!/usr/bin/env bash
# End-to-end smoke for the desktop shell's backend launcher, headless (no window, no keychain):
#
#  1. build otp-launcher (the shell's launch/stop code without Tauri);
#  2. otp-launcher --smoke: start the real backend (OTP_LOCAL=1, --port 0), read the port, wait for /api/health,
#     check /api/me with and without the local token, the session redirect, the Host guard and the workspace lock,
#     stop it, and verify that no process of its tree survived;
#  2b. the same smoke over the stop-file channel (Windows' graceful stop, which holds no pipe);
#  3. crash case: start otp-launcher, kill -9 it, and check the server notices (stdin closes) and exits by itself
#     within 10 s, so no orphan keeps the port or the workspace.
#
# Usage: desktop/scripts/smoke-linux.sh [--resources desktop/build/resources]
# The Python comes from OTP_DESKTOP_PYTHON, an active venv, backend/.venv, or the bundled resources.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT/desktop/src-tauri"
cargo build --quiet --no-default-features --bin otp-launcher
BIN="$ROOT/desktop/src-tauri/target/debug/otp-launcher"
HOME_DIR="$(mktemp -d)"
trap 'rm -rf "$HOME_DIR"' EXIT

echo "== 1. smoke (start, health, me, stop, no orphans)"
"$BIN" --smoke --ephemeral-secrets --home "$HOME_DIR/a" "$@"

echo "== 1b. the stop-file channel (what Windows uses: no stdin pipe at all), same checks"
OTP_DESKTOP_STOP_CHANNEL=file "$BIN" --smoke --ephemeral-secrets --home "$HOME_DIR/c" "$@"

echo "== 2. the shell crashes: the server must stop by itself"
fifo="$HOME_DIR/stdin"; mkfifo "$fifo"
sleep 600 > "$fifo" &
holder=$!
"$BIN" --ephemeral-secrets --home "$HOME_DIR/b" "$@" < "$fifo" > "$HOME_DIR/b.out" 2>&1 &
launcher=$!
for _ in $(seq 180); do grep -q "^server " "$HOME_DIR/b.out" 2>/dev/null && break; sleep 1; done
server=$(sed -n 's/^server .*(pid \([0-9]*\))$/\1/p' "$HOME_DIR/b.out")
[ -n "$server" ] || { cat "$HOME_DIR/b.out"; echo "FAIL server did not start"; exit 1; }
kill -9 "$launcher"; wait "$launcher" 2>/dev/null || true
kill "$holder" 2>/dev/null || true
for _ in $(seq 40); do kill -0 "$server" 2>/dev/null || break; sleep 0.25; done
if kill -0 "$server" 2>/dev/null; then echo "FAIL server $server survived the shell"; kill -9 "$server"; exit 1; fi
echo "ok   server $server exited after the shell was killed"
# (Its shutdown lines are not in the log: the killed launcher was the one copying the server's output there.)
echo "smoke-linux passed"
