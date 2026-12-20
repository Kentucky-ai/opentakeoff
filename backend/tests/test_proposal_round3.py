"""The client proposal says how its quantities relate (e2e round 3, 2026-10-31).

The reviewer's roofing + electrical proposal printed TPO "4,043.00 sf" under Materials while Materials & Quantities
printed "3,675 SF", with no word on waste; R-110 (a line added from the library) was priced in Labor and Materials but
missing from the measured-quantities schedule; the scope sentence ended "… and 2 other items"; and Overhead printed no
rate while Profit (5%) and Sales tax (6%) did. These tests pin the fixes. Fictional data only.
"""
import html as _html
import re

import pricing as pricing_mod
import proposal_export as px
from modules.estimator_guide.model import EstimateAddon, EstimateLine, Measure, ScopeItem, WorksheetModel
from test_proposal_reconciliation import PRICING, _check_percents, _sections

RECORD = {"name": "Set E (fictional)", "gc": "Example Builders GC",
          "work_packages": [{"id": "roofing", "trade": "roofing", "label": "Roofing"},
                            {"id": "electrical", "trade": "electrical", "label": "Electrical"}]}


def _model(overhead=10.0, profit=5.0):
    m = WorksheetModel(project_id="r3-proposal")
    m.scope_items = [
        ScopeItem(id="r100", finish_tag="R-100", trade="roofing", measure=Measure(area_sf=3675.45)),
        ScopeItem(id="r120", finish_tag="R-120", trade="roofing", measure=Measure(perimeter_lf=256.06)),
        ScopeItem(id="e100", finish_tag="E-100", trade="electrical", measure=Measure(count=6)),
        ScopeItem(id="e200", finish_tag="E-200", trade="electrical", measure=Measure(perimeter_lf=96.87)),
    ]
    m.estimate_lines = [
        # the TPO is bought with 10% waste: 3,675.45 sf measured → 4,043.00 sf
        EstimateLine(id="L1", item="Fictional TPO membrane 60 mil", role="finish", unit="sf", qty=4043.0, base_qty=3675.45,
                     waste_pct=0.10, finish_tag="R-100", scope_item_ref="r100"),
        EstimateLine(id="L2", item="Fictional TPO membrane 60 mil", role="labor", unit="sf", qty=3675.45, finish_tag="R-100", scope_item_ref="r100"),
        EstimateLine(id="L3", item="Fictional metal coping cap", role="finish", unit="lf", qty=268.86, base_qty=256.06,
                     waste_pct=0.05, finish_tag="R-120", scope_item_ref="r120"),
        EstimateLine(id="L4", item="Fictional metal coping cap", role="labor", unit="lf", qty=256.06, finish_tag="R-120", scope_item_ref="r120"),
        EstimateLine(id="L5", item="Fictional duplex receptacle 20A", role="finish", unit="ea", qty=6, finish_tag="E-100", scope_item_ref="e100"),
        EstimateLine(id="L6", item="Fictional duplex receptacle 20A", role="labor", unit="ea", qty=6, finish_tag="E-100", scope_item_ref="e100"),
        EstimateLine(id="L7", item="Fictional EMT conduit 3/4in", role="finish", unit="lf", qty=101.71, finish_tag="E-200", scope_item_ref="e200"),
        EstimateLine(id="L8", item="Fictional EMT conduit 3/4in", role="labor", unit="lf", qty=96.87, finish_tag="E-200", scope_item_ref="e200"),
    ]
    # R-110: a line added from the library in the estimate (no condition on the canvas), with its waste and labor
    m.addons = [EstimateAddon(id="polyiso", code="R-110", name="Fictional polyiso insulation 2in", qty=3675.45, unit="sf",
                              unit_cost=1.20, waste_pct=0.05, with_labor=True, labor_unit_cost=0.45, section="material",
                              work_package_id="roofing")]
    m.finish_price_overrides = {"fictional tpo membrane 60 mil": 1.85, "fictional metal coping cap": 9.50,
                                "fictional duplex receptacle 20a": 4.10, "fictional emt conduit 3/4in": 1.35}
    m.labor_rate_overrides = {"fictional tpo membrane 60 mil": 1.10, "fictional metal coping cap": 6.25,
                              "fictional duplex receptacle 20a": 31.50, "fictional emt conduit 3/4in": 4.20}
    m.labor_margin_pct, m.material_margin_pct, m.tax_rate_pct = 30.0, 30.0, 6.0
    m.overhead_pct, m.profit_pct, m.contingency_pct, m.bond_pct = overhead, profit, 0.0, 0.0
    return m


