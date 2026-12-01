"""The open-source estimate, carried exactly (oss_import.oss_price_estimate / markup_stack_for / reconcile_cents).

1. The Python port of totals.js conditionTotals + estimate.js priceEstimate gives the same lines and totals as the
   open-source JavaScript itself, on generated documents covering every pricing path (SF/SY/LF/EA main units and
   by_unit rates, string and missing prices, multipliers, waste, deducts that cut, counts, supporting rows by coverage
   and each with their own waste, unrounded rows, markup and margin profit). Runs when OTP_OSS_WEB_LIB names the
   open-source web/src/lib folder (e.g. from the claude/oss-reference copies) and Node is installed.
2. This app's engine, priced from the imported lines and stack, totals the same as the port, to the cent.
"""
import json
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

import oss_import
import pricing
from modules.estimator_guide.model import WorksheetModel


def _docs(seed: int, n: int) -> list[dict]:
    rnd = random.Random(seed)

    def price():
        return rnd.choice([0, 0.5, 1.1, 2.333, 3.25, 7.125, 10, 12.5, 13.37, 31.9, "4.5", "", None, "abc", True, -1])
    out = []
    for _ in range(n):
        conds, shapes = [], []
        for ci in range(rnd.randint(1, 4)):
            pr = {"unit": rnd.choice(["SF", "SY", "LF", "EA", None, "XX"]), "material": price(), "labor": price()}
            if rnd.random() < 0.5:
                pr["by_unit"] = {u: {"material": price(), "labor": price()} for u in rnd.sample(["SF", "SY", "LF", "EA"], 2)}
            mats = [{"name": rnd.choice(["Adhesive", "Primer", ""]), "unit": rnd.choice(["gal", "bag", "", None]),
                     "per": rnd.choice([0, 1, 1.1, 40, 150, "75"]), "basis": rnd.choice(["area", "linear", "count", None]),
                     "rule": rnd.choice(["each", "coverage", None]), "waste_pct": rnd.choice([0, 5, 12.5, None]),
                     "round": rnd.choice([True, False, None]), "price": price(), "labor_price": price()}
                    for _ in range(rnd.randint(0, 2))]
            conds.append({"id": f"c{ci}", "finish_tag": f"T-{ci}", "multiplier": rnd.choice([None, 1, 2, 3]),
                          "waste_pct": rnd.choice([0, 5, 8, 10.5, None, "7"]), "pricing": pr, "materials": mats})
            for si in range(rnd.randint(0, 5)):
                role = rnd.choice(["floor_area", "floor_area", "deduct", "surface_area", "linear", "count"])
                comp = {"area_sf": round(rnd.uniform(0, 900), 2), "perimeter_lf": round(rnd.uniform(0, 300), 2)}
                if role == "count" and rnd.random() < 0.5:
                    comp = {"count": rnd.choice([0, 1, 3])}
                shape = {"id": f"s{ci}{si}", "condition_id": f"c{ci}", "measure_role": role, "computed": comp}
                if role == "deduct" and rnd.random() < 0.3:
                    shape["cuts_shape_id"] = "x"
                shapes.append(shape)
        out.append({"conditions": conds, "shapes": shapes, "estimate_settings": {
            "tax_pct": rnd.choice([0, 6, 7.25, 8.875]), "overhead_pct": rnd.choice([0, 5, 10, 12.5]),
            "profit_pct": rnd.choice([0, 10, 12, 20, 33.33, 49]), "profit_mode": rnd.choice(["markup", "margin"])}})
    return out


def _summary(e: dict) -> dict:
    return {**{k: e[k] for k in ("total", "material", "labor", "tax", "overhead", "profit")},
            "lines": [[l["id"], l["unit"], l["material_qty"], l["labor_qty"], l["material_cost"], l["labor_cost"],
                       l["materials_cost"], l["materials_labor_cost"], len(l["missing"])] for l in e["lines"]]}


@pytest.mark.skipif(not os.environ.get("OTP_OSS_WEB_LIB") or not shutil.which("node"),
                    reason="set OTP_OSS_WEB_LIB to the open-source web/src/lib folder (needs Node)")
def test_the_port_matches_the_open_source_javascript():
    here = Path(__file__).parent / "oss_estimate_js"
    docs = _docs(7, 1500)
    proc = subprocess.run(["node", "--experimental-strip-types", "--no-warnings", "--import", str(here / "register.mjs"),
                           str(here / "batch.mjs"), os.environ["OTP_OSS_WEB_LIB"]],
                          input=json.dumps(docs), capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr[-2000:]
    js = json.loads(proc.stdout)
    py = [_summary(oss_import.oss_price_estimate(d)) for d in docs]
    bad = [i for i, (a, b) in enumerate(zip(py, js)) if a != b]
    assert not bad, (len(bad), py[bad[0]], js[bad[0]])


def test_this_apps_engine_totals_the_imported_estimate_to_the_cent():
    adjusted = 0
    for doc in _docs(11, 300):
        fields, _, _ = oss_import.map_estimate(doc, "p", "x")
        if not fields or not fields.get("addons"):
            continue
        want = oss_import.oss_price_estimate(doc)["total"]
        fields, adjustment = oss_import.reconcile_cents(fields, want, "p")
        adjusted += bool(adjustment)
        assert abs(adjustment) <= 0.02
        model = WorksheetModel.model_validate({"project_id": "p", **fields})
        got = pricing.price_model(model, {"items": {}, "units": {}, "source": "test"})["totals"]["bid_total"]
        assert round(got, 2) == want
    assert adjusted < 30   # a half-cent boundary, now and then — never the rule
