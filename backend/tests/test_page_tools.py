"""PDF page tools (pdf_page_tools.py), the takeoff remap (page_tools.py) and the route (page_tools_api.py).

The load-bearing contract: after any page edit every shape still sits on the SAME ink — the PDF user-space point
under each vertex is unchanged — and its quantity is unchanged; the original file is kept as a revision; a page with
takeoff is never deleted. Fixtures are built here with pypdf (no binary fixtures, no PyMuPDF)."""
from __future__ import annotations

import io
import json
import math

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DictionaryObject, NameObject, NumberObject, RectangleObject, StreamObject,
                           TextStringObject)

import page_tools as PT
import pdf_page_tools as T


# ── fixtures ────────────────────────────────────────────────────────────────

def layered_pdf(names=("A-WALL", "A-FURN"), off=("A-FURN",), pages=3, tag="a", size=(792, 612), rotate=0) -> bytes:
    w = PdfWriter()
    ocgs = [w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/OCG"), NameObject("/Name"): TextStringObject(n)}))
            for n in names]
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    for i in range(pages):
        p = w.add_blank_page(*size)
        if rotate:
            p[NameObject("/Rotate")] = NumberObject(rotate)
        props = DictionaryObject({NameObject(f"/oc{k}"): r for k, r in enumerate(ocgs)})
        p[NameObject("/Resources")] = DictionaryObject({NameObject("/Properties"): props,
                                                        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        body = "".join(f"/OC /oc{k} BDC 0 0 m {100 + k * 10} {100 + i} l S EMC " for k in range(len(ocgs)))
        body += f"BT /F1 12 Tf 10 10 Td ({tag}p{i + 1}) Tj ET"
        s = StreamObject()
        s._data = body.encode()
        p[NameObject("/Contents")] = w._add_object(s)
    if ocgs:
        w._root_object[NameObject("/OCProperties")] = DictionaryObject({
            NameObject("/OCGs"): ArrayObject(ocgs),
            NameObject("/D"): DictionaryObject({NameObject("/OFF"): ArrayObject([ocgs[list(names).index(n)] for n in off])})})
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def nested_tree_pdf() -> bytes:
    """Three pages under an intermediate /Pages node that carries /Rotate 90 and /MediaBox for its kids."""
    flat = PdfReader(io.BytesIO(layered_pdf(names=(), off=(), pages=3, tag="n", size=(400, 200))))
    w = PdfWriter(clone_from=flat)
    root = w._root_object["/Pages"].get_object()
    root_ref = w._root_object.raw_get("/Pages")
    kids = list(root["/Kids"])
    mid = DictionaryObject({NameObject("/Type"): NameObject("/Pages"), NameObject("/Parent"): root_ref,
                            NameObject("/Kids"): ArrayObject(kids[1:]), NameObject("/Count"): NumberObject(2),
                            NameObject("/Rotate"): NumberObject(90),
                            NameObject("/MediaBox"): RectangleObject([0, 0, 300, 100])})
    mid_ref = w._add_object(mid)
    for k in kids[1:]:
        pg = k.get_object()
        pg[NameObject("/Parent")] = mid_ref
        del pg["/MediaBox"]
    root[NameObject("/Kids")] = ArrayObject([kids[0], mid_ref])
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def texts(data):
    return [p.extract_text().strip() for p in PdfReader(io.BytesIO(data)).pages]


def layers(data):
    r = PdfReader(io.BytesIO(data))
    ocp = r.trailer["/Root"].get("/OCProperties")
    if ocp is None:
        return [], []
    ocp = ocp.get_object()
    return ([str(o.get_object()["/Name"]) for o in ocp["/OCGs"]],
            [str(o.get_object()["/Name"]) for o in ocp["/D"].get_object().get("/OFF", [])])


# ── pdf_page_tools ──────────────────────────────────────────────────────────

def test_rotate_adds_to_existing_rotation_and_keeps_layers():
    a = layered_pdf(rotate=90)
    out = T.rotate_pages(a, {2: 270, 3: 180})
    r = PdfReader(io.BytesIO(out))
    assert [p.get("/Rotate", 0) for p in r.pages] == [90, 0, 270]
    assert layers(out) == (["A-WALL", "A-FURN"], ["A-FURN"])
    assert texts(out) == ["ap1", "ap2", "ap3"]


def test_rotate_noop_angles_return_the_same_bytes():
    a = layered_pdf()
    assert T.rotate_pages(a, {1: 0, 2: 360, 3: 45}) == a


def test_reorder_delete_extract_keep_page_content_and_catalog():
    a = layered_pdf()
    assert texts(T.reorder_pages(a, [3, 1, 2])) == ["ap3", "ap1", "ap2"]
    assert T.reorder_pages(a, [1, 2, 3]) == a
    assert texts(T.delete_pages(a, [2])) == ["ap1", "ap3"]
    ex = T.extract_pages(a, [3, 1])
    assert texts(ex) == ["ap3", "ap1"]
    assert layers(ex)[0] == ["A-WALL", "A-FURN"]


@pytest.mark.parametrize("call", [
    lambda a: T.reorder_pages(a, [1, 2]),
    lambda a: T.reorder_pages(a, [1, 1, 2]),
    lambda a: T.reorder_pages(a, [0, 1, 2]),
    lambda a: T.delete_pages(a, [1, 2, 3]),
    lambda a: T.extract_pages(a, []),
    lambda a: T.extract_pages(a, [4]),
    lambda a: T.rotate_pages(a, {9: 90}),
    lambda a: T.merge_documents([]),
])
def test_bad_requests_are_refused_in_words(call):
    with pytest.raises(T.PageToolError):
        call(layered_pdf())


def test_not_a_pdf_is_refused():
    with pytest.raises(T.PageToolError):
        T.page_count(b"%PDF-1.4 nothing here")


def test_merge_and_insert_bring_the_other_files_layers_hidden_as_they_were():
    a = layered_pdf(tag="a")
    b = layered_pdf(names=("E-LITE",), off=("E-LITE",), pages=2, tag="b")
    m = T.merge_documents([a, b])
    assert texts(m) == ["ap1", "ap2", "ap3", "bp1", "bp2"]
    assert layers(m) == (["A-WALL", "A-FURN", "E-LITE"], ["A-FURN", "E-LITE"])
    ins, n = T.insert_pages(a, b, 1)
    assert n == 2 and texts(ins) == ["ap1", "bp1", "bp2", "ap2", "ap3"]
    ins0, _ = T.insert_pages(a, b, 0)
    assert texts(ins0)[:2] == ["bp1", "bp2"]


def test_merge_into_a_file_without_layers_creates_the_layer_table():
    a = layered_pdf(names=(), off=(), pages=1, tag="a")
    b = layered_pdf(names=("A-DOOR",), off=(), pages=1, tag="b")
    assert layers(T.merge_documents([a, b])) == (["A-DOOR"], [])


def test_inherited_rotate_and_mediabox_survive_flattening():
    n = nested_tree_pdf()
    before = [(p.get("/Rotate", 0) if "/Rotate" in p else None, p.mediabox) for p in PdfReader(io.BytesIO(n)).pages]
    out = T.reorder_pages(n, [3, 2, 1])
    r = PdfReader(io.BytesIO(out))
    assert texts(out) == ["np3", "np2", "np1"]
    assert [int(p.get("/Rotate", 0)) for p in r.pages] == [90, 90, 0]
    assert [list(map(float, p.mediabox)) for p in r.pages] == [[0, 0, 300, 100], [0, 0, 300, 100], [0, 0, 400, 200]]
    assert before  # sanity: the fixture really nests
    assert "/Kids" in PdfReader(io.BytesIO(n)).trailer["/Root"]["/Pages"]["/Kids"][1].get_object()


# ── page_tools: the remap math ─────────────────────────────────────────────

def test_four_quarter_turns_are_identity_and_cases_match_the_canvas():
    p = [0.245, 0.789]
    q = p
    for _ in range(4):
        q = PT.rotate_point(q, 90)
    assert all(abs(a - b) < 1e-12 for a, b in zip(p, q))
    # the exact cases frontend/src/lib/pageTransforms.js uses
    assert PT.rotate_point([0.2, 0.3], 90) == pytest.approx([0.7, 0.2])
    assert PT.rotate_point([0.2, 0.3], 180) == pytest.approx([0.8, 0.7])
    assert PT.rotate_point([0.2, 0.3], 270) == pytest.approx([0.3, 0.8])


def _area_ft(verts, w, h, upp):
    pts = [(x * w, y * h) for x, y in verts]
    a = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        a += x0 * y1 - x1 * y0
    return abs(a) / 2 * upp * upp


def test_rotation_keeps_area_when_the_sheet_dims_swap():
    shape = {"id": "s1", "sheet_id": "a.pdf#2", "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.3], [0.1, 0.3]]}
    w, h = 1584, 1224
    before = _area_ft(shape["verts_norm"], w, h, 0.05)
    turned = PT.rotate_shape(shape, 90)
    assert _area_ft(turned["verts_norm"], h, w, 0.05) == pytest.approx(before)
    assert turned["id"] == "s1" and turned["sheet_id"] == "a.pdf#2"


def test_remap_moves_every_per_sheet_record_and_keeps_others():
    doc = {
        "shapes": [{"id": "s1", "sheet_id": "a.pdf#2"}, {"id": "s2", "sheet_id": "a.pdf"}, {"id": "s3", "sheet_id": "b.pdf"}],
        "markups": [{"id": "m1", "sheet_id": "a.pdf#3", "src_sheet_id": "a.pdf#1"}],
        "approvals": [{"sheet_id": "a.pdf#1", "at": [0.5, 0.5]}],
        "sheets": [{"sheet_id": "a.pdf#2", "units_per_px": 0.1}, {"sheet_id": "a.pdf#3", "units_per_px": 0.2}],
        "sheet_group": ["a.pdf#2", "b.pdf"], "sheet_tabs": ["a.pdf#3", "a.pdf#2"], "last_group": ["a.pdf"],
        "sheet_levels": {"a.pdf#2": "L2"}, "sheet_names": {"a.pdf#3": "Third"},
        "layer_overrides": {"a.pdf#2": {"oc1": "exclude"}},
        "door_answers": {"q1": "yes", "added:a.pdf#3": True},
        "stitches": [{"id": "stitch:x", "name": "S", "members": [{"key": "a.pdf#2", "dx": 0, "dy": 0}, {"key": "b.pdf", "dx": 10, "dy": 0}]}],
        "_agent_candidates": [{"candidate_id": "c1", "sheet_id": "a.pdf#3"}],
        "scale_reads": [{"sheet_id": "a.pdf#2", "label": "1/8"}],
        "roll_plans": [{"rooms": [{"sheet_id": "a.pdf#3"}]}],
    }
    # a.pdf reorder [3, 1, 2] into a-2.pdf: old 3 -> 1, old 1 -> 2, old 2 -> 3
    km = PT.key_map("a.pdf", {3: 1, 1: 2, 2: 3}, 3, new_file="a-2.pdf")
    out = PT.remap_document(doc, km)
    assert [s["sheet_id"] for s in out["shapes"]] == ["a-2.pdf#3", "a-2.pdf#2", "b.pdf"]
    assert out["markups"][0]["sheet_id"] == "a-2.pdf" and out["markups"][0]["src_sheet_id"] == "a-2.pdf#2"
    assert out["approvals"][0]["sheet_id"] == "a-2.pdf#2"
    assert {s["sheet_id"]: s["units_per_px"] for s in out["sheets"]} == {"a-2.pdf#3": 0.1, "a-2.pdf": 0.2}
    assert out["sheet_group"] == ["a-2.pdf#3", "b.pdf"] and out["sheet_tabs"] == ["a-2.pdf", "a-2.pdf#3"]
    assert out["last_group"] == ["a-2.pdf#2"]
    assert out["sheet_levels"] == {"a-2.pdf#3": "L2"} and out["sheet_names"] == {"a-2.pdf": "Third"}
    assert out["layer_overrides"] == {"a-2.pdf#3": {"oc1": "exclude"}}
    assert out["door_answers"] == {"q1": "yes", "added:a-2.pdf": True}
    assert out["stitches"][0]["members"][0]["key"] == "a-2.pdf#3"
    assert out["_agent_candidates"][0]["sheet_id"] == "a-2.pdf"
    assert out["scale_reads"][0]["sheet_id"] == "a-2.pdf#3"
    assert out["roll_plans"][0]["rooms"][0]["sheet_id"] == "a-2.pdf"
    assert doc["shapes"][0]["sheet_id"] == "a.pdf#2"   # the input is not modified


def test_removed_page_drops_only_its_bookkeeping():
    doc = {"sheets": [{"sheet_id": "a.pdf#2"}, {"sheet_id": "a.pdf#3"}], "sheet_tabs": ["a.pdf#2", "a.pdf#3"], "shapes": []}
    km = PT.key_map("a.pdf", {1: 1, 2: None, 3: 2}, 3, new_file="a-2.pdf")
    out = PT.remap_document(doc, km)
    assert out["sheets"] == [{"sheet_id": "a-2.pdf#2"}] and out["sheet_tabs"] == ["a-2.pdf#2"]
    assert PT.touched_keys({"shapes": [{"sheet_id": "a.pdf#2"}]}, ["a.pdf#2"]) == {"a.pdf#2": 1}
    assert PT.touched_keys({"shapes": [{"sheet_id": "a.pdf#1"}]}, ["a.pdf"]) == {"a.pdf": 1}


def test_rotate_document_turns_premium_calibration_and_fill_aids():
    doc = {"sheets": [{"sheet_id": "a.pdf", "units_per_px": 0.1,
                       "calibration_axes": {"schema_version": "x", "units_per_px_x": 0.1, "units_per_px_y": 0.2, "confirmed": True},
                       "calibration_regions": [{"id": "r", "bounds_norm": [0.1, 0.2, 0.3, 0.6]}],
                       "fills_splits": [[[0.1, 0.2], [0.3, 0.2]]], "fills_excludes": [[0.1, 0.2, 0.3, 0.6]]}],
           "markups": [{"sheet_id": "a.pdf", "type": "image", "at": [0.2, 0.3], "w": 0.1, "aspect": 2.0}],
           "approvals": [{"sheet_id": "a.pdf", "at": [0.2, 0.3]}],
           "shapes": [{"sheet_id": "b.pdf", "verts_norm": [[0.2, 0.3]]}]}
    out = PT.rotate_document(doc, {"a.pdf#1": 90}, {"a.pdf": (1000.0, 500.0)})
    s = out["sheets"][0]
    assert s["units_per_px"] == 0.1
    assert (s["calibration_axes"]["units_per_px_x"], s["calibration_axes"]["units_per_px_y"]) == (0.2, 0.1)
    assert s["calibration_regions"][0]["bounds_norm"] == pytest.approx([0.4, 0.1, 0.8, 0.3])
    assert s["fills_splits"][0] == [pytest.approx([0.8, 0.1]), pytest.approx([0.8, 0.3])]
    assert s["fills_excludes"][0] == pytest.approx([0.4, 0.1, 0.8, 0.3])
    m = out["markups"][0]
    assert m["at"] == pytest.approx([0.7, 0.2]) and m["aspect"] == 0.5 and m["w"] == pytest.approx(0.1 * 1000 * 2 / 500)
    assert out["approvals"][0]["at"] == pytest.approx([0.7, 0.2])
    assert out["shapes"][0]["verts_norm"] == [[0.2, 0.3]]   # another sheet does not turn


# ── the route ──────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    return TestClient(main.app)


def _upload(client, name, data):
    r = client.post("/api/projects/proj1/upload", files=[("files", (name, data, "application/pdf"))])
    assert r.status_code == 200, r.text
    return r.json()


def _put(client, doc):
    from conftest import put_ann
    r = put_ann(client, doc, "proj1")
    assert r.status_code == 200, r.text


def _ann(client):
    return client.get("/api/projects/proj1/canvas/annotations").json()


def _tool(client, **body):
    return client.post("/api/projects/proj1/canvas/page-tools", json=body)


def _user_point(data: bytes, key: str, uv) -> tuple[float, float]:
    """The PDF user-space point under shown-normalized (u, v) on sheet `key` of `data` — derived from the page box
    and /Rotate directly, not from page_tools, so it checks the remap independently."""
    _, page = PT.parse_key(key)
    pg = PdfReader(io.BytesIO(data)).pages[page - 1]
    box = pg.cropbox
    W, H = float(box.width), float(box.height)
    r = int(pg.get("/Rotate", 0) or 0) % 360
    sw, sh = (H, W) if r % 180 else (W, H)
    X, Y = uv[0] * sw, uv[1] * sh
    # undo the clockwise turn: shown (X, Y) -> unrotated top-left coords (x, y)
    for _ in range(r // 90):
        # one cw quarter turn maps unrotated (x, y) on a WxH image to (H - y, x); invert it
        X, Y = Y, sw - X
        sw, sh = sh, sw
    return float(box.left) + X, float(box.top) - Y


def _source(tmp_path, name):
    return (tmp_path / "proj1" / "source" / name).read_bytes()


SQUARE = [[0.10, 0.20], [0.40, 0.20], [0.40, 0.50], [0.10, 0.50]]


def _seed(client, tmp_path, rotate=0):
    _upload(client, "plan.pdf", layered_pdf(pages=3, rotate=rotate))
    doc = {"sheets": [{"sheet_id": "plan.pdf#2", "units_per_px": 0.05}],
           "conditions": [{"id": "c1", "name": "Carpet", "kind": "area"}],
           "shapes": [{"id": "s1", "sheet_id": "plan.pdf#2", "condition_id": "c1", "verts_norm": SQUARE},
                      {"id": "s2", "sheet_id": "plan.pdf#3", "condition_id": "c1", "verts_norm": SQUARE}],
           "markups": [{"id": "m1", "sheet_id": "plan.pdf#2", "type": "text", "at": [0.3, 0.6], "text": "note"}],
           "approvals": [{"id": "a1", "sheet_id": "plan.pdf#2", "at": [0.2, 0.7]}],
           "sheet_tabs": ["plan.pdf#2"]}
    _put(client, doc)
    before = _source(tmp_path, "plan.pdf")
    pts = {sid: [_user_point(before, key, p) for p in SQUARE] for sid, key in (("s1", "plan.pdf#2"), ("s2", "plan.pdf#3"))}
    return before, pts


def _assert_same_ink(after_bytes, ann, pts):
    for s in ann["shapes"]:
        if s["id"] in pts:
            got = [_user_point(after_bytes, s["sheet_id"], p) for p in s["verts_norm"]]
            for (x0, y0), (x1, y1) in zip(pts[s["id"]], got):
                assert math.isclose(x0, x1, abs_tol=1e-6) and math.isclose(y0, y1, abs_tol=1e-6), (s, got)


@pytest.mark.parametrize("start", [0, 90])
@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotate_keeps_every_vertex_on_the_same_ink_and_the_original_as_a_revision(client, tmp_path, start, angle):
    before, pts = _seed(client, tmp_path, rotate=start)
    r = _tool(client, op="rotate", file="plan.pdf", pages=[2], angle=angle)
    assert r.status_code == 200, r.text
    new = r.json()["new_file"]
    assert new == "plan-2.pdf"
    files = {s["name"]: s for s in r.json()["source_files"]}
    assert files["plan.pdf"]["superseded_by"] == new and files[new]["revises"] == "plan.pdf"
    assert _source(tmp_path, "plan.pdf") == before            # the original's bytes are untouched
    ann = _ann(client)
    assert {s["id"]: s["sheet_id"] for s in ann["shapes"]} == {"s1": f"{new}#2", "s2": f"{new}#3"}
    _assert_same_ink(_source(tmp_path, new), ann, pts)
    s2 = next(s for s in ann["shapes"] if s["id"] == "s2")
    assert s2["verts_norm"] == SQUARE                          # an unturned page's shapes do not move
    assert ann["markups"][0]["sheet_id"] == f"{new}#2" and ann["approvals"][0]["sheet_id"] == f"{new}#2"
    assert ann["sheet_tabs"] == [f"{new}#2"]
    assert next(x for x in ann["sheets"] if x["sheet_id"] == f"{new}#2")["units_per_px"] == 0.05


def test_reorder_moves_takeoff_with_its_page(client, tmp_path):
    _, pts = _seed(client, tmp_path)
    r = _tool(client, op="reorder", file="plan.pdf", order=[3, 2, 1])
    assert r.status_code == 200, r.text
    new = r.json()["new_file"]
    ann = _ann(client)
    assert {s["id"]: s["sheet_id"] for s in ann["shapes"]} == {"s1": f"{new}#2", "s2": new}
    assert texts(_source(tmp_path, new)) == ["ap3", "ap2", "ap1"]
    _assert_same_ink(_source(tmp_path, new), ann, pts)


def test_merge_moves_both_files_takeoff_and_supersedes_both(client, tmp_path):
    _, pts = _seed(client, tmp_path)
    _upload(client, "elec.pdf", layered_pdf(names=("E-LITE",), off=(), pages=2, tag="b"))
    doc = _ann(client)
    doc["shapes"].append({"id": "e1", "sheet_id": "elec.pdf#2", "condition_id": "c1", "verts_norm": SQUARE})
    _put(client, doc)
    e_pts = [_user_point(_source(tmp_path, "elec.pdf"), "elec.pdf#2", p) for p in SQUARE]
    r = _tool(client, op="merge", file="plan.pdf", files=["elec.pdf"])
    assert r.status_code == 200, r.text
    new = r.json()["new_file"]
    files = {s["name"]: s for s in r.json()["source_files"]}
    assert files["elec.pdf"]["superseded_by"] == new and files[new]["merged_from"] == ["plan.pdf", "elec.pdf"]
    ann = _ann(client)
    by = {s["id"]: s["sheet_id"] for s in ann["shapes"]}
    assert by == {"s1": f"{new}#2", "s2": f"{new}#3", "e1": f"{new}#5"}
    data = _source(tmp_path, new)
    assert texts(data) == ["ap1", "ap2", "ap3", "bp1", "bp2"]
    _assert_same_ink(data, ann, {**pts, "e1": e_pts})
    assert layers(data)[0] == ["A-WALL", "A-FURN", "E-LITE"]


def test_insert_shifts_the_later_pages(client, tmp_path):
    _seed(client, tmp_path)
    _upload(client, "add.pdf", layered_pdf(names=(), off=(), pages=1, tag="x"))
    r = _tool(client, op="insert", file="plan.pdf", source_file="add.pdf", insert_after=1)
    assert r.status_code == 200, r.text
    new = r.json()["new_file"]
    assert {s["id"]: s["sheet_id"] for s in _ann(client)["shapes"]} == {"s1": f"{new}#3", "s2": f"{new}#4"}


def test_delete_refuses_a_page_with_takeoff_and_deletes_an_empty_one(client, tmp_path):
    _seed(client, tmp_path)
    r = _tool(client, op="delete", file="plan.pdf", pages=[2])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "page_has_takeoff"
    assert len(_ann(client)["shapes"]) == 2
    r = _tool(client, op="delete", file="plan.pdf", pages=[1])
    assert r.status_code == 200, r.text
    new = r.json()["new_file"]
    assert {s["id"]: s["sheet_id"] for s in _ann(client)["shapes"]} == {"s1": new, "s2": f"{new}#2"}


def test_delete_with_drop_takeoff_deletes_the_page_and_its_takeoff(client, tmp_path):
    """The open-source app's delete-page dialog (OpenTakeoff #647): confirmed, the page and its takeoff go together."""
    _seed(client, tmp_path)
    before = {s["id"]: s["sheet_id"] for s in _ann(client)["shapes"]}
    on2 = [i for i, k in before.items() if k.endswith("#2")]
    assert on2
    r = _tool(client, op="delete", file="plan.pdf", pages=[2], drop_takeoff=True)
    assert r.status_code == 200, r.text
    assert list(r.json()["dropped"]) == ["plan.pdf#2"] and r.json()["dropped"]["plan.pdf#2"] >= len(on2)
    left = {s["id"] for s in _ann(client)["shapes"]}
    assert left == set(before) - set(on2)
    assert texts(_source(tmp_path, r.json()["new_file"])) == ["ap1", "ap3"]


def test_extract_makes_a_separate_file_and_copies_no_takeoff(client, tmp_path):
    _seed(client, tmp_path)
    r = _tool(client, op="extract", file="plan.pdf", pages=[2, 3])
    assert r.status_code == 200, r.text
    new = r.json()["new_file"]
    files = {s["name"]: s for s in r.json()["source_files"]}
    assert new == "plan p2-3.pdf" and "revises" not in files[new] and "superseded_by" not in files["plan.pdf"]
    assert texts(_source(tmp_path, new)) == ["ap2", "ap3"]
    assert {s["sheet_id"] for s in _ann(client)["shapes"]} == {"plan.pdf#2", "plan.pdf#3"}


def test_extract_names_pages_that_are_not_a_run_by_the_pages_in_it(client, tmp_path):
    _seed(client, tmp_path)            # sweep-04: pages 1 and 3 were named "p1-3", which reads as 1, 2 and 3
    r = _tool(client, op="extract", file="plan.pdf", pages=[1, 3])
    assert r.status_code == 200, r.text
    assert r.json()["new_file"] == "plan p1+3.pdf"
    assert texts(_source(tmp_path, "plan p1+3.pdf")) == ["ap1", "ap3"]


def test_rotating_a_stitched_member_is_refused(client, tmp_path):
    _seed(client, tmp_path)
    doc = _ann(client)
    doc["stitches"] = [{"id": "stitch:s", "name": "S", "members": [{"key": "plan.pdf#2", "dx": 0, "dy": 0},
                                                                   {"key": "plan.pdf#3", "dx": 100, "dy": 0}]}]
    _put(client, doc)
    r = _tool(client, op="rotate", file="plan.pdf", pages=[2], angle=90)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stitched"


def test_a_superseded_file_and_a_stale_rev_are_refused(client, tmp_path):
    _seed(client, tmp_path)
    assert _tool(client, op="rotate", file="plan.pdf", pages=[1], angle=90).status_code == 200
    r = _tool(client, op="rotate", file="plan-2.pdf", pages=[1], angle=90)
    assert r.status_code == 200 and r.json()["new_file"] == "plan-3.pdf"     # named after the chain, not plan-2-2
    assert {s["name"]: s for s in r.json()["source_files"]}["plan-3.pdf"]["revises"] == "plan-2.pdf"
    r = _tool(client, op="rotate", file="plan.pdf", pages=[1], angle=90)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "superseded"
    r = _tool(client, op="rotate", file="plan-3.pdf", pages=[1], angle=90, base_rev=0)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "annotations_changed"
    r = _tool(client, op="reorder", file="plan-3.pdf", order=[1, 2])
    assert r.status_code == 422


def test_a_file_a_page_edit_superseded_stays_listed_and_takes_no_new_takeoff(client, tmp_path):
    from conftest import put_ann
    _seed(client, tmp_path)
    assert _tool(client, op="rotate", file="plan.pdf", pages=[2], angle=90).status_code == 200
    sheets = {s["name"]: s for s in client.get("/api/projects/proj1/canvas/sheets").json()["sheets"]}
    assert sheets["plan.pdf"]["superseded_by"] == "plan-2.pdf" and sheets["plan.pdf"]["superseded_reason"] == "page_edit"
    doc = _ann(client)
    doc["shapes"].append({"id": "late", "sheet_id": "plan.pdf#2", "condition_id": "c1", "verts_norm": SQUARE})
    r = put_ann(client, doc, "proj1")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sheet_superseded"
    assert "Draw on plan-2.pdf" in r.json()["detail"]["message"]
    doc = _ann(client)                                          # the revision takes it; existing records are untouched
    doc["shapes"].append({"id": "late", "sheet_id": "plan-2.pdf#2", "condition_id": "c1", "verts_norm": SQUARE})
    assert put_ann(client, doc, "proj1").status_code == 200


def test_rotating_a_page_turns_its_roll_layout_and_the_condition_direction(client, tmp_path):
    _seed(client, tmp_path)
    from conftest import put_ann
    doc = _ann(client)
    doc["conditions"] = [{"id": "c1", "name": "Carpet", "kind": "area", "flooring_type": "carpet",
                          "roll_setup": {"roll_width_ft": 12, "direction": "ns"}}]
    doc["shapes"] = [{**s, "roll_layout": {"laneCount": 2, "laneAxis": "x", "lanes": {"0": {"runMin": 3.0, "runMax": 9.0}}}}
                     if s["id"] == "s1" else s for s in doc["shapes"] if s["id"] == "s1"]
    assert put_ann(client, doc, "proj1").status_code == 200
    r = _tool(client, op="rotate", file="plan.pdf", pages=[2], angle=90)
    assert r.status_code == 200 and r.json()["review"] == []
    ann = _ann(client)
    c = ann["conditions"][0]
    assert c["roll_setup"]["direction"] == "ew" and c["committed_roll_setup"]["direction"] == "ns"
    lay = ann["shapes"][0]["roll_layout"]
    # 90° cw: lanes across x -> across y, same order; the run along y maps to H - y (the page is 612 pt = 61.2 ft tall)
    assert lay["laneAxis"] == "y"
    assert lay["lanes"]["0"]["runMin"] == pytest.approx(61.2 - 9.0) and lay["lanes"]["0"]["runMax"] == pytest.approx(61.2 - 3.0)
