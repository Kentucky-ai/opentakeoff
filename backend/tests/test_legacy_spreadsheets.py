"""Real isolated readers, existing mapping/commit, and server-side authorization."""
import io
import json
import zipfile
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

import company_library as lib
import costbook
import costbook_imports
import legacy_spreadsheets
import main
import users
from legacy_spreadsheet_fixtures import ods, xlsm


@pytest.fixture(autouse=True)
def legacy_enabled(monkeypatch):
    monkeypatch.setenv("OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS", "1")
    monkeypatch.setenv("OTP_MULTI_REPLICA", "0")


def fixture(fmt):
    rows = [["Name", "Code", "Unit", "Price"], ["Fictional panel", "00120", "sf", 12.5],
            ["Fictional trim", "00009", "lf", .125], ["Fictional fastener", "100000000000001", "ea", 0]]
    return ods([("Costs", rows)]) if fmt == "ods" else xlsm(rows, macro=True)


@pytest.mark.parametrize("fmt", ["ods", "xlsm"])
def test_exact_persisted_costs_source_audit_and_retry(fmt):
    data = fixture(fmt)
    preview = costbook.preview("items", data, "fictional." + fmt, by="Pat Manager", checks=False)   # parser fidelity; the import review is tested in test_costbook_review
    assert not preview["row_errors"] and costbook.load()["items"] == {}
    assert preview["reader"] == {"name": "python-calamine", "version": "0.8.3", "format": fmt, "policy": "legacy-spreadsheet-v1"}
    assert preview["diff"][0]["source_cells"]["unit_cost"] == {
        "sheet": "Costs", "row": 2, "column": 4, "raw_type": "numeric",
        "number_format": "General" if fmt == "xlsm" else None, "formatted_text": None,
        "formula_present": False, "cached_formula_value": False}
    costbook.commit(preview["preview_id"])
    actual = sorted(costbook.load()["items"].values(), key=lambda x: x["name"])
    expected = json.loads((Path(__file__).parent / "fixtures/premium_stages/costbook.json").read_text())["expected"]
    for row, wanted in zip(actual, sorted(expected, key=lambda x: x["name"])):
        assert {k: row[k] for k in ("name", "unit", "code")} == {k: wanted[k] for k in ("name", "unit", "code")}
        assert Decimal(str(row["unit_cost"])) == Decimal(wanted["unit_cost"])
    assert not costbook.commit(preview["preview_id"])["applied"]
    again = costbook.preview("items", data, "fictional." + fmt, checks=False)
    assert again["unchanged"] == 3 and again["added"] == 0
    folder = lib.root() / "costbook_imports" / preview["preview_id"]
    audit = json.loads((folder / "preview.json").read_text())
    assert (folder / "source").read_bytes() == data and audit["reader"] == preview["reader"]
    assert audit["committed_at"] and audit["by"] == "Pat Manager"


@pytest.mark.parametrize("fmt", ["ods", "xlsm"])
def test_percent_and_formatted_zero_identity(fmt):
    rows = [["Name", "Base wage", "Burden %", "Fringe"], ["Installer", 20, .25, 2]]
    if fmt == "ods":
        rows[1][2] = ("percentage", .25, "")
        data = ods([("Wages", rows)])
    else:
        data = xlsm(rows, formats={"C2": "0%"})
    p = costbook.preview("labor_classes", data, "wages." + fmt)
    assert not p["row_errors"]
    assert p["diff"][0]["after_rate"]["value"] == 27
    code = [["Name", "Code"], ["Fictional code", ("float", 42, 'table:style-name="code"') if fmt == "ods" else 42]]
    data = ods([("Codes", code)]) if fmt == "ods" else xlsm(code, formats={"B2": "0000"})
    p = costbook.preview("cost_codes", data, "code." + fmt)
    assert p["diff"][0]["after"]["code"] == "0042"


