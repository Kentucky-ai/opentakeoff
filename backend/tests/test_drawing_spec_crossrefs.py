"""Printed drawing citations of specification sections, resolved against the current specification books.

Citation forms and their traps are the ones printed on the released SET04-03 drawing set (sheets 3, 7, 8, 11, 12, 31,
40, 41). The records below are generated unit controls, not PDFs; real-source checks are in the plan evidence.
"""
import gzip
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from reading import source_links as L

SHA = 'a' * 64


def page(sheet, lines=(), sha=SHA):
    items = [[text, *box] for text, box in lines]
    return {'key': sheet, 'source_sha256': sha, 'page': {'page': 1, 'w': 1000, 'h': 1000, 'has_text': True,
            'items': items, 'lines': [[text, [[i, 0]], -1] for i, (text, _) in enumerate(lines)]}}


@pytest.mark.parametrize(('text', 'numbers'), [
    ('3. REFERENCE SECTION 221429 FOR ADDITIONAL MANUFACTURERS', ['22 14 29']),
    ('REFERENCE SPECIFICATION SECTION 224100 FOR EQUIVALENT MANUFACTURERS.', ['22 41 00']),
    ('3. REFERENCE SPEC SECTION 223100 FOR ADDITIONAL MANUFACTURERS', ['22 31 00']),
    ('PUMPS (SPECIFICATION SECTION 23 21 23)', ['23 21 23']),
    ('SEE SECTIONS 09 30 00 AND 09 65 13.13', ['09 30 00', '09 65 13.13']),
    ('SECTIONS 221429, 223100 & 224200', ['22 14 29', '22 31 00', '22 42 00']),
    ('SPEC. SECT. 08 71 00', ['08 71 00']),
    ('CSI 096513', ['09 65 13']),
    ('SPEC 09300', ['09300']),                       # the 1995 five-digit edition
    ('SECTION 099123 OF THE SPECIFICATIONS', ['09 91 23']),
    # Model-code and standard sections, section drawings and keynote grids are not specification sections.
    ('CONCRETE MIXTURES SHALL STRICTLY COMPLY WITH SECTION 4 OF ACI 301-20', []),
    ('NEWLY INSTALLED ELECTRICAL EQUIPMENT SHALL COMPLY WITH THE REQUIREMENTS OF SECTION 806.', []),
    ('IN ACCORDANCE WITH SECTION 803.1.1.1 THROUGH 803.4.1.6.', []),
    ('REFUGE AREA FOR HORIZONTAL EXITS IN ACCORDANCE WITH SECTION 1026.4 OF THE IBC.', []),
    ('PER THE REQUIREMENTS OF SECTION 310 OF THE NATIONAL ELECTRICAL CODE', []),
    ('VENTILATION (IF IT’S REQUIRED BY SECTION 7.6.4 OF THE ASHRAE STANDARD)', []),
    ('YES - FIRE SPRINKLERS (PER IBC SECTION 903.2)', []),
    ('NFPA 13 SECTION 100000', []),
    ('03 01 04 10 13', []),
    ('WALL SECTION 3/A-501', []),
    ('SECTION A-A', []),
    ('SEE SPECIFICATIONS AND DETAIL 6/A-501 FOR MORE INFORMATION.', []),
    ('SECTION 175000', []),                          # no Division 17 in MasterFormat 2004+
    ('NOTE 2: ALL WALL MOUNTED LIGHTING CONTROLS MUST HAVE MATCHING FINISHES TO THOSE LISTED IN SPECIFICATION SECTION '
     '262726 - WIRING DEVICES.', ['26 27 26']),      # SET32-01 sheet 38
    ('INTERNATIONAL MECHANICAL CODE SECTION 508.1.', []),
    ('WITH SECTION 250 OF THE N.E.C.', []),
    ('SEE ADA 2010, SECTION 703 FOR ADDITIONAL INFORMATION.', []),
    ('SECTION 2 NORTH-SOUTH', []),
])
def test_printed_section_citations(text, numbers):
    assert [c['number'] for c in L.spec_citations(text)] == numbers


