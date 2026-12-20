"""Full extents and overlap safeguards for labeled, calibrated CAD drawings."""

import json
from collections import Counter
from copy import deepcopy
from math import atan2, degrees, hypot
from pathlib import Path

import ezdxf
import pytest

import hvac_cad
import hvac_trace
import test_hvac_cad

upload = test_hvac_cad.upload


@pytest.fixture
def trace_on(monkeypatch):
    # the end-to-end CAD trace is off for release; these tests turn it on to keep covering it
    monkeypatch.setenv("OTP_HVAC_TRACE_RECOVER", "1")


def test_trace_is_off_by_default(upload, monkeypatch):
    monkeypatch.delenv("OTP_HVAC_TRACE_RECOVER", raising=False)
    project, before = upload
    before["calibration"] = {"support": "uniform_sheet", "confirmation": "confirmed"}
    rows = json.loads((Path(__file__).parent / "fixtures/hvac_synthetic_rows.json").read_text())
    for r in rows["markers"] + rows["runs"]:
        r["label"] = r["condition"]
    runs_before = deepcopy(rows["runs"])
    review = {"issues": []}
    hvac_cad.enrich(project, "plan.pdf", before, rows, review, {})
    assert "traced" not in review["cad"] and "trace_ft" not in review["cad"]
    assert not any("cad_trace" in (r.get("estimate_checks") or []) for r in rows["runs"])
    assert len(rows["runs"]) == len(runs_before)


def test_trace_entire_fixture_once(upload, trace_on):
    # Use a fresh import with explicit text on all ten edge pairs.
    project, before = upload
    before["calibration"] = {"support": "uniform_sheet", "confirmation": "confirmed"}
    rows = json.loads((Path(__file__).parent / "fixtures/hvac_synthetic_rows.json").read_text())
    for r in rows["markers"] + rows["runs"]:
        r["label"] = r["condition"]
    review = {"issues": []}
    hvac_cad.enrich(project, "plan.pdf", before, rows, review, {})
    assert not [i for i in review["issues"] if i["reason"] == "cad_gap"]
    assert len(rows["runs"]) == 10
    assert review["cad"]["trace_ft"] == 256
    assert all(r["estimate_checks"] == ["cad_trace"] for r in rows["runs"])

    def model_point(pt):
        return (round(pt[0] * 91.25 - 0.625, 3), round((1 - pt[1]) * 61.25 - 0.625, 3))

    lengths = {tuple(model_point(p) for p in row["points_norm"]): row for row in rows["runs"]}
    for x in (15, 35, 55, 75):
        for a, b in ((44, 31), (29, 16)):
            row = lengths[((x, a), (x, b))]
            assert row["size"] == '10"Ø' and row["line_ft"] == pytest.approx(13, abs=0.001)
    assert lengths[((75, 29), (75, 16))]["cad"]["model_fragments"] == 3
    assert lengths[((6, 30), (82, 30))]["size"] == "24x16"
    assert lengths[((6, 6.75), (82, 6.75))]["condition"] == "return_duct"


PAIR = ("M-HVAC-SUPPLY", "supply_duct", 0, 0.1, 0.9, 0.49, 0.51, 24)
LABEL = {"text": "24x16 SA", "point": [0.4, 0.5]}


def trial(labels, runs, pairs=(PAIR,), truncated=False):
    built = {"runs": deepcopy(runs)}
    hvac_trace.recover(pairs, {"duct_labels": labels, "truncated": truncated}, [100, 100], built, Counter())
    return built["runs"]


def test_non_matching_edges_or_callouts_cannot_create_a_run():
    assert not trial([], [])
    for other in ("24x16 RA", "18x12 SA", "24x12 SA"):
        assert not trial([LABEL, {**LABEL, "text": other}], [])
    assert not trial([LABEL], [], [PAIR, PAIR])
    assert not trial([LABEL], [], truncated=True)
    assert not trial([{**LABEL, "point": [0.5, 0.7]}], [])


def test_replacement_removes_stale_material_and_length_values():
    pieces = [
        {
            "condition": "supply_duct",
            "points_norm": [[x, 0.5], [y, 0.5]],
            "size": "24x16",
            "length_factor": 1.5,
            "length_model_ft": 22,
            "sheet_metal_sf": 30,
            "outline_norm": [1, 2],
        }
        for x, y in ((0.15, 0.5), (0.6, 0.35), (0.65, 0.8))
    ]
    [run] = trial([LABEL], pieces)
    assert run["points_norm"] == [[0.1, 0.5], [0.9, 0.5]] and run["line_ft"] == 80
    assert set(run).isdisjoint(("length_factor", "length_model_ft", "sheet_metal_sf", "outline_norm"))
    assert run["cad"]["model_fragments"] == 3


@pytest.mark.parametrize(
    "overrides",
    [
        {"condition": "return_duct"},
        {"condition": "flex_duct"},
        {"size": "24x12"},
        {"estimate_checks": ["missing_size"]},
        {"points_norm": [[0.3, 0.5], [0.97, 0.5]]},
        {"points_norm": [[0.2, 0.5], [0.3, 0.5], [0.7, 0.501]]},
    ],
)
def test_no_partial_replacement_if_one_fragment_conflicts(overrides):
    clean = {"condition": "supply_duct", "points_norm": [[0.1, 0.5], [0.2, 0.5]], "size": "24x16"}
    rows = [clean, {**clean, **overrides}]
    assert trial([LABEL], rows) == rows


