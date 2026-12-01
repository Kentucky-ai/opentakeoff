"""Independent same-tag fixtures must remain separate through real report exports."""
import openpyxl
import pytest

import condition_report as report
from modules.estimator_guide.model import BuildupComponent, EstimateLine, Measure, MeasureBucket, ScopeItem, WorksheetModel


@pytest.fixture
def mixed():
    model = WorksheetModel(project_id="fictional-report", project_name="Synthetic Trade Report")
    for identity, trade, area, floor in [("paint-scope", "paint", 100, "Level 1"),
                                          ("drywall-scope", "drywall", 200, "Level 2")]:
        model.scope_items.append(ScopeItem(id=identity, trade=trade, finish_tag="A-1",
            measure=Measure(area_sf=area), measure_by=[MeasureBucket(floor=floor, area_sf=area)],
            buildup=[BuildupComponent(key="material", item="Shared material", role="finish", unit="sf", basis="area_sf"),
                     BuildupComponent(key="labor", item="Install labor", role="labor", unit="sf", basis="area_sf")]))
    return model


def test_same_tag_conditions_have_only_their_own_material_and_labor(mixed):
    rows = {row["scope_item_ref"]: row for row in report.condition_rows(mixed)}
    assert rows["paint-scope"]["trade"] == "paint"
    assert rows["drywall-scope"]["trade"] == "drywall"
    assert rows["paint-scope"]["area_sf"] == 100
    assert rows["drywall-scope"]["area_sf"] == 200
    assert all(row["material_lines"] == row["labor_lines"] == 1 for row in rows.values())
    lines = report.rows(mixed)
    assert {row["order_qty"] for row in lines if row["scope_item_ref"] == "paint-scope"} == {100}
    assert {row["order_qty"] for row in lines if row["scope_item_ref"] == "drywall-scope"} == {200}


def test_same_item_and_tag_do_not_merge_by_floor(mixed):
    rows = report._by_floor(mixed, ["Level 1", "Level 2"])
    assert len(rows) == 4
    for row in rows:
        if row["scope_item_ref"] == "paint-scope":
            assert row["job"] == 100 and row["qty"] == {"Level 1": 100}
        else:
            assert row["scope_item_ref"] == "drywall-scope"
            assert row["job"] == 200 and row["qty"] == {"Level 2": 200}


def test_ambiguous_legacy_labor_stays_unresolved(mixed, monkeypatch):
    line = EstimateLine(id="legacy-line", finish_tag="A-1", role="labor", item="Legacy labor", unit="sf", needs_qty=True)
    monkeypatch.setattr(report, "_lines", lambda model: [line])
    row = report.rows(mixed)[0]
    assert row["scope_identity"] == "unresolved"
    assert row["order_qty"] is None and not row["assumed"]
    assert row["needs_qty"]
    assert all(row["material_lines"] == row["labor_lines"] == 0 and row["unresolved_lines"] == 1
               for row in report.condition_rows(mixed))


def test_missing_explicit_reference_never_borrows_unique_tag(mixed, monkeypatch):
    mixed.scope_items = mixed.scope_items[:1]
    line = EstimateLine(id="broken-reference", scope_item_ref="removed-scope", finish_tag="A-1",
                        role="labor", item="Labor", unit="sf", needs_qty=True)
    monkeypatch.setattr(report, "_lines", lambda model: [line])
    row = report.rows(mixed)[0]
    assert row["scope_identity"] == "missing_reference" and row["order_qty"] is None
    assert row["scope_item_ref"] == "removed-scope"


def test_real_workbook_exposes_trade_identity_and_preserves_quantities(mixed, tmp_path):
    path = tmp_path / "scope-report.xlsx"
    report.export(mixed, str(path))
    workbook = openpyxl.load_workbook(path)
    for name in ("Lines", "Conditions", "Labor", "By floor"):
        sheet = workbook[name]
        header = [cell.value for cell in sheet[2]]
        trade = header.index("Trade")
        reference = header.index("Scope reference")
        data = list(sheet.iter_rows(min_row=3, values_only=True))
        assert {(row[trade], row[reference]) for row in data} == {
            ("paint", "paint-scope"), ("drywall", "drywall-scope")}
    conditions = workbook["Conditions"]
    header = [cell.value for cell in conditions[2]]
    assert [row[header.index("Material lines")] for row in conditions.iter_rows(min_row=3, values_only=True)] == [1, 1]