def test_ods_sheet_header_coordinates_and_corrected_preview_lineage():
    data = ods([("Cover", [["Instructions"]]), ("Costs", [["Preamble"], ["Name", "Price"], ["Widget", 5]])])
    assert costbook_imports.options(data, "costs.ods", max_bytes=costbook.MAX_BYTES)["sheets"] == ["Cover", "Costs"]
    p = costbook.preview("items", data, "costs.ods", sheet="Costs", header_row=2)
    assert p["diff"][0]["row"] == 3
    row = p["diff"][0]["after"]
    corrected = costbook.correct_preview(p["preview_id"], row["id"], {"unit_cost": 6}, by="Reviewer")
    assert corrected["reader"] == p["reader"]
    assert corrected["diff"][0]["source_cells"] == p["diff"][0]["source_cells"]
    assert corrected["corrections"][0]["after"]["unit_cost"] == 6
    with pytest.raises(lib.LibraryError, match="corrected"):
        costbook.commit(p["preview_id"])
    costbook.commit(corrected["preview_id"])


@pytest.mark.parametrize("cell", [
    ("float", 2, 'table:formula="of:=1+1"'),
    ("float", 2, 'table:formula="of:=[http://invalid.example/file]"'),
    ("string", "#DIV/0!", ""), ("date", 5, ""),
    ("currency", 5, 'office:currency="EUR"'), ("float", "NaN", ""),
    ("string", "x", 'table:number-columns-spanned="2"'),
])
def test_ods_unsafe_semantics_refused_without_any_persistence(cell):
    data = ods([("Costs", [["Name", "Price"], ["Widget", cell]])])
    before = costbook.revision()
    with pytest.raises(lib.LibraryError):
        costbook.preview("items", data, "costs.ods")
    assert costbook.revision() == before
    assert not (lib.root() / "costbook_imports").exists()


@pytest.mark.parametrize("value,fmt", [("=1+1", None), ("#VALUE!", None), (42, "yyyy-mm-dd"), (42, '"EUR" 0.00'), (42, '"CHF" 0.00')])
def test_xlsm_unsafe_cells_refused(value, fmt):
    data = xlsm([["Name", "Price"], ["Widget", value]], formats={"B2": fmt} if fmt else None)
    with pytest.raises(lib.LibraryError):
        costbook.preview("items", data, "costs.xlsm")
    assert costbook.load()["items"] == {}


def test_limits_sniffing_bad_xml_and_spoofed_formats():
    cases = [(b"not a workbook", "costs.ods"), (fixture("xlsm"), "costs.ods"),
             (fixture("ods"), "costs.xlsm"), (fixture("ods"), "costs.xlsb"),
             (ods([("Costs", [["Name"]])], malformed_cell='office:value-type="string"', repeated_rows=999999), "costs.ods"),
             (ods([("Costs", [["Name"]])], malformed_cell='office:value-type="string"', repeated_columns=999999), "costs.ods")]
    for data, name in cases:
        with pytest.raises(lib.LibraryError):
            costbook.preview("items", data, name)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("content.xml", '<!DOCTYPE x [<!ENTITY data "boom">]><x>&data;</x>')
    with pytest.raises(lib.LibraryError, match="entities"):
        costbook.preview("items", stream.getvalue(), "costs.ods")


def test_server_flags_revocation_conflict_and_rollback(monkeypatch):
    data = fixture("ods")
    client = TestClient(main.app)
    assert ".ods" in client.get("/api/library/costbook").json()["import_formats"]
    p = costbook.preview("items", data, "costs.ods", checks=False)
    costbook.put("items", "other", {"name": "Other", "unit_cost": 9})
    with pytest.raises(lib.LibraryError, match="changed"):
        costbook.commit(p["preview_id"])
    p = costbook.preview("items", data, "costs.ods", checks=False)
    client.cookies.set("spline_session", users.make_token("Sam Estimator"))
    url = "/api/library/costbook/import"
    assert client.post(url + "/options", files={"file": ("costs.ods", data)}).status_code == 403
    assert client.post(url + "/preview", files={"file": ("costs.ods", data)}, data={"kind": "items"}).status_code == 403
    assert client.post(url + "/commit", json={"preview_id": p["preview_id"]}).status_code == 403
    monkeypatch.setenv("OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS", "0")
    assert ".ods" not in costbook.summary()["import_formats"]
    with pytest.raises(lib.LibraryError, match="disabled"):
        costbook.commit(p["preview_id"])
    with pytest.raises(lib.LibraryError, match="not enabled"):
        costbook.preview("items", data, "costs.ods")
    assert list(costbook.load()["items"]) == ["other"]
    # Existing formats still work with the feature OFF.
    costbook.commit(costbook.preview("items", b"Name,Price\nControl,3\n", "control.csv")["preview_id"])


