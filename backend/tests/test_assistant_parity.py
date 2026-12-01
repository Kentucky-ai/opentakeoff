"""MCP parity: the in-app Assistant and a person's own agent over MCP have the same tools.

Since opentakeoff-mcp 0.10 the MCP server (``mcp/app``) lists the app's own registry (``GET /api/mcp/tools``, and
``mcp/app/catalog.snapshot.json`` while the app is closed), so the two surfaces cannot drift apart by construction;
the legacy direct-REST ``mcp/server.js`` that this file used to diff against is gone. What remains pinned: the
snapshot holds every chat tool, the MCP's own tools are only the local ones (files on the caller's disk, the
Kentucky AI sign-in, stages), and the ported tools keep the argument names the old server used.
"""
import re
import json
from pathlib import Path

import pytest

import agent_tools

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "mcp" / "app" / "catalog.snapshot.json"
APP_SERVER = ROOT / "mcp" / "app" / "server.js"

# the MCP server's own tools (mcp/app/server.js): they act on the caller's computer or the MCP session, not the app
MCP_LOCAL = {"connection_status", "upload_documents", "open_tool_stage", "kentucky_status", "kentucky_sign_in",
             "kentucky_sign_out", "list_kentucky_tools"}


def _snapshot_names() -> set[str]:
    if not SNAPSHOT.exists():   # backend deployed without the mcp package
        pytest.skip("mcp/app/catalog.snapshot.json not present")
    return {t["name"] for t in json.loads(SNAPSHOT.read_text())["tools"]}


def test_every_chat_tool_is_in_the_mcp():
    ours = {t["name"] for t in agent_tools.TOOLS} - set(agent_tools.GATED_TOOLS)   # One-Click's flood is off the agent surface
    missing = ours - _snapshot_names()
    assert not missing, f"chat tool(s) the MCP does not list: {sorted(missing)} — run mcp/scripts/catalog_snapshot.py"


def test_the_mcp_adds_only_its_local_tools():
    if not APP_SERVER.exists():
        pytest.skip("mcp/app not present")
    local = set(re.findall(r'name: "([a-z_]+)"', APP_SERVER.read_text())) & (MCP_LOCAL | {t["name"] for t in agent_tools.TOOLS})
    assert MCP_LOCAL <= local, f"MCP local tools missing from mcp/app/server.js: {sorted(MCP_LOCAL - local)}"
    assert not (MCP_LOCAL & {t["name"] for t in agent_tools.TOOLS}), "an MCP local tool shadows an app tool"


def test_gap_closing_tools_use_the_mcp_names_and_shapes():
    """The six ported tools keep the MCP argument names (a client prompt written for one
    surface reads the same on the other)."""
    by = agent_tools.BY_NAME
    for name in ("list_projects", "create_project", "start_parse", "parse_status", "symbol_sweep",
                 "propose_symbol_count", "get_wall_model"):
        assert name in by, name
    for arg in ("name", "gc", "market", "bid_due_date", "address", "architect", "building_owner", "plan_date",
                "gc_attn", "gc_address", "gc_email", "gc_phone", "allow_duplicate"):
        assert arg in by["create_project"]["input_schema"]["properties"], arg
    for arg in ("sheet_id", "seed", "scope", "sheet_ids", "max_sheets", "rotations", "mirror", "tol_px"):
        assert arg in by["symbol_sweep"]["input_schema"]["properties"], arg
    for arg in ("condition_id", "include_seed", "accept_withheld", "label"):
        assert arg in by["propose_symbol_count"]["input_schema"]["properties"], arg
    assert by["get_wall_model"]["input_schema"]["properties"].keys() == {"sheet"}
    assert "enable_parser" in by["start_parse"]["input_schema"]["properties"]


def test_every_chat_tool_has_a_plain_words_step_label():
    """The panel shows each tool as a sentence ("Reading the plans"), never its function name.
    A tool without a label in frontend/src/lib/assistantTurns.js falls back to its name with the
    underscores removed — fine for a stopgap, wrong for a first-time user."""
    src = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "assistantTurns.js")
    if not src.exists():
        pytest.skip("frontend not present")
    body = src.read_text().split("export const STEP = {", 1)[1].split("};", 1)[0]
    labelled = set(re.findall(r"^\s*([a-z_]+):", body, re.M))
    missing = {t["name"] for t in agent_tools.TOOLS} - labelled
    assert not missing, f"no plain-words step label for: {sorted(missing)}"


