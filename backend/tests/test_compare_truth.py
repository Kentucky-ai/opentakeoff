"""Agent truth parity, part 1 (revisions plan 0.14; audit B16, B63, B64): what compare_sheets tells an agent.

- the agent's compare_sheets view keeps every region's text changes (a dimension 20'-0" → 26'-0"), both sides' sheet
  numbers and the lineage warnings, and passes any other region field through (a later compare adds hints / words);
- a pair given backwards, or two different sheets, comes back with a warning (and a note the overlay shows);
- a PUT of the annotations with a sheets[] entry that has no sheet_id answers 422, never 500.
"""
import json

import agent_tools
import compare_pairs
import store
from test_free_addenda import BID, ADD, _link, _pair, _record, signed_out  # noqa: F401  (fixtures)
from test_slip_sheet import ws  # noqa: F401  (fixture)


def _cmp(c, base, incoming):
    r = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": base, "incoming": incoming})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_right_way_round_has_no_warning_and_names_both_sheets(ws, signed_out, monkeypatch):
    c, tmp = ws
    _pair(c, tmp)
    _record(c)
    _link(c, {"sheet_id": ADD, "revises": BID})
    out = _cmp(c, BID, ADD)
    assert out["warnings"] == []
    assert out["sheets"]["base"]["sheet_id"] == BID and out["sheets"]["incoming"]["sheet_id"] == ADD
    assert out["sheets"]["base"].get("superseded_by") == ADD and out["sheets"]["incoming"]["issue"] == "Addendum 1"


def test_a_reversed_pair_says_so_in_warnings_and_notes(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp)
    _record(c)
    _link(c, {"sheet_id": ADD, "revises": BID})
    out = _cmp(c, ADD, BID)
    assert [w["code"] for w in out["warnings"]] == ["reversed"]
    assert "Swap sheet_a and sheet_b" in out["warnings"][0]["message"]
    assert out["notes"][0] == out["warnings"][0]["message"]


def test_two_different_sheets_are_not_a_lineage_pair(monkeypatch):
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid, "addendum_records": []})
    import os_reading
    monkeypatch.setattr(os_reading, "use", lambda pid="": True)
    import sheet_identity
    monkeypatch.setattr(os_reading, "sheet_numbers", lambda pid: (_ for _ in ()).throw(AssertionError("the heavy read")))
    monkeypatch.setattr(sheet_identity, "numbers", lambda pid, rec=None, names=None, *, read=False:
                        {"bid.pdf#2": "A1.1", "bid.pdf#5": "E1.1", "add.pdf": "A1.1"} if read is False else 1 / 0)
    sheets, warn = compare_pairs.describe("p1", "bid.pdf#2", "bid.pdf#5")
    assert sheets["base"]["sheet_no"] == "A1.1" and sheets["incoming"]["sheet_no"] == "E1.1"
    assert [w["code"] for w in warn] == ["not_lineage"] and "different sheets" in warn[0]["message"]
    _, warn = compare_pairs.describe("p1", "bid.pdf#2", "add.pdf")
    assert [w["code"] for w in warn] == ["unrecorded"]


def test_the_free_path_never_reads_numbers_through_the_plan_indexer(monkeypatch):
    import os_reading
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid})
    monkeypatch.setattr(os_reading, "use", lambda pid="": False)          # the Plan Indexer reads this project
    import sheet_identity
    monkeypatch.setattr(os_reading, "sheet_numbers", lambda pid: (_ for _ in ()).throw(AssertionError("not on a paid project")))
    monkeypatch.setattr(sheet_identity, "numbers", lambda *a, **k: (_ for _ in ()).throw(AssertionError("not on a paid project")))
    sheets, warn = compare_pairs.describe("p1", "a.pdf", "b.pdf")
    assert sheets["base"]["sheet_no"] is None and warn == []


REGION = {"id": "crg-1", "type": "modified", "bounds": [1, 2, 3, 4], "hull": [[1, 2], [3, 2], [3, 4]],
          "bounds_norm": [0.27, 0.27, 0.34, 0.36], "segment_count": 14, "shape_ids": ["r104"],
          "text_changes": [{"type": "modified", "before": "20'-0\"", "after": "26'-0\"", "bounds": [1, 2, 3, 4]},
                           {"type": "modified", "before": "BID SET", "after": "ADDENDUM NO. 1", "bounds": [5, 6, 7, 8]}],
          "hints": ["wall moved 6'-0\" east"], "words": {"dimension": "20'-0\" → 26'-0\""}}


