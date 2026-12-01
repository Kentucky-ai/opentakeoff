#!/usr/bin/env bash
# Headless-browser collaboration checks against disposable local servers (CI job "e2e"; see e2e/README.md).
#   DATABASE_URL  disposable local Postgres (required)
#   PYTHON        interpreter with backend/requirements.txt installed (default: python)
#   OTP_CHROMIUM_PATH  system Chrome/Chromium for Playwright (default: first of google-chrome, chromium found)
# Live (Postgres) mode runs the seat matrix, the reopen check, the two-browser canvas check the presence check, the comment review round, the notification bell and the mention-email unsubscribe round; files mode runs
# the reopen check again, because opening a plan must not write in either mode.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DATABASE_URL:?set DATABASE_URL to a disposable local Postgres}"
PYTHON="${PYTHON:-python}"
if [ -z "${OTP_CHROMIUM_PATH:-}" ]; then
  OTP_CHROMIUM_PATH="$(command -v google-chrome || command -v chromium || command -v chromium-browser || true)"
fi
export OTP_CHROMIUM_PATH
[ -d backend/static ] || npm --prefix frontend run build
WORK="$(mktemp -d)"
PIDS=()
cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then for f in "$WORK"/*.log; do echo "--- tail $f"; tail -40 "$f"; done; fi
  for p in "${PIDS[@]:-}"; do [ -n "$p" ] && kill "$p" 2>/dev/null || true; done; rm -rf "$WORK"
  exit "$status"
}
trap cleanup EXIT

serve() { # serve <name> <port> <live|files>
  local name="$1" port="$2" mode="$3" tenant="$WORK/$1"
  "$PYTHON" e2e/bootstrap.py "$tenant" > /dev/null
  local env=(SPLINE_PRODUCT=opentakeoff SPLINE_WORKSPACE="$tenant/workspace" OTP_SECRET_KEY=ci-only OTP_TENANT_NAME="CI Tenant")
  # Live tenants send mention email to a loopback sink that e2e/mention-unsubscribe.mjs opens (never real mail);
  # with nothing listening other scripts' mentions just retry quietly.
  [ "$mode" = live ] && env+=(DATABASE_URL="$DATABASE_URL" OTP_COLLAB_STORE=postgres OTP_MENTION_EMAIL=1 OTP_SMTP_HOST=127.0.0.1
    OTP_SMTP_PORT="${E2E_SMTP_PORT:-2525}" OTP_SMTP_SECURITY=plain OTP_SMTP_FROM=alerts@example.invalid OTP_PUBLIC_URL="http://127.0.0.1:$port")
  env "${env[@]}" "$PYTHON" -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port "$port" > "$WORK/$name.log" 2>&1 &
  PIDS+=("$!")
  for _ in $(seq 1 60); do curl -fsS "http://127.0.0.1:$port/api/health" > /dev/null 2>&1 && return 0; sleep 1; done
  echo "server $name did not come up"; tail -30 "$WORK/$name.log"; exit 1
}
run() { # run <name> <port> <script>; scripts that seed through the backend modules need the server's store settings too
  local store=(OTP_COLLAB_STORE=files); [ "$1" = live ] && store=(OTP_COLLAB_STORE=postgres)
  env "${store[@]}" OTP_E2E_URL="http://127.0.0.1:$2" OTP_E2E_SEATS_FILE="$WORK/$1/seats.json" OTP_E2E_PDF="$WORK/$1/A101.pdf" OTP_E2E_PYTHON="$PYTHON" SPLINE_PRODUCT=opentakeoff SPLINE_WORKSPACE="$WORK/$1/workspace" node "e2e/$3.mjs"
}

# Live (Team) mode needs the Team server code, which only Kentucky AI's build carries; the open-source build checks files mode.
if [ -d backend/collab/team ]; then   # public-build: optional
  serve live "${E2E_LIVE_PORT:-8003}" live
  for s in canvas-seats canvas-reopen canvas-live presence comments notifications mention-unsubscribe history session-record estimate-proposals action-locks; do echo "=== live: $s"; run live "${E2E_LIVE_PORT:-8003}" "$s"; done
else
  echo "=== live: skipped (no Team server code in this build)"
fi
serve files "${E2E_FILES_PORT:-8004}" files
echo "=== files: canvas-reopen"; run files "${E2E_FILES_PORT:-8004}" canvas-reopen
echo "=== files: index-progress"; run files "${E2E_FILES_PORT:-8004}" index-progress
echo "e2e: all green"
