"""Current-project index views with explicit coverage for the reading tools."""
from pathlib import Path
import re

from .settings import SETTINGS



def _plan_reading_env() -> dict:
    """The reading CLI's environment. It answers from what it is handed (the index's tables, or the tables found on the
    sheets' own text layer) and opens no plan itself, so it is not gated (owner 2026-11-21: anything the agent could do
    itself is free); the grant lets any helper it loads read the handed pages."""
    import os
    try:
        import plan_reading
    except ModuleNotFoundError as error:
        if error.name != "plan_reading":
            raise
        from backend import plan_reading
    return {**os.environ, plan_reading.GRANT_ENV: "1"}

def cited_title_block(page: dict, title: str | None) -> dict | None:
    """Cite premium's existing title only where current literal index words prove it."""
    if not title:
        return None
    normalize=lambda text: re.sub(r"\s+", " ", text).strip().casefold()
    wanted=normalize(title)
    lines={}
    for line in page.get("lines", []):
        parts=list(dict.fromkeys(part[0] for part in line[1]))
        items=[page["items"][index] for index in parts]
        if not items:
            continue
        box=[min(item[1] for item in items),min(item[2] for item in items),
             max(item[3] for item in items),max(item[4] for item in items)]
        if box[0] < .60 or box[1] < .45:
            continue
        text=" ".join(item[0] for item in items)
        lines[tuple(box)]=(normalize(text),box)
    ordered=sorted(lines.values(),key=lambda row:(row[1][1],row[1][0]))
    matches={}
    for index,(text,box) in enumerate(ordered):
        combined,union,previous=text,list(box),box
        for _ in range(4):
            if combined==wanted:
                matches[tuple(union)]={"text":title,"bbox":union,"source":"premium_title_block"}
            if not wanted.startswith(combined) or combined==wanted:
                break
            # A two-line title continues in its own column: the plan beside a title block ("REMAIN", a street name)
            # can sit between its lines in page order (SET04-03 G-002, P-001).
            below=[(next_text,next_box) for next_text,next_box in ordered
                   if next_box[1]>previous[1] and next_box[1]-previous[3]<=max(.02,2*(previous[3]-previous[1]))
                   and min(next_box[2],previous[2])>max(next_box[0],previous[0])]
            if not below:
                break
            next_text,next_box=min(below,key=lambda row:row[1][1])
            combined+=" "+next_text
            union=[min(union[0],next_box[0]),min(union[1],next_box[1]),max(union[2],next_box[2]),max(union[3],next_box[3])]
            previous=next_box
    return next(iter(matches.values())) if len(matches)==1 else None


