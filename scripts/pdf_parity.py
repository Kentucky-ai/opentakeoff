#!/usr/bin/env python3
"""Capture/compare PDF migration evidence; keep private corpus output outside git.

Examples:
  python scripts/pdf_parity.py record /path/to/permitted/pdfs --output /tmp/old
  python scripts/pdf_parity.py record /path/to/permitted/pdfs --output /tmp/new --engine pdfium
  python scripts/pdf_parity.py compare /tmp/old /tmp/new --output /tmp/report.json

Full pixel buffers are saved as PNGs alongside hashes/thumbnails: a hash or a
thumbnail alone cannot establish the required regional render tolerance.
Comparisons never skip missing pages, samples, projects or measurements.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.metadata
import io
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
SCHEMA = 1
SEARCH = ("ROOM", "101", "FINISH", "SCALE", "A2.01", "BASE", "LVT", "DOOR")
LABELS = ("LVT-1", "CPT-1 · 1,250 SF", "Rubber base — 4 inch", "90 SF",
          "Transition at doorway", "verify slab depression", "A-160 p.2",
          "436 SF", "8.4 m²", "gc fixes curb", "RIVERSIDE DENTAL CLINIC")
# Production inventory: sheet_image reads type/items/width/closePath;
# ocwalk reads type for alignment. Native 'layer' is explicitly unreliable;
# compare the authoritative ocwalk attribution separately. Rects are in items.
DRAWING_KEYS = ("type", "items", "width", "closePath")
TOLERANCES = {"frame_pt": 1e-6, "text_box_pt": 0.5, "path_pt": 0.25,
              "render_mean": 2 / 255, "render_region": 8 / 255,
              "render_region_fraction": 0.005, "performance_ratio": 1.5}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def serial(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): serial(v) for k, v in value.items()}
    return [serial(v) for v in value]


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(serial(value), ensure_ascii=False, sort_keys=True, indent=2,
                               allow_nan=False) + "\n")


def timed(fn):
    start = time.perf_counter()
    value = fn()
    return value, time.perf_counter() - start


def save_render(image, folder, name):
    from PIL import Image
    image = image.convert("RGB")
    image.save(folder / f"{name}.png")
    thumb = image.copy()
    thumb.thumbnail((320, 320), Image.Resampling.LANCZOS)
    thumb.save(folder / f"{name}.thumb.png")
    return {"size": list(image.size), "pixels_sha256": digest(image.tobytes()),
            "image": f"{name}.png", "thumbnail": f"{name}.thumb.png"}


def read_page(doc, number, path, engine, reader_only=False):
    """An adapter only in the harness; production migrates through pdfdoc."""
    page = doc[number]
    import pdfdoc
    word_list, word_time = timed(lambda: pdfdoc.words(page))
    drawing_list, drawing_time = ([], 0) if reader_only else timed(lambda: pdfdoc.drawings(page))
    blocks, spans, plain = pdfdoc.blocks(page), pdfdoc.spans(page), pdfdoc.text(page)
    frame = {"rect": serial(pdfdoc.page_rect(page)), "unrotated": serial(pdfdoc.unrotated_rect(page)),
             "rotation": pdfdoc.rotation(page), "rotation_matrix": serial(pdfdoc.rotation_matrix(page)),
             "derotation_matrix": serial(pdfdoc.derotation_matrix(page))}
    render = lambda z, c: pdfdoc.render(page, zoom=z, clip=c)
    hits = {q: serial(pdfdoc.search(page, q)) for q in SEARCH}
    clip = [v * 0.5 for v in frame["unrotated"]]
    clipped_hits = {q: serial(pdfdoc.search(page, q, clip=clip)) for q in SEARCH}
    layers = None if reader_only else pdfdoc.drawing_layers(page, drawing_list)
    return {"frame": frame, "words": serial(word_list), "blocks": serial(blocks),
            "spans": serial(spans), "text": plain, "search": hits, "clipped_search": clipped_hits,
            "drawings": serial([{k: d.get(k) for k in DRAWING_KEYS} for d in drawing_list]),
            "layers": serial(layers), "timings": {"words": word_time, "drawings": drawing_time}}, render


def capture_pdf(path, folder, engine, reader_only=False):
    folder.mkdir(parents=True, exist_ok=False)
    import pdfdoc
    doc = pdfdoc.open_pdf(path, engine=engine)
    try:
        result = {"sha256": digest(path.read_bytes()), "pages": []}
        for number in range(len(doc)):
            page, render = read_page(doc, number, path, engine, reader_only=reader_only)
            page["renders"] = []
            x0, y0, x1, y1 = page["frame"]["rect"]
            crop = [x0 + (x1 - x0) * .123, y0 + (y1 - y0) * .217,
                    x0 + (x1 - x0) * .786, y0 + (y1 - y0) * .819]
            for z in (1.0, 1.75):
                for kind, clip in (("full", None), ("crop", crop)):
                    im, duration = timed(lambda: render(z, clip))
                    item = save_render(im, folder, f"p{number + 1}-{z}-{kind}")
                    item.update({"zoom": z, "clip": clip, "seconds": duration})
                    page["renders"].append(item)
            result["pages"].append(page)
        write_json(folder / "pages.json", result)
        return {"pages": len(result["pages"]), "words": sum(len(p["words"]) for p in result["pages"]),
                "drawings": sum(len(p["drawings"]) for p in result["pages"])}
    finally:
        doc.close()


def capture(args):
    paths = sorted(p for p in args.corpus.rglob("*") if p.suffix.lower() == ".pdf")
    if not paths:
        raise ValueError("corpus contains no PDFs")
    args.output.mkdir(parents=True, exist_ok=False)
    summary = {"schema": SCHEMA, "engine": args.engine, "reader_only": args.reader_only, "tolerances": TOLERANCES,
               "documents": {}, "projects": {}, "complete": False, "as_of": args.as_of,
               "provenance": {"python": sys.version, "packages": {
                   name: importlib.metadata.version(name) for name in
                   ("pypdf", "pillow", "numpy", "weasyprint")},
                   "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()}}
    for path in paths:
        key = str(path.relative_to(args.corpus))
        summary["documents"][key] = capture_pdf(path, args.output / "documents" / key, args.engine, reader_only=args.reader_only)
    import pdfdoc
    summary["text_widths"] = [{"label": label, "size": size,
                              "width": pdfdoc.string_width(label, size)}
                             for label in LABELS for size in (7.5, 8.5, 11, 13)]
    summary["engine_version"] = pdfdoc.engine_version(args.engine)
    if args.projects:
        project_dir = args.output / "projects"
        subprocess.run([sys.executable, str(ROOT / "scripts/pdf_parity_projects.py"), "record",
                        str(args.projects.resolve()), str(project_dir.resolve()), "--as-of", args.as_of],
                       env={**os.environ, "OTP_PDF_ENGINE": args.engine}, check=True)
        summary["projects"] = json.loads((project_dir / "projects.json").read_text())
    summary["complete"] = True
    write_json(args.output / "summary.json", summary)
    # Counts only on stdout: safe to quote in a PR for a private corpus.
    print(json.dumps({"documents": len(paths), "projects": len(summary["projects"]),
                      "pages": sum(d["pages"] for d in summary["documents"].values()),
                      "words": sum(d["words"] for d in summary["documents"].values()),
                      "drawings": sum(d["drawings"] for d in summary["documents"].values())}))


def near(old, new, tolerance):
    if isinstance(old, bool) or isinstance(new, bool):
        return type(old) is type(new) and old == new
    if isinstance(old, (int, float)) and isinstance(new, (int, float)):
        return math.isfinite(old) and math.isfinite(new) and abs(old - new) <= tolerance
    if isinstance(old, dict) and isinstance(new, dict):
        return old.keys() == new.keys() and all(near(old[k], new[k], tolerance) for k in old)
    if isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)):
        return len(old) == len(new) and all(near(a, b, tolerance) for a, b in zip(old, new))
    return type(old) is type(new) and old == new


def reader_match(kind, old, new, tolerance):
    if kind in {"words", "blocks"}:
        return len(old) == len(new) and all(near(a[:4], b[:4], tolerance) and a[4:] == b[4:]
                                            for a, b in zip(old, new))
    if kind == "drawings":
        return len(old) == len(new) and all(a.keys() == b.keys() and all(
            near(a[k], b[k], tolerance) if k in {"items", "rect"} else a[k] == b[k]
            for k in a) for a, b in zip(old, new))
    return near(old, new, tolerance)


def largest_region_fraction(mask):
    """Largest 8-connected region, using row spans rather than per-pixel BFS."""
    import numpy as np
    parents, areas, previous = [], [], []

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for row in mask:
        edges = np.flatnonzero(np.diff(np.r_[False, row, False]))
        current, cursor = [], 0
        for start, stop in zip(edges[::2], edges[1::2]):
            label = len(parents)
            parents.append(label)
            areas.append(int(stop - start))
            while cursor < len(previous) and previous[cursor][1] < start:
                cursor += 1
            j = cursor
            while j < len(previous) and previous[j][0] <= stop:
                other = root(previous[j][2])
                target = root(label)
                if other != target:
                    parents[other] = target
                    areas[target] += areas[other]
                j += 1
            current.append((int(start), int(stop), label))
        previous = current
    return max((areas[i] for i in range(len(parents)) if root(i) == i), default=0) / mask.size


def compare_image(old_path, new_path, diff_path):
    import numpy as np
    from PIL import Image
    with Image.open(old_path) as im:
        old = np.array(im.convert("RGB"), dtype=np.int16)
    with Image.open(new_path) as im:
        new = np.array(im.convert("RGB"), dtype=np.int16)
    if old.shape != new.shape:
        return {"passed": False, "reason": "pixel dimensions differ"}
    delta = np.abs(old - new)
    mean = float(delta.mean()) / 255
    # The contract limits each region, not the sum of disconnected regions.
    # Keep total affected area in the evidence as well, without changing limits.
    changed = delta.max(axis=2) > 8
    fraction = largest_region_fraction(changed)
    total_fraction = float(changed.mean())
    passed = mean <= TOLERANCES["render_mean"] and fraction <= TOLERANCES["render_region_fraction"]
    result = {"passed": passed, "mean": mean, "affected_fraction": fraction, "total_affected_fraction": total_fraction,
              "exact": not bool(delta.any())}
    if not passed:
        diff_path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.minimum(delta * 8, 255).astype(np.uint8)).save(diff_path)
        result["diff_image"] = str(diff_path)
    return result


def compare(args):
    old = json.loads((args.baseline / "summary.json").read_text())
    new = json.loads((args.candidate / "summary.json").read_text())
    cross_host = getattr(args, "cross_host", False)
    reader_only = bool(old.get("reader_only") or new.get("reader_only"))
    report = {"passed": True, "release_checks_complete": not reader_only and not cross_host and not getattr(args, "skip_performance", False),
              "compared": {}, "exact": {}, "differences": [], "timings": {}}

    def check(kind, page, passed, exact=None, detail=None):
        report["compared"][kind] = report["compared"].get(kind, 0) + 1
        report["exact"][kind] = report["exact"].get(kind, 0) + int(passed if exact is None else exact)
        if not passed:
            report["passed"] = False
            report["differences"].append({"page": page, "tool": kind, "detail": detail})

    check("inventory", "corpus", bool(old.get("complete") and new.get("complete")
          and old["schema"] == new["schema"] == SCHEMA and old["documents"]
          and old["documents"].keys() == new["documents"].keys()))
    for key in old["documents"].keys() & new["documents"].keys():
        a_dir, b_dir = args.baseline / "documents" / key, args.candidate / "documents" / key
        a = json.loads((a_dir / "pages.json").read_text())
        b = json.loads((b_dir / "pages.json").read_text())
        check("source_hash", key, a["sha256"] == b["sha256"])
        check("page_count", key, len(a["pages"]) == len(b["pages"]))
        for n, (ap, bp) in enumerate(zip(a["pages"], b["pages"]), 1):
            page = f"{key}#{n}"
            for kind, tol in (("frame", 1e-6), ("words", .5), ("blocks", .5), ("spans", .5),
                              ("search", .5), ("clipped_search", .5), ("drawings", .25),
                              ("layers", 0), ("text", 0)):
                if reader_only and kind in {"drawings", "layers"}:
                    continue
                # Counts, identifiers, word order and text are exact; only
                # coordinate floats have tolerance (indices are integers).
                check(kind, page, reader_match(kind, ap[kind], bp[kind], tol), ap[kind] == bp[kind])
            check("render_count", page, len(ap["renders"]) == len(bp["renders"]))
            for ri, (ar, br) in enumerate(zip(ap["renders"], bp["renders"])):
                check("render_arguments", page, (ar["clip"], ar["zoom"], ar["size"]) ==
                      (br["clip"], br["zoom"], br["size"]))
                detail = compare_image(a_dir / ar["image"], b_dir / br["image"],
                                       args.output.parent / "diffs" / key / f"p{n}-r{ri}.png")
                check("renders", page, detail["passed"], detail.get("exact", False), detail)
                for timings, sample in ((ap, ar), (bp, br)):
                    timings["timings"]["renders"] = timings["timings"].get("renders", 0) + sample["seconds"]
            for tool in (("words", "renders") if reader_only else ("words", "drawings", "renders")):
                totals = report["timings"].setdefault(tool, {"baseline_seconds": 0, "candidate_seconds": 0})
                totals["baseline_seconds"] += ap["timings"][tool]
                totals["candidate_seconds"] += bp["timings"][tool]
    check("width_count", "Helvetica", len(old["text_widths"]) == len(new["text_widths"]))
    for a, b in zip(old["text_widths"], new["text_widths"]):
        check("text_width", "Helvetica", a["label"] == b["label"] and a["size"] == b["size"]
              and abs(a["width"] - b["width"]) <= .01, a == b)
    if not reader_only:
        check("project_inventory", "projects", old["projects"].keys() == new["projects"].keys())
    for key in old["projects"].keys() & new["projects"].keys():
        from pdf_parity_projects import compare_project
        compare_project(args.baseline / "projects" / key, args.candidate / "projects" / key,
                        args.output.parent / "diffs" / key, check, cross_host=cross_host)
    for tool, totals in report["timings"].items():
        totals["ratio"] = totals["candidate_seconds"] / max(1e-9, totals["baseline_seconds"])
        # Timings are only comparable when both captures ran on one executor.
        if not getattr(args, "skip_performance", False):
            check("performance", tool, totals["ratio"] <= 1.5, detail=totals)
    report["release_checks_complete"] &= report["passed"] and bool(old["projects"])
    write_json(args.output, report)
    print(json.dumps({k: report[k] for k in ("passed", "release_checks_complete", "compared", "exact", "timings")}))
    return 0 if report["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    record = sub.add_parser("record")
    record.add_argument("corpus", type=Path)
    record.add_argument("--output", type=Path, required=True)
    record.add_argument("--engine", choices=("pymupdf", "pdfium"), default="pymupdf")
    record.add_argument("--reader-only", action="store_true", help="PDF-2 reader evidence only; cannot pass the full release gate")
    record.add_argument("--projects", type=Path, help="copied fixture project folders; never live workspace")
    record.add_argument("--as-of", default=datetime.date.today().isoformat(), help="freeze export dates (YYYY-MM-DD)")
    diff = sub.add_parser("compare")
    diff.add_argument("baseline", type=Path)
    diff.add_argument("candidate", type=Path)
    diff.add_argument("--output", type=Path, required=True)
    diff.add_argument("--skip-performance", action="store_true",
                      help="ignore timing ratios (captures from different machines)")
    diff.add_argument("--cross-host", action="store_true",
                      help="diagnostics only: compare proposal content without claiming visual parity")
    args = parser.parse_args()
    try:
        return capture(args) if args.command == "record" else compare(args)
    except (OSError, ValueError, KeyError, ImportError, subprocess.CalledProcessError) as exc:
        print(f"Parity run incomplete: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
