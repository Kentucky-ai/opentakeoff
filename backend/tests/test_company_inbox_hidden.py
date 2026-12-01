"""Owner decision: the company inbox (a forwarding address for the workspace) is hidden. Nothing a person, the assistant or
an MCP client can read offers it: no address, no feature, no "forward it to your inbox" hint."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import kentucky_ai
import main
import store

ROOT = Path(__file__).resolve().parents[2]
PHRASE = re.compile(r"company[_-]inbox|inbox address|inbox@|forward[^.\n]{0,40}to your inbox|forwarding address", re.I)


def _files(*patterns):
    for pattern in patterns:
        yield from (p for p in ROOT.glob(pattern) if "node_modules" not in p.parts)


def test_no_screen_help_text_or_legal_text_offers_a_company_inbox():
    hits = []
    for path in _files("frontend/src/**/*.js", "frontend/src/**/*.jsx", "backend/legal/*.md"):
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if PHRASE.search(line):
                hits.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:120]}")
    assert hits == []


def test_the_assistant_and_mcp_tool_descriptions_do_not_mention_it():
    import agent_tools
    texts = [f"{t.get('name')}: {t.get('description')}" for t in agent_tools.TOOLS]
    snapshot = json.loads((ROOT / "mcp" / "app" / "catalog.snapshot.json").read_text(encoding="utf-8"))
    texts += [json.dumps(snapshot)]
    assert [t[:100] for t in texts if PHRASE.search(t)] == []


def test_there_is_no_company_inbox_feature_or_address(tmp_path, monkeypatch):
    assert "company_inbox" not in kentucky_ai.FEATURES
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    client = TestClient(main.app)
    listing = client.get("/api/inbox").json()
    assert "address" not in listing and set(listing) == {"messages", "unread", "total"}
    assert "company_inbox" not in json.dumps(client.get("/api/ka/account").json())