def test_bare_number_counts_only_in_a_specification_column():
    assert [c['number'] for c in L.spec_citations('22 14 29', column='SPEC SECTION')] == ['22 14 29']
    assert L.spec_citations('22 14 29', column='MODEL') == []
    assert L.spec_citations('22 14 29') == []


@pytest.mark.parametrize(('text', 'divisions'), [
    ('ELECTRIC STRIKE (FURNISHED BY DIVISION 8)', ['08']),
    ('AFTER DIVISION 26, 27 AND 28 WORK IS COMPLETED.', ['26', '27', '28']),
    ('DIV. 9', ['09']),
    ('DIVISION 1 OF THE IBC', []),
    ('DIVISION 17', []),
    ('INCLUDE A MINIMUM 12"X12" ACCESS DOOR AS SPECIFIED IN DIVISION 15.', ['15']),   # 1995 edition, T2147-01
    ('DIVISION WALL', []),
])
def test_printed_division_citations(text, divisions):
    assert [c['division'] for c in L.division_citations(text)] == divisions


def plumbing_index():
    lines = [('PLUMBING FIXTURE NOTES:', [.1, .1, .4, .12]),
             ('3. REFERENCE SPEC SECTION 223100 FOR ADDITIONAL MANUFACTURERS', [.1, .13, .6, .15]),
             ('4. REFERENCE SPECIFICATION SECTION 224100 FOR EQUIVALENT MANUFACTURERS.', [.1, .16, .6, .18]),
             ('ELECTRIC STRIKE (FURNISHED BY DIVISION 8)', [.1, .3, .5, .32]),
             ('COMPLY WITH SECTION 806 OF THE IEBC.', [.1, .4, .5, .42])]
    pump = {'sheet': 'p201.pdf', 'kind': 'equipment', 'title': {'text': 'PUMP SCHEDULE (SPECIFICATION SECTION 22 14 29)'},
            'region': [.6, .5, .95, .7],
            'rows': [{'key': 'SP-1', 'sheet': 'p201.pdf', 'cells': {
                'MARK': {'text': 'SP-1', 'bbox': [.6, .55, .65, .57]},
                'SPEC SECTION': {'text': '22 14 29', 'bbox': [.7, .55, .78, .57]}}}]}
    graph = {'sheets': [{'key': 'p201.pdf', 'sheet_no': 'P-201'}], 'tables': [pump]}
    return L.build(graph, [page('p201.pdf', lines)])


def spec_links(index):
    return [e for e in index['links'] if e['kind'] in ('spec_reference', 'spec_division_reference')]


def test_build_records_citations_open_for_later_resolution():
    index = plumbing_index()
    links = spec_links(index)
    labels = sorted({e['label'] for e in links})
    assert labels == ['22 14 29', '22 31 00', '22 41 00', 'DIVISION 08']
    assert all(e['status'] == 'unresolved' and e['targets'] == [] and e['resolution'] == 'pending_specification_lookup'
               and e['applicability'] == 'unverified' for e in links)
    nodes = {n['id']: n for n in index['nodes']}
    by_kind = {(nodes[e['source']]['kind'], e['label']) for e in links}
    # The schedule's title, its SPEC SECTION cell and the row it belongs to all carry 22 14 29.
    assert {('table', '22 14 29'), ('cell', '22 14 29'), ('row', '22 14 29')} <= by_kind
    assert index['counts']['spec_references'] == sum(e['kind'] == 'spec_reference' for e in links)
    # The model-code section and the trailing note number are not citations.
    assert not any('806' in e['label'] for e in links)


