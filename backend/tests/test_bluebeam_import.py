"""Bluebeam Revu Markups List -> conditions with quantities (bluebeam_import.py). Synthetic markups, fictional names."""
import csv
import io
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import bluebeam_import as bb
import main
import store

HEAD = ["Subject", "Label", "Page Label", "Layer", "Color", "Status", "Comments", "Length", "Area", "Count", "Measurement"]


def make(rows, delimiter=","):
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter, lineterminator="\n").writerows([HEAD] + rows)
    return out.getvalue().encode("utf-8-sig")


def row(subject, page="A101", length="", area="", count="", measurement="", status="None", color="#FF0000", layer="L1"):
    return [subject, "", page, layer, color, status, "", length, area, count, measurement]


@pytest.mark.parametrize("text,kind,want", [
    ("1,245.50 sf", "area", "1245.50"), ("2.345,67 m²", "area", "25248.58"), ("100 sy", "area", "900.00"),
    ("125.54 ft", "linear", "125.54"), ("125' 6 1/2\"", "linear", "125.54"), ("10' 0\"", "linear", "10.00"),
    ("6\"", "linear", "0.50"), ("12,50 m", "linear", "41.01"), ("12", "count", "12.00"), ("12 ea", "count", "12.00"),
])
def test_measurements_parse_to_the_hundredth(text, kind, want):
    assert bb.measure(text, kind).quantize(Decimal("0.01")) == Decimal(want)


def test_square_metres_convert_exactly():
    assert bb.measure("1 m²", "area").quantize(Decimal("0.0001")) == Decimal("10.7639")


@pytest.mark.parametrize("text", ["abc", "12 furlongs", "", "5 sf"])
def test_bad_linear_measurements_are_refused(text):
    with pytest.raises(bb.BluebeamError):
        bb.measure(text, "linear")


def test_groups_sum_exactly_and_report_left_out_rows():
    data = make([
        row("LVT", area="1,245.50 sf"), row("LVT", page="A102", area="0.10 sf", color="#00FF00"),
        row("LVT", area="2.00 sf", status="Rejected"),
        row("Wall 3-5/8", length="125' 6 1/2\""), row("Wall 3-5/8", length="10.30 ft"),
        row("Door D1", count="12"), row("Door D1", count="3"),
        row("Bad", length="12 furlongs"),
    ])
    staged = bb.read(data, "Markups List.csv")
    got = {(c["subject"], c["unit"]): c["quantity"] for c in staged["conditions"]}
    assert got == {("LVT", "sf"): 1245.60, ("Wall 3-5/8", "lf"): 135.84, ("Door D1", "ea"): 15.0}
    assert {(x["subject"], x["why"][:6]) for x in staged["left_out"]} == {("LVT", "status"), ("Bad", "unknow")}


def test_floating_point_does_not_leak_into_the_quantity():
    data = make([row("Tile", area="0.10 sf") for _ in range(3)] + [row("Tile", area="0.01 sf")])
    (c,) = bb.read(data, "m.csv")["conditions"]
    assert c["quantity"] == 0.31 and c["total"] == "0.31"


def test_a_file_that_is_not_a_markups_list_says_what_to_export():
    with pytest.raises(bb.BluebeamError) as e:
        bb.read(b"Item,Unit,Price\nA,SF,1.00\n", "prices.csv")
    assert "Markups List" in str(e.value) and ".bax" in str(e.value)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Cedar Duplex"}))
    c = TestClient(main.app)
    return c, tmp_path


def _post(client, data, commit):
    return client.post("/api/projects/p1/import/bluebeam-markups", files={"file": ("Markups List.csv", data)},
                       data={"commit": "true" if commit else "false"})


