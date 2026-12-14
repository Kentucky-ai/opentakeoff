"""Scans in the compare (revisions 2.3; B12, B19, B54) and the slip-sheet's worker pool with progress (2.7; B53).

Contract pinned here:
- a re-scan turned 0.7°, enlarged 1.5 % and offset is aligned automatically to within 0.1° and 0.2 % (not a translation
  that leaves the whole sheet red), and the one real change is the one region;
- scanner specks are not changes; the margin a rotation leaves where one page has no paper is not a change;
- a pair that cannot be aligned says so (``alignment.warning`` "misaligned", a note naming two points), never passes;
- a raster compare's words count pixels, never lines;
- the slip-sheet compares its pairs in worker processes, in the order given, and reports progress per pair.
"""
import io
import json
import math

import numpy as np
import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import revision_api
import revision_raster as rr
import store

W, H = 2592.0, 1728.0


def _drawing(extra=False, rot=0.0, scale=1.0, shift=(0, 0), specks=0, seed=1, other=False):
    """A plan as a scan: 1296 x 864 px, grey paper, a frame, rooms, a title-block divider; transformed as a re-scan."""
    from PIL import Image, ImageDraw
    w, h = 1296, 864
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    d.rectangle((15, 15, w - 15, h - 15), outline=0, width=3)
    d.line((1130, 15, 1130, h - 15), fill=0, width=3)
    rooms = [(100, 100, 400, 350), (400, 100, 700, 350), (100, 350, 400, 600), (400, 350, 700, 600), (700, 100, 1000, 600)]
    if other:
        rooms = [(150 + 37 * k, 120 + 23 * k, 260 + 41 * k, 220 + 29 * k) for k in range(12)]
    for r in rooms:
        d.rectangle(r, outline=0, width=4)
    for k in range(8):
        d.text((1150, 60 + 90 * k), f"NOTE {k}", fill=0)
        d.line((140 + 60 * k, 650, 170 + 60 * k, 680), fill=60, width=2)
    if extra:
        d.line((450, 470, 650, 470), fill=0, width=4)            # the change: a new wall in the south-east room
    img = img.rotate(rot, resample=Image.BICUBIC, center=(w / 2, h / 2), fillcolor=255)
    if scale != 1.0:
        big = img.resize((int(w * scale), int(h * scale)), Image.BICUBIC)
        canvas = Image.new("L", (w, h), 255)
        canvas.paste(big, (int((w - big.width) / 2), int((h - big.height) / 2)))
        img = canvas
    if shift != (0, 0):
        canvas = Image.new("L", (w, h), 255)
        canvas.paste(img, shift)
        img = canvas
    a = np.asarray(img, dtype=np.float32)
    rng = np.random.default_rng(seed)
    a = a * 0.92 + 8 + rng.normal(0, 6, a.shape)               # grey paper, scanner noise
    for _ in range(specks):
        y, x = rng.integers(20, h - 20), rng.integers(20, w - 20)
        a[y:y + 2, x:x + 2] = 30
    img = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    doc = fitz.open()
    pg = doc.new_page(width=W, height=H)
    pg.insert_image((0, 0, W, H), stream=buf.getvalue())
    return doc.tobytes()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple", "status": "in_review", "source_files": []}))
    return TestClient(main.app), tmp_path


def _upload(c, name, data):
    r = c.post("/api/projects/p1/upload", files=[("files", (name, data, "application/pdf"))])
    assert r.status_code == 200, r.text


def test_a_rotated_enlarged_re_scan_is_aligned_and_shows_only_its_change(ws):
    c, _ = ws
    _upload(c, "Bid.pdf", _drawing(specks=40, seed=1))
    _upload(c, "ADD1.pdf", _drawing(extra=True, rot=0.7, scale=1.015, shift=(14, 9), specks=40, seed=2))
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid.pdf", "incoming": "ADD1.pdf"}).json()
    assert out["method"] == "raster"
    al = out["alignment"]
    # the incoming page was turned 0.7° anticlockwise (PIL) and enlarged 1.5 %: laid back on the base it turns 0.7°
    # clockwise (+0.7 in the canvas's y-down frame) and shrinks by 1/1.015
    assert abs(al["rotation"] - 0.7) < 0.1, al
    assert abs(al["scale"] - 1 / 1.015) < 0.002, al
    assert al["method"] == "auto_ink" and al["warning"] is None and al["confidence"] > 0.8
    assert len(out["regions"]) == 1, [(r["bounds_norm"], r["segment_count"]) for r in out["regions"]]
    b = out["regions"][0]["bounds_norm"]
    assert b[0] <= 450 / 1296 + 0.01 and b[2] >= 650 / 1296 - 0.01 and b[1] <= 470 / 864 <= b[3]
    assert out["regions"][0]["summary"].endswith("changed pixels") and "line" not in out["regions"][0]["summary"]
    assert not any("misaligned" in n for n in out["notes"])


