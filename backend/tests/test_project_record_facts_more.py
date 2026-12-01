"""More printed facts in the project record (backend/project_record/facts_readers.py): elevations and datums by kind,
every row of criteria / code / cover / column tables, referenced documents and consultants with author conflicts,
assembly materials compared between disciplines, general-information blocks, foundation design values, egress widths,
discipline-safe routing and honest not-found answers. Fictional fixtures only."""
import gzip
import json
import sys

import pytest

import store
from project_record import facts as F


def _page(lines, number="G-001"):
    """A plan_index page: `lines` are (text, box) or (text, box, below_index); every line is one item."""
    items, out = [], []
    for i, ln in enumerate(lines):
        text, box = ln[0], ln[1]
        below = ln[2] if len(ln) > 2 else -1
        items.append([text, *box])
        out.append([text, [[i, 0, len(text)]], below])
    return {"page": 1, "w": 1000, "h": 1000, "rotation": 0, "has_text": True, "sheet_no": number, "items": items,
            "lines": out, "spans": [[t, b[0], b[1], b[2] - b[0], b[3] - b[1], 0] for t, *b in items],
            "reading": {"engines": [{"engine": "visible", "mode": "on", "status": "read", "removed_items": 0}]}}


def _build(pages: dict, disciplines: dict, titles: dict | None = None):
    info = {"number": {k: p["sheet_no"] for k, p in pages.items()}, "discipline": disciplines,
            "titles": {k: [t] for k, t in (titles or {}).items()}}
    return F.build(pages, info)


def _facts(block, topic):
    return [f for f in block["facts"] if f["topic"] == topic]


F_ASSEMBLY = ("roof_deck", "wall_sheathing", "insulation", "vapor_retarder", "slab", "studs")


def test_routing_never_substitutes_another_discipline():
    fp = F.match_topics("what are the fire protection design criteria")
    assert fp[0] == "fire_protection_criteria" and not any(F.TOPICS[t][0] == "structural" for t in fp)
    assert "wind" not in F.match_topics("sprinkler design criteria")
    assert {"fire_protection_criteria", "criteria_table"} <= set(F.match_topics("what are the design criteria"))
    assert F.match_topics("what is the finished floor elevation") == ["elevation"]
    assert F.match_topics("what are the concrete cover requirements") == ["concrete_cover"]
    assert F.match_topics("who prepared the geotechnical report")[0] == "referenced_document"
    assert "foundation_design" in F.match_topics("what is the frost depth")
    assert {"allowable_height", "building_height"} <= set(F.match_topics("allowable building height vs actual"))
    from agent_v2 import record as R
    for q in ("What is the top of slab elevation?", "Who prepared the geotechnical report?", "What is the wall sheathing?",
              "What are the fire protection design criteria?", "Is this a child occupied facility?", "What is the frost depth?",
              "What are the concrete cover requirements?", "Who is the hazmat consultant?"):
        assert R._classify(q)["op"] == "project_facts", q


SHA = "c" * 64


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_RECORD_REFRESH", "sync")
    monkeypatch.setitem(sys.modules, "legend_index", None)
    rec = store.create_project("More facts fixture", "", "", "")
    pid = rec["id"]
    d = tmp_path / pid
    data = json.loads((d / "project.json").read_text())
    data["source_files"] = [{"name": "set.pdf", "sha256": SHA, "kind": "plan", "document_role": "drawing", "pages": 2}]
    (d / "project.json").write_text(json.dumps(data))
    arch = _page([("LAB LEVEL", [.80, .20, .84, .205]), ("4'-0\"", [.81, .207, .83, .212]),
                  ("LEVEL 1", [.80, .30, .83, .305]), ("0'-0\"", [.81, .307, .83, .312]),
                  ("845.20FF", [.40, .40, .43, .405])], number="A-301")
    struct = _page([("BASIC WIND SPEED: 115 MPH", [.10, .10, .30, .105])], number="S-001")
    arch["page"], struct["page"] = 1, 2
    graph = {"available": True, "sheets": [{"key": "set.pdf", "sheet_no": "A-301"}, {"key": "set.pdf#2", "sheet_no": "S-001"}],
             "tables": [], "tags": [], "rooms": [], "callouts": [], "revisions": [], "notes": []}
    (d / "index").mkdir(exist_ok=True)
    (d / "index" / "graph.v1.json.gz").write_bytes(gzip.compress(json.dumps({"version": 1, "graph": graph}).encode()))
    (d / "index" / "pages").mkdir()
    (d / "index" / "pages" / f"{SHA}.v1.json.gz").write_bytes(gzip.compress(json.dumps({"version": 1, "pages": [arch, struct]}).encode()))
    from project_record import storage
    storage.build(d)
    return pid, d


