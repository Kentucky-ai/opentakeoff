"""A contractor switching from Bluebeam Revu, PlanSwift or On-Screen Takeoff brings files: price lists and item exports
(which the cost importer reads), and measured-quantity exports (which it does not, and must say so plainly).

Every file here is synthetic (fictional items and prices), written to the columns those products document.
"""
import csv
import io

import pytest

import costbook
import costbook_imports
import company_library as lib


def stage(data, name, kind="items"):
    opts = costbook_imports.options(data, name, max_bytes=costbook.MAX_BYTES, kind=kind)
    first = costbook.preview(kind, data, name, sheet=opts.get("sheet") or None, header_row=opts["header_row"])
    return costbook.preview(kind, data, name, mapping=first["suggested_mapping"], sheet=opts.get("sheet") or None,
                            header_row=opts["header_row"])


def table(rows, delimiter=","):
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter, lineterminator="\n").writerows(rows)
    return out.getvalue()


BLUEBEAM = table([
    ["Subject", "Page Label", "Author", "Date", "Status", "Color", "Layer", "Space", "Comments", "Length", "Area",
     "Count", "Measurement"],
    ["Polyline", "A101", "JD", "11/02/2026 09:14:03", "None", "#FF0000", "Walls-New", "Level 1", "1-hr wall",
     "125' 6 1/2\"", "", "", "125.54 ft"],
    ["Polygon", "A101", "JD", "11/02/2026 09:15:44", "None", "#00FF00", "Flooring", "Room 101", "LVT", "",
     "1,245.50 sf", "", "1,245.50 sf"],
    ["Count", "A101", "JD", "11/02/2026 09:16:10", "None", "#0000FF", "Doors", "", "D1", "", "", "12", "12 ea"],
])


def test_bluebeam_markups_list_is_named_not_a_missing_name_column():
    preview = stage(BLUEBEAM.encode("utf-8-sig"), "Markups List.csv")
    message = preview["row_errors"][0]["message"]
    assert "measured quantities" in message and "Bluebeam" in message
    assert "Map a Name column" not in message
    assert not preview["diff"]


def test_takeoff_quantity_export_without_prices_is_named():
    data = table([["Condition", "Qty", "Measurement", "Layer", "Page Label"],
                  ["LVT-1", "1245.50", "SF", "Flooring", "A101"]])
    preview = stage(data.encode(), "ost_quantities.csv")
    assert "measured quantities" in preview["row_errors"][0]["message"]


def test_a_priced_item_export_is_still_a_price_list():
    # On-Screen Takeoff / PlanSwift item exports carry Quantity beside a cost: they import as prices.
    data = table([["Condition", "Description", "Quantity", "UOM", "Material Cost", "Labor Cost", "Total"],
                  ["LVT-1", "Luxury vinyl tile 12x24", "1245.50", "SF", "3.10", "1.25", "5,418.43"]])
    preview = stage(data.encode(), "ost_items.csv")
    assert not preview["row_errors"]
    got = {(c["after"]["name"], c["after"]["category"]): c["after"]["unit_cost"] for c in preview["diff"]}
    assert got == {("Luxury vinyl tile 12x24", "material"): 3.10, ("Luxury vinyl tile 12x24", "labor"): 1.25}


def test_a_plain_missing_name_column_keeps_the_generic_message():
    preview = stage(b"A1,Plywood,SHT,41.20\nA2,Drywall,SHT,12.88\n", "headerless.csv")
    assert preview["row_errors"][0]["message"] == "Map a Name column, then refresh the preview."


def test_price_list_with_no_unit_column_says_rows_are_each():
    preview = stage(b"Description,Price\nPlywood,41.20\nDrywall,12.88\n", "nounit.csv")
    assert any("No Unit column" in w for w in preview["warnings"])
    assert {c["after"]["unit"] for c in preview["diff"]} == {"ea"}


def test_price_list_with_a_unit_column_has_no_unit_warning():
    preview = stage(b"Name,Unit,Cost\nPlywood,SHT,41.20\n", "planswift.csv")
    assert not any("No Unit column" in w for w in preview["warnings"])


def test_a_unit_in_the_price_header_is_not_warned_as_missing():
    preview = stage(b"Description,Price ($/SF)\nLVT,3.10\n", "hdr.csv")
    assert not any("No Unit column" in w for w in preview["warnings"])


@pytest.mark.parametrize("text,encoding", [
    ("﻿Item;Description;Unit;Unit Price\nA1;Fliese 30×60 – Östra;m²;12,35\nA2;Café-Tür «Größe»;ea;1.234,56\n", "utf-8"),
    ("Item\tDescription\tUnit\tUnit Price\nA1\tFliese 30×60 – Östra\tm²\t12,35\nA2\tCafé-Tür «Größe»\tea\t1.234,56\n", "utf-16"),
])
def test_decimal_comma_unicode_lists_keep_the_cent(text, encoding):
    preview = stage(text.encode(encoding), "eu.csv")
    assert not preview["row_errors"]
    rows = {c["after"]["code"]: c["after"] for c in preview["diff"]}
    assert rows["A1"]["unit_cost"] == 12.35 and rows["A2"]["unit_cost"] == 1234.56
    assert rows["A1"]["name"] == "Fliese 30×60 – Östra" and rows["A2"]["name"] == "Café-Tür «Größe»"


def test_money_survives_to_the_cent():
    data = b'Description,Unit,Price\nA,SF,0.07\nB,SF,"$1,234,567.89"\nC,EA,$1.10\n'
    preview = stage(data, "cents.csv")
    assert [c["after"]["unit_cost"] for c in preview["diff"]] == [0.07, 1234567.89, 1.10]


@pytest.mark.parametrize("data,name,why", [
    (b"", "empty.csv", "empty"),
    (bytes(range(256)) * 20, "binary.csv", "UTF-8"),
    (b"PK\x03\x04junk", "notes.docx", "upload a spreadsheet"),
    (b"not a zip", "fake.xlsx", "valid .xlsx"),
])
def test_unsupported_files_are_refused_in_words(data, name, why):
    with pytest.raises(lib.LibraryError) as err:
        costbook.preview("items", data, name)
    assert why in err.value.message


def test_a_file_over_the_row_cap_is_refused_in_words():
    rows = "\n".join(f"I{i},Item {i},EA,{i % 97}.{i % 100:02d}" for i in range(costbook.MAX_ROWS + 5))
    with pytest.raises(lib.LibraryError) as err:
        costbook.preview("items", ("Item,Description,Unit,Price\n" + rows).encode(), "huge.csv")
    assert "20000" in err.value.message


@pytest.mark.parametrize("name,product", [("job.ost", "On-Screen Takeoff"), ("set.bax", "Bluebeam Revu"),
                                          ("job.xfdf", "Bluebeam Revu"), ("takeoff.ptx", "PlanSwift")])
def test_native_project_files_say_what_to_export(name, product):
    with pytest.raises(lib.LibraryError) as err:
        costbook.preview("items", b"\x00binary", name)
    assert product in err.value.message and "CSV or Excel" in err.value.message