def draw(path):
    d = ezdxf.new("R2013")
    d.header["$DIMSTYLE"] = "Standard"
    m = d.modelspace()
    for layer_name in ["M-HVAC-SUPPLY", "M-HVAC-RETURN", "M-HVAC-EXHAUST", "M-TAGS", "A-WALL"]:
        d.layers.add(layer_name)
    m.add_lwpolyline([(0, 0), (108, 0), (108, 66), (0, 66)], close=True, dxfattribs={"layer": "A-WALL"})

    def duct(x, y, u, v, width, depth, sys="SA", reverse=False):
        layer = "M-HVAC-" + {"SA": "SUPPLY", "EA": "EXHAUST", "RA": "RETURN"}[sys]
        r = width / 24
        length = hypot(u - x, v - y)
        dx, dy = (u - x) / length, (v - y) / length
        for j in (-1, 1):
            points = [(x - j * dy * r, y + j * dx * r), (u - j * dy * r, v + j * dx * r)]
            if reverse and j < 0:
                points.reverse()
            m.add_line(*points, dxfattribs={"layer": layer})
        rot = degrees(atan2(dy, dx))
        m.add_text(
            f"{width}x{depth} {sys}", height=0.72, dxfattribs={"layer": "M-TAGS", "rotation": rot}
        ).set_placement((x + (length * 0.5 - 2) * dx + 0.28 * dy, y + (length * 0.5 - 2) * dy - 0.28 * dx))

    duct(6, 10, 30, 28, 24, 16, reverse=True)
    duct(30, 28, 48, 52, 18, 10)
    duct(51, 55, 99, 55, 18, 10)
    duct(54, 43, 94, 13, 20, 14, "RA", True)
    duct(67, 46, 99, 22, 12, 8, "EA", True)
    duct(32, 6, 64, 6, 14, 10)
    duct(67, 9, 67, 19, 14, 10)
    for radius in (3 - 14 / 24, 3 + 14 / 24):
        m.add_arc((64, 9), radius, 270, 360, dxfattribs={"layer": "M-HVAC-SUPPLY"})
    d.saveas(path)


def test_diagonal_dxf_and_separate_elbow(upload, tmp_path, trace_on):
    import main
    import store
    from fastapi.testclient import TestClient

    project, _ = upload
    source = tmp_path / "bend.dxf"
    draw(source)
    res = TestClient(main.app).post(
        "/api/projects/test/upload", files={"files": ("bend.dxf", source.read_bytes(), "application/acad")}
    )
    assert res.status_code == 200
    entry = next(f for f in store.get_project("test")["source_files"] if f["name"] == "bend.pdf")
    before = {
        "source_hash": entry["sha256"],
        "page": 0,
        "rotation": 0,
        "upp": 3 / 144,
        "dims": {"w": 5256, "h": 3240},
        "calibration": {"support": "uniform_sheet", "confirmation": "confirmed"},
    }
    unconfirmed = {**before, "calibration": {"support": "uniform_sheet", "confirmation": "unconfirmed"}}
    empty = {"runs": [], "markers": []}
    hvac_cad.enrich(project, "bend.pdf", unconfirmed, empty, {"issues": []}, {})
    assert not empty["runs"]

    # An empty detector response is the observed result for this synthetic page.
    built = {"runs": [], "markers": []}
    review = {"issues": []}
    hvac_cad.enrich(project, "bend.pdf", before, built, review, {})
    assert review["cad"]["diagonal"] == 4
    assert review["cad"]["trace_ft"] == 240
    assert len(built["runs"]) == 7

    def endpoint(pt):
        return (round(pt[0] * 109.5 - 0.75, 3), round(66.75 - pt[1] * 67.5, 3))

    sections = {
        frozenset(map(endpoint, r["points_norm"])): (r["condition"], r["size"], round(r["line_ft"], 3))
        for r in built["runs"]
    }
    assert sections == {
        frozenset(((6, 10), (30, 28))): ("supply_duct", "24x16", 30),
        frozenset(((30, 28), (48, 52))): ("supply_duct", "18x10", 30),
        frozenset(((51, 55), (99, 55))): ("supply_duct", "18x10", 48),
        frozenset(((54, 43), (94, 13))): ("return_duct", "20x14", 50),
        frozenset(((67, 46), (99, 22))): ("exhaust_duct", "12x8", 40),
        frozenset(((32, 6), (64, 6))): ("supply_duct", "14x10", 32),
        frozenset(((67, 9), (67, 19))): ("supply_duct", "14x10", 10),
    }


def test_angled_pair_is_exclusive_and_uses_real_world_units():
    # A 3:4:5 direction in feet on a 100-by-50-foot sheet. Second edge reversed.
    start, end = 10 + 10j, 34 + 28j
    normal = -0.6 + 0.8j
    left, right = (start + normal, end + normal), (end - normal, start - normal)

    def pair(*edges):
        return hvac_trace.oblique({("M-HVAC-SUPPLY", "supply_duct"): edges}, Counter())

    assert not pair(left, right, (start + normal * 2, end + normal * 2))
    assert not pair(left, (end - normal, start - normal + 0.2j))
    assert not pair(left, (end - normal + (0.8 + 0.6j), start - normal + (0.8 + 0.6j)))
    spans = pair(left, right)
    assert len(spans) == 1
    row = {"condition": "supply_duct", "size": "24x16", "points_norm": [[0.30, 0.50], [0.18, 0.32]]}
    built = {"runs": [row]}
    hvac_trace.recover(
        [],
        {"duct_labels": [{"point": [0.22, 0.38], "text": "24x16 SA"}]},
        [100, 50],
        built,
        Counter(),
        angled=spans,
    )
    [resolved] = built["runs"]
    assert resolved["points_norm"] == [[0.1, 0.2], [0.34, 0.56]]
    assert resolved["line_ft"] == 30 and resolved["cad"]["model_fragments"] == 1
