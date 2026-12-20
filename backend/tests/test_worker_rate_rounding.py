"""A worker's rate the server offers reads as Settings › Company › Labor rates shows it (QA 2026-12-15: the worker pick
said "Tile setter $66.62/h" while the rates page said $66.63). One computation: costbook.shown_loaded_rate is
frontend lib/setupModel.js loadedRate, the same arithmetic and the same rounding (half up, as Math.round)."""
import json
import subprocess
from pathlib import Path

import costbook
import readiness

ROOT = Path(__file__).resolve().parents[2]


def _page_rates(rows):
    """What the rates page shows for each row: setupModel.loadedRate, run in node."""
    src = (ROOT / "frontend/src/lib/setupModel.js").as_uri()
    prog = f"import({json.dumps(src)}).then(m => process.stdout.write(JSON.stringify(JSON.parse(process.argv[1]).map(m.loadedRate))))"
    out = subprocess.run(["node", "--input-type=module", "-e", prog, json.dumps(rows)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_tile_setter_reads_66_63_in_the_worker_pick():
    book = {"labor_classes": {
        "ts": {"id": "ts", "name": "Tile setter", "base_wage": 41, "burden_pct": 62.5, "fringe": 0, "overtime_multiplier": 1},
        "hp": {"id": "hp", "name": "Helper", "base_wage": 30, "burden_pct": 0, "fringe": 0, "overtime_multiplier": 1}}}
    assert _page_rates([book["labor_classes"]["ts"]]) == [66.63], "the rates page"
    workers = readiness.worker_labor_rates(book)
    assert [(w["name"], w["rate"]) for w in workers["workers"]] == [("Helper", 30.0), ("Tile setter", 66.63)]
    assert workers["blended"]["rate"] == 48.32, "(30 + 66.63) / 2 = 48.315, half up as on the page"
    assert workers["blended"]["high"] == 66.63
    # the setup rate (the only class) the same way
    only = {"labor_classes": {"ts": book["labor_classes"]["ts"]}}
    assert readiness.setup_labor_rate(only)["rate"] == 66.63


def test_server_and_rates_page_agree_on_every_rate():
    rows = []
    for wage in (17.5, 29, 33.33, 41, 41.25, 47.1, 53.3, 58.5, 66.6):
        for burden in (0, 12.5, 18.7, 25, 33.3, 62.5):
            for fringe in (0, 0.005, 2.35, 7.125):
                for ot in (1, 1.5, None, 0):
                    rows.append({"base_wage": wage, "burden_pct": burden, "fringe": fringe, "overtime_multiplier": ot})
    rows += [{"base_wage": 40}, {"base_wage": 40, "burden_pct": -5, "fringe": "x"}, {}]
    assert [costbook.shown_loaded_rate(r) for r in rows] == _page_rates(rows)
