"""Bounded model context, never a replacement for the full domain result."""
import json
import re
from collections import Counter


# Keep coverage and effect indicators ahead of potentially large geometry/text.
_FIRST = frozenset(("ok", "status", "error", "detail", "message", "note", "warnings", "coverage",
    "partial", "truncated", "has_more", "next_offset", "total", "totals", "shape_counts",
    "search_scope", "excluded_sources", "not_searched", "unsearched_pages", "no_text_pages", "searched_pages", "skipped", "withheld", "remaining", "unmatched",
    "operation_id", "analysis_id", "source_sha256", "document_hash", "sheet_id", "page", "seed", "source_read_recovery", "legend_lookup",
    "proposed", "pending_review", "replayed", "rev", "verification", "line_status_counts", "display_total_reconciliation", "candidate_shape_map", "related_source_context",
    # identities: a sampled record that loses its ID cannot be selected, proposed or withdrawn
    "id", "candidate_id", "shape_id", "condition_id", "job_id", "finish_tag", "label", "room", "verdict",
    # what a takeoff did: a sampled floor_takeoff that lost these read as a finished takeoff (live 2026-10-27, 0 proposed)
    "proposed_count", "needs_you", "refused", "errors", "rooms_found", "already_on_canvas", "conditions_created", "next"))
# kept ahead of every other field, even at the tightest sample: whether anything was written and what was refused
_OUTCOME = frozenset(("ok", "status", "error", "proposed_count", "refused", "errors"))
_NEXT = "Read narrower scope or a smaller page. Samples and omitted content cannot establish absence or complete coverage."


def source_coverage(coverage):
    """Bound diagnostic detail, preserving scope status and exact omission counts.

    Large unread-region lists must not crowd positively cited cells out of the
    model. This changes the displayed diagnostics, never the reader's coverage.
    """
    if not isinstance(coverage,dict) or len(json.dumps(coverage,ensure_ascii=False))<=1400:
        return coverage
    out=dict(coverage);details={}
    for key in ('searched','not_searched','failed'):
        rows=coverage.get(key)
        if not isinstance(rows,list):continue
        critical=[row for row in rows if isinstance(row,dict) and row.get('reason') in
                  {'index_stale','index_failed','sheet_graph_unavailable','source_mismatch'}]
        shown=critical[:2]
        shown.extend(row for row in rows if row not in shown and len(shown)<2)
        out[key]=shown
        if len(rows)>len(shown):
            info={'total':len(rows),'shown':len(shown),'omitted':len(rows)-len(shown)}
            reasons=Counter(str(row.get('reason','unspecified')) for row in rows if isinstance(row,dict))
            if reasons:
                info['reason_counts']=dict(reasons.most_common(12))
                info['reason_kinds_omitted']=max(0,len(reasons)-12)
            details[key]=info
    out['model_diagnostic_details']=details
    out['model_diagnostic_notice']='Diagnostic lists are sampled; counts describe the original reader response. '
    out['model_diagnostic_notice']+='Source coverage/absence flags are unchanged. Read the same source with a sheet filter for regional detail.'
    return out


