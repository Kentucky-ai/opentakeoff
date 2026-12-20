"""Every number on the client proposal reconciles (fix round F1 after the 2026-10-31 end-to-end review).

The reviewer's roofing + electrical bid printed lines whose unit price × quantity did not give the printed amount
(TPO 5,661.15 sf × $2.70 = $15,285.11 beside a printed $15,260.84; E-100 5 × $5.97 = $29.85 beside $29.87; E-200
101.71 × $1.97 = $200.37 beside $200.08), "Materials (incl. 2% materials handling)" for the GC to read, the company's
inclusions never printed, a scope sentence that repeated itself, "—" header rows although the plans state the address,
and two date formats. These tests pin the fixes: printed qty × printed unit = printed extended, the printed breakdown
adds up to the printed bid, the itemized lines add up to their breakdown rows, and the document speaks the GC's words.
"""
import html as _html
import re
from decimal import ROUND_HALF_UP, Decimal

import pytest

import bid_gate
import pricing as pricing_mod
import proposal_export as px
from modules.estimator_guide.model import EstimateAddon, EstimateLine, Measure, ScopeItem, WorksheetModel

PRICING = {"source": "test-feed", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}


def _e2e_model():
    """The reviewer's bid, rebuilt: R-100 TPO roofing, E-100 receptacles, E-200 EMT conduit, each with its labor."""
    m = WorksheetModel(project_id="f1-reconcile")
    m.scope_items = [
        ScopeItem(id="r100", finish_tag="R-100", trade="roofing", measure=Measure(area_sf=5146.5)),
        ScopeItem(id="e100", finish_tag="E-100", trade="electrical", measure=Measure(count=5)),
        ScopeItem(id="e200", finish_tag="E-200", trade="electrical", measure=Measure(perimeter_lf=96.87)),
    ]
    m.estimate_lines = [
        EstimateLine(id="L1", item="Fictional TPO membrane 60 mil", role="finish", unit="sf", qty=5661.15, finish_tag="R-100", scope_item_ref="r100"),
        EstimateLine(id="L2", item="Fictional TPO membrane 60 mil", role="labor", unit="sf", qty=5146.5, finish_tag="R-100", scope_item_ref="r100"),
        EstimateLine(id="L3", item="Fictional duplex receptacle 20A", role="finish", unit="ea", qty=5, finish_tag="E-100", scope_item_ref="e100"),
        EstimateLine(id="L4", item="Fictional duplex receptacle 20A", role="labor", unit="ea", qty=5, finish_tag="E-100", scope_item_ref="e100"),
        EstimateLine(id="L5", item="Fictional EMT conduit 3/4in", role="finish", unit="lf", qty=101.71, finish_tag="E-200", scope_item_ref="e200"),
        EstimateLine(id="L6", item="Fictional EMT conduit 3/4in", role="labor", unit="lf", qty=96.87, finish_tag="E-200", scope_item_ref="e200"),
    ]
    m.finish_price_overrides = {"fictional tpo membrane 60 mil": 1.85, "fictional duplex receptacle 20a": 4.10,
                                "fictional emt conduit 3/4in": 1.35}
    m.labor_rate_overrides = {"fictional tpo membrane 60 mil": 1.10, "fictional duplex receptacle 20a": 31.50,
                              "fictional emt conduit 3/4in": 4.20}
    m.freight_rate_pct, m.labor_margin_pct, m.material_margin_pct, m.tax_rate_pct = 2.0, 30.0, 30.0, 6.0
    m.overhead_pct = m.contingency_pct = m.bond_pct = m.profit_pct = 0.0
    return m


def _cents(text):
    return round(float(text.replace("\u2212", "-").replace("$", "").replace(",", "")) * 100)


def _sections(html):
    """{section heading: [[cell texts] per body row]} of the itemized block."""
    out = {}
    for head, table in re.findall(r"<h2>([^<]*)</h2><table>(.*?)</table>", html, re.S):
        body = table.split("</thead>")[-1]
        out[_html.unescape(head)] = [[_html.unescape(re.sub(r"<[^>]+>", "", c)) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
                                     for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)]
    return out


