"""Voided sheets (coordinator decision 2026-11-21): takeoff on a voided sheet stays on it, greyed, and is counted by NO
output. One rule (voided.py) feeds the estimate commit, so the bid sheet, the estimate and takeoff-data exports, the
condition report, the proposal and the bid summary follow it; the by-room export and the marked set apply it to the
annotations they read (the marked set prints the voided sheet under a VOID watermark and does not total it)."""
import io
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import config
import main
import store

W, H = 2592.0, 1728.0
UPP = 1 / 18
SHEET_A_SF = (360 / 9) * (300 / 9)       # 1,333.33
SHEET_B_SF = (600 / 9) * (450 / 9)       # 3,333.33


def _pdf():
    doc = fitz.open()
    for _ in range(2):
        doc.new_page(width=W, height=H)
    return doc.tobytes()


def _rect(x0, y0, x1, y1):
    return [[x0 / W, y0 / H], [x1 / W, y0 / H], [x1 / W, y1 / H], [x0 / W, y1 / H]]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Voided Exports", "status": "in_review", "source_files": []}))
    c = TestClient(main.app)
    r = c.post("/api/projects/p1/upload", files=[("files", ("Set.pdf", _pdf(), "application/pdf"))])
    assert r.status_code == 200, r.text
    assert c.put("/api/library/costbook/items/fxcpt", json={"name": "Fictional carpet", "unit": "sf", "unit_cost": 3.25}).status_code == 200
    ann = c.get("/api/projects/p1/canvas/annotations").json()
    stamp = {"actor": "t", "confirmed": True, "ts": "2026-01-01T00:00:00+00:00"}
    doc = {**ann, "base_rev": ann["rev"],
           "sheets": [{"sheet_id": k, "units_per_px": UPP, "scale_label": "1/8\" = 1'-0\"", "scale_origin": stamp} for k in ("Set.pdf", "Set.pdf#2")],
           "conditions": [{"id": "cpt", "name": "CPT-1", "finish_tag": "CPT-1", "measure_kind": "area",
                           "buildup": [{"key": "c", "item": "Fictional carpet", "role": "finish", "basis": "area_sf", "unit": "sf",
                                        "coverage": 1, "cost_item_ref": "fxcpt", "cost_category": "material"}]}],
           "shapes": [{"id": "a", "sheet_id": "Set.pdf", "label": "A", "measure_role": "floor_area", "condition_id": "cpt", "verts_norm": _rect(200, 200, 560, 500)},
                      {"id": "b", "sheet_id": "Set.pdf#2", "label": "B", "measure_role": "floor_area", "condition_id": "cpt", "verts_norm": _rect(300, 450, 900, 900)}],
           "markups": []}
    for s in doc["shapes"]:
        s["origin"] = {"method": "human", "reviewed": True}
    assert c.put("/api/projects/p1/canvas/annotations", json=doc).status_code == 200
    return c


def _cells(content: bytes) -> list:
    wb = load_workbook(io.BytesIO(content), data_only=False)
    return [cell for sh in wb.worksheets for row in sh.iter_rows(values_only=True) for cell in row if cell is not None]


def _numbers(cells) -> set:
    out = set()
    for v in cells:
        if isinstance(v, (int, float)):
            out.add(round(float(v), 2))
    return out


def _outputs(c) -> dict:
    """Every output's quantity/dollar evidence, as text or numbers."""
    c.post("/api/projects/p1/canvas/commit")
    priced = c.post("/api/projects/p1/priced-estimate").json()
    line = next(l for l in priced["lines"] if l["finish_tag"] == "CPT-1")
    out = {"bid_total": priced["totals"]["bid_total"], "qty": line["qty"], "ext": line["extended"]}
    for name, url in (("condition_report", "/api/projects/p1/condition-report"), ("bidsheet", "/api/projects/p1/bidsheet"),
                      ("estimate_xlsx", "/api/projects/p1/exports/takeoff.xlsx?view=estimate&prices=bid"),
                      ("takeoff_xlsx", "/api/projects/p1/exports/takeoff.xlsx?prices=bid"),
                      ("rooms_xlsx", "/api/projects/p1/exports/rooms.xlsx")):
        r = c.get(url)
        assert r.status_code == 200, (name, r.status_code, r.text[:200])
        out[name] = _numbers(_cells(r.content))
    for name, url in (("estimate_csv", "/api/projects/p1/exports/takeoff.csv?view=estimate&prices=bid"),
                      ("takeoff_csv", "/api/projects/p1/exports/takeoff.csv?prices=bid"),
                      ("rooms_csv", "/api/projects/p1/exports/rooms.csv")):
        r = c.get(url)
        assert r.status_code == 200, (name, r.status_code)
        out[name] = r.text
    r = c.get("/api/projects/p1/proposal?format=html&draft=1")
    assert r.status_code == 200, r.text[:200]
    out["proposal"] = r.text
    r = c.get("/api/projects/p1/canvas/export")
    assert r.status_code == 200
    pdf = fitz.open(stream=r.content, filetype="pdf")
    out["marked_pages"] = [p.get_text() for p in pdf]
    return out


