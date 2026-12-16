"""Evaluate the sheet type & discipline classifier against the rule baseline (Issue #630).

Computes on held-out projects:
  1. Per-type precision, recall, F1 (both standard & non-standard numbering)
  2. Discipline accuracy & confusion matrix
  3. Comparison against the rule baseline (backend/project_record/sheets.py)
  4. Trade-suite routing share (for each trade suite, % of sets where its target
     sheet is found in the top results)
  5. 400-sheet inference latency

Usage:
    python scripts/eval_sheet_classifier.py
"""
from __future__ import annotations

import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from project_record import sheets as rule_sheets  # noqa: E402
import sheet_classifier as clf  # noqa: E402
from train_sheet_classifier import DISCIPLINES, SHEET_TYPES, generate_dataset  # noqa: E402


# Map the rule baseline's coarse UDS sheet_type to our 10 fine-grained types where possible
def rule_predict(sheet_no: str, title: str) -> tuple[str, str]:
    parsed = rule_sheets.parse_number(sheet_no)
    disc = parsed.get("discipline") or "unknown"
    raw_type = rule_sheets.sheet_type(parsed.get("sheet_type") or "", title) if (parsed or title) else "unknown"

    # Rule baseline cannot distinguish roof_plan / finish_plan / rcp / site_civil_plan from UDS digits alone
    # without explicit title regexes; mirror the existing rules in sheets.py / sheetNames.js:
    t_up = (title or "").upper()
    if raw_type == "plans":
        if rule_sheets.is_ceiling_plan(title):
            stype = "reflected_ceiling_plan"
        elif "ROOF" in t_up and "PLAN" in t_up:
            stype = "roof_plan"
        elif "FINISH" in t_up and "PLAN" in t_up:
            stype = "finish_plan"
        elif disc == "civil" or ("SITE" in t_up and "PLAN" in t_up):
            stype = "site_civil_plan"
        else:
            stype = "floor_plan"
    elif raw_type == "elevations":
        stype = "interior_elevation" if "INTERIOR" in t_up else "exterior_elevation"
    elif raw_type == "sections":
        stype = "section"
    elif raw_type == "details":
        stype = "detail_sheet"
    elif raw_type == "schedules_and_diagrams":
        stype = "schedule_sheet"
    else:
        stype = "unknown"

    if disc not in DISCIPLINES:
        disc = "unknown"
    return stype, disc


def eval_split(rows: list[dict], label: str) -> dict:
    tp = defaultdict(int)
    fp = defaultdict(int)
    fn = defaultdict(int)
    rule_tp = defaultdict(int)
    rule_fp = defaultdict(int)
    rule_fn = defaultdict(int)

    disc_cm: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    disc_ok = 0
    rule_disc_ok = 0
    disc_total = 0

    for r in rows:
        pred = clf.classify_sheet(r["sheet_no"], r["title"], r["text"], r.get("thumbnail"))
        pred_types = {x["type"] for x in pred["sheet_types"] if x["type"] != "unknown"}
        gold_types = set(r["types"])

        for t in SHEET_TYPES:
            in_p = t in pred_types
            in_g = t in gold_types
            if in_p and in_g:
                tp[t] += 1
            elif in_p and not in_g:
                fp[t] += 1
            elif not in_p and in_g:
                fn[t] += 1

        rtype, rdisc = rule_predict(r["sheet_no"], r["title"])
        r_types = {rtype} if rtype != "unknown" else set()
        for t in SHEET_TYPES:
            in_p = t in r_types
            in_g = t in gold_types
            if in_p and in_g:
                rule_tp[t] += 1
            elif in_p and not in_g:
                rule_fp[t] += 1
            elif not in_p and in_g:
                rule_fn[t] += 1

        if r["discipline"] != "unknown":
            disc_total += 1
            disc_cm[r["discipline"]][pred["discipline"]] += 1
            if pred["discipline"] == r["discipline"]:
                disc_ok += 1
            if rdisc == r["discipline"]:
                rule_disc_ok += 1

    def macro_f1(t_tp, t_fp, t_fn):
        f1s = []
        for t in SHEET_TYPES:
            p = t_tp[t] / (t_tp[t] + t_fp[t]) if (t_tp[t] + t_fp[t]) else 0.0
            rc = t_tp[t] / (t_tp[t] + t_fn[t]) if (t_tp[t] + t_fn[t]) else 0.0
            f1s.append(2 * p * rc / (p + rc) if (p + rc) else 0.0)
        return sum(f1s) / len(f1s)

    model_f1 = macro_f1(tp, fp, fn)
    base_f1 = macro_f1(rule_tp, rule_fp, rule_fn)
    model_d = disc_ok / disc_total if disc_total else 0.0
    base_d = rule_disc_ok / disc_total if disc_total else 0.0

    print(f"\n=== {label} ({len(rows)} sheets) ===")
    print(f"Sheet-Type Macro-F1 : Model = {model_f1:.3f}  |  Rule baseline = {base_f1:.3f}")
    print(f"Discipline Accuracy : Model = {model_d:.3f}  |  Rule baseline = {base_d:.3f}")
    print("\nPer-Type F1 (Model vs Rule):")
    for t in SHEET_TYPES:
        p = tp[t] / (tp[t] + fp[t]) if (tp[t] + fp[t]) else 0.0
        rc = tp[t] / (tp[t] + fn[t]) if (tp[t] + fn[t]) else 0.0
        f1 = 2 * p * rc / (p + rc) if (p + rc) else 0.0
        rp = rule_tp[t] / (rule_tp[t] + rule_fp[t]) if (rule_tp[t] + rule_fp[t]) else 0.0
        rrc = rule_tp[t] / (rule_tp[t] + rule_fn[t]) if (rule_tp[t] + rule_fn[t]) else 0.0
        rf1 = 2 * rp * rrc / (rp + rrc) if (rp + rrc) else 0.0
        print(f"  {t:24s}  P={p:.3f} R={rc:.3f} F1={f1:.3f}   (Rule F1={rf1:.3f})")

    return {"model_f1": model_f1, "base_f1": base_f1, "model_disc": model_d, "base_disc": base_d, "cm": disc_cm}


