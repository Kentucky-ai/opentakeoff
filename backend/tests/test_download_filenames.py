"""Download names: any project name a person types must produce a valid header, not a 500 (sweep-10)."""
import json
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

import main
import pricing  # noqa: F401
import store
from display_format import content_disposition
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel

NAMES = ["東京クリニック 材料 ✓", 'Smith "Bldg" A\\B/C', "Ünï Café", "x" * 400, "‮ evil\r\nSet-Cookie: a=b"]


@pytest.mark.parametrize("name", NAMES)
def test_header_is_latin1_single_line_and_round_trips(name):
    h = content_disposition(name + ".csv")
    h.encode("latin-1")
    assert "\r" not in h and "\n" not in h
    ascii_part = h.split('filename="')[1].split('"')[0]
    assert ascii_part and ascii_part.isascii() and "/" not in ascii_part and "\\" not in ascii_part
    assert unquote(h.split("filename*=UTF-8''")[1]).startswith(" ".join(name.split()).split("\r")[0][:5])


def test_blank_ascii_fallback_is_not_just_punctuation():
    assert 'filename="download.pdf"' in content_disposition("東京.pdf")
    assert 'filename="INTERNAL DRAFT - Proposal.pdf"' in content_disposition("INTERNAL DRAFT - 東京 Proposal.pdf")
    assert content_disposition("a.pdf", inline=True).startswith("inline;")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": NAMES[0], "status": "in_review"}))
    pipeline.save_model("p1", WorksheetModel(
        project_id="p1", scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=10))],
        estimate_lines=[EstimateLine(id="m", item="Tile", role="finish", scope_item_ref="s", finish_tag="X", unit="sf", qty=10)],
        finish_price_overrides={"tile": 2}))
    return TestClient(main.app)


@pytest.mark.parametrize("path", ["/exports/takeoff.csv", "/exports/takeoff.xlsx", "/exports/takeoff.json", "/exports/rooms.csv",
                                  "/exports/bid-summary?format=html", "/exports/accounting", "/bidsheet", "/proposal?format=html&draft=1"])
def test_every_download_survives_a_cjk_project_name(client, path):
    r = client.get("/api/projects/p1" + path)
    assert r.status_code == 200, r.text
    header = r.headers["content-disposition"]
    header.encode("latin-1")
    # a name carrying the project's text travels percent-encoded; a fixed ASCII name (rooms, accounting) stays plain
    assert "filename*=utf-8''" in header.lower() or 'filename="' in header