def test_a_gridded_keyed_notes_list_keeps_its_notes_for_plan_bubbles():
    """A reader may grid a printed notes list (SET04 A-102 "FIRST FLOOR KEYED NOTES #", 27 number/text rows)."""
    lines = [('FIRST FLOOR KEYED NOTES', [.7, .1, .9, .12]),
             ('05 INSTALL NEW BASE PER FINISH SCHEDULE.', [.7, .13, .95, .15]),
             ('06 PATCH EXISTING WALL.', [.7, .16, .95, .18]),
             ('05', [.3, .5, .32, .52])]
    keyed = {'sheet': 'a102.pdf', 'kind': 'reference', 'title': {'text': 'FIRST FLOOR KEYED NOTES #'},
             'region': [.69, .09, .96, .19],
             'rows': [{'key': key, 'sheet': 'a102.pdf', 'cells': {
                 'COL1': {'text': key, 'bbox': [.7, y, .72, y + .02]},
                 'COL2': {'text': text, 'bbox': [.73, y, .95, y + .02]}}}
                 for key, text, y in (('05', 'INSTALL NEW BASE PER FINISH SCHEDULE.', .13), ('06', 'PATCH EXISTING WALL.', .16))]}
    index = L.build({'tables': [keyed]}, [page('a102.pdf', lines)])
    notes = [n for n in index['nodes'] if n['kind'] == 'note']
    assert {n['note_key'] for n in notes} == {'5', '6'}
    assert all(n['heading'] == 'FIRST FLOOR KEYED NOTES' for n in notes)
    entries = L.query(index, tag='05', kind='tag')['entries']
    bubble = next(e for e in entries if e['recognition'] == 'literal_keynote_candidate')
    link = next(e for e in bubble['relationships'] if e['kind'] == 'note_reference')
    assert link['targets'][0]['text'] == '05 INSTALL NEW BASE PER FINISH SCHEDULE.'
    # The gridded rows stay queryable as a table.
    assert len([n for n in index['nodes'] if n['kind'] == 'row']) == 2


def spec_generation(sha, size, lines):
    from specifications.contracts import Generation
    from specifications.structure import build
    from test_specification_structure import source
    payload = build(source(lines)).model_dump()
    payload['source_sha256'] = sha
    payload['source_bytes'] = size
    for block in payload['blocks']:
        for cite in block['citations']:
            cite['source_sha256'] = sha
    return Generation.model_validate(payload)


@pytest.fixture
def project(tmp_path, monkeypatch):
    import main
    import plan_index
    import store
    from specifications import storage
    monkeypatch.setenv('OTP_COLLAB_STORE', 'files')
    monkeypatch.setenv('OTP_MULTI_REPLICA', '0')
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path / 'projects')
    folder = store.PROJECTS_DIR / 'fictional'
    (folder / 'source').mkdir(parents=True)
    data = b'%PDF-fictional specification book for drawing citation tests'
    spec_sha = hashlib.sha256(data).hexdigest()
    (folder / 'source' / 'manual.pdf').write_bytes(data)
    record = {'id': 'fictional', 'name': 'Fictional', 'owner': 'Pat Manager',
              'source_files': [{'name': 'manual.pdf', 'sha256': spec_sha, 'bytes': len(data), 'kind': 'spec'},
                               {'name': 'p201.pdf', 'sha256': SHA, 'bytes': 10, 'kind': 'plan'}]}
    (folder / 'project.json').write_text(json.dumps(record))
    generation = spec_generation(spec_sha, len(data), [
        'SECTION 22 14 29 - SUMP PUMPS', 'A. Provide submersible sump pumps.',
        'SECTION 22 31 00 - DOMESTIC WATER SOFTENERS', 'A. Provide a duplex softener.',
        'SECTION 22 42 00 - COMMERCIAL PLUMBING FIXTURES', 'A. Provide vitreous china fixtures.',
        'SECTION 08 71 00 - DOOR HARDWARE', 'A. Provide electrified hardware.'])
    storage.publish('fictional', generation)
    index = plumbing_index()
    context = {'graph': {'source_links': index, 'sheets': [{'key': 'p201.pdf', 'sheet_no': 'P-201'}]}, 'pages': [],
               'coverage': {'complete': True, 'searched': ['p201.pdf'], 'not_searched': [], 'failed': []}}
    monkeypatch.setattr(main, '_reading_context', lambda *a, **k: context)
    monkeypatch.setattr(L, '_source_hash', lambda *a: SHA)
    # The section read's reverse lookup reads the published graph file itself.
    path = plan_index._graph_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps({'graph': context['graph']}).encode()))
    monkeypatch.setattr(plan_index, 'plan_files', lambda *a: [{'name': 'p201.pdf', 'sha256': SHA}])
    return TestClient(main.app), spec_sha, generation


