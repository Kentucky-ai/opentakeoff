"""stitch_sheets / align_stitch (stitch_tools.py): stitches the canvas opens, graded by lib/stitches.js's seam check.

Fixture: two 400x200 pt pages whose horizontal wall lines continue across the match line (page 1 ends them at its
right edge, page 2 starts them at its left edge), so a flush butt joins them exactly and a 10 px slide does not."""
from __future__ import annotations

import io
import json

import pytest
from pypdf import PdfWriter
from pypdf.generic import NameObject, StreamObject


def two_halves(offset_pt: float = 0.0) -> bytes:
    w = PdfWriter()
    for i in range(2):
        p = w.add_blank_page(400, 200)
        if i == 0:
            body = "".join(f"300 {y} m 400 {y} l S " for y in (40, 70, 100, 130, 160))
        else:
            body = "".join(f"0 {y + offset_pt} m 120 {y + offset_pt} l S " for y in (40, 70, 100, 130, 160))
        s = StreamObject()
        s._data = ("1 w " + body).encode()
        p[NameObject("/Contents")] = w._add_object(s)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    return TestClient(main.app)


def _seed(client, data, scale=True):
    from conftest import put_ann
    r = client.post("/api/projects/proj1/upload", files=[("files", ("halves.pdf", data, "application/pdf"))])
    assert r.status_code == 200, r.text
    sheets = [{"sheet_id": "halves.pdf", "units_per_px": 0.05}, {"sheet_id": "halves.pdf#2", "units_per_px": 0.05}] if scale else []
    assert put_ann(client, {"sheets": sheets, "conditions": [], "shapes": []}, "proj1").status_code == 200


def _ann(client):
    return client.get("/api/projects/proj1/canvas/annotations").json()


