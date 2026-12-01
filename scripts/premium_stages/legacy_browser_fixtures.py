#!/usr/bin/env python3
"""Generate original, fictional inputs for the legacy browser acceptance test."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend/tests"))
from legacy_spreadsheet_fixtures import ods, xlsm

if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "wages.ods").write_bytes(ods([
        ("Cover", [["Synthetic reviewed wages"]]),
        ("Wages", [["Fictional wage export"], ["Name", "Base wage", "Burden %", "Fringe"],
                   ["Fictional installer", 20, ("percentage", .25, ""), 2]])]))
    (folder / "costs.xlsm").write_bytes(xlsm([
        ["Name", "Code", "Unit", "Price"], ["Fictional panel", "00120", "sf", 12.5],
        ["Fictional trim", "00009", "lf", .125], ["Fictional fastener", "100000000000001", "ea", 0]], macro=True))
    (folder / "formula.ods").write_bytes(ods([
        ("Costs", [["Name", "Price"], ["Fictional bad rate", ("float", 2, 'table:formula="of:=1+1"')]])]))