def project_context(project_id: str, *, max_sheets: int = 2000) -> dict:
    import plan_index
    import store
    project = store.PROJECTS_DIR / project_id
    record = store.get_project(project_id) or {}
    coverage = {"complete": True, "searched": [], "not_searched": [], "failed": [],
                "absence_claimed": False, "reader_modes": dict(SETTINGS.modes)}
    pages, contexts, current_keys, source_hashes = [], [], set(), {}
    for source in plan_index.plan_files(project, record):
        if source.get("superseded_by"):
            coverage["not_searched"].append({"file":source["name"], "reason":"superseded"})
            continue
        cad = source.get("cad") or next((meta.get("cad") or {} for meta in record.get("source_files", [])
                                         if isinstance(meta,dict) and meta.get("name") == source["name"]), {})
        if cad.get("pictures_not_drawn") or cad.get("dwg", {}).get("unknown_entities"):
            coverage["complete"] = False
            coverage["failed"].append({"file":source["name"],"reason":"cad_content_not_rendered"})
        try:
            indexed = plan_index.pages_for(project, source["sha256"])
        except Exception as e:   # noqa: BLE001 - kentucky_ai.PaidFeatureLocked: no Plan Indexer, no read text
            if type(e).__name__ != "PaidFeatureLocked":
                raise
            coverage["complete"] = False
            coverage["not_searched"].append({"file": source["name"], "reason": "plan_indexer_locked"})
            continue
        if indexed is None:
            coverage["complete"] = False
            error = plan_index.file_error(project, source["sha256"])
            target = "failed" if error else "not_searched"
            coverage[target].append({"file":source["name"], "reason":"index_failed" if error else "not_indexed"})
            continue
        import sheet_index
        identity={item["page"]:item for item in sheet_index.cached_index(project,source["sha256"]) or []}
        for page in indexed:
            key = plan_index.sheet_key(source["name"], int(page["page"]))
            current_keys.add(key)
            source_hashes[key] = source["sha256"]
            if len(pages) >= max_sheets:
                coverage["complete"] = False
                coverage["not_searched"].append({"sheet":key,"reason":"sheet_limit"})
                continue
            native=identity.get(page["page"],{}).get("title")
            title=cited_title_block(page,native)
            pages.append({"key":key,"page":page,"file":source["name"],"file_pages":len(indexed),
                          **({"title_block":{**title,"sheet":key}} if title else {})})
            coverage["searched"].append(key)
            if not page.get("has_text"):
                coverage["complete"] = False
                coverage["not_searched"].append({"sheet":key,"reason":"no_read_text"})
            for engine in page.get("reading", {}).get("engines", []):
                if engine.get("status") in {"failed","partial"}:
                    coverage["complete"] = False
                    coverage["failed"].append({"sheet":key,"engine":engine.get("engine"),
                                              "reason":engine.get("reason") or engine["status"]})
            contexts.append({"key":key,"current":True,"items":page.get("items",[])})
    try:
        graph = plan_index.graph(project)
    except Exception as e:   # noqa: BLE001 - kentucky_ai.PaidFeatureLocked: no Plan Indexer, no sheet graph
        if type(e).__name__ != "PaidFeatureLocked":
            raise
        graph = None
        coverage["failed"].append({"reason": "plan_indexer_locked"})
    if plan_index.is_stale(project, record):
        graph = None
        coverage["complete"] = False
        coverage["failed"].append({"reason":"index_stale"})
    if not graph:
        coverage["complete"] = False
        coverage["failed"].append({"reason":"sheet_graph_unavailable"})
        graph = {"available":False,"tables":[],"sheets":[],"tags":[],"callouts":[]}
        # no index read: schedules are found on the sheets' own text layer, free, on this computer (owner 2026-11-21:
        # anything the agent could do itself is not gated); the index stays the faster, fuller path when it exists
        try:
            from reading.text_tables import project_tables
            tables, read = project_tables(project_id, max_pages=max_sheets if max_sheets < 80 else 80)
        except Exception:   # noqa: BLE001 - a page that cannot be read leaves the graph unavailable, as before
            tables, read = [], []
        if tables or read:
            graph = {"available": bool(tables), "tables": tables, "sheets": [], "tags": [], "callouts": [],
                     "source": "text_layer"}
            coverage["text_layer_read"] = read
            coverage.setdefault("notes", []).append("Schedules read from the sheets' own text layer (no Plan Indexer "
                                                    "read): check a row against the sheet before relying on it.")
    else:
        graph = dict(graph)
        for part in ("sheets","tables","tags","rooms","callouts","unmatched_tags","revisions"):
            key_field = "key" if part == "sheets" else "sheet"
            graph[part] = [row for row in graph.get(part,[]) if row.get(key_field) in current_keys]
        graph["tables"] = [{**table,"rows":[row for row in table.get("rows",[]) if row.get("sheet",table["sheet"]) in current_keys]}
                           for table in graph["tables"]]
        if graph.get('source_links'):
            index = graph['source_links']
            retained = [n for n in index.get('nodes', []) if n.get('sheet') in current_keys
                        and n.get('source_sha256') == source_hashes.get(n.get('sheet'))]
            if any(n.get('sheet') in current_keys and n.get('source_sha256') != source_hashes.get(n.get('sheet'))
                   for n in index.get('nodes', [])):
                coverage['complete'] = False
                coverage['failed'].append({'reason':'source_links_source_mismatch'})
            ids = {n['id'] for n in retained}
            links = []
            for link in index.get('links', []):
                if link['source'] not in ids:
                    continue
                targets = [t for t in link['targets'] if t in ids]
                links.append({**link, 'targets': targets,
                              'status': link['status'] if targets == link['targets'] else 'unresolved'})
            graph['source_links'] = {**index, 'nodes': retained, 'links': links,
                                     'sources': {k:v for k,v in index.get('sources', {}).items() if source_hashes.get(k) == v}}
        roles = {sheet["key"]:sheet.get("role","unknown") for sheet in graph["sheets"]}
        for context in contexts:
            context["role"] = roles.get(context["key"],"unknown")
        unread = graph.get("vector_pipeline",{}).get("unread_regions",[])
        if unread:
            coverage["complete"] = False
            coverage["failed"].extend({"sheet":region.get("sheet"),"bbox":region.get("bbox_px"),
                                       "reason":"unread_grid_region"} for region in unread if region.get("sheet") in current_keys)
    return {"graph":graph,"pages":pages,"contexts":contexts,"coverage":coverage,"project_id":project_id}