def relationships(client, **params):
    reply = client.get('/api/projects/fictional/reading/source-links', params={'limit': 100, **params})
    assert reply.status_code == 200, reply.text
    return reply.json(), [e for entry in reply.json()['entries'] for e in entry['relationships']
                          if e['kind'] in ('spec_reference', 'spec_division_reference')]


def test_citations_resolve_against_the_current_books(project):
    client, spec_sha, generation = project
    reply, links = relationships(client, tag='22 31 00', kind='note')
    softener = next(e for e in links if e['label'] == '22 31 00')
    assert softener['status'] == 'resolved' and softener['resolution'] == 'exact_section_number'
    target = softener['spec_targets'][0]
    section = next(s for s in generation.sections if s.number == '22 31 00')
    assert (target['section_id'], target['title'], target['source_sha256']) == (section.id, 'DOMESTIC WATER SOFTENERS', spec_sha)
    assert target['next_tool'] == {'name': 'read_spec_section', 'arguments': {'source_sha256': spec_sha, 'section_id': section.id}}
    assert reply['specification_links']['books_indexed'] == 1
    # The suggested follow-up is a working read of that section.
    read = client.get('/api/projects/fictional/specifications/section', params=target['next_tool']['arguments'])
    assert read.status_code == 200 and 'duplex softener' in read.text


def test_a_citation_missing_from_the_book_stays_open_with_unconfirmed_candidates(project):
    client, _, _ = project
    _, links = relationships(client, tag='22 41 00', kind='note')
    fixtures = next(e for e in links if e['label'] == '22 41 00')
    assert fixtures['status'] == 'unresolved' and fixtures['spec_targets'] == []
    assert fixtures['unresolved_reason'] == 'cited_section_not_in_indexed_specifications'
    assert fixtures['absence_claimed'] is False
    assert fixtures['candidate_basis'] == 'same_masterformat_group_unconfirmed'
    assert [c['number'] for c in fixtures['spec_candidates']][0] == '22 42 00'


def test_division_reference_lists_the_division_sections(project):
    client, _, _ = project
    _, links = relationships(client, tag='DIVISION 08', kind='reference')
    division = next(e for e in links if e['kind'] == 'spec_division_reference')
    assert division['status'] == 'resolved' and division['target_semantics'] == 'division'
    assert [t['number'] for t in division['spec_targets']] == ['08 71 00']


def test_a_division_the_books_never_specify_says_so():
    from specifications.crossref import resolve_division
    index = {'books': [{'source_sha256': 'b' * 64, 'name': 'manual.pdf', 'revision': 1, 'generation_id': 'generation-x',
                        'source_read_complete': False,
                        'sections': [{'section_id': 's1', 'number': '26 05 19', 'title': 'CONDUCTORS'}]}], 'pending': []}
    legacy = resolve_division(index, '16', ['26', '27', '28'])
    assert legacy['resolution'] == 'legacy_division_equivalent' and legacy['spec_targets'][0]['number'] == '26 05 19'
    found = resolve_division(index, '28')
    assert found['status'] == 'unresolved' and found['unresolved_reason'] == 'division_not_in_indexed_specifications'
    assert found['absence_claimed'] is False
    assert resolve_division(index, '26')['spec_targets'] == [
        {'number': '26 05 19', 'title': 'CONDUCTORS', 'section_id': 's1', 'source_sha256': 'b' * 64}]


