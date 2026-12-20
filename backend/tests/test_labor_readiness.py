"""Readiness says when labor carries no cost and offers the setup labor rate in one click; it never applies it by itself
(QA 2026-11-30: "Labor $0 on every line" while Setup › Labor held a $58.50/hr blended rate; founder: don't auto-apply)."""
import costbook
import readiness
from tests.test_estimate_workbench_b import client  # noqa: F401 - the p1 project fixture (an LVT floor, its labor line unpriced)


def _labor_check(client):
    r = client.get("/api/projects/p1/readiness").json()
    return next((c for c in r["checks"] if c["key"] == "labor_unpriced"), None)


def test_setup_rate_is_the_blended_rate_or_the_only_class():
    assert readiness.setup_labor_rate({"labor_classes": {}}) is None
    one = {"labor_classes": {"a": {"id": "a", "name": "Journeyman", "base_wage": 50, "burden_pct": 20, "fringe": 2, "overtime_multiplier": 1}}}
    assert readiness.setup_labor_rate(one) == {"id": "a", "name": "Journeyman", "rate": 62.0}
    two = {"labor_classes": {**one["labor_classes"], "b": {"id": "b", "name": "Apprentice", "base_wage": 30}}}
    assert readiness.setup_labor_rate(two) is None, "several classes and no blended rate: no guess"
    two["labor_classes"]["c"] = {"id": "c", "name": "Blended labor rate", "base_wage": 58.5}
    assert readiness.setup_labor_rate(two)["rate"] == 58.5


def test_labor_not_priced_warns_and_offers_the_setup_rate_without_applying_it(client):
    costbook.put("labor_classes", "blend", {"name": "Blended labor rate", "base_wage": 58.5, "burden_pct": 0, "fringe": 0})
    costbook.put("items", "lvtl", {"name": "Luxury Vinyl Tile Labor", "category": "labor", "unit": "sf", "hours_per_unit": 0.04})
    before = client.get("/api/projects/p1/priced-estimate").json()
    check = _labor_check(client)
    assert check and check["status"] == "warn" and check["detail"].startswith("Labor not priced on 1 line")
    action = check["action"]
    assert action["kind"] == "use_setup_labor_rate" and action["rate"] == 58.5
    assert action["label"] == "Use your setup labor rate ($58.50/hr)"
    assert action["edits"] == [{"label": "luxury vinyl tile labor", "finish_tags": ["LVT-1"], "unit": "sf", "rate": 2.34,
                                "hours_per_unit": 0.04, "line": "EL-0001"}]
    # nothing was applied: the estimate is as it was
    assert client.get("/api/projects/p1/priced-estimate").json()["totals"] == before["totals"]
    # the client-document gate carries it as a warning, with the action, and it does not block
    gate = client.get("/api/projects/p1/client-readiness").json()
    item = next(w for w in gate["warnings"] if w["key"] == "labor_unpriced")
    assert item["action"]["kind"] == "use_setup_labor_rate"
    assert all(b["key"] != "labor_unpriced" for b in gate["blockers"])
    # the one click: the offered edits, through the ordinary labor-rate edit
    for e in action["edits"]:
        r = client.post("/api/projects/p1/edit", json={"target": "labor_override",
                                                         "fields": {"label": e["label"], "finish_tags": e["finish_tags"], "rate": e["rate"], "unit": e["unit"]}})
        assert r.status_code == 200, r.text
    line = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["role"] == "labor")
    assert line["extended"] == 234.0 and line["matched_by"] == "override"
    assert _labor_check(client) is None


def test_without_a_setup_rate_it_says_where_to_set_one(client):
    check = _labor_check(client)
    assert check and "action" not in check and "Setup › Labor" in check["detail"]


def test_a_typed_zero_is_the_persons_price(client):
    r = client.post("/api/projects/p1/edit", json={"target": "labor_override",
                                                     "fields": {"label": "luxury vinyl tile labor", "rate": 0, "zero_ok": True}})
    assert r.status_code == 200, r.text
    assert _labor_check(client) is None


def test_each_line_carries_its_hours_for_the_offer_on_the_line(client):
    """The estimate line itself offers the rate wherever a labor line has hours and no rate, not only on a price book's
    labor twin (final walk 2026-12-15): the check names each such line's hours, with a setup rate to offer or without."""
    costbook.put("items", "lvtl", {"name": "Luxury Vinyl Tile Labor", "category": "labor", "unit": "sf", "hours_per_unit": 0.04})
    check = _labor_check(client)
    assert "action" not in check, "no setup rate: nothing to apply"
    assert check["hours"] == [{"line": "EL-0001", "hours_per_unit": 0.04, "unit": "sf"}]
    costbook.put("labor_classes", "blend", {"name": "Blended labor rate", "base_wage": 58.5, "burden_pct": 0, "fringe": 0})
    before = client.get("/api/projects/p1/priced-estimate").json()["totals"]
    check = _labor_check(client)
    assert check["hours"] == [{"line": "EL-0001", "hours_per_unit": 0.04, "unit": "sf"}]
    assert [e["line"] for e in check["action"]["edits"]] == ["EL-0001"]
    gate = client.get("/api/projects/p1/client-readiness").json()
    item = next(w for w in gate["warnings"] if w["key"] == "labor_unpriced")
    assert item["hours"] == check["hours"], "the gate item the estimate reads carries them too"
    assert client.get("/api/projects/p1/priced-estimate").json()["totals"] == before, "offered, never applied"