def _ctx(**kw):
    model = _model(**kw)
    priced = pricing_mod.price_model(model, PRICING)
    return priced, px.build_context(model, RECORD, {}, priced)


def _schedule(html):
    """Materials & Quantities rows: [[cell texts]]."""
    table = html.split("Measured quantities (before waste)")[1].split("</table>")[0]
    return [[_html.unescape(re.sub(r"<[^>]+>", " ", c)).split() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)]


def test_a_material_bought_with_waste_says_what_it_was_measured_at():
    _, ctx = _ctx()
    fields = px.template_fields(px.as_internal(ctx))   # the Internal draft: its schedule and lines keep the tags
    materials = _sections(fields["itemized_table"].html)["Materials"]
    tpo = next(r for r in materials if r[0].startswith("Fictional TPO"))
    assert "3,675.45 sf measured + 10% waste" in tpo[0] and tpo[2] == "4,043.00", tpo
    coping = next(r for r in materials if r[0].startswith("Fictional metal coping"))
    assert "256.06 lf measured + 5% waste" in coping[0], coping
    polyiso = next(r for r in materials if r[0].startswith("Fictional polyiso"))
    assert "3,675.45 sf measured + 5% waste" in polyiso[0] and polyiso[2] == "3,859.22", polyiso
    # a line bought without waste says nothing extra
    assert not any("waste" in r[0] for r in materials if r[0].startswith(("Fictional duplex", "Fictional EMT")))
    # the schedule prints the same measured figure, to the hundredth, and says it is before waste
    rows = {r[0][0]: " ".join(r[-1]) for r in _schedule(fields["materials_table"].html)}
    assert rows["R-100"] == "3,675.45 SF" and rows["R-120"] == "256.06 LF"
    assert "Measured quantities (before waste)" in fields["materials_table"].html
    assert "(3,675.45 sf measured + 10% waste)" in fields["itemized_table"].text


def test_every_priced_item_has_its_measured_quantity_on_the_schedule():
    _, ctx = _ctx()
    fields = px.template_fields(px.as_internal(ctx))   # the Internal draft: its schedule and lines keep the tags
    schedule = _schedule(fields["materials_table"].html)
    tags = {r[0][0] for r in schedule}
    sections = _sections(fields["itemized_table"].html)
    priced_tags = {r[1] for rows in sections.values() for r in rows if len(r) >= 5 and r[1]}
    assert "R-110" in priced_tags and priced_tags <= tags, (priced_tags, tags)
    polyiso = next(r for r in schedule if r[0][0] == "R-110")
    assert " ".join(polyiso[0][1:]) == "Fictional polyiso insulation 2in" and " ".join(polyiso[-1]) == "3,675.45 SF"
    assert " ".join(polyiso[1]) == "Roofing"
    assert "- R-110 Fictional polyiso insulation 2in Roofing — 3,675.45 SF" in fields["materials_table"].text


def test_the_scope_sentence_names_every_item_by_trade_never_n_other_items():
    priced, ctx = _ctx()
    line = ctx["scope_line"]
    assert "other item" not in line
    for name in ("Fictional TPO membrane 60 mil", "Fictional metal coping cap", "Fictional polyiso insulation 2in",
                 "Fictional duplex receptacle 20A", "Fictional EMT conduit 3/4in"):
        assert line.count(name) == 1, (name, line)
    roofing, electrical = line.split("; ")
    assert "polyiso" in roofing and "TPO" in roofing and "receptacle" in electrical and "EMT" in electrical
    sentence = re.search(r"Roofing[^<]*Quantities per the plans", px.render_html(ctx)).group(0)
    assert sentence.lower().count("roofing") == 1 and sentence.lower().count("electrical") == 1, sentence


def test_no_markup_prints_a_percent_and_the_tax_rate_checks():
    priced, ctx = _ctx(overhead=10.0, profit=5.0)
    assert px.MARKUP_PERCENTS is False
    rows = px._breakdown_rows(ctx["totals"])
    labels = [k for k, _ in rows]
    assert "Overhead" in labels and "Profit" in labels, labels
    assert not any(re.match(r"(Overhead|Profit|Contingency|Bond|Other markups) \(", k) for k in labels), labels
    assert "Sales tax (6% of materials)" in labels
    _check_percents(rows)
    assert sum(round(v * 100) for _, v in rows) == round(ctx["totals"]["bid_total"] * 100)
    # the page and the proposal total print the same rows
    html = px.render_html(ctx)
    assert "Profit (" not in html and "Overhead (" not in html
