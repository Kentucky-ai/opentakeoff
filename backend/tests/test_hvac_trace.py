"""Full extents and overlap safeguards for labeled, calibrated CAD drawings."""

import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

import pytest

import hvac_cad
import hvac_trace
import test_hvac_cad

upload = test_hvac_cad.upload


def test_trace_entire_fixture_once(upload):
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
