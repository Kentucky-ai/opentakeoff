"""The opentakeoff-mcp server lists mcp/app/catalog.snapshot.json when the app is closed: it must be the registry
exactly as GET /api/mcp/tools describes it. Regenerate with python mcp/scripts/catalog_snapshot.py."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_snapshot_is_current():
    r = subprocess.run([sys.executable, str(ROOT / "mcp/scripts/catalog_snapshot.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_snapshot_names_every_agent_tool():
    import agent_tools
    snap = json.loads((ROOT / "mcp/app/catalog.snapshot.json").read_text())
    assert sorted(t["name"] for t in snap["tools"]) == sorted(t["name"] for t in agent_tools.TOOLS if t["name"] not in agent_tools.GATED_TOOLS)