def test_chat_estimate_projection_keeps_same_tag_scope_identity(mixed):
    import agent_tools
    from modules.estimator_guide.engines import takeoff
    data = takeoff.run_takeoff(mixed.model_copy(deep=True)).model_dump(mode="json")
    view = agent_tools._view_estimate_lines(data, {})
    assert set(view["by_scope"]) == {"paint-scope", "drywall-scope"}
    assert {row["qty"] for row in view["by_scope"]["paint-scope"]["lines"]} == {100}
    assert {row["qty"] for row in view["by_scope"]["drywall-scope"]["lines"]} == {200}
    assert {row["scope_item_ref"] for row in view["by_finish"]["A-1"]} == {"paint-scope", "drywall-scope"}


def test_buy_list_retains_shared_product_scope_lineage(mixed):
    buys = report.buy_list(mixed)
    assert len(buys) == 1 and buys[0]["order_qty"] == 300
    assert set(buys[0]["scope_item_refs"]) == {"paint-scope", "drywall-scope"}
    assert set(buys[0]["trades"]) == {"paint", "drywall"}


def test_same_label_different_products_or_procurement_stay_separate(mixed, monkeypatch):
    lines = [EstimateLine(id="material-one", scope_item_ref="paint-scope", finish_tag="A-1",
                         item="Board", product_key="board-a", unit="sf", qty=100, base_qty=100),
             EstimateLine(id="material-two", scope_item_ref="drywall-scope", finish_tag="A-1",
                         item="Board", product_key="board-b", unit="sf", qty=200, base_qty=200),
             EstimateLine(id="owner-supply", scope_item_ref="drywall-scope", finish_tag="A-1",
                         item="Board", product_key="board-a", owner_furnished=True, unit="sf", qty=50, base_qty=50)]
    monkeypatch.setattr(report, "_lines", lambda model: lines)
    buys = report.buy_list(mixed)
    assert len(buys) == 3
    assert {row["order_qty"] for row in buys} == {100, 200, 50}
    assert sum(row["owner_furnished"] for row in buys) == 1


def test_real_pricing_and_chat_have_distinct_same_tag_costs(mixed):
    import pricing
    import agent_tools
    from modules.estimator_guide.engines import takeoff
    value = takeoff.run_takeoff(mixed.model_copy(deep=True))
    value.finish_price_overrides = {"shared material": 2}
    value.labor_rate_overrides = {"install labor": 3}
    priced = pricing.price_model(value)
    assert priced["totals"]["by_scope"]["paint-scope"]["cost"] == 500
    assert priced["totals"]["by_scope"]["drywall-scope"]["cost"] == 1000
    assert {line["trade"] for line in priced["lines"]} == {"paint", "drywall"}
    assert agent_tools._view_priced_summary(priced, {})["by_scope"] == priced["totals"]["by_scope"]


def test_bid_and_proposal_contexts_retain_distinct_references(mixed):
    import bidsheet_export
    import pricing
    import proposal_export
    from modules.estimator_guide.engines import takeoff
    value = takeoff.run_takeoff(mixed.model_copy(deep=True))
    priced = pricing.price_model(value)
    assert {row[-1] for row in bidsheet_export.by_room_rows(value)} == {"paint-scope", "drywall-scope"}
    bid_rows = bidsheet_export.build_rows(value, priced, None)
    assert {row["scope_item_ref"] for row in bid_rows if not row.get("section_header")} == {"paint-scope", "drywall-scope"}
    context = proposal_export.build_context(value, {}, {}, priced)
    assert {row["scope_item_ref"] for row in context["conditions"]} == {"paint-scope", "drywall-scope"}
