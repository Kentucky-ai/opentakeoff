"""Clickable evidence copied from successful read results, never model coordinates."""
import math
from pathlib import Path

RECORD_ANSWER_TOOLS = frozenset({"lookup_mark", "room_facts", "door_facts", "get_record", "project_review", "spec_facts",
                                 "schedule_facts", "count_facts", "sheet_facts", "project_facts"})


def source_link(name, args, data, project_id):
    if not project_id or not isinstance(data, dict) or data.get("error"):
        return None
    citations, seen = [], set()

    def add(source, sheet="", row_key="", column="", ref="", table_title="", section="", source_identity=None, row_evidence_id=""):
        if not isinstance(source, dict):
            return
        sheet = source.get("sheet_id") or source.get("sheet") or sheet
        box = source.get("bbox_norm", source.get("bbox", source.get("region")))
        if not isinstance(sheet, str) or not sheet or not isinstance(box, list) or len(box) != 4:
            return
        if any(type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1 for n in box):
            return
        if box[0] >= box[2] or box[1] >= box[3]:
            return
        key = (sheet, tuple(box), str(row_key), str(column), str(table_title), str(section), (source_identity or {}).get("source_sha256"), row_evidence_id)
        if key in seen:
            return
        seen.add(key)
        text = str(source.get("text") or source.get("value") or (data.get("q") if name == "find_text" else "") or "")[:500]
        citations.append({"project_id": project_id, "sheet_id": sheet, "bbox_norm": box,
                          "row_key": str(row_key)[:120], "column": str(column)[:120],
                          "text": text, "ref": ref or " · ".join(filter(None, [str(row_key), str(column), text])),
                          "table_title": str(table_title)[:200], "section": str(section)[:120]})
        identity = source_identity or data.get('source_identity') or {}
        same_file = not identity.get('filename') or Path(sheet.rsplit('#',1)[0]).name == identity['filename']
        if identity.get('source_sha256') and same_file:
            citations[-1]['source_sha256']=identity['source_sha256']
        if row_evidence_id:
            citations[-1]['row_evidence_id']=row_evidence_id
        if source.get('evidence_id'):
            citations[-1]['evidence_id']=source['evidence_id']

    if name in {"query_table", "read_room_finish_schedule"} and data.get("matches"):
        for match in data.get("matches") or []:
            row = match.get("row") or {}
            title = match.get("title") or ""
            if isinstance(title, dict):
                title = title.get("text") or ""
            for column, cell in {**(row.get("all_cells") or {}), **(row.get("cells") or {})}.items():
                add(cell, row.get("sheet") or match.get("sheet"), row.get("key", ""), column,
                    table_title=title, section=row.get("section") or "",
                    source_identity=match.get("source_identity"), row_evidence_id=row.get("evidence_id", ""))
    elif name == "read_drawing_links":
        for entry in data.get('entries') or []:
            add(entry, row_key=entry.get('row_key') or entry.get('key') or entry.get('note_key', ''),
                table_title=entry.get('heading') or entry.get('table_title', ''), source_identity=entry)
            for link in entry.get('relationships') or []:
                for target in link.get('targets') or []:
                    add(target, row_key=target.get('row_key') or target.get('note_key', ''),
                        column=target.get('column', ''), table_title=target.get('heading') or target.get('table_title', ''),
                        source_identity=target)
    elif name == "get_sheet_graph" and args.get("part") == "tables":
        for table in data.get("items") or []:
            title = table.get("title") or "Schedule"
            if isinstance(title, dict):
                title = title.get("text") or "Schedule"
            add(table, ref=str(title))
    elif name == "read_room_finish_schedule":
        for table in data.get("tables") or []:
            for room in table.get("rooms") or []:
                for column, box in (room.get("cells_norm") or {}).items():
                    add({"bbox": box, "text": (room.get("as_written") or {}).get(column, "")},
                        table.get("sheet_id") or data.get("sheet_id") or args.get("sheet_id", ""),
                        room.get("number", ""), column)
    elif name == "find_schedule":
        for table in data.get("schedules") or []:
            add(table, ref=str(table.get("title") or "Schedule"))
    elif name == 'verify_drawing_evidence':
        for record in data.get('records',[]):
            if record.get('lines'):
                for line in record['lines']:add(line,data.get('sheet',''),row_key=record.get('code',''))
            else:add(record,data.get('sheet',''))
    elif name in RECORD_ANSWER_TOOLS:
        # the project record's answers carry {sheet_id, bbox_norm, text} sources at every level: cite each once
        def walk(node, depth=0):
            if depth > 6 or len(citations) >= 40:
                return
            if isinstance(node, dict):
                if node.get("sheet_id") and node.get("bbox_norm"):
                    add(node, ref=str(node.get("text") or node.get("sheet") or ""))
                for value in node.values():
                    walk(value, depth + 1)
            elif isinstance(node, list):
                for value in node:
                    walk(value, depth + 1)
        walk(data)
    elif name in {"find_text", "read_sheet_text", "search_drawings"}:
        items = data.get("hits") if name in {"search_drawings", "find_text"} else data.get("lines")
        for item in items or []:
            add(item, data.get("sheet_id") or data.get("sheet") or args.get("sheet_id", ""))
        for entry in data.get('legend_lookup',{}).get('entries',[]):
            for line in entry.get('lines',[]):add(line,entry.get('sheet',''),row_key=entry.get('code',''))
    else:
        return None
    if name in {"find_text", "read_sheet_text", "search_drawings"}:
        context = data.get('sheet_context') or {}
        headings = context.get('headings') or []
        for note in context.get('notes') or []:
            index = note.get('heading_index')
            heading = headings[index].get('text','') if type(index) is int and 0 <= index < len(headings) else ''
            add(note,context.get('sheet') or args.get('sheet_id',''),table_title=heading)
        for match in data.get("indexed_rows") or []:
            row = match.get("row") or {}
            title = match.get("title") or ""
            if isinstance(title, dict): title = title.get("text") or ""
            for column, cell in (row.get("cells") or {}).items():
                add(cell, match.get("sheet"), row.get("key", ""), column, table_title=title, section=row.get("section", ""),
                    source_identity=match.get("source_identity"), row_evidence_id=row.get("evidence_id", ""))
    for match in [*(data.get('matches') or []), *(data.get('indexed_rows') or [])]:
        row = match.get('row') or {}
        for link in row.get('source_links') or []:
            for target in link.get('targets') or []:
                add(target, row_key=target.get('row_key') or target.get('note_key', ''),
                    column=target.get('column', ''), table_title=target.get('heading') or target.get('table_title', ''),
                    source_identity=target)
        for subrow in row.get('source_subrows') or []:
            for column, cell in subrow.get('cells', {}).items():
                add(cell, match.get('sheet'), row.get('key', ''), column, section=row.get('section', ''),
                    source_identity=match.get("source_identity"), row_evidence_id=row.get("evidence_id", ""))
    if citations:
        try:
            # the sheet each citation opens, by the record's resolved identity (the source peek's label): a page whose
            # number the reader missed shows the number the drawing index gives it, with that basis
            from project_record import api as record_api
            for c in citations:
                label = record_api.sheet_label(project_id, c["sheet_id"])
                if label:
                    c["sheet_label"] = label
        except Exception:   # noqa: BLE001 - the peek falls back to the page id
            pass
    coverage = data.get("coverage") or {}
    return {"kind": "citations", "project_id": project_id, "citations": citations,
            "partial": bool(data.get("truncated") or data.get("partial") or data.get("has_more")
                            or coverage.get("complete") is False or data.get("indexed_rows_has_more")
                            or any(m.get("row",{}).get("source_links_omitted") or m.get("row",{}).get("source_links_has_more") for m in data.get('matches', []))
                            or any(e.get('relationships_has_more') or e.get('relationships_omitted') or e.get('text_omitted') for e in data.get('entries', []))
                            or any(m.get("row",{}).get("source_subrows_has_more") for m in [*(data.get("matches") or []),*(data.get("indexed_rows") or [])])
                            or data.get("indexed_rows_coverage", {}).get("complete") is False)} if citations else None
