#!/usr/bin/env bash
# The bundled opentakeoff-mcp server, offline: run the MCP client smoke with the bundle's own Node inside a network
# namespace that has no network at all (Linux; needs unshare -rn). Usage: smoke-mcp-bundle.sh [resources dir]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RES="${1:-$ROOT/desktop/build/resources}"
NODE="$RES/node/bin/node"
[ -x "$NODE" ] || { echo "no bundled node at $NODE (run assemble-resources.sh)"; exit 2; }
echo "== network interfaces inside the sandbox: $(unshare -rn sh -c "ls /sys/class/net | tr \"\\n\" \" \"")"
unshare -rn sh -c "! getent hosts registry.npmjs.org >/dev/null 2>&1" && echo "== registry.npmjs.org unreachable inside the sandbox (offline)"
unshare -rn env -i PATH=/usr/bin:/bin "$NODE" "$ROOT/desktop/scripts/smoke-mcp-bundle.mjs" "$RES"
