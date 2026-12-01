"""Use cited deterministic reads before model extraction, with conservative coverage."""
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import tempfile

from .launch import run_json
from .settings import SETTINGS

FACT_LIMIT = 1024 * 1024


def _words(text):
    return Counter(re.findall(r"[\w]+", str(text).upper()))


def _contains(outer, inner):
    return all(0 <= value <= 1 for value in inner) and (
        inner[0] >= outer[0]-.001 and inner[1] >= outer[1]-.001
        and inner[2] <= outer[2]+.001 and inner[3] <= outer[3]+.001)


def prepare_model_inputs(pdfs: list[dict], project_id: str, *, facts_only=False) -> tuple[list[dict], dict]:
    """Unavailable/stale/uncertain index retains the historical complete input.

    Only native-text, complete grid regions are removed, in a separate copy.
    Specs, unknown text, images and partially covered form objects stay available.
    Facts retain original sheet/box citations even when model inputs are split.
    """
    report = {"status": "unavailable", "files": [], "facts": 0, "objects_removed": 0,
              "model_pages_share": 1.0, "pages_omitted": 0, "usage_source": "ai_calls.jsonl"}
    if SETTINGS.modes["vectorgrid"] != "on":
        report["status"] = "off"
        return pdfs, report
    try:
        import plan_index
        import store
        project = store.PROJECTS_DIR / project_id
        record = store.get_project(project_id) or {}
        if plan_index.is_stale(project, record):
            return pdfs, {**report, "status": "stale"}
        graph = plan_index.graph(project)
        if not graph or not graph.get("available"):
            return pdfs, report
    except Exception:
        return pdfs, report
    prepared = []
    page_counts = {id(source): source.get("pages") if type(source.get("pages")) is int
                   and source["pages"] >= 0 else None for source in pdfs}
    for source in pdfs:
        entry = {"name": source["name"], "status": "unchanged", "regions": 0}
        report["files"].append(entry)
        if source.get("kind") != "plan":
            prepared.append(source)
            continue
        try:
            original = base64.b64decode(source["b64"], validate=True)
            if hashlib.sha256(original).hexdigest() != source.get("sha256"):
                entry["status"] = "source_mismatch"
                prepared.append(source)
                continue
            pages = plan_index.pages_for(project, source["sha256"])
            if not pages:
                prepared.append(source)
                continue
            if page_counts[id(source)] is None:
                page_counts[id(source)] = len(pages)
            facts, regions, covered_cells, covered_texts = [], {}, {}, {}
            for page in pages:
                key = plan_index.sheet_key(source["name"], page["page"])
                if source.get("selected_sheets") is not None and key not in source["selected_sheets"]:
                    continue
                if page.get("rotation") or any(e.get("status") in {"failed", "partial"}
                                               for e in page.get("reading", {}).get("engines", [])):
                    continue
                page_items = page.get("items", [])
                item_sources = page.get("item_sources", ["text"] * len(page_items))
                candidates = [("sheet_number", page.get("sheet_no"), None)]
                candidates.extend(("tag", tag.get("text"), tag.get("bbox"))
                                  for tag in graph.get("tags", []) if tag.get("sheet") == key and tag.get("source") == "exact")
                for kind, value, citation in candidates:
                    # Explicit selections retain every original PDF object.
                    # Repeating hundreds of already-visible tag snippets adds
                    # no source information and can crowd out exact table cells.
                    if facts_only and kind == 'tag':
                        continue
                    if not value:
                        continue
                    matches = [item for i, item in enumerate(page_items) if item_sources[i] == "text"
                               and _words(item[0]) == _words(value)
                               and (citation is None or _contains(citation, item[1:5]))]
                    for item in matches:
                        facts.append({"type":kind, "value":value, "sheet":key,
                                      "bbox":item[1:5], "source":"native_text"})
                for table in _table_candidates(page, graph, key):
                    box = table.get("region")
                    if table.get("sheet") != key or table.get("provenance") != "vectorgrid" or table.get("read_from_picture"):
                        continue
                    if not isinstance(box, list) or len(box) != 4:
                        continue
                    native = next((grid for grid in page.get("grid_reply", {}).get("tables", [])
                                   if len(grid.get("bbox", [])) == 4 and all(abs(grid["bbox"][i] /
                                       (page["w"] if i % 2 == 0 else page["h"]) - box[i]) < .002 for i in range(4))), None)
                    if not native or native.get("ocr") or native.get("raster"):
                        continue
                    complete = _words(" ".join(cell.get("text", "") for cell in native.get("cells", [])))
                    inside = [(i, item) for i, item in enumerate(page.get("items", [])) if _contains(box, item[1:5])]
                    sources = page.get("item_sources", ["text"] * len(page.get("items", [])))
                    if not inside or any(sources[i] != "text" for i, item in inside):
                        continue
                    observed = _words(" ".join(item[0] for _, item in inside))
                    if observed - complete:  # unknown notes in this region must still go to the model
                        continue
                    facts.append({"type": "table", "sheet": key, "sheet_number": page.get("sheet_no"),
                                  "region": box, "source": "native_vectorgrid", "table": table,
                                  "raw_cells": [{"text": cell.get("text", ""), "row": cell.get("row"),
                                                 "column": cell.get("col"), "row_span": max(1, cell.get("rowSpan", 1)),
                                                 "column_span": max(1, cell.get("colSpan", 1)), "bbox": [cell["bbox"][i]/
                                                 (page["w"] if i%2 == 0 else page["h"]) for i in range(4)]}
                                                for cell in native["cells"]]})
                    regions.setdefault(str(page["page"]), []).append(box)
                    covered_texts.setdefault(str(page["page"]), []).append(
                        " ".join(cell.get("text", "") for cell in native["cells"]))
                    covered_cells.setdefault(str(page["page"]), []).extend(
                        [cell["bbox"][i] / (page["w"] if i % 2 == 0 else page["h"]) for i in range(4)]
                        for cell in native["cells"] if len(cell.get("bbox", [])) == 4)
            if not facts or len(json.dumps(facts)) > FACT_LIMIT:
                entry["status"] = "no_complete_regions" if not facts else "facts_limit"
                prepared.append(source)
                continue
            copy, removed = original, 0
            page_map = list(range(1, len(pages) + 1))
            omitted = []
            if regions and not facts_only:
                with tempfile.TemporaryDirectory(prefix="otp-model-input-") as work:
                    src, dst = Path(work)/"original.pdf", Path(work)/"model.pdf"
                    src.write_bytes(original)
                    result = run_json("model-regions", "backend.reading.sidecar.model_regions",
                                      input_value={"src":str(src), "dst":str(dst), "regions":regions,
                                                   "cells": covered_cells, "texts": covered_texts}, timeout_kind="cad")
                    copy, removed = dst.read_bytes(), result["objects_removed"]
                    page_map, omitted = result["model_page_map"], result["pages_omitted"]
                    page_counts[id(source)] = result["original_pages"]
            entry.update(status="facts_supplied", regions=sum(map(len, regions.values())), objects_removed=removed,
                         original_bytes=len(original), model_bytes=len(copy), pages_omitted=len(omitted),
                         model_page_map=page_map)
            prepared.append({**source, "b64":base64.b64encode(copy).decode(), "deterministic_facts":facts,
                             "native_facts_only": facts_only,
                             "original_file": source["name"], "model_page_map": page_map,
                             "pages": len(page_map), "model_skip_document": not page_map})
            report["facts"] += len(facts)
            report["objects_removed"] += removed
            report["pages_omitted"] += len(omitted)
        except Exception as error:
            entry.update(status="fallback", reason=type(error).__name__)
            prepared.append(source)
    known_counts = [count for count in page_counts.values() if count is not None]
    original_page_count = sum(known_counts)
    if report["pages_omitted"]:
        report["model_pages_share"] = ((original_page_count - report["pages_omitted"]) / original_page_count
                                      if len(known_counts) == len(pdfs) and original_page_count else None)
    report["page_counts_complete"] = len(known_counts) == len(pdfs)
    return prepared, {**report, "status": "prepared" if report["facts"] else "no_complete_regions"}