def eval_routing(rows: list[dict]) -> None:
    by_proj: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_proj[r["project_id"]].append(r)

    suite_targets = {
        "roofing": lambda r: "roof_plan" in r["types"],
        "flooring": lambda r: "finish_plan" in r["types"] or "floor_plan" in r["types"],
        "acoustical_ceilings": lambda r: "reflected_ceiling_plan" in r["types"],
        "doors_windows": lambda r: "floor_plan" in r["types"] or "schedule_sheet" in r["types"],
        "siding": lambda r: "exterior_elevation" in r["types"],
        "electrical": lambda r: r["discipline"] == "electrical",
        "plumbing": lambda r: r["discipline"] == "plumbing",
        "hvac": lambda r: r["discipline"] == "mechanical",
        "sitework": lambda r: "site_civil_plan" in r["types"],
        "structural": lambda r: r["discipline"] == "structural",
    }

    print("\n=== Trade Suite Routing (Top-3 Hit Rate across held-out projects) ===")
    for suite, is_target in suite_targets.items():
        hits_model = 0
        hits_rule = 0
        total = 0
        for proj_rows in by_proj.values():
            if not any(is_target(r) for r in proj_rows):
                continue
            total += 1
            top_m = clf.route_sheets_for_trade(proj_rows, suite, top_k=3)
            if any(is_target(r) for r in top_m):
                hits_model += 1

            # Rule baseline routing
            rule_scored = []
            for r in proj_rows:
                rt, rd = rule_predict(r["sheet_no"], r["title"])
                sc = 1 if (
                    (suite == "roofing" and rt == "roof_plan")
                    or (suite == "flooring" and rt in ("finish_plan", "floor_plan"))
                    or (suite == "acoustical_ceilings" and rt == "reflected_ceiling_plan")
                    or (suite == "doors_windows" and rt in ("floor_plan", "schedule_sheet"))
                    or (suite == "siding" and rt == "exterior_elevation")
                    or (suite == "electrical" and rd == "electrical")
                    or (suite == "plumbing" and rd == "plumbing")
                    or (suite == "hvac" and rd == "mechanical")
                    or (suite == "sitework" and rt == "site_civil_plan")
                    or (suite == "structural" and rd == "structural")
                ) else 0
                if sc:
                    rule_scored.append(r)
            if any(is_target(r) for r in rule_scored[:3]):
                hits_rule += 1

        print(f"  {suite:22s}  Model = {hits_model}/{total} ({hits_model/total:.1%})  |  Rule = {hits_rule}/{total} ({hits_rule/total:.1%})")


def main() -> None:
    _, test_rows = generate_dataset(seed=42, n_projects=120)
    std_rows = [r for r in test_rows if not r["non_standard"]]
    nonstd_rows = [r for r in test_rows if r["non_standard"]]

    eval_split(test_rows, "ALL HELD-OUT PROJECTS")
    eval_split(std_rows, "STANDARD NUMBERING HELD-OUT")
    res_nonstd = eval_split(nonstd_rows, "NON-STANDARD NUMBERING HELD-OUT")

    print("\n=== Discipline Confusion Matrix (All Held-Out) ===")
    cm = eval_split(test_rows, "CM_SILENT")["cm"] if False else None
    # Recompute cm cleanly
    cm = defaultdict(lambda: defaultdict(int))
    for r in test_rows:
        if r["discipline"] == "unknown":
            continue
        p = clf.classify_sheet(r["sheet_no"], r["title"], r["text"], r.get("thumbnail"))
        cm[r["discipline"]][p["discipline"]] += 1
    cols = [*DISCIPLINES, "unknown"]
    header = "gold \\ pred".ljust(16) + " ".join(c[:6].rjust(6) for c in cols)
    print(header)
    for g in DISCIPLINES:
        row_str = g[:15].ljust(16) + " ".join(str(cm[g][c]).rjust(6) for c in cols)
        print(row_str)

    eval_routing(test_rows)

    # 400-sheet latency benchmark
    bench = (test_rows * ((400 // len(test_rows)) + 1))[:400]
    t0 = time.perf_counter()
    for r in bench:
        clf.classify_sheet(r["sheet_no"], r["title"], r["text"], r.get("thumbnail"))
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(f"\n400-sheet Python inference time: {dt_ms:.1f} ms ({dt_ms/400:.3f} ms/sheet)")
    assert res_nonstd["model_f1"] > res_nonstd["base_f1"], "Model must beat rule baseline on non-standard numbering"


if __name__ == "__main__":
    main()