def _times(qty, unit):
    """What a reader computes: printed quantity × printed unit price, to the cent."""
    product = Decimal(qty.replace(",", "")) * Decimal(unit.replace("$", "").replace(",", ""))
    return int((product.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100))


def _check_percents(rows):
    """Every "(x%)" / "(x% of …)" label on the breakdown is that percent of printed figures, to the cent."""
    amounts = dict(rows)
    for i, (label, amount) in enumerate(rows):
        m = re.search(r"\((\d+(?:\.\d+)?)%(?: of (.+))?\)$", label)
        if not m:
            continue
        pct, of = Decimal(m.group(1)), m.group(2)
        if of is None:
            base = sum(Decimal(str(v)) for _, v in rows[:i])
        elif of.startswith("$"):
            base = Decimal(of.replace("$", "").replace(",", ""))
        else:
            names = [w.strip() for w in re.split(r",| and ", of) if w.strip()]
            base = sum(Decimal(str(amounts[n[:1].upper() + n[1:]])) for n in names)
        expect = (pct / 100 * base.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        assert expect == Decimal(str(amount)).quantize(Decimal("0.01")), (label, amount, base)


@pytest.fixture()
def e2e():
    model = _e2e_model()
    priced = pricing_mod.price_model(model, PRICING)
    ctx = px.build_context(model, {"name": "Set E", "gc": "Example Builders GC"},
                           {"standard_inclusions": ["Roof membrane and flashings per the plans", "Clean-up of our debris"]}, priced)
    return model, priced, ctx


def test_the_reviewers_lines_are_priced_as_on_screen(e2e):
    _, priced, _ = e2e
    by = {(l["item"], l["role"]): l for l in priced["lines"]}
    assert by[("Fictional TPO membrane 60 mil", "finish")]["extended"] == 10473.13
    assert by[("Fictional TPO membrane 60 mil", "labor")]["extended"] == 5661.15
    assert by[("Fictional EMT conduit 3/4in", "labor")]["extended"] == 406.85


def test_unit_prices_print_to_the_cent_and_two_or_four_decimals_never_more():
    assert px._unit_round(2.695714) == 2.7 and px._unit_text(px._unit_round(2.695714)) == "$2.70"
    assert px._unit_round(0.071249) == 0.0712 and px._unit_text(0.0712) == "$0.0712"
    assert px._unit_round(-41.5 / 7) == -5.93


def _no_long_money(html):
    """No money of a dollar or more with more than two decimals, none below a dollar with more than four."""
    assert not re.search(r"\$[1-9][\d,]*\.\d{5,}", html), re.findall(r"\$[1-9][\d,]*\.\d{5,}", html)    # at most four decimals
    assert not re.search(r"\$0\.\d{5,}", html)


@pytest.mark.parametrize("unit_prices", [False, True])
def test_every_itemized_section_adds_up_to_its_breakdown_row(e2e, unit_prices):
    """The default prints each line's quantity and amount; with unit prices each one prints to the cent, the amount is
    the printed quantity × the printed unit price, and the cents that moves are one visible line per section."""
    _, _, ctx = e2e
    t = ctx["totals"]
    rows = px._breakdown_rows(t)
    assert sum(round(v * 100) for _, v in rows) == round(t["bid_total"] * 100), "the breakdown adds up to the bid"
    fields = px.template_fields(ctx, unit_prices=unit_prices)
    sections = _sections(fields["itemized_table"].html)
    assert list(sections) == ["Labor", "Materials"]
    rounding = 0
    for name, body in sections.items():
        assert body, "the section prints its lines"
        total = 0
        for cells in body:
            total += _cents(cells[-1])
            if cells[0].startswith(px.UNIT_ROUNDING_LABEL):
                rounding += 1
                continue
            if unit_prices:
                qty, unit = cells[-4], cells[-2]
                assert re.fullmatch(r"\$\d[\d,]*\.\d{2,4}", unit), unit     # 2 to 4 decimals: the fewest that reproduce the amount
                assert _times(qty, unit) == _cents(cells[-1]), (name, cells)
            else:
                # item, qty, unit, amount: the client copy has no tag column (tester 2026-12-15; the Internal draft keeps it)
                assert len(cells) == 4 and not any(c.startswith("$") for c in cells[:-1]), cells
        assert total == round(dict(rows)[name] * 100), name
    if unit_prices:
        assert rounding, "this bid's unit prices round, and the rounding prints as its own line"
    _no_long_money(fields["itemized_table"].html)
    _no_long_money(px.render_html({**ctx, "record_layout": {"detail": "itemized_units" if unit_prices else "itemized"}}))


def test_the_unit_price_level_is_a_proposal_option(e2e):
    _, _, ctx = e2e
    assert "Unit price" not in px.render_html(ctx), "the default client proposal prints line amounts only"
    html = px.render_html({**ctx, "record_layout": {"detail": "itemized_units"}})
    assert "Unit price" in html and px.UNIT_ROUNDING_LABEL in html
    assert "itemized_units" in px.DETAIL_LEVELS and px.clean_layout({"detail": "itemized_units"})["detail"] == "itemized_units"


def test_the_gc_never_reads_internal_markup_names(e2e):
    _, _, ctx = e2e
    html = px.render_html(ctx)
    assert "handling" not in html.lower()
    labels = [k for k, _ in px._breakdown_rows(ctx["totals"])]
    assert labels[:2] == ["Labor", "Materials"] and "Sales tax (6% of materials)" in labels
    stack = {"pricing_engine": "stack", "bid_total": 199.68, "category_bids": {"labor": 100.0, "material": 80.0},
             "markup_steps": [{"id": "small_job", "name": "Small job factor (internal)", "kind": "sell", "rate_pct": 5,
                               "basis": "total", "amount": 12.0},
                              {"id": "profit", "name": "Profit on direct cost", "kind": "sell", "rate_pct": 4,
                               "basis": "total", "amount": 7.68}]}
    rows = px._breakdown_rows(stack)
    assert ("Other markups", 12.0) in rows and ("Profit", 7.68) in rows, "a markup prints its amount (px.MARKUP_PERCENTS)"
    assert not any("Small job" in k or "direct cost" in k for k, _ in rows)


def test_a_markup_on_cost_prints_its_amount_and_every_printed_percent_checks(e2e):
    """e2e round 2: "Overhead (10%) $2,632.40" beside a $38,401.92 subtotal (10% of which is $3,840.19): overhead is a
    percent of the company's cost, which the client document never prints. It prints as its amount; profit, a percent
    of everything above it, keeps its percent; tax names what it is a percent of."""
    for profit in (0.0, 5.0):     # legacy engine (no profit) and the markup stack (profit)
        model = _e2e_model()
        model.overhead_pct, model.contingency_pct, model.profit_pct = 10.0, 3.0, profit
        priced = pricing_mod.price_model(model, PRICING)
        t = priced["totals"]
        rows = px._breakdown_rows(t)
        labels = [k for k, _ in rows]
        assert "Overhead" in labels and "Contingency" in labels, labels
        assert not any(k.startswith(("Overhead (", "Contingency (")) for k in labels)
        # e2e round 3: overhead printed no rate beside "Profit (5%)": no markup prints a percent now (px.MARKUP_PERCENTS)
        assert ("Profit" in labels) == bool(profit) and not any(k.startswith(("Profit (", "Bond (")) for k in labels)
        assert any(re.fullmatch(r"Sales tax \(6% of materials\)", k) for k in labels), labels
        _check_percents(rows)
        assert sum(round(v * 100) for _, v in rows) == round(t["bid_total"] * 100)


def test_a_cent_of_rounding_never_breaks_a_percent_and_an_itemized_row_keeps_its_lines_in_step():
    """Totals saved before per-line pricing (a bid sent earlier reprints as it was sent): their unrounded rows are
    reconciled to the bid. The engine's own totals never need it (test_the_engine_moves_no_cent)."""
    # a row that states no percent takes the cent first
    t = {"labor_bid": 100.004, "hard_material_bid": 50.004, "tax": 3.0, "tax_rate_pct": 6, "overhead": 9.004,
         "overhead_pct": 6, "bid_total": 162.02}
    rows = dict(px._breakdown_rows(t))
    assert rows["Labor"] == 100.004 and rows["Materials"] == 50.004 and rows["Sales tax (6% of materials)"] == 3.0
    assert rows["Overhead"] == 9.01 and round(sum(rows.values()), 2) == 162.02
    # with only a percent row and sections, the cent goes where it breaks no percent: an itemized section, whose largest
    # line carries it so the section still adds up to its row
    t = {"labor_bid": 100.004, "hard_material_bid": 50.004, "tax": 3.0, "tax_rate_pct": 6, "bid_total": 153.02}
    out = px.breakdown(t)
    by = {r["label"]: r for r in out}
    assert by["Sales tax (6% of materials)"]["amount"] == 3.0
    assert by["Labor"]["amount"] == 100.01 and by["Labor"]["delta"] == 0.01
    ctx = {"totals": t, "currency": "USD", "labor_lines": [{"id": "a", "item": "A", "role": "labor", "qty": 1, "unit": "ls", "extended": 60.0},
                                                          {"id": "b", "item": "B", "role": "labor", "qty": 1, "unit": "ls", "extended": 40.0}],
           "material_lines": [{"id": "c", "item": "C", "role": "finish", "qty": 1, "unit": "ls", "extended": 50.0}]}
    labor = _sections(px._itemized_block(ctx, out).html)["Labor"]
    assert [c[-1] for c in labor] == ["$60.01", "$40.00"]


def test_the_engine_moves_no_cent(e2e):
    """e2e round 4: the reviewer's PDF printed labor lines 1¢ under their cost ÷ 0.7. Each line now prints its own
    selling price — its cost × (1 + handling) ÷ (1 − margin), to the cent — and the rows add up to the bid as they are."""
    model, priced, ctx = e2e
    assert priced["totals"]["rounding"] == "per_line"
    rows = px.breakdown(ctx["totals"])
    assert not any(r["delta"] for r in rows) and not any(r["label"] == "Adjustment" for r in rows)
    hand = lambda v: Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    for line in ctx["labor_lines"]:
        cost = next(l for l in priced["lines"] if l["id"] == line["id"])["extended"]
        assert Decimal(str(line["extended"])) == hand(Decimal(str(cost)) / Decimal("0.7")), line["item"]
    for line in ctx["material_lines"]:
        cost = next(l for l in priced["lines"] if l["id"] == line["id"])["extended"]
        assert Decimal(str(line["extended"])) == hand(Decimal(str(cost)) * Decimal("1.02") / Decimal("0.7")), line["item"]
    by = {r["label"]: Decimal(str(r["amount"])) for r in rows}
    assert by["Labor"] == sum(Decimal(str(l["extended"])) for l in ctx["labor_lines"])
    assert by["Materials"] == sum(Decimal(str(l["extended"])) for l in ctx["material_lines"])
    assert by["Sales tax (6% of materials)"] == hand(by["Materials"] * Decimal("0.06"))
    assert sum(by.values()) == Decimal(str(ctx["totals"]["bid_total"]))


def test_lines_print_under_their_cost_category_and_empty_columns_are_left_out(e2e):
    """e2e round 2: a crane (equipment) printed under MATERIALS, and Materials & Quantities printed a column of "—"."""
    model = _e2e_model()
    model.addons = [EstimateAddon(id="crane", name="Crane mobilization (fictional)", qty=1, unit="ls", unit_cost=1850.0,
                                  section="equipment")]
    priced = pricing_mod.price_model(model, PRICING)
    ctx = px.build_context(model, {"name": "Set E"}, {}, priced)
    fields = px.template_fields(ctx)
    sections = _sections(fields["itemized_table"].html)
    assert list(sections) == ["Labor", "Materials", "Equipment"]
    assert [c[0] for c in sections["Equipment"]] == ["Crane mobilization (fictional)"]
    assert not any("Crane" in c[0] for c in sections["Materials"])
    rows = dict(px._breakdown_rows(ctx["totals"]))
    assert sum(_cents(c[-1]) for c in sections["Equipment"]) == round(rows["Equipment"] * 100)
    assert len(sections["Equipment"][0]) == 4, "no Tag column where no line has a tag"
    quantities = fields["materials_table"].html
    assert "Product / Notes" not in quantities and "—" not in quantities
    assert "<th>Type</th>" in quantities
    # a company template with the old labor + materials tables still prints the equipment, under its own heading
    assert "Equipment" in fields["material_table"].html and "Crane" in fields["material_table"].html


def test_the_breakdown_flows_on_without_a_forced_page_and_the_draft_keeps_its_promise(e2e):
    import library_render
    _, _, ctx = e2e
    assert px.builder_body(px.DEFAULT_LAYOUT) == library_render.DEFAULT_PROPOSAL
    assert "{{page_break}}" not in library_render.DEFAULT_PROPOSAL
    html = px.render_html(ctx)
    assert 'class="pagebreak"' not in html
    # an Internal draft says its review notes are at the end, and they are, one per open item
    draft = px.as_internal({**ctx, "warnings": [], "issues": [],
                            "gate_warnings": [{"label": "Every line reviewed", "detail": "16 of 16 lines not reviewed."}]},
                           ["Every line reviewed", "Proposal header"])
    html = px.render_html(draft)
    assert "listed at the end, under Internal review notes" in html
    notes = html.split("Internal review notes</h2>")[-1]
    assert "Every line reviewed: 16 of 16 lines not reviewed." in notes and "Proposal header" in notes
    assert html.index("Internal review notes</h2>") > html.index("Expiration date of bid proposal")
    # a company template copied from the old built-in layout gets the same fixes
    old = library_render.DEFAULT_PROPOSAL.replace("{{itemized_table}}\n", "## Labor\n{{labor_table}}\n\n## Materials\n{{material_table}}\n")
    body = px.template_body(ctx, {"body": "{{page_break}}\n# Bid breakdown — {{project_name}}\n" + old, "layout": {"mode": "advanced"}})
    assert "{{itemized_table}}" in body and "{{page_break}}" not in body


def test_the_file_name_has_no_double_spaces(e2e):
    _, _, ctx = e2e
    assert px.filename({"name": "Set E — Roof & Electrical"}, ctx, "pdf") == "Set E Roof Electrical Proposal.pdf"


def test_the_company_inclusions_print_and_the_scope_sentence_does_not_repeat(e2e):
    _, _, ctx = e2e
    assert ctx["inclusions"] == ["Roof membrane and flashings per the plans", "Clean-up of our debris"]
    assert not any(re.match(r"^[A-Z]-\d", x) for x in ctx["inclusions"])
    assert ctx["trade_label"].lower() not in ctx["scope_line"].lower()
    html = px.render_html(ctx)
    sentence = re.search(r"Roofing[^<]*Quantities per the plans", html)
    assert sentence and sentence.group(0).lower().count("roofing") == 1


def test_one_date_format_and_no_dash_rows():
    assert px.date_text("2026-10-31") == "Oct 31, 2026"
    assert px.date_text("05/16/2025") == "May 16, 2025"
    assert px.date_text("2026-11-14T00:00:00") == "Nov 14, 2026"
    assert px.date_text("Bid set") == "Bid set"
    ctx = px.sample_context()
    ctx["project"] = {**ctx["project"], "owner": "", "architect": "", "plan_date": "05/16/2025", "bid_due_date": "2026-11-14"}
    ctx["issued"], ctx["expiration"] = "2026-10-31", "2026-11-30"
    fields = px.template_fields(ctx)
    info = fields["project_info"].text
    assert "Owner" not in info and "Architect" not in info and "—" not in fields["project_info"].html
    assert "Date of Plans: May 16, 2025" in info and "Bid Due: Nov 14, 2026" in info
    assert fields["bid_date"] == "Oct 31, 2026" and fields["expiration_date"] == "Nov 30, 2026"
    assert not re.search(r"\d{4}-\d{2}-\d{2}", px.render_html(ctx))


def test_the_jobsite_address_prints_from_the_plans_when_the_project_has_none(monkeypatch, e2e):
    model, priced, _ = e2e
    found = {"address": {"value": "3410 K Street, Set E City, OR 97814", "sheet": "G-001", "strong": True},
             "architect": {"value": "Unlabeled Studio", "sheet": "G-001", "strong": False},
             "plan_date": {"value": "05/16/2025", "sheet": "G-001", "strong": True}}
    monkeypatch.setattr(px, "_plans_found", lambda m, r: found)
    ctx = px.build_context(model, {"name": "Set E"}, {}, priced)
    assert ctx["project"]["address"] == "3410 K Street, Set E City, OR 97814"
    assert ctx["project"]["from_plans"]["address"]["sheet"] == "G-001"
    assert ctx["project"]["architect"] == "", "an unlabeled architect read is not printed as fact"
    assert ctx["project"]["plan_date"] == "05/16/2025"
    html = px.render_html(ctx)
    assert "3410 K Street" in html and "from the plans" not in html.lower()
    typed = px.build_context(model, {"name": "Set E", "address": "1 Typed Way"}, {}, priced)
    assert typed["project"]["address"] == "1 Typed Way" and "address" not in typed["project"]["from_plans"]
    # the readiness gate no longer reports a field the proposal prints from the plans as blank
    gaps = bid_gate.header_gaps({"gc": "GC"}, {"found": found})
    addr = next(g for g in gaps if g["field"] == "address")
    assert addr["prints_from_plans"] and not next(g for g in gaps if g["field"] == "architect")["prints_from_plans"]
    # the download dialog shows the plans' date as the proposal prints it (e2e round 2: "05/16/2025")
    assert next(g for g in gaps if g["field"] == "plan_date")["from_plans"]["value"] == "May 16, 2025"
    gate = bid_gate.evaluate(readiness=None, ctx=ctx, record={"gc": "GC"}, plans={"found": found})
    header = next(w for w in gate["warnings"] if w["key"] == "header_fields")
    assert "Jobsite address" not in header["detail"] and "header fields would print blank" in header["detail"]


def test_an_unsure_plans_address_is_offered_never_printed(monkeypatch, e2e):
    """TTV walk 2026-12-10: a bare ADDRESS on the cover (the architect's office) printed as the jobsite on the client copy."""
    model, priced, _ = e2e
    found = {"address": {"value": "3765 S Higuera St, Suite 102", "sheet": "G-001", "strong": False}}
    monkeypatch.setattr(px, "_plans_found", lambda m, r: found)
    ctx = px.build_context(model, {"name": "Set E"}, {}, priced)
    assert ctx["project"]["address"] == "" and "address" not in ctx["project"]["from_plans"]
    assert "Higuera" not in px.render_html(ctx)
    addr = next(g for g in bid_gate.header_gaps({"gc": "GC"}, {"found": found}) if g["field"] == "address")
    assert not addr["prints_from_plans"] and addr["from_plans"]["value"].startswith("3765")   # still offered to take


def test_the_jobsite_is_never_the_architects_office(monkeypatch, e2e):
    """Tester 2026-12-15: the client PDF's jobsite read "3765 S Higuera St, Suite 102", the architect's office in the title
    block (the AI parse's title-block address, copied onto the project). The jobsite is the project's own address; an
    address the plans' directory prints under a role is an office, never printed; blank when unknown."""
    import title_block
    from modules.estimator_guide.model import ProjectMeta
    model, priced, _ = e2e
    office = "3765 S Higuera St, Suite 102"
    info = {"directory": [{"role": "ARCHITECT", "lines": ["Example Design Studio", office, "San Luis Obispo, CA 93401",
                                                          "P: (555) 010-1794"], "sheet": "G-001"}]}
    offices = title_block.office_addresses(info)
    assert title_block.is_office("3765 S. HIGUERA ST", offices) and not title_block.is_office("12 Fictional Ave", offices)
    found = {"address": {"value": office + ", San Luis Obispo, CA 93401", "sheet": "G-001", "strong": True}}
    title_block._drop_offices(found, offices)
    assert "address" not in found, "a strong read of the architect's office is still no jobsite"
    # the title block's address on the model is never the jobsite, and nothing is read from it
    model.project_meta = ProjectMeta(address=office, architect="Example Design Studio")
    monkeypatch.setattr(px, "_plans_info", lambda m, r: {"found": {}, "offices": offices})
    ctx = px.build_context(model, {"name": "Set E"}, {}, priced)
    assert ctx["project"]["address"] == "" and "Higuera" not in px.render_html(ctx)
    # an office address already on the project (an earlier parse copied it) is not printed either
    ctx = px.build_context(model, {"name": "Set E", "address": office}, {}, priced)
    assert ctx["project"]["address"] == "" and "Higuera" not in px.render_html(ctx)
    # the project's own jobsite prints
    ctx = px.build_context(model, {"name": "Set E", "address": "12 Fictional Ave, Springfield, IL"}, {}, priced)
    assert ctx["project"]["address"] == "12 Fictional Ave, Springfield, IL"


def test_an_internal_draft_names_the_open_checks_from_the_workspace(e2e):
    _, _, ctx = e2e
    draft = px.as_internal(ctx, ["Every line reviewed", "Proposal terms set", ""])
    html = px.render_html(draft)
    assert "INTERNAL DRAFT" in html and "Every line reviewed; Proposal terms set" in html
    assert px.filename({"name": "Set E"}, draft, "pdf").startswith("INTERNAL DRAFT - ")


def test_each_review_note_says_what_is_open_from_the_workspace_detail(e2e):
    # the Bid tab sends each open check with its detail after "::": the banner names the check, the note says what is open
    _, _, ctx = e2e
    draft = px.as_internal({**ctx, "warnings": [], "issues": [], "gate_warnings": []},
                           ["Every line reviewed::12 of 12 lines not reviewed.", "Proposal terms set", "Every line reviewed::dup"])
    assert draft["open_items"] == ["Every line reviewed", "Proposal terms set"]
    notes = px.internal_notes(draft)
    assert "Every line reviewed: 12 of 12 lines not reviewed." in notes
    assert "Proposal terms set: still open in the workspace" in notes
    html = px.render_html(draft)
    assert "Every line reviewed; Proposal terms set" in html and "::" not in html


def test_issue_details_read_as_sentences():
    gate = bid_gate.evaluate(readiness=None, ctx={"issues": []}, ann={"shapes": [{"sheet_id": "A1", "origin": {"reviewed": False}}]},
                             review={"open_findings": 1}, record={})
    text = " ".join(i["detail"] for i in gate["blockers"] + gate["warnings"])
    assert "(s)" not in text and "1 shape on 1 sheet" in text and "1 finding from the AI review is still open" in text


def test_materials_and_quantities_names_every_row_counts_print_whole_and_the_bid_has_one_name(e2e):
    """e2e round 4: Materials & Quantities printed bare tags (R-100 …) with only R-110 (an item added in the estimate)
    named, counts printed "4.00 EA" / "1.00 LS", and page one said "Bid Amount" where the end said "Bid Total"."""
    model, _, _ = e2e
    model.addons = [EstimateAddon(id="crane", name="Crane mobilization (fictional)", code="R-900", qty=1, unit="ls",
                                  unit_cost=1850.0, section="equipment")]
    priced = pricing_mod.price_model(model, PRICING)
    ctx = px.build_context(model, {"name": "Set E"}, {}, priced)
    # the tag columns are the estimator's: the Internal draft prints them (the client copy names the items only)
    fields = px.template_fields(px.as_internal(ctx))
    client = px.template_fields(ctx)
    assert "R-100" not in client["materials_table"].html and "Fictional TPO membrane 60 mil" in client["materials_table"].html
    rows = re.findall(r"<tr><td[^>]*>(.*?)</td>.*?<td class=\"num\">([^<]*)</td></tr>", fields["materials_table"].html, re.S)
    named = {re.sub(r"<[^>]+>", " ", cell).split()[0]: (" ".join(re.sub(r"<[^>]+>", " ", cell).split()[1:]), qty) for cell, qty in rows}
    assert named["R-100"][0] == "Fictional TPO membrane 60 mil"
    assert named["E-100"][0] == "Fictional duplex receptacle 20A" and named["E-100"][1] == "5 EA"
    assert named["E-200"][0] == "Fictional EMT conduit 3/4in"
    assert named["R-900"] == ("Crane mobilization (fictional)", "1 LS")
    assert all(name for name, _ in named.values()), named
    # whole counts print whole on the itemized lines too; measured areas keep their hundredths
    lines = _sections(fields["itemized_table"].html)
    assert ["Fictional duplex receptacle 20A", "E-100", "5", "ea"] == lines["Labor"][1][:4]
    assert lines["Equipment"][0][1:3] == ["R-900", "1"] and px._qty(5146.5, True, "sf") == "5,146.50" and px._qty(2.5, True, "ea") == "2.50"
    html = px.render_html(ctx)
    assert "Bid Amount" not in html and html.count("Bid Total") >= 2