def cited_table_json(payload, limit):
    """Lossless cell/value projection for the returned page; no generic depth cuts.

    Printed column order is explicit. Cell boxes remain exact page fractions.
    The full domain response remains unchanged outside the model context.
    """
    matches = payload.get("matches")
    if not isinstance(matches, list) or not matches:
        return None
    tables = []
    indexes = {}
    for match in matches:
        if not isinstance(match, dict) or not isinstance(match.get("row"), dict):
            return None
        row = match["row"]
        selected_cells = row.get("cells")
        cells = row.get("all_cells",selected_cells)
        headers = match.get("headers")
        if not isinstance(cells, dict) or not isinstance(headers, list):
            return None
        headers = [*headers,*(header for header in cells if header not in headers)]
        extra_columns = [header for header in cells if header not in (selected_cells or {})]
        metadata = {key: value for key, value in match.items() if key not in ("row", "headers")}
        key = json.dumps([metadata, headers], sort_keys=True)
        if key not in indexes:
            indexes[key] = len(tables)
            tables.append({**metadata, "sheet": match.get("sheet"), "kind": match.get("kind"),
                           "title": match.get("title"), "region": match.get("region"),
                           "sheet_no": match.get("sheet_no"), "columns": headers, "rows": []})
            if extra_columns:tables[-1]['additional_source_columns']=extra_columns
            if match.get('source_identity'):tables[-1]['source_identity']=match['source_identity']
        values, citations = [], []
        for header in headers:
            cell = cells.get(header)
            if cell is None:
                values.append(None); citations.append(None)
            elif isinstance(cell, dict) and isinstance(cell.get("text"), str):
                if cell.get("sheet", match.get("sheet")) != match.get("sheet"):
                    return None
                values.append(cell["text"]); citations.append(cell.get("bbox"))
            else:
                return None
        projected = {**{key: value for key, value in row.items() if key not in ("cells", "all_cells")},
                     "key": row.get("key"), "values": dict(zip(headers, values)), "cell_boxes": citations}
        tables[indexes[key]]["rows"].append(projected)
    # Keep the source/verification envelope without pulling unrelated bulky
    # diagnostics back into the compact view. Page reduction below must not
    # silently discard qualifications alongside the duplicated cell maps.
    envelope = ("coverage", "count", "offset", "has_more", "next_offset", "truncated",
                "partial", "note", "warnings", "quality_flags", "review_required",
                "verified_row_evidence_id", "source_identity", "source_sha256", "generation_id",
                "source_coverage", "index_source_mismatch", "required_context_omitted",
                "absence_claimed", "interpretation_complete", "room_numbers_differ")
    view = {key: payload[key] for key in envelope if key in payload}
    if 'coverage' in view:view['coverage']=source_coverage(view['coverage'])
    view.update(model_view="cited_table_cells", tables=tables)
    view["projection_note" if "note" in view else "note"] = (
        "Named values, exact boxes and the governing table region retained. Boxes follow columns. "
        "Read notes within this region before choosing other note blocks. Page with next_offset; partial coverage cannot prove absence.")
    if payload.get("model_page_shortened"):
        view["model_page_shortened"] = True
    text = json.dumps(view, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(text) <= limit:
        return text
    # A whole schedule in one read (2026-10-25: "list every door" paged query_table up to 47 times): values as a list in
    # column order and one box per row (the union of its cell boxes) before any page is cut. Exact cell boxes stay in
    # the domain result; a row_key read of one row returns them.
    compact = _compact_tables(view)
    text = json.dumps(compact, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(text) <= limit:
        return text
    if len(matches) > 1:
        shown = len(matches) // 2
        coverage = payload.get("coverage", {})
        page = {**payload, "matches": matches[:shown], "has_more": True,
                "next_offset": payload.get("offset", 0) + shown, "truncated": True,
                "model_page_shortened": True, "coverage": {**coverage, "complete": False,
                    "not_searched": [*coverage.get("not_searched", []), {"reason": "model_result_limit"}]}}
        return cited_table_json(page, limit)
    if any(m.get('row', {}).get('source_links') for m in matches):
        page = {**payload, 'matches':[{**m, 'row':{**{k:v for k,v in m['row'].items() if k != 'source_links'},
                'source_links_omitted':True,
                'source_links_next_tool':{'name':'read_drawing_links', 'arguments':{'node_id':m['row'].get('source_links_id'), 'limit':1}}}}
                for m in matches]}
        return cited_table_json(page, limit)
    return None


def _row_box(boxes):
    boxes = [b for b in boxes or [] if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b)]
    if not boxes:
        return None
    return [round(min(b[0] for b in boxes), 4), round(min(b[1] for b in boxes), 4),
            round(max(b[2] for b in boxes), 4), round(max(b[3] for b in boxes), 4)]


def _compact_tables(view):
    tables = []
    for table in view.get("tables") or []:
        columns = table.get("columns") or []
        rows = []
        for row in table.get("rows") or []:
            values = row.get("values") or {}
            extra = {k: v for k, v in row.items() if k not in ("values", "cell_boxes", "key") and v not in (None, "", [], {})}
            rows.append({"key": row.get("key"), "v": [values.get(c) for c in columns], "box": _row_box(row.get("cell_boxes")),
                         **extra})
        tables.append({**{k: v for k, v in table.items() if k != "rows"}, "rows": rows})
    out = {**view, "tables": tables, "model_view": "cited_table_rows"}
    out["note" if "projection_note" not in out else "projection_note"] = (
        "Whole table: each row's values in column order (v) with the row's box on the sheet. Exact per-cell boxes: "
        "query_table with that row_key. Partial coverage cannot prove absence.")
    return out


def indexed_code_json(payload, limit):
    """Keep source definitions before sampling repeated plan-label occurrences."""
    if not isinstance(payload.get('indexed_rows'),list) or not payload['indexed_rows']:
        return None
    view = {key:payload[key] for key in ('q','sheet','page','count','coverage','partial','truncated','no_text_pages','search_scope','excluded_sources',
                                      'sheet_context','related_source_context','legend_lookup','source_identity','index_source_mismatch','indexed_rows_scope','indexed_rows_requested_sheet') if key in payload}
    # Which sheets a code appears on (and how often) is the takeoff answer to "where is CPT-2?": keep the per-sheet
    # distribution compact even when the occurrences themselves are sampled.
    if isinstance(payload.get('sheets'),list) and payload['sheets']:
        view['sheets']=[{k:row[k] for k in ('sheet_id','sheet','sheet_no','count','hits') if k in row}
                        if isinstance(row,dict) else row for row in payload['sheets'][:120]]
        if len(payload['sheets'])>120:view['sheets_omitted']=len(payload['sheets'])-120
    if 'coverage' in view:view['coverage']=source_coverage(view['coverage'])
    view.update(model_view='indexed_code_source_context',
        note='Source definitions retain exact cells and categories. Repeated text occurrences below are separately sampled. '
             'For more definitions use query_table with this q as row_key and source_definitions.next_offset. '
             'Partial coverage or omitted occurrences cannot establish absence or scope completeness.')
    rows = payload.get('hits',payload.get('lines',[]))
    # Reserve actual envelope size, rather than a fixed allowance that can
    # discard a whole cited schedule even when it fits beside the source notes.
    view.update(source_definitions={},text_occurrences=[],text_occurrences_in_original_response=len(rows),
                text_occurrences_omitted=bool(rows))
    envelope_chars=len(json.dumps(view,ensure_ascii=False,allow_nan=False,separators=(',',':')))
    definitions = cited_table_json({'matches':payload['indexed_rows'],
        'coverage':payload.get('indexed_rows_coverage',{}), 'count':payload.get('indexed_rows_total'),
        'offset':0,'has_more':payload.get('indexed_rows_has_more',False),
        'next_offset':payload.get('indexed_rows_next_offset')},max(256,limit-envelope_chars))
    if definitions is None:
        return None
    view['source_definitions']=json.loads(definitions)
    shown = list(rows[:8])
    while True:
        view.update(text_occurrences=shown,text_occurrences_in_original_response=len(rows),
                    text_occurrences_omitted=len(shown)<len(rows))
        text = json.dumps(view,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        if len(text)<=limit:return text
        if not shown:return None
        shown.pop()


def _band(boxes):
    return [round(max(0,min(b[0]for b in boxes)-.001),4),round(max(0,min(b[1]for b in boxes)-.001),4),
            round(min(1,max(b[2]for b in boxes)+.001),4),round(min(1,max(b[3]for b in boxes)+.001),4)]


def cited_lines_json(payload, limit):
    """Keep exact line text/boxes and uncertainty without duplicate word text."""
    if not isinstance(payload.get('lines'),list) or not isinstance(payload.get('sheet'),str):return None
    lines=[]
    for line in payload['lines']:
        if not isinstance(line,dict) or not isinstance(line.get('text'),str):return None
        kept={key:value for key,value in line.items() if key!='words'}
        words=line.get('words') or []
        confidence=[w['confidence']for w in words if isinstance(w,dict)and isinstance(w.get('confidence'),(int,float))]
        if confidence:kept['word_confidence_min']=min(confidence)
        lines.append(kept)
    view={key:payload[key]for key in ('sheet','page','pages','page_pt','rotation','crop','q','line_count','count','total','truncated','partial','has_more','next_offset','ocr','reading','reading_source','coverage','sheet_context','related_source_context','legend_lookup','source_identity','index_source_mismatch')if key in payload}
    if 'coverage' in view:view['coverage']=source_coverage(view['coverage'])
    view.update(model_view='cited_source_lines',word_metadata_omitted=True,
        note='Exact line text, line boxes, source labels and minimum word confidence retained. Duplicate word text and per-word boxes omitted. '
             'Original truncated/partial flags still apply. For omitted lines, read each next_crops crop; do not claim source absence.')
    shown=list(lines)
    while True:
        omitted=lines[len(shown):]
        view.update(lines=shown,model_lines_omitted=len(omitted),model_line_count=len(shown))
        if omitted:
            # Reading the original page completely does not mean the model
            # received it completely. Keep these flags consistent with the
            # actual delivered packet, without mutating the source response.
            view.update(truncated=True, source_truncated=bool(payload.get('truncated')))
            coverage=view.get('coverage',{})
            view['coverage']={**coverage, 'complete':False,
                'not_searched':[*coverage.get('not_searched',[]),
                    *([] if any(isinstance(row,dict) and row.get('reason')=='model_result_limit'
                                for row in coverage.get('not_searched',[])) else
                      [{'reason':'model_result_limit'}])]}
        boxes=[line.get('bbox')for line in omitted if isinstance(line.get('bbox'),list)and len(line['bbox'])==4]
        if boxes:
            view['omitted_lines_region']=_band(boxes)
            # The union of every omitted line is often the whole crop; up to four smaller crops (omitted lines in
            # reading order) are each a read that fits, together covering everything omitted.
            ordered=sorted(boxes,key=lambda b:(b[1],b[0]))
            size=-(-len(ordered)//min(4,len(ordered)))
            view['next_crops']=[dict(zip(('x0','y0','x1','y1'),_band(ordered[i:i+size])))for i in range(0,len(ordered),size)]
        text=json.dumps(view,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        if len(text)<=limit:return text
        if not shown:return None
        shown.pop()


def _repage(payload, data, omitted):
    """A sampled page must not carry the original's "this is everything" paging. When a top-level list was cut,
    has_more is true and next_offset points just past the rows actually shown (offset-paged lists), so following
    it loses nothing; with several cut lists there is no single continuation and the summary says so."""
    if not isinstance(payload, dict) or not isinstance(data, dict):
        return
    if not any(k in payload for k in ("has_more", "next_offset", "offset")):
        return
    cut = [o for o in omitted if o["kind"] == "items" and o["path"].count("/") == 1]
    if not cut:
        return
    data["has_more"] = True
    if len(cut) == 1:
        if isinstance(payload.get("offset"), int):
            start = payload["offset"]
        elif isinstance(payload.get("next_offset"), int):
            start = payload["next_offset"] - cut[0]["total"]
        else:
            start = 0
        data["next_offset"] = max(0, start) + cut[0]["shown"]
    else:
        data["next_offset"] = None
        data["paging_note"] = "Several lists were sampled; request a smaller limit to page them exactly."


def bounded_json(payload, limit, original_chars):
    """Return valid JSON with explicit omissions, including nested omissions.

    Lists keep their original type; their length is recorded separately when
    sampled. Strings never silently lose their suffix. This summary is visibly
    separate from the authoritative result and does not assert search coverage.
    """
    if limit < 256:
        raise ValueError("Result summaries require at least 256 characters")
    for rows, fields, chars, depth in ((8, 24, 500, 6), (4, 16, 250, 5), (2, 12, 150, 4),
                                       (1, 10, 80, 3), (0, 8, 40, 2), (0, 8, 0, 1)):
        omitted = []
        def omit(path, kind, total, shown, *, omitted=omitted):
            omitted.append({"path": path or "/", "kind": kind, "total": total, "shown": shown})
        def child(path, key):
            return path + "/" + str(key).replace("~", "~0").replace("/", "~1")
        def project(value, path="", level=0, *, chars=chars, depth=depth, fields=fields, rows=rows):
            if isinstance(value, dict):
                keys = sorted(value, key=lambda k: (k not in _OUTCOME, k not in _FIRST))
                chosen = keys[:fields] if level < depth else []
                if len(chosen) < len(keys):
                    omit(path, "fields", len(keys), len(chosen))
                return {k: project(value[k], child(path, k), level + 1) for k in chosen}
            if isinstance(value, list):
                selected = value[:rows] if level < depth else []
                if len(selected) < len(value):
                    omit(path, "items", len(value), len(selected))
                return [project(v, child(path, i), level + 1) for i, v in enumerate(selected)]
            if isinstance(value, str) and len(value) > chars:
                omit(path, "characters", len(value), chars)
                return value[:chars]
            return value
        data = project(payload)
        _repage(payload, data, omitted)
        summary = {"summary_only": True, "truncated": True, "original_chars": original_chars,
                   "data": data, "omissions": omitted[:24], "omission_count": len(omitted),
                   "omissions_complete": len(omitted) <= 24, "next": _NEXT}
        rendered = json.dumps(summary, ensure_ascii=False, allow_nan=False, default=str, separators=(",", ":"))
        if len(rendered) <= limit:
            return rendered
    # A metadata-only reply still refuses absence/completion claims. Never
    # slice serialized JSON, even if the omission listing itself is too large.
    return json.dumps({"summary_only": True, "truncated": True, "original_chars": original_chars,
                       "next": _NEXT}, separators=(",", ":"))


def drawing_links_json(payload, limit):
    """Keep complete source paragraphs; shorten pages before any evidence loss."""
    page = {**payload, 'coverage': source_coverage(payload.get('coverage')),
            'entries': list(payload.get('entries') or [])}
    render = lambda: json.dumps(page, ensure_ascii=False, separators=(',', ':'))
    if len(render()) <= limit:
        return render()
    while len(page['entries']) > 1:
        page['entries'] = page['entries'][:max(1, len(page['entries']) // 2)]
        page.update(has_more=True, next_offset=page.get('offset', 0) + len(page['entries']), model_page_shortened=True)
        if len(render()) <= limit:
            return render()
    if page['entries']:
        entry = page['entries'][0]
        relationships = entry.get('relationships') or []
        # One target paragraph may itself exceed the allowance. Keep its exact
        # identity and a direct source recovery instead of repeating the same
        # oversized relationship request indefinitely.
        if len(relationships) == 1 and len(relationships[0].get('targets') or []) == 1:
            relationship = relationships[0]
            target = relationship['targets'][0]
            compact_target = {k:v for k,v in target.items() if k in (
                'id','kind','sheet','source_sha256','bbox','note_key','key','row_key','heading',
                'table_title','box_precision','source_table_region','text_sources','confidence_min','recognition_status')}
            compact_target.update(text_omitted=True, metadata_omitted=True, text_length=len(target.get('text','')),
                next_tool={'name':'read_drawing_links','arguments':{'node_id':target['id'],'limit':1}})
            page['entries'][0] = {**entry, 'relationships': [{**relationship, 'targets': [compact_target]}]}
            if len(render()) <= limit:
                return render()
        # The root's literal text and citation survive. Relationships have their
        # own recoverable page, so they cannot crowd a long qualifier off screen.
        page['entries'][0] = {k:v for k,v in entry.items() if k != 'relationships'}
        page['entries'][0].update(relationships_omitted=True, next_tool={'name':'read_drawing_links',
            'arguments':{'node_id':entry['id'], 'limit':1, 'relationship_offset':entry.get('relationship_offset',0),
                         'relationship_limit':1, 'target_offset':entry.get('target_offset',0), 'target_limit':1}})
        page['model_page_shortened'] = True
        if len(render()) <= limit:
            return render()
        # Never clip a paragraph and represent the prefix as a complete note.
        blocked = {k:v for k,v in entry.items() if k not in ('text','relationships')}
        blocked.update(text_omitted=True, relationships_omitted=True, text_length=len(entry.get('text','')),
                       next_tool={'name':'read_sheet_text','arguments':{'sheet_id':entry['sheet'],
                           **({'crop':dict(zip(('x0','y0','x1','y1'),entry['bbox']))} if entry.get('bbox') else {})}})
        page['entries'] = [blocked]
        page['note'] = 'A complete source paragraph exceeds this response allowance. Read the cited source before interpreting its requirements.'
        if len(render()) <= limit:
            return render()
    return json.dumps({'schema':payload['schema'], 'entries':[], 'count':payload.get('count',0),
        'has_more':True, 'next_offset':payload.get('offset',0), 'coverage':{'complete':False,'absence_claimed':False},
        'evidence_omitted':True}, separators=(',', ':'))


def schedule_rows_json(payload, limit):
    """A record answer that lists schedules with their rows (schedule_facts and the like) when it is over the budget:
    every schedule keeps its title, headers and row count, and its rows keep ALL their cells; fewer rows are shown, said
    per schedule (rows_shown / rows_omitted), instead of the generic depth cut that kept the rows and emptied their
    cells (platform e2e 2026-11-24, X2534 ME-4: the Assistant said the unit heater and fan schedules' cells "came back
    empty"). None when the payload is not that shape or nothing fits."""
    scheds = payload.get("schedules") if isinstance(payload, dict) else None
    if not isinstance(scheds, list) or not scheds or not all(isinstance(s, dict) and isinstance(s.get("rows"), list)
                                                           for s in scheds):
        return None
    base = {k: v for k, v in payload.items() if k not in ("schedules", "sources")}
    if isinstance(payload.get("sources"), list):
        base["sources"] = payload["sources"][:4]
        if len(payload["sources"]) > 4:
            base["sources_omitted"] = len(payload["sources"]) - 4
    asked = {w for w in re.findall(r"[A-Z0-9][A-Z0-9.-]*", str(payload.get("query") or "").upper()) if len(w) >= 2}

    def named(r):
        # how many of the ask's words the row's key and cells print: "the ahu-1 for ENT. AIR (DB/WB) GAS HEAT EX"
        if not isinstance(r, dict) or not asked:
            return 0
        text = " ".join([str(r.get("row") or "")] + [f"{k} {x}" for k, x in (r.get("cells") or {}).items()]).upper()
        words = set(re.findall(r"[A-Z0-9][A-Z0-9.-]*", text))
        return len(asked & words)

    def view(s, n):
        v = {k: x for k, x in s.items() if k not in ("rows", "keys")}
        rows = s["rows"]
        if n < len(rows):
            # the rows the ask names are kept first (in printed order), then the rest in order
            score = [named(r) for r in rows]
            top = max(score) if score else 0
            keep = [i for i, x in enumerate(score) if top and x == top][:n]
            keep += [i for i in range(len(rows)) if i not in keep][: n - len(keep)]
            keep = sorted(keep)
            v["rows"] = [rows[i] for i in keep]
            v.update(rows_shown=n, rows_omitted=len(rows) - n,
                     omitted_row_keys=[r.get("row") for i, r in enumerate(rows) if i not in keep and isinstance(r, dict)][:60])
        else:
            v["rows"] = rows
        return v

    def render(lead_n, other_n, keep):
        # the first schedule is the one the ask matched (schedule_facts orders by match): it keeps its rows; the others
        # give theirs up first (a fixture-schedule set, 2026-11-30: 46 schedules at one row each left the PLUMBING FIXTURE
        # SCHEDULE with WC-1 alone and the Assistant printed "—" for the other seven fixtures)
        out_scheds = [view(scheds[0], lead_n)] + [view(s, other_n) for s in scheds[1:keep]]
        out = {**base, "schedules": out_scheds}
        if keep < len(scheds):
            out["schedules_omitted"] = [s.get("schedule") for s in scheds[keep:]]
        if any("rows_omitted" in s for s in out_scheds) or "schedules_omitted" in out:
            out["model_view"] = "schedule_rows_paged"
            out["next"] = ("Every cell of the rows shown is here. Omitted rows are NOT empty and NOT absent: read them with "
                           "query_table (title=<schedule>, row_key=<key>, include_cells=true) before answering about them; "
                           "never print a dash for a row you have not read.")
        rendered = json.dumps(out, ensure_ascii=False, allow_nan=False, default=str, separators=(",", ":"))
        return rendered if len(rendered) <= limit else None

    lead_all = len(scheds[0]["rows"])
    most_other = max([len(s["rows"]) for s in scheds[1:]] or [0])
    # 1) the lead in full, the others with as many rows as fit (down to none: title, headers, count and row keys)
    n = most_other
    while True:
        got = render(lead_all, n, len(scheds))
        if got is not None:
            return got
        if n == 0:
            break
        n //= 2
    # 2) the lead in full, fewer of the others (named in schedules_omitted)
    for keep in range(len(scheds) - 1, 0, -1):
        got = render(lead_all, 0, keep)
        if got is not None:
            return got
    # 3) the lead alone, fewer of its rows
    n = lead_all
    while n >= 1:
        got = render(n, 0, 1)
        if got is not None:
            return got
        n //= 2
    return None