def test_a_line_with_no_hours_is_not_offered_a_rate(client):
    check = _labor_check(client)
    assert check and "hours" not in check


def test_a_labor_line_typed_on_the_estimate_is_offered_its_own_rate(client):
    """A labor line added on the estimate in hours with no rate (an add-on): offered on the line too, and the offer's
    edit sets that line's own rate (a project labor rate by label never priced an add-on: the click changed nothing)."""
    r = client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "ln-fx1",
                                                     "fields": {"name": "Installer hours", "qty": 10, "unit": "hr", "section": "labor"}})
    assert r.status_code == 200, r.text
    costbook.put("labor_classes", "blend", {"name": "Blended labor rate", "base_wage": 58.5, "burden_pct": 0, "fringe": 0})
    check = _labor_check(client)
    edit = next(e for e in check["action"]["edits"] if e["line"] == "ADD-ln-fx1")
    assert edit["addon_id"] == "ln-fx1" and edit["addon_part"] == "item" and edit["rate"] == 58.5
    assert {"line": "ADD-ln-fx1", "hours_per_unit": 1.0, "unit": "hr"} in check["hours"]
    line = lambda: next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["id"] == "ADD-ln-fx1")
    assert line()["extended"] is None, "offered, never applied by itself"
    # the click (ReadinessPanel SetupLaborRateButton): the add-on's own rate
    r = client.post("/api/projects/p1/edit", json={"target": "addon_update", "id": "ln-fx1", "fields": {"unit_cost": edit["rate"]}})
    assert r.status_code == 200, r.text
    assert line()["extended"] == 585.0
    assert all(e["line"] != "ADD-ln-fx1" for e in (_labor_check(client) or {}).get("action", {}).get("edits", []))
    # Undo: the rate cleared again
    r = client.post("/api/projects/p1/edit", json={"target": "addon_update", "id": "ln-fx1", "fields": {"unit_cost": None}})
    assert r.status_code == 200 and line()["extended"] is None


def test_worker_rates_with_no_blended_rate_are_offered_to_choose_from(client):
    """QA 2026-12-15: a line read "No company labor rate yet · Set your labor rate" although the company had worker rates
    ($29-$66/hr) and only no blended rate. The check offers their average (how it is figured is said) and each worker's
    rate, with each line's edit to price; nothing is applied by itself (founder rule)."""
    costbook.put("items", "lvtl", {"name": "Luxury Vinyl Tile Labor", "category": "labor", "unit": "sf", "hours_per_unit": 0.04})
    costbook.put("labor_classes", "app", {"name": "Apprentice", "base_wage": 29, "burden_pct": 0, "fringe": 0})
    costbook.put("labor_classes", "jm", {"name": "Journeyman", "base_wage": 47, "burden_pct": 0, "fringe": 0})
    costbook.put("labor_classes", "fm", {"name": "Foreman", "base_wage": 55, "burden_pct": 20, "fringe": 0})
    before = client.get("/api/projects/p1/priced-estimate").json()["totals"]
    check = _labor_check(client)
    assert "action" not in check, "no single setup rate: no guess"
    choose = check["choose"]
    assert choose["blended"] == {"rate": 47.33, "n": 3, "low": 29.0, "high": 66.0}
    assert [(w["id"], w["rate"]) for w in choose["workers"]] == [("app", 29.0), ("jm", 47.0), ("fm", 66.0)]
    assert choose["edits"] == [{"label": "luxury vinyl tile labor", "finish_tags": ["LVT-1"], "unit": "sf",
                                "hours_per_unit": 0.04, "line": "EL-0001"}], "priced by the pick, so no rate yet"
    assert "3 worker rates ($29.00-$66.00/hr)" in check["detail"] and "average ($47.33/hr)" in check["detail"]
    assert "Setup › Labor" not in check["detail"]
    gate = client.get("/api/projects/p1/client-readiness").json()
    assert next(w for w in gate["warnings"] if w["key"] == "labor_unpriced")["choose"] == choose, "the estimate reads the gate"
    assert client.get("/api/projects/p1/priced-estimate").json()["totals"] == before, "offered, never applied"
    # the Library carries them too (the labor twin's own offer)
    assert costbook.summary()["labor_rate_choices"]["blended"]["rate"] == 47.33
    # a blended rate saved in Setup is the setup rate again: no choice offered
    costbook.put("labor_classes", "blend", {"name": "Blended labor rate", "base_wage": 50, "burden_pct": 0, "fringe": 0})
    check = _labor_check(client)
    assert "choose" not in check and check["action"]["rate"] == 50
    assert readiness.worker_labor_rates() is None
