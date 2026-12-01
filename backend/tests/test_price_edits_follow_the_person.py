import pytest
"""Prices are the person's to set; told to change one, the assistant does exactly that (owner 2026-10-22).

"Change the carpet labor to $2.10/SY": every condition's labor row is named "Install labor", so the change is scoped to the
carpet finishes (fields.finish_tags), the SY price is converted to the lines' SF on the server, and the approval card
shows each line from -> to and the estimate total before -> after. Fictional fixture, demo-scale numbers.
"""
import pricing
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine
from test_agent_approvals import env  # noqa: F401 - fixture

CARPET = ["CPT-302", "CPT-420", "CPT-421"]
ASK = {"target": "labor_override",
       "fields": {"label": "Install labor", "rate": 2.10, "unit": "SY", "finish_tags": CARPET}}


def _lines(pid):
    model = pipeline.load_model(pid)
    qty = {"CPT-302": 209.23, "CPT-420": 658.18, "CPT-421": 149.98, "T-501": 1574.71}
    model.estimate_lines = [EstimateLine(id=f"EL-{i}", scope_item_ref="keep", finish_tag=tag, item="Install labor",
                                         role="labor", unit="sf", qty=q) for i, (tag, q) in enumerate(qty.items())]
    model.labor_rate_overrides = {"install labor": 1.00}            # every finish's labor at $1.00/SF to start
    pipeline.save_model(pid, model)


def test_price_units_convert_and_a_finish_scoped_key_names_one_finish():
    assert round(pricing.convert_rate(2.10, "SY", "sf"), 4) == 0.2333
    assert pricing.convert_rate(3.0, "ft", "LF") == 3.0
    assert pricing.convert_rate(2.0, "sf", "ea") is None
    assert pricing.scoped_price_key("CPT-420", "Install  Labor") == "cpt-420 :: install labor"


def test_the_carpet_labor_change_the_person_asked_for_lands_on_the_carpet_rows_only(env):  # noqa: F811
    user, agent, pid = env
    _lines(pid)
    path = f"/api/projects/{pid}/edit"
    first = agent.post(path, json=ASK)
    assert first.status_code == 409, first.text
    record = first.json()["detail"]["approval"]
    card = record.get("preview") or record.get("view") or {}
    assert card["math"] == "$2.1/SY = $0.2333/SF"
    assert sorted(r["finish_tag"] for r in card["rows"]) == CARPET
    # the rate is kept at full precision ($2.10/SY = $0.23333…/SF); only the words print it to 4 places
    assert all(r["from"] == 1.0 and r["to"] == pytest.approx(2.1 / 9, abs=1e-9) for r in card["rows"])
    assert card["total_delta"] < 0 and card["total_after"] < card["total_before"]
    user.post(f"/api/projects/{pid}/agent-approvals/{record['approval_id']}/decision",
              json={"approve": True}).raise_for_status()
    agent.post(path, json={**ASK, "approval_id": record["approval_id"]}).raise_for_status()
    model = pipeline.load_model(pid)
    scoped = {k: v for k, v in model.labor_rate_overrides.items() if "::" in k}
    assert sorted(scoped) == ["cpt-302 :: install labor", "cpt-420 :: install labor", "cpt-421 :: install labor"]
    assert all(v == pytest.approx(2.1 / 9, abs=1e-9) for v in scoped.values())          # $2.10/SY kept whole, never $0.2333
    assert model.labor_rate_overrides["install labor"] == 1.00        # tile and the rest keep their rate


def test_a_finish_no_line_prices_for_is_refused_before_any_card(env):  # noqa: F811
    user, agent, pid = env
    _lines(pid)
    wrong = agent.post(f"/api/projects/{pid}/edit",
                       json={**ASK, "fields": {**ASK["fields"], "finish_tags": ["CPT-302", "CPT-999"]}})
    assert wrong.status_code == 422 and wrong.json()["detail"]["code"] == "unknown_finish_tag"
    assert "CPT-999" in wrong.json()["detail"]["message"]
