#!/usr/bin/env python3
"""Pricing parity: price a sent bid's own quantities and unit costs through the app's REAL estimating engine and diff
the result, line by line and in total, against the estimator's bid sheet.

The answer keys are PRIVATE customer data. They are never part of this repository: the corpus directory defaults to
~/dev/otp-parity-data (or $OTP_PARITY_DATA, or --corpus) and holds one folder per job:

    <corpus>/<job>/key.json         quantities, unit costs, the bid sheet's own method and its figures (schema below)
    <corpus>/<job>/price_list.csv   optional: the price list exactly as it was imported into the app

key.json
    job, label, sent_total            the job and the amount on the sent proposal
    price_list, price_list_mapping    the CSV beside it and the import column mapping {field: header}
    method                            the bid sheet's markup method, translated here into the app's markup stack:
        freight_pct, freight_categories          a cost step (materials handling) on those categories
        margins {category: pct}                  gross margin per cost category (bid = cost / (1 - m))
        taxes [{id, rate_pct, categories, basis}] basis "sell" (tax on the marked-up sell), "cost" (tax on cost, not
                                                  marked up) or "cost_marked_up" (tax on cost, carried in the
                                                  marked-up sell: cost x (1 + tax) / (1 - m))
    spline                            the bid sheet's own summary figures (printed for reference)
    lines [{id, name, category, qty, unit, unit_cost, taxable, spline_cost, spline_sell?, price_list_item?}]
        category is a cost category (labor, material, other, travel); spline_cost is the bid sheet's extended cost
        BEFORE freight/tax/margin; spline_sell, when present, is the sell price the sheet carried for that row.

What runs: an isolated temporary workspace (never the live one), the price list through the real costbook import
(preview -> flagged-group choices -> commit), estimate lines bound to the imported cost items, and
pricing.price_model + proposal_export.breakdown — the same code the hosted estimate and proposal use. Lines the price
list does not carry are added to the temporary costbook as company items (reported as "supplement").

    python scripts/parity/spline_pricing_parity.py                 # every job in the corpus
    python scripts/parity/spline_pricing_parity.py bri --lines     # one job, every line
    python scripts/parity/spline_pricing_parity.py --json out.json # machine-readable result
    python scripts/parity/spline_pricing_parity.py --backend ../other-checkout/backend   # compare another build

Exit status 0 when every job's total matches its sent total to the cent, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

REPO_BACKEND = Path(__file__).resolve().parents[2] / "backend"
DEFAULT_CORPUS = Path(os.environ.get("OTP_PARITY_DATA") or Path.home() / "dev" / "otp-parity-data")


def _boot(backend: Path) -> None:
    """Point the app at a throwaway workspace BEFORE anything imports config."""
    ws = tempfile.mkdtemp(prefix="otp-parity-")
    os.environ["SPLINE_WORKSPACE"] = ws
    for var in ("SPLINE_PRICING_URL", "SPLINE_PRICING_FILE", "DATABASE_URL", "SPLINE_CAPTURE_MIRROR_DIR",
                "SPLINE_CAPTURE_JOB_MIRROR_ROOT"):
        os.environ.pop(var, None)
    sys.path.insert(0, str(backend))


def _fresh_workspace() -> None:
    import config
    config.WORKSPACE_DIR = Path(tempfile.mkdtemp(prefix="otp-parity-job-"))


def _import_price_list(path: Path, mapping: dict | None) -> tuple[dict, list[str]]:
    """The real costbook import. Every flagged group is kept as stated (the price list is the bid's own), and each
    choice is reported."""
    import costbook
    notes: list[str] = []
    data = path.read_bytes()
    preview = costbook.preview("items", data, path.name, mapping=mapping)
    if preview.get("needs_mapping"):
        raise SystemExit(f"{path}: the import needs a column mapping: {preview.get('row_errors')}")
    if preview.get("row_errors"):
        raise SystemExit(f"{path}: import row errors: {preview['row_errors']}")
    resolutions = {}
    for issue in preview.get("issues") or []:
        actions = [a["id"] for a in issue.get("actions") or []]
        choice = "keep" if "keep" in actions else next((a for a in actions if a != "skip"), None)
        if choice:
            resolutions[issue["type"]] = choice
            notes.append(f"import flagged '{issue['title']}' ({issue.get('count', len(issue.get('rows') or []))} row(s)): chose {choice}")
    if resolutions:
        preview = costbook.preview("items", data, path.name, mapping=mapping, resolutions=resolutions)
    costbook.commit(preview["preview_id"], name="parity price list")
    book = costbook.load()
    return book, notes


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def _bind(lines: list[dict], book: dict) -> tuple[dict, list[str]]:
    """{key line id: cost item id}: the imported item of the same name (or price_list_item), else a supplementary
    company item carrying the key's own unit cost. A row that names its price-list item (an attic-stock row of the
    same product) is bought in that item's unit when the sheet only spelled it differently ("bag" / "25 lb bag")."""
    import costbook
    by_name: dict[tuple, list] = {}
    for item in book["items"].values():
        by_name.setdefault((_norm(item["name"]), item["category"] == "labor"), []).append(item)
    out, notes = {}, []
    for line in lines:
        labor = line["category"] == "labor"
        hits = by_name.get((_norm(line.get("price_list_item") or line["name"]), labor), [])
        if len(hits) == 1:
            item = hits[0]
            if line.get("price_list_item") and _norm(item["unit"]) != _norm(line["unit"]):
                notes.append(f"{line['id']}: sheet unit '{line['unit']}' read as the price list's '{item['unit']}' (same product)")
                line["unit"] = item["unit"]
            if abs(float(item.get("unit_cost") or 0) - float(line["unit_cost"])) > 1e-9:
                notes.append(f"{line['id']}: price list {item['unit_cost']} vs bid sheet {line['unit_cost']} — bid sheet rate used")
                costbook.put("items", item["id"] + "bid", {**{k: v for k, v in item.items() if k != "id"},
                                                           "name": item["name"] + " (bid sheet rate)", "unit_cost": line["unit_cost"]})
                out[line["id"]] = item["id"] + "bid"
            else:
                out[line["id"]] = item["id"]
            if (line.get("category") or "") != item["category"]:
                notes.append(f"{line['id']}: imported category {item['category']} vs bid sheet {line['category']}")
            continue
        item_id = "parity" + line["id"].lower().replace("-", "")
        costbook.put("items", item_id, {"name": f"{line['name']} [{line['id']}]", "category": line["category"],
                                        "unit": line["unit"], "unit_cost": line["unit_cost"],
                                        "taxable": bool(line.get("taxable", True))})
        out[line["id"]] = item_id
        notes.append(f"{line['id']}: supplement (not on the price list)")
    return out, notes


