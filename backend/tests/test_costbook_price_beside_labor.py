"""A supplier sheet with a price column AND a labor column ("Net Price ($)", "Labor ($)"): the price is the material
item's price and the labor column its labor twin's. The importer used to drop the price column (casework check
2026-11-21), leaving every row a labor item at the labor rate and no material at all."""
import costbook
import costbook_imports

CSV = (b"Item No.,Item Desc.,Net Price ($),Labor ($),U/M\n"
       b"CW-BASE,Base cabinet 24 in,118.40,22.75,LF\n"
       b"CT-PLAM,Countertop plastic laminate,14.80,6.10,SF\n")


def _stage(data, name="list.csv"):
    opts = costbook_imports.options(data, name, max_bytes=costbook.MAX_BYTES, sheet=None)
    first = costbook.preview("items", data, name, sheet=None, header_row=opts["header_row"])
    return first["suggested_mapping"], costbook.preview("items", data, name, mapping=first["suggested_mapping"],
                                                        sheet=None, header_row=opts["header_row"])


def test_price_column_beside_labor_column_is_the_material_price():
    mapping, pv = _stage(CSV)
    assert mapping["material_cost"] == "Net Price ($)" and mapping["labor_cost"] == "Labor ($)"
    got = sorted((c["after"]["code"], c["after"]["category"], c["after"]["unit_cost"]) for c in pv["diff"])
    assert got == [("CT-PLAM", "labor", 6.1), ("CT-PLAM", "material", 14.8),
                   ("CW-BASE", "labor", 22.75), ("CW-BASE", "material", 118.4)]
    assert not any("Net Price" in w for w in pv["warnings"]), "the price column is not reported as dropped"


def test_a_plain_price_column_with_no_labor_column_is_unchanged():
    mapping, pv = _stage(b"Item No.,Item Desc.,Net Price ($),U/M\nA-1,Thing,2.50,EA\n")
    assert mapping.get("unit_cost") == "Net Price ($)" and "material_cost" not in mapping
    assert [(c["after"]["category"], c["after"]["unit_cost"]) for c in pv["diff"]] == [("material", 2.5)]
