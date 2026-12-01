"""Bounded direct reads of original clauses and ordered section ranges.

Search rankings are never a scope inventory. These operations expose stable
source IDs and explicit continuations when a whole clause cannot fit.
"""
from __future__ import annotations

import json


def serialized_size(value):
    # Conservative tokenizer-independent upper bound, including final count width.
    return len(json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())+16


def clause_item(generation,clause):
    blocks={b.id:b for b in generation.blocks}
    section=next((s for s in generation.sections if s.id==clause.section_id),None)
    citations=[];tables=[]
    for identifier in clause.block_ids:
        block=blocks[identifier]
        citations.extend({'page_ordinal':c.page_ordinal,'bbox_norm':list(c.bbox.coordinates),
            'reader':c.reader,'reading_origin':c.reading_origin} for c in block.citations)
        if block.table_cells:
            tables.append({'block_id':identifier,'cells':[c.model_dump(mode='json') for c in block.table_cells]})
    item={'clause_id':clause.id,'parent_clause_id':clause.parent_id,'related_clause_ids':list(clause.related_clause_ids),
          'section_number':section.number if section else None,
          'heading_path':([section.title] if section else [])+list(clause.path),
          'text':clause.text_raw,'citations':citations,'quality_flags':list(clause.quality_flags)}
    if tables:item['tables']=tables
    if clause.references:item['references']=[r.model_dump(mode='json') for r in clause.references]
    return item


def context_ids(generation,identifier):
    clauses={c.id:c for c in generation.clauses}
    if identifier not in clauses:raise LookupError('source clause not found')
    clause=clauses[identifier]
    context=[];parent=clause.parent_id;seen={identifier}
    while parent and parent not in seen:
        seen.add(parent);context.append(parent);parent=clauses[parent].parent_id
    # All source-owned descendants are candidates for governing qualifications.
    pending=[identifier]
    children={}
    for row in generation.clauses:
        if row.parent_id:children.setdefault(row.parent_id,[]).append(row.id)
    while pending:
        for child in children.get(pending.pop(0),[]):
            if child not in seen:seen.add(child);context.append(child);pending.append(child)
    context.extend(c for c in clause.related_clause_ids if c not in seen)
    return context