def test_stitch_butts_members_inherits_scale_and_passes_a_clean_seam(client):
    _seed(client, two_halves())
    r = client.post("/api/projects/proj1/canvas/stitches", json={"sheet_ids": ["halves.pdf", "halves.pdf#2"]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["members"] == [{"key": "halves.pdf", "dx": 0.0, "dy": 0.0}, {"key": "halves.pdf#2", "dx": 800.0, "dy": 0.0}]
    assert out["units_per_px"] == 0.05
    check = out["seam_check"]
    assert check["passed"] is True and check["sample_count"] >= 5, check
    ann = _ann(client)
    st = ann["stitches"][0]
    assert st["id"] == out["stitch_id"] and st["seam_check"]["passed"] is True and st["aligned"] is False
    assert {"sheet_id": out["stitch_id"], "units_per_px": 0.05} in ann["sheets"]
    assert out["stitch_id"] in ann["sheet_tabs"]


def test_a_slid_seam_is_withheld_and_align_joins_it(client):
    _seed(client, two_halves(offset_pt=5))   # page 2's walls sit 5 pt (10 px) lower
    sid = client.post("/api/projects/proj1/canvas/stitches", json={"sheet_ids": ["halves.pdf", "halves.pdf#2"]}).json()["stitch_id"]
    assert client.post(f"/api/projects/proj1/canvas/stitches/{sid}/align", json={"check_only": True}).json()["seam_check"]["passed"] is False
    # the wall at y = 100 pt: page 1 draws it at v = 100/200 from the bottom -> 0.5 from the top; page 2 at 0.475
    r = client.post(f"/api/projects/proj1/canvas/stitches/{sid}/align", json={
        "anchor": {"sheet_id": "halves.pdf", "point_norm": [1.0, 0.5]},
        "moving": {"sheet_id": "halves.pdf#2", "point_norm": [0.0, 0.475]}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["moved"] == "halves.pdf#2"
    assert out["members"][1]["dx"] == pytest.approx(800) and out["members"][1]["dy"] == pytest.approx(10)
    assert out["seam_check"]["passed"] is True, out["seam_check"]
    assert _ann(client)["stitches"][0]["aligned"] is True


def test_no_scale_withholds_and_takeoff_on_the_stitch_blocks_realignment(client):
    from conftest import put_ann
    _seed(client, two_halves(), scale=False)
    out = client.post("/api/projects/proj1/canvas/stitches", json={"sheet_ids": ["halves.pdf", "halves.pdf#2"]}).json()
    assert out["seam_check"]["withheld"] is True
    assert any("No scale" in s for s in out["seam_check"]["withheld_reasons"])
    ann = _ann(client)
    ann["shapes"] = [{"id": "s1", "sheet_id": out["stitch_id"], "verts_norm": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9]]}]
    assert put_ann(client, ann, "proj1").status_code == 200
    r = client.post(f"/api/projects/proj1/canvas/stitches/{out['stitch_id']}/align",
                    json={"nudge": {"sheet_id": "halves.pdf#2", "dx": 3, "dy": 0}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stitch_has_takeoff"


@pytest.mark.parametrize("ids,code", [(["halves.pdf"], 422), (["halves.pdf", "halves.pdf#9"], 404),
                                      (["halves.pdf", "nope.pdf"], 404)])
def test_bad_members_are_refused(client, ids, code):
    _seed(client, two_halves())
    assert client.post("/api/projects/proj1/canvas/stitches", json={"sheet_ids": ids}).status_code == code


def test_the_assistant_tools_route_to_these_endpoints():
    import agent_tools
    t = agent_tools.BY_NAME["stitch_sheets"]
    assert t["path"].endswith("/canvas/stitches") and t["kind"] == "write"
    a = agent_tools.BY_NAME["align_stitch"]
    assert a["path_args"] == ("stitch_id",) and "anchor" in a["input_schema"]["properties"]


def test_stitching_the_same_sheets_again_returns_the_stitch_they_have(client):
    _seed(client, two_halves())
    first = client.post("/api/projects/proj1/canvas/stitches", json={"sheet_ids": ["halves.pdf", "halves.pdf#2"]}).json()
    again = client.post("/api/projects/proj1/canvas/stitches", json={"sheet_ids": ["halves.pdf#2", "halves.pdf"]})
    assert again.status_code == 200, again.text
    body = again.json()
    assert body["stitch_id"] == first["stitch_id"] and body["existing"] is True
    assert body["members"] == first["members"] and body["units_per_px"] == 0.05
    ann = _ann(client)
    assert [s["id"] for s in ann["stitches"]] == [first["stitch_id"]]       # one composite, one tab
    assert ann["sheet_tabs"].count(first["stitch_id"]) == 1


def test_a_passed_check_places_the_seam_and_a_realign_rederives_it(client):
    """#642: a passed seam check stores where the linework meets (st.seams, one per joint) so the canvas and the
    Marked Set clip there; a withheld check stores none (the overlap midline); moving a member drops the old seam."""
    _seed(client, two_halves(offset_pt=5))
    sid = client.post("/api/projects/proj1/canvas/stitches", json={"sheet_ids": ["halves.pdf", "halves.pdf#2"]}).json()["stitch_id"]
    st = _ann(client)["stitches"][0]
    assert st["seam_check"]["passed"] is False and "seams" not in st
    assert isinstance(st["seam_check"].get("seam_coords"), list)
    # overlap the members 100 px, then join the walls: page 2 moves left 100 px and up 10 px
    r = client.post(f"/api/projects/proj1/canvas/stitches/{sid}/align", json={
        "anchor": {"sheet_id": "halves.pdf", "point_norm": [0.875, 0.5]},
        "moving": {"sheet_id": "halves.pdf#2", "point_norm": [0.0, 0.475]}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["seam_check"]["passed"] is True, out["seam_check"]
    st = _ann(client)["stitches"][0]
    dx = st["members"][1]["dx"]
    assert dx == pytest.approx(700)
    assert len(st["seams"]) == 1 and dx <= st["seams"][0] <= 800, st["seams"]
    assert st["seams"] == out["seam_check"]["seam_coords"]
    # a nudge that breaks the joint: the check withholds and the seam goes back to the midline
    r = client.post(f"/api/projects/proj1/canvas/stitches/{sid}/align", json={"nudge": {"sheet_id": "halves.pdf#2", "dx": 0, "dy": 30}})
    assert r.status_code == 200 and r.json()["seam_check"]["passed"] is False
    assert "seams" not in _ann(client)["stitches"][0]


def test_removing_or_turning_a_member_drops_the_seam():
    import page_tools
    st = {"id": "stitch:s", "aligned": True, "seams": [95.0], "seam_check": {"passed": True},
          "members": [{"key": "a.pdf", "dx": 0, "dy": 0}, {"key": "b.pdf", "dx": 90, "dy": 0}, {"key": "c.pdf", "dx": 180, "dy": 0}]}
    out = page_tools.remap_document({"stitches": [st]}, {"c.pdf": None})["stitches"][0]
    assert "seams" not in out and "seam_check" not in out and out["aligned"] is False
