import json

import pytest

from specifications.retrieval import evidence
from specifications.retrieval import candidates
from specifications.structure import build
from test_specification_structure import source


def test_section_scope_is_applied_before_candidate_pool_limit(tmp_path):
    generation=build(source(['SECTION 03 30 00 - CONCRETE',
        *[f'A. Threshold threshold concrete {n}.' for n in range(85)],
        'SECTION 09 30 00 - TILING','A. Threshold marble.','1. Except at exterior doors.']))
    section=generation.sections[-1]
    ranked=candidates(generation,tmp_path/'scope.sqlite','threshold',limit=1,section_id=section.id)
    assert len(ranked)==1
    selected=next(c for c in generation.clauses if c.id==ranked[0])
    assert selected.section_id==section.id and 'marble' in selected.text_raw
    packet=evidence(generation,tmp_path/'scope.sqlite','threshold',ranked_ids=ranked,section_id=section.id)
    assert any('Except at exterior doors' in row['text'] for row in packet['evidence'])
    assert packet['search_scope']['section_id']==section.id
    with pytest.raises(ValueError,match='current source generation'):
        candidates(generation,tmp_path/'scope.sqlite','threshold',section_id='section-'+'0'*64)


def test_retrieved_requirement_keeps_its_exception(tmp_path):
    generation=build(source(['SECTION 03 30 00 - CONCRETE','3.1 TESTING',
        'A. Test each placement.','1. Except where the architect approves a waiver.']))
    reply=evidence(generation,tmp_path/'index.sqlite','test placement')
    text=' '.join(x['text'] for x in reply['evidence'])
    assert 'Except where the architect approves a waiver' in text
    assert not reply['coverage']['interpretation_complete']


def test_other_trades_and_general_requirements_are_not_filtered(tmp_path):
    generation=build(source(['SECTION 01 33 00 - SUBMITTALS','A. Submit data for roofing.',
        'SECTION 26 05 19 - CONDUCTORS','A. Protect existing copper conductors.']))
    reply=evidence(generation,tmp_path/'index.sqlite','copper conductors')
    assert any(x['section_number']=='26 05 19' for x in reply['evidence'])


def test_no_match_is_not_an_absence_claim(tmp_path):
    generation=build(source(['SECTION 09 91 00 - PAINTING','A. Apply coating.']))
    reply=evidence(generation,tmp_path/'index.sqlite','nonexistentword')
    assert not reply['evidence'] and not reply['coverage']['absence_claimed']


def test_cross_section_intro_is_not_claimed_as_fully_read_referenced_scope(tmp_path):
    g=build(source(['SECTION 01 33 00 - SUBMITTALS','A. Submit certificates.',
        'SECTION 07 54 23 - ROOFING','A. See SECTION 01 33 00 for membrane submittals.']))
    reply=evidence(g,tmp_path/'index.sqlite','membrane')
    assert reply['referenced_sections_not_fully_read']
    assert any(row.get('references') for row in reply['evidence'])


def test_context_budget_discloses_omitted_qualifier_family(tmp_path):
    generation=build(source(['SECTION 07 54 23 - ROOFING','A. Provide membrane.','1. Except '+('qualified '*500)]))
    reply=evidence(generation,tmp_path/'index.sqlite','membrane',budget=1400)
    assert reply['required_context_omitted'] and reply['omitted_due_to_budget']
    assert reply['blocked_clause_id'] in {clause.id for clause in generation.clauses}
    assert 'read_spec_clause' in reply['next']
    assert len(json.dumps(reply,ensure_ascii=False,separators=(',',':')).encode())<=1400


@pytest.mark.parametrize('query',['" OR *','NEAR(foo,bar)','x); DROP TABLE clauses;--'])
def test_query_operators_are_data_not_executable_syntax(tmp_path,query):
    generation=build(source(['Custom headings','A. Safe requirement.']))
    evidence(generation,tmp_path/'index.sqlite',query)
    assert evidence(generation,tmp_path/'index.sqlite','Safe')['evidence']


def test_question_words_do_not_become_evidence_terms():
    from specifications.retrieval import query_words
    assert query_words('What bid security must accompany the bid?')==['bid','security','accompany']
    assert query_words('What is it?')==['what','is','it']          # nothing left: keep the literal words


@pytest.mark.parametrize(('text','fragment'),[('2.4 MATERIALS',True),('PART 2 - PRODUCTS',True),('Bond No.______________',True),
    ('A PARTNERSHIP',True),('4. Clearances:',True),('1. Mounting Height: Top of fire extinguisher to be at 42 inches above finished floor.',False),
    ('B. The Owner shall retain 5 percent of the amount of each such payment application.',False),('5. Gypsum Board: 12 percent.',False),
    ('FMDC NO. T9901-01',True),('Page 4 of 10',True),('CLASSRM.',True),("V4°5'-6",True),
    ('a. Kohler Co.',False),('ASTM B117.',False),('1. Weather allowances.',False)])