def test_replica_mode_never_exposes_unverified_legacy_path(monkeypatch):
    monkeypatch.setenv("OTP_MULTI_REPLICA", "1")
    assert not legacy_spreadsheets.enabled()
    with pytest.raises(lib.LibraryError, match="not enabled"):
        legacy_spreadsheets.read(fixture("ods"), "costs.ods")


def test_native_worker_timeout_has_no_partial_import(monkeypatch):
    import subprocess
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])
    monkeypatch.setattr(legacy_spreadsheets.subprocess, "run", timeout)
    with pytest.raises(lib.LibraryError, match="20-second"):
        costbook.preview("items", fixture("ods"), "costs.ods")
    assert costbook.load()["items"] == {}


def test_parser_concurrency_is_bounded_and_slot_recovers():
    with legacy_spreadsheets._slot():
        with pytest.raises(lib.LibraryError) as error:
            legacy_spreadsheets.read(fixture("ods"), "costs.ods")
        assert error.value.status == 429
    assert legacy_spreadsheets.read(fixture("ods"), "costs.ods")["rows"]


def test_legacy_import_does_not_change_submitted_bid_or_export(tmp_path, monkeypatch):
    import store
    import bidsheet_export
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import WorksheetModel, ScopeItem, Measure, EstimateLine
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional project", "status": "in_review"}))
    costbook.put("items", "panel", {"name": "Fictional panel", "unit": "sf", "unit_cost": 2})
    model = WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
        scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=10))],
        estimate_lines=[EstimateLine(id="line", item="Fictional panel", role="finish", scope_item_ref="s",
            finish_tag="X", unit="sf", qty=10, cost_item_ref="panel")])
    pipeline.save_model("p1", model)
    client = TestClient(main.app)
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    frozen = client.post("/api/projects/p1/priced-estimate").json()
    assert frozen["totals"]["bid_total"] == 20
    saved = (tmp_path / "p1/bids/1.json").read_bytes()
    before_export = tmp_path / "before.xlsx"
    assert bidsheet_export.export(model, str(before_export))["bid_total"] == 20
    book = openpyxl.load_workbook(before_export)
    before_cells = {s.title: [(c.coordinate, c.value) for row in s for c in row] for s in book}
    book.close()
    data = ods([("Costs", [["Name", "Unit", "Price"], ["Fictional panel", "sf", 3]])])
    costbook.commit(costbook.preview("items", data, "costs.ods", checks=False)["preview_id"])
    assert client.post("/api/projects/p1/priced-estimate").json() == frozen
    assert client.get("/api/projects/p1/priced-estimate?live=1").json()["totals"]["bid_total"] == 30
    assert (tmp_path / "p1/bids/1.json").read_bytes() == saved
    output = tmp_path / "bid.xlsx"
    assert bidsheet_export.export(model, str(output))["bid_total"] == 20
    book = openpyxl.load_workbook(output)
    assert {s.title: [(c.coordinate, c.value) for row in s for c in row] for s in book} == before_cells
    sheet = book.active
    row = next(row for row in sheet if row[0].value == "Fictional panel")
    assert row[2].value == 10 and row[6].value == 2  # exported quantity × frozen rate = 20
    assert row[7].value == f'=IF(AND(ISNUMBER(C{row[0].row}),ISNUMBER(G{row[0].row})),ROUND(ROUND(C{row[0].row},2)*G{row[0].row},2),"")'
    book.close()