def _stack(method: dict) -> list[dict]:
    """The bid sheet's method as the app's markup stack (markup.normalize_stack)."""
    steps = []
    if method.get("freight_pct"):
        steps.append({"id": "freight", "kind": "cost", "name": "Materials handling",
                      "categories": method.get("freight_categories") or ["material"], "rate_pct": method["freight_pct"]})
    taxes = method.get("taxes") or []
    for tax in taxes:
        if tax.get("basis") == "cost_marked_up":
            steps.append({"id": tax.get("id", "tax"), "kind": "tax", "name": "Sales tax", "categories": tax["categories"],
                          "basis": "cost_marked_up", "rate_pct": tax["rate_pct"]})
    for cat, pct in (method.get("margins") or {}).items():
        steps.append({"id": f"{cat}_margin", "kind": "margin", "name": f"{cat.title()} margin", "categories": [cat],
                      "rate_pct": pct})
    for tax in taxes:
        if tax.get("basis") != "cost_marked_up":
            steps.append({"id": tax.get("id", "tax"), "kind": "tax", "name": "Sales tax", "categories": tax["categories"],
                          "basis": tax.get("basis", "sell"), "rate_pct": tax["rate_pct"]})
    return steps


def run_job(folder: Path, rounding: str | None = None) -> dict:
    _fresh_workspace()
    import pricing
    import proposal_export
    from modules.estimator_guide.model import EstimateLine, WorksheetModel
    key = json.loads((folder / "key.json").read_text())
    notes: list[str] = []
    book = {"items": {}}
    if key.get("price_list"):
        book, import_notes = _import_price_list(folder / key["price_list"], key.get("price_list_mapping"))
        notes += import_notes
    refs, bind_notes = _bind(key["lines"], book)
    notes += bind_notes
    method = key.get("method") or {}
    margins = method.get("margins") or {}
    # The bid sheet rounds the way Spline's engine does (pricing.rounding_method "sheet": unrounded through the total,
    # each figure rounded once); "sheet_rows" when the sheet summed extended costs already rounded to the cent.
    rounding = rounding or method.get("rounding") or "sheet"
    lines = [EstimateLine(id=l["id"], item=l["name"], role="labor" if l["category"] == "labor" else "sundry",
                          unit=l["unit"], qty=l["qty"], base_qty=l["qty"], cost_item_ref=refs[l["id"]])
             for l in key["lines"]]
    taxes = method.get("taxes") or []
    company_fit = (set(margins) <= {"labor", "material"} and (method.get("freight_categories") or ["material"]) == ["material"]
                   and len(taxes) <= 1 and all(t.get("categories") == ["material"] for t in taxes))
    if company_fit:
        # Configured the way a new company is: the Markups setup sheet's settings (what Setup saves), and a new estimate
        # that starts from them. No per-project markup order.
        import settings
        settings.update_settings(default_labor_margin_pct=margins.get("labor", 0),
                                 default_material_margin_pct=margins.get("material", 0),
                                 default_freight_rate_pct=method.get("freight_pct", 0),
                                 default_tax_rate_pct=taxes[0]["rate_pct"] if taxes else 0, default_round_to=0,
                                 tax_basis=taxes[0].get("basis", "sell") if taxes else "sell", rounding_method=rounding)
        model = WorksheetModel(project_id=f"parity-{key['job']}", estimate_lines=lines)
        notes.append("configured through the company settings (Setup > Markups)")
    else:
        model = WorksheetModel(
            project_id=f"parity-{key['job']}", labor_margin_pct=margins.get("labor", 0), material_margin_pct=margins.get("material", 0),
            freight_rate_pct=method.get("freight_pct", 0), tax_rate_pct=sum(t["rate_pct"] for t in taxes),
            round_to=0, markup_stack=_stack(method), rounding_method=rounding, estimate_lines=lines)
        notes.append("configured with a project markup order (Estimate > Pricing controls > Advanced markup order)")
    feed = {"source": "parity", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}
    import company_library
    try:
        priced = pricing.price_model(model, feed)
    except company_library.LibraryError as exc:
        # This build cannot state the method (e.g. tax on cost carried inside the marked-up sell): price the nearest
        # method it can — tax on cost, after the margins — and say so.
        notes.append(f"UNSUPPORTED by this engine: {exc.message}; priced with tax on cost after the margins instead")
        fallback = {**method, "taxes": [{**t, "basis": "cost"} if t.get("basis") == "cost_marked_up" else t
                                        for t in method.get("taxes") or []]}
        model.markup_stack = _stack(fallback)
        priced = pricing.price_model(model, feed)
    totals = priced["totals"]
    by_id = {l["id"]: l for l in priced["lines"]}
    rows = []
    for l in key["lines"]:
        p = by_id.get(l["id"]) or {}
        rows.append({"id": l["id"], "name": l["name"], "category": l["category"], "qty": l["qty"], "unit": l["unit"],
                     "unit_cost": l["unit_cost"], "app_qty": p.get("qty"), "app_unit_price": p.get("unit_price"),
                     "app_cost": p.get("extended"), "spline_cost": l.get("spline_cost"),
                     "app_sell": p.get("sell"), "spline_sell": l.get("spline_sell"),
                     "matched_by": p.get("matched_by"), "rate_issue": p.get("rate_issue", ""),
                     "app_category": p.get("cost_category")})
    breakdown = [{"label": r["label"], "amount": r["amount"]} for r in proposal_export.breakdown(totals)]
    bid = totals["bid_total"]
    return {"job": key["job"], "label": key.get("label", ""), "sent_total": key["sent_total"], "app_total": bid,
            "delta": round(bid - key["sent_total"], 2), "unpriced": totals.get("unpriced"),
            "engine": totals.get("pricing_engine"), "blended_margin_pct": totals.get("blended_margin_pct"),
            "lm_margin_pct": totals.get("lm_margin_pct"), "cost": totals.get("cost"),
            "tax": totals.get("tax"), "breakdown": breakdown, "spline": key.get("spline"), "lines": rows,
            "method": method.get("description", "") + f" [app rounding: {rounding}]", "notes": notes + list(key.get("notes") or []),
            "steps": [{"id": s["id"], "base": s["base"], "amount": s["amount"]} for s in totals.get("markup_steps") or []]}


