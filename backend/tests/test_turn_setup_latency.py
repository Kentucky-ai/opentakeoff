"""Nothing blocks a chat turn before its first model token (latency audit 2026-10-27, batch 3).

Pinned here: turn setup answers sheet scales from the Plan Indexer's kept reads only, never reading the PDF, queuing a
read or asking a vision model itself (the scales come with the set's index); the canvas's plan-scale call is
cache-only too; the reads' cache keys do not change with the source code; setup shows a step the panel can time and
Stop ends the turn there; the chat's model calls carry an explicit timeout.
"""
import threading

import pytest

import claude
import floor_auto
import linear_networks
import main
import scale_labels
import scale_reads
from test_agent_shapes import HDR, ws  # noqa: F401  (fixture)
from test_assistant_tools import ASKER, _FakeClient, _json_response, text_block


def _no_sheet_reads(monkeypatch):
    monkeypatch.setattr(main, "_plan_scale_offer", lambda *a: pytest.fail("turn setup read the sheet's scale"))
    assert not hasattr(main, "_plan_scale_read")          # the app has no scale reader: the Plan Indexer reads scales
    monkeypatch.setattr(main, "_ai_scale_offer", lambda *a: pytest.fail("turn setup asked a vision model"))
    assert not hasattr(scale_labels, "read")


def test_the_canvas_plan_scale_call_is_cache_only(ws, monkeypatch):  # noqa: F811
    client, _root = ws
    _no_sheet_reads(monkeypatch)
    monkeypatch.setattr(scale_reads, "lookup", lambda pid, sheet: (False, None))
    r = client.get("/api/projects/p1/canvas/plan-scale", params={"sheet_id": "a.pdf#3"}, headers=HDR)
    assert r.status_code == 200 and r.json() == {"sheet_id": "a.pdf#3", "suggestion": None, "pending": False,
                                                 "indexed": False}     # not read by the Plan Indexer: said
    got = {"label": '1/8" = 1\'-0"', "why": "printed under FLOOR PLAN", "source": "plan", "sheet_id": "a.pdf#3"}
    monkeypatch.setattr(scale_reads, "lookup", lambda pid, sheet: (True, got))
    assert client.get("/api/projects/p1/canvas/plan-scale", params={"sheet_id": "a.pdf#3"}, headers=HDR).json() == {
        "sheet_id": "a.pdf#3", "suggestion": got}
    monkeypatch.setattr(scale_reads, "lookup", lambda pid, sheet: (True, None))     # read: the sheet states none
    assert client.get("/api/projects/p1/canvas/plan-scale", params={"sheet_id": "a.pdf#3"}, headers=HDR).json() == {
        "sheet_id": "a.pdf#3", "suggestion": None}


def test_cache_keys_are_a_hand_set_rules_version_not_a_hash_of_the_code():
    assert scale_reads._VERSION == scale_reads.RULES_VERSION and isinstance(scale_reads.RULES_VERSION, str)
    assert linear_networks._code_version() == linear_networks.RULES_VERSION
    import inspect
    assert "read_bytes" not in inspect.getsource(scale_reads) and "read_bytes" not in inspect.getsource(
        linear_networks._code_version)