def test_schedule_rows_carry_resolved_citations_through_query_table(project, monkeypatch):
    import main
    client, _, _ = project
    match = {'sheet': 'p201.pdf', 'kind': 'equipment', 'title': {'text': 'PUMP SCHEDULE (SPECIFICATION SECTION 22 14 29)'},
             'region': [.6, .5, .95, .7], 'row': {'key': 'SP-1', 'cells': {}},
             'source_identity': {'source_sha256': SHA}}
    import served_reading
    monkeypatch.setattr(served_reading, 'query_job', lambda *a, **k: {'matches': [match], 'count': 1,
                                                           'coverage': {'complete': True, 'failed': []}})
    monkeypatch.setattr(main, '_stamp_current_table_result', lambda project_id, result: result)
    reply = client.get('/api/projects/fictional/reading/query-table', params={'row_key': 'SP-1'})
    assert reply.status_code == 200, reply.text
    row = reply.json()['matches'][0]['row']
    pump = next(e for e in row['source_links'] if e['kind'] == 'spec_reference')
    assert pump['status'] == 'resolved' and pump['spec_targets'][0]['title'] == 'SUMP PUMPS'
    # The drawing's bytes changed on disk: none of its citations become specification leads.
    monkeypatch.setattr(L, '_source_hash', lambda *a: 'c' * 64)
    row = client.get('/api/projects/fictional/reading/query-table', params={'row_key': 'SP-1'}).json()['matches'][0]['row']
    stale = [e for e in row['source_links'] if e['kind'] == 'spec_reference']
    assert stale and all(e['status'] == 'unresolved' and e['resolution'] == 'drawing_source_unverified'
                         and e['spec_targets'] == [] for e in stale)


def test_no_specification_book_is_named_not_guessed(project, monkeypatch):
    import store
    client, _, _ = project
    record = json.loads((store.PROJECTS_DIR / 'fictional' / 'project.json').read_text())
    record['source_files'] = [r for r in record['source_files'] if r['name'] != 'manual.pdf']
    (store.PROJECTS_DIR / 'fictional' / 'project.json').write_text(json.dumps(record))
    _, links = relationships(client, tag='22 31 00', kind='note')
    softener = next(e for e in links if e['label'] == '22 31 00')
    assert softener['status'] == 'unresolved' and softener['unresolved_reason'] == 'no_specification_indexed'


def test_specification_lookup_failure_leaves_drawing_reads_working(project, monkeypatch):
    from specifications import crossref
    from fastapi import HTTPException
    client, _, _ = project
    def broken(*_):
        raise HTTPException(409, 'specification generation pointers are corrupt; rebuild the index')
    monkeypatch.setattr(crossref, 'directory', broken)
    reply, links = relationships(client, tag='22 31 00', kind='note')
    assert reply['entries'] and all(e['resolution'] == 'specification_lookup_failed' and e['status'] == 'unresolved'
                                    for e in links)


def test_section_read_lists_the_drawings_that_cite_it(project):
    client, spec_sha, generation = project
    section = next(s for s in generation.sections if s.number == '22 14 29')
    read = client.get('/api/projects/fictional/specifications/section',
                      params={'source_sha256': spec_sha, 'section_id': section.id}).json()
    citations = read['drawing_citations']
    assert citations['state'] == 'available' and citations['absence_claimed'] is False
    assert citations['count'] == 2                     # the schedule title and its SPEC SECTION cell; the row repeats it
    assert citations['sheets'] == [{'sheet': 'p201.pdf', 'sheet_number': 'P-201', 'count': 2,
                                    'node_ids': citations['sheets'][0]['node_ids']}]
    assert len(citations['sheets'][0]['node_ids']) == 2
    assert citations['next_tool'] == {'name': 'read_drawing_links', 'arguments': {'tag': '22 14 29', 'limit': 30}}
    assert read['token_count_upper_bound'] <= 8000
    # Later pages of the section do not repeat the citation summary.
    later = client.get('/api/projects/fictional/specifications/section',
                       params={'source_sha256': spec_sha, 'section_id': section.id, 'offset': 1}).json()
    assert 'drawing_citations' not in later


