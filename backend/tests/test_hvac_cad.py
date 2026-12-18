"""Fictional source with a missed grille, duplicate prediction and a schedule disagreement."""

import json
from collections import Counter
from hashlib import sha256

import ezdxf
import hvac_model_api
import main
import pytest
import sheet_image
import store
from fastapi.testclient import TestClient

import hvac_cad as cad


def drawing(path):
    doc = ezdxf.new("R2013")
    block = doc.blocks.new("HVAC_SQUARE_SUPPLY")
    block.add_lwpolyline([(-1, -1), (1, -1), (1, 1), (-1, 1)], close=True)
    block.add_line((-1, -1), (1, 1))
    block.add_line((-1, 1), (1, -1))
    block.add_attdef("DEVICE_TAG", (-1, -2.3), height=0.65)
    for key in ("SCHEDULE_CFM", "SYMBOL", "OTHER"):
        block.add_attdef(key, (0, 0), height=0.5, dxfattribs={"flags": 1})
    for layer in ("M-HVAC-SUPPLY", "M-HVAC-RETURN", "M-HVAC-SYMBOLS"):
        doc.layers.add(layer)
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (90, 0), (90, 60), (0, 60)], close=True)
    for i, x in enumerate([15, 35, 55, 75]):
        for j, y in enumerate([15, 45]):
            ref = m.add_blockref(
                block.name, (x, y), dxfattribs={"layer": "M-HVAC-SYMBOLS", "rotation": 90 if i == 3 else 0}
            )
            ref.add_auto_attribs(
                {
                    "DEVICE_TAG": f"SD-{2 * i + j + 1}",
                    "SCHEDULE_CFM": str(150 + i * 25),
                    "SYMBOL": "SD",
                    "OTHER": "NOT_FOR_MODEL",
                }
            )
            m.add_text('10"Ø SA', height=.6).set_placement((x+.8, 23 if j == 0 else 38))
            for q in (-0.4, 0.4):
                m.add_line(
                    (x + q, 29 if j == 0 else 31),
                    (x + q, 16 if j == 0 else 44),
                    dxfattribs={"layer": "M-HVAC-SUPPLY"},
                )
    for y in (29, 31, 6, 7.5):
        m.add_line((6, y), (82, y), dxfattribs={"layer": "M-HVAC-SUPPLY" if y > 20 else "M-HVAC-RETURN"})
    m.add_text("24x16 SA", height=.7).set_placement((42,29.6))
    m.add_text("18x12 RA", height=.7).set_placement((42,6.4))
    doc.saveas(path)


