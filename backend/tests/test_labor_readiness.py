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