def test_section_read_citations_never_displace_clauses(project):
    client, spec_sha, generation = project
    section = next(s for s in generation.sections if s.number == '22 14 29')
    read = client.get('/api/projects/fictional/specifications/section',
                      params={'source_sha256': spec_sha, 'section_id': section.id, 'budget': 1024}).json()
    from specifications.reads import serialized_size
    assert read['token_count_upper_bound'] == serialized_size(read) <= 1024
    assert read['clauses'] or read['omitted_due_to_budget']


def test_section_first_page_reserves_room_for_citing_sheets(project, monkeypatch):
    """A long section fills its page; the citing sheets are still named on it (SET04-03 22 14 29: 13 clauses)."""
    from specifications import storage
    client, spec_sha, _ = project
    import hashlib as _h
    long_section = ['SECTION 22 14 29 - SUMP PUMPS'] + [f'{chr(65 + i % 26)}. Provide pump accessory {i} ' + 'x' * 300
                                                       for i in range(40)]
    folder = storage.store.PROJECTS_DIR / 'fictional'
    data = (folder / 'source' / 'manual.pdf').read_bytes()
    generation = spec_generation(spec_sha, len(data), long_section)
    storage.publish('fictional', generation)
    section = generation.sections[0]
    read = client.get('/api/projects/fictional/specifications/section',
                      params={'source_sha256': spec_sha, 'section_id': section.id}).json()
    assert read['next_offset'] is not None            # the page is full of clauses
    assert read['drawing_citations']['sheets'][0]['sheet_number'] == 'P-201'


def test_a_superseded_drawing_no_longer_cites(project, monkeypatch):
    import plan_index
    client, spec_sha, generation = project
    monkeypatch.setattr(plan_index, 'plan_files', lambda *a: [{'name': 'p201.pdf', 'sha256': 'b' * 64}])
    section = next(s for s in generation.sections if s.number == '22 14 29')
    read = client.get('/api/projects/fictional/specifications/section',
                      params={'source_sha256': spec_sha, 'section_id': section.id}).json()
    assert read['drawing_citations']['count'] == 0


def test_the_spec_readers_a_citation_points_to_travel_with_the_drawing_tools():
    from agent_runtime import tool_catalog
    for core in (tool_catalog.TAKEOFF_CORE, tool_catalog.RETRIEVAL_CORE):
        assert {'read_drawing_links', 'query_table'} <= core
        assert {'read_spec_section', 'read_spec_clause'} <= core


def keynote_legend(sheet, y):
    return {'sheet': sheet, 'kind': 'reference', 'title': {'text': 'KEYNOTE LEGEND'}, 'region': [.7, y, .95, y + .1],
            'rows': [{'key': '024119.01', 'sheet': sheet, 'cells': {
                'VALUE': {'text': '024119.01', 'bbox': [.7, y + .02, .75, y + .04]},
                'DESCRIPTION': {'text': 'REMOVE PORTION OF THE EXISTING WALL', 'bbox': [.76, y + .02, .95, y + .04]}}}]}


def test_a_keynote_bubble_resolves_to_its_own_sheets_legend_and_its_copies_count_once():
    """T2147-01 prints the same KEYNOTE LEGEND on every sheet: 435 of 523 bubbles were ambiguous across sheets."""
    legend = keynote_legend('set.pdf#2', .1)
    legend['source_rows'] = [dict(legend['rows'][0])]        # the reader's source-row copy of the same row
    graph = {'tables': [keynote_legend('set.pdf#1', .1), legend],
             'tags': [{'sheet': 'set.pdf#2', 'text': '024119.01', 'bbox': [.3, .5, .36, .52]}]}
    index = L.build(graph, [page('set.pdf#1'), page('set.pdf#2')])
    bubble = L.query(index, tag='024119.01', kind='tag')['entries'][0]
    link = next(e for e in bubble['relationships'] if e['kind'] == 'tag_definition')
    assert link['status'] == 'resolved' and link['resolution_basis'] == 'same_sheet_definition'
    assert link['targets'][0]['sheet'] == 'set.pdf#2' and len(link['candidate_ids']) >= 1


