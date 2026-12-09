#!/usr/bin/env bash
# Start OpenTakeoff in local mode for one git ref, in its own worktree, workspace and port, so `main` and a PR branch
# can run side by side and be driven by the same Playwright script.
#
#   start_app.sh <ref> <port> [evidence-dir]
#
#   ref           a branch, tag or commit (main, origin/main, HEAD, a PR's head SHA). "." runs the current checkout as is.
#   port          the port to serve on (8765 for main and 8766 for the branch is a good habit).
#   evidence-dir  the evidence folder (default: $TMPDIR/pr-evidence). Worktrees, workspaces, logs and the token file go
#                 in <evidence-dir>/.run/, which publish_evidence.sh never publishes.
#
# Writes <evidence-dir>/.run/app-<port>.env with OTP_E2E_URL, OTP_LOCAL_TOKEN, the commit and the server's PID, for the
# capture script to read. Stop the server with:  kill "$(. <evidence-dir>/.run/app-<port>.env; echo $APP_PID)"
#
# Reuses the main checkout's backend/.venv (Python packages rarely differ between a PR and main; if the PR changes
# backend/requirements*.txt, install them into a venv for the worktree instead). Each worktree gets its own
# `npm ci` and frontend build, because the build is what the reviewer sees.
set -euo pipefail

ref="${1:?usage: start_app.sh <ref> <port> [evidence-dir]}"
port="${2:?usage: start_app.sh <ref> <port> [evidence-dir]}"
out="${3:-${TMPDIR:-/tmp}/pr-evidence}/.run"
repo="$(git rev-parse --show-toplevel)"
mkdir -p "$out"

if [[ "$ref" == "." ]]; then
  tree="$repo"
  sha="$(git -C "$repo" rev-parse --short HEAD)$(git -C "$repo" diff --quiet HEAD || echo '+uncommitted')"
else
  sha="$(git -C "$repo" rev-parse --short "$ref^{commit}")"
  tree="$out/worktrees/$sha"
  if [[ ! -d "$tree" ]]; then
    git -C "$repo" worktree add --detach "$tree" "$sha" >/dev/null
  fi
fi

venv="$repo/backend/.venv"
[[ -x "$venv/bin/python" ]] || { echo "no $venv: create it first (CONTRIBUTING.md, 'Set up the app from source')" >&2; exit 1; }

if [[ ! -f "$tree/backend/static/index.html" || "$tree" != "$repo" && ! -d "$tree/frontend/node_modules" ]]; then
  echo "building the frontend at $sha (npm ci + build) ..." >&2
  (cd "$tree/frontend" && npm ci --silent && npm run build --silent) >"$out/build-$port.log" 2>&1 \
    || { echo "frontend build failed, see $out/build-$port.log" >&2; exit 1; }
fi
if [[ -d "$tree/mcp" && ! -d "$tree/mcp/node_modules" ]]; then
  (cd "$tree/mcp" && npm ci --silent) >>"$out/build-$port.log" 2>&1 || true   # the quantity ruler is Node; saves need it
fi

workspace="$(mktemp -d "$out/workspace-$port-XXXX")"
token="$("$venv/bin/python" -c 'import secrets;print(secrets.token_hex(16))')"
log="$out/server-$port.log"

(
  cd "$tree/backend"
  OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 OTP_LOCAL_TOKEN="$token" SPLINE_WORKSPACE="$workspace" \
  SPLINE_SESSION_SECRET="$("$venv/bin/python" -c 'import secrets;print(secrets.token_urlsafe(48))')" \
  OTP_SECRET_KEY="$("$venv/bin/python" -c 'import secrets;print(secrets.token_urlsafe(24))')" \
    exec "$venv/bin/python" local_server.py --port "$port"
) >"$log" 2>&1 &
pid=$!

for _ in $(seq 1 90); do
  if curl -fsS -o /dev/null -H "X-OTP-Local-Token: $token" "http://127.0.0.1:$port/api/health" 2>/dev/null \
     || curl -fsS -o /dev/null "http://127.0.0.1:$port/" 2>/dev/null; then
    break
  fi
  kill -0 "$pid" 2>/dev/null || { echo "server exited, see $log" >&2; tail -20 "$log" >&2; exit 1; }
  sleep 1
done

cat >"$out/app-$port.env" <<EOF
OTP_E2E_URL=http://127.0.0.1:$port
OTP_LOCAL_TOKEN=$token
APP_REF=$ref
APP_COMMIT=$sha
APP_TREE=$tree
APP_WORKSPACE=$workspace
APP_PID=$pid
EOF
echo "$ref ($sha) on http://127.0.0.1:$port  [pid $pid, env $out/app-$port.env, log $log]"
