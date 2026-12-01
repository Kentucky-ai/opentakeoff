from specifications.contracts import Generation,Page,digest
from specifications.adapters.common import block
from specifications.structure import build

SHA='d'*64


def source(texts):
    rows=[]
    for i,text in enumerate(texts):
        rows.append(block(source_sha256=SHA,page=1,width=100,height=100,
            box=(10,10+i*5,90,14+i*5),origin='top_left',reader='opendataloader',reading_origin='native',
            observation_id=str(i),kind='paragraph',text=text,order=i))
    return Generation(id='generation-'+digest('g'),source_sha256=SHA,source_bytes=100,page_count=1,
        parser_manifest={},blocks=tuple(rows),pages=(Page(ordinal=1,width_points=100,height_points=100,
            route='native',route_reasons=('native',),status='read',block_ids=tuple(b.id for b in rows)),))


def test_all_trade_sections_and_nested_qualifiers_keep_verbatim_text():
    doc=build(source(['SECTION 03 30 00 - CAST-IN-PLACE CONCRETE','PART 3 EXECUTION','3.1 TESTING',
        'A. Test every placement.','1. Except where the architect waives testing.',
        'SECTION 26 05 19 - CONDUCTORS','PART 2 PRODUCTS','A. Provide copper conductors.']))
    assert [s.number for s in doc.sections]==['03 30 00','26 05 19']
    assert doc.clauses[4].parent_id==doc.clauses[3].id
    assert doc.clauses[4].text_raw=='1. Except where the architect waives testing.'
    assert doc.clauses[7].parent_id is None


def test_adjacent_wrapped_continuation_is_context_without_changing_literal_blocks():
    from specifications.reads import context_ids
    doc=source(['SECTION 09 91 23 - PAINTING','1.6 STORAGE',
        'A. Store containers with ambient','temperatures not less than 45 deg F.',
        'unrelated distant paragraph'])
    data=doc.model_dump()
    for i,box in enumerate(([.1,.01,.9,.03],[.1,.05,.9,.07],
                          [.15,.10,.9,.12],[.20,.121,.8,.141],[.20,.3,.8,.32])):
        data['blocks'][i]['citations'][0]['bbox']['coordinates']=box
    doc=Generation.model_validate(data);parsed=build(doc)
    assert parsed.clauses[3].parent_id==parsed.clauses[2].id
    assert parsed.clauses[3].id in context_ids(parsed,parsed.clauses[2].id)
    assert parsed.clauses[4].parent_id==parsed.clauses[1].id
    assert 'spatial_continuation_unverified' in parsed.clauses[3].quality_flags
    assert parsed.blocks==doc.blocks


def test_unknown_structure_remains_accessible_and_flagged():
    doc=build(source(['Custom Trade Manual','Keep existing installations protected.']))
    assert not doc.sections and len(doc.clauses)==2
    assert 'section_unresolved' in doc.clauses[1].quality_flags


def test_literal_reference_to_a_different_present_section_is_linked():
    doc=build(source(['SECTION 01 33 00 - SUBMITTALS','A. Submit product data.',
        'SECTION 07 54 23 - ROOFING','A. See Section 01 33 00 for submittals.']))
    assert doc.clauses[-1].related_clause_ids==(doc.clauses[0].id,)


def test_leading_quoted_section_reference_does_not_relabel_gypsum_scope():
    doc=build(source(['SECTION 092900 - GYPSUM BOARD', 'PART 1 - GENERAL',
        'B. Related Requirements:',
        'Section 079200 "Joint Sealants" for joint sealants installed in gypsum board assemblies.\n'
        'Section 092216 "Non-Structural Metal Framing" for suspension systems.',
        'PART 2 - PRODUCTS', '2.4 INTERIOR GYPSUM BOARD',
        'D. Mold-Resistant Gypsum Board: ASTM C1396/C1396M.']))
    assert [s.number for s in doc.sections]==['09 29 00']
    assert all(c.section_id==doc.sections[0].id for c in doc.clauses)
    assert [r.identifier for r in doc.clauses[3].references]==['07 92 00','09 22 16']
    assert doc.clauses[-1].path==('PART 2','2.4','D')


def test_explicit_section_heading_delimiter_can_introduce_quoted_title():
    doc=build(source(['SECTION 092900 - "GYPSUM BOARD"', 'A. Provide board.']))
    assert doc.sections[0].number=='09 29 00'
    assert doc.clauses[-1].section_id==doc.sections[0].id


def test_wrapped_section_titles_keep_the_name_without_consuming_body_structure():
    texts=['SECTION 01 10 00\nSUMMARY OF WORK\nPART 1 GENERAL',
           'SECTION 22 05 29\nHANGERS AND SUPPORTS FOR PLUMBING\nPIPING AND EQUIPMENT',
           'SECTION 09 91 00 - PAINTING\nPART 2 PRODUCTS',
           'SECTION 03 30 00\nA. CONCRETE SHALL NOT EXCEED THE SPECIFIED SLUMP.']
    doc=build(source(texts))
    assert [s.title for s in doc.sections]==[
        'SUMMARY OF WORK','HANGERS AND SUPPORTS FOR PLUMBING PIPING AND EQUIPMENT',
        'PAINTING','03 30 00']
    assert [c.text_raw for c in doc.clauses]==texts


def test_wrapped_title_does_not_promote_a_sentence_or_a_reference_to_a_title():
    doc=build(source(['SECTION 09 91 00\nSee Section 01 33 00 for submittals.',
                      'SECTION 26 05 19\nSECTION 01 33 00 - SUBMITTALS']))
    assert [s.title for s in doc.sections]==['09 91 00','26 05 19']
    assert doc.clauses[0].references[-1].identifier=='01 33 00'


