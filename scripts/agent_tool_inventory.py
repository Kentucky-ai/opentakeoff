#!/usr/bin/env python3
"""Print the registered tool/effect inventory without touching project data."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import agent_tools  # noqa: E402


def inventory():
    return [{"name": t["name"], "method": t["method"], "path": t["path"],
             "suite": t.get("suite"), "project_scoped": t.get("scoped", True),
             **t["effects"]} for t in sorted(agent_tools.TOOLS, key=lambda t: t["name"])]


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2))