def context_previews(generation, identifiers, budget):
    """Label source links so callers can target clauses without blind searches.

    Previews are original first-line fragments, never reviewed interpretations.
    IDs remain available independently when the bounded labels do not all fit.
    """
    clauses = {clause.id: clause for clause in generation.clauses}
    out = []
    allowance = min(2000, budget // 4) if budget >= 4096 else 0
    for identifier in identifiers[:20]:
        clause = clauses[identifier]
        first = clause.text_raw.split('\n', 1)[0]
        preview = first[:140]
        if len(first) > 140 and ' ' in preview:
            preview = preview.rsplit(' ', 1)[0]
        entry = {'clause_id': identifier, 'preview': preview,
                 'preview_only': True, 'text_length': len(clause.text_raw)}
        if serialized_size([*out, entry]) > allowance:
            break
        out.append(entry)
    return out


def clause_read(generation,identifier,*,budget=8000,offset=0):
    if not 1024<=budget<=12000 or offset<0:raise ValueError('invalid direct-read bounds')
    clauses={c.id:c for c in generation.clauses}
    if identifier not in clauses:raise LookupError('source clause not found')
    clause=clauses[identifier]
    if offset>len(clause.text_raw):raise ValueError('offset exceeds original clause length')
    item=clause_item(generation,clause)
    if item.get('references'):item['references']=item['references'][:20]
    context=context_ids(generation,identifier)
    previews=context_previews(generation,context,budget)
    reply={'schema':'opentakeoff.spec_clause.v1','generation_id':generation.id,
        'source_sha256':generation.source_sha256,'clause':item,
        'context_clause_ids':context[:20],'context_clause_count':len(context),
        'context_clauses':previews,'context_previews_omitted':len(context)-len(previews),
        'context_preview_notice':'First-line source previews identify clauses to read in full; they do not establish complete requirements.',
        'context_ids_truncated':len(context)>20,'required_context_omitted':bool(context),
        'offset':offset,'end_offset':len(clause.text_raw),'text_length':len(clause.text_raw),
        'next_offset':None,'offset_unit':'unicode_code_points','table_structure_omitted':False,
        'fragment_read_complete':False,
        'reference_count':len(clause.references),'references_omitted':len(clause.references)>20,
        'interpretation_complete':False,'absence_claimed':False,
        'token_count_method':'utf8_bytes_upper_bound','token_count_upper_bound':budget}
    item['text']=clause.text_raw[offset:]
    if serialized_size(reply)>budget and item.get('tables'):
        # The exact table remains canonical. Do not flatten a fitting fragment into
        # a claim that its header/cell associations were fully supplied.
        item.pop('tables');reply['table_structure_omitted']=True
        reply['table_cell_next_offset']=0
        reply['table_read_notice']='Read original table cells with read_spec_clause table_cell_offset=0; follow next_cell_offset independently of text next_offset.'
    if serialized_size(reply)>budget and item.get('references'):
        item.pop('references');reply['references_omitted']=True
    if serialized_size(reply)>budget:
        low,high=offset,len(clause.text_raw)
        while low<high:
            end=(low+high+1)//2
            item['text']=clause.text_raw[offset:end]
            reply['end_offset']=end;reply['next_offset']=end
            if serialized_size(reply)<=budget:low=end
            else:high=end-1
        item['text']=clause.text_raw[offset:low]
        reply['end_offset']=low;reply['next_offset']=low if low<len(clause.text_raw) else None
        if low==offset and offset<len(clause.text_raw):raise ValueError('citation metadata cannot fit this budget; increase budget')
    reply['fragment_read_complete']=reply['next_offset'] is None and offset==0
    # The initial budget placeholder reserves the final counter's numeric width.
    reply['token_count_upper_bound']=serialized_size(reply)
    if reply['token_count_upper_bound']>budget:
        raise ValueError('citation metadata cannot fit this budget; increase budget')
    return reply


def section_read(generation,identifier,*,budget=8000,offset=0,limit=20):
    if not 1024<=budget<=12000 or offset<0 or not 1<=limit<=40:raise ValueError('invalid section-read bounds')
    if identifier!='unclassified' and not any(s.id==identifier for s in generation.sections):
        raise LookupError('source section not found')
    rows=[c for c in generation.clauses if c.section_id==(None if identifier=='unclassified' else identifier)]
    if offset>len(rows):raise ValueError('offset exceeds section clause count')
    reply={'schema':'opentakeoff.spec_section.v1','generation_id':generation.id,
        'source_sha256':generation.source_sha256,'section_id':identifier,
        'clauses':[],'total':len(rows),'offset':offset,'next_offset':None,
        'blocked_clause_id':None,'omitted_due_to_budget':False,'external_context_omitted':True,
        'interpretation_complete':False,'absence_claimed':False,
        'token_count_method':'utf8_bytes_upper_bound','token_count_upper_bound':budget}
    processed=offset
    for clause in rows[offset:offset+limit]:
        item=clause_item(generation,clause)
        # Reserve the largest deferred-clause disclosure before accepting a row.
        attempt={**reply,'clauses':reply['clauses']+[item],'next_offset':processed+1,
                 'blocked_clause_id':clause.id}
        if serialized_size(attempt)>budget:
            reply['omitted_due_to_budget']=True;reply['blocked_clause_id']=clause.id
            break
        reply['clauses'].append(item);processed+=1
    if processed<len(rows):reply['next_offset']=processed
    reply['token_count_upper_bound']=serialized_size(reply)
    if reply['token_count_upper_bound']>budget:raise ValueError('section metadata cannot fit this budget')
    return reply


def table_cells_read(generation, identifier, *, budget=8000, cell_offset=0):
    """Page exact cells without dropping oversized table structure or text.

    Cell offsets are independent of Unicode clause-text offsets. Cells retain
    their original row/column spans, header flags, boxes and source block IDs.
    """
    if not 1024 <= budget <= 12000 or cell_offset < 0:
        raise ValueError('invalid table read bounds')
    clause = next((c for c in generation.clauses if c.id == identifier), None)
    if clause is None:
        raise LookupError('source clause not found')
    item = clause_item(generation, clause)
    cells = [(table['block_id'], cell) for table in item.get('tables', []) for cell in table['cells']]
    if cell_offset > len(cells):
        raise ValueError('table cell offset exceeds original table length')
    context = context_ids(generation, identifier)
    reply = {'schema': 'opentakeoff.spec_clause.v1', 'table_cell_read': True,
             'clause': {'clause_id': identifier, 'text': '', 'citations': item['citations']},
             'next_offset': None, 'fragment_read_complete': False,
             'required_context_omitted': bool(context), 'context_clause_ids': context[:20],
             'context_clause_count': len(context), 'context_ids_truncated': len(context) > 20,
             'generation_id': generation.id,
             'source_sha256': generation.source_sha256, 'clause_id': identifier,
             'citations': item['citations'], 'quality_flags': item['quality_flags'],
             'cell_offset': cell_offset, 'end_cell_offset': cell_offset,
             'cell_count': len(cells), 'next_cell_offset': None, 'cells': [],
             'table_structure_complete': False, 'interpretation_complete': False,
             'absence_claimed': False, 'token_count_method': 'utf8_bytes_upper_bound',
             'token_count_upper_bound': budget}
    for index in range(cell_offset, len(cells)):
        block_id, cell = cells[index]
        reply['cells'].append({'block_id': block_id, **cell})
        reply['end_cell_offset'] = index + 1
        reply['next_cell_offset'] = index + 1 if index + 1 < len(cells) else None
        if serialized_size(reply) > budget:
            reply['cells'].pop()
            reply['end_cell_offset'] = index
            reply['next_cell_offset'] = index
            break
    if not reply['cells'] and cell_offset < len(cells):
        raise ValueError('Original cell and citation metadata exceed this budget; increase budget or inspect the original PDF')
    reply['table_structure_complete'] = cell_offset == 0 and reply['next_cell_offset'] is None
    reply['token_count_upper_bound'] = serialized_size(reply)
    if reply['token_count_upper_bound'] > budget:
        raise ValueError('Table citation metadata exceed this budget; increase budget')
    return reply