def test_a_definition_on_another_sheet_only_stays_ambiguous():
    graph = {'tables': [keynote_legend('set.pdf#1', .1), keynote_legend('set.pdf#3', .1)],
             'tags': [{'sheet': 'set.pdf#2', 'text': '024119.01', 'bbox': [.3, .5, .36, .52]}]}
    index = L.build(graph, [page('set.pdf#1'), page('set.pdf#2'), page('set.pdf#3')])
    link = next(e for e in L.query(index, tag='024119.01', kind='tag')['entries'][0]['relationships']
                if e['kind'] == 'tag_definition')
    assert link['status'] == 'ambiguous' and 'resolution_basis' not in link


def test_a_csi_keynote_names_its_specification_section():
    index = L.build({'tables': [keynote_legend('set.pdf#1', .1)]}, [page('set.pdf#1')])
    links = [e for e in index['links'] if e['kind'] == 'spec_reference']
    assert [(e['label'], e['basis']) for e in links] == [('02 41 19', 'csi_keynote_number')]
    short = keynote_legend('set.pdf#1', .1)
    short['rows'][0]['key'] = '0753.02'                       # T2147-01: 07 53 = elastomeric membrane roofing group
    assert [e['label'] for e in L.build({'tables': [short]}, [page('set.pdf#1')])['links']
            if e['kind'] == 'spec_reference'] == ['07 53 00']
    # The same number in a door schedule is a row identity, not a keynote.
    schedule = {**keynote_legend('set.pdf#1', .1), 'title': {'text': 'DOOR SCHEDULE'}}
    assert not [e for e in L.build({'tables': [schedule]}, [page('set.pdf#1')])['links'] if e['kind'] == 'spec_reference']


def test_a_group_number_resolves_to_the_sections_beneath_it():
    from specifications.crossref import resolve_section
    books = [{'source_sha256': 'b' * 64, 'name': 'manual.pdf', 'revision': 1, 'generation_id': 'generation-x',
              'source_read_complete': False, 'sections': [
                  {'section_id': 's1', 'number': '07 41 13', 'title': 'METAL ROOF PANELS'},
                  {'section_id': 's2', 'number': '08 36 13', 'title': 'SECTIONAL DOORS'},
                  {'section_id': 's3', 'number': '22 42 00', 'title': 'COMMERCIAL PLUMBING FIXTURES'}]}]
    index = {'books': books, 'pending': []}
    roof = resolve_section(index, '07 41 00')
    assert roof['status'] == 'resolved' and roof['resolution'] == 'masterformat_group'
    assert [t['number'] for t in roof['spec_targets']] == ['07 41 13']
    assert [t['number'] for t in resolve_section(index, '08 30 00')['spec_targets']] == ['08 36 13']
    # SET04-03: 22 41 00 has nothing beneath it; 22 42 00 is a sibling, so it stays an unconfirmed candidate.
    fixtures = resolve_section(index, '22 41 00')
    assert fixtures['status'] == 'unresolved' and [t['number'] for t in fixtures['spec_candidates']] == ['22 42 00']


def test_a_base_bid_and_alternate_section_stay_ambiguous_and_say_why():
    from specifications.crossref import resolve_section
    book = {'source_sha256': 'b' * 64, 'name': 'manual.pdf', 'revision': 1, 'generation_id': 'generation-x',
            'source_read_complete': False, 'sections': [
                {'section_id': 's1', 'number': '03 30 00', 'title': 'CAST-IN-PLACE CONCRETE'},
                {'section_id': 's2', 'number': '03 30 00', 'title': 'CAST-IN-PLACE CONCRETE (ALTERNATE #1)'}]}
    found = resolve_section({'books': [book], 'pending': []}, '03 30 00')
    assert found['status'] == 'ambiguous' and found['spec_target_count'] == 2
    assert 'ALTERNATE #1' in found['next'] and 'alternate' in found['next']