def _money(v) -> str:
    return "—" if v is None else f"{v:,.2f}"


def report(res: dict, show_lines: bool) -> None:
    print(f"\n=== {res['job']}: {res['label']}")
    print(f"    method: {res['method']}")
    print(f"    sent {_money(res['sent_total'])}   app {_money(res['app_total'])}   delta {res['delta']:+,.2f}"
          f"   ({res['engine']} engine, unpriced {res['unpriced']})")
    print(f"    app margin shown: blended {res['blended_margin_pct']}%  labor+material {res['lm_margin_pct']}%")
    for row in res["breakdown"]:
        print(f"      {row['label']:<52} {_money(row['amount']):>14}")
    worst = []
    for r in res["lines"]:
        dc = None if r["app_cost"] is None or r["spline_cost"] is None else round(r["app_cost"] - r["spline_cost"], 4)
        ds = None if r["app_sell"] is None or r["spline_sell"] is None else round(r["app_sell"] - r["spline_sell"], 4)
        if show_lines or r["app_cost"] is None or (dc and abs(dc) >= 0.005) or (ds and abs(ds) >= 0.005):
            worst.append((r, dc, ds))
    if worst:
        print(f"    {'line':<8} {'item':<40} {'qty':>11} {'unit':<6} {'app cost':>11} {'sheet cost':>11} {'Δcost':>8} {'app sell':>11} {'sheet sell':>11} {'Δsell':>8}")
        for r, dc, ds in worst:
            print(f"    {r['id']:<8} {r['name'][:40]:<40} {r['qty']:>11,.3f} {str(r['unit'])[:6]:<6} {_money(r['app_cost']):>11} "
                  f"{_money(r['spline_cost']):>11} {'' if dc is None else f'{dc:+.2f}':>8} {_money(r['app_sell']):>11} "
                  f"{_money(r['spline_sell']):>11} {'' if ds is None else f'{ds:+.2f}':>8}"
                  + (f"  [{r['matched_by']}: {r['rate_issue']}]" if r['app_cost'] is None else ""))
    for n in res["notes"]:
        print(f"    note: {n}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("jobs", nargs="*", help="job folders to run (default: all)")
    ap.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="private corpus directory (outside the repo)")
    ap.add_argument("--backend", default=str(REPO_BACKEND), help="backend directory whose engine prices the jobs")
    ap.add_argument("--lines", action="store_true", help="print every line, not only the ones that differ")
    ap.add_argument("--json", help="write the full result to this file")
    ap.add_argument("--rounding", choices=("per_line", "sheet", "sheet_rows"),
                    help="force the app's rounding method for every job (default: each key's method, else sheet)")
    args = ap.parse_args(argv)
    corpus = Path(args.corpus).expanduser()
    if not corpus.is_dir():
        print(f"no corpus at {corpus} (set --corpus or OTP_PARITY_DATA)", file=sys.stderr)
        return 2
    _boot(Path(args.backend).resolve())
    folders = [corpus / j for j in args.jobs] if args.jobs else sorted(p for p in corpus.iterdir() if (p / "key.json").exists())
    results = [run_job(f, args.rounding) for f in folders]
    for res in results:
        report(res, args.lines)
    print("\nSUMMARY")
    for res in results:
        print(f"  {res['job']:<10} sent {_money(res['sent_total']):>14}  app {_money(res['app_total']):>14}  delta {res['delta']:+,.2f}")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1, default=str))
    return 0 if all(r["delta"] == 0 for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