def facts_for_selection(source, sheets):
    """Filter explicit chunks only; legacy omitted-page facts must remain available."""
    selected = set(sheets)
    return [fact for fact in source.get("deterministic_facts", []) if fact.get("sheet") in selected]


def compact_facts(facts):
    """Retain original cell coordinates and blank cells without duplicating parsed rows.

    Full bounding boxes remain in the source index and server evidence. The table
    region and row/column coordinates let tools retrieve exact cell citations.
    """
    out = []
    for fact in facts:
        if fact.get("type") != "table" or "raw_cells" not in fact:
            out.append(fact)
            continue
        table = fact.get("table", {})
        out.append({**{key: fact[key] for key in ("type", "sheet", "sheet_number", "region", "source") if key in fact},
                    "table_id": table.get("id"), "title": table.get("title"),
                    "cells": [[cell.get("row"), cell.get("column"), cell.get("text", "")]
                              for cell in fact["raw_cells"]],
                    "cell_spans": [[cell.get("row"), cell.get("column"), cell.get("row_span", 1), cell.get("column_span", 1)]
                                   for cell in fact["raw_cells"] if cell.get("row_span", 1) > 1 or cell.get("column_span", 1) > 1]})
    return out


def _table_candidates(page, graph, sheet):
    """Include native grids even when semantic schedule classification misses them.

    The caller independently verifies native cells and complete region coverage.
    Classification is not authority to drop an otherwise readable trade's table.
    """
    candidates = [table for table in graph.get('tables', []) if table.get('sheet') == sheet]
    for grid in page.get('grid_reply', {}).get('tables', []):
        if grid.get('ocr') or grid.get('raster') or not grid.get('cells') or len(grid.get('bbox', [])) != 4:
            continue
        box = [value / (page['w'] if i % 2 == 0 else page['h']) for i, value in enumerate(grid['bbox'])]
        if any(len(table.get('region', [])) == 4 and
               all(abs(table['region'][i] - box[i]) < .002 for i in range(4))
               and table.get('provenance') == 'vectorgrid' and not table.get('read_from_picture')
               for table in candidates):
            continue
        identity = json.dumps([sheet, box], sort_keys=True).encode()
        candidates.append({'id': 'native-table-' + hashlib.sha256(identity).hexdigest()[:20],
                           'sheet': sheet, 'region': box, 'provenance': 'vectorgrid',
                           'title': '', 'rows': [], 'native_grid_unclassified': True})
    return candidates
