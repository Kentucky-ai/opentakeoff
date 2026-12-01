"""Identify exact source/record evidence before compacting model history."""
import hashlib
import json


def _list(value):return value if isinstance(value,list) else []
def _dict(value):return value if isinstance(value,dict) else {}


def retains_evidence(text):
    try:data=json.loads(text)
    except (ValueError,TypeError):return False
    if not isinstance(data,dict) or data.get('summary_only'):return False
    # Framing quantities and assumptions remain the basis of the final trade report.
    # A prefix cut can remove a later rated type and turn its quantity into a false absence.
    if data.get('status') == 'done' and 'height_ft' in data and 'assumptions' in data and any(
        isinstance(row, dict) and 'ours' in row and 'rated' in row and 'lf' in row
        for row in _list(data.get('types'))
    ):return True
    if data.get('schema')=='spline.takeoff_canvas.v1' and data.get('sheets'):return True
    if _dict(data.get('sheet_context')).get('notes'):return True
    # A takeoff's candidate table (IDs, SF, room check) is what the next proposals are made from; shortening it to a
    # sample mid-takeoff left the model with a handful of IDs. Older images and other results go first.
    if data.get('candidate_mode') and data.get('analysis_id') and (_dict(data.get('candidates')).get('rows') or _list(data.get('rooms'))):return True
    if data.get('schema')in ('opentakeoff.project_records.v1','opentakeoff.costbook_records.v1','opentakeoff.assistant_notes.v1'):
        return bool(data.get('records') or data.get('text'))
    if data.get('source_sha256') and (data.get('clause') or data.get('clauses') or data.get('evidence')):return True
    # Quotes previously carried their source identity only inside the span.
    # Preserve old and new packets, including exact offsets and OCR qualifiers.
    quote=_dict(data.get('verified_quote'))
    if quote.get('source_sha256') and quote.get('generation_id') and (quote.get('quote') or quote.get('model_context_ref')):return True
    if data.get('schema') in ('opentakeoff.spec_index.v1','opentakeoff.spec_sections.v1','opentakeoff.spec_coverage.v1'):
        return bool(data.get('sources') or data.get('sections') or data.get('summary'))
    if data.get('sheet') and any(isinstance(line,dict) and line.get('text') and line.get('bbox') for line in _list(data.get('lines'))):return True
    tables=_list(data.get('tables')) or _list(_dict(data.get('source_definitions')).get('tables'))
    if any(isinstance(table,dict) and any(row.get('values') and row.get('cell_boxes') for row in _list(table.get('rows'))if isinstance(row,dict)) for table in tables):return True
    matches=[*_list(data.get('matches')),*_list(data.get('indexed_rows'))]
    return any(isinstance(match,dict) and isinstance(match.get('row'),dict) and
               any(isinstance(cell,dict) and cell.get('bbox') and 'text'in cell
                   for cell in _dict(match['row'].get('all_cells',match['row'].get('cells'))).values())for match in matches)


def text_targets(messages):
    """Yield editable text locations, including the protected newest message."""
    for index,message in enumerate(messages):
        blocks=message.get('content',[])
        if not isinstance(blocks,list):continue
        for block in blocks:
            if not isinstance(block,dict) or block.get('type')!='tool_result':continue
            content=block.get('content')
            if isinstance(content,str):yield index,block,'content',content,block.get('tool_use_id','')
            elif isinstance(content,list):
                for item in content:
                    if isinstance(item,dict) and item.get('type')=='text' and isinstance(item.get('text'),str):
                        yield index,item,'text',item['text'],block.get('tool_use_id','')


def duplicate_older_results(messages):
    """Only byte-identical results can reference the newest complete occurrence."""
    latest={}
    for index,target,key,text,tool_id in reversed(list(text_targets(messages))):
        if len(text)<=2000:continue
        digest=hashlib.sha256(text.encode()).hexdigest()
        if digest in latest and index<len(messages)-1:
            replacement=json.dumps({'duplicate_result_omitted':True,'complete_result_tool_use_id':latest[digest],
                'notice':'Byte-identical result is retained in the later tool result. This omission is not a source absence or coverage finding.'},separators=(',',':'))
            yield target,key,text,replacement
        else:latest[digest]=tool_id


def duplicate_source_packets(messages):
    """Reference identical source subtrees repeated by different bounded queries.

    Keep each query's lines, scope, revision and coverage. Only these complete
    source fields can be shared; a changed note/cell/box keeps its own copy.
    The newest complete packet is never replaced with another reference.
    """
    latest={}
    for index,target,key,text,tool_id in reversed(list(text_targets(messages))):
        try:data=json.loads(text)
        except (ValueError,TypeError):continue
        if not isinstance(data,dict) or data.get('summary_only'):continue
        changed=False
        for field in ('sheet_context','source_definitions','tables'):
            packet=data.get(field)
            if not isinstance(packet,(dict,list)) or not packet:continue
            if isinstance(packet,dict) and packet.get('duplicate_evidence_omitted'):continue
            encoded=json.dumps(packet,ensure_ascii=False,sort_keys=True,separators=(',',':'))
            if len(encoded)<=2000:continue
            # Explicit source identity remains local even when packet values
            # happen to match across separate source versions/documents.
            scope=json.dumps({k:data[k] for k in ('sheet','sheet_id','source_sha256','source_revision','generation')if k in data},sort_keys=True)
            digest=hashlib.sha256(encoded.encode()).hexdigest()
            identity=(scope,field,digest)
            if identity in latest and index<len(messages)-1:
                data[field]={'duplicate_evidence_omitted':True,'complete_result_tool_use_id':latest[identity],
                    'complete_result_json_path':'$.'+field,'sha256':digest,
                    'notice':'Identical complete source packet is retained at this path in the later tool result. Query scope and coverage remain in this result; this is not source absence.'}
                changed=True
            else:latest[identity]=tool_id
        if changed:
            yield target,key,text,json.dumps(data,ensure_ascii=False,separators=(',',':'))