@pytest.fixture
def upload(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    project = tmp_path / "test"
    project.mkdir()
    (project / "project.json").write_text(json.dumps({"id": "test", "name": "QA", "source_files": []}))
    src = tmp_path / "plan.dxf"
    drawing(src)
    response = TestClient(main.app).post(
        "/api/projects/test/upload", files={"files": ("plan.dxf", src.read_bytes(), "application/acad")}
    )
    assert response.status_code == 200 and "NOT_FOR_MODEL" not in response.text
    pdf = (project / "source" / "plan.pdf").read_bytes()
    assert b"NOT_FOR_MODEL" not in pdf and not list((project / "source").glob("*.json"))
    before = {
        "source_hash": sha256(pdf).hexdigest(),
        "page": 0,
        "rotation": 0,
        "upp": 2.5 / 144,
        "dims": {"w": 5256, "h": 3528},
    }
    return project, before


def detections():
    def point(x, y):
        return [(x + 0.625) / 91.25, 1 - (y + 0.625) / 61.25]

    markers = [
        {
            "center_norm": point(15 + ((i - 1) // 2) * 20, 45 if i % 2 == 0 else 15),
            "label": "Grille",
            "condition": "grille",
            "tag": f"SD-{i}",
        }
        for i in (1, 3, 4, 5, 6, 6, 7, 8)
    ]
    return {
        "markers": markers,
        "runs": [
            {
                "label": "Supply",
                "condition": "supply_duct",
                "points_norm": [point(6, 30), point(82, 30)],
                "size": "24x16",
            }
        ],
    }


def test_native_blocks_and_ambiguity(upload):
    project, before = upload
    page = cad._page(project, "plan.pdf", before)
    assert len({b["handle"] for b in page["blocks"]}) == 8
    assert sum(b["rotation"] == 90 for b in page["blocks"]) == 2
    assert sum(a["hidden"] for b in page["blocks"] for a in b["attributes"]) == 24
    record = {
        "entities": {
            "schedule": {
                "id": "schedule",
                "kind": "row",
                "facts": {"table_title": "Supply diffuser schedule", "key": "SD-4", "cells": {"CFM": "999"}},
            },
            "legend": {
                "id": "legend",
                "kind": "legend",
                "facts": {"code": "SD", "description": "Supply diffuser"},
            },
        }
    }
    built, review = detections(), {"issues": []}
    cad.enrich(project, "plan.pdf", before, built, review, record)
    stats = review["cad"]
    assert (stats["paired"], stats["legends"], stats["schedules"], stats["conflicts"]) == (6, 6, 1, 1)
    assert [(issue["mark"], issue["reason"]) for issue in review["issues"] if issue["reason"] != "cad_gap"] == [
        ("SD-2", "no_device"),
        ("CAD SD-4 · 175 CFM", "cad_conflict"),
        ("SD-6", "ambiguous_location"),
    ]
    assert len(built["markers"]) == 8
    assert [m["tag"] for m in built["markers"] if m.get("estimate_checks")] == ["SD-4", "SD-6", "SD-6"]
    assert "NOT_FOR_MODEL" not in json.dumps([built, review])
    kept = hvac_model_api._origin_extra(built["markers"][2])["hvac"]
    assert kept["cad"]["cfm"] == 175 and kept["cad"]["occurrences"] == 8
    assert "cfm" not in kept and kept["estimate_checks"] == ["cad_conflict"]
    assert built["runs"][0]["cad"]["spacing_in"] == 24
    assert sorted(i["span_ft"] for i in review["issues"] if "span_ft" in i) == [13] * 8 + [76]


def test_stale_and_damaged_evidence_cannot_attach(upload):
    project, before = upload
    for change in ({"source_hash": "a" * 64}, {"rotation": 90}, {"page": 1}):
        with pytest.raises(ValueError):
            cad._page(project, "plan.pdf", {**before, **change})
    next((project / ".cad").glob("*.json")).write_text("{}")
    built, review = detections(), {"issues": []}
    cad.enrich(project, "plan.pdf", before, built, review, {})
    assert review["cad"]["native_unavailable"]
    assert not any("handle" in m.get("cad", {}) for m in built["markers"])


def test_vector_only_and_no_scale(upload):
    project, before = upload
    (project / "source" / "copy.pdf").write_bytes((project / "source" / "plan.pdf").read_bytes())
    built, review = detections(), {"issues": []}
    cad.enrich(project, "copy.pdf", {**before, "upp": None}, built, review, {})
    assert review["cad"]["repeated_figures"] == 8
    assert sorted(i["reason"] for i in review["issues"]) == ["ambiguous_location", "no_device"]
    assert "cad" not in built["runs"][0] and len(built["markers"]) == 8


def test_system_and_width_are_checks_only(upload):
    project, before = upload
    for kind, size, held in [
        ("return_duct", "24x16", True),
        ("supply_duct", "12x12", True),
        ("supply_duct", None, False),
    ]:
        built = detections()
        run = built["runs"][0]
        run.update(condition=kind, size=size)
        cad.enrich(project, "plan.pdf", before, built, {"issues": []}, {})
        assert run["size"] == size and run["condition"] == kind
        assert bool(run.get("estimate_checks")) == held
    vectors = sheet_image._page_vectors(project / "source", "plan.pdf")
    _, pairs = cad._vectors(vectors, [91.25, 61.25], Counter())
    built = detections()
    cad._ducts(pairs + pairs, built, [91.25, 61.25], {"issues": []}, Counter())
    assert "cad" not in built["runs"][0]


def test_ambiguous_attribute_and_schedule_evidence():
    fields, conflict = cad._fields({"attributes": [{"key": "TAG", "value": "A"}, {"key": "MARK", "value": "B"}]})
    assert not fields and conflict
    item = {"symbol": "SD", "tag": "SD-1"}
    problems = cad._compare(
        {"condition": "grille", "tag": "SD-2"}, item, {("grille", "SD1"): [{"disputed": True}]}, {"SD": [{}, {}]}
    )
    assert problems == ["model tag", "ambiguous schedule", "ambiguous legend"]
    assert "schedule_id" not in item and "legend_id" not in item


def test_viewport_clips_remote_blocks_and_projects_the_insertion_point(tmp_path):
    import cad_to_pdf

    source = tmp_path / "view.dxf"
    drawing(source)
    doc = ezdxf.readfile(source)
    layout = doc.layout()
    layout.add_line((0, 0), (100, 0))
    layout.add_line((100, 0), (100, 100))
    layout.add_viewport(center=(50, 50), size=(60, 60), view_center_point=(15, 15), view_height=20, status=2)
    doc.saveas(source)
    private = tmp_path / "blocks.json"
    cad_to_pdf.convert(str(source), str(tmp_path / "out.pdf"), evidence_out=str(private))
    [page] = json.loads(private.read_text())["pages"]
    [block] = page["blocks"]
    assert block["point"] == pytest.approx([0.5, 0.5])
    assert block["insert"] == [15, 15, 0]
    assert block["attributes"][0]["value"] == "SD-1"


def test_frozen_detector_does_not_hide_a_miss_behind_a_duplicate(upload):
    """Replay only the sheet coordinates and identifiers needed for reconciliation."""
    from pathlib import Path

    project, before = upload
    built = json.loads((Path(__file__).parent / "fixtures" / "hvac_synthetic_rows.json").read_text())
    for row in built["runs"] + built["markers"]:
        row["label"] = row["condition"]
    entries = {
        f"row:{n}": {
            "id": f"row:{n}",
            "kind": "row",
            "facts": {
                "table_title": "Supply diffuser schedule",
                "key": f"SD-{n}",
                "cells": {"CFM": str(999 if n == 4 else 150 + 25 * ((n - 1) // 2))},
            },
        }
        for n in range(1, 9)
    }
    entries["legend"] = {
        "id": "legend",
        "kind": "legend",
        "facts": {"code": "SD", "description": "Supply diffuser"},
    }
    review = {"issues": []}
    cad.enrich(project, "plan.pdf", before, built, review, {"entities": entries})
    stats = review["cad"]
    assert [stats[k] for k in ("blocks", "paired", "schedules", "legends", "ducts")] == [8, 6, 6, 6, 6]
    assert [(i["reason"], i["mark"]) for i in review["issues"] if i["reason"] != "cad_gap"] == [
        ("no_device", "SD-2"),
        ("cad_conflict", "CAD SD-4 · 175 CFM"),
        ("ambiguous_location", "SD-6"),
    ]
    assert sorted(i["span_ft"] for i in review["issues"] if "span_ft" in i) == [13, 13, 13, 30.5, 34.6, 76]
    assert len(built["markers"]) == 8 and len(built["runs"]) == 9
