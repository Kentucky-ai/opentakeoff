"""Regenerate mcp/app/catalog.snapshot.json from the backend's agent tool registry (backend/agent_tools.py TOOLS,
as GET /api/mcp/tools describes it). The MCP server lists these when the app is not running.

    python mcp/scripts/catalog_snapshot.py          # from the repository root (the backend's venv)
    python mcp/scripts/catalog_snapshot.py --check  # exit 1 when the snapshot is stale
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "mcp" / "app" / "catalog.snapshot.json"


def build() -> str:
    sys.path.insert(0, str(ROOT / "backend"))
    os.chdir(ROOT / "backend")
    import mcp_api
    tools = mcp_api.catalog(None)
    for t in tools:
        t["available"] = True      # a snapshot does not know this workspace's suites and services; a call says
    return json.dumps({"tools": tools, "total": len(tools)}, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    text = build()
    if "--check" in sys.argv:
        current = OUT.read_text() if OUT.exists() else ""
        if current != text:
            print("mcp/app/catalog.snapshot.json is stale: run python mcp/scripts/catalog_snapshot.py", file=sys.stderr)
            sys.exit(1)
        print("catalog snapshot current")
    else:
        OUT.write_text(text)
        print(f"wrote {OUT.relative_to(ROOT)} ({text.count(chr(10))} lines)")