def test_the_agent_view_keeps_text_changes_sheet_numbers_warnings_and_new_fields():
    data = {"base": "clinic_bid_set.pdf#3", "incoming": "addendum_01.pdf#2", "method": "vector", "regions": [REGION],
            "hits": [], "shapes_on_base": 0, "notes": ["1 text change"], "stats": {"text_changes": 2},
            "sheets": {"base": {"sheet_id": "clinic_bid_set.pdf#3", "sheet_no": "A2.1"},
                       "incoming": {"sheet_id": "addendum_01.pdf#2", "sheet_no": "A2.1", "issue": "Addendum 1"}},
            "warnings": [], "page_px": {"base": [5184, 3456]}, "segments": {"added": [1] * 100}, "future_field": {"x": 1}}
    out = agent_tools._view_sheet_compare(data, {})
    (r,) = out["regions"]
    assert [t["after"] for t in r["text_changes"]] == ["26'-0\"", "ADDENDUM NO. 1"]
    assert all("bounds" not in t for t in r["text_changes"]) and "hull" not in r and "bounds" not in r
    assert r["hints"] == ["wall moved 6'-0\" east"] and r["words"]["dimension"] == "20'-0\" → 26'-0\""
    assert out["sheets"]["incoming"]["sheet_no"] == "A2.1" and out["future_field"] == {"x": 1} and "segments" not in out
    assert out["summary"].startswith("A2.1 → A2.1: 1 changed region(s), 2 text change(s)")


def test_the_agent_summary_counts_schedule_row_changes():
    """H08 verify: a finish schedule's changes are read row by row (no plain text changes): the summary says so."""
    data = {"base": "b.pdf#4", "incoming": "r.pdf#5", "regions": [{**REGION, "text_changes": []}], "hits": [],
            "shapes_on_base": 0, "stats": {"schedule_changes": 2},
            "sheets": {"base": {"sheet_no": "A5.1"}, "incoming": {"sheet_no": "A5.1"}}, "warnings": []}
    out = agent_tools._view_sheet_compare(data, {})
    assert out["summary"].startswith("A5.1 → A5.1: 1 changed region(s), 0 text change(s), 2 schedule row change(s); ")


def test_the_agent_view_names_a_warning_in_its_summary_and_stays_in_budget():
    many = [{**REGION, "id": f"crg-{i}", "text_changes": REGION["text_changes"] * 10} for i in range(200)]
    data = {"base": "a.pdf", "incoming": "b.pdf", "regions": many, "hits": [], "shapes_on_base": 0,
            "warnings": [{"code": "reversed", "message": "the pair is reversed"}]}
    out = agent_tools._view_sheet_compare(data, {})
    assert "WARNING: the pair is reversed" in out["summary"]
    assert len(json.dumps(out)) <= 16000 and out["regions_omitted"] > 0
    assert out["regions"][0]["text_changes_omitted"] > 0


def test_a_sheet_without_its_sheet_id_is_422_not_500(ws):
    c, _ = ws
    ann = c.get("/api/projects/p1/canvas/annotations").json()
    r = c.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann.get("rev", 0), "sheets": [{"units_per_px": 0.05}]})
    assert r.status_code == 422 and "sheet_id" in r.json()["detail"]
    r = c.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann.get("rev", 0), "sheets": {"x": 1}})
    assert r.status_code == 422


def test_candidates_snapshot_skips_a_sheet_without_an_id():
    import pytest
    from fastapi import HTTPException
    from agent_runtime import candidates
    with pytest.raises(HTTPException) as e:
        candidates.snapshot("p1", "plan.pdf", {"sheets": [{"units_per_px": 1}]})
    assert e.value.status_code == 422


def test_describe_takes_numbers_read_once_for_the_request(monkeypatch):
    import sheet_identity
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid, "addendum_records": []})
    monkeypatch.setattr(sheet_identity, "numbers", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read per pair")))
    nums = {"bid.pdf#2": "A1.1", "bid.pdf#5": "E1.1"}
    sheets, warn = compare_pairs.describe("p1", "bid.pdf#2", "bid.pdf#5", nums)
    assert sheets["base"]["sheet_no"] == "A1.1" and [w["code"] for w in warn] == ["not_lineage"]


def test_the_agent_view_keeps_a_large_ledger_and_its_words_inside_the_budget():
    region = lambda i: {**REGION, "id": f"crg-{i}", "summary": f"wall {i} moved " + "x" * 120}   # noqa: E731
    line = {"shape_id": "r1", "condition": "CPT-1", "unit": "SF", "before": 100, "after": 120, "delta": 20, "state": "refit"}
    data = {"base": "a.pdf", "incoming": "b.pdf", "method": "vector", "regions": [region(i) for i in range(80)], "hits": [],
            "ledger": {"measured": True, "entries": [{"id": f"crg-{i}", "kind": "modified", "summary": "y" * 200,
                                                      "text_changes": [{"before": "z" * 80, "after": "w" * 80}] * 4,
                                                      "lines": [line] * 20} for i in range(60)]}}
    out = agent_tools._view_sheet_compare(data, {})
    assert len(json.dumps(out, default=str)) <= agent_tools._COMPARE_BUDGET + 1000
    assert out["ledger"]["entries"] and out["ledger"]["entries_omitted"] > 0 and out["changes_in_words"]


def test_a_project_with_no_live_sheet_numbers_reads_no_upload(monkeypatch):
    import sheet_identity
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid, "source_files": [{"name": "set.pdf"}]})
    monkeypatch.setattr(sheet_identity, "live_numbers", lambda *a, **k: {})
    monkeypatch.setattr(sheet_identity, "file_pages", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read")))
    out = sheet_identity.revision_check("p1", ["set.pdf"])
    assert out["looks_like_revision"] is False and out["files"] == [] and out["no_live_numbers"] is True
