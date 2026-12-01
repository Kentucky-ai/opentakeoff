"""Stage 4 → shadow checks → existing assembly/commit/frozen bid authority."""
import copy

import costbook
from conftest import put_ann
from legacy_spreadsheet_fixtures import ods
from test_assembly_library import client, sample
from modules.estimator_guide import pipeline


def test_legacy_import_typed_assembly_and_frozen_bid(client, monkeypatch):
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "1")
    monkeypatch.setenv("OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS", "1")
    monkeypatch.setenv("OTP_MULTI_REPLICA", "0")
    payload = ods([("Costs", [["Name", "Unit", "Price"], ["Fictional paint", "gal", 12.5]])])
    preview = costbook.preview("items", payload, "fictional.ods")
    costbook.commit(preview["preview_id"])
    assert costbook.load()["items"]["paint"]["unit_cost"] == 12.5

    proposed = sample()
    proposed["components"][0]["formula_dimension"] = "area"
    proposed["parameter_metadata"] = {"height_ft": dict(dimension="length", unit="ft", origin="user")}
    for expression in ("perimeter_lf + height_ft", "perimeter_lf * height_ft * height_ft"):
        invalid = copy.deepcopy(proposed)
        invalid["components"][0]["qty_formula"] = expression
        response = client.post("/api/library/templates/assembly", json=invalid)
        assert response.status_code == 422  # Existing authority refuses; shadow does not decide.

    response = client.post("/api/library/templates/assembly", json=proposed)
    assert response.status_code == 200, response.text
    template = response.json()
    ann = {"conditions": [dict(id="c", finish_tag="P-1", trade=template["trade"],
        measure_kind=template["measure_kind"], params=template["params"],
        parameter_metadata=template["parameter_metadata"], buildup=template["components"])],
        "shapes": [dict(id="s", condition_id="c", measure_role="linear", computed={"perimeter_lf": 20})]}
    assert put_ann(client, ann).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    model = pipeline.load_model("p1")
    assert model.estimate_lines[0].base_qty == 160 and model.estimate_lines[0].qty == 2
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    frozen = client.post("/api/projects/p1/priced-estimate").json()
    assert frozen["totals"]["bid_total"] == 25
    stored = pipeline.model_bytes("p1")
    costbook.put("items", "paint", {"name": "Fictional paint", "unit": "gal", "unit_cost": 999})
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "0")
    assert client.post("/api/projects/p1/priced-estimate").json() == frozen
    assert pipeline.model_bytes("p1") == stored
