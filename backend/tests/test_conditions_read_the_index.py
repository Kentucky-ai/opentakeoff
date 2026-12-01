"""A condition's supporting products come from the documents the free index read, not only from an AI document parse
(owner 2026-10-23: "why wouldnt the documents already be read" — a tile condition's grout said "The documents have
not been read yet. Run Read documents" on a set whose pages the index had read, and whose materials legend names the
grout). No repo sheet carries a block materials legend, so the PDF read (sheet_image.legend_properties) is checked in
the lab on the real bank job's A-700; these tests hold the logic with the legend's rows as data."""
import doc_conditions_api as A
import plan_index
import sheet_image
import store
from modules.estimator_guide import doc_conditions as D
from modules.estimator_guide.model import WorksheetModel

ROWS = {"T-501": [{"label": "MFR.", "value": "MAKER ONE"}, {"label": "PRODUCT", "value": "STONE A"},
                  {"label": "COLOR", "value": "GREY"}, {"label": "GROUT", "value": "BRAND PERMA GROUT #24"},
                  {"label": "GROUT JOINT", "value": "1/8\""}],
        "SDT": [{"label": "MFR.", "value": "MAKER TWO"}, {"label": "PRODUCT", "value": "STATIC TILE #51951"},
                {"label": "ADHESIVE", "value": "BRAND S-202 STATIC DISSIPATIVE TILE ADHESIVE"}]}


def _indexed(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(store, "get_project", lambda pid: {"id": pid})
    monkeypatch.setattr(plan_index, "plan_files", lambda d, rec: [{"name": "set.pdf", "sha256": "a" * 64}])
    pages = [{"page": 2, "sheet_no": "A-101", "lines": [["T-501 PT-500", [], -1]]},     # a plan callout: no legend there
             {"page": 9, "sheet_no": "A-700", "lines": [["T-501", [], -1], ["SDT STATIC-DISSIPATIVE TILE", [], -1]]}]
    monkeypatch.setattr(plan_index, "pages_for", lambda d, sha: pages)
    monkeypatch.setattr(sheet_image, "legend_properties",
                        lambda src, sheet, code: ROWS.get(code, []) if sheet == "set.pdf#9" else [])


def test_the_legend_names_the_finish_and_its_grout_with_a_citation(monkeypatch, tmp_path):
    _indexed(monkeypatch, tmp_path)
    lines, products, indexed = A.legend_evidence("p1", "T-501")
    assert indexed and [l.text for l in lines] == ["T-501 GROUT: BRAND PERMA GROUT #24"]
    assert lines[0].section == "A-700 legend · T-501" and lines[0].page == 9
    assert [(p.manufacturer, p.name, p.finish_tag) for p in products] == [("MAKER ONE", "STONE A GREY", "T-501")]
    model = WorksheetModel(project_id="p1").model_copy(update={"spec_lines": lines, "products": products})
    built = D.build(model, "T-501", "ceramic", documents_indexed=True)
    items = {r["role"]: r["item"] for r in built["rows"] if r.get("src") == "document"}
    assert items["finish"] == "MAKER ONE - STONE A GREY" and "BRAND PERMA GROUT #24" in built["rows"].__repr__()


def test_a_letters_only_code_gets_its_adhesive(monkeypatch, tmp_path):
    _indexed(monkeypatch, tmp_path)
    lines, products, _ = A.legend_evidence("p1", "SDT")
    model = WorksheetModel(project_id="p1").model_copy(update={"spec_lines": lines, "products": products})
    built = D.build(model, "SDT", "vct", documents_indexed=True)
    assert any(r.get("item") == "BRAND S-202 STATIC DISSIPATIVE TILE ADHESIVE" for r in built["rows"])
    assert not built.get("decisions")
    assert D._tag_mentioned("SDT", "SDT ADHESIVE: X") and not D._tag_mentioned("SC", "SCREED: X")


def test_an_indexed_set_is_never_told_to_run_read_documents():
    model = WorksheetModel(project_id="p1")
    said = lambda built: " ".join(d.get("context", "") for d in built["decisions"])   # noqa: E731
    assert "check the spec section and the finish legend" in said(D.build(model, "T-9", "ceramic"))   # no Plan Indexer prompt (owner 2026-11-21)
    indexed = said(D.build(model, "T-9", "ceramic", documents_indexed=True))
    assert "check the spec section and the finish legend" not in indexed and "Review the sources" in indexed