def test_a_voided_sheets_takeoff_is_in_no_export_and_restoring_puts_it_all_back(ws):
    c = ws
    full = _outputs(c)
    both = round(SHEET_A_SF + SHEET_B_SF)                   # 4,667
    only_a = round(SHEET_A_SF)                              # 1,333 → priced as 1,334 (rounds up), checked as text below
    assert full["qty"] >= both

    r = c.post("/api/projects/p1/sheets/void", json={"sheet_id": "Set.pdf#2", "void": True, "reason": "deleted"})
    assert r.status_code == 200 and r.json()["estimate_refreshed"] is True, r.text     # the void itself re-sends the takeoff
    # no extra commit: read the exports exactly as the void left them
    priced = c.post("/api/projects/p1/priced-estimate").json()
    assert priced["totals"]["bid_total"] < full["bid_total"]
    voided = _outputs(c)
    assert voided["qty"] < full["qty"] and voided["ext"] == round(voided["qty"] * 3.25, 2)
    assert round(full["ext"] - voided["ext"], 2) == round((full["qty"] - voided["qty"]) * 3.25, 2)
    assert voided["qty"] >= only_a and voided["qty"] < only_a + 2
    # every spreadsheet: the full quantity and the full dollars are gone, the counted ones are there
    for name in ("condition_report", "bidsheet", "estimate_xlsx", "takeoff_xlsx"):
        assert full["qty"] in full[name] or full["ext"] in full[name] or full["bid_total"] in full[name], f"{name}: the full run carries a figure"
        assert full["qty"] not in voided[name] and full["ext"] not in voided[name], f"{name} still totals the voided sheet"
    for name in ("estimate_csv", "takeoff_csv"):
        assert f"{full['ext']:.2f}" in full[name].replace(",", "") or str(full["qty"]) in full[name]
        assert f"{full['ext']:.2f}" not in voided[name].replace(",", "") and f"{full['qty']:.0f}" not in voided[name], f"{name} still totals the voided sheet"
    # the by-room export carries no row (and no total) for the voided sheet's shape
    assert "3333" not in voided["rooms_csv"].replace(",", "") and "3333" in full["rooms_csv"].replace(",", "")
    # the proposal's dollars follow the bid
    assert f"{voided['bid_total']:,.2f}" in voided["proposal"] and f"{full['bid_total']:,.2f}" not in voided["proposal"]
    # the marked set: sheet 2 is watermarked VOID and nothing totals its 3,333 SF; sheet 1's 1,333 SF still reads
    legend = "\n".join(full["marked_pages"]).replace(",", "")
    assert "3333" in legend
    pages = voided["marked_pages"]
    assert any("VOID" in p for p in pages), "the voided sheet prints under a VOID watermark"
    legend_v = pages[0].replace(",", "")
    assert "3333" not in "\n".join(p for p in pages if "VOID" not in p).replace(",", ""), "no total counts the voided sheet"
    assert "1333" in "\n".join(pages).replace(",", "")
    # nothing was deleted
    ann = c.get("/api/projects/p1/canvas/annotations").json()
    assert {s["id"] for s in ann["shapes"]} == {"a", "b"}
    # restore: every output is what it was
    assert c.post("/api/projects/p1/sheets/void", json={"sheet_id": "Set.pdf#2", "void": False}).json()["estimate_refreshed"] is True
    back = _outputs(c)
    for k in ("bid_total", "qty", "ext", "condition_report", "bidsheet", "estimate_xlsx", "takeoff_xlsx", "rooms_xlsx",
              "estimate_csv", "takeoff_csv", "rooms_csv"):
        assert back[k] == full[k], k