def test_uppercase_missing_and_external_references_are_literal_source_spans():
    doc=build(source(['SECTION 26 05 19 - CONDUCTORS',
        'A. See SECTION 01 33 00, NFPA 70 and ASTM F2170-24.']))
    refs=doc.clauses[-1].references
    assert [r.identifier for r in refs]==['01 33 00','NFPA 70','ASTM F2170-24']
    assert refs[0].status=='unresolved_in_source' and all(r.status=='external' for r in refs[1:])
    assert all(doc.clauses[-1].text_raw[r.start_offset:r.end_offset]==r.text_raw for r in refs)


def test_meaningful_parser_furniture_is_not_discarded_from_clause_evidence():
    doc=source(['SECTION 03 30 00 - CONCRETE','Do not exceed 0.5 mm.','A. Protect placements.'])
    data=doc.model_dump();data['blocks'][1]['content_layer']='furniture'
    structured=build(Generation.model_validate(data))
    assert any(c.text_raw=='Do not exceed 0.5 mm.' for c in structured.clauses)
    clause=next(c for c in structured.clauses if c.text_raw=='Do not exceed 0.5 mm.')
    assert 'furniture_classification_unverified' in clause.quality_flags
    assert structured.clauses[-1].parent_id is None


def test_unread_page_gap_does_not_assign_later_content_to_a_guessed_prior_section():
    doc=source(['SECTION 03 30 00 - CONCRETE','A. Test placements.','B. Protect existing conductors.'])
    data=doc.model_dump();data['page_count']=3
    data['blocks'][2]['citations'][0]['page_ordinal']=3
    first=data['pages'][0];first['block_ids']=first['block_ids'][:2]
    data['pages']=[first,{**first,'ordinal':2,'block_ids':(),'status':'failed','errors':('unread',)},
                   {**first,'ordinal':3,'block_ids':(data['blocks'][2]['id'],)}]
    structured=build(Generation.model_validate(data))
    assert structured.clauses[-1].section_id is None
    assert 'section_unresolved' in structured.clauses[-1].quality_flags


def test_document_and_bare_number_headings_start_sections_but_footers_and_contents_lines_do_not():
    # Public manuals, 2026-10-23: "DOCUMENT 007300 -" (Callaway), "00 21 13 - INSTRUCTIONS TO BIDDERS"
    # (Hayward) and "05 21 00 - STEEL JOIST FRAMING" (Johnson County) were read but not sectioned.
    doc=build(source(['00 21 13 INSTRUCTIONS TO BIDDERS','DOCUMENT 007300 - SUPPLEMENTAL CONDITIONS',
        'A. The Owner provides insurance.','05 21 00 - STEEL JOIST FRAMING','PART 1 GENERAL','05 21 00 - 1',
        'A. Provide K-series joists.','09 65 13 - Resilient flooring is specified elsewhere.']))
    assert [(s.number,s.title) for s in doc.sections]==[('00 73 00','SUPPLEMENTAL CONDITIONS'),
                                                         ('05 21 00','STEEL JOIST FRAMING')]


def test_end_of_section_closes_it_so_appended_exhibits_are_not_its_requirements():
    # SET04-03, 2026-10-24: 924 clauses of exhibits, a building survey and a scanned plan (pages 837-877) were read as
    # section 26 51 19 LED INTERIOR LIGHTING because nothing after its END OF SECTION started a new section.
    pages=[['SECTION 26 51 19 - LED INTERIOR LIGHTING','A. Provide LED troffers.','END OF SECTION 26 51 19',
            'LED INTERIOR LIGHTING 265119 - 4'],
           ['EXHIBIT A','BUILDING SURVEY FORM'],
           ['Lighting fixture schedule continued.','SECTION 265119 - Page 5'],
           ['SECTION 26 56 00 - EXTERIOR LIGHTING','A. Provide poles.']]
    doc=source([text for page in pages for text in page])
    data=doc.model_dump();data['page_count']=len(pages)
    ordinals=[n for n,page in enumerate(pages,1) for _ in page]
    for block,ordinal in zip(data['blocks'],ordinals):block['citations'][0]['page_ordinal']=ordinal
    data['blocks'][3]['content_layer']='furniture'
    first=data['pages'][0]
    data['pages']=[{**first,'ordinal':n,'block_ids':tuple(b['id'] for b,o in zip(data['blocks'],ordinals) if o==n)}
                   for n in range(1,len(pages)+1)]
    structured=build(Generation.model_validate(data))
    by_text={c.text_raw:c for c in structured.clauses}
    lighting,exterior=structured.sections
    assert (lighting.number,exterior.number)==('26 51 19','26 56 00')
    for text in ('A. Provide LED troffers.','END OF SECTION 26 51 19','LED INTERIOR LIGHTING 265119 - 4'):
        assert by_text[text].section_id==lighting.id
    for text in ('EXHIBIT A','BUILDING SURVEY FORM'):
        clause=by_text[text]
        assert clause.section_id is None and 'after_end_of_section' in clause.quality_flags
        assert clause.path[0]=='After END OF SECTION 26 51 19'
    # A later page still printing the closed section's footer reopens that section, never a duplicate number.
    assert by_text['Lighting fixture schedule continued.'].section_id==lighting.id
    assert by_text['A. Provide poles.'].section_id==exterior.id
    assert [c.text_raw for c in structured.clauses]==[text for page in pages for text in page]
