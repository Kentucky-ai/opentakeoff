"""{{qty}} on the marked set (note_fields.py): the same labels as the canvas (scripts/test_note_fields.mjs, the open-source
noteFields tests), the stored template untouched, an unresolvable field left literal, and the burned PDF carrying the
resolved number."""
import note_fields as nf

CONDS = [{"id": "em", "finish_tag": "EM-1", "multiplier": 1}, {"id": "ct", "finish_tag": "CT-1", "multiplier": 2},
         {"id": "none", "finish_tag": "P-1"}]
SHAPES = [*({"id": f"e{i}", "condition_id": "em", "measure_role": "count", "computed": {"count": 1}} for i in range(5)),
          {"id": "f", "condition_id": "ct", "measure_role": "floor_area", "computed": {"area_sf": 600}},
          {"id": "b", "condition_id": "ct", "measure_role": "linear", "computed": {"perimeter_lf": 42.125}}]
LABELS = nf.qty_labels(CONDS, SHAPES)


def test_labels_match_the_canvas():
    assert LABELS == {"em": "5 EA", "ct": "1,200 SF · 84.25 LF"}
    assert nf.qty_labels(CONDS, SHAPES, "metric")["ct"] == "111.48 m² · 25.68 m"


def test_resolve_keeps_unresolvable_fields_literal():
    assert nf.resolve_note("x{{ QTY }} lights", "em", LABELS) == ("x5 EA lights", [])
    assert nf.resolve_note("x{{qty}}", "none", LABELS) == ("x{{qty}}", ["{{qty}}"])
    assert nf.resolve_note("{{qty}} of {{Emergency light}}", "em", LABELS) == ("5 EA of {{Emergency light}}", ["{{Emergency light}}"])
    plain = {"id": "a", "text": "plain", "condition_id": "em"}
    assert nf.resolve_markup(plain, LABELS) is plain
    live = {"id": "b", "text": "x{{qty}}", "condition_id": "em"}
    assert nf.resolve_markup(live, LABELS) == {**live, "text": "x5 EA"} and live["text"] == "x{{qty}}"
    assert nf.resolve_markup({"text": "x{{qty}}", "condition_id": ""}, LABELS)["field_warn"] is True


def test_the_marked_set_prints_the_resolved_quantity(tmp_path):
    import pdf_fixtures as pymupdf
    import canvas_export
    doc = pymupdf.open()
    doc.new_page(width=600, height=400)
    doc.save(tmp_path / "plan.pdf")
    ann = {"conditions": CONDS, "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.05}],
           "shapes": [dict(s, sheet_id="plan.pdf", verts_norm=[[0.1, 0.1], [0.12, 0.1], [0.12, 0.12]]) for s in SHAPES],
           "markups": [{"id": "m", "type": "text", "sheet_id": "plan.pdf", "at": [0.5, 0.5], "text": "Install x{{qty}} lights",
                        "condition_id": "em"}]}
    pdf, _ = canvas_export.build_marked_set({"name": "Fictional Annex"}, tmp_path, ann)
    text = " ".join(page.get_text() for page in pymupdf.open(stream=pdf, filetype="pdf"))
    assert "Install x5 EA lights" in text and "{{qty}}" not in text
    assert ann["markups"][0]["text"] == "Install x{{qty}} lights"