def test_preview_writes_nothing_and_commit_adds_pencil_rows_once(project):
    client, tmp = project
    data = make([row("LVT", area="1,245.50 sf", color="#00FF00"), row("Door D1", count="12")])
    ann = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    r = _post(client, data, False)
    assert r.status_code == 200, r.text
    assert [c["quantity"] for c in r.json()["conditions"]] == [1245.5, 12.0] and not ann.exists()
    r = _post(client, data, True)
    assert r.status_code == 200 and len(r.json()["committed"]["added"]) == 2
    conds = json.loads(ann.read_text())["conditions"]
    lvt = next(c for c in conds if c["finish_tag"] == "LVT")
    (rowb,) = lvt["buildup"]
    assert (rowb["manual_qty"], rowb["unit"], rowb["basis"]) == (1245.5, "sf", "manual")
    assert rowb["measured_outside"] is True and rowb["origin"]["reviewed"] is True and lvt["look"] == {"color": "#00ff00"}
    assert not any(s for s in json.loads(ann.read_text()).get("shapes", []))
    again = _post(client, data, True).json()["committed"]
    assert again["added"] == [] and len(again["skipped"]) == 2
    assert len(json.loads(ann.read_text())["conditions"]) == 2


def test_the_route_refuses_a_non_markups_file_in_words(project):
    client, _ = project
    r = _post(client, b"Item,Unit,Price\nA,SF,1.00\n", False)
    assert r.status_code == 422 and "Markups List" in r.json()["detail"]


def test_quantity_is_listed_per_page_label_and_sums_to_the_total():
    data = make([row("LVT", page="A101", area="100.10 sf"), row("LVT", page="A102", area="50.25 sf"),
                 row("LVT", page="A101", area="0.01 sf")])
    (c,) = bb.read(data, "m.csv")["conditions"]
    assert c["by_page"] == [{"page": "A101", "quantity": 100.11}, {"page": "A102", "quantity": 50.25}]
    assert c["quantity"] == 150.36


def test_planswift_and_ost_quantity_reports_use_the_same_reader():
    data = ("Name,Qty,Unit\nCarpet Tile,\"1,245.50\",SF\nBase,125.54,LF\nDoors,12,EA\nPaint,10,m2\nOdd,3,bushels\n").encode()
    staged = bb.read(data, "ps.csv")
    got = {(c["subject"], c["unit"]): c["quantity"] for c in staged["conditions"]}
    assert got == {("Carpet Tile", "sf"): 1245.5, ("Base", "lf"): 125.54, ("Doors", "ea"): 12.0, ("Paint", "sf"): 107.64}
    assert [x["subject"] for x in staged["left_out"]] == ["Odd"]


def test_messy_markups_list_tolerates_order_case_missing_columns_and_decimal_commas():
    data = "MEASUREMENT;subject;PAGE LABEL;Area\n;Flooring;A1;\"2.345,67 m²\"\n;Flooring;A2;\"10,50 m²\"\n".encode("utf-16")
    (c,) = bb.read(data, "m.csv")["conditions"]
    assert c["quantity"] == round(2345.67 * 10.7639104167 + 10.5 * 10.7639104167, 2)


def test_existing_conditions_are_never_touched_and_the_import_undoes(project):
    client, tmp = project
    ann = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    ann.parent.mkdir(parents=True)
    mine = {"id": "mine", "finish_tag": "LVT", "trade": "flooring", "buildup": [{"key": "k", "manual_qty": 5}]}
    ann.write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [], "shapes": [],
                               "conditions": [mine]}))
    data = make([row("lvt", area="100 sf"), row("Door D1", count="2")])
    pre = _post(client, data, False).json()
    assert {c["subject"]: c["exists"] for c in pre["conditions"]} == {"lvt": True, "Door D1": False}
    done = _post(client, data, True).json()["committed"]
    assert [a["subject"] for a in done["added"]] == ["Door D1"] and "already has" in done["skipped"][0]["why"]
    conds = json.loads(ann.read_text())["conditions"]
    assert conds[0] == mine and len(conds) == 2
    r = client.delete(f"/api/projects/p1/import/bluebeam-markups/{done['import_id']}")
    assert r.status_code == 200 and len(r.json()["removed"]) == 1
    assert json.loads(ann.read_text())["conditions"] == [mine]
    assert client.delete("/api/projects/p1/import/bluebeam-markups/bbi-none").status_code == 404
    # asked to, a clashing name is added beside it, never over it
    added = client.post("/api/projects/p1/import/bluebeam-markups", files={"file": ("m.csv", data)},
                        data={"commit": "true", "on_conflict": "add"}).json()["committed"]["added"]
    assert sorted(a["subject"] for a in added) == ["Door D1", "lvt (Bluebeam)"]