def test_a_scan_pairs_alignment_is_estimated_once_and_reused(ws, monkeypatch):
    """H09 verify: the pre-carry check, the carry and a reopened Compare align a scan pair once (disk cache beside the
    project, keyed by the two page renders); the second compare answers the same alignment without estimating."""
    import revision_raster as rr
    c, tmp = ws
    _upload(c, "Bid.pdf", _drawing(specks=10, seed=1))
    _upload(c, "ADD1.pdf", _drawing(extra=True, rot=0.7, scale=1.015, shift=(14, 9), specks=10, seed=2))
    calls = []
    real = rr.estimate_similarity
    monkeypatch.setattr(rr, "estimate_similarity", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    q = {"base": "Bid.pdf", "incoming": "ADD1.pdf"}
    one = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()
    two = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()
    assert len(calls) == 1, calls
    assert one["alignment"]["rotation"] == two["alignment"]["rotation"] and one["alignment"]["scale"] == two["alignment"]["scale"]
    assert len(two["regions"]) == len(one["regions"]) == 1
    assert list((tmp / "p1" / "compare_cache").glob("align-*.json"))


def test_a_pair_that_cannot_be_aligned_says_so(ws):
    c, _ = ws
    _upload(c, "Bid.pdf", _drawing())
    _upload(c, "ADD1.pdf", _drawing(other=True, rot=6.0, seed=3))
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid.pdf", "incoming": "ADD1.pdf"}).json()
    assert out["alignment"]["warning"] == "misaligned"
    assert any("align them by two points" in n for n in out["notes"]), out["notes"]


def test_specks_and_the_paperless_margin_are_not_changes():
    rng = np.random.default_rng(0)
    A = np.zeros((400, 600), dtype=np.float32)
    A[100:104, 50:550] = 1.0
    B = A.copy()
    for _ in range(60):                                          # 1-2 px specks of scanner dirt
        y, x = rng.integers(10, 390), rng.integers(10, 590)
        B[y:y + 2, x:x + 1] = 1.0
    valid = np.ones_like(A, dtype=bool)
    valid[:, 560:] = False                                       # the strip a rotation left without paper
    B[:, 570:590] = 1.0
    out = rr.diff_ink(A, B, valid, dpi=55.6, to_canvas=1.0)
    assert out["regions"] == [] and out["changed_pixels"] == 0
    B[300:304, 100:400] = 1.0                                    # a real new line
    out = rr.diff_ink(A, B, valid, dpi=55.6, to_canvas=1.0)
    assert len(out["regions"]) == 1 and out["changed_pixels"] >= 1000


def test_the_title_block_strip_of_a_scan_is_found():
    A = np.zeros((864, 1296), dtype=np.float32)
    A[15:849, 15:18] = A[15:849, 1278:1281] = 1.0                # the frame's sides
    A[15:849, 1130:1133] = 1.0                                   # the title-block divider
    assert rr.title_block_band(A) == [1130, 0, 1296, 864]


# ── the slip-sheet's worker pool and progress (B53) ──────────────────────────────────────────────────────

def _plan(east=1800.0, sheet_no="A101"):
    doc = fitz.open()
    pg = doc.new_page(width=W, height=H)
    for a, b in (((60, 60), (W - 60, 60)), ((W - 60, 60), (W - 60, H - 60)), ((W - 60, H - 60), (60, H - 60)), ((60, H - 60), (60, 60))):
        pg.draw_line(a, b, width=0.8)
    for x0, x1 in ((300, 900), (1200, east)):
        pg.draw_rect((x0, 300, x1, 900), width=0.8)
    pg.insert_text((W - 200, H - 90), sheet_no, fontsize=32)
    return doc.tobytes()


def test_slip_sheet_compares_pairs_in_workers_and_reports_progress(ws, monkeypatch):
    c, tmp = ws
    n = 4
    for k in range(n):
        _upload(c, f"Bid{k}.pdf", _plan(sheet_no=f"A10{k}"))
        _upload(c, f"Add{k}.pdf", _plan(east=1900.0, sheet_no=f"A10{k}"))
    shapes = [{"id": f"room{k}", "sheet_id": f"Bid{k}.pdf", "condition_id": "c1", "measure_role": "floor_area",
               "verts_norm": [[1200 / W, 300 / H], [1800 / W, 300 / H], [1800 / W, 900 / H], [1200 / W, 900 / H]],
               "origin": {"method": "human", "reviewed": True}} for k in range(n)]
    shapes += [{"id": f"left{k}", "sheet_id": f"Bid{k}.pdf", "condition_id": "c1", "measure_role": "floor_area",
                "verts_norm": [[300 / W, 300 / H], [900 / W, 300 / H], [900 / W, 900 / H], [300 / W, 900 / H]],
                "origin": {"method": "human", "reviewed": True}} for k in range(n)]
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 3,
                                                    "sheets": [], "conditions": [{"id": "c1", "name": "CPT-1"}],
                                                    "shapes": shapes, "markups": []}))
    import page_workers
    seen = {}
    real = page_workers.count
    monkeypatch.setattr(page_workers, "count", lambda jobs, share=1.0: seen.setdefault("workers", max(2, real(jobs, share))))
    body = {"pairs": [{"base": f"Bid{k}.pdf", "incoming": f"Add{k}.pdf"} for k in range(n)], "progress_id": "t-progress-1"}
    r = c.post("/api/projects/p1/canvas/slip-sheet/apply", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert seen["workers"] >= 2
    assert [run["incoming"] for run in out["runs"]] == [f"Add{k}.pdf" for k in range(n)]      # the order given
    assert out["moved"] == n and out["flagged"] == n                                           # left rooms move, the stretched room waits
    p = c.get("/api/projects/p1/canvas/slip-sheet/progress", params={"id": "t-progress-1"}).json()
    assert p["state"] == "done" and p["done"] == n and p["total"] == n
    assert c.get("/api/projects/p1/canvas/slip-sheet/progress", params={"id": "nobody"}).json()["state"] == "unknown"