def test_structural_fragments_are_headings_and_blank_form_lines(text,fragment):
    from specifications.retrieval import structural_fragment
    assert structural_fragment(text) is fragment


def test_fragments_rank_after_requirements_without_being_removed(tmp_path):
    from specifications.retrieval import demote_fragments
    g=build(source(['SECTION 08 14 16 - FLUSH WOOD DOORS','4. Clearances:','b. Provide 1/8 inch from bottom of door.']))
    ranked=[g.clauses[1].id,g.clauses[2].id]
    assert demote_fragments(g,ranked)==[g.clauses[2].id,g.clauses[1].id]


def test_an_oversized_family_is_deferred_and_later_hits_still_arrive(tmp_path):
    g=build(source(['SECTION 07 54 23 - ROOFING','A. Provide membrane.','1. Except '+('qualified '*500),
                    'B. Membrane flashing at curbs.']))
    family,later=g.clauses[1].id,g.clauses[3].id
    reply=evidence(g,tmp_path/'index.sqlite','membrane',budget=2400,ranked_ids=[family,later])
    assert reply['deferred_clause_ids']==[family] and reply['blocked_clause_id']==family
    assert reply['required_context_omitted'] and 'read_spec_clause' in reply['next']
    delivered=[row for row in reply['evidence'] if row.get('match_rank')]
    assert [(row['clause_id'],row['match_rank']) for row in delivered]==[(later,2)]
    assert all(row.get('context_for')==later for row in reply['evidence'] if 'match_rank' not in row)
    assert reply['next_offset'] is None
    assert len(json.dumps(reply,ensure_ascii=False,separators=(',',':')).encode())<=2400


def test_a_hit_already_returned_as_context_never_pushes_the_packet_over_budget(tmp_path):
    # The second hit arrives first as the first hit's child; ranking it adds bytes. At every budget the packet must
    # either fit with that rank or defer the hit, never exceed the budget (T2147-01 returned 422 at 12000).
    g=build(source(['SECTION 07 53 00 - ELASTOMERIC MEMBRANE ROOFING','A. Warranty: membrane manufacturer.',
                    '1. Warranty Period: 20 years from Substantial Completion.','B. Membrane '+('flashing '*90),
                    'C. Membrane seams.']))
    ranked=[g.clauses[1].id,g.clauses[2].id,g.clauses[3].id,g.clauses[4].id]
    def fits(budget):
        try:evidence(g,tmp_path/'index.sqlite','membrane warranty',budget=budget,ranked_ids=[]);return True
        except ValueError:return False
    floor=next(budget for budget in range(1024,12001) if fits(budget))   # the bare metadata's own size
    for budget in range(floor,floor+3000,7):
        reply=evidence(g,tmp_path/'index.sqlite','membrane warranty',budget=budget,ranked_ids=ranked)
        assert len(json.dumps(reply,ensure_ascii=False,separators=(',',':')).encode())<=budget
        ranks=[row['match_rank'] for row in reply['evidence'] if 'match_rank' in row]
        assert ranks==sorted(set(ranks))


def test_running_headers_rank_after_requirements_but_numbered_repeats_do_not():
    from specifications.retrieval import demote_fragments
    lines=['SECTION 23 64 23 - AIR-COOLED CHILLERS']
    for _ in range(5):lines+=['R0000-01 FICTIONAL PATROL POST','1. Manufacturers: Subject to compliance with requirements, provide products by one of the following:']
    lines+=['A. Construct chiller using fully hermetic scroll compressors with R-454B refrigerant.']
    g=build(source(lines))
    header=next(c.id for c in g.clauses if c.text_raw.startswith('R0000'))
    listed=next(c.id for c in g.clauses if c.text_raw.startswith('1. Manufacturers'))
    answer=g.clauses[-1].id
    assert demote_fragments(g,[header,listed,answer])==[listed,answer,header]


def test_a_capitalised_trade_abbreviation_also_searches_its_spelled_out_words():
    # held-out set 44: "LVT" matched only the transition strips; 09 65 19 spells it "luxury vinyl tile"
    from specifications.retrieval import query_words
    assert query_words('what does the spec say about LVT')[-3:] == ['luxury', 'vinyl', 'tile']
    assert 'acoustical' not in query_words('what does the act require')     # a word, not the abbreviation
    assert query_words('LVT and VCT')[:2] == ['lvt', 'vct'] and 'composition' in query_words('LVT and VCT')
