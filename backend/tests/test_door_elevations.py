from project_record import door_elevations as E


def test_exact_type_regions_use_cached_text_and_exclude_schedule_values():
    entities = {
        'opening:1': {'kind': 'opening', 'facts': {'type':'door', 'door_type':'F'}},
        'opening:2': {'kind': 'opening', 'facts': {'type':'door', 'door_type':'FG, W5'}},
        'schedule:s': {'kind':'schedule','facts':{'kind':'door'},'sources':[{'sheet_id':'p','bbox_norm':[.5,.05,.9,.22]}]},
        # A broad, spurious table guessed around the title block must not swallow drawn elevations.
        'schedule:noise': {'kind':'schedule','facts':{'title':'PROJECT INFORMATION'},'sources':[{'sheet_id':'p','bbox_norm':[.1,.4,.9,.8]}]},
    }
    page = {'items': [['DOOR TYPES',.60,.25,.75,.27],['F',.7,.12,.72,.13],
                     ['FRAME',.7,.43,.75,.45],['F',.7,.66,.72,.68],['F2',.83,.66,.85,.68],
                     ['FG',.7,.9,.72,.92],['FG2',.83,.9,.85,.92],['W5',.2,.9,.23,.92]]}
    out = E.build(entities,{'p':page})
    assert set(out) == {'F','FG'}
    assert len(out['F']) == 1 and out['F'][0]['label_box'][1] == .66
    assert out['F'][0]['box'][1] >= .45
    assert out['FG'][0]['box'][1] > .68
    assert out['FG'][0]['box'][2] < .83  # neighbouring pair is not shown as this door


def test_a_label_without_a_type_heading_or_isolated_label_is_not_an_elevation():
    ent = {'opening:1':{'kind':'opening','facts':{'type':'door','door_type':'F'}}}
    assert E.build(ent,{'p':{'items':[['F',.7,.7,.72,.72]]}}) == {}
    assert E.build(ent,{'p':{'items':[['DOOR TYPES',.6,.2,.7,.22],['F',.7,.7,.72,.72]]}}) == {}


def test_different_sheets_keep_multiple_candidate_sources():
    ent = {'opening:1':{'kind':'opening','facts':{'type':'door','door_type':'F, F2'}}}
    page={'items':[['DOOR TYPES',.6,.2,.7,.22],['F',.7,.7,.72,.72],['F2',.83,.7,.85,.72]]}
    out=E.build(ent,{'p':page,'q':page})
    assert [v['sheet'] for v in out['F']] == ['p','q']
