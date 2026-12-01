#!/usr/bin/env python3
"""Measure the current reviewed importer in disposable workspaces, without HTTP/model calls.

One fresh subprocess per sample bounds execution time and separates peak RSS.
This is a technical control, not an estimator usability or deployment benchmark.
Never accepts customer inputs. Source generation is outside the timed section.
"""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal
import hashlib
import io
import json
import math
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "backend/tests/fixtures/premium_stages/costbook.json"


def source(kind, count):
    fixture = json.loads(FIXTURE.read_text())
    rows = fixture["rows"] if count == 3 else [
        [f"Fictional item {i:05}", f"{i:08}", "sf", "12.50"] for i in range(count)
    ]
    if kind == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(fixture["headers"])
        writer.writerows(rows)
        return stream.getvalue().encode(), rows
    if kind in ("ods", "xlsm"):
        sys.path.insert(0, str(ROOT / "backend/tests"))
        from legacy_spreadsheet_fixtures import ods, xlsm
        values = [fixture["headers"], *rows]
        return (ods([("Costs", values)]) if kind == "ods" else xlsm(values)), rows
    import openpyxl
    wb = openpyxl.Workbook(write_only=True)
    sheet = wb.create_sheet("Costs")
    sheet.append(fixture["headers"])
    for row in rows:
        sheet.append(row)
    stream = io.BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue(), rows


def sample(kind, count):
    # Set before importing config: never open the operator's workspace/DB.
    with tempfile.TemporaryDirectory(prefix="premium-stages-") as folder:
        os.environ.update(SPLINE_WORKSPACE=folder, OTP_COLLAB_STORE="files", OTP_MULTI_REPLICA="0")
        os.environ["OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS"] = "1" if kind in ("ods", "xlsm") else "0"
        os.environ.pop("DATABASE_URL", None)
        sys.path.insert(0, str(ROOT / "backend"))
        import config
        import costbook
        import company_library as lib
        config.WORKSPACE_DIR = Path(folder)
        data, rows = source(kind, count)
        start = time.perf_counter()
        cpu_start = time.process_time()
        result = {"format": kind, "rows": count, "bytes": len(data), "outcome": "error"}
        try:
            preview = costbook.preview("items", data, "synthetic." + kind, by="synthetic-benchmark")
            preview_end = time.perf_counter()
            assert not preview["row_errors"], preview["row_errors"]
            assert not costbook.load()["items"], "preview wrote live records"
            receipt = costbook.commit(preview["preview_id"])
            commit_end = time.perf_counter()
            assert receipt["applied"]
            actual = sorted(costbook.load()["items"].values(), key=lambda row: row["name"])
            expected = (json.loads(FIXTURE.read_text())["expected"] if count == 3 else [
                {"name": r[0], "code": r[1], "unit": r[2], "unit_cost": r[3]} for r in rows
            ])
            expected = sorted(expected, key=lambda row: row["name"])
            assert len(actual) == len(expected)
            for stored, wanted in zip(actual, expected):
                for key in ("name", "code", "unit"):
                    assert stored[key] == wanted[key], (key, stored[key], wanted[key])
                assert Decimal(str(stored["unit_cost"])) == Decimal(wanted["unit_cost"])
            assert not costbook.commit(preview["preview_id"])["applied"], "duplicate application"
            audit = json.loads((lib.root() / "costbook_imports" / preview["preview_id"] / "preview.json").read_text())
            assert audit["sha256"] == hashlib.sha256(data).hexdigest()
            assert audit["committed_at"] and audit["by"] == "synthetic-benchmark"
            assert audit["candidate_revision"] == costbook.revision()
            original = lib.root() / "costbook_imports" / preview["preview_id"] / "source"
            assert original.read_bytes() == data
            result.update(outcome="exact", preview_ms=(preview_end-start)*1000,
                          commit_ms=(commit_end-preview_end)*1000)
        except lib.LibraryError as exc:
            if count <= costbook.MAX_ROWS or exc.status != 422:
                raise
            assert not costbook.load()["items"], "limit refusal partially wrote records"
            result.update(outcome="expected_limit_refusal", status=exc.status)
        result.update(total_ms=(time.perf_counter()-start)*1000,
                      cpu_ms=(time.process_time()-cpu_start)*1000,
                      peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                      peak_reader_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                      reader_cpu_ms=1000 * (resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime + resource.getrusage(resource.RUSAGE_CHILDREN).ru_stime))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("/tmp/premium-stages-benchmark"))
    parser.add_argument("--rows", type=int, nargs="+", default=[3, 200, 2000, 10000, 50000])
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--formats", nargs="+", choices=["csv", "xlsx", "ods", "xlsm"], default=["csv", "xlsx"])
    parser.add_argument("--sample", choices=["csv", "xlsx", "ods", "xlsm"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.sample:
        print(json.dumps(sample(args.sample, args.rows[0])))
        return
    if args.trials < 3 or any(n < 1 or n > 50000 for n in args.rows):
        parser.error("use >=3 trials and synthetic row counts from 1 to 50000")
    args.output.mkdir(parents=True, exist_ok=True)
    samples = []
    for kind in args.formats:
        for count in args.rows:
            for trial in range(1, args.trials + 1):
                completed = subprocess.run([sys.executable, __file__, "--sample", kind,
                                            "--rows", str(count)], capture_output=True, text=True,
                                           timeout=args.timeout, check=True)
                samples.append({"trial": trial, **json.loads(completed.stdout)})
    columns = ["trial", "format", "rows", "bytes", "outcome", "status", "preview_ms", "commit_ms", "total_ms", "cpu_ms", "peak_rss_kib", "peak_reader_rss_kib", "reader_cpu_ms"]
    with (args.output / "samples.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(samples)
    summary = []
    for kind in args.formats:
        for count in args.rows:
            group = [s for s in samples if s["format"] == kind and s["rows"] == count]
            totals = sorted(s["total_ms"] for s in group)
            summary.append({"format": kind, "rows": count, "n": len(group),
                            "outcome": group[0]["outcome"],
                            "p50_total_ms": totals[math.ceil(len(totals)*.5)-1],
                            "p95_total_ms": totals[math.ceil(len(totals)*.95)-1],
                            "min_total_ms": min(totals), "max_total_ms": max(totals),
                            "max_peak_rss_kib": max(s["peak_rss_kib"] for s in group),
                            "max_peak_reader_rss_kib": max(s["peak_reader_rss_kib"] for s in group)})
    metadata = {"schema": "premium-stages-benchmark.v1", "python": sys.version,
                "platform": platform.platform(), "cpu_count": os.cpu_count(),
                "head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
                "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in [
                    "scripts/premium_stages/benchmark_imports.py", "backend/costbook.py", "backend/costbook_imports.py",
                    "backend/legacy_spreadsheets.py", "backend/legacy_spreadsheet_worker.py"] if (ROOT / name).exists()},
                "cache": "Fresh interpreter/workspace each sample; OS page cache uncontrolled.",
                "timing": "Source generation and module import excluded; total includes verification/retry/audit.",
                "quantiles": "Nearest rank; n=3 is descriptive, not a production latency estimate.",
                "scope": "Files storage, synthetic original data, no network or model calls; no browser.",
                "summary": summary}
    (args.output / "summary.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
