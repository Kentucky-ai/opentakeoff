import json

import pytest

from specifications.reads import clause_read,section_read
from specifications.structure import build
from test_specification_structure import source


def test_section_inventory_filters_titles_and_compact_numbers_with_matching_pagination(monkeypatch):
    from specifications import service
    generation=build(source(['SECTION 07 54 23 - ROOFING','A. Provide membrane.',
        'SECTION 22 42 00 - COMMERCIAL PLUMBING FIXTURES','A. Provide fixtures.',
        'SECTION 22 45 00 - EMERGENCY PLUMBING FIXTURES','A. Provide fixtures.']))
    monkeypatch.setattr(service,'require_generation',lambda *a:generation)
    first=service.outline('p','sha',q='Plumbing fixture',limit=1)
    assert first['total']==2 and first['unfiltered_total']==3 and first['next_offset']==1
    assert first['sections'][0]['number']=='22 42 00'
    last=service.outline('p','sha',q='Plumbing fixture',offset=1,limit=1)
    assert last['sections'][0]['number']=='22 45 00' and last['next_offset'] is None
    assert service.outline('p','sha',q='224200')['sections']==first['sections']
    empty=service.outline('p','sha',q='not-present')
    assert empty['total']==0 and not empty['absence_claimed'] and not empty['interpretation_complete']
    assert service.outline('p','sha')['total']==3
    assert 'query' not in service.outline('p','sha'), 'unfiltered legacy response stays unchanged'


def test_oversized_original_clause_can_be_reassembled_exactly_with_bounded_continuations():
    original='A. Do not exceed 0.5 mm. '+('Résumé – retain ± tolerances and exceptions. '*250)
    generation=build(source(['SECTION 26 05 19 - CONDUCTORS',original]))
    clause=generation.clauses[-1];offset=0;parts=[]
    while True:
        reply=clause_read(generation,clause.id,budget=1800,offset=offset)
        assert len(json.dumps(reply,ensure_ascii=False,separators=(',',':')).encode())<=1800
        assert reply['source_sha256']==generation.source_sha256
        parts.append(reply['clause']['text'])
        if reply['next_offset'] is None:break
        assert reply['next_offset']>offset
        assert not reply['fragment_read_complete']
        offset=reply['next_offset']
    assert ''.join(parts)==original


def test_direct_requirement_discloses_its_parent_and_exception_context():
    g=build(source(['SECTION 03 30 00 - CONCRETE','3.1 TESTING','A. Test each placement.',
                    '1. Except where a waiver is approved.']))
    reply=clause_read(g,g.clauses[2].id)
    assert set(reply['context_clause_ids'])=={g.clauses[1].id,g.clauses[3].id}
    assert reply['required_context_omitted'] and not reply['interpretation_complete']


def test_section_enumeration_pages_source_order_instead_of_keyword_matches():
    g=build(source(['SECTION 07 54 23 - ROOFING','A. Provide membrane.','B. Submit warranty.','C. Coordinate flashings.']))
    first=section_read(g,g.sections[0].id,limit=2)
    second=section_read(g,g.sections[0].id,offset=first['next_offset'],limit=2)
    assert [x['clause_id'] for x in first['clauses']+second['clauses']]==[c.id for c in g.clauses]
    assert second['next_offset'] is None


def test_large_section_clause_has_actionable_direct_read_identity():
    g=build(source(['SECTION 07 54 23 - ROOFING','A. '+('very long qualification '*400)]))
    reply=section_read(g,g.sections[0].id,budget=1800)
    assert reply['blocked_clause_id']==g.clauses[1].id and reply['next_offset']==1
    assert reply['omitted_due_to_budget']
    assert clause_read(g,reply['blocked_clause_id'],budget=1800)['next_offset'] is not None


def test_unclassified_content_is_in_the_exhaustive_read_path():
    g=build(source(['Custom document','Protect all existing work.']))
    reply=section_read(g,'unclassified')
    assert len(reply['clauses'])==2 and not reply['absence_claimed']
    with pytest.raises(LookupError):section_read(g,'section-'+'f'*64)
    with pytest.raises(LookupError):clause_read(g,'clause-'+'f'*64)


def test_offsets_cannot_silently_skip_beyond_the_original():
    g=build(source(['Custom document','Protect work.']))
    with pytest.raises(ValueError,match='offset'):clause_read(g,g.clauses[1].id,offset=9999)
    with pytest.raises(ValueError,match='offset'):section_read(g,'unclassified',offset=99)


def test_large_table_can_be_reassembled_with_blank_cells_units_and_header_spans():
    from specifications.contracts import Generation, TableCell
    from specifications.reads import table_cells_read
    generation = build(source(['SECTION 23 73 00 - AIR HANDLERS', 'A. Equipment schedule.']))
    data = generation.model_dump()
    cells = [TableCell(row=0, column=0, text_raw='MARK', column_header=True, column_span=2)]
    cells += [TableCell(row=r, column=c, text_raw=(f'AHU-{r} 480V / 3PH BY OTHERS' if c == 0 else ''))
              for r in range(1, 60) for c in range(3)]
    data['blocks'][1]['table_cells'] = [c.model_dump() for c in cells]
    generation = Generation.model_validate(data)
    clause = generation.clauses[1]
    text_reply = clause_read(generation, clause.id, budget=1800)
    assert text_reply['table_structure_omitted'] and text_reply['table_cell_next_offset'] == 0
    assert text_reply['clause']['text'] == clause.text_raw
    offset = 0
    collected = []
    while True:
        reply = table_cells_read(generation, clause.id, budget=1800, cell_offset=offset)
        assert serialized_size_for_test(reply) <= 1800
        assert reply['source_sha256'] == generation.source_sha256 and not reply['interpretation_complete']
        collected.extend({k: v for k, v in c.items() if k != 'block_id'} for c in reply['cells'])
        if reply['next_cell_offset'] is None:
            break
        assert reply['next_cell_offset'] > offset and not reply['table_structure_complete']
        offset = reply['next_cell_offset']
    assert collected == [c.model_dump(mode='json') for c in cells]
    assert collected[0]['column_header'] and collected[0]['column_span'] == 2
    with pytest.raises(ValueError, match='offset'):
        table_cells_read(generation, clause.id, cell_offset=99999)


def serialized_size_for_test(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode())


def test_context_links_label_thickness_and_exceptions_without_claiming_complete_requirements():
    g=build(source(['SECTION 09 29 00 - GYPSUM BOARD', '2.4 INTERIOR GYPSUM BOARD',
        'D. Mold-resistant board: ASTM C1396.', '1. Manufacturers: Subject to requirements.',
        'a. Fictional manufacturer.', '2. Thickness: 5/8 inch, except where indicated.', '3. Type X.']))
    parent=next(c for c in g.clauses if c.text_raw.startswith('D.'))
    reply=clause_read(g,parent.id,budget=8000)
    labels=reply['context_clauses']
    target=next(label for label in labels if 'Thickness:' in label['preview'])
    assert '5/8 inch, except where indicated.' in target['preview']
    assert target['preview_only'] and reply['required_context_omitted']
    assert clause_read(g,target['clause_id'])['clause']['text']=='2. Thickness: 5/8 inch, except where indicated.'
    small=clause_read(g,parent.id,budget=1800)
    assert not small['context_clauses'] and small['context_previews_omitted']>0
    assert len(json.dumps(small,separators=(',',':')).encode())<=1800