def indexed_sheet_text(context: dict, sheet: str, *, crop=(0,0,1,1), q="", max_lines=800, ocr="auto") -> dict | None:
    found = next((item for item in context["pages"] if item["key"] == sheet or
                  (sheet.endswith("#1") and item["key"] == sheet[:-2])), None)
    if not found:
        return None
    page = found["page"]
    sources = page.get("item_sources",["text"]*len(page.get("items",[])))
    confidences = page.get("item_confidences",[1]*len(page.get("items",[])))
    if ocr == "on" and "ocr" not in sources:
        # A cached native-only index cannot satisfy an explicit OCR request.
        return None
    words = []
    for index,item in enumerate(page.get("items",[])):
        box = item[1:5]
        if sources[index] == "ocr" and ocr == "off":
            continue
        if box[0] >= crop[2] or box[2] <= crop[0] or box[1] >= crop[3] or box[3] <= crop[1]:
            continue
        words.append({"text":item[0],"bbox":box,"source":sources[index],"confidence":confidences[index],"item":index})
    by_item = {word["item"]:word for word in words}
    lines = []
    seen = set()
    for line in page.get("lines",[]):
        selected = [by_item[index] for index in dict.fromkeys(part[0] for part in line[1]) if index in by_item]
        if not selected:
            continue
        from .text_layout import word_runs
        for selected in word_runs(selected, page['w'], page['h']):
            text = " ".join(word["text"] for word in selected)
            if q and q.casefold() not in text.casefold():
                continue
            indices = {word["item"] for word in selected}
            if indices <= seen:
                continue  # search-only joins repeat words from the literal lines
            seen.update(indices)
            boxes = [word["bbox"] for word in selected]
            lines.append({"text":text,"bbox":[min(box[0] for box in boxes),min(box[1] for box in boxes),
                                              max(box[2] for box in boxes),max(box[3] for box in boxes)],
                          "words":selected,"sources":list(dict.fromkeys(word["source"] for word in selected))})
    total = len(lines)
    coverage = {**context["coverage"],"searched":[found["key"]],
                "not_searched":[issue for issue in context["coverage"]["not_searched"] if issue.get("sheet") == found["key"]],
                "failed":[issue for issue in context["coverage"]["failed"] if issue.get("sheet") == found["key"]]}
    coverage["complete"] = not coverage["not_searched"] and not coverage["failed"] and total <= max_lines
    if total > max_lines:
        coverage["not_searched"].append({"sheet":sheet,"reason":"line_limit"})
    return {"sheet":sheet,"page":page["page"],"pages":found["file_pages"],"page_pt":[page["w"],page["h"]],
            "rotation":page.get("rotation",0),"line_count":min(total,max_lines),
            "crop":list(crop),"q":q,"lines":lines[:max_lines],"count":min(total,max_lines),"total":total,
            "truncated":total>max_lines,"words":list({word["item"]:word for line in lines[:max_lines] for word in line["words"]}.values()),
            "ocr":ocr,"reading":page.get("reading",{}),"coverage":coverage}


def run_node(mode: str, payload: dict, *, timeout_s=30) -> dict:
    """One shared read-only Node bridge with bounded input/output and cancellation."""
    import json
    import os
    import subprocess
    import tempfile
    import plan_index
    import platform_compat
    root = Path(__file__).resolve().parents[2]
    data = json.dumps(payload, allow_nan=False).encode()
    if len(data) > 128 * 1024 * 1024:
        raise ValueError("reading request exceeds the bounded input budget")
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        process = subprocess.Popen([plan_index.node_bin(),"--experimental-strip-types",str(root/"mcp/scripts/reading_cli.mjs"),mode],
                                   stdin=subprocess.PIPE,stdout=stdout,stderr=stderr,cwd=root,env=_plan_reading_env(),**platform_compat.NEW_PROCESS_GROUP)
        platform_compat.adopt(process)
        try:
            process.communicate(input=data,timeout=timeout_s)
            if process.returncode:
                raise ValueError("reading operation failed; inspect coverage or retry the read")
            stdout.seek(0)
            output = stdout.read(16 * 1024 * 1024 + 1)
            if len(output) > 16 * 1024 * 1024:
                raise ValueError("reading result exceeds the bounded output budget")
            result = json.loads(output)
            if not isinstance(result,dict):
                raise ValueError("invalid reading reply")
            return result
        except subprocess.TimeoutExpired:
            raise ValueError("reading operation timed out") from None
        finally:
            platform_compat.kill_process_group(process)
            process.wait()


