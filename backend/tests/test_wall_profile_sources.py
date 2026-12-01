"""Wall-tile trim evidence (wall_profile_sources) — where the documents NAME a profile.

Pinned here:
- the parser's rows that name a profile family come back as mentions: finish-schedule rows keep
  their TAG (the scoping the wall model reads), spec lines their section/page, products their tag;
  rows that name nothing are left out, dismissed products are left out;
- a parsed mention inherits the box of the text-layer block on its file/page that says the same
  thing, and that block is then not listed twice; a block no parsed row accounts for stays;
- our own output documents (proposal / bid sheet) are never evidence;
- the endpoint answers for a canvas-only project (no model.json) and 404s an unknown one.
The text-layer scan itself is stubbed: these tests pin the joins, not PyMuPDF.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
import wall_profile_sources as W

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}

MODEL = {
    "finish_schedule": [
        {"id": "FS-1", "tag": "WT-03", "description": "Porcelain Tile", "product": "Linear", "size": "6x18",
         "remarks": "Stack bond, Schluter Jolly MBW Matte White 8mm A80MBW", "location": "Restrooms",
         "source_sheet": "GN-2.0", "source_page": 3, "source_file": "plans.pdf (p1-14)"},
        {"id": "FS-2", "tag": "CPT-1", "description": "Carpet tile", "remarks": "Ashlar"},
    ],
    "spec_lines": [
        {"id": "SL-1", "section": "A-1.0 Plan Note #24", "source_path": "plans.pdf", "page": 9,
         "text": "Provide clear anodized aluminum edge trim (Schluter 'Jolly') for full height of wall @ external corners."},
        {"id": "SL-2", "section": "09 30 13", "text": "Grout joints 1/8 in."},
    ],
    "products": [
        {"id": "PR-1", "finish_tag": "TR-1", "name": "Schluter RENO-U brushed brass", "manufacturer": "SCHLUTER"},
        {"id": "PR-2", "name": "Schluter Jolly", "dismissed": True},
    ],
}

TEXT = [
    {"id": "txt:plans.pdf#3:4", "source": "text", "file": "plans.pdf", "page": 3, "sheet_id": "plans.pdf#3",
     "text": "WT-03 PORCELAIN TILE USE W/ GROUT G-05 ALUMINUM PROFILE: SCHLUTER, JOLLY, MBW MATTE WHITE 8 mm A80MBW",
     "row_text": "WT-03 | PORCELAIN TILE", "bbox_norm": [0.1, 0.2, 0.3, 0.25], "highlights": [[0.2, 0.21, 0.24, 0.22]], "ref": "plans.pdf p3"},
    {"id": "txt:plans.pdf#9:1", "source": "text", "file": "plans.pdf", "page": 9, "sheet_id": "plans.pdf#9",
     "text": "24. PROVIDE CLEAR ANODIZED ALUM EDGE TRIM (SCHLUTER \"JOLLY\") FOR FULL HEIGHT OF WALL @ EXTERNAL",
     "row_text": "", "bbox_norm": [0.5, 0.5, 0.9, 0.55], "highlights": [], "ref": "plans.pdf p9"},
    {"id": "txt:plans.pdf#4:2", "source": "text", "file": "plans.pdf", "page": 4, "sheet_id": "plans.pdf#4",
     "text": "ALL TRANSITIONS BETWEEN PORCELAIN WALL TILE AND PAINT SHALL BE MADE WITH A BULLNOSE TRIM ELEMENT",
     "row_text": "", "bbox_norm": [0.1, 0.1, 0.4, 0.12], "highlights": [], "ref": "plans.pdf p4"},
]


def test_parsed_mentions_keep_tags_and_refs():
    ms = W.parsed_mentions(MODEL)
    by = {m["id"]: m for m in ms}
    assert set(by) == {"fs:FS-1", "sl:SL-1", "pr:PR-1"}          # carpet row, grout line, dismissed product out
    assert by["fs:FS-1"]["tag"] == "WT-03" and by["fs:FS-1"]["file"] == "plans.pdf" and by["fs:FS-1"]["page"] == 3
    assert by["sl:SL-1"]["ref"] == "A-1.0 Plan Note #24 p9"
    assert by["pr:PR-1"]["tag"] == "TR-1"


def test_gather_boxes_parsed_rows_and_keeps_orphan_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "scan_sources", lambda _d: [dict(t) for t in TEXT])
    out = W.gather(tmp_path, MODEL)
    by = {m["id"]: m for m in out["mentions"]}
    assert by["fs:FS-1"]["bbox_norm"] == [0.1, 0.2, 0.3, 0.25] and by["fs:FS-1"]["sheet_id"] == "plans.pdf#3"
    assert by["sl:SL-1"]["sheet_id"] == "plans.pdf#9"
    # the two matched blocks are not listed again; the bullnose note (no parsed row) stays
    assert "txt:plans.pdf#3:4" not in by and "txt:plans.pdf#9:1" not in by
    assert "txt:plans.pdf#4:2" in by
    assert out["counts"] == {"parsed": 3, "text": 3, "text_unmatched": 1}
    assert "price" not in json.dumps(out).lower()


def test_own_documents_are_never_evidence(tmp_path, monkeypatch):
    for name in ("Job Bid Proposal.pdf", "Job Bid Sheet.pdf", "plans.pdf"):
        (tmp_path / name).write_bytes(b"%PDF-1.4\n")   # never opened: the stub below records names
    seen = []
    monkeypatch.setattr(W, "_scan_file", lambda path, _m: seen.append(path.rsplit("/", 1)[-1]) or tuple())
    W.scan_sources(tmp_path)
    assert seen == ["plans.pdf"]


def test_sheet_key_is_bare_on_page_one():
    assert W.sheet_key("a.pdf", 1, 5) == "a.pdf" and W.sheet_key("a.pdf", 3, 5) == "a.pdf#3"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Dog Wash"}))
    return TestClient(main.app), tmp_path


def test_endpoint_canvas_only_project_and_404(ws, monkeypatch):
    client, root = ws
    r = client.get("/api/projects/p1/canvas/wall-profile-sources", headers=HDR)
    assert r.status_code == 200 and r.json()["mentions"] == []
    (root / "p1" / "model.json").write_text(json.dumps(MODEL))
    monkeypatch.setattr(W, "scan_sources", lambda _d: [])
    r = client.get("/api/projects/p1/canvas/wall-profile-sources", headers=HDR)
    assert {m["id"] for m in r.json()["mentions"]} == {"fs:FS-1", "sl:SL-1", "pr:PR-1"}
    assert client.get("/api/projects/nope/canvas/wall-profile-sources", headers=HDR).status_code == 404