@pytest.mark.parametrize("fmt", ["ods", "xlsm"])
def test_numeric_identifiers_without_explicit_format_cannot_commit(fmt):
    rows = [["Name", "Code", "Price"], ["Widget", 120, 5]]
    data = ods([("Costs", rows)]) if fmt == "ods" else xlsm(rows)
    preview = costbook.preview("items", data, "costs." + fmt, checks=False)
    assert any("numeric identifier" in e["message"] for e in preview["row_errors"])
    with pytest.raises(lib.LibraryError):
        costbook.commit(preview["preview_id"])
    assert not costbook.load()["items"]


def test_ods_extreme_number_is_not_rounded_into_another_identifier():
    data = ods([("Costs", [["Name", "Price"], ["Widget", ("float", "9007199254740993", "")]])])
    with pytest.raises(lib.LibraryError, match="precision"):
        costbook.preview("items", data, "costs.ods")


def test_flat_crew_keeps_every_contributing_source_row_after_correction():
    costbook.put("labor_classes", "one", {"name": "First installer", "base_wage": 10})
    costbook.put("labor_classes", "two", {"name": "Second installer", "base_wage": 20})
    data = ods([("Crews", [["Name", "Labor class", "Count"],
        ["Fictional crew", "First installer", 1], ["Fictional crew", "Second installer", 2]])])
    preview = costbook.preview("crews", data, "crews.ods")
    assert not preview["row_errors"]
    change = preview["diff"][0]
    assert change["after_rate"]["value"] == 50
    assert [g["row"] for g in change["source_row_groups"]] == [2, 3]
    assert [g["cells"]["labor_class_id"]["row"] for g in change["source_row_groups"]] == [2, 3]
    corrected = costbook.correct_preview(preview["preview_id"], change["after"]["id"], {"name": "Reviewed crew"})
    assert corrected["diff"][0]["source_row_groups"] == change["source_row_groups"]


def test_preview_id_is_scoped_to_the_company_workspace(tmp_path, monkeypatch):
    import config
    original = config.WORKSPACE_DIR
    # the fixture's $1 row is a flagged placeholder (import review); this test is about workspace scoping, so the
    # review's choices are not part of it
    preview = costbook.preview("items", fixture("ods"), "costs.ods", checks=False)
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path / "another-company")
    with pytest.raises(lib.LibraryError) as error:
        costbook.commit(preview["preview_id"])
    assert error.value.status == 404
    assert costbook.load()["items"] == {}
    monkeypatch.setattr(config, "WORKSPACE_DIR", original)
    assert costbook.commit(preview["preview_id"])["applied"]


def test_invalid_ods_boolean_does_not_silently_disable_taxability():
    invalid = ods([("Costs", [["Name", "Price", "Taxable"],
        ["Widget", 5, ("boolean", "maybe", '')]])])
    with pytest.raises(lib.LibraryError, match="boolean"):
        costbook.preview("items", invalid, "costs.ods")
    assert not costbook.load()["items"]


def test_explicit_ods_false_remains_false():
    valid = ods([("Costs", [["Name", "Price", "Taxable"],
        ["Widget", 5, False]])])
    preview = costbook.preview("items", valid, "costs.ods")
    assert not preview["row_errors"]
    costbook.commit(preview["preview_id"])
    assert next(iter(costbook.load()["items"].values()))["taxable"] is False


def test_explicit_usd_locale_format_is_supported():
    data = xlsm([["Name", "Price"], ["Widget", 12.5]], formats={"B2": '[$USD-409]#,##0.00'})
    preview = costbook.preview("items", data, "costs.xlsm")
    assert not preview["row_errors"] and preview["diff"][0]["after"]["unit_cost"] == 12.5


def test_malformed_xlsm_boolean_is_not_coerced():
    data = xlsm([["Name", "Price", "Taxable"], ["Widget", 5, False]])
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                content = content.replace(b'<v>0</v>', b'<v>2</v>')
            target.writestr(name, content)
    with pytest.raises(lib.LibraryError, match="boolean"):
        costbook.preview("items", out.getvalue(), "costs.xlsm")
    assert not costbook.load()["items"]
