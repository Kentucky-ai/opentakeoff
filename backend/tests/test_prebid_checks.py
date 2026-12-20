from datetime import date

import bid_gate
import readiness
from modules.estimator_guide.model import WorksheetModel


def _line(**kw):
    return {"item": "Fictional finish", "matched_by": "costbook_ref", "extended": 25, "qty": 1,
            "price_valid_until": "2026-12-17", **kw}


def _checks(*lines, days=180):
    return {c["key"]: c for c in readiness.price_and_overhead_checks(
        {"lines": list(lines)}, today=date(2026, 12, 18), stale_days=days)}


def test_expiry_is_inclusive_and_only_used_prices_count():
    for row in [_line(price_valid_until="2026-12-18"), _line(price_valid_until="bad"), _line(matched_by="override"),
                _line(extended=None), _line(qty=0), _line(by_owner=True), _line(by_others=True), _line(unassigned=True)]:
        assert _checks(row) == {}
    old = _checks(_line(price_as_of="2025-01-01"))
    assert list(old) == ["expired_prices"]
    assert old["expired_prices"]["status"] == "block"
    assert "Fictional finish" in old["expired_prices"]["detail"]


def test_age_threshold_and_quote_date():
    row = _line(price_valid_until="", price_as_of="2026-12-08")
    assert _checks(row, days=10) == {}
    assert _checks(row, days=9)["stale_prices"]["status"] == "warn"


def test_trade_check_is_advisory_and_separate_by_trade():
    def work(trade, item):
        return _line(trade=trade, item=item, cost_category="labor", price_valid_until="")
    lines = [work("flooring", "Install floor"), work("hvac", "Mobilization, supervision and cleanup")]
    result = _checks(*lines)["overhead_review"]
    assert result["status"] == "warn" and "flooring" in result["detail"].lower()
    assert "hvac" not in result["detail"].lower()
    assert not _checks(work("flooring", "Mobilization, supervision and cleanup"))
    assert not _checks(_line(trade="flooring", cost_category="material", price_valid_until=""))


def test_expired_quote_reaches_client_document_gate():
    model = WorksheetModel(project_id="p")
    result = readiness.compute(model, pricing={"lines": [_line(price_valid_until="2001-01-01")]})
    gate = bid_gate.evaluate(readiness=result, ctx={"issues": []})
    assert any(c["key"] == "expired_prices" for c in gate["blockers"])
    assert not gate["client_ready"]


def test_effective_library_rate_carries_only_dates():
    from types import SimpleNamespace
    from price_sources import _referenced_price

    line = SimpleNamespace(unit="sf")
    item = {"unit": "sf", "unit_cost": 1, "source": {"as_of": "2026-11-20", "valid_until": "2026-12-15",
                                                      "file": "private-document"}}
    _, _, info = _referenced_price(line, item, {}, "costbook_ref")
    assert info == {"price_as_of": "2026-11-20", "price_valid_until": "2026-12-15"}
    for invalid in (None, "legacy"):
        assert _referenced_price(line, dict(item, source=invalid), {}, "costbook_ref")[2] == {}
