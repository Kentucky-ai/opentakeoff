from trade_labels import display_name
from library_render import list_block
from modules.estimator_guide.model import WorksheetModel,ScopeItem,Measure,MeasureBucket
import bidsheet_export


def test_custom_trade_names_and_acronyms_are_readable():
    assert display_name('fire_protection')=='Fire Protection'
    assert display_name('hvac')=='HVAC'
    assert display_name('sheet-metal')=='Sheet Metal'


def test_empty_bullets_and_nulls_do_not_reach_proposal_lists():
    result=list_block(['',None,'  ','—','•','Provide specified work.'])
    assert result.html=='<ul><li>Provide specified work.</li></ul>'


def test_bid_room_export_displays_trade_without_changing_scope_identity():
    model=WorksheetModel(project_id='fictional')
    model.scope_items=[ScopeItem(id='scope-fire',finish_tag='FP-1',trade='fire_protection',
        work_package_id='general',measure=Measure(area_sf=100),measure_by=[MeasureBucket(floor='L1',room='101',area_sf=100)])]
    rows=bidsheet_export.by_room_rows(model)
    assert rows[0][-3:]==['Fire Protection','general','scope-fire']


def test_a_trade_run_prints_lf_and_flooring_keeps_its_perimeter_label():
    """Trade check 2026-10-30: conduit, duct and a beam line printed "238 LF perimeter" on the proposal."""
    import proposal_export
    run = ScopeItem(id='c', finish_tag='Conduit', trade='electrical', measure=Measure(perimeter_lf=238))
    base = ScopeItem(id='b', finish_tag='RB-1', measure=Measure(perimeter_lf=102))
    assert proposal_export._measures(run) == '238 LF' and proposal_export._primary_measure(run)[1] == 'LF'
    assert proposal_export._measures(base) == '102 LF perimeter'


def test_the_doors_package_trade_prints_its_label():
    """Doors trade check 2026-11-21: the client proposal's Materials & quantities read "Doors Windows" on every door,
    frame and hardware line (the package trade doors_windows title-cased)."""
    assert display_name('doors_windows') == 'Doors & windows'
    # a catalog trade prints its catalog label everywhere (the table, the sentence and the exports agree)
    assert display_name('glazing') == 'Glazing & storefront'
    assert display_name('fire_protection') == 'Fire Protection'   # a trade outside the catalog prints as before
