#!/usr/bin/env python3
"""Original synthetic fixtures; fresh processes; exact off/shadow output comparison.

No customer files, model API, database or production workspace. Measures the
existing takeoff + pricing boundary, not an estimator's time to correct errors.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]


def child(mode, repetitions, output):
    os.environ["OTP_PREMIUM_DIMENSION_SHADOW"] = mode
    os.environ["OTP_MULTI_REPLICA"] = "0"
    os.environ["OTP_COLLAB_STORE"] = "files"
    os.environ.pop("DATABASE_URL", None)
    with tempfile.TemporaryDirectory(prefix="physical-benchmark-") as folder:
        os.chdir(folder)
        os.environ["SPLINE_WORKSPACE"] = folder
        sys.path.insert(0, str(ROOT / "backend"))
        import resource
        import config
        config.WORKSPACE_DIR = Path(folder)
        import logging
        import dimension_shadow
        diagnostic_counts = {}

        class Counter(logging.Handler):
            def emit(self, record):
                if record.msg.startswith("physical_dimension_shadow"):
                    category = record.args[1]
                    diagnostic_counts[category] = diagnostic_counts.get(category, 0) + 1

        dimension_shadow.LOGGER.setLevel(logging.INFO)
        dimension_shadow.LOGGER.propagate = False
        dimension_shadow.LOGGER.addHandler(Counter())
        import pricing
        import bidsheet_export
        from openpyxl import load_workbook
        from modules.estimator_guide.engines.takeoff import run_takeoff
        from modules.estimator_guide.model import WorksheetModel

        cases = []
        for i in range(20):
            dimension, field, unit = [
                ("area", "area_sf", "sf"), ("length", "perimeter_lf", "lf"),
                ("volume", "volume_cy", "cy"), ("count", "count", "ea")][i % 4]
            case = dict(project_id="fictional-dimensions", generated_at="2026-01-01T00:00:00+00:00",
                parse_meta={"parsed_at": "2026-01-01T00:00:00+00:00"}, labor_margin_pct=0, material_margin_pct=0,
                tax_rate_pct=0, freight_rate_pct=0, scope_items=[dict(id=f"scope-{i}", trade="general",
                    measure={field: (i + 1) * 19.25}, buildup=[dict(item="Fictional item", role="finish",
                        unit=unit, basis="formula", formula_dimension=dimension, qty_formula=field,
                        waste_pct=0.05 if dimension == "area" else 0)])])
            cases.append(case)
        feed = {"source": "fictional", "items": {"fictional item": 0.1275}}

        def evaluate(case):
            model = WorksheetModel.model_validate(case)
            run_takeoff(model)
            return model, pricing.price_model(model, feed)

        cold_start = time.perf_counter_ns()
        evaluate(cases[0])
        cold_ms = (time.perf_counter_ns() - cold_start) / 1e6
        samples = []
        cpu_start = time.process_time_ns()
        for _ in range(repetitions):
            for index, case in enumerate(cases):
                start = time.perf_counter_ns()
                evaluate(case)
                samples.append({"case": index, "ms": (time.perf_counter_ns() - start) / 1e6})
        cpu_ms = (time.process_time_ns() - cpu_start) / 1e6
        outputs = []
        for index, case in enumerate(cases):
            model, priced = evaluate(case)
            # Export uses the explicitly supplied fictional rate, never a feed.
            model.finish_price_overrides = {"fictional item": 0.1275}
            path = Path(f"fixture-{index}.xlsx")
            summary = bidsheet_export.export(model, str(path))
            book = load_workbook(path)
            cells = {sheet.title: [[cell.value for cell in row] for row in sheet] for sheet in book}
            outputs.append(dict(model=model.model_dump(mode="json"), priced=priced, summary=summary, cells=cells))
        values = sorted(x["ms"] for x in samples)
        result = dict(mode=mode, cases=len(cases), repetitions=repetitions, samples=samples,
            p50_ms=statistics.median(values), p95_ms=values[max(0, int(len(values) * .95 + .9999) - 1)],
            cold_first_case_ms=cold_ms, cpu_ms=cpu_ms,
            max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            diagnostic_counts=diagnostic_counts, outputs=outputs)
        Path(output).write_text(json.dumps(result, indent=2, default=str) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=30)
    parser.add_argument("--child", choices=("0", "1"))
    args = parser.parse_args()
    args.output = args.output.resolve()
    if not 1 <= args.repetitions <= 100:
        parser.error("repetitions must be 1..100")
    if args.child is not None:
        child(args.child, args.repetitions, args.output)
        return
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for mode in ("0", "1"):
        output = args.output / f"mode-{mode}.json"
        subprocess.run([sys.executable, __file__, "--child", mode, "--repetitions", str(args.repetitions),
                        "--output", str(output)], check=True, timeout=120)
        results.append(json.loads(output.read_text()))
    assert results[0]["outputs"] == results[1]["outputs"], "saved model/pricing/export difference"
    parity = [{"case": index, "equal": before == after,
        "sha256": hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest()}
        for index, (before, after) in enumerate(zip(results[0]["outputs"], results[1]["outputs"]))]
    (args.output / "parity.json").write_text(json.dumps(parity, indent=2) + "\n")
    import csv
    with (args.output / "samples.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["mode", "case", "ms"])
        writer.writeheader()
        for result in results:
            writer.writerows({"mode": result["mode"], **row} for row in result["samples"])
    summary = dict(synthetic=True, fixture_count=20, exact_saved_pricing_xlsx_pairs=20,
        differences=0, source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        modes=[{k: v for k, v in result.items() if k not in ("samples", "outputs")} for result in results])
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
