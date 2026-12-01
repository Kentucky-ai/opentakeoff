"""Lossless pages of saved project records, with revision-bound continuation."""
import json
from . import record_text

SECTIONS = ('source_inputs', 'spec_lines', 'document_reading', 'finish_schedule',
            'buildings', 'rooms', 'unit_types', 'scope_items', 'products', 'assemblies',
            'standards', 'risks', 'flags', 'rfis', 'questions', 'compliance',
            'estimate_lines', 'inclusions', 'exclusions')


def page(model, project_id, section, *, offset=0, limit=5, expected_rev=None, budget=7000,
         record_text_offset=None, record_text_chars=2000, expected_record_sha256=None):
    if section not in SECTIONS:
        raise ValueError('Unknown project record section')
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('Record pages require offset>=0 and limit 1–20')
    if expected_rev is not None and expected_rev != model.rev:
        raise RuntimeError('Project revision changed; restart pagination at offset0 with the current revision')
    if offset and expected_rev is None:
        raise ValueError('Continuation requires expected_rev from the first page')
    record_text.validate(record_text_offset, record_text_chars, expected_record_sha256)
    if record_text_offset is not None and expected_rev is None:
        raise ValueError('Record text requires expected_rev from the record page')
    rows = model.model_dump(mode='json', by_alias=True).get(section)
    if not isinstance(rows, list):
        raise ValueError('Requested model field is not a record list')
    if offset > len(rows):
        raise ValueError('Offset exceeds this section')
    result = {'schema':'opentakeoff.project_records.v1', 'project_id':project_id,
              'rev':model.rev, 'section':section, 'offset':offset, 'total':len(rows),
              'records':[], 'has_more':False, 'next_offset':None,
              'coverage':{'complete':False},
              'note':'Saved model records, not independent source verification. Follow next_offset with expected_rev; absent records do not prove absent document requirements. Scope reviewed is scope-review metadata, not canvas acceptance; inspect get_annotations or verify_takeoff for current geometry/review state.'}
    arguments = {'section': section, 'offset': offset, 'limit': limit, 'expected_rev': model.rev}
    if record_text_offset is not None:
        if offset >= len(rows):
            raise ValueError('Record offset is outside this section')
        return record_text.page(rows[offset], result, 'read_project_records', arguments,
            offset=record_text_offset, max_chars=record_text_chars,
            expected_sha256=expected_record_sha256, budget=budget)
    for row in rows[offset:offset+limit]:
        attempt = {**result, 'records':result['records']+[row]}
        if len(json.dumps(attempt, ensure_ascii=False, separators=(',', ':'))) + 256 > budget:
            break
        result['records'].append(row)
    end = offset + len(result['records'])
    result.update(has_more=end < len(rows), next_offset=end if end < len(rows) else None)
    result['coverage']['complete'] = offset == 0 and end == len(rows)
    if end == offset and offset < len(rows):
        result.update(blocked_record_offset=offset,
                      reason='One complete record exceeds the response allowance; follow next_tool for exact JSON fragments or inspect it in the project UI. No record was skipped.',
                      next_tool=record_text.recovery('read_project_records', arguments, rows[offset]))
    return result
