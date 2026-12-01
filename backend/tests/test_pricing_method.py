"""How a company prices a unit of work (owner 2026-10-20: "installed price should be left to how the company does it in
thier workspace setup preferences"). "separate": material at cost + labor at a rate, each marked up (the default, and
the bid sheet's method). "installed": one installed price per unit that carries labor and material; the scope's labor and
supporting rows are included in it.

Live 2026-10-20, Clinic: a user's installed prices (LVT 4.25/SF, tile 9.50/SF, base 2.25/LF; test values) sat beside
$1.00 placeholder labor lines under a 30% margin and tax, and the bid came out about double the installed sum."""
from decimal import ROUND_HALF_UP, Decimal

import pytest

import pricing
import settings
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, WorksheetModel

STUB = {"source": "stub", "stub": True, "flat": 1.0, "items": {}, "by_role": {}}
QTY = {"LVT-1": 3278.14, "T-4": 91.79, "B-1": 1092.41}
INSTALLED = {"lvt-1": 4.25, "t-4": 9.5, "b-1": 2.25}


def _hand(value):
    """What a contractor writes down: the figure, to the cent, half up."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# each installed line to the cent (3,278.14 × 4.25 = 13,932.095 → 13,932.10), then added: the bid is the printed lines
LINES = {t: _hand(Decimal(str(QTY[t])) * Decimal(str(INSTALLED[t.lower()]))) for t in QTY}
SUM = float(sum(LINES.values()))


def _model(**kw):
    m = WorksheetModel(project_id="p", **kw)
    lines = []
    for tag, labor, support, unit in (("LVT-1", "Luxury Vinyl Tile Labor", "Adhesive", "sf"),
                                      ("T-4", "Tile Labor", "Grout", "sf"),
                                      ("B-1", "Vinyl Base Labor", "Base adhesive", "lf")):
        s = tag.lower()
        lines += [EstimateLine(id=f"{s}-f", scope_item_ref=s, finish_tag=tag, item=tag, role="finish", unit=unit, qty=QTY[tag]),
                  EstimateLine(id=f"{s}-l", scope_item_ref=s, finish_tag=tag, item=labor, role="labor", unit=unit, qty=QTY[tag]),
                  EstimateLine(id=f"{s}-s", scope_item_ref=s, finish_tag=tag, item=support, role="adhesive", unit="gal",
                               qty=None, needs_qty=True)]
    m.estimate_lines = lines
    return m


@pytest.fixture
def company(monkeypatch):
    values = dict(settings.DEFAULTS)
    monkeypatch.setattr(settings, "get_settings", lambda: dict(values))
    return values


def test_the_separate_method_prices_exactly_as_before(company):
    plain = pricing.price_model(_model(), dict(STUB))
    with_installed = pricing.price_model(_model(installed_prices=dict(INSTALLED)), dict(STUB))
    assert plain["pricing_method"] == "separate"
    assert with_installed["totals"] == plain["totals"]          # installed prices are ignored under separate pricing
    assert plain["stub_lines"] == 9


def test_installed_prices_are_the_bid_when_the_company_prices_installed(company):
    company["pricing_method"] = "installed"
    out = pricing.price_model(_model(installed_prices=dict(INSTALLED)), dict(STUB))
    expected = SUM
    assert out["pricing_method"] == "installed"
    assert out["totals"]["bid_total"] == expected and out["totals"]["installed_bid"] == expected
    assert out["totals"]["labor_bid"] == 0 and out["totals"]["tax"] == 0
    assert out["stub_lines"] == 0 and out["totals"]["unpriced"] == 0     # no placeholder badge
    by = {l["id"]: l for l in out["lines"]}
    assert by["lvt-1-f"]["matched_by"] == "installed" and by["lvt-1-f"]["unit_price"] == 4.25
    assert by["lvt-1-l"]["matched_by"] == "installed_included" and by["lvt-1-l"]["extended"] == 0.0
    assert by["lvt-1-s"]["needs_qty"] is False                           # the adhesive is in the installed price


def test_installed_tax_and_margin_follow_the_company_setting(company):
    company.update(pricing_method="installed", installed_tax_pct=6.0, installed_margin_pct=0.0)
    out = pricing.price_model(_model(installed_prices=dict(INSTALLED)), dict(STUB))
    base = sum(LINES.values())
    assert out["totals"]["bid_total"] == float(base + _hand(base * Decimal("0.06"))), "the lines, plus 6% of their sum"
    company.update(installed_tax_pct=0.0, installed_margin_pct=20.0)
    out = pricing.price_model(_model(installed_prices=dict(INSTALLED)), dict(STUB))
    # each line sells at its cost ÷ 0.8, to the cent
    assert out["totals"]["bid_total"] == float(sum(_hand(v / Decimal("0.8")) for v in LINES.values()))


def test_a_project_overrides_the_company_method_and_a_scope_without_an_installed_price_prices_separately(company):
    company["pricing_method"] = "installed"
    own = pricing.price_model(_model(pricing_method="separate", installed_prices=dict(INSTALLED)), dict(STUB))
    assert own["pricing_method"] == "separate" and own["stub_lines"] == 9
    mixed = pricing.price_model(_model(installed_prices={"lvt-1": 4.25}), dict(STUB))
    by = {l["id"]: l for l in mixed["lines"]}
    assert by["lvt-1-f"]["matched_by"] == "installed" and by["t-4-f"]["matched_by"] == "stub"
    assert mixed["stub_lines"] == 6 and mixed["totals"]["installed_cost"] == float(LINES["LVT-1"])


def test_the_edit_targets_set_and_clear_installed_prices_and_the_method():
    m = _model()
    pipeline._dispatch_decision(m, {"target": "installed_price", "fields": {"label": " LVT-1 ", "price": 4.25}})
    assert m.installed_prices == {"lvt-1": 4.25}
    pipeline._dispatch_decision(m, {"target": "installed_price", "fields": {"label": "LVT-1", "price": 0}})
    assert m.installed_prices == {}
    pipeline._dispatch_decision(m, {"target": "pricing_method", "fields": {"value": "installed"}})
    assert m.pricing_method == "installed"
    pipeline._dispatch_decision(m, {"target": "pricing_method", "fields": {"value": "bogus"}})
    assert m.pricing_method == "installed"


def test_an_installed_price_label_is_a_finish_line_label():
    from agent_runtime import protected_actions
    assert protected_actions.price_labels(_model(), "installed_price") == ["lvt-1", "t-4", "b-1"]
    assert "luxury vinyl tile labor" in protected_actions.price_labels(_model(), "labor_override")


def test_the_company_setting_saves_only_a_known_method(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    assert settings.update_settings(pricing_method="installed", installed_tax_pct=6)["pricing_method"] == "installed"
    assert settings.update_settings(pricing_method="bogus")["pricing_method"] == "installed"
    assert settings.get_settings()["installed_tax_pct"] == 6.0


def test_the_proposal_prints_installed_work_at_the_installed_price(company):
    import proposal_export as px
    company["pricing_method"] = "installed"
    m = _model(installed_prices=dict(INSTALLED))
    priced = pricing.price_model(m, dict(STUB))
    ctx = px.build_context(m, {"name": "Sample Clinic"}, {}, priced)
    rows = dict(px._breakdown_rows(ctx["totals"]))
    expected = SUM
    assert rows == {"Installed work (labor and material)": expected}
    assert ctx["labor_lines"] == []
    assert sorted(l["item"] for l in ctx["material_lines"]) == ["B-1 (installed)", "LVT-1 (installed)", "T-4 (installed)"]
    assert round(sum(l["extended"] for l in ctx["material_lines"]), 2) == expected
    assert [l["id"] for l in px.component_sell_lines(priced)].count("lvt-1-f") == 1
