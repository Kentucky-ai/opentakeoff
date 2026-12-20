"""A carried takeoff's condition names the re-issued sheet (tester report W7 on 90d2dcfa9).

A scope item remembers where it was measured (source_file / source_page, written once from the traced sheet). Carrying
the takeoff onto a revised set moved the shapes but left the item on the superseded sheet, so the Estimate said
"measured on A1-101" (the old sheet) and Show on canvas opened it. The carry now re-points every item whose source is a
page it re-issues; a project carried before this reads the right sheet on its next send (repoint_sources)."""
import revision_api
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel
from test_slip_sheet import _apply, _seed, _set, ws  # noqa: F401  (the fixture)


def _items(*items):
    m = WorksheetModel(project_id="p1")
    m.scope_items = list(items)
    return m


def test_the_carry_moves_a_measured_item_onto_the_new_sheet(ws):  # noqa: F811
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    pipeline.save_model("p1", _items(
        ScopeItem(id="s1", finish_tag="CPT-1", source_file="Bid Set.pdf", source_page=1, measure=Measure(area_sf=800)),
        ScopeItem(id="s2", finish_tag="WD-1", source_file="Other.pdf", source_page=2, measure=Measure(area_sf=10))))
    r = _apply(c)
    assert r.status_code == 200, r.text
    by = {si.id: si for si in pipeline.load_model("p1").scope_items}
    assert (by["s1"].source_file, by["s1"].source_page) == ("ADD1.pdf", 1)
    assert (by["s2"].source_file, by["s2"].source_page) == ("Other.pdf", 2)      # another sheet is left alone


def test_an_item_carried_before_reads_the_new_sheet_on_its_next_send():
    ann = {"slip_sheets": [{"base": "Set A.pdf#3", "incoming": "Set B.pdf#4"},
                           {"base": "Set B.pdf#4", "incoming": "Set C.pdf"}]}
    m = _items(ScopeItem(id="s1", finish_tag="CPT-1", source_file="Set A.pdf", source_page=3),
               ScopeItem(id="s2", finish_tag="CPT-2", source_file="Set B.pdf", source_page=4),
               ScopeItem(id="s3", finish_tag="CPT-3", source_file="Set A.pdf", source_page=2),
               ScopeItem(id="s4", finish_tag="CPT-4", source_file="Set A.pdf, Set B.pdf"))
    assert revision_api.repoint_sources(m, ann) == 2
    by = {si.id: (si.source_file, si.source_page) for si in m.scope_items}
    assert by == {"s1": ("Set C.pdf", 1), "s2": ("Set C.pdf", 1), "s3": ("Set A.pdf", 2),
                  "s4": ("Set A.pdf, Set B.pdf", None)}
    assert revision_api.repoint_sources(m, ann) == 0
